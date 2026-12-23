import json

import numpy as np
import pandas as pd

from aabflow.plan import backtest, options, score, solve
from aabflow.plan.score import Scores, pareto, top_per_turns


def toy_scores(season: int) -> Scores:
    # One field type, four options: none, one early turn, one late turn, both.
    w = np.zeros((4, options.N_WEEKS), dtype=np.int8)
    w[1, 12] = 1
    w[2, 20] = 1
    w[3, 12] = w[3, 20] = 1
    y = np.array([2.0, 3.0, 2.6, 3.6])
    types = pd.DataFrame(
        {
            "weather_point": ["aoi"],
            "sowing": [pd.Timestamp(season, 11, 20)],
            "sand": [40.0],
            "clay": [22.0],
            "soc": [0.6],
        }
    )
    ft = pd.Series(0, index=[f"F{i}" for i in range(6)])
    return Scores(
        types, ft, [y], [y / y.max()], [w], [np.arange(4)], [[[], [30], [90], [30, 90]]], 0.3
    )


def toy_fields() -> pd.DataFrame:
    return pd.DataFrame(
        {"area_ha": [1.0] * 6, "distance_m": [100, 400, 800, 1200, 1600, 2000]},
        index=[f"F{i}" for i in range(6)],
    )


def test_capacity_is_respected_every_week():
    season = 2024
    sc, f = toy_scores(season), toy_fields()
    for supply in (2.0, 4.0, 8.0):
        cp = solve.solve_command("c", f, 6.0, sc, supply, season, alpha=0.0)
        assert (cp.weekly_m3 <= cp.capacity_m3 + 1e-6).all()


def test_more_water_never_lowers_production():
    season = 2024
    sc, f = toy_scores(season), toy_fields()
    prod = [
        solve.solve_command("c", f, 6.0, sc, s, season, alpha=0.0).production_t
        for s in (1.0, 3.0, 6.0, 12.0)
    ]
    assert all(b >= a - 1e-9 for a, b in zip(prod, prod[1:], strict=False))


def test_fair_share_lifts_the_worst_field():
    season = 2024
    sc, f = toy_scores(season), toy_fields()
    free = solve.solve_command("c", f, 6.0, sc, 3.0, season, alpha=0.0)
    fair = solve.solve_command("c", f, 6.0, sc, 3.0, season, alpha=1.0)
    assert fair.worst_ry >= free.worst_ry
    assert fair.production_t <= free.production_t + 1e-9


def test_pareto_drops_dominated_options():
    w = np.array([[0, 0], [1, 0], [1, 1], [2, 1]])
    y = np.array([1.0, 2.0, 1.5, 2.5])
    keep = pareto(w, y)
    assert keep.tolist() == [True, True, False, True]


def test_top_per_turns_keeps_the_best_timings_for_each_turn_count():
    turns = np.array([0, 1, 1, 1, 2, 2])
    y = np.array([1.0, 2.0, 2.4, 1.8, 3.0, 2.9])
    keep = top_per_turns(turns, y, 2)
    assert keep.tolist() == [True, True, True, False, True, True]


def test_greedy_start_fits_every_week():
    season = 2024
    sc, f = toy_scores(season), toy_fields()
    types = sc.field_type.loc[f.index].to_numpy()
    vol = solve.turn_volume(f.area_ha.to_numpy(), np.ones(len(f)))
    use = [np.ceil(sc.weeks[t] * vol[i]).astype(np.int64) for i, t in enumerate(types)]
    for supply in (1.0, 3.0, 8.0, 50.0):
        cap = np.floor(solve.capacity(6.0, 6.0, supply, season)).astype(np.int64)
        choice = solve.greedy(types, sc, use, cap)
        used = np.sum([use[i][choice[i]] for i in range(len(types))], axis=0)
        assert (used <= cap).all()
    # With water to spare (50x the allowance), every field gets its best option.
    assert (choice == 3).all()


def test_a_time_out_keeps_a_feasible_schedule():
    season = 2024
    sc, f = toy_scores(season), toy_fields()
    cp = solve.solve_command(
        "c",
        f,
        6.0,
        sc,
        3.0,
        season,
        alpha=0.8,
        limits={"time_limit_s": 0.0, "time_per_field_s": 0.0},
    )
    assert cp.status in ("OPTIMAL", "FEASIBLE", "TIME_LIMIT")
    assert (cp.weekly_m3 <= cp.capacity_m3 + 1e-6).all()


