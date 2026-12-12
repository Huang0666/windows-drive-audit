"""Compare metadata snapshots in tree order, with bounded HTML previews."""

import csv
from contextlib import contextmanager
import gzip
import heapq
import io
import json
import shutil
import tempfile
import zipfile

from history import SNAPSHOT
from purpose import describe_file
from rules import csv_literal


KINDS = {'added': '新增', 'grown': '变大', 'shrunk': '变小', 'removed': '已消失',
         'moved': '疑似移动或改名', 'uncertain': '待核实'}
LIMIT = 2000
MAX_PENDING = 250000


class InvalidSnapshot(ValueError):
    pass


def folder_key(path):
    if not path:
        return ()
    parts = path.split('\\')
    first = parts[0].casefold()
    return first == 'windows', first, *parts


def records(source):
    directory, meta = source
    last, count = None, 0
    with gzip.open(directory / SNAPSHOT, 'rt', encoding='ascii') as stream:
        try:
            for line in stream:
                path, partial, label, files = json.loads(line)
                key = folder_key(path)
                if (last is None and key) or (last is not None and key <= last):
                    raise InvalidSnapshot('Unexpected folder order')
                if (not isinstance(partial, bool) or type(label) is not int
                        or not 0 <= label < len(meta['labels']) or not isinstance(files, list)):
                    raise InvalidSnapshot('Invalid folder record')
                mapping = {}
                for name, size, identifier, created in files:
                    if (not isinstance(name, str) or not name or type(size) is not int or size < 0
                            or type(identifier) is not int or type(created) is not int):
                        raise InvalidSnapshot('Invalid file record')
                    mapping[name] = (size, identifier, created)
                if len(mapping) != len(files):
                    raise InvalidSnapshot('Duplicate path')
                yield key, path, partial, label, mapping
                count += 1
                last = key
            if not count or count != meta['directories']:
                raise InvalidSnapshot('Incomplete inventory')
        except (ValueError, AttributeError, TypeError, KeyError, IndexError) as error:
            raise InvalidSnapshot('Invalid snapshot data') from error


def paired_folders(previous, current):
    before, after = records(previous), records(current)
    old, new = next(before, None), next(after, None)
    while old or new:
        if new is None or (old and old[0] < new[0]):
            yield old, None
            old = next(before, None)
        elif old is None or new[0] < old[0]:
            yield None, new
            new = next(after, None)
        else:
            yield old, new
            old, new = next(before, None), next(after, None)


def missing_under_partial(path, blocked):
    while path:
        path = path.rpartition('\\')[0]
        if path in blocked:
            return True
    return False


def keep_largest(heap, weight, order, row):
    entry = weight, -order, row
    if len(heap) < LIMIT:
        heapq.heappush(heap, entry)
    elif heap[0] < entry:
        heapq.heapreplace(heap, entry)


def preview(heap):
    return [row for _, _, row in sorted(heap, reverse=True)]


@contextmanager
def changes_archive(directory):
    # Never publish partial results if either snapshot is truncated or damaged.
    pending = directory / 'changes.csv.zip.tmp'
    stream = pending.open('xb')
    try:
        with stream, zipfile.ZipFile(stream, 'w', zipfile.ZIP_DEFLATED, compresslevel=5) as archive:
            yield archive
        pending.replace(directory / 'changes.csv.zip')
    except BaseException:
        pending.unlink(missing_ok=True)
        raise


