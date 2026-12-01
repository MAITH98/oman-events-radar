import { useMemo } from "react";
import { data, isRouteErrorResponse, useNavigation, useSearchParams } from "react-router";
import type { Route } from "./+types/calendar";
import { fetchEvents, RadarApiError } from "../features/events/api";
import { readMonth, shiftMonth } from "../features/events/calendar";
import { ApiErrorState } from "../features/events/components/ApiErrorState";
import { EventCard } from "../features/events/components/EventCard";
import { EventFiltersBar } from "../features/events/components/EventFiltersBar";
import { MonthGrid } from "../features/events/components/MonthGrid";
import { PostReminders } from "../features/events/components/PostReminders";
import { categoriesOf, filterEvents, groupByMonth, readFilters } from "../features/events/filters";
import { buildSuggestions } from "../features/events/suggestions";
import { todayInMuscat } from "../features/twin/stats";
import { dict, langFromMatches, useI18n } from "../shared/i18n";
import { PageHeader } from "../shared/ui/PageHeader";
import { Panel } from "../shared/ui/Panel";

export function meta({ matches }: Route.MetaArgs) {
  const t = dict(langFromMatches(matches));
  return [{ title: t.calendar.metaTitle }];
}

export async function loader({}: Route.LoaderArgs) {
  try {
    return { ...(await fetchEvents()), today: todayInMuscat() };
  } catch (err) {
    const status = err instanceof RadarApiError ? err.status : 502;
    throw data(err instanceof RadarApiError ? err.message : "Unexpected error.", { status });
  }
}

/** ?day=YYYY-MM-DD or ?when=today|weekend|month → the dates the agenda covers. The weekend is Thursday to Saturday,
 * the going-out nights in Oman. */
function readRange(params: URLSearchParams, today: string) {
  const iso = (d: Date) => d.toISOString().slice(0, 10);
  const at = (s: string) => new Date(`${s}T00:00:00Z`);
  const fmt = (from: string, to: string) => (locale: string) => {
    const opts: Intl.DateTimeFormatOptions = { weekday: "long", day: "numeric", month: "long", timeZone: "UTC" };
    const a = at(from).toLocaleDateString(locale, opts);
    return from === to ? a : `${a} – ${at(to).toLocaleDateString(locale, opts)}`;
  };
  const day = params.get("day");
  if (day && /^\d{4}-\d{2}-\d{2}$/.test(day)) return { from: day, to: day, label: fmt(day, day) };
  const when = params.get("when");
  const t0 = at(today);
  if (when === "today") return { from: today, to: today, label: fmt(today, today) };
  if (when === "weekend") {
    const back = (t0.getUTCDay() - 4 + 7) % 7;                     // Thursday of this week (Sunday = 0)
    const thu = new Date(t0); thu.setUTCDate(t0.getUTCDate() - (back <= 2 ? back : back - 7));
    const sat = new Date(thu); sat.setUTCDate(thu.getUTCDate() + 2);
    const from = iso(thu) < today ? today : iso(thu);
    return { from, to: iso(sat), label: fmt(from, iso(sat)) };
  }
  if (when === "month") {
    const end = new Date(Date.UTC(t0.getUTCFullYear(), t0.getUTCMonth() + 1, 0));
    return { from: today, to: iso(end), label: fmt(today, iso(end)) };
  }
  return null;
}

