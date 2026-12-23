"""Canals and watercourses from OpenStreetMap (Overpass API)."""

from __future__ import annotations

import time

import geopandas as gpd
import httpx
from shapely.geometry import LineString

from aabflow.config import path
from aabflow.geo import bbox_wgs84

ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
]
HEADERS = {"User-Agent": "aabflow-research/0.1"}


def overpass(query: str) -> dict:
    last = None
    for attempt in range(3):
        for url in ENDPOINTS:
            try:
                r = httpx.post(url, data={"data": query}, headers=HEADERS, timeout=180)
                if r.status_code == 200 and r.text.lstrip().startswith("{"):
                    return r.json()
                last = f"{url}: HTTP {r.status_code}"
            except httpx.HTTPError as e:
                last = f"{url}: {e}"
        time.sleep(10 * (attempt + 1))
    raise RuntimeError(f"Overpass failed: {last}")


def download() -> None:
    w, s, e, n = bbox_wgs84()
    pad = 0.01
    q = (
        f'[out:json][timeout:150];way["waterway"~"^(canal|ditch|drain)$"]'
        f"({s - pad},{w - pad},{n + pad},{e + pad});out tags geom;"
    )
    data = overpass(q)
    rows = []
    for el in data["elements"]:
        coords = [(p["lon"], p["lat"]) for p in el.get("geometry", [])]
        if len(coords) < 2:
            continue
        t = el.get("tags", {})
        rows.append(
            {
                "osm_id": el["id"],
                "waterway": t.get("waterway"),
                "name": t.get("name"),
                "usage": t.get("usage"),
                "geometry": LineString(coords),
            }
        )
    gdf = gpd.GeoDataFrame(rows, crs="EPSG:4326")
    gdf.to_file(path("osm", "waterways.geojson"), driver="GeoJSON")
    print("osm waterways:", gdf.waterway.value_counts().to_dict())


def download_network(pad_deg: float | None = None) -> None:
    """The canal system around the area (canals only, no ditches), for context on the map."""
    from aabflow.config import params

    w, s, e, n = bbox_wgs84()
    pad = pad_deg if pad_deg is not None else params()["area"].get("network_pad_deg", 0.6)
    q = (
        f'[out:json][timeout:170];way["waterway"="canal"]'
        f"({s - pad},{w - pad},{n + pad},{e + pad});out tags geom;"
    )
    data = overpass(q)
    rows = []
    for el in data["elements"]:
        coords = [(p["lon"], p["lat"]) for p in el.get("geometry", [])]
        if len(coords) < 2:
            continue
        t = el.get("tags", {})
        rows.append(
            {
                "osm_id": el["id"],
                "name": t.get("name:en") or t.get("name"),
                "name_local": t.get("name"),
                "geometry": LineString(coords),
            }
        )
    gdf = gpd.GeoDataFrame(rows, crs="EPSG:4326")
    # About 10 m: plenty for a regional map, a fraction of the size.
    gdf["geometry"] = gdf.geometry.simplify(0.0001)
    gdf.to_file(path("osm", "network.geojson"), driver="GeoJSON")
    print(f"osm network: {len(gdf)} canal ways, {gdf.name.notna().sum()} named")
