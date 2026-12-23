"""Score every irrigation option for every field type with the yield model.

Fields with the same weather point, sowing week and soil class share a type. Each
(type, option) is predicted under each of the `outlook_seasons` seasons before the one being
planned (the planner does not know this season's weather) and averaged. Relative yield is
the option's yield over the type's best option.

Options that use at least as much water in every week as another option, for no more yield,
are dropped.
"""

from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from sklearn.cluster import KMeans

from aabflow.config import MODELS, params
from aabflow.model import features
from aabflow.plan import options

SOIL_CLASSES = 6

_CACHE_LOCK = threading.Lock()
_BOOSTER_CACHE: tuple[Path, int, lgb.Booster] | None = None
_META_CACHE: tuple[Path, int, dict] | None = None


@dataclass
class Scores:
    types: pd.DataFrame  # one row per type: weather_point, sowing, sand, clay, soc
    field_type: pd.Series  # field_id -> type index
    yield_t_ha: list[np.ndarray]  # per type: predicted yield of each kept option
    ry: list[np.ndarray]  # per type: relative yield of each kept option
    weeks: list[np.ndarray]  # per type: (n_kept, N_WEEKS) turns per week
    option_ids: list[np.ndarray]  # per type: row index into options.table()
    days: list[list[list[int]]]  # per type, per kept option: turn days after sowing
    half_width: float  # 80% interval half-width, t/ha


@dataclass
class YearScoreCache:
    """Per-year raw (un-CO2-scaled) predictions for every (type, valid option), sharing one
    canonical KMeans soil typing so backtest seasons and hindsight never drift."""

    types: pd.DataFrame  # weather_point, sow_week, soil, sand, clay, soc, n, sowing
    field_type: pd.Series  # field_id -> type index
    option_ids: list[np.ndarray]  # per type: valid option indices into options.table()
    days: list[list[list[int]]]  # per type, per valid option: turn days after sowing
    preds: dict[int, list[np.ndarray]]  # year -> per type: raw predicted yield array
    half_width: float


@dataclass
class TypeResponse:
    """Compact per-type best-yield-by-turn-count curve + field_id -> type mapping."""

    curves: pd.DataFrame  # columns: type, sowing, turns, yield_t_ha, ry, dates
    field_type: pd.Series  # index: field_id -> int type
    half_width: float

    def for_field(self, field_id: str) -> dict | None:
        if field_id not in self.field_type.index:
            return None
        t = int(self.field_type.loc[field_id])
        sub = self.curves[self.curves["type"] == t].sort_values("turns")
        if sub.empty:
            return None
        sow = pd.Timestamp(sub["sowing"].iloc[0])
        rows = [
            {
                "turns": int(r.turns),
                "yield_t_ha": float(r.yield_t_ha),
                "ry": float(r.ry),
                "dates": list(r.dates),
            }
            for r in sub.itertuples(index=False)
        ]
        return {
            "field_id": field_id,
            "sowing": sow,
            "half_width": float(self.half_width),
            "by_turns": rows,
        }


def load_meta() -> dict:
    """Load models/yield_meta.json, cached by file mtime so retraining auto-reloads."""
    global _META_CACHE
    meta_path = MODELS / "yield_meta.json"
    mtime_ns = meta_path.stat().st_mtime_ns
    with _CACHE_LOCK:
        if _META_CACHE is not None and _META_CACHE[0] == meta_path and _META_CACHE[1] == mtime_ns:
            return _META_CACHE[2]
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        _META_CACHE = (meta_path, mtime_ns, meta)
        return meta


def load_booster() -> lgb.Booster:
    """Load models/yield.txt, cached by file mtime so retraining auto-reloads."""
    global _BOOSTER_CACHE
    model_path = MODELS / "yield.txt"
    mtime_ns = model_path.stat().st_mtime_ns
    with _CACHE_LOCK:
        if (
            _BOOSTER_CACHE is not None
            and _BOOSTER_CACHE[0] == model_path
            and _BOOSTER_CACHE[1] == mtime_ns
        ):
            return _BOOSTER_CACHE[2]
        booster = lgb.Booster(model_file=str(model_path))
        _BOOSTER_CACHE = (model_path, mtime_ns, booster)
        return booster


