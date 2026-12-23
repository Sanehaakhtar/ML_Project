import json
import warnings
from datetime import date
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from aabflow.config import params
from aabflow.crop import aquacrop
from aabflow.model import features


@pytest.fixture(autouse=True)
def fake_weather(monkeypatch):
    days = pd.date_range("2018-10-01", "2019-06-30")
    df = pd.DataFrame(
        {"Date": days, "MinTemp": 8.0, "MaxTemp": 24.0, "Precipitation": 0.0, "ReferenceET": 3.0}
    )
    # 16 GDD/day:
    # est: days 0..24 (cum 16..400), till: 25..49 (416..800), stem: 50..77 (816..1248),
    # flow: 78..90 (1264..1456), early_fill: 91..105 (1472..1696), senescence: 106..149 (1712..2400)
    df.loc[df.Date == "2019-01-15", "Precipitation"] = 20.0
    # Put 2 cold flowering days (tmin < 5) and 1 hot flowering day (tmax >= 35)
    sow = pd.Timestamp("2018-11-20")
    df.loc[df.Date == sow + pd.Timedelta(days=80), "MinTemp"] = 3.0
    df.loc[df.Date == sow + pd.Timedelta(days=81), "MinTemp"] = 4.0
    df.loc[df.Date == sow + pd.Timedelta(days=82), "MaxTemp"] = 36.0
    # Put 2 hot fill days (tmax >= 32) in early_fill & senescence
    df.loc[df.Date == sow + pd.Timedelta(days=95), "MaxTemp"] = 33.0
    df.loc[df.Date == sow + pd.Timedelta(days=115), "MaxTemp"] = 34.0
    features._weather.cache_clear()
    features.season_weather.cache_clear()
    features._WEATHER_CACHE.clear()
    monkeypatch.setattr(features, "_weather", lambda point: df.set_index("Date"))
    monkeypatch.setattr(
        features,
        "crop_stage_bounds",
        lambda: (np.array([0, 400, 800, 1250, 1450, 1700, 2400.0]), 0.0, 26.0),
    )
    yield
    features.season_weather.cache_clear()
    features._WEATHER_CACHE.clear()


def row(events, eff=0.6, sowing="2018-11-20"):
    return SimpleNamespace(
        sowing=pd.Timestamp(sowing),
        weather_point="x",
        events=json.dumps(events),
        efficiency=eff,
        moisture_pct=60.0,
        sand=40.0,
        clay=20.0,
        soc=0.6,
    )


def test_irrigation_lands_in_the_right_stage_as_net_water():
    f = features.row_features(row([[5, 100.0]]))
    assert f["est_irr"] == pytest.approx(60.0)
    assert f["season_irr"] == pytest.approx(60.0)
    assert sum(f[f"{s}_irr"] for s in features.STAGES) == pytest.approx(60.0)


def test_a_turn_shortens_the_dry_spell():
    dry = features.row_features(row([]))
    wet = features.row_features(row([[35, 65.0]]))  # day 35 is tillering at 16 GDD/day
    assert wet["till_gap"] < dry["till_gap"]


def test_feature_names_and_constraints_align():
    names = features.names()
    mono = features.monotone()
    assert len(names) == len(mono)
    assert "efficiency" not in names and "n_events" not in names
    assert "early_fill_irr" in names and "senescence_irr" in names
    assert "taw_mm" in names and "init_water_mm" in names
    assert "cold_days_flow" in names and "cold_gdd_days" in names
    assert "heat_days_flow" in names and "heat_days_fill" in names
    # Only direct water inputs have +1, everything else is 0
    expected_up = {f"{s}_irr" for s in features.STAGES} | {
        "season_irr",
        "moisture_pct",
        "init_water_mm",
    }
    for n, c in zip(names, mono, strict=True):
        assert c == (1 if n in expected_up else 0)
    f = features.row_features(row([]))
    assert set(f) == set(names)


def test_january_sowing_doy_and_aquacrop_end_date():
    assert features.sowing_doy(pd.Timestamp("2018-11-01")) == 0.0
    assert features.sowing_doy(pd.Timestamp("2018-12-01")) == 30.0
    # Jan 5, 2019 belongs to the 2018-19 rabi season (Nov 1, 2018 + 65 days)
    assert features.sowing_doy(pd.Timestamp("2019-01-05")) == 65.0
    f_jan = features.row_features(row([], sowing="2019-01-05"))
    assert f_jan["sowing_doy"] == pytest.approx(65.0)
    # AquaCrop end date stays June 30 of the SAME harvest year for Jan sowings
    assert aquacrop.season_end(date(2024, 11, 20)) == date(2025, 6, 30)
    assert aquacrop.season_end(date(2025, 1, 5)) == date(2025, 6, 30)


