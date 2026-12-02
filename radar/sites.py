"""Readers for single sites whose pages need their own rules (registered in adapters.ADAPTERS like the generic ones):

  rohm          - Royal Opera House Muscat's upcoming-performances page (season data in its page script)
  platinumlist  - a Platinumlist city page and its event pages (times from the "add to calendar" link)
  programme     - one article that lists a whole season (dates per clause, year carried forward)
  festive_pages - hotels' New Year's Eve pages (this season's year → event; no year → expected; older → skipped)

Every reader takes (fetcher, src, ctx) and returns Events.
"""

import datetime as dt
import html
import json
import logging
import re
import urllib.parse

from .dates import find_dates, parse_date, parse_time, range_dates
from .model import Event
from .pages import page_text_lines, read_article
from .text import clean, latin_digits

log = logging.getLogger(__name__)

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


def rohm(fetcher, src, ctx):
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


def platinumlist(fetcher, src, ctx):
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
            log.warning("  ! %s: %s", link, exc)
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
    meta, body = read_article(page)
    ref = published or parse_date(meta.get("article:published_time", "")) or dt.date.today()
    label = src.get("label", "")
    events = []
    for sentence in re.split(r"[.؛]\s*", latin_digits(body)):
        years = [int(y) for y in re.findall(r"\b(20\d{2})\s*م?", sentence)]
        year, prev_month, previous = (years[0] if years else ref.year), None, ""
        for clause in re.split(r"،\s*", sentence):
            if re.search(r"(?:يبدأ|ويبدأ)\s+البرنامج|البرنامج\s+في|^\s*و?(?:يستمر|تستمر|تتواصل|يتواصل)\b", clause):
                previous = clause
                continue
            explicit = find_dates(clause)
            across = range_dates(clause, dt.date(year, 6, 30))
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
                ranges = range_dates(clause, dt.date(year, 6, 30))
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


def programme(fetcher, src, ctx):
    return parse_programme(fetcher.get(src["url"]), src)


# ---------- hotels' New Year's Eve pages ----------

def festive_pages(fetcher, src, ctx):
    """Each hotel's festive page, read for this season's New Year's Eve: a page naming this season's year (or the next)
    gives an event on 31 December; a page with no year gives an "Expected" item; a page naming only an older year is
    last season's and is skipped. Copyright lines do not count as a year."""
    today = ctx.today
    season = today.year if today.month >= 3 else today.year - 1         # the coming 31 December
    events = []
    for page in src.get("pages", []):
        try:
            lines = [l for l in page_text_lines(fetcher.get(page["url"])) if not re.search(r"©|copyright", l, re.I)]
        except Exception as exc:  # one hotel's page failing must not stop the others
            log.warning("  ! %s: %s", page["url"], type(exc).__name__)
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
