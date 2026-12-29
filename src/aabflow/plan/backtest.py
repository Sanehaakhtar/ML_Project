"""Replay past seasons: the same fields and the same canal water, allocated six ways, each
scored by running AquaCrop on the season's real weather.

  warabandi         status quo: every week each field gets a turn proportional to its area,
                    so it receives allowance x week at the outlet, less watercourse losses
  warabandi_pooled  the same water, but farmers save it up into full D-mm turns
  equal_depth       pooled turns, with losses made up so every field gets the same depth
  aabflow_a0        plan from the 10 previous seasons' weather, maximise production
  aabflow_a08       the same, with every field kept at >= 0.8 x the best worst-field yield
  hindsight         aabflow_a08 planned with the season's actual weather (an upper bound)

Fields sharing a type, sowing week and (rounded) schedule share one AquaCrop run.
Seasons the yield model never trained on (the last `model.test_last_seasons`) are reported
apart from the rest.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path

import numpy as np
import pandas as pd
from joblib import Parallel, delayed

from aabflow.config import REPORTS, params, path
from aabflow.crop.aquacrop import Season, calibrated_crop, run
from aabflow.plan import options, score, solve
from aabflow.plan import run as planrun

log = logging.getLogger(__name__)

STRATEGIES = [
    "warabandi",
    "warabandi_pooled",
    "equal_depth",
    "aabflow_a0",
    "aabflow_a08",
    "hindsight",
]
SEASON_DAP = 140
AQUACROP_CHUNK_SIZE = 32


def weekly_outlet_mm(season: int, supply: float) -> np.ndarray:
    """Outlet depth per ha per planning week (mm)."""
    q = params()["planner"]["water_allowance_l_s_ha"] / 1000.0  # m3/s per ha
    return q * supply * options.open_days(season) * 86400.0 / 10.0


def rotation_events(
    sowing: pd.Timestamp, season: int, mm_week: np.ndarray, factor: float, pooled: bool
) -> list[tuple[int, float]]:
    """Turns for one field from its weekly warabandi share (factor = field mm per outlet mm)."""
    D = params()["planner"]["depth_mm"]
    w0 = options.week0(season)
    events, acc = [], 0.0
    for w in range(options.N_WEEKS):
        day = (w0 + pd.Timedelta(weeks=w, days=3) - sowing).days
        if day < 0 or day > SEASON_DAP:
            continue
        mm = mm_week[w] * factor
        if not pooled:
            if mm > 0.05:
                events.append((day, round(mm, 1)))
            continue
        acc += mm
        if acc >= D:
            events.append((day, float(D)))
            acc -= D
    return events


def equal_depth_factor(f: pd.DataFrame) -> pd.Series:
    """Area-weighted harmonic mean conveyance per command so equal field depth conserves outlet water."""
    num = f.groupby("command")["area_ha"].sum()
    den = (f["area_ha"] / f["f"]).groupby(f["command"]).sum()
    return num / den


def season_fields(wf: pd.DataFrame, sc: score.Scores, season: int) -> pd.DataFrame:
    f = wf.copy()
    f["type"] = sc.field_type.loc[f.index].to_numpy()
    f["f"] = solve.conveyance(f.distance_m.to_numpy())
    f["sowing"] = [pd.Timestamp(sc.types.sowing[t]) for t in f["type"]]
    return f


def strategy_events(
    name: str,
    f: pd.DataFrame,
    commands: pd.DataFrame,
    season: int,
    supply: float,
    sc_out: score.Scores,
    sc_true: score.Scores | None,
) -> pd.Series:
    """field_id -> tuple of (dap, gross mm at the field)."""
    D = float(params()["planner"]["depth_mm"])
    mm_week = weekly_outlet_mm(season, supply)
    if name in ("warabandi", "warabandi_pooled"):
        fb = (f.f / 0.02).round() * 0.02
        return pd.Series(
            {
                fid: tuple(
                    rotation_events(r.sowing, season, mm_week, fb[fid], name == "warabandi_pooled")
                )
                for fid, r in f.iterrows()
            }
        )
    if name == "equal_depth":
        harm_f = equal_depth_factor(f)
        # Floor to 0.01 bins so quantization never exceeds the outlet water budget.
        fb = np.floor(harm_f / 0.01 + 1e-12) * 0.01
        return pd.Series(
            {
                fid: tuple(rotation_events(r.sowing, season, mm_week, fb[r.command], True))
                for fid, r in f.iterrows()
            }
        )
    alpha = 0.0 if name == "aabflow_a0" else 0.8
    sc = sc_true if name == "hindsight" else sc_out
    plan = planrun.plan_season(
        f.reset_index().assign(wheat=True, sowing_date=f.sowing.values),
        commands,
        season,
        supply,
        alpha,
        sc=sc,
        limits=params()["backtest"]["solver"],
    )
    return pd.Series({fid: tuple((d, D) for d in plan.fields.turn_days[fid]) for fid in f.index})


def run_key(ty: pd.Series, sowing: pd.Timestamp, events: tuple) -> tuple:
    return (
        ty.weather_point,
        sowing.date(),
        round(ty.sand, 1),
        round(ty.clay, 1),
        round(ty.soc, 2),
        events,
    )


def aquacrop_batch(keys: list[tuple]) -> list[dict]:
    out = []
    for k in keys:
        point, sowing, sand, clay, soc, events = k
        p = params()["planner"]
        s = Season(
            point,
            sowing,
            sand,
            clay,
            soc,
            p["initial_moisture_pct"],
            p["application_efficiency"],
            tuple(events),
            calibrated_crop(),
        )
        try:
            out.append(run(s))
        except Exception as e:
            out.append({"error": str(e)[:200]})
    return out


def metrics(df: pd.DataFrame) -> dict:
    if df.empty:
        return {
            "production_t": float("nan"),
            "mean_yield_t_ha": float("nan"),
            "worst_ry": float("nan"),
            "p10_ry": float("nan"),
            "tail_head_ratio": float("nan"),
            "outlet_m3": 0.0,
            "kg_per_m3": float("nan"),
        }

    def pos_mean(pos_name: str) -> float:
        sub = df[df.position == pos_name]
        w = float(sub.area_ha.sum())
        return float(np.average(sub.yield_t_ha, weights=sub.area_ha)) if w > 0 else float("nan")

    head = pos_mean("head")
    tail = pos_mean("tail")
    pot = df.potential_t_ha.to_numpy(dtype=float)
    yld = df.yield_t_ha.to_numpy(dtype=float)
    ry = np.where(pot > 0, yld / pot, np.nan)
    ry_valid = ry[np.isfinite(ry)]
    water = float((df.field_mm * df.area_ha * 10 / df.f).sum())
    total_area = float(df.area_ha.sum())
    prod = float((df.yield_t_ha * df.area_ha).sum())
    return {
        "production_t": prod,
        "mean_yield_t_ha": float(prod / total_area) if total_area > 0 else float("nan"),
        "worst_ry": float(ry_valid.min()) if len(ry_valid) else float("nan"),
        "p10_ry": (
            float(np.average(np.sort(ry_valid)[: max(1, len(ry_valid) // 10)]))
            if len(ry_valid)
            else float("nan")
        ),
        "tail_head_ratio": (
            float(tail / head) if (np.isfinite(head) and head > 0 and np.isfinite(tail)) else float("nan")
        ),
        "outlet_m3": water,
        "kg_per_m3": float(prod * 1000 / water) if water > 0 else float("nan"),
    }


def _write_parquet_atomic(df: pd.DataFrame, out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(out_path.suffix + ".tmp")
    df.to_parquet(tmp, index=False)
    tmp.replace(out_path)


def backtest(fresh: bool = False) -> None:
    p = params()
    t0 = time.time()
    fields = pd.read_parquet(path("fields", "fields.parquet"))
    commands = pd.read_parquet(path("fields", "commands.parquet"))
    wf = planrun.wheat_fields(fields)
    plan_season = pd.Timestamp(p["season"]["start"]).year
    seasons = list(range(plan_season - p["backtest"]["last_seasons"], plan_season + 1))
    last_train = plan_season - p["model"]["test_last_seasons"]

    cache_dir = path("plan", "backtest_cache", "x").parent
    todo_seasons = [
        s
        for s in seasons
        if fresh
        or not (cache_dir / f"{s}.parquet").exists()
        or not (cache_dir / f"fields_{s}.parquet").exists()
    ]

    score_cache: score.YearScoreCache | None = None
    if todo_seasons:
        outlook = p["planner"]["outlook_seasons"]
        all_years = sorted(
            {y for s in todo_seasons for y in (*score.outlook_years(s, outlook), s)}
        )
        t_sc = time.time()
        score_cache = score.score_years(wf, all_years, base_season=plan_season)
        print(
            f"backtest: scored {len(all_years)} unique years once for {len(todo_seasons)} seasons "
            f"in {time.time() - t_sc:.1f}s"
        )

    results_parts: list[pd.DataFrame] = []
    per_field_parts: list[pd.DataFrame] = []

    for season in seasons:
        res_file = cache_dir / f"{season}.parquet"
        fld_file = cache_dir / f"fields_{season}.parquet"
        if not fresh and res_file.exists() and fld_file.exists():
            results_parts.append(pd.read_parquet(res_file))
            per_field_parts.append(pd.read_parquet(fld_file))
            print(f"backtest {season}: loaded from checkpoint")
            continue

        assert score_cache is not None
        sc_out = score.scores_for_season(score_cache, season)
        sc_true = score.scores_for_season(score_cache, season, years=[season])
        f = season_fields(wf, sc_out, season)
        types = sc_out.types
        ev = {}
        for case, supply in p["backtest"]["supply_cases"].items():
            for strat in STRATEGIES:
                ev[(case, strat)] = strategy_events(
                    strat, f, commands, season, supply, sc_out, sc_true
                )
        keys: dict[tuple, None] = {}
        for s in ev.values():
            for fid, events in s.items():
                k = run_key(types.loc[f.type[fid]], f.sowing[fid], events)
                keys.setdefault(k, None)
        klist = list(keys)
        chunks = [
            klist[i : i + AQUACROP_CHUNK_SIZE]
            for i in range(0, len(klist), AQUACROP_CHUNK_SIZE)
        ]
        res_chunks = Parallel(n_jobs=-1)(delayed(aquacrop_batch)(c) for c in chunks)
        flat_list = [r for c in res_chunks for r in c]
        err_msgs = [r["error"] for r in flat_list if "error" in r]
        if err_msgs:
            msg = (
                f"backtest {season}: {len(err_msgs)}/{len(flat_list)} AquaCrop runs failed "
                f"(first error: {err_msgs[0]})"
            )
            log.warning(msg)
            print(f"WARNING: {msg}")
        flat = dict(zip(klist, flat_list, strict=True))

        season_results = []
        season_per_field = []
        for (case, strat), s in ev.items():
            rows = []
            for fid, events in s.items():
                k = run_key(types.loc[f.type[fid]], f.sowing[fid], events)
                r = flat[k]
                if "error" in r:
                    continue
                rows.append(
                    {
                        "field_id": fid,
                        "yield_t_ha": r["yield_t_ha"],
                        "potential_t_ha": r["potential_t_ha"],
                        "field_mm": float(sum(mm for _, mm in events)),
                        "turns": len(events),
                    }
                )
            if rows:
                df = (
                    pd.DataFrame(rows)
                    .set_index("field_id")
                    .join(f[["area_ha", "position", "f", "command"]])
                )
            else:
                log.warning(
                    "backtest %d %s/%s: all AquaCrop runs failed; empty result", season, case, strat
                )
                df = pd.DataFrame(
                    columns=[
                        "yield_t_ha",
                        "potential_t_ha",
                        "field_mm",
                        "turns",
                        "area_ha",
                        "position",
                        "f",
                        "command",
                    ],
                    index=pd.Index([], name="field_id"),
                )
            m = metrics(df)
            m.update(
                {
                    "season": season,
                    "case": case,
                    "strategy": strat,
                    "model_unseen": season > last_train,
                    "n_fields": len(df),
                }
            )
            season_results.append(m)
            season_per_field.append(
                df.reset_index().assign(season=season, case=case, strategy=strat)
            )

        res_season_df = pd.DataFrame(season_results)
        fld_season_df = pd.concat(season_per_field, ignore_index=True)
        _write_parquet_atomic(res_season_df, res_file)
        _write_parquet_atomic(fld_season_df, fld_file)
        results_parts.append(res_season_df)
        per_field_parts.append(fld_season_df)
        print(f"backtest {season}: {len(klist)} AquaCrop runs, {time.time() - t0:.0f}s")

    res = pd.concat(results_parts, ignore_index=True)
    res.to_parquet(path("plan", "backtest.parquet"), index=False)
    pd.concat(per_field_parts, ignore_index=True).to_parquet(
        path("plan", "backtest_fields.parquet"), index=False
    )
    summary = {}
    for unseen, label in ((None, "all"), (True, "model_unseen")):
        r = res if unseen is None else res[res.model_unseen]
        g = r.groupby(["case", "strategy"])[
            [
                "production_t",
                "mean_yield_t_ha",
                "worst_ry",
                "p10_ry",
                "tail_head_ratio",
                "outlet_m3",
                "kg_per_m3",
            ]
        ].mean()
        base = g.xs("warabandi", level="strategy").production_t
        g["production_vs_warabandi"] = (
            g.production_t / base.reindex(g.index.get_level_values(0)).to_numpy() - 1
        )
        summary[label] = {f"{c}/{s}": v for (c, s), v in g.round(4).to_dict("index").items()}
    summary["seasons"] = seasons
    summary["seconds"] = round(time.time() - t0)
    REPORTS.mkdir(exist_ok=True)
    (REPORTS / "backtest.json").write_text(json.dumps(summary, indent=1, default=float), encoding="utf-8")
    print(json.dumps(summary["all"], indent=1)[:3000])
