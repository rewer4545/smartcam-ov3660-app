@echo off
setlocal
title Nap firmware ESP32-S3 OV3660
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0windows\nap_firmware.ps1"
set "OV_EXIT=%ERRORLEVEL%"
pause
exit /b %OV_EXIT%
