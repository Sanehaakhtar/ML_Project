"""One wheat season in AquaCrop-OSPy.

Imports come from AquaCrop's submodules: the package __init__ skips its exports whenever `-m`
is on the command line (pytest -m, python -m).
"""

from __future__ import annotations

import copy
import warnings
from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import cache, lru_cache

import numpy as np
import pandas as pd

from aabflow.config import params
from aabflow.data import weather as weather_data

MAX_DEPTH_MM = 200.0
SEASON_END = "06-30"


def season_end(sowing: date) -> date:
    """End date of the wheat season containing `sowing` (handles Nov/Dec and Jan sowings)."""
    season_year = sowing.year if sowing.month >= 8 else sowing.year - 1
    return date(season_year + 1, *map(int, SEASON_END.split("-")))


@dataclass(frozen=True)
class Season:
    weather_point: str
    sowing: date
    sand: float  # percent
    clay: float  # percent
    soc: float  # percent organic carbon
    moisture_pct: float  # starting soil water, % of available water
    efficiency: float  # application efficiency, 0-1
    events: tuple[tuple[int, float], ...] = ()  # (days after sowing, gross depth mm at the field)
    crop: tuple[tuple[str, float], ...] = field(default=())  # crop parameter overrides


@cache
def _weather(point: str) -> pd.DataFrame:
    return weather_data.load(point)


@cache
def calibrated_crop() -> tuple[tuple[str, float], ...]:
    """Crop overrides from data/crop/calibration.json, or none before calibration."""
    import json

    from aabflow.config import path

    f = path("crop", "calibration.json")
    if not f.exists():
        return ()
    return tuple(sorted(json.loads(f.read_text(encoding="utf-8"))["parameters"].items()))


@cache
def _co2_series() -> tuple[np.ndarray, np.ndarray, float]:
    """AquaCrop's built-in Mauna Loa + RCP CO2 series and reference concentration."""
    from aquacrop.entities.co2 import CO2

    co2 = CO2()
    data = co2.co2_data
    return (
        data["year"].to_numpy(dtype=np.float64),
        data["ppm"].to_numpy(dtype=np.float64),
        float(co2.ref_concentration),
    )


@cache
def _crop_co2_params() -> tuple[float, float, float, float]:
    """Calibrated crop parameters affecting AquaCrop's CO2 WP adjustment."""
    from aquacrop.entities.crop import Crop

    c = Crop(params()["crop"]["engine_crop"], planting_date="11/20", **dict(calibrated_crop()))
    return float(c.WP), float(c.bsted), float(c.bface), float(c.fsink)


@cache
def co2_ppm(season: int) -> float:
    """Atmospheric CO2 concentration (ppm) used by AquaCrop for `season`."""
    years, ppms, _ = _co2_series()
    return float(np.interp(int(season), years, ppms))


@cache
def co2_factor(season: int) -> float:
    """AquaCrop v7 WP CO2 fertilization multiplier `fCO2` for `season`.

    Matches `aquacrop.initialize.compute_variables.compute_variables` for the calibrated crop.
    """
    _, _, co2_ref = _co2_series()
    wp, bsted, bface, fsink = _crop_co2_params()
    co2_conc = co2_ppm(int(season))

    if co2_conc <= co2_ref:
        fw = 0.0
    elif co2_conc >= 550.0:
        fw = 1.0
    else:
        fw = 1.0 - ((550.0 - co2_conc) / (550.0 - co2_ref))

    fco2_old = (co2_conc / co2_ref) / (
        1.0
        + (co2_conc - co2_ref)
        * ((1.0 - fw) * bsted + fw * ((bsted * fsink) + (bface * (1.0 - fsink))))
    )

    if co2_conc > co2_ref:
        fshape = -4.61824 - 3.43831 * fsink - 5.32587 * fsink * fsink
        if co2_conc >= 2000.0:
            fco2_new = 1.58
        else:
            co2_rel = (co2_conc - co2_ref) / (2000.0 - co2_ref)
            fco2_new = 1.0 + 0.58 * ((np.exp(co2_rel * fshape) - 1.0) / (np.exp(fshape) - 1.0))

    if co2_conc <= co2_ref or (co2_conc <= 550.0 and fco2_old < fco2_new):
        fco2 = fco2_old
    else:
        fco2 = fco2_new

    if wp >= 40.0:
        ftype = 0.0
    elif wp <= 20.0:
        ftype = 1.0
    else:
        ftype = (40.0 - wp) / 20.0

    return float(1.0 + ftype * (fco2 - 1.0))


@lru_cache(maxsize=4096)
def _soil_template(sand: float, clay: float, soc: float):
    from aquacrop.entities.soil import Soil

    s = Soil(soil_type="custom")
    om = soc * 1.724  # organic matter from organic carbon (van Bemmelen factor)
    s.add_layer_from_texture(thickness=s.zSoil, Sand=sand, Clay=clay, OrgMat=om, penetrability=100)
    return s


def _soil(sand: float, clay: float, soc: float):
    tpl = _soil_template(float(sand), float(clay), float(soc))
    s = copy.copy(tpl)
    s.profile = tpl.profile.copy(deep=True)
    return s


def run(s: Season) -> dict[str, float]:
    from aquacrop.core import AquaCropModel
    from aquacrop.entities.crop import Crop
    from aquacrop.entities.inititalWaterContent import InitialWaterContent
    from aquacrop.entities.irrigationManagement import IrrigationManagement

    start = s.sowing
    end = season_end(s.sowing)
    w = _weather(s.weather_point)
    w = w[(w.Date >= pd.Timestamp(start)) & (w.Date <= pd.Timestamp(end))]
    w = w[["MinTemp", "MaxTemp", "Precipitation", "ReferenceET", "Date"]].reset_index(drop=True)

    agg: dict[date, float] = {}
    for dap, mm in s.events:
        if mm > 0:
            d = s.sowing + timedelta(days=int(dap))
            agg[d] = min(agg.get(d, 0.0) + float(mm), MAX_DEPTH_MM)
    sched = pd.DataFrame({"Date": pd.to_datetime(list(agg)), "Depth": list(agg.values())})
    irr = IrrigationManagement(
        irrigation_method=3,
        Schedule=sched,
        AppEff=float(s.efficiency * 100),
        MaxIrr=MAX_DEPTH_MM,
        MaxIrrSeason=10_000.0,
    )
    crop_kw = dict(s.crop)
    crop = Crop(
        params()["crop"]["engine_crop"], planting_date=s.sowing.strftime("%m/%d"), **crop_kw
    )
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = AquaCropModel(
            sim_start_time=start.strftime("%Y/%m/%d"),
            sim_end_time=end.strftime("%Y/%m/%d"),
            weather_df=w,
            soil=_soil(s.sand, s.clay, s.soc),
            crop=crop,
            initial_water_content=InitialWaterContent(wc_type="Pct", value=[float(s.moisture_pct)]),
            irrigation_management=irr,
        )
        model.run_model(till_termination=True)
    res = model.get_simulation_results()
    if res.empty:
        raise RuntimeError(f"no harvest for {s}")
    r = res.iloc[0]
    flux = model.get_water_flux()
    flux = flux[flux["dap"] > 0]
    return {
        "yield_t_ha": float(r["Dry yield (tonne/ha)"]),
        "potential_t_ha": float(r["Yield potential (tonne/ha)"]),
        "irrigation_mm": float(r["Seasonal irrigation (mm)"]),
        "et_mm": float(np.nansum(flux["Tr"]) + np.nansum(flux["Es"])),
        "harvest_dap": int(r["Harvest Date (Step)"]) - 0,
    }
