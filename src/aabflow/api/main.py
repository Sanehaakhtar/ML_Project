"""HTTP API for the web app. Read-only over the pipeline outputs, plus live re-planning of one
command at a custom canal supply.

  GET  /api/meta                      season, cases, map extent, overlay dates, totals
  GET  /api/plan?case=&alpha=         per-field plan + per-command summary + warabandi comparison
  GET  /api/commands/{id}?case=&alpha= weekly water vs capacity, and the turn sheet
  POST /api/commands/{id}/replan      re-solve one command at any supply and alpha
  GET  /api/fields/{id}               attributes, NDVI series, plan in every case
  GET  /api/results                   model evaluation, backtest, crop calibration
  /layers/*                           map layers (GeoJSON, image overlays)
  /*                                  the built web app, when present
"""

from __future__ import annotations

import json
import math
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from aabflow.api import workspace
from aabflow.api.common import clean, commands, fields, mtime, parquet, records, season_scores
from aabflow.config import DATA, REPORTS, ROOT, params, path


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Resume queued analysis runs (and mark interrupted ones) when the app starts.
    from aabflow.api.queue import QUEUE

    QUEUE.start()
    try:
        yield
    finally:
        QUEUE.shutdown()


app = FastAPI(title="AabFlow", version="1.0", lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=1000, compresslevel=4)


@app.exception_handler(FileNotFoundError)
async def missing_output(_, exc: FileNotFoundError) -> JSONResponse:
    """A pipeline step has not run yet: say which file is missing instead of a bare 500."""
    raw = str(exc.filename or (exc.args[-1] if exc.args else ""))
    p = Path(raw)
    name = p.name
    if "runs" in p.parts:
        return JSONResponse(status_code=404, content={"detail": f"run file not found: {name}"})
    return JSONResponse(
        status_code=503,
        content={"detail": f"pipeline output missing: {name}. Run the pipeline (see README)."},
    )


def plan_path(case: str, alpha: float, name: str) -> Path:
    cases = params()["backtest"]["supply_cases"]
    if case not in cases or alpha not in params()["backtest"]["alphas"]:
        raise HTTPException(404, f"no plan for case={case} alpha={alpha}")
    return DATA / "plan" / f"{case}_a{round(alpha * 10):d}" / name


def plan_table(case: str, alpha: float, name: str) -> pd.DataFrame:
    return parquet(plan_path(case, alpha, name))


def read_json(p: Path):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


@app.get("/api/meta")
def meta() -> dict:
    p = params()
    f = fields()
    overlays = read_json(DATA / "web" / "overlays.json") or []
    return clean(
        {
            "name": p["area"]["name"],
            "season": p["season"],
            "bbox": p["area"]["bbox"],
            "cases": p["backtest"]["supply_cases"],
            "alphas": p["backtest"]["alphas"],
            "fields": int(len(f)),
            "wheat_fields": int(f.wheat.sum()),
            "area_ha": float(f.area_ha.sum()),
            "wheat_ha": float(f[f.wheat].area_ha.sum()),
            "commands": int(len(commands())),
            "commands_mapped": int((commands().layout_source == "osm").sum()),
            "overlays": overlays,
            "planner": {
                k: p["planner"][k]
                for k in ("water_allowance_l_s_ha", "loss_per_km", "depth_mm", "closure")
            },
            "summary": read_json(DATA / "plan" / "summary.json"),
        }
    )


