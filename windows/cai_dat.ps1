param([ValidateSet('Setup', 'Firewall', 'DiscoveryFirewall', 'Power')][string]$Action = 'Setup')
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'profile.ps1')
. (Join-Path $PSScriptRoot 'python.ps1')

function New-OvSecret {
    $buffer = New-Object byte[] 32
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($buffer) } finally { $rng.Dispose() }
    return [Convert]::ToBase64String($buffer).TrimEnd('=').Replace('+', '-').Replace('/', '_')
}

function Initialize-OvSecrets {
    $settings = @{}
    if (Test-Path -LiteralPath $script:OvProfile) { $settings = Import-Clixml -LiteralPath $script:OvProfile }
    $newValues = [ordered]@{}
    $changed = $false
    foreach ($name in @('CAMERA_TOKEN', 'OV_DASH_PASSWORD', 'NODE_RED_KEY')) {
        $inherited = [Environment]::GetEnvironmentVariable($name, 'Process')
        $stored = if ($settings.ContainsKey($name)) { [Net.NetworkCredential]::new('', $settings[$name]).Password }
        if ($inherited -and $stored -and $stored -cne $inherited) {
            throw "Biến môi trường $name khác giá trị đã lưu. Chọn một giá trị trong windows\cau_hinh.ps1 hoặc gỡ biến ghi đè rồi chạy lại."
        }
        $value = if ($inherited) { $inherited } elseif ($stored) { $stored } else { New-OvSecret }
        if (($name -eq 'CAMERA_TOKEN' -and $value -cnotmatch '^[!-~]{16,128}$') -or
            ($name -eq 'NODE_RED_KEY' -and $value.Length -lt 16) -or
            ($name -eq 'OV_DASH_PASSWORD' -and $value.Length -lt 12)) {
            throw "$name đã đặt nhưng chưa đạt độ dài hoặc định dạng. Sửa bằng windows\cau_hinh.ps1 rồi chạy lại."
        }
        if (-not $stored) {
            $settings[$name] = ConvertTo-SecureString $value -AsPlainText -Force
            $changed = $true
            if (-not $inherited) { $newValues[$name] = $value }
        }
    }
    if ($changed) { Save-OvProfile $settings }
    Import-OvProfile
    if ($newValues.Count -gt 0) {
        Write-Host 'Hãy lưu các khóa mới bên dưới vào nơi riêng. Trình cài chỉ hiển thị một lần.'
        foreach ($name in $newValues.Keys) { Write-Host ("{0} = {1}" -f $name, $newValues[$name]) }
        [void](Read-Host 'Nhấn Enter sau khi đã lưu CAMERA_TOKEN để điền vào firmware và đăng nhập PC')
    }
}

function Confirm-OvChange([string]$Text) {
    return ((Read-Host "$Text [c/K]") -match '^(c|co|có|y|yes)$')
}

function Set-OvMachineOption([string]$Option) {
    if ($Option -in @('Firewall','DiscoveryFirewall')) {
        $protocol = 'TCP'
        $protocolNumber = '6'
        $port = 8000
        $ruleName = 'OV3660-LAN-8000'
        if ($Option -eq 'DiscoveryFirewall') {
            $protocol = 'UDP'
            $protocolNumber = '17'
            $port = 37020
            $ruleName = 'OV3660-LAN-UDP-37020'
        }
        $rule = Get-NetFirewallRule -Name $ruleName -ErrorAction SilentlyContinue
        if ($rule) {
            $ports = $rule | Get-NetFirewallPortFilter
            $addr = $rule | Get-NetFirewallAddressFilter
            if ($rule.Enabled -ne 'True' -or $rule.Profile -ne 'Private' -or $rule.Direction -ne 'Inbound' -or
                $rule.Action -ne 'Allow' -or $ports.Protocol -notin @($protocol,$protocolNumber) -or
                [string]$ports.LocalPort -ne [string]$port -or [string]$addr.RemoteAddress -ne 'LocalSubnet') {
                throw "Đã có quy tắc $ruleName với cấu hình khác. Kiểm tra quy tắc này trong Windows Defender Firewall."
            }
        } else {
            New-NetFirewallRule -Name $ruleName -DisplayName "OV3660 camera LAN $protocol $port" -Direction Inbound -Action Allow -Protocol $protocol -LocalPort $port -Profile Private -RemoteAddress LocalSubnet | Out-Null
        }
    } else {
        & powercfg.exe /change standby-timeout-ac 0
        if ($LASTEXITCODE -ne 0) { throw 'Windows từ chối đổi chế độ ngủ khi cắm điện.' }
    }
}

