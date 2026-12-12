"""Explain file changes from names and folder evidence only. No filesystem access."""

import re

from rules import APP, ARCHIVE, CHECK, CLEAN, KEEP, RECYCLE, SYSTEM, UNREAD, WEB_APPS, WEB_CACHES

CLEAR = '可清理'
MANAGE = '应用内处理'
REVIEW = '确认后处理'
UNKNOWN = '待核实'
ABSENT = '无需处理'
PERSONAL = (
    (('.mp4', '.mov', '.mkv', '.avi', '.webm', '.m4v'), '视频', '可能是原始素材，剪辑工程也可能引用它。'),
    (('.wav', '.mp3', '.flac', '.m4a', '.aac', '.ogg'), '音频', '可能是原始录音或工程素材。'),
    (('.jpg', '.jpeg', '.webp', '.heic', '.png', '.tif', '.tiff', '.dng', '.raw'), '图片', '可能是唯一的照片或设计原稿。'),
    (('.zip', '.7z', '.rar', '.tar', '.tar.gz', '.tgz'), '压缩包', '可能包含尚未解压的资料或唯一备份。'),
    (('.pdf', '.doc', '.docx', '.xls', '.xlsx', '.ppt', '.pptx', '.odt'), '文档', '可能是个人资料或工作成果。'),
    (('.iso', '.img'), '磁盘映像', '可能用于离线安装、虚拟机或恢复。'),
)

HUB_TYPES = {'models': '模型', 'datasets': '数据集', 'spaces': 'Space'}
CACHE_NAMES = WEB_CACHES | {'cache2', 'component_crx_cache'}
CACHE_ENTRY = re.compile(r'index|the-real-index|data_\d+|f_[0-9a-f]{6,}|[0-9a-f]{16,}(?:_[0-9s])?')
PROFILE_DATA = {'indexeddb', 'local storage', 'session storage', 'file system', 'service worker'}
SOURCES = ('.py', '.js', '.mjs', '.cjs', '.ts', '.jsx', '.tsx', '.rs', '.cs', '.c', '.cpp', '.h',
           '.java', '.go', '.sql', '.ps1', '.sh', '.bat', '.cmd', '.vue', '.ipynb')
PROJECT_FILES = {'package.json', 'package-lock.json', 'pnpm-lock.yaml', 'yarn.lock', 'cargo.lock',
                 'cargo.toml', 'pyproject.toml', 'requirements.txt', 'pom.xml', 'dockerfile'}
DATABASE = (
    (r'ibdata\d+', 'InnoDB 系统表空间'),
    (r'ibtmp\d+', 'InnoDB 临时表空间'),
    (r'ib_logfile\d+|#ib_redo\d+(_tmp)?', 'InnoDB 事务重做日志'),
    (r'(innodb_)?undo_\d+', 'InnoDB 事务回滚数据'),
    (r'.+\.ibd', 'InnoDB 表空间文件'),
)


def _hub(parts, original):
    # Match the repository layout even when a user has relocated HF_HUB_CACHE.
    for i, part in enumerate(parts[:-2]):
        prefix, sep, repo = part.partition('--')
        if not sep or not repo or prefix not in HUB_TYPES:
            continue
        area = parts[i + 1]
        title = HUB_TYPES[prefix] + ' ' + original[i].split('--', 1)[1].replace('--', '/')
        if area == 'blobs' and parts[-1].endswith('.incomplete'):
            return (f'{title} 未完成的下载', KEEP, '下载可能仍在进行或等待续传。',
                    '先确认所有下载任务的状态，勿在写入时迁移。', 'Hub blobs 目录与 .incomplete')
        if area == 'blobs':
            use, why = '共享缓存', '多个版本可能引用同一份内容，单删会破坏其他版本。'
        elif area == 'refs':
            use, why = '版本引用', '记录分支或标签对应的版本，离线查找可能依赖它。'
        elif area == 'snapshots':
            use = '权重快照' if prefix == 'models' and parts[-1].endswith(
                ('.safetensors', '.gguf', '.pth')) else '版本快照'
            why = '该版本的文件或链接供项目加载，移除后可能需要重新下载。'
        elif area in ('trees', '.no_exist'):
            use, why = '缓存索引', '供客户端定位仓库文件或记录查询结果。'
        else:
            continue
        return (f'{title} {use}', MANAGE, why,
                '仍需使用时迁移整个 Hub 缓存。弃用时用 Hugging Face 缓存工具按仓库或版本处理。',
                f'Hugging Face 仓库结构与 {area} 目录')


