"""Only synthetic drive snapshots are used. No Windows volume access required."""

from concurrent.futures import ThreadPoolExecutor
import gzip
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'windows-drive-audit' / 'scripts'))
from catalog import Catalog, discover
from comparison import compare, InvalidSnapshot
from history import finish, SCHEMA, SNAPSHOT


ROOT = ['', False, 0, []]


class CatalogTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)

    def snapshot(self, day, rows, **extra):
        folder = self.base / f'Z-day-{day}'
        folder.mkdir()
        meta = dict(root='Z:\\', schema=SCHEMA, filesystem='NTFS', serial=111,
                    stamp=f'2026-01-{day:02d}T10:00:00+08:00', directories=len(rows),
                    labels=[['相机 PHOTO', '规则', '备份后处理', '说明']],
                    volume=[1000, 600, 400], errors=0, links=0, located=500)
        meta.update(extra)
        with gzip.open(folder / SNAPSHOT, 'wt', encoding='ascii') as stream:
            for row in rows:
                stream.write(json.dumps(row) + '\n')
        finish(folder, meta)
        return folder, meta

    def open(self, scan):
        catalog = Catalog(scan[0], lambda _: None)
        self.addCleanup(catalog.close)
        return catalog

    def test_first_scan_contains_all_files_and_supports_search(self):
        scan = self.snapshot(1, [ROOT, ['Downloads', False, 0, [
            ['相机_Setup.EXE', 12, 2**64 - 1, 9], ['B.txt', 11, 3, 1], ['c.txt', 10, 4, 1],
            ['100%copy', 8, 5, 1], ['一张照片', 0, 6, 1]]]])
        cat = self.open(scan)
        self.assertFalse(cat.has_changes)
        self.assertEqual(cat.counts, dict(all=5, existing=5, added=0, grown=0))
        self.assertEqual(cat.page('added'), (0, []))
        count, rows = cat.page('existing', query='z:/downloads/相机', minimum=12)
        self.assertEqual(count, 1)
        row = rows[0]
        self.assertEqual(str(row.path), r'Z:\Downloads\相机_Setup.EXE')
        self.assertEqual((row.size, row.serial, row.identifier, row.created), (12, 111, 2**64 - 1, 9))
        self.assertEqual(row.kind, 'current')
        self.assertIsNone(row.before)
        self.assertIn('安装包', row.purpose)
        self.assertTrue(row.action and row.reason and row.decision and row.evidence)
        self.assertEqual(cat.page(query='%')[0], 1)
        self.assertEqual(cat.page(query='photo', minimum=10)[0], 3)
        self.assertEqual(cat.page(query='photo', offset=3, limit=1)[1][0].size, 8)
        self.assertEqual(cat.page(minimum=10, offset=3), (3, []))
        self.assertEqual(cat.page()[1][-1].size, 0)

    def test_changes_beyond_preview_and_unchanged_files(self):
        old = self.snapshot(1, [['', False, 0, [
            ['grows', 6, 1, 1], ['shrinks', 4, 2, 2], ['gone', 10, 3, 3],
            ['old', 8, 4, 4], ['same', 2, 5, 5]]]])
        files = [['grows', 9, 1, 1], ['shrinks', 1, 2, 2], ['new', 8, 4, 4], ['same', 2, 5, 5]]
        files.extend([f'added-{i}', i % 20, 10 + i, 3] for i in range(2025))
        new = self.snapshot(2, [['', False, 0, files]])
        with patch('comparison.LIMIT', 2):
            compare(old, new)
        cat = self.open(new)
        self.assertTrue(cat.has_changes)
        self.assertEqual(cat.counts, dict(all=2029, added=2025, existing=3, grown=1))
        self.assertEqual(cat.page(mode='added', offset=2000)[0], 2025)
        self.assertEqual(len(cat.page(mode='added', offset=2000)[1]), 25)
        self.assertEqual(cat.page(mode='added', query='added-2024')[1][0].identifier, 2034)
        self.assertEqual(cat.page(mode='grown')[1][0].before, 6)
        self.assertEqual(cat.page(query='gone'), (0, []))
        self.assertEqual(cat.page(query='new')[1][0].kind, 'moved')
        self.assertEqual([r.kind for r in cat.page('existing')[1]], ['grown', 'unchanged', 'shrunk'])
        self.assertEqual([r.before for r in cat.page('existing')[1]], [6, 2, 4])
        pages = [cat.page('added', offset=i * 100, limit=100)[1] for i in range(21)]
        self.assertEqual(len({r.path for page in pages for r in page}), 2025)

    def test_csv_never_invents_action_paths(self):
        old = self.snapshot(1, [ROOT])
        other = self.snapshot(2, [['', False, 0, [['abc', 1, 1, 1]]]])
        compare(old, other)
        here = self.snapshot(3, [['', False, 0, [['real', 2, 2, 2]]]])
        (other[0] / 'changes.csv.zip').rename(here[0] / 'changes.csv.zip')
        cat = self.open(here)
        self.assertEqual(cat.page('added'), (0, []))
        self.assertEqual(cat.page()[1][0].path.name, 'real')

    def test_discovery_includes_selected_folder_and_ignores_invalid_markers(self):
        old = self.snapshot(1, [ROOT])
        new = self.snapshot(2, [ROOT])
        self.snapshot(3, [ROOT], schema=0)
        self.snapshot(4, [ROOT], root='Z:\\escape\\')
        self.snapshot(5, [ROOT], serial=False)
        bad = self.snapshot(6, [ROOT])
        (bad[0] / SNAPSHOT).unlink()
        self.assertEqual(discover([self.base, old[0]]), [new[0], old[0]])
        self.assertEqual(discover([new[0]]), [new[0]])

    def test_reject_path_escape_or_invalid_numeric_metadata(self):
        for i, name in enumerate((r'..\evil', 'a/../b', 'C:\\file', 'foo:ads', '..', 'a\0b'), 1):
            scan = self.snapshot(i, [['', False, 0, [[name, 2, 0, 0]]]])
            with self.subTest(name=name), self.assertRaises(InvalidSnapshot):
                self.open(scan)
        for i, parent in enumerate((r'C:\Windows', r'a\..\b', '\\x', 'x/../../y'), 10):
            scan = self.snapshot(i, [ROOT, [parent, False, 0, [['file', 2, 0, 0]]]])
            with self.subTest(parent=parent), self.assertRaises(InvalidSnapshot):
                self.open(scan)
        with self.assertRaises(InvalidSnapshot):
            self.open(self.snapshot(15, [['', False, 0, [['file', 2, 2**64, 0]]]]))
        cat = self.open(self.snapshot(16, [['', False, 0, [['CON', 2, 0, 0], ['file.', 2, 0, 0]]]]))
        self.assertEqual((cat.count, cat.skipped), (0, 2))

    def test_partial_and_cancel_or_read_across_threads(self):
        old = self.snapshot(1, [ROOT, ['locked', True, 0, []]])
        new = self.snapshot(2, [ROOT, ['locked', False, 0, [['f', 1, 0, 0]]]])
        compare(old, new)

        def cancel(_):
            raise RuntimeError('cancel')

        with self.assertRaisesRegex(RuntimeError, 'cancel'):
            Catalog(new[0], cancel)
        with ThreadPoolExecutor(3) as pool:
            cat = pool.submit(self.open, new).result()
            self.assertEqual(cat.page()[1][0].kind, 'uncertain')
            counts = pool.map(lambda q: cat.page(query=q)[0], ['f', 'zzz', 'locked'] * 5)
            self.assertEqual(list(counts), [1, 0, 1] * 5)
            self.assertEqual(cat.counts['existing'], 0)
        self.assertEqual({p.name for p in new[0].iterdir()}, {'scan.json', SNAPSHOT, 'changes.csv.zip'})


if __name__ == '__main__':
    unittest.main()
