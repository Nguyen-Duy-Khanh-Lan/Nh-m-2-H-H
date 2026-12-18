@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Chua co .venv. Chay install_windows.bat truoc.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" check_source.py
if errorlevel 1 (
  pause
  exit /b 1
)
".venv\Scripts\python.exe" app.py
set "BV_EXIT=%ERRORLEVEL%"
pause
exit /b %BV_EXIT%
