"""Browse a local snapshot, with an optional change overlay and a disposable index."""

import csv
from dataclasses import dataclass
from datetime import datetime
import io
import json
import os
from pathlib import Path, PureWindowsPath
import re
import sqlite3
from threading import RLock
import zipfile
import zlib

from comparison import InvalidSnapshot, KINDS, records
from history import MARKER, SCHEMA, SNAPSHOT, validate_meta
from purpose import describe_file


@dataclass(frozen=True)
class FileRow:
    path: Path
    size: int
    identifier: int
    created: int
    serial: int
    kind: str
    owner: str
    purpose: str
    decision: str
    reason: str
    action: str
    evidence: str
    before: int | None


def _metadata(folder):
    try:
        meta = json.loads((folder / MARKER).read_text(encoding='utf-8'))
        validate_meta(meta)
        if (type(meta['schema']) is not int or meta['schema'] != SCHEMA
                or not re.fullmatch(r'[A-Za-z]:\\', meta['root'])
                or not isinstance(meta['filesystem'], str) or not meta['filesystem'].strip()
                or type(meta['serial']) is not int or not 0 <= meta['serial'] < 2**32
                or not (folder / SNAPSHOT).is_file()):
            raise ValueError
        stamp = datetime.fromisoformat(meta['stamp']).timestamp()
    except (KeyError, TypeError, ValueError, OverflowError, OSError) as error:
        raise ValueError('请选择包含完整 scan.json 和 snapshot.jsonl.gz 的扫描目录。') from error
    return stamp, meta


def discover(bases):
    """Accept both a report base and a single scan, including renamed folders."""
    found = {}
    for base in bases:
        try:
            base = Path(base).absolute()
            for marker in (base / MARKER, *base.glob('*/' + MARKER)):
                if marker.parent not in found:
                    try:
                        found[marker.parent] = _metadata(marker.parent)[0]
                    except ValueError:
                        continue
        except OSError:
            continue
    return sorted(found, key=found.get, reverse=True)


# A report can be supplied by another person. Never use a CSV path to construct
# a FileRow. Only a literal, relative Windows path in this snapshot qualifies.
_UNSAFE = re.compile(r'[:/\0]|(?:^|\\)\.{0,2}(?:\\|$)')
_SPECIAL = re.compile(r'[<>|"?*\x01-\x1f\ud800-\udfff]|[. ](?:\\|$)|'
                      r'(?:^|\\)(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³]) *(?:\.|\\|$)', re.I)
_KIND = {display: key for key, display in KINDS.items()}
_MODES = {'all': '1', 'added': "kind='added'", 'grown': "kind='grown'",
          'existing': "(kind IS NULL OR kind IN ('grown','shrunk'))"}
_INT_MAX = (1 << 63) - 1


def _changes(folder, root, progress):
    with zipfile.ZipFile(folder / 'changes.csv.zip') as archive, io.TextIOWrapper(
            archive.open('files.csv'), encoding='utf-8-sig', newline='') as stream:
        reader = csv.reader(stream)
        header = next(reader, [])
        if header[:5] != ['变化', '完整路径', '移动前路径', '上次逻辑字节', '本次逻辑字节']:
            raise ValueError('无法识别文件变化清单。')
        for index, row in enumerate(reader):
            if index % 20000 == 0:
                progress(f'正在读取文件变化，已读 {index:,} 条')
            if len(row) < 5 or row[0] not in _KIND or not row[1].startswith(root):
                raise ValueError('文件变化记录无效。')
            kind = _KIND[row[0]]
            if kind == 'removed' or (kind == 'uncertain' and not row[4]):
                continue
            parent, _, name = row[1][len(root):].rpartition('\\')
            before = int(row[3]) if row[3] else None
            after = int(row[4])
            if (not 0 <= after <= _INT_MAX or (before is not None and not 0 <= before <= _INT_MAX)
                    or (kind == 'added' and before is not None)
                    or (kind == 'grown' and (before is None or before >= after))
                    or (kind == 'shrunk' and (before is None or before <= after))):
                raise ValueError('文件变化大小无效。')
            yield parent, name, kind, before, after


