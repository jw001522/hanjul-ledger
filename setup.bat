@echo off
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  py -3.13 -m venv .venv
  if errorlevel 1 py -3 -m venv .venv
  if errorlevel 1 python -m venv .venv
)
if not exist .venv\Scripts\python.exe goto fail
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto fail
.venv\Scripts\python.exe manage.py init --choose-password
if errorlevel 1 goto fail
echo.
echo Setup complete. Use the password you chose to log in.
pause
exit /b 0
:fail
echo Setup failed. See the error above, then run setup.bat again.
pause
exit /b 1
