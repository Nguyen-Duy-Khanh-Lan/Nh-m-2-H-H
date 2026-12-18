@echo off
cd /d "%~dp0"
echo [1/3] Kiem tra moi truong Python 3.12 / 3.13...
if exist ".venv\Scripts\python.exe" (
  echo Da co moi truong .venv; giu nguyen va cap nhat thu vien.
) else (
  py -3.12 -m venv .venv
  if errorlevel 1 (
    py -3.13 -m venv .venv
    if errorlevel 1 (
      py -3 -m venv .venv
      if errorlevel 1 goto fail
    )
  )
)
echo Kiem tra day du ma nguon...
".venv\Scripts\python.exe" check_source.py
if errorlevel 1 goto fail
echo [2/3] Cai thu vien...
.venv\Scripts\python.exe -m pip install --upgrade pip
if errorlevel 1 goto fail
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto fail
if not exist ".env" copy ".env.example" ".env" >nul
echo [3/3] Hoan tat! Mo .env de dien GEMINI_API_KEY cua ban.
echo Sau do chay run_v11.bat.
pause
exit /b 0
:fail
echo Cai dat that bai. Hay xem loi tren man hinh va lam theo README.md.
pause
exit /b 1