class Catalog:
    """Index one completed snapshot. SQLite owns and deletes its private temp DB."""

    def __init__(self, folder, progress=print):
        self.folder = Path(folder)
        _, self.meta = _metadata(self.folder)
        self.has_changes = (self.folder / 'changes.csv.zip').is_file()
        self.skipped = 0
        self._lock = RLock()
        self._search = None
        self._db = sqlite3.connect('', check_same_thread=False)
        try:
            self._build(progress)
        except BaseException:
            self.close()
            raise

    def close(self):
        with self._lock:
            self._db.close()

    def _build(self, progress):
        db = self._db
        # Disposable tables only. Never attach, write to or execute a report as SQL.
        db.executescript('''
            PRAGMA cache_size=-8192;
            PRAGMA temp_store=FILE;
            PRAGMA journal_mode=OFF;
            CREATE TABLE folders(id INTEGER PRIMARY KEY, prefix TEXT, label INTEGER, partial INTEGER);
            CREATE TABLE files(folder INTEGER, name TEXT, size INTEGER, identifier INTEGER,
                               created INTEGER, kind TEXT, prior INTEGER);
            CREATE TABLE delta(parent TEXT, name TEXT, kind TEXT, prior INTEGER, size INTEGER,
                               PRIMARY KEY(parent, name)) WITHOUT ROWID;
        ''')
        if self.has_changes:
            try:
                db.executemany('INSERT INTO delta VALUES(?,?,?,?,?)',
                               _changes(self.folder, self.meta['root'], progress))
            except (zipfile.BadZipFile, csv.Error, KeyError, sqlite3.IntegrityError,
                    EOFError, zlib.error) as error:
                raise ValueError('无法读取 changes.csv.zip 中的文件变化清单。') from error

        progress('正在索引本次扫描的全部文件…')
        self.count = 0
        try:
            source = records((self.folder, self.meta))
            for index, (_, parent, partial, label, mapping) in enumerate(source):
                if index % 10000 == 0:
                    progress(f'已读 {index:,} / {self.meta["directories"]:,} 个目录，{self.count:,} 个文件')
                if parent and _UNSAFE.search(parent):
                    raise InvalidSnapshot('快照中存在不安全的目录路径。')
                if not mapping:
                    continue
                if _SPECIAL.search(parent):
                    self.skipped += len(mapping)
                    continue
                prefix = parent + '\\' if parent else ''
                db.execute('INSERT INTO folders VALUES(?,?,?,?)', (index, prefix, label, partial))
                delta = {}
                if self.has_changes:
                    delta = {name: (kind, prior, size) for name, kind, prior, size in db.execute(
                        'SELECT name,kind,prior,size FROM delta WHERE parent=?', (parent,))}
                db.executemany('INSERT INTO files VALUES(?,?,?,?,?,?,?)',
                               self._entries(index, mapping, delta, progress))
        except (EOFError, zlib.error) as error:
            raise InvalidSnapshot('文件快照不完整，请重新扫描。') from error

        progress(f'正在按大小排序，共 {self.count:,} 个文件…')
        db.execute('DROP TABLE delta')
        db.execute('CREATE INDEX largest ON files(size DESC)')
        self.counts = {'all': self.count}
        for mode in ('added', 'grown'):
            clause = _MODES[mode]
            db.execute(f'CREATE INDEX {mode} ON files(size DESC) WHERE {clause}')
            self.counts[mode] = db.execute('SELECT COUNT(*) FROM files WHERE ' + clause).fetchone()[0]
        self.counts['existing'] = db.execute('SELECT COUNT(*) FROM files WHERE ' + _MODES['existing']).fetchone()[0]
        db.commit()
        progress(f'已载入 {self.count:,} 个文件。')

    def _entries(self, index, mapping, delta, progress):
        for name, (size, identifier, created) in mapping.items():
            if '\\' in name or _UNSAFE.search(name):
                raise InvalidSnapshot('快照中存在不安全的文件名。')
            if _SPECIAL.search(name):
                self.skipped += 1
                continue
            if size > _INT_MAX or not 0 <= identifier < 2**64 or not -2**63 <= created <= _INT_MAX:
                raise InvalidSnapshot('快照文件元数据超出范围。')
            # NTFS has unsigned file IDs. SQLite uses signed 64-bit integers.
            if identifier > _INT_MAX:
                identifier -= 2**64
            kind, before, expected = delta.get(name, (None, None, size))
            if expected != size:
                raise InvalidSnapshot('变化清单与文件快照的大小不符，请检查两份文件是否来自同一次扫描。')
            self.count += 1
            if self.count % 50000 == 0:
                progress(f'正在建立索引，已读 {self.count:,} 个文件')
            yield index, name, size, identifier, created, kind, before

    def _matches(self, query):
        # Cache one list of matching row IDs. Paging and toggling size or mode
        # filters on that search must not rescan a million paths.
        db = self._db
        if query != self._search:
            self._search = None
            db.execute('DROP TABLE IF EXISTS matches')
            db.execute('CREATE TABLE matches(id INTEGER PRIMARY KEY, size INTEGER, kind TEXT)')
            owners = [label[0].casefold() for label in self.meta['labels']]
            root = self.meta['root'].casefold()

            def includes(prefix, name, label):
                return query in owners[label] or query in root + (prefix + name).casefold()

            db.create_function('includes', 3, includes)
            db.execute('''INSERT INTO matches SELECT files.rowid,size,kind FROM files
                          JOIN folders ON folder=folders.id WHERE includes(prefix,name,label)''')
            db.execute('CREATE INDEX matches_largest ON matches(size DESC)')
            db.commit()
            self._search = query
        return 'matches'

    def page(self, mode='all', query='', minimum=0, offset=0, limit=100):
        if (mode not in _MODES or not isinstance(query, str)
                or any(type(n) is not int or not 0 <= n <= _INT_MAX for n in (minimum, offset, limit))
                or not 1 <= limit <= 5000):
            raise ValueError('文件筛选或分页参数无效。')
        query = query.strip().replace('/', '\\').casefold()
        with self._lock:
            table = self._matches(query) if query else 'files'
            where = _MODES[mode] + ' AND size>=?'
            total = self.counts[mode]
            if query or minimum:
                total = self._db.execute(f'SELECT COUNT(*) FROM {table} WHERE {where}', (minimum,)).fetchone()[0]
            rows = self._db.execute(f'''
                SELECT prefix || name, f.size, identifier, created, f.kind, prior, label, partial
                FROM (SELECT rowid AS fid FROM {table} WHERE {where}
                      ORDER BY size DESC, rowid LIMIT ? OFFSET ?) AS page
                JOIN files AS f ON page.fid=f.rowid JOIN folders ON folder=folders.id
                ORDER BY f.size DESC, f.rowid''', (minimum, limit, offset))
            result = [self._row(*row) for row in rows]
        return total, result

    def _row(self, relative, size, identifier, created, kind, before, label_id, partial):
        label = self.meta['labels'][label_id]
        if not kind:
            kind = 'unchanged' if self.has_changes else 'current'
            before = size if self.has_changes else None
        details = describe_file('uncertain' if partial else kind, relative, label)
        windows_path = Path if os.name == 'nt' else PureWindowsPath
        path = windows_path(self.meta['root'] + relative)
        return FileRow(path, size, identifier % 2**64, created, self.meta['serial'],
                       kind, label[0], *details, before)
