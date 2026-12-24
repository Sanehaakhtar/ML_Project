import type { ReactNode } from "react";
import {
  Breadcrumb,
  Breadcrumbs,
  Dialog,
  DialogTrigger,
  Header,
  Link,
  ListBox,
  ListBoxItem,
  ListBoxSection,
  Popover,
  Select,
  SelectValue,
  Button as AriaButton,
  Slider as AriaSlider,
  Switch as AriaSwitch,
  Label,
  SliderOutput,
  SliderThumb,
  SliderTrack,
  ToggleButton,
  ToggleButtonGroup,
  Tooltip,
  TooltipTrigger,
  type ButtonProps,
} from "react-aria-components";

const okNum = (v: number | null | undefined): v is number => v != null && Number.isFinite(v);
const okDate = (s: string | Date | null | undefined): Date | null => {
  if (!s || s === "NaT") return null;
  const d = s instanceof Date ? s : new Date(s);
  return Number.isNaN(d.getTime()) ? null : d;
};

export const fmt = {
  int: (v: number | null | undefined) => (!okNum(v) ? "–" : Math.round(v).toLocaleString("en-US")),
  n1: (v: number | null | undefined) => (!okNum(v) ? "–" : v.toFixed(1)),
  n2: (v: number | null | undefined) => (!okNum(v) ? "–" : v.toFixed(2)),
  n3: (v: number | null | undefined) => (!okNum(v) ? "–" : v.toFixed(3)),
  pct: (v: number | null | undefined, d = 0) => (!okNum(v) ? "–" : `${(v * 100).toFixed(d)}%`),
  signedPct: (v: number | null | undefined, d = 1) =>
    !okNum(v) ? "–" : `${v >= 0 ? "+" : "−"}${Math.abs(v * 100).toFixed(d)}%`,
  signed: (v: number | null | undefined, d = 2) => (!okNum(v) ? "–" : `${v >= 0 ? "+" : "−"}${Math.abs(v).toFixed(d)}`),
  mcm: (m3: number | null | undefined) => (!okNum(m3) ? "–" : `${(m3 / 1e6).toFixed(2)} Mm³`),
  date: (s: string | Date | null | undefined) => {
    const d = okDate(s);
    return d ? d.toLocaleDateString("en-GB", { day: "numeric", month: "short" }) : "–";
  },
  dateY: (s: string | null | undefined) => {
    const d = okDate(s);
    return d ? d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" }) : "–";
  },
  time: (s: string) =>
    new Date(s).toLocaleString("en-GB", { weekday: "short", hour: "2-digit", minute: "2-digit", hour12: false }),
  title: (s: string) => s.replace(/_/g, " ").replace(/\b\w/g, (m) => m.toUpperCase()),
};

/* Data colours. Categorical sets were checked for colour-blind separation on the panel surface. */
export const COLORS = {
  accent: "#1f5fd1",
  water: "#1f5fd1",
  waterLine: "#3d8bff",
  // Map lines: canals green, watercourses red, so the two are never confused.
  canal: "#00a63f",
  watercourse: "#d9182b",
  wheat: "#c8961c",
  warn: "#b0412b",
  good: "#2b7444",
  ink: "#14201c",
  ink2: "#46524d",
  ink3: "#6b7570",
  line: "#dadfd9",
  lineStrong: "#b5bdb4",
  panel: "#fafbf9",
  nodata: "#c9cec8",
  baseline: "#a3aba6",
  position: { head: "#2556c4", middle: "#12a086", tail: "#e0702e" } as Record<string, string>,
  yieldRamp: ["#f1ebc6", "#cfdb98", "#94c276", "#4f9a57", "#1f6b3c"],
  diverging: ["#a8432c", "#dda48b", "#e3e5e2", "#8dbe97", "#2b7444"],
  sowing: ["#1f6b3c", "#79a86a", "#e9dcae", "#d6995a", "#a8432c"],
  turns: ["#eef2fb", "#bcd0f4", "#7ea6ea", "#3a72d8", "#123f94"],
};