export default function Calendar({ loaderData }: Route.ComponentProps) {
  const { t, locale } = useI18n();
  const [params] = useSearchParams();
  const navigation = useNavigation();
  const filters = readFilters(params);
  const month = readMonth(params, loaderData.today);
  const shown = filterEvents(loaderData.events, filters);
  // the agenda starts today: past events only on request; events placed outside Oman stay on the month grid only
  const showPast = params.get("past") === "1";
  const inOman = (e: (typeof shown)[number]) => !e.region || e.region === "Oman" || e.region === "Unknown";
  const range = readRange(params, loaderData.today);
  const agenda = shown.filter((e) => inOman(e) && (range
    ? e.start <= range.to && e.end >= range.from
    : showPast || e.end >= loaderData.today));
  // a day or a range: what starts then first, then the long events already under way
  const groups = range
    ? [{ month: t.calendar.starting, events: agenda.filter((e) => e.start >= range.from) },
       { month: t.calendar.ongoing, events: agenda.filter((e) => e.start < range.from) }].filter((g) => g.events.length)
    : groupByMonth(agenda, locale);
  const linkWith = (changes: Record<string, string | null>) => {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(changes)) {
      if (v === null) next.delete(k);
      else next.set(k, v);
    }
    return `?${next}`;
  };
  const dayHref = (iso: string) => `${linkWith({ day: iso, when: null })}#agenda`;
  const whenLinks: [string | null, string][] = [["today", t.calendar.whenToday], ["weekend", t.calendar.whenWeekend],
    ["month", t.calendar.whenMonth], [null, t.calendar.whenAll]];
  const activeWhen = params.get("day") ? "day" : params.get("when");
  const pastHref = (() => {
    const next = new URLSearchParams(params);
    if (showPast) next.delete("past");
    else next.set("past", "1");
    return `?${next}`;
  })();
  const suggestions = useMemo(
    () => buildSuggestions(loaderData.events, loaderData.today, locale, t.twin.eventsCount, (c) => t.category[c] ?? c),
    [loaderData.events, loaderData.today, locale, t],
  );

  const hrefFor = (m: string) => {
    const next = new URLSearchParams(params);
    next.set("month", m);
    return `?${next}`;
  };

  return (
    // Home's rhythm: cards 16 px apart
    <div className="space-y-4">
      <PageHeader eyebrow={t.calendar.eyebrow} title={t.calendar.title} lead={t.home.intro(loaderData.events.length)}>
        <PostReminders events={loaderData.events} today={loaderData.today} />
      </PageHeader>

      {/* key resets the uncontrolled fields when the URL changes (back/forward buttons) */}
      <EventFiltersBar key={params.toString()} filters={filters} categories={categoriesOf(loaderData.events)}
        keep={params.has("month") ? { month } : {}} suggestions={suggestions} />

      <MonthGrid month={month} events={shown} today={loaderData.today} prevHref={hrefFor(shiftMonth(month, -1))} nextHref={hrefFor(shiftMonth(month, 1))}
        dayHref={dayHref} selected={params.get("day") ?? undefined} />

      {/* quick ranges: short links that wrap on phones (no sideways scrolling) */}
      <nav aria-label={t.calendar.when} className="flex flex-wrap gap-2">
        {whenLinks.map(([w, label]) => {
          const current = (activeWhen ?? null) === w;
          return (
            <a key={label} href={`${linkWith({ when: w, day: null })}#agenda`} aria-current={current ? "page" : undefined}
              className={`inline-flex min-h-11 items-center rounded-full px-4 text-sm ${current ? "bg-accent text-surface" : "neu-raised text-ink hover:text-brand"}`}>
              {label}
            </a>
          );
        })}
      </nav>

      <Panel id="agenda" title={range?.label(locale) ?? t.calendar.agenda}
        sub={<span className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <span aria-live="polite">{navigation.state === "loading" ? t.home.updating : t.home.count(agenda.length)}</span>
          <a href={pastHref} className="text-accent underline-offset-4 hover:underline">{showPast ? t.calendar.hidePast : t.calendar.showPast}</a>
        </span>}>
        {groups.length === 0 ? (
          <p className="well rounded-[var(--radius-card)] p-8 text-center text-muted">{t.home.noMatch}</p>
        ) : (
          <div className="space-y-6">
            {groups.map((g, i) => (
              <section key={g.month} aria-labelledby={`month-${i}`}>
                <h3 id={`month-${i}`} className="mb-3 text-xs font-medium uppercase tracking-[0.16em] text-muted rtl:tracking-normal">{g.month}</h3>
                <ul className="grid auto-rows-fr gap-3 lg:grid-cols-2">
                  {g.events.map((e) => (
                    <li key={e.id} className="min-w-0">
                      <EventCard event={e} />
                    </li>
                  ))}
                </ul>
              </section>
            ))}
          </div>
        )}
      </Panel>
    </div>
  );
}

export function ErrorBoundary({ error }: Route.ErrorBoundaryProps) {
  const { t, lang } = useI18n();
  const message = isRouteErrorResponse(error) && lang === "en" ? String(error.data) : t.common.unexpected;
  return <ApiErrorState message={message} />;
}
