"""Windows storage locations. Scanning only reads configuration."""

import ctypes as ct
from ctypes import wintypes as wt
import os
from pathlib import Path
import shutil
import sys
import uuid
import winreg

from win_scan import drive_type, volume_info


SETTINGS = r'Software\WindowsDriveAudit'
HUB_VAR = 'HF_HUB_CACHE'


def read_user(key, name):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as handle:
            return winreg.QueryValueEx(handle, name)
    except FileNotFoundError:
        return None


def _put(key, name, value):
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as handle:
        if value is None:
            winreg.DeleteValue(handle, name)
        else:
            winreg.SetValueEx(handle, name, 0, value[1], value[0])


def user_hub():
    return read_user('Environment', HUB_VAR)


def change_hub(expected, value):
    """Change only the per-user override. Do not touch HF_HOME or login settings."""
    if user_hub() != expected:
        raise ValueError('HF_HUB_CACHE 已被其他程序修改。请重新打开存储管理器。')
    _put('Environment', HUB_VAR, value)
    if user_hub() != value:
        raise ValueError('无法确认用户环境变量。请核对 HF_HUB_CACHE，原文件仍保留。')
    if value is None:
        os.environ.pop(HUB_VAR, None)
    else:
        os.environ[HUB_VAR] = os.path.expandvars(value[0]) if value[1] == winreg.REG_EXPAND_SZ else value[0]
    # Notify Explorer. Already running programs must be restarted.
    ct.windll.user32.SendMessageTimeoutW(0xffff, 0x001A, 0, ct.c_wchar_p('Environment'),
                                         2, 1500, None)


def hub_path():
    home = Path(os.environ.get('HF_HOME') or
                (Path(os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache') / 'huggingface'))
    return Path(os.environ.get(HUB_VAR) or os.environ.get('HUGGINGFACE_HUB_CACHE')
                or home / 'hub').expanduser()


def codex_home():
    return Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex').expanduser()


def visuals_path():
    return codex_home() / 'visualizations'


def projects_path():
    return Path.home() / 'Documents' / 'Codex'


def downloads_path():
    folder = (ct.c_byte * 16).from_buffer_copy(uuid.UUID('374de290-123f-4565-9164-39c4925e467b').bytes_le)
    result = wt.LPWSTR()
    if ct.windll.shell32.SHGetKnownFolderPath(ct.byref(folder), 0x4000, None, ct.byref(result)) != 0:
        return Path.home() / 'Downloads'
    try:
        return Path(result.value)
    finally:
        ct.windll.ole32.CoTaskMemFree(result)


def downloads_properties():
    # SHOP_FILEPATH. The Windows-owned dialog controls redirection and file moves.
    if not ct.windll.shell32.SHObjectProperties(None, 2, str(downloads_path()), None):
        raise OSError('未能打开下载属性。请在资源管理器右键「下载」，选择「属性 → 位置」。')


def drives():
    result = []
    for root in os.listdrives():
        try:
            if drive_type(root) == 3 and volume_info(root)[0].upper() == 'NTFS':
                total, _, free = shutil.disk_usage(root)
                if total and free:
                    result.append((root[:2], free))
        except (ValueError, OSError):
            continue
    return sorted(result, key=lambda row: -row[1])


def _preference(name):
    value = read_user(SETTINGS, name)
    if value and isinstance(value[0], str):
        path = Path(value[0])
        if path.is_absolute() and len(path.drive) == 2:
            return path
    return None


def reports_path():
    return _preference('Reports') or Path.home() / 'Documents' / 'WindowsDriveAudit'


def previous_reports():
    return _preference('PreviousReports')


def save_reports(path):
    path = Path(path)
    if not path.is_absolute() or len(path.drive) != 2 or drive_type(path.anchor) != 3 or not path.name:
        raise ValueError('请为报告选择本机固定盘上的独立文件夹。')
    path = path.resolve()
    if not path.name or len(path.drive) != 2 or drive_type(path.anchor) != 3:
        raise ValueError('目标实际位置必须是本机固定盘上的独立文件夹。')
    if any(path.is_relative_to(root.resolve()) for root in (hub_path(), codex_home())):
        raise ValueError('请将扫描报告和应用数据分开保存。')
    path.mkdir(parents=True, exist_ok=True)
    previous = reports_path()
    if previous != path:
        _put(SETTINGS, 'PreviousReports', (str(previous), winreg.REG_SZ))
        _put(SETTINGS, 'Reports', (str(path), winreg.REG_SZ))


def report_locations(root, rows, base):
    locations = [
        ('Windows 下载', downloads_path(), '软件下载包、压缩包和个人资料',
         '在存储管理器打开下载属性的「位置」页。浏览器若指定了下载目录，还需单独修改。安装软件时另选安装盘。'),
        ('Hugging Face Hub', hub_path(), '模型、数据集、快照及未完成下载',
         '在存储管理器迁移整个 Hub 缓存。启用新路径后请重启相关程序。不要单独删除 blobs。'),
        ('Codex 用户数据', codex_home(), '可能包含配置、会话、登录状态和生成文件',
         '保留主目录。下方可视化文件已包含在此总量中。'),
        ('Codex 可视化', visuals_path(), '可能包含页面、图表、源文件与中间产物',
         '可归档已完成的任务子目录。清理原件会影响依赖原路径的链接。'),
        ('Codex 工作区', projects_path(), '本机常见工作目录，可能含项目源码和交付物',
         '新项目可直接在其他盘的文件夹工作。存储管理器可归档已完成的 outputs，保留项目和源码。'),
        ('磁盘扫描报告', base, '本次报告目录及历史快照',
         '可在存储管理器设置今后的报告位置。旧记录保留在原处。'),
    ]
    sizes = {str(path).casefold(): None for _, path, _, _ in locations}
    for row in rows:
        key = (root + row[0]).casefold()
        if key in sizes and row[2] == '已读取':
            sizes[key] = row[4]
    command = r'.\WindowsDriveAudit.exe --manage' if getattr(sys, 'frozen', False) else r'.\ManageStorage.cmd'
    return {'command': command, 'drives': drives(),
            'paths': [[title, str(p), sizes[str(p).casefold()], use, advice] for title, p, use, advice in locations]}
