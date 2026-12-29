import { Fragment, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, type Meta, type Results } from "./api";
import { Chart, axis } from "./chart";
import { COLORS, Cmd, Empty, Figure, KV, Segmented, Swatch, Term, fmt } from "./ui";

const MODEL_NAMES: Record<string, string> = {
  lightgbm_monotone: "LightGBM, monotone in water",
  lightgbm_unconstrained: "LightGBM, unconstrained",
  jensen_fao33_given_potential: "Jensen / FAO-33, given potential",
  ridge: "Ridge regression",
};

const STRATEGIES: [string, string, string][] = [
  ["warabandi", "Warabandi, weekly turns", "#c3c9c4"],
  ["warabandi_pooled", "Warabandi, pooled turns", "#a3aba6"],
  ["equal_depth", "Equal depth at every field", "#7f8883"],
  ["aabflow_a0", "AabFlow, most wheat", "#12a086"],
  ["aabflow_a08", "AabFlow, fair share", "#2556c4"],
  ["hindsight", "AabFlow with hindsight", "#e0702e"],
];
const SNAME = Object.fromEntries(STRATEGIES.map(([k, n]) => [k, n]));

const SECTIONS = [
  ["backtest", "Backtest", null],
  ["fields", "Field boundaries", 1],
  ["calibration", "Crop model", 2],
  ["model", "Yield model", 3],
  ["options", "Choosing options", 4],
  ["assumptions", "Assumptions", null],
] as const;

function Section(props: { id: string; n?: number | null; title: string; note: ReactNode; children: ReactNode }) {
  return (
    <section id={props.id} className="bg-panel border border-line scroll-mt-6">
      <header className="px-6 pt-5 pb-4 border-b border-line">
        <div className="flex items-baseline gap-3">
          {props.n != null && <span className="fig text-sub text-ink-3 w-4">{props.n}</span>}
          <h2 className="text-sub font-[650] tracking-[-0.01em]">{props.title}</h2>
        </div>
        <p className={`text-ui text-ink-2 mt-1 max-w-[78ch] ${props.n != null ? "ml-7" : ""}`}>{props.note}</p>
      </header>
      <div className="px-6 py-5">{props.children}</div>
    </section>
  );
}

function H3(props: { children: ReactNode }) {
  return <h3 className="text-ui font-[620] text-ink mb-2">{props.children}</h3>;
}

type Row = NonNullable<Results["backtest_seasons"]>[number];
type Metric = "gain" | "worst_ry" | "tail_head_ratio" | "kg_per_m3";

