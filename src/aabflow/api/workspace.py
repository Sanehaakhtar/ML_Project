"""The workspace API: areas, live previews, and analysis runs.

  GET    /api/limits                       ranges and defaults for every setting
  GET    /api/canals                       canals in the area (by name), drains and ditches
  GET    /api/network                      the wider canal system around the area (GeoJSON)
  POST   /api/areas/preview                fields inside an area (whole block, canal band, outline)
  POST   /api/wheat/preview                wheat and sowing dates with other detection rules
  POST   /api/layout/preview               watercourses laid out with other settings
  GET    /api/runs                         season plans and your runs, newest first
  POST   /api/runs                         queue a plan or a sweep with your settings
  GET    /api/runs/{id}                    settings, progress, summary
  DELETE /api/runs/{id}                    cancel a queued or running run, or delete a finished one
  GET    /api/runs/{id}/log                the run's log (last lines)
  GET    /api/runs/{id}/plan               per-field plan, watercourses, weekly water, totals
  GET    /api/runs/{id}/commands.geojson   the run's watercourses: outline and outlet
  GET    /api/runs/{id}/commands/{c}       one watercourse: weekly water and its turn sheet
  GET    /api/runs/{id}/fields/{f}         one field in this run, against warabandi
  GET    /api/fields/{f}/response          the field's predicted yield for 0, 1, 2 ... turns

The previews run in the API process with explicit parameters (no global state); runs go to the
queue, which starts each one in its own process.
"""

from __future__ import annotations

import json
import math
import re
import shutil
import threading
from collections import OrderedDict
from functools import lru_cache
from pathlib import Path
from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel

from aabflow import runs
from aabflow.api.common import (
    cached_scores_if_loaded,
    clean,
    commands_geo,
    fields_geo,
    invalidate_run_cache,
    mtime,
    parquet,
    records,
    register_run_cache_invalidator,
)
from aabflow.api.queue import QUEUE, status
from aabflow.config import DATA, MODELS, params, path

router = APIRouter(prefix="/api")

BUILTIN = re.compile(r"^season-([a-z0-9]+)-a(\d+)$")

_cache_lock = threading.Lock()
_plan_bytes_cache: OrderedDict[tuple, bytes] = OrderedDict()
_PLAN_CACHE_MAX = 12
_outlines_cache: OrderedDict[tuple, dict] = OrderedDict()
_OUTLINES_CACHE_MAX = 16
_run_layout_cache: OrderedDict[tuple, dict] = OrderedDict()
_RUN_LAYOUT_CACHE_MAX = 16


def _evict_run_caches(run_id: str) -> None:
    with _cache_lock:
        for cache in (_plan_bytes_cache, _outlines_cache, _run_layout_cache):
            stale = [k for k in cache if k[0] == run_id]
            for k in stale:
                cache.pop(k, None)


register_run_cache_invalidator(_evict_run_caches)


class Body(BaseModel):
    region: dict[str, Any] = {"kind": "all"}
    rules: dict[str, float] = {}


def bad(e: Exception) -> HTTPException:
    return HTTPException(422, str(e))


# ---------------------------------------------------------------------------- base data


def base() -> gpd.GeoDataFrame:
    return fields_geo()


def area_fields(region: dict) -> gpd.GeoDataFrame:
    try:
        r = runs.check({"region": region})["region"]
        f = base()
        if r["kind"] == "all":
            return f
        return f[runs.in_region(f, r)].reset_index(drop=True)
    except runs.RunError as e:
        raise bad(e) from None


# ---------------------------------------------------------------------------- settings


@router.get("/limits")
def limits() -> dict:
    p = params()
    pl, fl = p["planner"], p["fields"]
    return {
        "ranges": runs.RANGES,
        "defaults": {
            "supply": 1.0,
            "alpha": 0.8,
            "effort": "standard",
            "closure": pl["closure"],
            "water": {k: pl[k] for k in runs.WATER_KEYS},
            "wheat": {k: fl["wheat"][k] for k in runs.WHEAT_KEYS},
            "layout": {k: fl["layout"][k] for k in runs.LAYOUT_KEYS},
        },
        "effort": {
            "quick": "A first look: a few seconds per watercourse. Its plans can fall several "
            "points short of a standard run's.",
            "standard": "10 s or more per watercourse; each plan ends within a few percent of the "
            "best possible. The season plans use this.",
            "thorough": "30 s or more per watercourse, for the plan you will hand out.",
        },
        "season": p["season"],
    }


