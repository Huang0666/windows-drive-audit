"""Synthetic, path-only checks for file purpose and cleanup decisions."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'windows-drive-audit' / 'scripts'))
from purpose import describe_file
from rules import APP, CHECK, KEEP, SYSTEM, UNREAD


UNKNOWN = ('未识别', '仅目录名线索', CHECK, '请核对')
TEMP = ('Windows 用户临时文件', '已知目录用途', SYSTEM, '核对临时文件')
CHROME = ('Google Chrome', '已知目录用途', KEEP, '浏览器用户资料')
CACHE = r'Users\Sample\AppData\Local\Google\Chrome\User Data\Default\Cache\Cache_Data\data_0'
MODEL = r'Custom\Cache\models--Lab--Example-7B'


class PurposeTest(unittest.TestCase):
    def check(self, path, decision, purpose='', label=UNKNOWN, kind='added', original=''):
        result = describe_file(kind, path, label, original)
        self.assertIsInstance(result, tuple)
        self.assertEqual(len(result), 5)
        self.assertTrue(all(isinstance(v, str) and v.strip() for v in result))
        self.assertEqual(result[1], decision, path)
        self.assertIn(purpose, result[0], path)
        return result

    def test_hub_cache_on_another_drive(self):
        for suffix, purpose in ((r'\blobs\abc', '共享缓存'), (r'\refs\main', '版本引用'),
                                (r'\snapshots\hash\model.safetensors', '权重快照')):
            row = self.check(MODEL + suffix, '应用内处理', purpose)
            self.assertIn('Lab/Example-7B', row[0])
            self.assertIn('迁移', row[3])
        self.check(MODEL + r'\blobs\abc.incomplete', '保留', '下载')
        self.check('New-Hub/datasets--Demo/refs/main', '应用内处理', '数据集 Demo')
        self.check(r'other\blobs\abc', '待核实')
        self.check(r'other\models--Demo\Notes\draft', '待核实')

    def test_codex_configuration_history_and_work(self):
        for path, decision, purpose in (
            (r'.codex\sessions\2026\01\rollout.jsonl', '保留', '会话'),
            (r'.CODEX\config.toml', '保留', '配置'),
            (r'.codex\state_2.sqlite-wal', '保留', '数据库'),
            (r'.codex\visualizations\page\index.html', '确认后处理', '可视化'),
            (r'.codex\skills\custom\SKILL.md', '保留', '技能'),
            (r'.codex\worktrees\sample\file.ts', '保留', '工作区'),
            (r'Documents\Codex\demo\outputs\result.xlsx', '确认后处理', '项目输出'),
            (r'Documents\Codex\demo\work\source.py', '保留', '源码'),
        ):
            with self.subTest(path=path):
                self.check('Users\\Sample\\' + path, decision, purpose)

    def test_database_and_temporary_work(self):
        for filename, usage in (('ib_logfile0', '重做'), ('ibdata1', '系统表空间'),
                                ('ibtmp1', '临时表空间'), ('undo_001', '回滚'),
                                ('mysql.ibd', '表空间'), ('#ib_redo12_tmp', '重做')):
            self.check('Temp\\wms-example\\db\\' + filename, '保留', usage, TEMP, kind='grown')
        self.check(r'Temp\db\mystery', '保留', '实例', ('MySQL / MariaDB', '同目录', KEEP, '保留'))
        self.check(r'Temp\wms-run\logs\verify.log', '保留', 'WMS', TEMP)
        self.check(r'Temp\draft.tmp', '待核实', '临时', TEMP)
        self.check(r'Temp\test.db', '保留', '数据库', TEMP)

    def test_web_cache_and_profile(self):
        self.check(CACHE, '可清理', '缓存', CHROME)
        self.check(r'Users\A\AppData\Roaming\Codex\web\Codex\component_crx_cache\0123456789abcdef', '可清理', 'Codex')
        self.check(CACHE.replace('data_0', 'personal.docx'), '保留', label=CHROME)
        self.check(CACHE.replace('data_0', 'archive.sqlite'), '保留', label=CHROME)
        self.check(r'Edge\IndexedDB\cache\entry', '保留', '本地资料', CHROME)
        self.check(r'Users\A\AppData\Roaming\Codex\web\Codex\CertificateRevocation\crl-set', '保留', '证书')
        self.check(r'Personal\Cache\data_0', '待核实')
        self.check(r'Users\Sample\Downloads\Cache\data_0', '确认后处理')

    def test_downloads_and_install_location(self):
        self.check(r'Users\A\Downloads\Product-Setup.exe', '确认后处理', '安装包')
        self.check(r'Users\A\Downloads\Portable.exe', '确认后处理', '下载文件')
        self.check(r'Users\A\下载\setup.msi.part', '保留', '未完成')
        self.check(r'Windows\Installer\App.msi', '保留')
        self.check(r'ProgramData\Package Cache\App\setup.msi', '保留')
        self.check(r'Program Files\App\logs\install.log', '应用内处理')
        self.check(r'Custom\App\Downloads\setup.exe', '应用内处理', '安装组件',
                   ('Sample App', '本机应用安装登记', APP, '请卸载'))
        self.check('setup.exe', '待核实')

    def test_code_build_and_logs(self):
        self.check(r'project\target\release\deps\app.rlib', '确认后处理', 'Rust')
        self.check(r'project\target\report.txt', '待核实')
        self.check(r'project\node_modules\dependency\index.js', '确认后处理', 'Node.js')
        self.check(r'project\package-lock.json', '保留', '清单')
        self.check(r'project\src\lib.rs', '保留', '源码')
        self.check(r'project\.git\logs\HEAD', '保留', 'Git')
        self.check(r'app\logs\app.log', '确认后处理', '日志')
        self.check(r'unknown\app.log', '待核实')
        self.check(r'project\unknown.bin', '待核实')
        self.check(r'project\same.tmp', '待核实')

    def test_common_files_old_or_new(self):
        for filename, expected in [('movie.mp4', '视频'), ('album.JPG', '图片'),
                                   ('draft.pdf', '文档'), ('record.m4a', '音频'),
                                   ('home.7z', '压缩包'), ('recovery.iso', '磁盘映像')]:
            for kind in ('added', 'current', 'unchanged'):
                row = self.check('个人资料\\' + filename, '确认后处理', expected, kind=kind)
                self.assertIn('迁移', row[3])
        self.check(r'Windows\boot\photo.jpg', '保留')

    def test_protected_metadata(self):
        for item in (r'.codex\auth.json', r'project\.env.local', r'.cache\huggingface\token',
                     r'project\node_modules\lib\config.pem'):
            self.check(item, '保留', '配置')
        self.check(r'Windows\WinSxS\Cache\data_0', '保留', label=CHROME)
        self.check('pagefile.sys', '保留')
        self.check(r'$Recycle.Bin\sample\file.tmp', '确认后处理', '回收站')

    def test_change_state_supersedes_cleanup(self):
        self.check(CACHE, '无需处理', '缓存', CHROME, 'removed')
        self.check(CACHE, '待核实', '缓存', CHROME, 'uncertain')
        self.check(CACHE, '保留', '缓存', CHROME, 'moved', 'Other\\data_0')
        self.check(CACHE, '待核实', label=('Chrome', '读取有缺项', UNREAD, '核对'))

    def test_audit_snapshots(self):
        self.check(r'Audit\D-20260101-130000-rand\scan.json', '保留', '对比基线')
        self.check(r'Audit\D-20260101-130000-rand\changes.csv.zip', '确认后处理', '历史报告')
        self.check(r'Other\scan.json', '待核实')
