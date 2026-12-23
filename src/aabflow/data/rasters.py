"""Static rasters on the area's 10 m grid: SoilGrids texture and ESA WorldCover."""

from __future__ import annotations

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.vrt import WarpedVRT
from scipy import ndimage

from aabflow.config import path
from aabflow.geo import crs, grid

SOILGRIDS = "/vsicurl/https://files.isric.org/soilgrids/latest/data/{prop}/{prop}_{depth}_mean.vrt"
SOIL_DEPTHS = {"0-5cm": 5, "5-15cm": 10, "15-30cm": 15}
# SoilGrids stores sand/clay in g/kg and organic carbon in dg/kg.
SOIL_PROPS = {"sand": 0.1, "clay": 0.1, "soc": 0.01}  # -> percent
WORLDCOVER = (
    "/vsicurl/https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/"
    "ESA_WorldCover_10m_2021_v200_{tile}_Map.tif"
)

GDAL_ENV = {
    "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
    "GDAL_HTTP_MAX_RETRY": "5",
    "GDAL_HTTP_RETRY_DELAY": "3",
    "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif,.vrt",
}


def s2_grid():
    transform, w, h = grid()
    return crs(), transform, w, h


def warp(src_path: str, resampling: Resampling) -> np.ndarray:
    """Band 1 on the area grid as float32, NaN where the source has no data."""
    crs, transform, w, h = s2_grid()
    with (
        rasterio.Env(**GDAL_ENV),
        rasterio.open(src_path) as src,
        WarpedVRT(
            src, crs=crs, transform=transform, width=w, height=h, resampling=resampling
        ) as vrt,
    ):
        return vrt.read(1, masked=True).astype("float32").filled(np.nan)


def fill_nearest(a: np.ndarray) -> np.ndarray:
    """Fill NaN cells (SoilGrids leaves built-up land and water empty) from the nearest valid cell."""
    bad = ~np.isfinite(a)
    if not bad.any():
        return a
    _, (iy, ix) = ndimage.distance_transform_edt(bad, return_indices=True)
    return a[iy, ix]


def write(out, arrays: dict[str, np.ndarray], dtype: str) -> None:
    crs, transform, w, h = s2_grid()
    with rasterio.open(
        out,
        "w",
        driver="GTiff",
        width=w,
        height=h,
        count=len(arrays),
        dtype=dtype,
        crs=crs,
        transform=transform,
        compress="deflate",
    ) as dst:
        for i, (name, a) in enumerate(arrays.items(), start=1):
            dst.write(a.astype(dtype), i)
            dst.set_band_description(i, name)


def download_soil() -> None:
    layers = {}
    for prop, scale in SOIL_PROPS.items():
        acc = None
        for depth, weight in SOIL_DEPTHS.items():
            a = fill_nearest(warp(SOILGRIDS.format(prop=prop, depth=depth), Resampling.bilinear))
            acc = a * weight if acc is None else acc + a * weight
        layers[prop] = acc / sum(SOIL_DEPTHS.values()) * scale
    write(path("soil", "soilgrids.tif"), layers, "float32")
    print(
        {
            k: (round(float(np.nanmin(v)), 1), round(float(np.nanmax(v)), 1))
            for k, v in layers.items()
        }
    )


def download_landcover() -> None:
    lc = np.nan_to_num(warp(WORLDCOVER.format(tile="N30E072"), Resampling.nearest), nan=0)
    write(path("landcover", "worldcover.tif"), {"worldcover": lc}, "uint8")
    vals, counts = np.unique(lc, return_counts=True)
    print(
        "worldcover classes:",
        dict(zip(vals.tolist(), (counts / counts.sum()).round(3).tolist(), strict=True)),
    )
