import { CONFIRMED_STATUSES } from "../events/statuses";
import type { RadarEvent } from "../events/types";
import type { Datum } from "./components/Charts";

/**
 * Confirmed, not-yet-finished events (occasions excluded): what the map, the charts and the gauges count.
 * (Items waiting for review never reach the site — see PUBLIC_STATUSES — so this is everything still ahead.)
 */
export function liveEvents(events: RadarEvent[]) {
  return events.filter((e) => e.kind === "event" && CONFIRMED_STATUSES.has(e.status));
}

export function monthCounts(events: RadarEvent[], todayIso: string, locale = "en-GB", months = 6): Datum[] {
  const [y, m] = todayIso.split("-").map(Number);
  const out: Datum[] = [];
  for (let i = 0; i < months; i++) {
    const d = new Date(Date.UTC(y, m - 1 + i, 1));
    const key = d.toISOString().slice(0, 7);
    out.push({
      label: d.toLocaleDateString(locale, { month: "short", timeZone: "UTC" }).toUpperCase(),
      value: events.filter((e) => e.start.slice(0, 7) === key).length,
    });
  }
  return out;
}

export function categoryCounts(events: RadarEvent[], top = 6): Datum[] {
  const counts = new Map<string, number>();
  for (const e of events) counts.set(e.category, (counts.get(e.category) ?? 0) + 1);
  const sorted = [...counts.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  const head = sorted.slice(0, top).map(([label, value]) => ({ label, value }));
  const rest = sorted.slice(top).reduce((s, [, v]) => s + v, 0);
  return rest ? [...head, { label: "Other", value: rest }] : head;
}
