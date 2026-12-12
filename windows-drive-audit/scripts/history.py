"""Local, completed-only scan snapshots. File metadata is streamed by directory."""

from datetime import datetime
import gzip
import json
import os
import sys

from rules import build_rules, classify, protect_database, relative_to_drive


SCHEMA = 1
SNAPSHOT = 'snapshot.jsonl.gz'
MARKER = 'scan.json'
GENERATED = {SNAPSHOT, MARKER, 'index.html', 'directories.csv.zip', 'changes.csv.zip'}
IDENTITY = ('schema', 'root', 'filesystem', 'serial')


def validate_meta(data):
    counts = [data[key] for key in ('directories', 'located', 'errors', 'links')]
    if (not isinstance(data['volume'], list) or len(data['volume']) != 3
            or any(type(n) is not int or n < 0 for n in counts + data['volume'])
            or not data['directories'] or not isinstance(data['labels'], list)
            or not data['labels'] or any(not isinstance(row, list) or len(row) != 4
                                         or not all(isinstance(s, str) for s in row)
                                         for row in data['labels'])):
        raise ValueError('快照统计信息无效。')


def previous_scan(base, identity, requested=None):
    """Auto-select only a completed scan for the same drive letter, volume and format."""
    candidates = [requested] if requested else base.glob(identity['root'][0] + '-*/' + MARKER)
    best = None
    warning = ''
    for path in candidates:
        folder = path if requested else path.parent
        try:
            data = json.loads((folder / MARKER).read_text(encoding='utf-8'))
            if any(data[key] != identity[key] for key in IDENTITY):
                if requested:
                    raise ValueError('所选基线的盘符、卷序列号、文件系统或快照版本不匹配。')
                continue
            date = datetime.fromisoformat(data['stamp']).timestamp()
            validate_meta(data)
            if not (folder / SNAPSHOT).is_file():
                raise ValueError('缺少可用的文件快照。')
            if best is None or date > best[0]:
                best = date, folder, data
        except (OSError, KeyError, TypeError, ValueError, OverflowError) as error:
            if requested:
                raise ValueError(f'无法使用所选基线。{error}') from error
            warning = '发现不完整的历史记录，已跳过。'
    return (best[1:] if best else None), warning


def capture(directory, identity, stamp, stores, packages, programs, progress):
    from win_scan import scan
    from locations import hub_path, downloads_path, visuals_path
    from rules import PROFILE_RULES

    root = identity['root']
    rules = build_rules(root, programs, packages, stores)
    for path, suffix in ((hub_path(), r'.cache\huggingface\hub'), (visuals_path(), r'.codex\visualizations')):
        relative = relative_to_drive(root, str(path)).casefold()
        if relative:
            owner, decision, reason = PROFILE_RULES[suffix]
            rules.setdefault(relative, (owner, '当前用户存储位置', decision, reason))
    downloads = relative_to_drive(root, str(downloads_path())).casefold()
    if downloads:
        rules.setdefault(downloads, ('个人下载', 'Windows 下载位置', '备份后处理', '先核对来源和备份，保留仍需使用的资料。'))
    profile = relative_to_drive(root, os.environ.get('USERPROFILE', '')).casefold()
    labels, label_ids, indexes = [], {}, []
    # Exclude only our generated artifacts from file changes. Keep the full inventory.
    reports = {relative_to_drive(root, str(path.parent)).casefold()
               for path in directory.parent.glob(root[0] + '-*/' + MARKER)}
    reports.add(relative_to_drive(root, str(directory)).casefold())
    reports.discard('')
    extract = relative_to_drive(root, sys._MEIPASS).casefold() if getattr(sys, 'frozen', False) else ''

    def record(row, files):
        parent = labels[indexes[row[1]]] if row[1] >= 0 else rules['']
        label = classify(row, parent, rules, profile)
        if files:
            label = protect_database(label, (item[0] for item in files))
        if label not in label_ids:
            label_ids[label] = len(labels)
            labels.append(label)
        index = label_ids[label]
        row.append(index)
        indexes.append(index)
        path = row[0].casefold()
        if path in reports:
            files = [item for item in files if item[0].casefold() not in GENERATED]
        if extract and (path == extract or path.startswith(extract + '\\')):
            files = []
        entry = [row[0], row[2] != '已读取', index, files]
        snapshot.write(json.dumps(entry, separators=(',', ':')) + '\n')

    with gzip.open(directory / SNAPSHOT, 'wt', encoding='ascii', compresslevel=3, newline='\n') as snapshot:
        rows, usage = scan(root, identity['filesystem'], stores, packages, progress, record)
    if rows[0][2] != '已读取':
        raise ValueError('根目录读取不完整，未保存为可比较的基线。')
    meta = dict(identity, stamp=stamp.isoformat(), volume=list(usage), located=rows[0][4],
                errors=rows[0][7], links=rows[0][8], labels=labels, directories=len(rows))
    return rows, meta


def finish(directory, meta):
    # Only expose a scan for future comparisons after every output has been written.
    pending = directory / 'scan.json.tmp'
    pending.write_text(json.dumps(meta, separators=(',', ':')), encoding='ascii')
    pending.replace(directory / MARKER)
