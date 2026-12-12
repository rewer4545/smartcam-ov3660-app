# Tự động dò cổng COM ESP32-S3, biên dịch bản mới nhất và nạp vào bo (không cần cấu hình tay)
param(
    [string]$Port = "",
    [switch]$CompileOnly
)
$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
$sketch = Join-Path $root "firmware\OV3660_P1"
$cli = "C:\Program Files\Arduino CLI\arduino-cli.exe"
if (-not (Test-Path -LiteralPath $cli)) {
    $found = Get-Command arduino-cli -ErrorAction SilentlyContinue
    if ($found) { $cli = $found.Source }
    else { throw "Khong tim thay arduino-cli. Hay cai Arduino CLI hoac nap bang Arduino IDE." }
}

# Tìm thư viện PubSubClient ở đường dẫn ASCII sạch
$libCandidates = @(
    "D:\Data_Arduino_Library\libraries\libraries",
    "$env:LOCALAPPDATA\Arduino15\libraries"
)
$libDir = $libCandidates | Where-Object { Test-Path (Join-Path $_ "PubSubClient") } | Select-Object -First 1
if (-not $libDir) {
    Write-Host "[i] Dang cai thu vien PubSubClient@2.8..."
    & $cli lib install "PubSubClient@2.8"
    if ($LASTEXITCODE -ne 0) { throw "Khong cai duoc PubSubClient." }
}

$isNativeUsb = $true
if (-not $CompileOnly) {
    if (-not $Port) {
        $pnp = Get-CimInstance Win32_PnPEntity -Filter "Name LIKE '%(COM%)'" -ErrorAction SilentlyContinue
        $esp = $pnp | Where-Object { $_.DeviceID -match 'VID_303A' } | Select-Object -First 1
        if (-not $esp) {
            $esp = $pnp | Where-Object { $_.Name -match 'CH340|CP210|USB-SERIAL|Silicon Labs|USB Serial' } | Select-Object -First 1
            if ($esp) { $isNativeUsb = $false }
        }
        if (-not $esp) {
            Write-Host ""
            Write-Host "[!] CHUA THAY BO ESP32-S3 CAM VAO MAY TINH!" -ForegroundColor Yellow
            Write-Host "    - Hay cam cap USB du lieu (khong dung cap chi sac) vao cong USB tren bo ESP32-S3."
            Write-Host "    - Neu dang cam nguon 5V roi vao chan 5V, hay RUT NGUON 5V ROI truoc khi cam USB."
            Write-Host "    - Cam xong, chay lai NAP_FIRMWARE_ESP32.cmd nay."
            exit 2
        }
        if ($esp.Name -match '\((COM\d+)\)') { $Port = $Matches[1] }
        Write-Host "[OK] Da phat hien bo ESP32-S3 tai $Port ($($esp.Name))" -ForegroundColor Green
    }
}

$usbOpts = if ($isNativeUsb) { "USBMode=hwcdc,CDCOnBoot=cdc" } else { "USBMode=default,CDCOnBoot=default" }
$fqbn = "esp32:esp32:esp32s3:PSRAM=opi,FlashSize=16M,PartitionScheme=app3M_fat9M_16MB,$usbOpts"
Write-Host "[1/2] Bien dich firmware OV3660_P1 ($fqbn)..." -ForegroundColor Cyan

$compileArgs = @("compile", "--fqbn", $fqbn)
if ($libDir) { $compileArgs += @("--libraries", $libDir) }
$compileArgs += $sketch
& $cli @compileArgs
if ($LASTEXITCODE -ne 0) { throw "Bien dich that bai." }

if ($CompileOnly) {
    Write-Host "[OK] Bien dich thanh cong!" -ForegroundColor Green
    exit 0
}

Write-Host "[2/2] Dang nap firmware vao ESP32-S3 tren cong $Port..." -ForegroundColor Cyan
Write-Host "      (Dong Arduino IDE Serial Monitor truoc neu dang mo!)"
& $cli upload -p $Port --fqbn $fqbn $sketch
if ($LASTEXITCODE -ne 0) {
    Write-Host ""
    Write-Host "[!] Nap that bai. Thu giu nut BOOT, bam nha nut RST, roi tha BOOT, sau do chay lai." -ForegroundColor Yellow
    exit 1
}

Write-Host ""
Write-Host "============================================================" -ForegroundColor Green
Write-Host "  DA NAP FIRMWARE THANH CONG LEN ESP32-S3 ($Port)!" -ForegroundColor Green
Write-Host "  - Cau hinh chan: PIR=GPIO 47 | Relay coi=GPIO 21 (muc cao)" -ForegroundColor Green
Write-Host "  - Wi-Fi da luu trong NVS duoc giu nguyen." -ForegroundColor Green
Write-Host "  - Neu doi Wi-Fi / IP laptop, chay them cai_camera.cmd." -ForegroundColor Green
Write-Host "============================================================" -ForegroundColor Green
