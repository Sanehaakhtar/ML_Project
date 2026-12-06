# FairFlow Frontend Overhaul Plan (v2: "Ivory and Emerald")

Status: **all five phases implemented** (nothing committed or pushed). Final look chosen by you: ivory and deep emerald, Cormorant Garamond titles, tonal soft-green buttons, softer shadows.
The earlier "Cozy Meadow" plan and its phase notes are kept in `FRONTEND_PLAN_cozy-meadow.md`.

## Git rules (apply to every phase)

- Never run `git push` without explicit permission.
- Do not run `git commit` unless asked. Stay on the current branch.
- Each phase touches only its listed files, runs `npm run build` and `npm run test` in Docker, and ticks its boxes here.

## What stays untouched

Solver and API logic, `lib/api`, `lib/events`, map engine and layers (`components/map/engine.ts`, `layers`), chart builders in `features/copilot/charts.ts`, deterministic explanations (`WhyThisPlan`, `blocks`), stores and testids. This is a visual and layout change only.

## Direction (short)

- **Ivory with deep emerald** (final; replaced the cool Crisp Light, then a first beige/green): canvas `#faf7f0`, warm white panels `#fffdf8`, ink `#1c2a24`, hairline borders `#e8e1d0`. Emerald `#0f5a43` is the one action colour; emerald marks crops and "good". Dark theme stays as the toggle and is rebuilt as a slate set (`#0B0F14` / `#121820`).
- No olive or wood tints, no cream fills, no card-inside-card. Sections are separated by spacing and one hairline, not by boxes.
- **Type:** Cormorant Garamond for the wordmark and titles (new local dependency `@fontsource-variable/cormorant-garamond`), Inter for everything else. Numbers, percentages, dates and run IDs use `tabular-nums`; JetBrains Mono is not added unless you ask. Editorial scale: titles 24/32 semibold with tight tracking, section labels 13 medium (not all-caps shouting), body 14/22, generous line height.
- **Motion:** sliding tab indicator, slide-over drawer, short stagger on results, a real solving state. 150 to 240 ms, `prefers-reduced-motion` respected. No glow, no gradients.

## What I found in the code

| Your point | Finding | Plan |
|---|---|---|
| Assistant drawer open by default | `assistantOpen` already defaults to `false` and is not persisted. The always-open ~25% right column is the **Inspector** (Result tab, `inspectorOpen: true`). When the assistant opens, it is a docked column that squeezes the map. | Assistant becomes an overlay slide-over with an online/offline dot. Inspector starts collapsed until a result or field exists. |
| Duplicate "Find the best plan" | It appears in 3 places: top bar CTA (`ContextBar.tsx`), `RunBar.tsx` in Plan settings, and a button in `ResultPanel.tsx`. | One owner: the `RunBar` in the sidebar on Plan. The top bar shows only the next-step CTA on other screens (Compare results, Action plan). |
| Oversized map card | `WorkspaceScreen.tsx` lines 45 to 61: a 560 px card with title, paragraph and metric switcher. | Compact top pill: pilot name, field count, metric switcher. Question and explanation move into a tooltip or "About this map" popover. |
| Journey nav | `NavigationRail.tsx` `JourneyNav`, icon + label pills on a forest-green bar. | Light top bar, segmented control with a sliding indicator (`motion` `layoutId`). |
| Empty Compare | `CompareScreen.tsx` line 100 uses `StatePanel` top-left. | Shared centered empty layout used by Compare, Replay, Report. |
| Olive palette | Tokens in `app/index.css` (`--bar`, `--wheat`, cream surfaces). | New token set, same token names, so most components restyle without edits. |

## Phase 1: Theme tokens and typography

