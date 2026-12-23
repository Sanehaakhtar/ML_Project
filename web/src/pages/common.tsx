import { createContext, useContext, useEffect, type ReactNode } from "react";
import { ArrowLeft, ArrowRight, RotateCcw } from "lucide-react";
import { isSweep, type AreaPreview, type Canals, type Limits, type Meta, type RunEntry } from "../api";
import type { View } from "../mapkit";
import type { Draft, Route, Step } from "../workspace";
import { STEPS } from "../workspace";
import { Btn, Picker, Range } from "../ui";

export interface Ctx {
  meta: Meta;
  limits: Limits;
  geo: GeoJSON.FeatureCollection;
  canals: Canals | null;
  network: GeoJSON.FeatureCollection | null;
  draft: Draft;
  setDraft: (f: (d: Draft) => Draft) => void;
  area: AreaPreview | null;
  areaBusy: boolean;
  areaIds: Set<string> | null;
  runs: RunEntry[] | null;
  refreshRuns: () => void;
  route: Route;
  go: (r: Route) => void;
  field: string | null;
  setField: (id: string | null) => void;
  setView: (v: View) => void;
}

export const CtxContext = createContext<Ctx | null>(null);

export function useCtx(): Ctx {
  const c = useContext(CtxContext);
  if (!c) throw new Error("page outside the workspace");
  return c;
}

/** Put this page's layers on the map; `deps` say when they change. */
export function useView(make: () => View, deps: unknown[]) {
  const { setView } = useCtx();
  useEffect(() => {
    setView(make());
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
}

export function PageHead(props: { title: string; children?: ReactNode; right?: ReactNode }) {
  return (
    <div className="px-5 pt-5 pb-4 border-b border-line">
      <div className="flex items-start justify-between gap-4">
        <h1 className="text-sub font-[650] tracking-[-0.01em]">{props.title}</h1>
        {props.right}
      </div>
      {props.children && <div className="text-ui text-ink-2 mt-1 max-w-[62ch] grid gap-2">{props.children}</div>}
    </div>
  );
}

export function Section(props: { title: ReactNode; note?: ReactNode; right?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`px-5 pt-4 pb-5 border-b border-line ${props.className ?? ""}`}>
      <header className="flex items-baseline justify-between gap-4">
        <h2 className="text-body font-[620]">{props.title}</h2>
        {props.right}
      </header>
      {props.note && <p className="text-ui text-ink-3 mt-0.5 max-w-[62ch]">{props.note}</p>}
      <div className="mt-3">{props.children}</div>
    </section>
  );
}

/** A slider for one setting, with what it means and a way back to the default. */
export function Setting(props: {
  label: string;
  help?: ReactNode;
  value: number;
  base: number;
  range: [number, number];
  step: number;
  format: (v: number) => string;
  onChange: (v: number) => void;
}) {
  const off = Math.abs(props.value - props.base) > 1e-9;
  return (
    <div className="py-2.5 border-b border-line last:border-b-0">
      <Range label={props.label} value={props.value} min={props.range[0]} max={props.range[1]} step={props.step} onChange={props.onChange} format={props.format} />
      <div className="flex items-start justify-between gap-3 mt-0.5">
        <p className="text-meta text-ink-3 max-w-[52ch]">{props.help}</p>
        {off ? (
          <button
            type="button"
            onClick={() => props.onChange(props.base)}
            className="shrink-0 inline-flex items-center gap-1 text-meta text-ink-2 hover:text-ink focus-visible:outline-2 focus-visible:outline-accent cursor-default"
            title={`Back to ${props.format(props.base)}`}
          >
            <RotateCcw size={11} strokeWidth={1.75} />
            default {props.format(props.base)}
          </button>
        ) : (
          <span className="shrink-0 text-meta text-ink-3">default</span>
        )}
      </div>
    </div>
  );
}

/** Figures in a row under a page head. */
export function Stats(props: { items: { label: ReactNode; value: ReactNode; sub?: ReactNode; tone?: "good" | "warn" }[]; busy?: boolean }) {
  return (
    <div className={`grid gap-4 px-5 py-4 border-b border-line transition-opacity ${props.busy ? "opacity-50" : ""}`} style={{ gridTemplateColumns: `repeat(${Math.min(props.items.length, 3)}, minmax(0, 1fr))` }}>
      {props.items.map((it, i) => (
        <div key={i} className="min-w-0">
          <div className="text-meta text-ink-3 line-clamp-2">{it.label}</div>
          <div className={`fig text-fig mt-1 ${it.tone === "good" ? "text-good" : it.tone === "warn" ? "text-warn" : ""}`}>{it.value}</div>
          {it.sub != null && <div className="num text-meta text-ink-3 mt-1 line-clamp-2">{it.sub}</div>}
        </div>
      ))}
    </div>
  );
}

/** Back and next at the foot of a step. */
export function StepFoot(props: { back?: Step; next?: Step; nextLabel?: string; nextDisabled?: boolean; children?: ReactNode }) {
  const { go } = useCtx();
  const label = (s: Step) => STEPS.find((x) => x.id === s)?.label ?? s;
  return (
    <div className="sticky bottom-0 z-[1] flex items-center gap-2 px-5 py-3 bg-panel border-t border-line-strong">
      {props.back && (
        <Btn kind="quiet" onPress={() => go({ step: props.back! })}>
          <ArrowLeft size={14} strokeWidth={1.75} />
          {label(props.back)}
        </Btn>
      )}
      <div className="ml-auto flex items-center gap-2">
        {props.children}
        {props.next && (
          <Btn kind="primary" isDisabled={props.nextDisabled} onPress={() => go({ step: props.next! })}>
            {props.nextLabel ?? `Next: ${label(props.next).toLowerCase()}`}
            <ArrowRight size={14} strokeWidth={1.75} />
          </Btn>
        )}
      </div>
    </div>
  );
}

export function Note(props: { children: ReactNode; tone?: "warn" }) {
  return (
    <div className={`mx-5 my-3 px-3 py-2 border-l-2 text-ui ${props.tone === "warn" ? "border-warn text-ink" : "border-accent text-ink-2"} bg-sunk`}>{props.children}</div>
  );
}

/** A thin progress bar. */
export function Progress(props: { value: number; tone?: "warn" }) {
  return (
    <div className="h-[3px] bg-line w-full">
      <div className={`h-full ${props.tone === "warn" ? "bg-warn" : "bg-accent"} transition-[width] duration-500`} style={{ width: `${Math.round(Math.max(0, Math.min(1, props.value)) * 100)}%` }} />
    </div>
  );
}

/** A list of choices as rows: name, detail, figure. */
export function ChoiceList<T extends string>(props: {
  label: string;
  items: { id: T; title: ReactNode; detail?: ReactNode; figure?: ReactNode }[];
  selected: T | null;
  onSelect: (id: T) => void;
}) {
  return (
    <div role="listbox" aria-label={props.label} className="border-t border-line">
      {props.items.map((it) => {
        const on = it.id === props.selected;
        return (
          <div
            key={it.id}
            role="option"
            aria-selected={on}
            tabIndex={0}
            onClick={() => props.onSelect(it.id)}
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                props.onSelect(it.id);
              }
            }}
            className={`flex items-center gap-3 px-3 py-2 border-b border-line cursor-default outline-none focus-visible:outline-2 focus-visible:outline-accent focus-visible:-outline-offset-2 ${on ? "bg-ink text-white" : "hover:bg-sunk"}`}
          >
            <div className="min-w-0 flex-1">
              <div className="text-ui font-[600] truncate">{it.title}</div>
              {it.detail && <div className={`text-meta mt-0.5 ${on ? "text-white/70" : "text-ink-3"}`}>{it.detail}</div>}
            </div>
            {it.figure != null && <div className={`num text-ui shrink-0 ${on ? "text-white" : "text-ink-2"}`}>{it.figure}</div>}
          </div>
        );
      })}
    </div>
  );
}

