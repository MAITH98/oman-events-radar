"""The Event and the deterministic rules applied to it once collected: title normalisation, relevance score and
scale, exclusion, de-duplication, confidence, stable ids, status, the recurrence forecast and the post plan.

Everything here is rule-based: regular expressions, keyword weights, fixed point scores and string similarity.
No machine-learning or generative models. Dates live in dates.py, places in places.py, text helpers in text.py.
"""

import dataclasses
import datetime as dt
import difflib
import hashlib
import re

from .places import canonical_venue, locate, place_of
from .text import clean, count_words, is_arabic

# Record statuses: the exact strings are the public API (events.json, the CSV, the ERP feed)
UPCOMING = "Upcoming"
ONGOING = "Ongoing"
RESCHEDULED = "Rescheduled"
CANCELLED = "Cancelled"
PAST = "Past"
REMOVED = "Removed"
LEAD = "Lead – verify"
NEEDS_REVIEW = "Needs review"
EXPECTED = "Expected – confirm"
OCCASION = "Occasion"

# A row the team typed in by hand says so in its description ("Team – manual entry, 1 Dec 2026")
MANUAL_ENTRY = re.compile(r"\bmanual entry\b", re.I)

# Trust tiers:
#   A official venue / organiser / government calendar   B official event website or maintainer-approved
#   C aggregator (allevents, eventbrite)                  D news, page-watch, prediction
TIER_POINTS = {"A": 70, "B": 60, "C": 40, "D": 25}


@dataclasses.dataclass
class Event:
    title: str
    start: dt.date | None
    end: dt.date | None = None
    venue: str = ""
    city: str = ""
    organizer: str = ""
    organizer_url: str = ""
    audience: str = ""
    url: str = ""
    description: str = ""
    ticket_deadline: str = ""
    ticket_price: str = ""
    source: str = ""
    tier: str = "C"
    kind: str = "event"          # event | expected (predicted next edition) | occasion
    status_hint: str = ""        # schema.org eventStatus, e.g. EventCancelled / EventPostponed
    start_time: str = ""         # "HH:MM" local Muscat time when the source publishes one
    end_time: str = ""
    # filled by the pipeline
    id: str = ""
    sources: list = dataclasses.field(default_factory=list)
    tiers: list = dataclasses.field(default_factory=list)
    category: str = ""
    relevance: str = ""
    score: int = 0
    region: str = ""
    confidence: int = 0
    previous_start: str = ""
    first_seen: str = ""
    last_seen: str = ""

    @property
    def last_day(self):
        return self.end or self.start


# ---------- titles ----------

_STOP = r"\b(the|annual|edition|summit|conference|exhibition|expo|forum|event|and|of|in|at|oman|muscat|international)\b"


_SPELLING = {"jewellery": "jewelry", "theatre": "theater", "centre": "center", "programme": "program",
             "organisation": "organization", "colour": "color", "catalogue": "catalog"}


# Arabic names of events that are known in English, for comparing titles across languages
# (keyed on the stem, so prefixed forms match too: "للسمعيات والبصريات" contains "سمعيات والبصريات")
_SAME_NAME = {"الرجل الحديدي": "ironman", "سمعيات والبصريات": "audiovisual", "سمعية والبصرية": "audiovisual",
              "مستشفى السلطاني": "royal hospital", "العوابي": "awabi", "عوابي": "awabi"}


def same_spelling(text):
    """British and American spellings made one ("Jewellery" = "Jewelry"), a plural "audiovisuals" made singular, and a
    few Arabic event names given their English word ("الرجل الحديدي" = "ironman") — for comparing two titles only,
    never in a series key, so no existing record changes its id."""
    t = text or ""
    for ar, en in _SAME_NAME.items():
        t = t.replace(ar, f" {en} ")
    t = re.sub(r"\b(" + "|".join(_SPELLING) + r")\b", lambda m: _SPELLING[m.group(1)], t.lower())
    return re.sub(r"\b([a-z]{6,})s\b", r"\1", t)


