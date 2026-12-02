"""Daily run:  python -m radar [--config sources.json] [--offline] [--today YYYY-MM-DD]

FETCH SOURCES → NEWS → NORMALISE / FILTER → DISCOVER → ANNUAL EVENTS → RECURRENCE → OCCASIONS → DE-DUPLICATE
→ SCORE / VERSION → CARRY / TOMBSTONE → PUBLISH → WATCHLIST → NEWS PAGE → NOTIFY → SAVE STATE → ALERTS

Every step is a fixed rule and has its own function below, called in that order by run(). Outputs land in docs/
(GitHub Pages) and data/state/.
"""

import argparse
import dataclasses
import datetime as dt
import hashlib
import json
import logging
import os
import sys
import urllib.parse

from . import adapters, annual, dates, export, model, news, places
from .fetch import Blocked, Fetcher

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS = os.path.join(ROOT, "docs")
STATE = os.path.join(ROOT, "data", "state")   # files the radar rewrites every run (inputs live in data/input/)

# A source that usually returns at least this many events and suddenly returns none is treated as failing
USUAL_COUNT = 3
# A source that usually returns at least LOW_FROM events is flagged when it returns fewer than 1/LOW_DIVISOR of them
LOW_FROM = 6
LOW_DIVISOR = 2
# Removed records stay published (as "Removed") this long, so the team and the ERP see the removal
KEEP_REMOVED_DAYS = 30
# Occasions are listed from this many days back (a national day just past is still worth a recap post)
OCCASION_BACK_DAYS = 30
# Leads (undated items) leave the review queue after this many days
KEEP_LEADS_DAYS = 45
# The change feed keeps this many days of changes for the ERP to pull
CHANGE_FEED_DAYS = 60
# A discovered site is probed again at most once in this many days
DISCOVERY_RECHECK_DAYS = 7


def _load(path, default):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    return default


def _domain(url):
    host = urllib.parse.urlsplit(url or "").hostname or ""
    return host[4:] if host.startswith("www.") else host


def _event_from_record(rec):
    fields = {f.name for f in dataclasses.fields(model.Event)}
    ev = model.Event(**{k: v for k, v in rec.items() if k in fields and k not in ("start", "end")},
                     start=dt.date.fromisoformat(rec["start"]), end=dt.date.fromisoformat(rec["end"]))
    ev.tier = min(rec.get("tiers") or ["C"])
    ev.source = (rec.get("sources") or ["carried-over"])[0]
    return ev


def all_sources(cfg, discovered):
    """Configured sources + venue/organiser watch entries + auto-discovered event sites."""
    out = [dict(s) for s in cfg["sources"]]
    for group in ("venues", "organisers"):
        for item in cfg.get("watch", {}).get(group, []):
            for i, src in enumerate(item.get("sources", [])):
                out.append({"name": f"{group[:-1]}:{item['name']}" + (f"#{i + 1}" if i else ""),
                            # page_watch titles are heuristic: those results are leads (tier D) for review
                            "tier": "D" if src.get("type") == "page_watch" else "A",
                            "organizer": item["name"] if group == "organisers" else "",
                            "venue": item["name"] if group == "venues" else "", **src})
    for dom, info in sorted(discovered.items()):
        if info.get("status") == "ok":
            out.append({"name": f"site:{dom}", "type": "jsonld", "url": info["url"], "tier": "B",
                        "discovered_from": info.get("from", "")})
    return out


# ---------- FETCH ----------

