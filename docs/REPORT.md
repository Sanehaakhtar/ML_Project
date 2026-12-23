# AabFlow: how the ML was built

This report explains how the models were built and checked: what data went in, what each step
does, what went wrong along the way and how it was fixed. Every number comes from a pipeline
run in this repo. Every figure is drawn by `aab figures` from those runs' outputs into
`reports/figures/`. The design itself is in [ARCHITECTURE.md](../ARCHITECTURE.md).

## 1. The problem in one paragraph

Punjab canal water is shared by *warabandi*: each field on a watercourse gets a weekly turn in
proportion to its area, whatever its crop, soil, sowing date or the weather. Fields at the tail
of the watercourse lose more of their turn to seepage. AabFlow asks a different question: with
the same weekly water at the outlet, which fields should get which turns so that wheat
production is as high as possible without starving the tail? Answering that needs three things:

1. **The fields:** where they are, how big, whether they grow wheat, and when it was sown.
2. **The yield response:** how much a given schedule of turns yields on a given field in a
   given season.
3. **The allocation:** an optimiser that splits the outlet's weekly capacity across fields.

Step 2 is the ML core. AquaCrop is a well-tested crop water model, but at ~0.15 s per run it is
far too slow to score 1,024 schedules × every field type × 10 outlook seasons inside an
interactive planner. So AquaCrop is calibrated to the district and run 200,000 times over a
designed sample. A monotone LightGBM model trained on those runs acts as the fast surrogate.

## 2. Where each step runs

The shipped app runs on CPU only. During development each step went to whichever device was
measured to be faster:

| Step | Device | Why |
|---|---|---|
| Downloads (ERA5, Sentinel-2, SoilGrids, WorldCover, OSM, CRS PDFs) | this PC | network-bound |
| AquaCrop calibration and 200k-run simulation | this PC, 20 cores (joblib) | AquaCrop is single-threaded Python; no GPU version |
| Feature building | this PC, CPU | fully vectorized NumPy (~80k rows/s, 2.5 s for 200k rows) |
| LightGBM tuning and training | this PC, CPU | **measured**: on 200k rows, OpenCL GPU took 159 s, CPU 77 s. The data is too small for the GPU to pay off |
| Delineate Anything (YOLO instance segmentation) | this PC's CPU (two scenes side by side), with a Colab T4 helping | measured: the T4 VM finished 1 scene in ~14 min. The network itself is fast, but the run is dominated by CPU post-processing (masks to polygons at 4× super-resolution), and the VM has 2 vCPUs. This PC takes ~4 min per scene |
| HiGHS LP/MILP planner | this PC, 1 thread per command, commands in parallel (`ThreadPoolExecutor`) | LP + fractional sub-MILP + MILP solves each watercourse in 0.4–4 s on 1 core (runs cleanly on low-end CPUs too) |

On the CPU, LightGBM on ≤200k rows scales poorly past about four threads. So instead of one
20-thread fit, Optuna runs five trials side by side at four threads each, and the five
conformal folds train in parallel. Optuna also prunes a trial when it is worse than the median
after the same folds. Features are cached and keyed by a hash of each run's inputs, so
retraining on a bigger simulation only builds features for the new runs.

## 3. Data

| Source | What | Notes |
|---|---|---|
| Open-Meteo ERA5 archive | daily Tmax, Tmin, precipitation, FAO-56 ET0, 1980-10-01 to 2025-06-30, 6 points | fetched in 10-year chunks with retries; 16,344 days per point |
| Sentinel-2 L2A (Earth Search STAC) | 47 scenes Jul 2024 – May 2025, 10 m | 42 clear NDVI dates after the cloud and haze masks; 8 dates kept as RGB and false-colour scenes for delineation |
| SoilGrids 250 m | sand, clay, SOC (0–30 cm) | nodata masked, then nearest-filled; sand 35–49%, clay 20–29%, SOC 0.5–0.9% |
| ESA WorldCover 2021 | land cover | cropland (class 40) covers 70% of the area |
| OpenStreetMap | canals, distributaries, minors, drains | 5 canals, 11 ditches, 7 drains in the area |
| Punjab Crop Reporting Service | final Rabi wheat estimates for the seasons 2015-16 … 2024-25 | 8 report PDFs (the 2019-20 report is missing; the next report covers that season), 46 districts, 384 rows |

