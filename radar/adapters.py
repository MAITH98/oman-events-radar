"""Source adapters. Each adapter turns one kind of public source into Events.

Adapter types (set as "type" in sources.json):
  ical      - any .ics / ?ical=1 calendar feed
  wp_tribe  - WordPress "The Events Calendar" REST API (/wp-json/tribe/events/v1/events)
  jsonld    - pages with structured event data: schema.org Event markup, "add to calendar"
              links (Google, Outlook) and linked .ics files; optionally follows detail
              links on a listing page that match "link_pattern"
  page_watch- organiser/venue pages without any feed: dates written in the page
              text become tier-D leads; the page hash flags changes for review
  csv       - a local CSV (seed list or community submissions)
  rohm, platinumlist, programme, festive_pages - single-site readers, see radar/sites.py

Every adapter is called as adapter(fetcher, src, ctx): `src` is its sources.json entry, `ctx` a Context with
today's date and the repository root.
"""

import csv
import dataclasses
import datetime as dt
import hashlib
import html
import json
import logging
import re
import urllib.parse

from . import sites
from .dates import find_dates, parse_date, parse_time
from .model import Event, names_an_event
from .pages import elements, page_text_lines
from .text import clean

log = logging.getLogger(__name__)


@dataclasses.dataclass(frozen=True)
class Context:
    """What an adapter may need besides its source entry: the run's date and the repository root (for local CSVs)."""
    today: dt.date
    root: str = "."


# ---------- iCal ----------

def _ical_unescape(v):
    return v.replace("\\n", "\n").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\")


