"""Omani newspapers: find event stories, open each article once, and read the
event details written in it — all with fixed rules (keywords, regular expressions,
a venue alias list). No AI.

Flow per run:
  feeds → items whose title/summary contain event words (EN + AR), minus wire copy,
          off-topic headlines (markets, sport, weather, retail) and stories set abroad
        → article page fetched once (remembered in data/state/news_state.json); opinion/sport sections dropped
        → stories about the same event folded into one (the others listed under "also")
        → dates, venue, organiser and event name extracted from the text
        → docs/news.json  +  dated future events become tier-D leads in the radar
"""

import datetime as dt
import email.utils
import hashlib
import re
import urllib.parse

from . import export
from .dates import pick_dates
from .model import REMOVED, Event, normalize_title
from .pages import elements, feed_items, read_article
from .places import canonical_venue
from .text import EN_MONTH, clean, has_word, mentions_place

# ---------- feed items ----------

def _pub_date(raw):
    if not raw:
        return None
    try:
        return email.utils.parsedate_to_datetime(raw).date()
    except (TypeError, ValueError):
        m = re.match(r"(\d{4})-(\d{2})-(\d{2})", raw.strip())
        return dt.date(*map(int, m.groups())) if m else None


_DATELINE_EN = re.compile(r"^\s*([A-Z][A-Z .'-]{2,30}?)\s*(?::|,\s*[A-Z]{3}\b)")
_DATELINE_AR = re.compile(r"^\s*\(?([^\s\-–:()]+(?:\s[^\s\-–:()]+)?)\)?\s*[-–:]")


def dateline(summary, lang):
    """The place a story was filed from ("SAMARKAND: …", "لندن – …"), when it starts with one."""
    m = (_DATELINE_EN if lang == "en" else _DATELINE_AR).match(summary or "")
    return m.group(1).strip() if m else ""


def screen(title, summary, lang, ncfg):
    """Why a feed item is not Omani event news (a short reason), or "" when it may be.
    Fixed rules, in order: headline shape, event words, wire copy, off-topic headline, and place."""
    text = f"{title} {summary}"
    if len(title.split()) < 3:
        return "caption"                      # "Art" — a photo caption, not a story
    strong = ncfg.get("keywords_en", []) + ncfg.get("keywords_ar", [])
    title_only = ncfg.get("title_only_en", []) + ncfg.get("title_only_ar", [])
    if not (has_word(text, strong) or has_word(title, title_only)):
        return "no event word"
    if has_word(text, ncfg.get("wire_markers", [])):
        return "wire"                         # agency copy about elsewhere (Reuters, AFP, الوكالات)
    if has_word(title, ncfg.get("exclude_title_en", []) + ncfg.get("exclude_title_ar", [])):
        return "off-topic"
    foreign = ncfg.get("foreign_places", [])
    oman = ncfg.get("oman_places", [])
    line = dateline(summary, lang)
    if mentions_place(title, foreign) or (line and mentions_place(line, foreign)):
        return "abroad"
    if mentions_place(summary, foreign) and not mentions_place(text, oman):
        return "abroad"
    return ""


def sections(page, url=""):
    """Section names of an article: breadcrumb links (e.g. Alroya "المقالات") and URL path parts
    (e.g. Oman Observer /article/123/business/markets/…)."""
    names = []
    for _, cs, ce, _ in elements(page or "", ("nav", "ol", "ul", "div"), closers=("nav", "ol", "ul", "div"),
                                 attrs_with="breadcrumb"):
        crumbs = page[cs:ce]
        names += [clean(crumbs[s:e]) for _, s, e, _ in elements(crumbs, ("a",))]
        break
    names += [p for p in re.findall(r"/article/\d+/([a-z-]+(?:/[a-z-]+)?)/", url)]
    return [n for n in names if n]


def _tokens(text):
    t = re.sub(r"[\u064B-\u0652]", "", (text or "").lower())          # Arabic diacritics
    t = t.translate(str.maketrans("أإآة", "اااه"))
    words = re.findall(r"[\w']+", t)
    stop = {"the", "of", "in", "and", "to", "for", "with", "on", "at", "a", "an", "is", "its", "في", "من", "على", "إلى", "الى", "عن", "مع", "التي", "الذي"}
    return {w for w in words if len(w) > 2 and w not in stop and not w.isdigit()}


def _overlap(a, b):
    a, b = _tokens(a), _tokens(b)
    return len(a & b) / min(len(a), len(b)) if len(a) >= 3 and len(b) >= 3 else 0.0


