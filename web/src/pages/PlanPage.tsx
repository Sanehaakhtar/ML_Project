import { useEffect, useMemo, useState, type ReactNode } from "react";
import { ChevronDown, ChevronRight, Play, RotateCcw, X } from "lucide-react";
import { Input, TextField, Label } from "react-aria-components";
import { api, type LayoutPreview, type RunEntry, type WheatPreview } from "../api";
import { Legend, fieldHover, sowingColoring, sowingStrip } from "../mapkit";
import { Btn, KV, Segmented, Term, fmt } from "../ui";
import { closureChanged, layoutChanged, regionLabel, toScenario, waterChanged, wheatChanged } from "../workspace";
import { Note, PageHead, Progress, Section, Setting, StepFoot, useCtx, useView } from "./common";

const pct = (v: number) => `${Math.round(v * 100)}%`;

function formatAlpha(v: number): string {
  if (v <= 1e-6) return "0.00 · most wheat";
  if (v >= 1 - 1e-6) return "1.00 · equal floor";
  if (v >= 0.75 && v <= 0.85) return `${v.toFixed(2)} · balanced`;
  if (v < 0.75) return `${v.toFixed(2)} · more wheat`;
  return `${v.toFixed(2)} · protect tail`;
}

const ALPHA_PRESETS: { value: number; label: string; title: string }[] = [
  { value: 0, label: "Most wheat", title: "Maximise total grain across the area (α = 0)" },
  { value: 0.8, label: "Balanced", title: "Keep every field within 80% of the best possible floor (α = 0.8)" },
  { value: 1, label: "Protect tail", title: "Lift the worst-off field as high as possible (α = 1.0)" },
];

function seasonDate(md: string, season: { start: string }) {
  // Closure dates are month-day; the rabi season starts in October, so January belongs to the next year.
  const y = Number(season.start.slice(0, 4));
  return `${Number(md.slice(0, 2)) >= 7 ? y : y + 1}-${md}`;
}

function Disclosure(props: { title: string; summary: ReactNode; note?: ReactNode; defaultOpen?: boolean; children: ReactNode }) {
  const [open, setOpen] = useState(Boolean(props.defaultOpen));
  return (
    <section className="border-b border-line">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className="w-full flex items-center justify-between gap-4 px-5 py-3.5 text-left hover:bg-sunk outline-none cursor-default focus-visible:outline-2 focus-visible:outline-accent focus-visible:-outline-offset-2"
      >
        <span className="flex items-center gap-2 text-body font-[620] text-ink">
          {open ? <ChevronDown size={14} strokeWidth={1.75} className="text-ink-3 shrink-0" /> : <ChevronRight size={14} strokeWidth={1.75} className="text-ink-3 shrink-0" />}
          {props.title}
        </span>
        <span className="num text-meta text-ink-3 truncate">{props.summary}</span>
      </button>
      {open && (
        <div className="px-5 pb-5">
          {props.note && <p className="text-ui text-ink-3 mb-2 max-w-[62ch]">{props.note}</p>}
          {props.children}
        </div>
      )}
    </section>
  );
}

export function ActiveRuns(props: { runs: RunEntry[]; onOpen: (id: string) => void; refresh: () => void }) {
  const active = props.runs.filter((r) => r.status.state === "queued" || r.status.state === "running");
  if (!active.length) return null;
  return (
    <div className="grid gap-3">
      {active.map((r) => (
        <div key={r.id} className="grid gap-1.5">
          <div className="flex items-baseline justify-between gap-3">
            <button type="button" className="text-ui font-[600] truncate text-left hover:underline underline-offset-2 cursor-default" onClick={() => props.onOpen(r.id)}>
              {r.config.name}
            </button>
            <span className="num text-meta text-ink-3 shrink-0">
              {r.status.state === "queued" ? "waiting" : `${pct(r.status.progress ?? 0)} · ${Math.round(r.status.elapsed_s ?? 0)} s`}
            </span>
          </div>
          <Progress value={r.status.progress ?? 0} />
          <div className="flex items-center justify-between gap-3">
            <span className="text-meta text-ink-3 truncate">{r.status.message}</span>
            <Btn kind="quiet" className="h-6 px-1.5" aria-label={`Cancel ${r.config.name}`} onPress={() => api.deleteRun(r.id).then(props.refresh)}>
              <X size={12} strokeWidth={1.75} />
              Cancel
            </Btn>
          </div>
        </div>
      ))}
    </div>
  );
}

