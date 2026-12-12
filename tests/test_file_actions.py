"""Local fixtures only. Shell recycling is simulated, never invoked by this suite."""

import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

if sys.platform == 'win32':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'windows-drive-audit' / 'scripts'))
    import file_actions as actions
    from win_scan import ntfs_entries, volume_info


@unittest.skipUnless(sys.platform == 'win32', 'Requires Windows NTFS')
class FileActionsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.target = self.root / '收纳'
        self.target.mkdir()
        self.old = self.sample('相册', '第一份.jpg', b'2020')
        self.new = self.sample('资料', '第一份.jpg', b'2026')
        self.installed = {}
        self.enterContext(patch.object(actions, 'installed_programs', return_value=self.installed))
        self.recycle = self.enterContext(patch.object(actions, '_recycle'))

    def sample(self, folder, name, data=b'fixture'):
        path = self.root / folder / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(data)
        return path

    def row(self, path, kind='added', **updates):
        record = next(r for r in ntfs_entries(str(path.parent)) if r[0] == path.name)
        attrs = dict(path=path, identifier=record[3], size=record[4], created=record[5],
                     serial=volume_info(path.anchor)[1], kind=kind)
        attrs.update(updates)
        return SimpleNamespace(**attrs)

    def test_first_scan_existing_and_new_files_preserve_tree_and_streams(self):
        marker = ':Zone.Identifier'
        Path(str(self.old) + marker).write_bytes(b'[ZoneTransfer]\r\nZoneId=3\r\n')
        rows = [self.row(self.old, 'current'), self.row(self.new)]
        plan = actions.preview(rows, self.target)
        self.assertEqual(plan.size, 8)
        self.assertFalse(plan.target.exists())
        self.assertEqual(plan.target.parent, self.target)
        self.assertNotEqual(plan.files[0].target, plan.files[1].target)
        for item in plan.files:
            self.assertEqual(item.target.relative_to(plan.target).parts,
                             (item.source.drive[0], *item.source.parts[1:]))

        def check_before_recycling(item):
            # Even the first retirement waits for every copy to pass verification.
            for entry in plan.files:
                self.assertEqual(actions._digests(entry.target), actions._digests(entry.source))

        self.recycle.side_effect = check_before_recycling
        result = actions.execute(plan, str)
        self.assertFalse(result.errors)
        self.assertEqual(result.completed, 2)
        self.assertEqual(result.completed_paths, [self.old, self.new])
        self.assertEqual(result.target, plan.target)
        self.assertEqual(self.recycle.call_count, 2)

    def test_review_distinguishes_eligible_from_blocked_without_changes(self):
        protected = self.sample('.git', 'HEAD')
        blocked = []
        pending = actions.preview([protected, self.old, self.new], self.target, blocked=blocked)
        self.assertEqual([f.source for f in pending.files], [self.old, self.new])
        self.assertEqual([path for path, reason in blocked], [protected])
        self.assertFalse(pending.target.exists())
        self.assertIsNone(actions.preview([protected], blocked=[]))
        self.recycle.assert_not_called()

    def test_manual_files_without_report_recycle_only(self):
        plan = actions.preview([self.old, self.new])
        self.assertIsNone(plan.target)
        self.assertTrue(all(f.target is None for f in plan.files))
        self.assertEqual(actions.execute(plan, str).completed, 2)
        self.assertFalse(list(self.target.iterdir()))

    def test_snapshot_volume_identity_and_time_required(self):
        for key in ('serial', 'identifier', 'created', 'size'):
            with self.subTest(key=key), self.assertRaises(ValueError):
                actions.preview([self.row(self.old, **{key: 0})])
        for kind in ('removed', 'uncertain'):
            with self.assertRaises(ValueError):
                actions.preview([self.row(self.old, kind)])
        row = self.row(self.old)
        self.old.rename(self.old.with_name('original.jpg'))
        self.old.write_bytes(b'2020')
        with self.assertRaises(ValueError):
            actions.preview([row])

    def test_protections_apply_even_to_manual_files(self):
        files = [self.sample('.git', 'HEAD'), self.sample('目录', '.env'),
                 self.sample('目录', 'main.sqlite-wal'), self.sample('.codex', 'chats.jsonl'),
                 self.sample('目录', 'video.crdownload'), self.sample('目录', 'ibdata1'),
                 self.sample('软件', 'installed.exe'), self.root / '..' / self.root.name / '资料' / self.new.name,
                 Path(str(self.old) + ':stream'), self.old.parent, Path('relative.txt')]
        self.installed[str(files[6].parent.relative_to(self.root.anchor)).casefold()] = 'Registered'
        for path in files:
            with self.subTest(path=path), self.assertRaises((ValueError, OSError)):
                actions.preview([path])
        with self.assertRaises(ValueError):
            actions.preview([self.new], self.root / '.git')
        with self.assertRaises(ValueError):
            actions.preview([])
        with self.assertRaises(ValueError):
            actions.preview([self.new, self.row(self.new)])
        self.recycle.assert_not_called()

    def test_busy_readonly_and_multiple_links(self):
        with self.old.open('rb'), self.assertRaises(ValueError):
            actions.preview([self.old])
        self.old.chmod(0o444)
        try:
            with self.assertRaises(ValueError):
                actions.preview([self.old])
        finally:
            self.old.chmod(0o666)
        os.link(self.old, self.root / 'link')
        with self.assertRaises(ValueError):
            actions.preview([self.old])

    def test_changed_after_preview_or_destination_collision(self):
        plan = actions.preview([self.new, self.old], self.target)
        stamp = self.old.stat().st_mtime_ns
        self.old.write_bytes(b'2021')
        os.utime(self.old, ns=(stamp, stamp))
        self.assertTrue(actions.execute(plan, str).errors)
        self.assertFalse(plan.target.exists())
        new_plan = actions.preview([self.old], self.target)
        new_plan.target.mkdir()
        self.assertTrue(actions.execute(new_plan, str).errors)
        self.assertFalse(list(new_plan.target.iterdir()))
        self.recycle.assert_not_called()

    def test_target_free_space_and_parent_identity(self):
        with patch.object(actions.shutil, 'disk_usage', return_value=SimpleNamespace(free=1)):
            with self.assertRaises(ValueError):
                actions.preview([self.new], self.target)
        plan = actions.preview([self.new], self.target)
        self.target.rename(self.root / 'old')
        self.target.mkdir()
        self.assertTrue(actions.execute(plan, str).errors)
        self.assertFalse(plan.target.exists())
        self.recycle.assert_not_called()

    def test_verification_failure_keeps_all_originals(self):
        plan = actions.preview([self.old, self.new], self.target)
        original = actions._digests

        def check(path):
            return {} if path == plan.files[1].target else original(path)

        with patch.object(actions, '_digests', check):
            result = actions.execute(plan, str)
        self.assertIn('SHA-256', result.errors[0])
        self.assertEqual(result.completed, 0)
        self.recycle.assert_not_called()

    def test_recheck_both_sides_before_retirement(self):
        for mutate_copy in (True, False):
            plan = actions.preview([self.old], self.target)

            def change(message):
                if message.startswith('移入'):
                    p = plan.files[0].target if mutate_copy else self.old
                    p.write_bytes(b'changed')

            self.assertTrue(actions.execute(plan, change).errors)
        self.recycle.assert_not_called()

    def test_cancellation_reports_partial_batch_and_never_falls_back(self):
        self.recycle.side_effect = [None, OSError('回收站无法使用')]
        result = actions.execute(actions.preview([self.old, self.new], self.target), str)
        self.assertEqual(result.completed_paths, [self.old])
        self.assertIn(self.new.name, result.errors[0])
        self.assertTrue(self.new.exists())
        self.assertTrue(result.target.is_dir())

    def test_shell_sink_vetoes_nonrecycling_or_mismatched_operation(self):
        item = actions.preview([self.old]).files[0]
        sink = actions._RecycleSink(item)
        self.assertLess(sink.before(None, 0x202, None), 0)
        with patch.object(actions, '_shell_path', return_value=self.new):
            self.assertLess(sink.before(None, 0x282, 1), 0)
        with patch.object(actions, '_shell_path', return_value=self.old):
            self.assertEqual(sink.before(None, 0x282, 1), 0)
            self.assertLess(sink.before(None, 0x282, 1), 0)
        self.assertLess(sink.after(None, 0x282, 1, 0, None), 0)
        self.assertFalse(sink.recycled)
        self.assertEqual(sink.after(None, 0x282, 1, 0, 2), 0)
        self.assertTrue(sink.recycled)
