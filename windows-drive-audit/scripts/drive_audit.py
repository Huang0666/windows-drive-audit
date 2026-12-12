"""Command-line entry point and offline report writer."""

import argparse
import base64
import csv
from datetime import datetime
import gzip
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import zipfile
import zlib

from rules import csv_literal


VERSION = '1.3.0'
CSV_COLUMNS = ['完整路径', '所属软件或用途', '归属依据', '处理建议', '具体说明', '读取状态',
               '仅本层计入字节', '含子目录计入字节', '含子目录按路径字节', '可见文件数',
               '读取有缺项目录数', '未展开链接数']


def drive_root(value):
    if not re.fullmatch(r'[A-Za-z](?::[\\/]?)?', value.strip()):
        raise argparse.ArgumentTypeError('Use a drive letter such as C: or D:.')
    return value.strip()[0].upper() + ':\\'


def windows_store_apps(root):
    from rules import relative_to_drive

    program_files = relative_to_drive(root, os.environ.get('ProgramW6432') or os.environ.get('ProgramFiles', ''))
    stores = {'windowsapps'}
    if program_files:
        stores.add((program_files + '\\WindowsApps').casefold())
    system_root = Path(os.environ.get('SystemRoot', r'C:\Windows'))
    powershell = system_root / 'System32' / 'WindowsPowerShell' / 'v1.0' / 'powershell.exe'
    if not powershell.is_file():
        return stores, {}
    command = ('[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); '
               'ConvertTo-Json -InputObject @(Get-AppxPackage -ErrorAction Stop | '
               'Select-Object Name,InstallLocation) -Compress')
    try:
        result = subprocess.run([str(powershell), '-NoProfile', '-NonInteractive', '-Command', command],
                                capture_output=True, encoding='utf-8-sig', errors='replace', timeout=25,
                                check=True, creationflags=subprocess.CREATE_NO_WINDOW)
        packages = json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return stores, {}
    records = {}
    for item in packages:
        location = item.get('InstallLocation')
        if not location:
            continue
        path = relative_to_drive(root, location)
        parent, separator, _ = path.rpartition('\\')
        if separator and parent.split('\\')[-1].casefold() == 'windowsapps':
            stores.add(parent.casefold())
            records[path] = item['Name']
    return stores, records


def write_reports(directory, model):
    def csv_rows():
        for row in model['rows']:
            yield [model['root'] + row[0], *map(csv_literal, model['labels'][row[9]]), row[2], *row[3:9]]

    compressed = directory / 'directories.csv.zip'
    with zipfile.ZipFile(compressed, 'w', zipfile.ZIP_DEFLATED, compresslevel=5) as archive:
        with archive.open('directories.csv', 'w') as member, io.TextIOWrapper(
            member, encoding='utf-8-sig', errors='backslashreplace', newline=''
        ) as stream:
            writer = csv.writer(stream)
            writer.writerow(CSV_COLUMNS)
            writer.writerows(csv_rows())

    asset_root = Path(sys._MEIPASS) if getattr(sys, 'frozen', False) else Path(__file__).resolve().parent.parent
    template = (asset_root / 'assets' / 'report.html').read_text(encoding='utf-8')
    payload = json.dumps(model, ensure_ascii=True, separators=(',', ':')).encode('utf-8')
    encoded_payload = base64.b64encode(gzip.compress(payload, compresslevel=5)).decode('ascii')
    html = directory / 'index.html'
    html.write_text(template.replace('__INVENTORY_DATA__', encoded_payload), encoding='utf-8')
    return html, compressed