def normalize_title(title):
    """Core tokens of a title: years, ordinals, punctuation and generic event words removed."""
    t = clean(title).lower()
    t = re.sub(r"\b(19|20)\d{2}\b", " ", t)
    t = re.sub(r"\b\d+(st|nd|rd|th)\b", " ", t)
    t = re.sub(r"[^\w\s]", " ", t)
    t = re.sub(_STOP, " ", t)
    return re.sub(r"\s+", " ", t).strip()


def title_years(title):
    return set(re.findall(r"\b(20\d{2})\b", title or ""))


def series_key(title):
    """Identity of an event series, used for stable ids and recurrence."""
    return normalize_title(title) or clean(title).lower()


# ---------- relevance ----------

def score(event, rules):
    """Business relevance from keyword weights. Returns (score, label, category).

    Title keywords count twice; the description adds at most one hit per category,
    and only from that category's "core" words, so long marketing copy cannot turn
    a fisheries show into a tech event. Geography is NOT part of this score.
    """
    title = event.title.lower()
    body = f"{event.description} {event.organizer}".lower()
    total, best_cat, best = 0, "General", (0, 0)
    for category, spec in rules["categories"].items():
        t_hits = min(2, count_words(spec["keywords"], title))       # synonyms must not stack up
        b_hits = min(1, count_words(spec.get("core", spec["keywords"]), body))
        hits = 2 * t_hits + b_hits
        total += hits * spec["weight"]
        if hits and (2 * t_hits, hits) > best:
            best_cat, best = category, (2 * t_hits, hits)
    th = rules["thresholds"]
    label = "High" if total >= th["high"] else "Medium" if total >= th["medium"] else "Low"
    return total, label, best_cat


_FLAGSHIP = re.compile(r"\b(international|world|global|ironman|utmb|championship|grand prix|festival|congress|"
                       r"expo|summit)\b|دولي|الدولي|العالمي|مهرجان|بطولة", re.I)
_MAJOR_VENUES = ("Oman Convention & Exhibition Centre", "Royal Opera House Muscat")


def scale(event, aliases=None):
    """How big an event is, apart from its topic: independent sources reporting it, an international or flagship name,
    three days or more, a major venue, tickets on sale. Added to the topic score so that IRONMAN or the Royal Hospital
    Congress get a posting plan even though they are not about tech."""
    pts = 0
    # sections of one paper are one source ("news:ona-sport" and "news:ona-en" are both ONA)
    distinct = {s.split("-")[0] if s.startswith("news:") else s for s in event.sources or [event.source]}
    pts += 3 if len(distinct) >= 3 else 1 if len(distinct) == 2 else 0
    if _FLAGSHIP.search(event.title):
        pts += 2
    if event.end and (event.end - event.start).days >= 2:
        pts += 1
    if canonical_venue(f"{event.venue} {event.title}", aliases) in _MAJOR_VENUES or \
            re.search(r"sultan qaboos sports complex|مجمع السلطان قابوس الرياضي", f"{event.venue} {event.title}", re.I):
        pts += 1
    if event.ticket_price:
        pts += 1
    return pts


def rate(event, rules, aliases=None):
    """Topic score plus scale, labelled with the same thresholds."""
    total, _, category = score(event, rules)
    total += scale(event, aliases)
    th = rules["thresholds"]
    return total, "High" if total >= th["high"] else "Medium" if total >= th["medium"] else "Low", category


# A dated line on an organiser's or venue's page is only a lead when its title names an event; otherwise it is
# usually a news card, blog post or staff profile with its publication date ("OSW Feature by …", "Hilal … - Manager").
_EVENT_WORD = re.compile(
    r"\b(summit|expo|exhibition|show|week|forum|conference|congress|symposium|festival|fair|hackathon|awards?|"
    r"convention|seminar|workshop|bootcamp|meetup|roadshow|gala|concert|championship|rally|marathon|tour|nights?|"
    r"days?|ceremony|career fair)\b|مؤتمر|معرض|ملتقى|منتدى|مهرجان|هاكاثون|أسبوع|قمة|جائزة|ندوة|حفل|بطولة|كونجرس",
    re.I)


