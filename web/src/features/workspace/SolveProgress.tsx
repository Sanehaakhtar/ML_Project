import { useEffect, useState } from "react";
import { Square } from "lucide-react";
import { isTerminal, useUI } from "@/app/store";
import { useCancelJob } from "@/lib/api/queries";
import type { PlanKind } from "@/lib/api/types";
import { formatDuration } from "@/lib/formatting";
import { planName } from "@/lib/glossary";
import { JobBadge, Progress } from "@/components/status";
import { Button } from "@/components/ui/Button";
import { SpotArt } from "@/components/ui/Art";
import { cn } from "@/lib/cn";
import { useScenario } from "./useScenario";

const ORDER: PlanKind[] = ["B0", "B1", "P"];

/**
 * The answer panel while plans are being solved: one row per plan with the server's own
 * stage text, measured progress (a moving bar only when the server gives none) and elapsed
 * time, plus a Cancel for everything still running. Nothing here is estimated.
 */
export function SolveProgress({ className }: { className?: string }) {
  const s = useScenario();
  const jobs = useUI((st) => st.jobs);
  const cancel = useCancelJob();
  const [, tick] = useState(0);
  useEffect(() => {
    const t = setInterval(() => tick((x) => x + 1), 1000);
    return () => clearInterval(t);
  }, []);

  const revisionId = s.active?.revisionId;
  const rows = ORDER.flatMap((kind) => jobs.find((j) => j.revisionId === revisionId && j.planKind === kind) ?? []);
  const stopping = s.activeJobs.length > 0 && s.activeJobs.every((j) => j.state === "cancel_requested");

  return (
    <div className={cn("flex flex-col gap-4 p-5", className)} data-testid="result-panel" data-state="busy" role="status" aria-live="polite">
      <SpotArt kind="busy" className="h-16 w-16" />
      <div>
        <h3 className="display text-[22px] leading-tight text-ink">Finding the best plan…</h3>
        <p className="mt-1.5 text-[13.5px] leading-relaxed text-ink-secondary">Each plan is solved and then every litre is re-traced day by day before it is shown. This usually takes a few seconds.</p>
      </div>
      <ul className="flex flex-col divide-y divide-ink/[0.07] border-y border-ink/[0.07]">
        {rows.map((j) => {
          const done = isTerminal(j.state);
          return (
            <li key={j.jobId} className="py-3.5" data-state={j.state}>
              <div className="flex items-center justify-between gap-2 text-[12.5px]">
                <span className="flex items-center gap-2 font-medium text-ink">
                  <span className="h-2.5 w-2.5 rounded-full" style={{ background: `var(--plan-${j.planKind?.toLowerCase()})` }} aria-hidden />
                  {j.planKind ? planName(j.planKind as PlanKind) : j.label}
                </span>
                <span className="flex items-center gap-2">
                  <span className="num text-ink-tertiary">{formatDuration((done ? j.lastUpdate : Date.now()) - j.startedAt)}</span>
                  <JobBadge state={j.state} />
                </span>
              </div>
              {!done ? (
                <>
                  <Progress value={j.progress} label={`${j.label} progress`} className="mt-2" />
                  {j.stage ? <div className="mt-1.5 truncate text-[11.5px] text-ink-secondary">{j.stage}</div> : null}
                </>
              ) : j.error ? (
                <div className="mt-1.5 text-[12px] text-danger">{j.error}</div>
              ) : null}
            </li>
          );
        })}
      </ul>
      <Button variant="secondary" size="sm" className="self-start" icon={<Square size={12} />} disabled={stopping} onClick={() => s.activeJobs.forEach((j) => cancel.mutate(j.jobId))} data-testid="cancel-solve">
        {stopping ? "Cancelling…" : "Cancel"}
      </Button>
    </div>
  );
}