function Backtest({ rows }: { rows: Row[] }) {
  const cases = useMemo(() => [...new Set(rows.map((r) => r.case))], [rows]);
  const [subset, setSubset] = useState<"all" | "unseen">("all");
  const [metric, setMetric] = useState<Metric>("gain");
  const use = useMemo(() => (subset === "all" ? rows : rows.filter((r) => r.model_unseen)), [rows, subset]);
  const seasons = useMemo(() => [...new Set(use.map((r) => r.season))].sort(), [use]);

  const agg = useMemo(() => {
    const out: Record<string, Record<string, Record<string, number>>> = {};
    for (const c of cases) {
      out[c] = {};
      const base = use.filter((r) => r.case === c && r.strategy === "warabandi");
      for (const [s] of STRATEGIES) {
        const rs = use.filter((r) => r.case === c && r.strategy === s);
        if (!rs.length) continue;
        const mean = (f: (r: Row) => number) => rs.reduce((a, r) => a + f(r), 0) / rs.length;
        const gains = rs.map((r) => {
          const b = base.find((x) => x.season === r.season);
          return b ? r.production_t / b.production_t - 1 : 0;
        });
        out[c][s] = {
          gain: gains.reduce((a, b) => a + b, 0) / gains.length,
          gain_min: Math.min(...gains),
          worst_ry: mean((r) => r.worst_ry),
          p10_ry: mean((r) => r.p10_ry),
          tail_head_ratio: mean((r) => r.tail_head_ratio),
          kg_per_m3: mean((r) => r.kg_per_m3),
          yield: mean((r) => r.mean_yield_t_ha),
        };
      }
    }
    return out;
  }, [use, cases]);

  const caseLabel = (c: string) => (c === "normal" ? "Full supply" : c.replace("cut", "Supply cut ") + "%");
  const option = useMemo(() => {
    const strat = STRATEGIES.filter(([s]) => agg[cases[0]]?.[s]);
    const pct = metric === "gain";
    return {
      grid: { left: 48, right: 8, top: 12, bottom: 26 },
      xAxis: axis({ type: "category", data: cases.map(caseLabel), axisLabel: { color: COLORS.ink2, fontSize: 11 } }),
      yAxis: axis({ type: "value", splitNumber: 4, axisLabel: { color: COLORS.ink3, fontSize: 10, formatter: (v: number) => (pct ? `${(v * 100).toFixed(0)}%` : v.toFixed(2)) } }),
      tooltip: { trigger: "axis", axisPointer: { type: "shadow" }, valueFormatter: (v: number) => (pct ? fmt.signedPct(v) : v.toFixed(3)) },
      series: strat.map(([s, name, color]) => ({
        name,
        type: "bar",
        barGap: "6%",
        barCategoryGap: "26%",
        data: cases.map((c) => agg[c]?.[s]?.[metric] ?? null),
        itemStyle: { color },
      })),
    };
  }, [agg, cases, metric]);

  const fair = agg[cases[0]]?.aabflow_a08;
  return (
    <Section
      id="backtest"
      title="Backtest against past seasons"
      note={`The same fields and the same canal water in ${seasons.length} past seasons (${seasons[0]} to ${seasons[seasons.length - 1]}), shared six ways. Every allocation is scored by running AquaCrop on that season's real weather, not by the yield model.`}
    >
      {fair && (
        <div className="grid grid-cols-4 gap-6 pb-5 mb-5 border-b border-line">
          <Figure size="hero" label="Fair share against warabandi, full supply" value={fmt.signedPct(fair.gain)} tone={fair.gain >= 0 ? "good" : "warn"} sub={`worst season ${fmt.signedPct(fair.gain_min)}`} />
          <Figure size="hero" label="Worst field, fair share" value={fmt.pct(fair.worst_ry)} sub={`warabandi ${fmt.pct(agg[cases[0]]?.warabandi?.worst_ry)}`} />
          <Figure size="hero" label="Tail over head yield" value={fmt.n2(fair.tail_head_ratio)} sub={`warabandi ${fmt.n2(agg[cases[0]]?.warabandi?.tail_head_ratio)}`} />
          <Figure size="hero" label="Grain per m³ of water" value={`${fmt.n2(fair.kg_per_m3)} kg`} sub={`warabandi ${fmt.n2(agg[cases[0]]?.warabandi?.kg_per_m3)} kg`} />
        </div>
      )}
      <div className="flex flex-wrap items-center gap-3 mb-4">
        <Segmented
          label="Measure"
          value={metric}
          onChange={setMetric}
          options={[
            { value: "gain", label: "Production" },
            { value: "worst_ry", label: "Worst field" },
            { value: "tail_head_ratio", label: "Tail against head" },
            { value: "kg_per_m3", label: "Water productivity" },
          ]}
        />
        <Segmented
          label="Seasons"
          value={subset}
          onChange={setSubset}
          options={[
            { value: "all", label: "All seasons" },
            { value: "unseen", label: "Only seasons the model never saw" },
          ]}
        />
      </div>
      <div className="grid grid-cols-[1fr_220px] gap-8">
        <Chart option={option} height={260} />
        <ul className="grid content-start gap-2 pt-2">
          {STRATEGIES.filter(([s]) => agg[cases[0]]?.[s]).map(([s, name, color]) => (
            <li key={s} className="flex items-center gap-2 text-ui text-ink-2">
              <Swatch color={color} />
              {name}
            </li>
          ))}
          <li className="text-meta text-ink-3 mt-2">
            {metric === "gain"
              ? "Wheat production against warabandi in the same season."
              : metric === "worst_ry"
                ? "Lowest relative yield of any field: predicted over unlimited-water yield."
                : metric === "tail_head_ratio"
                  ? "Mean yield of tail fields over head fields. 1 means no tail-end penalty."
                  : "Grain produced per cubic metre released at the outlets."}
          </li>
        </ul>
      </div>
      <table className="tbl mt-6 -mx-6" style={{ width: "calc(100% + 48px)" }}>
        <thead>
          <tr>
            <th>Supply</th>
            <th>Strategy</th>
            <th className="r">Yield t/ha</th>
            <th className="r">vs warabandi</th>
            <th className="r">Worst season</th>
            <th className="r">Worst field</th>
            <th className="r">Bottom 10%</th>
            <th className="r">Tail / head</th>
            <th className="r">kg/m³</th>
          </tr>
        </thead>
        <tbody>
          {cases.flatMap((c) =>
            STRATEGIES.filter(([s]) => agg[c]?.[s]).map(([s], i) => {
              const v = agg[c][s];
              const base = s === "warabandi";
              return (
                <tr key={c + s} className={s === "aabflow_a08" ? "em" : ""}>
                  <td className="text-ink-3">{i === 0 ? caseLabel(c) : ""}</td>
                  <td>{SNAME[s]}</td>
                  <td className="r">{fmt.n2(v.yield)}</td>
                  <td className={`r ${base ? "text-ink-3" : v.gain >= 0 ? "text-good" : "text-warn"}`}>{base ? "–" : fmt.signedPct(v.gain)}</td>
                  <td className="r text-ink-3">{base ? "–" : fmt.signedPct(v.gain_min)}</td>
                  <td className="r">{fmt.pct(v.worst_ry)}</td>
                  <td className="r">{fmt.pct(v.p10_ry)}</td>
                  <td className="r">{fmt.n2(v.tail_head_ratio)}</td>
                  <td className="r">{fmt.n2(v.kg_per_m3)}</td>
                </tr>
              );
            }),
          )}
        </tbody>
      </table>
    </Section>
  );
}

