@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Chua co moi truong .venv. Hay chay install_windows.bat truoc.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" kiem_tra_toan_he_thong_v117.py
set CODE=%ERRORLEVEL%
echo.
echo Kiem tra da ket thuc. Ma ket qua: %CODE%
pause
exit /b %CODE%
