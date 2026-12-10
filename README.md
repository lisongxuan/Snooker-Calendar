# Snooker Calendar

**在线测试预览（服务器，非本地，每日 23:30 CST 自动更新）：<https://snookerapis.arkady14.fun/almanac/>**

[中文](README.zh.md)

A static Snooker Calendar site with **player pages**, **event pages**, and
**subscribable ICS calendars**, generated from an offline snapshot. No runtime
API calls, no database server, no JavaScript framework.

The production subscription backend and the original Vue frontend live in
`backend/` and `frontend/`. Use a separate Python environment for each backend
test job. The existing FastAPI backend uses `backend/requirements.lock`, and
the static site uses the root `requirements.txt`. See the
[original Calendar README](docs/legacy-calendar.md) and the
[website release and subscription migration plan](docs/MIGRATION.md).

> **Rate-limit notice (2026-12)**
> snooker.org now allows roughly **2 requests/minute per IP**, and the existing
> production Snooker Calendar already spends part of that quota. Live fetching
> is therefore **disabled by default**. The supported workflow is an offline
> snapshot import followed by a static build. See
> [docs/RATE-LIMIT.md](docs/RATE-LIMIT.md) and
> [docs/ADR-0001-static-sqlite.md](docs/ADR-0001-static-sqlite.md).


## Production-derived full snapshot

`python -m almanac.cli import-production` builds a full snapshot from the
existing production calendar (`/api/players?limit=200` + `/api/calendar/{id}`),
so this site never spends snooker.org's 2 req/min quota. The committed
`fixtures/production_snapshot.json` currently contains **246 published players, 83 events,
1,675 matches, 128 rankings**; `dist-prod` has 246 player pages, 83 event pages
and 328 ICS feeds. See [deploy/DATA-PIPELINE.md](deploy/DATA-PIPELINE.md).

## What you get

### Alternate frontend preview

Build the redesigned frontend into a separate directory using the bundled production snapshot.

```bash
python -m almanac snapshot import --fixture fixtures/production_snapshot.json --db data/frontend-preview.db
python -m almanac build --frontend new --db data/frontend-preview.db --out build/frontend-v2
python -m almanac serve --dir build/frontend-v2
```

Open <http://127.0.0.1:8091/>. The homepage has player and tournament search,
world rankings, and direct Google Calendar, Apple Calendar and copy-link
actions. The homepage also links to the experimental month view, which lists
each day's matches in Beijing time. English and Simplified Chinese share the
same URLs. For a deployment, set `--base-url` (or the updater's configured site
base) to the public HTTPS URL, including any subpath, so calendar clients can
reach the feeds.

Set `SNOOKER_ALMANAC_FRONTEND=new` in the scheduled publisher's environment
to keep publishing the redesign. Classic remains the default and is also
available explicitly via `--frontend classic`. The frontend selection uses the
same subscription feeds. When replacing the legacy webpage, preserve the existing
host and routing for `/static/{player_id}.ics` and `/api/calendar/{player_id}`,
and keep their updater running. See [the feed migration plan](docs/MIGRATION.md)
for a separate cutover of the calendar backend.

### Classic frontend

- `dist/index.html` — season overview, a Beijing-time **Tonight / This week**
  block, upcoming matches, players and events.
- `dist/rankings.html` — all 128 ranked players in position order, with
  tied positions (e.g. `T126`), player links, and an `ItemList` JSON-LD.