function Fields({ e }: { e: Results["fields_eval"] }) {
  const c = e?.consistency;
  const a = e?.accuracy;
  return (
    <Section
      id="fields"
      n={1}
      title="Field boundaries"
      note={`Delineate Anything ran on ${c ? c.scenes.length : "all the"} Sentinel-2 scenes, true and false colour on eight dates. Outlines that agree across dates were fused into one field, then squared to the killa grid where the shape allows.`}
    >
      {e && c ? (
        <div className="grid grid-cols-[repeat(3,minmax(0,1fr))_1.4fr] gap-6">
          <Figure size="hero" label="Fields" value={fmt.int(e.n_fields)} />
          <Figure size="hero" label={`Found again in half the scenes or more`} value={fmt.pct(c.fields_matched_in_half_or_more)} sub={`IoU of at least ${c.match_iou}`} />
          <Figure size="hero" label="Median best overlap per scene" value={fmt.n2(c.median_best_iou)} sub="intersection over union" />
          <div className="text-ui text-ink-2">
            <p>Agreement across dates shows the outlines are stable. It is not accuracy.</p>
            {a ? (
              <div className="mt-3">
                <KV
                  rows={[
                    ["Hand-labelled fields", fmt.int(a.n_labels)],
                    ["Precision at IoU 0.5", fmt.pct(a.precision, 1)],
                    ["Recall at IoU 0.5", fmt.pct(a.recall, 1)],
                    ["Median IoU of matches", fmt.n3(a.median_iou)],
                    ["Median area error", fmt.pct(a.median_area_error, 1)],
                  ]}
                />
              </div>
            ) : (
              <p className="text-ink-3 mt-2">
                Accuracy is not measured: there are no hand-labelled boundaries yet. Add them as <Cmd>data/labels/fields_labels.gpkg</Cmd> and run <Cmd>aab fields evaluate</Cmd>.
              </p>
            )}
          </div>
        </div>
      ) : (
        <p className="text-ui text-ink-3">
          Not evaluated yet. Run <Cmd>aab fields evaluate</Cmd>.
        </p>
      )}
    </Section>
  );
}

