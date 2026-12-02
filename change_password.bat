@echo off
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Run setup.bat first, then open change_password.bat again.
  pause
  exit /b 1
)
.venv\Scripts\python.exe manage.py password
pause
