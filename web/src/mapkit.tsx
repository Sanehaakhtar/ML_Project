import type { ReactNode } from "react";
import type { Coloring, MapExtras } from "./MapView";
import type { StripLayer } from "./strip";
import { COLORS, Swatch, fmt } from "./ui";

/** What a page puts on the shared map and the season strip. */
export interface View {
  coloring: Coloring;
  legendTitle?: string;
  legend?: ReactNode;
  extras?: MapExtras;
  strip?: StripLayer;
  hoverText?: (p: Record<string, unknown>) => ReactNode;
}

export const NO_VIEW: View = { coloring: { values: new Map(), stops: [[0, COLORS.nodata]] } };

export function quantiles(xs: number[], qs: number[]) {
  const s = [...xs].sort((a, b) => a - b);
  return qs.map((q) => s[Math.min(s.length - 1, Math.max(0, Math.floor(q * (s.length - 1))))]);
}

export function ramp(lo: number, hi: number, colors: string[]): [number, string][] {
  if (hi <= lo) hi = lo + 1e-6;
  return colors.map((c, i) => [lo + ((hi - lo) * i) / (colors.length - 1), c]);
}

export function rampColor(v: number, stops: [number, string][]) {
  let best = stops[0][1];
  for (const [k, c] of stops) if (v >= k) best = c;
  return best;
}

export function mondayOf(s: string) {
  const d = new Date(s);
  d.setDate(d.getDate() - ((d.getDay() + 6) % 7));
  return d.toISOString().slice(0, 10);
}

/** What the lines and dots on the map are; shown under every page's own key. */
export function LineKey(props: { waterways: boolean; commands: boolean }) {
  const row = (label: string, mark: ReactNode) => (
    <span className="flex items-center gap-2 text-ui text-ink-2">
      <svg width="26" height="12" aria-hidden className="shrink-0">
        {mark}
      </svg>
      {label}
    </span>
  );
  if (!props.waterways && !props.commands) return null;
  return (
    <div className="mt-3 pt-2.5 border-t border-line grid gap-1.5">
      {props.waterways && row("Canal", <path d="M1 6H25" stroke={COLORS.canal} strokeWidth="5" />)}
      {props.waterways && row("Watercourse", <path d="M1 6H25" stroke={COLORS.watercourse} strokeWidth="2.6" />)}
      {props.commands && row("Land one watercourse serves", <path d="M1 6H25" stroke={COLORS.watercourse} strokeWidth="1.8" strokeDasharray="5 3.5" />)}
      {props.waterways && row("Outlet", <circle cx="13" cy="6" r="4.4" fill="#fff" stroke={COLORS.watercourse} strokeWidth="2.2" />)}
    </div>
  );
}

export function Legend(props: { items?: [string, string][]; stops?: [number, string][]; format?: (v: number) => string; note?: ReactNode }) {
  const s = props.stops;
  return (
    <div className="mt-3">
      {props.items && (
        <div className="flex flex-wrap gap-x-4 gap-y-1.5">
          {props.items.map(([l, c]) => (
            <span key={l} className="flex items-center gap-1.5 text-ui text-ink-2">
              <Swatch color={c} />
              {l}
            </span>
          ))}
        </div>
      )}
      {s && (
        <>
          <div className="flex h-2">
            {s.map(([, c], i) => (
              <div key={i} className="flex-1" style={{ background: c }} />
            ))}
          </div>
          <div className="flex justify-between num text-meta text-ink-2 mt-1">
            <span>{props.format ? props.format(s[0][0]) : s[0][0]}</span>
            <span>{props.format ? props.format(s[s.length - 1][0]) : s[s.length - 1][0]}</span>
          </div>
        </>
      )}
      {props.note && <div className="text-meta text-ink-3 mt-1.5 max-w-[34ch]">{props.note}</div>}
    </div>
  );
}

/** Colour wheat fields by sowing date. */
export function sowingColoring(sowing: Map<string, string>): { c: Coloring; stops: [number, string][]; legend: ReactNode } {
  const values = new Map<string, number>();
  const xs: number[] = [];
  for (const [id, d] of sowing) {
    const v = new Date(d).getTime() / 864e5;
    values.set(id, v);
    xs.push(v);
  }
  const [lo, hi] = xs.length ? quantiles(xs, [0.03, 0.97]) : [0, 1];
  const stops = ramp(lo, hi, COLORS.sowing);
  return {
    c: { values, stops },
    stops,
    legend: <Legend stops={stops} format={(v) => fmt.date(new Date(v * 864e5))} note="Wheat fields only. Weekly totals are on the strip below." />,
  };
}

/** Hectares of wheat sown per week, for the strip. */
export function sowingStrip(geo: GeoJSON.FeatureCollection, sowing: Map<string, string>, stops: [number, string][] | null, title = "Wheat sown"): StripLayer {
  const ha = new Map<string, number>();
  for (const f of geo.features) {
    const p = f.properties as Record<string, unknown>;
    const s = sowing.get(String(p.field_id));
    if (!s) continue;
    const k = mondayOf(s);
    ha.set(k, (ha.get(k) ?? 0) + Number(p.area_ha));
  }
  return {
    kind: "bars",
    title,
    scale: "ha a week",
    points: [...ha.keys()].sort().map((k) => ({
      t: k,
      v: ha.get(k)!,
      key: k,
      color: stops ? rampColor(new Date(k).getTime() / 864e5 + 3, stops) : COLORS.good,
    })),
    format: (v) => `${fmt.int(v)} ha sown`,
  };
}

export function fieldHover(extra?: (p: Record<string, unknown>) => ReactNode) {
  return (p: Record<string, unknown>) => {
    const sow = p.sowing_date && p.sowing_date !== "NaT" ? String(p.sowing_date) : null;
    return (
      <>
        <div className="font-[620]">Field {String(p.field_id)}</div>
        <div className="text-white/75">{extra ? extra(p) : `${fmt.n2(Number(p.area_ha))} ha, ${p.wheat ? (sow ? `wheat sown ${fmt.date(sow)}` : "wheat, no clear sowing date") : "not wheat"}`}</div>
      </>
    );
  };
}

/** Label points for named canals: the middle vertex of each name's longest way. */
export function canalLabels(fc: GeoJSON.FeatureCollection | null, key = "label"): { lon: number; lat: number; text: string; tone: "canal" }[] {
  if (!fc) return [];
  const best = new Map<string, number[][]>();
  for (const f of fc.features) {
    const n = f.properties?.[key];
    if (!n || f.geometry.type !== "LineString") continue;
    const c = f.geometry.coordinates;
    if (c.length > (best.get(n)?.length ?? 0)) best.set(n, c);
  }
  return [...best].map(([text, c]) => {
    const [lon, lat] = c[Math.floor(c.length / 2)];
    return { lon, lat, text, tone: "canal" as const };
  });
}
