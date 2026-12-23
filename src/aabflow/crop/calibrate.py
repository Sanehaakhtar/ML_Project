"""Calibrate AquaCrop wheat to the district yields the Crop Reporting Service publishes.

Out of the box AquaCrop's WheatGDD gives ~9 t/ha with good irrigation; Toba Tek Singh reports
3.3-3.9 t/ha. The gap is fertility, stand and management.

Yield statistics alone cannot separate canopy size from conversion efficiency, so canopy size
is measured: CCx comes from the area's own Sentinel-2 NDVI at the wheat peak (Feb to late
Mar), on pixels that pass the same wheat rule the fields use, converted to canopy cover with
fc = 1.26 NDVI - 0.18 (Trout, Johnson & Gartung 2008, HortScience 43:333). Normalised water
productivity (WP) and reference harvest index (HI0) are then fitted with Optuna so the
district's typical practice reproduces reported yields on the fit seasons. The test seasons are
reported, never fitted.

Reported yield is grain at market moisture; AquaCrop reports dry yield. Compared as
dry / (1 - GRAIN_MOISTURE).
"""

from __future__ import annotations

import json
from datetime import date

import numpy as np
import optuna
import pandas as pd
import rasterio

from aabflow.config import params, path
from aabflow.crop.aquacrop import Season, run

GRAIN_MOISTURE = 0.12
SPACE = {"WP": (6.0, 17.0), "HI0": (0.25, 0.48)}


def wheat_pixels() -> tuple[pd.DatetimeIndex, np.ndarray, np.ndarray, np.ndarray]:
    """NDVI dates, the NDVI cube, the wheat mask and the cropland mask on the NDVI grid.

    Wheat = WorldCover cropland that is bare in November, green at the Feb-Mar peak and
    harvested by the end of April (thresholds in params fields.wheat).
    """
    import xarray as xr
    from rasterio.warp import Resampling, reproject

    w = params()["fields"]["wheat"]
    year = pd.Timestamp(params()["season"]["start"]).year
    nd = xr.open_dataset(path("s2", "ndvi.nc"))["ndvi"]
    t = pd.to_datetime(nd.time.values)
    x, y = nd.x.values, nd.y.values
    res = float(x[1] - x[0])
    tr = rasterio.transform.from_origin(x[0] - res / 2, y[0] + res / 2, res, res)
    with rasterio.open(path("landcover", "worldcover.tif")) as src:
        lc = np.zeros((len(y), len(x)), "float32")
        reproject(
            src.read(1).astype("float32"),
            lc,
            src_transform=src.transform,
            src_crs=src.crs,
            dst_transform=tr,
            dst_crs=src.crs,
            resampling=Resampling.nearest,
        )
    v = nd.values

    def window(a: str, b: str) -> np.ndarray:
        return v[(t >= pd.Timestamp(a)) & (t <= pd.Timestamp(b))]

    nov = np.nanmax(window(f"{year}-11-01", f"{year}-11-30"), axis=0)
    peak = np.nanmax(
        window(f"{year + 1}-{w['peak_window'][0]}", f"{year + 1}-{w['peak_window'][1]}"), axis=0
    )
    end = np.nanmin(window(f"{year + 1}-04-15", f"{year + 1}-{w['end_date']}"), axis=0)
    crop = lc == 40
    wheat = crop & (nov <= w["nov_max"]) & (peak >= w["peak_min"]) & (end <= w["end_max"])
    return t, v, wheat, crop


def observed_ccx() -> dict:
    """Canopy cover at the wheat peak, from Sentinel-2 over cropland pixels that look like wheat."""
    w = params()["fields"]["wheat"]
    year = pd.Timestamp(params()["season"]["start"]).year
    t, v, wheat, _ = wheat_pixels()
    sel = (t >= pd.Timestamp(f"{year + 1}-{w['peak_window'][0]}")) & (
        t <= pd.Timestamp(f"{year + 1}-{w['peak_window'][1]}")
    )
    peak_win = v[sel]
    ndvi_peak = float(np.nanmedian(np.nanpercentile(peak_win[:, wheat], 80, axis=0)))
    ccx = float(np.clip(1.26 * ndvi_peak - 0.18, 0.3, 0.98))
    return {
        "CCx": round(ccx, 4),
        "ndvi_peak_median": round(ndvi_peak, 4),
        "wheat_pixels": int(wheat.sum()),
    }


