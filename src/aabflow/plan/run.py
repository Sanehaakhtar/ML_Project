"""Plan one season for every command, and write the turn sheets.

`plan_season` scores the options once, then solves the commands in parallel using a
ThreadPoolExecutor (HiGHS releases the GIL, so threads scale cleanly with zero process
startup overhead or shared-memory leaks). The weekly turn sheet gives each wheat field its
turn head to tail: the whole outlet flow goes to one field at a time, for as long as its
turn needs, as in warabandi.
"""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass

import numpy as np
import pandas as pd

from aabflow.config import params
from aabflow.plan import options, score, solve


@dataclass
class SeasonPlan:
    fields: pd.DataFrame  # per wheat field: option, turns, predicted yield, interval, ry
    commands: pd.DataFrame  # per command: status, worst ry, production, water
    weekly: pd.DataFrame  # per command and week: planned m3, capacity m3


def wheat_fields(fields: pd.DataFrame) -> pd.DataFrame:
    f = fields[fields.wheat & fields.sowing_date.notna()].copy()
    return f.set_index("field_id") if "field_id" in f.columns else f


def plan_season(
    fields: pd.DataFrame,
    commands: pd.DataFrame,
    season: int,
    supply: float,
    alpha: float,
    sc: score.Scores | None = None,
    limits: dict | None = None,
    progress=None,
) -> SeasonPlan:
    """limits: overrides of the planner's solver settings (the backtest uses a faster profile).
    progress: called with (watercourses solved, total) as each one finishes."""
    wf = wheat_fields(fields)
    sc = sc or score.score(wf, season)
    area = commands.set_index("command").area_ha
    groups = [(c, g, float(area[c])) for c, g in wf.groupby("command")]
    workers = max(1, int((limits or {}).get("workers_per_solve", params()["planner"]["workers_per_solve"])))
    cpus = os.cpu_count() or 1
    n_jobs = max(1, min(len(groups), cpus // workers)) if groups else 1

    plans: list[solve.CommandPlan] = []
    if n_jobs <= 1 or len(groups) <= 1:
        for c, g, cmd_area in groups:
            plans.append(solve.solve_command(c, g, cmd_area, sc, supply, season, alpha, limits))
            if progress:
                progress(len(plans), len(groups))
    else:
        with ThreadPoolExecutor(max_workers=n_jobs) as ex:
            futs = [
                ex.submit(solve.solve_command, c, g, cmd_area, sc, supply, season, alpha, limits)
                for c, g, cmd_area in groups
            ]
            for fut in as_completed(futs):
                plans.append(fut.result())
                if progress:
                    progress(len(plans), len(groups))

    plans.sort(key=lambda cp: cp.command)
    rows, cmd_rows, wk_rows = [], [], []
    for cp in plans:
        g = wf.loc[cp.choice.index]
        f = solve.conveyance(g.distance_m.to_numpy())
        vol = solve.turn_volume(g.area_ha.to_numpy(), f)
        for (fid, k), v, fi in zip(cp.choice.items(), vol, f, strict=True):
            t = sc.field_type[fid]
            days = sc.days[t][k]
            sow = pd.Timestamp(sc.types.sowing[t])
            rows.append(
                {
                    "field_id": fid,
                    "type": int(t),
                    "option": int(sc.option_ids[t][k]),
                    "turns": len(days),
                    "turn_days": days,
                    "turn_dates": [(sow + pd.Timedelta(days=d)).strftime("%Y-%m-%d") for d in days],
                    "pred_yield_t_ha": float(sc.yield_t_ha[t][k]),
                    "pred_lo": float(sc.yield_t_ha[t][k] - sc.half_width),
                    "pred_hi": float(sc.yield_t_ha[t][k] + sc.half_width),
                    "best_yield_t_ha": float(sc.yield_t_ha[t].max()),
                    "ry": float(sc.ry[t][k]),
                    "conveyance": float(fi),
                    "outlet_m3": float(v * len(days)),
                    "field_mm": float(params()["planner"]["depth_mm"] * len(days)),
                }
            )
        cmd_rows.append(
            {
                "command": cp.command,
                "status": cp.status,
                "gap": cp.gap,
                "worst_ry": cp.worst_ry,
                "production_t": cp.production_t,
                "planned_m3": float(cp.weekly_m3.sum()),
                "capacity_m3": float(cp.capacity_m3.sum()),
            }
        )
        w0 = options.week0(season)
        for w in range(options.N_WEEKS):
            wk_rows.append(
                {
                    "command": cp.command,
                    "week": w,
                    "week_start": w0 + pd.Timedelta(weeks=w),
                    "planned_m3": float(cp.weekly_m3[w]),
                    "capacity_m3": float(cp.capacity_m3[w]),
                }
            )
    out = pd.DataFrame(rows).set_index("field_id")
    return SeasonPlan(out, pd.DataFrame(cmd_rows), pd.DataFrame(wk_rows))


def turn_sheet(
    fields: pd.DataFrame, commands: pd.DataFrame, plan: SeasonPlan, season: int, supply: float
) -> pd.DataFrame:
    """One row per turn: command, week, field, start, end, minutes, outlet m3."""
    p = params()["planner"]
    wf = wheat_fields(fields).join(plan.fields[["turn_dates", "conveyance"]], how="inner")
    q_all = commands.set_index("command").area_ha * p["water_allowance_l_s_ha"] / 1000.0 * supply
    w0 = options.week0(season)
    hh, mm = map(int, p["turn_start"].split(":"))
    rows = []
    for fid, r in wf.iterrows():
        vol = solve.turn_volume(np.array([r.area_ha]), np.array([r.conveyance]))[0]
        for d in r.turn_dates:
            week = (pd.Timestamp(d) - w0).days // 7
            rows.append(
                {
                    "command": r.command,
                    "week": week,
                    "field_id": fid,
                    "turn_order": int(r.turn_order),
                    "outlet_m3": vol,
                    "minutes": vol / q_all[r.command] / 60.0,
                    "area_ha": r.area_ha,
                    "position": r.position,
                }
            )
    ts = pd.DataFrame(rows).sort_values(["command", "week", "turn_order"])
    ts["week_start"] = (
        w0 + pd.to_timedelta(ts.week * 7, unit="D") + pd.Timedelta(hours=hh, minutes=mm)
    )
    # The week's first turns start when the canal reopens if it was shut at the start of the week.
    c0, c1 = options.closure(season)
    reopen = c1 + pd.Timedelta(days=1, hours=hh, minutes=mm)
    ts["week_start"] = ts.week_start.where(
        ~((ts.week_start >= c0) & (ts.week_start < reopen)), reopen
    )
    offset = ts.groupby(["command", "week"]).minutes.cumsum() - ts.minutes
    ts["start"] = ts.week_start + pd.to_timedelta(offset, unit="min")
    ts["end"] = ts.start + pd.to_timedelta(ts.minutes, unit="min")
    return ts.drop(columns="week_start").reset_index(drop=True)