# ---------------------------------------------------------------------------- canals and areas


@lru_cache(maxsize=2)
def _canals(_ww_mtime: int, _fields_mtime: int, has_network: bool) -> dict:
    ww = runs.waterways_wgs84()
    proj = ww.to_crs(runs.crs())
    ww["length_km"] = proj.length / 1000.0
    f = base()
    centroids = f.geometry.centroid
    cx = centroids.x.to_numpy()
    cy = centroids.y.to_numpy()
    wheat = f.wheat.to_numpy(dtype=bool)
    area_ha = f.area_ha.to_numpy(dtype=float)

    canals_df = ww[ww.waterway == "canal"].copy()
    canals_df["key"] = [
        n if isinstance(n, str) and n.strip() else f"way-{i}"
        for n, i in zip(canals_df.name, canals_df.osm_id, strict=True)
    ]

    out = []
    english = params()["area"].get("canal_names", {})
    for key, g in canals_df.groupby("key"):
        geom = g.geometry.union_all()
        named = not key.startswith("way-")
        band = proj.loc[g.index].geometry.union_all().buffer(1500.0)
        inside = shapely.contains_xy(band, cx, cy)
        out.append(
            {
                "key": key,
                "name": english.get(key, key) if named else "Unnamed canal",
                "osm_name": key if named else None,
                "ways": int(len(g)),
                "length_km": float(ww.loc[g.index, "length_km"].sum()),
                "fields_1500m": int(inside.sum()),
                "wheat_ha_1500m": float(area_ha[inside & wheat].sum()),
                "geometry": json.loads(gpd.GeoSeries([geom], crs=4326).to_json())["features"][0][
                    "geometry"
                ],
                "band_km2": float(band.area / 1e6),
            }
        )
    out.sort(key=lambda c: -c["length_km"])
    counts = ww.waterway.value_counts().to_dict()
    return clean({"canals": out, "counts": counts, "network": has_network})


@router.get("/canals")
def canals() -> dict:
    return _canals(
        mtime(path("osm", "waterways.geojson")),
        mtime(path("fields", "fields.parquet")),
        path("osm", "network.geojson").exists(),
    )


@lru_cache(maxsize=1)
def _network(_m: int) -> dict:
    d = json.loads(path("osm", "network.geojson").read_text(encoding="utf-8"))
    english = params()["area"].get("canal_names", {})
    for f in d["features"]:
        n = f["properties"].get("name")
        if n:
            f["properties"]["label"] = english.get(n, n)
    return d


@router.get("/network")
def network() -> dict:
    f = path("osm", "network.geojson")
    if not f.exists():
        raise HTTPException(404, "the wider canal network is not downloaded (aab data network)")
    return _network(mtime(f))


@router.post("/areas/preview")
def area_preview(body: Body) -> dict:
    f = area_fields(body.region)
    w = f[f.wheat]
    try:
        outline = runs.region_geojson(runs.check({"region": body.region})["region"])
    except runs.RunError as e:
        raise bad(e) from None
    return clean(
        {
            "fields": int(len(f)),
            "area_ha": float(f.area_ha.sum()),
            "wheat_fields": int(len(w)),
            "wheat_ha": float(w.area_ha.sum()),
            "planned_wheat": int(w.sowing_date.notna().sum()),
            "watercourses": int(f.command.nunique()),
            "outline": outline,
            "field_ids": f.field_id.tolist(),
        }
    )


@router.post("/wheat/preview")
def wheat_preview(body: Body) -> dict:
    extra = set(body.rules) - set(runs.WHEAT_KEYS)
    if extra:
        raise HTTPException(422, f"unknown wheat rules: {', '.join(sorted(extra))}")
    for k, v in body.rules.items():
        lo, hi = runs.RANGES[k]
        if not math.isfinite(v) or not lo <= v <= hi:
            raise HTTPException(422, f"{k} must be between {lo:g} and {hi:g}")
    return _wheat(key(body), mtime(path("fields", "fields.parquet")))


