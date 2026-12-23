import numpy as np
import pandas as pd

from aabflow.config import params
from aabflow.plan import options


def test_table_covers_every_count_per_block():
    tab = options.table()
    nb = len(params()["sim"]["blocks_dap"]) - 1
    k = params()["planner"]["max_per_block"]
    assert tab.shape == ((k + 1) ** nb, nb)
    assert len({tuple(r) for r in tab}) == len(tab)


def test_no_turn_falls_in_the_canal_closure():
    sow = pd.Timestamp("2024-11-20")
    c0, c1 = options.closure(2024)
    for counts in options.table():
        days = options.event_days(sow, counts)
        if days is None:
            continue
        for d in days:
            date = sow + pd.Timedelta(days=d)
            assert not (c0 <= date <= c1)


def test_turns_stay_inside_their_block_and_count_matches():
    blocks = params()["sim"]["blocks_dap"]
    sow = pd.Timestamp("2024-11-10")
    counts = np.array([1, 2, 0, 3, 1])  # block 3 is mostly closure, so it gets none
    days = options.event_days(sow, counts)
    assert days is not None and len(days) == counts.sum()
    per_block = np.histogram(days, bins=blocks)[0]
    assert (per_block == counts).all()


def test_open_days_reflect_closure():
    od = options.open_days(2024)
    assert od.max() == 7
    assert od.min() == 0  # at least one full week shut
    c0, c1 = options.closure(2024)
    assert 7 * options.N_WEEKS - od.sum() == (c1 - c0).days + 1


def test_an_option_that_cannot_fit_the_open_days_is_refused():
    # Sown 10 Nov, days 56-84 fall in 5 Jan - 2 Feb; only 21 Jan - 2 Feb is open: 13 days, too few for 3 turns.
    assert options.event_days(pd.Timestamp("2024-11-10"), np.array([0, 0, 3, 0, 0])) is None
