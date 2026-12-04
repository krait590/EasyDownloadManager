[CmdletBinding()]
param(
    [string]$OutputDir
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "..")).ProviderPath
if (-not $OutputDir) {
    $OutputDir = Join-Path $root "dist"
}
$skillDir = Join-Path $root "skills\edm-download"
$skillFile = Join-Path $skillDir "SKILL.md"
$syncScript = Join-Path $PSScriptRoot "sync_edm_skill.ps1"

$skillText = Get-Content -Raw -Encoding UTF8 -LiteralPath $skillFile
$versionMatch = [regex]::Match(
    $skillText,
    '(?m)^\s{2}skill_version:\s*["'']?([^"''\r\n]+)'
)
if (-not $versionMatch.Success) {
    throw "skill_version is missing from $skillFile"
}
$skillVersion = $versionMatch.Groups[1].Value.Trim()

$tempRoot = [IO.Path]::GetFullPath([IO.Path]::GetTempPath())
$stage = Join-Path $tempRoot ("edm-skill-package-" + [guid]::NewGuid().ToString("N"))
$stagedSkill = Join-Path $stage "edm-download"
$zipPath = Join-Path ([IO.Path]::GetFullPath($OutputDir)) "edm-download-skill-$skillVersion.zip"

function Get-FileSha256 {
    param([string]$Path)

    $stream = [IO.File]::OpenRead($Path)
    try {
        $algorithm = [Security.Cryptography.SHA256]::Create()
        try {
            $bytes = $algorithm.ComputeHash($stream)
            return ([BitConverter]::ToString($bytes)).Replace("-", "")
        }
        finally {
            $algorithm.Dispose()
        }
    }
    finally {
        $stream.Dispose()
    }
}

try {
    New-Item -ItemType Directory -Force -Path $stage | Out-Null
    Copy-Item -LiteralPath $skillDir -Destination $stagedSkill -Recurse -Force
    Copy-Item -LiteralPath $syncScript -Destination (Join-Path $stage "install-edm-skill.ps1") -Force

    Get-ChildItem -LiteralPath $stage -Recurse -Force -Directory -Filter "__pycache__" |
        Remove-Item -Recurse -Force
    Get-ChildItem -LiteralPath $stage -Recurse -Force -File -Filter "*.pyc" |
        Remove-Item -Force

    New-Item -ItemType Directory -Force -Path (Split-Path $zipPath) | Out-Null
    if (Test-Path -LiteralPath $zipPath) {
        Remove-Item -LiteralPath $zipPath -Force
    }
    Compress-Archive -Path (Join-Path $stage "*") -DestinationPath $zipPath -CompressionLevel Optimal

    [pscustomobject]@{
        version = $skillVersion
        path = $zipPath
        size = (Get-Item -LiteralPath $zipPath).Length
        sha256 = Get-FileSha256 -Path $zipPath
    } | ConvertTo-Json -Compress
}
finally {
    $stagedFull = [IO.Path]::GetFullPath($stage)
    if (-not $stagedFull.StartsWith($tempRoot, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Refusing to remove staging directory outside TEMP: $stagedFull"
    }
    if (Test-Path -LiteralPath $stagedFull) {
        Remove-Item -LiteralPath $stagedFull -Recurse -Force
    }
}