def key(body: Body) -> str:
    return json.dumps({"region": body.region, "rules": body.rules}, sort_keys=True)


@lru_cache(maxsize=16)
def _wheat(k: str, _m: int) -> dict:
    body = Body(**json.loads(k))
    f = area_fields(body.region)
    if f.empty:
        raise HTTPException(422, "No fields lie inside this area.")
    g = runs.reclassify(f, body.rules) if body.rules else f
    w = g[g.wheat]
    sown = w.sowing_date.dropna()
    was = f.set_index("field_id").wheat
    now = g.set_index("field_id").wheat
    summary = clean(
        {
            "fields": int(len(g)),
            "wheat_fields": int(len(w)),
            "wheat_ha": float(w.area_ha.sum()),
            "with_sowing_date": int(len(sown)),
            "sowing_median": sown.median() if len(sown) else None,
            "sowing_p10": sown.quantile(0.1) if len(sown) else None,
            "sowing_p90": sown.quantile(0.9) if len(sown) else None,
            "added": int((now & ~was).sum()),
            "removed": int((~now & was).sum()),
        }
    )
    summary["wheat"] = w.field_id.tolist()
    valid_sow = w[w.sowing_date.notna()]
    summary["sowing"] = dict(
        zip(
            valid_sow.field_id.tolist(),
            valid_sow.sowing_date.dt.strftime("%Y-%m-%d").tolist(),
            strict=True,
        )
    )
    return summary


def hulls(lay: pd.DataFrame, geo: gpd.GeoDataFrame) -> dict:
    """Watercourse outlines (convex hull of member fields) in lon/lat."""
    geoms = geo.set_index("field_id").geometry.reindex(lay.field_id)
    cmds, poly_list = [], []
    for cmd, s in geoms.groupby(lay.command.values):
        valid = s.dropna().to_numpy()
        if len(valid) == 0:
            continue
        cmds.append(cmd)
        poly_list.append(shapely.convex_hull(shapely.GeometryCollection(valid)))
    if not cmds:
        return {"type": "FeatureCollection", "features": []}
    h = gpd.GeoSeries(poly_list, crs=geo.crs).to_crs(4326).simplify(0.00005)
    return json.loads(gpd.GeoDataFrame({"command": cmds}, geometry=h.values, crs=4326).to_json())


@router.post("/layout/preview")
def layout_preview(body: Body) -> dict:
    extra = set(body.rules) - set(runs.LAYOUT_KEYS)
    if extra:
        raise HTTPException(422, f"unknown layout settings: {', '.join(sorted(extra))}")
    for k, v in body.rules.items():
        lo, hi = runs.RANGES[k]
        if not math.isfinite(v) or not lo <= v <= hi:
            raise HTTPException(422, f"{k} must be between {lo:g} and {hi:g}")
    return _layout(
        key(body),
        mtime(path("fields", "fields.parquet")),
        mtime(path("fields", "commands.parquet")),
    )


@lru_cache(maxsize=16)
def _layout(k: str, _m_fields: int, _m_cmds: int) -> dict:
    body = Body(**json.loads(k))
    try:
        region = runs.check({"region": body.region})["region"]
    except runs.RunError as e:
        raise bad(e) from None
    if not body.rules and region.get("kind") == "all":
        f = base()
        lay = f
        cmds = commands_geo()
    else:
        f = area_fields(region)
        if f.empty:
            raise HTTPException(422, "No fields lie inside this area.")
        lay, cmds = runs.layout(f, body.rules)
    ll = cmds.to_crs(4326).geometry
    q = params()["planner"]["water_allowance_l_s_ha"]
    table_df = cmds.drop(columns="geometry").assign(
        outlet_lon=ll.x.values, outlet_lat=ll.y.values, discharge_l_s=cmds.area_ha.values * q
    )
    return clean(
        {
            "commands": records(table_df),
            "assign": dict(zip(lay.field_id, lay.command, strict=True)),
            "position": dict(zip(lay.field_id, lay.position, strict=True)),
            "outlines": hulls(lay[["field_id", "command"]], f),
        }
    )


# ---------------------------------------------------------------------------- runs


