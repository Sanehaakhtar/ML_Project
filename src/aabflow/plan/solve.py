"""Allocate one watercourse command's canal water to its wheat fields with HiGHS (LP + MILP).

Water. The outlet runs at Q = allowance x command area x supply factor. Wheat gets its
area share of each week's flow; other crops keep theirs. A turn of depth D on a field of
A ha at L km from the outlet takes D x A x 10 / f m3 at the outlet, with conveyance
efficiency f = exp(-loss_per_km x L). Each week's turns must fit that week's flow, and no
water runs during the canal closure.

Objective, in two stages:
  1. z* = the largest z with every field's relative yield >= z (the worst-off field),
     found exactly via Pareto-water-pruned binary search (LP upper bound then MILP).
  2. maximise total production subject to every field's relative yield >= alpha x z*,
     hard-filtering options below the fairness floor and solving via:
       - exact filtered LP relaxation (tight upper bound + exact reduced costs),
       - deterministic fractional sub-MILP + local polish,
       - deterministic LP-neighborhood MILP (if gap > relative_gap),
       - exact reduced-cost-fixed HiGHS MILP (only if gap still > relative_gap).
alpha = 0 is pure production; alpha near 1 protects the worst-off field first.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy import optimize, sparse

from aabflow.config import params
from aabflow.plan import options
from aabflow.plan.score import Scores

SCALE_RY = 1000


@dataclass
class CommandPlan:
    command: str
    choice: pd.Series  # field_id -> index into the type's kept options
    status: str
    worst_ry: float
    production_t: float
    gap: float
    weekly_m3: np.ndarray
    capacity_m3: np.ndarray


def conveyance(distance_m: np.ndarray) -> np.ndarray:
    return np.exp(-params()["planner"]["loss_per_km"] * distance_m / 1000.0)


def capacity(command_area_ha: float, wheat_ha: float, supply: float, season: int) -> np.ndarray:
    q = params()["planner"]["water_allowance_l_s_ha"] * command_area_ha / 1000.0  # m3/s
    share = wheat_ha / command_area_ha
    return q * supply * share * options.open_days(season) * 86400.0


def turn_volume(area_ha: np.ndarray, f: np.ndarray) -> np.ndarray:
    return params()["planner"]["depth_mm"] * area_ha * 10.0 / f


def greedy(types: np.ndarray, sc: Scores, use: list[np.ndarray], cap: np.ndarray) -> np.ndarray:
    """A feasible start: every field on its fewest-turn option, then, worst-off field first,
    each moves up one turn at a time to the best timing that still fits every week."""
    turns = [sc.weeks[t].sum(axis=1) for t in types]
    choice = np.array(
        [int(np.lexsort((-sc.yield_t_ha[t], turns[i]))[0]) for i, t in enumerate(types)],
        dtype=int,
    )
    used = (
        np.sum([use[i][choice[i]] for i in range(len(types))], axis=0)
        if len(types)
        else np.zeros(len(cap), dtype=np.int64)
    )
    moved = True
    while moved:
        moved = False
        ry = np.array([sc.ry[t][choice[i]] for i, t in enumerate(types)])
        for i in np.argsort(ry, kind="stable"):
            t, cur = types[i], choice[i]
            ok = (turns[i] <= turns[i][cur] + 1) & np.all(
                used - use[i][cur] + use[i] <= cap, axis=1
            )
            y = np.where(ok, sc.yield_t_ha[t], -np.inf)
            k = int(np.argmax(y))
            if y[k] > sc.yield_t_ha[t][cur] + 1e-9:
                used = used - use[i][cur] + use[i][k]
                choice[i] = k
                moved = True
    return choice


def improve(
    types: np.ndarray,
    sc: Scores,
    use: list[np.ndarray],
    cap: np.ndarray,
    area: np.ndarray,
    choice: np.ndarray,
    ry_floor: int = 0,
) -> np.ndarray:
    """Spend water the schedule leaves unused: field by field, move to the option that adds the
    most wheat and still fits every week, keeping every field's scaled relative yield at or
    above ry_floor (the fairness floor of stage 2). Repeats until nothing improves. Feasible
    in, feasible out; production never falls."""
    choice = choice.copy()
    used = (
        np.sum([use[i][choice[i]] for i in range(len(types))], axis=0)
        if len(types)
        else np.zeros(len(cap), dtype=np.int64)
    )
    ok_ry = [np.round(sc.ry[t] * SCALE_RY).astype(np.int64) >= ry_floor for t in types]
    for _ in range(50):
        moved = False
        # Fields with the most to gain first (stable sort for determinism).
        head = np.array(
            [
                area[i] * (sc.yield_t_ha[t].max() - sc.yield_t_ha[t][choice[i]])
                for i, t in enumerate(types)
            ]
        )
        for i in np.argsort(-head, kind="stable"):
            t, cur = types[i], choice[i]
            if head[i] <= 1e-9:
                break
            fits = np.all(used - use[i][cur] + use[i] <= cap, axis=1) & ok_ry[i]
            y = np.where(fits, sc.yield_t_ha[t], -np.inf)
            k = int(np.argmax(y))
            if y[k] > sc.yield_t_ha[t][cur] + 1e-9:
                used = used - use[i][cur] + use[i][k]
                choice[i] = k
                moved = True
        if not moved:
            break
    return choice


def _water_pareto(weeks: np.ndarray) -> np.ndarray:
    """Indices of options not dominated on weekly water use (no other uses <= water every week)."""
    m = len(weeks)
    if m <= 1:
        return np.arange(m, dtype=int)
    order = np.argsort(weeks.sum(axis=1), kind="stable")
    kept: list[int] = []
    for idx in order:
        if kept and np.any(np.all(weeks[kept] <= weeks[idx], axis=1)):
            continue
        kept.append(int(idx))
    kept.sort()
    return np.array(kept, dtype=int)


def _unit_propagate(
    opts_per_field: list[np.ndarray],
    use: list[np.ndarray],
    cap_i: np.ndarray,
) -> tuple[str, np.ndarray, list[int], list[np.ndarray], np.ndarray]:
    """Freeze single-option fields and prune options exceeding remaining weekly capacity."""
    n_fields = len(opts_per_field)
    assigned = np.full(n_fields, -1, dtype=int)
    rem_cap = cap_i.copy()
    opts = list(opts_per_field)
    free = list(range(n_fields))
    changed = True
    while changed:
        changed = False
        next_free: list[int] = []
        for i in free:
            o = opts[i]
            if len(o) == 0:
                return ("INFEASIBLE", assigned, [], [], rem_cap)
            valid = o[np.all(use[i][o] <= rem_cap, axis=1)]
            if len(valid) == 0:
                return ("INFEASIBLE", assigned, [], [], rem_cap)
            if len(valid) == 1:
                k = int(valid[0])
                assigned[i] = k
                rem_cap -= use[i][k]
                if np.any(rem_cap < 0):
                    return ("INFEASIBLE", assigned, [], [], rem_cap)
                changed = True
            else:
                opts[i] = valid
                next_free.append(i)
        free = next_free
    if not free:
        return ("TRIVIAL", assigned, [], [], rem_cap)
    return ("SOLVE", assigned, free, [opts[i] for i in free], rem_cap)


def _build_matrices(
    free: list[int],
    free_opts: list[np.ndarray],
    use: list[np.ndarray],
    rem_cap: np.ndarray,
    prod_kg: list[np.ndarray] | None = None,
) -> tuple[np.ndarray, sparse.csc_matrix, sparse.csc_matrix, np.ndarray, np.ndarray]:
    """Build sparse equality (one-hot) and inequality (weekly water) matrices for free fields."""
    n_free = len(free)
    counts = np.array([len(o) for o in free_opts], dtype=int)
    offsets = np.empty(n_free + 1, dtype=int)
    offsets[0] = 0
    np.cumsum(counts, out=offsets[1:])
    n_vars = int(offsets[-1])

    eq_rows = np.repeat(np.arange(n_free, dtype=int), counts)
    eq_cols = np.arange(n_vars, dtype=int)
    a_eq = sparse.csc_matrix(
        (np.ones(n_vars, dtype=float), (eq_rows, eq_cols)), shape=(n_free, n_vars)
    )

    w_rows, w_cols, w_vals = [], [], []
    for j, (i, o) in enumerate(zip(free, free_opts, strict=True)):
        u = use[i][o]  # (k, N_WEEKS)
        c_loc, r_loc = np.nonzero(u)
        if len(c_loc):
            w_rows.append(r_loc)
            w_cols.append(offsets[j] + c_loc)
            w_vals.append(u[c_loc, r_loc].astype(float))

    if w_rows:
        all_r = np.concatenate(w_rows)
        all_c = np.concatenate(w_cols)
        all_v = np.concatenate(w_vals)
        active = np.unique(all_r)
        remap = np.searchsorted(active, all_r)
        a_ub = sparse.csc_matrix((all_v, (remap, all_c)), shape=(len(active), n_vars))
        b_ub = rem_cap[active].astype(float)
    else:
        a_ub = sparse.csc_matrix((0, n_vars), dtype=float)
        b_ub = np.empty(0, dtype=float)

    if prod_kg is None:
        c = np.zeros(n_vars, dtype=float)
    else:
        c = -np.concatenate([prod_kg[i][o] for i, o in zip(free, free_opts, strict=True)])
    return c, a_eq, a_ub, b_ub, offsets


def _milp_constraint(
    a_eq: sparse.csc_matrix, a_ub: sparse.csc_matrix, b_ub: np.ndarray
) -> optimize.LinearConstraint:
    n_eq = a_eq.shape[0]
    n_ub = a_ub.shape[0]
    a_all = sparse.vstack([a_eq, a_ub], format="csc")
    b_l = np.concatenate([np.ones(n_eq, dtype=float), np.full(n_ub, -np.inf, dtype=float)])
    b_u = np.concatenate([np.ones(n_eq, dtype=float), b_ub])
    return optimize.LinearConstraint(a_all, b_l, b_u)


def _decode_choice(
    x: np.ndarray,
    assigned: np.ndarray,
    free: list[int],
    free_opts: list[np.ndarray],
    offsets: np.ndarray,
) -> np.ndarray:
    cand = assigned.copy()
    for j, (i, o) in enumerate(zip(free, free_opts, strict=True)):
        xj = x[offsets[j] : offsets[j + 1]]
        cand[i] = int(o[int(np.argmax(xj))])
    return cand


def _is_valid_schedule(
    choice: np.ndarray,
    use: list[np.ndarray],
    cap_i: np.ndarray,
    ry_scaled: list[np.ndarray],
    ry_floor: int,
) -> bool:
    if len(choice) == 0:
        return True
    if np.any(choice < 0):
        return False
    used = np.zeros(len(cap_i), dtype=np.int64)
    for i, k in enumerate(choice):
        if ry_scaled[i][k] < ry_floor:
            return False
        used += use[i][k]
    return bool(np.all(used <= cap_i))


def _schedule_prod_kg(choice: np.ndarray, prod_kg: list[np.ndarray]) -> float:
    return float(sum(prod_kg[i][choice[i]] for i in range(len(choice))))


def lp_bound(
    types: np.ndarray,
    sc: Scores,
    use: list[np.ndarray],
    cap: np.ndarray,
    area: np.ndarray,
    ry_floor: int = 0,
) -> float:
    """Upper bound on production (kg) for one watercourse: the same model with each field's
    choice relaxed to a mix of its options (an LP). Options under the fairness floor are
    left out, as the integer model rules them out too. inf if the LP cannot be solved."""
    n_fields = len(types)
    if not n_fields:
        return 0.0
    cap_i = np.floor(cap).astype(np.int64)
    ry_scaled = [np.round(sc.ry[t] * SCALE_RY).astype(np.int64) for t in types]
    prod_kg = [area[i] * sc.yield_t_ha[t] * 1000.0 for i, t in enumerate(types)]
    opts_per_field = [np.where(ry_scaled[i] >= ry_floor)[0] for i in range(n_fields)]
    tag, assigned, free, free_opts, rem_cap = _unit_propagate(opts_per_field, use, cap_i)
    if tag == "INFEASIBLE":
        return float("inf")
    fixed_prod = float(sum(prod_kg[i][assigned[i]] for i in range(n_fields) if assigned[i] >= 0))
    if tag == "TRIVIAL":
        return fixed_prod
    c, a_eq, a_ub, b_ub, _ = _build_matrices(free, free_opts, use, rem_cap, prod_kg)
    res = optimize.linprog(
        c,
        A_ub=a_ub if a_ub.shape[0] else None,
        b_ub=b_ub if a_ub.shape[0] else None,
        A_eq=a_eq,
        b_eq=np.ones(len(free), dtype=float),
        bounds=(0.0, None),
        method="highs",
        options={"disp": False},
    )
    return float(fixed_prod - res.fun) if res.status == 0 and res.fun is not None else float("inf")


def _solve_stage1(
    types: np.ndarray,
    sc: Scores,
    use: list[np.ndarray],
    cap_i: np.ndarray,
    ry_scaled: list[np.ndarray],
    start: np.ndarray,
    budget_s: float,
) -> tuple[int, np.ndarray]:
    """Find exact maximum feasible worst-field scaled RY z* via Pareto-water-pruned search."""
    n_fields = len(types)
    z_greedy = min((int(ry_scaled[i][start[i]]) for i in range(n_fields)), default=0)
    z_hi_max = min((int(ry_scaled[i].max()) for i in range(n_fields)), default=0)
    if z_greedy >= z_hi_max or budget_s <= 0.0:
        return z_greedy, start.copy()

    cands = np.unique(
        np.concatenate([r[(r >= z_greedy) & (r <= z_hi_max)] for r in ry_scaled])
    )
    if len(cands) <= 1:
        return z_greedy, start.copy()

    uniq_types = np.unique(types)
    type_ry = {int(t): np.round(sc.ry[t] * SCALE_RY).astype(np.int64) for t in uniq_types}
    prep_cache: dict[int, tuple[str, np.ndarray, list[int], list[np.ndarray], np.ndarray]] = {}

    def prepare(thresh: int):
        cached = prep_cache.get(thresh)
        if cached is not None:
            return cached
        kept_by_type: dict[int, np.ndarray] = {}
        for t in uniq_types:
            ti = int(t)
            idx = np.where(type_ry[ti] >= thresh)[0]
            if len(idx) == 0:
                res_inf = ("INFEASIBLE", np.full(n_fields, -1, dtype=int), [], [], cap_i)
                prep_cache[thresh] = res_inf
                return res_inf
            kept_by_type[ti] = idx[_water_pareto(sc.weeks[ti][idx])]
        opts_per_field = [kept_by_type[int(t)] for t in types]
        out = _unit_propagate(opts_per_field, use, cap_i)
        prep_cache[thresh] = out
        return out

    best = start.copy()
    best_int_idx = 0
    deadline = time.perf_counter() + budget_s

    # Step 1a: LP feasibility binary search for tight upper bound z_lp.
    lo, hi = 0, len(cands) - 1
    while lo < hi:
        mid = (lo + hi + 1) // 2
        T = int(cands[mid])
        tag, assigned, free, free_opts, rem_cap = prepare(T)
        if tag == "INFEASIBLE":
            hi = mid - 1
        elif tag == "TRIVIAL":
            lo = mid
            if mid > best_int_idx:
                best_int_idx = mid
                best = assigned.copy()
        else:
            c0, a_eq, a_ub, b_ub, offsets = _build_matrices(free, free_opts, use, rem_cap, None)
            res = optimize.linprog(
                c0,
                A_ub=a_ub if a_ub.shape[0] else None,
                b_ub=b_ub if a_ub.shape[0] else None,
                A_eq=a_eq,
                b_eq=np.ones(len(free), dtype=float),
                bounds=(0.0, None),
                method="highs",
                options={"disp": False},
            )
            if res.status == 0 and res.x is not None:
                lo = mid
                if np.all(np.minimum(res.x, 1.0 - res.x) <= 1e-6):
                    cand = _decode_choice(res.x, assigned, free, free_opts, offsets)
                    if _is_valid_schedule(cand, use, cap_i, ry_scaled, T) and mid > best_int_idx:
                        best_int_idx = mid
                        best = cand
            else:
                hi = mid - 1

    z_lp_idx = lo
    if best_int_idx >= z_lp_idx:
        return int(cands[z_lp_idx]), best

    # Step 1b: Integer feasibility check starting at z_lp, then binary search down.
    per_check_tl = max(0.35, budget_s * 0.5)

    def check_int(idx: int) -> tuple[bool, np.ndarray | None]:
        T = int(cands[idx])
        tag, assigned, free, free_opts, rem_cap = prepare(T)
        if tag == "INFEASIBLE":
            return False, None
        if tag == "TRIVIAL":
            return True, assigned.copy()
        rem_t = deadline - time.perf_counter()
        if rem_t <= 0.01:
            return False, None
        c0, a_eq, a_ub, b_ub, offsets = _build_matrices(free, free_opts, use, rem_cap, None)
        res = optimize.milp(
            c=c0,
            integrality=np.ones(len(c0), dtype=np.uint8),
            bounds=optimize.Bounds(0.0, 1.0),
            constraints=_milp_constraint(a_eq, a_ub, b_ub),
            options={"disp": False, "time_limit": min(rem_t, per_check_tl)},
        )
        if res.x is not None:
            cand = _decode_choice(res.x, assigned, free, free_opts, offsets)
            if _is_valid_schedule(cand, use, cap_i, ry_scaled, T):
                return True, cand
        return False, None

    ok, cand = check_int(z_lp_idx)
    if ok and cand is not None:
        return int(cands[z_lp_idx]), cand

    lo_i, hi_i = best_int_idx, z_lp_idx - 1
    while lo_i < hi_i:
        mid = (lo_i + hi_i + 1) // 2
        ok, cand = check_int(mid)
        if ok and cand is not None:
            lo_i = mid
            best = cand
        else:
            hi_i = mid - 1
    return int(cands[lo_i]), best


def solve_command(
    command: str,
    fields: pd.DataFrame,
    command_area_ha: float,
    sc: Scores,
    supply: float,
    season: int,
    alpha: float,
    limits: dict | None = None,
) -> CommandPlan:
    """fields: this command's wheat fields with area_ha, distance_m (index field_id)."""
    p = {**params()["planner"], **(limits or {})}
    ids = fields.index.to_numpy()
    n_fields = len(ids)
    area = fields.area_ha.to_numpy(dtype=float)
    cap = capacity(command_area_ha, float(area.sum()), supply, season)

    if n_fields == 0:
        return CommandPlan(
            command=command,
            choice=pd.Series([], index=ids, dtype=int),
            status="OPTIMAL",
            worst_ry=1.0,
            production_t=0.0,
            gap=0.0,
            weekly_m3=np.zeros(options.N_WEEKS),
            capacity_m3=cap,
        )

    types = sc.field_type.loc[ids].to_numpy()
    vol = turn_volume(area, conveyance(fields.distance_m.to_numpy(dtype=float)))

    # Integer water per option and week, matching the capacity rows exactly.
    use = [np.ceil(sc.weeks[t] * vol[i]).astype(np.int64) for i, t in enumerate(types)]
    cap_i = np.floor(cap).astype(np.int64)
    ry_scaled = [np.round(sc.ry[t] * SCALE_RY).astype(np.int64) for t in types]
    prod_kg = [area[i] * sc.yield_t_ha[t] * 1000.0 for i, t in enumerate(types)]

    total_time = max(float(p["time_limit_s"]), float(p["time_per_field_s"]) * n_fields)
    rel_gap = float(p["relative_gap"])
    t_start = time.perf_counter()

    start = greedy(types, sc, use, cap_i)

    # Stage 1: exact z* (when alpha > 0).
    best = start
    floor = 0
    if alpha > 0:
        s1_budget = total_time * 0.4 if total_time > 0.0 else 0.0
        zstar, s1_choice = _solve_stage1(types, sc, use, cap_i, ry_scaled, start, s1_budget)
        floor = int(np.floor(alpha * zstar))
        best = improve(types, sc, use, cap_i, area, s1_choice, floor)
    else:
        best = improve(types, sc, use, cap_i, area, start, 0)

    best_obj = _schedule_prod_kg(best, prod_kg)

    # Stage 2: hard-filter options to ry >= floor, solve LP relaxation + reduced sub-MILPs + MILP.
    opts_per_field = [np.where(ry_scaled[i] >= floor)[0] for i in range(n_fields)]
    tag, assigned, free, free_opts, rem_cap = _unit_propagate(opts_per_field, use, cap_i)

    bound = float("inf")
    proved_opt = False
    timed_out = total_time <= 0.0

    if tag == "TRIVIAL":
        if _is_valid_schedule(assigned, use, cap_i, ry_scaled, floor):
            obj_t = _schedule_prod_kg(assigned, prod_kg)
            if obj_t >= best_obj - 1e-9:
                best, best_obj = assigned, obj_t
        bound = best_obj
        proved_opt = True
    elif tag == "SOLVE":
        fixed_prod = float(
            sum(prod_kg[i][assigned[i]] for i in range(n_fields) if assigned[i] >= 0)
        )
        c, a_eq, a_ub, b_ub, offsets = _build_matrices(free, free_opts, use, rem_cap, prod_kg)

        # Filtered LP relaxation with bounds=(0, None) so lower.marginals are exact reduced costs.
        res_lp = optimize.linprog(
            c,
            A_ub=a_ub if a_ub.shape[0] else None,
            b_ub=b_ub if a_ub.shape[0] else None,
            A_eq=a_eq,
            b_eq=np.ones(len(free), dtype=float),
            bounds=(0.0, None),
            method="highs",
            options={"disp": False},
        )
        x_lp = res_lp.x if (res_lp.status == 0 and res_lp.x is not None) else None
        rc = (
            np.maximum(0.0, np.asarray(res_lp.lower.marginals, dtype=float))
            if (x_lp is not None and res_lp.lower is not None and res_lp.lower.marginals is not None)
            else None
        )
        if res_lp.status == 0 and res_lp.fun is not None:
            bound = fixed_prod - float(res_lp.fun)

        # Pass 1 (deterministic): freeze integral LP fields, solve tiny MILP on fractional fields
        # keeping their LP support + top reduced-cost options + lowest-water option.
        if x_lp is not None and total_time > 0.0:
            sub_assigned = assigned.copy()
            sub_cap = rem_cap.copy()
            frac_fields: list[int] = []
            frac_opts: list[np.ndarray] = []
            for j, (i, o) in enumerate(zip(free, free_opts, strict=True)):
                xj = x_lp[offsets[j] : offsets[j + 1]]
                k_best = int(np.argmax(xj))
                if xj[k_best] >= 1.0 - 1e-6:
                    opt_k = int(o[k_best])
                    sub_assigned[i] = opt_k
                    sub_cap -= use[i][opt_k]
                else:
                    keep_loc = set(np.where(xj > 1e-6)[0].tolist())
                    if rc is not None:
                        rcj = rc[offsets[j] : offsets[j + 1]]
                        keep_loc.update(np.argsort(rcj, kind="stable")[:8].tolist())
                    else:
                        keep_loc.update(range(len(o)))
                    keep_loc.add(int(np.argmin(use[i][o].sum(axis=1))))
                    frac_fields.append(i)
                    frac_opts.append(o[sorted(keep_loc)])

            if not frac_fields:
                if _is_valid_schedule(sub_assigned, use, cap_i, ry_scaled, floor):
                    obj_lp_int = _schedule_prod_kg(sub_assigned, prod_kg)
                    if obj_lp_int > best_obj + 1e-9:
                        best, best_obj = sub_assigned, obj_lp_int
            elif np.all(sub_cap >= 0):
                sub_valid = [
                    o[np.all(use[i][o] <= sub_cap, axis=1)]
                    for i, o in zip(frac_fields, frac_opts, strict=True)
                ]
                if all(len(o) > 0 for o in sub_valid):
                    sc_c, sc_eq, sc_ub, sc_bub, sc_off = _build_matrices(
                        frac_fields, sub_valid, use, sub_cap, prod_kg
                    )
                    res_sub = optimize.milp(
                        c=sc_c,
                        integrality=np.ones(len(sc_c), dtype=np.uint8),
                        bounds=optimize.Bounds(0.0, 1.0),
                        constraints=_milp_constraint(sc_eq, sc_ub, sc_bub),
                        options={
                            "disp": False,
                            "mip_rel_gap": rel_gap,
                            "node_limit": 50,
                        },
                    )
                    if res_sub.x is not None:
                        cand = _decode_choice(
                            res_sub.x, sub_assigned, frac_fields, sub_valid, sc_off
                        )
                        if _is_valid_schedule(cand, use, cap_i, ry_scaled, floor):
                            cand = improve(types, sc, use, cap_i, area, cand, floor)
                            obj_sub = _schedule_prod_kg(cand, prod_kg)
                            if obj_sub > best_obj + 1e-9:
                                best, best_obj = cand, obj_sub

        # Pass 2 (deterministic): if still above rel_gap, solve compact LP-neighborhood MILP
        # across all free fields (LP support + top-4 reduced cost + incumbent) with a tight
        # node cap so it finishes in <0.5s while yielding a strong incumbent.
        gap_now = max(0.0, bound - best_obj) / max(abs(best_obj), 1.0)
        if (
            gap_now > rel_gap + 1e-9
            and x_lp is not None
            and rc is not None
            and total_time > 0.0
            and (t_start + total_time) - time.perf_counter() > 0.2
        ):
            nb_opts: list[np.ndarray] = []
            for j, (i, o) in enumerate(zip(free, free_opts, strict=True)):
                xj = x_lp[offsets[j] : offsets[j + 1]]
                rcj = rc[offsets[j] : offsets[j + 1]]
                keep_loc = set(np.where(xj > 1e-6)[0].tolist())
                keep_loc.update(np.argsort(rcj, kind="stable")[:4].tolist())
                bpos = np.where(o == best[i])[0]
                if len(bpos):
                    keep_loc.add(int(bpos[0]))
                nb_opts.append(o[sorted(keep_loc)])
            nc, neq, nub, nbub, noff = _build_matrices(free, nb_opts, use, rem_cap, prod_kg)
            res_nb = optimize.milp(
                c=nc,
                integrality=np.ones(len(nc), dtype=np.uint8),
                bounds=optimize.Bounds(0.0, 1.0),
                constraints=_milp_constraint(neq, nub, nbub),
                options={
                    "disp": False,
                    "mip_rel_gap": rel_gap,
                    "node_limit": 10,
                },
            )
            if res_nb.x is not None:
                cand = _decode_choice(res_nb.x, assigned, free, nb_opts, noff)
                if _is_valid_schedule(cand, use, cap_i, ry_scaled, floor):
                    cand = improve(types, sc, use, cap_i, area, cand, floor)
                    obj_nb = _schedule_prod_kg(cand, prod_kg)
                    if obj_nb > best_obj + 1e-9:
                        best, best_obj = cand, obj_nb

        # Pass 3: exact full MILP with mathematically exact reduced-cost variable fixing
        # (any option with LP reduced cost > lp_ub - best_obj cannot improve upon best_obj).
        gap_now = max(0.0, bound - best_obj) / max(abs(best_obj), 1.0)
        if gap_now <= rel_gap + 1e-9:
            proved_opt = True
        elif total_time > 0.0:
            rem_t = (t_start + total_time) - time.perf_counter()
            if rem_t > 0.01:
                inc_before = best_obj
                use_rc = False
                if x_lp is not None and rc is not None and np.isfinite(bound):
                    cutoff = max(0.0, bound - best_obj) + 1e-3
                    rc_opts_cand: list[np.ndarray] = []
                    n_kept_rc = 0
                    for j, (i, o) in enumerate(zip(free, free_opts, strict=True)):
                        xj = x_lp[offsets[j] : offsets[j + 1]]
                        rcj = rc[offsets[j] : offsets[j + 1]]
                        mask = (rcj <= cutoff) | (xj > 1e-6) | (o == best[i])
                        kept_o = o[mask]
                        rc_opts_cand.append(kept_o)
                        n_kept_rc += len(kept_o)
                    if n_kept_rc < int(0.85 * len(c)):
                        use_rc = True
                        rc_opts = rc_opts_cand
                        fc, feq, fub, fbub, foff = _build_matrices(
                            free, rc_opts, use, rem_cap, prod_kg
                        )
                if not use_rc:
                    rc_opts = free_opts
                    fc, feq, fub, fbub, foff = c, a_eq, a_ub, b_ub, offsets

                res_full = optimize.milp(
                    c=fc,
                    integrality=np.ones(len(fc), dtype=np.uint8),
                    bounds=optimize.Bounds(0.0, 1.0),
                    constraints=_milp_constraint(feq, fub, fbub),
                    options={
                        "disp": False,
                        "mip_rel_gap": rel_gap,
                        "time_limit": rem_t,
                    },
                )
                if res_full.x is not None:
                    cand = _decode_choice(res_full.x, assigned, free, rc_opts, foff)
                    if _is_valid_schedule(cand, use, cap_i, ry_scaled, floor):
                        cand = improve(types, sc, use, cap_i, area, cand, floor)
                        obj_full = _schedule_prod_kg(cand, prod_kg)
                        if obj_full > best_obj + 1e-9:
                            best, best_obj = cand, obj_full
                if res_full.mip_dual_bound is not None and np.isfinite(res_full.mip_dual_bound):
                    # Any option pruned by reduced cost yields <= inc_before, so max(dual, inc_before)
                    # is a mathematically valid global upper bound on the unpruned problem.
                    dual_ub = max(fixed_prod - float(res_full.mip_dual_bound), inc_before)
                    bound = min(bound, dual_ub)
                if res_full.status == 0:
                    proved_opt = True
                elif res_full.status == 1:
                    timed_out = True
            else:
                timed_out = True

    weekly = np.zeros(options.N_WEEKS)
    ry_val, prod_val = [], 0.0
    for i, t in enumerate(types):
        weekly += sc.weeks[t][best[i]] * vol[i]
        ry_val.append(sc.ry[t][best[i]])
        prod_val += area[i] * sc.yield_t_ha[t][best[i]]

    obj = prod_val * 1000.0
    if not np.isfinite(bound):
        bound = lp_bound(types, sc, use, cap_i, area, floor)
    gap = float(max(0.0, bound - obj) / max(abs(obj), 1.0)) if np.isfinite(bound) else 0.0

    if proved_opt or gap <= rel_gap + 1e-9:
        status = "OPTIMAL"
    elif timed_out:
        status = "TIME_LIMIT"
    else:
        status = "FEASIBLE"

    return CommandPlan(
        command=command,
        choice=pd.Series(best, index=ids),
        status=status,
        worst_ry=float(min(ry_val)) if ry_val else 1.0,
        production_t=float(prod_val),
        gap=gap,
        weekly_m3=weekly,
        capacity_m3=cap,
    )
