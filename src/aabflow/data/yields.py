"""District wheat yields from the Punjab Crop Reporting Service final Rabi estimates.

Each yearly report has a table "WHEAT (FINAL ESTIMATE ...) YIELD IN KGS / HECTARES" with the
current and the previous season per district. Writes data/reference/crs_wheat_yield.csv with
one row per district and season (sowing year), keeping the most recent report's value.
"""

from __future__ import annotations

import re
import subprocess
import time
from pathlib import Path

import httpx
import pandas as pd

from aabflow.config import params, path

BASE = "https://agripunjab.punjab.gov.pk/system/files/"
NAMES = [
    "Final%20Rabi%20Estimates%20{y}.pdf",
    "Final%20%20Rabi%20Estimates%20{y}.pdf",
    "FINAL%20RABI%20{y}.pdf",
]
REPORTS = [f"{y}-{str(y + 1)[2:]}" for y in range(2016, 2025)]
NUM = re.compile(r"\d+(?:\.\d+)?")


def fetch(dest: Path) -> list[tuple[str, Path, str]]:
    got = []
    for rep in REPORTS:
        f = dest / f"rabi_{rep}.pdf"
        if f.exists() and f.read_bytes()[:4] == b"%PDF":
            got.append((rep, f, ""))
            continue
        for name in NAMES:
            url = BASE + name.format(y=rep)
            try:
                r = httpx.get(
                    url, timeout=300, headers={"User-Agent": "Mozilla/5.0"}, follow_redirects=True
                )
            except httpx.HTTPError:
                time.sleep(5)
                continue
            if r.status_code == 200 and r.content[:4] == b"%PDF":
                f.write_bytes(r.content)
                got.append((rep, f, url))
                break
    return got


TABLES = ["area_000_acres", "production_000_t", "yield_maund_acre", "area_000_ha", "yield_kg_ha"]


def _row(row: str) -> tuple[str, list[float]] | None:
    m = re.match(r"\s*([A-Za-z][A-Za-z .]+?)\s{2,}(.*)", row)
    if not m or "DIV" in m.group(1).upper():
        return None
    nums = [float(x) for x in NUM.findall(m.group(2))]
    if len(nums) not in (4, 6, 9):
        return None
    return m.group(1).replace(" ", "").replace(".", "").lower(), nums[:6]


def _totals(nums: list[float]) -> tuple[float, float]:
    half = len(nums) // 2
    return nums[half - 1], nums[-1]  # (this season, last season) totals


def parse(pdf: Path, report: str) -> list[dict]:
    """Wheat is the first crop in every report, and each district appears in its five tables in
    the same order: area ('000 acres), production ('000 t), maunds/acre, area ('000 ha), kg/ha.
    The kg/ha row is taken as the fifth and kept only if it agrees with production / area.
    Header wording changes from year to year; this does not depend on it.
    """
    try:
        text = subprocess.run(
            ["pdftotext", "-layout", str(pdf), "-"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        ).stdout
    except FileNotFoundError as exc:
        raise SystemExit(
            "pdftotext (Poppler) not found on PATH. On Windows install via "
            "`winget install oschwartz10612.Poppler`, or use the prebuilt "
            "data/reference/crs_wheat_yield.csv."
        ) from exc
    first = int(report[:4])
    seen: dict[str, list[list[float]]] = {}
    for line in text.splitlines():
        r = _row(line)
        if r is None:
            continue
        name, nums = r
        rows = seen.setdefault(name, [])
        if len(rows) < len(TABLES):
            rows.append(nums)
    out = []
    for name, rows in seen.items():
        if len(rows) < len(TABLES):
            continue
        prod, ha, kg = rows[1], rows[3], rows[4]
        for k, season in ((0, first), (1, first - 1)):
            y = _totals(kg)[k]
            implied = _totals(prod)[k] / _totals(ha)[k] * 1000 if _totals(ha)[k] else float("nan")
            if not (abs(implied - y) <= 0.03 * y):
                continue
            out.append({"district_key": name, "season": season, "yield_kg_ha": y, "report": report})
    return out


def build() -> pd.DataFrame:
    raw = path("reference", "crs_pdfs", "x").parent
    rows, sources = [], {}
    for rep, f, url in fetch(raw):
        rows += parse(f, rep)
        sources[rep] = url
    df = (
        pd.DataFrame(rows)
        .sort_values("report")
        .drop_duplicates(["district_key", "season"], keep="last")
    )
    df = df.sort_values(["district_key", "season"])
    df.to_csv(path("reference", "crs_wheat_yield.csv"), index=False)
    key = params()["crop"]["calibration"]["district"].replace(" ", "").replace(".", "").lower()
    alias = {"tobateksingh": "ttsingh"}
    d = df[df.district_key == alias.get(key, key)]
    print(d[["season", "yield_kg_ha", "report"]].to_string(index=False))
    return df
