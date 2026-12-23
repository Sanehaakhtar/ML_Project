"""Watercourse layout: which outlet serves each field, and how far the water travels.

Two sources, recorded per field in `layout_source`:

* `osm`: fields near a watercourse mapped in OpenStreetMap (`waterway=ditch`). OSM ways that
  touch (within `layout.ditch_join_m`) are one watercourse; its outlet is the end nearest a
  canal. Distance = along-ditch distance from the way's start to the field's projection, plus
  the perpendicular offset, plus the straight-line distance from the outlet to the way's start.
  A mapped watercourse that collects less than `layout.min_command_ha` is only a fragment of a
  real one (Punjab outlets serve roughly 60-280 ha): its outlet would be sized for a few
  hectares, too small for even one turn. Its fields join the estimated layout instead.
* `estimated`: every other field. Fields are grouped into compact commands of about
  `layout.command_ha` (k-means on centroids, weighted by area). Water enters each command on
  the side facing the nearest mapped canal. Distance is measured along the survey grid
  (watercourses in canal colonies follow killa boundaries), i.e. Manhattan distance in grid
  coordinates from the outlet.
"""

from __future__ import annotations

import math

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from shapely.geometry import Point
from shapely.ops import nearest_points
from sklearn.cluster import KMeans

from aabflow.config import params, path
from aabflow.geo import crs


def waterways() -> tuple[gpd.GeoSeries, gpd.GeoDataFrame]:
    ww = gpd.read_file(path("osm", "waterways.geojson")).to_crs(crs())
    canals = ww[ww.waterway == "canal"].geometry
    ditches = ww[ww.waterway == "ditch"].reset_index(drop=True)
    return canals, ditches


