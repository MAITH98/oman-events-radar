"""Source adapters. Each adapter turns one kind of public source into Events.

Adapter types (set as "type" in sources.json):
  ical      - any .ics / ?ical=1 calendar feed
  wp_tribe  - WordPress "The Events Calendar" REST API (/wp-json/tribe/events/v1/events)
  jsonld    - pages with structured event data: schema.org Event markup, "add to calendar"
              links (Google, Outlook) and linked .ics files; optionally follows detail
              links on a listing page that match "link_pattern"
  rss_leads - news RSS feeds filtered by event words; dated items become tier-D
              events, undated items go to the lead queue (start=None)
  page_watch- organiser/venue pages without any feed: dates written in the page
              text become tier-D leads; the page hash flags changes for review
  csv       - a local CSV (seed list or community submissions)
  rohm      - Royal Opera House Muscat's upcoming-performances page (season data in its page script)
  platinumlist - a Platinumlist city page and its event pages (times from the "add to calendar" link)
  programme - one article that lists a whole season (dates per clause, year carried forward)
  festive_pages - hotels' New Year's Eve pages (this season's year → event; no year → expected; older → skipped)
"""

import csv
import dataclasses
import datetime as dt
import hashlib
import html
import json
import re
import urllib.parse
import xml.etree.ElementTree as ET

from .model import Event, clean, find_date_range, find_dates, names_an_event, parse_date, parse_time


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


def ical(fetcher, src):
    return parse_ical(fetcher.get(src["url"]), src["name"])


# ---------- WordPress The Events Calendar ----------

def wp_tribe(fetcher, src, today=None):
    today = today or dt.date.today()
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

_LD = re.compile(r"<script[^>]*application/ld\+json[^>]*>(.*?)</script>", re.S | re.I)


def _walk(node):
    if isinstance(node, list):
        for n in node:
            yield from _walk(n)
    elif isinstance(node, dict):
        t = node.get("@type", "")
        types = t if isinstance(t, list) else [t]
        if any(str(x).endswith("Event") for x in types):
            yield node
        for k in ("@graph", "itemListElement", "item", "mainEntity", "subEvent"):
            if k in node:
                yield from _walk(node[k])


def _text(v):
    if isinstance(v, list):
        v = v[0] if v else ""
    if isinstance(v, dict):
        return v.get("name") or v.get("streetAddress") or v.get("addressLocality") or ""
    return v or ""


def parse_jsonld(page, source, base_url=""):
    events = []
    for block in _LD.findall(page):
        try:
            data = json.loads(block.strip())
        except ValueError:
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
                print(f"  ! {link}: {exc}")
    seen, out = set(), []
    for e in events:
        key = (clean(e.title).lower(), e.start)
        if key not in seen:
            seen.add(key)
            out.append(e)
    return out


def jsonld(fetcher, src):
    page = fetcher.get(src["url"])
    local = src.get("local_times", False)
    events = parse_structured(page, src["name"], src["url"], fetcher, local)
    for more in src.get("more_urls", []):           # further listing pages ("?page=2" …)
        try:
            events += parse_structured(fetcher.get(more), src["name"], more, fetcher, local)
        except Exception as exc:  # one broken page must not stop the run
            print(f"  ! {more}: {exc}")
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
                print(f"  ! {link}: {exc}")
    return events


# ---------- RSS leads ----------

def rss_leads(fetcher, src):
    """News feeds filtered by event words (the hashtag/keyword vocabulary in sources.json).
    (Google News search RSS is disallowed by its robots.txt, so it is not used.)"""
    urls = list(src.get("urls", [])) + ([src["url"]] if src.get("url") else [])
    must = [k.lower() for k in src.get("must_include", [])]
    events = []
    for url in urls:
        try:
            events += _rss_items(fetcher.get(url), src, must)
        except Exception as exc:  # one feed failing must not hide the others
            print(f"  ! {url}: {type(exc).__name__}: {exc}")
    return events


def _items(text):
    """Yield (title, link, description, pubDate). Falls back to regex for feeds that are not valid XML."""
    try:
        for item in ET.fromstring(text).iter("item"):
            yield item.findtext("title"), item.findtext("link"), item.findtext("description"), item.findtext("pubDate")
        return
    except ET.ParseError:
        pass
    for block in re.findall(r"<item\b.*?</item>", text, re.S):
        def tag(name):
            m = re.search(rf"<{name}[^>]*>(.*?)</{name}>", block, re.S)
            return re.sub(r"^<!\[CDATA\[|\]\]>$", "", m.group(1).strip()) if m else ""
        yield tag("title"), tag("link"), tag("description"), tag("pubDate")