function Calibration({ c }: { c: NonNullable<Results["calibration"]> }) {
  const option = useMemo(
    () => ({
      grid: { left: 40, right: 12, top: 16, bottom: 26 },
      xAxis: axis({ type: "category", data: c.seasons.map((s) => `${s.season}–${String(s.season + 1).slice(2)}`) }),
      yAxis: axis({ type: "value", name: "t/ha", splitNumber: 3, min: (v: { min: number }) => Math.floor(v.min * 5 - 1) / 5, nameGap: 8, nameLocation: "end" }),
      tooltip: { trigger: "axis", valueFormatter: (v: number) => `${v.toFixed(2)} t/ha` },
      series: [
        { name: "Reported", type: "line", data: c.seasons.map((s) => s.observed_t_ha), lineStyle: { color: COLORS.ink, width: 2 }, itemStyle: { color: COLORS.ink }, symbolSize: 8, symbol: "circle" },
        { name: "AquaCrop, calibrated", type: "line", data: c.seasons.map((s) => s.calibrated_t_ha), lineStyle: { color: COLORS.accent, width: 2 }, itemStyle: { color: COLORS.accent }, symbolSize: 8, symbol: "rect" },
      ],
    }),
    [c],
  );
  return (
    <Section
      id="calibration"
      n={2}
      title="Crop model"
      note={`AquaCrop's wheat model was fitted to ${c.district} district yields reported by the Punjab Crop Reporting Service. The last seasons were held out of the fit.`}
    >
      <div className="grid grid-cols-[1fr_300px] gap-8">
        <div>
          <div className="flex gap-5 mb-1 text-ui text-ink-2">
            <span className="flex items-center gap-1.5">
              <span className="w-2.5 h-2.5 rounded-full bg-ink" />
              Reported yield
            </span>
            <span className="flex items-center gap-1.5">
              <Swatch color={COLORS.accent} />
              AquaCrop, calibrated
            </span>
          </div>
          <Chart option={option} height={220} />
        </div>
        <div>
          <H3>Fit</H3>
          <KV
            rows={[
              ["Error on fitted seasons", `${fmt.n3(c.fit.mae_t_ha)} t/ha`],
              ["Error on held-out seasons", `${fmt.n3(c.test.mae_t_ha)} t/ha`],
              ["Bias on held-out seasons", `${fmt.signed(c.test.bias_t_ha, 3)} t/ha`],
              ["Default parameters, held-out error", `${fmt.n2(c.default_test.mae_t_ha)} t/ha`],
            ]}
          />
          <div className="mt-5">
            <H3>Fitted parameters</H3>
            <KV rows={Object.entries(c.parameters).map(([k, v]) => [k, fmt.n3(v)])} />
          </div>
        </div>
      </div>
    </Section>
  );
}

