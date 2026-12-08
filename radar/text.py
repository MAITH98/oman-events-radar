"""Text helpers shared by every rule: cleaning, digits, month names and word matching.

Each word-matching helper has one contract, written in its docstring; call sites pick the one whose contract they
need rather than writing their own regular expression.
"""

import html
import re
import urllib.parse

# ---------- cleaning ----------

# Invisible direction marks (LRM/RLM, embeddings, isolates) that Arabic sites put around names and numbers: they
# break word matching ("‏مسقط" is not "مسقط") and show as stray characters in a spreadsheet.
_BIDI = re.compile("[‎‏‪-‮⁦-⁩]")


def drop_comments(text):
    """Text without HTML comments, in one pass (re.sub(r"<!--.*?-->") rescans the rest for every unclosed one).
    A comment runs from "<!--" to the first "-->" after it, a "<!--" inside it included; an unclosed one is kept."""
    out, pos = [], 0
    while (start := text.find("<!--", pos)) >= 0:
        end = text.find("-->", start + 4)
        if end < 0:
            break
        out += [text[pos:start], " "]
        pos = end + 3
    return "".join(out) + text[pos:]


def clean(text, limit=None):
    """Plain text from HTML or feed text: tags removed, entities decoded, direction marks dropped, white space
    collapsed, and cut at a word boundary with "…" when longer than `limit`.
    clean("<p>Muscat Eat &amp; Drink</p>") → "Muscat Eat & Drink"."""
    # "[^<>]": a stray "<" in text is not a tag (and "[^>]" would rescan the rest for every one of them)
    text = html.unescape(re.sub(r"<[^<>]+>", " ", drop_comments(str(text or ""))))
    text = _BIDI.sub("", text)
    text = re.sub(r"\s+", " ", text).strip()
    if limit and len(text) > limit:
        text = text[: limit - 1].rsplit(" ", 1)[0] + "…"
    return text


_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def latin_digits(text):
    """Arabic-Indic digits as 0–9, so one date pattern reads both: "١٢ - ١٥ مارس" → "12 - 15 مارس"."""
    return (text or "").translate(_AR_DIGITS)


def http_url(url):
    """The URL when it is http(s), else "" (a "javascript:" or "data:" link from a scraped page must never reach a
    calendar or the ERP)."""
    url = url or ""
    return url if urllib.parse.urlsplit(url.strip()).scheme.lower() in ("http", "https") else ""


# ---------- month names ----------

# English months by their first three letters ("Sept." and "September" are both "sep")
MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
AR_MONTHS = {"يناير": 1, "فبراير": 2, "مارس": 3, "أبريل": 4, "ابريل": 4, "إبريل": 4, "مايو": 5,
             "يونيو": 6, "يوليو": 7, "أغسطس": 8, "اغسطس": 8, "سبتمبر": 9, "أكتوبر": 10,
             "اكتوبر": 10, "نوفمبر": 11, "ديسمبر": 12}

# One capturing group each: an English month name, abbreviated or not ("Dec", "December", "Dec."), and an Arabic one
EN_MONTH = r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?"
AR_MONTH = "(" + "|".join(AR_MONTHS) + ")"


def month_number(name):
    """1–12 for an English ("December", "dec") or Arabic ("ديسمبر") month name, else None."""
    return MONTHS.get((name or "")[:3].lower()) or AR_MONTHS.get(name)


# ---------- word matching ----------

def _whole_word(word, low):
    return re.search(r"(?<!\w)" + re.escape(word.lower()) + r"(?!\w)", low)


def count_words(words, text):
    """How many of `words` appear in `text` as whole words, ignoring case, in either script (an Arabic word must
    stand alone too). For keyword weights: "it" does not count inside "with", and each word counts once.
    count_words(["expo", "summit"], "Enterprise AI Expo") → 1."""
    low = (text or "").lower()
    return sum(1 for w in words if _whole_word(w, low))


def has_word(text, words):
    """True when `text` names any of `words`: an English word as a whole word, ignoring case ("expo" is not in
    "export"); an Arabic word anywhere, because Arabic joins prefixes to words ("ليالي مسقط" in "بليالي مسقط").
    has_word("Muscat Eat at Sultan Qaboos Sports Complex", ["muscat eat"]) → True."""
    text = text or ""
    low = text.lower()
    return any(_whole_word(w, low) if w.isascii() else w in text for w in words)


def mentions_place(text, places):
    """True when `text` names any of `places`. English names as whole words; an Arabic name may carry one prefix
    letter (بمسقط، وصحار، لدبي، فصلالة) but never sits inside another word ("دبي" is not in "الأدبي")."""
    text = text or ""
    low = text.lower()
    return any(_whole_word(w, low) if w.isascii() else
               re.search(r"(?<![؀-ۿ])[وبلف]?" + re.escape(w) + r"(?![؀-ۿ])", text)
               for w in places)


def is_arabic(text):
    """True when the text has any Arabic letter: "ندوة العوابي" → True, "Al Awabi" → False."""
    return bool(re.search(r"[؀-ۿ]", text or ""))
