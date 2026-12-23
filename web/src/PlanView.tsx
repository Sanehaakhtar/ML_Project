import { useMemo, useState } from "react";
import { ChevronLeft, ChevronRight, Download, Printer } from "lucide-react";
import { Cell, Column, Row, Table, TableBody, TableHeader, type SortDescriptor } from "react-aria-components";
import { api, type CommandDetail, type Plan, type Replan } from "./api";
import { Chart, axis } from "./chart";
import { PrintSheet, downloadSeason, hm } from "./turnsheet";
import { Btn, COLORS, Empty, Figure, Range, Swatch, Term, fmt } from "./ui";

interface CmdRow {
  command: string;
  fields: number;
  ha: number;
  gain: number;
  worst: number;
  water: number;
  status: string;
}

export function Totals(props: { plan: Plan }) {
  const t = props.plan.totals;
  const gain = t.warabandi_production_t > 0 ? t.production_t / t.warabandi_production_t - 1 : null;
  // The binding weeks: the canal share for wheat is used up (the rest falls before sowing or after the crop stops drinking).
  const full = props.plan.weekly.filter((w) => w.capacity_m3 > 0 && w.planned_m3 >= 0.95 * w.capacity_m3).length;
  return (
    <div className="px-5 pt-5 pb-5 border-b border-line">
      <div className="flex items-end gap-4">
        <div className={`fig text-[56px] leading-[48px] ${(gain ?? 0) >= 0 ? "text-good" : "text-warn"}`}>{fmt.signedPct(gain)}</div>
        <p className="text-body text-ink-2 max-w-[30ch] pb-0.5">
          wheat against <Term tip="The status quo: every field gets a weekly turn in proportion to its area, whatever its crop stage.">warabandi</Term>, from the same canal water
        </p>
      </div>
      <div className="grid grid-cols-3 gap-4 mt-6">
        <Figure label="Wheat production" value={`${fmt.int(t.production_t)} t`} sub={`warabandi ${fmt.int(t.warabandi_production_t)} t`} />
        <Figure label="Water for wheat" value={fmt.mcm(t.planned_m3)} sub={`${full} weeks at the outlets' full flow`} />
        <Figure
          label={<Term tip="The lowest relative yield of any wheat field: its predicted yield over what it would give with unlimited water.">Worst-off field</Term>}
          value={fmt.pct(t.worst_ry)}
          sub="of its unlimited-water yield"
        />
      </div>
    </div>
  );
}

export function PositionChart(props: { plan: Plan }) {
  const option = useMemo(() => {
    const rows = ["head", "middle", "tail"].map((p) => props.plan.by_position.find((r) => r.position === p)).filter(Boolean) as Plan["by_position"];
    return {
      grid: { left: 40, right: 8, top: 30, bottom: 22 },
      legend: { top: 0, left: 0, itemWidth: 10, itemHeight: 10, icon: "rect", itemGap: 16, textStyle: { fontSize: 11, color: COLORS.ink2 } },
      xAxis: axis({ type: "category", data: rows.map((r) => r.position[0].toUpperCase() + r.position.slice(1)), axisLabel: { color: COLORS.ink2, fontSize: 11 } }),
      yAxis: axis({ type: "value", min: 0, splitNumber: 3 }),
      tooltip: { trigger: "axis", axisPointer: { type: "shadow" }, valueFormatter: (v: number) => `${v.toFixed(2)} t/ha` },
      series: [
        {
          name: "Warabandi",
          type: "bar",
          barGap: "12%",
          barWidth: 26,
          data: rows.map((r) => r.warabandi_t_ha),
          itemStyle: { color: COLORS.baseline },
          label: { show: true, position: "top", fontSize: 10, color: COLORS.ink3, formatter: (p: { value: number }) => p.value.toFixed(2) },
        },
        {
          name: "This plan",
          type: "bar",
          barWidth: 26,
          data: rows.map((r) => r.plan_t_ha),
          itemStyle: { color: COLORS.accent },
          label: { show: true, position: "top", fontSize: 10, color: COLORS.ink, formatter: (p: { value: number }) => p.value.toFixed(2) },
        },
      ],
    };
  }, [props.plan.by_position]);
  return <Chart option={option} height={170} />;
}

