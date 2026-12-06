# FairFlow Frontend Rebuild Plan

Status: **draft, waiting for approval.** No source code changes yet.

## Git rules (apply to every phase)

- [ ] Work on a branch, e.g. `ui/fairflow-redesign`. Never commit to `main`.
- [ ] One commit per phase, only after `make web-test` and `make web-build` pass.
- [ ] **Never run `git push` without explicit permission from the owner.**

## 0. What exists today (inspected)

**Stack (keep it, add no new dependencies):** React 19, Vite 6, TypeScript 5.8, Tailwind 4 (`@tailwindcss/vite`), Radix primitives, `motion` 12, TanStack Query 5, Zustand, ECharts, MapLibre, lucide-react. Tests use Vitest, Testing Library and Playwright with axe. The app runs inside Docker (`make up`, web on :5173, api on :8000).

**Size:** about 25k lines in `web/src`.

- The API layer is typed: `lib/api/*` and `generated/api.ts`, built from `contracts/openapi.json`.
- The redesign is **presentation only**. API hooks, the store, routes and `data-testid`s stay as they are.

**Routes (`app/App.tsx`):**

- `/p/:pilot/:version/:screen`, where screen is one of workspace, compare, replay, explore, impact, report, evidence.
- `/p/.../plan-season` and `/onboarding/:id?`.

**ML / API flow the UI drives (`/api/v2`):**

| Step | Endpoint | UI today |
|---|---|---|
| Context | `GET /pilots`, `/pilots/{id}/versions/{v}`, `/map`, `/seasons`, `/weather-scenarios`, `/interventions` | ContextBar, MapSlot |
| Input | `POST /scenarios`, `POST /scenarios/{id}/revisions` | `ScenarioPanel` (crop and season, planning mode, canal cut, weather year, two budgets, fair-share floor, supply pattern, wells, objective, works picker) |
| Fast ML preview | `POST /surrogate/previews` (LightGBM surrogate, returns `elapsed_ms`; gated by eval) | partial |
| Exact solve | `POST /scenario-revisions/{id}/solve` gives a job, then the SSE stream `GET /jobs/{id}/events` (poll fallback `GET /jobs/{id}`) | `Solving` plus `Progress` in `ResultPanel` |
| Output | `GET /runs/{id}` plus `/equity`, `/accounting`, `/economics`, `/timeline`, `/action-plan`, `/explanations`, `/coverage` | `ResultPanel` (`MetricTile`s), map colours, charts |
| Analyses | `POST /analyses/{frontier,stress,why-not,sensitivity,synergy}` | Explore tabs |
| Compare / impact / report | `POST /comparisons`, `/runs/{id}/impact`, `POST /reports` | Compare, Impact, Report |
| Copilot | copilot stream | `features/copilot` |

**What makes it feel like "AI slop" today:**

- The warm "Furrow & Flow" palette has around 40 tokens and several accents (water, wheat, vegetation).
- A Fraunces display serif.
- `glass` blur cards, rounded 16px pills and decorative art (`Art.tsx`).
- Filler strips: `AiStackStrip` and `PresentationCues`.
- About 45 strings still say "AabFlow" (see Phase 1).

## Visual direction

- **Mood (updated from the reference image, "Cozy Meadow"):** light first, friendly and easy to read, with a matching dark forest theme from the same tokens.
- **Palette (UI chrome):**
  - cream base `#efe9d6` and paper surface `#faf6e9`;
  - one action green `#3f7a40`, with forest green `#2f5a33` for the sidebar and strong accents;
  - wood brown `#a8702f` only for "recommended" highlights.
  - Deep forest text `#2a3a2b`. Warm 1px borders. No gradients, no glow, no blur.
  - Soft, large radii (cards 16 to 20px).
- **Data colours are separate from the chrome:** one sequential ramp for yield or water, and one diverging ramp (red to neutral to teal) for change. Both are colour-blind checked and used only in the map and charts.
- **Type:**
  - Inter (already local) for UI;
  - system `ui-monospace` for numbers, IDs and units, with tabular figures;
  - remove Fraunces.
  - Scale: 12 / 13 / 14 / 16 / 20 / 28 / 40.
- **Shape:** radius 6px for controls and 10px for panels. Spacing on a 4px grid. Generous gutters of 24 to 32px.
- **Motion** (`motion` plus CSS, all at most 200ms, ease-out):
  - panel slide;
  - numbers count up when a result lands;
  - a staged progress line for solver phases;
  - a 1px accent underline on hover and focus.
  - Respect `prefers-reduced-motion`.
- **No:** emojis, fake metrics, placeholder charts, bento filler or marketing hero sections. Every number on screen comes from an API response.

---

## Phase 1: Design tokens, brand rename, cleanup base — DONE (static checks only, see notes)

Goal: the new look comes from tokens alone, and the name is FairFlow everywhere in the UI.

- [x] Rewrite the token block in `web/src/app/index.css`.
  - Add dark and light sets.
  - Keep the token **names** the components use where possible (`--canvas`, `--surface`, `--ink`, ...) and remap their values. This restyles about 80% of the UI with no component edits.