def _co2_factor(season: int) -> float:
    """CO2 yield scaling factor for `season` when the model is fCO2-normalized, else 1.0."""
    meta = load_meta()
    if not meta.get("fco2_normalized"):
        return 1.0
    try:
        from aabflow.crop import aquacrop

        fn = getattr(aquacrop, "co2_factor", None)
        if fn is not None:
            return float(fn(int(season)))
    except Exception:
        pass
    return 1.0


def field_types(fields: pd.DataFrame, season: int) -> tuple[pd.DataFrame, pd.Series]:
    f = fields.copy()
    z = f[["sand", "clay", "soc"]].to_numpy()
    z = (z - z.mean(0)) / np.maximum(z.std(0), 1e-6)
    k = min(SOIL_CLASSES, len(f))
    f["soil"] = KMeans(n_clusters=k, n_init=10, random_state=0).fit_predict(z)
    anchor = pd.Timestamp(season, 10, 1)
    sow = pd.to_datetime(f.sowing_date).apply(
        lambda d: d.replace(year=season if d.month >= 8 else season + 1)
    )
    f["sow_week"] = (sow - anchor).dt.days // 7
    keys = ["weather_point", "sow_week", "soil"]
    types = f.groupby(keys).agg(
        sand=("sand", "mean"), clay=("clay", "mean"), soc=("soc", "mean"), n=("sand", "size")
    )
    types = types.reset_index()
    types["sowing"] = anchor + pd.to_timedelta(types.sow_week * 7 + 3, unit="D")
    idx = (
        f.reset_index()
        .merge(types.reset_index()[[*keys, "index"]], on=keys, how="left")
        .set_index("field_id")["index"]
    )
    return types, idx


def outlook_years(season: int, n: int | None = None) -> list[int]:
    n = n or params()["planner"]["outlook_seasons"]
    return list(range(season - n, season))


def _sowing_season(ts: pd.Timestamp) -> int:
    return ts.year if ts.month >= 8 else ts.year - 1


def predict_rows(
    rows: pd.DataFrame,
    target_season: int | None = None,
    *,
    apply_co2: bool = True,
    num_threads: int | None = None,
) -> np.ndarray:
    if rows.empty:
        return np.empty(0, dtype=float)
    df = rows
    if "events" not in df.columns and "events_json" in df.columns:
        df = df.assign(events=df["events_json"])

    booster = load_booster()
    meta = load_meta()
    n_threads = num_threads if num_threads is not None else min(4, os.cpu_count() or 1)

    # Deduplicate exact identical input rows when events are strings (e.g. warabandi_prediction).
    dedup_cols = [
        c
        for c in (
            "weather_point",
            "sowing",
            "events",
            "sand",
            "clay",
            "soc",
            "efficiency",
            "moisture_pct",
        )
        if c in df.columns
    ]
    can_dedup = (
        len(df) > 100
        and "events" in dedup_cols
        and df["events"].map(lambda v: isinstance(v, str)).all()
    )

    def _run_predict(sub: pd.DataFrame) -> np.ndarray:
        x_all = features.build(sub)
        feat_names = features.names()
        meta_feats = meta.get("features")
        cols = meta_feats if (meta_feats and all(c in x_all.columns for c in meta_feats)) else feat_names
        return np.asarray(booster.predict(x_all[cols], num_threads=n_threads), dtype=float)

    if can_dedup:
        keys = pd.MultiIndex.from_frame(df[dedup_cols])
        codes, uniques = pd.factorize(keys, sort=False)
        if len(uniques) < len(df) * 0.9:
            first_pos = np.empty(len(uniques), dtype=int)
            # First occurrence of each unique key.
            first_pos[codes[::-1]] = np.arange(len(df) - 1, -1, -1)
            u_preds = _run_predict(df.iloc[first_pos].reset_index(drop=True))
            preds = u_preds[codes]
        else:
            preds = _run_predict(df)
    else:
        preds = _run_predict(df)

    if apply_co2 and meta.get("fco2_normalized"):
        if target_season is not None:
            preds = preds * _co2_factor(target_season)
        elif "season" in df.columns:
            seasons = df["season"].to_numpy()
            factors = {int(s): _co2_factor(int(s)) for s in np.unique(seasons)}
            preds = preds * np.array([factors[int(s)] for s in seasons], dtype=float)
        elif "year" in df.columns:
            yrs = df["year"].to_numpy()
            factors = {int(y): _co2_factor(int(y)) for y in np.unique(yrs)}
            preds = preds * np.array([factors[int(y)] for y in yrs], dtype=float)
        elif "sowing" in df.columns:
            sows = pd.to_datetime(df["sowing"])
            yrs = np.array([_sowing_season(ts) for ts in sows], dtype=int)
            factors = {int(y): _co2_factor(int(y)) for y in np.unique(yrs)}
            preds = preds * np.array([factors[int(y)] for y in yrs], dtype=float)
    return preds