def fetch_sources(fetcher, sources, known, health, pages, ctx, offline):
    """Run every enabled source's adapter. Returns (dated events, undated leads, report rows).
    A source that errors, or suddenly returns nothing, is unhealthy: its previous events are carried instead."""
    today = ctx.today
    collected, leads, report = [], [], []
    for src in sources:
        if not src.get("enabled", True) or (offline and src["type"] != "csv"):
            continue
        h = health.setdefault(src["name"], {})
        try:
            got = adapters.ADAPTERS[src["type"]](fetcher, src, ctx)
            err = ""
        except Blocked as exc:
            got, err = [], f"blocked by robots.txt ({exc})"
        except Exception as exc:
            got, err = [], f"{type(exc).__name__}: {str(exc)[:120]}"
        for ev in got:
            ev.source, ev.tier = src["name"], src.get("tier", "C")
            if src.get("in_oman"):                     # a source that lists only events in Oman (the tourism portal)
                ev.region = "Oman"
        dated = [e for e in got if e.start]
        leads += [{"title": e.title, "url": e.url, "source": src["name"], "found": today.isoformat()}
                  for e in got if not e.start]
        unhealthy = bool(err) or (not dated and h.get("last_count", 0) >= USUAL_COUNT)
        if unhealthy:
            h["failures"] = h.get("failures", 0) + 1
            if "failing_since" not in h:   # first failure seen: it began the day after the last good run, if known
                last_ok = h.get("last_ok")
                h["failing_since"] = ((dt.date.fromisoformat(last_ok) + dt.timedelta(days=1)).isoformat()
                                      if last_ok and h["failures"] > 1 else today.isoformat())
            # carried records must still pass today's rules (a stricter rule can legitimately empty a watched page)
            carried = [_event_from_record(r) for r in known.values()
                       if src["name"] in r.get("sources", []) and r.get("kind") == "event"
                       and r.get("status") != model.REMOVED
                       and (src["type"] != "page_watch" or model.names_an_event(r["title"]))]
            collected += carried
            err = err or f"returned 0 events (usually ≥{USUAL_COUNT}) – kept previous results"
        else:
            # far fewer than usual: kept, but flagged on the watchlist (a changed page layout often looks like this)
            low = h.get("last_count", 0) >= LOW_FROM and len(dated) < h["last_count"] / LOW_DIVISOR
            h["low"] = f"{len(dated)} events, usually {h['last_count']}" if low else ""
            h.update(failures=0, last_count=len(dated), last_ok=today.isoformat())
            h.pop("failing_since", None)
            collected += dated
        if "_hash" in src:
            old = pages.get(src["name"])
            pages[src["name"]] = {"hash": src["_hash"],
                                  "changed": today.isoformat() if old and old.get("hash") != src["_hash"]
                                  else (old or {}).get("changed", "")}
        report.append((src["name"], len(dated), err))
    return collected, leads, report


def collect_news(fetcher, cfg, news_state, today, offline):
    """Omani newspapers, each event story opened and read once. Returns (articles, events, report rows)."""
    if offline or not cfg.get("news"):
        return [], [], []
    articles, events, report = news.collect(fetcher, cfg, news_state, today)
    return articles, events, list(report)


# ---------- NORMALISE / FILTER ----------

def normalise(collected, cfg, sources, today):
    """Fix end-year typos, keep the date window, drop excluded listings, set the region, and drop events outside
    Oman from aggregators and Oman-only sources."""
    rules = cfg["rules"]
    back = today - dt.timedelta(days=cfg.get("keep_past_days", 730))
    fwd = today + dt.timedelta(days=cfg.get("look_ahead_days", 730))
    for ev in collected:
        model.fix_end_year(ev, rules.get("max_duration_days"))
    collected = [e for e in collected if back <= e.last_day and e.start <= fwd and not model.excluded(e, rules)]
    for ev in collected:
        ev.region = ev.region or places.region(ev, cfg["regions"], cfg.get("places"))
    # aggregators and ticket sellers list online and overseas events on their Muscat pages too
    # (eventbrite.co.uk webinars, Dubai concerts on muscat.platinumlist.net)
    oman_only = {s["name"] for s in sources if s.get("oman_only")}
    return [e for e in collected if not ((e.tier == "C" or e.source in oman_only) and e.region != "Oman")]


# ---------- DISCOVER ----------

def discover(fetcher, events, sources, discovered, cfg, today):
    """One hop from known events: probe each new official website for schema.org Event data.
    A site is (re)checked at most once every DISCOVERY_RECHECK_DAYS and at most `budget` sites per run."""
    dcfg = cfg.get("discovery", {})
    skip = set(dcfg.get("skip_domains", []))
    known = {_domain(s.get("url", "")) for s in sources}
    for ev in events:
        if ev.tier not in ("A", "B") and ev.region != "Oman":
            continue
        for url in (ev.url, ev.organizer_url):
            dom = _domain(url)
            if not dom or dom in skip or dom in known or any(dom.endswith("." + s) for s in skip):
                continue
            discovered.setdefault(dom, {"url": f"https://{urllib.parse.urlsplit(url).netloc}/",
                                        "from": ev.title, "first_seen": today.isoformat(), "status": "new"})
    due = [d for d, i in discovered.items()
           if i.get("status") != "blocked" and (not i.get("checked") or
                                                (today - dt.date.fromisoformat(i["checked"])).days >= DISCOVERY_RECHECK_DAYS)]
    for dom in sorted(due, key=lambda d: discovered[d].get("checked", ""))[: dcfg.get("budget", 15)]:
        info = discovered[dom]
        info["checked"] = today.isoformat()
        try:
            found = adapters.parse_structured(fetcher.get(info["url"]), f"site:{dom}", info["url"], fetcher)
            info["status"] = "ok" if found else "no-feed"
            info["events"] = len(found)
            info.pop("error", None)
        except Blocked:
            info["status"] = "blocked"
        except Exception as exc:
            info["status"] = "error"
            info["error"] = f"{type(exc).__name__}"
            info["failures"] = info.get("failures", 0) + 1