- [x] Remove the Fraunces `@font-face` and the `.display` serif. Gradients, blur and glow are gone from the CSS. `.bg-water-grad`, `.bg-dawn` and `.glass` remain as flat fills until Phases 2 to 4 swap them out.
- [x] Add `web/src/app/tokens.md`: a 1-page reference listing colours, type, spacing, radius and motion durations.
- [x] Rename AabFlow to FairFlow in all user-visible strings:
  - `index.html` (title and meta);
  - `ContextBar`, `ReportScreen`, `HeadlineInsight`, `AssistantPanel`, `CopilotPanel`, `Landing`, `AskBox`, `PlanSeasonScreen`, `CopilotLauncher`, `AppShell`, `TourHost`, `steps`, `ResultPanel`, `CommandMenu`, `HomeRedirect`, `journey.tsx`;
  - `package.json` `name` becomes `fairflow-web`.
- [x] Rename persisted storage keys to `fairflow-*`, with a one-time migration from the old keys (`app/legacyStorage.ts`, imported first in `main.tsx`).
- [x] Update the one text assertion that matched "AabFlow" (`showcase.test.tsx`).
- [ ] **Still to run (Docker was not running here):** `make web-test` and `make web-build`. Also re-run the e2e axe contrast check (`make ui-checks`).
- Left on purpose: the `ask-aabflow` test id (two e2e specs use it), comments that cite `api/aabflow/...` paths, `vercel.json`, and the `@fontsource-variable/fraunces` dev dependency (removing it needs `make lock`).

**Files**

- Modify: `index.css`, `index.html`, `package.json`, plus the components and test files that contain the old name.
- Create: `app/tokens.md`.
- Delete: `public/fonts/fraunces-*`.

**Done when:** `rg -i aabflow web/src web/index.html` returns 0, and the build, vitest and axe contrast checks pass.

> **Out of scope unless approved:** renaming the Python package `api/aabflow`, the Docker service names, and the repo docs. That touches about 300 imports, the Dockerfile and the tests, and is a separate change.

## Phase 2: Shell, layout and navigation

Goal: a calm, cozy frame in the reference image's style. There are 5 journey steps.

Status: **code done, not yet verified in the browser or by tests** (see the last item).

- [x] Top bar is forest green with cream text, like the sidebar in the reference (new tokens `--bar`, `--on-bar`, `--on-bar-muted`, light and dark). It holds the wood-sign brand mark and the FairFlow name, the pilot switcher, the journey tabs, connection state, tour, Ask FairFlow and the main action.
- [x] `JourneyNav`: icon plus label tabs, the current step is a cream pill. The numbered circles and the pill container are gone. Mobile keeps the bottom bar.
- [x] Blur and translucent backgrounds removed from the job tray, the full-screen chat, the bottom bar and dialogs. Buttons, cards and dialogs use the rounder radii.
- [x] `BrandMark` is a flat wood-brown tile (no gradient). `Wordmark` reads FairFlow and has an `onBar` option.
- [x] Button `hero`, the slider fill and the hero card use plain fills (`bg-water`), not the temporary helpers.
- Kept on purpose (changed from the first draft): `AiStackStrip.tsx` (real data, used on the landing page and tested) and `PresentationCues.tsx` (stage-demo tool used by `design-review.spec.ts`). Deleting them would cut scope. `CommandMenu`, `InspectorPanel`, `ResizeHandle`, `PageHeader` and `SpotArt` needed no change. The bar stays 64px tall.
- [ ] **To verify:** `make web-test`, `make web-build`, then look at all 7 screens in light and dark, and run `make ui-checks` for contrast and navigation.

**Files**

- Modified: `app/index.css` (bar tokens), `components/layout/{AppShell,NavigationRail,ContextBar,JobTray}.tsx`, `components/ui/{Button,Card,primitives,Art}.tsx`.
- Also this session: renamed `features/planner/Timeline.tsx` to `PlanTimeline.tsx`. It differed from `timeline.ts` only by capital letters, which broke the build on Windows.
- Not deleted: see above.

## Phase 3: ML input and inference flow (Plan screen)

Goal: the settings are small, clear parts, and running the exact solver feels clear.

Status: **code done, not yet built or tested.**

- [x] Split `ScenarioPanel.tsx` (432 lines, now about 110) into small parts under `features/workspace/inputs/`: `shared.tsx` (group wrapper and patch type), `SeasonField`, `WaterFields`, `BudgetFields`, `FairShareField`, `PlanningAssumptions`, `WorksPicker` and `RunBar`. The fields, hints, test ids and tour markers are unchanged.
- [x] New `features/workspace/SolveProgress.tsx` replaces the old `Solving` panel. It shows one row per plan (B0, B1, P) with the server's stage text, measured progress (a moving bar only when the server sends none), elapsed time, the job state, and a Cancel button for everything still running (`POST /jobs/{id}/cancel`). Errors from a job show on its row.
- **Dropped from the first draft: the live yield preview on the Plan screen.** The surrogate (`POST /surrogate/previews`) estimates one field's yield for a given irrigation schedule with a crop and soil profile. It cannot take the Plan inputs (water cut, budgets, fair share), so a preview here would mean inventing numbers. The surrogate stays on the Explore screen ("Quick estimate").
- Not done: no change to `lib/api/queries.ts` (the cancel call already existed). Units are shown as before.
- [ ] **To verify:** `make web-test`, `make web-build`, then run a plan, watch the three rows, and press Cancel.

