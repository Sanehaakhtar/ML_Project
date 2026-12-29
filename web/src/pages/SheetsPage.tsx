import { useEffect, useMemo, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, Download, Printer, X } from "lucide-react";
import { api, type CommandDetail, type Plan, type Turn } from "../api";
import { boundsOfFields } from "../MapView";
import { Legend, fieldHover, ramp } from "../mapkit";
import type { StripLayer } from "../strip";
import { PrintSheet, downloadSeason, hm } from "../turnsheet";
import { Btn, COLORS, Empty, Picker, Swatch, fmt } from "../ui";
import { Note, PageHead, RunPicker, Section, defaultRun, useCtx, useView } from "./common";

const DAY = 864e5;

/** One week at the outlet: a row per turn, in order, on a seven-day axis. */
function WeekGantt(props: { turns: Turn[]; weekStart: string; activeField: string | null; onHover: (f: string | null) => void }) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const t0 = new Date(props.weekStart.slice(0, 10) + "T00:00:00").getTime();
  const W = 560;
  const L = 64;
  const R = 8;
  const rowH = 15;
  const top = 22;
  const H = top + props.turns.length * rowH + 6;
  const x = (iso: string) => L + ((new Date(iso).getTime() - t0) / (7 * DAY)) * (W - L - R);
  const days = Array.from({ length: 7 }, (_, i) => new Date(t0 + i * DAY));

  useEffect(() => {
    if (!props.activeField) return;
    const row = wrapRef.current?.querySelector(`[data-field="${CSS.escape(props.activeField)}"]`);
    row?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [props.activeField, props.weekStart]);

  return (
    <div ref={wrapRef} className="max-h-[360px] overflow-y-auto" onMouseLeave={() => props.onHover(null)}>
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full block" role="img" aria-label="This week's turns, by day and hour">
        {days.map((d, i) => {
          const xx = L + (i / 7) * (W - L - R);
          return (
            <g key={i}>
              <line x1={xx} x2={xx} y1={top - 6} y2={H - 4} stroke={COLORS.line} />
              <text x={xx + 4} y={12} fontSize="10" fill={COLORS.ink3}>
                {d.toLocaleDateString("en-GB", { weekday: "short", day: "numeric" })}
              </text>
            </g>
          );
        })}
        {props.turns.map((t, i) => {
          const y = top + i * rowH;
          const x0 = x(t.start);
          const x1 = Math.max(x0 + 2, x(t.end));
          const sel = props.activeField === t.field_id;
          return (
            <g
              key={t.field_id + t.start}
              data-field={t.field_id}
              onMouseEnter={() => props.onHover(t.field_id)}
              onMouseLeave={() => props.onHover(null)}
              style={{ cursor: "pointer" }}
            >
              <title>{`${t.turn_order}. ${t.field_id}, ${t.position}, ${fmt.time(t.start)} for ${hm(t.minutes)}`}</title>
              <rect x={0} y={y} width={W} height={rowH} fill={sel ? "#e4ecfa" : "transparent"} />
              {sel && <rect x={0} y={y} width={2.5} height={rowH} fill={COLORS.accent} />}
              <text x={L - 6} y={y + 10.5} fontSize="10" fontWeight={sel ? 700 : 400} textAnchor="end" fill={sel ? COLORS.ink : COLORS.ink2} className="num">
                {t.field_id}
              </text>
              <rect x={x0} y={y + 3} width={x1 - x0} height={rowH - 6} fill={COLORS.position[t.position]} />
            </g>
          );
        })}
      </svg>
    </div>
  );
}

