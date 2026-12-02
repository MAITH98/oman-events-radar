"""Omani newspapers: find event stories, open each article once, and read the
event details written in it — all with fixed rules (keywords, regular expressions,
a venue alias list). No AI.

Flow per run:
  feeds → items whose title/summary contain event words (EN + AR), minus wire copy,
          off-topic headlines (markets, sport, weather, retail) and stories set abroad
        → article page fetched once (remembered in data/news_state.json); opinion/sport sections dropped
        → stories about the same event folded into one (the others listed under "also")
        → dates, venue, organiser and event name extracted from the text
        → docs/news.json  +  dated future events become tier-D leads in the radar
"""

import datetime as dt
import email.utils
import hashlib
import html
import json
import re

from .adapters import _items
from .model import Event, clean, find_dates, normalize_title

# ---------- feed items ----------

def _pub_date(raw):
    if not raw:
        return None
    try:
        return email.utils.parsedate_to_datetime(raw).date()
    except (TypeError, ValueError):
        m = re.match(r"(\d{4})-(\d{2})-(\d{2})", raw.strip())
        return dt.date(*map(int, m.groups())) if m else None


def _hits(text, words):
    """Case-insensitive whole-word match for ASCII words, substring match for Arabic."""
    low = text.lower()
    return any((re.search(r"(?<![\w])" + re.escape(w.lower()) + r"(?![\w])", low) if w.isascii() else w in text) for w in words)


def _place_hits(text, places):
    """Place names as whole words. Arabic names may carry a one-letter prefix (بمسقط، وصحار، لدبي) but must not sit
    inside another word ("دبي" is not in "الأدبي")."""
    low = text.lower()
    for w in places:
        if w.isascii():
            if re.search(r"(?<![\w])" + re.escape(w.lower()) + r"(?![\w])", low):
                return True
        elif re.search(r"(?<![\u0600-\u06FF])[وبلف]?" + re.escape(w) + r"(?![\u0600-\u06FF])", text):
            return True
    return False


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
    if not (_hits(text, strong) or _hits(title, title_only)):
        return "no event word"
    if _hits(text, ncfg.get("wire_markers", [])):
        return "wire"                         # agency copy about elsewhere (Reuters, AFP, الوكالات)
    if _hits(title, ncfg.get("exclude_title_en", []) + ncfg.get("exclude_title_ar", [])):
        return "off-topic"
    foreign = ncfg.get("foreign_places", [])
    oman = ncfg.get("oman_places", [])
    line = dateline(summary, lang)
    if _place_hits(title, foreign) or (line and _place_hits(line, foreign)):
        return "abroad"
    if _place_hits(summary, foreign) and not _place_hits(text, oman):
        return "abroad"
    return ""


_BREADCRUMB = re.compile(r"<(?:nav|ol|ul|div)\b[^>]*(?:breadcrumb)[^>]*>(.*?)</(?:nav|ol|ul|div)>", re.S | re.I)


def sections(page, url=""):
    """Section names of an article: breadcrumb links (e.g. Alroya "المقالات") and URL path parts
    (e.g. Oman Observer /article/123/business/markets/…)."""
    names = []
    m = _BREADCRUMB.search(page or "")
    if m:
        names += [clean(x) for x in re.findall(r"<a\b[^>]*>(.*?)</a>", m.group(1), re.S | re.I)]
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
    import urllib.parse
    raw = (meta.get("og:image") or meta.get("og:image:url") or meta.get("twitter:image") or "").strip()
    if not raw:
        return ""
    url = urllib.parse.urljoin(base, raw)
    return url if urllib.parse.urlsplit(url).scheme in ("http", "https") and len(url) <= 600 else ""


# ---------- article reading ----------

_META = re.compile(r'<meta\s+[^>]*(?:property|name)=["\']([^"\']+)["\'][^>]*content=["\']([^"\']*)["\']', re.I)
_META_REV = re.compile(r'<meta\s+[^>]*content=["\']([^"\']*)["\'][^>]*(?:property|name)=["\']([^"\']+)["\']', re.I)


