/**
 * Screens slide in from the side of the journey they came from (forward steps from the right,
 * back steps from the left) with a short fade. Nothing waits for the old screen to leave, so
 * navigation never feels slower. Reduced motion is handled by the shell's MotionConfig.
 */
import { useEffect, useRef, type ReactNode } from "react";
import { motion } from "motion/react";
import { useSelection } from "@/app/selection";
import { JOURNEY, journeyFor } from "@/app/journey";

export function PageTransition({ children }: { children: ReactNode }) {
  const { screen } = useSelection();
  const step = JOURNEY.indexOf(journeyFor(screen));
  const previous = useRef<number | null>(null);
  const from = previous.current;
  useEffect(() => {
    previous.current = step;
  }, [step]);
  const offset = from === null ? 0 : step >= from ? 20 : -20;
  return (
    <motion.div
      key={screen}
      initial={from === null ? false : { opacity: 0, x: offset }}
      animate={{ opacity: 1, x: 0 }}
      transition={{ duration: 0.28, ease: [0.2, 0.7, 0.2, 1] }}
      className="relative flex min-h-0 min-w-0 flex-1 flex-col"
    >
      {children}
    </motion.div>
  );
}