export function runLabel(r: RunEntry) {
  return r.config.name;
}

/** Pick a run: yours first, then the season plans made by the pipeline. */
export function RunPicker(props: { value: string | null; onChange: (id: string) => void; runs: RunEntry[]; onlyPlans?: boolean }) {
  const ok = (r: RunEntry) => (props.onlyPlans ? r.status.state === "done" && !isSweep(r.summary) : true);
  const mine = props.runs.filter((r) => !r.config.builtin && ok(r));
  const season = props.runs.filter((r) => r.config.builtin && ok(r));
  const state = (r: RunEntry) => (r.status.state === "done" ? "" : ` (${r.status.state})`);
  const sections = [
    ...(mine.length ? [{ title: "Your runs", options: mine.map((r) => ({ value: r.id, label: runLabel(r) + state(r) })) }] : []),
    { title: "Season plans, whole block", options: season.map((r) => ({ value: r.id, label: r.config.name.replace(/^Season plan, /, "") })) },
  ];
  if (!props.value) return null;
  return <Picker label="Run" value={props.value} onChange={props.onChange} sections={sections} className="min-w-0 flex-1" />;
}

export function defaultRun(runs: RunEntry[] | null, onlyPlans = false): string | null {
  if (!runs?.length) return null;
  const ok = (r: RunEntry) => r.status.state === "done" && (!onlyPlans || !isSweep(r.summary));
  return (runs.find((r) => !r.config.builtin && ok(r)) ?? runs.find((r) => r.id === "season-normal-a8") ?? runs.find(ok) ?? runs[0]).id;
}
