"""Local, opt-in storage operations. A scan never calls migrate, release or revert."""

import ctypes as ct
from dataclasses import dataclass, field
import hashlib
import os
from pathlib import Path
import shutil
import stat
import tempfile
import winreg

from locations import (change_hub, codex_home, downloads_path, downloads_properties,
                       drives, hub_path, previous_reports, projects_path, report_locations,
                       reports_path, save_reports, user_hub, visuals_path)
from win_scan import drive_type, volume_info, open_dir, close_dir, INVALID_HANDLE


@dataclass(frozen=True)
class Entry:
    kind: str
    identity: tuple
    size: int = 0
    modified: int = 0
    link: str = ''


@dataclass(frozen=True)
class Plan:
    kind: str
    source: Path
    target: Path
    size: int
    logical: int
    count: int
    free: int = field(compare=False)
    incomplete: int
    links: int
    original: tuple | None
    entries: dict = field(repr=False)
    parent_id: tuple


@dataclass
class Ticket:
    plan: Plan
    target_entries: dict
    digests: dict
    note: str
    active: bool = True

    @property
    def source(self):
        return self.plan.source

    @property
    def target(self):
        return self.plan.target


def _id(info):
    return info.st_dev, info.st_ino


def _reserved(name):
    return os.path.isreserved(name) if hasattr(os.path, 'isreserved') else Path(name).is_reserved()


def _local(path):
    path = Path(path)
    if (not path.is_absolute() or len(path.drive) != 2 or not path.name
            or any(p == '..' or p.endswith((' ', '.')) or ':' in p or _reserved(p)
                   for p in path.parts[1:])):
        raise ValueError('请选择本机盘符下的完整文件夹路径，不能使用盘根、网络位置或保留名。')
    if drive_type(path.anchor) != 3 or volume_info(path.anchor)[0].upper() != 'NTFS':
        raise ValueError('迁移仅支持本机固定 NTFS 磁盘。')
    return path


def _plain_dir(path):
    for part in (*reversed(path.parents), path):
        info = part.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError(f'不能通过目录链接、挂载点或云占位符迁移。请核对 {part}')
    if path.resolve(strict=True) != path:
        raise ValueError(f'请改用实际路径，避免盘符映射或别名。{path}')
    return _id(info)


def _entry(path, root, kind):
    info = path.lstat()
    if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        if kind == 'hf' and stat.S_ISLNK(info.st_mode):
            link = os.readlink(path)
            resolved = path.resolve(strict=True)
            if (not Path(link).anchor and resolved.is_relative_to(root)
                    and resolved.is_file() and Path(os.path.normpath(path.parent / link)).is_relative_to(root)):
                return Entry('symlink', _id(info), link=link)
        raise ValueError(f'发现不支持的链接或云文件，未迁移。{path}')
    if stat.S_ISDIR(info.st_mode):
        return Entry('dir', _id(info))
    if not stat.S_ISREG(info.st_mode) or info.st_file_attributes & stat.FILE_ATTRIBUTE_ENCRYPTED:
        raise ValueError(f'不支持特殊文件或加密文件。{path}')
    return Entry('file', _id(info), info.st_size, info.st_mtime_ns)


def _inventory(root, kind):
    _plain_dir(root)
    items = {}
    stack = [root]
    while stack:
        path = stack.pop()
        item = _entry(path, root, kind)
        relative = path.relative_to(root)
        if relative in items or path.name.endswith((' ', '.')) or _reserved(path.name):
            raise ValueError(f'不支持同名路径、保留名或末尾空格与句点。{path}')
        if path.name.casefold() in {'.codex', '.ssh', '.aws', '.git', '.gnupg'}:
            raise ValueError(f'目录包含受保护的配置或版本库，不能整体迁移。{path}')
        items[relative] = item
        if item.kind == 'dir':
            stack.extend(path.iterdir())
    return items