def names_an_event(title):
    return bool(_EVENT_WORD.search(title))


_PUBLIC_EVENT = re.compile(
    r"\b(summit|expo|exhibition|conference|congress|forum|festival|concert|marathon|championship|rally|hackathon|"
    r"workshop|seminar|symposium|gala|fair|tournament|race|carnival|competition|bootcamp|meetup|show)\b(?!\s+case)"
    r"|مؤتمر|معرض|ملتقى|منتدى|مهرجان|بطولة|سباق|حفل|ندوة|ورشة", re.I)


_REAL_VENUE = re.compile(r"convention|exhibition|centre|center|hotel|resort|theat|opera|complex|arena|stadium|"
                         r"museum|gallery|hall\b|مركز|فندق|مسرح|مجمع|قاعة|متحف", re.I)


_READABLE = re.compile(r"[A-Za-z\u0600-\u06FF]")


def excluded(event, rules):
    """Rule-based filter for spam, and for always-on listings from aggregators/news only."""
    text = f"{event.title} {event.description}".lower()
    if count_words(rules.get("exclude_keywords", []), text):
        return True
    if not _READABLE.search(event.title):
        return True                                    # no Latin or Arabic letters: not for an EN/AR team (e.g. Bengali posts)
    # aggregator junk ("welday kashi" / "worker"): no relevance at all, next to no description and no ticket on sale
    # (a ticketing site's listing has no description but a price: "Muscat Eat at Sultan Qaboos Sports Complex")
    if event.tier == "C" and len(event.description) < rules.get("aggregator_min_description", 0) \
            and score(event, rules)[0] == 0 and not names_an_event(event.title) and not event.ticket_price:
        return True
    # aggregator posts that are not public events ("Sabir Zaman", "Show case your Talent", a school's "Open Day"):
    # no relevance, no ticket, and no word in the title that names a kind of public event
    # (a listing at a real venue stays: "Light Oman" at the Convention & Exhibition Centre is a trade show)
    if event.tier == "C" and score(event, rules)[0] == 0 and not event.ticket_price \
            and not _PUBLIC_EVENT.search(event.title) and not _REAL_VENUE.search(event.venue):
        return True
    max_days = rules.get("max_duration_days")
    long_listing = max_days and (event.last_day - event.start).days > max_days
    return bool(long_listing and event.tier in ("C", "D"))


def fix_end_year(event, max_days):
    """A source typing the wrong year on the end date ("8 Dec 2026 – 10 Dec 2027", seen on OCEC's own calendar):
    when the range is longer than max_days but the same end one year earlier fits, take that one."""
    if not (max_days and event.start and event.end) or (event.end - event.start).days <= max_days:
        return event
    try:
        earlier = event.end.replace(year=event.end.year - 1)
    except ValueError:                                 # 29 February
        return event
    if 0 <= (earlier - event.start).days <= max_days:
        event.end = earlier
    return event


# ---------- de-duplication ----------

_GENERIC = {"concert", "live", "show", "night", "nights", "festival", "season", "race", "tour", "presents", "event",
            "with", "ft", "feat", "day", "days", "edition", "championship", "round", "cup", "open", "series",
            "theatre", "theater", "experience", "adventure", "party", "music", "gala", "evening",
            # the same occasion at different places is different events: New Year's Eve at two hotels
            "year", "years", "eve", "hotel", "hotels", "resort", "christmas", "brunch", "dinner", "celebration",
            "celebrations", "festive", "national", "holiday"}