def same_story(x, y):
    """Two articles cover the same event: same language, published within 5 days, and the same event
    (name + start) or near-identical headline or opening."""
    if x["lang"] != y["lang"]:
        return False
    if abs((dt.date.fromisoformat(x["published"]) - dt.date.fromisoformat(y["published"])).days) > 5:
        return False
    ex, ey = x.get("event"), y.get("event")
    if ex and ey and ex["start"] == ey["start"] and normalize_title(ex["name"]) == normalize_title(ey["name"]):
        return True
    lead = lambda a: re.sub(r"^.{0,40}?[-–:]\s*", "", a.get("summary", ""), count=1)[:160]
    return _overlap(x["title"], y["title"]) >= 0.6 or _overlap(lead(x), lead(y)) >= 0.7


def fold_duplicates(articles):
    """Keep the newest article per event; the others are listed under its "also"."""
    kept = []
    for art in articles:                     # newest first
        twin = next((k for k in kept if same_story(k, art)), None)
        if twin is None:
            kept.append(art)
            continue
        twin.setdefault("also", []).append({"source": art["source"], "url": art["url"], "title": art["title"]})
        if not twin.get("event") and art.get("event"):
            twin["event"] = art["event"]
    return kept


def picture(meta, base):
    """The story's own picture as published for link previews (og:image, then twitter:image): an absolute
    http(s) URL, or ""."""
    raw = (meta.get("og:image") or meta.get("og:image:url") or meta.get("twitter:image") or "").strip()
    if not raw:
        return ""
    url = urllib.parse.urljoin(base, raw)
    return url if urllib.parse.urlsplit(url).scheme in ("http", "https") and len(url) <= 600 else ""


# ---------- what the article says ----------

_ORG_EN = re.compile(r"\b(?:organi[sz]ed|hosted|held)\s+by\s+(?:the\s+)?([A-Z][\w&'.-]*(?:\s+(?:of|for|and|&|the|[A-Z][\w&'.-]*)){0,8})")
_ORG_AR = re.compile(r"(?:تنظمه|تنظمها|ينظمه|ينظمها|بتنظيم(?:\s+من)?|تنظيم)\s+([^\n،.:؛]{3,60})")
_NAME_EN = re.compile(
    r"((?:(?:the\s+)?\d{1,2}(?:st|nd|rd|th)\s+)?(?:[A-Z][\w&'’-]*\s+){1,7}"
    r"(?:Summit|Forum|Conference|Expo|Exhibition|Festival|Week|Hackathon|Awards|Show|Symposium|Congress|Fair|Meetup|Bootcamp)"
    r"(?:\s+(?:20\d{2}|[A-Z][\w&'-]*)){0,2})")
_NAME_AR = re.compile(r"((?:ال)?(?:مؤتمر|معرض|ملتقى|منتدى|مهرجان|هاكاثون|أسبوع|قمة|جائزة|ندوة|كونجرس)\s+[^\n،.:؛\"«»]{3,60})")
_QUOTED = re.compile(r"[«\"“]([^»\"”]{4,80})[»\"”]")
_KIND_QUOTED_AR = re.compile(r"(مؤتمر|معرض|ملتقى|منتدى|مهرجان|هاكاثون|أسبوع|قمة|جائزة|ندوة|كونجرس|حلقة عمل)\s*[«\"“]([^»\"”]{3,80})[»\"”]")


def _name_in(text, lang):
    if lang == "en":
        m = _NAME_EN.search(text)
        return clean(re.sub(r"^the\s+", "", m.group(1), flags=re.I)) if m else ""
    kq = _KIND_QUOTED_AR.search(text)
    if kq:
        return clean(f"{kq.group(1)} {kq.group(2)}")      # ندوة "جنوب الباطنة في ذاكرة التاريخ العُماني"
    q = _QUOTED.search(text)
    if q and any(k in q.group(1) for k in ("مؤتمر", "معرض", "ملتقى", "منتدى", "مهرجان", "هاكاثون", "أسبوع", "قمة", "كونجرس")):
        return clean(q.group(1))
    m = _NAME_AR.search(text)
    return clean(" ".join(m.group(1).split()[:7])) if m else ""


# "Conference of audiovisuals from December 7 to 9": the dates are already in the record, not part of the name
_TRAILING_DATE = re.compile(r"\s+(?:on|from|between|starting|until|in)\s+(?:\d{1,2}\s+)?" + EN_MONTH + r"(?:\s+\d{1,2})?(?:\s*(?:-|–|to|and)\s*\d{1,2})?(?:,?\s+20\d{2})?\s*$", re.I)


# "MCBS to Host International Conference …": the capitalised verb is part of the headline, not of the name
_GENERIC_FIRST = {"international", "literary", "annual", "regional", "national", "global", "cultural", "scientific",
                  "medical", "public", "open", "grand", "first", "second", "third", "new", "special", "youth", "women",
                  "community", "technical", "academic", "educational", "the", "a", "an", "host", "hold"}
