import { formatMonth } from "../../shared/dates";
import { matchRank, normalizeForSearch } from "../../shared/search";
import type { RadarEvent } from "./types";

// "all" first: the calendar opens on every record; the other views narrow it down.
export const VIEWS = {
  all: "All",
  occasion: "National occasions",
} as const;
export type View = keyof typeof VIEWS;

export interface EventFilters {
  q: string;
  category: string;
  view: View;
}

export function readFilters(params: URLSearchParams): EventFilters {
  const view = params.get("view") ?? "all";
  return {
    q: (params.get("q") ?? "").slice(0, 100),
    category: (params.get("category") ?? "").slice(0, 60),
    view: (view in VIEWS ? view : "all") as View,
  };
}

export function filterEvents(events: RadarEvent[], f: EventFilters): RadarEvent[] {
  const q = normalizeForSearch(f.q);
  return events.filter((e) => {
    if (e.status === "Removed") return false; // a removed listing is history (Changes page), not something to attend
    if (f.category && e.category !== f.category) return false;
    if (f.view === "occasion" && e.kind !== "occasion") return false;
    if (!q) return true;
    // the same matching as the search page and the suggestions (Arabic and English, places, synonyms)
    return matchRank(e.title, q, [e.venue, e.city, e.organizer, e.category].join(" ")) !== null;
  });
}

export function groupByMonth(events: RadarEvent[], locale = "en-GB"): { month: string; events: RadarEvent[] }[] {
  const groups: { month: string; events: RadarEvent[] }[] = [];
  for (const e of events) {
    const month = formatMonth(e.start, locale);
    const last = groups.at(-1);
    if (last?.month === month) last.events.push(e);
    else groups.push({ month, events: [e] });
  }
  return groups;
}

export function categoriesOf(events: RadarEvent[]): string[] {
  return [...new Set(events.map((e) => e.category))].sort();
}
