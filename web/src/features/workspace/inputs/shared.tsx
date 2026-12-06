import type { ReactNode } from "react";
import type { ScenarioDraft } from "@/app/store";

export type DraftPatch = (p: Partial<ScenarioDraft>) => void;

/** One labelled group of plan settings (an icon, a question, its fields). */
export function Group({ icon, title, children, tour }: { icon: ReactNode; title: ReactNode; children: ReactNode; tour?: string }) {
  return (
    <fieldset className="flex flex-col gap-3.5" data-tour={tour}>
      <legend className="mb-1 flex items-center gap-2 text-[14px] font-semibold text-ink">
        <span className="grid h-6 w-6 place-items-center text-water" aria-hidden>
          {icon}
        </span>
        {title}
      </legend>
      {children}
    </fieldset>
  );
}
