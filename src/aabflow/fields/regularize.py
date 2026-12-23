"""Straighten field outlines to the canal-colony survey grid.

Canal-colony land was surveyed into murabbas of 25 killas (1 acre each), so field edges share
one dominant direction. That direction is estimated from the data (area-weighted circular mean
of each field's minimum-rectangle angle, modulo 90 degrees). A field that is nearly rectangular
and already close to that direction is replaced by a rectangle of the same centre and size,
rotated exactly onto the grid. Other fields keep their own outline, lightly simplified.
"""

from __future__ import annotations

import math

import geopandas as gpd
import numpy as np
import shapely
from shapely import affinity
from shapely.geometry import box


def rect_angle(rect) -> tuple[float, float, float]:
    """(angle of the longer side in degrees mod 90, long side, short side) of a rectangle."""
    xy = np.asarray(rect.exterior.coords)[:4]
    e1, e2 = xy[1] - xy[0], xy[2] - xy[1]
    l1, l2 = float(np.hypot(*e1)), float(np.hypot(*e2))
    long = e1 if l1 >= l2 else e2
    ang = math.degrees(math.atan2(long[1], long[0])) % 90.0
    return ang, max(l1, l2), min(l1, l2)


def grid_angle(gdf: gpd.GeoDataFrame) -> float:
    angles, weights = [], []
    for g in gdf.geometry:
        rect = g.minimum_rotated_rectangle
        if rect.geom_type != "Polygon":
            continue
        a, _, _ = rect_angle(rect)
        angles.append(a)
        weights.append(g.area)
    th = np.radians(np.array(angles) * 4)
    w = np.array(weights)
    mean = math.degrees(math.atan2((w * np.sin(th)).sum(), (w * np.cos(th)).sum())) / 4
    return mean % 90.0


def ang_diff(a: float, b: float) -> float:
    d = abs(a - b) % 90.0
    return min(d, 90.0 - d)


def straighten(gdf: gpd.GeoDataFrame, rect_min: float, max_deg: float) -> gpd.GeoDataFrame:
    theta = grid_angle(gdf)
    out, snapped = [], []
    for g in gdf.geometry:
        rect = g.minimum_rotated_rectangle
        a, _, _ = rect_angle(rect)
        if g.area / rect.area >= rect_min and ang_diff(a, theta) <= max_deg:
            c = g.centroid
            rot = affinity.rotate(g, -theta, origin=c)
            x0, y0, x1, y1 = rot.minimum_rotated_rectangle.bounds
            # Same area as the minimum rectangle, axis-aligned in grid coordinates.
            r = box(x0, y0, x1, y1)
            r = affinity.scale(
                r, math.sqrt(rect.area / r.area), math.sqrt(rect.area / r.area), origin=c
            )
            out.append(affinity.rotate(r, theta, origin=c))
            snapped.append(True)
        else:
            out.append(shapely.simplify(g, 1.0))
            snapped.append(False)
    res = gdf.assign(geometry=out, straightened=snapped)
    res.attrs["grid_angle_deg"] = theta
    print(f"grid angle {theta:.1f} deg; straightened {sum(snapped)}/{len(snapped)} fields")
    return res