def _distinct_words(title, exclude=()):
    return {w for w in normalize_title(same_spelling(title)).split()
            if len(w) >= 4 and w not in exclude and w not in _GENERIC and not w.isdigit()}


def _same_day_same_name(a, b):
    """The same dates and two distinctive title words in common ("Abida Parveen Live in Concert" / "Muscat Eat -
    Abida Parveen Concert Live in Muscat"), or one long one when one side is a news lead without a venue
    ("سلطنة عُمان تستضيف سباق الرجل الحديدي" / "Experience Oman IRONMAN Oman"). The places must not disagree."""
    if a.start != b.start or (a.end or a.start) != (b.end or b.start):
        return False
    ca, cb = normalize_title(a.city), normalize_title(b.city)
    if ca and cb and ca != cb:
        return False
    shared = _distinct_words(a.title) & _distinct_words(b.title)
    if len(shared) >= 2:
        return True
    lead_without_venue = (a.tier == "D" and not a.venue) or (b.tier == "D" and not b.venue)
    return lead_without_venue and any(len(w) >= 7 for w in shared)


def _same_run_same_place(a, b, aliases=None):
    """One event listed under two names: exactly the same dates, the same venue, and a distinctive title word in
    common that is not part of the venue's name ("Muscat Eat at Sultan Qaboos Sports Complex" / "Muscat Eat Season 9";
    "Saint Levant Live in Concert" / "Muscat Eat - Saint Levant Concert Live in Muscat"). Generic words ("concert",
    "live", "season" …) do not count, so two different shows at one venue on one night stay apart."""
    if a.start != b.start or (a.end or a.start) != (b.end or b.start):
        return False
    va, vb = normalize_title(a.venue).split(), normalize_title(b.venue).split()
    n = min(3, len(va), len(vb))
    same_venue = n and va[:n] == vb[:n]                # "Convention Centre (OCEC)" = "Convention Centre"
    if not same_venue and aliases:                     # "Madinat Al Irfan Theater, OCEC" = "OCEC" by the alias list
        ca = canonical_venue(a.venue, aliases)
        same_venue = bool(ca) and ca == canonical_venue(b.venue, aliases)
    if not same_venue:
        return False
    venue_words = set(va) | set(vb)
    words = lambda t: {w for w in normalize_title(same_spelling(t)).split()
                       if len(w) >= 3 and w not in venue_words and w not in _GENERIC and not w.isdigit()}
    shared = words(a.title) & words(b.title)
    # a multi-day run needs one shared word; a single day (busier: several shows a night) needs a longer one
    return any(len(w) >= 6 for w in shared) if a.start == (a.end or a.start) else bool(shared)


def same_event(a, b, ratio=0.82, aliases=None):
    """Candidates come from a ±14 day window; merging needs stronger evidence the further apart."""
    gap = abs((a.start - b.start).days)
    if gap > 14:
        return False
    if _same_run_same_place(a, b, aliases) or _same_day_same_name(a, b):
        return True
    ya, yb = title_years(a.title), title_years(b.title)
    if ya and yb and not ya & yb:
        return False                                   # "COMEX 2026" is not "COMEX 2027"
    na, nb = normalize_title(same_spelling(a.title)), normalize_title(same_spelling(b.title))
    if not na or not nb:
        return False
    title_match = na == nb or (min(len(na), len(nb)) >= 4 and (na in nb or nb in na)) \
        or difflib.SequenceMatcher(None, na, nb).ratio() >= ratio
    if not title_match:
        return False
    if gap <= 3:
        return True
    same_place = a.venue and b.venue and normalize_title(a.venue) == normalize_title(b.venue)
    same_org = a.organizer and b.organizer and normalize_title(a.organizer) == normalize_title(b.organizer)
    return bool(na == nb and (same_place or same_org))


