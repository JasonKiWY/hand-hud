@echo off
setlocal
cd /d "%~dp0"
title desktop-hands
rem This program uses its own Python environment in the .env folder.
rem It does not touch your Anaconda base environment.
if exist ".env\python.exe" set "PYEXE=%~dp0.env\python.exe"
if exist ".env\Scripts\python.exe" set "PYEXE=%~dp0.env\Scripts\python.exe"
if defined PYEXE goto install

rem Old environment from the first version (built on Anaconda base, caused DLL errors)
if exist ".venv" rmdir /s /q ".venv"

set "CONDA="
if exist "%USERPROFILE%\anaconda3\Scripts\conda.exe" set "CONDA=%USERPROFILE%\anaconda3\Scripts\conda.exe"
if not defined CONDA if exist "%USERPROFILE%\miniconda3\Scripts\conda.exe" set "CONDA=%USERPROFILE%\miniconda3\Scripts\conda.exe"
if not defined CONDA for /f "delims=" %%i in ('where conda 2^>nul') do if not defined CONDA set "CONDA=%%i"
if not defined CONDA goto novenv_conda

echo [1/3] Creating a separate Python 3.11 environment from conda-forge. This takes a minute or two.
call "%CONDA%" create -y -p "%~dp0.env" --override-channels -c conda-forge python=3.11 pip
if not exist ".env\python.exe" (echo [!] Could not create the environment. Send this window's text to Claude. & pause & exit /b 1)
set "PYEXE=%~dp0.env\python.exe"
goto install

:novenv_conda
set "PY="
for /f "delims=" %%i in ('where python 2^>nul ^| findstr /v /i "WindowsApps anaconda miniconda"') do if not defined PY set "PY=%%i"
if not defined PY (
  echo [!] Python not found. Install Python 3.11 or newer from python.org, then run this again.
  pause
  exit /b 1
)
echo [1/3] Creating a Python environment with %PY%
"%PY%" -m venv .env || (echo [!] Could not create the environment. & pause & exit /b 1)
set "PYEXE=%~dp0.env\Scripts\python.exe"

:install
if exist ".env\installed.flag" fc /b requirements.txt ".env\installed.flag" >nul 2>nul && goto run
echo [2/3] Installing packages. The first run takes a few minutes.
"%PYEXE%" -m pip install --upgrade pip >nul
"%PYEXE%" -m pip install -r requirements.txt || (echo [!] Package install failed. Send this window's text to Claude. & pause & exit /b 1)
copy /y requirements.txt ".env\installed.flag" >nul

:run
echo [3/3] Starting.  Ctrl+Alt+H pause / Ctrl+Alt+M switch monitor / Ctrl+Alt+Q quit
"%PYEXE%" app.py %*
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
  echo.
  echo [!] The program stopped with code %RC%. Details are in last_run.log next to start.bat.
  pause
)
