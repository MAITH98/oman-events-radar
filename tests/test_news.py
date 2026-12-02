"""Omani newspapers: screening feed items, reading articles, event names, remembered stories."""

import unittest

from helpers import ALIASES, CFG, D, RULES
from radar import dates, model, news, pages, places


class ReadingArticles(unittest.TestCase):
    """One article page read into dates, venue, organiser and event name; each article read once."""

    EN_PAGE = """<html><head><meta property="og:description" content="Muscat set to host regional tech leaders">
    <meta property="article:published_time" content="2026-10-20T08:00:00+04:00"></head><body><nav><p>Menu item that should be ignored by the reader</p></nav>
    <article><p>The 3rd Oman Fintech Summit 2026 will be held at the Oman Convention and Exhibition Centre on 18-19 November 2026, bringing together banks and startups.</p>
    <p>The summit is organised by the Central Bank of Oman in partnership with industry players from the region.</p></article></body></html>"""

    AR_PAGE = """<html><head><meta property="og:description" content="تنطلق فعاليات الملتقى الشهر المقبل"></head><body><article>
    <p>تنطلق أعمال «ملتقى عُمان للذكاء الاصطناعي» في واحة المعرفة مسقط يومي ١٢ - ١٣ ديسمبر 2026 بمشاركة واسعة من الشركات الناشئة والجهات الحكومية.</p>
    <p>ويأتي الملتقى بتنظيم من وزارة النقل والاتصالات وتقنية المعلومات ضمن جهود التحول الرقمي في السلطنة.</p></article></body></html>"""

    def test_reads_english_article(self):
        meta, body = pages.read_article(self.EN_PAGE)
        self.assertNotIn("Menu item", body)
        self.assertEqual(meta["og:description"], "Muscat set to host regional tech leaders")
        self.assertEqual(dates.pick_dates(body, D(2026, 10, 20), D(2026, 10, 25)), (D(2026, 11, 18), D(2026, 11, 19)))
        self.assertEqual(places.canonical_venue(body, ALIASES), "Oman Convention & Exhibition Centre")
        self.assertEqual(news.find_organizer(body, "en"), "Central Bank of Oman")
        self.assertEqual(news.event_name("Banks gather in Muscat", body, "en"), "3rd Oman Fintech Summit 2026")

    def test_reads_arabic_article(self):
        _, body = pages.read_article(self.AR_PAGE)
        self.assertEqual(dates.pick_dates(body, D(2026, 10, 24), D(2026, 10, 25)), (D(2026, 12, 12), D(2026, 12, 13)))
        self.assertEqual(places.canonical_venue(body, ALIASES), "Knowledge Oasis Muscat")
        self.assertEqual(news.event_name("خبر", body, "ar"), "ملتقى عُمان للذكاء الاصطناعي")
        self.assertTrue(news.find_organizer(body, "ar").startswith("وزارة النقل"))

    def test_collect_reads_each_article_once(self):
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
                        "keywords_en": ["summit"], "keywords_ar": [], "venue_aliases": ALIASES}}
        state, f = {}, F()
        arts, evs, _ = news.collect(f, cfg, state, D(2026, 10, 25))
        self.assertEqual([a["title"] for a in arts], ["Oman Fintech Summit to open in November"])  # weather filtered out
        self.assertEqual((evs[0].title, evs[0].start, evs[0].tier), ("3rd Oman Fintech Summit 2026", D(2026, 11, 18), "D"))
        news.collect(f, cfg, state, D(2026, 10, 25))
        self.assertEqual(f.calls.count("https://n.example/a"), 1)  # second run used the cache


