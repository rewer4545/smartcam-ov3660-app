$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'profile.ps1')
Import-OvProfile
$dir=Join-Path (Split-Path -Parent $PSScriptRoot) 'integrations\phone'
Set-Location -LiteralPath $dir
if (-not (Test-Path '.\node_modules\@flowfuse\node-red-dashboard\package.json')) {
    & npm.cmd ci --omit=dev --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
& node .\node_modules\node-red\red.js --userDir $dir --settings "$dir\settings.js"
exit $LASTEXITCODE
