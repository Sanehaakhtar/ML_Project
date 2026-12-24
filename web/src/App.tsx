import { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { SlidersHorizontal } from "lucide-react";
import { api, get, type AreaPreview, type Canals, type Limits, type Meta, type Overlay, type RunEntry } from "./api";
import { MapView, boundsOf, type MapLayers } from "./MapView";
import { LineKey, NO_VIEW, type View } from "./mapkit";
import { SeasonStrip } from "./strip";
import { Cmd, Empty, Mark, PopoverButton, Range, Toggle, fmt } from "./ui";
import { STEPS, draftStepModified, useDraft, useRoute, useSettled, type Step } from "./workspace";
import { CtxContext, type Ctx } from "./pages/common";
import { AreaPage } from "./pages/AreaPage";
import { WheatPage } from "./pages/WheatPage";
import { WatercoursesPage } from "./pages/WatercoursesPage";
import { PlanPage } from "./pages/PlanPage";
import { SheetsPage } from "./pages/SheetsPage";

// ECharts-heavy routes are lazy-loaded so Steps 1–4 and Turn sheets stay fast on weak CPUs.
const ResultsPage = lazy(() => import("./pages/ResultsPage").then((m) => ({ default: m.ResultsPage })));
const ComparePage = lazy(() => import("./pages/ComparePage").then((m) => ({ default: m.ComparePage })));
const ResultsView = lazy(() => import("./ResultsView").then((m) => ({ default: m.ResultsView })));

// The NDVI image's colours (webexport.NDVI_STOPS), from 0.05 to 0.85.
const NDVI_RAMP = ["#b0a080", "#d6cd8c", "#96be64", "#468c46", "#19552d"];

function runsSignature(list: RunEntry[]): string {
  return JSON.stringify(
    list.map((r) => [
      r.id,
      r.status.state,
      r.status.progress ?? null,
      r.status.message ?? null,
      r.status.elapsed_s != null ? Math.round(r.status.elapsed_s) : null,
      r.summary != null,
    ]),
  );
}

function LayerSettings(props: { layers: MapLayers; setLayers: (f: (l: MapLayers) => MapLayers) => void }) {
  const L = props.layers;
  const set = (patch: Partial<MapLayers>) => props.setLayers((l) => ({ ...l, ...patch }));
  return (
    <div className="grid gap-3.5">
      <div className="text-ui font-[620]">Map layers</div>
      <Range label="Field colour" value={L.fieldsOpacity} min={0} max={1} step={0.05} onChange={(v) => set({ fieldsOpacity: v })} format={(v) => fmt.pct(v)} />
      <Toggle isSelected={L.waterways} onChange={(v) => set({ waterways: v })}>
        Canals, watercourses, outlets
      </Toggle>
      <Toggle isSelected={L.commands} onChange={(v) => set({ commands: v })}>
        Watercourse outlines
      </Toggle>
      <p className="text-meta text-ink-3">Pick the satellite image and NDVI date on the strip under the map.</p>
    </div>
  );
}

interface StepCues {
  area: boolean;
  wheat: boolean;
  watercourses: boolean;
  plan: boolean;
  customDone: number;
}

function StepNav(props: { step: Step; onStep: (s: Step) => void; active: RunEntry[]; cues: StepCues | null }) {
  const running = props.active.find((r) => r.status.state === "running");
  const cues = props.cues;
  return (
    <nav aria-label="Steps" className="no-scrollbar flex items-stretch self-stretch min-w-0 overflow-x-auto">
      {STEPS.map((s, i) => {
        const on = s.id === props.step;
        const modified =
          cues &&
          ((s.id === "area" && cues.area) ||
            (s.id === "wheat" && cues.wheat) ||
            (s.id === "watercourses" && cues.watercourses) ||
            (s.id === "plan" && cues.plan));
        const hasCustomResults = cues != null && s.id === "results" && (props.active.length > 0 || cues.customDone > 0);
        const hint =
          modified
            ? `${s.short} (adjusted from default)`
            : s.id === "results" && props.active.length > 0
              ? `${s.short} (${props.active.length} running)`
              : s.id === "results" && cues && cues.customDone > 0
                ? `${s.short} (${cues.customDone} custom run${cues.customDone === 1 ? "" : "s"})`
                : s.short;
        return (
          <button
            key={s.id}
            type="button"
            title={hint}
            aria-current={on ? "step" : undefined}
            onClick={() => props.onStep(s.id)}
            className={`relative flex items-center gap-2 px-2 md:px-3 text-ui whitespace-nowrap outline-none cursor-default focus-visible:outline-2 focus-visible:outline-accent focus-visible:-outline-offset-2 ${
              on ? "text-ink font-[650]" : "text-ink-2 hover:text-ink"
            }`}
          >
            <span className={`relative num w-4 h-4 grid place-items-center text-[10px] font-[650] border ${on ? "bg-ink text-white border-ink" : "border-line-strong text-ink-3"}`}>
              {i + 1}
              {(modified || (hasCustomResults && !running)) && (
                <span className={`absolute -top-[2px] -right-[2px] w-[4px] h-[4px] ${on ? "bg-accent" : "bg-accent"}`} aria-hidden />
              )}
            </span>
            {/* Narrow screens keep the current step's name; the others show their number (and name on hover). */}
            <span className={on ? "" : "hidden xl:inline"}>{s.label}</span>
            {s.id === "results" && props.active.length > 0 && (
              <span className="num text-[10px] text-accent font-[650] hidden xl:inline" aria-label={`${props.active.length} active`}>
                {props.active.length}
              </span>
            )}
            {on && <span className="absolute left-0 right-0 bottom-0 h-[2px] bg-ink" />}
            {s.id === "results" && running && (
              <span className="absolute left-3 right-3 bottom-[6px] h-[2px] bg-line" aria-label={`A run is ${Math.round((running.status.progress ?? 0) * 100)}% done`}>
                <span className="block h-full bg-accent transition-[width] duration-500" style={{ width: `${Math.round((running.status.progress ?? 0) * 100)}%` }} />
              </span>
            )}
          </button>
        );
      })}
    </nav>
  );
}

export default function App() {
  const [meta, setMeta] = useState<Meta | null>(null);
  const [limits, setLimits] = useState<Limits | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [geo, setGeo] = useState<GeoJSON.FeatureCollection | null>(null);
  const [canals, setCanals] = useState<Canals | null>(null);
  const [network, setNetwork] = useState<GeoJSON.FeatureCollection | null>(null);
  const [runs, setRuns] = useState<RunEntry[] | null>(null);
  const [area, setArea] = useState<AreaPreview | null>(null);
  const [areaBusy, setAreaBusy] = useState(false);
  const [field, setField] = useState<string | null>(null);
  const [view, setView] = useState<View>(NO_VIEW);
  const [layers, setLayers] = useState<MapLayers>({ rgb: null, ndvi: null, ndviOpacity: 0.85, fieldsOpacity: 0.7, waterways: true, commands: true });
  const [route, go] = useRoute();
  const [draft, setDraft] = useDraft(limits);

  useEffect(() => {
    api.meta().then((m) => {
      setMeta(m);
      const rgb = m.overlays.filter((o) => o.kind === "rgb");
      const mid = rgb.find((o) => o.date >= `${m.season.start.slice(0, 4)}-12-15`) ?? rgb[rgb.length - 1] ?? null;
      setLayers((l) => ({ ...l, rgb: mid }));
    }, (e) => setErr(String(e.message ?? e)));
    api.limits().then(setLimits, (e) => setErr(String(e.message ?? e)));
    get<GeoJSON.FeatureCollection>("/layers/fields.geojson").then(setGeo, () => setErr((e) => e ?? "Map layers are missing."));
    api.canals().then(setCanals, () => setCanals(null));
    api.network().then(setNetwork, () => setNetwork(null));
  }, []);

  // Runs: poll quickly while one is active, slowly otherwise; pause when tab is hidden; skip state updates when unchanged.
  const runsSigRef = useRef<string>("");
  const refreshRuns = useCallback(() => {
    api.runs().then(
      (list) => {
        const sig = runsSignature(list);
        if (sig !== runsSigRef.current) {
          runsSigRef.current = sig;
          setRuns(list);
        }
      },
      () => undefined,
    );
  }, []);
  const active = useMemo(() => (runs ?? []).filter((r) => r.status.state === "queued" || r.status.state === "running"), [runs]);
  const activeCount = active.length;
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => {
    const schedule = () => {
      window.clearTimeout(timer.current);
      if (document.hidden) return;
      timer.current = window.setTimeout(() => {
        refreshRuns();
        schedule();
      }, activeCount ? 1500 : 20000);
    };
    const onVis = () => {
      if (!document.hidden) {
        refreshRuns();
        schedule();
      } else {
        window.clearTimeout(timer.current);
      }
    };
    refreshRuns();
    schedule();
    document.addEventListener("visibilitychange", onVis);
    return () => {
      window.clearTimeout(timer.current);
      document.removeEventListener("visibilitychange", onVis);
    };
  }, [activeCount, refreshRuns]);

  // The area preview follows the draft's region.
  const region = useSettled(draft?.region ?? null, 250);
  useEffect(() => {
    if (!region) return;
    let live = true;
    setAreaBusy(true);
    api.areaPreview(region).then(
      (a) => live && (setArea(a), setAreaBusy(false)),
      () => live && (setArea(null), setAreaBusy(false)),
    );
    return () => {
      live = false;
    };
  }, [region]);
  const areaIds = useMemo(() => (area && draft?.region.kind !== "all" ? new Set(area.field_ids) : null), [area, draft?.region.kind]);

  // A new step starts with nothing picked.
  useEffect(() => setField(null), [route.step]);

  const cues = useMemo<StepCues | null>(() => {
    if (!draft || !limits) return null;
    const m = draftStepModified(draft, limits);
    const customDone = (runs ?? []).filter((r) => !r.config.builtin && r.status.state === "done").length;
    return { area: m.area, wheat: m.wheat, watercourses: m.watercourses, plan: m.plan, customDone };
  }, [draft, limits, runs]);

  const rgb = useMemo(() => (meta ? meta.overlays.filter((o) => o.kind === "rgb") : []), [meta]);
  const ndvi = useMemo(() => (meta ? meta.overlays.filter((o) => o.kind === "ndvi") : []), [meta]);

  const regionKey = JSON.stringify(draft?.region ?? null);
  const areaFit = useMemo(() => {
    if (!meta) return null;
    return { key: `${route.step}|${area?.fields ?? 0}|${regionKey}`, bounds: boundsOf(area?.outline) ?? meta.bbox };
  }, [route.step, area, regionKey, meta]);

  const extras = useMemo(() => ({ ...view.extras, fit: view.extras?.fit ?? areaFit }), [view.extras, areaFit]);

  const ctx = useMemo<Ctx | null>(() => {
    if (!meta || !limits || !geo || !draft) return null;
    return { meta, limits, geo, canals, network, draft, setDraft, area, areaBusy, areaIds, runs, refreshRuns, route, go, field, setField, setView };
  }, [meta, limits, geo, canals, network, draft, setDraft, area, areaBusy, areaIds, runs, refreshRuns, route, go, field]);

  const header = (
    <header className="h-12 shrink-0 flex items-center gap-x-3 md:gap-x-5 px-3 md:px-5 bg-panel border-b border-line">
      <a href="#/area" className="flex items-center gap-2.5 shrink-0 outline-none focus-visible:outline-2 focus-visible:outline-accent">
        <Mark />
        <span className="wordmark text-[15px] hidden sm:inline">AabFlow</span>
      </a>
      {meta && (
        <div className="hidden 2xl:flex min-w-0 items-baseline gap-2 pl-5 border-l border-line">
          <span className="text-ui font-[600] truncate max-w-[240px]">{meta.name}</span>
          <span className="text-ui text-ink-3 shrink-0">
            rabi {meta.season.start.slice(0, 4)}–{meta.season.end.slice(2, 4)}
          </span>
        </div>
      )}
      <div className="flex-1 min-w-0 flex justify-center self-stretch">
        <StepNav step={route.step} onStep={(s) => go({ step: s, run: s === "results" || s === "sheets" ? route.run : undefined })} active={active} cues={cues} />
      </div>
      <a
        href="#/evidence"
        aria-current={route.step === "evidence" ? "page" : undefined}
        className={`shrink-0 inline-flex items-center h-8 px-3 border text-ui font-[560] outline-none focus-visible:outline-2 focus-visible:outline-accent ${
          route.step === "evidence" ? "bg-ink text-white border-ink" : "bg-raised border-line-strong hover:bg-sunk"
        }`}
      >
        How well it works
      </a>
    </header>
  );

  if (route.step === "evidence")
    return (
      <div className="h-full flex flex-col">
        {header}
        <main className="flex-1 min-h-0 bg-ground">
          <Suspense fallback={<Empty>Loading report</Empty>}>
            <ResultsView meta={meta} />
          </Suspense>
        </main>
      </div>
    );

  if (err || !ctx || !meta || !draft)
    return (
      <div className="h-full flex flex-col">
        {header}
        <main className="flex-1 min-h-0 grid place-items-center">
          {err ? (
            <div className="max-w-[52ch] text-body text-ink-2">
              <p className="text-sub font-[650] text-ink mb-2">The map needs the field pipeline</p>
              <p>{err.replace(/^Error: /, "")}</p>
              <p className="mt-3">
                Run <Cmd>aab fields build</Cmd> and then <Cmd>aab web-export</Cmd>. The model report already works: open <b>How well it works</b> above.
              </p>
            </div>
          ) : (
            <span className="text-ui text-ink-3">Loading the study area</span>
          )}
        </main>
      </div>
    );

  const closure = route.step === "plan" ? draft.closure : meta.planner.closure;
  const Page = { area: AreaPage, wheat: WheatPage, watercourses: WatercoursesPage, plan: PlanPage, results: ResultsPage, compare: ComparePage, sheets: SheetsPage }[route.step];

  return (
    <CtxContext.Provider value={ctx}>
      <div className="h-full flex flex-col">
        {header}
        {/* Wide screens: map beside the panel. Narrow: map on top, the panel below, the page scrolls. */}
        <main className="flex-1 min-h-0 flex flex-col overflow-y-auto lg:flex-row lg:overflow-hidden">
          <div className="h-[58vh] shrink-0 min-w-0 flex flex-col lg:h-auto lg:flex-1 lg:shrink">
            <div className="flex-1 min-h-0">
              <MapView meta={meta} fields={geo} coloring={view.coloring} layers={layers} extras={extras} selectedField={field} onSelectField={setField} hoverText={view.hoverText}>
                {/* Single left-side stack keeps the page key and the NDVI ramp from ever colliding on short viewports. */}
                {(view.legend || layers.ndvi) && (
                  <div className="pointer-events-none absolute left-4 top-4 bottom-10 flex flex-col justify-between gap-2 w-[min(272px,calc(100%-160px))] min-w-[200px]">
                    {view.legend ? (
                      <div className="pointer-events-auto min-h-0 overflow-y-auto bg-panel border border-line-strong px-3.5 pt-3 pb-3.5">
                        {view.legendTitle && <div className="text-meta text-ink-3 mb-1.5">{view.legendTitle}</div>}
                        {view.legend}
                        <LineKey waterways={layers.waterways} commands={layers.commands} />
                      </div>
                    ) : (
                      <div />
                    )}
                    {layers.ndvi && (
                      <div className="pointer-events-auto shrink-0 w-[min(240px,100%)] bg-panel border border-line-strong px-3 pt-2 pb-2.5">
                        <div className="flex items-baseline justify-between gap-2">
                          <span className="text-meta text-ink-3">Greenness (NDVI), {fmt.date(layers.ndvi.date)}</span>
                          <button type="button" className="text-meta text-ink-2 hover:text-ink underline underline-offset-2 cursor-default" onClick={() => setLayers((l) => ({ ...l, ndvi: null }))}>
                            Hide
                          </button>
                        </div>
                        <div className="flex h-2 mt-1.5">
                          {NDVI_RAMP.map((c) => (
                            <div key={c} className="flex-1" style={{ background: c }} />
                          ))}
                        </div>
                        <div className="flex justify-between text-meta text-ink-2 mt-1">
                          <span>bare soil</span>
                          <span>dense crop</span>
                        </div>
                      </div>
                    )}
                  </div>
                )}
                <div className="absolute right-[52px] top-[10px]">
                  <PopoverButton
                    ariaLabel="Map layers"
                    label={
                      <>
                        <SlidersHorizontal size={14} strokeWidth={1.75} />
                        Layers
                      </>
                    }
                  >
                    <LayerSettings layers={layers} setLayers={setLayers} />
                  </PopoverButton>
                </div>
              </MapView>
            </div>
            <SeasonStrip
              season={meta.season}
              closure={closure}
              rgb={rgb}
              ndvi={ndvi}
              rgbSel={layers.rgb?.date ?? null}
              ndviSel={layers.ndvi?.date ?? null}
              onRgb={(o: Overlay | null) => setLayers((l) => ({ ...l, rgb: o }))}
              onNdvi={(o: Overlay | null) => setLayers((l) => ({ ...l, ndvi: o }))}
              layer={view.strip ?? { kind: "empty", title: "Season", text: "" }}
            />
          </div>

          <aside className="w-full shrink-0 flex flex-col bg-panel border-t border-line lg:w-[clamp(400px,38vw,540px)] lg:min-h-0 lg:border-t-0 lg:border-l">
            <div key={route.step} className="relative lg:flex-1 lg:min-h-0 lg:overflow-auto">
              <Suspense fallback={<Empty>Loading</Empty>}>
                <Page />
              </Suspense>
            </div>
          </aside>
        </main>
      </div>
    </CtxContext.Provider>
  );
}
