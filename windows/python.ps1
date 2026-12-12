function Get-OvPythonPath {
    param([string]$Command, [string[]]$Prefix = @())
    # The store placeholder may open an application instead of running Python.
    $found = Get-Command $Command -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $found) { return }
    if ($found.Path -like '*\Microsoft\WindowsApps\python.exe' -and $found.Path -notlike '*PythonSoftwareFoundation*') { return }
    $check = "import sys,struct; assert (3,10)<=sys.version_info[:2]<=(3,13) and struct.calcsize('P')==8; print(sys.executable)"
    $saved = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        $answer = & $found.Path @Prefix -c $check 2>$null
        if ($LASTEXITCODE -eq 0 -and $answer -and (Test-Path -LiteralPath ([string]$answer))) {
            return [string]$answer
        }
    } finally { $ErrorActionPreference = $saved }
}

function Initialize-OvPython {
    param([string]$Root, [switch]$Background)
    $venv = Join-Path $Root '.venv'
    $python = Join-Path $venv 'Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python)) {
        if ($Background) { throw 'Chạy cai_dat.cmd một lần để cài Python cho dự án.' }
        $basePython = $null
        foreach ($version in @('-3.13','-3.12','-3.11','-3.10')) {
            $basePython = Get-OvPythonPath 'py.exe' @($version)
            if ($basePython) { break }
        }
        if (-not $basePython) { $basePython = Get-OvPythonPath 'python.exe' }
        if (-not $basePython) { throw 'Cài Python Windows 64-bit phiên bản 3.10 đến 3.13 từ python.org/downloads/windows, chọn Python Launcher hoặc Add python.exe to PATH, rồi mở lại cai_dat.cmd.' }
        & $basePython -m venv $venv
        if ($LASTEXITCODE -ne 0) { throw 'Không tạo được môi trường Python. Giải nén vào thư mục có quyền ghi rồi thử lại.' }
    }
    if (-not (Get-OvPythonPath $python)) { throw 'Môi trường .venv hiện tại không dùng Python 64-bit 3.10–3.13. Đổi tên thư mục .venv để giữ bản cũ, sau đó chạy lại cai_dat.cmd.' }
    $probe = "import cv2, numpy, paho.mqtt.client, serial; from importlib.metadata import version; assert (cv2.__version__,numpy.__version__,version('paho-mqtt'),serial.VERSION)==('4.11.0','2.2.6','2.1.0','3.5')"
    $saved = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        & $python -c $probe 2>$null
        $ready = $LASTEXITCODE -eq 0
    } finally { $ErrorActionPreference = $saved }
    if (-not $ready) {
        if ($Background) { throw 'Chạy cai_dat.cmd để cài lại các thư viện còn thiếu.' }
        & $python -m pip install --disable-pip-version-check -r (Join-Path $Root 'requirements-p5.txt') | Out-Host
        if ($LASTEXITCODE -ne 0) { throw 'Cài thư viện thất bại. Kiểm tra Internet và chạy lại cai_dat.cmd.' }
        & $python -c $probe
        if ($LASTEXITCODE -ne 0) { throw 'Đã cài gói nhưng Python không nạp được OpenCV, NumPy hoặc MQTT. Xem lỗi bên trên.' }
    }
    return $python
}