def compare(previous, current):
    directory, meta = current
    old_meta = previous[1]
    labels = meta['labels'] + old_meta['labels']
    stats = {kind: [0, 0] for kind in KINDS}
    samples = {kind: [] for kind in KINDS}
    advice, advice_ids = [], {}
    folders, pending, blocked = [], {}, set()
    folder_count = 0
    overflow = False
    root = meta['root']

    def emit(kind, path, before, after, label, original=''):
        change = None if kind == 'uncertain' else (after or 0) - (before or 0)
        stats[kind][0] += 1
        stats[kind][1] += change or 0
        details = describe_file(kind, path, labels[label], original)
        if details not in advice_ids:
            advice_ids[details] = len(advice)
            advice.append(details)
        row = [kind, path, before, after, label, original, advice_ids[details]]
        weight = max(before or 0, after or 0) if kind in ('uncertain', 'moved') else abs(change)
        keep_largest(samples[kind], weight, stats[kind][0], row)
        owner, basis = labels[label][:2]
        purpose, decision, reason, action, evidence = details
        writer.writerow([KINDS[kind], root + path, root + original if original else '',
                         before, after, change,
                         *map(csv_literal, [owner, basis, decision, action, purpose, reason, evidence])])

    def unmatched(kind, path, info, label, partial):
        nonlocal overflow
        size, identifier, created = info
        event = (kind, path, size if kind == 'removed' else None, size if kind == 'added' else None, label)
        if partial:
            emit('uncertain', *event[1:])
        elif not identifier or not created:
            emit(*event)
        else:
            # Only infer a move from a single unmatched pair with a stable NTFS identity.
            key = (identifier, created)
            if key in pending:
                group = pending[key]
                if len(group) == 1 and group[0][0] != kind:
                    group.append(event)
                else:
                    for candidate in group:
                        emit('uncertain', *candidate[1:])
                    group.clear()
                    emit('uncertain', *event[1:])
            elif len(pending) < MAX_PENDING:
                pending[key] = [event]
            else:
                overflow = True
                emit('uncertain', *event[1:])

    with changes_archive(directory) as archive:
        files = io.TextIOWrapper(archive.open('files.csv', 'w', force_zip64=True),
                                 encoding='utf-8-sig', errors='backslashreplace', newline='')
        # ZIP permits a single member to be written at a time.
        with tempfile.SpooledTemporaryFile(max_size=2**20, dir=directory) as buffer, io.TextIOWrapper(
            buffer, encoding='utf-8-sig', errors='backslashreplace', newline=''
        ) as folder_csv, files:
            writer = csv.writer(files)
            writer.writerow(['变化', '完整路径', '移动前路径', '上次逻辑字节', '本次逻辑字节', '变化字节',
                             '所在目录归属', '归属依据', '能否删除', '建议操作', '文件用途', '判断理由', '判断依据'])
            folder_writer = csv.writer(folder_csv)
            folder_writer.writerow(['目录路径', '上次仅本层逻辑字节', '本次仅本层逻辑字节', '变化字节',
                                    '所在目录归属', '归属依据', '处理建议', '具体说明'])
            for old, new in paired_folders(previous, current):
                _, path, _, label, _ = new or old
                if not new:
                    label += len(meta['labels'])
                partial = bool((old and old[2]) or (new and new[2]))
                if partial:
                    blocked.add(path)
                elif not (old and new):
                    partial = missing_under_partial(path, blocked)
                a, b = old[4] if old else {}, new[4] if new else {}
                if not a and not b:
                    continue
                prefix = path + '\\' if path else ''
                before = after = 0
                for name, info in a.items():
                    before += info[0]
                    if name not in b:
                        unmatched('removed', prefix + name, info, label, partial)
                    elif info[0] != b[name][0]:
                        current_size = b[name][0]
                        kind = 'grown' if info[0] < current_size else 'shrunk'
                        emit('uncertain' if partial else kind, prefix + name, info[0], current_size, label)
                for name, info in b.items():
                    after += info[0]
                    if name not in a:
                        unmatched('added', prefix + name, info, label, partial)
                if not partial and before != after:
                    folder_count += 1
                    delta = after - before
                    sizes = (before if old else None, after if new else None)
                    keep_largest(folders, abs(delta), folder_count, [path, *sizes, label])
                    folder_advice = labels[label] if new else [*labels[label][:2], '无需处理', '本次未见该目录。']
                    folder_writer.writerow([root + path, *sizes, delta, *map(csv_literal, folder_advice)])
            for group in pending.values():
                if len(group) == 1:
                    emit(*group[0])
                elif len(group) == 2:
                    removed, added = sorted(group, key=lambda item: item[0] == 'added')
                    emit('moved', added[1], removed[2], added[3], added[4], removed[1])
            files.close()
            folder_csv.flush()
            buffer.seek(0)
            with archive.open('folders.csv', 'w', force_zip64=True) as member:
                shutil.copyfileobj(buffer, member)
    note = '未配对的文件标识过多，超出部分已列为待核实。' if overflow else ''
    return {
        'previous': {key: old_meta[key] for key in ('stamp', 'volume', 'located', 'errors', 'links')},
        'note': note, 'labels': labels, 'stats': stats, 'advice': advice,
        'files': [row for heap in samples.values() for row in preview(heap)],
        'folders': preview(folders), 'folderCount': folder_count,
    }
