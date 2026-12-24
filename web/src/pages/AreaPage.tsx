import { useEffect, useMemo, useState } from "react";
import { Maximize2, Pencil, Undo2, X } from "lucide-react";
import { api, type FieldDetail, type Region } from "../api";
import { boundsOf, fieldFeature } from "../MapView";
import { Legend, canalLabels, fieldHover, sowingStrip } from "../mapkit";
import type { StripLayer } from "../strip";
import { Btn, COLORS, Segmented, Term, Toggle, fmt } from "../ui";
import { fmtKm, regionLabel } from "../workspace";
import { ChoiceList, Note, PageHead, Section, Setting, Stats, StepFoot, useCtx, useView } from "./common";

type Mode = "all" | "canal" | "polygon";

export function AreaPage() {
  const { meta, limits, geo, canals, network, draft, setDraft, area, areaBusy, areaIds, field, setField } = useCtx();
  const r = draft.region;
  const [drawing, setDrawing] = useState<[number, number][] | null>(null);
  const [showNetwork, setShowNetwork] = useState(true);
  const [fitKey, setFitKey] = useState<{ key: string; bounds: [number, number, number, number] } | null>(null);
  const [fd, setFd] = useState<FieldDetail | null>(null);
  const setRegion = (region: Region) => setDraft((d) => ({ ...d, region }));
  const mode: Mode = drawing ? "polygon" : r.kind;
  const buffer = r.kind === "canal" ? r.buffer_m : 1500;
  const canal = r.kind === "canal" ? r.canal : null;

  // Escape cancels polygon drawing cleanly, restoring the previous region.
  useEffect(() => {
    if (!drawing) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setDrawing(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [drawing]);

  // Fast NDVI-only fetch for a clicked field so the season strip responds immediately.
  useEffect(() => {
    setFd(null);
    if (!field) return;
    let live = true;
    api.field(field, true).then(
      (d) => live && setFd(d),
      () => live && setFd(null),
    );
    return () => {
      live = false;
    };
  }, [field]);

  const pickCanal = (key: string) => {
    setDrawing(null);
    setRegion({ kind: "canal", canal: key, buffer_m: buffer });
  };

  const setMode = (m: Mode) => {
    if (m === "all") {
      setDrawing(null);
      setRegion({ kind: "all" });
    } else if (m === "canal") {
      setDrawing(null);
      pickCanal(canal ?? canals?.canals[0]?.key ?? "");
    } else {
      if (r.kind !== "polygon") setDrawing([]);
    }
  };

  // Fields in the area, coloured by what they are; the rest fade.
  const coloring = useMemo(() => {
    const values = new Map<string, number>();
    for (const f of geo.features) {
      const p = f.properties as Record<string, unknown>;
      const id = String(p.field_id);
      if (areaIds && !areaIds.has(id)) continue;
      const sow = p.sowing_date && p.sowing_date !== "NaT";
      values.set(id, p.wheat ? (sow ? 0 : 1) : 2);
    }
    return { values, stops: [[0, COLORS.wheat], [1, "#e2cf8f"], [2, "#9fb0a3"]] as [number, string][], categorical: true };
  }, [geo, areaIds]);

  const sowing = useMemo(() => {
    const m = new Map<string, string>();
    for (const f of geo.features) {
      const p = f.properties as Record<string, unknown>;
      const sow = p.sowing_date && p.sowing_date !== "NaT" ? String(p.sowing_date) : null;
      if (p.wheat && sow && (!areaIds || areaIds.has(String(p.field_id)))) m.set(String(p.field_id), sow);
    }
    return m;
  }, [geo, areaIds]);

  // Each new area (and coming back to this step) brings the map to it.
  useEffect(() => {
    if (drawing) return;
    const b = r.kind === "all" ? meta.bbox : boundsOf(area?.outline);
    if (b) setFitKey({ key: `area-${Date.now()}`, bounds: b });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [area]);

  const labels = useMemo(() => (showNetwork ? canalLabels(network) : []), [network, showNetwork]);

  const pickedProps = useMemo(() => {
    const feat = fieldFeature(geo, field);
    return (feat?.properties as Record<string, unknown> | undefined) ?? null;
  }, [geo, field]);

  const strip = useMemo<StripLayer>(() => {
    if (field && fd) {
      const sow = pickedProps?.sowing_date && pickedProps.sowing_date !== "NaT" ? String(pickedProps.sowing_date) : null;
      return {
        kind: "curve",
        title: `Field ${field}`,
        scale: "NDVI through the season",
        curve: fd.ndvi_curve.map((x) => ({ t: x.date, v: x.ndvi })),
        obs: fd.ndvi_obs.map((x) => ({ t: x.date, v: x.ndvi })),
        sow,
        turns: [],
      };
    }
    return sowingStrip(geo, sowing, null, "Wheat sown in the area");
  }, [field, fd, pickedProps, geo, sowing]);

  // Preserve any existing polygon outline until the first new vertex is placed.
  const shownRegion = drawing && drawing.length > 0 ? null : (area?.outline ?? null);

  useView(
    () => ({
      coloring,
      legendTitle: "Fields in the area",
      legend: (
        <Legend
          items={[
            ["Wheat, sowing date found", COLORS.wheat],
            ["Wheat, no clear sowing date", "#e2cf8f"],
            ["Other crops", "#9fb0a3"],
          ]}
          note={r.kind === "all" ? "The whole mapped block." : "Fields outside the area fade."}
        />
      ),
      extras: {
        region: shownRegion,
        canal,
        network: showNetwork ? network : null,
        labels,
        dimUncoloured: r.kind !== "all",
        fit: fitKey,
        onPickCanal: drawing ? undefined : pickCanal,
        drawing: drawing
          ? {
              points: drawing,
              onAdd: (p) => setDrawing((d) => [...(d ?? []), p]),
              onFinish: () => {
                setDrawing((d) => {
                  if (d && d.length >= 3) setRegion({ kind: "polygon", coordinates: d });
                  return null;
                });
              },
            }
          : null,
      },
      strip,
      hoverText: fieldHover(),
    }),
    [coloring, shownRegion, canal, showNetwork, network, labels, drawing, fitKey, strip, r.kind],
  );

  const list = canals?.canals ?? [];
  const fewWheat = area && area.planned_wheat < 10;
  const pickedSow = pickedProps?.sowing_date && pickedProps.sowing_date !== "NaT" ? String(pickedProps.sowing_date) : null;

  return (
    <div>
      <PageHead title="Where do you want to plan?">
        <p>
          Fields are mapped from Sentinel-2 for one block of the Lower Chenab canal area, near Pir Mahal. Plan along a canal, draw your own outline, or take the whole block. The thin green
          lines around it are the wider canal system, from OpenStreetMap.
        </p>
      </PageHead>

      <div className="px-5 pt-4">
        <Segmented
          label="Area"
          value={mode}
          onChange={setMode}
          wide
          options={[
            { value: "canal", label: "Along a canal" },
            { value: "polygon", label: "Draw an outline" },
            { value: "all", label: "Whole block" },
          ]}
        />
      </div>

      {field && pickedProps && (
        <div className="mx-5 mt-3 px-3 py-1.5 bg-sunk border border-line flex items-center justify-between gap-2 text-ui">
          <span className="truncate text-ink-2">
            <span className="font-[620] text-ink">Field {field}</span>
            {" · "}
            <span className="num">{fmt.n2(Number(pickedProps.area_ha))} ha</span>
            {" · "}
            {pickedProps.wheat ? (pickedSow ? `wheat, sown ${fmt.date(pickedSow)}` : "wheat, no clear sowing date") : "other crop"}
          </span>
          <button
            type="button"
            aria-label="Clear selected field"
            onClick={() => setField(null)}
            className="shrink-0 p-0.5 text-ink-3 hover:text-ink cursor-default outline-none focus-visible:outline-2 focus-visible:outline-accent"
          >
            <X size={13} strokeWidth={1.75} />
          </button>
        </div>
      )}

      {mode === "canal" && (
        <Section title="Canal" note="Pick one here or click a canal on the map. Its band takes in every field whose centre lies within the distance you set.">
          <ChoiceList
            label="Canals"
            selected={canal}
            onSelect={pickCanal}
            items={list.map((c) => ({
              id: c.key,
              title: (
                <span>
                  {c.name}
                  {c.osm_name && c.osm_name !== c.name && (
                    <span className="font-[450] opacity-70 ml-2" lang="ur">
                      {c.osm_name}
                    </span>
                  )}
                </span>
              ),
              detail: `${fmt.n1(c.length_km)} km in the block, ${c.ways} OSM way${c.ways > 1 ? "s" : ""}`,
              figure: `${fmt.int(c.wheat_ha_1500m)} ha wheat`,
            }))}
          />
          <div className="mt-3">
            <Setting
              label="Band either side"
              value={buffer}
              base={1500}
              range={limits.ranges.buffer_m}
              step={100}
              format={fmtKm}
              onChange={(v) => canal && setRegion({ kind: "canal", canal, buffer_m: v })}
              help="How far the canal's own outlets reach. Watercourses in Punjab run up to 3–5 km from the canal."
            />
          </div>
        </Section>
      )}

      {mode === "polygon" && (
        <Section
          title="Outline"
          note={
            drawing
              ? "Click on the map to place corners. Click the first corner or double-click to close; Esc to cancel."
              : "Your outline is on the map."
          }
        >
          <div className="flex flex-wrap gap-2">
            {drawing ? (
              <>
                <Btn kind="plain" isDisabled={!drawing.length} onPress={() => setDrawing((d) => (d ?? []).slice(0, -1))}>
                  <Undo2 size={14} strokeWidth={1.75} />
                  Undo corner
                </Btn>
                <Btn
                  kind="primary"
                  isDisabled={drawing.length < 3}
                  onPress={() => {
                    setRegion({ kind: "polygon", coordinates: drawing });
                    setDrawing(null);
                  }}
                >
                  Use this outline ({drawing.length} corners)
                </Btn>
                <Btn kind="quiet" onPress={() => setDrawing(null)}>
                  Cancel
                </Btn>
              </>
            ) : (
              <Btn kind="plain" onPress={() => setDrawing([])}>
                <Pencil size={14} strokeWidth={1.75} />
                Draw again
              </Btn>
            )}
          </div>
        </Section>
      )}

      <Section title="In this area" note={regionLabel(r, list)}>
        {area ? (
          <>
            <Stats
              busy={areaBusy}
              items={[
                { label: "Fields", value: fmt.int(area.fields), sub: `${fmt.int(area.area_ha)} ha` },
                { label: "Wheat", value: `${fmt.int(area.wheat_ha)} ha`, sub: `${fmt.int(area.wheat_fields)} fields` },
                {
                  label: <Term tip="Wheat fields whose NDVI shows when they were sown. The planner times their turns; the rest keep their warabandi share.">Ready to plan</Term>,
                  value: fmt.int(area.planned_wheat),
                  sub: `on ${area.watercourses} watercourse${area.watercourses === 1 ? "" : "s"}`,
                },
              ]}
            />
            {fewWheat && <Note tone="warn">Fewer than 10 wheat fields with a sowing date: widen the band or pick a bigger area for a useful plan.</Note>}
          </>
        ) : (
          <p className="text-ui text-ink-3">Counting the fields</p>
        )}
      </Section>

      <Section title="The canal system around the block">
        <div className="grid gap-3">
          <Toggle isSelected={showNetwork} onChange={setShowNetwork}>
            Show canals within 60 km
          </Toggle>
          <div className="flex flex-wrap gap-2">
            <Btn kind="plain" isDisabled={!network} onPress={() => setFitKey({ key: `net-${Date.now()}`, bounds: boundsOf(network)! })}>
              <Maximize2 size={14} strokeWidth={1.75} />
              Zoom out to the system
            </Btn>
            <Btn kind="quiet" onPress={() => setFitKey({ key: `block-${Date.now()}`, bounds: boundsOf(area?.outline) ?? meta.bbox })}>
              Back to the area
            </Btn>
          </div>
          <p className="text-meta text-ink-3 max-w-[60ch]">
            Fields are mapped only inside the dashed box ({fmt.int(meta.fields)} fields). Planning another stretch of the system means mapping its fields first:{" "}
            <span className="font-mono">aab fields build</span> with a new area in params.yaml.
          </p>
        </div>
      </Section>

      <StepFoot next="wheat" nextDisabled={!area || area.planned_wheat === 0} />
    </div>
  );
}
