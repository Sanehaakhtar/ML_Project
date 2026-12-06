import { Sprout } from "lucide-react";
import type { ScenarioDraft } from "@/app/store";
import type { Season } from "@/lib/api/types";
import { formatDate, titleCase } from "@/lib/formatting";
import { PLANNING_MODE_LABEL } from "@/lib/glossary";
import { Segmented, Select } from "@/components/ui/primitives";
import { defaultDecisionAt } from "../useScenario";
import { Group, type DraftPatch } from "./shared";

export function SeasonField({ draft, patch, seasons }: { draft: ScenarioDraft; patch: DraftPatch; seasons: Season[] }) {
  const season = seasons.find((x) => x.season_id === draft.season_id);
  return (
    <Group icon={<Sprout size={14} />} title="Which season?" tour="settings-season">
      <Select
        label="Crop and season"
        value={draft.season_id}
        onChange={(e) => {
          const ns = seasons.find((x) => x.season_id === e.target.value);
          if (!ns) return;
          patch({
            season_id: ns.season_id,
            planning_mode: (ns.planning_modes[0] as ScenarioDraft["planning_mode"]) ?? draft.planning_mode,
            decision_at: defaultDecisionAt(ns),
            weather_scenario_ids: [],
          });
        }}
      >
        {seasons.map((x) => (
          <option key={x.season_id} value={x.season_id}>
            {titleCase(x.crop)} · {(x.label ?? x.season_id).replace(/\s*\(.*\)$/, "")}
            {x.library_ready === false ? " (not ready)" : ""}
          </option>
        ))}
      </Select>
      {season ? (
        <div className="border-l-2 border-water/30 pl-3">
          <div className="text-[12.5px] font-semibold text-ink">{PLANNING_MODE_LABEL[draft.planning_mode]?.plain ?? titleCase(draft.planning_mode)}</div>
          <div className="text-[12px] leading-snug text-ink-secondary">{PLANNING_MODE_LABEL[draft.planning_mode]?.hint}</div>
          {season.planning_modes.length > 1 ? (
            <Segmented
              label="Planning mode"
              size="sm"
              className="mt-2"
              value={draft.planning_mode}
              onChange={(v) => patch({ planning_mode: v })}
              options={(season.planning_modes as ScenarioDraft["planning_mode"][]).map((m) => ({
                value: m,
                label: m === "historical_replay" ? "Past" : m === "season_response" ? "Coming" : "New works",
                title: PLANNING_MODE_LABEL[m]?.plain ?? titleCase(m),
              }))}
            />
          ) : null}
          <div className="num mt-1.5 text-[11.5px] text-ink-tertiary">
            {formatDate(season.start)} – {formatDate(season.end)} · deciding on {formatDate(draft.decision_at.slice(0, 10))}
          </div>
        </div>
      ) : null}
    </Group>
  );
}
