"""Static map layers for the web app: field GeoJSON and per-date image overlays.

Writes data/web/{fields,commands,outlets,waterways}.geojson, data/web/overlays/*.webp and
data/web/overlays.json. Images are warped to Web Mercator so MapLibre can place them exactly
by their corners.
"""

from __future__ import annotations

import json

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
import shapely
import xarray as xr
from PIL import Image
from pyproj import Transformer
from rasterio.warp import Resampling, calculate_default_transform, reproject

from aabflow.config import path
from aabflow.geo import crs

NDVI_STOPS = [  # value, RGB: bare soil -> dense crop
    (0.05, (176, 160, 128)),
    (0.25, (214, 205, 140)),
    (0.45, (150, 190, 100)),
    (0.65, (70, 140, 70)),
    (0.85, (25, 85, 45)),
]
FIELD_COLS = [
    "field_id",
    "area_ha",
    "wheat",
    "sowing_date",
    "command",
    "position",
]


def colorize_ndvi(a: np.ndarray) -> np.ndarray:
    vals = np.array([s[0] for s in NDVI_STOPS])
    rgb = np.stack([np.interp(a, vals, [s[1][i] for s in NDVI_STOPS]) for i in range(3)], axis=-1)
    alpha = np.where(np.isfinite(a), 255, 0)[..., None]
    return np.concatenate([np.nan_to_num(rgb), alpha], axis=-1).astype("uint8")


def to_mercator(
    bands: np.ndarray, src_transform, src_crs: str, resampling
) -> tuple[np.ndarray, list]:
    count, h, w = bands.shape
    left, top = src_transform * (0, 0)
    right, bottom = src_transform * (w, h)
    dst_tr, dw, dh = calculate_default_transform(
        src_crs, "EPSG:3857", w, h, left, bottom, right, top
    )
    out = np.full((count, dh, dw), np.nan, dtype="float32")
    for i in range(count):
        reproject(
            bands[i].astype("float32"),
            out[i],
            src_transform=src_transform,
            src_crs=src_crs,
            dst_transform=dst_tr,
            dst_crs="EPSG:3857",
            resampling=resampling,
            src_nodata=np.nan,
            dst_nodata=np.nan,
        )
    t = Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True)
    x0, y0 = dst_tr * (0, 0)
    x1, y1 = dst_tr * (dw, dh)
    corners = [list(t.transform(x, y)) for x, y in [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]]
    return out, corners


def export() -> None:
    web = path("web", "x").parent
    over = web / "overlays"
    over.mkdir(parents=True, exist_ok=True)
    for stale in over.glob("*.png"):
        stale.unlink()
    entries = []

    nd = xr.open_dataset(path("s2", "ndvi.nc"))
    x, y = nd.x.values, nd.y.values
    res = float(x[1] - x[0])
    tr = rasterio.transform.from_origin(x[0] - res / 2, y[0] + res / 2, res, res)
    for t in range(nd.sizes["time"]):
        if not bool(nd.in_season.values[t]):
            continue
        date = pd.Timestamp(nd.time.values[t]).strftime("%Y-%m-%d")
        a, corners = to_mercator(nd.ndvi.values[t][None], tr, crs(), Resampling.bilinear)
        Image.fromarray(colorize_ndvi(a[0])).save(
            over / f"ndvi_{date}.webp", format="WEBP", quality=90, method=4
        )
        entries.append(
            {
                "date": date,
                "kind": "ndvi",
                "url": f"overlays/ndvi_{date}.webp",
                "coordinates": corners,
                "clear_fraction": round(float(nd.valid_fraction.values[t]), 3),
            }
        )

    for tif in sorted(path("s2", "scenes", "x").parent.glob("*_rgb.tif")):
        date = tif.stem.split("_")[0]
        with rasterio.open(tif) as src:
            a, corners = to_mercator(
                src.read().astype("float32"),
                src.transform,
                src.crs.to_string(),
                Resampling.bilinear,
            )
        rgb = np.nan_to_num(np.moveaxis(a, 0, -1)).clip(0, 255).astype("uint8")
        alpha = (np.isfinite(a[0]) & (a[0] > 0)).astype("uint8")[..., None] * 255
        Image.fromarray(np.concatenate([rgb, alpha], axis=-1)).save(
            over / f"rgb_{date}.webp", format="WEBP", quality=82, method=4
        )
        entries.append(
            {"date": date, "kind": "rgb", "url": f"overlays/rgb_{date}.webp", "coordinates": corners}
        )
    (web / "overlays.json").write_text(
        json.dumps(sorted(entries, key=lambda e: (e["date"], e["kind"])))
    , encoding="utf-8")

    fields = gpd.read_parquet(path("fields", "fields.parquet"))
    f = fields[[c for c in FIELD_COLS if c in fields.columns] + ["geometry"]].copy()
    f["geometry"] = f.geometry.simplify(1.5, preserve_topology=True)
    f["sowing_date"] = f.sowing_date.dt.strftime("%Y-%m-%d")
    f["area_ha"] = f["area_ha"].astype(float).round(3)
    f = f.to_crs(4326)
    f["geometry"] = f.geometry.set_precision(1e-5)
    (web / "fields.geojson").write_text(f.to_json(drop_id=True, separators=(",", ":")), encoding="utf-8")

    cmd = gpd.read_parquet(path("fields", "commands.parquet")).to_crs(4326)
    hull_map = {
        c: shapely.convex_hull(shapely.GeometryCollection(g.values))
        for c, g in fields.geometry.groupby(fields.command)
    }
    hulls = gpd.GeoSeries(hull_map, crs=fields.crs).to_crs(4326).set_precision(1e-5)
    cmd["hull"] = cmd.command.map(hulls)
    pts = cmd.drop(columns="hull").copy()
    pts["geometry"] = pts.geometry.set_precision(1e-5)
    (web / "outlets.geojson").write_text(pts.to_json(drop_id=True, separators=(",", ":")), encoding="utf-8")
    areas = gpd.GeoDataFrame(
        cmd.drop(columns=["geometry", "hull"]), geometry=cmd.hull.values, crs=4326
    )
    (web / "commands.geojson").write_text(areas.to_json(drop_id=True, separators=(",", ":")), encoding="utf-8")
    ww = gpd.read_file(path("osm", "waterways.geojson")).to_crs(4326)
    keep = [c for c in ("osm_id", "waterway", "name") if c in ww.columns] + ["geometry"]
    (web / "waterways.geojson").write_text(ww[keep].to_json(drop_id=True, separators=(",", ":")), encoding="utf-8")
    print(f"web export: {len(entries)} overlays, {len(f)} fields, {len(cmd)} commands")
