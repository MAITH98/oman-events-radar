"""Every date rule: machine dates (ISO, iCal), dates written in text (English and Arabic, with or without a year),
an article's event date, and the Hijri calendar. Fixed patterns only.
"""

import datetime as dt
import math
import re

from .text import AR_MONTH, AR_MONTHS, EN_MONTH, MONTHS, latin_digits, month_number

# ---------- machine dates ----------

MUSCAT = dt.timezone(dt.timedelta(hours=4))
_ISO_DT = re.compile(r"(\d{4})-?(\d{2})-?(\d{2})[T ](\d{2}):?(\d{2})(?::?(\d{2}))?(?:\.\d+)?\s*(Z|[+-]\d{2}:?\d{2})?$")


def _muscat_dt(value):
    """An ISO / iCal date-time as a naive Muscat wall-clock datetime. With an offset ("Z", "+00:00") it is converted
    to Muscat time (UTC+4, no daylight saving); without one, the time is kept as written."""
    m = _ISO_DT.match(str(value or "").strip())
    if not m:
        return None
    y, mo, d, h, mi, sec, off = m.groups()
    try:
        moment = dt.datetime(int(y), int(mo), int(d), int(h), int(mi), int(sec or 0))
    except ValueError:
        return None
    if off:
        sign = 1 if off[0] == "+" else -1
        tz = dt.timezone.utc if off == "Z" else dt.timezone(sign * dt.timedelta(hours=int(off[1:3]), minutes=int(off[-2:])))
        moment = moment.replace(tzinfo=tz).astimezone(MUSCAT).replace(tzinfo=None)
    return moment


def parse_time(value):
    """'2026-11-02 11:00:00' / '2026-10-28T18:00+04:00' / '20261028T140000Z' → Muscat 'HH:MM'
    ('…T140000Z' is 18:00 in Muscat). Midnight-only or date-only values → ''."""
    moment = _muscat_dt(value)
    if not moment or (moment.hour, moment.minute) == (0, 0):
        return ""
    return f"{moment:%H:%M}"


def parse_date(value, default_year=None):
    """Parse ISO dates/datetimes, iCal dates and '1 Jan' / 'Jan 1, 2026' style strings."""
    if not value:
        return None
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    v = str(value).strip()
    moment = _muscat_dt(v)
    if moment and re.search(r"(Z|[+-]\d{2}:?\d{2})$", v):
        return moment.date()   # a UTC time late in the evening is already the next day in Muscat
    m = re.match(r"(\d{4})-?(\d{2})-?(\d{2})", v)
    if m:
        try:
            return dt.date(*map(int, m.groups()))
        except ValueError:
            return None
    for pattern, order in ((r"(\d{1,2})\s*([A-Za-z]{3,9})\.?,?\s*(\d{4})?", "dmy"),
                           (r"([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:\s*[-–]\s*\d{1,2})?,?\s*(\d{4})?", "mdy")):
        m = re.match(pattern, v)
        if m:
            a, b, year = m.groups()
            day, mon = (a, b) if order == "dmy" else (b, a)
            mon = MONTHS.get(mon[:3].lower())
            year = int(year) if year else default_year
            if mon and year:
                try:
                    return dt.date(year, mon, int(day))
                except ValueError:
                    return None
    return None


# ---------- dates with a year, written in text ----------

_DATE_IN_TEXT = re.compile(
    r"\b(\d{1,2})(?:\s*(?:[-–]|&|and|to)\s*(\d{1,2}))?\s+" + EN_MONTH + r",?\s+(20\d{2})\b"
    r"|\b" + EN_MONTH + r"\s+(\d{1,2})(?:\s*(?:[-–]|&|and|to)\s*(\d{1,2}))?,?\s+(20\d{2})\b",
    re.I)
_AR_DATE = re.compile(r"(\d{1,2})(?:\s*[-–إلى]+\s*(\d{1,2}))?\s+" + AR_MONTH + r"\s+(20\d{2})")


