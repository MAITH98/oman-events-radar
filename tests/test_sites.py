"""Single-site readers: Royal Opera House, Platinumlist, season programmes, hotels' festive pages."""

import unittest

from helpers import CTX, D
from radar import adapters, sites


class RoyalOperaHouse(unittest.TestCase):
    """Season data from the page script."""

    def test_rohm_season_data(self):
        page = ('<script>var PERFORMANCES = [{"id": "636", "title": "NABEEL SHUAIL", "detailUrl": "https://x/?i=636", '
                '"dates": [{"label": "Dec 03 2026  7:00 PM"}, {"label": "Dec 04 2026  7:00 PM"}], '
                '"genre": "Arabic Music", "venue": "ROYAL OPERA HOUSE OF MUSICAL ARTS"}, '
                '{"title": "SINDBAD: THE OMANI SAILOR Music by Hisham Gabr", "dates": [{"label": "Dec 19 2026  7:00 PM"}, '
                '{"label": "Dec 17 2026  7:00 PM"}], "venue": "ROYAL OPERA HOUSE MUSCAT"}];\n</script>')

        class F:
            def get(self, url):
                return page
        a, b = sites.rohm(F(), {"name": "venue:ROHM", "url": "https://x"}, CTX)
        self.assertEqual((a.title, a.start, a.end, a.start_time, a.venue),
                         ("Nabeel Shuail", D(2026, 12, 3), D(2026, 12, 4), "19:00", "Royal Opera House of Musical Arts"))
        self.assertEqual((b.title, b.start, b.end), ("Sindbad: The Omani Sailor", D(2026, 12, 17), D(2026, 12, 19)))
        self.assertEqual(b.description, "Music by Hisham Gabr")
        page2 = page.replace("NABEEL SHUAIL", "A Tribute to the Nightingale with Medhat Saleh")
        F.get = lambda self, url: page2
        self.assertEqual(sites.rohm(F(), {"name": "r", "url": "https://x"}, CTX)[0].title, "A Tribute to the Nightingale with Medhat Saleh")


class Platinumlist(unittest.TestCase):
    """Event pages and their calendar links."""

    def test_platinumlist_event_page(self):
        page = ('<meta name="description" content="Buy Saint Levant concert tickets for 12 December 2026 at Oman Automobile '
                'Association in Muscat. Ticket prices start from 25.00 OMR at Platinumlist.net." >'
                '<a href="https://outlook.live.com/calendar/0/deeplink/compose?startdt=20261212T153000&amp;enddt=20261212T190000'
                '&amp;subject=Muscat+Eat+-+Saint+Levant+Concert+Live+in+Muscat&amp;location=Oman">Outlook</a>')
        [e] = sites.parse_platinumlist(page, "platinumlist-muscat", "https://muscat.platinumlist.net/event-tickets/107113/x")
        self.assertEqual((e.title, e.start, e.start_time, e.end_time, e.venue, e.city, e.ticket_price),
                         ("Muscat Eat - Saint Levant Concert Live in Muscat", D(2026, 12, 12), "19:30", "23:00",
                          "Oman Automobile Association", "Muscat", "25.00 OMR"))
        self.assertEqual(sites.parse_platinumlist("<html>Al Hoota Cave – open daily</html>", "p", "u"), [])

    def test_platinumlist_links_without_id(self):
        page = ('<a href="https://muscat.platinumlist.net/event-tickets/109924/aise-kaise">x</a>'
                '<a href="https://muscat.platinumlist.net/event-tickets/inception-at-tonika-jw-marriott-muscat">y</a>')

        class F:
            asked = []

            def get(self, url):
                self.asked.append(url)
                return page if url.endswith(".net/") else ""
        f = F()
        sites.platinumlist(f, {"name": "p", "url": "https://muscat.platinumlist.net/"}, CTX)
        self.assertIn("https://muscat.platinumlist.net/event-tickets/inception-at-tonika-jw-marriott-muscat", f.asked)


class SeasonProgramme(unittest.TestCase):
    """One article listing a whole season."""

    def test_season_programme_article(self):
        body = ("<article><p>ويتضمن البرنامج السنوي خمسة سباقات متتالية في ولايتي بركاء وأدم، حيث يقام السباق الأول خلال الفترة من "
                "29 سبتمبر إلى 1 أكتوبر 2026م، والسباق الثاني من 13 إلى 15 أكتوبر، والسباق الخامس من 1 إلى 3 ديسمبر 2026م.</p>"
                "<p>إضافة إلى مسابقة المزاينة بولاية المصنعة (طوي الشاوي) خلال الفترة من 31 يناير إلى 4 فبراير 2027م، "
                "ومسابقة المزاينة بولاية بركاء (الفليج) خلال الفترة من 17 إلى 21 يناير.</p>"
                "<p>ويشتمل البرنامج كذلك على المهرجان السنوي للاتحاد، المقرر إقامته خلال الفترة من 3 إلى 7 يناير 2027م.</p>"
                "<p>وتقام هذه السباقات في عدد من المحطات، من بينها سباق في محافظة الداخلية خلال الفترة من 7 إلى 8 أكتوبر 2026م، "
                "وسباق في محافظة الوسطى خلال الفترة من 9 إلى 10 ديسمبر.</p><p>" + "نص " * 200 + "</p></article>")
        got = [(e.title, e.start, e.end) for e in sites.parse_programme(
            body, {"name": "camel", "url": "u", "label": "سباقات الهجن الأهلية"}, D(2026, 9, 1))]
        self.assertEqual(got, [
            ("سباقات الهجن الأهلية – السباق الأول", D(2026, 9, 29), D(2026, 10, 1)),
            ("سباقات الهجن الأهلية – السباق الثاني", D(2026, 10, 13), D(2026, 10, 15)),
            ("سباقات الهجن الأهلية – السباق الخامس", D(2026, 12, 1), D(2026, 12, 3)),
            ("مسابقة المزاينة بولاية المصنعة (طوي الشاوي)", D(2027, 1, 31), D(2027, 2, 4)),
            ("مسابقة المزاينة بولاية بركاء (الفليج)", D(2027, 1, 17), D(2027, 1, 21)),
            ("المهرجان السنوي للاتحاد", D(2027, 1, 3), D(2027, 1, 7)),
            ("سباق في محافظة الداخلية", D(2026, 10, 7), D(2026, 10, 8)),
            ("سباق في محافظة الوسطى", D(2026, 12, 9), D(2026, 12, 10))])


class FestivePages(unittest.TestCase):
    """Hotels' New Year's Eve pages by the year they name."""

    def test_festive_pages_by_year(self):
        pages = {"a": "<p>Ring in 2027 with a gala dinner</p>", "b": "<p>New Year's Eve gala dinner</p>",
                 "c": "<p>Celebrate 31 December 2025 with us</p><p>© 2026 Hotel</p>"}

        class F:
            def get(self, url):
                return pages[url]
        src = {"name": "nye", "pages": [{"hotel": "A", "url": "a"}, {"hotel": "B", "url": "b"}, {"hotel": "C", "url": "c"}]}
        got = [(e.title, e.start, e.kind) for e in sites.festive_pages(F(), src, adapters.Context(D(2026, 12, 1)))]
        self.assertEqual(got, [("New Year's Eve at A", D(2026, 12, 31), "event"), ("New Year's Eve at B", D(2026, 12, 31), "expected")])


if __name__ == "__main__":
    unittest.main()