/** The season at one outlet: a row per field, head to tail; a filled cell is a turn that week. */
function SeasonMatrix(props: { d: CommandDetail; week: number | null; onWeek: (w: number) => void }) {
  const [hoverWeek, setHoverWeek] = useState<number | null>(null);
  // From the week before the first turn to the week after the last; closure weeks stay, hatched.
  const turnWeeks = props.d.turns.map((t) => t.week);
  const w0 = turnWeeks.length ? Math.min(...turnWeeks) - 1 : 0;
  const w1 = turnWeeks.length ? Math.max(...turnWeeks) + 1 : 0;
  const weeks = props.d.weekly.filter((w) => w.week >= w0 && w.week <= w1);
  const order = new Map<string, { order: number; position: string; n: number }>();
  for (const t of props.d.turns) {
    const o = order.get(t.field_id);
    if (!o) order.set(t.field_id, { order: t.turn_order, position: t.position, n: 1 });
    else {
      o.order = Math.min(o.order, t.turn_order);
      o.n += 1;
    }
  }
  const fields = [...order.entries()].sort((a, b) => a[1].order - b[1].order);
  const has = new Set(props.d.turns.map((t) => `${t.field_id}|${t.week}`));
  const cw = 13;
  const rh = 6;
  const L = 64;
  const top = 30;
  const W = L + weeks.length * cw + 30;
  const H = top + fields.length * rh + 4;
  const hovered = hoverWeek != null ? weeks.find((w) => w.week === hoverWeek) : null;
  const active = props.week != null ? weeks.find((w) => w.week === props.week) : null;

  return (
    <div>
      <div className="flex items-baseline justify-between text-meta text-ink-3 mb-1.5 min-h-[15px]">
        <span>{hovered ? `Jump to week of ${fmt.date(hovered.week_start)}` : active ? `Showing week of ${fmt.date(active.week_start)}` : "Click a week column to jump to it"}</span>
        {active && <span className="num text-ink-2">{fmt.int(active.planned_m3)} m³</span>}
      </div>
      <div className="overflow-x-auto">
        <svg viewBox={`0 0 ${W} ${H}`} width={W} height={H} role="img" aria-label="Turns each week for every field on this watercourse" onMouseLeave={() => setHoverWeek(null)}>
          <defs>
            <pattern id="closed" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
              <line x1="0" y1="0" x2="0" y2="5" stroke={COLORS.ink3} strokeWidth="1" opacity="0.35" />
            </pattern>
          </defs>
          {weeks.map((w, i) => {
            const on = w.week === props.week;
            const hov = w.week === hoverWeek;
            const d = new Date(w.week_start);
            const x0 = L + i * cw;
            return (
              <g
                key={w.week}
                onClick={() => props.onWeek(w.week)}
                onMouseEnter={() => setHoverWeek(w.week)}
                style={{ cursor: "pointer" }}
              >
                <title>{`Week of ${fmt.date(w.week_start)} — click to view`}</title>
                <rect
                  x={x0}
                  y={0}
                  width={cw}
                  height={H}
                  fill={on ? COLORS.accent : hov ? COLORS.ink : w.capacity_m3 > 0 ? "transparent" : "url(#closed)"}
                  opacity={on ? 0.14 : hov ? 0.07 : 1}
                />
                {on && <rect x={x0} y={top - 4} width={cw} height={2} fill={COLORS.accent} />}
                {d.getDate() <= 7 && (
                  <text x={x0 + 1} y={11} fontSize="9.5" fill={on ? COLORS.ink : COLORS.ink3} fontWeight={on ? 600 : 400}>
                    {d.toLocaleDateString("en-GB", { month: "short" })}
                  </text>
                )}
              </g>
            );
          })}
          <text x={L - 6} y={top - 6} fontSize="9.5" textAnchor="end" fill={COLORS.ink3}>
            head
          </text>
          <text x={L - 6} y={H - 2} fontSize="9.5" textAnchor="end" fill={COLORS.ink3}>
            tail
          </text>
          {fields.map(([f, o], j) => (
            <g key={f} pointerEvents="none">
              {weeks.map((w, i) =>
                has.has(`${f}|${w.week}`) ? <rect key={w.week} x={L + i * cw + 1} y={top + j * rh} width={cw - 2} height={rh - 1} fill={COLORS.position[o.position]} /> : null,
              )}
            </g>
          ))}
        </svg>
      </div>
    </div>
  );
}

