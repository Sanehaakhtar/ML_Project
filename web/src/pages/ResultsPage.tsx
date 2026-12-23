import { useEffect, useMemo, useState } from "react";
import { ArrowRight, Download, FileSpreadsheet, Trash2, X } from "lucide-react";
import { api, isSweep, type CommandDetail, type FieldDetail, type FieldResponse, type Plan, type RunEntry, type RunField, type RunSummary, type SweepSummary } from "../api";
import { Chart, axis } from "../chart";
import { boundsOfFields } from "../MapView";
import { Legend, fieldHover, quantiles, ramp } from "../mapkit";
import { CommandDetailView, CommandTable, PositionChart, Totals } from "../PlanView";
import type { StripLayer } from "../strip";
import { Btn, COLORS, Crumbs, Empty, Figure, KV, Picker, Term, fmt } from "../ui";
import { draftStepModified, regionLabel } from "../workspace";
import { Note, PageHead, Progress, RunPicker, Section, defaultRun, useCtx, useView } from "./common";

type Colour = "gain" | "turns" | "yield" | "ry";

function downloadPlan(name: string, plan: Plan) {
  const head = ["field_id", "watercourse", "position", "area_ha", "turns", "turn_dates", "pred_yield_t_ha", "pred_lo", "pred_hi", "relative_yield", "warabandi_yield_t_ha", "outlet_m3"];
  const rows = plan.fields.map((f) => [
    f.field_id,
    f.command,
    f.position,
    f.area_ha.toFixed(3),
    f.turns,
    (f.turn_dates ?? []).join(" "),
    f.pred_yield_t_ha.toFixed(3),
    f.pred_lo.toFixed(3),
    f.pred_hi.toFixed(3),
    f.ry.toFixed(3),
    f.warabandi_pred_yield_t_ha.toFixed(3),
    Math.round(f.outlet_m3),
  ]);
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([[head, ...rows].map((r) => r.join(",")).join("\n")], { type: "text/csv" }));
  a.download = `aabflow-${name.toLowerCase().replace(/[^a-z0-9]+/g, "-")}-fields.csv`;
  a.click();
  URL.revokeObjectURL(a.href);
}

function RunState(props: { r: RunEntry; onCancel: () => void }) {
  const [log, setLog] = useState<{ lines: string[]; error: string | null } | null>(null);
  const st = props.r.status;
  useEffect(() => {
    if (props.r.config.builtin) return;
    let live = true;
    api.runLog(props.r.id).then(
      (l) => live && setLog(l),
      () => live && setLog(null),
    );
    return () => {
      live = false;
    };
  }, [props.r.id, props.r.config.builtin, st.progress, st.state]);
  const live = st.state === "queued" || st.state === "running";
  return (
    <Section title={live ? (st.state === "queued" ? "Waiting for the machine" : "Running") : st.state === "failed" ? "The run failed" : "Cancelled"}>
      <div className="grid gap-2">
        {live && <Progress value={st.progress ?? 0} />}
        <div className="flex items-baseline justify-between gap-3">
          <span className="text-ui text-ink-2">{st.message}</span>
          {live && <span className="num text-meta text-ink-3 shrink-0">{`${Math.round((st.progress ?? 0) * 100)}% · ${Math.round(st.elapsed_s ?? 0)} s`}</span>}
        </div>
        {live && (
          <div>
            <Btn kind="plain" onPress={props.onCancel}>
              <X size={13} strokeWidth={1.75} />
              Cancel the run
            </Btn>
          </div>
        )}
        {log && log.lines.length > 0 && (
          <pre className="mt-2 max-h-[220px] overflow-auto bg-sunk border border-line px-3 py-2 font-mono text-[11px] leading-[16px] text-ink-2 whitespace-pre-wrap">{log.lines.slice(-14).join("\n")}</pre>
        )}
        {log?.error && <pre className="max-h-[160px] overflow-auto bg-sunk border-l-2 border-warn px-3 py-2 font-mono text-[11px] leading-[16px] whitespace-pre-wrap">{log.error.split("\n").slice(-8).join("\n")}</pre>}
      </div>
    </Section>
  );
}

