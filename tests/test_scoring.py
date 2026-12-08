"""Relevance, exclusion, confidence, status, stable ids, recurrence and the post plan."""

import unittest

from helpers import ALIASES, CFG, D, RULES, ev
from radar import model, news


class Relevance(unittest.TestCase):
    """Topic score from keyword weights, plus the event's scale."""

    def test_tech_event_is_high_without_geography_bonus(self):
        e = ev("Enterprise AI Expo", D(2026, 5, 13), venue="Riyadh")
        self.assertEqual(model.score(e, RULES)[1:], ("High", "Tech & AI"))

    def test_marketing_copy_does_not_make_fisheries_tech(self):
        e = ev("IORA Aquaculture & Fisheries Business Forum", D(2026, 12, 1),
               description="innovation, technology and digital solutions for the blue economy")
        self.assertEqual(model.score(e, RULES)[2], "Industry & Energy")

    def test_concert_counts_as_lifestyle(self):
        # decision 1 Dec 2026: all events count, Lifestyle & Culture has a weight; marketing copy still adds no tech
        e = ev("Elissa Live in Muscat concert", D(2026, 11, 13), description="innovation and digital stage")
        self.assertEqual(model.score(e, RULES)[1:], ("Medium", "Lifestyle & Culture"))

    def test_word_it_does_not_count_as_tech(self):
        e = ev("Comedy night", D(2026, 5, 13), description="Join it for fun")
        self.assertNotEqual(model.score(e, RULES)[2], "Tech & AI")

    def test_sports_and_lifestyle_count(self):
        self.assertEqual(model.score(ev("Dhofar Marathon", D(2026, 12, 19)), RULES)[2], "Sports")
        self.assertEqual(news.screen("Dhofar's first full marathon to take runners across Salalah",
                                          "SALALAH: runners will cross the city on December 19", "en", CFG["news"]), "")
        self.assertEqual(news.screen("انطلاق كرنفال رمال بدية بمشاركة واسعة", "بدية- تنطلق فعاليات الكرنفال", "ar", CFG["news"]), "")

    def test_big_events_rate_higher(self):
        aliases = ALIASES
        ironman = ev("Experience Oman IRONMAN Oman", D(2026, 12, 5), venue="Qurum Beach", tier="B",
                     sources=["experience-oman", "news:ona-sport", "news:observer-sports", "allevents-muscat"])
        self.assertIn(model.rate(ironman, RULES, aliases)[1], ("Medium", "High"))
        mijex = ev("The 15th Muscat International Jewelry Exhibition", D(2026, 12, 3), end=D(2026, 12, 7), venue="OCEC",
                   tier="A", sources=["venue:OCEC", "experience-oman"])
        self.assertIn(model.rate(mijex, RULES, aliases)[1], ("Medium", "High"))
        # a one-source talk with no size signal stays where its topic puts it
        talk = ev("Book talk", D(2026, 12, 4), tier="D", sources=["news:alroya"])
        self.assertEqual(model.rate(talk, RULES, aliases)[1], "Low")


class Exclusion(unittest.TestCase):
    """Spam, aggregator junk and always-on listings are dropped; real events stay."""

    def test_spam_and_always_on_aggregator_listing_excluded(self):
        self.assertTrue(model.excluded(ev("House Shifting loading unloading", D(2027, 4, 1)), RULES))
        self.assertTrue(model.excluded(ev("Webinar", D(2024, 6, 2), end=D(2026, 11, 1), tier="C"), RULES))
        # a long official programme is kept
        self.assertFalse(model.excluded(ev("Muscat Nights", D(2026, 1, 1), end=D(2026, 3, 31), tier="A"), RULES))

    def test_end_year_typo_is_corrected(self):
        # OCEC's own calendar: "10th OMAN PLAST 2026" 2026-12-08 → 2027-12-10
        plast = model.fix_end_year(ev("10th OMAN PLAST 2026", D(2026, 12, 8), end=D(2027, 12, 10), tier="A"), 45)
        self.assertEqual(plast.end, D(2026, 12, 10))
        # a genuinely long programme is left alone
        nights = model.fix_end_year(ev("Muscat Nights", D(2026, 1, 1), end=D(2026, 3, 31), tier="A"), 45)
        self.assertEqual(nights.end, D(2026, 3, 31))

    def test_aggregator_junk_excluded(self):
        self.assertTrue(model.excluded(ev("স্বাগতম", D(2027, 3, 1), tier="C", description="Shout out to my newest followers!"), RULES))
        self.assertTrue(model.excluded(ev("welday kashi", D(2027, 1, 27), tier="C", description="worker"), RULES))
        # a short official listing, and a relevant aggregator listing, stay
        self.assertFalse(model.excluded(ev("Rasha Rizk Live in Muscat", D(2026, 12, 4), tier="A"), RULES))
        self.assertFalse(model.excluded(ev("AI Startup Pitch Night", D(2026, 12, 4), tier="C", description="pitch"), RULES))
        self.assertFalse(model.excluded(ev("ملتقى عُمان للذكاء الاصطناعي", D(2026, 12, 4), tier="C"), RULES))
        self.assertFalse(model.excluded(ev("Muscat Eat at Sultan Qaboos Sports Complex in Muscat", D(2026, 12, 3),
                                           tier="C", ticket_price="1.00 OMR"), RULES))

    def test_aggregator_posts_that_are_not_events(self):
        for t, venue in [("Sabir Zaman", "Hamriyah"), ("Show case your Talent", "Ghala"), ("Open Day - December 5", "Mawaleh")]:
            self.assertTrue(model.excluded(ev(t, D(2026, 12, 5), venue=venue, tier="C", description="x" * 200), RULES), t)
        self.assertFalse(model.excluded(ev("Cut SME Software Costs: Build Your Own App", D(2026, 12, 15), tier="C"), RULES))
        self.assertFalse(model.excluded(ev("Winter Art Festival", D(2026, 12, 15), tier="C", description="x" * 200), RULES))

    def test_trade_show_at_a_real_venue_kept(self):
        self.assertFalse(model.excluded(ev("Light Oman", D(2027, 1, 10), end=D(2027, 1, 12),
                                           venue="Oman Convention & Exhibition Centre", tier="C", description="x" * 200), RULES))

    def test_news_card_is_not_an_event(self):
        self.assertFalse(model.names_an_event("Oman’s mega ship recycling yard set for 2029 launch"))