/** Murabba mark: a square of 25 killas fed by a watercourse along one edge. */
export function Mark(props: { size?: number }) {
  const s = props.size ?? 20;
  return (
    <svg width={s} height={s} viewBox="0 0 20 20" aria-hidden>
      <rect x="2.5" y="2.5" width="15" height="15" fill="none" stroke={COLORS.ink} strokeWidth="1" />
      {[5.5, 8.5, 11.5, 14.5].map((v) => (
        <g key={v} stroke={COLORS.ink} strokeWidth="0.5" opacity="0.45">
          <line x1={v} y1="2.5" x2={v} y2="17.5" />
          <line x1="2.5" y1={v} x2="17.5" y2={v} />
        </g>
      ))}
      <path d="M0.5 2.5 H17.5 M10 2.5 V17.5" stroke={COLORS.accent} strokeWidth="2" fill="none" />
    </svg>
  );
}

export function Segmented<T extends string | number>(props: {
  label: string;
  value: T;
  options: { value: T; label: string; title?: string }[];
  onChange: (v: T) => void;
  wide?: boolean;
}) {
  return (
    <ToggleButtonGroup
      aria-label={props.label}
      selectionMode="single"
      disallowEmptySelection
      selectedKeys={new Set([props.value])}
      onSelectionChange={(keys) => {
        const k = [...keys][0];
        if (k != null) props.onChange(props.options.find((o) => String(o.value) === String(k))!.value);
      }}
      className={`${props.wide ? "flex" : "inline-flex"} border border-line-strong bg-raised`}
    >
      {props.options.map((o) => (
        <ToggleButton
          key={String(o.value)}
          id={o.value}
          aria-label={o.title}
          className={[
            "h-7 px-2.5 text-ui font-[550] text-ink-2 whitespace-nowrap outline-none cursor-default",
            "border-l border-line-strong first:border-l-0",
            "data-[hovered]:bg-sunk data-[hovered]:text-ink",
            "data-[selected]:bg-ink data-[selected]:text-white",
            "data-[focus-visible]:outline-2 data-[focus-visible]:outline-accent data-[focus-visible]:-outline-offset-2",
            props.wide ? "flex-1" : "",
          ].join(" ")}
        >
          {o.label}
        </ToggleButton>
      ))}
    </ToggleButtonGroup>
  );
}

export function Btn(props: ButtonProps & { kind?: "primary" | "plain" | "quiet"; className?: string }) {
  const { kind = "plain", className, ...rest } = props;
  const k =
    kind === "primary"
      ? "bg-accent text-white border-accent data-[hovered]:bg-accent-deep data-[pressed]:bg-accent-deep"
      : kind === "quiet"
        ? "border-transparent text-ink-2 data-[hovered]:text-ink data-[hovered]:bg-sunk"
        : "bg-raised text-ink border-line-strong data-[hovered]:bg-sunk";
  return (
    <AriaButton
      {...rest}
      className={`inline-flex items-center gap-1.5 h-7 px-3 border text-ui font-[560] outline-none cursor-default data-[disabled]:opacity-40 data-[focus-visible]:outline-2 data-[focus-visible]:outline-accent data-[focus-visible]:outline-offset-1 ${k} ${className ?? ""}`}
    />
  );
}

export function Toggle(props: { isSelected: boolean; onChange: (v: boolean) => void; children: ReactNode }) {
  return (
    <AriaSwitch isSelected={props.isSelected} onChange={props.onChange} className="group flex items-center gap-2.5 text-ui text-ink-2 cursor-default outline-none">
      <span className="relative w-[26px] h-[14px] border border-line-strong bg-raised group-data-[selected]:bg-ink group-data-[selected]:border-ink group-data-[focus-visible]:outline-2 group-data-[focus-visible]:outline-accent group-data-[focus-visible]:outline-offset-1">
        <span className="absolute top-[2px] left-[2px] w-[8px] h-[8px] bg-ink-3 transition-transform duration-150 group-data-[selected]:translate-x-[12px] group-data-[selected]:bg-white" />
      </span>
      <span className="group-data-[selected]:text-ink">{props.children}</span>
    </AriaSwitch>
  );
}