![NDVI](../reports/figures/02_ndvi.png)

The wheat curve is the signature the field pipeline looks for: bare in November, green from
January, peaking at NDVI ≈ 0.84 in February–March, harvested by late April. Other cropland
(sugarcane, fodder, vegetables) peaks earlier and stays greener into April.

## 4. Calibrating AquaCrop to the district

AquaCrop's default wheat parameters give ~9.3 t/ha for typical local practice. The Crop
Reporting Service reports 3.3–3.9 t/ha for Toba Tek Singh. That is the well-known *yield gap*:
nutrients, weeds, late sowing and lodging are not in a water model. Calibration has to absorb
the gap without wrecking the water response.

- **Canopy size is measured, not fitted.** Maximum canopy cover comes from Sentinel-2:
  CCx = 1.26 × NDVI − 0.18 (Trout et al. 2008), taken at the median of the 80th-percentile
  Feb–Mar NDVI over 462,655 wheat pixels. NDVI 0.837 gives CCx 0.875.
- **Water productivity (WP) and the reference harvest index (HI0) are fitted** with Optuna so
  that typical practice reproduces the district yields of 2015-16 to 2020-21. The seasons
  2021-22 to 2024-25 are held out.

![Calibration](../reports/figures/01_calibration.png)

| | MAE (t/ha) | bias (t/ha) |
|---|---|---|
| fit seasons 2015–2020 | 0.134 | −0.015 |
| **test seasons 2021–2024** | **0.237** | **−0.200** |
| uncalibrated default, test seasons | 5.84 | +5.84 |

The fitted WP of 6.2 g/m² is far below AquaCrop's default for wheat (15). It is an *effective*
parameter: it carries the non-water yield gap. The test bias has a clear cause. Reported yields
rise by about 0.5 t/ha from 2021 to 2024 (new varieties, inputs, support prices), and a
weather-driven crop model has no technology trend. This matters little for the planner: it
compares schedules on the same field in the same season, so a level shift cancels out. But it
is why absolute yields are reported as calibrated to 2015–2020 practice.

## 5. Simulation design

200,000 AquaCrop seasons from a scrambled Sobol sample (ranges in ARCHITECTURE.md §4): 44
seasons × 6 weather points, soil texture across the observed range plus 25% each side, sowing
1 Nov – 20 Dec, starting soil water 30–90%, application efficiency 0.45–0.85, and 0–3 turns in
each of 5 growth blocks, snapped to a weekly turn day, with turns during a 0–5-week canal
closure dropped. Each run records dry yield, potential yield, irrigation, ET and harvest day.
Failed runs are kept with their error; none failed.

![Water response](../reports/figures/03_water_response.png)

Mean simulated yield is 2.40 t/ha dry (2.73 t/ha at 12% moisture), against a mean potential of
2.78 t/ha. Yield rises steeply up to about 250 mm of irrigation reaching the root zone and
flattens near 350 mm. Below 100 mm the spread is wide: whether a dry year hurts depends on rain,
stored soil water and the timing of the turns. That spread is what the model has to learn.
Only 0.07% of runs yield nothing (crop failure). The simulation took 45 minutes on 20 cores.

## 6. The surrogate model

### Features

50 features, computed from the schedule and the weather only. No AquaCrop output is ever an
input. Growth stages are set by growing degree days (AquaCrop method 3) from sowing, so they
move with the sowing date and the season's heat: establishment, tillering, stem extension,
flowering, early grain fill (to senescence at 1,700 GDD) and late senescence. Each stage gets
net irrigation (gross × application efficiency), rain, reference ET, a supply ratio
(net irrigation + rain) ÷ ET0, the longest dry spell (days without ≥ 5 mm rain or ≥ 5 mm net
irrigation), and its length in days. The season adds flowering heat stress (Tmax ≥ 35 °C),
grain-fill heat stress (Tmax ≥ 32 °C), flowering cold stress (Tmin < 5 °C), cold GDD days
(GDD < 14), and totals. The field adds sowing day (anchored to the Rabi season start),
starting soil water (%), Saxton–Rawls profile available water (`taw_mm`), initial available
water (`init_water_mm`), sand, clay and SOC. Event count (`n_events`) is deliberately omitted
so the surrogate cannot confuse frequent tiny *warabandi* applications with large full turns.

