@echo off
chcp 65001 >nul
title L1 Intake - DRY RUN (no files will be changed)
cd /d "%~dp0"
set PY=..\venv\Scripts\python.exe
if not exist "%PY%" (
  echo [ERROR] venv python not found: %PY%
  echo Please check that finance\venv exists.
  pause
  exit /b 2
)
echo.
echo ===  L1 Intake - DRY RUN  ===
echo   Processes everything in inbox\ WITHOUT writing any file.
echo   First run may take 10-20 minutes (about 145 pages go to the model).
echo.
"%PY%" -m tools.l1_intake.cli run --dry-run %*
echo.
echo   [DONE] Results are in the runs\ folder (open the newest one).
pause
