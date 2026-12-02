"""De-duplication: one record per event across sources, spellings and languages."""

import unittest

from helpers import ALIASES, CFG, CTX, D, RULES, ev
from radar import adapters, model, places


class SameEvent(unittest.TestCase):
    """Two listings of one event merge; editions, rounds and different shows stay apart."""

    def test_same_event_different_spelling(self):
        a = ev("COMEX 2026", D(2026, 9, 6), source="ocec", tier="A")
        b = ev("COMEX", D(2026, 9, 6), source="seed", tier="B", url="https://comex")
        [out] = model.dedupe([b, a])
        self.assertEqual(out.url, "https://comex")         # filled from the lower-trust copy
        self.assertEqual(out.sources, ["ocec", "seed"])

    def test_editions_stay_separate(self):
        a = ev("COMEX 2026", D(2026, 9, 6))
        b = ev("COMEX 2027", D(2026, 9, 10))
        self.assertEqual(len(model.dedupe([a, b])), 2)

    def test_rounds_on_different_dates_stay_separate(self):
        a = ev("Oman International Drift Championship (Rounds)", D(2026, 1, 22))
        b = ev("Oman International Drift Championship (Rounds)", D(2026, 2, 5))
        self.assertEqual(len(model.dedupe([a, b])), 2)

    def test_wider_window_needs_same_venue(self):
        a = ev("Project Oman", D(2026, 11, 2), venue="OCEC")
        b = ev("Project Oman", D(2026, 11, 12), venue="OCEC")
        c = ev("Project Oman", D(2026, 11, 12), venue="Sheraton")
        self.assertEqual(len(model.dedupe([a, b])), 1)
        self.assertEqual(len(model.dedupe([a, c])), 2)

    def test_same_run_same_place_merges(self):
        pl = ev("Muscat Eat at Sultan Qaboos Sports Complex in Muscat", D(2026, 12, 3), end=D(2026, 12, 12),
                venue="Sultan Qaboos Sports Complex", tier="B", source="platinumlist-muscat")
        eo = ev("Muscat Eat Season 9", D(2026, 12, 3), end=D(2026, 12, 12),
                venue="Sultan Qaboos Sports Complex, Bawshar", tier="B", source="experience-oman")
        self.assertEqual(len(model.dedupe([pl, eo])), 1)
        # two different exhibitions at OCEC on the same days stay apart
        agro = ev("Oman Agrofood", D(2026, 12, 1), end=D(2026, 12, 3), venue="OCEC", tier="A", source="venue:OCEC")
        iora = ev("IORA Aquaculture & Fisheries Business Forum", D(2026, 12, 1), end=D(2026, 12, 3), venue="OCEC", tier="A", source="venue:OCEC")
        self.assertEqual(len(model.dedupe([agro, iora])), 2)

    def test_one_night_two_names(self):
        eo = ev("Saint Levant Live in Concert", D(2026, 12, 12), venue="Oman Automobile Association, Muscat", tier="B", source="experience-oman")
        pl = ev("Muscat Eat - Saint Levant Concert Live in Muscat", D(2026, 12, 12), venue="Oman Automobile Association", tier="B", source="platinumlist-muscat")
        self.assertEqual(len(model.dedupe([eo, pl])), 1)
        a = ev("Spacetoon Concert – Muscat", D(2026, 12, 4), venue="Oman Convention & Exhibition Centre (OCEC)", tier="B", source="experience-oman")
        b = ev("The Golden Voice of Spacetoon – Rasha Rizk Live in Muscat", D(2026, 12, 4), venue="Oman Convention & Exhibition Centre", tier="A", source="venue:OCEC")
        self.assertEqual(len(model.dedupe([a, b])), 1)
        # two different concerts at the same venue on one night stay apart
        c = ev("Jazz Night Live", D(2026, 12, 4), venue="Oman Convention & Exhibition Centre", tier="B", source="x")
        self.assertEqual(len(model.dedupe([b, c])), 2)

    def test_same_day_same_name_merges(self):
        eo = ev("Abida Parveen Live in Concert", D(2026, 12, 11), city="Muscat", tier="B", source="experience-oman")
        pl = ev("Muscat Eat - Abida Parveen Concert Live in Muscat", D(2026, 12, 11), city="Muscat", tier="B", source="platinumlist-muscat")
        self.assertEqual(len(model.dedupe([eo, pl])), 1)
        race = ev("Experience Oman IRONMAN Oman", D(2026, 12, 5), venue="Qurum Beach", tier="B", source="experience-oman")
        lead = ev("السبت .. سلطنة عُمان تستضيف سباق الرجل الحديدي", D(2026, 12, 5), tier="D", source="news:ona-sport")
        self.assertEqual(len(model.dedupe([race, lead])), 1)
        a = ev("Conference of audiovisuals", D(2026, 12, 7), end=D(2026, 12, 9), tier="D", source="news:observer-local")
        b = ev("المؤتمر الدولي للسمعيات والبصريات بعنوان", D(2026, 12, 7), end=D(2026, 12, 9), tier="D", source="news:alroya")
        self.assertEqual(len(model.dedupe([a, b])), 1)
        # one shared name word on the same night is not enough between two listings with venues
        x = ev("Saad Ramadan Live", D(2026, 12, 17), venue="Hall A", city="Muscat", tier="B", source="p")
        y = ev("Ramadan Nights Bazaar", D(2026, 12, 17), venue="Hall B", city="Muscat", tier="B", source="q")
        self.assertEqual(len(model.dedupe([x, y])), 2)

    def test_new_years_eve_at_two_hotels_stay_apart(self):
        a = ev("New Year's Eve at Kempinski Hotel Muscat", D(2026, 12, 31), city="Muscat", tier="B", source="hotels")
        b = ev("New Year's Eve at Al Bustan Palace, a Ritz-Carlton Hotel", D(2026, 12, 31), city="Muscat", tier="B", source="hotels")
        self.assertEqual(len(model.dedupe([a, b])), 2)

    def test_spelling_and_venue_aliases_merge(self):
        aliases = ALIASES
        a = ev("Muscat International Jewellery Exhibition", D(2026, 12, 3), end=D(2026, 12, 7), venue="Oman Convention & Exhibition Centre (OCEC)", tier="B", source="experience-oman")
        b = ev("The 15th Muscat International Jewelry Exhibition – MIJEX", D(2026, 12, 3), end=D(2026, 12, 7), venue="OCEC", tier="A", source="venue:OCEC")
        self.assertEqual(len(model.dedupe([a, b], aliases)), 1)
        a = ev("Spacetoon Concert – Muscat", D(2026, 12, 4), venue="Madinat Al Irfan Theater, Oman Convention & Exhibition Centre (OCEC)", tier="B", source="experience-oman")
        b = ev("The Golden Voice of Spacetoon – Rasha Rizk Live in Muscat", D(2026, 12, 4), venue="OCEC Oman Convention & Exhibition Centre", tier="A", source="venue:OCEC")
        self.assertEqual(len(model.dedupe([a, b], aliases)), 1)