### Why monotone, and why CO₂-normalised

The planner trades water between fields under a weekly capacity limit, so LightGBM is
constrained (`+1` with `monotone_penalty`) to be non-decreasing in every direct water input
(`*_irr`, `season_irr`, `moisture_pct`, `init_water_mm`). Derived ratios and dry-spell lengths
are left unconstrained to avoid sibling-leaf clamping.

AquaCrop's default atmospheric CO₂ series rises from 340 ppm in 1981 to ~430 ppm in 2024,
scaling water productivity (`fCO2`) by +22% across the 44-year archive. Training directly on
raw yield left a −0.11 t/ha bias on 2020–2024 seasons. Normalising the training target by
AquaCrop's exact `fCO2(season)` and scaling predictions back eliminates the bias and cuts
held-out error by 41%.

### Split, tuning, intervals

- **Test set, fixed before any fitting:** the last 5 seasons (2020-21 to 2024-25) plus every
  season of a weather point never trained on (Chiniot). That is 52,271 runs. They are never
  used for fitting, tuning or calibrating the intervals.
- **Training set:** the other 147,712 runs. Optuna (TPE, 40 trials, median pruning) tuned on 3
  folds grouped by season, so a season never sits in both a training and a validation fold.
  Best setting: 100 leaves, learning rate 0.032, `monotone_penalty` 3.88, 950 rounds.
- **80% prediction intervals:** split-conformal, using `fCO2`-scaled out-of-fold residuals
  from 5 season-grouped folds. The half-width is ±0.122 t/ha.
- Feature building runs in 2.5 s for all 200k rows; total tuning and training takes ~5 minutes
  on CPU.

### Results on the held-out test set

![Predictions](../reports/figures/04_predictions.png)

| Model | MAE (t/ha) | nMAE | RMSE | bias | R² | Spearman |
|---|---|---|---|---|---|---|
| **LightGBM, monotone** | **0.076** | **3.0%** | 0.107 | +0.005 | 0.964 | 0.979 |
| LightGBM, unconstrained | 0.070 | 2.7% | 0.102 | +0.003 | 0.968 | 0.981 |
| Ridge on the same features | 0.266 | 10.4% | 0.340 | −0.044 | 0.641 | 0.825 |
| Jensen / FAO-33, given AquaCrop's potential | 0.321 | 12.5% | 0.442 | −0.151 | 0.394 | 0.675 |

![Model comparison](../reports/figures/05_model_compare.png)

| Test subset | n | Monotone MAE | R² | Bias |
|---|---|---|---|---|
| Future seasons (2020–2024) | 22,726 | 0.093 | 0.957 | +0.024 |
| Unseen weather point (Chiniot, all seasons) | 33,333 | 0.066 | 0.969 | −0.006 |

What this shows:

- The surrogate cuts error by more than 4× relative to the FAO-33 agronomic baseline, even
  though that baseline is handed AquaCrop's own potential yield.
- With direct-water constraints and `monotone_penalty`, monotonicity costs only **0.006 t/ha**
  of MAE (0.076 vs 0.070) — down from 0.019 t/ha when collinear ratios and gaps were clamped.
- Normalising out AquaCrop's historical `fCO2` trend removes the −0.11 t/ha future-season bias
  (now +0.024 t/ha) and brings 80% conformal interval coverage to **81.2%** on `test_all`
  (75.3% future seasons, 84.9% unseen point) at half the previous interval width (±0.122 t/ha).

### What the model learned

![SHAP](../reports/figures/06_shap.png)

![SHAP dependence](../reports/figures/07_shap_dependence.png)

Supply at establishment (`est_supply`, 0.131 t/ha), initial profile water (`init_water_mm`,
0.119), stem-extension supply (`stem_supply`, 0.105), season irrigation (`season_irr`, 0.102)
and tillering supply (`till_supply`, 0.096) drive the predictions, followed by starting soil
water percentage, flowering supply, season rain, evaporative demand and early grain fill.

## 7. Decision regret