- [x] Light and dark token values in `index.css` replaced (first Crisp Light, then switched to light beige with a green primary; see `tokens.md` for the final values). The dark theme is slate with a light green accent. Token names kept, so every component restyles without edits. `--bar`, `--on-bar`, `--on-bar-muted` stay as an interim slate top bar (white pill and white/10 buttons still work); Phase 2 moves the bar to white and deletes them. `--wheat*` is now a gold "recommended" accent only.
- [x] Neutral slate shadows, radii 8/12/16/20/24, hairline `#e2e8f0` borders.
- [x] Type: `.display` and `.display-num` 650 with tighter tracking and line heights, `.eyebrow` is 12px medium sentence case (no uppercase), `.num` tabular, body line height 1.55. Removed the unused `--text-2xs`.
- [x] Contrast measured for both themes (text 4.5:1 on every surface, `border-strong` 3:1, `warning` darkened to `#9a4a07` after failing on `surface-sunken`).
- [x] Data colours (`--seq-*`, `--svc-*`, `--div-*`, `--series-*`, `--plan-*`) re-tuned. `--plan-p` is the brand teal.
- [x] `tokens.md` rewritten.
- [x] `docker compose run --rm --no-deps web npm run build`: typecheck and build pass. Tests not re-run (CSS only).

**Files:** modified `web/src/app/index.css`, `web/src/app/tokens.md`.

**Carried forward:** hex values in `ReplayScreen.tsx` (series), `MapLegend.tsx` (one dot), `PilotPortrait.tsx` and `AoiDrawMap.tsx` still hold Cozy Meadow colours. They belong to Phases 3 to 5. `docs/UI_SYSTEM.md` still says the eyebrow is uppercase 11px (Phase 5).

## Phase 2: App shell, top bar and slide-over assistant

- [x] Top bar on a warm white surface with a bottom hairline, 56 px high: logo, pilot switcher, journey control (center), then connection icon, Tour, Ask FairFlow (with online/offline dot), the next-step button and More. `--bar`, `--on-bar`, `--on-bar-muted` removed.
- [x] Journey is a segmented control with a sliding thumb (`motion` `layoutId`), numbered steps, tooltips and testids kept. Mobile bottom bar has a sliding top indicator.
- [x] "Find the best plan" no longer shows in the top bar while the Plan settings run bar is visible (`runInSidebar`). Off Plan, or when the sidebar is a sheet, it still shows. Testids `primary-cta` and `run-plan` unchanged.
- [x] Assistant is a slide-over above the map (420 px, resizable, animated in and out). The map no longer resizes when it opens. Full-chat mode kept. It is closed by default.
- [x] Online/offline dot reads the existing `/copilot/status` query through `useAssistantState` (new, in `CopilotLauncher.tsx`). Shown on the Ask button and the drawer header.
- [x] Inspector is closed by default (`inspectorOpen: false`). It opens by itself after a run or when a field is selected, and a small "Result" button on the map reopens it.
- [x] `MotionConfig` follows the "Reduce motion" setting and the OS setting.
- [x] **Added at your request after the first screenshots:** Cormorant Garamond (OFL, local files in `public/fonts`, dependency `@fontsource-variable/cormorant-garamond` 5.3.0 in `package.json` and `package-lock.json`) for the wordmark and titles; Inter stays for body, nav, buttons and numbers. New logo mark (a drop with one flow line) and wordmark ("Fair" bold, "Flow" italic green). Slimmer navbar (hairline, no heavy borders). Buttons: tonal soft green primary, quiet secondary, smaller radii, softer shadows, press scale. `PageTransition` slides screens in from the direction of travel (new file `components/layout/PageTransition.tsx`). Long job errors wrap in the job tray.
- [x] `npm run build` and `npm run test` pass (118 tests). Checked in the browser at 1440 wide on Plan, Compare, What if, Impact and Trust. Not yet checked at 768 and 375.

**Files:** modified `components/layout/{AppShell,ContextBar,NavigationRail,AssistantPanel,JobTray}.tsx`, new `components/layout/PageTransition.tsx`, `components/ui/{Art,Button}.tsx`, `app/store.ts`, `app/index.css` (bar tokens removed, header 56 px), `features/copilot/CopilotLauncher.tsx`, `app/tokens.md`, `package.json`, `package-lock.json`, `public/fonts/*`. Not changed: `InspectorPanel`, `CopilotPanel`.

