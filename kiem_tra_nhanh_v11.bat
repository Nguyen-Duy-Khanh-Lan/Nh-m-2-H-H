@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Khong tim thay .venv. Hay cai dat bang install_windows.bat.
  pause
  exit /b 1
)
echo Hay mo run_v11.bat trong mot cua so khac truoc khi kiem tra.
".venv\Scripts\python.exe" kiem_tra_nhanh_v11.py
if errorlevel 1 (
  echo Mot so muc chua dat. Xem dong [LOI] phia tren.
) else (
  echo Da hoan thanh kiem tra API va du lieu.
)
pause