def merge(primary, other):
    """Fill empty fields of the higher-trust record from the other one."""
    for f in dataclasses.fields(Event):
        if f.name in ("sources", "tiers", "first_seen", "last_seen", "tier"):
            continue
        if not getattr(primary, f.name) and getattr(other, f.name):
            setattr(primary, f.name, getattr(other, f.name))
    primary.sources = sorted(set(primary.sources) | set(other.sources))
    primary.tiers = sorted(set(primary.tiers) | set(other.tiers))
    return primary


def _news_only(event):
    return all(s.startswith("news:") for s in event.sources or [event.source])


_AR_SOUNDS = str.maketrans({"ب": "b", "ت": "t", "ث": "t", "ج": "g", "خ": "k", "د": "d", "ذ": "d", "ر": "r", "ز": "z",
                            "س": "s", "ش": "s", "ص": "s", "ض": "d", "ط": "t", "ظ": "z", "غ": "g", "ف": "f", "ق": "k",
                            "ك": "k", "ل": "l", "م": "m", "ن": "n"})


def skeletons(title):
    """Consonant outlines of a title's words, the same in both scripts: "Agrofood" and "أجروفود" are both "grfd".
    Only outlines of four consonants or more, so that short words ("عُمان" / "Oman") never decide anything."""
    out = set()
    for word in re.findall(r"[A-Za-z\u0600-\u06FF]+", re.sub(r"[\u064B-\u0652]", "", title or "")):
        if word.isascii():
            w = re.sub(r"[aeiouyhw]", "", word.lower().replace("sh", "s").replace("ph", "f"))
            w = w.translate(str.maketrans("jqcx", "gkks"))
        else:
            w = re.sub(r"^(?:ال|بال|وال|لل)", "", word)
            w = "".join(ch for ch in w.translate(_AR_SOUNDS) if ch.isascii())
        w = re.sub(r"(.)\1+", r"\1", w)
        if len(w) >= 4:
            out.add(w)
    return out


def fold_news_leads(events, aliases):
    """A news story in the other language ("معرض عُمان أجروفود") cannot match "Oman Agrofood" by title. It is folded
    into the confirmed event when it names the same venue and its dates fall inside that event's dates — and only
    when exactly one confirmed event there fits, or exactly one whose name sounds the same (skeletons); otherwise
    both stay apart for review."""
    kept = []
    for ev in events:
        venue = ev.kind == "event" and _news_only(ev) and canonical_venue(ev.venue, aliases)
        hosts = [k for k in events if venue and k is not ev and k.kind == "event" and not _news_only(k)
                 and canonical_venue(f"{k.venue} {k.city}", aliases) == venue
                 and k.start <= ev.start and ev.last_day <= k.last_day] if venue else []
        if len(hosts) > 1:                             # several events there: the one whose name sounds the same
            hosts = [k for k in hosts if skeletons(k.title) & skeletons(ev.title)]
        if len(hosts) == 1:
            merge(hosts[0], ev)
        else:
            kept.append(ev)
    return kept


def _pair_dates(a, b, place):
    """Dates that make two news leads (one Arabic, one English) about the same place one event."""
    if a.start == b.start and a.last_day == b.last_day:
        # in a busy city a same-day pair may be two events; a shared run of 5 days or more is not a coincidence
        return not place.get("busy") or (a.last_day - a.start).days >= 4
    if a.start == b.start and abs((a.last_day - b.last_day).days) <= 2 and not place.get("busy"):
        return True                                    # one story says "a two-day symposium", the other only its start
    # a season-long festival reported with different opening days ("15 November" / "19 November") but one closing day
    return (a.last_day == b.last_day and abs((a.start - b.start).days) <= 7
            and min((a.last_day - a.start).days, (b.last_day - b.start).days) >= 14)


