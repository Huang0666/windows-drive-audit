"""Synthetic GUI integration. No user files, external commands or actual recycling."""
import gzip
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'windows-drive-audit' / 'scripts'))

from comparison import compare
import history


@unittest.skipUnless(sys.platform == 'win32', 'Windows desktop')
class BrowserTest(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        from manager_ui import Manager
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.errors = []
        self.root.report_callback_exception = lambda typ, exc, tb: self.errors.append(exc)
        self.app = Manager(self.root, base=self.base)
        self.addCleanup(self.app.files.dispose)
        self.app.error = self.errors.append
        self.view = self.app.files

    def scan(self, day, files):
        folder = self.base / f'C-sample-{day}'
        folder.mkdir()
        meta = dict(schema=1, root='C:\\', serial=42, filesystem='NTFS',
                    stamp=f'2026-02-{day:02d}T09:01:02+08:00', directories=1,
                    volume=[1000, 400, 600], located=1, errors=0, links=0,
                    labels=[['普通文件', '规则', '人工确认', '核对文件']])
        with gzip.open(folder / history.SNAPSHOT, 'wt', encoding='ascii') as fp:
            fp.write(json.dumps(['', False, 0, files]) + '\n')
        history.finish(folder, meta)
        return folder, meta

    def wait(self):
        end = time.monotonic() + 7
        while self.app.busy and time.monotonic() < end and not self.errors:
            self.root.update()
            time.sleep(.01)
        self.root.update()
        self.assertEqual(self.errors, [])
        self.assertFalse(self.app.busy)

    def test_legacy_and_added_files_across_filters(self):
        prior = self.scan(1, [['family.jpg', 32, 1, 30], ['abc.zip', 8, 2, 40]])
        current = self.scan(2, [['family.jpg', 32, 1, 30], ['abc.zip', 22, 2, 40],
                                ['summer.mp4', 96, 3, 80]])
        compare(prior, current)
        v = self.view
        v.load(prior[0])
        self.wait()
        self.assertEqual((v.mode, v.total), ('all', 2))
        v.load(current[0])
        self.wait()
        self.assertEqual((v.mode, v.total), ('added', 1))
        self.assertEqual(v.items[0].path.name, 'summer.mp4')
        v.toggle_page()
        v.filter('existing')
        self.wait()
        self.assertEqual(v.total, 2)
        v.query.set(r'C:\family.jpg')
        v.refresh()
        self.wait()
        self.assertEqual(v.total, 1)
        v.toggle_page()
        v.filter('selected')
        self.assertEqual(len(v.items), 2)
        self.app.show('reports')
        self.app.show('files')
        self.assertEqual(len(v.selected), 2)
        v.clear_selection()
        self.assertTrue(v.move.instate(['disabled']))
        self.assertTrue(v.trash.instate(['disabled']))

    def test_manual_preview_cancel_no_snapshot(self):
        from file_actions import preview
        v = self.view
        test = self.base / 'Holiday photo.jpg'
        test.write_bytes(b'sample')
        with patch('file_view.filedialog.askopenfilenames', return_value=[str(test)]):
            v.pick_files()
        self.assertEqual(v.total, 1)
        with patch('file_view.file_actions.execute') as execute:
            v.review(preview([test], self.base))
            self.root.update()
            v.root.grab_current().destroy()
            execute.assert_not_called()
        self.assertEqual(test.read_bytes(), b'sample')
        self.assertEqual(list(self.base.iterdir()), [test])

    def test_page_toggle_includes_only_visible_rows(self):
        folder, _ = self.scan(1, [[f'x{i}.pdf', i, i + 1, i + 1] for i in range(106)])
        v = self.view
        v.load(folder)
        self.wait()
        v.toggle_page()
        v.refresh(100)
        self.wait()
        self.assertEqual(len(v.selected), 100)
        self.assertEqual(len(v.items), 6)
        v.toggle(v.items[0])
        v.filter('selected')
        self.assertEqual(v.total, 101)
        v.toggle_page()
        self.assertEqual(v.total, 1)
