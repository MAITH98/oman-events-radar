"""Reading fetched pages: RSS items, an article's meta tags and paragraphs, and the text lines of any page.

Shared by the adapters, the site readers, the annual watchlist and the news reader, so none of them has to import
another for it.
"""

import html
import re
import xml.etree.ElementTree as ET

from .text import clean, drop_comments

# ---------- RSS ----------

def feed_items(text):
    """Yield (title, link, description, pubDate). Falls back to regex for feeds that are not valid XML."""
    try:
        for item in ET.fromstring(text).iter("item"):
            yield item.findtext("title"), item.findtext("link"), item.findtext("description"), item.findtext("pubDate")
        return
    except ET.ParseError:
        pass
    for _, cs, ce, _ in elements(text, ("item",)):
        block = text[cs:ce]
        def tag(name):
            for _, s, e, _ in elements(block, (name,)):
                return re.sub(r"^<!\[CDATA\[|\]\]>$", "", block[s:e].strip())
            return ""
        yield tag("title"), tag("link"), tag("description"), tag("pubDate")


# ---------- elements, in linear time ----------

def elements(page, tags, closers=None, attrs_with=""):
    """Yield (start, content_start, content_end, end) for each "<tag …>content</tag>", as
    re.finditer(r"<(tag)\b[^>]*>(.*?)</\1>", page, re.S | re.I) would, but in time linear in the page.

    That regex rescans to the end of the page for every opening tag that never closes, so a hostile page of
    unclosed tags (0.5 MB of "<script>") stalls the run for minutes. Here a closing tag missing once is missing
    for good, and each opening tag is read once. `closers` lets another tag close the element (a breadcrumb <ol>
    closed by </div>); `attrs_with` keeps only opening tags whose attributes contain that text."""
    # every search runs on the page itself: page.lower() can be longer ("İ" → "i̇"), which would shift the offsets
    opener = re.compile(r"<(%s)\b" % "|".join(tags), re.I)
    closing = {}
    absent, pos = set(), 0
    while m := opener.search(page, pos):
        gt = page.find(">", m.end())
        if gt < 0:
            return
        best, size = -1, 0
        if not attrs_with or attrs_with in page[m.end():gt].lower():
            for tag in closers or (m.group(1).lower(),):
                if tag in absent:
                    continue
                found = closing.setdefault(tag, re.compile(f"</{tag}>", re.I)).search(page, gt + 1)
                i = found.start() if found else -1
                if i < 0:
                    absent.add(tag)
                elif best < 0 or i < best:
                    best, size = i, len(tag) + 3
        if best < 0:
            pos = gt + 1
            continue
        yield m.start(), gt + 1, best, best + size
        pos = best + size


def replace_elements(page, tags, fn):
    """The page with each element (see `elements`) replaced by fn(its whole markup)."""
    out, pos = [], 0
    for start, _, _, end in elements(page, tags):
        out += [page[pos:start], fn(page[start:end])]
        pos = end
    return "".join(out) + page[pos:]


# ---------- articles ----------

# attribute runs are "[^<>]{0,4000}", not "[^>]*": a tag's attributes hold no bare "<" and are never that long, and
# the bound keeps every match short on a page of tags that never close (with "[^>]*" each one scans to the end)
_META = re.compile(r'<meta\s+[^<>]{0,4000}(?:property|name)=["\']([^"\']+)["\'][^<>]{0,4000}content=["\']([^"\']*)["\']', re.I)
_META_REV = re.compile(r'<meta\s+[^<>]{0,4000}content=["\']([^"\']*)["\'][^<>]{0,4000}(?:property|name)=["\']([^"\']+)["\']', re.I)


def read_article(page):
    """Return (meta dict, body text) from an article page."""
    meta = {k.lower(): html.unescape(v) for k, v in _META.findall(page)}
    meta.update({k.lower(): html.unescape(v) for v, k in _META_REV.findall(page) if k.lower() not in meta})
    page = replace_elements(page, ("script", "style", "noscript", "nav", "footer", "header", "aside", "form"),
                            lambda _: " ")
    scope = page
    for start, _, _, end in elements(page, ("article",)):
        if end - start > 500:
            scope = page[start:end]
        break
    paras = [clean(scope[cs:ce]) for _, cs, ce, _ in elements(scope, ("p",))]
    body = "\n".join(p for p in paras if len(p) > 25)
    return meta, body[:8000]


# ---------- any page, as lines ----------

_BLOCK = re.compile(r"</?(p|div|li|h[1-6]|tr|td|section|article|br|span)\b[^<>]*>", re.I)


def page_text_lines(page):
    """The visible text of a page, one line per block element ("<li>10 - 12 December 2026</li>" is one line)."""
    # scripts first: a "<!--" inside a script is code, not a comment
    page = drop_comments(replace_elements(page, ("script", "style", "noscript"), lambda _: " "))
    # a heading stays one line even when it styles a word ("<h1>Enterprise <span>AI</span> Workshop</h1>"); a span
    # becomes a space, so "<span>13</span><span>December</span>" stays "13 December"
    page = replace_elements(page, ("h[1-6]",), lambda h: re.sub(r"</?span\b[^>]*>", " ", h, flags=re.I))
    lines = [clean(x) for x in _BLOCK.sub("\n", page).split("\n")]
    return [x for x in lines if x]