export function Range(props: {
  label: string;
  value: number;
  min: number;
  max: number;
  step: number;
  onChange: (v: number) => void;
  format: (v: number) => string;
  className?: string;
}) {
  return (
    <AriaSlider
      value={props.value}
      minValue={props.min}
      maxValue={props.max}
      step={props.step}
      onChange={(v) => props.onChange(v as number)}
      className={`grid grid-cols-[auto_1fr_minmax(48px,max-content)] items-center gap-3 ${props.className ?? ""}`}
    >
      <Label className="text-ui text-ink-2 whitespace-nowrap">{props.label}</Label>
      <SliderTrack className="relative h-6 w-full cursor-default">
        {({ state }) => (
          <>
            <div className="absolute top-1/2 -translate-y-1/2 h-[2px] w-full bg-line-strong" />
            <div className="absolute top-1/2 -translate-y-1/2 h-[2px] bg-ink" style={{ width: `${state.getThumbPercent(0) * 100}%` }} />
            <SliderThumb className="top-1/2 w-3 h-3 bg-ink border-2 border-panel outline-none data-[dragging]:bg-accent data-[focus-visible]:outline-2 data-[focus-visible]:outline-accent" />
          </>
        )}
      </SliderTrack>
      <SliderOutput className="fig text-[15px] text-right whitespace-nowrap">{({ state }) => props.format(state.getThumbValue(0))}</SliderOutput>
    </AriaSlider>
  );
}

/** A term with a definition on hover or focus. */
export function Term(props: { children: ReactNode; tip: ReactNode }) {
  return (
    <TooltipTrigger delay={250} closeDelay={80}>
      <AriaButton className="inline text-left underline decoration-dotted decoration-ink-3 underline-offset-[3px] outline-none cursor-help data-[focus-visible]:outline-2 data-[focus-visible]:outline-accent">
        {props.children}
      </AriaButton>
      <Tooltip offset={6} className="max-w-[280px] bg-ink text-white text-ui px-2.5 py-2 leading-[17px]">
        {props.tip}
      </Tooltip>
    </TooltipTrigger>
  );
}

export function Figure(props: { label: ReactNode; value: ReactNode; sub?: ReactNode; tone?: "good" | "warn"; size?: "fig" | "hero" }) {
  const tone = props.tone === "good" ? "text-good" : props.tone === "warn" ? "text-warn" : "text-ink";
  return (
    <div className="min-w-0">
      <div className="text-meta text-ink-3 line-clamp-2">{props.label}</div>
      <div className={`fig ${props.size === "hero" ? "text-hero" : "text-fig"} mt-1 ${tone}`}>{props.value}</div>
      {props.sub != null && <div className="num text-meta text-ink-3 mt-1 line-clamp-2">{props.sub}</div>}
    </div>
  );
}

