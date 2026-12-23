"""Helpers shared by the API modules: JSON-safe values and tables cached by file version."""

from __future__ import annotations

import math
import threading
from collections import OrderedDict
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd

from aabflow.config import DATA, params, path

_PARQUET_MAX = 48
_parquet_lock = threading.Lock()
_parquet_cache: OrderedDict[tuple[str, int], pd.DataFrame] = OrderedDict()
_run_invalidators: list[Callable[[str], None]] = []

_scores_lock = threading.Lock()
_scores_state: tuple[int, pd.DataFrame, Any, int] | None = None


def clean(v):
    """JSON-safe: NaN/inf/NaT/NA -> None, numpy -> python, timestamps -> ISO strings."""
    if v is None:
        return None
    if isinstance(v, dict):
        return {k: clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, np.ndarray)):
        return [clean(x) for x in v]
    if isinstance(v, (bool, np.bool_)):
        return bool(v)
    if isinstance(v, (int, np.integer)):
        return int(v)
    if isinstance(v, (float, np.floating)):
        f = float(v)
        return f if math.isfinite(f) else None
    if isinstance(v, str):
        return v
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(v, pd.Timestamp):
        return v.isoformat()
    if isinstance(v, np.datetime64):
        return pd.Timestamp(v).isoformat()
    return v


def records(df: pd.DataFrame) -> list[dict]:
    return clean(df.to_dict("records"))


def mtime(p: Path) -> int:
    return p.stat().st_mtime_ns


# Tables are cached by file and modification time: a pipeline re-run is served at once, no restart.
def parquet(p: Path) -> pd.DataFrame:
    # A missing file raises FileNotFoundError, which the handler turns into 503 (or 404 for runs).
    key = (str(p), p.stat().st_mtime_ns)
    with _parquet_lock:
        df = _parquet_cache.get(key)
        if df is not None:
            _parquet_cache.move_to_end(key)
            return df
    df = pd.read_parquet(p)
    with _parquet_lock:
        _parquet_cache[key] = df
        _parquet_cache.move_to_end(key)
        while len(_parquet_cache) > _PARQUET_MAX:
            _parquet_cache.popitem(last=False)
    return df


def register_run_cache_invalidator(fn: Callable[[str], None]) -> None:
    _run_invalidators.append(fn)


def invalidate_run_cache(run_id: str) -> None:
    """Evict cached tables and responses associated with a deleted run."""
    run_dir = str((DATA / "runs" / run_id).resolve())
    with _parquet_lock:
        stale = [
            k
            for k in _parquet_cache
            if str(Path(k[0]).resolve()).startswith(run_dir + "/")
            or str(Path(k[0]).resolve()) == run_dir
        ]
        for k in stale:
            _parquet_cache.pop(k, None)
    for fn in _run_invalidators:
        fn(run_id)


@lru_cache(maxsize=1)
def _fields_geo(_mtime: int) -> gpd.GeoDataFrame:
    return gpd.read_parquet(path("fields", "fields.parquet"))


def fields_geo() -> gpd.GeoDataFrame:
    return _fields_geo(mtime(path("fields", "fields.parquet")))


@lru_cache(maxsize=1)
def _fields(_mtime: int) -> pd.DataFrame:
    return pd.DataFrame(_fields_geo(_mtime).drop(columns="geometry")).set_index("field_id")


def fields() -> pd.DataFrame:
    return _fields(mtime(path("fields", "fields.parquet")))


@lru_cache(maxsize=1)
def _commands_geo(_mtime: int) -> gpd.GeoDataFrame:
    return gpd.read_parquet(path("fields", "commands.parquet"))


def commands_geo() -> gpd.GeoDataFrame:
    return _commands_geo(mtime(path("fields", "commands.parquet")))


@lru_cache(maxsize=1)
def _commands(_mtime: int) -> pd.DataFrame:
    return pd.DataFrame(_commands_geo(_mtime).drop(columns="geometry")).set_index("command")


def commands() -> pd.DataFrame:
    return _commands(mtime(path("fields", "commands.parquet")))


def cached_scores_if_loaded() -> tuple[pd.DataFrame, Any, int] | None:
    """Return full season Scores only if already loaded for the current fields table."""
    m = mtime(path("fields", "fields.parquet"))
    state = _scores_state
    if state is not None and state[0] == m:
        return state[1], state[2], state[3]
    return None


def season_scores() -> tuple[pd.DataFrame, Any, int]:
    """Lock-protected shared loader for full season Scores (used by replan)."""
    global _scores_state
    m = mtime(path("fields", "fields.parquet"))
    state = _scores_state
    if state is not None and state[0] == m:
        return state[1], state[2], state[3]
    with _scores_lock:
        if _scores_state is not None and _scores_state[0] == m:
            return _scores_state[1], _scores_state[2], _scores_state[3]
        from aabflow.plan import run, score

        season = pd.Timestamp(params()["season"]["start"]).year
        wf = run.wheat_fields(fields().reset_index())
        sc = score.score(wf, season)
        _scores_state = (m, wf, sc, season)
        return wf, sc, season
