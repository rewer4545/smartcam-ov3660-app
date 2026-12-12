$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'profile.ps1')
Import-OvProfile
$root=Split-Path -Parent $PSScriptRoot
$persisted=[Environment]::GetEnvironmentVariable('CAMERA_TOKEN','User') -or [Environment]::GetEnvironmentVariable('CAMERA_TOKEN','Machine')
if (Test-Path -LiteralPath $script:OvProfile) { $persisted=$persisted -or (Import-Clixml -LiteralPath $script:OvProfile).ContainsKey('CAMERA_TOKEN') }
if (-not $persisted -or -not (Test-Path "$root\.venv\Scripts\python.exe")) { throw 'Complete configuration and run CHAY_P1_P5.cmd once first.' }
$user=[Security.Principal.WindowsIdentity]::GetCurrent().Name
$argsForTask = '-NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File "{0}\server.ps1" -Background' -f $PSScriptRoot
$existing = Get-ScheduledTask -TaskName 'OV3660-PC' -ErrorAction SilentlyContinue
if ($existing -and $existing.Actions.Count -eq 1 -and $existing.Actions[0].Arguments -eq $argsForTask -and $existing.Principal.UserId -eq $user -and $existing.State -ne 'Disabled') {
    Write-Host 'Tác vụ OV3660-PC đã được đăng ký cho thư mục này.'
    return
}
if ($existing -and (Read-Host 'Cập nhật tác vụ OV3660-PC đang có để dùng thư mục và tài khoản hiện tại? [c/K]') -notmatch '^(c|co|có|y|yes)$') { return }
$cred=Get-Credential -UserName $user -Message 'Windows Task Scheduler will run as this same account when the PC boots.'
if (-not $cred -or $cred.UserName -ne $user) { throw 'Use the same Windows account that saved the profile.' }
$action=New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $argsForTask -WorkingDirectory $root
$opts=New-ScheduledTaskSettingsSet -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit (New-TimeSpan -Seconds 0) -MultipleInstances IgnoreNew -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -Force -TaskName 'OV3660-PC' -Action $action -Trigger (New-ScheduledTaskTrigger -AtStartup) -Settings $opts -User $user -Password ($cred.GetNetworkCredential().Password) -RunLevel Limited
