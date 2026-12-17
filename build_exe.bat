@echo off
cd /d "%~dp0"
py -3 prepare_sounds.py
py -3 -m PyInstaller --noconfirm --clean --windowed --name "KK3 MAX Flow" --icon "assets\app_icon.ico" --add-data "assets;assets" --add-data "fonts;fonts" --collect-all PySide6 --collect-all shiboken6 main.py
if errorlevel 1 exit /b 1
echo EXE output: dist\KK3 MAX Flow\KK3 MAX Flow.exe
pause
