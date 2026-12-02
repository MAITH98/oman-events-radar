"""Coverage against the golden set (python -m radar.coverage)."""

import unittest

from radar import coverage


class Coverage(unittest.TestCase):
    """Automatic finds and hand-added rows are counted apart."""

    def test_score_counts_auto_and_manual_apart(self):
        golden = {"events": [
            {"name": "UTMB", "aliases": ["utmb"], "start": "2026-12-10", "end": "2026-12-12", "category": "Sports", "governorate": "Ad Dakhiliyah"},
            {"name": "Baja", "aliases": ["baja", "باها"], "start": "2026-12-17", "end": "2026-12-19", "category": "Sports", "governorate": "North Al Sharqiyah"},
            {"name": "Sindbad", "aliases": ["sindbad"], "start": "2026-12-17", "end": "2026-12-19", "category": "Show", "governorate": "Muscat"}]}
        records = [
            {"title": "Oman by UTMB", "description": "Team – manual entry, 1 Dec 2026", "start": "2026-12-10", "end": "2026-12-12", "status": "Upcoming", "sources": ["team-seed-2026"]},
            {"title": "رالي باها عُمان الدولي", "description": "", "start": "2026-12-17", "end": "2026-12-17", "status": "Lead – verify"},
            {"title": "Sindbad: The Omani Sailor", "description": "", "start": "2027-12-17", "end": "2027-12-19", "status": "Upcoming"}]
        out = coverage.score(golden, records)
        self.assertEqual((out["auto"], out["manual"], out["missing"]), (1, 1, 1))   # next year's Sindbad does not count
        records[0]["sources"] = ["experience-oman", "team-seed-2026"]                  # a scraper found it too
        self.assertEqual(coverage.score(golden, records)["auto"], 2)


if __name__ == "__main__":
    unittest.main()
