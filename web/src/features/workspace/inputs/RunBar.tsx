import { AlertTriangle, RotateCcw, Sparkles } from "lucide-react";
import type { ScenarioDraft } from "@/app/store";
import { Button, IconButton } from "@/components/ui/Button";
import type { ScenarioPhase } from "../useScenario";

/** Sticky footer of the settings panel: the one action that solves three plans. */
export function RunBar({
  draft,
  phase,
  busy,
  onRun,
  onReset,
}: {
  draft: ScenarioDraft | undefined;
  phase: ScenarioPhase;
  busy: boolean;
  onRun: () => void;
  onReset: () => void;
}) {
  return (
    <div className="shrink-0 border-t border-border bg-surface px-5 py-4">
      {phase === "dirty" ? (
        <p className="mb-2 flex items-center gap-1.5 text-[12.5px] font-medium text-warning" role="status">
          <AlertTriangle size={13} aria-hidden /> Settings changed: run again for a new answer
        </p>
      ) : null}
      <div className="flex items-center gap-2">
        <Button
          variant="hero"
          size="lg"
          className="flex-1"
          icon={<Sparkles size={16} />}
          busy={busy || phase === "running"}
          disabled={!draft || !draft.weather_scenario_ids.length || phase === "running"}
          onClick={onRun}
          data-testid="run-plan"
          data-tour="run"
        >
          {phase === "running" ? "Solving three plans…" : phase === "dirty" ? "Run again" : "Find the best plan"}
        </Button>
        {phase === "dirty" ? (
          <IconButton label="Undo changes since the last run" variant="secondary" size="lg" onClick={onReset}>
            <RotateCcw size={16} />
          </IconButton>
        ) : null}
      </div>
      <p className="mt-2 text-[11.5px] leading-snug text-ink-tertiary">Solves today's routine, smarter timing and the recommended plan under identical conditions.</p>
    </div>
  );
}