class Screening(unittest.TestCase):
    """Real headlines from the Oct–Dec 2026 feeds: what is Omani event news and what is not."""

    def why(self, title, summary, lang):
        return news.screen(title, summary, lang, CFG["news"])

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

    def test_excluded_headlines(self):
        cfg = CFG["news"]
        self.assertEqual(news.screen("SalamAir launches flights to Erbil", "a new air show route", "en", cfg), "off-topic")

    def test_abroad_stories_screened(self):
        self.assertEqual(news.screen("مشاركة عُمانية في المهرجان الدولي للمنمنمات وفنون الزخرفة بالجزائر",
                                          "العُمانية: تشارك الفنانة العُمانية أنوار بنت خليفة الحسني", "ar", CFG["news"]), "abroad")
        self.assertEqual(news.screen("Marafi 2 builds cultural bridge between Oman and the UK",
                                          "MANCHESTER: The Omani visual arts exhibition \"Marafi 2\" opened", "en", CFG["news"]), "abroad")

    def test_more_countries_screened(self):
        self.assertEqual(news.screen("6 لاعبين يمثلون منتخبنا المدرسي في الجمنزياد العالمي بالبرازيل", "العُمانية: يشارك المنتخب في بطولة الجمنزياد",
                                     "ar", CFG["news"]), "abroad")

    def test_picture_is_absolute_http_only(self):
        self.assertEqual(news.picture({"og:image": "/thumb/a.jpg"}, "https://alroya.om/post/1/x"), "https://alroya.om/thumb/a.jpg")
        self.assertEqual(news.picture({"twitter:image": "javascript:alert(1)"}, "https://alroya.om/post/1"), "")
        self.assertEqual(news.picture({}, "https://alroya.om/post/1"), "")

    def test_opinion_and_market_sections(self):
        page = '<nav class="breadcrumb"><a href="/">الرئيسية</a><a href="/c">المقالات</a><a href="/r">رؤى</a></nav>'
        self.assertIn("المقالات", news.sections(page))
        self.assertIn("business/markets", news.sections("", "https://www.omanobserver.om/article/1198576/business/markets/dollar-eases"))

    def test_same_event_folded_into_one(self):
        a = {"lang": "ar", "published": "2026-10-25", "source": "الرؤية", "url": "u1", "event": None,
             "title": "انطلاق المهرجان العلمي لتقييم الابتكارات الطلابية ومسابقات الذكاء الاصطناعي بالبريمي",
             "summary": "انطلقت اليوم بمركز البريمي للعلوم والابتكار فعاليات المهرجان العلمي لتقييم الابتكارات الطلابية"}
        b = dict(a, source="جريدة عُمان", url="u2", title='منافسات قوية بـ"المهرجان العلمي لتقييم الابتكارات الطلابية" في البريمي',
                 summary="البريمي- ناصر العبري انطلقت بمركز البريمي للعلوم والابتكار فعاليات المهرجان العلمي لتقييم الابتكارات الطلابية")
        c = dict(a, url="u3", title="Chinese Film Week kicks off in Oman", lang="en", summary="")
        kept = news.fold_duplicates([a, b, c])
        self.assertEqual([k["url"] for k in kept], ["u1", "u3"])
        self.assertEqual(kept[0]["also"], [{"source": "جريدة عُمان", "url": "u2", "title": b["title"]}])


