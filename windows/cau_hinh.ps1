$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'profile.ps1')
$settings=@{}
if (Test-Path -LiteralPath $script:OvProfile) { $settings=Import-Clixml -LiteralPath $script:OvProfile }
Write-Host 'Enter retains the stored value. Input is hidden. Leave optional services empty to skip.'
$names=@('CAMERA_TOKEN','NODE_RED_KEY','OV_DASH_PASSWORD','MQTT_HOST','MQTT_PORT','MQTT_USER','MQTT_PASSWORD','DASH_MQTT_USER','DASH_MQTT_PASSWORD','TELEGRAM_BOT_TOKEN','TELEGRAM_CHAT_ID','CAMERA_ID','TWILIO_ACCOUNT_SID','TWILIO_AUTH_TOKEN','SMS_TO','TWILIO_FROM','TWILIO_MESSAGING_SERVICE_SID')
foreach ($name in $names) {
    $value=Read-Host $name -AsSecureString
    if ($value.Length -gt 0) { $settings[$name]=$value }
}
if (-not $settings.ContainsKey('CAMERA_TOKEN')) { throw 'CAMERA_TOKEN is required' }
Save-OvProfile $settings
Write-Host 'Configuration saved for the current Windows account.'
