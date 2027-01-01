@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PY=..\venv\Scripts\python.exe
if not exist "%PY%" (
  echo [ERROR] venv python not found: %PY%
  echo Please check that finance\venv exists.
  pause
  exit /b 2
)
if "%~1"=="" (
  "%PY%" -m tools.l1_intake.cli run
) else (
  "%PY%" -m tools.l1_intake.cli %*
)
echo.
pause
