@echo off
REM Build a standalone EmbroideryStudio.exe (no Python needed on the target PC).
REM Requires Python 3.10+ from python.org (tick "Add python.exe to PATH").
setlocal
cd /d "%~dp0"

if not exist .venv (
    py -3 -m venv .venv || python -m venv .venv || goto :error
)
call .venv\Scripts\activate.bat || goto :error
python -m pip install --upgrade pip || goto :error
python -m pip install -r requirements.txt pyinstaller || goto :error

pyinstaller --noconfirm --clean --onefile --windowed ^
    --name EmbroideryStudio ^
    --icon assets\icon.ico ^
    --add-data "assets;assets" ^
    embroidery_studio.py || goto :error

echo.
echo Done:  dist\EmbroideryStudio.exe
echo Optional: compile installer.iss with Inno Setup to make a setup program.
goto :eof

:error
echo.
echo Build failed. See the messages above.
exit /b 1
