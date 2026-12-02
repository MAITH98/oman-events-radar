# `docs/` — the published files

GitHub Pages serves this folder at https://maith98.github.io/oman-events-radar/. Most files here are **generated**
by the daily run (`python -m radar`) and committed by the GitHub Action. Do not edit them by hand: the next run
rewrites them.

| File | Generated | What it is |
| --- | --- | --- |
| `events.json` | yes | Every event record (schema 1.0) — the main API |
| `events.csv` | yes | The same events in the team sheet's columns |
| `events.ics`, `posts.ics` | yes | Calendar feeds: events, and the post plan |
| `changes.json` | yes | Versioned change feed for integrations (last 60 days) |
| `leads.json` | yes | Leads and items waiting for review |
| `news.json` | yes | Omani news stories the radar read, with the event found in each |
| `watchlist.json` | yes | Source health, alerts and the annual-events watchlist |
| `INTEGRATION.md` | no | Guide for systems that consume the API (ERP) |
| `team/` | no | The original single-page team calendar |

The website itself is built from `demo/` and deployed next to these files. See [PROJECT.md](../PROJECT.md) for
the whole repository.
