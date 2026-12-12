# Windows Drive Audit

从磁盘扫描结果中找出新增和变大的文件，查看用途、判断理由与处理建议。勾选文件后可以迁移到其他位置或移入 Windows 回收站。**首次使用就能整理早已存在的文件。** 扫描只读，数据保存在本机，不需要大模型 API。

## 一键运行

只需下载一个程序，在 Windows 10 或 11 x64 双击即可使用。两个独立版都包含运行时。

- [ManageStorage.exe](https://github.com/Huang0666/windows-drive-audit/releases/latest/download/ManageStorage.exe) 直接打开「文件管理」。在同一个窗口扫描、比较、选择并处理文件。
- [WindowsDriveAudit.exe](https://github.com/Huang0666/windows-drive-audit/releases/latest/download/WindowsDriveAudit.exe) 默认只读扫描 C 盘并打开本地 HTML 报告。在 PowerShell 运行 `.\WindowsDriveAudit.exe --manage` 可打开同一个管理器。要只扫描 D 盘，可运行以下命令。

```powershell
.\WindowsDriveAudit.exe --drive D:
```

第一次运行生成本次目录清册并保存文件快照。过一段时间再次双击，程序会自动匹配相同盘符、卷序列号和文件系统的最近一次完整扫描。旧版 v1.0 只记录目录统计，升级后首次扫描会建立文件级基线。独立版尚未签名，可以用发布页的 SHA-256 核对下载文件。

## 从扫描结果整理文件

1. 双击管理器。若已有记录，会加载最近一次完整扫描。也可从下拉列表切换历史记录，或点「打开扫描目录」选择包含 `scan.json` 和 `snapshot.jsonl.gz` 的文件夹。已有 v1.1、v1.2 文件快照可以直接用。保留同次的 `changes.csv.zip` 才能查看对应的新增、变大等分类。
2. 选择盘符，点「扫描并对比」。首次选择「全部文件」就能找出下载工具以前的资料。再次扫描后，「新增」列出此前没有的路径，「变大」显示原有路径增长量，「原有」包括两次都存在的同路径文件。仅凭首份记录无法还原此前的增删历史。
3. 按大小筛选，输入文件名、路径或归属并点「查找」。例如，找出本次新增的压缩包可选「新增」并查找 `.zip`。找以前的录像可选「全部文件」，设置「≥ 100 MiB」，再搜索 `.mp4`。点一行看完整路径、用途和理由。网页的「复制文件路径」也可用于搜索。
4. 勾选文件左侧方框，或用「勾选本页」。切换筛选和翻页时保留选择，点「已选」复核。也可直接「添加本地文件」多选普通文件，无需历史记录。
5. 点「预览迁移」并选择上级目录，或点「预览移入回收站」。逐项核对可处理路径、总大小、目标和跳过原因。只有在预览窗口明确确认后才执行。重新扫描可查看处理后的变化，历史快照不会被改写。

**普通文件的迁移方式**  在选定目录下新建 `WindowsDriveAudit-时间-随机值`，按来源盘符和相对路径保存，避免同名覆盖。开始前先关闭使用这些文件的程序。程序会复核卷、文件标识、创建时间和大小，整批复制并验证每个文件及其数据流的 SHA-256 后，再逐一把源文件送入回收站。若途中遇错会停止，保留已复制的文件，并提示检查部分处理结果。移动会使原路径的引用失效，也不会更改应用的默认位置。

**回收站仍占用源盘空间。** 可从 Windows 回收站恢复原件，确认副本可用后再自行决定何时清空。程序不会自动清空回收站。普通文件功能不会在回收失败后尝试永久删除。建议选择本人使用的本地非共享目录，备份重要文件。

文件操作支持本机固定 NTFS 盘上的普通文件。可浏览的记录多于可直接处理的文件。系统组件、已登记的应用目录、敏感配置、数据库、只读、链接、多硬链、云占位和占用中的文件等会被拦截。请通过对应应用处理相关数据。管理器临时建立本地索引，关闭后释放。表格每页 100 个文件，不受 HTML 预览条数限制。

也可以直接打开指定快照。

```powershell
.\ManageStorage.exe --scan-folder "E:\Audit\D-20260101-120000-abcd1234"
```

## 专用工具和存储位置

以下工具适合需要按目录整套处理或调整后续保存位置的情况。报告中的「常用位置与存储设置」列出常用路径与各盘可用空间。

| 入口 | 用法与影响 |
| --- | --- |
| 模型缓存 | 暂停下载和模型服务，选择目标盘或上级目录，点击「预览迁移方案」。确认大小与路径后开始复制。还没有缓存时，可以先设置今后的默认位置。 |
| Codex 归档 | 只选择已完成的 `visualizations` 子目录，或 `Documents\Codex` 下项目的 `outputs`。保留仍需原路径的文件，移除原件会影响原会话中的链接。新项目可以直接在其他盘的工作目录中开始。 |
| 下载与安装 | 打开 Windows 下载文件夹的属性，在「位置」页交由 Windows 移动。若浏览器另设了目录，在对应浏览器的下载设置里调整。安装包、应用安装目录和程序缓存各有自己的位置。 |
| 扫描报告 | 选择个人本地文件夹，今后的快照与报告写到新位置。旧记录保留。新目录缺少匹配记录时会尝试上一个报告位置。显式指定 `--output-dir` 时仅查该目录。 |

### 模型缓存和 Codex 归档的单独确认流程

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
python -m PyInstaller --clean --onefile --windowed --name ManageStorage --add-data "windows-drive-audit/assets/report.html:assets" windows-drive-audit/scripts/manage.py
```

生成文件位于 `dist`。运行 `python -B -m unittest discover -s tests -v` 可用合成快照和临时测试目录验证差异计算与迁移保护。项目使用 [MIT 许可证](LICENSE)。

## English

Open `ManageStorage.exe` or `WindowsDriveAudit.exe --manage` to scan a drive, filter added or growing files, browse all files from the very first snapshot, or select local files directly. Review the full selection before moving ordinary files or sending them to the Recycle Bin. Moves verify all copies using SHA-256 before recycling originals. The bin still uses disk space. Special tools for Hub caches and Codex outputs have a separate confirmation and release workflow.

Download the x64 executable from Releases and double-click to scan C:, or run `WindowsDriveAudit.exe --drive D:`. Scan again to compare with the previous local snapshot and see new, growing, shrinking, missing or moved paths. The offline HTML previews the largest changes. The ZIP files contain complete CSV exports. No AI account, API key or network access is required to scan. The source version requires Python 3.12+ on Windows.
