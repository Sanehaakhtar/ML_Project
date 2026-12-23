# Build the Delineate Anything v2 environment on Windows (only needed if re-running `aab fields delineate`).
# All delineated fields and weights are already included in the repo bundle.
param(
    [ValidateSet("cpu", "gpu")]
    [string]$Device = "cpu"
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$venv = if ($Device -eq "gpu") { ".venv-gpu" } else { ".venv" }
$py = Join-Path $venv "Scripts\python.exe"

uv venv --python 3.12 $venv
if ($Device -eq "gpu") {
    uv pip install --python $py torch torchvision
} else {
    uv pip install --python $py --index-url https://download.pytorch.org/whl/cpu torch torchvision
}
uv pip install --python $py -r vendor\delineate-anything\requirements.txt numpy setuptools wheel

if (-not (Test-Path "weights\DelineateAnythingv2.pt")) {
    New-Item -ItemType Directory -Force -Path weights | Out-Null
    Invoke-WebRequest -Uri "https://huggingface.co/MykolaL/DelineateAnything/resolve/main/DelineateAnythingv2.pt?download=true" -OutFile "weights\DelineateAnythingv2.pt"
}

Write-Host "Note: Delineate Anything requires GDAL Python bindings (osgeo.gdal)." -ForegroundColor Yellow
Write-Host "Install a matching cp312 win_amd64 GDAL wheel from https://github.com/cgohlke/geospatial-wheels/releases into $venv:" -ForegroundColor Yellow
Write-Host "  uv pip install --python $py path\to\GDAL-*-cp312-cp312-win_amd64.whl" -ForegroundColor Yellow
Write-Host "Then create $venv\.ready once `import torch, ultralytics; from osgeo import gdal` succeeds." -ForegroundColor Yellow
