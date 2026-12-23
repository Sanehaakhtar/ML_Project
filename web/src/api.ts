export interface Overlay {
  date: string;
  kind: "rgb" | "ndvi";
  url: string;
  coordinates: [number, number][];
  clear_fraction?: number;
}

export interface PlanSummaryRow {
  case: string;
  supply: number;
  alpha: number;
  production_t: number;
  warabandi_production_t: number;
  worst_ry: number;
  planned_m3: number;
  capacity_m3: number;
  optimal_share: number;
  max_gap: number;
}

export interface Meta {
  name: string;
  season: { start: string; end: string };
  bbox: [number, number, number, number];
  cases: Record<string, number>;
  alphas: number[];
  fields: number;
  wheat_fields: number;
  area_ha: number;
  wheat_ha: number;
  commands: number;
  commands_mapped: number;
  overlays: Overlay[];
  planner: { water_allowance_l_s_ha: number; loss_per_km: number; depth_mm: number; closure: [string, string] };
  summary: { season: number; plans: PlanSummaryRow[] } | null;
}

export interface PlanField {
  field_id: string;
  type: number;
  option: number;
  turns: number;
  turn_dates: string[];
  pred_yield_t_ha: number;
  pred_lo: number;
  pred_hi: number;
  best_yield_t_ha: number;
  ry: number;
  conveyance: number;
  outlet_m3: number;
  field_mm: number;
  warabandi_pred_yield_t_ha: number;
  warabandi_field_mm: number;
  warabandi_outlet_m3: number;
  area_ha: number;
  command: string;
  position: "head" | "middle" | "tail";
}

export interface PlanCommand {
  command: string;
  status: string;
  gap: number;
  worst_ry: number;
  production_t: number;
  planned_m3: number;
  capacity_m3: number;
}

export interface Plan {
  totals: {
    production_t: number;
    warabandi_production_t: number;
    planned_m3: number;
    capacity_m3: number;
    worst_ry: number;
    fields: number;
  };
  by_position: { position: string; plan_t_ha: number; warabandi_t_ha: number; ha: number }[];
  fields: PlanField[];
  commands: PlanCommand[];
  weekly: { week: number; week_start: string; planned_m3: number; capacity_m3: number }[];
}

export interface Turn {
  command: string;
  week: number;
  field_id: string;
  turn_order: number;
  outlet_m3: number;
  minutes: number;
  area_ha: number;
  position: string;
  start: string;
  end: string;
}

export interface CommandDetail {
  command: {
    id: string;
    layout_source: string;
    n_fields: number;
    area_ha: number;
    wheat_ha: number;
    max_distance_m: number;
    discharge_m3_s: number;
    effective_discharge_m3_s?: number;
  };
  solve: PlanCommand | null;
  weekly: { week: number; week_start: string; planned_m3: number; capacity_m3: number }[];
  turns: Turn[];
}

export interface Replan {
  status: string;
  worst_ry: number;
  production_t: number;
  planned_m3: number;
  capacity_m3: number;
  weekly_m3: number[];
  capacity_weekly_m3: number[];
  fields: { field_id: string; turns: number; pred_yield_t_ha: number; ry: number }[];
}

export interface FieldDetail {
  field: Record<string, string | number | boolean | null> & { field_id: string };
  ndvi_obs: { date: string; ndvi: number }[];
  ndvi_curve: { date: string; ndvi: number }[];
  plans: Record<string, Partial<PlanField>>;
  /** Per supply case: the same field under warabandi. */
  warabandi: Record<string, { pred_yield_t_ha: number; field_mm: number; outlet_m3: number }>;
}

export type Metric = {
  n: number;
  mae_t_ha: number;
  nmae: number;
  rmse_t_ha: number;
  bias_t_ha: number;
  r2: number;
  spearman: number;
};