@app.get("/api/plan")
def plan(case: str = "normal", alpha: float = 0.8) -> dict:
    pf = plan_table(case, alpha, "fields.parquet")
    pc = plan_table(case, alpha, "commands.parquet")
    wb = parquet(path("plan", f"warabandi_{case}.parquet"))
    f = fields()
    out = (
        pf.drop(columns=["turn_days"])
        .join(wb.add_prefix("warabandi_"))
        .join(f[["area_ha", "command", "position"]])
    )
    area = out.area_ha
    totals = {
        "production_t": float((out.pred_yield_t_ha * area).sum()),
        "warabandi_production_t": float((out.warabandi_pred_yield_t_ha * area).sum()),
        "planned_m3": float(pc.planned_m3.sum()),
        "capacity_m3": float(pc.capacity_m3.sum()),
        "worst_ry": float(out.ry.min()) if len(out) else None,
        "fields": int(len(out)),
    }
    by_pos = out.groupby("position").apply(
        lambda g: pd.Series(
            {
                "plan_t_ha": np.average(g.pred_yield_t_ha, weights=g.area_ha),
                "warabandi_t_ha": np.average(g.warabandi_pred_yield_t_ha, weights=g.area_ha),
                "ha": g.area_ha.sum(),
            }
        ),
        include_groups=False,
    )
    wk = (
        plan_table(case, alpha, "weekly.parquet")
        .groupby(["week", "week_start"], as_index=False)[["planned_m3", "capacity_m3"]]
        .sum()
    )
    return {
        "totals": clean(totals),
        "by_position": clean(by_pos.reset_index().to_dict("records")),
        "fields": records(out.reset_index()),
        "commands": records(pc),
        "weekly": records(wk),
    }


@app.get("/api/commands/{command}")
def command_detail(command: str, case: str = "normal", alpha: float = 0.8) -> dict:
    if command not in commands().index:
        raise HTTPException(404, f"unknown command {command}")
    wk = plan_table(case, alpha, "weekly.parquet")
    ts = plan_table(case, alpha, "turns.parquet")
    pc = plan_table(case, alpha, "commands.parquet").set_index("command")
    supply = float(params()["backtest"]["supply_cases"][case])
    cmd_row = commands().loc[command].to_dict() | {"id": command, "supply": supply}
    if "discharge_m3_s" in cmd_row and cmd_row["discharge_m3_s"] is not None:
        base_q = float(cmd_row["discharge_m3_s"])
        eff_q = base_q * supply
        cmd_row["full_discharge_m3_s"] = base_q
        cmd_row["effective_discharge_m3_s"] = eff_q
        cmd_row["discharge_m3_s"] = eff_q
    return {
        "command": clean(cmd_row),
        "solve": clean(pc.loc[command].to_dict()) if command in pc.index else None,
        "weekly": records(wk[wk.command == command]),
        "turns": records(ts[ts.command == command]),
    }


class Replan(BaseModel):
    supply: float = Field(1.0, ge=0.1, le=1.5)
    alpha: float = Field(0.8, ge=0.0, le=1.0)


@app.post("/api/commands/{command}/replan")
def replan(command: str, body: Replan) -> dict:
    from aabflow.plan import solve

    if command not in commands().index:
        raise HTTPException(404, f"unknown command {command}")
    wf, sc, season = season_scores()
    g = wf[wf.command == command]
    if g.empty:
        raise HTTPException(422, f"{command} has no wheat fields to plan")
    cp = solve.solve_command(
        command, g, float(commands().area_ha[command]), sc, body.supply, season, body.alpha
    )
    rows = []
    for fid, k in cp.choice.items():
        t = sc.field_type[fid]
        rows.append(
            {
                "field_id": fid,
                "turns": len(sc.days[t][k]),
                "pred_yield_t_ha": sc.yield_t_ha[t][k],
                "ry": sc.ry[t][k],
            }
        )
    return clean(
        {
            "status": cp.status,
            "worst_ry": cp.worst_ry,
            "production_t": cp.production_t,
            "planned_m3": cp.weekly_m3.sum(),
            "capacity_m3": cp.capacity_m3.sum(),
            "weekly_m3": cp.weekly_m3,
            "capacity_weekly_m3": cp.capacity_m3,
            "fields": rows,
        }
    )


