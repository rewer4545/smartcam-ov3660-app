$script:OvProfile = Join-Path $env:LOCALAPPDATA 'OV3660\profile.xml'
function Import-OvProfile {
    if (-not (Test-Path -LiteralPath $script:OvProfile)) { return }
    $settings = Import-Clixml -LiteralPath $script:OvProfile
    foreach ($name in $settings.Keys) {
        if ([Environment]::GetEnvironmentVariable($name,'Process')) { continue }
        $value = [Net.NetworkCredential]::new('', $settings[$name]).Password
        [Environment]::SetEnvironmentVariable($name,$value,'Process')
    }
}

function Save-OvProfile([hashtable]$Settings) {
    [void](New-Item -Type Directory -Path (Split-Path -Parent $script:OvProfile) -Force)
    $temp="$script:OvProfile.$PID.tmp"
    $backup="$temp.bak"
    try {
        $settings | Export-Clixml -LiteralPath $temp
        if (Test-Path -LiteralPath $script:OvProfile) { [IO.File]::Replace($temp,$script:OvProfile,$backup) }
        else { [IO.File]::Move($temp,$script:OvProfile) }
    } finally {
        foreach ($file in @($temp,$backup)) { if (Test-Path -LiteralPath $file) { Remove-Item -LiteralPath $file } }
    }
}