def parse_ical(text, source):
    lines = []
    for raw in text.replace("\r\n", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        else:
            lines.append(raw)
    events, cur = [], None
    for line in lines:
        if line == "BEGIN:VEVENT":
            cur = {}
        elif line == "END:VEVENT" and cur is not None:
            start = parse_date(cur.get("DTSTART"))
            if start and cur.get("SUMMARY"):
                end = parse_date(cur.get("DTEND"))
                # DTEND for all-day events is exclusive
                if end and "T" not in cur.get("DTSTART", "") and end > start:
                    end -= dt.timedelta(days=1)
                events.append(Event(
                    title=clean(_ical_unescape(cur["SUMMARY"])), start=start,
                    start_time=parse_time(cur.get("DTSTART")), end_time=parse_time(cur.get("DTEND")),
                    end=end if end and end != start else None,
                    venue=clean(_ical_unescape(cur.get("LOCATION", ""))),
                    url=cur.get("URL", ""), description=clean(_ical_unescape(cur.get("DESCRIPTION", "")), 400),
                    source=source))
            cur = None
        elif cur is not None and ":" in line:
            key, val = line.split(":", 1)
            cur[key.split(";", 1)[0]] = val
    return events


def ical(fetcher, src, ctx):
    return parse_ical(fetcher.get(src["url"]), src["name"])


# ---------- WordPress The Events Calendar ----------

def wp_tribe(fetcher, src, ctx):
    today = ctx.today
    url = src["url"] + ("&" if "?" in src["url"] else "?") + urllib.parse.urlencode(
        # from 45 days back: an event already under way is still listed (its start is before today)
        {"per_page": 50, "start_date": (today - dt.timedelta(days=45)).isoformat()})
    events, pages = [], 0
    while url and pages < src.get("max_pages", 5):
        data = json.loads(fetcher.get(url))
        for e in data.get("events", []):
            venue = e.get("venue") or {}
            organizer = e.get("organizer") or []
            events.append(Event(
                title=clean(e.get("title")), start=parse_date(e.get("start_date")),
                start_time=parse_time(e.get("start_date")), end_time=parse_time(e.get("end_date")),
                end=parse_date(e.get("end_date")),
                venue=clean(venue.get("venue", "") if isinstance(venue, dict) else ""),
                city=src.get("city", ""),
                organizer=clean(organizer[0].get("organizer", "")) if organizer else "",
                organizer_url=(organizer[0].get("website", "") or "") if organizer else "",
                url=e.get("website") or e.get("url", ""),
                description=clean(e.get("excerpt") or e.get("description"), 400),
                ticket_price=clean(e.get("cost", "")), source=src["name"]))
        url, pages = data.get("next_rest_url"), pages + 1
    return [e for e in events if e.start]


# ---------- schema.org JSON-LD ----------

def _walk(node):
    """Event nodes, in document order. A stack, not recursion: a hostile page can nest a block thousands deep."""
    stack = [node]
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            stack.extend(reversed(node))
        elif isinstance(node, dict):
            t = node.get("@type", "")
            types = t if isinstance(t, list) else [t]
            if any(str(x).endswith("Event") for x in types):
                yield node
            stack.extend(node[k] for k in reversed(("@graph", "itemListElement", "item", "mainEntity", "subEvent"))
                         if k in node)


def _text(v):
    if isinstance(v, list):
        v = v[0] if v else ""
    if isinstance(v, dict):
        return v.get("name") or v.get("streetAddress") or v.get("addressLocality") or ""
    return v or ""


def parse_jsonld(page, source, base_url=""):
    events = []
    for _, cs, ce, _ in elements(page, ("script",), attrs_with="application/ld+json"):
        block = page[cs:ce]
        try:
            data = json.loads(block.strip())
        except (ValueError, RecursionError):           # RecursionError: hostile nesting ([[[[…]]]])
            continue
        for node in _walk(data):
            start = parse_date(node.get("startDate"))
            if not start or not node.get("name"):
                continue
            loc = node.get("location") or {}
            if isinstance(loc, list):
                loc = loc[0] if loc else {}
            address = loc.get("address", {}) if isinstance(loc, dict) else {}
            offers = node.get("offers") or {}
            if isinstance(offers, list):
                offers = offers[0] if offers else {}
            price = ""
            if isinstance(offers, dict) and offers.get("price") not in (None, ""):
                price = f"{offers.get('price')} {offers.get('priceCurrency', '')}".strip()
                try:
                    if float(offers.get("price")) == 0:
                        price = "Free"
                except (TypeError, ValueError):
                    pass
            end = parse_date(node.get("endDate"))
            org = node.get("organizer")
            org = org[0] if isinstance(org, list) and org else org
            org_url = org.get("url", "") if isinstance(org, dict) else ""
            events.append(Event(
                title=clean(node["name"]), start=start, end=end if end and end != start else None,
                start_time=parse_time(node.get("startDate")), end_time=parse_time(node.get("endDate")),
                venue=clean(_text(loc)),
                city=clean(address.get("addressLocality", "") if isinstance(address, dict) else _text(address)),
                organizer=clean(_text(node.get("organizer"))),
                organizer_url=org_url if isinstance(org_url, str) else "",
                status_hint=str(node.get("eventStatus", "")).rsplit("/", 1)[-1],
                url=urllib.parse.urljoin(base_url, _text(node.get("url")) or base_url),
                description=clean(node.get("description"), 400),
                ticket_price=price, source=source))
    return events


# ---------- any structured event data on a page ----------

_GCAL = re.compile(r"""https?://(?:calendar\.google\.com/calendar/(?:render|event)|www\.google\.com/calendar/(?:render|event))\?[^"'\s<>]+""")
_OUTLOOK = re.compile(r"""https?://outlook\.(?:live|office)\.com/[^"'\s<>]*?\?[^"'\s<>]*startdt=[^"'\s<>]+""")
_ICS_LINK = re.compile(r"""href=["']([^"']+?(?:\.ics|[?&]ical=1|/ical/?)(?:\?[^"']*)?)["']""", re.I)


def _query(link):
    return {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(html.unescape(link)).query).items()}


def _stamp(value):
    """Calendar-link time stamps: 20261210 (all day) or 20261210T153000Z (UTC) or 20261210T193000 (local)."""
    value = (value or "").strip()
    return parse_date(value), parse_time(value)