class ConfidenceAndStatus(unittest.TestCase):
    """Confidence points from tiers and corroboration, and the status they give."""

    def test_confidence_and_status(self):
        agg = ev("Pitch Night", D(2026, 12, 1), tier="C", sources=["allevents"], tiers=["C"])
        agg.confidence = model.confidence(agg)
        self.assertEqual(model.status(agg, D(2026, 10, 25), 60, 40), "Needs review")
        both = ev("Pitch Night", D(2026, 12, 1), tiers=["B", "C"], sources=["seed", "allevents"])
        both.confidence = model.confidence(both)
        self.assertEqual(model.status(both, D(2026, 10, 25), 60, 40), "Upcoming")

    def test_cancelled(self):
        e = ev("X", D(2026, 12, 1), status_hint="EventCancelled")
        self.assertEqual(model.status(e, D(2026, 10, 25), 60, 40), "Cancelled")
        self.assertEqual(model.post_plan(e, CFG["post_plans"]), {})

    def test_two_papers_confirm_a_news_event(self):
        two = ev("Muscat Theatre Festival", D(2027, 1, 17), end=D(2027, 1, 24), tier="D",
                 sources=["news:ona-en", "news:timesofoman"], tiers=["D"])
        two.confidence = model.confidence(two)
        self.assertEqual(model.status(two, D(2026, 12, 1), 60, 40), "Upcoming")
        one = ev("Hamra Al Duru festival", D(2026, 12, 12), tier="D", sources=["news:alroya", "news:alroya"], tiers=["D"])
        one.confidence = model.confidence(one)
        self.assertNotEqual(model.status(one, D(2026, 12, 1), 60, 40), "Upcoming")
        sections = ev("X", D(2026, 12, 12), tier="D", sources=["news:ona-en", "news:ona-sport"], tiers=["D"])
        sections.confidence = model.confidence(sections)
        self.assertNotEqual(model.status(sections, D(2026, 12, 1), 60, 40), "Upcoming")   # one paper, two sections

    def test_state_news_agency_is_an_official_source(self):
        ona = [f for f in CFG["news"]["feeds"] if f["name"].startswith("ona-")]
        self.assertTrue(ona and all(f.get("tier") == "B" for f in ona))
        e = ev("مهرجان حمراء الدروع", D(2026, 12, 12), tier="B", sources=["news:ona-dhahirah"], tiers=["B"])
        e.confidence = model.confidence(e)
        self.assertEqual(model.status(e, D(2026, 12, 1), 60, 40), "Upcoming")
        paper = ev("مهرجان حمراء الدروع", D(2026, 12, 12), tier="D", sources=["news:alroya"], tiers=["D"])
        paper.confidence = model.confidence(paper)
        self.assertNotEqual(model.status(paper, D(2026, 12, 1), 60, 40), "Upcoming")