@lru_cache(maxsize=2)
def _ndvi_index(p_str: str, _m: int, dropna: bool):
    df = pd.read_parquet(p_str, columns=["field_id", "date", "ndvi"])
    if dropna:
        df = df.dropna(subset=["date", "ndvi"])
    df = df.sort_values(["field_id", "date"], kind="mergesort")
    fids = df["field_id"].astype(str).to_numpy()
    raw_dates = pd.to_datetime(df["date"])
    codes, uniques = pd.factorize(raw_dates, sort=False)
    iso_uniques = np.array([pd.Timestamp(d).isoformat() for d in uniques], dtype=object)
    dates = iso_uniques[codes]
    vals = df["ndvi"].to_numpy(dtype=np.float64)
    if len(fids) == 0:
        return {}, dates, vals
    change = np.flatnonzero(fids[1:] != fids[:-1]) + 1
    starts = np.concatenate(([0], change))
    ends = np.concatenate((change, [len(fids)]))
    idx = {fids[s]: (int(s), int(e)) for s, e in zip(starts, ends, strict=True)}
    return idx, dates, vals


def _ndvi_series(p: Path, field_id: str, *, dropna: bool) -> list[dict]:
    idx, dates, vals = _ndvi_index(str(p), mtime(p), dropna)
    span = idx.get(field_id)
    if span is None:
        return []
    s, e = span
    out = []
    for i in range(s, e):
        v = float(vals[i])
        out.append({"date": str(dates[i]), "ndvi": v if math.isfinite(v) else None})
    return out


@app.get("/api/fields/{field_id}")
def field_detail(field_id: str, ndvi_only: bool = False) -> dict:
    f = fields()
    if field_id not in f.index:
        raise HTTPException(404, f"unknown field {field_id}")
    obs = _ndvi_series(path("fields", "ndvi_obs.parquet"), field_id, dropna=False)
    curve = _ndvi_series(path("fields", "ndvi_curve.parquet"), field_id, dropna=True)
    plans, warabandi = {}, {}
    if not ndvi_only:
        for case in params()["backtest"]["supply_cases"]:
            wb = path("plan", f"warabandi_{case}.parquet")
            if wb.exists() and field_id in (w := parquet(wb)).index:
                warabandi[case] = clean(w.loc[field_id].to_dict())
            for alpha in params()["backtest"]["alphas"]:
                if not plan_path(case, alpha, "fields.parquet").exists():
                    continue  # that scenario is not planned (yet); the others still are
                pf = plan_table(case, alpha, "fields.parquet")
                if field_id in pf.index:
                    plans[f"{case}/{alpha:g}"] = clean(
                        pf.loc[field_id].drop("turn_days").to_dict()
                    )
    return {
        "field": clean(f.loc[field_id].to_dict() | {"field_id": field_id}),
        "ndvi_obs": obs,
        "ndvi_curve": curve,
        "plans": plans,
        "warabandi": warabandi,
    }


@app.get("/api/results")
def results() -> dict:
    model = read_json(REPORTS / "model.json")
    if model:
        model.pop("shap_dependence", None)
    bt = DATA / "plan" / "backtest.parquet"
    return clean(
        {
            "model": model,
            "backtest": read_json(REPORTS / "backtest.json"),
            "backtest_seasons": records(pd.read_parquet(bt)) if bt.exists() else None,
            "calibration": read_json(path("crop", "calibration.json")),
            "fields_eval": read_json(REPORTS / "fields.json"),
            "regret": read_json(REPORTS / "regret.json"),
        }
    )


@app.get("/api/results/shap")
def shap_dependence() -> dict:
    model = read_json(REPORTS / "model.json") or {}
    return clean(model.get("shap_dependence", {}))


app.include_router(workspace.router)


@app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "DELETE"])
def not_found(rest: str):
    return JSONResponse({"detail": f"unknown API path /api/{rest}"}, status_code=404)


class _CachedStaticFiles(StaticFiles):
    async def get_response(self, path: str, scope):
        resp = await super().get_response(path, scope)
        if resp.status_code == 200:
            resp.headers.setdefault("Cache-Control", "public, max-age=3600")
        return resp


if (DATA / "web").exists():
    app.mount("/layers", _CachedStaticFiles(directory=DATA / "web"), name="layers")
if (ROOT / "web" / "dist").exists():
    app.mount("/", StaticFiles(directory=ROOT / "web" / "dist", html=True), name="web")
