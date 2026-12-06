import { CloudSun } from "lucide-react";
import type { ScenarioDraft } from "@/app/store";
import type { WeatherScenario } from "@/lib/api/types";
import { titleCase } from "@/lib/formatting";
import { fractionToPercent, percentToFraction } from "@/lib/units";
import { Select, SliderField } from "@/components/ui/primitives";
import { TermHint } from "@/components/ui/Term";
import { Skeleton } from "@/components/status";
import { Group, type DraftPatch } from "./shared";

export function WaterFields({ draft, patch, weather, weatherLoading }: { draft: ScenarioDraft; patch: DraftPatch; weather: WeatherScenario[]; weatherLoading: boolean }) {
  return (
    <Group icon={<CloudSun size={14} />} title="How much water?" tour="settings-water">
      <SliderField
        label="Canal water cut"
        help={<TermHint id="shortage" />}
        unit="%"
        value={fractionToPercent(draft.uniform_reduction_fraction)}
        onChange={(v) => patch({ uniform_reduction_fraction: percentToFraction(v) })}
        min={0}
        max={60}
        step={1}
        format={(v) => String(Math.round(v * 10) / 10)}
        parse={(t) => (Number.isFinite(Number(t)) && t.trim() !== "" ? Number(t) : null)}
        inputWidth="w-[78px]"
        hint="0% is a normal year; 22% matches this season's projected shortage."
      />
      {weatherLoading ? (
        <Skeleton className="h-10 w-full" />
      ) : weather.length ? (
        <Select
          label="Weather year"
          help={<TermHint id="weather" />}
          value={draft.weather_scenario_ids[0] ?? ""}
          onChange={(e) => patch({ weather_scenario_ids: [e.target.value] })}
          hint="A real past season's weather, used as a scenario (not a forecast)."
        >
          {!draft.weather_scenario_ids.length ? <option value="">Choose…</option> : null}
          {weather.map((w) => (
            <option key={w.weather_scenario_id} value={w.weather_scenario_id}>
              {titleCase(w.label.replace(/\s*analog.*$/i, ""))} · like {w.analog_season_start.slice(0, 4)}
              {w.is_typical ? " (typical)" : ""}
            </option>
          ))}
        </Select>
      ) : (
        <p className="text-[12px] text-warning">No weather scenarios published for this season.</p>
      )}
    </Group>
  );
}