export interface Results {
  model: {
    metrics: Record<string, Record<string, Metric>>;
    interval: { target_coverage: number; half_width_t_ha: number; test_coverage: number };
    shap_mean_abs: Record<string, number>;
    data: { runs: number; seasons: [number, number]; weather_points: string[]; holdout_point: string; yield_mean_t_ha: number };
    jensen: { cap: number; lambda: Record<string, number> };
    device: string;
    train_seconds: number;
    rounds: number;
  } | null;
  backtest: Record<string, unknown> | null;
  backtest_seasons:
    | {
        season: number;
        case: string;
        strategy: string;
        production_t: number;
        mean_yield_t_ha: number;
        worst_ry: number;
        p10_ry: number;
        tail_head_ratio: number;
        outlet_m3: number;
        kg_per_m3: number;
        model_unseen: boolean;
      }[]
    | null;
  calibration: {
    parameters: Record<string, number>;
    district: string;
    fit: { mae_t_ha: number; bias_t_ha: number };
    test: { mae_t_ha: number; bias_t_ha: number };
    default_test: { mae_t_ha: number; bias_t_ha: number };
    seasons: { season: number; observed_t_ha: number; default_t_ha: number; calibrated_t_ha: number }[];
  } | null;
  fields_eval: {
    n_fields: number;
    consistency: {
      scenes: string[];
      match_iou: number;
      median_best_iou: number;
      median_share_of_scenes_matched: number;
      fields_matched_in_half_or_more: number;
    };
    accuracy: {
      n_labels: number;
      precision: number;
      recall: number;
      median_iou: number | null;
      median_area_error: number | null;
    } | null;
    accuracy_note?: string;
  } | null;
  regret: {
    cases: number;
    options_per_case: number;
    aquacrop_runs: number;
    spearman_mean: number;
    spearman_unseen_point: number;
    spearman_future_seasons: number;
    regret: Record<string, { mean_t_ha: number; p90_t_ha: number; mean_share_of_best: number }>;
  } | null;
}

/** Fetch JSON; on an error status, throw with the server's `detail` message when it sends one. */
export async function get<T>(url: string, signal?: AbortSignal): Promise<T> {
  const r = await fetch(url, { signal });
  if (!r.ok) {
    const detail = await r
      .json()
      .then((b: { detail?: string }) => b.detail)
      .catch(() => undefined);
    throw new Error(detail ?? `${r.status} ${url}`);
  }
  return r.json() as Promise<T>;
}

