@echo off
setlocal
title instagram_post_scraper
cd /d "%~dp0"

set "PY=%~dp0.venv\Scripts\python.exe"
set "SETUP=%~dp0setup_env.ps1"

if not exist "%SETUP%" (
    echo [ERR] File setup_env.ps1 tidak ditemukan di folder aplikasi.
    pause
    exit /b 1
)

powershell -NoProfile -ExecutionPolicy Bypass -File "%SETUP%"
if errorlevel 1 (
    echo.
    echo Persiapan environment gagal. Cek pesan di atas lalu coba jalankan lagi.
    pause
    exit /b 1
)

"%PY%" "%~dp0instagram_post_scraper.py" %*
set "EXIT_CODE=%ERRORLEVEL%"
if not "%EXIT_CODE%"=="0" (
    echo.
    echo Aplikasi berhenti dengan kode %EXIT_CODE%.
    pause
)
exit /b %EXIT_CODE%