**Known:** the Vite dev server in Docker does not see edits on Windows. After changing files run `docker compose restart web`.

## Phase 3: Plan view, map overlays and sidebar

- [x] Large map card replaced by a compact centred pill (step badge, pilot name in the serif, field count, colour-by switcher, "About" popover with the question text). On tablets the "Plan settings" and "Result & fields" buttons sit below it.
- [x] Map legend and metric/zoom chips use a hairline ring and soft shadow; the pond dot uses tokens instead of hex.
- [x] Plan settings: groups separated by spacing and one divider (no nested boxes); flat season, works and assumptions inputs; slimmer slider track and thumb, quieter number fields.
- [x] One run button: the sidebar `RunBar`. The top bar hides its copy while the sidebar is docked, and the `ResultPanel` empty state points to the sidebar (it keeps its own button only when the sidebar is a sheet).
- [x] Solving state: rows divided by hairlines instead of boxes (server stage text, progress and Cancel unchanged).
- [x] `npm run build` and `npm run test` pass (118 tests). Checked at 1024 wide on Plan and the Plan settings sheet.

**Files:** modified `features/workspace/{WorkspaceScreen,ScenarioPanel,ResultPanel,SolveProgress}.tsx`, `features/workspace/inputs/*.tsx`, `components/map/{MapSlot,MapLegend}.tsx`, `components/ui/primitives.tsx`, `components/layout/AppShell.tsx`. `ResultStrip.tsx` holds only metric definitions (no markup), so it is unchanged.

## Phase 4: Compare, What if, Impact, Trust and empty states

- [x] New shared `EmptyState` (`components/status/index.tsx`): centred art, serif title, one sentence, one action. Used by Compare, Replay, What if, Impact and Report. `StatePanel` stays for inline errors and small panels. Trust/Evidence keeps its inline empty states.
- [x] Compare cards: hairline border; the recommended plan gets a brass edge and a soft raised shadow instead of a glow.
- [x] Replay chart series and the canopy ramp read design tokens through `cssVar()` instead of hex.
- [x] Charts already use token gridlines and tabular numbers (`EChart.tsx` unchanged).

**Files:** modified `components/status/index.tsx`, `features/compare/{CompareScreen,ReplayScreen}.tsx`, `features/explore/ExploreScreen.tsx`, `features/impact/{ImpactScreen,ReportScreen}.tsx`.

## Phase 5: Micro-animations, polish and checks

- [x] `stagger` utility (40 ms steps, first six children) on the SDG card grids; Compare cards keep their own stagger.
- [x] Dialogs, popovers, section cards and the command menu use a soft hairline border.
- [x] Reduced motion switches every transition and animation off (existing global rule).
- [x] Dead-token search: no uses of `--bar`, `--on-bar`, `--text-2xs` or Fraunces remain in `src`. Docs updated (`docs/UI_SYSTEM.md`, `web/src/app/tokens.md`).
- [x] `npm run build` and `npm run test` pass.
- [ ] Not run: `make ui-checks` (Playwright and axe), because `make` is not installed on this PC and it needs the frozen `app` image. Mobile (375) and dark theme were not re-checked after the last changes.

**Files:** modified `app/index.css`, `features/impact/SdgCards.tsx`, `components/ui/primitives.tsx`, `components/layout/CommandMenu.tsx`, `docs/UI_SYSTEM.md`, `web/src/app/tokens.md`.

## Risks and decisions

- Inspector default closed means the result panel is hidden before a run; the map pill and the sidebar run button carry the first-time flow.
- Tests that check layout text (`App.test.tsx`, `showcase.test.tsx`, copilot panel tests) may need small updates, each listed in its phase.
- Playwright specs use testids (`ask-aabflow`, `primary-cta`, `cta-run`); I will keep them.
- Fonts stay local and offline. Adding Geist later needs `make lock` and a lockfile commit.