def test_improve_spends_spare_water_without_breaking_a_rule():
    season = 2024
    sc, f = toy_scores(season), toy_fields()
    types = sc.field_type.loc[f.index].to_numpy()
    area = f.area_ha.to_numpy()
    vol = solve.turn_volume(area, np.ones(len(f)))
    use = [np.ceil(sc.weeks[t] * vol[i]).astype(np.int64) for i, t in enumerate(types)]
    prod = lambda c: sum(area[i] * sc.yield_t_ha[t][c[i]] for i, t in enumerate(types))  # noqa: E731
    for supply in (1.0, 3.0, 8.0):
        cap = np.floor(solve.capacity(6.0, 6.0, supply, season)).astype(np.int64)
        start = np.zeros(len(types), dtype=int)  # everyone on the no-turn option
        floor = int(min(round(sc.ry[t][0] * solve.SCALE_RY) for t in types))
        out = solve.improve(types, sc, use, cap, area, start, floor)
        used = np.sum([use[i][out[i]] for i in range(len(types))], axis=0)
        assert (used <= cap).all()
        assert prod(out) >= prod(start)
        assert all(round(sc.ry[t][out[i]] * solve.SCALE_RY) >= floor for i, t in enumerate(types))
    # With water to spare every field moves to its best option.
    cap = np.floor(solve.capacity(6.0, 6.0, 50.0, season)).astype(np.int64)
    assert (solve.improve(types, sc, use, cap, area, np.zeros(len(types), dtype=int)) == 3).all()


def test_lp_bound_sits_above_every_feasible_schedule():
    season = 2024
    sc, f = toy_scores(season), toy_fields()
    types = sc.field_type.loc[f.index].to_numpy()
    area = f.area_ha.to_numpy()
    vol = solve.turn_volume(area, solve.conveyance(f.distance_m.to_numpy()))
    use = [np.ceil(sc.weeks[t] * vol[i]).astype(np.int64) for i, t in enumerate(types)]
    for supply in (1.0, 3.0, 8.0):
        cp = solve.solve_command("c", f, 6.0, sc, supply, season, alpha=0.0)
        cap = np.floor(cp.capacity_m3).astype(np.int64)
        bound = solve.lp_bound(types, sc, use, cap, area)
        assert bound >= cp.production_t * 1000 - 1e-6
        # Never above every field on its best option.
        assert (
            bound
            <= sum(area[i] * sc.yield_t_ha[t].max() for i, t in enumerate(types)) * 1000 + 1e-6
        )
        assert 0 <= cp.gap < 0.5


def test_stage1_finds_exact_z_star_and_beats_greedy():
    # Two fields, two full 7-day open weeks (8 and 20), each week fits only ONE field.
    # Field A (type 0): opt0=none(ry=0.4), opt1=wk8(ry=0.85), opt2=wk20(ry=0.80)
    # Field B (type 1): opt0=none(ry=0.4), opt1=wk8(ry=0.85)  [ONLY wk8 lifts B!]
    # Greedy lifts Field A first onto wk8 (its highest 1-turn yield), starving Field B (ry=0.4).
    # Exact Stage 1 MUST assign A->wk20 and B->wk8, lifting z* from 400 to 800.
    season = 2024
    w0 = np.zeros((4, options.N_WEEKS), dtype=np.int8)
    w0[1, 8] = 1
    w0[2, 20] = 1
    w0[3, 8] = w0[3, 20] = 1
    y0 = np.array([1.6, 3.4, 3.2, 4.0])  # ry: [0.40, 0.85, 0.80, 1.00]

    w1 = np.zeros((3, options.N_WEEKS), dtype=np.int8)
    w1[1, 8] = 1
    w1[2, 8] = 2
    y1 = np.array([1.6, 3.4, 4.0])  # ry: [0.40, 0.85, 1.00]

    types = pd.DataFrame(
        {
            "weather_point": ["aoi", "aoi"],
            "sowing": [pd.Timestamp(season, 11, 20)] * 2,
            "sand": [40.0, 40.0],
            "clay": [22.0, 22.0],
            "soc": [0.6, 0.6],
        }
    )
    ft = pd.Series([0, 1], index=["FA", "FB"])
    sc = Scores(
        types,
        ft,
        [y0, y1],
        [y0 / y0.max(), y1 / y1.max()],
        [w0, w1],
        [np.arange(4), np.arange(3)],
        [[[], [30], [90], [30, 90]], [[], [30], [30, 31]]],
        0.2,
    )
    fields = pd.DataFrame({"area_ha": [1.0, 1.0], "distance_m": [0.0, 0.0]}, index=["FA", "FB"])
    # Pick supply so weekly capacity fits 1 turn (650 m3) but not 2 turns (1300 m3):
    # At command_area=2, wheat_ha=2, 7 open days: cap = 0.21*2/1000 * supply * 7 * 86400 = 254.016 * supply
    # supply = 3.0 -> cap = 762 m3 (fits 1 turn of 650 m3, not 2 turns of 1300 m3).
    supply = 3.0
    ts = sc.field_type.loc[fields.index].to_numpy()
    vol = solve.turn_volume(fields.area_ha.to_numpy(), solve.conveyance(fields.distance_m.to_numpy()))
    use = [np.ceil(sc.weeks[t] * vol[i]).astype(np.int64) for i, t in enumerate(ts)]
    cap_i = np.floor(solve.capacity(2.0, 2.0, supply, season)).astype(np.int64)
    ry_s = [np.round(sc.ry[t] * solve.SCALE_RY).astype(np.int64) for t in ts]

    gr = solve.greedy(ts, sc, use, cap_i)
    z_greedy = min(int(ry_s[i][gr[i]]) for i in range(2))
    assert z_greedy == 400  # greedy gets trapped

    zstar, s1_choice = solve._solve_stage1(ts, sc, use, cap_i, ry_s, gr, budget_s=2.0)
    assert zstar == 800  # exact optimum: FA->opt2 (ry=0.80), FB->opt1 (ry=0.85)
    assert s1_choice.tolist() == [2, 1]

    cp = solve.solve_command("c", fields, 2.0, sc, supply, season, alpha=1.0)
    assert cp.status == "OPTIMAL"
    assert cp.worst_ry >= 0.80 - 1e-9
    assert (cp.weekly_m3 <= cp.capacity_m3 + 1e-6).all()


