@echo off
setlocal
cd /d "%~dp0"
title desktop-hands
if exist ".venv\Scripts\python.exe" goto install

set "PY="
if exist "%USERPROFILE%\anaconda3\python.exe" set "PY=%USERPROFILE%\anaconda3\python.exe"
if not defined PY for /f "delims=" %%i in ('where python 2^>nul ^| findstr /v /i WindowsApps') do if not defined PY set "PY=%%i"
if not defined PY (
  echo [!] Python not found. Install Python 3.11 or newer from python.org, then run this again.
  pause
  exit /b 1
)
echo [1/3] Creating a private Python environment with %PY%
"%PY%" -m venv .venv || (echo [!] Could not create the environment. & pause & exit /b 1)

:install
if exist ".venv\installed.flag" fc /b requirements.txt ".venv\installed.flag" >nul 2>nul && goto run
echo [2/3] Installing packages. The first run takes a few minutes.
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv\Scripts\python.exe" -m pip install -r requirements.txt || (echo [!] Package install failed. Send this window's text to Claude. & pause & exit /b 1)
copy /y requirements.txt ".venv\installed.flag" >nul

:run
echo [3/3] Starting.  Ctrl+Alt+H pause / Ctrl+Alt+M switch monitor / Ctrl+Alt+Q quit
".venv\Scripts\python.exe" app.py %*
if errorlevel 1 pause
