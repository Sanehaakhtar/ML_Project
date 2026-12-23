"""Static figures for the report (reports/figures/*.png), drawn from the pipeline's own outputs.

Each figure reads one artefact and is skipped, with a message, when that artefact is missing.
Colours: the validated categorical slots (blue, orange, aqua) in fixed order; one-hue ramps
for magnitude; text in neutral inks, never in series colours.
"""

from __future__ import annotations

import json
import textwrap
from collections.abc import Callable

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from aabflow.config import REPORTS, path  # noqa: E402

OUT = REPORTS / "figures"
S1, S2, S3 = "#257de0", "#f47230", "#00b894"
INK, INK2, GRID, BAND = "#191919", "#666666", "#e6e6e6", "#f2f2f2"

plt.rcParams.update(
    {
        "figure.dpi": 150,
        "savefig.dpi": 150,
        "font.family": "DejaVu Sans",
        "font.size": 9,
        "axes.edgecolor": INK2,
        "axes.linewidth": 0.6,
        "axes.labelcolor": INK2,
        "axes.titlesize": 10,
        "axes.titleweight": "bold",
        "axes.titlelocation": "left",
        "axes.titlecolor": INK,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.grid": True,
        "axes.axisbelow": True,
        "grid.color": GRID,
        "grid.linewidth": 0.6,
        "xtick.color": INK2,
        "ytick.color": INK2,
        "legend.frameon": False,
        "legend.fontsize": 8,
    }
)


def _save(fig: plt.Figure, name: str, note: str | None = None) -> None:
    if note:
        fig.canvas.draw()
        r = fig.canvas.get_renderer()
        bottom = min(ax.get_tightbbox(r).y0 for ax in fig.axes) / fig.bbox.height
        wrap = max(60, int(fig.get_figwidth() * 17))
        fig.text(
            0.01,
            bottom - 0.02,
            textwrap.fill(note, wrap),
            fontsize=7,
            color=INK2,
            ha="left",
            va="top",
        )
    OUT.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT / f"{name}.png", bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print("figure:", OUT / f"{name}.png")


def _json(p) -> dict | None:
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def calibration() -> None:
    c = _json(path("crop", "calibration.json"))
    if c is None:
        return print("skip calibration: run `aab crop calibrate`")
    s = pd.DataFrame(c["seasons"])
    fig, ax = plt.subplots(figsize=(6.4, 3.2))
    t0, t1 = c["test_seasons"][0], c["test_seasons"][-1]
    ax.axvspan(t0 - 0.5, t1 + 0.5, color=BAND, zorder=0)
    ax.text(t0 - 0.35, 4.33, "test seasons", color=INK2, fontsize=8, va="top")
    ax.text(s.season.min() - 0.35, 4.33, "fit seasons", color=INK2, fontsize=8, va="top")
    ax.plot(
        s.season,
        s.observed_t_ha,
        color=S1,
        lw=1.6,
        marker="o",
        ms=5,
        label="CRS reported (TT Singh)",
    )
    ax.plot(
        s.season,
        s.calibrated_t_ha,
        color=S2,
        lw=1.6,
        marker="s",
        ms=5,
        label="AquaCrop, calibrated",
    )
    ax.set_ylim(2.8, 4.4)
    ax.set_xticks(s.season)
    ax.set_xticklabels([f"{y}-{(y + 1) % 100:02d}" for y in s.season], rotation=0, fontsize=7)
    ax.set_ylabel("wheat yield (t/ha, 12% moisture)")
    ax.set_title("AquaCrop calibration against district yields")
    ax.legend(loc="lower right")
    p = c["parameters"]
    _save(
        fig,
        "01_calibration",
        f"CCx {p['CCx']:.3f} from Sentinel-2 (median peak NDVI {c['canopy']['ndvi_peak_median']:.3f}); "
        f"WP {p['WP']:.2f}, HI0 {p['HI0']:.3f} fitted. Test MAE {c['test']['mae_t_ha']:.3f} t/ha "
        f"(bias {c['test']['bias_t_ha']:+.3f}). Uncalibrated default: MAE {c['default_test']['mae_t_ha']:.2f} t/ha.",
    )