def test_vectorized_build_values_and_event_formats():
    ev_pairs = [[5, 100.0], [35, 65.0], [95, 70.0]]
    base = {
        "weather_point": ["x", "x", "x", "x"],
        "sowing": [pd.Timestamp("2018-11-20")] * 4,
        "efficiency": [0.6] * 4,
        "moisture_pct": [60.0] * 4,
        "sand": [40.0] * 4,
        "clay": [20.0] * 4,
        "soc": [0.6] * 4,
    }
    # Test JSON string, list of pairs, 2D ndarray, and (dap_array, mm_array) tuple
    df = pd.DataFrame(
        {
            **base,
            "events": [
                json.dumps(ev_pairs),
                ev_pairs,
                np.array(ev_pairs, dtype=np.float32),
                (np.array([5, 35, 95]), np.array([100.0, 65.0, 70.0])),
            ],
        }
    )
    X = features.build(df)
    assert list(X.columns) == features.names()
    assert all(dt == np.float32 for dt in X.dtypes)
    # All 4 event encodings must produce identical features
    for i in range(1, 4):
        np.testing.assert_allclose(X.iloc[0].to_numpy(), X.iloc[i].to_numpy(), rtol=1e-6, atol=1e-6)

    # Also test events_json column alias
    df_alias = pd.DataFrame({**base, "events_json": [json.dumps(ev_pairs)] * 4})
    X_alias = features.build(df_alias)
    np.testing.assert_allclose(X.to_numpy(), X_alias.to_numpy(), rtol=1e-6, atol=1e-6)

    r0 = X.iloc[0]
    assert r0["est_irr"] == pytest.approx(60.0)
    assert r0["till_irr"] == pytest.approx(39.0)
    assert r0["early_fill_irr"] == pytest.approx(42.0)
    assert r0["season_irr"] == pytest.approx(141.0)
    assert r0["cold_days_flow"] == pytest.approx(2.0)
    assert r0["heat_days_flow"] == pytest.approx(1.0)
    assert r0["heat_days_fill"] == pytest.approx(2.0)
    assert r0["taw_mm"] == pytest.approx(float(features.taw_mm(40.0, 20.0, 0.6)), rel=1e-5)
    assert r0["init_water_mm"] == pytest.approx(0.6 * r0["taw_mm"], rel=1e-5)


def test_gdd_method_3_negative_tmin(monkeypatch):
    days = pd.date_range("2018-11-01", "2019-06-30")
    # With Tbase=0, Tupp=26, Tmax=10, Tmin=-4:
    # Method 3 gives (10 + (-4)) / 2 = 3 GDD/day (method 2 would clamp Tmin to 0 -> 5 GDD/day)
    df = pd.DataFrame(
        {"Date": days, "MinTemp": -4.0, "MaxTemp": 10.0, "Precipitation": 0.0, "ReferenceET": 2.0}
    )
    features.season_weather.cache_clear()
    features._WEATHER_CACHE.clear()
    monkeypatch.setattr(features, "_weather", lambda point: df.set_index("Date"))
    _, _, _, _, _, gdd = features.season_weather("x", pd.Timestamp("2018-11-20"))
    assert gdd[0] == pytest.approx(3.0)


def test_co2_factor_monotone_and_matches_aquacrop():
    from aquacrop.core import AquaCropModel
    from aquacrop.entities.crop import Crop
    from aquacrop.entities.inititalWaterContent import InitialWaterContent
    from aquacrop.entities.irrigationManagement import IrrigationManagement

    years = [1981, 1990, 2000, 2010, 2020, 2024, 2030]
    factors = [aquacrop.co2_factor(y) for y in years]
    ppms = [aquacrop.co2_ppm(y) for y in years]
    assert all(a < b for a, b in zip(ppms, ppms[1:], strict=False))
    assert all(a < b for a, b in zip(factors, factors[1:], strict=False))

    # Compare directly against live AquaCrop runs for 1981 and 2024
    w0 = aquacrop._weather("toba_tek_singh")
    for yr in (1981, 2024):
        w = w0[(w0.Date >= f"{yr}-11-20") & (w0.Date <= f"{yr + 1}-06-30")][
            ["MinTemp", "MaxTemp", "Precipitation", "ReferenceET", "Date"]
        ].reset_index(drop=True)
        crop = Crop(
            params()["crop"]["engine_crop"],
            planting_date="11/20",
            **dict(aquacrop.calibrated_crop()),
        )
        sched = pd.DataFrame(
            {"Date": [pd.Timestamp(f"{yr}-11-20") + pd.Timedelta(days=30)], "Depth": [65.0]}
        )
        irr = IrrigationManagement(
            irrigation_method=3, Schedule=sched, AppEff=60.0, MaxIrr=200.0, MaxIrrSeason=10000.0
        )
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            m = AquaCropModel(
                f"{yr}/11/20",
                f"{yr + 1}/06/30",
                w,
                aquacrop._soil(40.0, 25.0, 0.6),
                crop,
                InitialWaterContent(wc_type="Pct", value=[60.0]),
                irr,
            )
            m.run_model(till_termination=True)
        ac_fco2 = float(m._param_struct.Seasonal_Crop_List[0].fCO2)
        assert aquacrop.co2_factor(yr) == pytest.approx(ac_fco2, rel=1e-9, abs=1e-9)