function Invoke-OvMachineOption([string]$Option) {
    $who = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
    if ($who.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { Set-OvMachineOption $Option; return }
    $arguments = '-NoProfile -ExecutionPolicy Bypass -File "{0}" -Action {1}' -f $PSCommandPath, $Option
    $child = Start-Process -Verb RunAs -FilePath 'powershell.exe' -ArgumentList $arguments -Wait -PassThru
    if ($child.ExitCode -ne 0) { throw "Windows chưa áp dụng thay đổi $Option." }
}

function Get-OvHealth {
    try { return Invoke-RestMethod -UseBasicParsing -TimeoutSec 2 -Uri 'http://127.0.0.1:8000/health' }
    catch { return $null }
}

function Install-OvPc {
    if ($env:OS -ne 'Windows_NT') { throw 'cai_dat.cmd dùng trên Windows.' }
    if ($Action -ne 'Setup') { Set-OvMachineOption $Action; return }
    Set-Location -LiteralPath $root
    Write-Host 'Đang kiểm tra Python 64-bit và thư viện của camera…'
    $python = Initialize-OvPython -Root $root
    Initialize-OvSecrets
    foreach ($setting in @(
        @{ Id='Firewall'; Ask='Cho camera trong mạng riêng truy cập cổng TCP 8000 của PC?' },
        @{ Id='DiscoveryFirewall'; Ask='Cho camera tự tìm laptop qua UDP 37020 trong mạng riêng cùng mạng con?' },
        @{ Id='Power'; Ask='Giữ PC thức khi cắm điện?' }
    )) {
        if (Confirm-OvChange $setting.Ask) {
            try { Invoke-OvMachineOption $setting.Id; Write-Host 'Đã áp dụng.' }
            catch { Write-Warning $_.Exception.Message }
        }
    }
    if (Confirm-OvChange 'Đăng ký chạy server khi Windows khởi động (cần mật khẩu Windows)?') {
        try {
            & (Join-Path $PSScriptRoot 'tu_khoi_dong.ps1')
        } catch { Write-Warning ("Chưa đăng ký tự khởi động. " + $_.Exception.Message) }
    }
    $health = Get-OvHealth
    if ($health -and ($health.app -ne 'ov3660' -or $health.p5 -ne $true)) {
        throw 'Cổng 8000 đang có dịch vụ khác hoặc bản camera cũ. Đóng đúng cửa sổ server cũ rồi chạy lại.'
    }
    if (-not $health) {
        $arguments = '-NoProfile -ExecutionPolicy Bypass -File "{0}"' -f (Join-Path $PSScriptRoot 'server.ps1')
        $child = Start-Process -FilePath 'powershell.exe' -ArgumentList $arguments -WorkingDirectory $root -PassThru
        $until = [DateTime]::UtcNow.AddSeconds(45)
        do {
            Start-Sleep -Milliseconds 400
            $health = Get-OvHealth
        } while ((-not $health) -and (-not $child.HasExited) -and [DateTime]::UtcNow -lt $until)
    }
    if (-not $health -or $health.app -ne 'ov3660' -or $health.p5 -ne $true) {
        throw 'Server P5 chưa sẵn sàng trên cổng 8000. Xem cửa sổ server hoặc mở CHAY_P1_P5.cmd để đọc lỗi.'
    }
    Start-Process 'http://127.0.0.1:8000/#kiem-tra'
}
if ($MyInvocation.InvocationName -ne '.') {
    try { Install-OvPc } catch { Write-Host $_.Exception.Message -ForegroundColor Red; exit 1 }
}
