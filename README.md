# AabFlow

Canal water scheduling for wheat in Punjab. AabFlow maps every field from Sentinel-2, predicts
how each one's yield responds to the timing of canal turns, and splits a watercourse's weekly
water across fields to maximise production without starving the tail. It prints the result as a
turn sheet, the same format farmers already use for *warabandi*.

- **Map:** delineated fields (Delineate Anything v2 on Sentinel-2), wheat and sowing date from
  NDVI, soil, and the watercourse each field is on.
- **Plan:** one HiGHS LP/MILP solve per watercourse command over 1,024 turn schedules per field type.
  Fairness is set by α, and the canal supply can be cut and re-planned live.
- **Results:** backtest against warabandi on past seasons, model accuracy against AquaCrop,
  decision regret, crop calibration against district yields, and field delineation quality.

How it was built and what went wrong along the way: [docs/REPORT.md](docs/REPORT.md).
The design: [ARCHITECTURE.md](ARCHITECTURE.md).

## Headline results

Across 16 historical Rabi seasons (2009–10 to 2024–25, ~71,000 AquaCrop evaluations on real
weather) over 5,948 wheat fields (3,136 ha) across 44 watercourses:

| Supply case | Warabandi | Warabandi (pooled) | AabFlow (fair α=0.8) | AabFlow (max α=0) | Hindsight (α=0.8) |
|---|---:|---:|---:|---:|---:|
| Full supply (100%) | 5,293 t | 6,092 t (+15.1%) | **6,666 t (+25.9%)** | 6,738 t (+27.3%) | 6,793 t (+28.4%) |
| 20% canal cut (80%) | 4,669 t | 5,237 t (+12.2%) | **6,138 t (+31.5%)** | 6,217 t (+33.1%) | 6,235 t (+33.5%) |
| 40% canal cut (60%) | 4,205 t | 4,719 t (+12.2%) | **5,559 t (+32.2%)** | 5,629 t (+33.9%) | 5,619 t (+33.6%) |

- On the 5 seasons held out from surrogate training (2020–2024), fair-share AabFlow delivers
  **+27.8% / +37.0% / +38.8%** over warabandi at 100 / 80 / 60% supply — within 1% of
  oracle-weather hindsight.
- Monotone LightGBM surrogate: **0.076 t/ha MAE (3.0% nMAE), R² 0.964, bias +0.005 t/ha**
  on 52,271 held-out runs; 80% conformal interval **±0.122 t/ha** (81.2% coverage); decision
  regret rank correlation **0.955** (97.6%–99.6% of AquaCrop's best yield kept).

## Run it

The data, trained model and built web app are in the repo, so a clone runs straight away, on CPU.
No API keys are needed. Pick one of the two ways:

### With Docker (any OS)

```powershell
git clone https://github.com/Sanehaakhtar/ML_Project.git
cd ML_Project
.\start                    # Windows: builds, starts and opens http://127.0.0.1:8000
```

On Linux or macOS use `docker compose up -d --build` instead of `.\start`.
Also: `.\start stop`, `.\start logs`, `.\start test`. Run `.\start` again after editing code.

### Without Docker, on Windows

```powershell
.\start-windows.bat        # installs uv + Python deps on first run, serves http://127.0.0.1:8000
```

To edit the React UI with live reload (Node 22/24), keep the app running and:

```powershell
cd web
npm ci
npm run dev                # proxies /api and /layers to 127.0.0.1:8000
npm run build              # refreshes web/dist, which is committed
```

### Linux / macOS

```bash
uv sync
(cd web && npm ci && npm run build)
uv run aab serve            # http://127.0.0.1:8000
```

Build the data from scratch (downloads ~1 GB; the simulation takes ~45 min on 20 cores):

```bash
uv run aab data weather && uv run aab data sentinel2 && uv run aab data soil
uv run aab data landcover && uv run aab data osm && uv run aab data yields
bash vision/setup.sh cpu    # Delineate Anything in its own venv (CPU torch)
uv run aab fields delineate && uv run aab fields build && uv run aab web-export
uv run aab crop calibrate && uv run aab crop simulate
uv run aab model train && uv run aab model regret
uv run aab plan season && uv run aab plan backtest
uv run aab figures          # reports/figures/*.png
```

All settings are in [params.yaml](params.yaml). Tests: `uv run pytest`.

## Layout

```
src/aabflow/
  data/      weather, sentinel2, rasters (soil, landcover), osm, yields (CRS PDFs)
  fields/    delineate, fuse, regularize, attributes, layout, build, evaluate
  crop/      aquacrop adapter, design (Sobol), simulate, calibrate
  model/     features, train, baselines, regret
  plan/      options, score, solve (HiGHS LP/MILP), run, season, backtest
  api/       FastAPI over the pipeline outputs
  figures.py report figures
web/         React + MapLibre + ECharts
vision/      Delineate Anything (vendored at a pinned commit) and its setup
```