def _codex(parts):
    name = parts[-1]
    area = parts[parts.index('.codex') + 1]
    if area in ('sessions', 'archived_sessions') or name in ('history.jsonl', 'session_index.jsonl'):
        return ('Codex 会话记录或索引', KEEP, '可能包含对话、任务步骤和工作上下文。',
                '保留仍需回看的会话。不要按文件大小批量清理。', 'Codex 会话路径或历史文件名')
    if area == 'config.toml':
        return ('Codex 配置', KEEP, '保存本机偏好或项目设置。', '保留并通过配置入口管理。', '.codex 下的 config.toml')
    if area == 'visualizations':
        return ('Codex 可视化成果或配套资源', REVIEW, '网页、图表或脚本可能互相引用，部分文件可能只有一份。',
                '任务完成后整组归档到其他盘，验证能打开并核对原会话引用后再处理旧副本。', '.codex 下的 visualizations')
    if area in ('skills', 'plugins'):
        return ('Codex 技能或插件文件', KEEP, '可能包含自定义指令、代码或插件依赖。',
                '备份个人修改，按技能或插件管理。', 'Codex 技能或插件路径')
    if area == 'worktrees':
        return ('Codex 独立工作区文件', KEEP, '工作区中可能有尚未提交的改动。',
                '先在项目中核对改动，再通过工作区管理入口处理。', '.codex 下的 worktrees')
    if name.endswith(('.sqlite', '.sqlite-wal', '.sqlite-shm', '.db')):
        return ('Codex 本地数据库或配套文件', KEEP, '文件间可能共享事务状态。',
                '保留整个数据库，勿单独删日志或索引。', 'Codex 数据目录与数据库后缀')
    return ('Codex 本地运行数据', KEEP, '可能仍被客户端使用，无法仅凭名称确认可重建。',
            '保留应用数据。后续新项目可直接选择其他盘的工作目录。', '.codex 目录')


def _profile_data(parts, app):
    name = parts[-1]
    if (PROFILE_DATA.intersection(parts) or name in
            ('cookies', 'bookmarks', 'history', 'login data', 'preferences', 'places.sqlite')):
        return (f'{app} 本地资料或网站存储', KEEP, '可能含登录状态、书签、扩展资料或离线数据。',
                '先核对同步和备份，再用应用的资料管理入口处理。', '浏览器资料文件名或站点存储目录')
    if 'certificaterevocation' in parts:
        return (f'{app} 证书状态组件', KEEP, '由应用更新和维护。', '交由应用管理。', 'CertificateRevocation 目录')
    cache = next((part for part in parts[:-1] if part in CACHE_NAMES), None)
    if cache and CACHE_ENTRY.fullmatch(name):
        return (f'{app} 网页或组件缓存', CLEAR, '通常可以重新生成或下载，首次加载可能变慢。',
                '优先用应用的缓存清理入口，仅清缓存，保留个人资料。', f'{app} 资料路径与 {cache} 目录')