def find_dates(text):
    """All (start, end, position) date ranges written in free text (English or Arabic).
    Ordinals and joined days count: "2nd & 3rd December 2026", "from 17 to 24 January 2027"."""
    text = re.sub(r"\b(\d{1,2})(?:st|nd|rd|th)\b", r"\1", latin_digits(text))
    found = []
    for m in _DATE_IN_TEXT.finditer(text):
        if m.group(3):
            d1, d2, mon, year = m.group(1), m.group(2), m.group(3), m.group(4)
        else:
            mon, d1, d2, year = m.group(5), m.group(6), m.group(7), m.group(8)
        found.append((int(year), MONTHS[mon[:3].lower()], d1, d2, m.start()))
    for m in _AR_DATE.finditer(text):
        found.append((int(m.group(4)), AR_MONTHS[m.group(3)], m.group(1), m.group(2), m.start()))
    out = []
    for year, mon, d1, d2, pos in sorted(found, key=lambda x: x[-1]):
        try:
            start = dt.date(year, mon, int(d1))
            end = dt.date(year, mon, int(d2)) if d2 and int(d2) > int(d1) else None
        except ValueError:
            continue
        out.append((start, end, pos))
    return out


def find_date_range(text):
    """The first (start, end) written in the text: "Expo on 6-9 Sep 2026" → (6 Sep 2026, 9 Sep 2026)."""
    dates = find_dates(text)
    return (dates[0][0], dates[0][1]) if dates else (None, None)


# ---------- dates without a year (news articles, programmes) ----------

_EN_RANGES = [
    # "March 24-April 3, 2027" / "March 24 to April 3"
    (re.compile(EN_MONTH + r"\s+(\d{1,2})\s*(?:-|–|to|until)\s*" + EN_MONTH + r"\s+(\d{1,2})(?:,?\s+(20\d{2}))?", re.I), "MdMd"),
    # "24 March - 3 April 2027"
    (re.compile(r"\b(\d{1,2})\s+" + EN_MONTH + r"\s*(?:-|–|to|until)\s*(\d{1,2})\s+" + EN_MONTH + r"(?:,?\s+(20\d{2}))?", re.I), "dMdM"),
    # "November 18-19" / "November 18" (no year)
    (re.compile(EN_MONTH + r"\s+(\d{1,2})(?:\s*(?:-|–|to)\s*(\d{1,2}))?(?!\d|,?\s*20\d{2})", re.I), "Md"),
    # "18-19 November" / "18 November" (no year)
    (re.compile(r"\b(\d{1,2})(?:\s*(?:-|–|to)\s*(\d{1,2}))?\s+" + EN_MONTH + r"(?!\w)(?!,?\s*20\d{2})", re.I), "dM"),
]
_AR_RANGES = [
    (re.compile(r"(\d{1,2})\s+" + AR_MONTH + r"\s*(?:-|–|إلى|الى|حتى)\s*(\d{1,2})\s+" + AR_MONTH + r"(?:\s+(20\d{2}))?"), "dMdM"),
    (re.compile(r"(\d{1,2})(?:\s*(?:-|–|إلى|الى|و)\s*(\d{1,2}))?\s+(?:من\s+)?(?:شهر\s+)?" + AR_MONTH + r"(?!\s*20\d{2})"), "dM"),
]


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


def range_dates(text, ref):
    """(start, end) ranges written with or without a year, in text order; a missing year is the one nearest `ref`.
    range_dates("The forum runs on November 18-19", 25 Oct 2026) → [(18 Nov 2026, 19 Nov 2026)]."""
    text = latin_digits(text)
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
            mo1, mo2 = month_number(m1), month_number(m2)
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


# ---------- "on Monday", "tomorrow" ----------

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


# ---------- an article's event date ----------

