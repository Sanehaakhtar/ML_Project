"""Irrigation options for one wheat field.

An option is a count of full turns (0..max_per_block) in each growth block of
`sim.blocks_dap`. Turns inside a block are spread evenly over the days the canal runs.
The same block structure generated the training data, so every option is inside the
range the yield model has seen.
"""

from __future__ import annotations

import itertools
from functools import cache

import numpy as np
import pandas as pd

from aabflow.config import params

N_WEEKS = 36  # Oct .. early Jun


@cache
def table() -> np.ndarray:
    nb = len(params()["sim"]["blocks_dap"]) - 1
    k = params()["planner"]["max_per_block"]
    return np.array(list(itertools.product(range(k + 1), repeat=nb)), dtype=np.int8)


def closure(season: int) -> tuple[pd.Timestamp, pd.Timestamp]:
    a, b = params()["planner"]["closure"]
    start = pd.Timestamp(f"{season}-{a}")
    end = pd.Timestamp(f"{season + (1 if b < a else 0)}-{b}")
    return start, end  # inclusive


def week0(season: int) -> pd.Timestamp:
    d = pd.Timestamp(season, 10, 1)
    return d - pd.Timedelta(days=d.weekday())


def open_days(season: int) -> np.ndarray:
    """Days per planning week on which the canal runs."""
    c0, c1 = closure(season)
    days = week0(season) + pd.to_timedelta(np.arange(N_WEEKS * 7), unit="D")
    run = ~((days >= c0) & (days <= c1))
    return run.reshape(N_WEEKS, 7).sum(axis=1)


def event_days(sowing: pd.Timestamp, counts: np.ndarray) -> list[int] | None:
    """Days after sowing of each turn, or None if the option cannot be placed."""
    blocks = params()["sim"]["blocks_dap"]
    c0, c1 = closure(sowing.year if sowing.month >= 8 else sowing.year - 1)
    out: list[int] = []
    for b, k in enumerate(counts):
        if k == 0:
            continue
        lo, hi = blocks[b], blocks[b + 1]
        dap = np.arange(lo, hi)
        dates = sowing + pd.to_timedelta(dap, unit="D")
        cand = dap[~((dates >= c0) & (dates <= c1))]
        if len(cand) < 7 * (k - 1) + 1:
            return None
        idx = np.floor((np.arange(k) + 0.5) * len(cand) / k).astype(int)
        out.extend(int(cand[i]) for i in idx)
    return out


def week_counts(sowing: pd.Timestamp, days: list[int]) -> np.ndarray:
    season = sowing.year if sowing.month >= 8 else sowing.year - 1
    w = np.zeros(N_WEEKS, dtype=np.int8)
    for d in days:
        k = (sowing + pd.Timedelta(days=d) - week0(season)).days // 7
        if 0 <= k < N_WEEKS:
            w[k] += 1
    return w