function SweepView(props: { s: SweepSummary; onPlan: (p: RunSummary) => Promise<void> }) {
  const [busy, setBusy] = useState<number | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const pts = useMemo(
    () => [...props.s.points].sort((a, b) => (props.s.vary === "supply" ? a.supply - b.supply : a.alpha - b.alpha)),
    [props.s],
  );
  const x = (p: RunSummary) => (props.s.vary === "supply" ? p.supply : p.alpha);
  const xl = (v: number) => (props.s.vary === "supply" ? `${Math.round(v * 100)}%` : v.toFixed(2));

  const { prod, worst } = useMemo(() => {
    const base = {
      grid: { left: 48, right: 12, top: 30, bottom: 26 },
      legend: { top: 0, left: 0, itemWidth: 10, itemHeight: 10, icon: "rect", itemGap: 16, textStyle: { fontSize: 11, color: COLORS.ink2 } },
      xAxis: axis({
        type: "category",
        data: pts.map((p) => (props.s.vary === "supply" ? `${Math.round(p.supply * 100)}%` : p.alpha.toFixed(2))),
        axisLabel: { color: COLORS.ink2, fontSize: 11 },
      }),
      tooltip: { trigger: "axis" },
    };
    return {
      prod: {
        ...base,
        // Not from zero: the gap between the lines is the point, and it is a few percent.
        yAxis: axis({ type: "value", scale: true, splitNumber: 3 }),
        tooltip: { ...base.tooltip, valueFormatter: (v: number) => `${fmt.int(v)} t` },
        series: [
          { name: "Warabandi", type: "line", symbolSize: 7, lineStyle: { width: 2 }, data: pts.map((p) => p.warabandi_production_t), itemStyle: { color: COLORS.baseline } },
          {
            name: "This plan",
            type: "line",
            symbolSize: 8,
            lineStyle: { width: 2 },
            data: pts.map((p) => p.production_t),
            itemStyle: { color: COLORS.accent },
            label: { show: true, position: "top", distance: 8, color: COLORS.ink2, fontSize: 11, formatter: (q: { dataIndex: number }) => fmt.signedPct(pts[q.dataIndex]?.gain) },
          },
        ],
      },
      worst: {
        ...base,
        legend: undefined,
        grid: { ...base.grid, top: 12 },
        yAxis: axis({ type: "value", min: 0, max: 1, interval: 0.25, axisLabel: { formatter: (v: number) => `${Math.round(v * 100)}%`, color: COLORS.ink3, fontSize: 10 } }),
        tooltip: { ...base.tooltip, valueFormatter: (v: number) => `${Math.round(v * 100)}%` },
        series: [{ name: "Worst-off field", type: "line", symbolSize: 8, lineStyle: { width: 2 }, data: pts.map((p) => p.worst_ry), itemStyle: { color: COLORS.ink } }],
      },
    };
  }, [pts, props.s.vary]);

  return (
    <>
      <Section title="Wheat production" note={`Tonnes of wheat at each ${props.s.vary === "supply" ? "canal supply" : "sharing setting"}, under the plan and under warabandi; labels give the plan's gain.`}>
        <Chart option={prod} height={200} />
      </Section>
      <Section title="Worst-off field" note="Its predicted yield as a share of what it would give with unlimited water.">
        <Chart option={worst} height={150} />
      </Section>
      {err && <Note tone="warn">{err}</Note>}
      <section className="border-b border-line">
        <header className="px-5 pt-4 pb-1">
          <h2 className="text-body font-[620]">Each plan</h2>
          <p className="text-ui text-ink-3 mt-0.5 max-w-[62ch]">A sweep keeps the totals. Run one of its settings as a full plan for the map, turn sheets and field detail.</p>
        </header>
        <table className="tbl">
          <thead>
            <tr>
              <th>{props.s.vary === "supply" ? "Supply" : "Sharing"}</th>
              <th className="r">Wheat t</th>
              <th className="r">vs warabandi</th>
              <th className="r">Worst field</th>
              <th className="r">Tail / head</th>
              <th className="r">
                <span className="sr-only">Full plan</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {pts.map((p) => (
              <tr key={x(p)}>
                <td className="font-[600]">{xl(x(p))}</td>
                <td className="r">{fmt.int(p.production_t)}</td>
                <td className={`r ${(p.gain ?? 0) >= 0 ? "text-good" : "text-warn"}`}>{fmt.signedPct(p.gain)}</td>
                <td className="r">{fmt.pct(p.worst_ry)}</td>
                <td className="r">{fmt.pct(p.tail_head_ratio)}</td>
                <td className="r">
                  <Btn
                    kind="quiet"
                    isDisabled={busy != null}
                    onPress={() => {
                      setBusy(x(p));
                      setErr(null);
                      props
                        .onPlan(p)
                        .catch((e) => setErr(String(e.message ?? e)))
                        .finally(() => setBusy(null));
                    }}
                  >
                    {busy === x(p) ? "Starting…" : "Run as a plan"}
                  </Btn>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </>
  );
}

/** The model's answer for one field: yield for each number of turns, best timing for each. */
function ResponseChart(props: { r: FieldResponse; turns: number | null; warabandi: number | null }) {
  const option = useMemo(() => {
    const rows = props.r.by_turns;
    return {
      grid: { left: 40, right: 12, top: 14, bottom: 34 },
      xAxis: axis({ type: "category", data: rows.map((r) => String(r.turns)), name: "turns in the season", nameLocation: "middle", nameGap: 22, nameTextStyle: { color: COLORS.ink3, fontSize: 10 } }),
      yAxis: axis({ type: "value", min: 0, splitNumber: 3 }),
      tooltip: {
        trigger: "axis",
        formatter: (ps: { dataIndex: number }[]) => {
          const r = rows[ps[0].dataIndex];
          return `${r.turns} turns: ${r.yield_t_ha.toFixed(2)} t/ha<br/>${r.dates.map((d) => fmt.date(d)).join(", ") || "no turns"}`;
        },
      },
      series: [
        {
          type: "line",
          data: rows.map((r) => r.yield_t_ha),
          lineStyle: { width: 2, color: COLORS.ink2 },
          itemStyle: { color: COLORS.ink2 },
          symbolSize: (_: number, p: { dataIndex: number }) => (rows[p.dataIndex].turns === props.turns ? 11 : 6),
          markPoint: undefined,
          markLine:
            props.warabandi != null
              ? { symbol: "none", silent: true, label: { formatter: "warabandi", color: COLORS.ink3, fontSize: 10, position: "insideEndTop" }, lineStyle: { color: COLORS.baseline, type: "dashed", width: 1 }, data: [{ yAxis: props.warabandi }] }
              : undefined,
        },
        {
          type: "scatter",
          data: rows.map((r) => (r.turns === props.turns ? r.yield_t_ha : null)),
          symbolSize: 11,
          itemStyle: { color: COLORS.accent, borderColor: "#fff", borderWidth: 2 },
          z: 5,
        },
      ],
    };
  }, [props.r, props.turns, props.warabandi]);
  return <Chart option={option} height={170} />;
}

function FieldView(props: { run: RunEntry; id: string; changedWater: boolean }) {
  const [d, setD] = useState<RunField | null>(null);
  const [resp, setResp] = useState<FieldResponse | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setD(null);
    setResp(null);
    setErr(null);
    api.runField(props.run.id, props.id).then(
      (res) => live && setD(res),
      (e) => live && setErr(String(e.message ?? e)),
    );
    api.response(props.id).then(
      (res) => live && setResp(res),
      () => live && setResp(null),
    );
    return () => {
      live = false;
    };
  }, [props.run.id, props.id]);
  if (err) return <Empty>{err}</Empty>;
  if (!d) return <Empty>Loading field {props.id}</Empty>;
  const L = d.layout;
  const p = d.plan;
  const w = d.warabandi;
  const ha = Number(L.area_ha);
  const sow = L.sowing_date && L.sowing_date !== "NaT" ? String(L.sowing_date) : null;
  return (
    <div>
      <div className="px-5 pt-4 pb-5 border-b border-line">
        <h1 className="text-sub font-[650]">Field {props.id}</h1>
        <p className="text-ui text-ink-2 mt-0.5">
          {fmt.n2(ha)} ha ({fmt.n1(ha * 2.471)} acres), {String(L.position ?? "–")} of watercourse {String(L.command ?? "–")}, {fmt.int(Number(L.distance_m))} m from the outlet.{" "}
          {p ? (sow ? `Wheat, sown about ${fmt.date(sow)}.` : "Wheat.") : L.wheat ? "Wheat with no clear sowing date: it keeps its warabandi share." : "Not wheat this season."}
        </p>
        {p && (
          <div className="grid grid-cols-3 gap-4 mt-4">
            <Figure label="Water turns" value={p.turns ?? "–"} sub={`${fmt.int(p.field_mm)} mm at the field`} />
            <Figure label="Predicted yield" value={fmt.n2(p.pred_yield_t_ha)} sub={`${fmt.n2(p.pred_lo)} to ${fmt.n2(p.pred_hi)} t/ha`} />
            <Figure
              label="Under warabandi"
              value={fmt.n2(w?.pred_yield_t_ha)}
              sub={p.pred_yield_t_ha != null && w ? `${fmt.signed(p.pred_yield_t_ha - w.pred_yield_t_ha)} t/ha with this plan` : undefined}
              tone={p.pred_yield_t_ha != null && w ? (p.pred_yield_t_ha >= w.pred_yield_t_ha ? "good" : "warn") : undefined}
            />
          </div>
        )}
      </div>
      {p && (
        <Section title="Turns">
          <KV
            rows={[
              ["Dates", <span className="whitespace-normal">{(p.turn_dates ?? []).map((t) => fmt.date(t)).join(", ") || "none"}</span>],
              ["Released at the outlet", `${fmt.int(p.outlet_m3)} m³`],
              [<Term tip="Share of the outlet's water that reaches this field after seepage along the watercourse.">Reaches the field</Term>, fmt.pct(p.conveyance)],
            ]}
          />
        </Section>
      )}
      {resp && (
        <Section
          title="What each extra turn is worth"
          note={
            <>
              The crop model's yield for this field with 0, 1, 2 … turns, each at its best timing. The blue point is this plan.
              {props.changedWater ? " Drawn with the default water settings; this run changed them." : ""}
            </>
          }
        >
          <ResponseChart r={resp} turns={p?.turns ?? null} warabandi={w?.pred_yield_t_ha ?? null} />
        </Section>
      )}
    </div>
  );
}

export function ResultsPage() {
  const { geo, limits, draft, runs, refreshRuns, route, go, field, setField, canals } = useCtx();
  const id = route.run ?? defaultRun(runs);
  const r = runs?.find((x) => x.id === id) ?? null;
  const [plan, setPlan] = useState<Plan | null>(null);
  const [planErr, setPlanErr] = useState<string | null>(null);
  const [outlines, setOutlines] = useState<GeoJSON.FeatureCollection | null>(null);
  const [sweepLayout, setSweepLayout] = useState<Record<string, string> | null>(null);
  const [colour, setColour] = useState<Colour>("gain");
  const command = route.command ?? null;
  const [cmdD, setCmdD] = useState<CommandDetail | null>(null);
  const [cmdErr, setCmdErr] = useState<string | null>(null);
  const [week, setWeek] = useState<number | null>(null);
  const [fd, setFd] = useState<FieldDetail | null>(null);
  const done = r?.status.state === "done";
  const sweep = r && isSweep(r.summary) ? r.summary : null;

  useEffect(() => {
    let live = true;
    setPlan(null);
    setPlanErr(null);
    setOutlines(null);
    setSweepLayout(null);
    if (!id || !done) return;
    // A sweep has no single plan; its wheat fields and watercourses are drawn all the same.
    if (sweep) {
      api.runLayout(id).then(
        (l) => live && setSweepLayout(l.position),
        (e) => live && setPlanErr(String(e.message ?? e)),
      );
    } else {
      api.runPlan(id).then(
        (p) => live && setPlan(p),
        (e) => live && setPlanErr(String(e.message ?? e)),
      );
    }
    api.runOutlines(id).then(
      (o) => live && setOutlines(o),
      () => live && setOutlines(null),
    );
    return () => {
      live = false;
    };
  }, [id, done, sweep]);

  useEffect(() => {
    let live = true;
    setCmdD(null);
    setCmdErr(null);
    if (!id || !command || !done || sweep) return;
    api.runCommand(id, command).then(
      (x) => {
        if (!live) return;
        setCmdD(x);
        const weeks = [...new Set(x.turns.map((t) => t.week))].sort((a, b) => a - b);
        setWeek(weeks[0] ?? null);
      },
      (e) => live && setCmdErr(String(e.message ?? e)),
    );
    return () => {
      live = false;
    };
  }, [id, command, done, sweep]);

  useEffect(() => {
    let live = true;
    setFd(null);
    if (!field) return;
    api.field(field, true).then(
      (d) => live && setFd(d),
      () => live && setFd(null),
    );
    return () => {
      live = false;
    };
  }, [field]);

  // A planned field clicked on the map opens its watercourse; an unplanned field clears any mismatched watercourse crumb.
  const byField = useMemo(() => new Map(plan?.fields.map((f) => [f.field_id, f]) ?? []), [plan]);
  useEffect(() => {
    if (!field || !plan || !id) return;
    const f = byField.get(field);
    if (f) {
      if (f.command !== command) go({ step: "results", run: id, command: f.command });
    } else if (command) {
      go({ step: "results", run: id });
    }
  }, [field, plan, byField, command, id, go]);

  const coloring = useMemo(() => {
    const values = new Map<string, number>();
    if (sweepLayout) {
      for (const [f, p] of Object.entries(sweepLayout)) values.set(f, ["head", "middle", "tail"].indexOf(p));
      const P = COLORS.position;
      return { c: { values, stops: [[0, P.head], [1, P.middle], [2, P.tail]] as [number, string][], categorical: true }, legend: null };
    }
    if (!plan) return { c: { values, stops: [[0, COLORS.nodata]] as [number, string][] }, legend: null };
    const xs: number[] = [];
    for (const f of plan.fields) {
      const v = colour === "turns" ? f.turns : colour === "gain" ? f.pred_yield_t_ha - f.warabandi_pred_yield_t_ha : colour === "yield" ? f.pred_yield_t_ha : f.ry;
      values.set(f.field_id, v);
      xs.push(v);
    }
    if (!xs.length) return { c: { values, stops: [[0, COLORS.nodata]] as [number, string][] }, legend: null };
    if (colour === "turns") {
      const stops = ramp(0, Math.max(1, ...xs), COLORS.turns);
      return { c: { values, stops }, legend: <Legend stops={stops} format={(v) => `${Math.round(v)} turns`} /> };
    }
    if (colour === "gain") {
      const [a] = quantiles(xs.map(Math.abs), [0.95]);
      const mx = Math.max(0.05, a);
      const stops = ramp(-mx, mx, COLORS.diverging);
      return { c: { values, stops }, legend: <Legend stops={stops} format={(v) => `${fmt.signed(v, 2)} t/ha`} note="Predicted yield under this plan, minus under warabandi." /> };
    }
    if (colour === "yield") {
      const [lo, hi] = quantiles(xs, [0.03, 0.97]);
      const stops = ramp(lo, hi, COLORS.yieldRamp);
      return { c: { values, stops }, legend: <Legend stops={stops} format={(v) => `${v.toFixed(2)} t/ha`} /> };
    }
    const stops = ramp(Math.min(...xs), 1, [COLORS.warn, "#dda48b", "#f1ebc6", "#94c276", COLORS.good]);
    return { c: { values, stops }, legend: <Legend stops={stops} format={(v) => fmt.pct(v)} note="Yield as a share of what the field gives with unlimited water." /> };
  }, [plan, colour, sweepLayout]);

  const members = useMemo(() => (command && plan ? new Set(plan.fields.filter((f) => f.command === command).map((f) => f.field_id)) : null), [command, plan]);
  // The open watercourse, else the run's own area (which may not be the area being drafted).
  const runIds = useMemo(() => (plan ? new Set(plan.fields.map((f) => f.field_id)) : sweepLayout ? new Set(Object.keys(sweepLayout)) : null), [plan, sweepLayout]);
  const fit = useMemo(() => {
    if (command && members) {
      const b = boundsOfFields(geo, members);
      return b ? { key: `res-${id}-${command}`, bounds: b } : null;
    }
    const b = runIds ? boundsOfFields(geo, runIds) : null;
    return b ? { key: `res-${id}`, bounds: b } : null;
  }, [members, geo, command, id, runIds]);

  const strip = useMemo<StripLayer | undefined>(() => {
    if (field && fd) {
      const p = byField.get(field);
      const rawSow = fd.field.sowing_date;
      const sow = rawSow && rawSow !== "NaT" ? String(rawSow) : null;
      return {
        kind: "curve",
        title: `Field ${field}`,
        scale: "NDVI, and water turns",
        curve: fd.ndvi_curve.map((x) => ({ t: x.date, v: x.ndvi })),
        obs: fd.ndvi_obs.map((x) => ({ t: x.date, v: x.ndvi })),
        sow,
        turns: p?.turn_dates ?? [],
      };
    }
    if (command && cmdD)
      return {
        kind: "bars",
        title: `Watercourse ${command}`,
        scale: "m³ a week; line: canal water",
        points: cmdD.weekly.map((w) => ({ t: w.week_start, v: w.planned_m3, key: w.week })),
        ref: cmdD.weekly.map((w) => ({ t: w.week_start, v: w.capacity_m3 })),
        refLabel: "available",
        selected: week,
        onPick: (k) => setWeek(Number(k)),
        format: (v) => `${fmt.int(v)} m³`,
      };
    if (plan)
      return {
        kind: "bars",
        title: "Water for wheat",
        scale: "m³ a week; line: canal water",
        points: plan.weekly.map((w) => ({ t: w.week_start, v: w.planned_m3, key: w.week })),
        ref: plan.weekly.map((w) => ({ t: w.week_start, v: w.capacity_m3 })),
        refLabel: "available",
        format: (v) => fmt.mcm(v),
      };
    return { kind: "empty", title: "Water for wheat", text: sweep ? "A sweep has no single plan to draw" : "Waiting for the plan" };
  }, [field, fd, byField, command, cmdD, week, plan, sweep]);

  useView(
    () => ({
      coloring: coloring.c,
      legendTitle: sweep ? (sweep.vary === "supply" ? "Supply sweep" : "Sharing sweep") : "Colour fields by",
      legend: sweep ? (
        <Legend
          items={[
            ["Head", COLORS.position.head],
            ["Middle", COLORS.position.middle],
            ["Tail", COLORS.position.tail],
          ]}
          note="The wheat this sweep planned, by position on its watercourse. Run one of its settings as a full plan to see its gains here."
        />
      ) : (
        <>
          <Picker
            label="Colour fields by"
            value={colour}
            onChange={setColour}
            sections={[
              {
                options: [
                  { value: "gain" as Colour, label: "Gain over warabandi" },
                  { value: "turns" as Colour, label: "Water turns" },
                  { value: "yield" as Colour, label: "Predicted yield" },
                  { value: "ry" as Colour, label: "Relative yield" },
                ],
              },
            ]}
          />
          {coloring.legend}
        </>
      ),
      extras: { outlines, members, dimUncoloured: true, fit },
      strip,
      hoverText: fieldHover((p) => {
        const f = byField.get(String(p.field_id));
        return f ? `${f.turns} turns, ${fmt.n2(f.pred_yield_t_ha)} t/ha (${fmt.signed(f.pred_yield_t_ha - f.warabandi_pred_yield_t_ha)} on warabandi)` : "not planned in this run";
      }),
    }),
    [coloring, colour, outlines, members, fit, strip, byField, sweep],
  );

  // Pick a natural partner run for "Compare runs →".
  const compareIds = useMemo(() => {
    if (!r || !runs) return [];
    const others = runs.filter((x) => x.id !== r.id && x.status.state === "done" && !isSweep(x.summary));
    const partner =
      others.find((x) => !x.config.builtin) ??
      others.find((x) => x.id === (r.id === "season-normal-a8" ? "season-normal-a0" : "season-normal-a8")) ??
      others[0];
    return partner ? [r.id, partner.id] : [r.id];
  }, [r, runs]);

  if (!runs) return <Empty>Loading runs</Empty>;
  if (!r) return <Empty>No run {route.run}. Pick one from the list.</Empty>;

  const cfg = r.config;
  const changedWater = Object.keys(cfg.water ?? {}).length > 0;
  const draftModified = draftStepModified(draft, limits).any;
  const showCmdCrumb = Boolean(command && (!field || !plan || byField.get(field)?.command === command));
  const crumbs = [
    { id: "all", label: "All watercourses", onPress: () => (setField(null), go({ step: "results", run: r.id })) },
    ...(showCmdCrumb && command ? [{ id: "cmd", label: `Watercourse ${command}`, onPress: () => setField(null) }] : []),
    ...(field ? [{ id: "field", label: `Field ${field}` }] : []),
  ];

  return (
    <div>
      <div className="flex items-center gap-2 px-5 py-3 border-b border-line">
        <RunPicker value={r.id} runs={runs} onChange={(x) => (setField(null), go({ step: "results", run: x }))} />
        {!cfg.builtin && (r.status.state === "done" || r.status.state === "failed" || r.status.state === "cancelled") && (
          <Btn
            kind="quiet"
            aria-label="Delete this run"
            className="px-1.5"
            onPress={() => {
              if (window.confirm(`Delete "${cfg.name}" and its results? This cannot be undone.`)) api.deleteRun(r.id).then(() => (refreshRuns(), go({ step: "results" })));
            }}
          >
            <Trash2 size={14} strokeWidth={1.75} />
          </Btn>
        )}
      </div>

      {cfg.builtin && draftModified && (
        <div className="flex items-center justify-between gap-3 px-5 py-2 bg-sunk border-b border-line text-ui text-ink-2">
          <span className="truncate">Viewing pre-computed season plan · Draft changes haven't been run</span>
          <Btn kind="quiet" className="h-6 px-2 shrink-0 text-ink font-[600]" onPress={() => go({ step: "plan" })}>
            Run draft
          </Btn>
        </div>
      )}

      {!done ? (
        <>
          <PageHead title={cfg.name} />
          <RunState r={r} onCancel={() => api.deleteRun(r.id).then(refreshRuns)} />
        </>
      ) : sweep ? (
        <>
          <PageHead title={cfg.name}>
            <p>
              {regionLabel(cfg.region, canals?.canals ?? null)}. {sweep.points.length} plans, varying {sweep.vary === "supply" ? "the canal supply" : "the sharing rule"}
              {sweep.vary === "supply" ? `, sharing ${cfg.alpha.toFixed(2)}` : `, ${Math.round(cfg.supply * 100)}% supply`}.
            </p>
          </PageHead>
          {planErr && <Note tone="warn">{planErr}</Note>}
          <SweepView
            s={sweep}
            onPlan={(p) => {
              const { builtin: _b, created: _c, fields_in_area: _f, ...base } = cfg;
              const at = sweep.vary === "supply" ? `${Math.round(p.supply * 100)}% supply` : `sharing ${p.alpha.toFixed(2)}`;
              return api
                .startRun({ ...base, kind: "plan", sweep: null, supply: p.supply, alpha: p.alpha, name: `${cfg.name.replace(/: (supply|sharing) sweep$/, "")}: ${at}` })
                .then((x) => (refreshRuns(), go({ step: "results", run: x.id })));
            }}
          />
        </>
      ) : (
        <>
          <div className="h-10 flex items-center px-5 border-b border-line">
            <Crumbs items={crumbs} />
          </div>
          {field ? (
            <FieldView run={r} id={field} changedWater={changedWater} />
          ) : command ? (
            cmdErr ? (
              <Empty>{cmdErr}</Empty>
            ) : cmdD ? (
              <>
                <CommandDetailView
                  key={r.id + command}
                  d={cmdD}
                  planned={plan ? plan.fields.filter((f) => f.command === command) : null}
                  alpha={cfg.alpha}
                  supply={cfg.supply}
                  week={week}
                  setWeek={setWeek}
                  canReplan={!!cfg.builtin}
                />
                <div className="px-5 py-3 border-b border-line">
                  <Btn kind="plain" onPress={() => go({ step: "sheets", run: r.id, command })}>
                    <FileSpreadsheet size={14} strokeWidth={1.75} />
                    Open the season's turn calendar
                  </Btn>
                </div>
              </>
            ) : (
              <Empty>Loading watercourse {command}</Empty>
            )
          ) : planErr ? (
            <Empty>{planErr}</Empty>
          ) : plan ? (
            <>
              <PageHead title={cfg.name}>
                <p>
                  {regionLabel(cfg.region, canals?.canals ?? null)}. {Math.round(cfg.supply * 100)}% canal supply, {cfg.alpha === 0 ? "most wheat" : `sharing ${cfg.alpha.toFixed(2)}`},{" "}
                  {cfg.effort} effort
                  {Object.keys(cfg.wheat ?? {}).length ? ", your wheat rules" : ""}
                  {Object.keys(cfg.layout ?? {}).length ? ", your watercourse layout" : ""}
                  {changedWater ? ", your water settings" : ""}.
                </p>
              </PageHead>
              <Totals plan={plan} />
              {(r.summary as RunSummary | null)?.optimal_share != null && (r.summary as RunSummary).max_gap > 0.02 && (
                <Note>
                  {cfg.effort === "quick" ? "A quick run gives each watercourse a few seconds. " : ""}Every watercourse's plan is provably within{" "}
                  {fmt.pct((r.summary as RunSummary).max_gap, 1)} of the most wheat its water could grow.{" "}
                  {cfg.effort !== "thorough" ? `A ${cfg.effort === "quick" ? "standard or thorough" : "thorough"} run narrows the gap.` : ""}
                </Note>
              )}
              <Section title="Yield along the watercourse" note="Mean wheat yield, t/ha. Tail fields lose the most water to seepage.">
                <PositionChart plan={plan} />
              </Section>
              <section className="border-b border-line">
                <header className="px-5 pt-4 pb-3 flex items-baseline justify-between gap-3">
                  <div>
                    <h2 className="text-body font-[620]">Watercourses</h2>
                    <p className="text-ui text-ink-3 mt-0.5">Open one for its turn sheet, or click a field on the map.</p>
                  </div>
                  <Btn kind="quiet" onPress={() => downloadPlan(cfg.name, plan)}>
                    <Download size={14} strokeWidth={1.75} />
                    Fields as CSV
                  </Btn>
                </header>
                <CommandTable plan={plan} selected={command} onSelect={(c) => go({ step: "results", run: r.id, command: c ?? undefined })} />
              </section>
              <div className="sticky bottom-0 z-[1] flex items-center justify-end gap-2 px-5 py-3 bg-panel border-t border-line-strong">
                <Btn kind="plain" onPress={() => go({ step: "compare", ids: compareIds })}>
                  Compare runs
                  <ArrowRight size={14} strokeWidth={1.75} />
                </Btn>
                <Btn kind="primary" onPress={() => go({ step: "sheets", run: r.id })}>
                  Turn sheets
                  <ArrowRight size={14} strokeWidth={1.75} />
                </Btn>
              </div>
            </>
          ) : (
            <Empty>Loading the plan</Empty>
          )}
        </>
      )}
    </div>
  );
}