def calendar_links(page, source, url, local_times=False):
    """"Add to calendar" buttons carry an event's own dates: Google (action=TEMPLATE, text, dates=start/end) and
    Outlook (subject, startdt, enddt). Google's all-day end date is exclusive. `local_times`: the site writes Muscat
    wall-clock times but marks them UTC ("…T160000Z" for a 4 pm start, seen on experienceoman.om)."""
    fix = (lambda v: v.rstrip("Z")) if local_times else (lambda v: v)
    events = []
    for link in _GCAL.findall(page):
        q = _query(link)
        if q.get("action", "TEMPLATE").upper() != "TEMPLATE" or "/" not in q.get("dates", "") or not q.get("text"):
            continue
        a, b = (fix(x) for x in q["dates"].split("/", 1))
        (start, t1), (end, t2) = _stamp(a), _stamp(b)
        if end and "T" not in b and start and end > start:
            end -= dt.timedelta(days=1)
        if start:
            events.append(Event(title=clean(q["text"]), start=start, end=end if end and end != start else None,
                                start_time=t1, end_time=t2, venue=clean(q.get("location", ""), 120), url=url,
                                description=clean(q.get("details", ""), 300), source=source))
    for link in _OUTLOOK.findall(page):
        q = _query(link)
        (start, t1), (end, t2) = _stamp(fix(q.get("startdt", ""))), _stamp(fix(q.get("enddt", "")))
        if start and q.get("subject"):
            events.append(Event(title=clean(q["subject"]), start=start, end=end if end and end != start else None,
                                start_time=t1, end_time=t2, venue=clean(q.get("location", ""), 120), url=url,
                                source=source))
    return events


def parse_structured(page, source, url, fetcher=None, local_times=False):
    """Every kind of machine-readable event data on a page: schema.org Event (JSON-LD), "add to calendar" links,
    and .ics files it links to on the same site (when a fetcher is given). One event per title and start date."""
    events = parse_jsonld(page, source, url) + calendar_links(page, source, url, local_times)
    if fetcher is not None:
        host = urllib.parse.urlsplit(url).hostname
        for link in list(dict.fromkeys(_ICS_LINK.findall(page)))[:3]:
            link = urllib.parse.urljoin(url, html.unescape(link))
            if urllib.parse.urlsplit(link).hostname != host:
                continue
            try:
                events += [dataclasses.replace(e, url=e.url or url) for e in parse_ical(fetcher.get(link), source)]
            except Exception as exc:  # a broken calendar file must not stop the page
                log.warning("  ! %s: %s", link, exc)
    seen, out = set(), []
    for e in events:
        key = (clean(e.title).lower(), e.start)
        if key not in seen:
            seen.add(key)
            out.append(e)
    return out


def jsonld(fetcher, src, ctx):
    page = fetcher.get(src["url"])
    local = src.get("local_times", False)
    events = parse_structured(page, src["name"], src["url"], fetcher, local)
    for more in src.get("more_urls", []):           # further listing pages ("?page=2" …)
        try:
            events += parse_structured(fetcher.get(more), src["name"], more, fetcher, local)
        except Exception as exc:  # one broken page must not stop the run
            log.warning("  ! %s: %s", more, exc)
    pattern = src.get("link_pattern")
    if pattern:
        links = []
        for link in re.findall(pattern, page):
            link = urllib.parse.urljoin(src["url"], link)
            if link not in links:
                links.append(link)
        for link in links[: src.get("max_details", 20)]:
            try:
                events += parse_structured(fetcher.get(link), src["name"], link)
            except Exception as exc:  # one broken page must not stop the run
                log.warning("  ! %s: %s", link, exc)
    return events


# ---------- page watch (organiser / venue pages with no feed) ----------

_PLACE_WORDS = {"muscat", "oman", "sultanate", "of", "the", "ocec", "venue", "date", "dates", "location",
                "convention", "exhibition", "centre", "center", "&", "and", "مسقط", "عمان", "سلطنة"}


