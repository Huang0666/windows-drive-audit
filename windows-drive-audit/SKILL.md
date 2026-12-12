---
name: windows-drive-audit
description: Scan a local Windows drive, compare snapshots to find newly visible and growing files, and explain per-folder disk usage, software ownership, and cleanup options. Use when C or another drive is filling up, the user asks what changed between scans, or wants cleanup candidates for review.
---

# Windows Drive Audit

Run `python -B scripts/drive_audit.py --drive C: --no-open` from this skill's folder. Use the selected drive letter, defaulting to C:. The source runner uses Python 3.12+ and its standard library. A portable Windows executable can run the same scanner without Python.

Reuse the same report base (default `%USERPROFILE%\Documents\WindowsDriveAudit` or `--output-dir <base>`). Each run saves a timestamped folder. The scanner automatically compares with the latest completed snapshot matching the drive letter, volume serial and file system. To choose a specific previous run, pass `--baseline <previous-scan-folder>`. Keep `scan.json` and `snapshot.jsonl.gz` together. The first scan establishes a baseline. Version 1.0 directory totals cannot identify old individual files.

Return the HTML and ZIP paths printed by the command. For changes, report both timestamps, the change in Windows used space, and the largest new paths and growing files. The HTML contains a limited preview. Read `files.csv` and `folders.csv` in `changes.csv.zip` for all changes. File differences use logical bytes per path and folder differences count direct files only. Moves, hard links and changes in read access can affect path counts. A new path alone does not justify deletion. Keep reports and snapshots local unless the user authorizes sharing them. They contain private paths and filenames.

Explain ownership using the reported evidence. Installed-app registration is stronger evidence than a folder-name clue. Treat a parent's total as inclusive of descendants, and use the direct-file byte column for additive rollups. Disk usage is a separate volume-level reading. Some folders are protected or redirected, and the difference between drive usage and summed NTFS file allocations is unassigned. Other file systems report logical file sizes.

The scanner reads metadata and recommends actions. A cleanup request is a separate operation. Treat mixed application data, backups, system stores and unknown names accordingly, and respect the user's authorization and normal Windows tools before any change.
