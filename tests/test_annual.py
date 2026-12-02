"""The annual events watchlist: confirm each edition, read its own site, else alert."""

import unittest

from helpers import D
from radar import annual


class AnnualWatchlist(unittest.TestCase):
    """Each annual event is confirmed, found on its own website, or raised as an alert."""

    def test_annual_watchlist(self):
        utmb = {"name": "Oman by UTMB", "aliases": ["utmb"], "month": 12, "day": 10, "days": 3,
                "url": "https://oman.utmb.world/runners/event-schedule"}
        nights = {"name": "Muscat Nights", "aliases": ["muscat nights", "ليالي مسقط"], "month": 1, "day": 1, "days": 31}

        class Schedule:   # lines as on the real UTMB World Series schedule: other races in other months too
            def get(self, url):
                return "<li>UTMB World Series</li><li>10 - 12 December 2026</li><li>07 - 10 January 2027</li>"
        # not on the radar → the date nearest the usual window is read from the event's own site
        events, report = annual.check(Schedule(), [utmb], [], D(2026, 12, 1))
        self.assertEqual([(e.title, e.start, e.end, e.tier) for e in events], [("Oman by UTMB 2026", D(2026, 12, 10), D(2026, 12, 12), "B")])
        # already on the radar → confirmed, nothing fetched
        rec = {"title": "Oman by UTMB® 2026", "description": "", "start": "2026-12-10", "end": "2026-12-12", "kind": "event", "status": ""}
        events, report = annual.check(None, [utmb], [rec], D(2026, 12, 1))
        self.assertEqual((events, report[0]["status"]), ([], "confirmed"))
        # no site, no record: quiet until 6 weeks before, then an alert and an "Expected" item
        events, report = annual.check(None, [nights], [], D(2026, 11, 1))
        self.assertEqual((events, report[0]["status"]), ([], "not due yet"))
        events, report = annual.check(None, [nights], [], D(2026, 12, 1))
        self.assertTrue(report[0]["alert"])
        self.assertEqual([(e.title, e.start, e.kind) for e in events], [("Muscat Nights 2027", D(2027, 1, 1), "expected")])
        # an Arabic record confirms it too
        rec = {"title": "انطلاق ليالي مسقط", "description": "", "start": "2027-01-01", "end": "2027-01-31", "kind": "event", "status": ""}
        self.assertEqual(annual.check(None, [nights], [rec], D(2026, 12, 1))[1][0]["status"], "confirmed")

    def test_annual_site_unreachable_is_its_own_status(self):

        class Down:
            def get(self, url):
                raise TimeoutError("no answer")
        baja = {"name": "Oman International Baja", "aliases": ["baja"], "month": 12, "day": 17, "days": 3, "url": "https://www.omanauto.org"}
        events, report = annual.check(Down(), [baja], [], D(2026, 12, 1))
        self.assertEqual(report[0]["status"], "site unreachable (TimeoutError)")
        self.assertTrue(report[0]["alert"])
        self.assertEqual([e.kind for e in events], ["expected"])

    def test_annual_reads_mamd_dates(self):

        class Mamd:
            def get(self, url):
                return "<h1>Muscat Arbitration &amp; Mediation Days 2026</h1><p>7-9 December 2026</p><p>Oman Convention &amp; Exhibition Centre</p>"
        mamd = {"name": "Muscat Arbitration & Mediation Days", "aliases": ["mamd"], "month": 12, "day": 7, "days": 3, "url": "https://mamd.om/"}
        [e], _ = annual.check(Mamd(), [mamd], [], D(2026, 12, 1))
        self.assertEqual((e.start, e.end, e.tier), (D(2026, 12, 7), D(2026, 12, 9), "B"))

    def test_annual_hand_row_still_looks_for_the_site(self):

        class Site:
            def get(self, url):
                return ('<script type="application/ld+json">{"@type": "Event", "name": "Rimal Bidiyah Carnival 2026", '
                        '"startDate": "2026-11-19T16:00:00+04:00", "endDate": "2026-12-19T23:00:00+04:00"}</script>')
        entry = {"name": "Bidiyah Sands Carnival", "aliases": ["bidiyah sands carnival", "rimal bidiyah"], "month": 11,
                 "day": 19, "days": 31, "url": "https://experienceoman.om/events/rimal-bidiyah-carnival-2026"}
        hand = {"title": "Bidiyah Sands Carnival 2026", "description": "Team – manual entry, 1 Dec 2026", "start": "2026-11-19",
                "end": "2026-12-19", "kind": "event", "status": ""}
        [e], report = annual.check(Site(), [entry], [hand], D(2026, 12, 1))
        self.assertEqual((e.start, e.end, e.tier, report[0]["status"]), (D(2026, 11, 19), D(2026, 12, 19), "B", "found on its website"))
        # site down: the hand row still confirms it, no alert
        class Down:
            def get(self, url):
                raise TimeoutError()
        events, report = annual.check(Down(), [entry], [hand], D(2026, 12, 1))
        self.assertEqual((events, report[0]["status"]), ([], "confirmed (added by hand)"))

    def test_annual_news_list_needs_the_name_and_a_future_date(self):

        class News:
            def get(self, url):
                return ("<li>Musandam Winter to feature 75 events</li><li>2 November 2026</li>"
                        "<li>Khasab port upgrade</li><li>20 December 2026</li>")
        entry = {"name": "Musandam Winter", "aliases": ["musandam winter"], "month": 12, "day": 1, "days": 31,
                 "url": "https://www.omannews.gov.om/topics/en/129/page/1", "near_alias": True}
        events, report = annual.check(News(), [entry], [], D(2026, 12, 1))
        # 2 Nov is the story's date (past) and 20 Dec sits next to another story: neither is taken; an alert instead
        self.assertEqual((report[0]["status"], [e.kind for e in events]), ("due – no dates found", ["expected"]))


if __name__ == "__main__":
    unittest.main()
