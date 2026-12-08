"""Generic adapters: calendars, schema.org data, calendar links, feeds and page watch."""

import inspect
import unittest

from helpers import CFG, CTX, D, ev
from radar import adapters, dates, model, pages, places


class StructuredData(unittest.TestCase):
    """iCal, JSON-LD, add-to-calendar links and linked .ics files."""

    def test_ical(self):
        text = ("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nDTSTART;VALUE=DATE:20261201\r\nDTEND;VALUE=DATE:20261204\r\n"
                "SUMMARY:Oman AgroFood\\, 2026\r\nURL:https://x\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
        [e] = adapters.parse_ical(text, "t")
        self.assertEqual((e.title, e.start, e.end), ("Oman AgroFood, 2026", D(2026, 12, 1), D(2026, 12, 3)))

    def test_jsonld_nested_status_and_organizer(self):
        page = ('<script type="application/ld+json">{"@type":"ItemList","itemListElement":[{"item":'
                '{"@type":"BusinessEvent","name":"Pitch Night","startDate":"2026-11-10T18:00",'
                '"eventStatus":"https://schema.org/EventPostponed",'
                '"organizer":{"name":"Org","url":"https://org.example"},'
                '"location":{"name":"KOM","address":{"addressLocality":"Muscat"}},'
                '"offers":{"price":"5","priceCurrency":"OMR"}}}]}</script>')
        [e] = adapters.parse_jsonld(page, "t")
        self.assertEqual((e.title, e.venue, e.city, e.ticket_price, e.status_hint, e.organizer_url),
                         ("Pitch Night", "KOM", "Muscat", "5 OMR", "EventPostponed", "https://org.example"))

    def test_google_calendar_link(self):
        page = ('<a href="https://calendar.google.com/calendar/render?action=TEMPLATE&amp;text=Oman+by+UTMB'
                '&amp;dates=20261210/20261213&amp;location=Birkat+Al+Mouz&amp;details=Trail+race">Add</a>')
        [e] = adapters.parse_structured(page, "site:utmb", "https://oman.utmb.world/")
        self.assertEqual((e.title, e.start, e.end, e.venue), ("Oman by UTMB", D(2026, 12, 10), D(2026, 12, 12), "Birkat Al Mouz"))

    def test_google_link_with_utc_times(self):
        page = '<a href="https://www.google.com/calendar/render?action=TEMPLATE&text=Gala&dates=20261231T150000Z/20261231T190000Z">x</a>'
        [e] = adapters.parse_structured(page, "s", "u")
        self.assertEqual((e.start, e.end, e.start_time, e.end_time), (D(2026, 12, 31), None, "19:00", "23:00"))

    def test_outlook_link(self):
        page = ('<a href="https://outlook.live.com/calendar/0/deeplink/compose?subject=Dhofar+Marathon'
                '&startdt=20261219T020000Z&enddt=20261219T080000Z">Outlook</a>')
        [e] = adapters.parse_structured(page, "s", "u")
        self.assertEqual((e.title, e.start, e.start_time), ("Dhofar Marathon", D(2026, 12, 19), "06:00"))

    def test_linked_ics_on_same_site_only(self):
        ics = "BEGIN:VCALENDAR\nBEGIN:VEVENT\nSUMMARY:Oman International Baja\nDTSTART;VALUE=DATE:20261217\nDTEND;VALUE=DATE:20261220\nEND:VEVENT\nEND:VCALENDAR"

        class F:
            asked = []

            def get(self, url):
                self.asked.append(url)
                return ics
        f = F()
        page = '<a href="/events/baja.ics">ics</a><a href="https://elsewhere.example/x.ics">other</a>'
        [e] = adapters.parse_structured(page, "s", "https://www.oaa.om/events/", f)
        self.assertEqual((e.title, e.start, e.end), ("Oman International Baja", D(2026, 12, 17), D(2026, 12, 19)))
        self.assertEqual(f.asked, ["https://www.oaa.om/events/baja.ics"])

    def test_page_without_structured_data_gives_nothing(self):
        self.assertEqual(adapters.parse_structured("<p>Join us on 10 December 2026!</p>", "s", "u"), [])

    def test_experience_oman_local_times_and_places(self):
        page = ('<a href="https://www.google.com/calendar/render?action=TEMPLATE&amp;text=Saint+Levant+Live+in+Concert'
                '&amp;dates=20261212T160000Z/20261212T230000Z&amp;location=Oman+Automobile+Association,+Muscat">x</a>')
        [utc] = adapters.parse_structured(page, "s", "u")
        [local] = adapters.parse_structured(page, "s", "u", local_times=True)
        self.assertEqual((utc.start_time, local.start_time, local.end_time, local.start), ("20:00", "16:00", "23:00", D(2026, 12, 12)))
        # places outside the region list are still in Oman
        for venue in ["Bidiya Dunes, Bidiya", "Jebel Sifah", "Wadi Bani Kharas, Nakhl", "Khadra Bani Daffa - Almudaibi",
                      "Qurum Beach Walkway, Madinat Al Sultan Qaboos"]:
            self.assertEqual(places.region(ev("X", D(2026, 12, 4), venue=venue), CFG["regions"], CFG["places"]), "Oman", venue)


class Feeds(unittest.TestCase):
    """RSS items, also from feeds that are not valid XML."""

    def test_broken_rss_falls_back_and_keeps_undated(self):
        feed = ('<rss><channel><item><title>Oman Expo 2-4 Dec 2026</title><x:y>bad</x:y><link>https://n</link></item>'
                '<item><title>Registration opens for Oman AI Summit</title><link>https://m</link></item></channel></rss>')
        items = list(pages.feed_items(feed))
        self.assertEqual([(title, link) for title, link, _, _ in items],
                         [("Oman Expo 2-4 Dec 2026", "https://n"), ("Registration opens for Oman AI Summit", "https://m")])
        self.assertEqual([dates.find_date_range(title)[0] for title, _, _, _ in items], [D(2026, 12, 2), None])


class PageWatch(unittest.TestCase):
    """Dated lines on organiser and venue pages that name an event."""

    def test_page_watch_lines(self):
        class F:
            def get(self, url):
                return ("<html><body><h3>Oman Design &amp; Build Week</h3><p>19 - 21 April 2027</p>"
                        "<li>Oman Petroleum &amp; Energy Show 26-28 April 2027</li><script>var x='1 Jan 2030'</script></body></html>")
        src = {"name": "connect", "url": "https://connect.example/"}
        out = adapters.page_watch(F(), src, CTX)
        self.assertEqual([(e.title, e.start, e.end) for e in out],
                         [("Oman Design & Build Week", D(2027, 4, 19), D(2027, 4, 21)),
                          ("Oman Petroleum & Energy Show", D(2027, 4, 26), D(2027, 4, 28))])
        self.assertTrue(src["_hash"])

    def test_page_watch_heading_with_styled_word(self):
        # registration.rihal.om/join: the heading styles one word, the date is a chip on its own line
        class F:
            def get(self, url):
                return ('<h1 class="display">Enterprise <span class="accent">AI</span> Workshop</h1>'
                        '<div class="chips"><span class="chip">13–17 December 2026</span>'
                        '<span class="chip">InterCity Hotel, Muscat</span></div>')
        out = adapters.page_watch(F(), {"name": "rihal", "url": "https://registration.example/join"}, CTX)
        self.assertEqual([(e.title, e.start, e.end) for e in out],
                         [("Enterprise AI Workshop", D(2026, 12, 13), D(2026, 12, 17))])

    def test_heading_spans_keep_their_words_apart(self):
        self.assertEqual(pages.page_text_lines("<h4><span>13</span><span>December</span><span>2026</span></h4>"
                                               "<h2>Oman <span>Expo</span></h2>"), ["13 December 2026", "Oman Expo"])

    def test_page_watch_needs_an_event_word(self):
        # real lines from connectthroughus.com (news cards and profiles with their publication dates)
        for t in ["OSW Feature by Swathi Suresh", "The global energy transition is entering a new phase",
                  "Hilal Al Ghaithi - Keey Accounts Manager - Aggrekko",
                  "A recent development by Petroleum Development Oman (PDO) illustrates this transition."]:
            self.assertFalse(model.names_an_event(t), t)
        for t in ["Oman Sustainability Week", "Oman Petroleum & Energy Show", "COMEX Global Technology Show",
                  "ملتقى عُمان للذكاء الاصطناعي", "Muscat Nights"]:
            self.assertTrue(model.names_an_event(t), t)

    def test_page_watch_skips_place_and_button_titles(self):
        class F:
            def get(self, url):
                return ("<p>Muscat, Oman</p><p>Muscat, Oman 18 April 2027</p><p>VISIT WEBSITE 18 April 2027</p>"
                        "<p>08:00 AM 5 Oct 2027</p><p>INDUSTRY NEWS</p><p>5 Oct 2027</p>")
        self.assertEqual(adapters.page_watch(F(), {"name": "x", "url": "https://x.example/"}, CTX), [])


class AdapterContract(unittest.TestCase):
    """Every adapter is called the same way."""

    def test_every_adapter_takes_fetcher_src_ctx(self):
        for name, adapter in adapters.ADAPTERS.items():
            self.assertEqual(list(inspect.signature(adapter).parameters), ["fetcher", "src", "ctx"], name)


if __name__ == "__main__":
    unittest.main()