Low yield error does not guarantee good *decisions*. The planner only needs the model to rank
schedules correctly for each field. To test that, 48 held-out cases were drawn: a third at the
unseen weather point in any season, the rest in the five future seasons, each with random soil,
sowing date, starting moisture and efficiency. For each case, up to 159 feasible schedules
stratified across turn counts (including every feasible 0–2 turn option) were run in AquaCrop
(7,613 runs) and predicted by the model. At each turn budget the model picks its best schedule,
and we record how much AquaCrop yield that choice loses against AquaCrop's own best.

![Regret](../reports/figures/08_regret.png)

| Turn budget | Mean regret (t/ha) | 90th percentile | Share of the best yield kept |
|---|---|---|---|
| 2 | 0.044 | 0.126 | 97.6% |
| 3 | 0.040 | 0.111 | 98.1% |
| 4 | 0.031 | 0.086 | 98.6% |
| 5 | 0.019 | 0.047 | 99.2% |
| 6 | 0.018 | 0.038 | 99.3% |
| 8 | 0.012 | 0.031 | 99.6% |

The rank correlation between the monotone model and AquaCrop within a case averages **0.955**
(0.964 in future seasons, 0.937 at the unseen point), slightly *beating* the unconstrained
model (0.951). Choosing schedules with the surrogate keeps 97.6%–99.6% of the attainable yield
on average.

## 8. Fields

![Fields](../reports/figures/10_fields.png)

Delineate Anything ran on 16 Sentinel-2 images (true colour and false colour on 8 dates,
September to April): 168,184 raw outlines. Fusion kept outlines that agree across dates and
merged them into 13,929 fields; 498 were close enough to rectangles to be squared to the killa
grid (grid angle 33.8°). A field must be at least half cropland in ESA WorldCover, which keeps
12,637 fields on 6,516 ha.

| | |
|---|---|
| Field size, median (10th–90th percentile) | 0.41 ha (0.24–0.89); 42% are within 0.3–0.5 ha, about one killa |
| Boundary found on all 8 dates | 4,158 fields (33%); on 2 dates only: 821 |
| Fields matched (IoU ≥ 0.5) in half the images or more | 57%; median best overlap per image 0.53 |
| Wheat by NDVI curve | 6,515 fields, 3,353 ha |
| Clear sowing date (green-up 15 Oct–15 Jan) | 5,948 fields; median 15 Nov, 10th–90th percentile 1 Nov–3 Dec; 87% sown by 30 Nov |
| Watercourses | 44 commands, 65–209 ha; one follows a ditch mapped in OpenStreetMap |

The agreement numbers say the outlines are stable, not that they are right. Accuracy against
hand-drawn fields is not measured: there are no labels yet (`data/labels/fields_labels.gpkg`,
then `aab fields evaluate`). The 567 wheat fields without a clear sowing date are left out of
the plan; their share of the water is not reallocated.

## 9. Planner backtest

![Backtest](../reports/figures/09_backtest.png)

Six allocation rules were run over 16 seasons (2009-10 to 2024-25) and three supply cases
(100%, 80%, 60%) on all 5,948 wheat fields (44 watercourses), with every schedule scored in
AquaCrop on the season's actual weather (~71,000 AquaCrop evaluations; ~44 min on 20 CPU cores).
Planned strategies (`aabflow_a0`, `aabflow_a08`) only ever see the preceding 10 seasons' weather.

### Mean over all 16 seasons (2009–2024)

