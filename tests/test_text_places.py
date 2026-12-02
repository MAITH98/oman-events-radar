"""Text helpers (cleaning, word matching) and places (place list, region, city)."""

import unittest

from helpers import CFG, D, ev
from radar import model, places, text


class WordMatching(unittest.TestCase):
    """One contract per helper: count_words, has_word, mentions_place; clean, digits, months, links."""

    def test_count_words_counts_whole_words_in_both_scripts(self):
        self.assertEqual(text.count_words(["expo", "it"], "Enterprise AI Expo with friends"), 1)   # "it" is not in "with"
        self.assertEqual(text.count_words(["مسقط"], "ليالي مسقط"), 1)
        self.assertEqual(text.count_words(["مسقط"], "بمسقط"), 0)              # an Arabic keyword must stand alone too

    def test_has_word_english_whole_word_arabic_anywhere(self):
        self.assertTrue(text.has_word("Oman Expo 2026", ["expo"]))
        self.assertFalse(text.has_word("Oman exports grow", ["expo"]))
        self.assertTrue(text.has_word("انطلاق بليالي مسقط", ["ليالي مسقط"]))   # Arabic prefixes: a substring is enough

    def test_mentions_place_allows_one_prefix_letter(self):
        self.assertTrue(text.mentions_place("يقام المعرض بدبي", ["دبي"]))
        self.assertFalse(text.mentions_place("الملتقى الأدبي", ["دبي"]))
        self.assertTrue(text.mentions_place("Held in Sohar", ["sohar"]))
        self.assertFalse(text.mentions_place("Soharian art", ["sohar"]))

    def test_clean_drops_direction_marks(self):
        self.assertEqual(text.clean("\u200fمسقط\u200e <b>2026</b>\u2066"), "مسقط 2026")
        self.assertEqual(text.latin_digits("١٢ - ١٥ مارس"), "12 - 15 مارس")
        self.assertEqual((text.month_number("December"), text.month_number("ديسمبر"), text.month_number("x")), (12, 12, None))

    def test_only_web_links_are_kept(self):
        self.assertEqual(text.http_url("https://x.om/a"), "https://x.om/a")
        self.assertEqual(text.http_url("HTTP://x.om/"), "HTTP://x.om/")
        for bad in ("javascript:alert(1)", "data:text/html,x", "ftp://x.om/", "", None):
            self.assertEqual(text.http_url(bad), "", bad)


class Places(unittest.TestCase):
    """The place list: whole names, one Arabic prefix letter, specific places before busy cities."""

    def test_place_is_a_whole_word(self):
        self.assertFalse(text.mentions_place("الملتقى الأدبي والفني", ["دبي"]))
        self.assertTrue(text.mentions_place("يقام المعرض بدبي الأسبوع المقبل", ["دبي"]))

    def test_places(self):
        place_list = CFG["places"]
        self.assertEqual(places.place_of("مهرجان حمراء الدروع للإبل", place_list)["governorate"], "Adh Dhahirah")
        self.assertEqual(places.place_of("Race Village, Birkat Al Mouz", place_list)["governorate"], "Ad Dakhiliyah")
        self.assertEqual(places.place_of("Jawharat Bidiyah Resort", place_list)["name"], "Bidiyah")
        self.assertIsNone(places.place_of("الأدبي في المكتبة", place_list))           # no place inside another word
        # the Al Awabi pair folds into one record (English title leads); a Muscat pair would not
        en = ev("Symposium to explore Al Awabi’s historical legacy", D(2026, 12, 1), tier="D", source="news:observer-local")
        ar = ev("ندوة العوابي عبر التاريخ", D(2026, 12, 1), tier="D", source="news:alroya")
        [one] = model.dedupe([en, ar], {}, place_list)
        self.assertEqual((one.title, one.city, sorted(one.sources)), (en.title, "Al Awabi", ["news:alroya", "news:observer-local"]))
        en = ev("Book talk in Muscat", D(2026, 12, 1), tier="D", source="news:observer-local")
        ar = ev("أمسية شعرية في مسقط", D(2026, 12, 1), tier="D", source="news:alroya")
        self.assertEqual(len(model.dedupe([en, ar], {}, place_list)), 2)

    def test_place_prefers_specific_over_busy_city(self):
        self.assertEqual(places.place_of("MUSCAT: the legacy of the Wilayat of Al Awabi will be explored", CFG["places"])["name"], "Al Awabi")
        en = ev("Symposium to explore Al Awabi’s historical legacy", D(2026, 12, 1), tier="D", source="news:observer-local",
                description="MUSCAT: The historical legacy of the Wilayat of Al Awabi will be explored")
        ar = ev("ندوة العوابي عبر التاريخ", D(2026, 12, 1), tier="D", source="news:alroya")
        self.assertEqual(len(model.dedupe([en, ar], {}, CFG["places"])), 1)

    def test_venue_wins_over_description_for_the_city(self):
        e = ev("Experience Oman IRONMAN Oman", D(2026, 12, 5), venue="Qurum Beach (Shatti Al Qurum), Muscat",
               description="The bike course runs to Barka and back")
        [out] = places.locate([e], CFG["places"])
        self.assertEqual(out.city, "Qurum")


class Regions(unittest.TestCase):
    """Region from the region word lists and the place list."""

    def test_region(self):
        self.assertEqual(places.region(ev("X", D(2026, 1, 1), venue="OCEC, Muscat"), CFG["regions"]), "Oman")
        self.assertEqual(places.region(ev("X", D(2026, 1, 1), city="Riyadh"), CFG["regions"]), "GCC")
        self.assertEqual(places.region(ev("X", D(2026, 1, 1), venue="ITC Maratha, Mumbai"), CFG["regions"]), "Other")
        self.assertEqual(places.region(ev("Surgery day", D(2026, 1, 1), venue="Hall 1"), CFG["regions"]), "Other")


if __name__ == "__main__":
    unittest.main()
