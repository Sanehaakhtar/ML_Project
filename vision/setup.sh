#!/usr/bin/env bash
# Build the Delineate Anything v2 environment and fetch its weights.
#
#   vision/setup.sh          CPU build in vision/.venv (what the app needs; ~0.5 GB)
#   vision/setup.sh gpu      CUDA 13 build in vision/.venv-gpu (RTX 50-series; ~4 GB), used
#                            automatically when present and a GPU is visible
set -euo pipefail
cd "$(dirname "$0")"
DEVICE=${1:-cpu}
REPO=https://github.com/Lavreniuk/Delineate-Anything.git
COMMIT=${DELINEATE_COMMIT:-$(cat vendor/COMMIT 2>/dev/null || git ls-remote "$REPO" HEAD | cut -f1)}
if [ ! -d vendor/delineate-anything ]; then
  git clone --quiet "$REPO" vendor/delineate-anything
fi
git -C vendor/delineate-anything checkout --quiet "$COMMIT"
echo "$COMMIT" > vendor/COMMIT

if [ "$DEVICE" = gpu ]; then
  VENV=.venv-gpu
  TORCH=(torch==2.16.0 torchvision)
else
  VENV=.venv
  TORCH=(--index-url https://download.pytorch.org/whl/cpu torch==2.16.0 torchvision)
fi
uv venv --quiet --python 3.12 "$VENV"
uv pip install --quiet --python "$VENV/bin/python" "${TORCH[@]}"
uv pip install --quiet --python "$VENV/bin/python" -r vendor/delineate-anything/requirements.txt numpy setuptools wheel
uv pip install --quiet --python "$VENV/bin/python" --no-build-isolation "gdal[numpy]==$(gdal-config --version)"

mkdir -p weights
if [ ! -f weights/DelineateAnythingv2.pt ]; then
  curl -sSL -o weights/DelineateAnythingv2.pt \
    "https://huggingface.co/MykolaL/DelineateAnything/resolve/main/DelineateAnythingv2.pt?download=true"
fi
sha256sum weights/DelineateAnythingv2.pt > weights/SHA256SUMS
"$VENV/bin/python" -c "import torch, ultralytics; from osgeo import gdal; print('torch', torch.__version__, 'cuda', torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else '-'); print('ultralytics', ultralytics.__version__, 'gdal', gdal.__version__)"
touch "$VENV/.ready"  # marks a complete install; delineate only uses an environment that has it
