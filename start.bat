@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
title VideoLab
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
if not defined VIDEOLAB_AUTH set "VIDEOLAB_AUTH=0"
if not defined VIDEOLAB_COOKIE_SECURE set "VIDEOLAB_COOKIE_SECURE=0"
if not defined VIDEOLAB_PORT set "VIDEOLAB_PORT=5000"
set "VIDEOLAB_CLOUD=0"
set "VIDEOLAB_MAX_WORKERS="
set "VIDEOLAB_MAX_UPLOAD_MB="
set "VENV_PY=%~dp0.venv\Scripts\python.exe"

if exist "%VENV_PY%" (
    "%VENV_PY%" --version >nul 2>nul
    if errorlevel 1 set "VENV_PY="
)

if not defined VENV_PY (
    echo [VideoLab] Creating Python virtual environment...
    set "BASE_PY="
    where py >nul 2>nul
    if not errorlevel 1 set "BASE_PY=py -3"
    if not defined BASE_PY (
        if exist "%LOCALAPPDATA%\Programs\Thonny\python.exe" set "BASE_PY=%LOCALAPPDATA%\Programs\Thonny\python.exe"
    )
    if not defined BASE_PY (
        where python >nul 2>nul
        if not errorlevel 1 set "BASE_PY=python"
    )
    if not defined BASE_PY goto :no_python
    %BASE_PY% -m venv .venv
    if errorlevel 1 goto :venv_failed
    set "VENV_PY=%~dp0.venv\Scripts\python.exe"
)

"%VENV_PY%" -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
if errorlevel 1 goto :python_too_old

"%VENV_PY%" -c "import flask, cv2, numpy, yt_dlp, waitress" >nul 2>nul
if errorlevel 1 (
    echo [VideoLab] Installing dependencies from requirements.txt...
    "%VENV_PY%" -m pip install --upgrade pip
    "%VENV_PY%" -m pip install -r requirements.txt
    if errorlevel 1 goto :deps_failed
)

set "FFOK="
if exist "tools\ffmpeg" (
    for /r "tools\ffmpeg" %%F in (ffmpeg.exe) do set "FFOK=1"
)
if not defined FFOK (
    where ffmpeg >nul 2>nul
    if not errorlevel 1 set "FFOK=1"
)
if not defined FFOK (
    echo.
    echo [VideoLab] WARNING: FFmpeg was not found.
    echo Place ffmpeg.exe and ffprobe.exe in tools\ffmpeg\bin
    echo or install FFmpeg and add it to PATH, then restart.
    echo.
)

if not exist "%~dp0temp" mkdir "%~dp0temp"
set "TMP=%~dp0temp"
set "TEMP=%~dp0temp"

echo [VideoLab] Starting server...
echo Keep this window open while using VideoLab.
echo Open the URL printed below (default: http://127.0.0.1:5000).
echo If the browser does not open, paste that URL into the address bar manually.
echo Press Ctrl+C to stop the server.
echo.
"%VENV_PY%" app.py
set "EXITCODE=%ERRORLEVEL%"
if not "%EXITCODE%"=="0" (
    echo.
    echo [VideoLab] Server stopped with exit code %EXITCODE%.
    pause
)
exit /b %EXITCODE%

:no_python
echo.
echo [VideoLab] Python 3.10+ was not found.
echo Install Python from https://www.python.org/downloads/windows/
echo and tick "Add python.exe to PATH", then run start.bat again.
echo.
pause
exit /b 1

:python_too_old
echo.
echo [VideoLab] The selected Python environment is older than 3.10.
echo Install Python 3.10+ (3.11+ recommended for the newest yt-dlp),
echo delete .venv, then run setup.bat before start.bat.
echo.
pause
exit /b 1

:venv_failed
echo.
echo [VideoLab] Could not create the virtual environment.
echo Delete the .venv folder and try again.
echo.
pause
exit /b 1

:deps_failed
echo.
echo [VideoLab] Dependency installation failed.
echo Check your internet connection, then run:
echo   .venv\Scripts\python.exe -m pip install -r requirements.txt
echo.
pause
exit /b 1