export function CommandTable(props: { plan: Plan; selected: string | null; onSelect: (c: string | null) => void }) {
  const [sort, setSort] = useState<SortDescriptor>({ column: "gain", direction: "descending" });
  const rows = useMemo(() => {
    const by = new Map<string, CmdRow & { p: number; w: number }>();
    for (const f of props.plan.fields) {
      const r = by.get(f.command) ?? { command: f.command, fields: 0, ha: 0, p: 0, w: 0, gain: 0, worst: 1, water: 0, status: "" };
      r.fields += 1;
      r.ha += f.area_ha;
      r.p += f.pred_yield_t_ha * f.area_ha;
      r.w += f.warabandi_pred_yield_t_ha * f.area_ha;
      r.worst = Math.min(r.worst, f.ry);
      by.set(f.command, r);
    }
    for (const c of props.plan.commands) {
      const r = by.get(c.command);
      if (!r) continue;
      r.water = c.capacity_m3 > 0 ? c.planned_m3 / c.capacity_m3 : 0;
      r.status = c.status;
    }
    const out: CmdRow[] = [...by.values()].map((r) => ({ ...r, gain: r.w > 0 ? r.p / r.w - 1 : 0 }));
    const k = sort.column as keyof CmdRow;
    const dir = sort.direction === "ascending" ? 1 : -1;
    return out.sort((a, b) => (a[k] < b[k] ? -1 : a[k] > b[k] ? 1 : 0) * dir);
  }, [props.plan, sort]);

  const col = (id: keyof CmdRow, label: string, right = true, rowHeader = false) => (
    <Column
      id={id}
      isRowHeader={rowHeader}
      allowsSorting
      className={`${right ? "r" : ""} cursor-default outline-none data-[hovered]:text-ink data-[focus-visible]:outline-2 data-[focus-visible]:outline-accent data-[focus-visible]:-outline-offset-2`}
    >
      {({ sortDirection }) => (
        <span>
          {label}
          <span className="inline-block w-3 text-ink">{sortDirection === "ascending" ? "↑" : sortDirection === "descending" ? "↓" : ""}</span>
        </span>
      )}
    </Column>
  );

  return (
    <div className="max-h-[300px] overflow-auto border-t border-line-strong">
      <Table
        aria-label="Watercourse commands"
        className="tbl head-pinned"
        selectionMode="single"
        selectionBehavior="replace"
        selectedKeys={props.selected ? new Set([props.selected]) : new Set()}
        onSelectionChange={(keys) => {
          const k = keys === "all" ? null : [...keys][0];
          props.onSelect(k == null ? null : String(k));
        }}
        sortDescriptor={sort}
        onSortChange={setSort}
      >
        <TableHeader>
          {col("command", "Watercourse", false, true)}
          {col("fields", "Fields")}
          {col("ha", "Wheat ha")}
          {col("gain", "vs warabandi")}
          {col("worst", "Worst field")}
        </TableHeader>
        <TableBody items={rows}>
          {(r) => (
            <Row id={r.command} className="cursor-default outline-none">
              <Cell className="font-[600]">{r.command}</Cell>
              <Cell className="r">{r.fields}</Cell>
              <Cell className="r">{fmt.int(r.ha)}</Cell>
              <Cell className={`r ${r.gain >= 0 ? "text-good" : "text-warn"}`}>{fmt.signedPct(r.gain)}</Cell>
              <Cell className="r">{fmt.pct(r.worst)}</Cell>
            </Row>
          )}
        </TableBody>
      </Table>
    </div>
  );
}

const STATUS: Record<string, string> = { OPTIMAL: "Optimal", FEASIBLE: "Near-optimal", TIME_LIMIT: "Best found" };

