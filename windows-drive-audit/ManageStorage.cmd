@echo off
setlocal
where py.exe >nul 2>&1
if not errorlevel 1 (
    py -3 -B "%~dp0scripts\drive_audit.py" --manage
) else (
    python -B "%~dp0scripts\drive_audit.py" --manage
)
if errorlevel 1 pause