def _check_hub_setting(source):
    setting = user_hub()
    if setting and (setting[1] not in (winreg.REG_SZ, winreg.REG_EXPAND_SZ)
                    or Path(os.path.expandvars(setting[0]) if setting[1] == winreg.REG_EXPAND_SZ
                            else setting[0]).expanduser() != source):
        raise ValueError('当前进程与用户的 HF_HUB_CACHE 不一致。请重启后核对环境设置。')
    return setting


def _target_parent(target):
    transient = [Path(os.environ[key]) for key in ('TEMP', 'TMP', 'SystemRoot') if os.environ.get(key)]
    if target.parts[1].lower() == '$recycle.bin' or any(target.is_relative_to(p) for p in transient):
        raise ValueError('请勿将副本存入回收站、系统目录或临时目录。')
    return _plain_dir(target.parent)


def set_future_hub(target):
    source, target = _local(hub_path()), _local(target)
    previous = _check_hub_setting(source)
    _target_parent(target)
    if os.path.lexists(source) or os.path.lexists(target):
        raise ValueError('原位置或目标目录已存在，请重新预览。')
    if target.is_relative_to(codex_home()) or target.is_relative_to(source) or source.is_relative_to(target):
        raise ValueError('请在原路径及 Codex 用户数据之外选择新位置。')
    target.mkdir()
    _plain_dir(target)
    if os.path.lexists(source) or source != hub_path():
        raise ValueError('原路径已变化，请核对后重试。新建的空目录已保留。')
    change_hub(previous, (str(target), winreg.REG_SZ))
    return f'今后的默认 Hub 缓存位置为 {target}。请重启终端和应用，必要时重新登录 Windows。'


def _check_scope(kind, source):
    if any(root.is_relative_to(source) for root in (codex_home(), projects_path(), reports_path())):
        raise ValueError('源目录包含活跃的应用数据或工作区，不能整体迁移。')
    if kind == 'hf':
        if source != hub_path():
            raise ValueError('只允许迁移当前生效的 Hugging Face Hub 缓存。')
        setting = _check_hub_setting(source)
        # Do not treat an arbitrary HF_HUB_CACHE override as a disposable tree.
        names = [p.name for p in source.iterdir()]
        prefixes = ('models--', 'datasets--', 'spaces--')
        allowed = {'.locks', 'blobs', 'version.txt', 'CACHEDIR.TAG', '.gitignore', '.no_exist'}
        if not any(n.startswith(prefixes) for n in names) or any(
                n not in allowed and not n.startswith(prefixes) for n in names):
            raise ValueError('未识别为独立 Hub 缓存，或夹有其他内容。请核对 HF_HUB_CACHE。')
        return setting
    if kind == 'codex' and not hub_path().is_relative_to(source):
        if visuals_path() in source.parents:
            return None
        if projects_path() in source.parents:
            parts = source.relative_to(projects_path()).parts
            if 'outputs' in [name.lower() for name in parts[1:]] and '.codex' not in [
                    name.lower() for name in parts]:
                return None
    raise ValueError('只能选择 Codex 可视化子目录或已完成项目的 outputs，不能迁移用户主目录、会话或整个项目。')


def preview(kind, source, target):
    """Validate location, ownership, available capacity and the complete inventory without writing."""
    source, target = _local(source), _local(target)
    _plain_dir(source)
    parent_id = _target_parent(target)
    if (target.is_relative_to(source) or source.is_relative_to(target)
            or target.is_relative_to(codex_home()) or target.is_relative_to(hub_path())):
        raise ValueError('请在源目录、Codex 用户数据与 Hub 缓存之外选择新位置。')
    if os.path.lexists(target):
        raise ValueError('目标已存在。请选择全新的目录，避免合并或覆盖。')
    original = _check_scope(kind, source)
    items = _inventory(source, kind)
    unique = {}
    logical = count = incomplete = 0
    for rel, entry in items.items():
        if entry.kind == 'dir':
            continue
        count += 1
        incomplete += rel.suffix.lower() == '.incomplete'
        if entry.kind == 'file':
            logical += entry.size
            unique[entry.identity] = entry.size
    if not unique:
        raise ValueError('未发现可迁移的普通文件。')
    free = shutil.disk_usage(target.parent).free
    size = sum(unique.values())
    if free < size + len(items) * 4096:
        raise ValueError('目标盘剩余空间不足，请更换位置。')
    return Plan(kind, source, target, size, logical, count, free, incomplete, count - len(unique),
                original, items, parent_id)


