@echo off
title Foto ve Video Arsivleyici ve Temizleyici
chcp 65001 > nul
echo ====================================================================
echo             FOTO VE VIDEO ARSIVLEYICI VE TEMIZLEYICI
echo ====================================================================
echo.

:: Python Check
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [HATA] Python bu bilgisayarda yuklu degil veya PATH'e eklenmemis!
    echo Lutfen Python'i yukleyin ve PATH secenegini isaretlediginizden emin olun.
    echo.
    pause
    exit /b 1
)

echo Sunucu baslatiliyor...
echo Arayuz otomatik olarak tarayicinizda acilacaktir: http://localhost:8000
echo.
echo [NOT] Bu pencereyi kapatmak sunucuyu (programi) durduracaktir.
echo.
echo --------------------------------------------------------------------

python app.py

if %errorlevel% neq 0 (
    echo.
    echo [HATA] Program calisirken bir hata olustu veya durduruldu.
    echo.
    pause
)
