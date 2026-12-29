"""Does the model choose the options AquaCrop would choose?

Yield error alone does not say whether the planner picks well. For random test cases (a field
on held-out seasons or the held-out weather point), every option of a stratified sample is run in
AquaCrop and predicted by the model, and:

  rank      Spearman correlation between model and AquaCrop across the options of a case
  regret    with a budget of B turns, pick the best option by the model and by AquaCrop among
            options with at most B turns; regret = AquaCrop yield lost by trusting the model

Writes reports/regret.json.
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import date

import lightgbm as lgb
import numpy as np
import pandas as pd
from joblib import Parallel, delayed
from scipy.stats import spearmanr

from aabflow.config import MODELS, REPORTS, params
from aabflow.crop.aquacrop import Season, calibrated_crop, co2_factor, run
from aabflow.crop.design import soil_ranges
from aabflow.model import features
from aabflow.plan import options

N_CASES = 48
PER_TURN = 23  # stratified sample per turn count 3..8 (+ all feasible <=2-turn options -> ~159/case)
BUDGETS = [2, 3, 4, 5, 6, 8]


def cases(rng: np.random.Generator) -> list[dict]:
    p = params()
    last = p["sim"]["last_season"]
    points = sorted(p["weather"]["points"])
    soil = soil_ranges()
    out = []
    for k in range(N_CASES):
        unseen = k % 3 == 0
        point = (
            p["weather"]["holdout_point"]
            if unseen
            else str(rng.choice([q for q in points if q != p["weather"]["holdout_point"]]))
        )
        season = (
            int(rng.integers(p["sim"]["first_season"], last + 1))
            if unseen
            else int(rng.integers(last - p["model"]["test_last_seasons"] + 1, last + 1))
        )
        sow = date(season, 11, 1) + pd.Timedelta(days=int(rng.integers(0, 50)))
        out.append(
            {
                "weather_point": point,
                "sowing": pd.Timestamp(sow),
                "sand": float(rng.uniform(*soil["sand"])),
                "clay": float(rng.uniform(*soil["clay"])),
                "soc": float(rng.uniform(*soil["soc"])),
                "moisture_pct": float(rng.uniform(40, 80)),
                "efficiency": float(rng.uniform(0.5, 0.75)),
                "season": season,
                "unseen_point": unseen,
            }
        )
    return out


def _stratified_options(
    feas: list[tuple[int, list[int]]], rng: np.random.Generator
) -> list[tuple[int, list[int]]]:
    """Keep all <=2-turn options plus up to PER_TURN per turn count in 3..8."""
    by_turns: dict[int, list[tuple[int, list[int]]]] = defaultdict(list)
    for item in feas:
        by_turns[len(item[1])].append(item)

    picked: list[tuple[int, list[int]]] = []
    for t in sorted(by_turns):
        bucket = by_turns[t]
        if t <= 2:
            picked.extend(bucket)
        elif t <= 8:
            if len(bucket) <= PER_TURN:
                picked.extend(bucket)
            else:
                idx = rng.choice(len(bucket), size=PER_TURN, replace=False)
                picked.extend(bucket[int(i)] for i in idx)
    return picked


def _run(c: dict, days: list[int]) -> float:
    D = float(params()["planner"]["depth_mm"])
    s = Season(
        c["weather_point"],
        c["sowing"].date(),
        c["sand"],
        c["clay"],
        c["soc"],
        c["moisture_pct"],
        c["efficiency"],
        tuple((d, D) for d in days),
        calibrated_crop(),
    )
    return run(s)["yield_t_ha"]


def _summarize(df: pd.DataFrame, col: str) -> dict:
    per_case, regrets = [], {b: [] for b in BUDGETS}
    for ci, g in df.groupby("case"):
        sp = float(spearmanr(g[col], g["aquacrop"]).statistic)
        if np.isfinite(sp):
            per_case.append(
                {
                    "case": int(ci),
                    "unseen_point": bool(g.unseen_point.iloc[0]),
                    "spearman": sp,
                }
            )
        for b in BUDGETS:
            h = g[g.turns <= b]
            if len(h) < 2:
                continue
            best = float(h.aquacrop.max())
            if best <= 0.0:
                continue
            chosen = float(h.loc[h[col].idxmax(), "aquacrop"])
            regrets[b].append(
                {"regret_t_ha": float(best - chosen), "share_of_best": float(chosen / best)}
            )
    pc = pd.DataFrame(per_case)
    return {
        "spearman_mean": float(pc.spearman.mean()),
        "spearman_unseen_point": float(pc[pc.unseen_point].spearman.mean()),
        "spearman_future_seasons": float(pc[~pc.unseen_point].spearman.mean()),
        "regret": {
            str(b): {
                "mean_t_ha": float(np.mean([r["regret_t_ha"] for r in v])),
                "p90_t_ha": float(np.percentile([r["regret_t_ha"] for r in v], 90)),
                "mean_share_of_best": float(np.mean([r["share_of_best"] for r in v])),
            }
            for b, v in regrets.items()
            if v
        },
    }


def evaluate() -> None:
    rng = np.random.default_rng(7)
    tab = options.table()
    D = float(params()["planner"]["depth_mm"])
    booster = lgb.Booster(model_file=str(MODELS / "yield.txt"))
    meta_path = MODELS / "yield_meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    fco2_norm = bool(meta.get("fco2_normalized", False))

    rows = []
    jobs = []
    for ci, c in enumerate(cases(rng)):
        feas = [
            (o, d)
            for o, counts in enumerate(tab)
            if (d := options.event_days(c["sowing"], counts)) is not None
        ]
        for o, days in _stratified_options(feas, rng):
            rows.append(
                {
                    **c,
                    "case": ci,
                    "option": o,
                    "turns": len(days),
                    "days": days,
                    "events": json.dumps([[d, D] for d in days]),
                }
            )
            jobs.append((c, days))
    df = pd.DataFrame(rows)
    chunks = [jobs[i : i + 100] for i in range(0, len(jobs), 100)]
    res = Parallel(n_jobs=-1)(delayed(lambda ch: [_run(c, d) for c, d in ch])(ch) for ch in chunks)
    df["aquacrop"] = [y for ch in res for y in ch]

    X = features.build(df)[features.names()]
    scale = (
        np.array([co2_factor(int(s)) for s in df["season"]], dtype=np.float64)
        if fco2_norm
        else np.ones(len(df), dtype=np.float64)
    )
    df["model"] = booster.predict(X) * scale

    summary = _summarize(df, "model")
    out: dict = {
        "cases": N_CASES,
        "options_per_case": int(round(len(df) / N_CASES)),
        "aquacrop_runs": int(len(df)),
        **summary,
    }

    free_path = MODELS / "yield_unconstrained.txt"
    if free_path.exists():
        free_booster = lgb.Booster(model_file=str(free_path))
        df["model_unconstrained"] = free_booster.predict(X) * scale
        out["unconstrained"] = _summarize(df, "model_unconstrained")

    REPORTS.mkdir(exist_ok=True)
    (REPORTS / "regret.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps(out, indent=1))