async function send<T>(method: string, url: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  const r = await fetch(url, {
    method,
    signal,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!r.ok) {
    const detail = await r
      .json()
      .then((b: { detail?: string }) => b.detail)
      .catch(() => undefined);
    throw new Error(detail ?? `${r.status} ${url}`);
  }
  return r.json() as Promise<T>;
}

// ---------------------------------------------------------------- workspace: areas, previews, runs

export type Region =
  | { kind: "all" }
  | { kind: "canal"; canal: string; buffer_m: number }
  | { kind: "polygon"; coordinates: [number, number][] };

export interface WaterSettings {
  water_allowance_l_s_ha: number;
  loss_per_km: number;
  depth_mm: number;
  application_efficiency: number;
  initial_moisture_pct: number;
}
export interface WheatRules {
  nov_max: number;
  peak_min: number;
  end_max: number;
}
export interface LayoutRules {
  command_ha: number;
  ditch_assign_m: number;
  min_command_ha: number;
}
export type Effort = "quick" | "standard" | "thorough";

export interface Limits {
  ranges: Record<string, [number, number]>;
  defaults: { supply: number; alpha: number; effort: Effort; closure: [string, string]; water: WaterSettings; wheat: WheatRules; layout: LayoutRules };
  effort: Record<Effort, string>;
  season: { start: string; end: string };
}

export interface Canal {
  key: string;
  name: string;
  /** The name as OpenStreetMap has it, when it differs. */
  osm_name: string | null;
  ways: number;
  length_km: number;
  fields_1500m: number;
  wheat_ha_1500m: number;
  band_km2: number;
  geometry: GeoJSON.Geometry;
}
export interface Canals {
  canals: Canal[];
  counts: Record<string, number>;
  network: boolean;
}

export interface AreaPreview {
  fields: number;
  area_ha: number;
  wheat_fields: number;
  wheat_ha: number;
  planned_wheat: number;
  watercourses: number;
  outline: GeoJSON.FeatureCollection | null;
  field_ids: string[];
}

export interface WheatPreview {
  fields: number;
  wheat_fields: number;
  wheat_ha: number;
  with_sowing_date: number;
  sowing_median: string | null;
  sowing_p10: string | null;
  sowing_p90: string | null;
  added: number;
  removed: number;
  wheat: string[];
  sowing: Record<string, string>;
}

export interface LayoutCommand {
  command: string;
  layout_source: string;
  n_fields: number;
  area_ha: number;
  wheat_ha: number;
  max_distance_m: number;
  discharge_l_s: number;
  outlet_lon: number;
  outlet_lat: number;
}
export interface LayoutPreview {
  commands: LayoutCommand[];
  assign: Record<string, string>;
  position: Record<string, string>;
  outlines: GeoJSON.FeatureCollection;
}

export interface Scenario {
  name: string;
  kind?: "plan" | "sweep";
  region: Region;
  supply: number;
  alpha: number;
  water: Partial<WaterSettings>;
  wheat: Partial<WheatRules>;
  layout: Partial<LayoutRules>;
  effort: Effort;
  closure: [string, string] | null;
  sweep?: { vary: "supply" | "alpha"; values: number[] } | null;
}

export interface RunSummary {
  supply: number;
  alpha: number;
  fields: number;
  wheat_ha: number;
  production_t: number;
  warabandi_production_t: number;
  gain: number | null;
  worst_ry: number;
  p10_ry: number;
  tail_head_ratio: number | null;
  planned_m3: number;
  capacity_m3: number;
  optimal_share: number;
  max_gap: number;
  commands: number;
}
export interface SweepSummary {
  vary: "supply" | "alpha";
  points: RunSummary[];
}
export type RunState = "queued" | "running" | "done" | "failed" | "cancelled";
export interface RunEntry {
  id: string;
  config: Scenario & { builtin?: boolean; created?: number; fields_in_area?: number };
  status: { state: RunState; message?: string; progress?: number; elapsed_s?: number; started?: number; finished?: number };
  summary: RunSummary | SweepSummary | null;
}

export interface RunField {
  layout: Record<string, string | number | boolean | null>;
  plan: Partial<PlanField> | null;
  warabandi: { pred_yield_t_ha: number; field_mm: number; outlet_m3: number } | null;
}

export interface FieldResponse {
  field_id: string;
  sowing: string;
  half_width: number;
  by_turns: { turns: number; yield_t_ha: number; ry: number; dates: string[] }[];
}

export const isSweep = (s: RunEntry["summary"]): s is SweepSummary => !!s && "points" in s;

export const api = {
  limits: () => get<Limits>("/api/limits"),
  canals: () => get<Canals>("/api/canals"),
  network: () => get<GeoJSON.FeatureCollection>("/api/network"),
  areaPreview: (region: Region) => send<AreaPreview>("POST", "/api/areas/preview", { region }),
  wheatPreview: (region: Region, rules: Partial<WheatRules>) => send<WheatPreview>("POST", "/api/wheat/preview", { region, rules }),
  layoutPreview: (region: Region, rules: Partial<LayoutRules>) => send<LayoutPreview>("POST", "/api/layout/preview", { region, rules }),
  runs: () => get<RunEntry[]>("/api/runs"),
  run: (id: string) => get<RunEntry>(`/api/runs/${id}`),
  startRun: (s: Scenario) => send<RunEntry>("POST", "/api/runs", s),
  deleteRun: (id: string) => send<{ id: string; state: string }>("DELETE", `/api/runs/${id}`),
  runLog: (id: string) => get<{ lines: string[]; error: string | null }>(`/api/runs/${id}/log`),
  runPlan: (id: string) => get<Plan>(`/api/runs/${id}/plan`),
  runOutlines: (id: string) => get<GeoJSON.FeatureCollection>(`/api/runs/${id}/commands.geojson`),
  runLayout: (id: string) => get<{ position: Record<string, string>; commands: number }>(`/api/runs/${id}/layout`),
  runCommand: (id: string, c: string) => get<CommandDetail>(`/api/runs/${id}/commands/${c}`),
  runField: (id: string, f: string) => get<RunField>(`/api/runs/${id}/fields/${f}`),
  response: (f: string) => get<FieldResponse>(`/api/fields/${f}/response`),

  meta: () => get<Meta>("/api/meta"),
  field: (id: string, ndviOnly = false, signal?: AbortSignal) => get<FieldDetail>(`/api/fields/${id}${ndviOnly ? "?ndvi_only=true" : ""}`, signal),
  results: (signal?: AbortSignal) => get<Results>("/api/results", signal),
  replan: async (id: string, supply: number, alpha: number): Promise<Replan> => {
    const r = await fetch(`/api/commands/${id}/replan`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ supply, alpha }),
    });
    if (!r.ok) throw new Error(`${r.status} replan`);
    return r.json();
  },
};
