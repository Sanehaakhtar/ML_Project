"""Run the training-data design through AquaCrop on every CPU core.

Shards of `sim.shard_size` runs are written to data/sim/shards/ as they finish, so an
interrupted run resumes where it stopped. The final table is data/sim/runs.parquet.
"""

from __future__ import annotations

import json
import os
import time

import pandas as pd
from joblib import Parallel, delayed

from aabflow.config import params, path
from aabflow.crop.aquacrop import Season, run
from aabflow.crop.design import sample


def season_row(s: Season) -> dict:
    return {
        "weather_point": s.weather_point,
        "season": s.sowing.year,
        "sowing": pd.Timestamp(s.sowing),
        "sand": s.sand,
        "clay": s.clay,
        "soc": s.soc,
        "moisture_pct": s.moisture_pct,
        "efficiency": s.efficiency,
        "events": json.dumps(s.events),
        "n_events": len(s.events),
        "gross_mm": float(sum(mm for _, mm in s.events)),
    }


def run_shard(seasons: list[Season], out) -> int:
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    rows = []
    for s in seasons:
        row = season_row(s)
        try:
            row.update(run(s))
            row["ok"] = True
        except Exception as e:  # recorded, never silently dropped
            row.update({"ok": False, "error": str(e)[:200]})
        rows.append(row)
    pd.DataFrame(rows).to_parquet(out, index=False)
    return len(rows)


def simulate(n: int | None = None) -> None:
    p = params()["sim"]
    n = n or p["n_runs"]
    seasons = sample(n)
    shard_dir = path("sim", "shards", "x").parent
    size = p["shard_size"]
    todo = []
    for i in range(0, n, size):
        out = shard_dir / f"shard_{i // size:05d}.parquet"
        if not out.exists():
            todo.append((seasons[i : i + size], out))
    t0 = time.time()
    print(f"simulate: {n} runs, {len(todo)} shards to do on {os.cpu_count()} cores")
    Parallel(n_jobs=-1, verbose=5)(delayed(run_shard)(chunk, out) for chunk, out in todo)
    files = sorted(shard_dir.glob("shard_*.parquet"))[: -(-n // size)]
    df = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
    df.to_parquet(path("sim", "runs.parquet"), index=False)
    ok = df.ok.mean()
    print(f"simulate: {len(df)} rows, {ok:.1%} ok, {time.time() - t0:.0f}s")
