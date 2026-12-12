"""Local Windows fixtures only. No actual user settings or cache locations are changed."""

import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

if sys.platform == 'win32':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'windows-drive-audit' / 'scripts'))
    import storage
    import locations


@unittest.skipUnless(sys.platform == 'win32', 'Requires Windows NTFS')
class StorageTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.src = self.root / 'hub'
        self.dst = self.root / '第二份缓存'
        self.file = self.src / 'models--sample--audio' / 'blobs' / 'weight'
        self.file.parent.mkdir(parents=True)
        self.file.write_bytes(b'abcd')
        self.link = self.file.parent / 'duplicate'
        os.link(self.file, self.link)
        (self.src / '.locks').mkdir()
        self.setting = None
        self.env = {'HF_HUB_CACHE': str(self.src), 'CODEX_HOME': str(self.root / '.codex'),
                    'TEMP': str(self.root / 'transient'), 'TMP': str(self.root / 'transient')}
        self.enterContext(patch.dict(os.environ, self.env))
        self.enterContext(patch.object(storage, 'user_hub', lambda: self.setting))
        self.enterContext(patch.object(storage, 'change_hub', self.change))
        self.enterContext(patch.object(storage, 'projects_path', lambda: self.root / 'projects'))

    def change(self, old, new):
        self.assertEqual(old, self.setting)
        self.setting = new
        if new:
            os.environ['HF_HUB_CACHE'] = new[0]

    def plan(self):
        return storage.preview('hf', self.src, self.dst)

    def test_hardlinks_revert_and_keep(self):
        plan = self.plan()
        self.assertEqual((plan.count, plan.size, plan.logical), (2, 4, 8))
        self.assertFalse(self.dst.exists())
        ticket = storage.migrate(plan, str)
        self.assertEqual(storage.hub_path(), self.dst)
        a = self.dst / self.file.relative_to(self.src)
        self.assertNotEqual(a.stat().st_ino, self.file.stat().st_ino)
        self.assertTrue(a.samefile(a.parent / 'duplicate'))
        storage.revert(ticket, str)
        self.assertIsNone(self.setting)
        self.assertTrue(a.exists() and self.file.exists())
        with self.assertRaises(ValueError):
            storage.release(ticket, str)

    def test_opt_in_release(self):
        ticket = storage.migrate(self.plan(), str)
        storage.release(ticket, str)
        self.assertFalse(self.src.exists())
        self.assertEqual((self.dst / self.file.relative_to(self.src)).read_bytes(), b'abcd')
        self.assertEqual(storage.hub_path(), self.dst)
        with self.assertRaises(ValueError):
            storage.release(ticket, str)

    def test_new_source_or_changed_destination_blocks_release(self):
        ticket = storage.migrate(self.plan(), str)
        other = self.src / 'arrived'
        other.write_bytes(b'important')
        with self.assertRaises(ValueError):
            storage.release(ticket, str)
        other.unlink()
        copied = self.dst / self.file.relative_to(self.src)
        stamp = copied.stat().st_mtime_ns
        copied.write_bytes(b'BAD!')
        os.utime(copied, ns=(stamp, stamp))
        with self.assertRaises(ValueError):
            storage.release(ticket, str)
        self.assertEqual(self.file.read_bytes(), b'abcd')

    def test_existing_and_nested_destinations(self):
        self.dst.mkdir()
        for target in (self.dst, self.src / 'nested', self.root / 'transient', self.root / '..' / 'test'):
            with self.assertRaises(ValueError):
                storage.preview('hf', self.src, target)
        self.assertFalse(list(self.dst.iterdir()))

    def test_failure_before_switch(self):
        plan = self.plan()
        with patch.object(storage, '_digest', side_effect=OSError('read error')):
            with self.assertRaises(ValueError):
                storage.migrate(plan, str)
        self.assertTrue(self.src.exists())
        self.assertFalse(self.dst.exists())
        self.assertIsNone(self.setting)

    def test_disk_full_and_changed_plan(self):
        plan = self.plan()
        with patch.object(storage.shutil, 'disk_usage', return_value=type('Space', (), {'free': 1})):
            with self.assertRaises(ValueError):
                self.plan()
        self.file.write_bytes(b'updated')
        with self.assertRaises(ValueError):
            storage.migrate(plan, str)
        self.assertFalse(self.dst.exists())
        self.assertIsNone(self.setting)

    def test_codex_outputs_only(self):
        work = storage.projects_path() / 'project'
        source = work / 'outputs'
        source.mkdir(parents=True)
        (source / 'result.html').write_text('ok')
        (source / '.git').mkdir()
        with self.assertRaises(ValueError):
            storage.preview('codex', source, self.dst)
        (source / '.git').rmdir()
        with self.assertRaises(ValueError):
            storage.preview('codex', work, self.dst)
        plan = storage.preview('codex', source, self.dst)
        ticket = storage.migrate(plan, str)
        self.assertIsNone(self.setting)
        self.assertTrue((source / 'result.html').exists())
        storage.release(ticket, str)
        self.assertTrue(work.exists() and (self.dst / 'result.html').exists())
        self.assertFalse(source.exists())
        self.assertIsNone(self.setting)

    def test_missing_hub_only(self):
        with self.assertRaises(ValueError):
            storage.set_future_hub(self.dst)
        os.environ['HF_HUB_CACHE'] = str(self.root / 'never-used')
        storage.set_future_hub(self.dst)
        self.assertEqual(storage.hub_path(), self.dst)
        self.assertTrue(self.dst.is_dir())

    def test_reports_remember_previous_base(self):
        previous = self.root / 'old'
        prefs = {'Reports': (str(previous), 1)}
        with patch.object(locations, 'read_user', lambda _, key: prefs.get(key)), \
                patch.object(locations, '_put', lambda _, key, value: prefs.update({key: value})):
            locations.save_reports(self.dst)
            self.assertEqual(locations.reports_path(), self.dst)
            self.assertEqual(locations.previous_reports(), previous)
