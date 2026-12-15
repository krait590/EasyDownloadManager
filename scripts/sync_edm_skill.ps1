[CmdletBinding()]
param(
    [string]$SourceDir,
    [string]$UserHome = $HOME,
    [string]$CodexHome = $env:CODEX_HOME,
    [switch]$Quiet
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [Text.Encoding]::UTF8

function Copy-SkillTree {
    param(
        [string]$Source,
        [string]$Destination
    )

    New-Item -ItemType Directory -Force -Path $Destination | Out-Null
    foreach ($item in Get-ChildItem -LiteralPath $Source -Force) {
        if ($item.Name -eq "__pycache__" -or $item.Extension -eq ".pyc") {
            continue
        }
        $target = Join-Path $Destination $item.Name
        if ($item.PSIsContainer) {
            Copy-SkillTree -Source $item.FullName -Destination $target
        }
        else {
            Copy-Item -LiteralPath $item.FullName -Destination $target -Force
        }
    }
}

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

if (-not $SourceDir) {
    $candidates = @(
        (Join-Path $PSScriptRoot "..\skills\edm-download"),
        (Join-Path $PSScriptRoot "edm-download")
    )
    $SourceDir = $candidates |
        Where-Object { Test-Path -LiteralPath (Join-Path $_ "SKILL.md") } |
        Select-Object -First 1
}

if (-not $SourceDir) {
    throw "edm-download source directory was not found"
}

$source = (Resolve-Path -LiteralPath $SourceDir).ProviderPath
if (-not (Test-Path -LiteralPath (Join-Path $source "SKILL.md"))) {
    throw "SKILL.md is missing from $source"
}

$canonical = Join-Path $UserHome ".agents\skills\edm-download"
New-Item -ItemType Directory -Force -Path (Split-Path $canonical) | Out-Null

if (Test-Path -LiteralPath $canonical) {
    $canonicalItem = Get-Item -Force -LiteralPath $canonical
    if ($canonicalItem.LinkType) {
        throw "Canonical skill path must be a real directory, not a $($canonicalItem.LinkType): $canonical"
    }
}

if (-not [StringComparer]::OrdinalIgnoreCase.Equals($source, $canonical)) {
    Copy-SkillTree -Source $source -Destination $canonical
}

$projectRoot = (Resolve-Path -LiteralPath (Join-Path $source "..\..")).ProviderPath
if (-not (Test-Path -LiteralPath (Join-Path $projectRoot "edm\engine.py"))) {
    throw "EDM source root was not found from skill source: $source"
}
[IO.File]::WriteAllText(
    (Join-Path $canonical "edm_home.txt"),
    $projectRoot + "`n",
    [Text.UTF8Encoding]::new($false)
)

$agentRoots = [ordered]@{
    codex = if ([string]::IsNullOrWhiteSpace($CodexHome)) {
        Join-Path $UserHome ".codex"
    }
    else {
        [IO.Path]::GetFullPath($CodexHome)
    }
    claude = Join-Path $UserHome ".claude"
    codebuddy = Join-Path $UserHome ".codebuddy"
    workbuddy = Join-Path $UserHome ".workbuddy"
}

$installed = @()
foreach ($entry in $agentRoots.GetEnumerator()) {
    # Codex always gets a skill root; the other roots are updated only when that client exists.
    if ($entry.Key -ne "codex" -and -not (Test-Path -LiteralPath $entry.Value)) {
        continue
    }

    $skillsRoot = Join-Path $entry.Value "skills"
    New-Item -ItemType Directory -Force -Path $skillsRoot | Out-Null
    $destination = Join-Path $skillsRoot "edm-download"
    $mode = "copy"

    if ([StringComparer]::OrdinalIgnoreCase.Equals(
            [IO.Path]::GetFullPath($destination),
            [IO.Path]::GetFullPath($canonical))) {
        throw "Agent skill destination must differ from the canonical directory: $destination"
    }

    if (Test-Path -LiteralPath $destination) {
        $item = Get-Item -Force -LiteralPath $destination
        if ($item.LinkType -in @("Junction", "SymbolicLink")) {
            $linkTarget = @($item.Target)[0]
            $resolvedTarget = (Resolve-Path -LiteralPath $linkTarget).ProviderPath
            if (-not [StringComparer]::OrdinalIgnoreCase.Equals($resolvedTarget, $canonical)) {
                throw "Refusing to replace link with a different target: $destination -> $resolvedTarget"
            }
            Remove-Item -LiteralPath $destination -Force
        }
        elseif ($item.PSIsContainer) {
            Get-ChildItem -LiteralPath $destination -Force |
                Remove-Item -Recurse -Force
        }
        else {
            throw "Agent skill destination is not a directory: $destination"
        }
    }
    Copy-SkillTree -Source $canonical -Destination $destination

    $installed += [pscustomobject]@{
        agent = $entry.Key
        path = $destination
        mode = $mode
    }
}

$hash = Get-FileSha256 -Path (Join-Path $canonical "SKILL.md")
$result = [ordered]@{
    ok = $true
    source = $source
    canonical = $canonical
    edm_home = $projectRoot
    skill_sha256 = $hash
    agents = $installed
}

if (-not $Quiet) {
    $result | ConvertTo-Json -Depth 4 -Compress
}
