import { useState } from "react";
import { useI18n } from "../../../shared/i18n";
import type { RadarEvent } from "../types";

const compact = (iso: string) => iso.replaceAll("-", "");
const nextDay = (iso: string) => {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + 1);
  return d.toISOString().slice(0, 10);
};
const icsText = (s: string) => s.replace(/[\\;,]/g, (c) => `\\${c}`).replace(/\n/g, "\\n");

/** "2026-12-05" + "06:30" → "20261205T063000" (Muscat wall-clock time; the calendars are told the zone). */
const stamp = (iso: string, hhmm: string) => `${compact(iso)}T${hhmm.replace(":", "")}00`;

/**
 * What a visitor does next with an event: put it in their calendar (Google, or an .ics file for any calendar app),
 * share it, or get directions. Only the event's public facts go into these links (title, dates, place, page).
 * All-day events: calendar end dates are exclusive, so the day after the last day.
 */
export function EventActions({ event, pageUrl }: { event: RadarEvent; pageUrl: string }) {
  const { t } = useI18n();
  const [copied, setCopied] = useState(false);
  const place = [event.venue, event.city, "Oman"].filter(Boolean).join(", ");
  const end = nextDay(event.end || event.start);
  // with a published time, a timed entry in Muscat time; otherwise all-day (end exclusive: the day after)
  const timed = Boolean(event.start_time);
  const lastDay = event.end || event.start;
  const endTime = event.end_time || event.start_time;
  const gDates = timed
    ? `${stamp(event.start, event.start_time)}/${stamp(lastDay, endTime)}`
    : `${compact(event.start)}/${compact(end)}`;
  const google = new URL("https://calendar.google.com/calendar/render");
  google.search = new URLSearchParams({
    action: "TEMPLATE", text: event.title, dates: gDates, ctz: "Asia/Muscat",
    details: pageUrl, location: place,
  }).toString();
  const now = new Date().toISOString().replace(/[-:]/g, "").replace(/\.\d+Z$/, "Z");
  const ics = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Oman Events Radar//EN", "BEGIN:VEVENT",
    `UID:${event.id}@oman-events-radar`, `DTSTAMP:${now}`,
    ...(timed
      ? [`DTSTART;TZID=Asia/Muscat:${stamp(event.start, event.start_time)}`, `DTEND;TZID=Asia/Muscat:${stamp(lastDay, endTime)}`]
      : [`DTSTART;VALUE=DATE:${compact(event.start)}`, `DTEND;VALUE=DATE:${compact(end)}`]),
    `SUMMARY:${icsText(event.title)}`, `LOCATION:${icsText(place)}`, `URL:${pageUrl}`, "END:VEVENT", "END:VCALENDAR"].join("\r\n");
  // directions: the venue itself (with the country), the city only when there is no venue
  const where = [event.venue || event.city, "Oman"].filter(Boolean).join(", ");
  const maps = `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(where)}`;
  const btn = "neu-raised inline-flex min-h-11 items-center gap-2 rounded-full px-4 text-sm font-medium text-ink transition hover:text-brand";

  const share = async () => {
    try {
      if (navigator.share) {
        await navigator.share({ title: event.title, url: pageUrl });
        return;
      }
      await navigator.clipboard.writeText(pageUrl);
      setCopied(true);
      setTimeout(() => setCopied(false), 2500);
    } catch {
      // the visitor closed the share sheet, or the clipboard is not available: nothing to do
    }
  };

  return (
    <div className="mt-5 flex flex-wrap gap-2">
      <a className={btn} href={google.toString()} target="_blank" rel="noopener noreferrer">{t.event.googleCalendar}</a>
      <a className={btn} href={`data:text/calendar;charset=utf-8,${encodeURIComponent(ics)}`} download={`${event.id}.ics`}>{t.event.icsFile}</a>
      <button type="button" className={btn} onClick={share}>
        <span aria-live="polite">{copied ? t.event.copied : t.event.share}</span>
      </button>
      {(event.venue || event.city) && (
        <a className={btn} href={maps} target="_blank" rel="noopener noreferrer">{t.event.directions}</a>
      )}
    </div>
  );
}