def fold_news_pairs(events, places):
    """Two news leads, one Arabic and one English, naming the same place with matching dates
    ("Symposium to explore Al Awabi's historical legacy" / "ندوة العوابي عبر التاريخ", both 1 Dec) are one event.
    Only an unambiguous pair folds: a lead with two possible partners keeps all of them apart. The English title
    and its dates lead."""
    cands = []
    for ev in events:
        if ev.kind == "event" and _news_only(ev):
            place = place_of(f"{ev.title} {ev.venue} {ev.description}", places)
            if place:
                cands.append((place, ev))
    gone = set()
    for i, (place, a) in enumerate(cands):
        if id(a) in gone:
            continue
        partners = [b for p, b in cands[i + 1:] if id(b) not in gone and p["name"] == place["name"]
                    and is_arabic(a.title) != is_arabic(b.title) and _pair_dates(a, b, place)]
        if len(partners) == 1:
            keep, other = sorted([a, partners[0]], key=lambda e: is_arabic(e.title))
            merge(keep, other)
            gone.add(id(other))
    return [e for e in events if id(e) not in gone]


def dedupe(events, venue_aliases=None, places=None):
    ordered = sorted(events, key=lambda e: (e.tier, e.kind != "event", e.start))
    kept = []
    for ev in ordered:
        ev.sources = ev.sources or [ev.source]
        ev.tiers = ev.tiers or [ev.tier]
        for k in kept:
            if same_event(k, ev, aliases=venue_aliases):
                merge(k, ev)
                break
        else:
            kept.append(ev)
    kept = fold_news_leads(kept, venue_aliases)
    kept = locate(fold_news_pairs(kept, places), places)
    return sorted(kept, key=lambda e: (e.start, e.title.lower()))


# ---------- confidence, identity, status ----------

def confidence(event):
    """Fixed points: best tier + corroboration by an independent source."""
    pts = max(TIER_POINTS.get(t, 0) for t in event.tiers or [event.tier])
    if len(set(event.sources)) > 1:
        pts += 25
    if event.venue:
        pts += 5
    if event.organizer:
        pts += 5
    # two independent newspapers reporting the same event confirm it (sections of one paper count once)
    papers = {s.split("-")[0] for s in event.sources if s.startswith("news:")}
    if len(papers) >= 2 and all(t == "D" for t in event.tiers or [event.tier]):
        pts += 10
    if event.kind == "expected":
        pts = min(pts, 35)
    return min(pts, 100)


def assign_id(event, known):
    """Stable id: reuse the id of a known record of the same series within 120 days, so a
    rescheduled event keeps its id. A new edition (a year later) gets a new id.
    The record with the same start wins, then the nearest one — never simply the first in the series
    (for a monthly series that would shift every edition onto its neighbour's id)."""
    key = series_key(event.title)
    best = None
    for rid, rec in known.items():
        if rec["series"] != key or rec.get("kind", "event") != event.kind:
            continue
        gap = abs((dt.date.fromisoformat(rec["start"]) - event.start).days)
        if gap <= 120 and (best is None or gap < best[0]):
            best = (gap, rid, rec)
    if best:
        _, rid, rec = best
        if rec["start"] != event.start.isoformat() and event.kind == "event":
            event.previous_start = rec.get("previous_start") or rec["start"]
        return rid
    raw = f"{event.kind}|{key}|{event.start.isoformat()}"
    return hashlib.sha1(raw.encode()).hexdigest()[:12]


def status(event, today, publish_at, review_at):
    if event.status_hint.endswith("Cancelled"):
        return CANCELLED
    if event.last_day < today:
        return PAST
    if event.kind == "occasion":
        return OCCASION
    if event.kind == "expected":
        return EXPECTED
    if event.confidence < review_at:
        return LEAD
    if event.confidence < publish_at:
        return NEEDS_REVIEW
    if event.previous_start or event.status_hint.endswith(("Postponed", "Rescheduled")):
        return RESCHEDULED
    if event.start <= today:
        return ONGOING
    return UPCOMING


# ---------- recurrence ("COMEX existed in 2026 → watch for COMEX 2027") ----------

