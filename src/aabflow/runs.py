"""Analysis runs: a scenario planned end to end on this machine, in its own process.

A scenario is an area (the whole block, a band along a canal, or a drawn outline), the rules
that find wheat, the watercourse layout, and the water: canal supply, sharing, allowance,
seepage, turn depth, application efficiency, soil moisture at sowing and the canal closure.

`start` writes data/runs/<id>/config.json; the app's queue then runs `aab run <id>` with the
scenario's parameters in AABFLOW_PARAMS, so the run and every worker process it starts see
the same values and nothing else does. `execute` reports progress in status.json and writes
the same tables as the season plans (fields, commands, weekly, turns, warabandi), plus the
run's own layout. A sweep repeats the plan over several supplies or sharing settings.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import math
import os
import re
import threading
import time
import traceback
import uuid
from functools import lru_cache
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from shapely.geometry import Polygon

from aabflow.config import DATA, params, path
from aabflow.geo import crs

log = logging.getLogger(__name__)

RUNS = DATA / "runs"

# Solver effort: how long CP-SAT may spend per watercourse.
EFFORT = {
    "quick": {"time_limit_s": 3, "time_per_field_s": 0.02, "relative_gap": 0.01},
    "standard": {},
    "thorough": {"time_limit_s": 30, "time_per_field_s": 0.25, "relative_gap": 0.001},
}

# What the app may set, and the range it accepts. The yield model was trained on turn depths of
# 30-100 mm, application efficiency 0.45-0.85 and soil moisture at sowing of 30-90%.
RANGES = {
    "supply": (0.2, 1.5),
    "alpha": (0.0, 1.0),
    "water_allowance_l_s_ha": (0.1, 0.5),
    "loss_per_km": (0.0, 0.4),
    "depth_mm": (30.0, 100.0),
    "application_efficiency": (0.45, 0.85),
    "initial_moisture_pct": (30.0, 90.0),
    "command_ha": (40.0, 400.0),
    "ditch_assign_m": (50.0, 800.0),
    "min_command_ha": (0.0, 200.0),
    "nov_max": (0.2, 0.6),
    "peak_min": (0.3, 0.8),
    "end_max": (0.3, 0.8),
    "buffer_m": (200.0, 6000.0),
}
WATER_KEYS = (
    "water_allowance_l_s_ha",
    "loss_per_km",
    "depth_mm",
    "application_efficiency",
    "initial_moisture_pct",
)
WHEAT_KEYS = ("nov_max", "peak_min", "end_max")
LAYOUT_KEYS = ("command_ha", "ditch_assign_m", "min_command_ha")
MMDD = re.compile(r"^(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$")


class RunError(ValueError):
    """A scenario that cannot be planned as asked; the message says why."""


def season_year() -> int:
    return pd.Timestamp(params()["season"]["start"]).year


def _finite(v: float | int | None) -> float | None:
    if v is None:
        return None
    f = float(v)
    return f if math.isfinite(f) else None


def _check_mmdd(val, label: str, yr: int) -> str:
    if not isinstance(val, str):
        raise RunError(f"{label} must be dates as MM-DD")
    m = MMDD.match(val)
    if not m:
        raise RunError(f"{label} must be dates as MM-DD")
    mm, dd = int(m.group(1)), int(m.group(2))
    cal_year = yr if mm >= 8 else yr + 1
    try:
        dt.date(cal_year, mm, dd)
    except ValueError:
        raise RunError(f"{label} contains an invalid calendar date: {val}") from None
    return val


# ---------------------------------------------------------------------------- scenario


def check(cfg: dict) -> dict:
    """Validate a scenario and fill defaults. Raises RunError with a readable message."""
    if not isinstance(cfg, dict):
        raise RunError("scenario must be an object")

    def as_dict(name: str, default: dict | None = None) -> dict:
        v = cfg.get(name)
        if v is None:
            return dict(default) if default is not None else {}
        if not isinstance(v, dict):
            raise RunError(f"{name} must be an object")
        return dict(v)

    sweep_raw = cfg.get("sweep")
    if sweep_raw is not None and not isinstance(sweep_raw, dict):
        raise RunError("sweep must be an object")

    out = {
        "name": str(cfg.get("name") or "Untitled scenario")[:80],
        "kind": cfg.get("kind", "plan"),
        "region": as_dict("region", {"kind": "all"}),
        "supply": cfg.get("supply", 1.0),
        "alpha": cfg.get("alpha", 0.8),
        "water": as_dict("water"),
        "wheat": as_dict("wheat"),
        "layout": as_dict("layout"),
        "effort": cfg.get("effort", "standard"),
        "closure": cfg.get("closure"),
        "sweep": dict(sweep_raw) if sweep_raw is not None else None,
    }
    if out["kind"] not in ("plan", "sweep"):
        raise RunError("kind must be plan or sweep")
    if out["effort"] not in EFFORT:
        raise RunError(f"effort must be one of {', '.join(EFFORT)}")

    def rng(name: str, v) -> float:
        lo, hi = RANGES[name]
        if isinstance(v, bool):
            raise RunError(f"{name} must be a number")
        try:
            v = float(v)
        except (TypeError, ValueError):
            raise RunError(f"{name} must be a number") from None
        if not math.isfinite(v) or not lo <= v <= hi:
            raise RunError(f"{name} must be between {lo:g} and {hi:g}")
        return v

    out["supply"] = rng("supply", out["supply"])
    out["alpha"] = rng("alpha", out["alpha"])
    for group, keys in (("water", WATER_KEYS), ("wheat", WHEAT_KEYS), ("layout", LAYOUT_KEYS)):
        extra = set(out[group]) - set(keys)
        if extra:
            raise RunError(f"unknown {group} settings: {', '.join(sorted(extra))}")
        out[group] = {k: rng(k, v) for k, v in out[group].items()}
    if out["closure"] is not None:
        c = out["closure"]
        if not (isinstance(c, list) and len(c) == 2):
            raise RunError("closure must be two dates as MM-DD")
        yr = season_year()
        out["closure"] = [_check_mmdd(c[0], "closure", yr), _check_mmdd(c[1], "closure", yr)]
    r = out["region"]
    if r.get("kind") == "canal":
        if not r.get("canal") or not isinstance(r.get("canal"), str):
            raise RunError("pick a canal")
        r["buffer_m"] = rng("buffer_m", r.get("buffer_m", 1500))
    elif r.get("kind") == "polygon":
        pts = r.get("coordinates")
        if not isinstance(pts, list) or len(pts) < 3:
            raise RunError("an outline needs at least three points")
        clean_pts = []
        for pt in pts:
            if not isinstance(pt, (list, tuple)) or len(pt) != 2:
                raise RunError("each outline point must be a [lon, lat] pair")
            x, y = pt
            if isinstance(x, bool) or isinstance(y, bool):
                raise RunError("outline coordinates must be numbers")
            try:
                fx, fy = float(x), float(y)
            except (TypeError, ValueError):
                raise RunError("outline coordinates must be numbers") from None
            if not (math.isfinite(fx) and math.isfinite(fy)):
                raise RunError("outline coordinates must be finite numbers")
            if not (-180.0 <= fx <= 180.0 and -90.0 <= fy <= 90.0):
                raise RunError("outline coordinates must be valid lon/lat values")
            clean_pts.append([fx, fy])
        r["coordinates"] = clean_pts
    elif r.get("kind") != "all":
        raise RunError("region kind must be all, canal or polygon")
    if out["kind"] == "sweep":
        s = out["sweep"] or {}
        var, values = s.get("vary"), s.get("values")
        if var not in ("supply", "alpha"):
            raise RunError("a sweep varies supply or alpha")
        if not isinstance(values, list) or not 2 <= len(values) <= 9:
            raise RunError("a sweep needs 2 to 9 values")
        out["sweep"] = {"vary": var, "values": sorted(rng(var, v) for v in values)}
    return out


def overrides(cfg: dict) -> dict:
    """The params.yaml values this scenario changes."""
    planner = dict(cfg["water"]) | EFFORT[cfg["effort"]]
    if cfg.get("closure"):
        planner["closure"] = cfg["closure"]
    out: dict = {"planner": planner}
    if cfg["wheat"] or cfg["layout"]:
        out["fields"] = {}
        if cfg["wheat"]:
            out["fields"]["wheat"] = cfg["wheat"]
        if cfg["layout"]:
            out["fields"]["layout"] = cfg["layout"]
    return out


# ---------------------------------------------------------------------------- areas


def waterways_wgs84() -> gpd.GeoDataFrame:
    return gpd.read_file(path("osm", "waterways.geojson"))


def canal_groups() -> dict[str, gpd.GeoDataFrame]:
    """Canals in the area, by name (ways of one canal share it); unnamed ways stand alone."""
    ww = waterways_wgs84()
    c = ww[ww.waterway == "canal"].copy()
    c["key"] = [
        n if isinstance(n, str) and n.strip() else f"way-{i}"
        for n, i in zip(c.name, c.osm_id, strict=True)
    ]
    return {k: g for k, g in c.groupby("key")}


def region_shape(region: dict):
    """The area as a shape in the project CRS, or None for the whole block."""
    if region["kind"] == "all":
        return None
    if region["kind"] == "canal":
        groups = canal_groups()
        if region["canal"] not in groups:
            raise RunError(f"no canal called {region['canal']}")
        line = groups[region["canal"]].to_crs(crs()).geometry.union_all()
        return line.buffer(float(region["buffer_m"]))
    poly = Polygon([(float(x), float(y)) for x, y in region["coordinates"]])
    if not poly.is_valid:
        poly = poly.buffer(0)
    if poly.is_empty:
        raise RunError("the outline is empty")
    return gpd.GeoSeries([poly], crs=4326).to_crs(crs()).iloc[0]


def in_region(fields: gpd.GeoDataFrame, region: dict) -> np.ndarray:
    """Fields whose centre lies inside the area."""
    geom = region_shape(region)
    if geom is None:
        return np.ones(len(fields), dtype=bool)
    return shapely.contains_xy(
        geom, fields.geometry.centroid.x.values, fields.geometry.centroid.y.values
    )


def region_geojson(region: dict) -> dict | None:
    """The area's outline in lon/lat, clipped to the mapped block (there are no fields outside it)."""
    geom = region_shape(region)
    if geom is None:
        return None
    block = gpd.GeoSeries([shapely.box(*params()["area"]["bbox"])], crs=4326).to_crs(crs()).iloc[0]
    geom = geom.intersection(block)
    if geom.is_empty:
        return None
    return json.loads(gpd.GeoSeries([geom], crs=crs()).to_crs(4326).simplify(0.00005).to_json())