_UI_TEXT = re.compile(r"^(visit|register|book|read|learn|view|see|more|click|download|buy|get|join|apply|"
                      r"contact|subscribe|share|home|menu|tickets?)\b", re.I)


# Times ("08:00 AM") and generic section labels ("INDUSTRY NEWS") are not event titles.
_LABEL = re.compile(r"^(\d{1,2}[:.]\d{2}\s*(am|pm)?|(latest|industry|press|media)?\s*(news|events?|updates?|"
                    r"announcements?|highlights|calendar|agenda|programme|program))$", re.I)


def _only_places(title):
    """True for titles that are only place names, dates or button text ("VISIT WEBSITE")."""
    words = re.findall(r"[\w&]+", title.lower())
    return (not words or all(w in _PLACE_WORDS or w.isdigit() for w in words)
            or bool(_UI_TEXT.match(title.strip())) or bool(_LABEL.match(title.strip())))


_DATE_TEXT = re.compile(r"[\d٠-٩]{1,2}\s*[-–]?\s*[\d٠-٩]{0,2}\s+\S+\s+20\d{2}"
                        r"|\S+\s+\d{1,2}(\s*[-–]\s*\d{1,2})?,?\s+20\d{2}")


def _strip_dates(line):
    return clean(_DATE_TEXT.sub("", line)).strip(" -–|:,")


def page_watch(fetcher, src, ctx):
    """Every line that contains an explicit date and names an event becomes a lead; the title is that line with
    the date removed, or the previous line when the line is only a date."""
    page = fetcher.get(src["url"])
    src["_hash"] = hashlib.sha1("\n".join(page_text_lines(page)).encode()).hexdigest()[:16]
    events = parse_structured(page, src["name"], src["url"], fetcher)
    lines = page_text_lines(page)
    for i, line in enumerate(lines):
        if len(line) > 220:
            continue
        for start, end, _ in find_dates(line)[:1]:
            title = _strip_dates(line)
            if _only_places(title) and i:
                title = _strip_dates(lines[i - 1])
            if 6 <= len(title) <= 90 and len(title.split()) <= 12 and not _only_places(title) and names_an_event(title):
                events.append(Event(title=title, start=start, end=end, url=src["url"],
                                    organizer=src.get("organizer", ""), venue=src.get("venue", ""),
                                    city=src.get("city", ""), source=src["name"]))
    return events


# ---------- CSV (seed list, community submissions) ----------

def csv_file(fetcher, src, ctx):
    path = src["path"] if src["path"].startswith("/") else f"{ctx.root}/{src['path']}"
    year = src.get("default_year", dt.date.today().year)
    events = []
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            row = {k.strip().upper(): (v or "").strip() for k, v in row.items() if k}
            title = row.get("EVENT")
            start = parse_date(row.get("START DATE"), year)
            url = row.get("WEBSITE", "")
            if not title and url and src.get("follow_links"):
                # Community submission with only a link: read its schema.org markup.
                try:
                    events += parse_structured(fetcher.get(url), src["name"], url, fetcher)
                except Exception as exc:
                    log.warning("  ! %s: %s", url, exc)
                continue
            if not (title and start):
                continue
            end = parse_date(row.get("END DATE"), year)
            events.append(Event(
                title=clean(title), start=start, end=end if end and end != start else None,
                venue=clean(row.get("AVENUE")), organizer=clean(row.get("ORGANIZED BY")),
                audience=clean(row.get("ORGANIZED FOR")), url=url,
                description=clean(row.get("GENERAL INFO"), 400),
                ticket_deadline=row.get("TICKET DEADLINE", ""), ticket_price=row.get("TICKET PRICE", ""),
                source=src["name"], city=src.get("city", "")))
    return events


ADAPTERS = {"ical": ical, "wp_tribe": wp_tribe, "jsonld": jsonld, "page_watch": page_watch, "csv": csv_file,
            "rohm": sites.rohm, "platinumlist": sites.platinumlist, "programme": sites.programme,
            "festive_pages": sites.festive_pages}
