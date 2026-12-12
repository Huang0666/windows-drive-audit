"""Opt-in operations on ordinary local files. Only the Windows Shell can retire a source."""

import ctypes as ct
from ctypes import wintypes as wt
from dataclasses import dataclass, field
from datetime import datetime
import hashlib
import os
from pathlib import Path
import re
import shutil
import stat
import uuid

from locations import codex_home, hub_path
from purpose import DATABASE
from storage import _plain_dir, _reserved
from win_scan import (INVALID_HANDLE, close_dir, drive_type, installed_programs, kernel, open_dir,
                      query_dir, volume_info)


@dataclass(frozen=True)
class File:
    source: Path
    target: Path | None
    size: int
    serial: int
    identifier: int
    created: int
    modified: int
    changed: int


@dataclass(frozen=True)
class Plan:
    files: tuple[File, ...]
    target: Path | None
    size: int
    parent_id: tuple | None


@dataclass
class Result:
    target: Path | None
    errors: list[str] = field(default_factory=list)
    completed_paths: list[Path] = field(default_factory=list)

    @property
    def completed(self):
        return len(self.completed_paths)


_SYSTEM = {'windows', 'windows.old', 'system volume information', '$recycle.bin', 'recycler',
           'recovery', 'boot', 'efi', '$winreagent', '$sysreset', '$windows.~bt', '$windows.~ws',
           'config.msi', 'perflogs', 'inetpub', 'programdata', 'program files',
           'program files (x86)', 'windowsapps', 'wpsystem', 'msixvc', 'system32'}
_PRIVATE = {'.git', '.svn', '.hg', '.ssh', '.aws', '.azure', '.gnupg', '.kube', '.docker',
            '.codex', '.config', '.vscode', '.cursor', '.gradle', '.m2', '.cache',
            'package cache', 'node_modules', 'indexeddb', 'local storage', 'user data',
            'session storage', 'xwechat_files', 'wechat files', 'tencent files'}
_NAMES = {'ntuser.dat', 'bootmgr', 'boot.ini', 'bcd', 'autorun.inf', 'desktop.ini',
          'cookies', 'login data', 'preferences', 'bookmarks', 'history', 'web data',
          'auth.json', 'credentials', 'credentials.json', 'token', 'stored_tokens', '.netrc',
          '.npmrc', '.env', '.git-credentials', 'id_rsa', 'id_ed25519', 'id_dsa', 'id_ecdsa',
          'scan.json', 'snapshot.jsonl.gz'}
_SUFFIXES = ('.sys', '.dll', '.drv', '.ocx', '.efi', '.lnk', '.url', '.library-ms',
             '.pem', '.pfx', '.p12', '.key', '.kdbx', '.ppk',
             '.db', '.db3', '.mdb', '.accdb', '.sqlite', '.sqlite3', '-wal', '-shm', '-journal',
             '.mdf', '.ndf', '.ldf', '.vhd', '.vhdx', '.vdi', '.vmdk',
             '.lock', '.lck', '.crdownload', '.part', '.download', '.incomplete', '.partial')
_UNSAFE = (stat.FILE_ATTRIBUTE_ENCRYPTED | stat.FILE_ATTRIBUTE_REPARSE_POINT |
           stat.FILE_ATTRIBUTE_SYSTEM | stat.FILE_ATTRIBUTE_OFFLINE | stat.FILE_ATTRIBUTE_READONLY |
           stat.FILE_ATTRIBUTE_DEVICE | 0x40000 | 0x400000)  # recall on open / data access


def _location(path, programs, directory=False):
    """Recompute protection from local evidence, never trust a report's advice for access."""
    if (not path.is_absolute() or not re.fullmatch('[a-zA-Z]:', path.drive)
            or (not directory and not path.name)
            or any(p in ('.', '..') or p.endswith((' ', '.')) or _reserved(p)
                   or any(c in '<>:"|?*' or ord(c) < 32 for c in p) for p in path.parts[1:])):
        raise ValueError(f'仅支持本机普通文件和真实目录，路径无效。{path}')
    if drive_type(path.anchor) != 3:
        raise ValueError('仅支持本机固定 NTFS 盘。')
    filesystem, serial = volume_info(path.anchor)
    if filesystem.upper() != 'NTFS':
        raise ValueError('仅支持本机固定 NTFS 盘。')
    parent = path if directory else path.parent
    parent_id = _plain_dir(parent)
    if path.anchor not in programs:
        programs[path.anchor] = installed_programs(path.anchor)
    folders = [p.casefold() for p in parent.parts[1:]]
    installed = programs[path.anchor]
    protected = [codex_home(), hub_path()]
    protected.extend(Path(os.environ[k]) for k in ('SystemRoot', 'ProgramData', 'ProgramFiles',
                                                  'ProgramFiles(x86)') if os.environ.get(k))
    if ((folders and folders[0] in _SYSTEM) or _PRIVATE.intersection(folders)
            or any(parent.is_relative_to(p) for p in protected)
            or any('\\'.join(folders[:n]) in installed for n in range(1, len(folders) + 1))
            or any(p.startswith(('models--', 'datasets--', 'spaces--')) for p in folders)
            or ('appdata' in folders and not any(
                parent.is_relative_to(Path(os.environ[k])) for k in ('TEMP', 'TMP') if os.environ.get(k)))):
        raise ValueError(f'此目录由 Windows、应用或开发工具管理，请通过对应入口处理。{path}')
    if not directory:
        name = path.name.casefold()
        if (name in _NAMES or name.startswith(('.env.', 'ntuser.', '~$')) or name.endswith(_SUFFIXES)
                or any(re.fullmatch(pattern, name) for pattern, _ in DATABASE)):
            raise ValueError(f'系统组件、配置、凭据、数据库或在用文件不适合直接操作。{path}')
    return serial, parent_id


