# AabFlow architecture

AabFlow maps every field in a canal-irrigated area from satellite imagery, shows which fields are
short on water, and plans canal turns so each watercourse grows the most wheat without starving
the fields at the tail.

Scope of v1: Rabi wheat, one 10 × 11 km canal-colony area on the Toba Tek Singh / Jhang border
(Lower Chenab command, Punjab, Pakistan), canal water only. Every number in the app comes from a
pipeline stage (an `aab` command); nothing is typed in by hand.

Runs on CPU only. During development a GPU is used only where it was measured to be faster;
nothing measured faster on one here (see docs/REPORT.md §2).

---

## 1. Product

One workspace, no tabs. The map and the season strip stay on screen; the panel on the right
follows what you click, and its breadcrumbs (whole area › watercourse › field) step back out.
Canal supply (100 / 80 / 60%) and sharing (most wheat / fair share) sit in the header, so every
view answers for the same scenario.

| Panel | Question it answers | Content |
|---|---|---|
| Whole area | How should the canal water be split this season? | Gain over warabandi, totals, yield along the watercourse (head / middle / tail), a sortable table of watercourses. Map coloured by gain, turns, yield or relative yield; or, from the satellite, by sowing date, NDVI, position or layout. |
| Watercourse | Who gets water when? | Outlet flow, farthest field, solver status; the weekly turn sheet (order, field, day and time, duration, m³) with a printable A4 sheet for the outlet and the season as CSV; re-planning at any canal supply. Other fields dim on the map. |
| Field | What does this field get, and why? | Turns and predicted yield against warabandi, water at the field, soil and sowing from the satellite, and its NDVI curve with the planned turns on the strip. |
| How well it works (report, opened over the workspace) | Does it work, and can I trust the model? | Backtest of six allocation rules over 16 past seasons and three supply cases, scored by AquaCrop on real weather. Model card: errors on future seasons and an unseen weather point against baselines, SHAP importance, interval coverage. Crop-model calibration. Choosing options (regret). Assumptions. |

Users: a water user association or irrigation/extension officer for a few watercourses, and anyone
checking the method.

### UI rules

Flat surfaces, 1 px hairlines, square corners (2 px at most), no shadows, no gradients, no glows,
no pill-shaped controls or badges. One accent: canal blue `#1f5fd1`, used for water and the
current plan. Selection is shown in ink, not in the accent. Greens are only for yield and
vegetation, brick red only for losses. Map lines are the exception, so they can be told apart:
canals green, watercourses (ditches, outlets and the dashed edge of the land they serve) red. Categorical data colours are checked for colour-blind
separation.

One typeface, Archivo, on its width axis: expanded for the wordmark, condensed with tabular
figures for numbers, normal width for text. Type scale 11 / 12 / 14 / 18 / 24 / 36 px. Labels in
sentence case. Real imagery (slightly desaturated) under every map.

Layout: the map fills the screen, the panel on the right answers the current question, and a
**season strip** under the map shares one time axis (September to April) across views. It shows
wheat sown per week (colour by sowing), planned water for wheat per week (plan colours), a
watercourse's weekly water against its outlet (pick a week for the turn sheet), and a field's
NDVI curve with its sowing date and water turns when a field is selected. The canal closure is
hatched across it, and its bottom rows hold the imagery dates you can put on the map.

Controls are React Aria Components (accessible, unstyled) with styles of our own: segmented
toggles, a sectioned select, popovers, a side sheet, breadcrumbs, switches, sliders, tooltips,
and a sortable selectable table.

---

## 2. Pipeline

