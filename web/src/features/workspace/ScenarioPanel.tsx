/**
 * Plan settings (PRD §4.2 default view): season, water, money and fairness as plain
 * questions; everything else behind "Planning assumptions". Editing creates a draft;
 * "Find the best plan" creates an immutable revision and solves B0, B1 and P on it.
 * Each group of fields lives in `./inputs`.
 */
import { useMemo } from "react";
import { AlertTriangle, PanelLeftClose } from "lucide-react";
import { useScenario } from "./useScenario";
import { useRevision } from "@/lib/api/queries";
import { IconButton } from "@/components/ui/Button";
import { Chip, StatePanel, Skeleton } from "@/components/status";
import { cn } from "@/lib/cn";
import { CATEGORY_META } from "./categories";
import { BudgetFields } from "./inputs/BudgetFields";
import { FairShareField } from "./inputs/FairShareField";
import { PlanningAssumptions } from "./inputs/PlanningAssumptions";
import { RunBar } from "./inputs/RunBar";
import { SeasonField } from "./inputs/SeasonField";
import { WaterFields } from "./inputs/WaterFields";

export { CATEGORY_META };

export function ScenarioPanel({ onCollapse, className }: { onCollapse?: () => void; className?: string }) {
  const s = useScenario();
  const { draft, catalog } = s;
  const revision = useRevision(s.active?.revisionId);
  const seasons = catalog.seasons.data ?? [];
  const supply = catalog.uncertainty.data?.supplyProfiles ?? [];
  const supplyIds = useMemo(() => {
    const ids = new Set(supply.map((p) => p.supply_profile_id));
    for (const st of catalog.uncertainty.data?.sets?.flatMap((x) => x.states) ?? []) ids.add(st.supply_profile_id);
    return [...ids];
  }, [supply, catalog.uncertainty.data]);
  const readiness = revision.data?.readiness ?? undefined;

  return (
    <aside aria-label="Plan settings" className={cn("flex h-full min-h-0 flex-col border-r border-border bg-surface", className)} data-testid="scenario-panel" data-tour="settings">
      <div className="flex h-14 shrink-0 items-center justify-between gap-2 border-b border-border px-5">
        <div className="flex items-center gap-2">
          <h2 className="text-[15px] font-semibold tracking-[-0.01em] text-ink">Plan settings</h2>
          <PhaseChip phase={s.phase} />
        </div>
        {onCollapse ? (
          <IconButton label="Hide plan settings" size="sm" onClick={onCollapse}>
            <PanelLeftClose size={16} />
          </IconButton>
        ) : null}
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-6 py-6">
        {catalog.seasons.error ? (
          <StatePanel compact state="error" error={catalog.seasons.error} title="Season list unavailable">
            The API could not list crop seasons for this pilot. Settings stay disabled until it does.
          </StatePanel>
        ) : !draft ? (
          catalog.seasons.data && !catalog.seasons.data.length ? (
            <StatePanel compact state="empty" title="No crop season configured">
              This pilot version has no published crop season yet, so no plan can be run.
            </StatePanel>
          ) : (
            <div className="flex flex-col gap-4" aria-busy>
              {[0, 1, 2, 3].map((i) => (
                <Skeleton key={i} className="h-16 w-full" />
              ))}
            </div>
          )
        ) : (
          <div className="flex flex-col gap-8 [&>*+*]:border-t [&>*+*]:border-border [&>*+*]:pt-8">
            <SeasonField draft={draft} patch={s.patch} seasons={seasons} />
            <WaterFields draft={draft} patch={s.patch} weather={catalog.weather.data ?? []} weatherLoading={catalog.weather.isLoading} />
            <BudgetFields draft={draft} patch={s.patch} />
            <FairShareField draft={draft} patch={s.patch} maxAttainable={readiness?.max_attainable_service} dirty={s.dirty} />
            <PlanningAssumptions
              draft={draft}
              patch={s.patch}
              supply={supply}
              supplyIds={supplyIds}
              interventions={catalog.interventions.data ?? []}
              interventionsLoading={catalog.interventions.isLoading}
            />
            {readiness && (readiness.blockers?.length || readiness.warnings?.length) ? (
              <div className="flex flex-col gap-1.5 rounded-[14px] bg-warning-soft p-3 text-[12px] text-warning" role="status">
                {[...(readiness.blockers ?? []), ...(readiness.warnings ?? [])].map((b, i) => (
                  <div key={i} className="flex gap-1.5">
                    <AlertTriangle size={13} className="mt-0.5 shrink-0" aria-hidden />
                    <span>{b.detail}</span>
                  </div>
                ))}
              </div>
            ) : null}
          </div>
        )}
      </div>

      <RunBar draft={draft} phase={s.phase} busy={s.busy} onRun={() => void s.run()} onReset={s.reset} />
    </aside>
  );
}

function PhaseChip({ phase }: { phase: string }) {
  const m: Record<string, [string, "neutral" | "warning" | "water" | "vegetation" | "danger"]> = {
    loading: ["Loading", "neutral"],
    unavailable: ["Unavailable", "danger"],
    draft: ["Not run yet", "neutral"],
    dirty: ["Changed", "warning"],
    current: ["Up to date", "vegetation"],
    running: ["Solving", "water"],
  };
  const [t, tone] = m[phase] ?? m.draft;
  return (
    <Chip size="sm" tone={tone}>
      {t}
    </Chip>
  );
}
