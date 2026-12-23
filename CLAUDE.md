# AabFlow

Canal water scheduling for Rabi wheat in Punjab: fields from Sentinel-2, a LightGBM yield model
trained on AquaCrop runs, and a HiGHS (LP/MILP) planner that prints a turn sheet per watercourse.
Design: `ARCHITECTURE.md` (its CP-SAT solver notes are out of date; the planner now uses HiGHS). What was built and measured: `docs/REPORT.md`.

This replaced a larger app on the same repo; that code is on the `old-version` branch.

## Run

- `.\start` (Windows + Docker) builds, starts and opens http://127.0.0.1:8000. `.\start test`, `.\start logs`, `.\start stop`.
- The image copies the code, so run `.\start` again after an edit.
- Tests: `docker compose run --rm --no-deps app pytest -q` (after `docker compose build`).

## Layout

- `src/aabflow`: pipeline (`data`, `fields`, `crop`, `model`, `plan`) and `api` (FastAPI). CLI: `aab`.
- `web/`: React 19, MapLibre, ECharts, React Aria. UI rules are in `ARCHITECTURE.md` section 1.
- `params.yaml`: every tunable. Do not hard-code values that belong there.

## Rules

- `data/`, `models/`, `reports/` and `web/dist/` are committed so a clone runs. After changing `web/src`, run `npm run build` in `web/` and commit `web/dist`.
- Numbers in the app and docs come from pipeline outputs; never type one in by hand.
- Work on a branch and open a pull request; do not push to `main`.
- `.env` is private and not needed by this app.
