"""Per-field attributes from rasters: greenness curve, wheat flag, sowing date, stress, soil."""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
import xarray as xr
from rasterio import features
from rasterio.warp import Resampling, reproject
from scipy import ndimage
from scipy.signal import savgol_filter

from aabflow.config import params, path


def label_raster(fields: gpd.GeoDataFrame) -> tuple[np.ndarray, xr.DataArray]:
    nd = xr.open_dataset(path("s2", "ndvi.nc"))["ndvi"]
    x, y = nd.x.values, nd.y.values
    res = float(x[1] - x[0])
    tr = rasterio.transform.from_origin(x[0] - res / 2, y[0] + res / 2, res, res)
    shapes = ((g, i + 1) for i, g in enumerate(fields.geometry))
    labels = features.rasterize(shapes, out_shape=(len(y), len(x)), transform=tr, dtype="int32")
    return labels, nd


def ndvi_observations(
    fields: gpd.GeoDataFrame, labels: np.ndarray, nd: xr.DataArray
) -> pd.DataFrame:
    """Median NDVI of each field on each date where at least half its pixels are clear."""
    idx = np.arange(1, len(fields) + 1)
    npx = ndimage.sum(np.ones_like(labels), labels, idx)
    rows = []
    for t in range(nd.sizes["time"]):
        a = nd.isel(time=t).values
        ok = np.isfinite(a)
        lab = np.where(ok, labels, 0)
        clear = ndimage.sum(ok, labels, idx)
        med = ndimage.median(np.where(ok, a, 0), lab, idx)
        good = clear >= 0.5 * npx
        date = pd.Timestamp(nd.time.values[t]).normalize()
        rows.append(
            pd.DataFrame({"field": idx[good] - 1, "date": date, "ndvi": np.asarray(med)[good]})
        )
    obs = pd.concat(rows, ignore_index=True)
    obs["field_id"] = fields.field_id.values[obs.field.values]
    return obs.drop(columns="field")


def smooth_curves(obs: pd.DataFrame, start: str, end: str) -> pd.DataFrame:
    """Daily curve per field: linear interpolation of clear dates, then Savitzky-Golay (31 d, order 2)."""
    days = pd.date_range(start, end, freq="D")
    piv = obs.pivot_table(index="date", columns="field_id", values="ndvi").reindex(days)
    piv = piv.interpolate(limit_direction="both")
    sm = savgol_filter(piv.values, 31, 2, axis=0)
    return pd.DataFrame(sm, index=days, columns=piv.columns)


def phenology(curves: pd.DataFrame, year: int, rules: dict | None = None) -> pd.DataFrame:
    """Wheat flag and sowing date from each field's smoothed NDVI. rules: overrides of
    fields.wheat (nov_max, peak_min, peak_window, end_date, end_max)."""
    p = params()["fields"]
    w = {**p["wheat"], **(rules or {})}
    d = lambda md, y=year + 1: pd.Timestamp(f"{y}-{md}")  # noqa: E731
    pre = curves.loc[f"{year}-10-15" : f"{year}-12-15"]
    peak_span = curves.loc[f"{year}-12-01" : f"{year + 1}-04-30"]
    peak_val = peak_span.max()
    peak_day = peak_span.idxmax()
    end_val = curves.loc[: d(w["end_date"])].iloc[-1]
    pre_min = pre.min()
    wheat = (
        (pre_min <= w["nov_max"])
        & (peak_val >= w["peak_min"])
        & (peak_day >= d(w["peak_window"][0]))
        & (peak_day <= d(w["peak_window"][1]))
        & (end_val <= w["end_max"])
    )
    # Green-up: first day after the autumn minimum reaching 20% of the seasonal amplitude.
    sowing = {}
    window = curves.loc[f"{year}-10-15" : f"{year + 1}-02-28"]
    for f in curves.columns:
        s = window[f]
        lo_day = s.loc[: f"{year}-12-31"].idxmin()
        thr = s.min() + 0.2 * (peak_val[f] - s.min())
        after = s.loc[lo_day:]
        hit = after[after >= thr]
        sowing[f] = (
            hit.index[0] - pd.Timedelta(days=p["emergence_offset_days"]) if len(hit) else pd.NaT
        )
    out = pd.DataFrame(
        {
            "wheat": wheat,
            "ndvi_peak": peak_val,
            "peak_date": peak_day,
            "sowing_date": pd.Series(sowing),
        }
    )
    out.loc[~out.wheat, "sowing_date"] = pd.NaT
    lo, hi = pd.Timestamp(f"{year}-10-15"), pd.Timestamp(f"{year + 1}-01-15")
    out["sowing_date"] = out.sowing_date.where((out.sowing_date >= lo) & (out.sowing_date <= hi))
    # Stress: mid-season greenness against wheat fields sown in the same week (robust z-score).
    mid = curves.loc[f"{year + 1}-02-01" : f"{year + 1}-03-15"].mean()
    out["ndvi_mid"] = mid
    week = out.sowing_date.dt.to_period("W").astype(str)
    out["stress_z"] = np.nan
    wheat_idx = out.index[out.wheat & out.sowing_date.notna()]
    for _, grp in out.loc[wheat_idx].groupby(week.loc[wheat_idx]):
        ref = grp if len(grp) >= 10 else out.loc[wheat_idx]
        med = ref.ndvi_mid.median()
        mad = 1.4826 * (ref.ndvi_mid - med).abs().median() or 0.05
        out.loc[grp.index, "stress_z"] = (grp.ndvi_mid - med) / mad
    return out


def _on_grid(src, band: int, nd: xr.DataArray, resampling) -> np.ndarray:
    """Resample a raster band onto the NDVI grid."""
    x, y = nd.x.values, nd.y.values
    res = float(x[1] - x[0])
    tr = rasterio.transform.from_origin(x[0] - res / 2, y[0] + res / 2, res, res)
    out = np.full((len(y), len(x)), np.nan, dtype="float32")
    reproject(
        src.read(band).astype("float32"),
        out,
        src_transform=src.transform,
        src_crs=src.crs,
        dst_transform=tr,
        dst_crs=src.crs,
        resampling=resampling,
        dst_nodata=np.nan,
    )
    return out


def raster_means(fields: gpd.GeoDataFrame, labels: np.ndarray, nd: xr.DataArray) -> pd.DataFrame:
    idx = np.arange(1, len(fields) + 1)
    out = {}
    with rasterio.open(path("soil", "soilgrids.tif")) as src:
        for b, name in enumerate(src.descriptions, start=1):
            out[name] = ndimage.mean(_on_grid(src, b, nd, Resampling.bilinear), labels, idx)
    with rasterio.open(path("landcover", "worldcover.tif")) as src:
        lc = _on_grid(src, 1, nd, Resampling.nearest)
    out["cropland_fraction"] = ndimage.mean((lc == 40).astype("float32"), labels, idx)
    return pd.DataFrame(out, index=fields.field_id.values)
