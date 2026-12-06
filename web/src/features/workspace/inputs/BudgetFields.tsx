import { Coins } from "lucide-react";
import type { ScenarioDraft } from "@/app/store";
import { formatPKR, formatPKRCompact } from "@/lib/formatting";
import { parsePKR } from "@/lib/units";
import { SliderField } from "@/components/ui/primitives";
import { TermHint } from "@/components/ui/Term";
import { Group, type DraftPatch } from "./shared";

export function BudgetFields({ draft, patch }: { draft: ScenarioDraft; patch: DraftPatch }) {
  return (
    <Group icon={<Coins size={14} />} title="How much money?" tour="settings-money">
      <div data-tour="capital-budget">
        <SliderField
          label="Budget for new works"
          help={<TermHint id="capitalBudget" />}
          value={draft.capital_budget_pkr}
          onChange={(v) => patch({ capital_budget_pkr: Math.floor(v) })}
          min={0}
          max={10_000_000}
          step={50_000}
          format={(v) => formatPKR(v).replace("PKR ", "")}
          parse={parsePKR}
          unit="PKR"
          hint={`${formatPKRCompact(draft.capital_budget_pkr)} one-time · 0 means no new works.`}
        />
      </div>
      <SliderField
        label="Budget for running costs"
        help={<TermHint id="operatingBudget" />}
        value={draft.operating_budget_pkr}
        onChange={(v) => patch({ operating_budget_pkr: Math.floor(v) })}
        min={0}
        max={2_000_000}
        step={10_000}
        format={(v) => formatPKR(v).replace("PKR ", "")}
        parse={parsePKR}
        unit="PKR"
        hint={`${formatPKRCompact(draft.operating_budget_pkr)} this season · pumping and upkeep.`}
      />
    </Group>
  );
}
