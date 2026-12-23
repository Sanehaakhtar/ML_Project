"""Project paths and parameters (params.yaml)."""

from __future__ import annotations

import json
import os
from functools import cache
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(os.environ.get("AABFLOW_ROOT", Path(__file__).resolve().parents[2]))
DATA = ROOT / "data"
MODELS = ROOT / "models"
REPORTS = ROOT / "reports"
VISION = ROOT / "vision"


def merge(base: dict, over: dict) -> dict:
    """Deep merge: dicts merge key by key, anything else in `over` replaces."""
    out = dict(base)
    for k, v in over.items():
        out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


@cache
def params() -> dict[str, Any]:
    """params.yaml, plus any overrides in AABFLOW_PARAMS (JSON).

    An analysis run sets AABFLOW_PARAMS for its own process; worker processes it starts inherit
    the environment, so every part of the run sees the same values and nothing else does.
    """
    with open(ROOT / "params.yaml", encoding="utf-8") as fh:
        p = yaml.safe_load(fh)
    over = os.environ.get("AABFLOW_PARAMS")
    return merge(p, json.loads(over)) if over else p


def path(*parts: str) -> Path:
    """A path under data/, with its parent created."""
    p = DATA.joinpath(*parts)
    p.parent.mkdir(parents=True, exist_ok=True)
    return p
