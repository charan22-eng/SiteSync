@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>&1
if %errorlevel% equ 0 (
    py -3 run.py --open
) else (
    python run.py --open
)
if errorlevel 1 pause