_LEADING_VERB = re.compile(r"^(?:(?:oman|muscat|sultanate)\s+)?(?:to\s+)?(?:hosts?|holds?|organi[sz]es?|launch(?:es)?|opens?|"
                           r"announces?|unveils?|kicks?\s+off)\s+", re.I)
# "Duqm Sports Forum Begins" / "Sohar Festival set to open on Nov 19 with …": the headline's news, not the name
_HEADLINE_TAIL = re.compile(r"\s+(?:(?:is\s+)?set\s+to\s+(?:open|begin|start|kick\s+off|return)|begins|opens|starts|kicks\s+off|"
                            r"concludes|ends|continues|gets\s+under\s*way|launched|returns)\b.*$", re.I)


def event_name(title, body, lang):
    """Best rule-based guess of the event's own name; falls back to the headline.
    When the article body names the same event more fully ("3rd … 2026"), the fuller name wins.
    An English name of two words or fewer ("Literary Forum", "International Conference") says less than the
    headline, which is used instead."""
    from_title, from_body = _name_in(title, lang), _name_in(body[:1500], lang)
    if from_title and from_body and normalize_title(from_title) in normalize_title(from_body):
        name = from_body
    else:
        name = from_title or from_body
    name = _HEADLINE_TAIL.sub("", _LEADING_VERB.sub("", name)) if lang == "en" else name
    headline = _HEADLINE_TAIL.sub("", _LEADING_VERB.sub("", _TRAILING_DATE.sub("", clean(title)))) if lang == "en" \
        else _TRAILING_DATE.sub("", clean(title))
    # "Forum" / "Literary Forum" / "International Conference" say less than the headline; "Sohar Festival" is a name
    if not name or (lang == "en" and (len(name.split()) == 1 or
                                      (len(name.split()) == 2 and name.split()[0].lower() in _GENERIC_FIRST))):
        return headline or clean(title)
    return name


def in_oman(text, ncfg):
    """True when a story names a place in Oman ("MUSCAT:", "عبري-", "Wilayat of Al Awabi")."""
    return mentions_place(text, ncfg.get("oman_places", []))


def find_organizer(text, lang):
    m = (_ORG_EN if lang == "en" else _ORG_AR).search(text)
    return clean(m.group(1))[:80] if m else ""


# ---------- collection ----------

RULES_VERSION = 9  # bump when extraction rules change: cached articles are then read again