def test_stage2_optimal_determinism_and_fairness():
    season = 2024
    rng = np.random.default_rng(7)
    n_fields = 24
    # Build 3 field types with 12 options each spanning multiple open weeks.
    open_wks = [w for w, d in enumerate(options.open_days(season)) if d == 7][4:16]
    types_df = pd.DataFrame(
        {
            "weather_point": ["aoi"] * 3,
            "sowing": [pd.Timestamp(season, 11, 15 + 5 * k) for k in range(3)],
            "sand": [35.0, 45.0, 55.0],
            "clay": [25.0, 20.0, 15.0],
            "soc": [0.7, 0.5, 0.4],
        }
    )
    y_list, ry_list, w_list, oid_list, days_list = [], [], [], [], []
    for t in range(3):
        ws = np.zeros((12, options.N_WEEKS), dtype=np.int8)
        ys = np.empty(12, dtype=float)
        ds = [[]]
        ys[0] = 1.8 + 0.1 * t
        for k in range(1, 12):
            n_turns = 1 + (k - 1) // 3
            chosen_wks = rng.choice(open_wks, size=n_turns, replace=False)
            for wk in chosen_wks:
                ws[k, wk] = 1
            ys[k] = ys[0] + 0.7 * n_turns - 0.06 * (n_turns**2) + rng.uniform(0.0, 0.2)
            ds.append([int(wk * 7) for wk in sorted(chosen_wks)])
        y_list.append(ys)
        ry_list.append(ys / ys.max())
        w_list.append(ws)
        oid_list.append(np.arange(12))
        days_list.append(ds)

    fids = [f"F{i:02d}" for i in range(n_fields)]
    ft = pd.Series([i % 3 for i in range(n_fields)], index=fids)
    sc = Scores(types_df, ft, y_list, ry_list, w_list, oid_list, days_list, 0.25)
    fields = pd.DataFrame(
        {
            "area_ha": rng.uniform(0.5, 2.0, size=n_fields),
            "distance_m": np.linspace(100.0, 2500.0, n_fields),
        },
        index=fids,
    )
    cmd_area = float(fields.area_ha.sum())

    for alpha in (0.0, 0.5, 0.8, 1.0):
        cp1 = solve.solve_command("c", fields, cmd_area, sc, 2.5, season, alpha=alpha)
        cp2 = solve.solve_command("c", fields, cmd_area, sc, 2.5, season, alpha=alpha)
        # Optimal status and tight gap
        assert cp1.status == "OPTIMAL"
        assert cp1.gap <= 0.005 + 1e-9
        # Hard weekly capacity constraint
        assert (cp1.weekly_m3 <= cp1.capacity_m3 + 1e-6).all()
        # 100% deterministic across repeated calls
        assert cp1.choice.equals(cp2.choice)
        assert cp1.status == cp2.status
        assert cp1.production_t == cp2.production_t
        assert cp1.worst_ry == cp2.worst_ry
        assert cp1.gap == cp2.gap


