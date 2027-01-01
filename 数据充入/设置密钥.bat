@echo off
chcp 65001 >nul
title Set DeepSeek API Key (one-time)
echo.
echo ===  Set DeepSeek API Key  (one-time)  ===
echo.
echo   1. Get your key from DeepSeek open platform (starts with "sk-")
echo   2. It will be saved to your user environment variables (NOT to any file)
echo   3. After saving, NEW windows will use it automatically
echo.
set /p KEY=  Paste your key here and press Enter: 
if "%KEY%"=="" (
  echo.
  echo [X] Nothing entered - cancelled.
  pause
  exit /b 1
)
setx DEEPSEEK_API_KEY "%KEY%" >nul
echo.
echo   [OK] Key saved. Close this window, then double-click the PREVIEW  
echo        script in this folder to test.
echo.
pause
