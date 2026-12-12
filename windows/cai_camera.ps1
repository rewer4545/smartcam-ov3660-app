$ErrorActionPreference = 'Stop'
try {
    $root = Split-Path -Parent $PSScriptRoot
    . (Join-Path $PSScriptRoot 'profile.ps1')
    Import-OvProfile
    $python = Join-Path $root '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python)) { throw 'Chạy cai_dat.cmd trên laptop trước.' }
    & $python -X utf8 (Join-Path $root 'server\cai_camera.py')
    exit $LASTEXITCODE
} catch { Write-Host $_.Exception.Message -ForegroundColor Red; exit 1 }