def _digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').digest()


def _check_tree(root, expected, kind):
    if _inventory(root, kind) != expected:
        raise ValueError(f'文件清单发生变化，操作已停止。请关闭相关程序后再试。{root}')


def _verified(plan, destination, progress):
    """Validate names, link layout and file contents before switching any setting."""
    entries = _inventory(destination, plan.kind)
    if entries.keys() != plan.entries.keys():
        raise ValueError('目标清单与源清单不一致。')
    checksums, copies = {}, {}
    for rel, src in plan.entries.items():
        dst = entries[rel]
        if (src.kind, src.size, src.link) != (dst.kind, dst.size, dst.link):
            raise ValueError(f'目标文件属性不一致。{rel}')
        if src.kind != 'file':
            continue
        if src.identity in copies:
            if copies[src.identity] != dst.identity:
                raise ValueError(f'硬链接校验失败。{rel}')
            continue
        copies[src.identity] = dst.identity
        if src.identity == dst.identity:
            raise ValueError('目标文件不能和源文件共享同一份数据。')
        progress(f'正在校验 SHA-256 · {rel.name}')
        digest = _digest(plan.source / rel)
        if digest != _digest(destination / rel):
            raise ValueError(f'文件内容校验失败。{rel}')
        checksums[src.identity] = digest
    if len(set(copies.values())) != len(copies):
        raise ValueError('目标包含意外共享的文件。')
    _check_tree(plan.source, plan.entries, plan.kind)
    _check_tree(destination, entries, plan.kind)
    return entries, checksums


def migrate(plan, progress):
    """Copy to a unique staging folder, verify, rename, then opt into the new Hub path."""
    if preview(plan.kind, plan.source, plan.target) != plan:
        raise ValueError('源文件或目标位置已发生变化。请重新预览。')
    target = plan.target
    stage = Path(tempfile.mkdtemp(prefix='.wda-copy-', dir=target.parent))
    copies = {}
    try:
        for rel, item in plan.entries.items():
            src, dst = plan.source / rel, stage / rel
            if item.kind == 'dir':
                if dst != stage:
                    dst.mkdir()
            elif item.kind == 'file':
                if _entry(src, plan.source, plan.kind) != item:
                    raise ValueError(f'复制期间源文件发生变化。{rel}')
                if item.identity in copies:
                    os.link(copies[item.identity], dst)
                else:
                    progress(f'正在复制 · {rel.name}')
                    # Fail if destination exists. CopyFileW preserves NTFS data streams.
                    if not ct.windll.kernel32.CopyFileW(str(src), str(dst), True):
                        raise ct.WinError()
                    copies[item.identity] = dst
        for rel, item in plan.entries.items():
            if item.kind == 'symlink':
                os.symlink(item.link, stage / rel)
        entries, hashes = _verified(plan, stage, progress)
        if _plain_dir(target.parent) != plan.parent_id or os.path.lexists(target):
            raise ValueError('目标位置发生变化。')
        stage.rename(target)  # Windows never replaces an existing directory with rename.
    except (OSError, ValueError) as error:
        raise ValueError(f'{error}\n未切换路径，原件保留。请核对未完成的副本 {stage}') from error
    note = '副本已通过校验。保留原件不会释放源盘空间。'
    if plan.kind == 'hf':
        if hub_path() != plan.source:
            raise ValueError('原设置变动，未切换路径。已保留两份数据。')
        _check_tree(target, entries, plan.kind)
        _check_tree(plan.source, plan.entries, plan.kind)
        change_hub(plan.original, (str(target), winreg.REG_SZ))
        note += ' 已设置用户级 HF_HUB_CACHE。重启相关应用并测试模型，必要时重新登录 Windows。'
    else:
        note += ' 已归档所选成果，原有会话及项目链接仍指向原路径。'
    return Ticket(plan, entries, hashes, note)


