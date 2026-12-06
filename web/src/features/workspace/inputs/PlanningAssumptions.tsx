import { useState } from "react";
import { ChevronRight } from "lucide-react";
import type { ScenarioDraft } from "@/app/store";
import type { InterventionInstance, SupplyProfile } from "@/lib/api/types";
import { titleCase } from "@/lib/formatting";
import { Select, Switch } from "@/components/ui/primitives";
import { TermHint } from "@/components/ui/Term";
import { cn } from "@/lib/cn";
import type { DraftPatch } from "./shared";
import { WorksPicker } from "./WorksPicker";

/** Supply pattern, pumping, objective and specific works, folded away by default. */
export function PlanningAssumptions({
  draft,
  patch,
  supply,
  supplyIds,
  interventions,
  interventionsLoading,
}: {
  draft: ScenarioDraft;
  patch: DraftPatch;
  supply: SupplyProfile[];
  supplyIds: string[];
  interventions: InterventionInstance[];
  interventionsLoading: boolean;
}) {
  const [open, setOpen] = useState(false);
  return (
    <div className="rounded-[14px] ring-1 ring-inset ring-ink/[0.08]">
      <button
        type="button"
        className="flex w-full items-center justify-between px-3.5 py-3 text-left text-[13px] font-semibold text-ink"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
      >
        <span>
          Planning assumptions
          <span className="block text-[11.5px] font-normal text-ink-tertiary">Supply pattern, pumping, objective, specific works</span>
        </span>
        <ChevronRight size={15} className={cn("shrink-0 transition-transform duration-150", open && "rotate-90")} aria-hidden />
      </button>
      {open ? (
        <div className="flex animate-rise flex-col gap-4 border-t border-border px-3.5 py-3.5">
          <Select label="Canal supply pattern" help={<TermHint id="supply" />} value={draft.supply_profile_id} onChange={(e) => patch({ supply_profile_id: e.target.value })}>
            {supplyIds.length ? null : <option value={draft.supply_profile_id}>{draft.supply_profile_id}</option>}
            {supplyIds.map((id) => (
              <option key={id} value={id}>
                {supply.find((p) => p.supply_profile_id === id)?.label ?? titleCase(id)}
              </option>
            ))}
          </Select>
          <Switch
            label="Allow pumping from existing wells"
            description="Limited by each pump's seasonal cap and the running-cost budget"
            checked={draft.permit_groundwater}
            onChange={(v) => patch({ permit_groundwater: v })}
          />
          <Select label="Aim for" value={draft.objective} onChange={(e) => patch({ objective: e.target.value as ScenarioDraft["objective"] })} hint="Contribution needs a dated crop price and all variable costs.">
            <option value="production_kg">Most crop harvested (kg)</option>
            <option value="irrigation_contribution_pkr">Most irrigation contribution (PKR)</option>
          </Select>
          <WorksPicker
            items={interventions}
            loading={interventionsLoading}
            forced={draft.forced_instance_ids}
            excluded={draft.excluded_instance_ids}
            onChange={(forced, excluded) => patch({ forced_instance_ids: forced, excluded_instance_ids: excluded })}
          />
        </div>
      ) : null}
    </div>
  );
}
