/**
 * Plan (Workspace): the watercourse on real imagery with AI-drawn, reviewed field
 * boundaries. Settings on the left, the answer on the right (ResultPanel in the inspector);
 * on phones the answer follows the map.
 */
import { usePilotData } from "@/app/pilotData";
import { useUI } from "@/app/store";
import { journeyFor } from "@/app/journey";
import { MapSlot, MetricSwitcher } from "@/components/map/MapSlot";
import { ReviewFlagChips } from "@/components/status";
import { useShell } from "@/components/layout/AppShell";
import { formatDate } from "@/lib/formatting";
import { HD_IMAGERY_ATTRIBUTION, useHdStatus } from "@/components/map/hdImagery";
import { Term } from "@/components/ui/Term";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/primitives";
import { Button, IconButton } from "@/components/ui/Button";
import { Info, PanelRightOpen } from "lucide-react";
import { useLadderRuns } from "@/features/compare/useLadder";
import { ResultPanel } from "./ResultPanel";

export function WorkspaceScreen() {
  const { sel, pilot, map, fieldIndex } = usePilotData();
  const { mobile, tablet, openInspector } = useShell();
  const inspectorOpen = useUI((st) => st.inspectorOpen);
  const metric = useUI((st) => st.mapMetric);
  const highlight = useUI((st) => st.assistantHighlight);
  const { byKind } = useLadderRuns();
  const baselineRunId = [byKind.get("B0")?.run_id, byKind.get("B1")?.run_id].find((id) => id && id !== sel.runId) ?? null;

  const im = map.data?.imagery[0];
  const showImagery = useUI((s) => s.showImagery);
  const showHd = useUI((s) => s.showHdImagery);
  const hd = useHdStatus();
  const hdOn = hd === "ok" && showImagery && showHd;
  const j = journeyFor("workspace");
  return (
    <div className={`relative flex min-h-0 flex-1 flex-col ${mobile ? "overflow-y-auto" : ""}`} data-testid="workspace">
      <MapSlot
        runId={sel.runId}
        baselineRunId={metric === "change" ? baselineRunId : null}
        className={mobile ? "h-[52vh] shrink-0" : "min-h-0 flex-1"}
        label="Map of the watercourse: fields, canals and works"
        highlightFieldIds={highlight}
        ownMetricSwitcher={!mobile}
      >
        {!mobile ? (
          <div className="@container pointer-events-none absolute inset-x-0 top-3 z-10 flex justify-center pl-3 pr-14 present-hide" data-tour="map-intro">
            <div className="pointer-events-auto flex max-w-full items-center gap-3 rounded-full border border-ink/[0.07] bg-surface py-1.5 pl-2 pr-1.5 shadow-2">
              <span className="num grid h-7 w-7 shrink-0 place-items-center rounded-full bg-water text-[12px] font-semibold text-on-water" aria-hidden>
                {j.step}
              </span>
              <div className="hidden min-w-0 max-w-[280px] leading-tight @[640px]:block">
                <h1 className="display truncate text-[19px] text-ink" title={j.question}>
                  {pilot.data?.pilot?.name ?? sel.pilotId}
                </h1>
                <div className="hidden truncate text-[11.5px] text-ink-tertiary @[820px]:block">{fieldIndex.size || "—"} fields · AI-drawn, person-checked</div>
              </div>
              <span className="hidden h-5 w-px shrink-0 bg-ink/10 @[640px]:block" aria-hidden />
              <div className="flex shrink-0 items-center gap-2" data-tour="map-metric">
                <span className="hidden text-[12px] text-ink-tertiary @[760px]:inline">Colour by</span>
                <MetricSwitcher />
              </div>
              <Popover>
                <PopoverTrigger asChild>
                  <IconButton label="About this map" size="sm" className="shrink-0">
                    <Info size={15} />
                  </IconButton>
                </PopoverTrigger>
                <PopoverContent align="end" className="w-[min(340px,90vw)]">
                  <p className="display text-[20px] text-ink">{j.question}</p>
                  <p className="mt-1.5 text-[12.5px] leading-snug text-ink-secondary">
                    {fieldIndex.size || "—"} fields on real satellite imagery, with <Term id="aiBoundaries">AI-drawn boundaries</Term> checked by a person. Click a field for its water and harvest.
                  </p>
                </PopoverContent>
              </Popover>
              {!tablet && !inspectorOpen ? (
                <Button variant="subtle" size="sm" className="shrink-0" icon={<PanelRightOpen size={14} />} onClick={openInspector} data-testid="open-inspector">
                  Result
                </Button>
              ) : null}
            </div>
          </div>
        ) : null}
        <div className="pointer-events-none absolute bottom-3 right-3 z-10 hidden max-w-[48%] flex-col items-end gap-1 text-right lg:flex present-hide">
          <div className="pointer-events-auto rounded-[10px] bg-surface px-2.5 py-1.5 text-[11px] text-ink-secondary shadow-1">
            {im ? (
              <>
                {hdOn ? <>{HD_IMAGERY_ATTRIBUTION} · analysis: </> : null}
                Sentinel-2 L2A · {formatDate(im.acquiredAt)} · {im.resolutionM ?? 10} m{hdOn ? "" : " · display-sharpened"}
              </>
            ) : (
              "No imagery"
            )}
          </div>
        </div>
      </MapSlot>
      {mobile ? (
        <div className="flex flex-col gap-3 pb-4">
          <div className="px-4 pt-4">
            <div className="eyebrow">Step 1 · Plan</div>
            <h1 className="display mt-1 text-[24px] leading-tight text-ink">{j.question}</h1>
          </div>
          <ResultPanel className="pt-0" />
          <div className="px-4">
            <ReviewFlagChips flags={pilot.data?.pilot?.review_flags} />
          </div>
        </div>
      ) : null}
    </div>
  );
}
