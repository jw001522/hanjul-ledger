@echo off
cd /d "%~dp0"
if not exist runtime mkdir runtime
echo stop>runtime\stop.request
echo Stop requested. Records remain in SQLite.
pause
