"""Train and evaluate the yield model.

Target: CO2-normalized dry grain yield (`yield_t_ha / co2_factor(season)`) from AquaCrop,
scaled back by `co2_factor(season)` at prediction time. Relative yield for fairness is computed
later against the model's own full-irrigation prediction, so no simulator output is used as input.
Split (fixed before fitting):
  test   = the last `model.test_last_seasons` seasons, plus every season of the held-out
           weather point. Never used for fitting, tuning or interval calibration.
  train  = everything else. Optuna tunes on grouped folds (by season) inside train.
Intervals: split-conformal on CO2-scaled out-of-fold residuals from the same grouped folds.
"""

from __future__ import annotations

import json
import os
import time

import lightgbm as lgb
import numpy as np
import optuna
import pandas as pd
import shap
from joblib import Parallel, delayed
from scipy.stats import spearmanr
from sklearn.model_selection import GroupKFold

from aabflow.config import MODELS, REPORTS, params, path
from aabflow.crop.aquacrop import co2_factor
from aabflow.model import baselines, features

DEVICE = os.environ.get("AABFLOW_LGBM_DEVICE", "cpu")


# Columns that fully determine a run's features (with the weather files and feature schema).
# Hashing them keys the feature cache, so a bigger simulation only builds features for new runs
# while any schema or calibration change invalidates the cache automatically.
KEY = [
    "weather_point",
    "season",
    "sowing",
    "sand",
    "clay",
    "soc",
    "moisture_pct",
    "efficiency",
    "events",
]


def run_keys(runs: pd.DataFrame) -> np.ndarray:
    keyed = runs[KEY].astype(str).assign(_schema=features.schema_hash())
    return pd.util.hash_pandas_object(keyed, index=False).to_numpy()


def load() -> tuple[pd.DataFrame, pd.DataFrame]:
    runs = pd.read_parquet(path("sim", "runs.parquet"))
    runs = runs[runs.ok & (runs.potential_t_ha > 0)].reset_index(drop=True)
    keys = run_keys(runs)
    expected_cols = features.names()
    cache = path("sim", "features.parquet")
    cached = pd.read_parquet(cache) if cache.exists() else pd.DataFrame()
    if "_key" not in cached or list(cached.columns) != ["_key", *expected_cols]:
        cached = pd.DataFrame(columns=["_key", *expected_cols])
    cached = cached.drop_duplicates("_key").set_index("_key")
    todo = ~np.isin(keys, cached.index.to_numpy())
    if todo.any():
        t0 = time.time()
        new = features.build(runs[todo].reset_index(drop=True))
        new.index = keys[todo]
        cached = new if todo.all() or not len(cached) else pd.concat([cached, new])
        cached.index.name = "_key"
        cached.reset_index().to_parquet(cache, index=False)
        print(
            f"features: built {todo.sum()} new rows in {time.time() - t0:.2f}s, reused {(~todo).sum()}"
        )
    else:
        print(f"features: all {len(runs)} rows from cache")
    X = cached.loc[keys].reset_index(drop=True)
    return runs, X