def district_soil() -> dict[str, float]:
    with rasterio.open(path("soil", "soilgrids.tif")) as src:
        return {
            n: float(np.nanmedian(src.read(b))) for b, n in enumerate(src.descriptions, start=1)
        }


def observed() -> pd.DataFrame:
    df = pd.read_csv(path("reference", "crs_wheat_yield.csv"))
    key = params()["crop"]["calibration"]["district"].replace(" ", "").replace(".", "").lower()
    key = {"tobateksingh": "ttsingh"}.get(key, key)
    return df[df.district_key == key].set_index("season").yield_kg_ha / 1000


def practice(season: int, crop: dict, soil: dict) -> Season:
    c = params()["crop"]["calibration"]["practice"]
    m, d = map(int, c["sowing"].split("-"))
    return Season(
        weather_point=params()["crop"]["calibration"]["weather_point"],
        sowing=date(season, m, d),
        sand=soil["sand"],
        clay=soil["clay"],
        soc=soil["soc"],
        moisture_pct=c["initial_moisture_pct"],
        efficiency=c["application_efficiency"],
        events=tuple((dap, float(c["depth_mm"])) for dap in c["irrigations_dap"]),
        crop=tuple(sorted(crop.items())),
    )


def simulate(seasons, crop: dict, soil: dict) -> pd.Series:
    return pd.Series(
        {s: run(practice(s, crop, soil))["yield_t_ha"] / (1 - GRAIN_MOISTURE) for s in seasons}
    )


def calibrate() -> None:
    p = params()["crop"]["calibration"]
    obs = observed()
    soil = district_soil()
    canopy = observed_ccx()
    print(
        f"canopy: median peak NDVI {canopy['ndvi_peak_median']:.3f} over {canopy['wheat_pixels']} wheat pixels -> CCx {canopy['CCx']:.3f}"
    )
    fit = [s for s in obs.index if p["fit_seasons"][0] <= s <= p["fit_seasons"][1]]
    test = [s for s in obs.index if p["test_seasons"][0] <= s <= p["test_seasons"][1]]

    def objective(trial: optuna.Trial) -> float:
        crop = {"CCx": canopy["CCx"]} | {k: trial.suggest_float(k, *v) for k, v in SPACE.items()}
        return float((simulate(fit, crop, soil) - obs[fit]).abs().mean())

    optuna.logging.set_verbosity(optuna.logging.WARNING)
    study = optuna.create_study(sampler=optuna.samplers.TPESampler(seed=0))
    study.optimize(objective, n_trials=p["trials"])
    best = {"CCx": canopy["CCx"]} | {k: round(v, 4) for k, v in study.best_params.items()}
    default = simulate(fit + test, {}, soil)
    tuned = simulate(fit + test, best, soil)

    def score(sim: pd.Series, seasons) -> dict:
        e = sim[seasons] - obs[seasons]
        return {"mae_t_ha": float(e.abs().mean()), "bias_t_ha": float(e.mean())}

    out = {
        "parameters": best,
        "district": p["district"],
        "weather_point": p["weather_point"],
        "soil": soil,
        "canopy": canopy,
        "grain_moisture": GRAIN_MOISTURE,
        "fit_seasons": fit,
        "test_seasons": test,
        "fit": score(tuned, fit),
        "test": score(tuned, test),
        "default_test": score(default, test),
        "seasons": [
            {
                "season": int(s),
                "observed_t_ha": float(obs[s]),
                "default_t_ha": float(default[s]),
                "calibrated_t_ha": float(tuned[s]),
            }
            for s in fit + test
        ],
    }
    path("crop", "calibration.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(f"calibration {best}")
    print(f"fit  MAE {out['fit']['mae_t_ha']:.3f} t/ha  bias {out['fit']['bias_t_ha']:+.3f}")
    print(
        f"test MAE {out['test']['mae_t_ha']:.3f} t/ha  bias {out['test']['bias_t_ha']:+.3f}  (default {out['default_test']['mae_t_ha']:.3f})"
    )
