@echo off
title Foto ve Video Arsivleyici Durdurucu
chcp 65001 > nul
echo ====================================================================
echo             FOTO VE VIDEO ARSIVLEYICI DURDURUCU
echo ====================================================================
echo.

set found=0
for /f "tokens=5" %%a in ('netstat -aon ^| findstr :8000 ^| findstr LISTENING') do (
    echo Sunucu PID %%a uzerinde calisiyor. Durduruluyor...
    taskkill /f /pid %%a >nul 2>&1
    set found=1
)

if %found%==1 (
    echo Sunucu basariyla durduruldu.
) else (
    echo Port 8000 uzerinde calisan bir sunucu bulunamadi. Sunucu zaten kapali olabilir.
)

echo.
pause