def collect(fetcher, cfg, state, today):
    """Returns (articles, events). `state` maps article url → cached extraction."""
    ncfg = cfg.get("news", {})
    skip_sections = ncfg.get("exclude_sections", [])
    aliases = cfg.get("venue_aliases", {})
    budget = ncfg.get("max_new_articles_per_run", 40)
    keep = today - dt.timedelta(days=ncfg.get("keep_days", 45))
    report = []

    candidates = []
    for feed in ncfg.get("feeds", []):
        try:
            items = list(feed_items(fetcher.get(feed["url"])))
        except Exception as exc:  # one paper failing must not stop the others
            report.append((f"news:{feed['name']}", 0, f"{type(exc).__name__}: {str(exc)[:80]}"))
            continue
        kept = 0
        for title, link, desc, pub in items:
            title, desc = clean(title), clean(desc, 400)
            link = (link or "").strip()
            published = _pub_date(pub)
            if not link or not title or (published and published < keep):
                continue
            if not screen(title, desc, feed["lang"], ncfg):
                candidates.append((feed, title, link, desc, published))
                kept += 1
        report.append((f"news:{feed['name']}", kept, ""))

    # Stories that have left their feed (papers rotate them within a day or two) still announce their event:
    # keep reading them from the cache while it remembers them, through today's screening rules.
    in_feed = {c[2] for c in candidates}
    remembered = [(link, c) for link, c in state.items()
                  if link not in in_feed and (c.get("event") or {}).get("end", "") >= today.isoformat()
                  and c.get("published", "") >= keep.isoformat()]
    for link, c in sorted(remembered, key=lambda lc: lc[1]["published"], reverse=True):
        feed = _feed_for(link, c, ncfg.get("feeds", []))
        if feed:
            candidates.append((feed, c.get("title", ""), link, c.get("summary", ""),
                               dt.date.fromisoformat(c["published"]), True))

    articles, events, fetched = [], [], 0
    seen = set()
    for feed, title, link, desc, published, *remembered in candidates:
        if link in seen:
            continue
        seen.add(link)
        cached = state.get(link)
        stale = cached if cached is not None and cached.get("rules") != RULES_VERSION else None
        if stale:
            cached = None
        if cached is None and fetched < budget:
            fetched += 1
            try:
                page = fetcher.get(link)
                meta, body = read_article(page)
                lang = feed["lang"]
                title = title or clean(meta.get("og:title", ""))
                text = f"{title}\n{meta.get('og:description', '')}\n{body}"
                start, end = pick_dates(text, published, today, lang=lang, title=title)
                cached = {
                    "rules": RULES_VERSION,
                    "checked": today.isoformat(),
                    "title": title,
                    "feed": feed["name"],
                    "sections": sections(page, link),
                    "image": picture(meta, link),
                    "summary": clean(meta.get("og:description") or desc or body[:300], 300),
                    "published": (published or _pub_date(meta.get("article:published_time")) or today).isoformat(),
                    "event": None if not start else {
                        "name": event_name(title, f"{meta.get('og:description', '')}\n{body}", lang),
                        "start": start.isoformat(),
                        "end": (end or start).isoformat(),
                        "venue": canonical_venue(text, aliases),
                        "organizer": find_organizer(text, lang),
                    },
                }
            except Exception:
                # not remembered: a timeout or a blip today must not hide the article for 45 days — read again next run
                cached = stale or {"rules": RULES_VERSION, "checked": today.isoformat(), "summary": desc,
                                   "published": (published or today).isoformat(), "event": None}
            else:
                state[link] = cached
        if cached is None:
            cached = stale  # over budget: the reading under older rules stands until a later run re-reads it
        if cached is None:
            continue  # over budget and never read: read on a later run
        if has_word(" | ".join(cached.get("sections", [])), skip_sections):
            continue  # an opinion column or sport page that mentions an event is not event news
        if remembered:
            title = title or cached.get("title", "")
            ev = cached.get("event")
            if ev and title and not screen(title, cached.get("summary", ""), feed["lang"], ncfg) and ev["end"] >= today.isoformat():
                events.append(Event(
                    title=ev["name"], start=dt.date.fromisoformat(ev["start"]), end=dt.date.fromisoformat(ev["end"]),
                    venue=ev["venue"], organizer=ev["organizer"], url=link, description=cached.get("summary", ""),
                    source=f"news:{feed['name']}", tier=feed.get("tier", "D"), city="",
                    region="Oman" if in_oman(f"{title} {cached.get('summary', '')}", ncfg) else ""))
            continue  # the news page lists what is in the feeds today
        art = {
            "id": hashlib.sha1(link.encode()).hexdigest()[:12],
            "title": title, "url": link, "source": feed["label"], "lang": feed["lang"],
            "published": cached["published"], "summary": cached.get("summary", ""),
            "event": dict(cached["event"]) if cached.get("event") else None,
            "image": cached.get("image", ""),
        }
        articles.append(art)
        ev = art["event"]
        if ev and ev["end"] >= today.isoformat():
            events.append(Event(
                title=ev["name"], start=dt.date.fromisoformat(ev["start"]), end=dt.date.fromisoformat(ev["end"]),
                venue=ev["venue"], organizer=ev["organizer"], url=link, description=art["summary"],
                source=f"news:{feed['name']}", tier=feed.get("tier", "D"), city="",
                region="Oman" if in_oman(f"{title} {art['summary']}", ncfg) else ""))

    # Forget cache entries for articles that dropped out of every feed long ago.
    for url in [u for u, c in state.items() if c.get("checked", "") < keep.isoformat()]:
        state.pop(url, None)
    articles.sort(key=lambda a: a["published"], reverse=True)
    return fold_duplicates(articles), events, report


def _feed_for(link, cached, feeds):
    """The feed a cached article came from: remembered since rules version 5, else the first feed on its site."""
    by_name = {f["name"]: f for f in feeds}
    if cached.get("feed") in by_name:
        return by_name[cached["feed"]]
    host = re.sub(r"^www\.", "", re.sub(r"^https?://([^/]+).*", r"\1", link))
    return next((f for f in feeds if re.sub(r"^www\.", "", re.sub(r"^https?://([^/]+).*", r"\1", f["url"])) == host), None)


def link_to_events(articles, records, same):
    """Attach the radar event id when an article's event matches a published record."""
    for art in articles:
        ev = art.get("event")
        if not ev:
            continue
        probe = Event(title=ev["name"], start=dt.date.fromisoformat(ev["start"]))
        for r in records:
            if r.get("kind") not in ("event", "expected") or r.get("status") == REMOVED:
                continue
            if all(src.startswith("news:") for src in r.get("sources", [])):
                continue  # the story's own lead is not a "match"
            cand = Event(title=r["title"], start=dt.date.fromisoformat(r["start"]), venue=r.get("venue", ""))
            if same(probe, cand) or (normalize_title(ev["name"]) and normalize_title(ev["name"]) == normalize_title(r["title"])):
                ev["matched_event_id"] = r["id"]
                break
    return articles


def write(path, articles, generated_at):
    export.write_json(path, {"schema_version": export.SCHEMA_VERSION, "generated_at": generated_at,
                             "count": len(articles), "articles": articles})