def split(runs: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    p = params()
    last = runs.season.max()
    future = runs.season > last - p["model"]["test_last_seasons"]
    unseen = runs.weather_point == p["weather"]["holdout_point"]
    test = (future | unseen).to_numpy()
    return ~test, test


CPUS = os.cpu_count() or 4
THREADS = (
    4  # per model: LightGBM on <=200k rows scales poorly past ~4 threads, so fits run side by side
)


def base_params(threads: int = CPUS) -> dict:
    return {
        "objective": "regression",  # L2; LightGBM does not allow monotone constraints with L1
        "metric": "l1",
        "verbosity": -1,
        "num_threads": threads,
        "device_type": DEVICE,
        "seed": 0,
    }


def fit(
    X, y, prm: dict, monotone: bool, rounds: int, valid=None, threads: int = CPUS
) -> lgb.Booster:
    prm = {**base_params(threads), **prm}
    if monotone:
        prm["monotone_constraints"] = features.monotone()
        prm["monotone_constraints_method"] = "advanced"
    else:
        prm.pop("monotone_penalty", None)
    ds = lgb.Dataset(X, y, free_raw_data=False)
    kw = {}
    if valid is not None:
        kw = {
            "valid_sets": [lgb.Dataset(*valid, reference=ds)],
            "callbacks": [lgb.early_stopping(75, verbose=False)],
        }
    return lgb.train(prm, ds, num_boost_round=rounds, **kw)


def tune(
    X: pd.DataFrame,
    y: np.ndarray,
    fco2: np.ndarray,
    groups: np.ndarray,
    *,
    monotone: bool = True,
    n_trials: int | None = None,
) -> tuple[dict, int]:
    p = params()["model"]
    trials = n_trials if n_trials is not None else p["optuna_trials"]
    rng = np.random.default_rng(0 if monotone else 1)
    sub = rng.choice(len(X), size=min(len(X), 60_000), replace=False)
    Xs, ys, fs, gs = X.iloc[sub], y[sub], fco2[sub], groups[sub]
    ys_norm = ys / fs
    folds = list(GroupKFold(n_splits=3).split(Xs, ys_norm, gs))
    tag = "monotone" if monotone else "free"

    def objective(trial: optuna.Trial) -> float:
        prm: dict = {
            "learning_rate": trial.suggest_float("learning_rate", 0.03, 0.08, log=True),
            "num_leaves": trial.suggest_int("num_leaves", 31, 127, log=True),
            "min_data_in_leaf": trial.suggest_int("min_data_in_leaf", 10, 200, log=True),
            "feature_fraction": trial.suggest_float("feature_fraction", 0.5, 1.0),
            "bagging_fraction": trial.suggest_float("bagging_fraction", 0.6, 1.0),
            "bagging_freq": 1,
            "lambda_l2": trial.suggest_float("lambda_l2", 1e-3, 10.0, log=True),
        }
        if monotone:
            prm["monotone_penalty"] = trial.suggest_float("monotone_penalty", 0.5, 5.0)
        errs, iters = [], []
        for k, (tr, va) in enumerate(folds):
            b = fit(
                Xs.iloc[tr],
                ys_norm[tr],
                prm,
                monotone,
                850,
                valid=(Xs.iloc[va], ys_norm[va]),
                threads=THREADS,
            )
            pred_t_ha = b.predict(Xs.iloc[va], num_iteration=b.best_iteration) * fs[va]
            errs.append(float(np.abs(pred_t_ha - ys[va]).mean()))
            iters.append(b.best_iteration)
            trial.report(float(np.mean(errs)), k)
            if trial.should_prune():  # worse than the median trial after the same folds
                raise optuna.TrialPruned()
        trial.set_user_attr("iters", int(np.mean(iters)))
        return float(np.mean(errs))

    optuna.logging.set_verbosity(optuna.logging.WARNING)
    study = optuna.create_study(
        direction="minimize",
        sampler=optuna.samplers.TPESampler(seed=0 if monotone else 1),
        pruner=optuna.pruners.MedianPruner(n_startup_trials=min(8, max(3, trials // 3))),
    )
    # Trials run side by side (LightGBM releases the GIL), THREADS cores each.
    t0 = time.time()

    def progress(st: optuna.Study, tr: optuna.trial.FrozenTrial) -> None:
        if tr.number % 5 == 4 or tr.number + 1 == trials:
            best_val = st.best_value if any(t.value is not None for t in st.trials) else float("nan")
            print(
                f"optuna[{tag}]: {tr.number + 1}/{trials} trials, best {best_val:.4f}, {time.time() - t0:.0f}s",
                flush=True,
            )

    study.optimize(
        objective,
        n_trials=trials,
        n_jobs=max(1, CPUS // THREADS),
        callbacks=[progress],
    )
    done = [t for t in study.trials if t.state == optuna.trial.TrialState.COMPLETE]
    print(f"optuna[{tag}]: {len(done)} complete, {len(study.trials) - len(done)} pruned")
    best = {**study.best_params, "bagging_freq": 1}
    # More data than the tuning subsample: scale rounds moderately while keeping trees compact.
    rounds = min(max(int(round(study.best_trial.user_attrs["iters"] * 1.15)), 100), 950)
    print(f"optuna[{tag}]: best inner MAE {study.best_value:.4f} with {rounds} rounds: {best}")
    return best, rounds


def metrics(y_t: np.ndarray, pred_t: np.ndarray) -> dict:
    err = pred_t - y_t
    return {
        "n": int(len(y_t)),
        "mae_t_ha": float(np.abs(err).mean()),
        "nmae": float(np.abs(err).mean() / y_t.mean()),
        "rmse_t_ha": float(np.sqrt((err**2).mean())),
        "bias_t_ha": float(err.mean()),
        "r2": float(1 - (err**2).sum() / ((y_t - y_t.mean()) ** 2).sum()),
        "spearman": float(spearmanr(pred_t, y_t).statistic),
    }


def train() -> None:
    p = params()
    t0 = time.time()
    runs, X = load()
    X = X[features.names()]
    y = runs.yield_t_ha.to_numpy(dtype=np.float64)
    fco2 = np.array([co2_factor(int(s)) for s in runs.season.to_numpy()], dtype=np.float64)
    y_norm = y / fco2
    tr, te = split(runs)
    groups = runs.season.to_numpy()
    Xtr, ytr, ytr_norm, fco2_tr, gtr = X[tr], y[tr], y_norm[tr], fco2[tr], groups[tr]
    print(f"train {tr.sum()} rows, test {te.sum()} rows")

    best, rounds = tune(Xtr, ytr, fco2_tr, gtr, monotone=True, n_trials=p["model"]["optuna_trials"])
    best_free, rounds_free = tune(Xtr, ytr, fco2_tr, gtr, monotone=False, n_trials=15)

    # Out-of-fold residuals on the full training pool -> conformal interval half-width.
    oof = np.zeros(tr.sum())
    splits = list(GroupKFold(n_splits=p["model"]["inner_folds"]).split(Xtr, ytr_norm, gtr))
    per = max(1, CPUS // len(splits))

    def one(a: np.ndarray, b: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        pr_norm = fit(Xtr.iloc[a], ytr_norm[a], best, True, rounds, threads=per).predict(
            Xtr.iloc[b]
        )
        return b, pr_norm * fco2_tr[b]

    for b, pr in Parallel(n_jobs=len(splits), prefer="threads")(
        delayed(one)(a, b) for a, b in splits
    ):
        oof[b] = pr
    cov = p["model"]["interval_coverage"]
    resid = np.abs(oof - ytr)
    n = len(resid)
    qhat = float(np.quantile(resid, min(1.0, np.ceil((n + 1) * cov) / n)))

    half_threads = max(1, CPUS // 2)
    model, free = Parallel(n_jobs=2, prefer="threads")(
        [
            delayed(fit)(Xtr, ytr_norm, best, True, rounds, threads=half_threads),
            delayed(fit)(Xtr, ytr_norm, best_free, False, rounds_free, threads=half_threads),
        ]
    )
    pot = runs.potential_t_ha.to_numpy()
    # The Jensen baseline is given the simulator's own potential yield (an advantage it keeps).
    jensen = baselines.JensenWaterResponse().fit(Xtr, (ytr / pot[tr]).clip(0, 1))
    ridge = baselines.linear().fit(Xtr, ytr)

    yt = y
    last = runs.season.max()
    subsets = {
        "test_all": te,
        "test_future_seasons": te
        & (runs.season > last - p["model"]["test_last_seasons"]).to_numpy(),
        "test_unseen_point": te & (runs.weather_point == p["weather"]["holdout_point"]).to_numpy(),
    }
    preds = {
        "lightgbm_monotone": model.predict(X) * fco2,
        "lightgbm_unconstrained": free.predict(X) * fco2,
        "jensen_fao33_given_potential": jensen.predict(X) * pot,
        "ridge": ridge.predict(X),
    }
    schema = features.schema_hash()
    report: dict = {
        "metrics": {},
        "params": best,
        "rounds": rounds,
        "free_params": best_free,
        "free_rounds": rounds_free,
        "fco2_normalized": True,
        "feature_schema_hash": schema,
        "device": DEVICE,
    }
    for name, m in subsets.items():
        report["metrics"][name] = {k: metrics(y[m], v[m]) for k, v in preds.items()}
    pm = preds["lightgbm_monotone"]
    report["interval"] = {
        "target_coverage": cov,
        "half_width_t_ha": qhat,
        "test_coverage": float((np.abs(pm[te] - y[te]) <= qhat).mean()),
        "test_future_seasons_coverage": float(
            (
                np.abs(pm[subsets["test_future_seasons"]] - y[subsets["test_future_seasons"]])
                <= qhat
            ).mean()
        ),
        "test_unseen_point_coverage": float(
            (
                np.abs(pm[subsets["test_unseen_point"]] - y[subsets["test_unseen_point"]]) <= qhat
            ).mean()
        ),
    }
    report["jensen"] = {
        "cap": jensen.cap,
        "lambda": dict(zip(features.STAGES, jensen.lam.round(4).tolist(), strict=True)),
    }

    # SHAP on a test sample (scaled to t/ha with season fCO2).
    rng = np.random.default_rng(1)
    idx = rng.choice(np.where(te)[0], size=min(3000, te.sum()), replace=False)
    sv = shap.TreeExplainer(model).shap_values(X.iloc[idx]) * fco2[idx, None]
    imp = pd.Series(np.abs(sv).mean(axis=0), index=X.columns).sort_values(ascending=False)
    report["shap_mean_abs"] = imp.round(5).to_dict()
    top = list(imp.index[:4])
    report["shap_dependence"] = {
        f: {
            "x": X.iloc[idx][f].round(3).tolist()[:800],
            "shap": sv[:800, X.columns.get_loc(f)].round(4).tolist(),
        }
        for f in top
    }
    report["data"] = {
        "runs": int(len(runs)),
        "seasons": [int(runs.season.min()), int(runs.season.max())],
        "weather_points": sorted(runs.weather_point.unique().tolist()),
        "holdout_point": p["weather"]["holdout_point"],
        "yield_mean_t_ha": float(yt.mean()),
        "potential_mean_t_ha": float(pot.mean()),
    }
    report["features"] = features.names()
    report["monotone"] = features.monotone()
    report["train_seconds"] = round(time.time() - t0, 1)

    MODELS.mkdir(exist_ok=True)
    REPORTS.mkdir(exist_ok=True)
    model.save_model(str(MODELS / "yield.txt"))
    free.save_model(str(MODELS / "yield_unconstrained.txt"))
    tp = runs.loc[te, ["season", "weather_point", "gross_mm", "n_events"]].copy()
    tp["aquacrop_t_ha"] = y[te]
    for k, v in preds.items():
        tp[k] = v[te]
    tp["future_season"] = subsets["test_future_seasons"][te]
    tp.to_parquet(REPORTS / "test_predictions.parquet", index=False)
    (MODELS / "yield_meta.json").write_text(
        json.dumps(
            {
                "features": features.names(),
                "interval_half_width_t_ha": qhat,
                "params": best,
                "rounds": rounds,
                "fco2_normalized": True,
                "feature_schema_hash": schema,
            }
        )
    , encoding="utf-8")
    (REPORTS / "model.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    m = report["metrics"]["test_all"]
    for k, v in m.items():
        print(
            f"{k:30s} MAE {v['mae_t_ha']:.3f} t/ha ({v['nmae']:.1%})  R2 {v['r2']:.3f}  bias {v['bias_t_ha']:+.3f}"
        )
    print(
        f"80% interval +-{qhat:.3f} t/ha, coverage: all={report['interval']['test_coverage']:.1%}, "
        f"future={report['interval']['test_future_seasons_coverage']:.1%}, "
        f"unseen={report['interval']['test_unseen_point_coverage']:.1%}"
    )