def test_equal_depth_conserves_outlet_water_with_harmonic_mean():
    season = 2024
    # Two commands with strong head-to-tail conveyance contrast (where arithmetic mean violates
    # water conservation, while harmonic mean conserves outlet water).
    rows = []
    for cmd_i, cmd in enumerate(["C1", "C2"]):
        for j, dist in enumerate([50.0, 300.0, 1200.0, 2500.0, 4000.0]):
            rows.append(
                {
                    "field_id": f"{cmd}_F{j}",
                    "command": cmd,
                    "area_ha": 0.8 + 0.4 * ((j + cmd_i) % 3),
                    "distance_m": dist,
                    "sowing": pd.Timestamp(season, 11, 18),
                }
            )
    f = pd.DataFrame(rows).set_index("field_id")
    f["f"] = solve.conveyance(f.distance_m.to_numpy())

    harm = backtest.equal_depth_factor(f)
    arith = f.groupby("command").apply(
        lambda g: float(np.average(g.f, weights=g.area_ha)), include_groups=False
    )
    # Harmonic mean is strictly below arithmetic mean whenever conveyance varies across fields.
    assert (harm < arith - 1e-4).all()
    # Exact water-conservation identity: sum_i (A_i * harm / f_i) == sum_i A_i.
    for cmd, g in f.groupby("command"):
        lhs = float((g.area_ha * harm[cmd] / g.f).sum())
        rhs = float(g.area_ha.sum())
        assert abs(lhs - rhs) < 1e-9

    commands = pd.DataFrame(
        {"command": ["C1", "C2"], "area_ha": [f[f.command == c].area_ha.sum() for c in ["C1", "C2"]]}
    )
    for supply in (0.6, 0.8, 1.0):
        ev_wb = backtest.strategy_events("warabandi", f, commands, season, supply, None, None)
        ev_eq = backtest.strategy_events("equal_depth", f, commands, season, supply, None, None)
        mm_wb = ev_wb.map(lambda e: sum(m for _, m in e))
        mm_eq = ev_eq.map(lambda e: sum(m for _, m in e))
        outlet_wb = (mm_wb * f.area_ha * 10.0 / f.f).groupby(f.command).sum()
        outlet_eq = (mm_eq * f.area_ha * 10.0 / f.f).groupby(f.command).sum()
        assert (outlet_eq <= outlet_wb + 1e-6).all()


def test_backtest_metrics_area_weighted_and_zero_safe():
    df = pd.DataFrame(
        {
            "yield_t_ha": [4.0, 2.0, 3.0, 1.0],
            "potential_t_ha": [5.0, 5.0, 5.0, 5.0],
            "field_mm": [200.0, 200.0, 150.0, 150.0],
            "area_ha": [3.0, 1.0, 1.0, 3.0],
            "position": ["head", "head", "tail", "tail"],
            "f": [0.95, 0.90, 0.70, 0.65],
        }
    )
    m = backtest.metrics(df)
    # Area-weighted head = (4*3 + 2*1)/4 = 3.5; tail = (3*1 + 1*3)/4 = 1.5 -> ratio = 1.5/3.5
    assert abs(m["tail_head_ratio"] - (1.5 / 3.5)) < 1e-9
    # Empty DataFrame must not raise ZeroDivisionError or ValueError
    m_empty = backtest.metrics(df.iloc[0:0])
    assert np.isnan(m_empty["production_t"])
    assert m_empty["outlet_m3"] == 0.0


def test_type_response_roundtrip(tmp_path):
    sc = toy_scores(2024)
    out = score.save_type_response(sc, tmp_path / "type_response.parquet")
    tr = score.load_type_response(out)
    assert abs(tr.half_width - sc.half_width) < 1e-12
    assert tr.field_type.to_dict() == sc.field_type.to_dict()
    resp = tr.for_field("F0")
    assert resp is not None
    assert resp["field_id"] == "F0"
    assert [r["turns"] for r in resp["by_turns"]] == [0, 1, 2]
    assert abs(resp["by_turns"][1]["yield_t_ha"] - 3.0) < 1e-12
    assert tr.for_field("UNKNOWN") is None


def test_predict_rows_co2_normalization_and_events_json(monkeypatch):
    class DummyBooster:
        def predict(self, X, num_threads=1):
            return np.full(len(X), 4.0, dtype=float)

    monkeypatch.setattr(score, "load_booster", lambda: DummyBooster())
    monkeypatch.setattr(
        score,
        "load_meta",
        lambda: {"features": ["a"], "fco2_normalized": True, "interval_half_width_t_ha": 0.2},
    )
    monkeypatch.setattr(
        score.features, "build", lambda df: pd.DataFrame({"a": np.ones(len(df))}, index=df.index)
    )
    monkeypatch.setattr(score.features, "names", lambda: ["a"])

    from aabflow.crop import aquacrop

    expected_factor = aquacrop.co2_factor(2024)
    df = pd.DataFrame(
        {
            "weather_point": ["aoi"],
            "sowing": [pd.Timestamp("2020-11-20")],
            "events_json": [json.dumps([[30, 65.0]])],
            "sand": [40.0],
            "clay": [22.0],
            "soc": [0.6],
            "efficiency": [0.6],
            "moisture_pct": [60.0],
        }
    )
    preds = score.predict_rows(df, target_season=2024)
    assert np.allclose(preds, [4.0 * expected_factor])
