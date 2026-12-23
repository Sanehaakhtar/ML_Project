import json

import numpy as np
import pandas as pd

from aabflow.model import baselines, features, train


def _runs():
    return pd.DataFrame(
        {
            "weather_point": ["toba_tek_singh", "jhang"],
            "season": [2010, 2011],
            "sowing": pd.to_datetime(["2010-11-10", "2011-11-20"]),
            "sand": [40.0, 41.0],
            "clay": [25.0, 24.0],
            "soc": [0.7, 0.6],
            "moisture_pct": [60.0, 55.0],
            "efficiency": [0.6, 0.7],
            "events": ["[[28, 65.0]]", "[[28, 65.0], [56, 65.0]]"],
        }
    )


def test_run_keys_depend_only_on_inputs():
    a = _runs()
    b = (
        a.iloc[::-1].reset_index(drop=True).assign(yield_t_ha=[1.0, 2.0])
    )  # order and outputs differ
    ka, kb = train.run_keys(a), train.run_keys(b)
    assert len(set(ka)) == 2
    assert list(ka) == list(kb[::-1])


def test_run_keys_change_with_the_schedule():
    a = _runs()
    b = a.copy()
    b.loc[0, "events"] = "[[35, 65.0]]"
    assert train.run_keys(a)[0] != train.run_keys(b)[0]
    assert train.run_keys(a)[1] == train.run_keys(b)[1]


def test_run_keys_change_with_schema_hash(monkeypatch):
    a = _runs()
    k1 = train.run_keys(a)
    monkeypatch.setattr(features, "schema_hash", lambda: "deadbeef00000000")
    k2 = train.run_keys(a)
    assert not np.array_equal(k1, k2)


def test_monotone_model_turn_addition_and_water_monotonicity():
    rng = np.random.default_rng(0)
    rows = []
    for _ in range(400):
        k = int(rng.integers(0, 6))
        daps = sorted(rng.choice(np.arange(10, 145, 7), size=k, replace=False).tolist())
        depth = float(rng.uniform(40.0, 90.0))
        rows.append(
            {
                "weather_point": "toba_tek_singh",
                "sowing": pd.Timestamp("2020-11-20"),
                "sand": float(rng.uniform(35.0, 50.0)),
                "clay": float(rng.uniform(20.0, 30.0)),
                "soc": float(rng.uniform(0.4, 0.8)),
                "moisture_pct": float(rng.uniform(35.0, 85.0)),
                "efficiency": 0.6,
                "events": json.dumps([[d, depth] for d in daps]),
            }
        )
    df = pd.DataFrame(rows)
    X = features.build(df)[features.names()]
    # Smooth water-response target (monotone in direct water inputs)
    y = (
        1.0
        + 0.008 * X["season_irr"].to_numpy()
        + 0.004 * X["est_irr"].to_numpy()
        + 0.005 * X["flow_irr"].to_numpy()
        + 0.01 * X["init_water_mm"].to_numpy()
        - 1e-5 * np.minimum(X["season_irr"].to_numpy(), 350.0) ** 2
    )
    prm = {
        "learning_rate": 0.08,
        "num_leaves": 31,
        "min_data_in_leaf": 15,
        "monotone_penalty": 2.0,
    }
    booster = train.fit(X, y, prm, monotone=True, rounds=80, threads=2)

    # 1) Direct +1-constrained water features must be strictly non-decreasing
    for col, c in zip(features.names(), features.monotone(), strict=True):
        if c == 1:
            X_hi = X.copy()
            X_hi[col] = X_hi[col] + 25.0
            diff = booster.predict(X_hi) - booster.predict(X)
            assert float(diff.min()) >= -1e-9, f"{col} violated monotonicity: {diff.min()}"

    # 2) End-to-end turn addition: adding turns 0 -> 1 -> 2 -> 3 -> 4 never decreases prediction
    base = {
        "weather_point": "toba_tek_singh",
        "sowing": pd.Timestamp("2020-11-20"),
        "sand": 42.0,
        "clay": 24.0,
        "soc": 0.6,
        "moisture_pct": 55.0,
        "efficiency": 0.6,
    }
    turns = [21, 56, 84, 112]
    sched_rows = [{**base, "events": json.dumps([[d, 65.0] for d in turns[:k]])} for k in range(len(turns) + 1)]
    preds = booster.predict(features.build(pd.DataFrame(sched_rows))[features.names()])
    for k in range(len(turns)):
        assert preds[k + 1] >= preds[k] - 1e-9, f"Turn {k + 1} lowered prediction: {preds}"


def test_jensen_baseline_matches_six_stages():
    rng = np.random.default_rng(1)
    n = 120
    X = pd.DataFrame({f"{s}_supply": rng.uniform(0.1, 1.2, size=n) for s in features.STAGES})
    y = np.clip(0.3 + 0.5 * X[[f"{s}_supply" for s in features.STAGES]].mean(axis=1).to_numpy(), 0.05, 1.0)
    j = baselines.JensenWaterResponse().fit(X, y)
    assert len(j.lam) == len(features.STAGES) == 6
    pred = j.predict(X)
    assert pred.shape == (n,)
    assert np.all(np.isfinite(pred))