class StableIds(unittest.TestCase):
    """An id survives a reschedule; a new edition gets a new one."""

    def test_stable_id_survives_reschedule_but_not_new_edition(self):
        first = ev("COMEX", D(2026, 9, 6))
        rid = model.assign_id(first, {})
        known = {rid: {"series": model.series_key("COMEX"), "start": "2026-09-06", "kind": "event"}}
        moved = ev("COMEX", D(2026, 10, 1))
        self.assertEqual(model.assign_id(moved, known), rid)
        self.assertEqual(moved.previous_start, "2026-09-06")
        self.assertNotEqual(model.assign_id(ev("COMEX", D(2027, 9, 5)), known), rid)

    def test_monthly_series_keeps_each_editions_id(self):
        # Sep dropped out of the source (past); Oct and Nov must keep their own ids, not shift onto Sep's / Oct's
        key = model.series_key("Startup Majlis")
        known = {"S": {"series": key, "start": "2026-09-10", "kind": "event"},
                 "O": {"series": key, "start": "2026-10-10", "kind": "event"},
                 "N": {"series": key, "start": "2026-11-10", "kind": "event"}}
        october, november = ev("Startup Majlis", D(2026, 10, 10)), ev("Startup Majlis", D(2026, 11, 10))
        self.assertEqual(model.assign_id(october, known), "O")
        self.assertEqual(model.assign_id(november, known), "N")
        self.assertEqual((october.previous_start, november.previous_start), ("", ""))


class Recurrence(unittest.TestCase):
    """Next editions forecast from past ones."""

    def test_expected_next_edition(self):
        hist = [{"series": "comex", "title": "COMEX 2026", "start": "2026-09-06", "end": "2026-09-09",
                 "relevance": "High"}]
        [nxt] = model.expected_editions(hist, [], D(2026, 10, 25))
        self.assertEqual((nxt.title, nxt.start, nxt.end, nxt.kind), ("COMEX 2027", D(2027, 9, 5), D(2027, 9, 8), "expected"))
        self.assertEqual(model.expected_editions(hist, [ev("COMEX 2027", D(2027, 2, 1))], D(2026, 10, 25)), [])

    def test_official_low_series_still_recurs(self):
        hist = [{"series": model.series_key("Muscat Nights"), "title": "Muscat Nights", "start": "2026-01-01",
                 "end": "2026-01-31", "relevance": "Low", "tiers": ["B"]},
                {"series": model.series_key("welday kashi"), "title": "welday kashi", "start": "2026-01-27",
                 "end": "2026-01-27", "relevance": "Low", "tiers": ["C"]}]
        out = model.expected_editions(hist, [], D(2026, 12, 1))
        self.assertEqual([e.title for e in out], ["Muscat Nights"])

    def test_one_off_workshops_do_not_recur(self):
        one_off = ["Huawei Certification Workshop (AI)", "ورشة الذكاء الاصطناعي المؤسسي", "Omantel AI Bootcamp",
                   "دورة تدريبية في الأمن السيبراني", "الدورة التدريبية في الأمن السيبراني", "AI Workshop on 13th December",
                   "Workshop on December 13th", "AI Workshop 13th-17th December", "4th Industrial Revolution Workshop",
                   "Cybersecurity Training Course"]
        recurring = ["Oman HR Workshop 2026", "3rd Corrosion Training Week", "الدورة 29 لمعرض مسقط الدولي للكتاب",
                     "دورة الألعاب الخليجية للشباب", "Oman Education & Training Exhibition", "Golf Course Owners Forum",
                     "Royal Hospital International Congress workshops",
                     "Annual Arbitration Workshop", "ورشة العمل السنوية للمحكمين"]
        for t in one_off:
            self.assertTrue(model.one_off_session(t), t)
        for t in recurring:
            self.assertFalse(model.one_off_session(t), t)
        hist = [{"series": model.series_key(t), "title": t, "start": "2026-12-01", "end": "2026-12-01",
                 "relevance": "High", "tiers": ["B"]} for t in one_off + recurring]
        out = model.expected_editions(hist, [], D(2026, 12, 8))
        self.assertEqual(len(out), len(recurring))

    def test_recurrence_stays_in_its_month(self):
        hist = [{"series": model.series_key("Muscat Nights"), "title": "Muscat Nights", "start": "2026-01-01",
                 "end": "2026-01-31", "relevance": "Low", "tiers": ["B"]}]
        [e] = model.expected_editions(hist, [], D(2026, 12, 1))
        self.assertEqual((e.start, e.end), (D(2027, 1, 1), D(2027, 1, 31)))


class PostPlan(unittest.TestCase):
    """The content plan follows relevance."""

    def test_workflow_depends_on_relevance(self):
        e = ev("X", D(2026, 11, 30), end=D(2026, 12, 2), relevance="High")
        plan = model.post_plan(e, CFG["post_plans"])
        self.assertEqual((plan["brief"], plan["recap"]), (D(2026, 11, 9), D(2026, 12, 3)))
        e.relevance = "Low"
        self.assertEqual(model.post_plan(e, CFG["post_plans"]), {})


if __name__ == "__main__":
    unittest.main()
