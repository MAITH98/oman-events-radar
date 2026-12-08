"""Hostile markup: a fetched page (up to the 5 MB cap) must never stall the daily run.

Each case below took minutes to hours at 5 MB with the old regexes ("<(tag)\\b.*?</\\1>", "<[^>]+>"), which rescan
the rest of the page for every tag that never closes. They now take about a second at 5 MB; 1 MB is checked here
with a generous bound so the suite stays fast on a slow runner."""

import time
import unittest

from radar import adapters, news, pages
from radar.text import clean

SIZE = 1_000_000
LIMIT = 10  # seconds; quadratic behaviour at this size takes several minutes


def repeat(s):
    return (s * (SIZE // len(s) + 1))[:SIZE]


class HostilePages(unittest.TestCase):

    def assertFast(self, fn, page):
        t = time.monotonic()
        fn(page)
        self.assertLess(time.monotonic() - t, LIMIT)

    def test_page_lines(self):
        for page in (repeat("<h1>a "), repeat("<h1>x</h2>"), repeat("<script>a "), repeat("<h1 a "),
                     repeat("<p "), repeat("<!--a ")):
            self.assertFast(pages.page_text_lines, page)

    def test_article(self):
        for page in (repeat("<nav>a "), repeat("<p>a "), repeat("<article>a "), repeat("<meta name=a "),
                     repeat('<meta name="a" ')):
            self.assertFast(pages.read_article, page)

    def test_jsonld_breadcrumb_and_feed(self):
        self.assertFast(lambda p: adapters.parse_jsonld(p, "x"), repeat('<script type="application/ld+json">a '))
        self.assertFast(lambda p: news.sections(p, ""), repeat('<nav class="breadcrumb">a '))
        self.assertFast(lambda p: list(pages.feed_items(p)), "<rss>" + repeat("<item>a "))
        self.assertFast(clean, repeat("a < b "))

    def test_deeply_nested_jsonld_is_skipped(self):
        page = ('<script type="application/ld+json">' + "[" * 100000 + "]" * 100000 + "</script>"
                '<script type="application/ld+json">{"@type":"Event","name":"Oman Expo","startDate":"2027-01-10"}'
                "</script>")
        self.assertEqual([e.title for e in adapters.parse_jsonld(page, "x")], ["Oman Expo"])


class Elements(unittest.TestCase):
    """The linear element finder matches what the old regexes matched."""

    def test_same_as_regex(self):
        page = ('<div><script>a</script><SCRIPT type="x">b</SCRIPT><script>unclosed <p>one</p><p class="k">two'
                '</p><p>three</div>')
        self.assertEqual([page[s:e] for _, s, e, _ in pages.elements(page, ("p",))], ["one", "two"])
        self.assertEqual(pages.replace_elements(page, ("script",), lambda _: " ").count("script"), 1)

    def test_offsets_survive_letters_that_grow_when_lowercased(self):
        page = "<title>İİİ İstanbul</title><p>Muscat Nights festival opens on 10 December 2026 here</p>"
        self.assertEqual([page[s:e] for _, s, e, _ in pages.elements(page, ("p",))],
                         ["Muscat Nights festival opens on 10 December 2026 here"])

    def test_comments(self):
        self.assertEqual(clean("Muscat <!-- <p>hidden</p> --> Nights"), "Muscat Nights")
        # a stray "<" no longer swallows the text up to the next tag's ">"
        self.assertEqual(clean("a < b <i>c</i>"), "a < b c")
        self.assertEqual(pages.page_text_lines("<div>x</div><!--<div>old</div>--><div>y</div>"), ["x", "y"])
        # a "<!--" inside a comment does not end it early or reveal what follows
        self.assertEqual(pages.page_text_lines("<p>Live 1 Jan</p><!-- <p>Old event 5 Jan 2025</p> <!-- note --> -->"
                                               "<p>x</p>"), ["Live 1 Jan", "-->", "x"])
        # a "<!--" inside a script is code, not a comment
        self.assertEqual(pages.page_text_lines('<script>var m = "<!--"; x();</script><p>Oman Expo 10 December 2026</p>'
                                               "<div>more</div><!-- footer --><p>end</p>"),
                         ["Oman Expo 10 December 2026", "more", "end"])


if __name__ == "__main__":
    unittest.main()