# ---------------------------------------------------------------------------- steps


def base_fields() -> gpd.GeoDataFrame:
    return gpd.read_parquet(path("fields", "fields.parquet"))


def grid_angle() -> float:
    return float(pd.read_json(path("fields", "meta.json"), typ="series")["grid_angle_deg"])


@lru_cache(maxsize=4)
def _phenology_metrics(
    _obs_mtime_ns: int,
    start: str,
    end: str,
    year: int,
    emergence_offset_days: int,
    end_date: str,
) -> pd.DataFrame:
    """Precompute per-field NDVI phenology summaries independent of threshold rules."""
    from aabflow.fields import attributes

    obs = pd.read_parquet(path("fields", "ndvi_obs.parquet"))
    obs = obs[(obs.date >= start) & (obs.date <= end)]
    curves = attributes.smooth_curves(obs, start, end)

    pre = curves.loc[f"{year}-10-15" : f"{year}-12-15"]
    peak_span = curves.loc[f"{year}-12-01" : f"{year + 1}-04-30"]
    pre_min = pre.min()
    peak_val = peak_span.max()
    peak_day = peak_span.idxmax()
    end_ts = pd.Timestamp(f"{year + 1}-{end_date}")
    end_val = curves.loc[:end_ts].iloc[-1]

    # Vectorized green-up: first day after the autumn minimum reaching 20% of seasonal amplitude.
    window = curves.loc[f"{year}-10-15" : f"{year + 1}-02-28"]
    vals = window.to_numpy(dtype=np.float64, copy=False)
    dates = window.index.to_numpy()
    autumn_end = int(window.index.searchsorted(pd.Timestamp(f"{year}-12-31"), side="right"))
    autumn = vals[:autumn_end]
    all_nan = np.all(np.isnan(vals), axis=0) | np.all(np.isnan(autumn), axis=0)
    safe_autumn = np.where(np.isnan(autumn), np.inf, autumn)
    lo_idx = np.argmin(safe_autumn, axis=0)
    safe_vals = np.where(np.isnan(vals), np.inf, vals)
    w_min = safe_vals.min(axis=0)
    thr = w_min + 0.2 * (peak_val.to_numpy(dtype=np.float64) - w_min)
    t_idx = np.arange(len(window))[:, None]
    mask = (t_idx >= lo_idx[None, :]) & (vals >= thr[None, :]) & (~all_nan[None, :])
    has_hit = mask.any(axis=0)
    hit_idx = np.argmax(mask, axis=0)
    sow_raw = pd.Series(
        pd.to_datetime(np.where(has_hit, dates[hit_idx], np.datetime64("NaT", "ns")))
        - pd.Timedelta(days=emergence_offset_days),
        index=curves.columns,
    )
    lo, hi = pd.Timestamp(f"{year}-10-15"), pd.Timestamp(f"{year + 1}-01-15")
    sow_raw = sow_raw.where((sow_raw >= lo) & (sow_raw <= hi))

    return pd.DataFrame(
        {
            "pre_min": pre_min,
            "peak_val": peak_val,
            "peak_day": peak_day,
            "end_val": end_val,
            "raw_sowing_date": sow_raw,
        }
    )


