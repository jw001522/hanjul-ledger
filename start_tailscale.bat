@echo off
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe call setup.bat
if errorlevel 1 exit /b 1
.venv\Scripts\python.exe start.py --mode tailscale
pause
