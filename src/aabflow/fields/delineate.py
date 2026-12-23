"""Run Delineate Anything v2 on every prepared Sentinel-2 scene.

Delineate runs in its own environment (vision/.venv) because it pins its own torch and
ultralytics. It uses the GPU when one is available and falls back to the CPU otherwise.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import yaml

from aabflow.config import VISION, params, path

DELINEATE = VISION / "vendor" / "delineate-anything"


def _venv_python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def python() -> str:
    """The GPU build when a complete one exists (dev speed), else the CPU build the app ships with.

    vision/setup.sh (or vision/setup.ps1 on Windows) writes .ready into an environment only after
    it installs and imports cleanly, so an interrupted install is never picked.
    """
    want = os.environ.get("AABFLOW_VISION", "auto")
    gpu = VISION / ".venv-gpu"
    if want == "gpu" or (want == "auto" and (gpu / ".ready").exists()):
        return str(_venv_python(gpu))
    return str(_venv_python(VISION / ".venv"))


WEIGHTS = VISION / "weights" / "DelineateAnythingv2.pt"


def config(work: Path) -> Path:
    p = params()["fields"]["delineate"]
    with open(DELINEATE / "conf_sample.yaml", encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh)
    model = str(WEIGHTS)
    cfg["model"] = [model]
    cfg["super_resolution"] = p["super_resolution"]
    cfg["data_loader"]["bands"] = [1, 2, 3]
    cfg["data_loader"]["nodata_value"] = [0, 0, 0]
    for pass_ in cfg["passes"]:
        for m in pass_["model_args"]:
            m["name"] = model
            m["minimal_confidence"] = p["min_confidence"]
        pass_["delineation_config"]["pixel_area_threshold"] = p["pixel_area_threshold"]
    cfg["filtering_args"]["minimum_area_m2"] = params()["fields"]["min_area_ha"] * 10_000
    cfg["filtering_args"]["minimum_hole_area_m2"] = 1000
    out = work / "config.yaml"
    out.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    return out


def done(raw: Path, stem: str) -> bool:
    """Delineate writes <scene>.gpkg as it goes and <scene>.simp.gpkg last: that marks a finished scene."""
    return (raw / f"{stem}.simp.gpkg").exists()


def run(only: list[str] | None = None, force: bool = False) -> None:
    """Delineate every scene not done yet (resumable), or only the named ones."""
    if not Path(python()).exists() or not WEIGHTS.exists():
        hint = "vision\\setup.ps1" if os.name == "nt" else "vision/setup.sh"
        raise SystemExit(f"Delineate environment missing: run {hint}")
    scenes = sorted(path("s2", "scenes").glob("*.tif"))
    if not scenes:
        raise SystemExit("No scenes: run `aab data sentinel2` first")
    raw = path("fields", "raw", "x").parent
    raw.mkdir(parents=True, exist_ok=True)
    scenes = [
        t for t in scenes if (not only or t.stem in only) and (force or not done(raw, t.stem))
    ]
    if not scenes:
        print("delineate: nothing to do")
        return
    for t in scenes:  # a scene interrupted mid-way leaves a partial outline file
        for f in raw.glob(f"{t.stem}.*"):
            f.unlink()
    print("delineate:", ", ".join(t.stem for t in scenes))
    # One work folder per single-scene run, so several scenes can run side by side.
    base = path("fields", "delineate", "x").parent
    work = base / scenes[0].stem if len(scenes) == 1 else base
    work.mkdir(parents=True, exist_ok=True)
    inputs = work / "input"
    shutil.rmtree(inputs, ignore_errors=True)
    for tif in scenes:
        entry = inputs / tif.stem
        entry.mkdir(parents=True)
        dst = entry / "image.tif"
        src = tif.resolve()
        try:
            dst.symlink_to(src)
        except OSError:
            try:
                os.link(src, dst)
            except OSError:
                shutil.copy2(src, dst)
    batch = {
        "base_config": str(config(work)),
        "data_root": str(inputs),
        "output_root": str(raw),
        "temp_root": str(work / "temp"),
        "keep_temp": False,
        "mask_root": str(work / "masks"),
        "include": None,
        "exclude": None,
        "override": None,
    }
    (work / "masks").mkdir(exist_ok=True)
    batch_file = work / "batch.yaml"
    batch_file.write_text(yaml.safe_dump(batch, sort_keys=False), encoding="utf-8")
    subprocess.run([python(), "delineate.py", "-b", str(batch_file)], cwd=DELINEATE, check=True)
    print(
        "delineated:",
        ", ".join(p.stem for p in sorted(raw.glob("*.gpkg")) if not p.name.endswith(".simp.gpkg")),
    )
