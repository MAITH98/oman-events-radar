"""Annual events: a watchlist of events that come back every year (Muscat Nights, UTMB, the Dhofar Marathon …).

For each entry, by rule:
  1. its next edition's expected window comes from its usual start date and length (sources.json "annual");
  2. a current record whose title or description names one of its aliases, with dates near that window, confirms it;
  3. otherwise, when the entry has its own website, the page is read and the date written closest to the window
     (within `slack_days`) becomes the event — a tier-B record from the organiser's own site;
  4. still nothing and less than `alert_weeks` before the window → an alert, and an "Expected – confirm" item.
No AI: aliases, a date window and the existing date parser.
"""

import datetime as dt
import re

from . import adapters
from .model import Event, clean, find_dates


def _named(text, aliases):
    low = (text or "").lower()
    return any((re.search(r"(?<!\w)" + re.escape(a.lower()) + r"(?!\w)", low) if a.isascii() else a in text)
               for a in aliases)


def next_window(entry, today):
    """The next edition still to come or under way: (start, end) of its usual window."""
    length = max(1, int(entry.get("days", 1)))
    for year in (today.year - 1, today.year, today.year + 1):
        try:
            start = dt.date(year, entry["month"], entry["day"])
        except ValueError:                             # 29 February
            start = dt.date(year, entry["month"], 28)
        end = start + dt.timedelta(days=length - 1)
        if end >= today:
            return start, end
    return None, None


def confirmed_by(records, entry, start, end, slack):
    """Current records that name the event with dates near its window."""
    lo, hi = (start - dt.timedelta(days=slack)).isoformat(), (end + dt.timedelta(days=slack)).isoformat()
    return [r for r in records
            if r.get("kind") == "event" and r.get("status") not in ("Removed", "Cancelled")
            and r["start"] <= hi and r["end"] >= lo
            and _named(f"{r['title']} {r.get('description', '')}", entry["aliases"])]


def dates_on_page(lines, start, slack, aliases=None):
    """The date range written on the event's own page that starts closest to the expected start (within slack).
    With `aliases` (a news list rather than the event's own page), only dates on a line that names the event, or
    within the two lines after such a line, count."""
    best = None
    for i, line in enumerate(lines):
        if aliases and not any(_named(x, aliases) for x in lines[max(0, i - 2):i + 1]):
            continue
        for s, e, _ in find_dates(line):
            gap = abs((s - start).days)
            if gap <= slack and (best is None or gap < best[0]):
                best = (gap, s, e)
    return (best[1], best[2]) if best else (None, None)


MANUAL = re.compile(r"\bmanual entry\b", re.I)


def dates_from_site(page, entry, start, slack):
    """Structured event data on the event's own page first (schema.org, calendar links), then dates in its text."""
    for ev in adapters.parse_structured(page, "annual", entry.get("url", "")):
        if _named(ev.title, entry["aliases"]) and abs((ev.start - start).days) <= slack:
            return ev.start, ev.end
    return dates_on_page(adapters.page_text_lines(page), start, slack,
                         entry["aliases"] if entry.get("near_alias") else None)


def check(fetcher, entries, records, today, offline=False):
    """Returns (events, report). report: one row per entry for the watchlist, with an alert flag."""
    events, report = [], []
    for entry in entries:
        start, end = next_window(entry, today)
        if not start:
            continue
        slack = entry.get("slack_days", 45)
        row = {"entity": entry["name"], "type": "annual event", "expected": f"{start.isoformat()} – {end.isoformat()}",
               "url": entry.get("url", "")}
        hits = confirmed_by(records, entry, start, end, slack)
        # a row the team typed in by hand does not stop the search for an automatic source (it still stops the alert)
        by_hand = [h for h in hits if MANUAL.search(h.get("description", ""))]
        found_by_scraper = [h for h in hits if h not in by_hand]
        if found_by_scraper or (by_hand and not entry.get("url")):
            report.append(dict(row, status="confirmed", by=hits[0]["title"]))
            continue
        found = (None, None)
        if entry.get("url") and not offline:
            try:
                found = dates_from_site(fetcher.get(entry["url"]), entry, start, slack)
            except Exception as exc:                   # the site being down is reported, not fatal
                row["error"] = f"{type(exc).__name__}"
            if found[0] and (found[1] or found[0]) < today:
                found = (None, None)                   # a date already past: a publication date or last year's edition
        if by_hand and not found[0]:
            report.append(dict(row, status="confirmed (added by hand)", by=by_hand[0]["title"],
                               **({"note": f"website: {row['error']}"} if row.get("error") else {})))
            continue
        if found[0]:
            s, e = found
            events.append(Event(title=f"{entry['name']} {s.year}", start=s, end=e, url=entry["url"],
                                venue=entry.get("venue", ""), city=entry.get("city", ""),
                                organizer=entry.get("organizer", ""), source=f"annual:{entry['name']}", tier="B",
                                description=clean(f"Dates read from the event's own website ({entry['url']}).")))
            report.append(dict(row, status="found on its website", dates=f"{s.isoformat()} – {(e or s).isoformat()}"))
            continue
        due = today >= start - dt.timedelta(weeks=entry.get("alert_weeks", 6))
        if row.get("error"):
            # the site could not be read: a different problem from "the site has no dates yet"
            report.append(dict(row, status=f"site unreachable ({row['error']})", alert=due))
            if due:
                events.append(Event(title=f"{entry['name']} {start.year}", start=start, end=end if end != start else None,
                                    venue=entry.get("venue", ""), city=entry.get("city", ""), url=entry.get("url", ""),
                                    source=f"annual:{entry['name']}", tier="D", kind="expected",
                                    description="Annual event: its website could not be read. Usual dates shown; confirm."))
            continue
        if due:
            events.append(Event(title=f"{entry['name']} {start.year}", start=start, end=end if end != start else None,
                                venue=entry.get("venue", ""), city=entry.get("city", ""), url=entry.get("url", ""),
                                source=f"annual:{entry['name']}", tier="D", kind="expected",
                                description="Annual event: no dates found yet for this edition. Usual dates shown; confirm."))
        report.append(dict(row, status="due – no dates found" if due else "not due yet", alert=due))
    return events, report