class EventNames(unittest.TestCase):
    """The event's own name from the headline and body."""

    def test_quoted_arabic_event_name(self):
        self.assertEqual(news.event_name('27 ورقة عمل في ندوة "جنوب الباطنة في ذاكرة التاريخ العُماني".. الاثنين', "", "ar"),
                         "ندوة جنوب الباطنة في ذاكرة التاريخ العُماني")

    def test_event_names(self):
        self.assertEqual(news.event_name("45 دولة و9 منظمات تشارك في الكونجرس الطبي للمستشفى السلطاني",
                                              "معرض طبي مصاحب يمتد على مساحة 3500 متر", "ar"),
                         "الكونجرس الطبي للمستشفى السلطاني")
        self.assertEqual(news.event_name('"الوثائق والمحفوظات" تحشد خبراء من 20 دولة',
                                              "تُنظِّم هيئة الوثائق والمحفوظات الوطنية، خلال الفترة من 7 إلى 9 ديسمبر المقبل، "
                                              "المؤتمر الدولي للسمعيات والبصريات بعنوان", "ar"),
                         "المؤتمر الدولي للسمعيات والبصريات بعنوان")
        self.assertEqual(news.event_name("Conference of audiovisuals from December 7 to 9", "", "en"),
                         "Conference of audiovisuals")

    def test_news_names_and_region(self):
        self.assertEqual(news.event_name(
            "MCBS to Host International Conference in Higher Education, Humanities and Social Sciences (ICHESS 2026)", "", "en"),
            "MCBS to Host International Conference in Higher Education, Humanities and Social Sciences (ICHESS 2026)")
        self.assertEqual(news.event_name("Symposium to explore Al Awabi’s historical legacy",
                                              "at the Literary Forum in Al Batinah", "en"),
                         "Symposium to explore Al Awabi’s historical legacy")
        self.assertEqual(news.event_name("Oman to host 3rd Oman Fintech Summit 2026", "", "en"), "3rd Oman Fintech Summit 2026")
        self.assertTrue(news.in_oman("عبري- ناصر العبري تنطلق فعاليات مهرجان حمراء الدروع", CFG["news"]))

    def test_two_word_real_names_kept(self):
        self.assertEqual(news.event_name("Sohar Festival set to open on Nov 19 with expanded attractions", "", "en"), "Sohar Festival")
        self.assertEqual(news.event_name("Symposium to explore Al Awabi’s historical legacy", "at the Literary Forum", "en"),
                         "Symposium to explore Al Awabi’s historical legacy")

    def test_headline_titles_and_lengths(self):
        self.assertEqual(news.event_name("Duqm Sports Forum Begins", "", "en"), "Duqm Sports Forum")
        self.assertEqual(news.event_name('Oman Hosts Regional Workshop on Enhancing Capacity of "One Health"', "", "en"),
                         'Regional Workshop on Enhancing Capacity of "One Health"')
        self.assertEqual(news.event_name("Sohar Festival set to open on Nov 19 with expanded attractions", "", "en"), "Sohar Festival")
        pub = D(2026, 11, 29)
        self.assertEqual(dates.pick_dates("explored at a two-day symposium opening on December 1", pub, pub),
                         (D(2026, 12, 1), D(2026, 12, 2)))
        self.assertEqual(dates.pick_dates("تنطلق الندوة يوم 1 ديسمبر على مدى يومين", pub, pub, lang="ar"),
                         (D(2026, 12, 1), D(2026, 12, 2)))


class RememberedStories(unittest.TestCase):
    """Stories that left their feed still announce their event."""

    def test_story_that_left_its_feed_keeps_its_event(self):
        class EmptyFeed:
            def get(self, url):
                return "<rss><channel></channel></rss>"
        cfg = {"news": dict(CFG["news"], feeds=[{"name": "omandaily", "label": "Oman Daily", "lang": "ar",
                                               "url": "https://www.omandaily.om/rssFeed/0"}])}
        event = lambda name: {"name": name, "start": "2026-12-13", "end": "2026-12-17",
                              "venue": "Oman Convention & Exhibition Centre", "organizer": ""}
        state = {
            "https://www.omandaily.om/article/1215991": {
                "rules": news.RULES_VERSION, "checked": "2026-11-30", "published": "2026-11-30", "sections": [],
                "title": "45 دولة و9 منظمات تشارك في الكونجرس الطبي للمستشفى السلطاني",
                "summary": "تستضيف سلطنة عُمان خلال الفترة من 13 إلى 17 ديسمبر الجاري أعمال الكونجرس الدولي",
                "event": event("الكونجرس الطبي للمستشفى السلطاني")},
            "https://www.omandaily.om/article/1215949": {
                "rules": news.RULES_VERSION, "checked": "2026-11-30", "published": "2026-11-30", "sections": [],
                "title": "مشاركة عُمانية في المهرجان الدولي للمنمنمات وفنون الزخرفة بالجزائر",
                "summary": "العُمانية: تشارك الفنانة العُمانية", "event": event("مهرجان الدولي للمنمنمات")},
        }
        articles, events, _ = news.collect(EmptyFeed(), cfg, state, D(2026, 12, 1))
        self.assertEqual([e.title for e in events], ["الكونجرس الطبي للمستشفى السلطاني"])   # the Algerian story is screened
        self.assertEqual(events[0].source, "news:omandaily")
        self.assertEqual(articles, [])

    def test_ongoing_news_event_is_kept(self):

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


if __name__ == "__main__":
    unittest.main()