```
 Sentinel-2 L2A (Earth Search STAC) ─┬─► 8 clear dates, natural + false colour ─► Delineate Anything v2
                                     │                                           │ one GeoPackage per scene
 ESA WorldCover 2021 (cropland) ─────┼─────────────────────────────► fuse dates ─► square to the killa grid
                                     │                                           │
                                     └─► NDVI time series (Jul–Apr) ─► wheat flag, sowing date, stress
 SoilGrids 250 m (sand, clay, SOC) ─────────────────────────────────► soil per field
 OpenStreetMap canals + ditches ────────────────────────────────────► command, outlet, distance
                                                                                 ▼
                                                                    data/fields/fields.parquet
 Open-Meteo ERA5 daily weather 1980–2025, 6 points
        │
        ▼
 AquaCrop-OSPy ◄── CCx from Sentinel-2, WP and HI0 fitted to Punjab CRS district yields
        │
        ▼  200k Sobol-sampled seasons (soil, sowing, moisture, efficiency, irrigation, closure)
 data/sim/runs.parquet
        │
        ▼
 LightGBM yield model, monotone in water ◄── baselines: Jensen/FAO-33, ridge, unconstrained GBM
        │
        ▼
 Planner: 1024 options per field type ─► scored in one batch ─► CP-SAT per command ─► turn sheet
        │                                                                           │
        ▼                                                                           ▼
 Backtest (AquaCrop on real weather, 16 seasons)                       FastAPI ─► React + MapLibre
```

Each stage is one `aab <command>`; tunables live in `params.yaml`.

| Stage | Command | Output |
|---|---|---|
| weather | `aab data weather` | `data/weather/<point>.parquet` |
| osm | `aab data osm` | `data/osm/waterways.geojson` |
| sentinel2 | `aab data sentinel2` | `data/s2/raw.nc`, `data/s2/ndvi.nc`, `data/s2/scenes/*.tif` |
| soil | `aab data soil` | `data/soil/soilgrids.tif` |
| landcover | `aab data landcover` | `data/landcover/worldcover.tif` |
| yields | `aab data yields` | `data/reference/crs_wheat_yield.csv` (+ source PDFs) |
| delineate | `aab fields delineate` | `data/fields/raw/<scene>.gpkg` |
| fields | `aab fields build` | `data/fields/{fields,commands,ndvi_obs,ndvi_curve}.parquet` |
| calibrate | `aab crop calibrate` | `data/crop/calibration.json` |
| simulate | `aab crop simulate` | `data/sim/runs.parquet` |
| train | `aab model train` | `models/yield.txt`, `reports/model.json` |
| plan | `aab plan season` | `data/plan/<case>_a<alpha>/*.parquet`, `data/plan/summary.json` |
| backtest | `aab plan backtest` | `data/plan/backtest.parquet`, `reports/backtest.json` |
| web | `aab web-export` | `data/web/` (GeoJSON, imagery overlays) |

---

## 3. Fields

**Imagery.** Sentinel-2 L2A from Earth Search (`sentinel-2-l2a`, AWS COGs), loaded with
`odc-stac` at 10 m in UTM 43N, Jul 2024 – Apr 2025, scenes under 40% cloud. Raw digital numbers
are cached in `data/s2/raw.nc`. Clouds are masked with the SCL band (classes 4–7 kept). Whether a
scene's values carry the +1000 reflectance offset is read off the data (darkest clear blue pixels
near 100–300 without it, 1100–1300 with it), because the catalogue metadata is wrong for these
scenes.

**Detection.** Delineate Anything v2 (YOLO instance segmentation, AGPL-3.0) on the 8 clear dates
spread furthest apart in time, each in natural colour and false colour (NIR, red, green),
super-resolved ×4 before inference. It runs in its own environment: `vision/.venv` (CPU PyTorch,
what the app ships with) or `vision/.venv-gpu` (CUDA 13), used automatically when its install
completed (`setup.sh` marks a finished environment with `.ready`). Detection is resumable: a
scene counts as done once `<scene>.simp.gpkg` exists, `--scene` picks scenes, and each
single-scene run gets its own work folder so several can run side by side.

**Fusion.** Polygons from different dates are matched when each contains the other's
representative point and their IoU ≥ 0.5, then grouped (union-find). A field is kept when it
appears on at least 2 distinct dates; its outline is the 2 m pixel-wise majority of the group.
Overlaps go to the field seen on more dates.