def score_years(
    fields: pd.DataFrame,
    years: list[int],
    base_season: int | None = None,
    *,
    types_and_ft: tuple[pd.DataFrame, pd.Series] | None = None,
) -> YearScoreCache:
    """Predict raw (un-CO2-scaled) yields for every (type, valid option) across `years` once."""
    p = params()["planner"]
    uniq_years = sorted({int(y) for y in years})
    ref_season = base_season if base_season is not None else (max(uniq_years) if uniq_years else 2024)
    types, ftype = types_and_ft if types_and_ft is not None else field_types(fields, ref_season)
    tab = options.table()

    option_ids: list[np.ndarray] = []
    days_per_type: list[list[list[int]]] = []
    ev_per_type: list[list[str]] = []
    for _, ty in types.iterrows():
        sow = pd.Timestamp(ty.sowing)
        ids, days_list, ev_list = [], [], []
        for o, counts in enumerate(tab):
            days = options.event_days(sow, counts)
            if days is None:
                continue
            ids.append(o)
            days_list.append(days)
            ev_list.append(json.dumps([[d, float(p["depth_mm"])] for d in days]))
        option_ids.append(np.array(ids, dtype=int))
        days_per_type.append(days_list)
        ev_per_type.append(ev_list)

    # Score in batches of years to bound memory while amortizing feature/model overhead.
    preds_by_year: dict[int, list[np.ndarray]] = {}
    batch_size = 4
    for bi in range(0, len(uniq_years), batch_size):
        batch_yrs = uniq_years[bi : bi + batch_size]
        rows = []
        for y in batch_yrs:
            anchor_y = pd.Timestamp(y, 10, 1)
            for t, ty in types.iterrows():
                sow_y = anchor_y + pd.Timedelta(days=int(ty.sow_week) * 7 + 3)
                for j, ev in enumerate(ev_per_type[t]):
                    rows.append(
                        (
                            y,
                            t,
                            j,
                            ty.weather_point,
                            sow_y,
                            ev,
                            ty.sand,
                            ty.clay,
                            ty.soc,
                        )
                    )
        df = pd.DataFrame(
            rows,
            columns=[
                "year",
                "type",
                "opt",
                "weather_point",
                "sowing",
                "events",
                "sand",
                "clay",
                "soc",
            ],
        )
        df["efficiency"] = p["application_efficiency"]
        df["moisture_pct"] = p["initial_moisture_pct"]
        df["pred"] = predict_rows(df, apply_co2=False)

        for y in batch_yrs:
            sub_y = df[df["year"] == y]
            arrs: list[np.ndarray] = []
            for t in range(len(types)):
                n_opt = len(option_ids[t])
                sub_t = sub_y[sub_y["type"] == t]
                a = np.empty(n_opt, dtype=float)
                a[sub_t["opt"].to_numpy()] = sub_t["pred"].to_numpy()
                arrs.append(a)
            preds_by_year[y] = arrs

    meta = load_meta()
    return YearScoreCache(
        types=types,
        field_type=ftype,
        option_ids=option_ids,
        days=days_per_type,
        preds=preds_by_year,
        half_width=float(meta["interval_half_width_t_ha"]),
    )