def _rss_items(text, src, must):
    events = []
    for raw_title, link, desc, _pub in _items(text):
        title = clean(raw_title)
        if must and not any(k in title.lower() for k in must):
            continue
        start, end = find_date_range(title + " " + clean(desc))
        # Undated announcements are kept too: they become leads (start=None) for the review queue.
        events.append(Event(title=re.sub(r"\s+-\s+[^-]+$", "", title), start=start, end=end,
                            url=(link or "").strip(), source=src["name"],
                            description=clean(desc, 300), city=src.get("city", "")))
    return events


# ---------- page watch (organiser / venue pages with no feed) ----------

_BLOCK = re.compile(r"</?(p|div|li|h[1-6]|tr|td|section|article|br|span)\b[^>]*>", re.I)


def page_text_lines(page):
    page = re.sub(r"<(script|style|noscript)\b.*?</\1>", " ", page, flags=re.S | re.I)
    lines = [clean(x) for x in _BLOCK.sub("\n", page).split("\n")]
    return [x for x in lines if x]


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


def page_watch(fetcher, src):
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


# ---------- Royal Opera House Muscat (season data in the page script) ----------

_ROHM_DATA = re.compile(r"var\s+PERFORMANCES\s*=\s*(\[.*?\]);\s*\n", re.S)
_ROHM_DATE = re.compile(r"([A-Z][a-z]{2})\s+(\d{1,2})\s+(20\d{2})(?:\s+(\d{1,2}):(\d{2})\s*([AP]M))?")


def _rohm_when(label):
    m = _ROHM_DATE.search(label or "")
    if not m:
        return None, ""
    mon, day, year, hh, mm, ampm = m.groups()
    date = parse_date(f"{day} {mon} {year}")
    if not hh:
        return date, ""
    hour = int(hh) % 12 + (12 if ampm == "PM" else 0)
    return date, f"{hour:02d}:{mm}"


def _title_case(text):
    """'THE NUTCRACKER ON ICE' → 'The Nutcracker on Ice'; mixed-case text is left as written."""
    if not text.isupper():
        return text
    small = {"a", "an", "and", "at", "by", "for", "in", "of", "on", "the", "to", "with"}
    words = text.lower().split()
    return " ".join(w if i and w in small and not words[i - 1].endswith(":") else w[:1].upper() + w[1:]
                    for i, w in enumerate(words))


def rohm(fetcher, src):
    """The upcoming-performances page builds its cards in the browser from a `PERFORMANCES` array: one entry per
    production, with every performance date ("Dec 17 2026  7:00 PM"). One event per production, first to last date.
    Only title, dates, venue, genre and the link are kept (no images or texts)."""
    m = _ROHM_DATA.search(fetcher.get(src["url"]))
    if not m:
        raise ValueError("PERFORMANCES data not found – the page layout changed")
    events = []
    for perf in json.loads(m.group(1)):
        when = sorted(d for d in (_rohm_when(x.get("label")) for x in perf.get("dates") or []) if d[0])
        title = clean(perf.get("title"))
        if not when or not title:
            continue
        # a credit typed after the capitalised title ("SINDBAD: THE OMANI SAILOR Music by Hisham Gabr") is not the title
        # (only after a capitalised part with a real word in it: a mixed-case "A Tribute to …" is left whole)
        credit = re.match(r"^([^a-z]*[A-Z]{2}[^a-z]*?)\s+([A-Z][a-z].*)$", title)
        title, credit = (credit.group(1), credit.group(2)) if credit else (title, "")
        title = _title_case(title)
        venue = _title_case(clean(perf.get("venue")))
        events.append(Event(
            title=title, start=when[0][0], end=when[-1][0] if when[-1][0] != when[0][0] else None,
            start_time=when[0][1], venue=venue, city=src.get("city", "Muscat"),
            organizer="Royal Opera House Muscat", url=perf.get("detailUrl") or src["url"],
            description=" · ".join(x for x in (clean(perf.get("genre")), credit) if x), source=src["name"]))
    return events


# ---------- Platinumlist (ticketing; no schema.org data) ----------

_PL_CAL = re.compile(r"startdt=(\d{8}T\d{6})&(?:amp;)?enddt=(\d{8}T\d{6})&(?:amp;)?subject=([^&\"]+)")
_PL_LOCATION = re.compile(r"[?&](?:amp;)?location=([^&\"]+)")
_PL_DESC = re.compile(r'<meta\s+name="description"\s+content="([^"]*)"', re.I)
_PL_VENUE = re.compile(r"\bat (.+?) in ([A-Z][\w' -]+?)\.")
_PL_PRICE = re.compile(r"start from ([\d.,]+ ?[A-Z]{3})")


