---
name: windows-drive-audit
description: Scan local Windows drives, compare new or growing files and explain their purpose and cleanup safety. Use to investigate disk usage, review cleanup candidates, move Hugging Face Hub caches, archive Codex outputs or change future download and report locations.
---

# Windows Drive Audit

Run `python -B scripts/drive_audit.py --drive C: --no-open` from this skill's folder. Use the selected drive letter, defaulting to C:. The source runner uses Python 3.12+ and its standard library. A portable Windows executable can run the same scanner without Python.

Reuse the same report base (default `%USERPROFILE%\Documents\WindowsDriveAudit` or `--output-dir <base>`). Each run saves a timestamped folder. The scanner automatically compares with the latest completed snapshot matching the drive letter, volume serial and file system. To choose a specific previous run, pass `--baseline <previous-scan-folder>`. Keep `scan.json` and `snapshot.jsonl.gz` together. The first scan establishes a baseline. Version 1.0 directory totals cannot identify old individual files.

Return the HTML and ZIP paths printed by the command. For changes, report both timestamps, the change in Windows used space, and the largest new paths and growing files. The HTML contains a limited preview. Read `files.csv` and `folders.csv` in `changes.csv.zip` for all changes. File differences use logical bytes per path and folder differences count direct files only. Moves, hard links and changes in read access can affect path counts. A new path alone does not justify deletion. Keep reports and snapshots local unless the user authorizes sharing them. They contain private paths and filenames.

Explain ownership using the reported evidence. Installed-app registration is stronger evidence than a folder-name clue. Treat a parent's total as inclusive of descendants, and use the direct-file byte column for additive rollups. Disk usage is a separate volume-level reading. Some folders are protected or redirected, and the difference between drive usage and summed NTFS file allocations is unassigned. Other file systems report logical file sizes.

Explain file-level advice using the disposition, purpose, evidence, reason and action in `files.csv`. Paths provide clues, not proof of the writing process. Keep unknown, protected and active data. Distinguish change in size from current footprint and estimated recoverable space.

## Storage management

Use `python -B scripts/drive_audit.py --manage`, `ManageStorage.cmd` or the portable `ManageStorage.exe` for the separate GUI. The scanner never moves files. A preview is read-only. Confirm the intended source, destination and authorization before any copy, change to user settings or permanent release. Ask the user to close writers before migration. Copying preserves originals until separately confirmed release. Revert and release are available in the same open operation only.

The Hub workflow verifies contents and switches the user-level `HF_HUB_CACHE` for restarted applications. Custom cache paths can override this. Keep user credentials, application configuration and sessions in place. Codex archiving only covers selected completed visualization subfolders and project outputs. Removing originals can break links. Downloads, installed programs, app caches and scan report locations are independent.