def read_article(page):
    """Return (meta dict, body text) from an article page."""
    meta = {k.lower(): html.unescape(v) for k, v in _META.findall(page)}
    meta.update({k.lower(): html.unescape(v) for v, k in _META_REV.findall(page) if k.lower() not in meta})
    page = re.sub(r"<(script|style|noscript|nav|footer|header|aside|form)\b.*?</\1>", " ", page, flags=re.S | re.I)
    scope = page
    m = re.search(r"<article\b.*?</article>", page, re.S | re.I)
    if m and len(m.group(0)) > 500:
        scope = m.group(0)
    paras = [clean(p) for p in re.findall(r"<p\b[^>]*>(.*?)</p>", scope, re.S | re.I)]
    body = "\n".join(p for p in paras if len(p) > 25)
    return meta, body[:8000]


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
_TRAILING_DATE = re.compile(r"\s+(?:on|from|between|starting|until|in)\s+(?:\d{1,2}\s+)?" + r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?(?:\s+\d{1,2})?(?:\s*(?:-|–|to|and)\s*\d{1,2})?(?:,?\s+20\d{2})?\s*$", re.I)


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


def find_venue(text, aliases):
    low = text.lower()
    for canonical, words in aliases.items():
        for w in words:
            if (w.isascii() and re.search(r"(?<![\w])" + re.escape(w.lower()) + r"(?![\w])", low)) or (not w.isascii() and w in text):
                return canonical
    return ""


def in_oman(text, ncfg):
    """True when a story names a place in Oman ("MUSCAT:", "عبري-", "Wilayat of Al Awabi")."""
    return _place_hits(text, ncfg.get("oman_places", []))


def find_organizer(text, lang):
    m = (_ORG_EN if lang == "en" else _ORG_AR).search(text)
    return clean(m.group(1))[:80] if m else ""


_MON = r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?"
_EN_RANGES = [
    # "March 24-April 3, 2027" / "March 24 to April 3"
    (re.compile(_MON + r"\s+(\d{1,2})\s*(?:-|–|to|until)\s*" + _MON + r"\s+(\d{1,2})(?:,?\s+(20\d{2}))?", re.I), "MdMd"),
    # "24 March - 3 April 2027"
    (re.compile(r"\b(\d{1,2})\s+" + _MON + r"\s*(?:-|–|to|until)\s*(\d{1,2})\s+" + _MON + r"(?:,?\s+(20\d{2}))?", re.I), "dMdM"),
    # "November 18-19" / "November 18" (no year)
    (re.compile(_MON + r"\s+(\d{1,2})(?:\s*(?:-|–|to)\s*(\d{1,2}))?(?!\d|,?\s*20\d{2})", re.I), "Md"),
    # "18-19 November" / "18 November" (no year)
    (re.compile(r"\b(\d{1,2})(?:\s*(?:-|–|to)\s*(\d{1,2}))?\s+" + _MON + r"(?!\w)(?!,?\s*20\d{2})", re.I), "dM"),
]
_AR_MONTHS = {"يناير": 1, "فبراير": 2, "مارس": 3, "أبريل": 4, "ابريل": 4, "إبريل": 4, "مايو": 5, "يونيو": 6, "يوليو": 7,
              "أغسطس": 8, "اغسطس": 8, "سبتمبر": 9, "أكتوبر": 10, "اكتوبر": 10, "نوفمبر": 11, "ديسمبر": 12}
_AR_MON = "(" + "|".join(_AR_MONTHS) + ")"
_AR_RANGES = [
    (re.compile(r"(\d{1,2})\s+" + _AR_MON + r"\s*(?:-|–|إلى|الى|حتى)\s*(\d{1,2})\s+" + _AR_MON + r"(?:\s+(20\d{2}))?"), "dMdM"),
    (re.compile(r"(\d{1,2})(?:\s*(?:-|–|إلى|الى|و)\s*(\d{1,2}))?\s+(?:من\s+)?(?:شهر\s+)?" + _AR_MON + r"(?!\s*20\d{2})"), "dM"),
]
_EN_DAYS = {"monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4, "saturday": 5, "sunday": 6}
_AR_DAYS = {"الاثنين": 0, "الإثنين": 0, "الثلاثاء": 1, "الأربعاء": 2, "الاربعاء": 2, "الخميس": 3, "الجمعة": 4, "السبت": 5, "الأحد": 6, "الاحد": 6}
_EN_WEEKDAY = re.compile(r"\b(?:on|this|next|from)\s+(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", re.I)
_AR_WEEKDAY = re.compile(r"(?:يوم\s+|\.\.\s*|،\s*)(الاثنين|الإثنين|الثلاثاء|الأربعاء|الاربعاء|الخميس|الجمعة|السبت|الأحد|الاحد)(?:\s+المقبل|\s+القادم)?\s*$")
_EN_TOMORROW = re.compile(r"\btomorrow\b", re.I)
_AR_TOMORROW = re.compile(r"(?:^|\s)(?:غدًا|غداً|غدا)(?=[\s.،:]|$)")
# "غدا الثلاثاء" / "tomorrow (Tuesday)": the named day is what the paper means; "tomorrow" alone counts from the
# publication date, which is a day early for stories posted the evening before print
_EN_TOMORROW_DAY = re.compile(r"\btomorrow\s*[(,]?\s*(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", re.I)
_AR_TOMORROW_DAY = re.compile(r"(?:غدًا|غداً|غدا)\s*[،(]?\s*(?:يوم\s+)?(الاثنين|الإثنين|الثلاثاء|الأربعاء|الاربعاء|الخميس|الجمعة|السبت|الأحد|الاحد)")


def _month(name):
    return {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10,
            "nov": 11, "dec": 12}.get(name[:3].lower()) or _AR_MONTHS.get(name)


def _with_year(month, day, year, ref):
    """A date written without a year takes the year that puts it nearest the reference date
    ("3 October" in a late-October story is this October — a past date — not next year's)."""
    years = [int(year)] if year else [ref.year - 1, ref.year, ref.year + 1]
    best = None
    for y in years:
        try:
            d = dt.date(y, month, int(day))
        except ValueError:
            return None
        if best is None or abs((d - ref).days) < abs((best - ref).days):
            best = d
    return best


def _range_dates(text, ref):
    text = text.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    found = []
    for pattern, kind in _EN_RANGES + _AR_RANGES:
        for m in pattern.finditer(text):
            g = m.groups()
            if kind == "MdMd":
                m1, d1, m2, d2, y = g
            elif kind == "dMdM":
                d1, m1, d2, m2, y = g
            elif kind == "Md":
                m1, d1, d2 = g
                m2, y = m1, None
            else:  # dM
                d1, d2, m1 = g
                m2, y = m1, None
            mo1, mo2 = _month(m1), _month(m2)
            if not mo1 or not mo2 or int(d1) > 31 or (d2 and int(d2) > 31):
                continue
            start = _with_year(mo1, d1, y, ref)
            end = _with_year(mo2, d2, y or (start.year if start else None), ref) if d2 else None
            if start and end and end < start:
                # "28 December – 3 January" without a year runs into the next year
                end = end.replace(year=end.year + 1) if not y and (end.replace(year=end.year + 1) - start).days <= 31 else None
            if start:
                found.append((m.start(), start, end))
    return [(s, e) for _, s, e in sorted(found, key=lambda f: f[0])]


def _weekday_date(title, lang, published, text=""):
    """'… on Monday' / '… الاثنين' / 'tomorrow' in a headline → the next such day after publication.
    A headline "tomorrow" whose story names the day ("غدا الثلاثاء") takes that day."""
    named = (_EN_TOMORROW_DAY if lang == "en" else _AR_TOMORROW_DAY).search(f"{title} {text}")
    if named and (_EN_TOMORROW if lang == "en" else _AR_TOMORROW).search(title):
        wd = (_EN_DAYS[named.group(1).lower()] if lang == "en" else _AR_DAYS[named.group(1)])
        return published + dt.timedelta(days=(wd - published.weekday()) % 7 or 7)
    if lang == "en":
        if _EN_TOMORROW.search(title):
            return published + dt.timedelta(days=1)
        m = _EN_WEEKDAY.search(title)
        wd = _EN_DAYS[m.group(1).lower()] if m else None
    else:
        if _AR_TOMORROW.search(title):
            return published + dt.timedelta(days=1)
        m = _AR_WEEKDAY.search(title.strip())
        wd = _AR_DAYS[m.group(1)] if m else None
    if wd is None:
        return None
    return published + dt.timedelta(days=(wd - published.weekday()) % 7 or 7)


def pick_dates(text, published, today, horizon_days=400, lang="en", title=""):
    """The event date written in an article, by rule, in this order:
    1. a weekday or "tomorrow" in the headline ("… on Monday", "غدًا.. …") — the paper's own pointer to the day
    2. an explicit date with a year (EN/AR, single day or range)
    3. a range or date without a year (incl. cross-month "March 24-April 3"), year inferred
    Only dates from 10 days before publication up to the horizon count. A body range that starts on the
    headline's day keeps its end ("tomorrow … 26–28 October")."""
    ref = published or today
    text = _DATELINE_DATE.sub(" ", text or "")      # "Muscat, 29 November 2026 (ONA) ---" is when it was filed
    earliest = ref - dt.timedelta(days=10)
    latest = today + dt.timedelta(days=horizon_days)
    ok = lambda d: d and earliest <= d <= latest
    if title:
        d = _weekday_date(title, lang, ref, text[:600])
        if ok(d):
            for start, end in [(s, e) for s, e, _ in find_dates(text)] + _range_dates(text, ref):
                if start == d:
                    return start, end
            return d, None
    ends = until_targets(text, ref)                 # "… until 31 January 2027" is an end, never the start
    for start, end, _ in find_dates(text):
        if ok(start) and start not in ends:
            return start, (end or until_date(text, start, ref) or lasting(text, start))
    for start, end in _range_dates(text, ref):
        if ok(start) and start not in ends:
            return start, (end or until_date(text, start, ref) or lasting(text, start))
    return None, None


# "a two-day symposium" / "على مدى يومين" / "لمدة ثلاثة أيام": the length written instead of the end date
_NUM = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "يومين": 2, "ثلاثة": 3, "أربعة": 4, "خمسة": 5,
        "ستة": 6, "سبعة": 7}
_LASTING_EN = re.compile(r"\b(two|three|four|five|six|seven|[2-7])[- ]day\b", re.I)
_LASTING_AR = re.compile(r"(?:على\s+مدى|لمدة|ويستمر|وتستمر|يستمر|تستمر)\s+(يومين|(ثلاثة|أربعة|خمسة|ستة|سبعة|[2-7])\s+أيام)")


def lasting(text, start):
    m = _LASTING_EN.search(text or "")
    if m:
        n = _NUM.get(m.group(1).lower()) or int(m.group(1))
        return start + dt.timedelta(days=n - 1)
    m = _LASTING_AR.search((text or "").translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")))
    if m:
        word = m.group(2) or m.group(1)
        n = _NUM.get(word) or (int(word) if word.isdigit() else 0)
        return start + dt.timedelta(days=n - 1) if n else None
    return None


_DATELINE_DATE = re.compile(r"\b[A-Z][A-Za-z' -]{2,30},\s*\d{1,2}\s+[A-Z][a-z]+\s+20\d{2}\s*\((?:ONA|Reuters|AFP|AP|WAM|SPA|QNA|KUNA)\)"
                            r"|[\u0600-\u06FF]+\s+في\s+[\d٠-٩]{1,2}\s+[\u0600-\u06FF]+\s*/\s*العُ?مانية\s*/")


# "… opens on 19 November and will continue until 31 January": the end written apart from the start. Guards (from
# the tester's review): the "until" must belong to the event (a continuing verb just before it), registration and
# ticket clauses are skipped, the end must fall 1–120 days after the start and not before publication.
_UNTIL_EN = re.compile(r"\b(?:run|runs|running|continue|continues|continuing|last|lasts|going|extend|extends|open|held|"
                       r"take place|takes place)\b[^.!?\n]{0,40}?\b(?:until|till|through|to)\s+(?:the\s+)?", re.I)
_UNTIL_AR = re.compile(r"(?:يستمر|تستمر|ويستمر|وتستمر|تتواصل|يتواصل|وتتواصل|ويتواصل|تمتد|يمتد|وتمتد|ويمتد)[^.!؟\n]{0,40}?حتى\s+")
_NOT_THE_EVENT = re.compile(r"registration|register|entries|entry|deadline|ticket|submission|apply|booking|"
                            r"التسجيل|المشاركة|باب|الحجز|التذاكر|الطلبات|الترشح", re.I)


def _until_dates(text, ref):
    """Dates written right after an event's own "until" phrase (registration and ticket clauses skipped)."""
    text = (text or "").translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    out = []
    for m in list(_UNTIL_EN.finditer(text)) + list(_UNTIL_AR.finditer(text)):
        if _NOT_THE_EVENT.search(text[max(0, m.start() - 60):m.end()]):
            continue
        tail = text[m.end():m.end() + 40]
        dates = [s for s, _, _ in find_dates(tail)] + [s for s, _ in _range_dates(tail, ref)]
        if dates:
            out.append(dates[0])
    return out


def until_targets(text, ref):
    return set(_until_dates(text, ref))


def until_date(text, start, published):
    for d in _until_dates(text, start):
        if 1 <= (d - start).days <= 120 and d >= published:
            return d
    return None


# ---------- collection ----------

RULES_VERSION = 9  # bump when extraction rules change: cached articles are then read again

def collect(fetcher, cfg, state, today):
    """Returns (articles, events). `state` maps article url → cached extraction."""
    ncfg = cfg.get("news", {})
    skip_sections = ncfg.get("exclude_sections", [])
    aliases = ncfg.get("venue_aliases", {})
    budget = ncfg.get("max_new_articles_per_run", 40)
    keep = today - dt.timedelta(days=ncfg.get("keep_days", 45))
    report = []

    candidates = []
    for feed in ncfg.get("feeds", []):
        try:
            items = list(_items(fetcher.get(feed["url"])))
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
                        "venue": find_venue(text, aliases),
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
        if _hits(" | ".join(cached.get("sections", [])), skip_sections):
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
            if r.get("kind") not in ("event", "expected") or r.get("status") == "Removed":
                continue
            if all(src.startswith("news:") for src in r.get("sources", [])):
                continue  # the story's own lead is not a "match"
            cand = Event(title=r["title"], start=dt.date.fromisoformat(r["start"]), venue=r.get("venue", ""))
            if same(probe, cand) or (normalize_title(ev["name"]) and normalize_title(ev["name"]) == normalize_title(r["title"])):
                ev["matched_event_id"] = r["id"]
                break
    return articles


def write(path, articles, generated_at):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"schema_version": "1.0", "generated_at": generated_at, "count": len(articles), "articles": articles},
                  fh, ensure_ascii=False, indent=1)
