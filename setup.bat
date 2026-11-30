@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
title VideoLab Setup
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "VENV_PY=%~dp0.venv\Scripts\python.exe"

echo [VideoLab] Kiểm tra môi trường...
if exist "%VENV_PY%" (
    "%VENV_PY%" --version >nul 2>nul
    if not errorlevel 1 goto :deps
)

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

echo [VideoLab] Tạo virtual environment .venv ...
%BASE_PY% -m venv .venv
if errorlevel 1 goto :venv_failed
set "VENV_PY=%~dp0.venv\Scripts\python.exe"

:deps
"%VENV_PY%" -c "import sys; sys.exit(0 if sys.version_info >= (3,11) else 1)"
if errorlevel 1 goto :python_too_old
echo [VideoLab] Cài đặt/cập nhật dependencies từ requirements.txt ...
"%VENV_PY%" -m pip install --upgrade pip
"%VENV_PY%" -m pip install -r requirements.txt
if errorlevel 1 goto :deps_failed

echo [VideoLab] Kiểm tra FFmpeg ...
set "FFOK="
if exist "tools\ffmpeg" (
    for /r "tools\ffmpeg" %%F in (ffmpeg.exe) do set "FFOK=1"
)
if not defined FFOK (
    where ffmpeg >nul 2>nul
    if not errorlevel 1 set "FFOK=1"
)
if not defined FFOK (
    echo [VideoLab] WARNING: Chưa thấy FFmpeg. Dat ffmpeg.exe/ffprobe.exe vao tools\ffmpeg\bin
    echo           hoac dat FFMPEG_PATH / FFPROBE_PATH truoc khi chay start.bat.
) else (
    echo [VideoLab] FFmpeg: OK
)

echo.
echo [VideoLab] Setup hoan tat. Chay start.bat de khoi dong ung dung.
pause
exit /b 0

:no_python
echo [VideoLab] Khong tim thay Python 3.11+. Khong cai dat tu dong.
echo Cai Python 3.11+ thu cong tu python.org, tick "Add Python to PATH".
pause
exit /b 1

:python_too_old
echo [VideoLab] Python hien tai duoi 3.11. yt-dlp stable 2026.11.23 yeu cau Python 3.11+.
echo Hay cap nhat Python hoac tao lai .venv bang Python 3.11+, roi chay setup.bat.
pause
exit /b 1

:venv_failed
echo [VideoLab] Khong tao duoc .venv. Xoa thu muc .venv roi thu lai.
pause
exit /b 1

:deps_failed
echo [VideoLab] Cai dat that bai. Kiem tra ket noi mang va chay lai setup.bat.
pause
exit /b 1
