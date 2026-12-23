"""Training-data design: a scrambled Sobol sample over everything that varies between fields
and seasons, including the irrigation decision itself.

Each sample is one Season. Irrigation: 0..max events in each growth block (days after sowing),
placed on the field's weekly turn day, with a block depth in [depth_mm]; events that fall in a
winter canal closure of 0..closure_weeks are dropped.
"""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import rasterio
from scipy.stats import qmc

from aabflow.config import params, path
from aabflow.crop.aquacrop import Season, calibrated_crop


def soil_ranges() -> dict[str, tuple[float, float]]:
    """Observed SoilGrids range over the area, widened by 25% of its span on each side."""
    with rasterio.open(path("soil", "soilgrids.tif")) as src:
        out = {}
        for b, name in enumerate(src.descriptions, start=1):
            a = src.read(b)
            lo, hi = float(np.nanpercentile(a, 1)), float(np.nanpercentile(a, 99))
            pad = 0.25 * max(hi - lo, {"sand": 10, "clay": 8, "soc": 0.3}[name])
            floor = 0.05 if name == "soc" else 2.0
            out[name] = (max(floor, lo - pad), hi + pad)
    return out


def _md(year: int, md: str) -> date:
    m, d = map(int, md.split("-"))
    return date(year, m, d)


def sample(n: int, seed: int | None = None) -> list[Season]:
    p = params()["sim"]
    points = sorted(params()["weather"]["points"])
    blocks = p["blocks_dap"]
    nb = len(blocks) - 1
    soils = soil_ranges()
    crop = calibrated_crop()
    sob = qmc.Sobol(d=10 + 3 * nb, scramble=True, seed=seed if seed is not None else p["seed"])
    u = sob.random(n)
    seasons = np.arange(p["first_season"], p["last_season"] + 1)
    sw0 = _md(2000, p["sowing_window"][0])
    sw_days = (_md(2000, p["sowing_window"][1]) - sw0).days
    cw_lo, cw_hi = p["closure_weeks"]
    out: list[Season] = []
    for r in u:
        year = int(seasons[min(int(r[0] * len(seasons)), len(seasons) - 1)])
        point = points[min(int(r[1] * len(points)), len(points) - 1)]
        sand = soils["sand"][0] + r[2] * (soils["sand"][1] - soils["sand"][0])
        clay = soils["clay"][0] + r[3] * (soils["clay"][1] - soils["clay"][0])
        clay = min(clay, 95 - sand)
        soc = soils["soc"][0] + r[4] * (soils["soc"][1] - soils["soc"][0])
        sowing = _md(year, p["sowing_window"][0]) + timedelta(days=int(r[5] * (sw_days + 1)))
        moisture = p["moisture_pct"][0] + r[6] * (p["moisture_pct"][1] - p["moisture_pct"][0])
        eff = p["efficiency"][0] + r[7] * (p["efficiency"][1] - p["efficiency"][0])
        turn_offset = int(r[8] * 7)  # weekday of this field's turn, relative to sowing
        closure_weeks = cw_lo + min(int(r[9] * (cw_hi - cw_lo + 1)), cw_hi - cw_lo)
        c0 = _md(year, p["closure_start"])
        closure = (c0, c0 + timedelta(weeks=closure_weeks))
        events = []
        for b in range(nb):
            k = int(r[10 + b] * (p["max_events_per_block"] + 1))
            depth = p["depth_mm"][0] + r[10 + nb + b] * (p["depth_mm"][1] - p["depth_mm"][0])
            lo, hi = blocks[b], blocks[b + 1]
            span = hi - lo
            for j in range(k):
                pos = (j + 0.25 + 0.5 * r[10 + 2 * nb + b]) / k
                dap = lo + int(pos * span)
                dap = dap - ((dap - turn_offset) % 7)  # snap back to the turn day
                dap = max(lo, dap)
                d = sowing + timedelta(days=dap)
                if closure[0] <= d < closure[1]:
                    continue
                events.append((dap, round(depth, 1)))
        out.append(
            Season(
                weather_point=point,
                sowing=sowing,
                sand=round(sand, 2),
                clay=round(clay, 2),
                soc=round(soc, 3),
                moisture_pct=round(moisture, 1),
                efficiency=round(eff, 3),
                events=tuple(sorted(set(events))),
                crop=crop,
            )
        )
    return out