CASE_NAME = {"normal": "full supply", "cut20": "80% supply", "cut40": "60% supply"}


def builtin_ids() -> list[str]:
    s = path("plan", "summary.json")
    if not s.exists():
        return []
    plans = json.loads(s.read_text(encoding="utf-8"))["plans"]
    return [f"season-{p['case']}-a{round(p['alpha'] * 10):d}" for p in plans]


def files(run_id: str) -> dict[str, Path]:
    m = BUILTIN.match(run_id)
    if m:
        case, a = m.groups()
        d = DATA / "plan" / f"{case}_a{a}"
        if not d.exists():
            raise HTTPException(404, f"no season plan {run_id}")
        return {
            "fields": d / "fields.parquet",
            "commands": d / "commands.parquet",
            "weekly": d / "weekly.parquet",
            "turns": d / "turns.parquet",
            "warabandi": DATA / "plan" / f"warabandi_{case}.parquet",
            "layout": path("fields", "fields.parquet"),
            "command_info": path("fields", "commands.parquet"),
        }
    d = runs.RUNS / run_id
    if not re.fullmatch(r"[a-z0-9-]+", run_id) or not (d / "config.json").exists():
        raise HTTPException(404, f"no run {run_id}")
    return {
        k: d / f"{k}.parquet"
        for k in ("fields", "commands", "weekly", "turns", "warabandi", "layout", "command_info")
    }


def table(f: Path, index: str | None = None, *, run_id: str | None = None) -> pd.DataFrame:
    try:
        t = parquet(f)
    except FileNotFoundError:
        if run_id and not BUILTIN.match(run_id):
            raise HTTPException(404, f"missing artifact {f.name} for run {run_id}") from None
        raise
    if "geometry" in t.columns:
        t = t.drop(columns="geometry")
    return t.set_index(index) if index and index in t.columns else t


def builtin_config(run_id: str) -> dict:
    case, a = BUILTIN.match(run_id).groups()
    alpha = int(a) / 10
    p = params()
    supply = p["backtest"]["supply_cases"][case]
    return {
        "name": f"Season plan, {CASE_NAME.get(case, case)}, {'most wheat' if alpha == 0 else 'fair share'}",
        "kind": "plan",
        "builtin": True,
        "region": {"kind": "all"},
        "supply": supply,
        "alpha": alpha,
        "effort": "standard",
        "closure": p["planner"]["closure"],
        "water": {},
        "wheat": {},
        "layout": {},
    }


def _run_supply(run_id: str) -> float:
    if BUILTIN.match(run_id):
        return float(builtin_config(run_id)["supply"])
    cfg_path = runs.RUNS / run_id / "config.json"
    if not cfg_path.exists():
        raise HTTPException(404, f"no run {run_id}")
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    return float(cfg.get("supply", 1.0))


@lru_cache(maxsize=64)
def _summary(run_id: str, _m: int) -> dict:
    fs = files(run_id)
    pf, pc = table(fs["fields"]), table(fs["commands"])
    wb, lay = table(fs["warabandi"]), table(fs["layout"], "field_id")
    area = lay.area_ha.reindex(pf.index)
    prod = float((pf.pred_yield_t_ha * area).sum())
    wprod = float((wb.pred_yield_t_ha * lay.area_ha.reindex(wb.index)).sum())
    pos = lay.position.reindex(pf.index)

    def mean(p: str) -> float:
        m = (pos == p).to_numpy()
        w = area[m]
        if not m.any() or float(w.sum()) <= 0:
            return float("nan")
        return float(np.average(pf.pred_yield_t_ha[m], weights=w))

    head_m, tail_m = mean("head"), mean("tail")
    thr = (
        tail_m / head_m
        if (math.isfinite(head_m) and math.isfinite(tail_m) and head_m > 0)
        else None
    )
    gain = prod / wprod - 1 if (math.isfinite(prod) and math.isfinite(wprod) and wprod > 0) else None
    cfg = builtin_config(run_id)
    return {
        "supply": cfg["supply"],
        "alpha": cfg["alpha"],
        "fields": int(len(pf)),
        "wheat_ha": float(area.sum()),
        "production_t": prod,
        "warabandi_production_t": wprod,
        "gain": gain,
        "worst_ry": float(pf.ry.min()) if len(pf) else None,
        "p10_ry": float(pf.ry.quantile(0.1)) if len(pf) else None,
        "tail_head_ratio": thr,
        "planned_m3": float(pc.planned_m3.sum()),
        "capacity_m3": float(pc.capacity_m3.sum()),
        "optimal_share": float((pc.status == "OPTIMAL").mean()) if len(pc) else None,
        "max_gap": float(pc.gap.max()) if len(pc) else None,
        "commands": int(len(pc)),
    }


