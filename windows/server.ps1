param([switch]$Background)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root
. (Join-Path $PSScriptRoot 'profile.ps1')
Import-OvProfile
. (Join-Path $PSScriptRoot 'python.ps1')
$python = Initialize-OvPython -Root $root -Background:$Background
if ($Background) {
    if (-not $env:CAMERA_TOKEN) { throw 'Missing saved CAMERA_TOKEN' }
    $state=Join-Path $root 'server\state'
    [void](New-Item -Type Directory -Path $state -Force)
    $stdout=Join-Path $state 'server-boot.log'
    $stderr=Join-Path $state 'server-boot-errors.log'
    foreach ($log in @($stdout,$stderr)) {
        if (Test-Path -LiteralPath $log) { Move-Item -LiteralPath $log -Destination "$log.previous" -Force }
    }
    $child=Start-Process -FilePath $python -ArgumentList @('-u','-X','utf8','server\server.py','--p5','--bind','0.0.0.0') -WorkingDirectory $root -NoNewWindow -Wait -PassThru -RedirectStandardOutput $stdout -RedirectStandardError $stderr
    exit $child.ExitCode
}
& $python -u -X utf8 server\server.py --p5 --bind 0.0.0.0
exit $LASTEXITCODE