class NewsLeadsFold(unittest.TestCase):
    """News leads in the other language fold into the confirmed event, or pair up with each other."""

    def test_news_lead_in_other_language_folds_into_confirmed_event(self):
        aliases = ALIASES
        agro = ev("Oman Agrofood", D(2026, 12, 1), end=D(2026, 12, 3), venue="OCEC", tier="A", source="venue:OCEC")
        lead = ev("معرض عُمان أجروفود", D(2026, 12, 1), venue="Oman Convention & Exhibition Centre", tier="D",
                  source="news:alroya")
        [out] = model.dedupe([agro, lead], aliases)
        self.assertEqual(out.title, "Oman Agrofood")
        self.assertEqual(out.sources, ["news:alroya", "venue:OCEC"])
        # two events at the venue that week: the one whose name sounds the same ("أجروفود" = "Agrofood") takes it …
        agro = ev("Oman Agrofood", D(2026, 12, 1), end=D(2026, 12, 3), venue="OCEC", tier="A", source="venue:OCEC")
        iora = ev("IORA Aquaculture Forum", D(2026, 11, 30), end=D(2026, 12, 2), venue="OCEC", tier="A", source="venue:OCEC")
        lead = ev("معرض عُمان أجروفود", D(2026, 12, 1), venue="Oman Convention & Exhibition Centre", tier="D",
                  source="news:alroya")
        self.assertEqual(sorted(e.title for e in model.dedupe([agro, iora, lead], aliases)), ["IORA Aquaculture Forum", "Oman Agrofood"])
        # … and a story naming neither stays apart for review
        lead = ev("معرض دولي للتقنية", D(2026, 12, 1), venue="Oman Convention & Exhibition Centre", tier="D", source="news:alroya")
        self.assertEqual(len(model.dedupe([agro, iora, lead], aliases)), 3)
        self.assertEqual(model.skeletons("عُمان"), set())

    def test_season_festival_pair_with_different_openings(self):
        en = ev("Sohar Festival set to open on Nov 19 with expanded attractions", D(2026, 11, 19), end=D(2027, 1, 31),
                venue="Sohar", tier="D", source="news:observer-local")
        ar = ev("مهرجان صحار", D(2026, 11, 15), end=D(2027, 1, 31), venue="Sohar", tier="D", source="news:alroya")
        [one] = model.dedupe([en, ar], ALIASES, CFG["places"])
        self.assertEqual((one.start, one.end, one.city), (D(2026, 11, 19), D(2027, 1, 31), "Sohar"))
        # a two-day event a week apart is not the same thing
        a = ev("Sohar book talk", D(2026, 12, 1), end=D(2026, 12, 2), venue="Sohar", tier="D", source="news:observer-local")
        b = ev("أمسية في صحار", D(2026, 12, 7), end=D(2026, 12, 8), venue="Sohar", tier="D", source="news:alroya")
        self.assertEqual(len(model.dedupe([a, b], ALIASES, CFG["places"])), 2)

    def test_more_cross_language_pairs(self):
        aliases, places = ALIASES, CFG["places"]
        en = ev("3rd Royal Hospital International Congress", D(2026, 12, 13), end=D(2026, 12, 17),
                venue="Oman Convention & Exhibition Centre", tier="D", source="news:observer-local")
        ar = ev("الكونجرس الطبي للمستشفى السلطاني", D(2026, 12, 13), end=D(2026, 12, 17),
                venue="Oman Convention & Exhibition Centre", tier="D", source="news:omandaily")
        self.assertEqual(len(model.dedupe([en, ar], aliases, places)), 1)
        en = ev("Symposium to explore Al Awabi’s historical legacy", D(2026, 12, 1), end=D(2026, 12, 2), tier="D", source="news:observer-local")
        ar = ev("ندوة العوابي عبر التاريخ", D(2026, 12, 1), tier="D", source="news:alroya")
        [one] = model.dedupe([en, ar], aliases, places)
        self.assertEqual((one.start, one.end), (D(2026, 12, 1), D(2026, 12, 2)))

    def test_manual_sports_rows_and_later_news(self):
        src = {"name": "team-seed-2026", "type": "csv", "path": "data/input/seed_events_2026.csv", "default_year": 2026}
        rows = {e.title: e for e in adapters.csv_file(None, src, CTX)}
        for title, start, end in [("Bidiyah Sands Carnival 2026", D(2026, 11, 19), D(2026, 12, 19)),
                                  ("Oman by UTMB", D(2026, 12, 10), D(2026, 12, 12)),
                                  ("Oman International Baja", D(2026, 12, 17), D(2026, 12, 19)),
                                  ("Dhofar Marathon 2026", D(2026, 12, 17), D(2026, 12, 19))]:
            self.assertEqual((rows[title].start, rows[title].end), (start, end), title)
            rows[title].tier = "B"
            self.assertFalse(model.excluded(rows[title], RULES), title)
            self.assertEqual(places.region(rows[title], CFG["regions"]), "Oman", title)
        # a later Arabic story about the marathon in Salalah folds into the manual row instead of doubling it
        aliases = ALIASES
        lead = ev("ماراثون ظفار", D(2026, 12, 19), venue=places.canonical_venue("في صلالة", aliases), tier="D", source="news:omandaily")
        out = model.dedupe([rows["Dhofar Marathon 2026"], lead], aliases)
        self.assertEqual([e.title for e in out], ["Dhofar Marathon 2026"])
        # an English story naming the Baja's place folds into the Baja, not into the carnival running at the same time
        lead = ev("Oman International Baja", D(2026, 12, 17), venue="Bidiyah", tier="D", source="news:timesofoman")
        out = model.dedupe([rows["Bidiyah Sands Carnival 2026"], rows["Oman International Baja"], lead], aliases)
        self.assertEqual(sorted(e.title for e in out), ["Bidiyah Sands Carnival 2026", "Oman International Baja"])


if __name__ == "__main__":
    unittest.main()