# ---------- ANNUAL EVENTS, RECURRENCE, OCCASIONS ----------

def add_annual_and_recurrence(fetcher, cfg, collected, known, today, offline):
    """Annual watchlist first (confirm each edition, else read its own website, else alert), then the recurrence
    forecast: an edition found by the watchlist stops a forecast from an older one. Returns (events, annual report)."""
    seen_now = [{"title": e.title, "description": e.description, "start": e.start.isoformat(),
                 "end": e.last_day.isoformat(), "kind": e.kind, "status": ""} for e in collected]
    annual_events, annual_report = annual.check(fetcher, cfg.get("annual", []), seen_now, today, offline)
    collected = collected + annual_events
    history = [r for r in known.values() if r.get("kind") == "event" and r["start"] < today.isoformat()]
    for e in collected:                     # past events seen in this run count as history too
        if e.kind == "event" and e.last_day < today and e.tier in ("A", "B"):
            history.append({"series": model.series_key(e.title), "title": e.title, "start": e.start.isoformat(),
                            "end": e.last_day.isoformat(), "venue": e.venue, "url": e.url, "tiers": [e.tier],
                            "relevance": model.score(e, cfg["rules"])[1]})
    collected += model.expected_editions(history, collected, today, cfg.get("expect_horizon_days", 400))
    return collected, annual_report


def add_occasions(cfg, today):
    """National and religious occasions from sources.json, from OCCASION_BACK_DAYS ago to the look-ahead horizon."""
    first = today - dt.timedelta(days=OCCASION_BACK_DAYS)
    fwd = today + dt.timedelta(days=cfg.get("look_ahead_days", 730))
    out = []
    for occ in cfg.get("occasions", []):
        # a fixed-date occasion recurs every year; a Hijri one ("date") is listed for the year it was worked out for
        if occ.get("hijri"):                          # [month, day] on the Islamic calendar, worked out each year
            days = dates.hijri_dates(*occ["hijri"], first, fwd)
        elif occ.get("date"):
            days = [dt.date.fromisoformat(occ["date"])]
        else:
            days = [dt.date(y, occ["month"], occ["day"]) for y in (today.year, today.year + 1)]
        for d in days:
            if first <= d <= fwd:
                out.append(model.Event(title=occ["title"], start=d, source="occasions", tier="A",
                                       kind="occasion", city="Oman", description=occ.get("note", "")))
    return out


# ---------- SCORE / VERSION ----------

def score_and_version(events, cfg, known, today, seq, occurred):
    """Score, rate and identify each de-duplicated event, and give it a new version when its fingerprint changed.
    Returns (records, changes, ids seen, sequence)."""
    rules, aliases = cfg["rules"], cfg.get("venue_aliases")
    publish_at, review_at = cfg["confidence"]["publish"], cfg["confidence"]["review"]
    records, changes, seen_ids = [], [], set()
    for ev in events:
        ev.score, ev.relevance, ev.category = model.rate(ev, rules, aliases)
        if ev.kind == "occasion":
            ev.category, ev.relevance = "National occasion", "High"
        if ev.region in ("", "Unknown"):              # the place list may have filled in the city after normalising
            ev.region = places.region(ev, cfg["regions"], cfg.get("places"))
        ev.confidence = model.confidence(ev)
        ev.id = model.assign_id(ev, {k: v for k, v in known.items() if k not in seen_ids})
        if ev.id in seen_ids:                       # two events claimed the same id: keep both apart
            ev.id = ev.id + "-" + hashlib.sha1(ev.title.encode()).hexdigest()[:4]
        seen_ids.add(ev.id)
        prev = known.get(ev.id, {})
        ev.first_seen = prev.get("first_seen", today.isoformat())
        ev.last_seen = today.isoformat()
        st = model.status(ev, today, publish_at, review_at)
        plan = model.post_plan(ev, cfg["post_plans"]) if st in (model.UPCOMING, model.RESCHEDULED, model.ONGOING) else {}
        rec = export.record(ev, plan, model.hashtags(ev, rules, cfg["base_hashtags"]), st, prev.get("version", 0))
        fp = export.fingerprint(rec)
        if fp != prev.get("fingerprint"):
            rec["version"] += 1
            seq += 1
            kind = "event.created" if not prev else (
                "event.cancelled" if st == model.CANCELLED else
                "event.rescheduled" if prev.get("start") != rec["start"] else "event.updated")
            changes.append(export.change(seq, kind, rec, occurred))
        rec["_fp"] = fp
        records.append(rec)
    return records, changes, seen_ids, seq