**Cleanup.**
- Drop fields under 50% cropland (ESA WorldCover class 40).
- Square to the survey grid. Canal-colony land was laid out as murabbas (25 acres, about
  335 × 302 m) of 25 killas (1 acre, about 67 × 60 m). The grid angle is the area-weighted
  circular mean of field orientations; fields with rectangularity ≥ 0.85 within 6° of it become
  grid-aligned rectangles of the same area.
- Minimum area 0.2 ha, so half-killas are kept.

**Accuracy.** `aab fields evaluate` always reports consistency: each final field's best IoU
against every scene's raw detections, and the share of fields matched (IoU ≥ 0.5) in at least
half the scenes. That measures stability, not correctness. Accuracy needs hand-drawn fields in
`data/labels/fields_labels.gpkg` (layers `fields` and `extent`): precision, recall and F1 at
IoU ≥ 0.5 (one-to-one, best IoU first), median IoU, median area error. Until labels exist the app
says accuracy is not measured.

**Field attributes.**

| Attribute | Method |
|---|---|
| Area | Projected area (EPSG:32643) |
| NDVI curve | Median NDVI inside the field on dates with ≥ 50% of its pixels clear; daily interpolation + Savitzky–Golay (31 days, order 2) |
| Wheat | Rule on the curve: ≤ 0.4 in November, peak ≥ 0.5 between 1 Feb and 25 Mar, ≤ 0.4 by 30 Apr |
| Sowing date | First day the curve reaches 20% of its seasonal amplitude, minus 25 days (emergence), within 15 Oct – 15 Jan |
| Stress | Feb–mid-Mar NDVI as a robust z-score among wheat fields sown the same week |
| Soil | SoilGrids sand, clay, organic carbon; 0–30 cm depth-weighted; gaps filled from the nearest cell |
| Weather series | Nearest of the 6 weather points |
| Command, outlet, distance | Fields within 300 m of an OSM `waterway=ditch` use it: the outlet is the ditch end nearest a canal, distance is chainage along the ditch plus the offset to the field. Every other field gets an estimated command: KMeans on field centroids weighted by area, one command per ~150 ha (the size of a typical watercourse command); the outlet is the hull point nearest an OSM canal; distance is the Manhattan distance in grid-rotated coordinates, since watercourses follow field boundaries. |
| Position, turn order | Head / middle / tail thirds by distance within the command; turns run head to tail |

---

## 4. Crop simulation

**Engine.** AquaCrop-OSPy 3.1 (`WheatGDD`). Soil from texture (`add_layer_from_texture`, organic
matter = 1.724 × SOC). Weather: Open-Meteo ERA5 daily max/min temperature, precipitation and
FAO-56 reference ET, 1980–2025, at 6 points across Toba Tek Singh, Jhang, Faisalabad, Kamalia
and Chiniot. One run takes ~0.15 s; runs go through joblib on every core in resumable shards.

**Calibration.** Default parameters give ~9 t/ha with good irrigation; the district reports
3.3–3.9 t/ha (Punjab Crop Reporting Service final Rabi estimates, 2015-16 to 2024-25, parsed from
the published PDFs and checked against production ÷ area).
- Canopy size is measured, not fitted: CCx = 1.26 × NDVI − 0.18 (Trout et al. 2008) at the
  median Feb–Mar NDVI of wheat pixels in the area.
- WP and HI0 are fitted with Optuna so that typical practice (sowing 20 Nov, 5 × 75 mm at
  22/50/75/95/115 days, efficiency 0.6, 60% starting moisture) reproduces district yields in
  2015–2020. 2021–2024 are held out. AquaCrop's dry yield is compared at 12% grain moisture.
- This fixes the yield level for the district; it does not make each field accurate.

**Training data design.** Scrambled Sobol sample, 200k seasons:

| Input | Range |
|---|---|
| Season | 1981-82 … 2024-25 |
| Weather point | 6 points |
| Sand / clay / SOC | Range observed in the area, widened by 25% of its span each side |
| Sowing date | 1 Nov – 20 Dec |
| Starting soil water | 30–90% of available water |
| Application efficiency | 0.45–0.85 |
| Irrigation | 0–3 turns in each of 5 growth blocks (days after sowing 0–28, 28–56, 56–84, 84–112, 112–140), 30–100 mm per block, snapped to the field's weekly turn day; turns inside a 0–5 week canal closure from 26 Dec are dropped |