export function CommandDetailView(props: {
  d: CommandDetail;
  planned: { area_ha: number }[] | null;
  alpha: number;
  supply: number;
  week: number | null;
  setWeek: (w: number) => void;
  /** Re-planning one watercourse works on the pipeline's own layout only. */
  canReplan?: boolean;
}) {
  const { d } = props;
  const [custom, setCustom] = useState(props.supply);
  const [rp, setRp] = useState<Replan | null>(null);
  const [rpErr, setRpErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [trying, setTrying] = useState(false);
  const weeks = useMemo(() => [...new Set(d.turns.map((t) => t.week))].sort((a, b) => a - b), [d]);
  const turns = d.turns.filter((t) => t.week === props.week);
  const wi = props.week == null ? -1 : weeks.indexOf(props.week);
  const c = d.command;
  const flowM3s = c.effective_discharge_m3_s ?? c.discharge_m3_s * props.supply;

  return (
    <div>
      <div className="px-5 pt-4 pb-5 border-b border-line">
        <h1 className="text-sub font-[650]">Watercourse {c.id}</h1>
        <p className="text-ui text-ink-2 mt-0.5">
          {c.n_fields} fields on {fmt.int(c.area_ha)} ha
          {props.planned ? `; ${props.planned.length} wheat fields (${fmt.int(props.planned.reduce((a, f) => a + f.area_ha, 0))} ha) in this plan` : ""}.{" "}
          {c.layout_source === "osm" ? "Mapped in OpenStreetMap." : "Layout estimated from the canal network."}
        </p>
        <div className="grid grid-cols-3 gap-4 mt-4">
          <Figure label="Outlet flow" value={`${(flowM3s * 1000).toFixed(0)} L/s`} sub={`${(flowM3s * 35.315).toFixed(2)} cusec`} />
          <Figure label="Farthest field" value={`${fmt.n1(c.max_distance_m / 1000)} km`} sub="along the watercourse" />
          <Figure
            label="Plan"
            value={STATUS[d.solve?.status ?? ""] ?? "–"}
            sub={d.solve && d.solve.status !== "OPTIMAL" ? `within ${fmt.pct(d.solve.gap, 1)} of the best possible` : d.solve ? "proven best for this water" : ""}
          />
        </div>
      </div>

      <section className="border-b border-line">
        <header className="flex items-center justify-between px-5 pt-4">
          <h2 className="text-body font-[620]">Turn sheet</h2>
          {weeks.length > 0 && (
            <div className="flex items-center gap-1">
              <Btn kind="quiet" aria-label="Previous week" isDisabled={wi <= 0} onPress={() => props.setWeek(weeks[wi - 1])} className="px-1.5">
                <ChevronLeft size={14} />
              </Btn>
              <span className="num text-ui w-[120px] text-center">week of {fmt.date(d.weekly.find((w) => w.week === props.week)?.week_start)}</span>
              <Btn kind="quiet" aria-label="Next week" isDisabled={wi >= weeks.length - 1} onPress={() => props.setWeek(weeks[wi + 1])} className="px-1.5">
                <ChevronRight size={14} />
              </Btn>
            </div>
          )}
        </header>
        <p className="px-5 text-ui text-ink-3 mt-0.5">The whole outlet flow goes to one field at a time, head to tail. Pick a week here or on the strip under the map.</p>
        {turns.length === 0 ? (
          <Empty>No wheat turns this week. Pick a week with water on the strip.</Empty>
        ) : (
          <table className="tbl mt-3">
            <thead>
              <tr>
                <th>Order</th>
                <th>Field</th>
                <th>Position</th>
                <th className="r">ha</th>
                <th>Starts</th>
                <th className="r">Duration</th>
                <th className="r">m³</th>
              </tr>
            </thead>
            <tbody>
              {turns.map((t) => (
                <tr key={t.field_id + t.start}>
                  <td className="text-ink-3">{t.turn_order}</td>
                  <td className="font-[600]">{t.field_id}</td>
                  <td>
                    <span className="inline-flex items-center gap-1.5">
                      <Swatch color={COLORS.position[t.position]} />
                      {t.position}
                    </span>
                  </td>
                  <td className="r">{fmt.n2(t.area_ha)}</td>
                  <td>{fmt.time(t.start)}</td>
                  <td className="r">{hm(t.minutes)}</td>
                  <td className="r">{fmt.int(t.outlet_m3)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <div className="flex items-center gap-2 px-5 py-3">
          {turns.length > 0 && (
            <Btn kind="plain" onPress={() => window.print()}>
              <Printer size={14} strokeWidth={1.75} />
              Print this week's sheet
            </Btn>
          )}
          {d.turns.length > 0 && (
            <Btn kind="quiet" onPress={() => downloadSeason(c.id, d.turns)}>
              <Download size={14} strokeWidth={1.75} />
              Season as CSV
            </Btn>
          )}
        </div>
        {turns.length > 0 && <PrintSheet command={c.id} flowLs={flowM3s * 1000} weekOf={d.weekly.find((w) => w.week === props.week)?.week_start} turns={turns} />}
      </section>

      {props.canReplan !== false && <section className="px-5 py-4">
        {!trying ? (
          <Btn kind="plain" onPress={() => setTrying(true)}>
            Try a different canal supply
          </Btn>
        ) : (
          <>
            <h2 className="text-body font-[620]">Re-plan this watercourse</h2>
            <p className="text-ui text-ink-3 mt-0.5 mb-3">Solves it again with the canal at a different share of full supply.</p>
            <div className="flex items-center gap-4">
              <Range label="Supply" value={custom} min={0.3} max={1.2} step={0.05} onChange={setCustom} format={(v) => `${Math.round(v * 100)}%`} className="flex-1" />
              <Btn
                kind="primary"
                isDisabled={busy}
                onPress={() => {
                  setBusy(true);
                  setRpErr(null);
                  api
                    .replan(c.id, custom, props.alpha)
                    .then(
                      (res) => setRp(res),
                      (e) => setRpErr(String(e.message ?? e)),
                    )
                    .finally(() => setBusy(false));
                }}
              >
                {busy ? "Solving" : "Re-plan"}
              </Btn>
            </div>
            {rpErr && <p className="text-ui text-warn mt-2">{rpErr}</p>}
            {rp && (
              <p className="num text-ui text-ink-2 mt-3">
                At {Math.round(custom * 100)}% supply it grows {fmt.int(rp.production_t)} t ({fmt.signedPct(rp.production_t / (d.solve?.production_t ?? rp.production_t) - 1)} against the
                current plan), and its worst field gets {fmt.pct(rp.worst_ry)} of its unlimited-water yield.
              </p>
            )}
          </>
        )}
      </section>}
    </div>
  );
}
