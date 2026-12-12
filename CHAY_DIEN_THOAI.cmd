@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0windows\dien_thoai.ps1"
set "OV_EXIT=%ERRORLEVEL%"
if not "%OV_EXIT%"=="0" pause
exit /b %OV_EXIT%
