// Dates are calendar days in Muscat ("YYYY-MM-DD"). They are read and formatted in UTC so the pre-rendered page and
// the browser always agree, whatever the visitor's own time zone.

/** "2026-10-26" → that day at 00:00 UTC. */
export function isoDate(iso: string): Date {
  return new Date(`${iso}T00:00:00Z`);
}

/** Today's date in Muscat, "YYYY-MM-DD". */
export function todayInMuscat(): string {
  return new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Muscat" });
}

/** Whole days from `todayIso` to `iso` (negative when it has passed). */
export function daysUntil(iso: string, todayIso: string): number {
  return Math.round((isoDate(iso).getTime() - isoDate(todayIso).getTime()) / 86_400_000);
}

/** "5 Dec" */
export function formatDay(iso: string, locale = "en-GB"): string {
  return isoDate(iso).toLocaleDateString(locale, { day: "numeric", month: "short", timeZone: "UTC" });
}

/** "December 2026" */
export function formatMonth(iso: string, locale = "en-GB"): string {
  return isoDate(iso).toLocaleDateString(locale, { month: "long", year: "numeric", timeZone: "UTC" });
}

/** "5 Dec" or "5 Dec – 7 Dec" */
export function formatRange(start: string, end: string, locale = "en-GB"): string {
  return start === end ? formatDay(start, locale) : `${formatDay(start, locale)} – ${formatDay(end, locale)}`;
}

/** "1 – 4 February 2027", used where the year matters (detail pages). */
export function formatLongRange(start: string, end: string, locale = "en-GB"): string {
  const long = (iso: string) =>
    isoDate(iso).toLocaleDateString(locale, { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
  if (start === end) return long(start);
  const [s, e] = [isoDate(start), isoDate(end)];
  if (s.getUTCFullYear() === e.getUTCFullYear() && s.getUTCMonth() === e.getUTCMonth()) {
    return `${s.getUTCDate()} – ${long(end)}`;
  }
  return `${long(start)} – ${long(end)}`;
}

/** "Saturday 5 December" (with `year`: "Saturday 5 December 2026"). */
export function formatWeekdayLong(iso: string, locale = "en-GB", year = false): string {
  return isoDate(iso).toLocaleDateString(locale, {
    weekday: "long", day: "numeric", month: "long", ...(year ? { year: "numeric" } : {}), timeZone: "UTC",
  });
}