def _active(ticket):
    if not ticket.active:
        raise ValueError('此操作已结束，无法重复执行。')
    if ticket.plan.kind == 'hf' and (hub_path() != ticket.target
            or user_hub() != (str(ticket.target), winreg.REG_SZ)):
        raise ValueError('当前 Hub 设置已变化。保留原件并核对环境变量。')


def revert(ticket, progress):
    _active(ticket)
    plan = ticket.plan
    if plan.kind != 'hf':
        raise ValueError('只有 Hub 迁移会切换默认路径。')
    progress('检查原缓存与设置')
    _check_tree(plan.source, plan.entries, plan.kind)
    change_hub((str(plan.target), winreg.REG_SZ), plan.original)
    os.environ['HF_HUB_CACHE'] = str(plan.source)
    ticket.active = False
    return '已恢复原用户设置。新旧目录均已保留，请重启相关程序。'


def release(ticket, progress):
    """Only after a separate confirmation. Never recursively delete arbitrary paths."""
    _active(ticket)
    plan = ticket.plan
    _check_tree(ticket.source, plan.entries, plan.kind)
    _check_tree(ticket.target, ticket.target_entries, plan.kind)
    entries, hashes = _verified(plan, ticket.target, progress)
    if entries != ticket.target_entries or hashes != ticket.digests:
        raise ValueError('数据与迁移时不一致，原件保留。')
    _active(ticket)
    # Move the source aside first. A new write at the old path will not be removed.
    source = ticket.source
    _plain_dir(source)
    if plan.kind == 'codex':
        _check_scope('codex', source)
    for rel, item in plan.entries.items():
        if item.kind != 'file':
            continue
        file = source / rel
        if file.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_READONLY:
            raise ValueError(f'检测到只读文件，请保留原件。{file}')
        # Request exclusive read access before attempting to retire the tree.
        handle = open_dir(str(file), 0x80000000, 0, None, 3, 0x00200000, None)
        if handle == INVALID_HANDLE:
            raise ValueError(f'文件被占用或不可访问，请保留原件。{file}')
        close_dir(handle)
    parked = source.with_name('.wda-verified-' + os.urandom(12).hex())
    source.rename(parked)
    ticket.active = False
    try:
        _check_tree(parked, plan.entries, plan.kind)
        _check_tree(ticket.target, ticket.target_entries, plan.kind)
        progress('仅移除已核对的原件')
        # Remove links first, then ordinary files and finally empty folders.
        order = {'symlink': 0, 'file': 1, 'dir': 2}
        for rel, item in sorted(plan.entries.items(), key=lambda r: (order[r[1].kind], -len(r[0].parts))):
            current = parked / rel
            destination = ticket.target / rel
            _plain_dir(current.parent)
            _plain_dir(destination.parent)
            if _entry(destination, ticket.target, plan.kind) != ticket.target_entries[rel]:
                raise ValueError('目标副本已变化。')
            if item.kind == 'symlink':
                if _id(current.lstat()) != item.identity or os.readlink(current) != item.link:
                    raise ValueError('原链接已变化。')
            elif _entry(current, parked, plan.kind) != item:
                raise ValueError('原件发生变化。')
            if item.kind == 'dir':
                current.rmdir()
            else:
                current.unlink()
    except (ValueError, OSError) as error:
        if not os.path.lexists(source):
            try:
                parked.rename(source)
            except OSError:
                pass
        retained = parked if os.path.lexists(parked) else source
        raise ValueError(f'旧目录未完全移除。完整副本在 {ticket.target}，剩余原件在 {retained}。\n{error}') from error
    return f'已移除经复核的原件，保留新副本 {ticket.target}。'