export function SheetsPage() {
  const { geo, runs, route, go, field, setField } = useCtx();
  const id = route.run ?? defaultRun(runs, true);
  const r = runs?.find((x) => x.id === id) ?? null;
  const [plan, setPlan] = useState<Plan | null>(null);
  const [outlines, setOutlines] = useState<GeoJSON.FeatureCollection | null>(null);
  const [d, setD] = useState<CommandDetail | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [week, setWeek] = useState<number | null>(null);
  const [pinned, setPinned] = useState<string | null>(null);
  const hoverFromGantt = useRef(false);

  useEffect(() => {
    let live = true;
    setPlan(null);
    setOutlines(null);
    setErr(null);
    if (!id || r?.status.state !== "done") return;
    api.runPlan(id).then(
      (p) => live && setPlan(p),
      (e) => live && setErr(String(e.message ?? e)),
    );
    api.runOutlines(id).then(
      (o) => live && setOutlines(o),
      () => live && setOutlines(null),
    );
    return () => {
      live = false;
    };
  }, [id, r?.status.state]);

  const commands = useMemo(() => {
    const ha = new Map<string, number>();
    for (const f of plan?.fields ?? []) ha.set(f.command, (ha.get(f.command) ?? 0) + f.area_ha);
    return [...ha.entries()].sort((a, b) => a[0].localeCompare(b[0]));
  }, [plan]);
  const command = route.command ?? commands[0]?.[0] ?? null;

  useEffect(() => {
    let live = true;
    setD(null);
    setErr(null);
    if (!id || !command || !plan) return;
    api.runCommand(id, command).then(
      (x) => {
        if (!live) return;
        setD(x);
        const ws = [...new Set(x.turns.map((t) => t.week))].sort((a, b) => a - b);
        setWeek((w) => (w != null && ws.includes(w) ? w : (ws[0] ?? null)));
      },
      (e) => live && setErr(String(e.message ?? e)),
    );
    return () => {
      live = false;
    };
  }, [id, command, plan]);

  // Track map clicks separately from Gantt row hover so hover leave cleanly restores or clears selection.
  useEffect(() => {
    if (hoverFromGantt.current) {
      hoverFromGantt.current = false;
      return;
    }
    setPinned(field);
  }, [field]);

  const handleGanttHover = (f: string | null) => {
    hoverFromGantt.current = true;
    setField(f ?? pinned);
  };

  const weeks = useMemo(() => [...new Set(d?.turns.map((t) => t.week) ?? [])].sort((a, b) => a - b), [d]);
  const turns = useMemo(() => (d?.turns ?? []).filter((t) => t.week === week).sort((a, b) => a.start.localeCompare(b.start)), [d, week]);
  const weekStart = d?.weekly.find((w) => w.week === week)?.week_start;
  const wi = week == null ? -1 : weeks.indexOf(week);

  const members = useMemo(() => (command && plan ? new Set(plan.fields.filter((f) => f.command === command).map((f) => f.field_id)) : null), [command, plan]);
  const fit = useMemo(() => {
    const b = members ? boundsOfFields(geo, members) : null;
    return b && command ? { key: `sheet-${id}-${command}`, bounds: b } : null;
  }, [members, geo, command, id]);

  const coloring = useMemo(() => {
    const values = new Map<string, number>();
    const n = Math.max(1, turns.length);
    turns.forEach((t, i) => values.set(t.field_id, i + 1));
    for (const f of members ?? []) if (!values.has(f)) values.set(f, 0);
    const stops: [number, string][] = [[0, "#e3e5e2"], ...ramp(1, n, COLORS.turns.slice(1)).map(([k, c]) => [k, c] as [number, string])];
    return { values, stops };
  }, [turns, members]);

  const strip = useMemo<StripLayer>(
    () =>
      d
        ? {
            kind: "bars",
            title: `Watercourse ${command}`,
            scale: "m³ a week; line: canal water",
            points: d.weekly.map((w) => ({ t: w.week_start, v: w.planned_m3, key: w.week })),
            ref: d.weekly.map((w) => ({ t: w.week_start, v: w.capacity_m3 })),
            refLabel: "available",
            selected: week,
            onPick: (k) => setWeek(Number(k)),
            format: (v) => `${fmt.int(v)} m³`,
          }
        : { kind: "empty", title: "Turn sheets", text: "Pick a watercourse" },
    [d, week, command],
  );

  useView(
    () => ({
      coloring,
      legendTitle: "This week's order",
      legend: (
        <Legend
          stops={coloring.stops.slice(1)}
          format={(v) => (v <= 1 ? "first" : "last")}
          note={`Darker fields take their turn later in the week. Pale fields on the watercourse have no turn this week.`}
        />
      ),
      extras: { outlines, members, dimUncoloured: true, fit },
      strip,
      hoverText: fieldHover((p) => {
        const t = turns.find((x) => x.field_id === String(p.field_id));
        return t ? `turn ${t.turn_order}: ${fmt.time(t.start)} for ${hm(t.minutes)}` : "no turn this week";
      }),
    }),
    [coloring, outlines, members, fit, strip, turns],
  );

  if (!runs) return <Empty>Loading runs</Empty>;
  if (!r || r.status.state !== "done") return <Empty>Pick a finished plan.</Empty>;

  const c = d?.command;
  const effectiveFlowLs = c ? (c.effective_discharge_m3_s ?? c.discharge_m3_s * r.config.supply) * 1000 : null;
  const pinnedHasTurn = Boolean(pinned && turns.some((t) => t.field_id === pinned));
  const pinnedOtherWeeks = pinned && d ? [...new Set(d.turns.filter((t) => t.field_id === pinned).map((t) => t.week))].sort((a, b) => a - b) : [];

  return (
    <div>
      <div className="grid gap-2 px-5 py-3 border-b border-line">
        <RunPicker value={r.id} runs={runs} onlyPlans onChange={(x) => (setField(null), go({ step: "sheets", run: x }))} />
        {commands.length > 0 && command && (
          <Picker
            label="Watercourse"
            value={command}
            onChange={(x) => (setField(null), go({ step: "sheets", run: r.id, command: x }))}
            sections={[{ options: commands.map(([k, ha]) => ({ value: k, label: `${k}  ·  ${fmt.int(ha)} ha wheat` })) }]}
          />
        )}
      </div>

      <PageHead title={command ? `Turn sheet, watercourse ${command}` : "Turn sheets"}>
        {c && effectiveFlowLs != null && (
          <p>
            The outlet runs at {fmt.int(effectiveFlowLs)} L/s ({Math.round(r.config.supply * 100)}% supply) and the whole flow goes to one field at a time, head to tail. Print a week for the
            outlet, or take the season as a CSV.
          </p>
        )}
      </PageHead>

      {err && <Note tone="warn">{err}</Note>}

      {!d ? (
        !err && <Empty>Loading the watercourse</Empty>
      ) : (
        <>
          <Section
            title="This week"
            right={
              <div className="flex items-center gap-1">
                <Btn kind="quiet" aria-label="Previous week" isDisabled={wi <= 0} onPress={() => setWeek(weeks[wi - 1])} className="px-1.5">
                  <ChevronLeft size={14} />
                </Btn>
                <span className="num text-ui w-[118px] text-center">week of {fmt.date(weekStart)}</span>
                <Btn kind="quiet" aria-label="Next week" isDisabled={wi >= weeks.length - 1} onPress={() => setWeek(weeks[wi + 1])} className="px-1.5">
                  <ChevronRight size={14} />
                </Btn>
              </div>
            }
          >
            {pinned && !pinnedHasTurn && (
              <div className="mb-2.5 px-3 py-1.5 bg-sunk border border-line flex items-center justify-between gap-2 text-ui text-ink-2">
                <span className="truncate">
                  <span className="font-[600] text-ink">Field {pinned}</span> has no turn this week
                  {pinnedOtherWeeks.length > 0 && (
                    <>
                      {" · "}
                      <button
                        type="button"
                        className="underline underline-offset-2 text-ink hover:text-accent cursor-default"
                        onClick={() => setWeek(pinnedOtherWeeks[0])}
                      >
                        next turn week of {fmt.date(d.weekly.find((w) => w.week === pinnedOtherWeeks[0])?.week_start)}
                      </button>
                    </>
                  )}
                </span>
                <button
                  type="button"
                  aria-label="Clear selected field"
                  onClick={() => {
                    setPinned(null);
                    setField(null);
                  }}
                  className="shrink-0 p-0.5 text-ink-3 hover:text-ink cursor-default"
                >
                  <X size={13} strokeWidth={1.75} />
                </button>
              </div>
            )}
            {turns.length && weekStart ? (
              <>
                <WeekGantt turns={turns} weekStart={weekStart} activeField={pinned} onHover={handleGanttHover} />
                <div className="flex flex-wrap items-center gap-x-4 gap-y-1 mt-2 text-ui text-ink-2">
                  {(["head", "middle", "tail"] as const).map((p) => (
                    <span key={p} className="inline-flex items-center gap-1.5">
                      <Swatch color={COLORS.position[p]} />
                      {p}
                    </span>
                  ))}
                  <span className="text-ink-3">
                    {turns.length} turns, {hm(turns.reduce((a, t) => a + t.minutes, 0))} of outlet time
                  </span>
                </div>
              </>
            ) : (
              <p className="text-ui text-ink-3">No wheat turns this week.</p>
            )}
            <div className="flex flex-wrap gap-2 mt-3">
              {turns.length > 0 && (
                <Btn kind="primary" onPress={() => window.print()}>
                  <Printer size={14} strokeWidth={1.75} />
                  Print this week
                </Btn>
              )}
              <Btn kind="plain" onPress={() => downloadSeason(command!, d.turns)}>
                <Download size={14} strokeWidth={1.75} />
                Season as CSV
              </Btn>
            </div>
            {turns.length > 0 && c && effectiveFlowLs != null && <PrintSheet command={command!} flowLs={effectiveFlowLs} weekOf={weekStart} turns={turns} />}
          </Section>

          <Section title="The season" note="Each row is a wheat field, head of the watercourse at the top. A filled cell is a turn that week; hatched weeks are the canal closure. Click a week to open it.">
            <SeasonMatrix d={d} week={week} onWeek={setWeek} />
          </Section>
        </>
      )}
    </div>
  );
}