def reclassify(fields: gpd.GeoDataFrame, rules: dict) -> gpd.GeoDataFrame:
    """Wheat flag and sowing date again, with the scenario's rules, from the NDVI series."""
    p = params()
    s = p["season"]
    fl = p["fields"]
    w = {**fl["wheat"], **(rules or {})}
    year = season_year()
    obs_path = path("fields", "ndvi_obs.parquet")
    metrics = _phenology_metrics(
        obs_path.stat().st_mtime_ns,
        s["start"],
        s["end"],
        year,
        int(fl["emergence_offset_days"]),
        str(w["end_date"]),
    )

    f = fields.set_index("field_id")
    m = metrics.reindex(f.index)
    d = lambda md, y=year + 1: pd.Timestamp(f"{y}-{md}")  # noqa: E731
    wheat = (
        (m["pre_min"] <= w["nov_max"])
        & (m["peak_val"] >= w["peak_min"])
        & (m["peak_day"] >= d(w["peak_window"][0]))
        & (m["peak_day"] <= d(w["peak_window"][1]))
        & (m["end_val"] <= w["end_max"])
    )
    wheat = wheat.fillna(False).astype(bool)
    f["wheat"] = wheat
    f["sowing_date"] = m["raw_sowing_date"].where(wheat, pd.NaT)
    f["ndvi_peak"] = m["peak_val"]
    f["peak_date"] = m["peak_day"]
    return f.reset_index()


