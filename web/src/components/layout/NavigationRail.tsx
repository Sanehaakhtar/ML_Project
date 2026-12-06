/**
 * Primary navigation: the five journey steps (app/journey.tsx). Desktop shows them as a
 * segmented control in the top bar with a sliding indicator; mobile uses a bottom bar.
 * Labels are plain; the PRD names stay in tooltips and the command menu.
 */
import { NavLink } from "react-router";
import { motion } from "motion/react";
import { useSelection, type Screen } from "@/app/selection";
import { JOURNEY } from "@/app/journey";
import { cn } from "@/lib/cn";
import { Tooltip } from "@/components/ui/primitives";

export { BrandMark } from "@/components/ui/Art";

export interface NavItem {
  screen: Screen;
  also?: Screen[];
  label: string;
  icon: React.ReactNode;
  shortcut: string;
}

export const NAV: NavItem[] = JOURNEY.map((j) => ({ screen: j.screen, also: j.also, label: j.label, icon: j.icon, shortcut: j.shortcut }));

const SLIDE = { type: "spring", stiffness: 520, damping: 40 } as const;

/** The five steps as one segmented control: the white thumb slides to the current step. */
export function JourneyNav({ className }: { className?: string }) {
  const sel = useSelection();
  return (
    <nav aria-label="Primary" className={cn("no-print", className)} data-tour="journey-nav">
      <ol className="flex items-center gap-0.5 rounded-full bg-surface-muted p-[3px] ring-1 ring-inset ring-ink/[0.06]">
        {JOURNEY.map((j) => {
          const active = sel.screen === j.screen || !!j.also?.includes(sel.screen);
          return (
            <li key={j.screen} className="flex">
              <Tooltip content={`${j.question} · ${j.precise} · ${j.shortcut}`} side="bottom">
                <NavLink
                  to={sel.hrefFor(j.screen)}
                  aria-current={active ? "page" : undefined}
                  className={cn(
                    "relative flex h-8 items-center gap-1.5 rounded-full px-2.5 xl:px-3 text-[12.5px] font-semibold tracking-[-0.005em] transition-colors duration-200",
                    active ? "text-ink" : "text-ink-secondary hover:text-ink",
                  )}
                  data-testid={`nav-${j.screen}`}
                >
                  {active ? <motion.span layoutId="journey-thumb" transition={SLIDE} className="absolute inset-0 rounded-full bg-surface shadow-[0_1px_3px_rgb(60_48_20/0.14)] ring-1 ring-ink/[0.05]" aria-hidden /> : null}
                  <span className={cn("num relative grid h-[17px] w-[17px] place-items-center rounded-full text-[10.5px] font-semibold transition-colors duration-200", active ? "bg-water text-on-water" : "bg-ink/[0.07] text-ink-secondary")} aria-hidden>
                    {j.step}
                  </span>
                  <span className={cn("relative", !active && "hidden xl:inline")}>{j.label}</span>
                </NavLink>
              </Tooltip>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

/** Mobile bottom navigation. */
export function BottomNav() {
  const sel = useSelection();
  return (
    <nav aria-label="Primary" className="no-print grid h-16 shrink-0 grid-cols-5 border-t border-border bg-surface pb-[env(safe-area-inset-bottom)]">
      {JOURNEY.map((j) => {
        const active = sel.screen === j.screen || j.also?.includes(sel.screen);
        return (
          <NavLink
            key={j.screen}
            to={sel.hrefFor(j.screen)}
            aria-current={active ? "page" : undefined}
            className={cn("relative flex flex-col items-center justify-center gap-1 text-ink-secondary transition-colors", active && "text-water-deep")}
          >
            {active ? <motion.span layoutId="bottom-nav-bar" transition={SLIDE} className="absolute top-0 h-[3px] w-8 rounded-b-full bg-water" aria-hidden /> : null}
            {j.icon}
            <span className={cn("text-[11.5px] leading-none", active ? "font-semibold" : "font-medium")}>{j.label}</span>
          </NavLink>
        );
      })}
    </nav>
  );
}