**Files**

- Created: `features/workspace/inputs/{shared,SeasonField,WaterFields,BudgetFields,FairShareField,PlanningAssumptions,WorksPicker,RunBar}.tsx` and `features/workspace/SolveProgress.tsx`.
- Modified: `ScenarioPanel.tsx` (thin wrapper) and `ResultPanel.tsx` (uses `SolveProgress`).

## Phase 4: Output visualization and motion

Goal: results are easy to read at a glance and honest.

Status: **code done, not yet built or tested. Smaller than first planned, on purpose.**

- [x] Charts and the map already read their colours from the CSS tokens (`chartTokens`, `readPalette`, `readDiverging`), so the new palette reaches them without code changes. I only softened the chart tooltip shadow and rounded the chart and result cards.
- [x] Every `bg-water-grad`, `bg-dawn` and `glass` use is replaced by plain `bg-water`, `bg-surface-muted` and `bg-surface` (copilot, tour, planner, landing, workspace). The three helper classes are deleted from `index.css`.
- [x] Panels over the map and the replay screen (legend, tooltips, switchers, sticky timeline, hints, error banner) are solid `bg-surface` with no blur.
- [x] `tokens.md` lists the rules for new UI and the places where hard-coded hex is still allowed.
- Not done, on purpose:
  - **Count-up on every new run** (`MetricTile`): the component's own rule says numbers animate only in the guided tour and never between two computed results. I kept that.
  - **Mono number font and the extra `ResultPanel` rebuild**: tokens already give tabular Inter, and the panel already has the planned order (hero yield, four tiles, actions).
  - **`lib/motion.ts`**: nothing would use it yet, so it would be dead code.
  - **`SdgCards` art**: it has no decorative art to remove.
  - **Replay chart colours and map engine hex** stay: they are data and physical map colours that match `--series-*` and `--svc-*`.
- [ ] **To verify:** `make web-test`, `make web-build`, then look at Plan, Compare, Replay, Explore, Impact and Report in light and dark.

**Files**

- Modified: `app/index.css`, `app/tokens.md`, `components/charts/EChart.tsx`, `components/map/{MapLegend,MapSlot}.tsx`, `features/compare/{CompareScreen,ReplayScreen}.tsx`, `features/workspace/{ResultPanel,WorkspaceScreen}.tsx`, `features/landing/Landing.tsx`, `features/copilot/{CopilotPanel,TurnCard}.tsx`, `features/planner/PlanSeasonScreen.tsx`, `features/tour/TourHost.tsx`.

## Phase 5: Responsive polish, accessibility and cleanup

- [x] Breakpoints: the layout already switches at 767 (phone), 1179 (tablet) and 1439 (compact) in `app/environment.ts`. No layout code changed. **Not checked in a browser here** (no Node or Docker in my sandbox), so look at 375, 768 and 1440 yourself.
- [x] Copilot, onboarding, plan-season: already on the tokens from Phases 1 and 4. A search finds no gradient, blur, serif font or glass class anywhere in `web/src`. No logic changed.
- [x] Tour: **kept and restyled through tokens** (default, so no scope is lost). Say so if you want it removed.
- [x] Dead code removed: unused `--text-*` (except `--text-2xs`), `--space-*`, `--dur-*`, `--rail-w`, `--scenario-w`, `--inspector-w`, `--copilot-w`, the `.tabular` class, and 15 `.gitkeep` files in folders that now hold code, plus the empty `components/forms/` folder. MapLibre class names stay (they belong to the library).
- [x] `docs/UI_SYSTEM.md` now matches `app/tokens.md`: FairFlow name, Cozy Meadow, Inter only, no texture classes.
- [ ] **To run (you):** `docker compose run --rm --no-deps web npm run test`, `... npm run build`, then `make ui-checks` (Playwright plus axe). Look at every screen in light and dark.

**Files**

- Modified: `app/index.css`, `app/tokens.md`, `docs/UI_SYSTEM.md`, `FRONTEND_PLAN.md`.
- Deleted: 15 `.gitkeep` files and `components/forms/` (empty).

**Left for you to decide:** remove the unused Fraunces devDependency (needs `make lock`), and rename the Python package `api/aabflow` (not a UI change).

**Done when:** all checks pass, axe reports zero serious issues, and the screens are approved.

---

## How to run a phase in a fresh chat

1. Say: "Do Phase N of `FRONTEND_PLAN.md`". Only that phase's files are touched.
2. Claude reads `app/tokens.md` and the listed files, not the whole repo.
3. Tick the boxes here in the same commit. Do not push.