def parse_platinumlist(page, source, url):
    """An event page's "add to Outlook calendar" link carries the times (UTC) and the title; the page description
    names the venue and the lowest price. Pages without that link (attractions, tours, open-dated passes) are skipped."""
    m = _PL_CAL.search(page)
    if not m:
        return []
    start, end, subject = m.groups()
    desc = html.unescape((_PL_DESC.search(page) or [None, ""])[1])
    venue = _PL_VENUE.search(desc)
    price = _PL_PRICE.search(desc)
    # without a venue in the description, the calendar link's location ("Oman, Muscat, …") still says where it is
    loc = _PL_LOCATION.search(page[m.start():m.start() + 1500])
    parts = [clean(x) for x in urllib.parse.unquote_plus(loc.group(1)).split(",")] if loc else []   # country, city, address
    place = venue.group(2) if venue else parts[1] if len(parts) > 1 else ""
    where = venue.group(1) if venue else clean(", ".join(parts[2:]), 80)
    return [Event(title=clean(urllib.parse.unquote_plus(subject)), start=parse_date(start + "Z"),
                  end=parse_date(end + "Z"), start_time=parse_time(start + "Z"), end_time=parse_time(end + "Z"),
                  venue=where, city=place, url=url,
                  ticket_price=price.group(1) if price else "", source=source)]


def platinumlist(fetcher, src):
    # event links come as /event-tickets/<id>/<slug> and, for some events, /event-tickets/<slug>
    page = fetcher.get(src["url"])
    links = list(dict.fromkeys(re.findall(src.get("link_pattern", r"https://[a-z]+\.platinumlist\.net/event-tickets/(?:\d+/)?[a-z0-9-]+"), page)))
    events = []
    for link in links[: src.get("max_details", 30)]:
        try:
            for ev in parse_platinumlist(fetcher.get(link), src["name"], link):
                ev.end = ev.end if ev.end and ev.end != ev.start else None
                events.append(ev)
        except Exception as exc:  # one broken page must not stop the run
            print(f"  ! {link}: {exc}")
    return events


# ---------- a season programme in one article (camel racing federation, festival calendars) ----------

_PROG_LEAD = re.compile(r"^(?:(?:و|ف)?(?:حيث|فيما|كما|إضافة\s+إلى|إلى\s+جانب|من\s+بينها|يتضمن\s+البرنامج|يشتمل\s+البرنامج|"
                        r"ويتضمن\s+البرنامج|ويشتمل\s+البرنامج|كذلك|على|يقام|تقام|ويقام|وتقام)\s*)+", re.U)
_PROG_DATES = re.compile(r"\s*(?:المقرر\s+إقامته[ا]?\s+)?(?:خلال\s+(?:الفترة\s+)?)?(?:من\s+)?[\d٠-٩]{1,2}\s.*$")
_PROG_AND = re.compile(r"^و(?=ال|مسابقة|سباق|مهرجان|بطولة|ملتقى|معرض)")
_PROG_KIND = ("مهرجان", "مسابقة", "بطولة", "سباق", "ملتقى", "معرض", "فعالية")


def _programme_name(clause, previous):
    name = clean(_PROG_DATES.sub("", _PROG_LEAD.sub("", clause.strip())))
    name = _PROG_AND.sub("", name)
    if (not name or name.startswith("المقرر")) and previous:            # "…المهرجان السنوي للاتحاد، المقرر إقامته من 3…"
        name = _PROG_AND.sub("", clean(_PROG_LEAD.sub("", previous.strip())))
    return name


