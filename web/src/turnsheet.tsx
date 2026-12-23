import { createPortal } from "react-dom";
import type { Turn } from "./api";
import { fmt } from "./ui";

const day = (s: string) => new Date(s).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" });
const clock = (s: string) => new Date(s).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false });

export function hm(min: number) {
  const h = Math.floor(min / 60);
  const m = Math.round(min % 60);
  return h ? `${h} h ${String(m).padStart(2, "0")}` : `${m} min`;
}

/** The whole season's turns for one watercourse, one row per turn, as a CSV download. */
export function downloadSeason(command: string, turns: Turn[]) {
  const head = ["week_start", "turn_order", "field_id", "position", "area_ha", "start", "end", "minutes", "outlet_m3"];
  const rows = [...turns]
    .sort((a, b) => a.start.localeCompare(b.start))
    .map((t) => [t.start.slice(0, 10), t.turn_order, t.field_id, t.position, t.area_ha.toFixed(3), t.start.slice(0, 16), t.end.slice(0, 16), Math.round(t.minutes), Math.round(t.outlet_m3)]);
  const csv = [head, ...rows].map((r) => r.join(",")).join("\n");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
  a.download = `aabflow-${command}-turns.csv`;
  a.click();
  URL.revokeObjectURL(a.href);
}

/** A paper turn sheet for the outlet: rendered outside the app, shown only when printing. */
export function PrintSheet(props: { command: string; flowLs: number; weekOf: string | undefined; turns: Turn[] }) {
  return createPortal(
    <div className="print-sheet">
      <h1>Turn sheet: watercourse {props.command}</h1>
      <p>
        Week of {fmt.dateY(props.weekOf)}. The whole outlet flow ({props.flowLs.toFixed(0)} L/s) goes to one field at a time, in this order, head to tail.
      </p>
      <table>
        <thead>
          <tr>
            <th>Order</th>
            <th>Field</th>
            <th>ha</th>
            <th>Day</th>
            <th>From</th>
            <th>To</th>
            <th>Duration</th>
            <th>Received</th>
          </tr>
        </thead>
        <tbody>
          {props.turns.map((t) => (
            <tr key={t.field_id + t.start}>
              <td>{t.turn_order}</td>
              <td>{t.field_id}</td>
              <td>{t.area_ha.toFixed(2)}</td>
              <td>{day(t.start)}</td>
              <td>{clock(t.start)}</td>
              <td>{clock(t.end)}</td>
              <td>{hm(t.minutes)}</td>
              <td />
            </tr>
          ))}
        </tbody>
      </table>
      <p>Planned by AabFlow from Sentinel-2 field maps and a crop model. Times assume the outlet runs at full flow from 06:00 on the first day.</p>
    </div>,
    document.body,
  );
}
