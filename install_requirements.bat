@echo off
setlocal
cd /d "%~dp0"
py -3 -m pip install --upgrade pip
if errorlevel 1 goto failed
py -3 -m pip install -r requirements.txt
if errorlevel 1 goto failed
echo.
echo Dependencies installed.
pause
exit /b 0
:failed
echo.
echo Installation failed. Check Python and pip.
pause
exit /b 1
