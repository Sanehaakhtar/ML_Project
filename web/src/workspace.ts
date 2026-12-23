import { useCallback, useEffect, useState } from "react";
import type { Canal, Effort, LayoutRules, Limits, Region, Scenario, WaterSettings, WheatRules } from "./api";

/*
  The workspace: one draft scenario that the steps build up (area, wheat rules, watercourse layout,
  water settings), kept in the browser so a reload loses nothing. Runs are made from the draft.
*/

export interface Draft {
  region: Region;
  wheat: WheatRules;
  layout: LayoutRules;
  water: WaterSettings;
  supply: number;
  alpha: number;
  effort: Effort;
  closure: [string, string];
  kind: "plan" | "sweep";
  sweep: { vary: "supply" | "alpha"; values: number[] };
}

const KEY = "aabflow.draft.v1";

export function defaultDraft(l: Limits): Draft {
  const d = l.defaults;
  return {
    region: { kind: "all" },
    wheat: { ...d.wheat },
    layout: { ...d.layout },
    water: { ...d.water },
    supply: d.supply,
    alpha: d.alpha,
    effort: "standard",
    closure: [...d.closure] as [string, string],
    kind: "plan",
    sweep: { vary: "supply", values: [0.6, 0.8, 1.0] },
  };
}

export function useDraft(limits: Limits | null) {
  const [draft, setDraftState] = useState<Draft | null>(null);
  useEffect(() => {
    if (!limits || draft) return;
    const base = defaultDraft(limits);
    try {
      const saved = JSON.parse(localStorage.getItem(KEY) ?? "null") as Partial<Draft> | null;
      setDraftState(saved ? { ...base, ...saved, wheat: { ...base.wheat, ...saved.wheat }, layout: { ...base.layout, ...saved.layout }, water: { ...base.water, ...saved.water } } : base);
    } catch {
      setDraftState(base);
    }
  }, [limits, draft]);
  const setDraft = useCallback((f: (d: Draft) => Draft) => {
    setDraftState((d) => {
      if (!d) return d;
      const n = f(d);
      localStorage.setItem(KEY, JSON.stringify(n));
      return n;
    });
  }, []);
  return [draft, setDraft] as const;
}

/** Only the settings that differ from the defaults: the run skips steps it does not need. */
function changed<T extends object>(v: T, base: T): Partial<T> {
  const out: Partial<T> = {};
  for (const k of Object.keys(v) as (keyof T)[]) if (Math.abs(Number(v[k]) - Number(base[k])) > 1e-9) out[k] = v[k];
  return out;
}

export const wheatChanged = (d: Draft, l: Limits) => changed(d.wheat, l.defaults.wheat);
export const layoutChanged = (d: Draft, l: Limits) => changed(d.layout, l.defaults.layout);
export const waterChanged = (d: Draft, l: Limits) => changed(d.water, l.defaults.water);
export const closureChanged = (d: Draft, l: Limits) => d.closure[0] !== l.defaults.closure[0] || d.closure[1] !== l.defaults.closure[1];

export function draftStepModified(d: Draft, l: Limits) {
  const area = d.region.kind !== "all";
  const wheat = Object.keys(wheatChanged(d, l)).length > 0;
  const watercourses = Object.keys(layoutChanged(d, l)).length > 0;
  const plan =
    Math.abs(d.supply - l.defaults.supply) > 1e-9 ||
    Math.abs(d.alpha - l.defaults.alpha) > 1e-9 ||
    Object.keys(waterChanged(d, l)).length > 0 ||
    closureChanged(d, l) ||
    d.kind === "sweep";
  return { area, wheat, watercourses, plan, any: area || wheat || watercourses || plan };
}

export function toScenario(d: Draft, l: Limits, name: string): Scenario {
  return {
    name,
    kind: d.kind,
    region: d.region,
    supply: d.supply,
    alpha: d.alpha,
    water: waterChanged(d, l),
    wheat: wheatChanged(d, l),
    layout: layoutChanged(d, l),
    effort: d.effort,
    closure: d.closure,
    sweep: d.kind === "sweep" ? d.sweep : null,
  };
}

export function regionLabel(r: Region, canals: Canal[] | null): string {
  if (r.kind === "all") return "Whole mapped block";
  if (r.kind === "canal") {
    const c = canals?.find((x) => x.key === r.canal);
    const name = c ? (c.name === "Unnamed canal" ? "an unnamed canal" : c.name) : r.canal;
    return `${fmtKm(r.buffer_m)} either side of ${name}`;
  }
  return `Drawn outline, ${r.coordinates.length} corners`;
}

export function fmtKm(m: number) {
  return m >= 1000 ? `${(m / 1000).toFixed(m % 1000 ? 1 : 0)} km` : `${Math.round(m)} m`;
}

// ---------------------------------------------------------------- routes

export type Step = "area" | "wheat" | "watercourses" | "plan" | "results" | "compare" | "sheets" | "evidence";

export interface Route {
  step: Step;
  run?: string;
  command?: string;
  ids?: string[];
}

export const STEPS: { id: Step; label: string; short: string }[] = [
  { id: "area", label: "Area", short: "Pick the canal and the area it feeds" },
  { id: "wheat", label: "Wheat", short: "Check which fields are wheat" },
  { id: "watercourses", label: "Watercourses", short: "Group the fields by outlet" },
  { id: "plan", label: "Plan", short: "Set the water and run the plan" },
  { id: "results", label: "Results", short: "See what the plan does" },
  { id: "compare", label: "Compare", short: "Put scenarios side by side" },
  { id: "sheets", label: "Turn sheets", short: "Print the outlet calendars" },
];

export function parseHash(h: string): Route {
  const [path, query] = h.replace(/^#\/?/, "").split("?");
  const parts = path.split("/").filter(Boolean).map(decodeURIComponent);
  const step = (STEPS.some((s) => s.id === parts[0]) || parts[0] === "evidence" ? parts[0] : "area") as Step;
  const q = new URLSearchParams(query ?? "");
  return { step, run: parts[1], command: parts[2], ids: q.get("ids")?.split(",").filter(Boolean) };
}

export function toHash(r: Route): string {
  let h = `#/${r.step}`;
  if (r.run) h += `/${encodeURIComponent(r.run)}`;
  if (r.run && r.command) h += `/${encodeURIComponent(r.command)}`;
  if (r.ids?.length) h += `?ids=${r.ids.join(",")}`;
  return h;
}

export function useRoute() {
  const [route, setRoute] = useState<Route>(() => parseHash(window.location.hash));
  useEffect(() => {
    const on = () => setRoute(parseHash(window.location.hash));
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  const go = useCallback((r: Route) => {
    const h = toHash(r);
    if (h !== window.location.hash) window.location.hash = h;
  }, []);
  return [route, go] as const;
}

/** A value that settles `ms` after its last change: previews wait for the slider to stop. */
export function useSettled<T>(v: T, ms = 450): T {
  const [s, setS] = useState(v);
  const key = JSON.stringify(v);
  useEffect(() => {
    const t = setTimeout(() => setS(v), ms);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, ms]);
  return s;
}
