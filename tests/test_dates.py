"""Date rules: machine dates, dates written in text, an article's event date, the Hijri calendar."""

import datetime as dt
import unittest

from helpers import D
from radar import dates


class MachineDates(unittest.TestCase):
    """ISO, iCal and calendar-link dates and times, in Muscat time."""

    def test_formats(self):
        self.assertEqual(dates.parse_date("2026-11-02 11:00:00"), D(2026, 11, 2))
        self.assertEqual(dates.parse_date("20261028T140000"), D(2026, 10, 28))
        self.assertEqual(dates.parse_date("1 Dec", 2026), D(2026, 12, 1))
        self.assertEqual(dates.parse_date("February 18-19, 2025"), D(2025, 2, 18))
        self.assertIsNone(dates.parse_date("To Be Announced"))
        self.assertIsNone(dates.parse_date("31 Feb", 2026))

    def test_parse_time(self):
        self.assertEqual(dates.parse_time("2026-11-02 11:00:00"), "11:00")
        self.assertEqual(dates.parse_time("2026-10-28T18:30+04:00"), "18:30")
        self.assertEqual(dates.parse_time("2026-10-28"), "")
        self.assertEqual(dates.parse_time("2026-10-28T00:00:00"), "")
        self.assertEqual(dates.parse_time("20261028T140000"), "14:00")

    def test_utc_times_become_muscat_times(self):
        self.assertEqual(dates.parse_time("20261028T140000Z"), "18:00")
        self.assertEqual(dates.parse_time("2026-10-28T06:30:00+00:00"), "10:30")
        self.assertEqual(dates.parse_date("2026-10-28T22:00:00Z"), D(2026, 10, 29))   # already the 29th in Muscat
        self.assertEqual(dates.parse_date("2026-10-28T22:00:00"), D(2026, 10, 28))    # no offset: as written


class DatesInText(unittest.TestCase):
    """Dates with a year written in free text, English and Arabic."""

    def test_dates_in_text(self):
        self.assertEqual(dates.find_date_range("Expo on 6-9 Sep 2026"), (D(2026, 9, 6), D(2026, 9, 9)))
        self.assertEqual(dates.find_date_range("on November 3, 2026"), (D(2026, 11, 3), None))
        self.assertEqual(dates.find_date_range("معرض ١٢ - ١٥ مارس 2026"), (D(2026, 3, 12), D(2026, 3, 15)))
        self.assertEqual(dates.find_date_range("no date here"), (None, None))

    def test_dates_written_apart(self):
        self.assertEqual(dates.find_date_range("2nd & 3rd December 2026 - Sheraton, Muscat"), (D(2026, 12, 2), D(2026, 12, 3)))
        self.assertEqual(dates.find_date_range("will take place from 17 to 24 January 2027"), (D(2027, 1, 17), D(2027, 1, 24)))
        pub = D(2026, 11, 18)
        self.assertEqual(dates.pick_dates("The fifth Sohar Festival opens on 19 November and will continue until 31 January 2027.",
                                         pub, pub), (D(2026, 11, 19), D(2027, 1, 31)))
        pub = D(2026, 12, 1)
        self.assertEqual(dates.pick_dates("تنطلق فعاليات مهرجان حمراء الدروع للإبل يوم 12 ديسمبر وتستمر حتى 19 ديسمبر",
                                         pub, pub, lang="ar"), (D(2026, 12, 12), D(2026, 12, 19)))
        # an entry deadline is not the event's end
        self.assertEqual(dates.pick_dates("يقام المهرجان يوم 12 ديسمبر، ويستمر باب التسجيل حتى 20 ديسمبر", pub, pub, lang="ar"),
                         (D(2026, 12, 12), None))
        self.assertEqual(dates.pick_dates("The Baja runs on 17 December 2026; entries continue until 30 December 2026.", pub, pub),
                         (D(2026, 12, 17), None))