# ---------- CARRY / TOMBSTONE ----------

def carry_and_tombstone(known, records, seen_ids, today, seq, occurred):
    """Known records that today's run did not produce. Appends to `records`; returns (changes, vanished, sequence).

    * a record known only from news stories is not tombstoned when its story leaves the feed (papers rotate stories);
      an upcoming one raises a "vanished lead" alert instead
    * a record Removed only because a listing dropped it after it began is restored as Ongoing
    * a Removed record stays published for KEEP_REMOVED_DAYS, then is dropped
    * an event already under way is kept as Ongoing: listings drop events once they have started
    * an upcoming event that vanished although its sources were healthy is tombstoned (status Removed)"""
    changes, vanished = [], []
    now = today.isoformat()
    for rid, prev in known.items():
        if rid in seen_ids or prev.get("kind") != "event":
            continue
        if prev.get("sources") and all(s.startswith("news:") for s in prev["sources"]) and prev.get("status") != model.REMOVED:
            merged_into = any(r.get("start") == prev["start"] and set(prev["sources"]) <= set(r.get("sources", []))
                              for r in records)
            if prev["end"] >= now and not merged_into:
                # an upcoming lead known only from the news that is gone today: not a removal, but worth a look
                vanished.append({"entity": prev["title"], "type": "vanished lead", "alert": True,
                                 "status": f"upcoming ({prev['start']}) but not in today's run", "url": prev.get("url", "")})
            continue
        if prev.get("status") == model.REMOVED:
            if prev["start"] < prev.get("removed_on", "") and now <= prev["end"]:
                # removed only because a listing dropped it after it began: restore it
                records.append({"start_time": "", "end_time": ""}
                               | {k: v for k, v in prev.items() if k not in ("series", "removed_on")}
                               | {"status": model.ONGOING, "version": prev.get("version", 0) + 1, "_fp": None})
                continue
            if (today - dt.date.fromisoformat(prev.get("removed_on", now))).days <= KEEP_REMOVED_DAYS:
                records.append({"start_time": "", "end_time": ""} | {k: v for k, v in prev.items() if k != "series"}
                               | {"_fp": prev.get("fingerprint")})
            continue
        if prev["start"] < now <= prev["end"] and prev.get("status") != model.CANCELLED:
            # already under way: listings drop events once they have started (OCEC's calendar from today, Experience
            # Oman's listing pages), so its absence is not a removal. Kept, unchanged, until it ends.
            records.append({"start_time": "", "end_time": ""} | {k: v for k, v in prev.items() if k != "series"}
                           | {"status": model.ONGOING, "_fp": prev.get("fingerprint")})
            continue
        if prev["end"] >= now:
            tomb = {k: v for k, v in prev.items() if k not in ("fingerprint", "series")}
            tomb.setdefault("schema_version", export.SCHEMA_VERSION)
            tomb.setdefault("start_time", "")
            tomb.setdefault("end_time", "")
            tomb.update(status=model.REMOVED, removed_on=now, version=prev.get("version", 0) + 1, workflow={})
            seq += 1
            changes.append(export.change(seq, "event.removed", tomb, occurred))
            records.append(dict(tomb, _fp=None))
    return changes, vanished, seq


# ---------- PUBLISH ----------

