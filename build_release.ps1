param([switch]$SkipInstall)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot

if ($env:EDM_UPDATE_PUBLIC_KEY) {
    $keyFile = Join-Path $root "assets\update_public_key.txt"
    [IO.File]::WriteAllText($keyFile, $env:EDM_UPDATE_PUBLIC_KEY.Trim() + "`n", [Text.UTF8Encoding]::new($false))
    Write-Host "Bundled the release Ed25519 public key"
}
elseif (-not (Test-Path -LiteralPath (Join-Path $root "assets\update_public_key.txt"))) {
    Write-Warning "EDM_UPDATE_PUBLIC_KEY is not set; online updates will remain locked"
}

& (Join-Path $root "build.ps1") -SkipInstall:$SkipInstall
if ($LASTEXITCODE -ne 0) { throw "Application build failed" }

$exe = Join-Path $root "dist\EasyDownloadManager\EasyDownloadManager.exe"
$selftest = Join-Path $env:TEMP "edm_selftest_result.txt"
Remove-Item -LiteralPath $selftest -Force -ErrorAction SilentlyContinue
$process = Start-Process -FilePath $exe -ArgumentList "--selftest" -Wait -PassThru -WindowStyle Hidden
if ($process.ExitCode -ne 0) { throw "Frozen selftest failed with exit code $($process.ExitCode)" }
if (-not (Test-Path -LiteralPath $selftest)) { throw "Frozen selftest did not write its result" }
$result = Get-Content -LiteralPath $selftest -Raw -Encoding UTF8
if ($result.Trim() -ne "SELFTEST OK") { throw "Frozen selftest: $result" }

$isccCandidates = @(
    "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    "C:\Program Files\Inno Setup 6\ISCC.exe",
    (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe")
)
$iscc = $isccCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 was not found" }
& $iscc (Join-Path $root "installer.iss")
if ($LASTEXITCODE -ne 0) { throw "Inno Setup compilation failed" }

$setup = Join-Path $root "installer\EasyDownloadManager_Setup_2.4.6.exe"
if (-not (Test-Path -LiteralPath $setup)) { throw "Setup output was not produced" }
$size = (Get-Item -LiteralPath $setup).Length
if ($size -gt 50000000) {
    throw "Release gate failed: core Setup is $size bytes (limit 50,000,000)"
}
if ($size -gt 48000000) {
    Write-Warning "Core Setup is $size bytes; warning threshold is 48,000,000"
}
Write-Host "Setup gate passed: $size bytes"
Write-Host "Setup: $setup"
