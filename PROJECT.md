# Oman Events Radar — project guide

This file explains how the whole repository works: what runs, where each piece of code lives, which files you edit and
which files are generated. Start with [README.md](README.md) for what the radar does, then come here for how.

## 1. What it is

Two parts in one repository:

| Part | Folder | Language | What it does |
| --- | --- | --- | --- |
| **The radar** | `radar/` | Python 3.12, standard library only | Every morning it reads event listings, venue and organiser sites, and Omani newspapers, then publishes one clean list of events in Oman as JSON, CSV and calendar files |
| **The website** | `demo/` | React Router 8, Tailwind CSS 4, TypeScript | A public, visitors-only guide built from those files: home, calendar, event pages, news, and the API docs |

The radar is **rule-based**. It uses no AI model: every decision (is this an event, which date, is it a duplicate, is it
in Oman) is a fixed rule you can read and test.

A GitHub Action (`.github/workflows/daily.yml`) runs it at 07:00 Muscat time, commits the new files and deploys the
website to GitHub Pages.

## 2. Repository map

```text
oman-events-radar/
├── PROJECT.md              ← this guide
├── README.md               what it does, with screenshots
├── CONTRIBUTING.md         how to add an event, a source or a rule
├── SECURITY.md             how the radar protects itself; how to report a problem
├── sources.json            THE configuration: sources, news feeds, places, venues, rules (section 5)
│
├── radar/                  the radar (Python package, run with `python -m radar`)
├── tests/                  radar tests (unittest) and golden coverage sets
│   └── golden/             hand-checked lists of real events, used to measure coverage
│
├── data/
│   ├── input/              files PEOPLE edit: the team's seed and curated event lists (CSV)
│   └── state/              files the RADAR rewrites every run: memory between runs — do not edit
├── community/
│   └── submissions.csv     events sent in by the public (read like any CSV source)
│
├── docs/                   the published API (GitHub Pages) — generated, see docs/README.md
│   ├── INTEGRATION.md      guide for systems that consume the API (ERP, webhook)
│   └── team/               the original single-page team calendar
│
├── demo/                   the website (section 7)
├── assets/readme/          pictures and video used by README.md
└── .github/workflows/      the daily job
```

**Rule of thumb:** you edit `sources.json`, `data/input/`, `community/`, `radar/`, `demo/` and the `.md` files.
Everything in `docs/*.json|csv|ics` and `data/state/` is written by the radar; a hand edit is lost on the next run.

## 3. The daily pipeline

`radar/__main__.py` → `run()` calls these steps in order. Each step is one function with the same name.

| # | Step | What happens |
| --- | --- | --- |
| 1 | `fetch_sources` | Each source in `sources.json` is read by its adapter (section 6). A failing source keeps its last good events and is reported in the watchlist |
| 2 | `collect_news` | Omani newspaper RSS feeds (EN + AR) are read; each new article is fetched once and its event name, dates, venue and organiser extracted (`news.py`) |
| 3 | `normalise` | Junk is dropped (`model.excluded`), end years fixed, places and regions filled, events outside Oman removed |
| 4 | `discover` | Organiser and venue sites linked from events are probed for structured event data (at most `discovery.budget` a day) |
| 5 | `add_annual_and_recurrence` | Known yearly events (`annual` in `sources.json`) are checked on their official sites; past editions predict the next one as "Expected – confirm" |
| 6 | `add_occasions` | National and religious days, with Hijri dates converted by arithmetic |
| 7 | `model.dedupe` | The same event from several sources becomes one record (name spelling, same run at the same place, same day and name, news pairs) |
| 8 | `score_and_version` | Each record gets a topic score, a scale score, a confidence and a status; changes get a version number |
| 9 | `carry_and_tombstone` | Records missing today: started events stay **Ongoing**, events wrongly removed are restored, others become **Removed** (kept 30 days so integrations see it) |
| 10 | `publish` | Writes `docs/events.json`, `events.csv`, `events.ics`, `posts.ics`, `changes.json`, `leads.json` |
| 11 | `build_watchlist` | Source health, alerts and the annual-events watchlist → `docs/watchlist.json` |
| 12 | `publish_news` | `docs/news.json` |
| 13 | `notify` | Signed webhook to the ERP, if configured |
| 14 | `save_state` | `data/state/state.json`, `news_state.json`, `discovered.json` |
| 15 | `print_alerts` | Problems printed as GitHub `::warning` lines |

