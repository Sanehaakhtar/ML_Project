import { useMemo, useState } from "react";
import { Hammer } from "lucide-react";
import type { ActionCategory, InterventionInstance } from "@/lib/api/types";
import { formatPKRCompact } from "@/lib/formatting";
import { Segmented } from "@/components/ui/primitives";
import { Chip, Skeleton } from "@/components/status";
import { CATEGORY_META } from "../categories";

/** Let the optimiser choose each piece of work, or force it in, or rule it out. */
export function WorksPicker({
  items,
  loading,
  forced,
  excluded,
  onChange,
}: {
  items: InterventionInstance[];
  loading: boolean;
  forced: string[];
  excluded: string[];
  onChange: (f: string[], e: string[]) => void;
}) {
  const [cat, setCat] = useState<ActionCategory | null>(null);
  const byCat = useMemo(() => {
    const m = new Map<ActionCategory, InterventionInstance[]>();
    for (const it of items) m.set(it.category, [...(m.get(it.category) ?? []), it]);
    return m;
  }, [items]);
  if (loading) return <Skeleton className="h-24 w-full" />;
  if (!items.length) return <p className="text-[12px] text-ink-secondary">No works catalog for this season.</p>;
  const stateOf = (id: string) => (forced.includes(id) ? "force" : excluded.includes(id) ? "exclude" : "auto");
  const setState = (id: string, st: "auto" | "force" | "exclude") => {
    const f = forced.filter((x) => x !== id);
    const e = excluded.filter((x) => x !== id);
    if (st === "force") f.push(id);
    if (st === "exclude") e.push(id);
    onChange(f, e);
  };
  return (
    <div>
      <div className="mb-1.5 flex items-center gap-1.5 text-[12px] font-medium text-ink-secondary">
        <Hammer size={13} aria-hidden /> Specific works ({items.length}): let the optimiser choose, force or rule out
      </div>
      <ul className="flex flex-col gap-1">
        {(Object.keys(CATEGORY_META) as ActionCategory[]).map((c) => {
          const list = byCat.get(c) ?? [];
          const open = cat === c;
          const nForced = list.filter((x) => forced.includes(x.instance_id)).length;
          const nEx = list.filter((x) => excluded.includes(x.instance_id)).length;
          return (
            <li key={c} className="rounded-[12px] ring-1 ring-inset ring-ink/[0.07]">
              <button type="button" className="flex w-full items-center gap-2 px-2.5 py-2 text-left text-[12.5px] text-ink" aria-expanded={open} onClick={() => setCat(open ? null : c)} disabled={!list.length}>
                {CATEGORY_META[c].icon}
                <span className="flex-1 font-medium" title={CATEGORY_META[c].precise}>
                  {CATEGORY_META[c].label}
                </span>
                {nForced ? <Chip size="sm" tone="water">{nForced} forced</Chip> : null}
                {nEx ? <Chip size="sm" tone="warning">{nEx} ruled out</Chip> : null}
                <span className="num text-ink-tertiary">{list.length}</span>
              </button>
              {open ? (
                <ul className="flex flex-col gap-1 px-2 pb-2">
                  {list.map((it) => (
                    <li key={it.instance_id} className="rounded-[10px] bg-surface px-2.5 py-2">
                      <div className="min-w-0">
                        <div className="truncate text-[12px] font-medium text-ink" title={it.instance_id}>
                          {it.label ?? it.instance_id.split(":").slice(1).join(" · ")}
                        </div>
                        <div className="num text-[11px] text-ink-secondary">
                          {it.capex_pkr ? formatPKRCompact(it.capex_pkr) : "No capex"}
                          {it.seasonal_opex_pkr ? ` · ${formatPKRCompact(it.seasonal_opex_pkr)}/season` : ""}
                          {it.lead_time_days ? ` · ${it.lead_time_days} days to build` : ""}
                          {it.shared ? " · shared" : ""}
                        </div>
                        {it.eligible === false && it.eligibility_reasons?.length ? <div className="mt-0.5 text-[11px] text-warning">{it.eligibility_reasons.join("; ")}</div> : null}
                      </div>
                      <Segmented
                        label={`Treatment of ${it.instance_id}`}
                        size="sm"
                        className="mt-1.5"
                        value={stateOf(it.instance_id)}
                        onChange={(v) => setState(it.instance_id, v)}
                        options={[
                          { value: "auto", label: "Optimiser" },
                          { value: "force", label: "Force", disabled: it.eligible === false, title: it.eligible === false ? "Not eligible" : undefined },
                          { value: "exclude", label: "Rule out" },
                        ]}
                      />
                    </li>
                  ))}
                </ul>
              ) : null}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
