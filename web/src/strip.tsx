import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import type { Overlay } from "./api";
import { COLORS, fmt } from "./ui";

/*
  The season strip: one time axis under the map, shared by every view.
  Rows: months, a data row (bars or a curve), then the imagery dates you can put on the map.
  The canal closure is hatched across all rows.
*/

export type StripLayer =
  | {
      kind: "bars";
      title: string;
      scale: string;
      points: { t: string; v: number; color?: string; key: string | number }[];
      ref?: { t: string; v: number }[];
      refLabel?: string;
      selected?: string | number | null;
      onPick?: (key: string | number) => void;
      format: (v: number) => string;
    }
  | {
      kind: "curve";
      title: string;
      scale: string;
      curve: { t: string; v: number }[];
      obs: { t: string; v: number }[];
      sow?: string | null;
      turns: string[];
    }
  | { kind: "empty"; title: string; text: string };

const DAY = 864e5;
const LEFT = 154;
const RIGHT = 20;
const Y = { axis: 20, top: 28, base: 100, rgb: 118, ndvi: 138, h: 152 };

function useWidth() {
  const el = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(800);
  useEffect(() => {
    if (!el.current) return;
    const ro = new ResizeObserver(([e]) => setW(e.contentRect.width));
    ro.observe(el.current);
    return () => ro.disconnect();
  }, []);
  return [el, w] as const;
}

function onKey(fn: () => void) {
  return (e: KeyboardEvent) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      fn();
    }
  };
}

