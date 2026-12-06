# FairFlow design tokens: "Ivory and Emerald"

Source of truth: `index.css` (`:root` for light, `:root[data-theme="dark"]` for the night theme).
Use tokens through Tailwind (`bg-surface`, `text-ink-secondary`, `border-border`) or `var(--token)`. Never hard-code hex in components.

## Mood
Ivory canvas, warm white panels, deep green-black ink. Deep emerald is the brand and action colour, brass marks "recommended". Hairline borders, soft warm shadows. No gradients, glow or blur.

## Colour (light)
| Token | Value | Use |
|---|---|---|
| `canvas` / `canvas-deep` | `#faf7f0` / `#f3eee2` | page background (ivory) |
| `surface` / `surface-raised` | `#fffdf8` / `#ffffff` | panels, cards, popovers, top bar |
| `surface-muted` / `-sunken` | `#f6f1e6` / `#ece5d4` | quiet groups, wells |
| `ink` / `-secondary` / `-tertiary` | `#1c2a24` / `#4a5a52` / `#5a6a61` | text (all ≥ 4.5:1 on every surface) |
| `water` | `#0f5a43` | the one brand and action green (token name kept for stability) |
| `water-deep` | `#0b4733` | strong text on `water-soft` |
| `water-soft` / `water-glow` | `#dcebe2` / `#3f9a78` | soft fills (tonal buttons), focus pulse |
| `vegetation` / `-soft` | `#1b7352` / `#ddefe5` | crops, "good" |
| `wheat` / `-ink` / `-soft` | `#7f611a` / `#5c4513` / `#f3e8c9` | brass: "recommended" highlights only |
| `warning`, `danger` (+ `-soft`) | see css | status colours |
| `border` / `border-strong` | `#e8e1d0` / `#8a8777` | hairlines / controls (≥ 3:1) |
| `focus` | `#2563eb` | focus ring |

Dark theme: same names on slate (`canvas #0b0f14`, `surface #121820`) with a light green accent (`water #7bd08f`).
The old top-bar tokens (`bar`, `on-bar`, `on-bar-muted`) are removed; the bar is a normal `surface` strip.

## Data colours
Charts and the map read `--seq-*` (yield, yellow to deep green), `--svc-*` (water service, pale to deep teal, kept teal so water still reads as water), `--div-*` (change, red to teal), `--series-*` (chart series) and `--plan-b0|b1|p|r` (the four plans, one colour everywhere; `--plan-p` is the brand green). These stay separate from the UI chrome.

## Type
- Cormorant Garamond (variable, local, with italic) for the wordmark and titles (`font-display`). Inter for body text, nav, buttons, tables and numbers. Noto Naskh Arabic for Urdu.
- Numbers, percentages, dates and IDs use `.num` (tabular figures).
- `.display` (titles): Cormorant Garamond 600, tracking -0.015em, line height 1.12. `.display-num` (big numbers): Inter 650, tabular lining figures, line height 1.1.
- `.eyebrow` (small section label): 12px, medium, sentence case, `ink-tertiary`.
- Body 14px (16px in presentation mode), line height 1.55. Other sizes come from Tailwind.

## Shape and depth
- Radius: sm 8 · md 12 · lg 16 · xl 20 · 2xl 24. Cards use lg or xl.
- Spacing on Tailwind's 4px grid. Shadows are warm and very soft: `shadow-1` (resting), `shadow-2` (raised), `shadow-3` (dialogs), `shadow-glow` (soft lift for the solid hero button).

## Motion
- Durations: control 150ms, panel 220ms, camera 400ms. Easing `--ease-out`.
- Screens slide in from the side of the journey they came from (`PageTransition`, 280ms). The journey thumb and the bottom bar indicator slide with a spring. Drawers slide and fade.
- Loading skeletons pulse; they never shimmer with a gradient.
- `prefers-reduced-motion` and `data-motion="reduced"` switch animation off.

## Rules for new UI
- Panels over the map use solid `bg-surface`; no blur, no translucent fills.
- Buttons: `primary` is tonal (`bg-water-soft` with `text-water-deep`), `secondary` is transparent with a hairline ring, `hero` is the one solid `bg-water`. Quiet panels are `bg-surface-muted`. Separate sections with spacing and one hairline, not nested boxes.
- Hard-coded hex is allowed only for map physical colours (`components/map/engine.ts`), `PilotPortrait.tsx` and `AoiDrawMap.tsx`. Replay chart series and the canopy ramp read tokens through `cssVar()`.
- Lists that should arrive one after another take the `stagger` class (40 ms steps, first six children).
