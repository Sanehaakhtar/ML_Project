import { useEffect, useMemo, useRef, useState } from "react";
import { Cell, Column, Row, Table, TableBody, TableHeader, type SortDescriptor } from "react-aria-components";
import { api, type LayoutCommand, type LayoutPreview } from "../api";
import { boundsOfFields } from "../MapView";
import { Legend, fieldHover, quantiles, sowingStrip } from "../mapkit";
import { COLORS, Segmented, Swatch, Term, fmt } from "../ui";
import { layoutChanged, useSettled } from "../workspace";
import { Note, PageHead, Section, Setting, Stats, StepFoot, useCtx, useView } from "./common";

type Show = "position" | "command";

// Twelve hues for neighbouring watercourses: identity only, repeated with distance.
const CMD = ["#2556c4", "#c8961c", "#12a086", "#b0412b", "#6a4fb0", "#4f9a57", "#d0702e", "#2e8fb8", "#8a6d1f", "#b04f86", "#3d6b5a", "#7a8cc7"];

export function WatercoursesPage() {
  const { limits, geo, draft, setDraft, field, setField } = useCtx();
  const base = limits.defaults.layout;
  const rules = draft.layout;
  const settled = useSettled({ region: draft.region, rules: layoutChanged(draft, limits) });
  const [prev, setPrev] = useState<LayoutPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [show, setShow] = useState<Show>("position");
  const [sel, setSel] = useState<string | null>(null);
  const [sort, setSort] = useState<SortDescriptor>({ column: "area_ha", direction: "descending" });
  const tableWrap = useRef<HTMLDivElement>(null);
  const prevField = useRef<string | null>(null);

  useEffect(() => {
    let live = true;
    setBusy(true);
    api.layoutPreview(settled.region, settled.rules).then(
      (p) => live && (setPrev(p), setErr(null), setBusy(false)),
      (e) => live && (setErr(String(e.message ?? e)), setBusy(false)),
    );
    return () => {
      live = false;
    };
  }, [settled]);

  // A field clicked on the map opens its watercourse and scrolls its row into view; clicking empty space clears both.
  useEffect(() => {
    const hadField = prevField.current !== null;
    prevField.current = field;
    if (field) {
      const c = prev?.assign[field];
      if (c) {
        setSel(c);
        window.requestAnimationFrame(() => {
          const row = tableWrap.current?.querySelector(`[data-key="${CSS.escape(c)}"]`);
          row?.scrollIntoView({ block: "nearest", behavior: "smooth" });
        });
      }
    } else if (hadField) {
      setSel(null);
    }
  }, [field, prev]);

  const members = useMemo(() => {
    if (!sel || !prev) return null;
    return new Set(Object.entries(prev.assign).filter(([, c]) => c === sel).map(([f]) => f));
  }, [sel, prev]);

  const coloring = useMemo(() => {
    const values = new Map<string, number>();
    if (!prev) return { values, stops: [[0, COLORS.nodata]] as [number, string][], categorical: true };
    if (show === "position") {
      for (const [f, p] of Object.entries(prev.position)) values.set(f, ["head", "middle", "tail"].indexOf(p));
      const P = COLORS.position;
      return { values, stops: [[0, P.head], [1, P.middle], [2, P.tail]] as [number, string][], categorical: true };
    }
    const idx = new Map(prev.commands.map((c, i) => [c.command, i % CMD.length]));
    for (const [f, c] of Object.entries(prev.assign)) values.set(f, idx.get(c) ?? 0);
    return { values, stops: CMD.map((c, i) => [i, c]) as [number, string][], categorical: true };
  }, [prev, show]);

  const outlets = useMemo<GeoJSON.FeatureCollection | null>(
    () =>
      prev
        ? {
            type: "FeatureCollection",
            features: prev.commands.map((c) => ({ type: "Feature", properties: { command: c.command }, geometry: { type: "Point", coordinates: [c.outlet_lon, c.outlet_lat] } })),
          }
        : null,
    [prev],
  );

  const fit = useMemo(() => {
    const b = members ? boundsOfFields(geo, members) : null;
    return b && sel ? { key: `wc-${sel}`, bounds: b } : null;
  }, [members, geo, sel]);

  // Sowing on the open watercourse, else across the area: the weeks its turns must cover.
  const sowing = useMemo(() => {
    const m = new Map<string, string>();
    for (const f of geo.features) {
      const p = f.properties as Record<string, unknown>;
      const id = String(p.field_id);
      if (p.wheat && p.sowing_date && (members ? members.has(id) : prev?.assign[id])) m.set(id, String(p.sowing_date));
    }
    return m;
  }, [geo, members, prev]);

  useView(
    () => ({
      coloring,
      legendTitle: show === "position" ? "Position on the watercourse" : "Watercourse",
      legend:
        show === "position" ? (
          <Legend
            items={[
              ["Head", COLORS.position.head],
              ["Middle", COLORS.position.middle],
              ["Tail", COLORS.position.tail],
            ]}
            note="By distance along the watercourse from its outlet, in thirds."
          />
        ) : (
          <Legend note="Each colour is one watercourse; dashed lines are their outlines, dots their outlets." />
        ),
      extras: { outlines: prev?.outlines ?? null, outlets, members, dimUncoloured: true, fit },
      strip: sowingStrip(geo, sowing, null, sel ? `Wheat sown on ${sel}` : "Wheat sown in the area"),
      hoverText: fieldHover((p) => {
        const id = String(p.field_id);
        const c = prev?.assign[id];
        return c ? `${fmt.n2(Number(p.area_ha))} ha, ${prev?.position[id]} of ${c}` : "outside the area";
      }),
    }),
    [coloring, prev, outlets, members, fit, show, geo, sowing, sel],
  );

  const rows = useMemo(() => {
    const out = [...(prev?.commands ?? [])];
    const k = sort.column as keyof LayoutCommand;
    const dir = sort.direction === "ascending" ? 1 : -1;
    return out.sort((a, b) => (a[k] < b[k] ? -1 : a[k] > b[k] ? 1 : 0) * dir);
  }, [prev, sort]);

  const cs = prev?.commands ?? [];
  const mapped = cs.filter((c) => c.layout_source === "osm").length;
  const [med] = cs.length ? quantiles(cs.map((c) => c.area_ha), [0.5]) : [0];
  const far = cs.length ? Math.max(...cs.map((c) => c.max_distance_m)) : 0;
  const set = (k: keyof typeof rules) => (v: number) => setDraft((d) => ({ ...d, layout: { ...d.layout, [k]: v } }));
  const s = sel ? cs.find((c) => c.command === sel) : null;

  const col = (id: keyof LayoutCommand, label: string, right = true, rowHeader = false) => (
    <Column id={id} isRowHeader={rowHeader} allowsSorting className={`${right ? "r" : ""} cursor-default outline-none data-[hovered]:text-ink`}>
      {({ sortDirection }) => (
        <span>
          {label}
          <span className="inline-block w-3 text-ink">{sortDirection === "ascending" ? "↑" : sortDirection === "descending" ? "↓" : ""}</span>
        </span>
      )}
    </Column>
  );

  return (
    <div>
      <PageHead title="How do the fields share outlets?">
        <p>
          A watercourse takes water from one outlet on the canal and carries it to its fields in turn, head to tail. Where OpenStreetMap maps the ditches, fields join the one beside them.
          Elsewhere the land is split into commands of about the size you set, each with its outlet on the nearest canal.
        </p>
      </PageHead>

      <div className="px-5 pt-4">
        <Segmented
          label="Colour the map by"
          value={show}
          onChange={setShow}
          options={[
            { value: "position", label: "Head, middle, tail" },
            { value: "command", label: "Watercourse" },
          ]}
        />
      </div>

      <Stats
        busy={busy}
        items={[
          { label: "Watercourses", value: fmt.int(cs.length), sub: `${mapped} mapped in OpenStreetMap` },
          { label: "Typical command", value: `${fmt.int(med)} ha`, sub: "median" },
          { label: "Farthest field", value: `${fmt.n1(far / 1000)} km`, sub: "from its outlet" },
        ]}
      />
      {err && <Note tone="warn">{err}</Note>}
      {busy && <p className="px-5 pt-2 text-meta text-ink-3">Laying out the watercourses</p>}

      <Section title="Layout rules">
        <Setting
          label="Command size"
          value={rules.command_ha}
          base={base.command_ha}
          range={limits.ranges.command_ha}
          step={10}
          format={(v) => `${fmt.int(v)} ha`}
          onChange={set("command_ha")}
          help="Area one estimated watercourse serves. Punjab's 58,000 watercourses serve about 150 ha each on average."
        />
        <Setting
          label="Joins a mapped ditch within"
          value={rules.ditch_assign_m}
          base={base.ditch_assign_m}
          range={limits.ranges.ditch_assign_m}
          step={10}
          format={(v) => `${fmt.int(v)} m`}
          onChange={set("ditch_assign_m")}
          help="A field this close to a watercourse mapped in OpenStreetMap takes its water from it."
        />
        <Setting
          label="Smallest mapped watercourse"
          value={rules.min_command_ha}
          base={base.min_command_ha}
          range={limits.ranges.min_command_ha}
          step={5}
          format={(v) => `${fmt.int(v)} ha`}
          onChange={set("min_command_ha")}
          help="A mapped ditch that collects less is a fragment of a longer one; its fields go to the estimated layout."
        />
      </Section>

      {s && (
        <Section
          title={`Watercourse ${s.command}`}
          right={
            <button
              type="button"
              className="text-ui text-ink-2 hover:text-ink underline underline-offset-2 cursor-default"
              onClick={() => {
                setSel(null);
                setField(null);
              }}
            >
              Show all
            </button>
          }
        >
          <p className="text-ui text-ink-2">
            {s.n_fields} fields on {fmt.int(s.area_ha)} ha, {fmt.int(s.wheat_ha)} ha of it wheat.{" "}
            <Term tip="The outlet is sized to the sanctioned allowance: litres a second for each hectare it commands.">Outlet flow</Term> {fmt.int(s.discharge_l_s)} L/s, farthest field{" "}
            {fmt.n1(s.max_distance_m / 1000)} km along the channel. {s.layout_source === "osm" ? "Mapped in OpenStreetMap." : "Estimated."}
          </p>
        </Section>
      )}

      <section className="border-b border-line">
        <header className="px-5 pt-4 pb-3">
          <h2 className="text-body font-[620]">All watercourses</h2>
          <p className="text-ui text-ink-3 mt-0.5">Pick one to see its fields on the map.</p>
        </header>
        <div ref={tableWrap} className="max-h-[320px] overflow-auto border-t border-line-strong">
          <Table
            aria-label="Watercourses"
            className="tbl head-pinned"
            selectionMode="single"
            selectionBehavior="replace"
            selectedKeys={sel ? new Set([sel]) : new Set()}
            onSelectionChange={(keys) => {
              const k = keys === "all" ? null : [...keys][0];
              setSel(k == null ? null : String(k));
            }}
            sortDescriptor={sort}
            onSortChange={setSort}
          >
            <TableHeader>
              {col("command", "Watercourse", false, true)}
              {col("n_fields", "Fields")}
              {col("area_ha", "ha")}
              {col("discharge_l_s", "L/s")}
              {col("max_distance_m", "Farthest")}
            </TableHeader>
            <TableBody items={rows.map((r) => ({ ...r, id: r.command }))}>
              {(r) => (
                <Row id={r.command} className="cursor-default outline-none">
                  <Cell className="font-[600]">
                    <span className="inline-flex items-center gap-1.5">
                      <Swatch color={r.layout_source === "osm" ? COLORS.accent : COLORS.lineStrong} />
                      {r.command}
                    </span>
                  </Cell>
                  <Cell className="r">{r.n_fields}</Cell>
                  <Cell className="r">{fmt.int(r.area_ha)}</Cell>
                  <Cell className="r">{fmt.int(r.discharge_l_s)}</Cell>
                  <Cell className="r">{fmt.n1(r.max_distance_m / 1000)} km</Cell>
                </Row>
              )}
            </TableBody>
          </Table>
        </div>
      </section>

      <StepFoot back="wheat" next="plan" />
    </div>
  );
}
