"""Daily weather from the Open-Meteo historical archive (ERA5 family)."""

from __future__ import annotations

import time

import httpx
import pandas as pd

from aabflow.config import params, path

URL = "https://archive-api.open-meteo.com/v1/archive"
DAILY = [
    "temperature_2m_max",
    "temperature_2m_min",
    "precipitation_sum",
    "et0_fao_evapotranspiration",
]
# Column names AquaCrop-OSPy expects.
RENAME = {
    "time": "Date",
    "temperature_2m_max": "MaxTemp",
    "temperature_2m_min": "MinTemp",
    "precipitation_sum": "Precipitation",
    "et0_fao_evapotranspiration": "ReferenceET",
}


def _get(query: dict) -> dict:
    for attempt in range(8):
        try:
            r = httpx.get(URL, params=query, timeout=300)
        except httpx.TransportError:
            time.sleep(10 * (attempt + 1))
            continue
        if r.status_code in (429, 502, 503, 504):
            time.sleep(30 * (attempt + 1))
            continue
        r.raise_for_status()
        return r.json()["daily"]
    raise RuntimeError(f"Open-Meteo failed for {query}")


def fetch_point(lat: float, lon: float, start: str, end: str) -> pd.DataFrame:
    """Fetched in 10-year pieces: long single requests time out on the archive API."""
    edges = pd.date_range(start, end, freq="10YS").union(
        [pd.Timestamp(start), pd.Timestamp(end) + pd.Timedelta(days=1)]
    )
    parts = []
    for a, b in zip(edges[:-1], edges[1:], strict=True):
        parts.append(
            pd.DataFrame(
                _fetch(
                    lat,
                    lon,
                    a.strftime("%Y-%m-%d"),
                    (b - pd.Timedelta(days=1)).strftime("%Y-%m-%d"),
                )
            )
        )
    return _tidy(pd.concat(parts, ignore_index=True))


def _fetch(lat: float, lon: float, start: str, end: str) -> dict:
    query = {
        "latitude": lat,
        "longitude": lon,
        "start_date": start,
        "end_date": end,
        "daily": ",".join(DAILY),
        "timezone": "Asia/Karachi",
    }
    return _get(query)


def _tidy(df: pd.DataFrame) -> pd.DataFrame:
    df = df.rename(columns=RENAME).drop_duplicates("Date")
    df["Date"] = pd.to_datetime(df["Date"])
    df = df[["Date", "MinTemp", "MaxTemp", "Precipitation", "ReferenceET"]]
    if df.isna().any().any():
        df = df.set_index("Date").interpolate(limit=3).reset_index()
    df["ReferenceET"] = df["ReferenceET"].clip(lower=0.1)
    df["Precipitation"] = df["Precipitation"].clip(lower=0)
    return df


def download() -> None:
    p = params()["weather"]
    for name, (lat, lon) in p["points"].items():
        out = path("weather", f"{name}.parquet")
        if out.exists():
            continue
        df = fetch_point(lat, lon, p["start"], p["end"])
        df.to_parquet(out, index=False)
        print(f"weather {name}: {len(df)} days, {df.Date.min().date()}..{df.Date.max().date()}")


def load(name: str) -> pd.DataFrame:
    return pd.read_parquet(path("weather", f"{name}.parquet"))


def season_slice(df: pd.DataFrame, sowing_year: int) -> pd.DataFrame:
    """Weather from 1 Oct of the sowing year to 30 Jun of the next (one Rabi season)."""
    start = pd.Timestamp(f"{sowing_year}-10-01")
    end = pd.Timestamp(f"{sowing_year + 1}-06-30")
    return df[(df.Date >= start) & (df.Date <= end)].reset_index(drop=True)