# A workshop, bootcamp or training course is a one-off session: no next edition is forecast unless its title gives a
# year or an edition, or it is part of a recurring show ("Oman Education & Training Exhibition", "Training Week").
# Arabic "دورة" alone is not a course: it is also an edition ("الدورة 29") and games ("دورة الألعاب الخليجية").
_SESSION = re.compile(r"\b(workshops?|bootcamps?|masterclass(es)?|training (courses?|sessions?|programmes?|programs?))\b"
                      r"|ورشة|\bورش\b|(ال)?دورة (ال)?تدريبية|معسكر", re.I)
_SHOW = re.compile(r"\b(exhibitions?|expos?|forums?|conferences?|congress|summits?|festivals?|shows?|weeks?|fairs?)\b"
                   r"|معرض|مؤتمر|ملتقى|منتدى|مهرجان|أسبوع", re.I)
# a year, "edition" or "annual" marks a series; an ordinal does not ("13th December" is a date, "4th Industrial
# Revolution" a name), and a numbered show ("3rd ... Week") is already caught by _SHOW
_EDITION = re.compile(r"\b(20\d{2}|editions?|annual|yearly)\b|النسخة|سنوي|الدورة (\d|ال(?!تدريبية))", re.I)


def one_off_session(title):
    return bool(_SESSION.search(title)) and not _SHOW.search(title) and not _EDITION.search(title)


def expected_editions(history, current, today, horizon_days=400):
    """history: past records {series,title,start,end,venue,url,relevance}."""
    have = {series_key(e.title) for e in current if e.start >= today and e.kind == "event"}
    out = []
    for rec in sorted(history, key=lambda r: r["start"], reverse=True):
        start = dt.date.fromisoformat(rec["start"])
        # every official event series recurs (Muscat Nights too); low-relevance aggregator listings do not count
        official = set(rec.get("tiers") or []) & {"A", "B"}
        if (rec.get("relevance") == "Low" and not official) or rec["series"] in have:
            continue
        if one_off_session(rec["title"]):
            continue
        nxt = start + dt.timedelta(days=364)           # same weekday, one year later …
        if nxt.month != start.month:                   # … unless that leaves the month (1 Jan → 31 Dec): same date
            try:
                nxt = start.replace(year=start.year + 1)
            except ValueError:                         # 29 February
                nxt = start + dt.timedelta(days=365)
        if not (today < nxt <= today + dt.timedelta(days=horizon_days)):
            continue
        dur = (dt.date.fromisoformat(rec["end"]) - start).days
        have.add(rec["series"])
        out.append(Event(title=re.sub(r"\b(20\d{2})\b", lambda m: str(int(m.group(1)) + 1), rec["title"]),
                         start=nxt, end=nxt + dt.timedelta(days=dur) if dur else None,
                         venue=rec.get("venue", ""), url=rec.get("url", ""), source="recurrence",
                         tier="D", kind="expected",
                         description=f"Predicted from the {start.year} edition ({rec['start']}). Confirm dates."))
    return out


# ---------- content planning ----------

def post_plan(event, plans):
    """Rule-based preparation and posting schedule; depends on relevance."""
    if event.kind != "event" or event.status_hint.endswith("Cancelled"):
        return {}
    plan = {}
    for name, step in (plans.get(event.relevance) or {}).items():
        anchor = event.last_day if step["from"] == "end" else event.start
        plan[name] = anchor + dt.timedelta(days=step["days"])
    return plan


def hashtags(event, rules, base):
    tags = list(base)
    tags += rules["categories"].get(event.category, {}).get("hashtags", [])
    words = re.sub(r"[^A-Za-z0-9 ]", " ", re.sub(r"\b(19|20)\d{2}\b", "", event.title)).split()
    if 1 <= len(words) <= 4:
        tags.append("#" + "".join(w.capitalize() if not w.isupper() else w for w in words))
    seen, out = set(), []
    for t in tags:
        if t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return out
