import { useEffect, useMemo, useState, type ReactNode } from "react";
import { api, isSweep, type Plan, type RunEntry, type RunSummary } from "../api";
import { Chart, axis } from "../chart";
import { boundsOfFields } from "../MapView";
import { Legend, fieldHover, quantiles, ramp } from "../mapkit";
import type { StripLayer } from "../strip";
import { COLORS, Empty, Swatch, Term, fmt } from "../ui";
import { regionLabel } from "../workspace";
import { Note, PageHead, Section, useCtx, useView } from "./common";

// Up to four scenarios, in this order. Validated on the panel surface: CVD ΔE ≥ 11.6; the gold is below 3:1, so every scenario is also lettered in the table.
const SERIES = ["#1f5fd1", "#c8961c", "#12a086", "#7a3e9d"];

const validNum = (v: number | null | undefined): v is number => v != null && Number.isFinite(v);

export function ComparePage() {
  const { geo, runs, route, go, canals } = useCtx();
  const plans = useMemo(() => (runs ?? []).filter((r) => r.status.state === "done" && !isSweep(r.summary)), [runs]);
  const ids = useMemo(() => {
    const want = route.ids?.filter((i) => plans.some((p) => p.id === i));
    if (want?.length) return want.slice(0, 4);
    const mine = plans.filter((p) => !p.config.builtin).slice(0, 2).map((p) => p.id);
    return mine.length >= 2 ? mine : ["season-normal-a0", "season-normal-a8"].filter((i) => plans.some((p) => p.id === i));
  }, [route.ids, plans]);
  const sel = useMemo(() => ids.map((i) => plans.find((p) => p.id === i)!).filter(Boolean), [ids, plans]);
  const [pa, setPa] = useState<Plan | null>(null);
  const [pb, setPb] = useState<Plan | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const idA = sel[0]?.id ?? null;
  const idB = sel[1]?.id ?? null;

  useEffect(() => {
    let live = true;
    setPa(null);
    setPb(null);
    setErr(null);
    if (idA) {
      api.runPlan(idA).then(
        (p) => live && setPa(p),
        (e) => live && setErr(String(e.message ?? e)),
      );
    }
    if (idB) {
      api.runPlan(idB).then(
        (p) => live && setPb(p),
        (e) => live && setErr(String(e.message ?? e)),
      );
    }
    return () => {
      live = false;
    };
  }, [idA, idB]);

  const toggle = (id: string) => {
    const has = ids.includes(id);
    if (!has && ids.length >= 4) return;
    const next = has ? ids.filter((x) => x !== id) : [...ids, id];
    go({ step: "compare", ids: next });
  };

  const diff = useMemo(() => {
    const values = new Map<string, number>();
    if (!pa || !pb) return { c: { values, stops: [[0, COLORS.nodata]] as [number, string][] }, n: 0, ready: false };
    const a = new Map(pa.fields.map((f) => [f.field_id, f.pred_yield_t_ha]));
    const xs: number[] = [];
    for (const f of pb.fields) {
      const y = a.get(f.field_id);
      if (y == null) continue;
      values.set(f.field_id, f.pred_yield_t_ha - y);
      xs.push(f.pred_yield_t_ha - y);
    }
    const [q] = xs.length ? quantiles(xs.map(Math.abs), [0.95]) : [0.1];
    const mx = Math.max(0.05, q);
    return { c: { values, stops: ramp(-mx, mx, COLORS.diverging) }, n: xs.length, ready: true };
  }, [pa, pb]);

  const fit = useMemo(() => {
    if (!pa && !pb) return null;
    const fieldIds = new Set<string>();
    if (diff.n > 0) {
      for (const id of diff.c.values.keys()) fieldIds.add(id);
    } else {
      for (const f of pa?.fields ?? []) fieldIds.add(f.field_id);
      for (const f of pb?.fields ?? []) fieldIds.add(f.field_id);
    }
    const b = boundsOfFields(geo, fieldIds);
    return b ? { key: `cmp-${idA ?? ""}-${idB ?? ""}-${diff.n}`, bounds: b } : null;
  }, [pa, pb, diff, geo, idA, idB]);

  const strip = useMemo<StripLayer>(() => {
    if (!pa) return { kind: "empty", title: "Water for wheat", text: "Pick two runs" };
    return {
      kind: "bars",
      title: "Water for wheat",
      scale: `m³ a week; line: ${sel[1] ? "the second run" : "canal water"}`,
      points: pa.weekly.map((w) => ({ t: w.week_start, v: w.planned_m3, key: w.week, color: SERIES[0] })),
      ref: (pb ?? pa).weekly.map((w) => ({ t: w.week_start, v: pb ? w.planned_m3 : w.capacity_m3 })),
      refLabel: pb ? "second run" : "available",
      format: (v) => fmt.mcm(v),
    };
  }, [pa, pb, sel]);

  useView(
    () => ({
      coloring: diff.c,
      legendTitle: sel[1] ? "Second run against the first" : "Pick two runs",
      legend: sel[1] ? (
        diff.ready && diff.n === 0 ? (
          <Legend note="These runs cover different areas — pick runs from the same area to compare field by field." />
        ) : (
          <Legend
            stops={diff.c.stops}
            format={(v) => `${fmt.signed(v, 2)} t/ha`}
            note={`Predicted yield under "${sel[1].config.name}" minus under "${sel[0].config.name}", on the ${fmt.int(diff.n)} fields both plan.`}
          />
        )
      ) : null,
      extras: { dimUncoloured: true, fit },
      strip,
      hoverText: fieldHover((p) => {
        const v = diff.c.values.get(String(p.field_id));
        return v == null ? "not in both runs" : `${fmt.signed(v)} t/ha in the second run`;
      }),
    }),
    [diff, fit, strip, sel],
  );

  const scatter = useMemo(() => {
    const S = (r: RunEntry) => r.summary as RunSummary;
    const valid = (r: RunEntry) => validNum(S(r)?.worst_ry) && validNum(S(r)?.gain);
    return {
      grid: { left: 50, right: 16, top: 16, bottom: 40 },
      xAxis: axis({
        type: "value",
        name: "worst-off field, share of unlimited-water yield",
        nameLocation: "middle",
        nameGap: 26,
        nameTextStyle: { color: COLORS.ink3, fontSize: 10 },
        scale: true,
        axisLabel: { formatter: (v: number) => `${Math.round(v * 100)}%`, color: COLORS.ink3, fontSize: 10 },
      }),
      yAxis: axis({ type: "value", scale: true, axisLabel: { formatter: (v: number) => `${(v * 100).toFixed(0)}%`, color: COLORS.ink3, fontSize: 10 } }),
      tooltip: {
        trigger: "item",
        formatter: (p: { data: { name: string; value: [number, number] } }) => `${p.data.name}<br/>${fmt.signedPct(p.data.value[1])} wheat, worst field ${fmt.pct(p.data.value[0])}`,
      },
      series: [
        {
          type: "scatter",
          symbolSize: 9,
          data: plans.filter((r) => !ids.includes(r.id) && valid(r)).map((r) => ({ name: r.config.name, value: [S(r).worst_ry, S(r).gain] })),
          itemStyle: { color: COLORS.nodata, borderColor: COLORS.lineStrong },
        },
        ...sel.map((r, i) => ({
          type: "scatter",
          symbolSize: 13,
          z: 3,
          data: valid(r) ? [{ name: r.config.name, value: [S(r).worst_ry, S(r).gain] }] : [],
          itemStyle: { color: SERIES[i], borderColor: "#fff", borderWidth: 2 },
        })),
      ],
    };
  }, [plans, ids, sel]);

  if (!runs) return <Empty>Loading runs</Empty>;

  const S = (r: RunEntry) => r.summary as RunSummary;
  const maxValid = (xs: (number | null | undefined)[]) => {
    const ok = xs.filter(validNum);
    return ok.length ? Math.max(...ok) : null;
  };
  const rows: { label: ReactNode; v: (r: RunEntry) => string; best?: (xs: (number | null | undefined)[]) => number | null; raw?: (r: RunEntry) => number | null }[] = [
    { label: "Area", v: (r) => regionLabel(r.config.region, canals?.canals ?? null) },
    { label: "Canal supply", v: (r) => `${Math.round(r.config.supply * 100)}%` },
    { label: "Sharing", v: (r) => (r.config.alpha === 0 ? "most wheat" : r.config.alpha.toFixed(2)) },
    { label: "Wheat planned", v: (r) => `${fmt.int(S(r).wheat_ha)} ha` },
    { label: "Wheat production", v: (r) => `${fmt.int(S(r).production_t)} t`, raw: (r) => S(r).production_t, best: maxValid },
    { label: "Against warabandi", v: (r) => fmt.signedPct(S(r).gain), raw: (r) => S(r).gain, best: maxValid },
    {
      label: <Term tip="The lowest relative yield of any planned wheat field.">Worst-off field</Term>,
      v: (r) => fmt.pct(S(r).worst_ry),
      raw: (r) => S(r).worst_ry,
      best: maxValid,
    },
    { label: "10th percentile field", v: (r) => fmt.pct(S(r).p10_ry), raw: (r) => S(r).p10_ry, best: maxValid },
    {
      label: <Term tip="Mean yield of tail fields over head fields. 100% means the tail does as well as the head.">Tail over head</Term>,
      v: (r) => fmt.pct(S(r).tail_head_ratio),
      raw: (r) => S(r).tail_head_ratio,
      best: maxValid,
    },
    { label: "Water for wheat", v: (r) => fmt.mcm(S(r).planned_m3) },
    {
      label: "Kilograms per m³",
      v: (r) => (S(r).planned_m3 > 0 ? fmt.n2((S(r).production_t * 1000) / S(r).planned_m3) : "–"),
      raw: (r) => (S(r).planned_m3 > 0 ? S(r).production_t / S(r).planned_m3 : null),
      best: maxValid,
    },
    { label: "Plan quality", v: (r) => (S(r).max_gap <= 0.001 ? "proven best" : `within ${fmt.pct(S(r).max_gap, 1)}`) },
  ];

  const atLimit = ids.length >= 4;

  return (
    <div>
      <PageHead title="Compare scenarios">
        <p>Pick up to four finished plans. The first two also show on the map: every field coloured by how much more, or less, it grows under the second.</p>
      </PageHead>

      <section className="border-b border-line">
        <div className="flex items-baseline justify-between px-5 py-2 border-b border-line bg-sunk">
          <span className="text-meta text-ink-2 font-[560]">Finished plans</span>
          <span className="num text-meta text-ink-3">Up to 4 runs · {ids.length}/4</span>
        </div>
        <div className="max-h-[240px] overflow-auto">
          {plans.map((r) => {
            const i = ids.indexOf(r.id);
            const on = i >= 0;
            const disabled = !on && atLimit;
            const gain = S(r).gain;
            return (
              <label
                key={r.id}
                className={`flex items-center gap-3 px-5 py-2 border-b border-line text-ui cursor-default ${disabled ? "opacity-45" : "hover:bg-sunk"}`}
              >
                <input type="checkbox" checked={on} disabled={disabled} onChange={() => toggle(r.id)} className="accent-[#14201c]" />
                <span className="w-2.5">{on && <Swatch color={SERIES[i]} />}</span>
                <span className={`flex-1 truncate ${on ? "font-[600]" : "text-ink-2"}`}>{r.config.name}</span>
                <span className={`num shrink-0 ${validNum(gain) ? (gain >= 0 ? "text-good" : "text-warn") : "text-ink-3"}`}>{fmt.signedPct(gain)}</span>
              </label>
            );
          })}
        </div>
      </section>

      {err && <Note tone="warn">{err}</Note>}
      {sel.length >= 2 && diff.ready && diff.n === 0 && (
        <Note>These runs cover different areas — pick runs from the same area to compare field by field.</Note>
      )}

      {sel.length > 0 && (
        <>
          <section className="border-b border-line overflow-x-auto">
            <table className="tbl">
              <thead>
                <tr>
                  <th />
                  {sel.map((r, i) => (
                    <th key={r.id} className="r">
                      <span className="inline-flex items-center gap-1.5 justify-end">
                        <Swatch color={SERIES[i]} />
                        {String.fromCharCode(65 + i)}
                      </span>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((row, k) => {
                  const raw = row.raw;
                  const best = raw && row.best && sel.length > 1 ? row.best(sel.map(raw)) : null;
                  return (
                    <tr key={k}>
                      <td className="text-ink-2">{row.label}</td>
                      {sel.map((r) => {
                        const rv = raw ? raw(r) : null;
                        const isBest = best != null && validNum(rv) && Math.abs(rv - best) < 1e-12;
                        return (
                          <td key={r.id} className={`r ${isBest ? "font-[700] text-ink" : ""}`}>
                            {row.v(r)}
                          </td>
                        );
                      })}
                    </tr>
                  );
                })}
              </tbody>
            </table>
            <p className="px-5 py-2 text-meta text-ink-3">
              {sel.map((r, i) => `${String.fromCharCode(65 + i)}: ${r.config.name}`).join(". ")}. Bold marks the best of the row.
            </p>
          </section>

          <Section title="Total wheat against the worst-off field" note="Each point is a finished plan; up and to the right is better on both. Grey points are the plans you have not picked.">
            <Chart option={scatter} height={230} />
          </Section>
        </>
      )}
    </div>
  );
}