def publish(records, leads, cfg, changes, seq, today, stamp):
    """docs/events.json, events.csv, events.ics, posts.ics, changes.json and leads.json.
    Returns (public records, lead list)."""
    occurred = stamp.isoformat(timespec="seconds")
    os.makedirs(DOCS, exist_ok=True)
    public = [{k: v for k, v in r.items() if not k.startswith("_") and k not in ("fingerprint", "series")}
              for r in records]
    steps = list(dict.fromkeys(s for p in cfg["post_plans"].values() for s in p))
    export.write_json(os.path.join(DOCS, "events.json"),
                      {"schema_version": export.SCHEMA_VERSION, "generated_at": occurred,
                       "count": len(public), "events": public})
    export.write_csv(os.path.join(DOCS, "events.csv"), [r for r in public if r["status"] != model.REMOVED], steps)
    export.write_ics(os.path.join(DOCS, "events.ics"), os.path.join(DOCS, "posts.ics"),
                     public, stamp.strftime("%Y%m%dT%H%M%SZ"))
    feed = _load(os.path.join(DOCS, "changes.json"), {"changes": []})["changes"]
    cutoff = (stamp - dt.timedelta(days=CHANGE_FEED_DAYS)).isoformat()
    feed = [c for c in feed if c["occurred_at"] >= cutoff] + changes
    export.write_json(os.path.join(DOCS, "changes.json"),
                      {"schema_version": export.SCHEMA_VERSION, "latest_sequence": seq, "changes": feed})
    # one entry per lead (keyed by url, or title when there is none): kept leads, new leads, and review-queue items
    lead_key = lambda l: l.get("url") or l.get("title", "")
    review = {lead_key(x): x for x in ({"title": r["title"], "url": r["url"], "source": ", ".join(r["sources"]),
                                        "found": r["first_seen"], "start": r["start"], "status": r["status"]}
                                       for r in public if r["status"] in (model.LEAD, model.NEEDS_REVIEW, model.EXPECTED))}
    by_key = {}
    for l in _load(os.path.join(DOCS, "leads.json"), {"leads": []})["leads"] + leads:
        if "status" not in l:                       # review items are rebuilt from the records below
            by_key.setdefault(lead_key(l), l)
    oldest = (today - dt.timedelta(days=KEEP_LEADS_DAYS)).isoformat()
    lead_list = [l for k, l in by_key.items() if k not in review and l["found"] >= oldest]
    lead_list += list(review.values())
    export.write_json(os.path.join(DOCS, "leads.json"), {"generated_at": occurred, "leads": lead_list})
    return public, lead_list


def build_watchlist(report, health, pages, annual_report, vanished, discovered, cfg, occurred):
    """docs/watchlist.json: every source's health, the annual events, vanished leads and discovered sites.
    A source failing `alert_after_failures` runs in a row is an alert. Returns the entries."""
    alert_after = cfg.get("alert_after_failures", 3)
    watch = [{"entity": n, "type": "source", "events": c, "status": e or "ok",
              "page_changed": pages.get(n, {}).get("changed", "")}
             | ({"alert": True, "failing_since": health[n].get("failing_since", ""), "failures": health[n]["failures"]}
                if health.get(n, {}).get("failures", 0) >= alert_after else
                {"alert": True, "fewer_than_usual": health[n]["low"]} if health.get(n, {}).get("low") else {})
             for n, c, e in report]
    watch += annual_report + vanished
    watch += [{"entity": d, "type": "discovered site", "events": i.get("events", 0),
               "status": i.get("status"), "discovered_from": i.get("from", ""), "checked": i.get("checked", "")}
              for d, i in sorted(discovered.items())]
    export.write_json(os.path.join(DOCS, "watchlist.json"), {"generated_at": occurred, "entities": watch})
    return watch


def publish_news(articles, public, occurred):
    """docs/news.json, each story linked to the radar event it reports."""
    news.link_to_events(articles, public, model.same_event)
    news.write(os.path.join(DOCS, "news.json"), articles, occurred)


def notify(changes):
    """POST the changes to the ERP webhook; the static changes.json feed is the fallback."""
    try:
        if export.send_webhook(changes):
            print(f"webhook: delivered {len(changes)} changes")
    except Exception as exc:
        print(f"webhook: {exc} – ERP can still pull docs/changes.json")


def save_state(records, today, seq, health, pages, discovered, news_state):
    new_known = {}
    for r in records:
        full = {k: v for k, v in r.items() if not k.startswith("_") and k != "fingerprint"}
        new_known[r["id"]] = dict(full, series=model.series_key(r["title"]), fingerprint=r.get("_fp"))
    os.makedirs(STATE, exist_ok=True)
    export.write_json(os.path.join(STATE, "state.json"),
                      {"updated": today.isoformat(), "sequence": seq, "records": new_known,
                       "sources": health, "pages": pages})
    export.write_json(os.path.join(STATE, "discovered.json"), discovered)
    export.write_json(os.path.join(STATE, "news_state.json"), news_state)