def ndvi() -> None:
    if not path("s2", "ndvi.nc").exists():
        return print("skip ndvi: run `aab data sentinel2`")
    from aabflow.crop.calibrate import wheat_pixels

    t, v, wheat, crop = wheat_pixels()
    other = crop & ~wheat
    fig, ax = plt.subplots(figsize=(6.4, 3.2))
    for mask, col, lab in ((wheat, S1, "wheat pixels"), (other, S2, "other cropland")):
        a = v[:, mask]
        ok = np.isfinite(a).mean(axis=1) > 0.2
        q = np.nanpercentile(a[ok], [25, 50, 75], axis=1)
        ax.fill_between(t[ok], q[0], q[2], color=col, alpha=0.15, lw=0)
        ax.plot(t[ok], q[1], color=col, lw=1.6, marker="o", ms=3, label=f"{lab} (median, IQR)")
    import matplotlib.dates as mdates

    ax.xaxis.set_major_locator(mdates.MonthLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b\n%Y"))
    for lab in ax.get_xticklabels():
        lab.set_fontsize(7)
    ax.set_ylim(0, 1)
    ax.set_ylabel("NDVI")
    ax.set_title("Sentinel-2 NDVI over the study area, 2024-25")
    ax.legend(loc="upper left")
    _save(
        fig,
        "02_ndvi",
        f"{int(wheat.sum()):,} wheat pixels (10 m). Hazy scenes (dark-object blue > 0.10) are masked; "
        "2024-11-05 was dropped.",
    )


def water_response() -> None:
    f = path("sim", "runs.parquet")
    if not f.exists():
        return print("skip water response: run `aab crop simulate`")
    r = pd.read_parquet(f, columns=["gross_mm", "efficiency", "yield_t_ha", "potential_t_ha", "ok"])
    r = r[r.ok]
    net = r.gross_mm * r.efficiency
    bins = np.arange(0, 701, 25)
    g = r.groupby(pd.cut(net, bins), observed=True)
    mid = np.array([b.mid for b in g.yield_t_ha.median().index])
    q = g.yield_t_ha.quantile([0.1, 0.5, 0.9]).unstack()
    pot = g.potential_t_ha.median()
    fig, ax = plt.subplots(figsize=(6.4, 3.2))
    ax.fill_between(mid, q[0.1], q[0.9], color=S1, alpha=0.15, lw=0)
    ax.plot(mid, q[0.5], color=S1, lw=1.6, label="yield, median and 10-90%")
    ax.plot(mid, pot, color=INK2, lw=1.2, ls="--", label="potential (no water stress)")
    ax.set_xlabel("irrigation reaching the root zone (mm/season)")
    ax.set_ylabel("dry grain yield (t/ha)")
    ax.set_xlim(0, 700)
    ax.set_title("Simulated wheat response to canal water")
    ax.legend(loc="lower right")
    _save(
        fig,
        "03_water_response",
        f"{len(r):,} AquaCrop runs (Sobol design, 6 weather points, 1980-2024).",
    )


def predictions() -> None:
    f = REPORTS / "test_predictions.parquet"
    m = _json(REPORTS / "model.json")
    if not f.exists() or m is None:
        return print("skip predictions: run `aab model train`")
    d = pd.read_parquet(f)
    fig, ax = plt.subplots(figsize=(4.2, 4.0))
    hb = ax.hexbin(
        d.aquacrop_t_ha, d.lightgbm_monotone, gridsize=50, cmap="Blues", mincnt=1, bins="log", lw=0
    )
    lim = [0, max(d.aquacrop_t_ha.max(), d.lightgbm_monotone.max()) * 1.03]
    ax.plot(lim, lim, color=INK2, lw=0.8, ls="--")
    ax.set_xlim(lim)
    ax.set_ylim(lim)
    ax.set_aspect("equal")
    ax.grid(False)
    ax.set_xlabel("AquaCrop yield (t/ha)")
    ax.set_ylabel("LightGBM yield (t/ha)")
    ax.set_title("Held-out test runs")
    cb = fig.colorbar(hb, ax=ax, shrink=0.7, pad=0.02)
    cb.set_label("runs", color=INK2)
    cb.outline.set_visible(False)
    t = m["metrics"]["test_all"]["lightgbm_monotone"]
    ax.text(
        0.04,
        0.96,
        f"MAE {t['mae_t_ha']:.3f} t/ha\nR² {t['r2']:.3f}\nn {t['n']:,}",
        transform=ax.transAxes,
        va="top",
        color=INK,
        fontsize=8,
    )
    _save(
        fig, "04_predictions", "Test = last 5 seasons + every season of the held-out weather point."
    )


NAMES = {
    "lightgbm_monotone": "LightGBM, monotone",
    "lightgbm_unconstrained": "LightGBM, unconstrained",
    "ridge": "Ridge on the same features",
    "jensen_fao33_given_potential": "Jensen / FAO-33 (given potential)",
}
SUBSETS = {
    "test_all": ("all test runs", S1),
    "test_future_seasons": ("future seasons", S2),
    "test_unseen_point": ("unseen weather point", S3),
}


def model_compare() -> None:
    m = _json(REPORTS / "model.json")
    if m is None:
        return print("skip model compare: run `aab model train`")
    fig, ax = plt.subplots(figsize=(6.4, 3.0))
    order = list(NAMES)
    for k, (sub, (lab, col)) in enumerate(SUBSETS.items()):
        x = [m["metrics"][sub][n]["mae_t_ha"] for n in order]
        y = np.arange(len(order)) + (k - 1) * 0.22
        ax.scatter(x, y, s=40, color=col, edgecolor="white", linewidth=1.5, zorder=3, label=lab)
        if k == 0:
            for v, yy in zip(x, y, strict=True):
                ax.text(v + 0.006, yy, f"{v:.3f}", va="center", fontsize=7, color=INK)
    ax.set_yticks(range(len(order)))
    ax.set_yticklabels([NAMES[n] for n in order])
    ax.invert_yaxis()
    ax.set_xlim(0, None)
    ax.grid(axis="y", visible=False)
    ax.set_xlabel("mean absolute error vs AquaCrop (t/ha)")
    ax.set_title("Surrogate accuracy against baselines", pad=22)
    ax.legend(
        loc="lower left", bbox_to_anchor=(0, 1.0), ncol=3, handletextpad=0.2, borderaxespad=0.2
    )
    _save(fig, "05_model_compare")


def shap_importance() -> None:
    m = _json(REPORTS / "model.json")
    if m is None:
        return print("skip shap: run `aab model train`")
    imp = pd.Series(m["shap_mean_abs"]).sort_values().tail(15)
    fig, ax = plt.subplots(figsize=(6.4, 3.8))
    ax.barh(imp.index, imp.values, color=S1, height=0.62)
    for i, v in enumerate(imp.values):
        ax.text(v, i, f" {v:.3f}", va="center", fontsize=7, color=INK2)
    ax.grid(axis="y", visible=False)
    ax.set_xlabel("mean |SHAP| (t/ha)")
    ax.set_title("What drives the predicted yield (top 15 features)")
    _save(
        fig,
        "06_shap",
        "Stages: est(ablishment), till(ering), stem, flow(ering), early_fill, senescence. supply = (net irrigation + rain) / reference ET.",
    )


def shap_dependence() -> None:
    m = _json(REPORTS / "model.json")
    if m is None:
        return print("skip shap dependence: run `aab model train`")
    dep = m["shap_dependence"]
    fig, axes = plt.subplots(1, len(dep), figsize=(1.9 * len(dep) + 0.6, 2.4), sharey=True)
    for ax, (f, d) in zip(np.atleast_1d(axes), dep.items(), strict=True):
        ax.scatter(d["x"], d["shap"], s=4, color=S1, alpha=0.35, lw=0)
        ax.axhline(0, color=INK2, lw=0.6)
        ax.set_title(f, fontsize=8)
    np.atleast_1d(axes)[0].set_ylabel("SHAP (t/ha)")
    fig.suptitle(
        "Effect of the top features", x=0.01, ha="left", fontsize=10, fontweight="bold", color=INK
    )
    fig.tight_layout()
    _save(fig, "07_shap_dependence")


def regret() -> None:
    r = _json(REPORTS / "regret.json")
    if r is None:
        return print("skip regret: run `aab model regret`")
    rows = pd.DataFrame([{"budget": int(b), **v} for b, v in r["regret"].items()]).sort_values(
        "budget"
    )
    fig, ax = plt.subplots(figsize=(6.4, 3.0))
    ax.plot(rows.budget, rows.mean_t_ha, color=S1, lw=1.6, marker="o", ms=5, label="mean")
    ax.plot(rows.budget, rows.p90_t_ha, color=S2, lw=1.6, marker="s", ms=5, label="90th percentile")
    ax.set_xlabel("turn budget (most turns allowed in the season)")
    ax.set_ylabel("yield lost vs AquaCrop's best (t/ha)")
    ax.set_ylim(0, max(0.05, rows.p90_t_ha.max() * 1.25))
    ax.set_xticks(rows.budget)
    ax.set_title("Decision regret: choosing schedules with the surrogate")
    ax.legend(loc="upper right")
    _save(
        fig,
        "08_regret",
        f"{r['cases']} held-out cases x up to {r['options_per_case']} options, every option re-run in "
        f"AquaCrop ({r['aquacrop_runs']:,} runs). Rank correlation (Spearman) model vs AquaCrop: "
        f"{r['spearman_mean']:.3f} mean; {r['spearman_future_seasons']:.3f} future seasons, "
        f"{r['spearman_unseen_point']:.3f} unseen weather point. Trusting the model keeps "
        f"{rows.mean_share_of_best.min():.1%}-{rows.mean_share_of_best.max():.1%} of the best yield on average.",
    )


STRATS = {
    "warabandi": "warabandi (status quo)",
    "warabandi_pooled": "warabandi, pooled turns",
    "equal_depth": "equal depth",
    "aabflow_a0": "AabFlow, max production",
    "aabflow_a08": "AabFlow, fair share 0.8",
    "hindsight": "hindsight (upper bound)",
}
CASES = {"normal": ("full supply", S1), "cut20": ("20% cut", S2), "cut40": ("40% cut", S3)}


def backtest() -> None:
    b = _json(REPORTS / "backtest.json")
    if b is None:
        return print("skip backtest: run `aab plan backtest`")
    allr = b["all"]
    fig, axes = plt.subplots(1, 2, figsize=(7.8, 3.2), sharey=True)
    order = [s for s in STRATS if any(k.endswith("/" + s) for k in allr)]
    y = np.arange(len(order))
    for k, (case, (lab, col)) in enumerate(CASES.items()):
        prod = [
            allr.get(f"{case}/{s}", {}).get("production_vs_warabandi", np.nan) * 100 for s in order
        ]
        th = [allr.get(f"{case}/{s}", {}).get("tail_head_ratio", np.nan) for s in order]
        off = y + (k - 1) * 0.22
        axes[0].scatter(
            prod, off, s=36, color=col, edgecolor="white", linewidth=1.5, zorder=3, label=lab
        )
        axes[1].scatter(th, off, s=36, color=col, edgecolor="white", linewidth=1.5, zorder=3)
    axes[0].axvline(0, color=INK2, lw=0.6)
    axes[1].axvline(1, color=INK2, lw=0.6, ls="--")
    axes[0].set_xlabel("production vs warabandi (%)")
    axes[1].set_xlabel("tail / head mean yield")
    axes[0].set_yticks(y)
    axes[0].set_yticklabels([STRATS[s] for s in order])
    axes[0].invert_yaxis()
    for ax in axes:
        ax.grid(axis="y", visible=False)
    axes[0].legend(loc="lower left", bbox_to_anchor=(0, 1.0), ncol=3, handletextpad=0.2)
    fig.suptitle(
        "Backtest: the same outlet water, different schedules",
        x=0.01,
        y=1.06,
        ha="left",
        fontsize=10,
        fontweight="bold",
        color=INK,
    )
    fig.tight_layout()
    s0, s1 = b["seasons"][0], b["seasons"][-1]
    _save(
        fig,
        "09_backtest",
        f"Mean over seasons {s0}-{s0 + 1 - 2000:02d} to {s1}-{s1 + 1 - 2000:02d}; every schedule scored in "
        "AquaCrop on the season's actual weather.",
    )


def fields() -> None:
    f = path("fields", "fields.parquet")
    if not f.exists():
        return print("skip fields: run `aab fields build`")
    import geopandas as gpd

    g = gpd.read_parquet(f)
    fig, axes = plt.subplots(1, 2, figsize=(8.0, 3.6), gridspec_kw={"width_ratios": [1.2, 1]})
    ax = axes[0]
    col = np.where(g.wheat, S1, "#c9c9c9")
    g.plot(ax=ax, color=col, edgecolor="white", linewidth=0.1)
    ax.set_axis_off()
    ax.set_title(f"{len(g):,} delineated fields (blue: wheat)")
    ax = axes[1]
    ax.hist(g.area_ha.clip(upper=4), bins=40, color=S1)
    ax.axvline(0.405, color=INK2, lw=0.8, ls="--")
    ax.text(0.43, ax.get_ylim()[1] * 0.92, "1 killa (1 acre)", fontsize=7, color=INK2)
    ax.set_xlabel("field area (ha, clipped at 4)")
    ax.set_ylabel("fields")
    ax.set_title("Field sizes")
    fig.tight_layout()
    _save(fig, "10_fields")


ALL: dict[str, Callable[[], None]] = {
    "calibration": calibration,
    "ndvi": ndvi,
    "water_response": water_response,
    "predictions": predictions,
    "model_compare": model_compare,
    "shap": shap_importance,
    "shap_dependence": shap_dependence,
    "regret": regret,
    "backtest": backtest,
    "fields": fields,
}


def run(only: list[str] | None = None) -> None:
    for name, fn in ALL.items():
        if not only or name in only:
            fn()