def scores_for_season(
    cache: YearScoreCache, season: int, years: list[int] | None = None
) -> Scores:
    """Build a season's pruned Scores from a YearScoreCache (applying target-season CO2)."""
    p = params()["planner"]
    use_years = [int(y) for y in (years or outlook_years(season))]
    anchor = pd.Timestamp(season, 10, 1)
    types = cache.types.copy()
    types["sowing"] = anchor + pd.to_timedelta(types.sow_week * 7 + 3, unit="D")
    co2 = _co2_factor(season)

    out = Scores(types, cache.field_type, [], [], [], [], [], cache.half_width)
    for t in range(len(types)):
        sow = pd.Timestamp(types.sowing.iloc[t])
        days_list = cache.days[t]
        ids = cache.option_ids[t]
        weeks = np.array([options.week_counts(sow, d) for d in days_list], dtype=np.int8)
        y = np.mean([cache.preds[yr][t] for yr in use_years], axis=0) * co2
        keep = pareto(weeks, y) & top_per_turns(weeks.sum(axis=1), y, p["options_per_turn_count"])
        y_k, weeks_k = y[keep], weeks[keep]
        out.yield_t_ha.append(y_k)
        out.ry.append(y_k / y_k.max())
        out.weeks.append(weeks_k)
        out.option_ids.append(ids[keep])
        out.days.append([days_list[i] for i in np.where(keep)[0]])
    return out


def score(fields: pd.DataFrame, season: int, years: list[int] | None = None) -> Scores:
    use_years = years or outlook_years(season)
    cache = score_years(fields, use_years, base_season=season)
    return scores_for_season(cache, season, use_years)


def save_type_response(sc: Scores, out_path: Path) -> Path:
    """Persist the compact per-type best-yield-by-turn-count curve and field_id -> type map."""
    rows = []
    for t in range(len(sc.types)):
        turns = sc.weeks[t].sum(axis=1)
        sow = pd.Timestamp(sc.types.sowing.iloc[t])
        for n in sorted(set(turns.tolist())):
            idx = np.where(turns == n)[0]
            k = idx[int(np.argmax(sc.yield_t_ha[t][idx]))]
            rows.append(
                {
                    "type": int(t),
                    "sowing": sow,
                    "turns": int(n),
                    "yield_t_ha": float(sc.yield_t_ha[t][k]),
                    "ry": float(sc.ry[t][k]),
                    "dates": [
                        (sow + pd.Timedelta(days=d)).date().isoformat() for d in sc.days[t][k]
                    ],
                }
            )
    curves = pd.DataFrame(rows)
    table = pa.Table.from_pandas(curves, preserve_index=False)
    payload = json.dumps(
        {
            "half_width": float(sc.half_width),
            "field_type": {str(fid): int(t) for fid, t in sc.field_type.items()},
        }
    ).encode("utf-8")
    existing_meta = dict(table.schema.metadata or {})
    existing_meta[b"aabflow_type_response"] = payload
    table = table.replace_schema_metadata(existing_meta)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".tmp")
    pq.write_table(table, tmp)
    tmp.replace(out)
    return out


def load_type_response(in_path: Path) -> TypeResponse:
    """Load the compact per-type response table saved by `save_type_response`."""
    table = pq.read_table(in_path)
    raw = (table.schema.metadata or {}).get(b"aabflow_type_response")
    if raw is None:
        raise ValueError(f"{in_path} is missing aabflow_type_response metadata")
    meta = json.loads(raw.decode("utf-8"))
    ft_dict = meta["field_type"]
    ft = pd.Series(list(ft_dict.values()), index=pd.Index(list(ft_dict.keys()), name="field_id"), dtype=int)
    return TypeResponse(
        curves=table.to_pandas(),
        field_type=ft,
        half_width=float(meta["half_width"]),
    )


def top_per_turns(turns: np.ndarray, y: np.ndarray, k: int) -> np.ndarray:
    """For each number of turns, keep the k timings with the highest predicted yield.

    The Pareto set alone keeps hundreds of options per type, because few timings dominate each
    other week by week. k alternatives per turn count keep enough timing choice to fit each
    week's canal water, with a model small enough to solve a 190-field watercourse in seconds.
    """
    keep = np.zeros(len(y), dtype=bool)
    for n in np.unique(turns):
        idx = np.where(turns == n)[0]
        keep[idx[np.argsort(-y[idx], kind="stable")[:k]]] = True
    return keep


def pareto(weeks: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Keep options no other option beats on yield while using no more water in any week."""
    order = np.argsort(-y, kind="stable")
    keep = np.zeros(len(y), dtype=bool)
    kept: list[int] = []
    for i in order:
        if kept:
            K = weeks[kept]
            if np.any(np.all(weeks[i] >= K, axis=1) & (y[kept] >= y[i])):
                continue
        keep[i] = True
        kept.append(i)
    return keep