Outputs per run: dry yield, potential yield, irrigation, ET, harvest day. Failed runs are kept
with their error, never dropped silently.

---

## 5. Yield model

**Target.** Dry grain yield (t/ha). Relative yield for fairness is computed in the planner
against the model's own prediction for the field type's best option, so no simulator output is
ever a model input.

**Features** (42, from the schedule and weather only). Growth stages by growing degree days from
sowing, with bounds from the crop parameters, so they move with the sowing date and the season's
heat: establishment (0–400), tillering (400–800), stem extension (800 – start of yield
formation), flowering, grain fill. Per stage: net irrigation (gross × efficiency), rain,
reference ET, supply ratio (net irrigation + rain) / ET0, longest dry spell (days without a turn
or ≥ 5 mm rain), days in stage. Season: hot days (Tmax ≥ 32 °C) in flowering and grain fill,
frost days at flowering, totals, number of turns. Field: sowing day, starting moisture,
efficiency, sand, clay, SOC.

**Model.** LightGBM, L2 objective (L1 does not allow monotone constraints), monotone constraints (`advanced` method): +1 on every
irrigation and supply feature, season irrigation, starting moisture and efficiency; −1 on every
dry-spell length. More water can never lower a prediction, which the CP-SAT capacity trade-off
relies on. Optuna (TPE, 40 trials, median pruning) on 3 season-grouped folds of the training
seasons, five trials side by side at 4 threads each. LightGBM on ≤ 200k rows scales poorly past
~4 threads, and the OpenCL GPU build was 2× slower than the CPU here, so training is CPU-only.
Features are cached under a hash of each run's inputs, so a larger simulation only builds
features for the new runs.

**Validation.**
- Test set fixed before fitting: the last 5 seasons, plus every season of the held-out weather
  point (Chiniot). Never used for fitting, tuning or interval calibration.
- Metrics on each test subset: MAE, nMAE, RMSE, bias, R², Spearman.
- 80% intervals by split-conformal calibration on 5-fold season-grouped out-of-fold residuals;
  coverage reported on the test set.
- SHAP mean |value| and dependence on test rows.

**Baselines.**
- Jensen / FAO-33 stage-wise water production: RY = Π min(1, supply_s / cap)^λ_s, λ fitted by
  non-negative least squares, and given AquaCrop's own potential yield (an advantage the main
  model does not get).
- Ridge regression on the same features.
- LightGBM without monotone constraints.

---

## 6. Planner

Per command c, wheat fields i ∈ c.

| Symbol | Meaning | Source |
|---|---|---|
| A_i | Field area (ha) | fields |
| L_i | Distance from outlet (km) | fields |
| f_i = exp(−k · L_i) | Share of outlet water reaching the field | k = 0.15 per km (assumed) |
| Q_c = q · A_c · s | Outlet discharge (m³/s) | q = 0.21 L/s/ha (≈ 3 cusecs per 1000 acres, assumed), s = supply case |
| d_w | Days the canal runs in week w | closure 26 Dec – 20 Jan (assumed) |

**Options.** 0–3 turns in each of the 5 growth blocks: 4⁵ = 1024 options, the same space the
training data covers. Each turn puts D = 65 mm on the field. Turns in a block are spread evenly
over the block's open days; an option that cannot fit is refused.

**Scoring.** Wheat fields are grouped into types (weather point, sowing week, one of 6 KMeans soil
classes). Every type × feasible option × outlook season goes through the model in one batch. The
outlook is the 10 seasons before the planned one, so a plan never sees its own weather. Options
that use at least as much water in every week as another option for no more yield are dropped.
Relative yield = yield ÷ the type's best option.

**Solve (OR-Tools CP-SAT, one model per command, commands in parallel).**
- Exactly one option per field.
- Weekly capacity: Σ_i turns_i,w · D · A_i · 10 / f_i ≤ Q_c · (wheat area ÷ command area) ·
  86400 · d_w. Other crops keep their area share of the flow.
