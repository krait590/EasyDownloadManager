param([switch]$SkipInstall)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$ui = Join-Path $root "edm\ui"

Push-Location $root
try {
    Push-Location $ui
    try {
        if (-not $SkipInstall -or -not (Test-Path -LiteralPath "node_modules")) {
            & npm.cmd ci
            if ($LASTEXITCODE -ne 0) { throw "npm ci failed" }
        }
        & npm.cmd run build
        if ($LASTEXITCODE -ne 0) { throw "Web UI build failed" }
    }
    finally {
        Pop-Location
    }

    & python -m PyInstaller --noconfirm --clean EasyDownloadManager.spec
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed" }

    $exe = Join-Path $root "dist\EasyDownloadManager\EasyDownloadManager.exe"
    if (-not (Test-Path -LiteralPath $exe)) { throw "onedir executable was not produced" }
    Write-Host "Application: $exe"
}
finally {
    Pop-Location
}
