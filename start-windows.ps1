# AabFlow launcher for Windows PowerShell
# Usage:
#   .\start-windows.ps1           # install deps if needed, serve built app at http://127.0.0.1:8000
#   .\start-windows.ps1 -Port 8080
param(
    [int]$Port = 8000,
    [switch]$Reload
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$env:PYTHONUTF8 = "1"

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "Installing uv (Python package manager)..." -ForegroundColor Cyan
    powershell -ExecutionPolicy Bypass -c "irm https://astral.sh/uv/install.ps1 | iex"
    $env:Path = "$env:USERPROFILE\.local\bin;$env:USERPROFILE\.cargo\bin;$env:Path"
}

if (-not (Test-Path ".venv")) {
    Write-Host "Creating Python 3.12 virtual environment and installing packages (uv sync)..." -ForegroundColor Cyan
    uv sync
}

if (-not (Test-Path "web\dist\index.html")) {
    Write-Host "Building web UI (web\dist missing)..." -ForegroundColor Cyan
    Push-Location web
    npm ci
    npm run build
    Pop-Location
}

Write-Host ""
Write-Host "Starting AabFlow at http://127.0.0.1:$Port  (Ctrl+C to stop)" -ForegroundColor Green
$argsList = @("run", "aab", "serve", "--port", "$Port")
if ($Reload) { $argsList += "--reload" }
uv @argsList