| Case | Strategy | Production (t) | vs Warabandi | Mean yield (t/ha) | Worst RY | Tail / Head | Water (kg/m³) |
|---|---|---:|---:|---:|---:|---:|---:|
| Full (100%) | warabandi | 5,293 | — | 1.69 | 0.36 | 0.87 | 0.81 |
| Full (100%) | warabandi, pooled | 6,092 | +15.1% | 1.94 | 0.44 | 0.90 | 1.19 |
| Full (100%) | equal depth | 6,062 | +14.5% | 1.93 | 0.45 | 0.99 | 1.22 |
| Full (100%) | **AabFlow, fair (α=0.8)** | **6,666** | **+25.9%** | **2.13** | **0.41** | **0.83** | **1.13** |
| Full (100%) | AabFlow, max (α=0) | 6,738 | +27.3% | 2.15 | 0.39 | 0.75 | 1.07 |
| Full (100%) | hindsight (α=0.8) | 6,793 | +28.4% | 2.17 | 0.42 | 0.84 | 1.07 |
| 20% cut (80%) | warabandi | 4,669 | — | 1.49 | 0.35 | 0.90 | 0.89 |
| 20% cut (80%) | warabandi, pooled | 5,237 | +12.2% | 1.67 | 0.38 | 0.87 | 1.26 |
| 20% cut (80%) | equal depth | 5,122 | +9.7% | 1.63 | 0.42 | 0.99 | 1.06 |
| 20% cut (80%) | **AabFlow, fair (α=0.8)** | **6,138** | **+31.5%** | **1.96** | **0.40** | **0.81** | **1.26** |
| 20% cut (80%) | AabFlow, max (α=0) | 6,217 | +33.1% | 1.98 | 0.39 | 0.69 | 1.18 |
| 20% cut (80%) | hindsight (α=0.8) | 6,235 | +33.5% | 1.99 | 0.39 | 0.83 | 1.20 |
| 40% cut (60%) | warabandi | 4,205 | — | 1.34 | 0.34 | 0.93 | 1.07 |
| 40% cut (60%) | warabandi, pooled | 4,719 | +12.2% | 1.50 | 0.31 | 0.90 | 1.90 |
| 40% cut (60%) | equal depth | 4,764 | +13.3% | 1.52 | 0.32 | 0.99 | 1.92 |
| 40% cut (60%) | **AabFlow, fair (α=0.8)** | **5,559** | **+32.2%** | **1.77** | **0.38** | **0.76** | **1.41** |
| 40% cut (60%) | AabFlow, max (α=0) | 5,629 | +33.9% | 1.79 | 0.37 | 0.66 | 1.34 |
| 40% cut (60%) | hindsight (α=0.8) | 5,619 | +33.6% | 1.79 | 0.38 | 0.81 | 1.37 |

### Held-out seasons never seen by the surrogate (2020–2024)

| Supply case | Warabandi | Pooled | AabFlow (α=0.8) | AabFlow (α=0) | Hindsight (α=0.8) |
|---|---:|---:|---:|---:|---:|
| Full (100%) | 5,293 t | 6,188 t (+16.9%) | **6,762 t (+27.8%)** | 6,823 t (+28.9%) | 6,797 t (+28.4%) |
| 20% cut (80%) | 4,511 t | 5,161 t (+14.4%) | **6,180 t (+37.0%)** | 6,225 t (+38.0%) | 6,206 t (+37.6%) |
| 40% cut (60%) | 3,987 t | 4,732 t (+18.7%) | **5,533 t (+38.8%)** | 5,569 t (+39.7%) | 5,566 t (+39.6%) |

What this shows:

- **Pooling alone helps, but timing and allocation matter twice as much.** Saving tiny weekly
  *warabandi* turns into full 65 mm irrigations adds +12% to +15%; AabFlow's fair-share
  schedule adds a further +11% to +20% on top (+25.9% to +32.2% over *warabandi* overall),
  while using less total outlet water (1.13–1.41 vs 0.81–1.07 kg/m³).
- **Fairness (α=0.8) is nearly free.** Protecting tail fields raises the tail-to-head yield
  ratio by +0.08 to +0.12 (0.66 → 0.76 at 40% cut, 0.75 → 0.83 at full supply) while giving
  up only 1.1%–1.3% of total wheat production compared to pure maximisation (α=0).
- **Outlook planning costs almost nothing vs hindsight.** Planning strictly from the previous
  10 seasons captures **98.1%–98.9%** of oracle-weather hindsight production (and **99.4%–99.6%**
  on the 5 held-out 2020–2024 seasons).

## 10. Problems hit and how they were fixed