# "Muscat, 29 November 2026 (ONA) ---": when the story was filed, not when the event is
_DATELINE_DATE = re.compile(r"\b[A-Z][A-Za-z' -]{2,30},\s*\d{1,2}\s+[A-Z][a-z]+\s+20\d{2}\s*\((?:ONA|Reuters|AFP|AP|WAM|SPA|QNA|KUNA)\)"
                            r"|[؀-ۿ]+\s+في\s+[\d٠-٩]{1,2}\s+[؀-ۿ]+\s*/\s*العُ?مانية\s*/")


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
            for start, end in [(s, e) for s, e, _ in find_dates(text)] + range_dates(text, ref):
                if start == d:
                    return start, end
            return d, None
    ends = until_targets(text, ref)                 # "… until 31 January 2027" is an end, never the start
    for start, end, _ in find_dates(text):
        if ok(start) and start not in ends:
            return start, (end or until_date(text, start, ref) or lasting(text, start))
    for start, end in range_dates(text, ref):
        if ok(start) and start not in ends:
            return start, (end or until_date(text, start, ref) or lasting(text, start))
    return None, None


# "a two-day symposium" / "على مدى يومين" / "لمدة ثلاثة أيام": the length written instead of the end date
_NUM = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "يومين": 2, "ثلاثة": 3, "أربعة": 4, "خمسة": 5,
        "ستة": 6, "سبعة": 7}
_LASTING_EN = re.compile(r"\b(two|three|four|five|six|seven|[2-7])[- ]day\b", re.I)
_LASTING_AR = re.compile(r"(?:على\s+مدى|لمدة|ويستمر|وتستمر|يستمر|تستمر)\s+(يومين|(ثلاثة|أربعة|خمسة|ستة|سبعة|[2-7])\s+أيام)")


def lasting(text, start):
    """The last day from a length written in the text: "a two-day symposium opening on 1 December" → 2 December."""
    m = _LASTING_EN.search(text or "")
    if m:
        n = _NUM.get(m.group(1).lower()) or int(m.group(1))
        return start + dt.timedelta(days=n - 1)
    m = _LASTING_AR.search(latin_digits(text))
    if m:
        word = m.group(2) or m.group(1)
        n = _NUM.get(word) or (int(word) if word.isdigit() else 0)
        return start + dt.timedelta(days=n - 1) if n else None
    return None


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
    text = latin_digits(text)
    out = []
    for m in list(_UNTIL_EN.finditer(text)) + list(_UNTIL_AR.finditer(text)):
        if _NOT_THE_EVENT.search(text[max(0, m.start() - 60):m.end()]):
            continue
        tail = text[m.end():m.end() + 40]
        dates = [s for s, _, _ in find_dates(tail)] + [s for s, _ in range_dates(tail, ref)]
        if dates:
            out.append(dates[0])
    return out


def until_targets(text, ref):
    """Every date written as an event's end ("… until 31 January 2027"): never taken as a start."""
    return set(_until_dates(text, ref))


def until_date(text, start, published):
    """The end written apart from the start, 1–120 days after it and not before publication, or None."""
    for d in _until_dates(text, start):
        if 1 <= (d - start).days <= 120 and d >= published:
            return d
    return None


# ---------- Hijri calendar ----------

def hijri_to_gregorian(year, month, day):
    """The tabular (arithmetic) Islamic calendar. Oman fixes Ramadan and the Eids by moon sighting, so the real date
    can differ by a day or two: good enough for a forecast that says "confirm"."""
    jd = day + math.ceil(29.5 * (month - 1)) + (year - 1) * 354 + (3 + 11 * year) // 30 + 1948439
    return dt.date.fromordinal(jd - 1721425)


def hijri_dates(month, day, start, end):
    """Gregorian dates of a Hijri day-of-year falling between start and end."""
    first = int((start.year - 622) * 1.0307) - 1            # Hijri years run about 11 days shorter
    out = []
    for y in range(first, first + 4):
        d = hijri_to_gregorian(y, month, day)
        if start <= d <= end:
            out.append(d)
    return out
