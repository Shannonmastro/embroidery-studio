@echo off
REM Run Embroidery Studio from source (needs Python 3.10+ from python.org).
REM The first run installs the libraries it needs; later runs start straight away.
setlocal
cd /d "%~dp0"
title Embroidery Studio

set "PY="
where py >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if not defined PY (
    where python >nul 2>nul
    if not errorlevel 1 set "PY=python"
)
if not defined PY (
    echo Python was not found. Install it from https://www.python.org/downloads/windows/
    echo and tick "Add python.exe to PATH" in the installer.
    goto :fail
)

if not exist ".venv\installed.ok" (
    echo First run: installing what Embroidery Studio needs. This takes a minute or two...
    if exist ".venv" rmdir /s /q ".venv"
    %PY% -m venv .venv
    if errorlevel 1 goto :fail
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    if errorlevel 1 goto :fail
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 goto :fail
    ".venv\Scripts\python.exe" -c "import tkinter, numpy, PIL, pyembroidery"
    if errorlevel 1 goto :fail
    echo ok> ".venv\installed.ok"
)

echo Starting Embroidery Studio. Keep this window open while you use the app.
".venv\Scripts\python.exe" embroidery_studio.py %*
if errorlevel 1 goto :fail
exit /b 0

:fail
echo.
echo Something went wrong. Please send a screenshot of this window.
pause
exit /b 1