export function SeasonStrip(props: {
  season: { start: string; end: string };
  closure: [string, string];
  rgb: Overlay[];
  ndvi: Overlay[];
  rgbSel: string | null;
  ndviSel: string | null;
  onRgb: (o: Overlay | null) => void;
  onNdvi: (o: Overlay | null) => void;
  layer: StripLayer;
}) {
  const [el, width] = useWidth();
  const [hover, setHover] = useState<{ x: number; text: string } | null>(null);
  const [hoverTick, setHoverTick] = useState<string | null>(null);
  const L = props.layer;

  const dom = useMemo(() => {
    const dates = [...props.rgb, ...props.ndvi].map((o) => new Date(o.date).getTime());
    const s = Math.min(new Date(props.season.start).getTime(), ...dates);
    const e = Math.max(new Date(props.season.end).getTime(), ...dates);
    const a = new Date(s);
    const b = new Date(e);
    return [new Date(a.getFullYear(), a.getMonth(), 1).getTime(), new Date(b.getFullYear(), b.getMonth() + 1, 1).getTime()] as const;
  }, [props.season, props.rgb, props.ndvi]);

  const plotW = Math.max(100, width - LEFT - RIGHT);
  const x = (t: string | number) => LEFT + ((new Date(t).getTime() - dom[0]) / (dom[1] - dom[0])) * plotW;

  const months = useMemo(() => {
    const out: { t: number; label: string }[] = [];
    const d = new Date(dom[0]);
    while (d.getTime() < dom[1]) {
      out.push({ t: d.getTime(), label: d.toLocaleDateString("en-GB", { month: "short" }) });
      d.setMonth(d.getMonth() + 1);
    }
    return out;
  }, [dom]);

  const closure = useMemo(() => {
    const y0 = Number(props.season.start.slice(0, 4));
    const [a, b] = props.closure;
    return [`${y0}-${a}`, `${y0 + 1}-${b}`] as const;
  }, [props.closure, props.season.start]);

  const plotH = Y.base - Y.top;
  let body: React.ReactNode = null;
  let hoverAt: ((px: number) => { x: number; text: string } | null) | null = null;

  if (L.kind === "bars" && L.points.length) {
    const max = Math.max(1, ...L.points.map((p) => p.v), ...(L.ref ?? []).map((p) => p.v));
    const yv = (v: number) => Y.base - (v / max) * plotH;
    const wk = (t: string) => [x(t), x(new Date(t).getTime() + 7 * DAY)] as const;
    body = (
      <g>
        {L.points.map((p) => {
          const [a, b] = wk(p.t);
          const sel = L.selected != null && p.key === L.selected;
          return (
            <rect
              key={String(p.key)}
              x={a + 1}
              y={yv(p.v)}
              width={Math.max(1, b - a - 2)}
              height={Y.base - yv(p.v)}
              fill={sel ? COLORS.ink : (p.color ?? COLORS.accent)}
              onClick={() => L.onPick?.(p.key)}
              style={{ cursor: L.onPick ? "pointer" : "default" }}
            />
          );
        })}
        {L.ref && (
          <path
            d={L.ref.map((p, i) => { const [a, b] = wk(p.t); return `${i ? "L" : "M"}${a},${yv(p.v)} L${b},${yv(p.v)}`; }).join(" ")}
            fill="none"
            stroke={COLORS.ink}
            strokeWidth={1.25}
          />
        )}
      </g>
    );
    hoverAt = (px) => {
      const t = dom[0] + ((px - LEFT) / plotW) * (dom[1] - dom[0]);
      const p = L.points.find((q) => t >= new Date(q.t).getTime() && t < new Date(q.t).getTime() + 7 * DAY);
      if (!p) return null;
      const r = L.ref?.find((q) => q.t === p.t);
      return { x: (wk(p.t)[0] + wk(p.t)[1]) / 2, text: `Week of ${fmt.date(p.t)}: ${L.format(p.v)}${r ? `, of ${L.format(r.v)} ${L.refLabel ?? ""}` : ""}` };
    };
  } else if (L.kind === "curve") {
    const yv = (v: number) => Y.base - v * plotH;
    body = (
      <g>
        {L.turns.map((t) => (
          <g key={t}>
            <line x1={x(t)} x2={x(t)} y1={Y.top} y2={Y.base} stroke={COLORS.accent} strokeWidth={1} strokeDasharray="2 2" />
            <rect x={x(t) - 3} y={Y.base - 6} width={6} height={6} fill={COLORS.accent} />
          </g>
        ))}
        {L.sow && (
          <g>
            <line x1={x(L.sow)} x2={x(L.sow)} y1={Y.top - 2} y2={Y.base} stroke={COLORS.ink} strokeWidth={1} />
            <text x={x(L.sow) + 4} y={Y.top + 8} fontSize={10} fill={COLORS.ink}>
              sown
            </text>
          </g>
        )}
        <path d={L.curve.map((p, i) => `${i ? "L" : "M"}${x(p.t)},${yv(p.v)}`).join(" ")} fill="none" stroke={COLORS.good} strokeWidth={2} />
        {L.obs.map((p) => (
          <circle key={p.t} cx={x(p.t)} cy={yv(p.v)} r={2.5} fill={COLORS.ink} stroke={COLORS.panel} strokeWidth={1} />
        ))}
      </g>
    );
    hoverAt = (px) => {
      if (!L.curve.length) return null;
      const t = dom[0] + ((px - LEFT) / plotW) * (dom[1] - dom[0]);
      const p = L.curve.reduce((a, b) => (Math.abs(new Date(b.t).getTime() - t) < Math.abs(new Date(a.t).getTime() - t) ? b : a));
      const turn = L.turns.find((d) => Math.abs(new Date(d).getTime() - t) < 2 * DAY);
      return { x: x(p.t), text: `${fmt.date(p.t)}: NDVI ${p.v.toFixed(2)}${turn ? `, water turn ${fmt.date(turn)}` : ""}` };
    };
  }

  const markW = (os: Overlay[]) => {
    const xs = os.map((o) => x(o.date)).sort((a, b) => a - b);
    const gap = Math.min(...xs.slice(1).map((v, i) => v - xs[i]), 99);
    return Math.max(3, Math.min(9, gap - 2));
  };
  const wRgb = markW(props.rgb);
  const wNdvi = markW(props.ndvi);
  const marker = (o: Overlay, row: number, sel: boolean, pick: () => void, label: string) => {
    const tickKey = o.kind + o.date;
    const isHov = hoverTick === tickKey;
    const w = o.kind === "rgb" ? wRgb : wNdvi;
    const cx = x(o.date);
    return (
      <g
        key={tickKey}
        role="button"
        tabIndex={0}
        aria-label={label}
        aria-pressed={sel}
        onClick={pick}
        onKeyDown={onKey(pick)}
        onMouseEnter={() => {
          setHoverTick(tickKey);
          setHover({ x: cx, text: label });
        }}
        onMouseLeave={() => {
          setHoverTick(null);
          setHover(null);
        }}
        className="outline-none focus-visible:[&>rect:nth-child(2)]:stroke-accent"
        style={{ cursor: "pointer" }}
      >
        <rect x={cx - Math.max(4, w / 2 + 1)} y={row - 9} width={Math.max(8, w + 2)} height={18} fill="transparent" />
        <rect
          x={cx - w / 2}
          y={row - (isHov && !sel ? 5.5 : 4.5)}
          width={w}
          height={isHov && !sel ? 11 : 9}
          fill={sel ? COLORS.ink : isHov ? COLORS.line : COLORS.panel}
          stroke={sel || isHov ? COLORS.ink : COLORS.ink3}
          strokeWidth={sel || isHov ? 1.5 : 1.25}
        />
        {/* The image on the map, or the hovered tick's crisp date readout beside its box. */}
        {(sel || isHov) && (
          <g pointerEvents="none">
            <rect x={cx + w / 2 + 2} y={row - 7} width={42} height={14} fill={COLORS.panel} opacity={0.95} />
            <text x={cx + w / 2 + 5} y={row + 3.5} fontSize={10} fontWeight={sel ? 600 : 500} fill={sel ? COLORS.ink : COLORS.ink2}>
              {fmt.date(o.date)}
            </text>
          </g>
        )}
      </g>
    );
  };

  return (
    <div ref={el} className="relative h-[152px] bg-panel border-t border-line select-none">
      <svg width={width} height={Y.h} className="block">
        <defs>
          <pattern id="hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <line x1="0" y1="0" x2="0" y2="6" stroke={COLORS.ink3} strokeWidth="1" opacity="0.35" />
          </pattern>
        </defs>

        {/* row labels */}
        <text x={20} y={Y.top + 10} fontSize={12} fontWeight={600} fill={COLORS.ink}>
          {L.title}
        </text>
        {"scale" in L && (
          <text x={20} y={Y.top + 26} fontSize={11} fill={COLORS.ink3}>
            {L.scale}
          </text>
        )}
        {/* Each box is a date with a clear Sentinel-2 image; clicking one puts it on the map. */}
        <text x={20} y={Y.rgb + 4} fontSize={11} fill={COLORS.ink2}>
          <title>Dates with a cloud-free Sentinel-2 photo. Click one to show it under the fields; the filled box is the one on the map.</title>
          Satellite photo
        </text>
        <text x={20} y={Y.ndvi + 4} fontSize={11} fill={COLORS.ink2}>
          <title>Dates with a greenness (NDVI) image: bare soil is tan, a dense crop dark green. Click one to lay it over the map; click it again to hide it.</title>
          Greenness map
        </text>

        {/* months */}
        {months.map((m) => (
          <g key={m.t}>
            <line x1={x(m.t)} x2={x(m.t)} y1={6} y2={Y.h - 4} stroke={COLORS.line} />
            <text x={x(m.t) + 5} y={Y.axis - 4} fontSize={11} fill={COLORS.ink3}>
              {m.label}
            </text>
          </g>
        ))}
        <line x1={LEFT} x2={LEFT + plotW} y1={Y.base + 0.5} y2={Y.base + 0.5} stroke={COLORS.lineStrong} />

        {/* closure */}
        <rect x={x(closure[0])} y={Y.axis + 2} width={x(closure[1]) - x(closure[0])} height={Y.h - Y.axis - 6} fill="url(#hatch)" />
        <text x={(x(closure[0]) + x(closure[1])) / 2} y={Y.top + 10} fontSize={10} fill={COLORS.ink2} textAnchor="middle">
          canal
        </text>
        <text x={(x(closure[0]) + x(closure[1])) / 2} y={Y.top + 22} fontSize={10} fill={COLORS.ink2} textAnchor="middle">
          closed
        </text>

        {body}

        {/* hover target over the data row */}
        {hoverAt && L.kind === "curve" && (
          <rect
            x={LEFT}
            y={Y.top}
            width={plotW}
            height={plotH}
            fill="transparent"
            onMouseMove={(e) => setHover(hoverAt!(e.nativeEvent.offsetX))}
            onMouseLeave={() => setHover(null)}
          />
        )}
        {hover && <line x1={hover.x} x2={hover.x} y1={Y.top - 4} y2={Y.h - 4} stroke={COLORS.ink} strokeWidth={1} pointerEvents="none" />}

        {props.rgb.map((o) =>
          marker(
            o,
            Y.rgb,
            o.date === props.rgbSel,
            () => props.onRgb(o.date === props.rgbSel ? null : o),
            o.date === props.rgbSel ? `Satellite photo of ${fmt.dateY(o.date)}, on the map. Click to hide` : `Show the satellite photo of ${fmt.dateY(o.date)}`,
          ),
        )}
        {props.ndvi.map((o) =>
          marker(
            o,
            Y.ndvi,
            o.date === props.ndviSel,
            () => props.onNdvi(o.date === props.ndviSel ? null : o),
            o.date === props.ndviSel
              ? `Greenness on ${fmt.dateY(o.date)}, on the map. Click to hide`
              : `Show greenness on ${fmt.dateY(o.date)} (${fmt.pct(o.clear_fraction)} cloud-free)`,
          ),
        )}
      </svg>

      {/* bars: hover readout follows the bar under the pointer */}
      {L.kind === "bars" && (
        <div
          className="absolute"
          style={{ left: LEFT, top: Y.top, width: plotW, height: plotH, cursor: L.onPick ? "pointer" : "default" }}
          onMouseMove={(e) => setHover(hoverAt?.(e.nativeEvent.offsetX + LEFT) ?? null)}
          onMouseLeave={() => setHover(null)}
          onClick={(e) => {
            if (!L.onPick) return;
            const t = dom[0] + (e.nativeEvent.offsetX / plotW) * (dom[1] - dom[0]);
            const p = L.points.find((q) => t >= new Date(q.t).getTime() && t < new Date(q.t).getTime() + 7 * DAY);
            if (p) L.onPick(p.key);
          }}
        />
      )}
      {L.kind === "empty" && (
        <div className="absolute text-ui text-ink-3" style={{ left: LEFT + 8, top: Y.top + 22 }}>
          {L.text}
        </div>
      )}
      {props.rgbSel && (
        <button
          type="button"
          onClick={() => props.onRgb(null)}
          className="absolute text-[10px] leading-none text-ink-3 hover:text-ink underline underline-offset-2 cursor-default"
          style={{ left: LEFT - 36, top: Y.rgb - 5 }}
          aria-label="Hide satellite photo"
        >
          Hide
        </button>
      )}
      {props.ndviSel && (
        <button
          type="button"
          onClick={() => props.onNdvi(null)}
          className="absolute text-[10px] leading-none text-ink-3 hover:text-ink underline underline-offset-2 cursor-default"
          style={{ left: LEFT - 36, top: Y.ndvi - 5 }}
          aria-label="Hide greenness map"
        >
          Hide
        </button>
      )}
      {hover && (
        <div
          className="absolute pointer-events-none bg-ink text-white text-meta px-2 py-1 whitespace-nowrap"
          style={{ left: Math.max(8, Math.min(hover.x + 8, width - 260)), top: 2 }}
        >
          {hover.text}
        </div>
      )}
    </div>
  );
}