| # | Where | What went wrong | How it showed | Fix |
|---|---|---|---|---|
| 1 | Weather | Open-Meteo timed out on 45-year requests | `ReadTimeout` after 300 s | Fetch in 10-year chunks; retry up to 8 times on timeouts and 429/5xx with backoff; de-duplicate the joins |
| 2 | Soil | SoilGrids nodata (−32768) was read as data | sand −3276.8% | Read with the nodata mask, then fill gaps from the nearest valid cell |
| 3 | Sentinel-2 | The STAC metadata says the L2A +1000 offset applies, but these scenes carry no offset (red DN median 474) | subtracting 1000 saturated NDVI at 1.0 | Decide the offset once for the whole collection from the dark-object level, never per scene |
| 4 | Sentinel-2 | A smog scene (2024-11-05) looked "offset" to a per-scene test: blue +746 DN, NIR only +388 | one date with impossible NDVI | Haze mask: drop scenes whose dark-object blue reflectance exceeds 0.10 |
| 5 | CRS yields | Parsing the PDFs by value range missed Jhang (unirrigated yield < 1000 kg/ha) and misread large districts | missing and swapped rows | Parse by table order (acres, production, maunds/acre, ha, kg/ha) and require kg/ha within 3% of production ÷ area |
| 6 | AquaCrop | Wrong keyword names for soil texture (`sand`/`clay`/`om`) | `TypeError` | `Sand`, `Clay`, `OrgMat` (OM = 1.724 × SOC) |
| 7 | Calibration | Fitting CCx, WP and HI0 together drove them to their bounds (CCx 0.57, WP 10.4): canopy and productivity trade off (equifinality) | parameters at the box edges | Measure CCx from Sentinel-2; fit only WP and HI0 |
| 8 | Planner | A test schedule could not fit around the 26 Dec – 20 Jan canal closure | the test failed | The option generator now refuses schedules that do not fit; a test covers that case |
| 9 | Features | `np.array_split` on a DataFrame returns NumPy arrays in current pandas/NumPy | `'numpy.ndarray' object has no attribute 'itertuples'` | Slice chunks with `iloc` |
| 10 | LightGBM | Monotone constraints are not allowed with the L1 objective | `LightGBMError: Cannot use monotone_constraints in regression_l1` | L2 objective; monotonicity matters more than the loss: the planner's capacity trade-off needs "more water never lowers yield" |
| 11 | Delineate | It writes a coarsely simplified `<scene>.simp.gpkg` next to each output | fusion would have counted every field twice | Read only the full-resolution outlines; regularisation squares them later |
| 12 | Fields | A field with no clear NDVI date got a missing wheat flag | NaN in command wheat totals | No clear dates means not wheat |
| 13 | Compute | Local CUDA PyTorch is ~4 GB over a ~1.8 MB/s link; LightGBM GPU was 2× slower than CPU | install ETA of hours; benchmark | Run Delineate on a Colab T4 instead; keep LightGBM on the CPU |
| 14 | Colab | L4 unavailable (HTTP 503); the T4 image has no GDAL; apt's GDAL bindings target Python 3.12 but the kernel runs 3.13; `colab exec` gives up after 30 s of silence | `No module named '_gdal'`, `TimeoutError` | Use the T4; install libgdal with apt and build the bindings for the kernel's Python; raise the exec timeout |
| 14b | Colab | Even with the GPU working, the T4 VM was slower than this PC: its 2 vCPUs bottleneck Delineate's polygon post-processing | 1 scene in ~14 min vs ~4 min locally | Delineation became resumable and selectable per scene, with a work folder per scene; two local workers take scenes from opposite ends of the list, and a scene Colab finishes first is downloaded instead |
| 15 | Training time | One 20-thread LightGBM fit on small data leaves most cores idle; features were rebuilt from scratch whenever the run count changed | a 40k-run smoke train took 13 min | Five Optuna trials in parallel at four threads each with median pruning; parallel conformal folds; a feature cache keyed by run inputs |
| 16 | Web | Importing all of ECharts | 2.4 MB bundle | Import only the charts and components used: 1.8 MB (533 KB gzip), mostly MapLibre |
| 17 | Fields | The first real `fields build` built each scene's frame from scalar columns plus a bare geometry array | `ValueError: If using all scalar values, you must pass an index` | Pass the index explicitly. Unit tests used fixtures that never reached this path |
| 18 | Pipeline | Background jobs belong to the Claude session, so a session ending would stop a multi-hour run | (risk, not a failure) | A detached guardian (`setsid nohup`) waits for the chain, resumes from the first unfinished step if it died, and stops the Colab VM once every scene is delineated |
| 19 | Web | A generic component kit read as a template; Tailwind utility names (`grid`, `sticky`) collided with table classes | tables lost their layout | A small design system of its own on React Aria (accessible, unstyled primitives); tables use `tbl`, sticky headers `head-pinned`; vendor code split into ECharts and React chunks |
| 20 | Planner | A 181-field watercourse with 417–758 timing options per field type is ~100k booleans; CP-SAT found no solution in 10 s | `RuntimeError: wc-est-007: UNKNOWN` | Keep the 8 best timings per number of turns (65–94 options per type); start CP-SAT from a greedy feasible schedule (worst-off field first, one turn at a time); time limit grows with the watercourse; on a time-out keep the best known schedule (`TIME_LIMIT`) instead of failing |
| 21 | Layout | Each OpenStreetMap ditch way became its own command, 3–19 ha. Its outlet, sized for those few hectares, carried less in a week than one 65 mm turn on a single field | 6 fields could never be watered (worst relative yield 0.33 under every strategy) | Ways that touch are one watercourse; one that still collects under 40 ha is a fragment of a real one and its fields join the estimated layout. 11 ways became 2 watercourses, one kept (65 ha); every command is now 65–209 ha. `aab fields layout` recomputes this without re-running fusion |
| 22 | Web | MapLibre 6 loads its worker from a file beside its own module, which bundling removes; a zoom expression nested inside `case` is rejected | blank map, "Worker failed to load" | Bundle the worker with Vite (`?worker&url`) and register it with `setWorkerUrl`; put `zoom` at the top of the width expression |
| 23 | Surrogate ML | AquaCrop's built-in Mauna Loa/RCP CO₂ series raises `fCO2` by +22% from 1981 to 2024; over-constrained collinear `*_supply`/`*_gap` features clamped sibling leaves; `n_events` inflated out-of-distribution *warabandi* predictions | −0.11 t/ha future-season bias, +0.019 t/ha monotone penalty, inflated *warabandi* predictions at 40% cut | Normalise target by exact `fCO2(season)`, constrain only direct water inputs with `monotone_penalty`, drop `n_events`, require `net >= 5 mm` for dry-spell reset, and split fill at senescence (MAE 0.129 → 0.076 t/ha, R² 0.911 → 0.964) |
| 24 | Planner | CP-SAT timed out on 100% of commands (`optimal_share = 0.0`, gaps up to 4.65%, 17 min/season) and left epigraph `z` + infeasible options in Stage 2 | non-deterministic runs, slow planning | Replaced with single-threaded HiGHS LP + fractional sub-MILP + MILP with Pareto-water Stage-1 binary search and hard Stage-2 option filtering (`ThreadPoolExecutor`); 89–100% optimal, max gap < 0.92%, ~8× faster |
| 25 | Backtest | `equal_depth` averaged conveyance arithmetically instead of harmonically (allocating more outlet water than existed) and had no checkpointing | water budget exceeded; 64 min progress lost on interruption | Use area-weighted harmonic mean of conveyance, cache the 26 unique scored years across all 16 seasons, and checkpoint each season to parquet |
| 26 | Low-end CPU & UX | `fields.geojson` had 1.03M vertices (30 MB), overlays were 87 MB PNG, MapView opacity slider re-ran 12k `setFeatureState` calls + 5 MB raster uploads per tick, and `wheat/preview`/`hulls`/`field_response` took 3–31 s | lag on weak CPUs, heavy initial load | Topology-preserving polygon simplification + WebP overlays (116 → 29 MB) + gzip; granular MapView effects, rAF hover, lazy ECharts; cached phenology, fast `GeometryCollection` hulls, and precomputed `type_response.parquet` (40–6,000× faster API) |

## 11. Limits

- AquaCrop is calibrated to district averages. It sets the yield level for the area, not the
  accuracy of any one field.
- Watercourse losses (15% per km), the outlet allowance (0.21 L/s/ha) and the closure dates are
  literature values, not measurements on these watercourses.
- Commands are estimated from mapped channels plus a typical 150 ha command where OSM has none.
- The surrogate is only as good as AquaCrop. Its errors are measured against AquaCrop, and
  AquaCrop's own error is measured against district yields (§4).

## 12. Reproduce

```bash
uv sync
uv run aab data weather && uv run aab data sentinel2 && uv run aab data soil
uv run aab data landcover && uv run aab data osm && uv run aab data yields
uv run aab crop calibrate && uv run aab crop simulate
uv run aab model train && uv run aab model regret
uv run aab fields delineate && uv run aab fields build && uv run aab web-export
uv run aab plan season && uv run aab plan backtest
uv run aab figures
```