export function PlanPage() {
  const { meta, limits, geo, canals, draft, setDraft, area, areaIds, runs, refreshRuns, go } = useCtx();
  const R = limits.ranges;
  const W = limits.defaults.water;
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [valuesText, setValuesText] = useState(draft.sweep.values.map((v) => (draft.sweep.vary === "supply" ? Math.round(v * 100) : v)).join(", "));

  // With changed wheat or layout rules, count what the run will actually plan (both previews are
  // cached on the server from the earlier steps, so this is usually instant).
  const wheatRules = wheatChanged(draft, limits);
  const layoutRules = layoutChanged(draft, limits);
  const wheatKey = JSON.stringify([draft.region, wheatRules]);
  const layoutKey = JSON.stringify([draft.region, layoutRules]);
  const [wheatPrev, setWheatPrev] = useState<{ key: string; p: WheatPreview } | null>(null);
  const [layoutPrev, setLayoutPrev] = useState<{ key: string; p: LayoutPreview } | null>(null);
  useEffect(() => {
    if (!Object.keys(wheatRules).length) return;
    let live = true;
    api.wheatPreview(draft.region, wheatRules).then((p) => live && setWheatPrev({ key: wheatKey, p }), () => {});
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wheatKey]);
  useEffect(() => {
    if (!Object.keys(layoutRules).length) return;
    let live = true;
    api.layoutPreview(draft.region, layoutRules).then((p) => live && setLayoutPrev({ key: layoutKey, p }), () => {});
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [layoutKey]);
  const yourWheat = Object.keys(wheatRules).length ? (wheatPrev?.key === wheatKey ? wheatPrev.p : undefined) : null;
  const yourLayout = Object.keys(layoutRules).length ? (layoutPrev?.key === layoutKey ? layoutPrev.p : undefined) : null;

  const sowing = useMemo(() => {
    const m = new Map<string, string>();
    if (yourWheat) {
      for (const [id, d] of Object.entries(yourWheat.sowing)) m.set(id, d);
      return m;
    }
    for (const f of geo.features) {
      const p = f.properties as Record<string, unknown>;
      const sow = p.sowing_date && p.sowing_date !== "NaT" ? String(p.sowing_date) : null;
      if (p.wheat && sow && (!areaIds || areaIds.has(String(p.field_id)))) m.set(String(p.field_id), sow);
    }
    return m;
  }, [geo, areaIds, yourWheat]);
  const sc = useMemo(() => sowingColoring(sowing), [sowing]);

  useView(
    () => ({
      coloring: sc.c,
      legendTitle: "Wheat to plan",
      legend: <Legend stops={sc.stops} format={(v) => fmt.date(new Date(v * 864e5))} note="Sowing date of each wheat field in the area. The planner times each one's turns from it." />,
      extras: { region: area?.outline ?? null, dimUncoloured: true },
      strip: sowingStrip(geo, sowing, sc.stops),
      hoverText: fieldHover(),
    }),
    [sc, area, geo, sowing],
  );

  const setW = (k: keyof typeof draft.water) => (v: number) => setDraft((d) => ({ ...d, water: { ...d.water, [k]: v } }));
  const wheatN = Object.keys(wheatRules).length;
  const layN = Object.keys(layoutRules).length;
  const waterN = Object.keys(waterChanged(draft, limits)).length;
  const closureOff = closureChanged(draft, limits);
  const watercourseAdjusted = waterN + (closureOff ? 1 : 0);
  const vary = draft.sweep.vary;

  const parsed = useMemo(() => {
    const xs = valuesText
      .split(/[,\s]+/)
      .filter(Boolean)
      .map(Number)
      .filter((x) => Number.isFinite(x))
      .map((x) => (vary === "supply" ? x / 100 : x));
    const [lo, hi] = vary === "supply" ? R.supply : R.alpha;
    const ok = xs.length >= 2 && xs.length <= 9 && xs.every((x) => x >= lo && x <= hi);
    return { xs: [...new Set(xs)].sort((a, b) => a - b), ok, lo, hi };
  }, [valuesText, vary, R]);

  const planned = yourWheat ? yourWheat.with_sowing_date : (area?.planned_wheat ?? 0);
  const watercourses = yourLayout ? yourLayout.commands.length : area?.watercourses;
  const counting = yourWheat === undefined || yourLayout === undefined;
  // Measured on this machine: a fixed part (scoring, warabandi, writing out) plus the solves.
  // Standard: 113 s for 2,110 fields, 170 s for the block's 5,948; quick 67 s for 2,110.
  const [base, perField] = { quick: [50, 0.008], standard: [82, 0.015], thorough: [150, 0.062] }[draft.effort];
  const perPlan = base + perField * planned;
  const n = draft.kind === "sweep" ? parsed.xs.length : 1;
  const eta = perPlan * n + (wheatN ? 4 : 0);

  const effortLabel = { quick: "Quick", standard: "Standard", thorough: "Thorough" }[draft.effort];
  const sweepSummary =
    draft.kind === "sweep"
      ? `${vary === "supply" ? "Supply" : "Sharing"} sweep (${parsed.xs.length}) · ${effortLabel}`
      : `Single run · ${effortLabel}`;

  const autoName = () => {
    const where = draft.region.kind === "all" ? "Whole block" : draft.region.kind === "canal" ? regionLabel(draft.region, canals?.canals ?? null) : "Drawn area";
    if (draft.kind === "sweep") return `${where}: ${vary === "supply" ? "supply" : "sharing"} sweep`;
    return `${where}: ${pct(draft.supply)} supply, ${draft.alpha === 0 ? "most wheat" : `sharing ${draft.alpha.toFixed(2)}`}`;
  };

  const start = () => {
    setBusy(true);
    setErr(null);
    if (draft.kind === "sweep") setDraft((d) => ({ ...d, sweep: { ...d.sweep, values: parsed.xs } }));
    const s = toScenario({ ...draft, sweep: { vary, values: parsed.xs } }, limits, name.trim() || autoName());
    api.startRun(s).then(
      (r) => {
        refreshRuns();
        go({ step: "results", run: r.id });
      },
      (e) => {
        setErr(String(e.message ?? e));
        setBusy(false);
      },
    );
  };

  return (
    <div>
      <PageHead title="Set the water and run the plan">
        <p>
          The planner gives each wheat field its turns in the weeks its crop gains most, within what the canal delivers each week, and compares the result with warabandi on the same water.
        </p>
      </PageHead>

      <Section title="What you're planning">
        <KV
          rows={[
            [
              "Area",
              <button type="button" className="underline underline-offset-2 decoration-line-strong hover:decoration-ink cursor-default" onClick={() => go({ step: "area" })}>
                {regionLabel(draft.region, canals?.canals ?? null)}
              </button>,
            ],
            ["Wheat & watercourses", !area || counting ? "counting…" : `${fmt.int(planned)} fields on ${watercourses} watercourse${watercourses === 1 ? "" : "s"}`],
            ...(wheatN || layN
              ? ([
                  [
                    "Adjusted rules",
                    <span className="inline-flex items-center gap-2">
                      {wheatN > 0 && (
                        <button type="button" className="underline underline-offset-2 decoration-line-strong hover:decoration-ink cursor-default" onClick={() => go({ step: "wheat" })}>
                          wheat ({wheatN})
                        </button>
                      )}
                      {layN > 0 && (
                        <button type="button" className="underline underline-offset-2 decoration-line-strong hover:decoration-ink cursor-default" onClick={() => go({ step: "watercourses" })}>
                          layout ({layN})
                        </button>
                      )}
                    </span>,
                  ],
                ] as [ReactNode, ReactNode][])
              : []),
          ]}
        />
      </Section>

      <Section title="Canal supply" note="What the canal carries this rabi season, as a share of its design supply. Shortages of 20–40% are common in dry years.">
        <Setting
          label="Supply"
          value={draft.supply}
          base={limits.defaults.supply}
          range={R.supply}
          step={0.05}
          format={pct}
          onChange={(v) => setDraft((d) => ({ ...d, supply: v }))}
          help="Every outlet gets this share of its full flow, every week the canal runs."
        />
      </Section>

      <Section title="Sharing">
        <div className="flex border border-line-strong bg-raised mb-3" role="group" aria-label="Sharing presets">
          {ALPHA_PRESETS.map((p) => {
            const on = Math.abs(draft.alpha - p.value) < 1e-6;
            return (
              <button
                key={p.value}
                type="button"
                title={p.title}
                aria-pressed={on}
                onClick={() => setDraft((d) => ({ ...d, alpha: p.value }))}
                className={`flex-1 h-7 px-2 text-ui font-[550] whitespace-nowrap border-l border-line-strong first:border-l-0 outline-none cursor-default focus-visible:outline-2 focus-visible:outline-accent focus-visible:-outline-offset-2 ${
                  on ? "bg-ink text-white" : "text-ink-2 hover:bg-sunk hover:text-ink"
                }`}
              >
                {p.label}
              </button>
            );
          })}
        </div>
        <Setting
          label="Balance"
          value={draft.alpha}
          base={limits.defaults.alpha}
          range={R.alpha}
          step={0.05}
          format={formatAlpha}
          onChange={(v) => setDraft((d) => ({ ...d, alpha: v }))}
          help={
            <>
              At 0 water goes wherever it grows the most grain. Higher values lift the worst-off field first, then grow as much wheat as possible above that floor.{" "}
              <Term tip="0.8 keeps every field at or above 80% of the best possible worst-field yield. 1.0 maximises the worst field outright.">How the floor works</Term>
            </>
          }
        />
      </Section>

      <Disclosure
        title="In the watercourse"
        summary={watercourseAdjusted ? `${watercourseAdjusted} adjusted` : "Defaults"}
        note="How water behaves between the outlet and the crop, and when the canal closes for desilting."
      >
        <Setting
          label="Outlet allowance"
          value={draft.water.water_allowance_l_s_ha}
          base={W.water_allowance_l_s_ha}
          range={R.water_allowance_l_s_ha}
          step={0.01}
          format={(v) => `${v.toFixed(2)} L/s/ha`}
          onChange={setW("water_allowance_l_s_ha")}
          help="Outlet flow per hectare commanded at full supply: about 3 cusecs per 1,000 acres."
        />
        <Setting
          label="Seepage loss"
          value={draft.water.loss_per_km}
          base={W.loss_per_km}
          range={R.loss_per_km}
          step={0.01}
          format={(v) => `${Math.round(v * 100)}% a km`}
          onChange={setW("loss_per_km")}
          help="Share of the flow lost for each kilometre of unlined watercourse. Lining the channel cuts it sharply."
        />
        <Setting
          label="Water per turn"
          value={draft.water.depth_mm}
          base={W.depth_mm}
          range={R.depth_mm}
          step={5}
          format={(v) => `${v} mm`}
          onChange={setW("depth_mm")}
          help="Depth delivered to the field in one turn, before field losses."
        />
        <Setting
          label="Field efficiency"
          value={draft.water.application_efficiency}
          base={W.application_efficiency}
          range={R.application_efficiency}
          step={0.01}
          format={(v) => pct(v)}
          onChange={setW("application_efficiency")}
          help="Share of a turn the roots can use. Around 60% on unlevelled basins, more on laser-levelled land."
        />
        <Setting
          label="Soil moisture at sowing"
          value={draft.water.initial_moisture_pct}
          base={W.initial_moisture_pct}
          range={R.initial_moisture_pct}
          step={5}
          format={(v) => `${v}% full`}
          onChange={setW("initial_moisture_pct")}
          help="How full the root zone is at sowing, after the rauni pre-sowing watering."
        />
        <div className="pt-3 border-t border-line">
          <div className="flex items-baseline justify-between gap-3 mb-2">
            <span className="text-ui text-ink-2">Annual canal closure</span>
            {closureOff ? (
              <button
                type="button"
                onClick={() => setDraft((d) => ({ ...d, closure: [...limits.defaults.closure] as [string, string] }))}
                className="shrink-0 inline-flex items-center gap-1 text-meta text-ink-2 hover:text-ink cursor-default"
              >
                <RotateCcw size={11} strokeWidth={1.75} />
                default
              </button>
            ) : (
              <span className="text-meta text-ink-3">default</span>
            )}
          </div>
          <div className="grid grid-cols-2 gap-4">
            {(["Closed from", "Open again"] as const).map((label, i) => (
              <TextField key={label} className="grid gap-1">
                <Label className="text-meta text-ink-3">{label}</Label>
                <Input
                  type="date"
                  min={meta.season.start}
                  max={meta.season.end}
                  value={seasonDate(draft.closure[i], meta.season)}
                  onChange={(e) => {
                    const v = e.target.value;
                    if (v) setDraft((d) => ({ ...d, closure: (i === 0 ? [v.slice(5), d.closure[1]] : [d.closure[0], v.slice(5)]) as [string, string] }));
                  }}
                  className="h-8 px-2 border border-line-strong bg-raised text-ui num outline-none focus-visible:outline-2 focus-visible:outline-accent"
                />
              </TextField>
            ))}
          </div>
          <p className="text-meta text-ink-3 mt-1.5">No water reaches any outlet between these dates; the strip under the map hatches them.</p>
        </div>
        {waterN > 0 && <p className="text-meta text-ink-3 pt-2">The crop model was trained across these ranges, so every value here is inside what it has seen.</p>}
      </Disclosure>

      <Disclosure title="Sweep & solver effort" summary={sweepSummary} defaultOpen={draft.kind === "sweep"}>
        <div className="grid gap-3">
          <Segmented
            label="What to run"
            value={draft.kind}
            onChange={(k) => setDraft((d) => ({ ...d, kind: k }))}
            options={[
              { value: "plan", label: "One plan" },
              { value: "sweep", label: "A sweep of plans" },
            ]}
          />
          {draft.kind === "sweep" && (
            <div className="grid gap-2">
              <p className="text-ui text-ink-3">The same plan at several values of one setting, to see how production and the worst-off field move with it.</p>
              <div className="flex flex-wrap items-center gap-3">
                <Segmented
                  label="Vary"
                  value={vary}
                  onChange={(v) => {
                    setDraft((d) => ({ ...d, sweep: { ...d.sweep, vary: v } }));
                    setValuesText(v === "supply" ? "60, 80, 100" : "0, 0.5, 0.8, 1");
                  }}
                  options={[
                    { value: "supply", label: "Canal supply" },
                    { value: "alpha", label: "Sharing" },
                  ]}
                />
                <TextField className="flex items-center gap-2 flex-1 min-w-[180px]">
                  <Label className="text-ui text-ink-2 whitespace-nowrap">{vary === "supply" ? "Values, %" : "Values"}</Label>
                  <Input
                    value={valuesText}
                    onChange={(e) => setValuesText(e.target.value)}
                    className={`h-8 px-2 flex-1 border bg-raised text-ui num outline-none focus-visible:outline-2 focus-visible:outline-accent ${parsed.ok ? "border-line-strong" : "border-warn"}`}
                  />
                </TextField>
              </div>
              {!parsed.ok && (
                <p className="text-meta text-warn">
                  Two to nine values between {vary === "supply" ? `${pct(parsed.lo)} and ${pct(parsed.hi)}` : `${parsed.lo} and ${parsed.hi}`}, separated by commas.
                </p>
              )}
            </div>
          )}
          <div className="grid gap-1.5">
            <Segmented
              label="Effort"
              value={draft.effort}
              onChange={(e) => setDraft((d) => ({ ...d, effort: e }))}
              options={[
                { value: "quick", label: "Quick" },
                { value: "standard", label: "Standard" },
                { value: "thorough", label: "Thorough" },
              ]}
            />
            <p className="text-meta text-ink-3">{limits.effort[draft.effort]}</p>
          </div>
        </div>
      </Disclosure>

      <Section title="Run">
        <div className="grid gap-3">
          <TextField className="grid gap-1">
            <Label className="text-ui text-ink-2">Name (optional)</Label>
            <Input
              value={name}
              placeholder={autoName()}
              onChange={(e) => setName(e.target.value)}
              className="h-8 px-2 border border-line-strong bg-raised text-ui outline-none focus-visible:outline-2 focus-visible:outline-accent placeholder:text-ink-3"
            />
          </TextField>
          {err && <Note tone="warn">{err}</Note>}
        </div>
      </Section>

      {runs && runs.some((r) => r.status.state === "queued" || r.status.state === "running") && (
        <Section title="On the machine now" note="Runs go one at a time, each in its own process. You can leave this page; they keep going.">
          <ActiveRuns runs={runs} refresh={refreshRuns} onOpen={(id) => go({ step: "results", run: id })} />
        </Section>
      )}

      {/* Run stays in view at the foot of the page, whatever is scrolled. */}
      <StepFoot back="watercourses">
        <span className="hidden sm:inline text-meta text-ink-3 text-right">
          Roughly {eta < 90 ? `${Math.round(eta / 5) * 5} s` : `${Math.round(eta / 60)} min`}
          {n > 1 ? ` for ${n} plans` : ""}
        </span>
        <Btn kind="primary" isDisabled={busy || !planned || (draft.kind === "sweep" && !parsed.ok)} onPress={start}>
          <Play size={13} strokeWidth={2} />
          {draft.kind === "sweep" ? `Run ${parsed.xs.length} plans` : "Run the plan"}
        </Btn>
      </StepFoot>
    </div>
  );
}
