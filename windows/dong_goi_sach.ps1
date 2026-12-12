# Đóng gói bản nộp sạch: không gồm .venv, node_modules, __pycache__, dữ liệu tạm hay đường dẫn cá nhân.
param(
    [string]$OutZip = ''
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
if (-not $OutZip) {
    $OutZip = Join-Path (Split-Path -Parent $root) 'OV3660_P1_P5_v3_2_sach.zip'
}

$excludeDirs = @('.venv', 'node_modules', '__pycache__', '.git')
$excludeRelPaths = @(
    'server/captures',
    'server/recordings',
    'server/state',
    'integrations/mosquitto/passwords',
    'integrations/mosquitto/mosquitto.db',
    'integrations/phone/.config.nodes.json',
    'integrations/phone/.config.runtime.json',
    'integrations/phone/.config.users.json',
    'integrations/phone/.sessions.json',
    'integrations/phone/.flows_cred.json',
    'integrations/phone/lib',
    'android_app/build',
    'android_app/app/build',
    'android_app/.gradle',
    'android_app/local.properties',
    'android_app/signing.properties',
    'android_app/smartcam_debug.keystore',
    'android_app/smartcam_upload.jks'
)
$excludeExts = @('.pyc', '.pyo', '.exe', '.o', '.tmp')

Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
if (Test-Path -LiteralPath $OutZip) { Remove-Item -LiteralPath $OutZip -Force }

$rootFull = (Resolve-Path -LiteralPath $root).Path.TrimEnd('\')
$prefix = 'OV3660_P1_P5_v3_2/'
$zip = [System.IO.Compression.ZipFile]::Open($OutZip, [System.IO.Compression.ZipArchiveMode]::Create)
$count = 0
try {
    Get-ChildItem -LiteralPath $rootFull -Recurse -Force -File | ForEach-Object {
        $rel = $_.FullName.Substring($rootFull.Length + 1).Replace('\', '/')
        $parts = $rel.Split('/')
        foreach ($d in $excludeDirs) { if ($parts -contains $d) { return } }
        foreach ($p in $excludeRelPaths) { if ($rel -eq $p -or $rel.StartsWith($p + '/')) { return } }
        if ($excludeExts -contains $_.Extension.ToLowerInvariant()) { return }
        [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, $_.FullName, $prefix + $rel, [System.IO.Compression.CompressionLevel]::Optimal) | Out-Null
        $count++
    }
} finally {
    $zip.Dispose()
}
$mb = [Math]::Round((Get-Item -LiteralPath $OutZip).Length / 1MB, 2)
Write-Host "Da dong goi sach: $OutZip ($count tep, $mb MB)"
