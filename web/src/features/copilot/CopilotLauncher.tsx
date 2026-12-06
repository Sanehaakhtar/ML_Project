/** "Ask FairFlow" launcher pieces: the button that opens the assistant and its online/offline dot. */
import { Sparkles } from "lucide-react";
import { useAppActions } from "@/app/actions";
import { Button, type ButtonSize, type ButtonVariant } from "@/components/ui/Button";
import { cn } from "@/lib/cn";
import { useCopilotStatus } from "./api";

export type AssistantTone = "online" | "offline" | "unknown";

/** The assistant's state from GET /copilot/status, in one plain sentence for tooltips. */
export function useAssistantState(): { tone: AssistantTone; label: string } {
  const q = useCopilotStatus();
  if (q.isLoading) return { tone: "unknown", label: "Checking the assistant…" };
  if (q.error || !q.data) return { tone: "unknown", label: "The assistant's status is unavailable" };
  if (!q.data.mounted) return { tone: "offline", label: "Assistant offline: this build has no assistant. Saved results still work." };
  if (!q.data.status.configured) return { tone: "offline", label: "Assistant offline: no hosted model is configured. Saved results still work." };
  return { tone: "online", label: "Assistant online" };
}

/** A small dot: green when the assistant can answer, grey when it is offline or unknown. */
export function AssistantDot({ tone, className }: { tone: AssistantTone; className?: string }) {
  return (
    <span
      className={cn("inline-block h-2 w-2 shrink-0 rounded-full", tone === "online" ? "bg-vegetation" : tone === "offline" ? "bg-border-strong" : "bg-border", className)}
      data-tone={tone}
      data-testid="assistant-dot"
      aria-hidden
    />
  );
}

export function CopilotLauncher({
  label = "Ask FairFlow",
  variant = "secondary",
  size = "sm",
  className,
}: {
  label?: string;
  variant?: ButtonVariant;
  size?: ButtonSize;
  className?: string;
}) {
  const actions = useAppActions();
  return (
    <Button variant={variant} size={size} className={className} onClick={actions.openAssistant} data-testid="copilot-launcher">
      <Sparkles size={14} aria-hidden /> {label}
    </Button>
  );
}