### Trust and status

- **Source tiers:** A (official organiser), B (official listing / Oman News Agency), C (curated aggregator), D (news / open
  listings). A tier gives a starting confidence; two different newspapers confirming the same event add 10.
- **Confidence thresholds** (`confidence` in `sources.json`): **60** or more is published; **40–59** is "Needs review";
  below 40 stays a lead.
- **Statuses** (constants in `radar/model.py`): `Upcoming`, `Ongoing`, `Rescheduled`, `Cancelled`, `Occasion`, `Past`,
  `Removed`, `Lead – verify`, `Needs review`, `Expected – confirm`. The website shows only Upcoming, Ongoing,
  Rescheduled and Occasion (`demo/app/features/events/statuses.ts`).

## 4. Radar module map

Each concern lives in one module. Imports go one way: `__main__` → steps → helpers.

| Module | Holds |
| --- | --- |
| `__main__.py` | `run()` and its step functions; named constants for every time window |
| `fetch.py` | The only network client: public-address check on every hop, TLS verified, robots.txt (crawl delay capped at 30 s), 5 MB cap, per-host delay |
| `adapters.py` | Generic readers: JSON-LD, calendar links, `.ics`, WordPress Events Calendar, page watch, CSV; the `ADAPTERS` registry and `Context` |
| `sites.py` | Readers for one specific site each: ROHM, Platinumlist, the camel-racing season programme, hotels' festive pages |
| `pages.py` | Reading a page: article metadata, visible text lines, RSS/Atom items |
| `news.py` | Newspaper pipeline: screening, event name, organiser, dates, folding duplicate stories; `RULES_VERSION` |
| `dates.py` | All date reading: English and Arabic dates, ranges, "until", "tomorrow", weekdays, lengths ("two-day"), Hijri |
| `places.py` | Venue names (`venue_aliases`), place lookup (`places`), regions |
| `text.py` | Cleaning text, Arabic digits, month tables, word and place matching, http(s)-only URLs |
| `model.py` | The `Event` record, statuses, title normalisation, exclusion, de-duplication, scoring, confidence, ids, post plans |
| `annual.py` | The yearly-events watchlist: confirm on the official site or flag "site unreachable" |
| `export.py` | Writers for JSON, CSV (formula-safe), ICS; change feed; signed webhook |
| `coverage.py` | Measures coverage against `tests/golden/*.json` |

**`RULES_VERSION`** (`news.py`): articles are read once and remembered in `data/state/news_state.json`. When you change
how articles are read, raise this number so every remembered article is read again on the next run.

## 5. `sources.json` reference

| Key | What it controls |
| --- | --- |
| `sources` | The listings read every day: `name`, `type` (adapter), `url` or `path`, `tier`, plus options such as `oman_only`, `in_oman`, `local_times`, `more_urls` |
| `watch.venues`, `watch.organisers` | Venue and organiser sites watched for new events (ROHM, museums, …) |
| `discovery` | Daily budget and skipped domains for probing new sites |
| `news` | RSS feeds (each with a `tier`), keywords (EN/AR), title filters, sections to skip, foreign and Omani place words |
| `annual` | Yearly events: name, aliases, usual month, official site |
| `occasions` | National and Hijri occasions |
| `places` | Cities and neighbourhoods with their governorate (a neighbourhood beats its city) |
| `venue_aliases` | Other spellings of a venue → its canonical name |
| `regions` | Governorates and the words that point to them |
| `rules` | Categories and their keywords, excluded words, longest believable event (`max_duration_days`) |
| `confidence` | Publish and review thresholds |
| `post_plans`, `base_hashtags` | Content-plan defaults (kept in the API for the team; not shown on the website) |

