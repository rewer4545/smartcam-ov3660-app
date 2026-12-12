# Biên dịch SmartCamOV3660.apk bằng Android SDK Build-Tools 34 + JDK 17 (không cần tải Gradle nặng)
param(
    [string]$SdkDir = "$env:LOCALAPPDATA\Android\Sdk",
    [string]$JdkDir = ""
)
$ErrorActionPreference = 'Stop'

if (-not $JdkDir) {
    $cand = Get-ChildItem "C:\Program Files\Eclipse Adoptium\jdk-17*" -Directory -ErrorAction SilentlyContinue | Sort-Object Name -Descending | Select-Object -First 1
    if ($cand) { $JdkDir = $cand.FullName }
    elseif ($env:JAVA_HOME) { $JdkDir = $env:JAVA_HOME }
    else { throw "Khong tim thay JDK 17. Cai EclipseAdoptium.Temurin.17.JDK." }
}

$bt = Join-Path $SdkDir "build-tools\34.0.0"
$androidJar = Join-Path $SdkDir "platforms\android-34\android.jar"
$aapt2 = Join-Path $bt "aapt2.exe"
$d8 = Join-Path $bt "d8.bat"
$zipalign = Join-Path $bt "zipalign.exe"
$apksigner = Join-Path $bt "apksigner.bat"
$javac = Join-Path $JdkDir "bin\javac.exe"
$keytool = Join-Path $JdkDir "bin\keytool.exe"

foreach ($f in @($androidJar, $aapt2, $d8, $zipalign, $apksigner, $javac, $keytool)) {
    if (-not (Test-Path -LiteralPath $f)) { throw "Thieu cong cu: $f" }
}

$env:JAVA_HOME = $JdkDir
$env:PATH = "$(Join-Path $JdkDir 'bin');$env:PATH"

$proj = $PSScriptRoot
$mainDir = Join-Path $proj "app\src\main"
$resDir = Join-Path $mainDir "res"
$javaDir = Join-Path $mainDir "java"
$manifest = Join-Path $mainDir "AndroidManifest.xml"
$buildDir = Join-Path $proj "build"
if (Test-Path -LiteralPath $buildDir) { Remove-Item -LiteralPath $buildDir -Recurse -Force }
$resOut = Join-Path $buildDir "res_compiled"
$genDir = Join-Path $buildDir "gen"
$clsDir = Join-Path $buildDir "classes"
$dexDir = Join-Path $buildDir "dex"
foreach ($d in @($resOut, $genDir, $clsDir, $dexDir)) { [void](New-Item -ItemType Directory -Path $d -Force) }

Write-Host "[1/5] Bien dich tai nguyen (aapt2)..."
& $aapt2 compile --dir $resDir -o (Join-Path $resOut "res.zip")
if ($LASTEXITCODE -ne 0) { throw "aapt2 compile failed" }

$unaligned = Join-Path $buildDir "unaligned.apk"
& $aapt2 link -o $unaligned -I $androidJar --manifest $manifest --java $genDir --auto-add-overlay (Join-Path $resOut "res.zip")
if ($LASTEXITCODE -ne 0) { throw "aapt2 link failed" }

Write-Host "[2/5] Bien dich ma Java (javac --release 11)..."
$javaFiles = @(Get-ChildItem -LiteralPath $javaDir -Recurse -Filter "*.java" | Select-Object -ExpandProperty FullName) +
             @(Get-ChildItem -LiteralPath $genDir -Recurse -Filter "*.java" | Select-Object -ExpandProperty FullName)
& $javac --release 11 -encoding UTF-8 -classpath $androidJar -d $clsDir @javaFiles
if ($LASTEXITCODE -ne 0) { throw "javac failed" }

Write-Host "[3/5] Chuyen doi bytecode DEX (d8)..."
$classFiles = @(Get-ChildItem -LiteralPath $clsDir -Recurse -Filter "*.class" | Select-Object -ExpandProperty FullName)
& $d8 --min-api 24 --lib $androidJar --output $dexDir @classFiles
if ($LASTEXITCODE -ne 0) { throw "d8 failed" }

Write-Host "[4/5] Dong goi classes.dex va can chinh (zipalign)..."
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [System.IO.Compression.ZipFile]::Open($unaligned, [System.IO.Compression.ZipArchiveMode]::Update)
try {
    $dexPath = Join-Path $dexDir "classes.dex"
    [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, $dexPath, "classes.dex", [System.IO.Compression.CompressionLevel]::Optimal) | Out-Null
} finally {
    $zip.Dispose()
}

$aligned = Join-Path $buildDir "aligned.apk"
& $zipalign -f -p 4 $unaligned $aligned
if ($LASTEXITCODE -ne 0) { throw "zipalign failed" }

Write-Host "[5/5] Ky so APK (apksigner)..."
$keystore = Join-Path $proj "smartcam_debug.keystore"
if (-not (Test-Path -LiteralPath $keystore)) {
    & $keytool -genkeypair -v -keystore $keystore -alias smartcam -keyalg RSA -keysize 2048 -validity 10000 -storepass ov3660pass -keypass ov3660pass -dname "CN=SmartCam OV3660, OU=IoT, O=OV3660, L=VN, C=VN" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "keytool failed" }
}

$outApk = Join-Path $proj "SmartCamOV3660.apk"
& $apksigner sign --ks $keystore --ks-key-alias smartcam --ks-pass pass:ov3660pass --key-pass pass:ov3660pass --out $outApk $aligned
if ($LASTEXITCODE -ne 0) { throw "apksigner sign failed" }

& $apksigner verify --verbose $outApk
if ($LASTEXITCODE -ne 0) { throw "apksigner verify failed" }

$kb = [Math]::Round((Get-Item -LiteralPath $outApk).Length / 1KB, 1)
Write-Host "BUILD THANH CONG: $outApk ($kb KB)"
