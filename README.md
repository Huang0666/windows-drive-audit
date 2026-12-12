# Windows Drive Audit

离线扫描 Windows 磁盘，找出两次扫描之间新增的文件、变大的缓存和占用增长最多的目录。结果保存在本机，不需要大模型 API。扫描器只生成报告，清理操作由你决定。

## 一键运行

从 [GitHub Releases](https://github.com/Huang0666/windows-drive-audit/releases/latest) 下载 `WindowsDriveAudit.exe`。在 Windows 10 或 11 x64 双击运行，默认扫描 C 盘，完成后打开本地报告。独立版已包含运行时。要扫描 D 盘，在下载目录打开 PowerShell 并运行：

```powershell
.\WindowsDriveAudit.exe --drive D:
```

第一次运行生成本次目录清册并保存文件快照。过一段时间再次双击，程序会自动匹配相同盘符、卷序列号和文件系统的最近一次完整扫描。旧版 v1.0 只记录目录统计，升级后首次扫描会建立文件级基线。独立版尚未签名，可以用发布页的 SHA-256 核对下载文件。

## 查看两次扫描的差异

1. 顶部并排显示扫描时间、两次已用空间、本次剩余空间和已用变化。先看 Windows 记录的净变化。
2. 「文件变化」默认优先显示新增和变大的文件。点「新增」可只看新路径，按文件名、目录或软件筛选，查看前后大小、归属依据、处理建议并复制路径。也能查看变小、已消失、疑似移动和待核实项目。
3. 「目录增减」只计算每个目录本层文件的变化。点「查看本层文件」定位相关文件。「本次目录清册」保留可逐级展开的目录树和全盘搜索。

每次扫描在 `%USERPROFILE%\Documents\WindowsDriveAudit` 下创建一个独立目录。支持 `--output-dir` 指定固定的报告根目录，`--no-open` 只生成文件。若要跳过最近一次扫描，可以用 `--baseline` 指定更早的扫描目录。例如：

```powershell
.\WindowsDriveAudit.exe --drive D: --output-dir E:\Audit --baseline "E:\Audit\D-20260101-120000-abcd1234"
```

| 输出 | 用途 |
| --- | --- |
| `index.html` | 使用新版 Edge 或 Chrome 打开。网页展示每类至多 2,000 个较大变化和至多 2,000 个增减目录，筛选范围会提示在表格上方。 |
| `changes.csv.zip` | 有可用基线时生成，包含完整的 `files.csv` 及 `folders.csv`，可以在 Excel 中查看。 |
| `directories.csv.zip` | 当次所有发现的目录及归属、依据、读取情况和清理建议。 |
| `scan.json`、`snapshot.jsonl.gz` | 下次对比使用的扫描信息和压缩文件记录。请将这两个文件保留在同一扫描目录。 |

每次扫描都会保留历史，磁盘紧张时可把报告存到其他盘。只需与上一次比较时，保留最新的完整扫描目录即可。请勿公开上传这些报告或快照。

## 从源码运行

Windows 上安装 Python 3.12 或更新版本后，双击 `windows-drive-audit\Scan.cmd`，或者运行：

```powershell
python .\windows-drive-audit\scripts\drive_audit.py --drive E: --output-dir .\reports
```

源代码扫描器只用 Python 标准库。高级用户可以在 `scripts/rules.py` 中补充软件路径和判定规则。

## 用作 Codex Skill

把仓库里的 `windows-drive-audit` 整个文件夹复制到 Codex 的用户 skills 目录，例如 `%USERPROFILE%\.codex\skills\windows-drive-audit`，再重新打开 Codex。可以输入 `$windows-drive-audit 扫描 D 盘，对比上次，列出最大的新增文件和清理建议`。通过 Codex 使用 Skill 时，Codex 照常使用你已配置的模型。

## 统计口径与隐私

- 程序读取目录元数据和本机应用登记。目录名推断与已登记软件都有单独的依据。所有清理结论供人工审核，扫描器本身只生成报告。
- NTFS 实际占用按文件标识去重。父目录包含下层文件，做加总时使用「仅本层」。其他文件系统显示逻辑文件大小，卷级差额显示为不适用。
- 无权限目录与重解析点会标记在清册里。受保护的 WindowsApps 目录按本机登记尝试读取可访问的子目录。卷级差额可能包括受保护的内容、文件系统维护数据和扫描期间的变化。
- 文件变化按路径和逻辑长度判断，不读取文件内容。新增表示上次没看到这条路径，已消失表示本次没看到。相同路径被等长替换、扫描间创建又删除的文件不会列出。NTFS 依据文件标识与创建时间推测移动或更名，不能配对的路径可能分别列为新增与消失。读取受限或标识存在多种配对的变化单列为待核实。待配对标识超过 25 万时，超出部分也会列为待核实。
- 稀疏文件、压缩、硬链接和盘级维护空间都会影响磁盘占用。新增文件的逻辑大小不能直接当作可以释放的空间。文件建议沿用所在目录的判定。先确认任务已结束、资料有备份，再使用对应清理入口。
- 文件快照包含路径、文件大小、NTFS 文件标识和创建时间。扫描器不上传数据。注意你选择的保存目录可能由其他软件同步。

## 构建 Windows x64 独立版

在 Windows x64 以 Python 3.12+ 建立独立构建环境，并安装 [PyInstaller](https://pyinstaller.org/en/stable/usage.html)。在仓库根目录运行：

```powershell
python -m PyInstaller --clean --onefile --name WindowsDriveAudit --add-data "windows-drive-audit/assets/report.html:assets" windows-drive-audit/scripts/drive_audit.py
```

生成文件位于 `dist\WindowsDriveAudit.exe`。运行 `python -B -m unittest discover -s tests -v` 可使用合成快照检查差异计算。项目使用 [MIT 许可证](LICENSE)。

## English

Download the x64 executable from Releases and double-click to scan C:, or run `WindowsDriveAudit.exe --drive D:`. Scan again to compare with the previous local snapshot and see new, growing, shrinking, missing or moved paths. The offline HTML previews the largest changes. The ZIP files contain complete CSV exports. No AI account, API key or network access is required to scan. The source version requires Python 3.12+ on Windows.
