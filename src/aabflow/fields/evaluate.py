"""Field boundary accuracy against hand-drawn labels.

Labels: data/labels/fields_labels.gpkg, polygons drawn over imagery inside one or more
rectangles in layer "extent" (only detections inside an extent are scored). A detection and a
label match when their IoU is at least `fields.match_iou`, one to one, best IoU first.

Without labels there is no accuracy to report, so only consistency is written: how well each
final field agrees with what Delineate found in every individual scene (best IoU per scene).
Consistency is stability across dates, not correctness.

Writes reports/fields.json: `consistency` always; `accuracy` (precision, recall, F1, median IoU,
median relative area error) only when labels exist.
"""

from __future__ import annotations

import json

import geopandas as gpd
import numpy as np

from aabflow.config import REPORTS, ROOT, params, path
from aabflow.geo import crs


def match(det: gpd.GeoDataFrame, lab: gpd.GeoDataFrame, thr: float) -> list[tuple[int, int, float]]:
    pairs = []
    li, di = det.sindex.query(lab.geometry, predicate="intersects")
    for a, b in zip(li, di, strict=True):
        g1, g2 = lab.geometry.iloc[a], det.geometry.iloc[b]
        inter = g1.intersection(g2).area
        iou = inter / (g1.area + g2.area - inter)
        if iou >= thr:
            pairs.append((a, b, iou))
    pairs.sort(key=lambda p: -p[2])
    used_l, used_d, out = set(), set(), []
    for a, b, iou in pairs:
        if a in used_l or b in used_d:
            continue
        used_l.add(a)
        used_d.add(b)
        out.append((a, b, iou))
    return out


def consistency(det: gpd.GeoDataFrame) -> dict:
    """Best IoU of each final field against each scene's raw detections."""
    import shapely

    raw = sorted(
        p for p in path("fields", "raw", "x").parent.glob("*.gpkg") if ".simp." not in p.name
    )
    best = np.zeros((len(det), len(raw)))
    for j, f in enumerate(raw):
        g = gpd.read_file(f).to_crs(crs())
        a, b = g.sindex.query(det.geometry, predicate="intersects")
        if not len(a):
            continue
        ga, gb = det.geometry.values[a], g.geometry.values[b]
        inter = shapely.area(shapely.intersection(ga, gb))
        iou = inter / (shapely.area(ga) + shapely.area(gb) - inter)
        np.maximum.at(best[:, j], a, iou)
    thr = params()["fields"]["match_iou"]
    hit = (best >= thr).mean(axis=1)
    return {
        "scenes": [f.stem for f in raw],
        "match_iou": thr,
        "median_best_iou": float(np.median(best)),
        "median_share_of_scenes_matched": float(np.median(hit)),
        "fields_matched_in_half_or_more": float((hit >= 0.5).mean()),
        "share_matched_hist": np.histogram(hit, bins=10, range=(0, 1))[0].tolist(),
    }


def evaluate() -> None:
    det_all = gpd.read_parquet(path("fields", "fields.parquet"))
    out: dict = {"n_fields": len(det_all), "consistency": consistency(det_all), "accuracy": None}
    f = path("labels", "fields_labels.gpkg")
    if not f.exists():
        out["accuracy_note"] = (
            f"no hand-drawn labels at {f.relative_to(ROOT)}: accuracy not measured"
        )
        REPORTS.mkdir(exist_ok=True)
        (REPORTS / "fields.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
        print(json.dumps(out, indent=1))
        return
    lab = gpd.read_file(f, layer="fields").to_crs(crs())
    ext = gpd.read_file(f, layer="extent").to_crs(crs()).union_all()
    det = gpd.read_parquet(path("fields", "fields.parquet"))
    det = det[det.representative_point().within(ext)].reset_index(drop=True)
    lab = lab[lab.representative_point().within(ext)].reset_index(drop=True)
    m = match(det, lab, params()["fields"]["match_iou"])
    tp = len(m)
    precision = tp / max(len(det), 1)
    recall = tp / max(len(lab), 1)
    area_err = [
        abs(det.geometry.iloc[b].area - lab.geometry.iloc[a].area) / lab.geometry.iloc[a].area
        for a, b, _ in m
    ]
    out["accuracy"] = {
        "n_labels": len(lab),
        "n_detections": len(det),
        "matched": tp,
        "precision": precision,
        "recall": recall,
        "f1": 2 * precision * recall / max(precision + recall, 1e-9),
        "median_iou": float(np.median([iou for *_, iou in m])) if m else None,
        "median_area_error": float(np.median(area_err)) if m else None,
        "label_area_ha": float(lab.area.sum() / 1e4),
    }
    REPORTS.mkdir(exist_ok=True)
    (REPORTS / "fields.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps(out, indent=1))