def layout(fields: gpd.GeoDataFrame, rules: dict) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame]:
    from aabflow.fields import build

    f, cmds = build.apply_layout(fields.set_index("field_id"), grid_angle(), rules)
    return f.reset_index(), cmds


class Status:
    def __init__(self, d: Path):
        self.f = d / "status.json"
        self.t0 = time.time()

    def write(self, **kw) -> None:
        now = time.time()
        try:
            cur = json.loads(self.f.read_text(encoding="utf-8")) if self.f.exists() else {}
            if not isinstance(cur, dict):
                cur = {}
        except (OSError, ValueError):
            cur = {}
        cur.update(kw, updated=now)
        started = cur.get("started")
        if isinstance(started, (int, float)) and math.isfinite(started):
            cur["elapsed_s"] = round(max(0.0, now - float(started)), 1)
        elif "elapsed_s" not in cur:
            cur["elapsed_s"] = round(max(0.0, now - self.t0), 1)
        tmp = self.f.with_name(f"{self.f.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(cur, allow_nan=False), encoding="utf-8")
        os.replace(tmp, self.f)

    def step(self, message: str, progress: float) -> None:
        print(f"[{progress:4.0%}] {message}", flush=True)
        self.write(state="running", message=message, progress=round(progress, 3))


def summarise(sp, wb: pd.DataFrame, wf: pd.DataFrame, supply: float, alpha: float) -> dict:
    area = wf.area_ha.reindex(sp.fields.index)
    prod = float((sp.fields.pred_yield_t_ha * area).sum())
    wprod = float((wb.pred_yield_t_ha * wf.area_ha.reindex(wb.index)).sum())
    pos = wf.position.reindex(sp.fields.index)
    y = sp.fields.pred_yield_t_ha

    def mean(p: str) -> float:
        m = (pos == p).to_numpy()
        w = area[m]
        if not m.any() or float(w.sum()) <= 0:
            return float("nan")
        return float(np.average(y[m], weights=w))

    head_m, tail_m = mean("head"), mean("tail")
    thr = (
        tail_m / head_m
        if (math.isfinite(head_m) and math.isfinite(tail_m) and head_m > 0)
        else None
    )
    gain = prod / wprod - 1 if (math.isfinite(prod) and math.isfinite(wprod) and wprod > 0) else None

    return {
        "supply": _finite(supply),
        "alpha": _finite(alpha),
        "fields": int(len(sp.fields)),
        "wheat_ha": _finite(float(area.sum())),
        "production_t": _finite(prod),
        "warabandi_production_t": _finite(wprod),
        "gain": _finite(gain),
        "worst_ry": _finite(float(sp.fields.ry.min())) if len(sp.fields) else None,
        "p10_ry": _finite(float(sp.fields.ry.quantile(0.1))) if len(sp.fields) else None,
        "tail_head_ratio": _finite(thr),
        "planned_m3": _finite(float(sp.commands.planned_m3.sum())),
        "capacity_m3": _finite(float(sp.commands.capacity_m3.sum())),
        "optimal_share": (
            _finite(float((sp.commands.status == "OPTIMAL").mean())) if len(sp.commands) else None
        ),
        "max_gap": _finite(float(sp.commands.gap.max())) if len(sp.commands) else None,
        "commands": int(len(sp.commands)),
    }


def execute(run_id: str) -> None:
    """Run one scenario (called in its own process by `aab run`)."""
    from aabflow.plan import run, score, season

    d = RUNS / run_id
    cfg = json.loads((d / "config.json").read_text(encoding="utf-8"))
    st = Status(d)
    st.write(state="running", started=time.time(), pid=os.getpid())
    try:
        yr = season_year()
        st.step("Reading the delineated fields", 0.02)
        fields = base_fields()
        fields = fields[in_region(fields, cfg["region"])].reset_index(drop=True)
        if fields.empty:
            raise RunError("No fields lie inside this area.")
        if cfg["wheat"]:
            st.step("Finding wheat with your rules", 0.05)
            fields = reclassify(fields, cfg["wheat"])
        st.step("Laying out the watercourses", 0.08)
        fields, cmds = layout(fields, cfg["layout"])
        # The planner works on plain tables (on a GeoDataFrame, `.type` is the geometry type).
        fields = pd.DataFrame(fields.drop(columns="geometry"))
        wf = run.wheat_fields(fields)
        if wf.empty:
            raise RunError("No wheat with a clear sowing date in this area.")
        lay_cols = [
            "field_id",
            "wheat",
            "sowing_date",
            "area_ha",
            "command",
            "position",
            "distance_m",
            "turn_order",
            "layout_source",
        ]
        fields[lay_cols].to_parquet(d / "layout.parquet", index=False)
        info = cmds.drop(columns="geometry").copy()
        ll = cmds.to_crs(4326).geometry
        info["outlet_lon"], info["outlet_lat"] = ll.x.values, ll.y.values
        info.to_parquet(d / "command_info.parquet", index=False)

        st.step(
            f"Scoring every turn timing for {len(wf):,} wheat fields with the yield model", 0.12
        )
        sc = score.score(wf, yr)

        settings = (
            [(cfg["supply"], cfg["alpha"])]
            if cfg["kind"] == "plan"
            else [
                (v, cfg["alpha"]) if cfg["sweep"]["vary"] == "supply" else (cfg["supply"], v)
                for v in cfg["sweep"]["values"]
            ]
        )
        points, wb_cache = [], {}
        span = 0.78 / len(settings)
        for i, (supply, alpha) in enumerate(settings):
            base = 0.2 + i * span
            label = (
                f" ({i + 1} of {len(settings)}: supply {supply:.0%}, sharing {alpha:.2f})"
                if len(settings) > 1
                else ""
            )
            if supply not in wb_cache:
                st.step(f"Predicting warabandi{label}", base)
                wb_cache[supply] = season.warabandi_prediction(wf, sc, yr, supply)
            wb = wb_cache[supply]

            def prog(k: int, n: int, base=base, label=label) -> None:
                st.step(
                    f"Solving watercourses: {k} of {n}{label}", base + span * (0.15 + 0.85 * k / n)
                )

            sp = run.plan_season(fields, cmds, yr, supply, alpha, sc=sc, progress=prog)
            points.append(summarise(sp, wb, wf, supply, alpha))
            if cfg["kind"] == "plan":
                sp.fields.to_parquet(d / "fields.parquet")
                sp.commands.to_parquet(d / "commands.parquet", index=False)
                sp.weekly.to_parquet(d / "weekly.parquet", index=False)
                wb.to_parquet(d / "warabandi.parquet")
                run.turn_sheet(fields, cmds, sp, yr, supply).to_parquet(
                    d / "turns.parquet", index=False
                )
        summary = (
            points[0] if cfg["kind"] == "plan" else {"vary": cfg["sweep"]["vary"], "points": points}
        )
        (d / "summary.json").write_text(json.dumps(summary, indent=1, allow_nan=False), encoding="utf-8")
        st.write(state="done", message="Done", progress=1.0, finished=time.time())
        print("run done", flush=True)
    except RunError as e:
        st.write(state="failed", message=str(e), finished=time.time())
        raise SystemExit(1) from None
    except Exception as e:
        (d / "error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        st.write(state="failed", message=f"{type(e).__name__}: {e}"[:300], finished=time.time())
        raise


# ---------------------------------------------------------------------------- bookkeeping


def new_id(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:24] or "run"
    return f"{time.strftime('%m%d-%H%M%S')}-{slug}-{uuid.uuid4().hex[:4]}"


def create(cfg: dict) -> str:
    cfg = check(cfg)
    # Fail early on an empty area rather than in the queue.
    f = base_fields()
    n = int(in_region(f, cfg["region"]).sum())
    if n == 0:
        raise RunError("No fields lie inside this area.")
    rid = new_id(cfg["name"])
    d = RUNS / rid
    d.mkdir(parents=True)
    cfg["created"] = time.time()
    cfg["fields_in_area"] = n
    (d / "config.json").write_text(json.dumps(cfg, indent=1, allow_nan=False), encoding="utf-8")
    Status(d).write(state="queued", message="Waiting for the machine", progress=0.0)
    return rid


def env_for(run_id: str) -> dict:
    cfg = json.loads((RUNS / run_id / "config.json").read_text(encoding="utf-8"))
    return {**os.environ, "AABFLOW_PARAMS": json.dumps(overrides(cfg)), "PYTHONUNBUFFERED": "1"}


def _read_json_safe(p: Path, default):
    if not p.exists():
        return default
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        log.warning("Ignoring corrupt JSON file %s", p)
        return default


def listing() -> list[dict]:
    out = []
    if not RUNS.exists():
        return out
    for d in sorted(RUNS.iterdir(), reverse=True):
        if not d.is_dir() or not (d / "config.json").exists():
            continue
        cfg = _read_json_safe(d / "config.json", None)
        if not isinstance(cfg, dict):
            continue
        st = _read_json_safe(d / "status.json", {})
        if not isinstance(st, dict):
            st = {}
        sm = _read_json_safe(d / "summary.json", None)
        out.append({"id": d.name, "config": cfg, "status": st, "summary": sm})
    return out
