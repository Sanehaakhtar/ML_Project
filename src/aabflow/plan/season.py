"""Plan the current season for the app: every supply case x fairness setting.

Writes data/plan/<case>_a<alpha x 10>/{fields,commands,weekly,turns}.parquet,
data/plan/warabandi_<case>.parquet (model-predicted yields under today's rotation, for
comparison on the Plan screen), and data/plan/type_response.parquet (compact per-type
response curves + field-to-type mapping for instant API field response queries).
"""

from __future__ import annotations

import json

import pandas as pd

from aabflow.config import params, path
from aabflow.plan import backtest, run, score


def plan_dir(case: str, alpha: float):
    return path("plan", f"{case}_a{round(alpha * 10):d}", "x").parent


def warabandi_prediction(
    wf: pd.DataFrame, sc: score.Scores, season: int, supply: float
) -> pd.DataFrame:
    """Model-predicted yield of each field under weekly warabandi turns (outlook mean)."""
    p = params()["planner"]
    f = backtest.season_fields(wf, sc, season)
    mm_week = backtest.weekly_outlet_mm(season, supply)
    rows = []
    for fid, r in f.iterrows():
        ev = backtest.rotation_events(r.sowing, season, mm_week, float(r.f), pooled=False)
        ty = sc.types.loc[r.type]
        for y in score.outlook_years(season):
            rows.append(
                {
                    "field_id": fid,
                    "year": y,
                    "weather_point": ty.weather_point,
                    "sowing": r.sowing.replace(year=r.sowing.year + (y - season)),
                    "events": json.dumps(ev),
                    "sand": ty.sand,
                    "clay": ty.clay,
                    "soc": ty.soc,
                    "efficiency": p["application_efficiency"],
                    "moisture_pct": p["initial_moisture_pct"],
                    "field_mm": sum(mm for _, mm in ev),
                }
            )
    df = pd.DataFrame(rows)
    df["pred"] = score.predict_rows(df, target_season=season)
    out = df.groupby("field_id").agg(
        pred_yield_t_ha=("pred", "mean"), field_mm=("field_mm", "first")
    )
    out["outlet_m3"] = out.field_mm * wf.area_ha.reindex(out.index) * 10 / f.f.reindex(out.index)
    return out


def plan_current() -> None:
    p = params()
    season = pd.Timestamp(p["season"]["start"]).year
    fields = pd.read_parquet(path("fields", "fields.parquet"))
    commands = pd.read_parquet(path("fields", "commands.parquet"))
    wf = run.wheat_fields(fields)
    sc = score.score(wf, season)
    score.save_type_response(sc, path("plan", "type_response.parquet"))
    kept = [len(r) for r in sc.ry]
    print(
        f"plan: {len(wf)} wheat fields in {len(sc.types)} types; options kept per type {min(kept)}..{max(kept)}"
    )
    summary = []
    for case, supply in p["backtest"]["supply_cases"].items():
        wb = warabandi_prediction(wf, sc, season, supply)
        wb.to_parquet(path("plan", f"warabandi_{case}.parquet"))
        for alpha in p["backtest"]["alphas"]:
            sp = run.plan_season(fields, commands, season, supply, alpha, sc=sc)
            d = plan_dir(case, alpha)
            sp.fields.to_parquet(d / "fields.parquet")
            sp.commands.to_parquet(d / "commands.parquet", index=False)
            sp.weekly.to_parquet(d / "weekly.parquet", index=False)
            run.turn_sheet(fields, commands, sp, season, supply).to_parquet(
                d / "turns.parquet", index=False
            )
            prod = float((sp.fields.pred_yield_t_ha * wf.area_ha.reindex(sp.fields.index)).sum())
            wprod = float((wb.pred_yield_t_ha * wf.area_ha.reindex(wb.index)).sum())
            summary.append(
                {
                    "case": case,
                    "supply": supply,
                    "alpha": alpha,
                    "production_t": prod,
                    "warabandi_production_t": wprod,
                    "worst_ry": float(sp.fields.ry.min()),
                    "planned_m3": float(sp.commands.planned_m3.sum()),
                    "capacity_m3": float(sp.commands.capacity_m3.sum()),
                    "optimal_share": float((sp.commands.status == "OPTIMAL").mean()),
                    "max_gap": float(sp.commands.gap.max()),
                }
            )
            print(
                f"plan {case} a={alpha}: {prod:,.0f} t vs warabandi {wprod:,.0f} t; "
                f"worst RY {summary[-1]['worst_ry']:.2f}; optimal {summary[-1]['optimal_share']:.0%}"
            )
    (path("plan", "summary.json")).write_text(
        json.dumps({"season": season, "plans": summary}, indent=1)
    , encoding="utf-8")