def main(argv=None):
    parser = argparse.ArgumentParser(description='Read-only Windows drive inventory. Outputs offline HTML and a ZIP containing CSV.')
    parser.add_argument('--drive', type=drive_root, default='C:', help='Local drive letter (default C:)')
    parser.add_argument('--output-dir', type=Path,
                        help='Base directory for reports')
    parser.add_argument('--manage', action='store_true', help='Open the storage manager instead of scanning')
    parser.add_argument('--scan-folder', type=Path, metavar='FOLDER',
                        help='Open an existing file snapshot with --manage')
    parser.add_argument('--baseline', type=Path, metavar='SCAN_FOLDER',
                        help='Compare to this scan folder instead of the last matching scan')
    parser.add_argument('--no-open', action='store_true', help='Generate reports without opening the browser')
    parser.add_argument('--version', action='version', version=VERSION)
    args = parser.parse_args(argv)
    if sys.platform != 'win32' or sys.version_info < (3, 12):
        parser.error('Windows and Python 3.12 or later are required for the source version.')

    if args.manage:
        from manager_ui import main as manage
        return manage(args.scan_folder, args.output_dir, args.drive)
    if args.scan_folder:
        parser.error('--scan-folder requires --manage')

    directory = scan_drive(args.drive, args.output_dir, args.baseline,
                           lambda note: print(note, flush=True))
    if not args.no_open:
        try:
            os.startfile(directory / 'index.html')
        except OSError:
            print('Open the HTML path above in Edge or Chrome.', file=sys.stderr)
    return 0


def scan_drive(root, output_dir=None, baseline=None, progress=print):
    """One read-only scan shared by the two desktop entry points."""

    import storage
    from win_scan import installed_programs, volume_info
    from history import SCHEMA, capture, finish, previous_scan

    root = drive_root(root)
    filesystem, serial = volume_info(root)
    identity = dict(schema=SCHEMA, root=root, filesystem=filesystem, serial=serial)
    base = (output_dir or storage.reports_path()).resolve()
    base.mkdir(parents=True, exist_ok=True)
    previous, warning = previous_scan(base, identity, baseline)
    if previous is None and not output_dir and not baseline:
        prior = storage.previous_reports()
        if prior and prior != base and prior.is_dir():
            previous, prior_warning = previous_scan(prior, identity)
            warning += prior_warning
    stamp = datetime.now().astimezone()
    progress(f'正在扫描 {root} ({filesystem}) …')
    stores, packages = windows_store_apps(root)
    programs = installed_programs(root)
    prefix = root[0] + '-' + stamp.strftime('%Y%m%d-%H%M%S') + '-'
    directory = Path(tempfile.mkdtemp(prefix=prefix, dir=base))
    rows, meta = capture(directory, identity, stamp, stores, packages, programs,
                         lambda count: progress(f'已扫描 {count:,} 个文件夹 …'))
    comparison = {'previous': None, 'note': warning}
    if previous:
        from comparison import compare, InvalidSnapshot
        progress(f"正在对比 {previous[1]['stamp']} 的记录 …")
        try:
            comparison = compare(previous, (directory, meta))
            comparison['note'] += warning
        except (InvalidSnapshot, gzip.BadGzipFile, EOFError, zlib.error) as error:
            if baseline:
                raise ValueError('所选快照损坏，未完成比较。') from error
            comparison['note'] = '上次快照损坏，已重新建立基线。'
    if comparison['previous']:
        meta['comparedTo'] = comparison['previous']['stamp']
    model = {'rows': rows, 'labels': meta['labels'], 'root': root, 'filesystem': filesystem,
             'scanFolder': str(directory),
             'storage': storage.report_locations(root, rows, base),
             'volume': meta['volume'], 'stamp': meta['stamp'], 'comparison': comparison,
             'day': stamp.date().isoformat(), 'allocated': filesystem.upper() == 'NTFS'}
    html, csv_zip = write_reports(directory, model)
    finish(directory, meta)
    progress(f'Folders: {len(rows) - 1:,} | Partial reads: {rows[0][7]:,} | Skipped links: {rows[0][8]:,}')
    progress(f'HTML: {html}\nCSV:  {csv_zip}')
    if comparison['previous']:
        progress(f"Changes: {directory / 'changes.csv.zip'}")
    else:
        progress('Baseline saved. Scan this drive again to see file changes.')
    if comparison['note']:
        progress(comparison['note'])
    return directory


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(errors='backslashreplace')
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print('Scan stopped.', file=sys.stderr)
        raise SystemExit(130) from None
    except (OSError, ValueError) as error:
        print(f'Error: {error}', file=sys.stderr)
        if getattr(sys, 'frozen', False) and len(sys.argv) == 1 and sys.stdin.isatty():
            input('Press Enter to close.')
        raise SystemExit(1) from None