def print_alerts(watch, report, public, changes, lead_list, discovered, articles):
    """Alerts as GitHub Actions warnings (shown on the run's summary page), then the per-source table and totals."""
    for w in (w for w in watch if w.get("alert")):
        if w["type"] == "vanished lead":
            print(f"::warning title=Lead vanished::{w['entity']} – {w['status']}")
        elif w["type"] == "annual event":
            print(f"::warning title=Annual event without dates::{w['entity']} usually runs {w['expected']}; "
                  f"no dates found yet{' on ' + w['url'] if w.get('url') else ''}")
        elif w.get("fewer_than_usual"):
            print(f"::warning title=Source returned fewer events::{w['entity']}: {w['fewer_than_usual']}")
        else:
            print(f"::warning title=Source failing::{w['entity']} has failed {w['failures']} runs in a row "
                  f"(since {w['failing_since'] or 'before tracking'}): {w['status']}")
    print(f"{'source':40} events  note")
    for name, count, err in report:
        print(f"{name[:40]:40} {count:6}  {err}")
    by = {}
    for r in public:
        by[r["status"]] = by.get(r["status"], 0) + 1
    print(f"\n{len(public)} records {by} · {len(changes)} changes · {len(lead_list)} leads · "
          f"{sum(1 for i in discovered.values() if i.get('status') == 'ok')} discovered sites with event data · "
          f"{len(articles)} news stories ({sum(1 for a in articles if a.get('event'))} with event details)")


def run(config_path, offline=False, today=None):
    today = today or dt.date.today()
    cfg = _load(config_path, None)
    fetcher = Fetcher(min_delay=cfg.get("min_delay_seconds", 2))
    state = _load(os.path.join(STATE, "state.json"), {})
    known = state.get("records", {})
    health = state.get("sources", {})
    pages = state.get("pages", {})
    seq = state.get("sequence", 0)
    discovered = _load(os.path.join(STATE, "discovered.json"), {})
    news_state = _load(os.path.join(STATE, "news_state.json"), {})
    stamp = dt.datetime.now(dt.timezone.utc)
    occurred = stamp.isoformat(timespec="seconds")
    ctx = adapters.Context(today=today, root=ROOT)

    sources = all_sources(cfg, discovered)
    collected, leads, report = fetch_sources(fetcher, sources, known, health, pages, ctx, offline)
    articles, news_events, news_report = collect_news(fetcher, cfg, news_state, today, offline)
    collected += news_events
    report += news_report
    collected = normalise(collected, cfg, sources, today)
    if not offline:
        discover(fetcher, collected, sources, discovered, cfg, today)
    collected, annual_report = add_annual_and_recurrence(fetcher, cfg, collected, known, today, offline)
    collected += add_occasions(cfg, today)
    events = model.dedupe(collected, cfg.get("venue_aliases"), cfg.get("places"))
    records, changes, seen_ids, seq = score_and_version(events, cfg, known, today, seq, occurred)
    removed, vanished, seq = carry_and_tombstone(known, records, seen_ids, today, seq, occurred)
    changes += removed
    records.sort(key=lambda r: (r["start"], r["title"].lower()))

    public, lead_list = publish(records, leads, cfg, changes, seq, today, stamp)
    watch = build_watchlist(report, health, pages, annual_report, vanished, discovered, cfg, occurred)
    if not offline:
        publish_news(articles, public, occurred)
        if changes:
            notify(changes)
    save_state(records, today, seq, health, pages, discovered, news_state)
    print_alerts(watch, report, public, changes, lead_list, discovered, articles)
    return public, report


def main(argv=None):
    p = argparse.ArgumentParser(prog="radar")
    p.add_argument("--config", default=os.path.join(ROOT, "sources.json"))
    p.add_argument("--offline", action="store_true", help="only read local CSV sources")
    p.add_argument("--today", type=dt.date.fromisoformat, help="pretend today is this date (testing)")
    args = p.parse_args(argv)
    # adapters log a broken page as "  ! <url>: <error>" and carry on; plain lines, like the rest of the run's output
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    _, report = run(args.config, args.offline, args.today)
    # Fail the scheduled job only if every source failed (likely a runner/network problem).
    return 0 if any(not err for _, _, err in report) else 1


if __name__ == "__main__":
    sys.exit(main())
