@echo off
setlocal
cd /d "%~dp0"
py -3 prepare_sounds.py
py -3 main.py --tray
if errorlevel 1 pause