function Model({ r }: { r: NonNullable<Results["model"]> }) {
  const sets = [
    ["test_future_seasons", "Future seasons"],
    ["test_unseen_point", "Unseen weather point"],
  ] as const;
  const shap = useMemo(() => {
    const top = Object.entries(r.shap_mean_abs).slice(0, 10).reverse();
    return {
      grid: { left: 118, right: 40, top: 4, bottom: 4 },
      xAxis: axis({ type: "value", show: false }),
      yAxis: axis({ type: "category", data: top.map(([k]) => k.replace(/_/g, " ")), axisLine: { show: false }, axisLabel: { color: COLORS.ink2, fontSize: 11 } }),
      tooltip: { trigger: "axis", axisPointer: { type: "shadow" }, valueFormatter: (v: number) => `${v.toFixed(3)} t/ha` },
      series: [
        {
          type: "bar",
          data: top.map(([, v]) => v),
          barWidth: 12,
          itemStyle: { color: COLORS.accent },
          label: { show: true, position: "right", fontSize: 10, color: COLORS.ink2, formatter: (p: { value: number }) => p.value.toFixed(3) },
        },
      ],
    };
  }, [r]);
  const mono = r.metrics.test_future_seasons?.lightgbm_monotone;
  return (
    <Section
      id="model"
      n={3}
      title="Yield model"
      note={`LightGBM learned the yield AquaCrop gives for a season's weather, soil, sowing date and irrigation schedule, from ${fmt.int(r.data.runs)} simulated seasons (${r.data.seasons[0]} to ${r.data.seasons[1]}, ${r.data.weather_points.length} weather points). It is tested on the last seasons and on ${fmt.title(r.data.holdout_point)}, a weather point it never saw.`}
    >
      <div className="grid grid-cols-4 gap-6 pb-5 mb-5 border-b border-line">
        <Figure size="hero" label="Error on future seasons" value={`${fmt.n2(mono?.mae_t_ha)}`} sub="t/ha, mean absolute" />
        <Figure size="hero" label="Variance explained" value={fmt.n2(mono?.r2)} sub="R², future seasons" />
        <Figure
          size="hero"
          label={<Term tip="Split-conformal interval: built from held-out errors so that it covers the true yield the stated share of the time.">80% interval</Term>}
          value={`±${fmt.n2(r.interval.half_width_t_ha)}`}
          sub={`t/ha, covers ${fmt.pct(r.interval.test_coverage, 1)} on test`}
        />
        <Figure size="hero" label="Training" value={`${fmt.int(r.train_seconds)} s`} sub={`${r.device.toUpperCase()}, ${fmt.int(r.rounds)} rounds`} />
      </div>
      <div className="grid grid-cols-[1.25fr_1fr] gap-8">
        <div>
          <H3>Against simpler models</H3>
          <table className="tbl flush">
            <thead>
              <tr>
                <th>Model</th>
                {sets.map(([k, l]) => (
                  <th key={k} className="r" colSpan={2}>
                    {l}
                  </th>
                ))}
              </tr>
              <tr>
                <th />
                {sets.map(([k]) => (
                  <Fragment key={k}>
                    <th className="r">MAE t/ha</th>
                    <th className="r">R²</th>
                  </Fragment>
                ))}
              </tr>
            </thead>
            <tbody>
              {Object.keys(MODEL_NAMES).map((m) => (
                <tr key={m} className={m === "lightgbm_monotone" ? "em" : ""}>
                  <td>{MODEL_NAMES[m]}</td>
                  {sets.map(([k]) => {
                    const v = r.metrics[k]?.[m];
                    return (
                      <Fragment key={k}>
                        <td className="r">{fmt.n3(v?.mae_t_ha)}</td>
                        <td className="r">{fmt.n3(v?.r2)}</td>
                      </Fragment>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
          <p className="text-meta text-ink-3 mt-2 max-w-[60ch]">
            The monotone model is used for planning: more water never predicts less grain, so the optimiser cannot exploit noise. It gives up a little accuracy for that.
          </p>
        </div>
        <div>
          <H3>What drives the prediction</H3>
          <Chart option={shap} height={260} />
          <p className="text-meta text-ink-3 mt-1">Mean absolute SHAP value, t/ha.</p>
        </div>
      </div>
    </Section>
  );
}

function Options({ g, lambda }: { g: NonNullable<Results["regret"]>; lambda?: Record<string, number> }) {
  return (
    <Section
      id="options"
      n={4}
      title="Choosing options"
      note={`The planner picks one irrigation schedule per field. To check that the model ranks the options the way the crop model does, ${g.cases} held-out cases with ${g.options_per_case} options each were re-run in AquaCrop (${fmt.int(g.aquacrop_runs)} runs).`}
    >
      <div className="grid grid-cols-[repeat(3,minmax(0,1fr))_1.6fr] gap-6">
        <Figure size="hero" label="Future seasons" value={fmt.n2(g.spearman_future_seasons)} sub="rank agreement, Spearman" />
        <Figure size="hero" label="Unseen weather point" value={fmt.n2(g.spearman_unseen_point)} sub="rank agreement, Spearman" />
        <Figure size="hero" label="All held-out cases" value={fmt.n2(g.spearman_mean)} sub="rank agreement, Spearman" />
        <div>
          <H3>Yield lost by trusting the model</H3>
          <table className="tbl flush">
            <thead>
              <tr>
                <th>Turns allowed</th>
                <th className="r">Mean</th>
                <th className="r">90th pct</th>
                <th className="r">Share of best</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(g.regret).map(([b, v]) => (
                <tr key={b}>
                  <td>up to {b}</td>
                  <td className="r">{fmt.n3(v.mean_t_ha)} t/ha</td>
                  <td className="r">{fmt.n3(v.p90_t_ha)} t/ha</td>
                  <td className="r">{fmt.pct(v.mean_share_of_best, 1)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      {lambda && (
        <div className="mt-6 pt-5 border-t border-line max-w-[480px]">
          <H3>
            <Term tip="Jensen's multiplicative model weights water stress by crop stage. A larger λ means stress in that stage costs more yield.">Stage sensitivity, Jensen λ</Term>
          </H3>
          <KV rows={Object.entries(lambda).map(([k, v]) => [k, fmt.n3(v)])} />
        </div>
      )}
    </Section>
  );
}

function Assumptions({ m }: { m: Meta }) {
  return (
    <Section
      id="assumptions"
      title="Assumptions"
      note="Values the planner takes as given. They are set in params.yaml; the ones marked assumed are not measured for this canal."
    >
      <div className="grid grid-cols-2 gap-10">
        <KV
          rows={[
            ["Canal water allowance (assumed)", `${m.planner.water_allowance_l_s_ha} L/s per ha`],
            ["Seepage along a watercourse (assumed)", `${fmt.pct(m.planner.loss_per_km)} per km`],
            ["Depth of one water turn", `${m.planner.depth_mm} mm`],
            ["Annual canal closure (assumed)", `${fmt.date(`2000-${m.planner.closure[0]}`)} to ${fmt.date(`2001-${m.planner.closure[1]}`)}`],
          ]}
        />
        <p className="text-ui text-ink-2 max-w-[60ch]">
          Field boundaries come from Delineate Anything on eight Sentinel-2 dates. Wheat and sowing dates come from each field's NDVI through the season. Watercourses follow
          OpenStreetMap where it maps them; elsewhere commands are estimated from the canal network, so turn orders there are approximate.
        </p>
      </div>
    </Section>
  );
}

export function ResultsView(props: { meta?: Meta | null } = {}) {
  const [r, setR] = useState<Results | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [active, setActive] = useState<string>("backtest");
  const scroller = useRef<HTMLDivElement>(null);
  useEffect(() => {
    let live = true;
    api.results().then(
      (res) => live && setR(res),
      (e) => live && setErr(String(e)),
    );
    return () => {
      live = false;
    };
  }, []);
  useEffect(() => {
    const root = scroller.current;
    if (!r || !root) return;
    const io = new IntersectionObserver(
      (es) => {
        const vis = es.filter((e) => e.isIntersecting).sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top);
        if (vis[0]) setActive(vis[0].target.id);
      },
      { root, rootMargin: "0px 0px -60% 0px" },
    );
    SECTIONS.forEach(([id]) => {
      const el = document.getElementById(id);
      if (el) io.observe(el);
    });
    return () => io.disconnect();
  }, [r]);
  if (err) return <Empty>{err}</Empty>;
  if (!r) return <Empty>Loading results</Empty>;
  const have: Record<string, boolean> = {
    backtest: !!r.backtest_seasons,
    fields: true,
    calibration: !!r.calibration,
    model: !!r.model,
    options: !!r.regret,
    assumptions: !!props.meta,
  };
  return (
    <div ref={scroller} className="h-full overflow-auto">
      <div className="max-w-[1280px] mx-auto px-8 py-8 grid grid-cols-[200px_minmax(0,1fr)] gap-10">
        <nav aria-label="Sections" className="sticky top-8 self-start">
          <h1 className="text-sub font-[650] tracking-[-0.01em]">How well it works</h1>
          <p className="text-ui text-ink-2 mt-1">Every number here comes from a run of the pipeline, on data the models did not train on.</p>
          <ol className="mt-6 border-l border-line-strong">
            {SECTIONS.map(([id, label, n]) => (
              <li key={id}>
                <a
                  href={`#${id}`}
                  aria-current={active === id ? "location" : undefined}
                  onClick={(e) => {
                    e.preventDefault();
                    document.getElementById(id)?.scrollIntoView({ behavior: "smooth" });
                    setActive(id);
                  }}
                  className={`flex gap-2 -ml-px pl-3 py-1.5 border-l-2 text-ui hover:text-ink ${active === id ? "border-ink text-ink font-[600]" : `border-transparent ${have[id] ? "text-ink-2" : "text-ink-3"}`}`}
                >
                  <span className="fig w-3 text-ink-3">{n ?? ""}</span>
                  {label}
                </a>
              </li>
            ))}
          </ol>
        </nav>
        <div className="grid gap-6 min-w-0">
          {r.backtest_seasons ? (
            <Backtest rows={r.backtest_seasons} />
          ) : (
            <Section id="backtest" title="Backtest against past seasons" note="Not run yet.">
              <p className="text-ui text-ink-3">
                Run <Cmd>aab plan backtest</Cmd> after planning the season.
              </p>
            </Section>
          )}
          <Fields e={r.fields_eval} />
          {r.calibration && <Calibration c={r.calibration} />}
          {r.model && <Model r={r.model} />}
          {r.regret && <Options g={r.regret} lambda={r.model?.jensen.lambda} />}
          {props.meta && <Assumptions m={props.meta} />}
        </div>
      </div>
    </div>
  );
}