def _purpose(path, label):
    owner, basis, decision, reason = label
    original = path.replace('/', '\\').strip('\\').split('\\')
    parts = [part.casefold() for part in original]
    name, folders = parts[-1], parts[:-1]
    root = parts[0]
    trail = '\\' + '\\'.join(folders) + '\\'
    if root == '$recycle.bin' or decision == RECYCLE:
        return ('回收站项目或还原信息', REVIEW, '可能还有待恢复的文件。',
                '从回收站核对原始文件，确认无需恢复后再清空。', 'Windows 回收站目录')
    if (name in ('pagefile.sys', 'hiberfil.sys', 'swapfile.sys', 'ntuser.dat', 'bootmgr')
            or root in ('windows', 'recovery', 'system volume information', 'boot', 'efi', '$winreagent')
            or 'package cache' in folders or trail.startswith('\\programdata\\microsoft\\')):
        if decision == SYSTEM:
            return (owner, MANAGE, '系统任务可能正在写入。', '等待维护完成，再通过 Windows 存储设置核对。', basis)
        return (f'{owner} 系统或维护文件', KEEP, '可能用于系统启动、运行、更新或软件修复。',
                '保留原路径，仅使用 Windows 或应用维护入口。', '受保护的位置或系统文件名')
    if (name in ('auth.json', 'credentials', 'credentials.json', 'token', 'stored_tokens', '.npmrc', '.env')
            or name.startswith('.env.') or '.ssh' in folders or name.endswith(('.pem', '.pfx', '.key'))):
        return ('可能是登录凭据或私有配置', KEEP, '丢失后可能无法登录或使用现有环境。',
                '保留在受保护的位置，不要随缓存迁移或分享。', '敏感配置文件名或路径')
    if '.git' in folders:
        return ('Git 仓库记录', KEEP, '可能含本地提交和索引。', '通过 Git 管理仓库，勿逐项清理。', '.git 路径')
    if folders and re.fullmatch(r'[a-z]-\d{8}-\d{6}-[\w-]+', folders[-1]):
        if name in ('scan.json', 'snapshot.jsonl.gz'):
            return ('Windows Drive Audit 对比基线', KEEP, '这两份文件用于下次扫描对比。',
                    '保持同一目录，至少保留最近一次完整扫描。', '扫描目录命名与快照文件名')
        if name in ('index.html', 'directories.csv.zip', 'changes.csv.zip'):
            return ('Windows Drive Audit 历史报告', REVIEW, '报告含设备路径，可能仍需查阅。',
                    '不再查阅时可以归档旧报告，保留基线文件。', '扫描目录命名与报告文件名')

    db_type = next((title for pattern, title in DATABASE if re.fullmatch(pattern, name)), None)
    if db_type or owner == 'MySQL / MariaDB':
        return (db_type or 'MySQL / MariaDB 实例文件', KEEP, '可能被运行中的数据库或恢复过程使用。',
                '勿逐个删除。核对实例用途、停止状态和可恢复的备份后再整体处理。',
                'InnoDB 文件名线索' if db_type else basis)
    if any(piece.startswith(('models--', 'datasets--', 'spaces--')) for piece in folders):
        hub = _hub(parts, original)
        if hub:
            return hub
    if owner == 'Hugging Face Hub' or '\\huggingface\\hub\\' in trail:
        return ('Hugging Face Hub 缓存或任务文件', KEEP, '可能有下载任务或离线项目正在使用。',
                '待任务结束后按完整缓存迁移，勿零散删除。', 'Hugging Face Hub 目录')
    if '.codex' in folders:
        return _codex(parts)
    if (root in ('program files', 'program files (x86)', 'windowsapps')
            or '\\appdata\\local\\programs\\' in trail or basis in ('本机应用安装登记', '本机商店应用登记')):
        return (f'{owner} 安装组件', MANAGE, '删除单个文件可能导致应用无法运行或卸载。',
                '确认不用后通过已安装的应用卸载。', basis)
    web_app = owner if owner in WEB_APPS else None
    for path_part, app in (
        ('\\appdata\\roaming\\codex\\', 'Codex'), ('\\google\\chrome\\user data\\', 'Chrome'),
        ('\\microsoft\\edge\\user data\\', 'Edge'), ('\\mozilla\\firefox\\profiles\\', 'Firefox'),
    ):
        if path_part in trail:
            web_app = app
            break
    if web_app:
        profile = _profile_data(parts, web_app)
        if profile:
            return profile
    if name.endswith(('.sqlite', '.sqlite3', '.sqlite-wal', '.sqlite-shm', '.db', '.db-wal', '.db-shm',
                      '.mdb', '.mdf', '.vhdx', '.vmdk')):
        return ('可能是数据库、事务文件或虚拟磁盘', KEEP, '可能承载应用数据或整个运行环境。',
                '核对所属软件，通过软件备份或迁移。', '数据库或虚拟磁盘后缀')
    if any(d == 'wms' or d.startswith(('wms-', 'wms_')) for d in folders):
        use = '工作文件'
        if name.endswith(('.log', '.err')):
            use = '任务日志'
        elif name.endswith(SOURCES):
            use = '脚本或源码'
        return (f'疑似 WMS {use}', KEEP, '可能是当前工作的中间数据、验证记录或唯一成果。',
                '先核对任务状态、代码提交和成果备份，再按工作目录归档。', 'WMS 目录名与文件类型')
    if '\\documents\\codex\\' in trail and ('outputs' in folders or 'artifacts' in folders):
        return ('Codex 项目输出', REVIEW, '可能是已交付的文档、程序或配套资源。',
                '整组复制到其他盘并核验，确认不再引用原位置后再处理旧副本。', 'Codex 工作目录与输出路径')
    if 'node_modules' in folders:
        return ('Node.js 项目依赖', REVIEW, '运行或构建可能需要，离线环境未必能恢复。',
                '确认无本地修改、项目停用且能按清单重新安装后，按项目处理。', 'node_modules 路径')
    if name in PROJECT_FILES:
        return ('项目配置或依赖清单', KEEP, '用于复现项目依赖与构建环境。',
                '和项目源代码一起保存。', '项目清单或依赖锁文件名')
    if re.search(r'\\target\\(?:debug|release)\\(?:deps|incremental|\.fingerprint|build)\\', trail):
        return ('疑似 Rust 构建中间文件', REVIEW, '可能用于增量编译，清理后需要重建。',
                '先核对 Cargo 项目、源码与交付物，停止构建后通过构建工具清理。', 'target 编译输出目录结构')
    if name.endswith(SOURCES):
        return ('可能是源码、脚本或笔记本', KEEP, '可能有尚未提交或备份的修改。',
                '按项目归档，先检查版本记录和备份。', '源码或脚本后缀')
    if '\\documents\\codex\\' in trail:
        return ('Codex 项目资料或中间文件', KEEP, '可能仍被脚本引用或用于继续任务。',
                '核对任务与成果后按项目归档。', 'Documents 下的 Codex 工作目录')
    download = 'downloads' in folders or '下载' in folders or basis == 'Windows 下载位置'
    if ((download or decision in (ARCHIVE, CHECK)) and 'appdata' not in folders
            and root not in ('programdata', 'windows.old')):
        for extensions, title, caution in PERSONAL:
            if name.endswith(extensions):
                return (('下载的' if download else '') + title + '文件', REVIEW, caution,
                        '可以迁移。先核对备份及引用，确认不再需要后才移入回收站。', '目录与文件扩展名')
    if download:
        if name.endswith(('.crdownload', '.part', '.download')):
            return ('疑似未完成的下载', KEEP, '下载可能仍在进行或可以续传。',
                    '核对浏览器下载列表，从下载工具取消已放弃的任务。', '下载目录与临时后缀')
        if name.endswith(('.msi', '.msix', '.msixbundle', '.appx')) or (
                name.endswith('.exe') and any(word in name for word in ('setup', 'install', '安装'))):
            return ('疑似下载的软件安装包', REVIEW, '安装完成后通常可移走，离线重装或修复可能还需要原件。',
                    '确认安装已结束且可重新获取，再归档或删除该安装包。', '下载目录与安装包名称')
        return ('个人下载文件', REVIEW, '可能是唯一副本或直接运行的便携程序。',
                '核对来源和备份，仍需使用的文件可移到其他盘。', '下载目录名')
    if name.endswith(('.log', '.err')) and ({'logs', 'log'} & set(folders)):
        return ('疑似应用运行日志', REVIEW, '可能仍在写入或用于排查故障。',
                '确认已停止写入且无保留需要，再通过应用处理旧日志。', '日志目录和后缀')
    if decision == SYSTEM:
        return ('临时目录中的文件', UNKNOWN, '仅凭临时路径无法排除工作成果或正在写入的数据。',
                '核对任务状态和备份，再检查 Windows 存储设置。', basis)
    if decision in (APP, CLEAN):
        return (f'{owner} 相关文件', MANAGE, reason, '通过所属应用核对用途，不直接删除单个文件。', basis)
    if decision == KEEP:
        return (f'{owner} 相关文件', KEEP, reason, '未确认文件具体用途，保留原件。', basis)
    return ('具体用途未确认', UNKNOWN, '仅凭路径无法判断文件能否恢复。',
            '先确认所属应用、使用情况与备份，暂不删除。', '缺少明确的文件用途线索')


def describe_file(kind, path, label, original=''):
    """Return purpose, disposition, reason, suggested action and supporting evidence."""
    result = _purpose(path, label)
    purpose, _, _, _, evidence = result
    if kind == 'removed':
        return (purpose, ABSENT, '本次未见该路径，可能已移动或删除。',
                '无需按旧路径清理。', '上次记录 · ' + evidence)
    if kind == 'uncertain' or label[2] == UNREAD:
        return (purpose, UNKNOWN, '读取范围或标识不足以可靠判断变化。',
                '核对权限、链接和实际路径后再判断。', '可见性待核对 · ' + evidence)
    if kind == 'moved':
        return (purpose, KEEP, '疑似移动或改名，未确认存在两份数据。',
                '核对新旧位置和引用，不要按重复文件清理。', '路径配对 · ' + evidence if original else evidence)
    return result