def parse_programme(page, src, published=None):
    """One article that lists a season ("… مسابقة المزاينة بولاية بركاء (الفليج) خلال الفترة من 17 إلى 21 يناير"): every
    clause with a date range becomes an event, its name the clause before the dates. Each sentence anchors its own
    year: a date without a year takes the year written in that sentence, moving on a year when the months wrap
    (… 1 to 3 December 2026 … 9 to 13 January 2027). A programme overview ("ويبدأ البرنامج في …") is skipped. Names that
    do not say what they are get the programme's label in front ("السباق الخامس" → "سباقات الهجن الأهلية – السباق الخامس")."""
    from .news import read_article, _range_dates
    from .model import find_dates
    meta, body = read_article(page)
    ref = published or parse_date(meta.get("article:published_time", "")) or dt.date.today()
    label = src.get("label", "")
    events = []
    for sentence in re.split(r"[.؛]\s*", body.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))):
        years = [int(y) for y in re.findall(r"\b(20\d{2})\s*م?", sentence)]
        year, prev_month, previous = (years[0] if years else ref.year), None, ""
        for clause in re.split(r"،\s*", sentence):
            if re.search(r"(?:يبدأ|ويبدأ)\s+البرنامج|البرنامج\s+في|^\s*و?(?:يستمر|تستمر|تتواصل|يتواصل)\b", clause):
                previous = clause
                continue
            explicit = find_dates(clause)
            across = _range_dates(clause, dt.date(year, 6, 30))
            if across and across[0][1] and across[0][1].month != across[0][0].month:
                # "من 29 سبتمبر إلى 1 أكتوبر 2026م": a range across two months, its year from the clause
                y = explicit[0][0].year if explicit else year
                start, end = across[0]
                end = end.replace(year=y)
                start = start.replace(year=y if start.month <= end.month else y - 1)
                year = end.year
            elif explicit:
                start, end, _ = explicit[0]
                year = start.year
            else:
                ranges = _range_dates(clause, dt.date(year, 6, 30))
                if not ranges:
                    previous = clause
                    continue
                start, end = ranges[0]
                start = start.replace(year=year)
                end = end.replace(year=year + (1 if end.month < start.month else 0)) if end else None
                if prev_month and prev_month - start.month >= 6:          # the months wrapped (Dec → Jan): next year
                    start = start.replace(year=year + 1)
                    end = end.replace(year=end.year + 1) if end else None
                    year += 1
            prev_month = (end or start).month
            name = _programme_name(clause, previous)
            previous = clause
            if not name or len(name) < 4:
                continue
            if label and (not any(w in name for w in _PROG_KIND) or len(name.split()) <= 2):
                name = f"{label} – {name}"
            # the sentence names the place ("في ولايتي بركاء وأدم"), so the place list can fill in the city
            events.append(Event(title=name, start=start, end=end if end and end != start else None,
                                url=src["url"], organizer=src.get("organizer", ""), source=src["name"],
                                description=clean(f"{sentence.strip()} — {meta.get('og:title', '')}", 400)))
    return events


def programme(fetcher, src):
    return parse_programme(fetcher.get(src["url"]), src)


# ---------- hotels' New Year's Eve pages ----------

def festive_pages(fetcher, src, today=None):
    """Each hotel's festive page, read for this season's New Year's Eve: a page naming this season's year (or the next)
    gives an event on 31 December; a page with no year gives an "Expected" item; a page naming only an older year is
    last season's and is skipped. Copyright lines do not count as a year."""
    today = today or dt.date.today()
    season = today.year if today.month >= 3 else today.year - 1         # the coming 31 December
    events = []
    for page in src.get("pages", []):
        try:
            lines = [l for l in page_text_lines(fetcher.get(page["url"])) if not re.search(r"©|copyright", l, re.I)]
        except Exception as exc:  # one hotel's page failing must not stop the others
            print(f"  ! {page['url']}: {type(exc).__name__}")
            continue
        years = {int(y) for y in re.findall(r"\b(20\d{2})\b", " ".join(lines))}
        if years and max(years) < season:
            continue                                                    # last season's page
        current = bool(years & {season, season + 1})
        events.append(Event(title=f"New Year's Eve at {page['hotel']}", start=dt.date(season, 12, 31),
                            venue=page.get("venue", page["hotel"]), city=page.get("city", "Muscat"),
                            url=page["url"], organizer=page["hotel"], source=src["name"],
                            kind="event" if current else "expected",
                            description="New Year's Eve programme on the hotel's festive page." if current else
                            "The hotel's festive page names no year yet; usual New Year's Eve programme. Confirm."))
    return events


# ---------- CSV (seed list, community submissions) ----------

SHEET_COLUMNS = ["START DATE", "END DATE", "EVENT", "AVENUE", "ORGANIZED BY", "ORGANIZED FOR",
                 "WEBSITE", "GENERAL INFO", "TICKET DEADLINE", "TICKET PRICE"]


def csv_file(fetcher, src, root="."):
    path = src["path"] if src["path"].startswith("/") else f"{root}/{src['path']}"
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
                    print(f"  ! {url}: {exc}")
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


ADAPTERS = {"ical": ical, "wp_tribe": wp_tribe, "jsonld": jsonld, "rss_leads": rss_leads,
            "page_watch": page_watch, "csv": csv_file, "rohm": rohm,
            "platinumlist": platinumlist, "programme": programme, "festive_pages": festive_pages}