def _inspect(path, target=None):
    _plain_dir(path.parent)
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_file_attributes & _UNSAFE
            or info.st_nlink != 1 or path.resolve(strict=True) != path):
        raise ValueError(f'请跳过只读、系统、加密、链接、云占位或非普通文件。{path}')
    # Request exclusive read access. NTFS ChangeTime also catches writes with restored mtime.
    handle = open_dir(str(path), 0x80000000, 0, None, 3, 0x00200000, None)
    if handle == INVALID_HANDLE:
        raise ValueError(f'文件被占用或无法独占读取，请先关闭相关程序。{path}')
    try:
        data = (ct.c_longlong * 5)()  # FILE_BASIC_INFO
        if not query_dir(handle, 0, data, ct.sizeof(data)):
            raise ct.WinError(ct.get_last_error())
        if (data[0] != info.st_birthtime_ns // 100 + 116444736000000000
                or data[2] != info.st_mtime_ns // 100 + 116444736000000000):
            raise ValueError(f'文件读取期间发生变化。{path}')
        return File(path, target, info.st_size, volume_info(path.anchor)[1],
                    info.st_ino, data[0], data[2], data[3])
    finally:
        close_dir(handle)


def _plan(rows, destination, blocked=None):
    programs = {}
    parent_id = None
    if destination is not None:
        _, parent_id = _location(destination.parent, programs, True)
        if os.path.lexists(destination):
            raise ValueError(f'迁移目录已存在，不会合并或覆盖。{destination}')
    files, seen = [], set()
    for row in rows:
        manual = isinstance(row, Path)
        path = row if manual else (row.source if isinstance(row, File) else Path(row.path))
        try:
            _location(path, programs)
            if path in seen:
                raise ValueError(f'已重复选择同一文件。{path}')
            seen.add(path)
            output = destination / path.drive[0].upper() / Path(*path.parts[1:]) if destination else None
            if any(len(str(p).encode('utf-16-le')) >= 520 for p in (path, output) if p):
                raise ValueError(f'文件路径过长，无法确保 Windows 正确回收，请缩短路径。{path}')
            item = _inspect(path, output)
            if not manual:
                if (not row.identifier or not row.created or
                        (row.serial, row.identifier, row.created, row.size) !=
                        (item.serial, item.identifier, item.created, item.size)):
                    raise ValueError(f'文件与扫描时的磁盘、标识、创建时间或大小不一致，请重新扫描。{path}')
                if getattr(row, 'kind', '') in ('removed', 'uncertain'):
                    raise ValueError(f'无法确认此路径的变化，请重新扫描或手动核对文件。{path}')
        except (ValueError, OSError) as error:
            if blocked is None:
                raise
            blocked.append((path, str(error)))
            continue
        files.append(item)
    if not files:
        if blocked:
            return None
        raise ValueError('请先选择文件。')
    size = sum(f.size for f in files)
    if destination and shutil.disk_usage(destination.parent).free < size + 4096 * len(files):
        raise ValueError('目标盘剩余空间不足。')
    return Plan(tuple(files), destination, size, parent_id)


def preview(rows, target=None, *, blocked=None):
    """Inspect selected snapshot rows or manually selected Paths. This does not create files."""
    destination = None
    if target is not None:
        name = 'WindowsDriveAudit-' + datetime.now().strftime('%Y%m%d-%H%M%S-') + os.urandom(5).hex()
        destination = Path(target) / name
    return _plan(rows, destination, blocked)


class _Stream(ct.Structure):
    _fields_ = [('size', ct.c_longlong), ('name', wt.WCHAR * 296)]


def _api(lib, name, ret, *args):
    fn = getattr(lib, name)
    fn.argtypes, fn.restype = args, ret
    return fn


_first = _api(kernel, 'FindFirstStreamW', wt.HANDLE, wt.LPCWSTR, ct.c_int, ct.POINTER(_Stream), wt.DWORD)
_next = _api(kernel, 'FindNextStreamW', wt.BOOL, wt.HANDLE, ct.POINTER(_Stream))
_close = _api(kernel, 'FindClose', wt.BOOL, wt.HANDLE)
_copy_file = _api(kernel, 'CopyFileW', wt.BOOL, wt.LPCWSTR, wt.LPCWSTR, wt.BOOL)


def _digests(path):
    """Check every NTFS data stream, including a downloaded file's origin marker."""
    data = _Stream()
    handle = _first(str(path), 0, ct.byref(data), 0)
    if handle == INVALID_HANDLE:
        raise ct.WinError(ct.get_last_error())
    result = {}
    try:
        while True:
            with open(str(path) + data.name, 'rb') as stream:
                result[data.name] = hashlib.file_digest(stream, 'sha256').digest()
            if not _next(handle, ct.byref(data)):
                error = ct.get_last_error()
                if error != 38:  # ERROR_HANDLE_EOF
                    raise ct.WinError(error)
                break
    finally:
        _close(handle)
    if '::$DATA' not in result:
        raise ValueError(f'无法验证默认数据流。{path}')
    return result


def _unchanged(item):
    if _inspect(item.source, item.target) != item:
        raise ValueError(f'文件已发生变化，请重新预览。{item.source}')


def _verified_copy(plan, item):
    _unchanged(item)
    dst = item.target
    if _plain_dir(plan.target.parent) != plan.parent_id:
        raise ValueError('目标位置已经变化。')
    _plain_dir(plan.target)
    parent = plan.target
    for part in dst.relative_to(plan.target).parts[:-1]:
        parent /= part
        parent.mkdir(exist_ok=True)
        _plain_dir(parent)
    if os.path.lexists(dst) or not _copy_file(str(item.source), str(dst), True):
        raise ValueError(f'不能创建新副本，请检查空间、权限或同名文件。{dst}')
    copy = _inspect(dst)
    if (copy.size != item.size or (copy.serial, copy.identifier) == (item.serial, item.identifier)
            or _digests(item.source) != _digests(dst)):
        raise ValueError(f'副本的 SHA-256 或文件属性校验未通过。{dst}')
    _unchanged(item)
    _unchanged(copy)
    return copy


def execute(plan, progress=print):
    """Revalidate the preview. Copy and verify the whole batch before recycling any file."""
    result = Result(plan.target)
    item = None
    copies = {}
    try:
        if _plan(plan.files, plan.target) != plan:
            raise ValueError('文件或目标文件夹已经变化，请重新预览。')
        count = len(plan.files)
        if plan.target:
            plan.target.mkdir(mode=0o700)
            for index, item in enumerate(plan.files, 1):
                progress(f'复制并校验 SHA-256 · {index}/{count} · {item.source.name}')
                copies[item.source] = _verified_copy(plan, item)
        for index, item in enumerate(plan.files, 1):
            progress(f'移入回收站 · {index}/{count} · {item.source.name}')
            _unchanged(item)
            if plan.target:
                _unchanged(copies[item.source])
            _recycle(item)
            result.completed_paths.append(item.source)
    except (OSError, ValueError, RuntimeError) as error:
        result.errors.append(f'{item.source} · {error}' if item else str(error))
    return result


# IFileOperation and its per-item progress sink. Unlike SHFileOperation, the sink
# lets us veto a non-recycling deletion before Windows acts on it.
_P = ct.c_void_p
_PP = ct.POINTER(_P)
_D = wt.DWORD
_HR = ct.c_long
_ole = ct.WinDLL('ole32')
_init = _api(_ole, 'CoInitializeEx', _HR, _P, _D)
_uninit = _api(_ole, 'CoUninitialize', None)
_activate = _api(_ole, 'CoCreateInstance', _HR, _P, _P, _D, _P, _PP)
_shell_item = _api(ct.WinDLL('shell32'), 'SHCreateItemFromParsingName', _HR, wt.LPCWSTR, _P, _P, _PP)
_free = _api(_ole, 'CoTaskMemFree', None, _P)
_CLSID_OPERATION = uuid.UUID('3ad05575-8857-4850-9277-11b85bdb8e09').bytes_le
_OPERATION = uuid.UUID('947aab5f-0a5c-4c13-b4d6-4bf7836fc9f8').bytes_le
_ITEM = uuid.UUID('43826d1e-e718-42ee-bc55-a1e261c37bfe').bytes_le
_SINK = uuid.UUID('04b0f1a7-9490-44bc-96e1-4296a31252e2').bytes_le
_UNKNOWN = uuid.UUID('00000000-0000-0000-c000-000000000046').bytes_le
_ABORT = -2147467260  # E_ABORT


def _call(ptr, index, types=(), *args):
    address = ct.cast(ptr, ct.POINTER(_PP))[0][index]
    return ct.WINFUNCTYPE(_HR, _P, *types)(address)(ptr, *args)


def _check(hr):
    if hr < 0:
        raise OSError(f'Windows 回收站操作失败，错误码 0x{hr & 0xffffffff:08X}。')


def _shell_path(item):
    name = _P()
    _check(_call(item, 5, (_D, _PP), 0x80058000, ct.byref(name)))  # SIGDN_FILESYSPATH
    try:
        return Path(ct.wstring_at(name))
    finally:
        _free(name)


class _RecycleSink:
    def __init__(self, item):
        self.item = item
        self.refs = 1
        self.accepted = self.recycled = False
        self.error = ''

        def method(callback, *types):
            return ct.WINFUNCTYPE(_HR, _P, *types)(callback)

        def noop(*args):
            return 0

        # Vtable order is specified in shobjidl_core.h, IFileOperationProgressSink.
        self.methods = (
            method(self.query, _P, _PP), method(self.add), method(self.release),
            method(noop), method(noop, _HR),  # StartOperations, FinishOperations
            method(noop, _D, _P, _P), method(noop, _D, _P, _P, _HR, _P),  # Rename
            method(noop, _D, _P, _P, _P), method(noop, _D, _P, _P, _P, _HR, _P),  # Move
            method(noop, _D, _P, _P, _P), method(noop, _D, _P, _P, _P, _HR, _P),  # Copy
            method(self.before, _D, _P), method(self.after, _D, _P, _HR, _P),  # Delete
            method(noop, _D, _P, _P), method(noop, _D, _P, _P, _P, _D, _HR, _P),  # New
            method(noop, _D, _D), method(noop), method(noop), method(noop),  # Progress and timers
        )
        self.vtable = (_P * len(self.methods))(*(ct.cast(m, _P) for m in self.methods))
        self.ptr = ct.pointer(ct.cast(self.vtable, _P))

    def query(self, this, iid, out):
        if ct.string_at(iid, 16) not in (_UNKNOWN, _SINK):
            out[0] = None
            return -2147467262  # E_NOINTERFACE
        out[0] = this
        self.add(this)
        return 0

    def add(self, this):
        self.refs += 1
        return self.refs

    def release(self, this):
        self.refs -= 1
        return self.refs

    def before(self, this, flags, shell_item):
        try:
            if self.accepted or not flags & 0x80:  # TSF_DELETE_RECYCLE_IF_POSSIBLE
                raise ValueError('Windows 未确认可移入回收站，已取消操作。')
            if not shell_item or _shell_path(shell_item) != self.item.source:
                raise ValueError('Windows 识别的文件与预览不一致。')
            _unchanged(self.item)
            self.accepted = True
            return 0
        except Exception as error:  # Never let ctypes swallow a veto as a successful call.
            self.error = str(error)
            return _ABORT

    def after(self, this, flags, shell_item, hr, recycled):
        # PostDeleteItem supplies a new IShellItem only if Windows actually recycled it.
        self.recycled = bool(self.accepted and hr >= 0 and recycled)
        return 0 if self.recycled else _ABORT


def _recycle(item):
    operation, shell = _P(), _P()
    sink = _RecycleSink(item)
    _check(_init(None, 2))  # COINIT_APARTMENTTHREADED
    try:
        _check(_activate(_CLSID_OPERATION, None, 1, _OPERATION, ct.byref(operation)))
        _check(_shell_item(str(item.source), None, _ITEM, ct.byref(shell)))
        # RECYCLEONDELETE, EARLYFAILURE, NO_CONNECTED_ELEMENTS, NORECURSION,
        # NOERRORUI, SILENT, ALLOWUNDO, NOCONFIRMATION. The manager already
        # confirmed this precise file and the sink vetoes permanent operations.
        flags = 0x80000 | 0x100000 | 0x2000 | 0x1000 | 0x400 | 0x4 | 0x40 | 0x10
        _check(_call(operation, 5, (_D,), flags))  # SetOperationFlags
        _check(_call(operation, 18, (_P, _P), shell, sink.ptr))  # DeleteItem
        hr = _call(operation, 21)  # PerformOperations
        aborted = wt.BOOL()
        _check(_call(operation, 22, (ct.POINTER(wt.BOOL),), ct.byref(aborted)))
        if sink.error:
            raise ValueError(sink.error)
        _check(hr)
        if aborted.value or not sink.recycled or os.path.lexists(item.source):
            raise ValueError('未确认 Windows 回收成功。请核对原位置和回收站，未尝试永久删除。')
    finally:
        if shell:
            _call(shell, 2)
        if operation:
            _call(operation, 2)
        _uninit()
