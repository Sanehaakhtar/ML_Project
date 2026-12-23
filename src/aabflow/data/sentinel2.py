"""Sentinel-2 L2A time series for the area, from the Earth Search STAC catalogue.

Writes
  data/s2/ndvi.nc                 NDVI (time, y, x), NaN where clouded
  data/s2/scenes/<date>_rgb.tif   clear dates for field detection, natural colour (uint8)
  data/s2/scenes/<date>_fcc.tif   the same dates in false colour (NIR, red, green)
"""

from __future__ import annotations

import numpy as np
import odc.stac
import pandas as pd
import rasterio
import xarray as xr
from pystac_client import Client
from rasterio.transform import Affine

from aabflow.config import params, path
from aabflow.geo import bbox_wgs84, crs

BANDS = ["red", "green", "blue", "nir", "scl"]
CLEAR_SCL = (4, 5, 6, 7)  # vegetation, bare, water, unclassified
BOA_OFFSET = 1000  # processing baseline 04.00+ can store reflectance with a +1000 offset


def search(start: str, end: str):
    p = params()["sentinel2"]
    client = Client.open(p["stac_url"])
    items = client.search(
        collections=[p["collection"]],
        bbox=bbox_wgs84(),
        datetime=f"{start}/{end}",
        query={"eo:cloud_cover": {"lt": p["max_cloud"]}},
    ).item_collection()
    return list(items)


def load(items) -> xr.Dataset:
    odc.stac.configure_rio(cloud_defaults=True, aws={"aws_unsigned": True})
    ds = odc.stac.load(
        items,
        bands=BANDS,
        bbox=bbox_wgs84(),
        crs=crs(),
        resolution=10,
        groupby="solar_day",
        resampling={"scl": "nearest", "*": "bilinear"},
        chunks={"x": 2048, "y": 2048},
        fail_on_error=False,
    )
    return ds.compute()


HAZE_DARK_BLUE = 0.10  # darkest clear blue pixels above this reflectance: dense haze or smog


def dark_blue(blue: np.ndarray, clear: np.ndarray) -> float:
    """0.5th percentile of a scene's clear blue digital numbers."""
    v = blue[clear & (blue > 0)]
    return float(np.percentile(v, 0.5)) if v.size else np.nan


def reflectance(ds: xr.Dataset) -> xr.Dataset:
    """Surface reflectance, with clouds and dense haze masked.

    Offset: processing baseline 04.00+ can store reflectance + 1000. Earth Search's metadata is
    not reliable here (it reports an offset of -0.1 on scenes that carry none), so it is read
    off the data, once for the whole collection: the darkest clear blue pixels sit near
    0.01-0.03 reflectance, i.e. ~100-300 without the offset and ~1100-1300 with it. A per-scene
    test would mistake smog (which raises blue far more than NIR) for the offset.
    Haze: a scene whose darkest clear blue pixels are still above 0.10 reflectance is under
    dense haze (the November smog) and is masked entirely.
    """
    out = {}
    clear = ds["scl"].isin(CLEAR_SCL)
    dark = np.array(
        [dark_blue(ds.blue.values[t], clear.values[t]) for t in range(ds.sizes["time"])]
    )
    offset = float(BOA_OFFSET) if np.nanmedian(dark) >= BOA_OFFSET else 0.0
    hazy = (dark - offset) / 10000.0 > HAZE_DARK_BLUE
    times = pd.to_datetime(ds.time.values)
    print(
        f"reflectance: offset {offset:.0f}; hazy scenes masked: {[t.strftime('%Y-%m-%d') for t in times[hazy]]}"
    )
    for b in ("red", "green", "blue", "nir"):
        v = ds[b].astype("float32")
        v = v.where(v > 0)
        out[b] = ((v - offset) / 10000.0).clip(0, 1)
    clear = clear & xr.DataArray(~hazy, dims="time", coords={"time": ds.time})
    return xr.Dataset(out).assign(clear=clear)


def stretch(a: np.ndarray, lo: float, hi: float) -> np.ndarray:
    return np.clip((a - lo) / (hi - lo) * 254 + 1, 1, 255).astype("uint8")


def write_rgb(out, bands: list[np.ndarray], transform: Affine, epsg: str) -> None:
    stack = np.stack(bands)
    lo, hi = np.nanpercentile(stack, 2), np.nanpercentile(stack, 98)
    data = np.stack([stretch(np.nan_to_num(b, nan=lo), lo, hi) for b in bands])
    with rasterio.open(
        out,
        "w",
        driver="GTiff",
        width=data.shape[2],
        height=data.shape[1],
        count=3,
        dtype="uint8",
        crs=epsg,
        transform=transform,
        compress="deflate",
    ) as dst:
        dst.write(data)


def pick_spread(dates: list[pd.Timestamp], n: int) -> list[pd.Timestamp]:
    """Greedy: choose n dates as far apart in time as possible."""
    if len(dates) <= n:
        return dates
    chosen = [dates[len(dates) // 2]]
    while len(chosen) < n:
        best = max(dates, key=lambda d: min(abs((d - c).days) for c in chosen))
        chosen.append(best)
    return sorted(chosen)


def download() -> None:
    p, s = params()["sentinel2"], params()["season"]
    raw_path = path("s2", "raw.nc")
    if raw_path.exists():
        raw = xr.open_dataset(raw_path).load()
    else:
        items = search(s["kharif_start"], s["end"])
        print(f"sentinel-2: {len(items)} items")
        raw = load(items)
        enc = {b: {"zlib": True, "complevel": 4} for b in BANDS}
        raw.drop_vars("spatial_ref", errors="ignore").to_netcdf(raw_path, encoding=enc)
    ds = reflectance(raw)
    valid = ds["clear"].mean(("x", "y")).values
    times = pd.to_datetime(ds.time.values)

    ndvi = (ds.nir - ds.red) / (ds.nir + ds.red)
    ndvi = ndvi.where(ds.clear).astype("float32")
    keep = valid >= p["min_valid_fraction"]
    season = (times >= pd.Timestamp(s["start"])) & (times <= pd.Timestamp(s["end"]))
    nd = ndvi.isel(time=np.where(keep)[0]).rename("ndvi")
    nd = nd.assign_coords(valid_fraction=("time", valid[keep]), in_season=("time", season[keep]))
    nd.attrs["crs"] = crs()
    nd.to_netcdf(path("s2", "ndvi.nc"), encoding={"ndvi": {"zlib": True, "complevel": 4}})
    print(f"ndvi: {int(keep.sum())} clear-enough dates of {len(times)}")

    x, y = ds.x.values, ds.y.values
    res = float(x[1] - x[0])
    transform = Affine(res, 0, x[0] - res / 2, 0, -res, y[0] + res / 2)
    clear_dates = [t for t, v in zip(times, valid, strict=True) if v >= p["delineate_min_valid"]]
    chosen = pick_spread(clear_dates, p["delineate_dates"])
    for t in chosen:
        d = ds.sel(time=t)
        tag = t.strftime("%Y-%m-%d")
        write_rgb(
            path("s2", "scenes", f"{tag}_rgb.tif"),
            [d.red.values, d.green.values, d.blue.values],
            transform,
            crs(),
        )
        write_rgb(
            path("s2", "scenes", f"{tag}_fcc.tif"),
            [d.nir.values, d.red.values, d.green.values],
            transform,
            crs(),
        )
    print("delineation dates:", ", ".join(t.strftime("%Y-%m-%d") for t in chosen))
