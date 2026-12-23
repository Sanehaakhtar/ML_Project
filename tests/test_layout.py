import geopandas as gpd
import numpy as np
from shapely.geometry import LineString, box

from aabflow.fields import layout


def test_touching_ditch_ways_are_one_watercourse():
    lines = [
        LineString([(0, 0), (100, 0)]),
        LineString([(110, 0), (200, 0)]),  # 10 m gap: same watercourse
        LineString([(0, 500), (100, 500)]),  # far away: its own
    ]
    assert layout.networks(lines, 25).tolist() == [0, 0, 1]
    assert layout.networks(lines, 5).tolist() == [0, 1, 2]


def test_fields_along_joined_ways_share_one_outlet():
    canals = gpd.GeoSeries([LineString([(-50, -100), (-50, 100)])])
    ditches = gpd.GeoDataFrame(
        geometry=[LineString([(-50, 0), (100, 0)]), LineString([(110, 0), (300, 0)])]
    )
    fields = gpd.GeoDataFrame(
        {"area_ha": [1.0, 1.0]},
        geometry=[box(40, 10, 60, 30), box(240, 10, 260, 30)],
        index=["near", "far"],
    )
    out = layout.assign_osm(fields, canals.geometry, ditches, max_m=50, join_m=25)
    assert out.command.nunique() == 1
    assert np.allclose(out.outlet_x, -50)
    assert out.distance_m["far"] > out.distance_m["near"]
