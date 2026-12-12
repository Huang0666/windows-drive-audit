"""Run with python -B -m unittest discover -s tests. No drive access required."""

import csv
import gzip
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'windows-drive-audit' / 'scripts'))
from comparison import compare, InvalidSnapshot
from history import finish, previous_scan, SNAPSHOT, SCHEMA
from rules import SYSTEM, KEEP, protect_database


IDENTITY = dict(schema=SCHEMA, root='Z:\\', filesystem='NTFS', serial=42)
ROOT = ['', False, 0, []]


class ComparisonTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)

    def snapshot(self, day, rows, **values):
        folder = self.base / f'Z-day-{day}'
        folder.mkdir()
        metadata = dict(IDENTITY, stamp=f'2026-01-{day:02d}T10:00:00+08:00',
                        directories=len(rows), labels=[['=label', '规则', '保留', '说明']],
                        volume=[1000, 600, 400], errors=0, links=0, located=500)
        metadata.update(values)
        with gzip.open(folder / SNAPSHOT, 'wt', encoding='ascii') as stream:
            for row in rows:
                stream.write(json.dumps(row) + '\n')
        finish(folder, metadata)
        return folder, metadata

    def csv_rows(self, target, name):
        with zipfile.ZipFile(target[0] / 'changes.csv.zip') as archive:
            return list(csv.reader(io.StringIO(archive.read(name).decode('utf-8-sig'))))[1:]

    def test_metadata_selection_and_manual_override(self):
        a = self.snapshot(1, [ROOT])
        b = self.snapshot(2, [ROOT])
        other = self.snapshot(3, [ROOT], serial=70)
        self.snapshot(4, [ROOT], filesystem='exFAT')
        self.snapshot(5, [ROOT], root='D:\\')
        self.snapshot(6, [ROOT], schema=0)
        self.snapshot(7, [ROOT], located=None)
        (self.base / 'Z-interrupted').mkdir()
        self.assertEqual(previous_scan(self.base, IDENTITY)[0], b)
        self.assertEqual(previous_scan(self.base, IDENTITY, a[0])[0], a)
        with self.assertRaises(ValueError):
            previous_scan(self.base, IDENTITY, other[0])

    def test_net_change_and_export(self):
        a = self.snapshot(1, [['', False, 0, [['log', 1, 7, 1], ['old', 13, 1, 1],
                                               ['smaller', 9, 4, 1], ['中文', 12, 2, 1]]]])
        b = self.snapshot(2, [['', False, 0, [['log', 7, 7, 1], ['空文件', 0, 8, 1],
                                               ['smaller', 5, 4, 1], ['new', 1, 1, 2]]],
                              ['dir', False, 0, [['x, y', 12, 2, 1]]]])
        result = compare(a, b)
        self.assertEqual(result['stats'], dict(added=[2, 1], grown=[1, 6], shrunk=[1, -4],
                                               removed=[1, -13], moved=[1, 0], uncertain=[0, 0]))
        self.assertIn(['moved', 'dir\\x, y', 12, 12, 0, '中文'], [item[:6] for item in result['files']])
        self.assertTrue(all(len(result['advice'][item[6]]) == 5 for item in result['files']))
        files = self.csv_rows(b, 'files.csv')
        self.assertEqual(len(files), 6)
        self.assertTrue(all(len(row) == 13 and all(row[8:]) for row in files))
        self.assertEqual(sum(int(row[5]) for row in files), -10)
        self.assertEqual(sum(int(row[3]) for row in self.csv_rows(b, 'folders.csv')), -10)
        self.assertTrue(all(row[6] == "'=label" for row in files))

    def test_coverage_changes_in_both_directions(self):
        a = self.snapshot(1, [ROOT, ['A', False, 0, []],
                              ['A\\deep', False, 0, [['lost', 10, 1, 1]]],
                              ['B', True, 0, []]])
        b = self.snapshot(2, [ROOT, ['A', True, 0, []], ['B', False, 0, []],
                              ['B\\deep', False, 0, [['found', 15, 2, 1]]]])
        diff = compare(a, b)
        self.assertEqual(diff['stats']['uncertain'], [2, 0])
        self.assertEqual(diff['folders'], [])
        self.assertTrue(all(row[0] == 'uncertain' for row in diff['files']))

    def test_unchanged_and_limited_preview(self):
        a = self.snapshot(1, [ROOT])
        b = self.snapshot(2, [ROOT])
        self.assertFalse(compare(a, b)['files'])
        c = self.snapshot(3, [['', False, 0, [[str(i), i, 0, 0] for i in range(100)]]])
        with patch('comparison.LIMIT', 2):
            diff = compare(b, c)
        self.assertEqual([row[3] for row in diff['files']], [99, 98])
        self.assertEqual(len(self.csv_rows(c, 'files.csv')), 100)
        self.assertEqual(diff['stats']['added'], [100, 4950])

    def test_ambiguous_links(self):
        a = self.snapshot(1, [['', False, 0, [['alias', 12, 9, 2], ['original', 12, 9, 2]]]])
        b = self.snapshot(2, [['', False, 0, [['target', 12, 9, 2]]]])
        self.assertEqual(compare(a, b)['stats']['uncertain'], [3, 0])

    def test_local_database_inside_temp(self):
        temp = ('临时文件', '目录', SYSTEM, '在系统设置中检查')
        self.assertEqual(protect_database(temp, ['ibdata1']), temp)
        self.assertEqual(protect_database(temp, ['IBDATA1', 'ib_logfile0'])[2], KEEP)

    def test_bad_snapshot_has_no_partial_export(self):
        good = self.snapshot(1, [ROOT])
        for day, invalid in enumerate(([ROOT, ROOT], [['', False, 0, [['bad', None, 1, 1]]]], []), 2):
            bad = self.snapshot(day, invalid)
            with self.assertRaises(InvalidSnapshot):
                compare(bad, good)
            self.assertFalse(list(good[0].glob('changes*')))