def run_entry(run_id: str) -> dict:
    if BUILTIN.match(run_id):
        fs = files(run_id)
        return {
            "id": run_id,
            "config": builtin_config(run_id),
            "status": {"state": "done", "progress": 1.0, "message": "Done"},
            "summary": _summary(run_id, mtime(fs["fields"])),
        }
    d = runs.RUNS / run_id
    files(run_id)  # 404 if unknown
    cfg = json.loads((d / "config.json").read_text(encoding="utf-8"))
    sm = d / "summary.json"
    summary = None
    if sm.exists():
        try:
            summary = json.loads(sm.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            summary = None
    return {
        "id": run_id,
        "config": cfg,
        "status": status(run_id),
        "summary": summary,
    }


@router.get("/runs")
def list_runs() -> list[dict]:
    QUEUE.start()
    mine = runs.listing()
    return clean(mine + [run_entry(i) for i in builtin_ids()])


@router.post("/runs")
def create_run(cfg: dict[str, Any]) -> dict:
    try:
        rid = runs.create(cfg)
    except runs.RunError as e:
        raise bad(e) from None
    QUEUE.start()
    return clean(run_entry(rid))


@router.get("/runs/{run_id}")
def get_run(run_id: str) -> dict:
    return clean(run_entry(run_id))


@router.delete("/runs/{run_id}")
def delete_run(run_id: str) -> dict:
    if BUILTIN.match(run_id):
        raise HTTPException(
            403, "season plans are part of the pipeline; re-run `aab plan season` instead"
        )
    files(run_id)
    st = status(run_id).get("state")
    if st in ("queued", "running"):
        QUEUE.cancel(run_id)
        invalidate_run_cache(run_id)
        return {"id": run_id, "state": "cancelled"}
    shutil.rmtree(runs.RUNS / run_id, ignore_errors=True)
    invalidate_run_cache(run_id)
    return {"id": run_id, "state": "deleted"}


@router.get("/runs/{run_id}/log")
def run_log(run_id: str, lines: int = Query(40, ge=1, le=2000)) -> dict:
    files(run_id)
    f = runs.RUNS / run_id / "log.txt"
    text = f.read_text(encoding="utf-8", errors="replace").splitlines() if f.exists() else []
    text = [t for t in text if "Warning" not in t and "warnings.warn" not in t]
    err = runs.RUNS / run_id / "error.txt"
    return {"lines": text[-lines:], "error": err.read_text(encoding="utf-8")[-4000:] if err.exists() else None}


def need_done(run_id: str) -> dict[str, Path]:
    fs = files(run_id)
    if not BUILTIN.match(run_id) and status(run_id).get("state") != "done":
        raise HTTPException(
            409, f"run {run_id} has no plan yet ({status(run_id).get('state', 'unknown')})"
        )
    if not fs["fields"].exists():
        raise HTTPException(409, f"run {run_id} is a sweep; it has points, not a plan")
    return fs


@router.get("/runs/{run_id}/plan")
def run_plan(run_id: str) -> Response:
    fs = need_done(run_id)
    try:
        cache_key = (
            run_id,
            mtime(fs["fields"]),
            mtime(fs["commands"]),
            mtime(fs["weekly"]),
            mtime(fs["warabandi"]),
            mtime(fs["layout"]),
        )
    except FileNotFoundError:
        if not BUILTIN.match(run_id):
            raise HTTPException(404, f"plan files missing for run {run_id}") from None
        raise
    with _cache_lock:
        cached = _plan_bytes_cache.get(cache_key)
        if cached is not None:
            _plan_bytes_cache.move_to_end(cache_key)
            return Response(content=cached, media_type="application/json")

    pf = table(fs["fields"], run_id=run_id)
    pc = table(fs["commands"], run_id=run_id)
    wb = table(fs["warabandi"], run_id=run_id)
    lay = table(fs["layout"], "field_id", run_id=run_id)
    out = (
        pf.drop(columns=["turn_days"])
        .join(wb.add_prefix("warabandi_"))
        .join(lay[["area_ha", "command", "position"]])
    )
    area = out.area_ha
    totals = {
        "production_t": float((out.pred_yield_t_ha * area).sum()),
        "warabandi_production_t": float((out.warabandi_pred_yield_t_ha * area).sum()),
        "planned_m3": float(pc.planned_m3.sum()),
        "capacity_m3": float(pc.capacity_m3.sum()),
        "worst_ry": float(out.ry.min()) if len(out) else None,
        "fields": int(len(out)),
        "wheat_ha": float(area.sum()),
    }
    by_pos = out.groupby("position").apply(
        lambda g: pd.Series(
            {
                "plan_t_ha": np.average(g.pred_yield_t_ha, weights=g.area_ha),
                "warabandi_t_ha": np.average(g.warabandi_pred_yield_t_ha, weights=g.area_ha),
                "ha": g.area_ha.sum(),
            }
        ),
        include_groups=False,
    )
    wk = (
        table(fs["weekly"], run_id=run_id)
        .groupby(["week", "week_start"], as_index=False)[["planned_m3", "capacity_m3"]]
        .sum()
    )
    body = {
        "totals": clean(totals),
        "by_position": clean(by_pos.reset_index().to_dict("records")),
        "fields": records(out.reset_index()),
        "commands": records(pc),
        "weekly": records(wk),
    }
    payload = json.dumps(body, separators=(",", ":"), allow_nan=False).encode("utf-8")
    with _cache_lock:
        _plan_bytes_cache[cache_key] = payload
        _plan_bytes_cache.move_to_end(cache_key)
        while len(_plan_bytes_cache) > _PLAN_CACHE_MAX:
            _plan_bytes_cache.popitem(last=False)
    return Response(content=payload, media_type="application/json")


def _outlines_for(run_id: str, fs: dict[str, Path]) -> dict:
    is_builtin = bool(BUILTIN.match(run_id))
    cache_id = "__builtin__" if is_builtin else run_id
    try:
        cache_key = (cache_id, mtime(fs["layout"]), mtime(fs["command_info"]))
    except FileNotFoundError:
        if not is_builtin:
            raise HTTPException(404, f"layout files missing for run {run_id}") from None
        raise
    with _cache_lock:
        cached = _outlines_cache.get(cache_key)
        if cached is not None:
            _outlines_cache.move_to_end(cache_key)
            return cached

    geo = base()
    if is_builtin:
        lay = geo[["field_id", "command"]]
        cmds = commands_geo()
        ll = cmds.to_crs(4326).geometry
        info = cmds.drop(columns="geometry").assign(
            outlet_lon=ll.x.values, outlet_lat=ll.y.values
        ).set_index("command")
    else:
        lay = table(fs["layout"], run_id=run_id)
        if "field_id" not in lay.columns:
            lay = lay.reset_index()
        info = table(fs["command_info"], "command", run_id=run_id)

    out = hulls(lay[["field_id", "command"]], geo)
    for ft in out["features"]:
        c = ft["properties"]["command"]
        if c in info.index:
            row = info.loc[c]
            ft["properties"]["area_ha"] = float(row["area_ha"])
            if "outlet_lon" in info.columns and pd.notna(row["outlet_lon"]):
                ft["properties"]["outlet_lon"] = float(row["outlet_lon"])
            if "outlet_lat" in info.columns and pd.notna(row["outlet_lat"]):
                ft["properties"]["outlet_lat"] = float(row["outlet_lat"])

    with _cache_lock:
        _outlines_cache[cache_key] = out
        _outlines_cache.move_to_end(cache_key)
        while len(_outlines_cache) > _OUTLINES_CACHE_MAX:
            _outlines_cache.popitem(last=False)
    return out


@router.get("/runs/{run_id}/commands.geojson")
def run_outlines(run_id: str) -> dict:
    fs = files(run_id)
    if not fs["layout"].exists():
        raise HTTPException(409, f"run {run_id} has no layout yet")
    return _outlines_for(run_id, fs)


@router.get("/runs/{run_id}/layout")
def run_layout(run_id: str) -> dict:
    """The wheat fields a run planned and their position on their watercourse (sweeps too)."""
    fs = files(run_id)
    if not fs["layout"].exists():
        raise HTTPException(409, f"run {run_id} has no layout yet")
    is_builtin = bool(BUILTIN.match(run_id))
    cache_id = "__builtin__" if is_builtin else run_id
    cache_key = (cache_id, mtime(fs["layout"]))
    with _cache_lock:
        cached = _run_layout_cache.get(cache_key)
        if cached is not None:
            _run_layout_cache.move_to_end(cache_key)
            return cached
    lay = table(fs["layout"], run_id=run_id)
    if "field_id" not in lay.columns:
        lay = lay.reset_index()
    lay = lay[lay.command.notna()]
    planned = lay[lay.wheat.astype(bool) & lay.sowing_date.notna()]
    res = {
        "position": dict(
            zip(planned.field_id.astype(str), planned.position.astype(str), strict=True)
        ),
        "commands": int(lay.command.nunique()),
    }
    with _cache_lock:
        _run_layout_cache[cache_key] = res
        _run_layout_cache.move_to_end(cache_key)
        while len(_run_layout_cache) > _RUN_LAYOUT_CACHE_MAX:
            _run_layout_cache.popitem(last=False)
    return res


@router.get("/runs/{run_id}/commands/{command}")
def run_command(run_id: str, command: str) -> dict:
    fs = need_done(run_id)
    info = table(fs["command_info"], "command", run_id=run_id)
    if command not in info.index:
        raise HTTPException(404, f"unknown watercourse {command}")
    wk = table(fs["weekly"], run_id=run_id)
    ts = table(fs["turns"], run_id=run_id)
    pc = table(fs["commands"], "command", run_id=run_id)
    supply = _run_supply(run_id)
    cmd_row = info.loc[command].to_dict() | {"id": command, "supply": supply}
    if "discharge_m3_s" in cmd_row and cmd_row["discharge_m3_s"] is not None:
        base_q = float(cmd_row["discharge_m3_s"])
        eff_q = base_q * supply
        cmd_row["full_discharge_m3_s"] = base_q
        cmd_row["effective_discharge_m3_s"] = eff_q
        cmd_row["discharge_m3_s"] = eff_q
    return {
        "command": clean(cmd_row),
        "solve": clean(pc.loc[command].to_dict()) if command in pc.index else None,
        "weekly": records(wk[wk.command == command]),
        "turns": records(ts[ts.command == command]),
    }


@router.get("/runs/{run_id}/fields/{field_id}")
def run_field(run_id: str, field_id: str) -> dict:
    fs = need_done(run_id)
    pf = table(fs["fields"], run_id=run_id)
    wb = table(fs["warabandi"], run_id=run_id)
    lay = table(fs["layout"], "field_id", run_id=run_id)
    if field_id not in lay.index:
        raise HTTPException(404, f"field {field_id} is not in this run's area")
    return clean(
        {
            "layout": lay.loc[field_id].to_dict(),
            "plan": pf.loc[field_id].drop("turn_days").to_dict() if field_id in pf.index else None,
            "warabandi": wb.loc[field_id].to_dict() if field_id in wb.index else None,
        }
    )


# ---------------------------------------------------------------------------- one field


@lru_cache(maxsize=2)
def _type_response_cache(p_str: str, _m: int):
    from aabflow.plan import score

    return score.load_type_response(Path(p_str))


@lru_cache(maxsize=1)
def _field_types_cache(_m: int):
    from aabflow.plan import run, score

    season = runs.season_year()
    wf = run.wheat_fields(pd.DataFrame(base().drop(columns="geometry")))
    types, ftype = score.field_types(wf, season)
    return season, types, ftype


@lru_cache(maxsize=256)
def _single_type_response(t: int, _m_fields: int, _m_model: int) -> dict:
    from aabflow.plan import options, score

    season, types, _ = _field_types_cache(_m_fields)
    p = params()["planner"]
    years = score.outlook_years(season)
    ty = types.loc[t]
    sow = pd.Timestamp(ty.sowing)
    tab = options.table()

    days_list, weeks_list = [], []
    for counts in tab:
        days = options.event_days(sow, counts)
        if days is None:
            continue
        days_list.append(days)
        weeks_list.append(options.week_counts(sow, days))
    weeks = np.asarray(weeks_list)

    rows = []
    for y in years:
        sow_y = pd.Timestamp(y, 10, 1) + pd.Timedelta(days=int(ty.sow_week) * 7 + 3)
        for j, days in enumerate(days_list):
            ev = json.dumps([[d, float(p["depth_mm"])] for d in days])
            rows.append(
                (
                    j,
                    y,
                    ty.weather_point,
                    sow_y,
                    ev,
                    ty.sand,
                    ty.clay,
                    ty.soc,
                )
            )
    df = pd.DataFrame(
        rows,
        columns=["opt", "year", "weather_point", "sowing", "events", "sand", "clay", "soc"],
    )
    df["efficiency"] = p["application_efficiency"]
    df["moisture_pct"] = p["initial_moisture_pct"]
    df["pred"] = score.predict_rows(df, target_season=season)
    y = df.groupby("opt").pred.mean().reindex(range(len(days_list))).to_numpy()

    keep = score.pareto(weeks, y) & score.top_per_turns(
        weeks.sum(axis=1), y, p["options_per_turn_count"]
    )
    y_k = y[keep]
    ry_k = y_k / y_k.max()
    weeks_k = weeks[keep]
    days_k = [days_list[i] for i in np.where(keep)[0]]
    turns = weeks_k.sum(axis=1)

    by_turns = []
    for n in sorted(set(turns.tolist())):
        idx = np.where(turns == n)[0]
        k = idx[np.argmax(y_k[idx])]
        by_turns.append(
            {
                "turns": int(n),
                "yield_t_ha": float(y_k[k]),
                "ry": float(ry_k[k]),
                "dates": [(sow + pd.Timedelta(days=d)).date().isoformat() for d in days_k[k]],
            }
        )
    return {
        "sowing": sow,
        "half_width": float(score.load_meta()["interval_half_width_t_ha"]),
        "by_turns": by_turns,
    }


def _precomputed_field_response(field_id: str) -> dict | None:
    tr_path = DATA / "plan" / "type_response.parquet"
    if not tr_path.exists():
        return None
    tr = _type_response_cache(str(tr_path), mtime(tr_path))
    res = tr.for_field(field_id)
    if res is None:
        raise HTTPException(404, f"{field_id} is not a planned wheat field")
    return clean(res)


@router.get("/fields/{field_id}/response")
def field_response(field_id: str) -> dict:
    """The model's yield for each number of turns (best timing), and the best timing's dates."""
    pre = _precomputed_field_response(field_id)
    if pre is not None:
        return pre

    loaded = cached_scores_if_loaded()
    if loaded is not None:
        _, sc, _ = loaded
        if field_id not in sc.field_type.index:
            raise HTTPException(404, f"{field_id} is not a planned wheat field")
        t = sc.field_type[field_id]
        turns = sc.weeks[t].sum(axis=1)
        sow = pd.Timestamp(sc.types.sowing[t])
        rows = []
        for n in sorted(set(turns.tolist())):
            idx = np.where(turns == n)[0]
            k = idx[np.argmax(sc.yield_t_ha[t][idx])]
            rows.append(
                {
                    "turns": int(n),
                    "yield_t_ha": float(sc.yield_t_ha[t][k]),
                    "ry": float(sc.ry[t][k]),
                    "dates": [
                        (sow + pd.Timedelta(days=d)).date().isoformat() for d in sc.days[t][k]
                    ],
                }
            )
        return clean(
            {"field_id": field_id, "sowing": sow, "half_width": sc.half_width, "by_turns": rows}
        )

    m_fields = mtime(path("fields", "fields.parquet"))
    _, _, ftype = _field_types_cache(m_fields)
    if field_id not in ftype.index:
        raise HTTPException(404, f"{field_id} is not a planned wheat field")
    t = int(ftype[field_id])
    res = _single_type_response(t, m_fields, mtime(MODELS / "yield.txt"))
    return clean({"field_id": field_id, **res})