- Fairness in two stages: (1) z* = max z s.t. RY_i ≥ z for every field; (2) maximise Σ A_i · Ŷ_i
  s.t. RY_i ≥ α · z*, starting from the stage-1 solution. α = 0 is pure production.
- Integer coefficients (kg, m³, RY × 1000); 4 workers per command, 10 s limit, 0.2% gap.

**Turn sheet.** Each week the whole outlet flow goes to one field at a time, head to tail, as in
warabandi. Minutes = outlet m³ ÷ Q_c ÷ 60, cumulative from Monday 06:00 (or from the canal
reopening). Live re-planning re-solves one command at any supply in seconds.

---

## 7. Backtest

For each of the 16 seasons up to the planned one, and each supply case (100 / 80 / 60%), on the
same fields:

| Strategy | Rule |
|---|---|
| `warabandi` | Status quo: a weekly turn proportional to area, so every field gets q × s × week at the outlet, less watercourse losses, every week of its season |
| `warabandi_pooled` | The same water, saved up into full 65 mm turns |
| `equal_depth` | Pooled turns, with losses made up so every field gets the same depth |
| `aabflow_a0` | The planner, max production, planned from the 10 previous seasons |
| `aabflow_a08` | The planner, fair share α = 0.8 |
| `hindsight` | `aabflow_a08` planned with the season's actual weather (upper bound) |

Each field's schedule is scored with AquaCrop on the season's real weather (one run per unique
type × sowing × schedule). Metrics: total production, mean yield, worst-field and bottom-10%
relative yield (to AquaCrop's water-unlimited potential), tail ÷ head yield, outlet water, kg per
m³. Seasons the yield model never trained on are reported separately.

---

## 8. Stack

| Area | Tools |
|---|---|
| Python | Python 3.12, uv, ruff, pytest |
| Pipeline | Typer CLI `aab`, settings in `params.yaml` |
| Geo | GeoPandas, Shapely 2, rasterio, rioxarray, pystac-client, odc-stac |
| Vision | Delineate Anything v2 (ultralytics), PyTorch 2.16 CPU; CUDA 13 build optional |
| Crop model | AquaCrop-OSPy 3.1, joblib |
| ML | LightGBM, scikit-learn, Optuna, SHAP |
| Optimisation | OR-Tools CP-SAT |
| API | FastAPI, Pydantic, uvicorn |
| Web | React 19, TypeScript, Vite, MapLibre GL, ECharts, React Aria Components, Tailwind CSS 4, Archivo (Fontsource) |
| Run | Docker (CPU only): `app` serves API + web over the pipeline outputs |

---

## 9. Repository layout

```
aabflow/
  ARCHITECTURE.md  README.md
  pyproject.toml  uv.lock  params.yaml  Dockerfile  compose.yaml  start.cmd
  src/aabflow/
    config.py  geo.py  cli.py  webexport.py
    data/     weather, sentinel2, osm, rasters (soil, landcover), yields
    fields/   delineate, fuse, regularize, attributes, layout, build, evaluate
    crop/     aquacrop, calibrate, design, simulate
    model/    features, baselines, train
    plan/     options, score, solve, run (season + turn sheet), season, backtest
    api/      main.py
  vision/     setup.sh (CPU or GPU environment, weights)
  web/        React app
  tests/
  data/  models/  reports/   (pipeline outputs, committed)
```

---

## 10. Assumptions and limits

Shown in the app where they apply.

- OpenStreetMap maps only a few watercourses here; the rest of the commands are estimated from
  field layout and the canal network.
- Water allowance, watercourse loss rate and closure dates are assumptions in `params.yaml`.
- Canal water only. Most farmers here top up from tubewells; that is the next step.
- The crop model is calibrated to the district yield level, not to individual fields.
- Wheat and sowing dates come from an NDVI phenology rule, not ground truth.
- The model plans with an outlook of past seasons; the backtest measures what that costs against
  hindsight.
- Delineate Anything is AGPL-3.0, so this project is AGPL-3.0.

After v1: tubewell top-ups with pumping cost, cotton in Kharif, lining and levelling what-ifs.
