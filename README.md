# Windows Drive Audit

离线扫描 Windows 磁盘，找出两次扫描之间新增的文件、变大的缓存和增长最多的目录。逐文件查看用途、能否删除、判断理由和建议操作。可以在存储管理器中迁移 Hugging Face Hub 缓存、归档 Codex 成果、调整下载和报告位置。扫描只读，迁移需要单独确认。结果保存在本机，不需要大模型 API。

## 一键运行

从 [GitHub Releases](https://github.com/Huang0666/windows-drive-audit/releases/latest) 下载 `WindowsDriveAudit.exe`。在 Windows 10 或 11 x64 双击运行，默认扫描 C 盘，完成后打开本地报告。独立版已包含运行时。要扫描 D 盘，在下载目录打开 PowerShell 并运行：

```powershell
.\WindowsDriveAudit.exe --drive D:
```

第一次运行生成本次目录清册并保存文件快照。过一段时间再次双击，程序会自动匹配相同盘符、卷序列号和文件系统的最近一次完整扫描。旧版 v1.0 只记录目录统计，升级后首次扫描会建立文件级基线。独立版尚未签名，可以用发布页的 SHA-256 核对下载文件。

## 把大文件放到其他盘

双击 [ManageStorage.exe](https://github.com/Huang0666/windows-drive-audit/releases/latest/download/ManageStorage.exe) 打开存储管理器。仅下载了扫描程序时，在它所在的目录打开 PowerShell，运行 `.\WindowsDriveAudit.exe --manage` 即可。两个入口功能相同。报告里的「存储位置与迁移」列出常用路径和本地磁盘的可用空间。

| 入口 | 用法与影响 |
| --- | --- |
| 模型缓存 | 暂停下载和模型服务，选择目标盘或上级目录，点击「预览迁移方案」。确认大小与路径后开始复制。还没有缓存时，可以先设置今后的默认位置。 |
| Codex 归档 | 只选择已完成的 `visualizations` 子目录，或 `Documents\Codex` 下项目的 `outputs`。保留仍需原路径的文件，移除原件会影响原会话中的链接。新项目可以直接在其他盘的工作目录中开始。 |
| 下载与安装 | 打开 Windows 下载文件夹的属性，在「位置」页交由 Windows 移动。若浏览器另设了目录，在对应浏览器的下载设置里调整。安装包、应用安装目录和程序缓存各有自己的位置。 |
| 扫描报告 | 选择个人本地文件夹，今后的快照与报告写到新位置。旧记录保留。新目录缺少匹配记录时会尝试上一个报告位置。显式指定 `--output-dir` 时仅查该目录。 |

### 迁移、验证和撤销

1. 目标是本机固定 NTFS 盘上的新目录，父目录必须存在。请选自己的非共享、非同步目录。程序不覆盖或合并已有目录。预览会统计文件、重复硬链接和未完成下载，不读取文件内容。
2. 确认后，在目标盘复制并核对目录清单和文件 SHA-256，保留树内硬链接。Hub 内的相对文件符号链接需可在目标盘重新创建。遇到外部链接、目录联接、加密文件或活动写入等问题可能会停止。失败时请按提示检查目标盘的临时副本。此工具不保证复制原目录权限、备用数据流等 NTFS 专属元数据。
3. 迁移 Hub 成功时设置当前用户的 `HF_HUB_CACHE`。重启终端及相关应用，验证常用模型能从新位置加载。已自行指定 `cache_dir` 等路径的项目需另行调整。设置范围和生效时机见 [Hugging Face 环境变量说明](https://huggingface.co/docs/huggingface_hub/en/package_reference/environment_variables)。登录位置、Xet 和其他缓存独立管理。缓存多个版本可能共用文件，详见 [Hub 缓存结构](https://huggingface.co/docs/huggingface_hub/en/guides/manage-cache)。
4. **默认保留原件，此时源盘空间仍被占用。** 保持管理窗口打开。确认新副本可用后，再关闭使用这些文件的应用，选择「释放原目录空间」。再次核验通过并单独确认后才会永久移除原件，无法通过回收站恢复。发现变化时请先保留两份数据。重要成果请另做备份。
5. 同一次操作中，原件未移除时可选择「恢复原缓存设置」，保留两处文件。关闭窗口或选择保留并结束后，释放和恢复入口会关闭。若已关闭窗口，可在 Windows 用户环境变量里将 `HF_HUB_CACHE` 恢复为迁移前的值（之前不存在则移除该变量），重启应用。先确认原件完整。

Codex 用户目录可能包含配置、会话与身份信息。此工具不会整体迁移该目录，也不会修改 `CODEX_HOME`，详见 [Codex 本地配置和状态位置](https://developers.openai.com/codex/config-advanced/)。

## 查看两次扫描的差异

1. 顶部并排显示扫描时间、两次已用空间、本次剩余空间和已用变化。先看 Windows 记录的净变化。
2. 「文件变化」默认优先显示新增和变大的文件。点「新增」可只看新路径。搜索文件名、目录、软件或用途，再用「能否删除」筛选。每项给出用途、理由、操作和依据。「可清理」仅指可识别的缓存候选，操作前仍须核对条件。「待核实」建议保留，直至确认来源和可恢复性。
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

Windows 上安装 Python 3.12 或更新版本后，双击 `windows-drive-audit\Scan.cmd` 扫描或 `windows-drive-audit\ManageStorage.cmd` 管理位置。存储管理器需要 Python 自带的 Tk。用命令行指定盘符和报告目录的示例如下。

```powershell
python .\windows-drive-audit\scripts\drive_audit.py --drive E: --output-dir .\reports
```

扫描器只用 Python 标准库。可以在 `scripts/rules.py` 中补充目录归属，在 `scripts/purpose.py` 中补充文件用途和清理规则。

## 用作 Codex Skill

把仓库里的 `windows-drive-audit` 整个文件夹复制到 Codex 的用户 skills 目录，例如 `%USERPROFILE%\.codex\skills\windows-drive-audit`，再重新打开 Codex。可以输入 `$windows-drive-audit 扫描 D 盘，对比上次，列出最大的新增文件和清理建议`。通过 Codex 使用 Skill 时，Codex 照常使用你已配置的模型。

## 统计口径与隐私

- 程序读取目录元数据和本机应用登记。目录名推断与已登记软件都有单独的依据。所有清理结论供人工审核，扫描器本身只生成报告。
- NTFS 实际占用按文件标识去重。父目录包含下层文件，做加总时使用「仅本层」。其他文件系统显示逻辑文件大小，卷级差额显示为不适用。
- 无权限目录与重解析点会标记在清册里。受保护的 WindowsApps 目录按本机登记尝试读取可访问的子目录。卷级差额可能包括受保护的内容、文件系统维护数据和扫描期间的变化。
- 文件变化按路径和逻辑长度判断，不读取文件内容。新增表示上次没看到这条路径，已消失表示本次没看到。相同路径被等长替换、扫描间创建又删除的文件不会列出。NTFS 依据文件标识与创建时间推测移动或更名，不能配对的路径可能分别列为新增与消失。读取受限或标识存在多种配对的变化单列为待核实。待配对标识超过 25 万时，超出部分也会列为待核实。
- 稀疏文件、压缩、硬链接和盘级维护空间都会影响磁盘占用。新增文件的逻辑大小不能直接当作可以释放的空间。文件建议由目录归属、文件名和路径结构推测，无法证明具体由哪个进程写入，也无法判断你是否还需要。先确认任务已结束、资料有备份，再使用对应清理入口。
- 文件快照包含路径、文件大小、NTFS 文件标识和创建时间。扫描器不上传数据。注意你选择的保存目录可能由其他软件同步。

## 构建 Windows x64 独立版

在 Windows x64 以 Python 3.12+ 建立独立构建环境，并安装 [PyInstaller](https://pyinstaller.org/en/stable/usage.html)。在仓库根目录运行：

```powershell
python -m PyInstaller --clean --onefile --name WindowsDriveAudit --add-data "windows-drive-audit/assets/report.html:assets" windows-drive-audit/scripts/drive_audit.py
python -m PyInstaller --clean --onefile --windowed --name ManageStorage windows-drive-audit/scripts/manage.py
```

生成文件位于 `dist`。运行 `python -B -m unittest discover -s tests -v` 可用合成快照和临时测试目录验证差异计算与迁移保护。项目使用 [MIT 许可证](LICENSE)。

## English

Use `ManageStorage.exe` or `WindowsDriveAudit.exe --manage` for opt-in Hub cache migration, Codex output archiving, download location guidance and report settings. Originals remain in place until a separate confirmation. Revert and release are available only while the operation is open.

Download the x64 executable from Releases and double-click to scan C:, or run `WindowsDriveAudit.exe --drive D:`. Scan again to compare with the previous local snapshot and see new, growing, shrinking, missing or moved paths. The offline HTML previews the largest changes. The ZIP files contain complete CSV exports. No AI account, API key or network access is required to scan. The source version requires Python 3.12+ on Windows.
