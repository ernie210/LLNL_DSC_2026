[CmdletBinding()]
param(
    [string]$PythonExecutable = "",
    [string]$InstallRoot = (Join-Path $env:USERPROFILE ".codex\vendor\project-crosshair"),
    [switch]$SkipCodexRegistration
)

$ErrorActionPreference = "Stop"
$CrosshairRepository = "https://github.com/cgannonucm/project-crosshair.git"
$CrosshairCommit = "509a81f8efb7dc89ac703f941a98d562615bcbf5"

function Resolve-Executable([string]$Requested, [string]$Fallback) {
    $Candidate = if ($Requested) { $Requested } else { $Fallback }
    $Command = Get-Command $Candidate -ErrorAction Stop
    return $Command.Source
}

$Python = Resolve-Executable $PythonExecutable "python"
$Git = Resolve-Executable "" "git"
$Npm = Resolve-Executable "" "npm.cmd"

if (Test-Path (Join-Path $InstallRoot ".git")) {
    & $Git -C $InstallRoot fetch origin
} elseif (Test-Path $InstallRoot) {
    throw "InstallRoot exists but is not a Crosshair Git checkout: $InstallRoot"
} else {
    New-Item -ItemType Directory -Force (Split-Path -Parent $InstallRoot) | Out-Null
    & $Git clone $CrosshairRepository $InstallRoot
}

& $Git -C $InstallRoot checkout --detach $CrosshairCommit
if ($LASTEXITCODE -ne 0) { throw "Could not check out pinned Crosshair commit." }

Push-Location (Join-Path $InstallRoot "frontend")
try {
    & $Npm install
    if ($LASTEXITCODE -ne 0) { throw "npm install failed." }
    & $Npm run build
    if ($LASTEXITCODE -ne 0) { throw "Crosshair frontend build failed." }
} finally {
    Pop-Location
}

& $Python -m pip install --user --editable (Join-Path $InstallRoot "server")
if ($LASTEXITCODE -ne 0) { throw "Crosshair Python installation failed." }

$SkillRoot = Join-Path $env:USERPROFILE ".codex\skills"
New-Item -ItemType Directory -Force $SkillRoot | Out-Null
Copy-Item (Join-Path $InstallRoot ".agents\crosshair") $SkillRoot -Recurse -Force
Copy-Item (Join-Path $InstallRoot ".agents\crosshair-comments") $SkillRoot -Recurse -Force

if (-not $SkipCodexRegistration) {
    $Codex = (Get-Command "codex.exe" -ErrorAction Stop).Source
    & $Codex mcp get crosshair *> $null
    if ($LASTEXITCODE -eq 0) {
        & $Codex mcp remove crosshair
        if ($LASTEXITCODE -ne 0) { throw "Could not replace the existing Crosshair MCP registration." }
    }
    & $Codex mcp add crosshair -- $Python -m crosshair
    if ($LASTEXITCODE -ne 0) { throw "Could not register the Crosshair MCP server with Codex." }
}

Write-Host "Crosshair is installed at pinned commit $CrosshairCommit."
Write-Host "Restart Codex from this repository so it discovers the MCP server and project skill."
