import { useEffect, useMemo, useState } from "react";
import { api, type FieldDetail, type WheatPreview } from "../api";
import { Legend, fieldHover, sowingColoring, sowingStrip } from "../mapkit";
import type { StripLayer } from "../strip";
import { COLORS, Segmented, Term, fmt } from "../ui";
import { useSettled, wheatChanged } from "../workspace";
import { Note, PageHead, Section, Setting, Stats, StepFoot, useCtx, useView } from "./common";

type Show = "sowing" | "changes";

export function WheatPage() {
  const { limits, geo, draft, setDraft, areaIds, field, setField } = useCtx();
  const base = limits.defaults.wheat;
  const rules = draft.wheat;
  const custom = Object.keys(wheatChanged(draft, limits)).length > 0;
  const settled = useSettled({ region: draft.region, rules: wheatChanged(draft, limits) });
  const [prev, setPrev] = useState<WheatPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [show, setShow] = useState<Show>("sowing");
  const [fd, setFd] = useState<FieldDetail | null>(null);

  useEffect(() => {
    let live = true;
    setBusy(true);
    api.wheatPreview(settled.region, settled.rules).then(
      (p) => live && (setPrev(p), setErr(null), setBusy(false)),
      (e) => live && (setErr(String(e.message ?? e)), setBusy(false)),
    );
    return () => {
      live = false;
    };
  }, [settled]);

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

  const wheatSet = useMemo(() => new Set(prev?.wheat ?? []), [prev]);
  const sowing = useMemo(() => new Map(Object.entries(prev?.sowing ?? {})), [prev]);
  const sc = useMemo(() => sowingColoring(sowing), [sowing]);

  const changes = useMemo(() => {
    const values = new Map<string, number>();
    if (!prev) return { values, stops: [[0, COLORS.wheat]] as [number, string][], categorical: true };
    for (const f of geo.features) {
      const p = f.properties as Record<string, unknown>;
      const id = String(p.field_id);
      if (areaIds && !areaIds.has(id)) continue;
      const was = Boolean(p.wheat);
      const is = wheatSet.has(id);
      if (is && !was) values.set(id, 1);
      else if (!is && was) values.set(id, 2);
      else if (is) values.set(id, 0);
    }
    return { values, stops: [[0, "#e2cf8f"], [1, COLORS.good], [2, COLORS.warn]] as [number, string][], categorical: true };
  }, [prev, wheatSet, geo, areaIds]);

  const strip = useMemo<StripLayer>(() => {
    if (field && fd)
      return {
        kind: "curve",
        title: `Field ${field}`,
        scale: "NDVI through the season",
        curve: fd.ndvi_curve.map((r) => ({ t: r.date, v: r.ndvi })),
        obs: fd.ndvi_obs.map((r) => ({ t: r.date, v: r.ndvi })),
        sow: prev?.sowing[field] ?? null,
        turns: [],
      };
    return sowingStrip(geo, sowing, sc.stops);
  }, [field, fd, geo, sowing, sc.stops, prev]);

  useView(
    () => ({
      coloring: show === "sowing" ? sc.c : changes,
      legendTitle: show === "sowing" ? "Sowing date" : "Against the default rules",
      legend:
        show === "sowing" ? (
          sc.legend
        ) : (
          <Legend
            items={[
              ["Wheat under both", "#e2cf8f"],
              ["Added by your rules", COLORS.good],
              ["Dropped by your rules", COLORS.warn],
            ]}
          />
        ),
      extras: { dimUncoloured: true },
      strip,
      hoverText: fieldHover((p) => {
        const id = String(p.field_id);
        const s = prev?.sowing[id];
        const is = wheatSet.has(id);
        return `${fmt.n2(Number(p.area_ha))} ha, ${is ? (s ? `wheat sown ${fmt.date(s)}` : "wheat, no clear sowing date") : "not wheat under these rules"}`;
      }),
    }),
    [show, sc, changes, strip, prev, wheatSet],
  );

  const set = (k: keyof typeof rules) => (v: number) => setDraft((d) => ({ ...d, wheat: { ...d.wheat, [k]: v } }));
  const r2 = (v: number) => v.toFixed(2);
  const inField = field && prev ? { wheat: wheatSet.has(field), sow: prev.sowing[field] } : null;

  return (
    <div>
      <PageHead title="Which fields are wheat?">
        <p>
          A field counts as wheat when its NDVI, a satellite measure of how green it is, follows a rabi wheat season: bare at sowing in autumn, a peak between February and late March, then dry by
          harvest at the end of April. Move a threshold and the map shows which fields change.
        </p>
      </PageHead>

      <div className="px-5 pt-4">
        <Segmented
          label="Colour the map by"
          value={show}
          onChange={setShow}
          options={[
            { value: "sowing", label: "Sowing date" },
            { value: "changes", label: "What your rules change" },
          ]}
        />
      </div>

      <Stats
        busy={busy}
        items={
          prev
            ? [
                { label: "Wheat fields", value: fmt.int(prev.wheat_fields), sub: `${fmt.int(prev.wheat_ha)} ha` },
                { label: "With a sowing date", value: fmt.int(prev.with_sowing_date), sub: `of ${fmt.int(prev.wheat_fields)}` },
                {
                  label: "Half sown by",
                  value: fmt.date(prev.sowing_median),
                  sub: prev.sowing_p10 ? `80% between ${fmt.date(prev.sowing_p10)} and ${fmt.date(prev.sowing_p90)}` : undefined,
                },
              ]
            : [{ label: "Wheat fields", value: "–" }]
        }
      />
      {custom && prev && (
        <Note>
          Against the default rules: {fmt.int(prev.added)} fields added, {fmt.int(prev.removed)} dropped.
        </Note>
      )}
      {err && <Note tone="warn">{err}</Note>}

      <Section title="The wheat rules" note="Each field's NDVI is smoothed over 2024–25 from every clear Sentinel-2 image.">
        <Setting
          label="Bare in autumn: NDVI at most"
          value={rules.nov_max}
          base={base.nov_max}
          range={limits.ranges.nov_max}
          step={0.01}
          format={r2}
          onChange={set("nov_max")}
          help="The lowest NDVI between mid-October and mid-December. A sown wheat field is bare soil then."
        />
        <Setting
          label="Peak: NDVI at least"
          value={rules.peak_min}
          base={base.peak_min}
          range={limits.ranges.peak_min}
          step={0.01}
          format={r2}
          onChange={set("peak_min")}
          help="The season's highest NDVI, which must fall between 1 February and 25 March. Lower it to keep thin or stressed wheat."
        />
        <Setting
          label="Harvested: NDVI by 30 April at most"
          value={rules.end_max}
          base={base.end_max}
          range={limits.ranges.end_max}
          step={0.01}
          format={r2}
          onChange={set("end_max")}
          help="Wheat dries and is cut in April. Fields still green then are berseem, sugarcane or orchards."
        />
      </Section>

      <Section title="One field" note={field ? undefined : "Click a field to see its NDVI curve on the strip under the map."}>
        {field && inField ? (
          <p className="text-ui text-ink-2">
            <span className="font-[620] text-ink">Field {field}</span>{" "}
            {inField.wheat ? (inField.sow ? `is wheat, sown about ${fmt.date(inField.sow)}.` : "is wheat, but its curve shows no clear sowing date.") : "is not wheat under these rules."}{" "}
            <Term tip="Sowing is dated 25 days before the curve first climbs a fifth of the way from its autumn low to its peak (emergence).">How sowing is dated</Term>.{" "}
            <button type="button" className="underline underline-offset-2 text-ink-2 hover:text-ink cursor-default" onClick={() => setField(null)}>
              Clear
            </button>
          </p>
        ) : null}
      </Section>

      <StepFoot back="area" next="watercourses" />
    </div>
  );
}