export function KV(props: { rows: [ReactNode, ReactNode][] }) {
  return (
    <dl>
      {props.rows.map(([k, v], i) => (
        <div key={i} className="flex items-baseline justify-between gap-6 py-[6px] border-b border-line">
          <dt className="text-ink-2">{k}</dt>
          <dd className="num text-right m-0">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Swatch(props: { color: string; outline?: boolean }) {
  return (
    <span
      className="inline-block w-2.5 h-2.5 shrink-0"
      style={props.outline ? { border: `1.5px solid ${props.color}` } : { background: props.color }}
    />
  );
}

export function Cmd(props: { children: ReactNode }) {
  return <code className="font-mono text-[11px] bg-sunk border border-line px-1.5 py-[1px] text-ink">{props.children}</code>;
}

export function Empty(props: { children: ReactNode }) {
  return <div className="px-5 py-6 text-ui text-ink-3 max-w-[56ch]">{props.children}</div>;
}

export interface PickerOption<T extends string> {
  value: T;
  label: string;
}

/** A dropdown with optional sections. */
export function Picker<T extends string>(props: {
  label: string;
  value: T;
  onChange: (v: T) => void;
  sections: { title?: string; options: PickerOption<T>[] }[];
  className?: string;
}) {
  return (
    <Select
      aria-label={props.label}
      selectedKey={props.value}
      onSelectionChange={(k) => k != null && props.onChange(k as T)}
      className={props.className}
    >
      <AriaButton className="w-full flex items-center justify-between gap-2 h-8 pl-2.5 pr-2 border border-line-strong bg-raised text-ui font-[560] outline-none cursor-default data-[hovered]:border-ink-3 data-[pressed]:bg-sunk data-[focus-visible]:outline-2 data-[focus-visible]:outline-accent">
        <SelectValue className="truncate" />
        <svg width="10" height="6" viewBox="0 0 10 6" aria-hidden className="shrink-0">
          <path d="M1 1l4 4 4-4" fill="none" stroke={COLORS.ink2} strokeWidth="1.5" />
        </svg>
      </AriaButton>
      <Popover offset={4} className="w-[var(--trigger-width)] bg-raised border border-line-strong outline-none data-[entering]:animate-[pop-in_120ms_ease-out]">
        <ListBox className="outline-none py-1 max-h-[360px] overflow-auto">
          {props.sections.map((sec, i) => (
            <ListBoxSection key={i} className={i ? "mt-1 pt-1 border-t border-line" : ""}>
              {sec.title && <Header className="px-2.5 pt-1.5 pb-1 text-meta text-ink-3">{sec.title}</Header>}
              {sec.options.map((o) => (
                <ListBoxItem
                  key={o.value}
                  id={o.value}
                  textValue={o.label}
                  className="flex items-center gap-2 px-2.5 h-7 text-ui text-ink-2 outline-none cursor-default data-[focused]:bg-sunk data-[focused]:text-ink data-[selected]:text-ink data-[selected]:font-[620]"
                >
                  {({ isSelected }) => (
                    <>
                      <span className={`w-1.5 h-1.5 ${isSelected ? "bg-ink" : "bg-transparent"}`} />
                      {o.label}
                    </>
                  )}
                </ListBoxItem>
              ))}
            </ListBoxSection>
          ))}
        </ListBox>
      </Popover>
    </Select>
  );
}

/** A button that opens a small panel of settings. */
export function PopoverButton(props: { label: ReactNode; ariaLabel: string; children: ReactNode; placement?: "bottom end" | "bottom start" }) {
  return (
    <DialogTrigger>
      <AriaButton
        aria-label={props.ariaLabel}
        className="inline-flex items-center gap-1.5 h-8 px-2.5 border border-line-strong bg-panel text-ui font-[560] text-ink outline-none cursor-default data-[hovered]:bg-sunk data-[pressed]:bg-sunk data-[focus-visible]:outline-2 data-[focus-visible]:outline-accent"
      >
        {props.label}
      </AriaButton>
      <Popover placement={props.placement ?? "bottom end"} offset={6} className="bg-panel border border-line-strong outline-none data-[entering]:animate-[pop-in_120ms_ease-out]">
        <Dialog aria-label={props.ariaLabel} className="outline-none p-4 w-[300px]">
          {props.children}
        </Dialog>
      </Popover>
    </DialogTrigger>
  );
}

/** Where the panel is: area, then a watercourse, then a field. */
export function Crumbs(props: { items: { id: string; label: string; onPress?: () => void }[] }) {
  return (
    <Breadcrumbs className="flex items-center gap-1.5 text-ui min-w-0">
      {props.items.map((it, i) => (
        <Breadcrumb key={it.id} id={it.id} className="flex items-center gap-1.5 min-w-0">
          {({ isCurrent }) => (
            <>
              {i > 0 && (
                <svg width="6" height="10" viewBox="0 0 6 10" aria-hidden className="shrink-0">
                  <path d="M1 1l4 4-4 4" fill="none" stroke={COLORS.lineStrong} strokeWidth="1.5" />
                </svg>
              )}
              <Link
                onPress={it.onPress}
                className={`truncate outline-none ${isCurrent ? "text-ink font-[620]" : "text-ink-2 cursor-pointer data-[hovered]:text-ink data-[hovered]:underline underline-offset-2"} data-[focus-visible]:outline-2 data-[focus-visible]:outline-accent`}
              >
                {it.label}
              </Link>
            </>
          )}
        </Breadcrumb>
      ))}
    </Breadcrumbs>
  );
}
