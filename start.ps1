# start.ps1 — run JARVIS. This is the only command you need.
#
#   powershell -ExecutionPolicy Bypass -File start.ps1
#
# Serves the console, the API, the WebSocket and speech from one HTTPS port,
# so there is no second server to start and no proxy to misbehave.

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$uv = "uv"
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    $winget = "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\astral-sh.uv_Microsoft.Winget.Source_8wekyb3d8bbwe\uv.exe"
    if (Test-Path $winget) { $uv = $winget }
    else { Write-Host "uv not found. Run scripts\install.ps1 first." -ForegroundColor Red; exit 1 }
}

# Build the console if it has never been built.
if (-not (Test-Path "apps\pwa\dist\index.html")) {
    Write-Host "Building console (first run only)..." -ForegroundColor Yellow
    Push-Location apps\pwa
    try {
        if (-not (Test-Path node_modules)) { pnpm install }
        pnpm build
    } finally { Pop-Location }
}

$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUTF8 = "1"

Write-Host ""
Write-Host "Starting JARVIS..." -ForegroundColor Cyan
& $uv run --active python -m jarvis_core.main
