"""Fuse field polygons detected on several Sentinel-2 dates into one consensus layer.

A polygon from one date matches a polygon from another date when each contains the other's
representative point and their IoU passes `fields.match_iou`. Matches are grouped with
union-find. A group found on at least `fields.min_votes` distinct dates becomes a field whose
outline is the pixel-wise majority (2 m grid) of its members.
"""

from __future__ import annotations

import math

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from joblib import Parallel, delayed
from rasterio import features
from rasterio.transform import from_origin

from aabflow.config import params, path
from aabflow.geo import crs

RES = 2.0


def load_raw() -> gpd.GeoDataFrame:
    frames = []
    # Delineate also writes <scene>.simp.gpkg (coarsely simplified, smaller areas); the raw
    # outlines are used and squared to the grid later.
    for gpkg in sorted(path("fields", "raw", "x").parent.glob("*.gpkg")):
        if gpkg.name.endswith(".simp.gpkg"):
            continue
        g = gpd.read_file(gpkg)
        if g.empty:
            continue
        g = g.to_crs(crs()).explode(index_parts=False)
        g = g[g.geometry.geom_type == "Polygon"]
        stem = gpkg.stem  # e.g. 2025-02-23_rgb
        g = gpd.GeoDataFrame(
            {"scene": stem, "date": stem.split("_")[0]},
            index=pd.RangeIndex(len(g)),
            geometry=g.geometry.values,
            crs=crs(),
        )
        frames.append(g)
    raw = pd.concat(frames, ignore_index=True)
    raw = raw[raw.area >= params()["fields"]["min_area_ha"] * 10_000].reset_index(drop=True)
    return gpd.GeoDataFrame(raw, crs=crs())


def _find(parent: np.ndarray, i: int) -> int:
    while parent[i] != i:
        parent[i] = parent[parent[i]]
        i = parent[i]
    return i


def match_groups(raw: gpd.GeoDataFrame, iou: float) -> np.ndarray:
    geoms = raw.geometry.values
    reps = shapely.point_on_surface(geoms)
    tree = shapely.STRtree(geoms)
    a, b = tree.query(reps, predicate="within")  # rep of a lies inside polygon b
    keep = (a < b) & (raw.date.values[a] != raw.date.values[b])
    a, b = a[keep], b[keep]
    mutual = shapely.within(reps[b], geoms[a])
    a, b = a[mutual], b[mutual]
    inter = shapely.area(shapely.intersection(geoms[a], geoms[b]))
    union = shapely.area(geoms[a]) + shapely.area(geoms[b]) - inter
    ok = inter / union >= iou
    parent = np.arange(len(raw))
    for i, j in zip(a[ok], b[ok], strict=True):
        ri, rj = _find(parent, i), _find(parent, j)
        if ri != rj:
            parent[rj] = ri
    return np.array([_find(parent, i) for i in range(len(raw))])


def majority(geoms: list) -> shapely.Geometry | None:
    xmin, ymin, xmax, ymax = shapely.total_bounds(geoms)
    w, h = math.ceil((xmax - xmin) / RES) + 2, math.ceil((ymax - ymin) / RES) + 2
    tr = from_origin(xmin - RES, ymax + RES, RES, RES)
    count = np.zeros((h, w), dtype=np.uint8)
    for g in geoms:
        count += features.rasterize([(g, 1)], out_shape=(h, w), transform=tr, dtype="uint8")
    mask = count >= math.ceil(len(geoms) / 2)
    polys = [
        shapely.geometry.shape(s)
        for s, v in features.shapes(mask.astype("uint8"), mask=mask, transform=tr)
        if v
    ]
    if not polys:
        return None
    return max(polys, key=lambda p: p.area)


def fuse() -> gpd.GeoDataFrame:
    p = params()["fields"]
    raw = load_raw()
    raw["group"] = match_groups(raw, p["match_iou"])
    votes = raw.groupby("group").date.nunique()
    good = votes[votes >= p["min_votes"]].index
    groups = [g for _, g in raw[raw.group.isin(good)].groupby("group")]
    outlines = Parallel(n_jobs=-1, batch_size=256)(
        delayed(majority)(list(g.geometry.values)) for g in groups
    )
    rows = [
        {"votes": int(g.date.nunique()), "members": len(g), "geometry": o}
        for g, o in zip(groups, outlines, strict=True)
        if o is not None
    ]
    fused = gpd.GeoDataFrame(rows, crs=crs())
    fused = resolve_overlaps(fused, p["min_area_ha"] * 10_000)
    print(f"fuse: {len(raw)} raw polygons from {raw.scene.nunique()} scenes -> {len(fused)} fields")
    return fused


def resolve_overlaps(gdf: gpd.GeoDataFrame, min_area: float) -> gpd.GeoDataFrame:
    """Higher-vote fields win shared area; a loser keeps what is left if it is still a field."""
    gdf = (
        gdf.assign(area=gdf.area)
        .sort_values(["votes", "area"], ascending=False)
        .reset_index(drop=True)
    )
    geoms = list(gdf.geometry.values)
    tree = shapely.STRtree(geoms)
    kept: list[bool] = []
    for i, g in enumerate(geoms):
        for j in tree.query(g, predicate="intersects"):
            if j < i and kept[j]:
                g = g.difference(geoms[j])
        if not g.is_empty and g.geom_type == "MultiPolygon":
            g = max(g.geoms, key=lambda p: p.area)
        ok = (not g.is_empty) and g.area >= max(min_area, 0.6 * gdf.area[i])
        geoms[i] = g
        kept.append(ok)
    out = gdf.assign(geometry=geoms)[kept].drop(columns="area")
    return gpd.GeoDataFrame(out.reset_index(drop=True), crs=gdf.crs)