- `dist/players/{slug}.html` — ranking (or an explicit "no ranking data in
  this snapshot" state), season record, form, head-to-head, recent results,
  full schedule, cross-links to events.
- Phone layout — at ≤620px player result/schedule tables reflow into static
  compact rows so date, opponent, score and status stay on screen; the player
  search bar stays sticky while the full list is open, with a back-to-top
  control. Desktop keeps every table column.
- `dist/events/{slug}.html` — dates, venue, status, rounds, results, draw
  participants, cross-links to players.
- Subscription actions on player/event pages — download, Google Calendar,
  webcal/Apple, copyable feed URL, and Apple/Google/Outlook instructions.
- `dist/ics/{player_slug}.ics` — one player's season feed.
- `dist/ics/event-{event_slug}.ics` — one event feed.
- `dist/sitemap.xml`, `dist/robots.txt`, `dist/assets/style.css`.
- JSON-LD: `Person` on player pages, `SportsEvent` on event pages, `ItemList`
  on rankings, and `WebSite` on the index.
- Footer attribution on every page: **Data source: snooker.org**.

Both feeds are projections of the same `matches` rows and call the same VEVENT
generator, so a match has the same `UID` and `SEQUENCE` in the player feed and
the event feed.

## Chinese names, nicknames and search

`almanac/name_zh.py` is a curated Simplified-Chinese overlay for Chinese snooker
fans. It contains **114 player entries** (all top-64 ranked men, all mainland
China and Hong Kong players in the snapshot, leading women players) and **29
base event entries** plus deterministic qualifier/group variants. For example:
`Ronnie O'Sullivan` → 罗尼·奥沙利文 (火箭), `Judd Trump` → 贾德·特鲁姆普 (小特),
`Ding Junhui` → 丁俊晖, `UK Championship` → 英锦赛, `International Championship`
→ 国锦赛.

- Every entry carries a `source` (`人工整理`, `Wikipedia` or `官方中文名`).
  Ambiguous newcomers are omitted rather than guessed; the build then keeps the
  English name only.
- `almanac.build` applies the overlay **in memory**. SQLite rows, slugs, UIDs,
  ICS titles/descriptions and English headings are untouched. This is why the
  production counts stay 246 players / 83 events / 1,675 matches / 328 feeds.
- English remains the canonical page name: `<title>`, `<h1>` and JSON-LD `name`
  stay English, while the Chinese name appears as the `<h1>` subtitle, card
  line, meta-description hint and JSON-LD `alternateName`.
- Search normalises with NFKC (full-width), NFKD (accents), case-fold and
  whitespace collapsing. A punctuation-free CJK alias is added automatically,
  so `罗尼奥沙利文` still finds `罗尼·奥沙利文`. Nicknames (火箭, 小特, 塞大师,
  巫师, 金左手, 萝卜, 魔术师, 小钢炮, 比利时子弹, 囧哥) and Chinese event
  abbreviations (英锦赛, 国锦赛, 世锦赛) work in the home, rankings and event
  filters. The existing 12+12 collapsed grids still auto-expand on search.

The overlay is generated at build time only; it does not modify the fixture,
the import pipeline or any legacy/compat code.

## Quick start

The repository is developed with Python 3.11:

```bash
# 1. Dependencies (already present in this checkout's .venv)
.venv/bin/python -m pip install -r requirements.txt

# 2. Build the SQLite database from the bundled fixture (idempotent)
.venv/bin/python -m almanac ingest \
  --fixture fixtures/sample_season.json \
  --db data/dev.db

# 3. Render the static site and feeds
.venv/bin/python -m almanac build \
  --db data/dev.db \
  --out dist \
  --base-url https://snookeralmanac.arkady14.site

# 4. Preview (http.server, .ics served as text/calendar)
.venv/bin/python -m almanac serve --dir dist --port 8091

# 5. Health check (never calls upstream)
.venv/bin/python -m almanac doctor

# 6. Tests (hermetic; network is blocked by tests/conftest.py)
.venv/bin/python -m pytest -q
```

`python -m almanac` and `python -m almanac.cli` are equivalent; use whichever
is convenient. The CLI prints a summary for every command.

### Production base URL

Absolute URLs — canonical links, `sitemap.xml`, JSON-LD `url`, and the
`webcal://` subscription buttons — are derived from `--base-url` or the
`SNOOKER_ALMANAC_BASE_URL` environment variable. The built-in default is
`http://127.0.0.1:8091` so local preview works; it is **not** a production
value.

Set the final deployed origin explicitly, for example:

```bash
.venv/bin/python -m almanac build \
  --db data/prod.db --out dist \
  --base-url https://snookeralmanac.arkady14.site
```

For this project the intended production origin is
`https://snookeralmanac.arkady14.site` (the existing services live under
`arkady14.site`). If the deployed hostname differs, pass the real origin instead;
the important thing is that every production build uses a real absolute URL and
never the localhost default.

## CLI reference

| Command | Purpose |
| --- | --- |
| `python -m almanac ingest --fixture PATH --db PATH` | Import a JSON snapshot. Idempotent; only changed matches bump `SEQUENCE`. |
| `python -m almanac snapshot import --fixture PATH --db PATH` | Explicit offline import path (preferred). |
| `python -m almanac build --db PATH --out DIR --base-url URL` | Render pages, ICS, sitemap, robots and assets. |
| `python -m almanac serve --dir DIR --port 8091` | Preview with `http.server`; disables directory listings and sets `.ics` MIME type. |
| `python -m almanac doctor --db PATH` | Offline checks: schema, row counts, UIDs, hashes, sequences, feed/DB consistency. |
| `python -m almanac ingest --live ...` | **Emergency only.** Requires `SNOOKER_LIVE=1` *and* `--live` *and* `SNOOKER_REQUESTED_BY`. |
| `python -m almanac ingest-season --season YEAR --live ...` | **Manual full-season fetch** (`t=5` + one `t=6` per event, 1+N requests, 31s gate). Same guards; `--dry-run` prints the plan without network. See `docs/SELF-INGEST.md`. |

Live flags: `--season` (default: current UTC year) and `--event-id` (optional;
otherwise the first active/upcoming event in the season list is used).

## Architecture

```
fixtures/*.json  or  emergency live adapter (2 req/round, 30s gate)
        │
        ▼
  almanac.snapshot ── upsert ──► SQLite (matches = single source of truth)
        │                          │
        │                          ├── almanac.ics ── VEVENT (UID/SEQUENCE)
        │                          │         ├── player feed
        │                          │         └── event feed
        │                          └── almanac.build ── Jinja2 ──► dist/
        ▼
  (build/serve/pages never touch upstream)
```

The static site builder reads SQLite and runs independently of the existing
Calendar service in `backend/` and the Vue site in `frontend/`.

### Modules

| Module | Responsibility |
| --- | --- |
| `almanac/db.py` | SQLite connection, `PRAGMA user_version` migrations, read projections. |
| `almanac/models.py` | Dataclasses and pure time/status/slug helpers. |
| `almanac/name_zh.py` | Curated Chinese display names, nicknames and event aliases (`source` on every entry). |
| `almanac/snapshot.py` | Fixture validation, transactional upsert, content hashing, live adapter + rate gate. |
| `almanac/ics.py` | Canonical VEVENT renderer and both calendar feeds. |
| `almanac/build.py` | Jinja2 rendering, JSON-LD, sitemap, robots, assets, atomic writes. |
| `almanac/cli.py` | `ingest` / `snapshot import` / `build` / `serve` / `doctor`. |

## Data model

SQLite, schema `v1`, created by `db.migrate()`:

| Table | Key | Notes |
| --- | --- | --- |
| `players` | `id`, unique `slug` | Profile + display names. Rankings are separate. |
| `events` | `id`, unique `slug` | Season, dates, venue, defending champion. |
| `rounds` | `(event_id, round)` | Round name, frames-to-win `distance`, prize metadata. |
| `matches` | `(event_id, round, match_no)` unique | **Single source of truth.** `uid`, `content_hash`, `sequence`, `last_modified`, tombstone flag. |
| `rankings_history` | `(player_id, captured_on, ranking_type)` | Used by pages only; never by ICS. |
| `sync_runs` | `id` | Import/API accounting. |
| `meta` | `key` | `last_ingest_at`, `season`, `season_label`, `as_of`, `source`. |

`distance` follows snooker.org's `Distance`: it is the number of frames a
player needs to win, so `6` means **best of 11** (`2 × distance - 1`). The
older code rendered `6` as "Best of 6"; that label is now derived correctly.

`matches` is upserted; a match missing from a fully-ingested event is marked
`is_deleted = 1` (tombstone) rather than physically deleted. Reads for pages and
ICS exclude tombstones.

## ICS contract

- **Stable key / UID**: `snooker-{event_slug}-r{round}-m{match_no}@snooker-calendar`.
  The match number is part of the key, so a rematch between the same players in
  the same round cannot collide (17a P1).
- **One canonical VEVENT**: both feeds call `render_match_vevent()` with the same
  stored context. The VEVENT bytes and `SEQUENCE` are identical across feeds.
- **Content fingerprint**: SHA-256 of the rendered VEVENT with `DTSTAMP`,
  `LAST-MODIFIED` and `SEQUENCE` removed and lines sorted. Rankings, ranking
  titles and other page-only fields are **not** rendered and therefore do not
  enter the fingerprint (17a P1). A weekly ranking update cannot bump hundreds
  of events.
- **SEQUENCE**: first ingest is `0`; unchanged re-ingest keeps the old value;
  changed content increments only that match by 1 and sets a new
  `LAST-MODIFIED`/`DTSTAMP`. A rebuild never bumps.
- **Calendar-level metadata**: `PRODID`, `VERSION:2.0`, `CALSCALE:GREGORIAN`,
  `METHOD:PUBLISH`, `X-WR-CALNAME`, `X-WR-CALDESC`,
  `REFRESH-INTERVAL;VALUE=DURATION:PT6H`, `X-PUBLISHED-TTL:PT6H`,
  `X-SNOOKER-CONTENT-HASH`.
- **Times**: all UTC. Calendar clients localise. No floating times.
- **No archive directory**: there is no `_orphan`/`ics_calendars` directory in
  this project, so the 17a archive-exposure P1 does not apply.

## Snapshot format

See `fixtures/sample_season.json` for a complete example. Top-level:

```json
{
  "schema_version": 1,
  "source": "snooker.org",
  "season": 2026,
  "season_label": "2026/27",
  "as_of": "2026-12-01",
  "generated_at": "2026-12-03T10:00:00Z",
  "players": [
    {"id": 605, "slug": "ding-junhui", "display_name": "Ding Junhui",
     "name_zh": "丁俊晖", "nationality": "China", "country_code": "CHN",
     "ranking": {"position": 8, "points": 412500, "captured_on": "2026-12-01"}}
  ],
  "events": [
    {"id": 2797, "slug": "2026-uk-championship", "name": "UK Championship",
     "season": 2026, "start_date": "2026-11-28", "end_date": "2026-12-06",
     "rounds": [{"round": 9, "name": "Last 16", "distance": 6}]}
  ],
  "matches": [
    {"event_id": 2797, "round": 9, "match_no": 1,
     "player1_id": 2001, "player2_id": 2005,
     "score1": 6, "score2": 3, "winner_id": 2001, "status": 3,
     "table_no": 1, "scheduled_at": "2026-12-01T13:00:00Z",
     "started_at": "2026-12-01T13:05:00Z",
     "ended_at": "2026-12-01T16:10:00Z"}
  ]
}
```

Validation rejects duplicate `(event_id, round, match_no)` keys, unknown player
or event ids, invalid statuses, and matches without a start time. Missing round
rows are created with a `Round N` fallback.

## Rate limiting and live mode

- Upstream allowance is about **2 requests/minute**; the production calendar
  already consumes part of it.
- Default is **offline only**. `--live` is an emergency escape hatch, not a
  scheduled job.
- `--live` requires **both** `SNOOKER_LIVE=1` and the explicit flag, plus
  `SNOOKER_REQUESTED_BY` (approved value).
- The live gate is a cross-process `flock` + timestamp file: at least **30 s**
  between requests, at most **2 requests per round**. A retry consumes the
  second slot.
- Pages, ICS generation and `build` read only SQLite. `tests/conftest.py`
  blocks sockets; CI must never set `SNOOKER_LIVE=1`.

Details, emergency runbook and failure modes: [docs/RATE-LIMIT.md](docs/RATE-LIMIT.md).

## Real-data QA snapshot

`fixtures/real_uk_2026.json` is a trimmed snapshot taken from real snooker.org
API responses (season events `t=5`, UK matches `t=6`, players `t=9`, rounds
`t=12`). It keeps real ids, slugs/names, scores, round names, venue and match
times, but is deliberately small:

- 12 players, one event (UK Championship, id `2561`), eight matches;
- seven finished matches and one live match at the 2026-12-03 snapshot time;
- no ranking rows, by design, so the ranking-missing UI is exercised;
- round metadata uses the real `Distance` values (`6` → best of 11).

The file is only a test fixture. `tests/test_real_snapshot.py` ingests it into a
temporary SQLite database, rebuilds the site and asserts real names/scores in
HTML, parseable ICS with identical player/event VEVENTs, JSON-LD, sitemap,
empty-event behaviour, and the placeholder-player filter. No test calls
snooker.org.

```bash
# Same path without touching the network
.venv/bin/python -m almanac ingest \
  --fixture fixtures/real_uk_2026.json --db /tmp/real-qa.db
.venv/bin/python -m almanac build \
  --db /tmp/real-qa.db --out /tmp/real-qa-dist \
  --base-url https://snookeralmanac.arkady14.site
```

## Testing

```bash
.venv/bin/python -m pytest -q
```

The suite covers ingest idempotency, hash/sequence semantics, ranking-only
changes, UID stability/collisions, event-vs-player VEVENT equality, cancelled
matches, page content, JSON-LD, sitemap/robots, rankings and ties, subscription
links/copy fallback, bilingual detail labels, CLI smoke tests, live guard rails,
the trimmed real UK snapshot, the rate limiter with an injected clock (no
real sleeps or network), and the fake-fetch full-season ingest (merge, seed
profiles, partial failure, dry-run and guards). Current run: **162 passed**. Coverage includes the
top-64/Chinese/women/event Chinese-name table, NFKC/NFD search folding,
nickname hits in the built HTML, English-primary titles with Chinese subtitles,
JSON-LD `alternateName`, mobile table/search regressions, the Beijing-time
Tonight/This-week windows and caps, and a full production
build (246 players / 1,675 matches / 328 feeds).

## Limitations (v0.1)

- Single snapshot / mostly single season at a time. Multi-season archives can be
  added later by ingesting more events; the pages already group by event.
- UI labels are bilingual (English/Chinese) on the main navigation and detail
  pages. Upstream player/event names stay English as the canonical title, with a
  curated Chinese subtitle/alias where `almanac/name_zh.py` has a confirmed
  entry. Ambiguous newcomers are left in English rather than guessed.
- The Chinese overlay is editorial data, not machine translation; corrections
  are a one-line change in `almanac/name_zh.py` plus a test.
- Nicknames are only display/search aliases. They never replace the English
  player name or become the page's unique title.
- No live frame-by-frame scores, betting odds, ticketing or accounts.
- No player photos or event logos (copyright unclear). Initials/flags only.
- Qualification rounds and multi-session scheduling are represented as ordinary
  matches; no session-level calendar split.
- `rankings_history` supports daily snapshots. The sample fixture ships one
  ranking snapshot; the trimmed real UK fixture ships none, so the
  missing-ranking state is covered by tests. Player pages then say "No ranking
  data in this snapshot" rather than implying the player is unranked. When a
  ranking is imported, the latest captured value is shown.
- Upstream placeholder rows (`TBD`, `Player 123`) stay in SQLite so match labels
  resolve, but they are excluded from pages, feeds, counts and the sitemap.
- The static build is full-site; incremental builds are out of scope.

## Repository layout

```
almanac/               application package
  db.py  models.py  snapshot.py  ics.py  build.py  cli.py  name_zh.py
  templates/           Jinja2 templates
  static/              style.css, favicon.svg
fixtures/              offline snapshots (sample + trimmed real UK fixture)
tests/                 pytest suite (network-blocked)
docs/                  PLAN.md, ADR, rate-limit notes
backend/ frontend/     reference copies from Snooker Calendar (not used)
```

## Attribution and licence

Snooker data is sourced from [snooker.org](https://www.snooker.org/) and is
displayed non-commercially with attribution. This project is not affiliated with
snooker.org. Commercial use, advertising, paid access, or redistribution of raw
API data requires written permission from snooker.org. Do not scrape upstream
from this site; all pages and feeds are generated from an offline snapshot.
