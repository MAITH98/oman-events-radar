import { data, isRouteErrorResponse, Link } from "react-router";
import type { Route } from "./+types/event";
import { API_BASE, describeSource, fetchEvents, safeUrl, toRouteError } from "../features/events/api";
import { RouteErrorState } from "../features/events/components/ApiErrorState";
import { CategoryBadge, StatusBadge } from "../features/events/components/Badges";
import { EventActions } from "../features/events/components/EventActions";
import { StoryImage } from "../features/events/components/StoryImage";
import { SourceLogo } from "../features/sources/SourceLogo";
import { formatDay, formatLongRange } from "../shared/dates";
import { dict, langFromMatches, useI18n } from "../shared/i18n";
import { Button } from "../shared/ui/Button";
import { HeroCard } from "../shared/ui/HeroCard";
import { Panel } from "../shared/ui/Panel";

export function meta({ loaderData, matches }: Route.MetaArgs) {
  const t = dict(langFromMatches(matches));
  return [{ title: loaderData ? `${loaderData.event.title} — ${t.nav.brand}` : t.event.metaFallback }];
}

export async function loader({ params }: Route.LoaderArgs) {
  let events;
  try {
    ({ events } = await fetchEvents());
  } catch (err) {
    throw toRouteError(err);
  }
  const event = events.find((e) => e.id === params.id);
  if (!event) throw data("not-found", { status: 404 });
  return { event };
}

export default function EventPage({ loaderData }: Route.ComponentProps) {
  const { t, locale } = useI18n();
  const { event } = loaderData;
  const link = safeUrl(event.url);
  const place = [event.venue, event.city].filter(Boolean).join(", ");
  // the published time, when the source gives one (Muscat time)
  const time = event.start_time ? (event.end_time ? `${event.start_time}–${event.end_time}` : event.start_time) : "";
  // the time range keeps left-to-right order inside Arabic text ("10:00–19:00", not reversed)
  const when = time ? <>{formatLongRange(event.start, event.end, locale)} · <span dir="ltr" className="whitespace-nowrap">{time}</span></> : formatLongRange(event.start, event.end, locale);
  // the radar's source ids ("news:omandaily") shown by name, each once
  const sources = [...new Map(event.sources.map((s) => { const d = describeSource(s); return [d.name, d] as const; })).values()];
  const rows: [string, React.ReactNode][] = [
    [t.event.dates, when],
    [t.event.venue, place],
    [t.event.organiser, event.organizer],
    [t.event.tickets, event.ticket_price],
    [t.event.region, event.region ? t.region[event.region] ?? event.region : ""],
  ];

  return (
    // Home's edges and rhythm: full container width, cards 16 px apart
    <article className="space-y-4">
      {/* ---- header: a hero-style card — the event's facts | its picture ---- */}
      <HeroCard as="header" className="grid gap-8 p-5 sm:p-8 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)] lg:items-center">
        <div className="min-w-0">
          <Link to="/calendar" className="inline-flex min-h-11 items-center text-xs font-medium uppercase tracking-[0.2em] text-muted underline-offset-4 hover:text-ink hover:underline rtl:tracking-normal">
            {t.event.back}
          </Link>
          <h1 className="mt-2 text-h1 text-ink [overflow-wrap:anywhere] [text-wrap:balance]"><bdi>{event.title}</bdi></h1>
          <div className="mt-4 flex flex-wrap gap-1.5">
            <CategoryBadge category={event.category} />
            <StatusBadge status={event.status} />
          </div>
          {event.previous_start && <p className="mt-2 text-sm text-alert">{t.event.rescheduledFrom(formatDay(event.previous_start, locale))}</p>}
          <p className="mt-5 text-lead text-ink">{when}</p>
          {place && <p className="mt-1 text-sm text-muted"><bdi>{place}</bdi></p>}
          <EventActions event={event} pageUrl={`${API_BASE}/events/${event.id}`} />
          {event.description && <p className="mt-4 text-sm leading-relaxed text-muted [overflow-wrap:anywhere]"><bdi>{event.description}</bdi></p>}
          {link && (
            <Button variant="primary" href={link} external className="mt-6">
              {t.event.official}
            </Button>
          )}
        </div>
        <figure className="well relative aspect-[4/3] overflow-hidden rounded-card">
          <StoryImage kind="event" id={event.id} fallbackInset="bottom-0" whole />
          <figcaption className="sr-only">{t.event.picture}</figcaption>
        </figure>
      </HeroCard>

      {/* ---- details ---- */}
      <Panel title={t.event.details}>
        <dl className="divide-y divide-line">
          {rows.filter(([, v]) => v).map(([k, v]) => (
            <div key={k} className="grid grid-cols-[8rem_minmax(0,1fr)] gap-3 py-2.5 text-sm">
              <dt className="text-muted">{k}</dt>
              <dd className="text-ink [overflow-wrap:anywhere]"><bdi>{v}</bdi></dd>
            </div>
          ))}
          {sources.length > 0 && (
            <div className="grid grid-cols-[8rem_minmax(0,1fr)] gap-3 py-2.5 text-sm">
              <dt className="text-muted">{t.event.sources}</dt>
              <dd className="flex flex-wrap gap-2">
                {sources.map((s) => (
                  <span key={s.name} className="inline-flex items-center gap-2 rounded-full bg-raised py-0.5 pe-2.5 ps-0.5">
                    <SourceLogo name={s.name} site={s.site} className="h-6 w-6" />
                    <bdi>{s.name}</bdi>
                  </span>
                ))}
              </dd>
            </div>
          )}
        </dl>
      </Panel>
    </article>
  );
}

export function ErrorBoundary({ error }: Route.ErrorBoundaryProps) {
  const { t } = useI18n();
  if (isRouteErrorResponse(error) && error.status === 404) {
    return (
      <div className="hud-panel mx-auto max-w-xl p-6 text-center">
        <h1 className="text-xl font-semibold">{t.event.notFoundTitle}</h1>
        <p className="mt-1 text-sm text-muted">{t.event.notFoundText}</p>
        <Link to="/calendar" className="mt-4 inline-block text-brand underline">{t.event.backHome}</Link>
      </div>
    );
  }
  return <RouteErrorState error={error} />;
}
