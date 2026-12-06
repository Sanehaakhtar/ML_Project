import { AlertTriangle, Scale } from "lucide-react";
import type { ScenarioDraft } from "@/app/store";
import { formatPercent } from "@/lib/formatting";
import { fractionToPercent, percentToFraction } from "@/lib/units";
import { GROUP_LABEL } from "@/lib/glossary";
import { Segmented, SliderField, Switch } from "@/components/ui/primitives";
import { TermHint } from "@/components/ui/Term";
import { Group, type DraftPatch } from "./shared";

export function FairShareField({
  draft,
  patch,
  maxAttainable,
  dirty,
}: {
  draft: ScenarioDraft;
  patch: DraftPatch;
  maxAttainable: Record<string, number | null> | undefined;
  dirty: boolean;
}) {
  return (
    <Group icon={<Scale size={14} />} title="Who must be protected?" tour="settings-fair">
      <Switch
        label="Guarantee a fair share to a group of fields"
        description="Tail-end fields lose most water on the way. A guarantee protects them even if total harvest drops."
        checked={draft.minimum_service_ratio !== null}
        onChange={(on) => patch(on ? { minimum_service_ratio: 0.5, service_group: "tail" } : { minimum_service_ratio: null, service_group: null })}
      />
      {draft.minimum_service_ratio !== null ? (
        <>
          <Segmented
            label="Protected group"
            size="sm"
            value={draft.service_group ?? "all"}
            onChange={(v) => patch({ service_group: v })}
            options={(["tail", "middle", "head", "all"] as const).map((g) => ({ value: g, label: GROUP_LABEL[g] }))}
          />
          <SliderField
            label="Minimum fair share"
            help={<TermHint id="service" />}
            unit="%"
            value={fractionToPercent(draft.minimum_service_ratio)}
            onChange={(v) => patch({ minimum_service_ratio: percentToFraction(v) })}
            min={0}
            max={100}
            step={1}
            format={(v) => String(Math.round(v))}
            parse={(t) => (Number.isFinite(Number(t)) && t.trim() !== "" ? Number(t) : null)}
            inputWidth="w-[78px]"
            warning={serviceWarning(maxAttainable, draft.service_group ?? "all", draft.minimum_service_ratio, dirty)}
            hint="The highest reachable share for each group appears once these settings are checked."
          />
        </>
      ) : null}
    </Group>
  );
}

function serviceWarning(max: Record<string, number | null> | undefined, group: string, floor: number, dirty: boolean) {
  if (!max || dirty) return null;
  const vals = Object.values(max).filter((v): v is number => typeof v === "number");
  const m = typeof max[group] === "number" ? max[group] : group === "all" && vals.length ? Math.min(...vals) : null;
  if (typeof m !== "number" || floor <= m) return null;
  return (
    <span className="inline-flex items-start gap-1">
      <AlertTriangle size={12} className="mt-0.5 shrink-0" aria-hidden />
      {formatPercent(floor)} is more than the {GROUP_LABEL[group]?.toLowerCase() ?? group} fields can reach ({formatPercent(m)}) with this water and these repairs. No plan will fit; lower it or add repairs.
    </span>
  );
}
