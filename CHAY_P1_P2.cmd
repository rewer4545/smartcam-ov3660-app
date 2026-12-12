@echo off
setlocal
pushd "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    where py >nul 2>&1
    if errorlevel 1 (
        python -m venv .venv
    ) else (
        py -3 -m venv .venv
    )
    if errorlevel 1 goto :failed
)
set "CAM_PY=.venv\Scripts\python.exe"
"%CAM_PY%" -c "import cv2, numpy; assert cv2.__version__ == '4.11.0' and numpy.__version__ == '2.2.6'" >nul 2>&1
if errorlevel 1 (
    "%CAM_PY%" -m pip install --disable-pip-version-check -r requirements-p2.txt
    if errorlevel 1 goto :failed
)
echo Nhap cung token voi CAMERA_TOKEN trong settings.h. Khi go, token se duoc an.
"%CAM_PY%" -X utf8 server\server.py --bind 0.0.0.0 --p2
if errorlevel 1 goto :failed
popd
exit /b 0

:failed
echo Xem loi o tren. Can Windows 64-bit, Python 3.10-3.13 va giai nen day du thu muc.
pause
popd
exit /b 1