def networks(lines: list, join_m: float) -> np.ndarray:
    """Connected groups of ditch ways: ways closer than join_m share a label."""
    parent = list(range(len(lines)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(lines)):
        for j in range(i + 1, len(lines)):
            if lines[i].distance(lines[j]) <= join_m:
                parent[root(i)] = root(j)
    roots = [root(i) for i in range(len(lines))]
    order = {r: n for n, r in enumerate(dict.fromkeys(roots))}
    return np.array([order[r] for r in roots])


def assign_osm(
    fields: gpd.GeoDataFrame, canals, ditches, max_m: float, join_m: float = 0.0
) -> pd.DataFrame:
    if ditches.empty:
        return pd.DataFrame(columns=["command", "distance_m", "outlet_x", "outlet_y"])
    canal_union = shapely.union_all(canals.values) if len(canals) else None
    cent = fields.geometry.centroid
    lines = []
    for line in ditches.geometry:
        if line.geom_type == "MultiLineString":  # OSM ways split at junctions
            line = shapely.line_merge(line)
            if line.geom_type == "MultiLineString":
                line = max(line.geoms, key=lambda g: g.length)
        a, b = Point(line.coords[0]), Point(line.coords[-1])
        if canal_union is not None and b.distance(canal_union) < a.distance(canal_union):
            line = shapely.reverse(line)
        lines.append(line)
    net = networks(lines, join_m)
    # Each watercourse's outlet: the way start nearest a canal.
    outlet = {}
    for n in np.unique(net):
        starts = [Point(lines[k].coords[0]) for k in np.where(net == n)[0]]
        key = (lambda q: q.distance(canal_union)) if canal_union is not None else (lambda q: 0)
        outlet[n] = min(starts, key=key)
    rows = {}
    for k, line in enumerate(lines):
        o, start = outlet[net[k]], Point(line.coords[0])
        dist = cent.distance(line)
        for fid in fields.index[dist <= max_m]:
            if fid in rows and rows[fid][0] <= dist[fid]:
                continue
            chain = line.project(cent[fid]) + o.distance(start)
            rows[fid] = (dist[fid], f"wc-osm-{net[k] + 1:02d}", chain + dist[fid], o.x, o.y)
    df = pd.DataFrame.from_dict(
        rows, orient="index", columns=["_d", "command", "distance_m", "outlet_x", "outlet_y"]
    )
    return df.drop(columns="_d")


def assign_estimated(
    fields: gpd.GeoDataFrame, canals, grid_deg: float, command_ha: float
) -> pd.DataFrame:
    if fields.empty:
        return pd.DataFrame(columns=["command", "distance_m", "outlet_x", "outlet_y"])
    cent = fields.geometry.centroid
    xy = np.c_[cent.x, cent.y]
    area_ha = fields.area.values / 1e4
    k = max(1, round(area_ha.sum() / command_ha))
    km = KMeans(n_clusters=k, n_init=4, random_state=0).fit(xy, sample_weight=area_ha)
    canal_union = shapely.union_all(canals.values) if len(canals) else None
    th = math.radians(grid_deg)
    rot = np.array([[math.cos(th), math.sin(th)], [-math.sin(th), math.cos(th)]])  # world -> grid
    out = pd.DataFrame(
        index=fields.index, columns=["command", "distance_m", "outlet_x", "outlet_y"]
    )
    for c in range(k):
        idx = fields.index[km.labels_ == c]
        hull = shapely.MultiPoint(xy[km.labels_ == c]).convex_hull
        if canal_union is not None:
            outlet = nearest_points(hull, canal_union)[0]
        else:
            outlet = Point(hull.bounds[0], hull.bounds[3])
        d = (xy[km.labels_ == c] - [outlet.x, outlet.y]) @ rot.T
        out.loc[idx, "command"] = f"wc-est-{c + 1:03d}"
        out.loc[idx, "distance_m"] = np.abs(d).sum(axis=1)
        out.loc[idx, "outlet_x"] = outlet.x
        out.loc[idx, "outlet_y"] = outlet.y
    return out


def assign(fields: gpd.GeoDataFrame, grid_deg: float, rules: dict | None = None) -> pd.DataFrame:
    """rules: overrides of fields.layout (command_ha, ditch_assign_m, ditch_join_m, min_command_ha)."""
    p = {**params()["fields"]["layout"], **(rules or {})}
    canals, ditches = waterways()
    osm = assign_osm(fields, canals, ditches, p["ditch_assign_m"], p["ditch_join_m"])
    ha = fields.area_ha.reindex(osm.index).groupby(osm.command).sum()
    small = ha.index[ha < p["min_command_ha"]]
    if len(small):
        print(
            f"layout: {len(small)} of {len(ha)} mapped watercourses collect under "
            f"{p['min_command_ha']} ha ({ha[small].sum():.0f} ha); their fields join the estimated layout"
        )
        osm = osm[~osm.command.isin(small)]
    keep = {c: f"wc-osm-{n + 1:02d}" for n, c in enumerate(sorted(osm.command.unique()))}
    osm = osm.assign(command=osm.command.map(keep))
    rest = fields.drop(index=osm.index)
    est = assign_estimated(rest, canals, grid_deg, p["command_ha"])
    lay = pd.concat([osm.assign(layout_source="osm"), est.assign(layout_source="estimated")])
    lay = lay.loc[fields.index]
    lay["distance_m"] = lay.distance_m.astype(float)
    # Head, middle, tail thirds by distance within each command; turn order head to tail.
    lay["position"] = (
        lay.groupby("command")
        .distance_m.transform(
            lambda s: (
                pd.qcut(s.rank(method="first"), 3, labels=["head", "middle", "tail"])
                if len(s) >= 3
                else "head"
            )
        )
        .astype(str)
    )
    lay["turn_order"] = lay.groupby("command").distance_m.rank(method="first").astype(int)
    print(
        f"layout: {lay.command.nunique()} commands "
        f"({(lay.layout_source == 'osm').sum()} fields on mapped watercourses)"
    )
    return lay
