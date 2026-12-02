"""Reading fetched pages: RSS items, an article's meta tags and paragraphs, and the text lines of any page.

Shared by the adapters, the site readers, the annual watchlist and the news reader, so none of them has to import
another for it.
"""

import html
import re
import xml.etree.ElementTree as ET

from .text import clean

# ---------- RSS ----------

def feed_items(text):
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


# ---------- articles ----------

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


# ---------- any page, as lines ----------

_BLOCK = re.compile(r"</?(p|div|li|h[1-6]|tr|td|section|article|br|span)\b[^>]*>", re.I)


def page_text_lines(page):
    """The visible text of a page, one line per block element ("<li>10 - 12 December 2026</li>" is one line)."""
    page = re.sub(r"<(script|style|noscript)\b.*?</\1>", " ", page, flags=re.S | re.I)
    lines = [clean(x) for x in _BLOCK.sub("\n", page).split("\n")]
    return [x for x in lines if x]