## 6. Adding things

- **An event by hand:** add a row to `data/input/curated_2026-27.csv` (team) or `community/submissions.csv` (public).
  Same columns as the team sheet.
- **A source with structured data** (JSON-LD, calendar links, `.ics`): add an entry to `sources` with `type: "jsonld"`.
  No code needed.
- **A site that needs its own reader:** write a function `name(fetcher, src, ctx)` in `radar/sites.py` that returns a
  list of `model.Event`, register it in `adapters.ADAPTERS`, add the source with `type: "name"`, and add a test in
  `tests/test_sites.py` with a saved sample of the page.
- **A venue spelling or place:** `venue_aliases` or `places` in `sources.json`.
- **A rule change:** change the rule, add a test that shows the case it fixes, run the coverage check (section 8).

Every network request must go through `fetch.Fetcher.get`; never call `urllib` directly.

## 7. The website (`demo/`)

React Router 8 in framework mode, pre-rendered to static pages (`ssr: false`). Styling is Tailwind CSS 4 with one
design system; see [demo/README.md](demo/README.md) for the tokens, type scale and components, and
[demo/docs/component-registry.md](demo/docs/component-registry.md) for every shared component.

```text
demo/app/
├── root.tsx, routes.ts     app shell and route table
├── routes/                 thin route files: read the URL, load data, compose features
├── shell/                  SiteHeader, SiteFooter
├── features/
│   ├── events/             api.ts (loading + validation), statuses.ts, filters, event components (cards, badges, month grid, actions)
│   ├── home/               home page: hero, venue map (TwinMap + useMapView + MapControls), dashboard
│   ├── sources/            source logos and kinds
│   ├── media/              pictures fetched at build time (public-address checked)
│   └── docs/               the API documentation pages
└── shared/
    ├── ui/                 Button, HeroCard, PageHeader, Panel, Eyebrow, MenuButton, Segmented, brand/ (logo, wordmark)
    ├── i18n/               en.ts, ar.ts — every visible string in both languages
    ├── dates.ts            Muscat dates and formatters
    └── search.ts           bilingual search (synonyms, place tree)
```

**Rules for website code:** use the shared components and tokens instead of hand-written class strings; every string in
both `en.ts` and `ar.ts`; RTL-safe classes (`ms-`/`me-`, `ps-`/`pe-`); 44 px touch targets; on phones a row of options
becomes a dropdown (`MenuButton`); no sideways scrolling at 320 px.

## 8. Running and testing

```bash
# radar
python3 -m unittest discover -s tests            # all radar tests
python3 -m radar --offline --today 2026-12-02    # run without network (uses saved state); rewrites docs/ and data/state/
python3 -m radar                                 # full run (network)
python3 -m radar.coverage tests/golden/2026-12_2027-01.json   # coverage against a golden set

# website
cd demo
npm ci
npm test && npm run typecheck
RADAR_DATA_DIR=../docs UV_THREADPOOL_SIZE=32 npm run build   # pre-renders every page and picture
npm run pages && npm run preview                 # http://127.0.0.1:4173/oman-events-radar/
```

The build downloads one picture per event and news story from their own sites, so rebuild only when needed; repeated
builds can get throttled and fall back to placeholders.

## 9. Security in short

See [SECURITY.md](SECURITY.md). The radar only fetches public addresses (connecting to the very address it checked, so DNS rebinding cannot redirect it), verifies TLS, honours robots.txt, caps size and
time, keeps only http(s) links, guards CSV cells against formulas and signs webhooks (it refuses to send unsigned). The
website renders data as text only, filters every link through `safeUrl`, and has no server. The GitHub job is split so
only the fetch step can write to the repository and only the deploy step can publish; the website build runs read-only.
No secrets live in the repository; the webhook URL and secret are GitHub secrets.
