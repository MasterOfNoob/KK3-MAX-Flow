@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

set "APP_NAME=KK3 MAX Flow"
set "APP_VERSION=1.0.0"
set "DIST_DIR=dist\%APP_NAME%"
set "PORTABLE_ZIP=dist\KK3-MAX-Flow-%APP_VERSION%-win64-portable.zip"
set "SETUP_EXE=dist\KK3-MAX-Flow-Setup-%APP_VERSION%.exe"

echo [1/4] Preparing audio assets...
py -3 prepare_sounds.py
if errorlevel 1 (
    echo ERROR: prepare_sounds.py failed.
    exit /b 1
)

echo [2/4] Building standalone executable with PyInstaller...
py -3 -m PyInstaller --noconfirm --clean --windowed --name "%APP_NAME%" --icon "assets\app_icon.ico" --add-data "assets;assets" --add-data "fonts;fonts" --collect-all PySide6 --collect-all shiboken6 main.py
if errorlevel 1 (
    echo ERROR: PyInstaller build failed.
    exit /b 1
)

echo [3/4] Creating portable GitHub release ZIP...
if exist "%PORTABLE_ZIP%" del /f /q "%PORTABLE_ZIP%"
powershell -NoProfile -Command "Compress-Archive -Path '%DIST_DIR%\*' -DestinationPath '%PORTABLE_ZIP%' -CompressionLevel Optimal"
if errorlevel 1 (
    echo WARNING: Failed to create portable ZIP.
) else (
    echo Portable ZIP: %PORTABLE_ZIP%
)

echo [4/4] Building Windows Setup installer with Inno Setup...
set "ISCC="
for %%P in (
    "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
    "%ProgramFiles%\Inno Setup 6\ISCC.exe"
    "%LocalAppData%\Programs\Inno Setup 6\ISCC.exe"
) do (
    if exist %%P set "ISCC=%%~P"
)
if not defined ISCC (
    where iscc >nul 2>&1
    if not errorlevel 1 set "ISCC=iscc"
)

if defined ISCC (
    "%ISCC%" "installer.iss"
    if errorlevel 1 (
        echo ERROR: Inno Setup compilation failed.
        exit /b 1
    )
    echo.
    echo Installer ready: %SETUP_EXE%
) else (
    echo.
    echo Inno Setup 6 ^(ISCC.exe^) was not found.
    echo Install it once with:  winget install JRSoftware.InnoSetup
    echo Then re-run build_installer.bat to generate: %SETUP_EXE%
)

echo.
echo Done.
pause
