"""Model features from the inputs of a season (never from simulator outputs).

Growth stages are counted in growing degree days from sowing, with bounds taken from the
AquaCrop wheat parameters, so the stages move with the sowing date and the season's heat:

    establishment  0 .. 400 GDD
    tillering      400 .. 800
    stem extension 800 .. HIstart (yield formation starts)
    flowering      HIstart .. HIstart + Flowering
    early fill     HIstart + Flowering .. Senescence
    senescence     Senescence .. Maturity

For each stage: net irrigation (gross x efficiency), rain, reference ET, supply ratio
(net irrigation + rain) / ET0, longest dry spell (days without irrigation or >= 5 mm rain),
and stage length in days. Plus flowering/fill heat & cold stress, season totals, soil water
capacity (Saxton-Rawls TAW), and field properties.
"""

from __future__ import annotations

import hashlib
import json
from functools import cache

import numpy as np
import pandas as pd

from aabflow.config import params
from aabflow.data import weather as weather_data

FEATURE_VERSION = 3
STAGES = ["est", "till", "stem", "flow", "early_fill", "senescence"]
WET_MM = 5.0
HEAT_FLOW_C = 35.0
HEAT_FILL_C = 32.0
COLD_FLOW_C = 5.0
COLD_GDD = 14.0
HORIZON = 220  # days after sowing covered by the feature window
SOIL_DEPTH_MM = 1200.0  # AquaCrop custom soil profile thickness (12 x 0.1 m)

_WEATHER_CACHE: dict[tuple[str, int, float, float], tuple] = {}


@cache
def crop_stage_bounds() -> tuple[np.ndarray, float, float]:
    from aquacrop.entities.crop import Crop

    from aabflow.crop.aquacrop import calibrated_crop

    c = Crop(params()["crop"]["engine_crop"], planting_date="11/20", **dict(calibrated_crop()))
    bounds = np.array(
        [0, 400, 800, c.HIstart, c.HIstart + c.Flowering, c.Senescence, c.Maturity],
        dtype=float,
    )
    return bounds, float(c.Tbase), float(c.Tupp)


@cache
def _weather(point: str) -> pd.DataFrame:
    return weather_data.load(point).set_index("Date")


