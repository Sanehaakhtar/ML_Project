"""Coordinate reference helpers."""

from __future__ import annotations

import math

from pyproj import Transformer
from rasterio.transform import Affine, from_origin
from shapely.geometry import box
from shapely.ops import transform

from aabflow.config import params

WGS84 = "EPSG:4326"


def crs() -> str:
    return params()["area"]["crs"]


def bbox_wgs84() -> tuple[float, float, float, float]:
    return tuple(params()["area"]["bbox"])  # type: ignore[return-value]


def aoi_wgs84():
    return box(*bbox_wgs84())


def aoi_metric():
    t = Transformer.from_crs(WGS84, crs(), always_xy=True)
    return transform(t.transform, aoi_wgs84())


def grid(res: float = 10.0) -> tuple[Affine, int, int]:
    """The area's 10 m grid in the metric CRS, snapped to multiples of the resolution."""
    minx, miny, maxx, maxy = aoi_metric().bounds
    x0, y0 = math.floor(minx / res) * res, math.floor(miny / res) * res
    x1, y1 = math.ceil(maxx / res) * res, math.ceil(maxy / res) * res
    return from_origin(x0, y1, res, res), int(round((x1 - x0) / res)), int(round((y1 - y0) / res))
