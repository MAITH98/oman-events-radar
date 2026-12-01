"""Coverage score against a reference set of events found by hand ("golden set").

    python -m radar.score tests/golden/2026-12.json [docs/events.json]

A reference event is found when a current record (not Removed) names one of its aliases as a whole word in its title
or description and its dates overlap the event's dates. A find counts as automatic unless every matching record
comes only from rows the team added by hand ("manual entry", team sheet as its only source), so the score shows what
the scrapers find on their own.
"""

import datetime as dt
import json
import os
import re
import sys

from .model import clean

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MANUAL = re.compile(r"\bmanual entry\b", re.I)


def _has(alias, text):
    a = alias.lower()
    if a.isascii():
        return bool(re.search(r"(?<!\w)" + re.escape(a) + r"(?!\w)", text.lower()))
    return a in text                              # Arabic words carry prefixes (بال، لل): substring


def _by_hand(record):
    """A record that only the team's hand-added rows produced. Once any scraper also found it (its sources then
    include more than the team sheet), the find counts as automatic."""
    sources = record.get("sources") or []
    return bool(MANUAL.search(record.get("description", ""))) and all(src.startswith("team-") for src in sources)


def matches(ref, records):
    start, end = ref["start"], ref["end"]
    return [r for r in records
            if r.get("status") != "Removed" and r["start"] <= end and r["end"] >= start
            and any(_has(a, clean(f"{r['title']} {r.get('description', '')}")) for a in ref["aliases"])]


def score(golden, records):
    rows, expected = [], []
    for ref in golden["events"]:
        hits = matches(ref, records)
        if ref.get("expected_only"):                   # dates not announced yet: listed as a forecast or not at all
            expected.append({"name": ref["name"], "flagged": any(h.get("kind") == "expected" or "Expected" in h.get("status", "")
                                                                 or h.get("kind") == "event" for h in hits)})
            continue
        manual = bool(hits) and all(_by_hand(h) for h in hits)
        rows.append({"name": ref["name"], "category": ref["category"], "governorate": ref["governorate"],
                     "found": "manual" if manual else "auto" if hits else "missing",
                     "records": [h["title"] for h in hits]})
    total = len(rows)
    auto = sum(r["found"] == "auto" for r in rows)
    manual = sum(r["found"] == "manual" for r in rows)
    by = {}
    for key in ("category", "governorate"):
        for r in rows:
            b = by.setdefault(key, {}).setdefault(r[key], {"total": 0, "auto": 0, "manual": 0})
            b["total"] += 1
            if r["found"] != "missing":
                b[r["found"]] += 1
    return {"reference": golden.get("name", ""), "total": total, "auto": auto, "manual": manual,
            "missing": total - auto - manual, "by": by, "events": rows, "expected": expected}


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    if not argv:
        print(__doc__)
        return 2
    golden = json.load(open(argv[0], encoding="utf-8"))
    events = json.load(open(argv[1] if len(argv) > 1 else os.path.join(ROOT, "docs", "events.json"), encoding="utf-8"))
    out = score(golden, events["events"])
    print(f"{out['reference']}: {out['auto']} of {out['total']} found automatically, {out['manual']} added by hand, "
          f"{out['missing']} missing  (data {events.get('generated_at', '?')})")
    for key, groups in out["by"].items():
        print(f"\nby {key}:")
        for name, b in sorted(groups.items()):
            print(f"  {name:28} auto {b['auto']:2} · manual {b['manual']:2} · of {b['total']:2}")
    print("\nmissing:", ", ".join(r["name"] for r in out["events"] if r["found"] == "missing") or "none")
    print("by hand:", ", ".join(r["name"] for r in out["events"] if r["found"] == "manual") or "none")
    if out["expected"]:
        print("not announced yet:", ", ".join(f"{e['name']} ({'on the radar' if e['flagged'] else 'not listed'})"
                                               for e in out["expected"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