def _weather_arrays(point: str) -> tuple[pd.Timestamp, bool, pd.DatetimeIndex, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Return contiguous float32 weather arrays for `point`, keyed safely on DataFrame identity."""
    w = _weather(point)
    _, tbase, tupp = crop_stage_bounds()
    key = (point, id(w), tbase, tupp)
    cached = _WEATHER_CACHE.get(key)
    if cached is not None:
        return cached
    if len(_WEATHER_CACHE) > 64:
        _WEATHER_CACHE.clear()

    idx = w.index
    date0 = pd.Timestamp(idx[0])
    contiguous = (len(idx) <= 1) or bool(((idx[1:] - idx[:-1]) == pd.Timedelta(days=1)).all())
    rain = np.ascontiguousarray(w["Precipitation"].to_numpy(dtype=np.float32))
    et0 = np.ascontiguousarray(w["ReferenceET"].to_numpy(dtype=np.float32))
    tmax = np.ascontiguousarray(w["MaxTemp"].to_numpy(dtype=np.float32))
    tmin = np.ascontiguousarray(w["MinTemp"].to_numpy(dtype=np.float32))
    # AquaCrop WheatGDD uses GDDmethod = 3:
    # tmax clipped to [Tbase, Tupp], tmin capped at Tupp (not floored at Tbase).
    tb32, tu32 = np.float32(tbase), np.float32(tupp)
    tmax_c = np.clip(tmax, tb32, tu32)
    tmin_c = np.minimum(tmin, tu32)
    gdd = np.ascontiguousarray(
        np.maximum((tmax_c + tmin_c) * np.float32(0.5) - tb32, np.float32(0.0)),
        dtype=np.float32,
    )
    val = (date0, contiguous, idx, rain, et0, tmax, tmin, gdd)
    _WEATHER_CACHE[key] = val
    return val


@cache
def season_weather(point: str, sowing: pd.Timestamp) -> tuple[np.ndarray, ...]:
    sowing = pd.Timestamp(sowing)
    date0, contiguous, idx, rain_all, et0_all, tmax_all, tmin_all, gdd_all = _weather_arrays(point)
    if contiguous:
        i0 = max(0, int((sowing - date0).days))
        i1 = min(i0 + HORIZON, len(rain_all))
    else:
        i0 = int(idx.searchsorted(sowing, side="left"))
        i1 = int(idx.searchsorted(sowing + pd.Timedelta(days=HORIZON - 1), side="right"))

    rain = rain_all[i0:i1]
    et0 = et0_all[i0:i1]
    tmax = tmax_all[i0:i1]
    tmin = tmin_all[i0:i1]
    gdd = gdd_all[i0:i1]

    bounds, _, _ = crop_stage_bounds()
    cum = np.cumsum(gdd, dtype=np.float64)
    stage = np.searchsorted(bounds[1:], cum, side="right")  # 0..5, 6 = after maturity
    return stage, rain, et0, tmax, tmin, gdd


def taw_mm(
    sand: np.ndarray | float, clay: np.ndarray | float, soc: np.ndarray | float
) -> np.ndarray:
    """Total available water (mm) over AquaCrop's 1.2 m profile (Saxton & Rawls 2006)."""
    s = np.asarray(sand, dtype=np.float64) / 100.0
    c = np.asarray(clay, dtype=np.float64) / 100.0
    om = np.asarray(soc, dtype=np.float64) * 1.724

    pred_wp = (
        -0.024 * s
        + 0.487 * c
        + 0.006 * om
        + 0.005 * s * om
        - 0.013 * c * om
        + 0.068 * s * c
        + 0.031
    )
    th_wp = pred_wp + 0.14 * pred_wp - 0.02

    pred_fc = (
        -0.251 * s
        + 0.195 * c
        + 0.011 * om
        + 0.006 * s * om
        - 0.027 * c * om
        + 0.452 * s * c
        + 0.299
    )
    th_fc = pred_fc + (1.283 * pred_fc * pred_fc - 0.374 * pred_fc - 0.015)

    return np.maximum(th_fc - th_wp, 0.0) * SOIL_DEPTH_MM


def sowing_doy(sowing: pd.Timestamp) -> float:
    """Days after Nov 1 of the sowing's rabi season (handles Nov/Dec and Jan sowings)."""
    ts = pd.Timestamp(sowing)
    season_year = ts.year if ts.month >= 8 else ts.year - 1
    return float((ts - pd.Timestamp(season_year, 11, 1)).days)


def longest_gap(wet: np.ndarray, mask: np.ndarray) -> float:
    """Longest run of dry days that overlaps the masked span (counting carry-in dryness)."""
    if len(wet) == 0 or not np.any(mask):
        return 0.0
    days = np.arange(len(wet), dtype=np.int32)
    last_wet = np.maximum.accumulate(np.where(wet, days, -1))
    run = days - last_wet
    return float(run[mask].max())


def _fill_irr(irr: np.ndarray, events_seq, n: int) -> None:
    """Populate `(M, n)` float32 gross irrigation matrix from JSON strings or pre-parsed events."""
    for i, ev in enumerate(events_seq):
        if ev is None:
            continue
        if isinstance(ev, str):
            if ev == "[]" or not ev:
                continue
            pairs = json.loads(ev)
        elif isinstance(ev, np.ndarray):
            if ev.size == 0:
                continue
            daps = ev[:, 0].astype(np.intp)
            mms = ev[:, 1].astype(np.float32)
            valid = (daps >= 0) & (daps < n)
            if valid.any():
                np.add.at(irr[i], daps[valid], mms[valid])
            continue
        elif (
            isinstance(ev, (tuple, list))
            and len(ev) == 2
            and isinstance(ev[0], np.ndarray)
        ):
            daps = np.asarray(ev[0], dtype=np.intp)
            mms = np.asarray(ev[1], dtype=np.float32)
            valid = (daps >= 0) & (daps < n)
            if valid.any():
                np.add.at(irr[i], daps[valid], mms[valid])
            continue
        else:
            pairs = ev

        for dap, mm in pairs:
            d = int(dap)
            if 0 <= d < n:
                irr[i, d] += mm


def names() -> list[str]:
    per = [f"{s}_{k}" for s in STAGES for k in ("irr", "rain", "et0", "supply", "gap", "days")]
    return per + [
        "heat_days_flow",
        "heat_days_fill",
        "cold_days_flow",
        "cold_gdd_days",
        "season_irr",
        "season_rain",
        "season_et0",
        "sowing_doy",
        "moisture_pct",
        "taw_mm",
        "init_water_mm",
        "sand",
        "clay",
        "soc",
    ]


def monotone() -> list[int]:
    """+1 on direct water inputs only; 0 on derived ratios/gaps to avoid sibling-leaf clamping."""
    up = {f"{s}_irr" for s in STAGES} | {"season_irr", "moisture_pct", "init_water_mm"}
    return [1 if n in up else 0 for n in names()]


def schema_hash() -> str:
    """Stable hash of feature schema, constraints, and crop stage calibration."""
    bounds, tbase, tupp = crop_stage_bounds()
    payload = json.dumps(
        {
            "version": FEATURE_VERSION,
            "names": names(),
            "monotone": monotone(),
            "bounds": [float(x) for x in bounds],
            "tbase": float(tbase),
            "tupp": float(tupp),
        },
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


def build(df: pd.DataFrame) -> pd.DataFrame:
    cols = names()
    n_rows = len(df)
    if n_rows == 0:
        return pd.DataFrame(columns=cols, index=df.index, dtype=np.float32)

    n_stages = len(STAGES)
    base = n_stages * 6
    out = np.empty((n_rows, len(cols)), dtype=np.float32)

    sand = df["sand"].to_numpy(dtype=np.float64)
    clay = df["clay"].to_numpy(dtype=np.float64)
    soc = df["soc"].to_numpy(dtype=np.float64)
    moisture = df["moisture_pct"].to_numpy(dtype=np.float64)
    eff_all = df["efficiency"].to_numpy(dtype=np.float32)

    taw = taw_mm(sand, clay, soc)
    init_water = (moisture / 100.0) * taw

    # Static field & soil columns (indices relative to `base`)
    out[:, base + 8] = moisture
    out[:, base + 9] = taw
    out[:, base + 10] = init_water
    out[:, base + 11] = sand
    out[:, base + 12] = clay
    out[:, base + 13] = soc

    ev_col = "events" if "events" in df.columns else "events_json"
    events_all = df[ev_col].to_numpy()
    sow_series = pd.to_datetime(df["sowing"])

    # Group by (weather_point, sowing) so weather slicing and stage boundaries run once per group.
    groups = (
        pd.DataFrame(
            {"wp": df["weather_point"].to_numpy(), "sow": sow_series.to_numpy()},
            copy=False,
        )
        .groupby(["wp", "sow"], sort=False)
        .indices
    )

    stage_bins = np.arange(n_stages + 1)

    for (point, sow_val), idx in groups.items():
        sow_ts = pd.Timestamp(sow_val)
        stage, rain, et0, tmax, tmin, gdd = season_weather(str(point), sow_ts)
        n = len(stage)
        m = len(idx)

        irr = np.zeros((m, n), dtype=np.float32)
        _fill_irr(irr, events_all[idx], n)
        net = irr * eff_all[idx, None]

        edges = np.searchsorted(stage, stage_bins)
        mat_end = int(edges[n_stages])

        # Vectorized dry-spell run lengths (zero Python day loops)
        if n > 0:
            wet = (net >= WET_MM) | (rain >= WET_MM)
            days = np.arange(n, dtype=np.int32)
            last_wet = np.maximum.accumulate(np.where(wet, days, -1), axis=1)
            run = (days - last_wet).astype(np.float32)
        else:
            run = np.empty((m, 0), dtype=np.float32)

        for k in range(n_stages):
            s0, s1 = int(edges[k]), int(edges[k + 1])
            c0 = k * 6
            if s1 > s0:
                stage_irr = net[:, s0:s1].sum(axis=1)
                stage_rain = float(rain[s0:s1].sum())
                stage_et0 = float(et0[s0:s1].sum())
                stage_gap = run[:, s0:s1].max(axis=1)
                stage_days = float(s1 - s0)
            else:
                stage_irr = np.zeros(m, dtype=np.float32)
                stage_rain = 0.0
                stage_et0 = 0.0
                stage_gap = np.zeros(m, dtype=np.float32)
                stage_days = 0.0

            denom = np.float32(max(stage_et0, 1.0))
            out[idx, c0] = stage_irr
            out[idx, c0 + 1] = stage_rain
            out[idx, c0 + 2] = stage_et0
            out[idx, c0 + 3] = (stage_irr + np.float32(stage_rain)) / denom
            out[idx, c0 + 4] = stage_gap
            out[idx, c0 + 5] = stage_days

        f0, f1 = int(edges[3]), int(edges[4])  # flowering
        fill0, fill1 = int(edges[4]), int(edges[6])  # early_fill + senescence

        out[idx, base + 0] = float((tmax[f0:f1] >= HEAT_FLOW_C).sum()) if f1 > f0 else 0.0
        out[idx, base + 1] = float((tmax[fill0:fill1] >= HEAT_FILL_C).sum()) if fill1 > fill0 else 0.0
        out[idx, base + 2] = float((tmin[f0:f1] < COLD_FLOW_C).sum()) if f1 > f0 else 0.0
        out[idx, base + 3] = float((gdd[:mat_end] < COLD_GDD).sum()) if mat_end > 0 else 0.0
        out[idx, base + 4] = net[:, :mat_end].sum(axis=1) if mat_end > 0 else 0.0
        out[idx, base + 5] = float(rain[:mat_end].sum()) if mat_end > 0 else 0.0
        out[idx, base + 6] = float(et0[:mat_end].sum()) if mat_end > 0 else 0.0
        out[idx, base + 7] = sowing_doy(sow_ts)

    return pd.DataFrame(out, index=df.index, columns=cols)


def row_features(r) -> dict[str, float]:
    """Compute feature dict for a single row-like object (delegates to vectorized `build`)."""
    ev = getattr(r, "events", getattr(r, "events_json", "[]"))
    df = pd.DataFrame(
        {
            "weather_point": [r.weather_point],
            "sowing": [pd.Timestamp(r.sowing)],
            "events": [ev],
            "efficiency": [float(r.efficiency)],
            "moisture_pct": [float(r.moisture_pct)],
            "sand": [float(r.sand)],
            "clay": [float(r.clay)],
            "soc": [float(r.soc)],
        }
    )
    row = build(df).iloc[0]
    return {k: float(v) for k, v in row.items()}
