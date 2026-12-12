# Biên dịch bản phát hành chuẩn Google Play (.aab + .apk, targetSdk 36) bằng Gradle
param(
    [string]$SdkDir = "$env:LOCALAPPDATA\Android\Sdk",
    [string]$JdkDir = ""
)
$ErrorActionPreference = 'Stop'

if (-not $JdkDir) {
    $cand = Get-ChildItem "C:\Program Files\Eclipse Adoptium\jdk-17*" -Directory -ErrorAction SilentlyContinue | Sort-Object Name -Descending | Select-Object -First 1
    if ($cand) { $JdkDir = $cand.FullName }
    elseif ($env:JAVA_HOME) { $JdkDir = $env:JAVA_HOME }
    else { throw "Khong tim thay JDK 17." }
}
if (-not (Test-Path -LiteralPath (Join-Path $SdkDir "platforms\android-36\android.jar"))) {
    throw "Thieu Android SDK Platform 36 tai $SdkDir"
}

$env:JAVA_HOME = $JdkDir
$env:ANDROID_HOME = $SdkDir
$env:PATH = "$(Join-Path $JdkDir 'bin');$env:PATH"

$proj = $PSScriptRoot
$localProps = Join-Path $proj "local.properties"
$escapedSdk = $SdkDir.Replace('\', '\\').Replace(':', '\:')
Set-Content -Path $localProps -Value "sdk.dir=$escapedSdk" -Encoding ASCII

$keystore = Join-Path $proj "smartcam_upload.jks"
$signingProps = Join-Path $proj "signing.properties"
if (-not (Test-Path -LiteralPath $keystore)) {
    Write-Host "[1/4] Tao Upload Keystore (giu bi mat va sao luu tep smartcam_upload.jks!)..."
    $rng = New-Object System.Security.Cryptography.RNGCryptoServiceProvider
    $bytes = New-Object byte[] 18
    $rng.GetBytes($bytes)
    $pass = [Convert]::ToBase64String($bytes).Replace('+','A').Replace('/','B').Replace('=','')
    & (Join-Path $JdkDir "bin\keytool.exe") -genkeypair -v -keystore $keystore -storetype PKCS12 `
        -alias upload -keyalg RSA -keysize 2048 -validity 10000 `
        -storepass $pass -keypass $pass `
        -dname "CN=SmartCam OV3660, OU=IoT, O=OV3660, L=VN, C=VN" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "keytool failed" }
    @(
        "storeFile=smartcam_upload.jks"
        "storePassword=$pass"
        "keyAlias=upload"
        "keyPassword=$pass"
    ) | Set-Content -Path $signingProps -Encoding ASCII
}

Write-Host "[2/4] Bien dich Google Play App Bundle (.aab) va APK release (.apk)..."
Push-Location $proj
try {
    & .\gradlew.bat --no-daemon bundleRelease assembleRelease
    if ($LASTEXITCODE -ne 0) { throw "Gradle build failed" }
} finally {
    Pop-Location
}

$aabSrc = Join-Path $proj "app\build\outputs\bundle\release\app-release.aab"
$apkSrc = Join-Path $proj "app\build\outputs\apk\release\app-release.apk"
$aabOut = Join-Path $proj "SmartCamOV3660-play.aab"
$apkOut = Join-Path $proj "SmartCamOV3660.apk"

Copy-Item -LiteralPath $aabSrc -Destination $aabOut -Force
Copy-Item -LiteralPath $apkSrc -Destination $apkOut -Force

Write-Host "[3/4] Xac thuc chu ky so .aab (jarsigner)..."
& (Join-Path $JdkDir "bin\jarsigner.exe") -verify $aabOut
if ($LASTEXITCODE -ne 0) { throw "jarsigner verify failed for AAB" }

Write-Host "[4/4] Xac thuc chu ky so .apk (apksigner)..."
$apksigner = Join-Path $SdkDir "build-tools\36.0.0\apksigner.bat"
& $apksigner verify --verbose $apkOut
if ($LASTEXITCODE -ne 0) { throw "apksigner verify failed for APK" }

$aabKb = [Math]::Round((Get-Item -LiteralPath $aabOut).Length / 1KB, 1)
$apkKb = [Math]::Round((Get-Item -LiteralPath $apkOut).Length / 1KB, 1)
Write-Host "=========================================================="
Write-Host "THANH CONG CHUAN GOOGLE PLAY (targetSdk 36):"
Write-Host "  Google Play AAB : $aabOut ($aabKb KB)"
Write-Host "  Cai truc tiep   : $apkOut ($apkKb KB)"
Write-Host "=========================================================="
