@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0windows\cai_camera.ps1"
set "OV_EXIT=%ERRORLEVEL%"
pause
exit /b %OV_EXIT%
