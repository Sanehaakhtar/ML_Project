"""Build the field table: fuse detections, straighten, attribute, lay out watercourses.

Writes
  data/fields/fields.parquet       one row per field (GeoParquet, UTM 43N)
  data/fields/ndvi_obs.parquet     clear-date NDVI medians per field
  data/fields/ndvi_curve.parquet   smoothed weekly NDVI per field
  data/fields/commands.parquet     one row per watercourse command (outlet, area, discharge)
"""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import Point

from aabflow.config import params, path
from aabflow.fields import attributes, fuse, layout, regularize
from aabflow.geo import crs


def nearest_weather_point(fields: gpd.GeoDataFrame) -> list[str]:
    pts = params()["weather"]["points"]
    c = fields.geometry.centroid.to_crs(4326)
    names = list(pts)
    lat = np.array([pts[n][0] for n in names])
    lon = np.array([pts[n][1] for n in names])
    d = (c.y.values[:, None] - lat) ** 2 + (
        (c.x.values[:, None] - lon) * np.cos(np.radians(30.8))
    ) ** 2
    return [names[i] for i in d.argmin(axis=1)]


LAYOUT_COLUMNS = [
    "command",
    "distance_m",
    "outlet_x",
    "outlet_y",
    "layout_source",
    "position",
    "turn_order",
]


def apply_layout(
    fields: gpd.GeoDataFrame, grid_deg: float, rules: dict | None = None
) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame]:
    """Assign each field to a watercourse and summarise the commands."""
    p = params()
    fields = fields.drop(columns=[c for c in LAYOUT_COLUMNS if c in fields.columns])
    lay = layout.assign(fields, grid_deg, rules)
    fields = fields.join(lay)

    commands = (
        fields.groupby("command")
        .agg(
            layout_source=("layout_source", "first"),
            n_fields=("area_ha", "size"),
            area_ha=("area_ha", "sum"),
            wheat_ha=("area_ha", lambda s: s[fields.loc[s.index, "wheat"]].sum()),
            outlet_x=("outlet_x", "first"),
            outlet_y=("outlet_y", "first"),
            max_distance_m=("distance_m", "max"),
        )
        .reset_index()
    )
    q = p["planner"]["water_allowance_l_s_ha"]
    commands["discharge_m3_s"] = commands.area_ha * q / 1000.0
    commands = gpd.GeoDataFrame(
        commands,
        geometry=[Point(x, y) for x, y in zip(commands.outlet_x, commands.outlet_y, strict=True)],
        crs=crs(),
    )

    return fields, commands


def relayout() -> None:
    """Recompute only the watercourse layout from the saved fields (no fusion or rasters)."""
    out = gpd.read_parquet(path("fields", "fields.parquet")).set_index("field_id")
    grid_deg = float(pd.read_json(path("fields", "meta.json"), typ="series")["grid_angle_deg"])
    fields, commands = apply_layout(out, grid_deg)
    out = gpd.GeoDataFrame(fields.reset_index(), crs=out.crs)
    out.to_parquet(path("fields", "fields.parquet"))
    commands.to_parquet(path("fields", "commands.parquet"))
    print(
        f"commands {len(commands)}: "
        + ", ".join(f"{k} {v}" for k, v in commands.layout_source.value_counts().items())
    )


def build() -> None:
    p = params()
    fused = fuse.fuse()
    fields = regularize.straighten(
        fused, p["fields"]["snap_rectangularity"], p["fields"]["snap_angle_deg"]
    )
    grid_deg = fields.attrs["grid_angle_deg"]
    fields = fields.reset_index(drop=True)
    fields["field_id"] = [f"F{i + 1:05d}" for i in range(len(fields))]

    labels, nd = attributes.label_raster(fields)
    means = attributes.raster_means(fields, labels, nd)
    keep = means.cropland_fraction.values >= p["fields"]["cropland_min_fraction"]
    print(f"cropland filter: kept {keep.sum()}/{len(fields)}")
    fields = fields[keep].reset_index(drop=True)
    fields["field_id"] = [f"F{i + 1:05d}" for i in range(len(fields))]
    labels, nd = attributes.label_raster(fields)
    means = attributes.raster_means(fields, labels, nd)

    obs = attributes.ndvi_observations(fields, labels, nd)
    season = p["season"]
    curves = attributes.smooth_curves(
        obs[(obs.date >= season["start"]) & (obs.date <= season["end"])],
        season["start"],
        season["end"],
    )
    year = pd.Timestamp(season["start"]).year
    phen = attributes.phenology(curves, year)

    fields = fields.set_index("field_id")
    fields["area_ha"] = fields.area / 1e4
    fields = fields.join(means).join(phen)
    fields["wheat"] = (
        fields["wheat"].astype("boolean").fillna(False).astype(bool)
    )  # no clear dates -> not wheat
    fields["weather_point"] = nearest_weather_point(fields)
    fields, commands = apply_layout(fields, grid_deg)

    out = gpd.GeoDataFrame(fields.reset_index(), crs=crs())
    out.attrs = {}
    out.to_parquet(path("fields", "fields.parquet"))
    commands.to_parquet(path("fields", "commands.parquet"))
    obs.to_parquet(path("fields", "ndvi_obs.parquet"), index=False)
    weekly = curves.resample("7D").mean()
    weekly.index.name = "date"
    weekly.reset_index().melt(id_vars="date", var_name="field_id", value_name="ndvi").to_parquet(
        path("fields", "ndvi_curve.parquet"), index=False
    )
    path("fields", "meta.json").write_text(pd.Series({"grid_angle_deg": grid_deg}).to_json(), encoding="utf-8")
    w = out[out.wheat]
    print(
        f"fields: {len(out)} ({out.area_ha.sum():.0f} ha); wheat {len(w)} ({w.area_ha.sum():.0f} ha); "
        f"sowing {w.sowing_date.min():%d %b}..{w.sowing_date.max():%d %b}; commands {len(commands)}"
    )
