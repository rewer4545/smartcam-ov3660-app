@echo off
setlocal
title Smart Cam OV3660 - Mo truy cap 4G (Cloudflare Tunnel)
echo ============================================================
echo   SMART CAM OV3660 - MO TRUY CAP TU XA 4G (KHONG CAN TAILSCALE)
echo ============================================================
echo.
where cloudflared >nul 2>nul
if errorlevel 1 (
    echo [!] Chua cai Cloudflare Tunnel ^(cloudflared^).
    echo     Chay lenh sau 1 lan duy nhat trong PowerShell/CMD:
    echo.
    echo       winget install --id Cloudflare.cloudflared --exact
    echo.
    echo     Sau khi cai xong, mo lai tep MO_TRUY_CAP_4G.cmd nay.
    pause
    exit /b 1
)
echo [i] Hay dam bao CHAY_P1_P5.cmd dang chay o cua so khac ^(cong 8000^).
echo [i] Cho 5 giay de nhan link https://xxxx.trycloudflare.com
echo [i] Dan link do vao muc "Ra ngoai - Dung 4G" trong app Smart Cam OV3660 tren Android.
echo     ^(Nhan Ctrl+C de dong truy cap 4G khi khong dung nua.^)
echo.
cloudflared tunnel --url http://127.0.0.1:8000
pause