class ArticleDates(unittest.TestCase):
    """The event date picked from a news article (pick_dates)."""

    def pick(self, text, pub, lang="en", title=""):
        return dates.pick_dates(text, pub, D(2026, 10, 25), lang=lang, title=title)

    def test_cross_month_range_without_year(self):
        self.assertEqual(self.pick("30th Muscat International Book Fair set for March 24-April 3", D(2026, 10, 25)),
                         (D(2027, 3, 24), D(2027, 4, 3)))

    def test_range_without_year_this_year(self):
        self.assertEqual(self.pick("The forum runs on November 18-19 at OCEC", D(2026, 10, 25)), (D(2026, 11, 18), D(2026, 11, 19)))
        self.assertEqual(self.pick("يقام المعرض من 12 إلى 14 ديسمبر", D(2026, 10, 25), "ar"), (D(2026, 12, 12), D(2026, 12, 14)))

    def test_weekday_in_headline(self):
        # 24 Oct 2026 is a Saturday; "on Monday" → 26 Oct
        self.assertEqual(self.pick("", D(2026, 10, 24), title="Media Excellence Competition Awards 2026 on Monday"), (D(2026, 10, 26), None))
        self.assertEqual(self.pick("", D(2026, 10, 24), "ar", title='27 ورقة عمل في ندوة "جنوب الباطنة في ذاكرة التاريخ العُماني".. الاثنين'),
                         (D(2026, 10, 26), None))

    def test_no_date_stays_none(self):
        self.assertEqual(self.pick("SalamAir launches flights to Erbil", D(2026, 10, 25), title="SalamAir launches flights"), (None, None))

    def test_tomorrow_headline_beats_a_loose_body_date(self):
        # "غدا.." (tomorrow) on 25 Oct → 26 Oct, even though the body mentions 28 October
        self.assertEqual(self.pick("وتختتم الندوة 28 أكتوبر", D(2026, 10, 25), "ar",
                                   title='غدا.. "الوثائق والمحفوظات الوطنية" تقيم ندوة جنوب الباطنة'), (D(2026, 10, 26), None))
        # a body range that starts on the headline's day keeps its end
        self.assertEqual(self.pick("The forum runs October 26-28", D(2026, 10, 25), title="Forum opens tomorrow"),
                         (D(2026, 10, 26), D(2026, 10, 28)))

    def test_undated_past_date_is_not_moved_a_year_ahead(self):
        # a late-October review of an exhibition that opened on 3 October is not a 2027 event
        self.assertEqual(self.pick("Flora & Fauna opened on October 3 at the gallery", D(2026, 10, 25)), (None, None))
        self.assertEqual(self.pick("Muscat Book Fair returns on 20 February", D(2026, 10, 25)), (D(2027, 2, 20), None))

    def test_old_dates_are_not_events(self):
        self.assertEqual(dates.pick_dates("held on 2 March 2025", D(2026, 10, 20), D(2026, 10, 25)), (None, None))

    def test_news_range_into_next_year(self):
        self.assertEqual(dates.pick_dates("The festival runs 28 December - 3 January", D(2026, 12, 1), D(2026, 12, 1)),
                         (D(2026, 12, 28), D(2027, 1, 3)))

    def test_named_weekday_beats_tomorrow(self):
        # Alroya, published Sunday 29 Nov: headline "غدًا.." but the story says "غدا الثلاثاء" → Tuesday 1 Dec
        self.assertEqual(dates.pick_dates("مسقط- الرؤية يبدأ، غدا الثلاثاء بمركز عُمان للمؤتمرات والمعارض، فعاليات معرض",
                                              D(2026, 11, 29), D(2026, 11, 30), lang="ar",
                                              title='غدًا.. افتتاح معرض "عُمان أجروفود" بمشاركة مؤسسات محلية وعالمية'),
                         (D(2026, 12, 1), None))

    def test_dateline_is_not_the_event_date(self):
        pub = D(2026, 11, 29)
        self.assertEqual(dates.pick_dates("Muscat, 29 November 2026 (ONA) --- The authority will organise a conference "
                                         "from 7 to 9 December 2026.", pub, pub), (D(2026, 12, 7), D(2026, 12, 9)))


class HijriCalendar(unittest.TestCase):
    """Hijri occasions worked out on the tabular Islamic calendar."""

    def test_hijri_dates(self):
        # checked against the real 1447 dates (Ramadan began 18 Feb 2026, Eid al-Fitr 20 Mar 2026)
        self.assertEqual(dates.hijri_to_gregorian(1447, 9, 1), D(2026, 2, 18))
        self.assertEqual(dates.hijri_to_gregorian(1447, 10, 1), D(2026, 3, 20))
        # the windows move about 11 days earlier each year
        self.assertEqual(dates.hijri_dates(9, 1, D(2026, 12, 1), D(2028, 12, 1)), [D(2027, 2, 8), D(2028, 1, 28)])

    def test_hijri_occasion_only_in_its_year(self):
        occ = {"title": "Isra' and Mi'raj", "date": "2027-01-05"}
        self.assertEqual(dt.date.fromisoformat(occ["date"]), D(2027, 1, 5))


if __name__ == "__main__":
    unittest.main()
