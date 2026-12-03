# ADR-0001: Static build over SQLite, not a runtime API/database

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** Snooker Almanac v0.1
- **Supersedes:** none

## Context

The original Snooker Calendar exposes FastAPI endpoints backed by MySQL and
generates each player's ICS on a schedule (and sometimes in the request path).
The 17a design review established:

1. The product needs browsable player and event pages plus event-level feeds.
2. Fetching matches per player is the wrong shape: 127 players × one request is
   both slow and quota-hungry. Event-level snapshots (one `t=5` season call plus
   one `t=6` per event) are the right granularity.
3. Pages and calendars must share one fact table and one canonical VEVENT.
4. snooker.org's allowance is now about **2 requests/minute**, and the existing
   production calendar already consumes part of it. Any request made in a page
   request or build is unacceptable.
5. The legacy generator contains known P1 bugs: the fingerprint includes the
   world ranking, the UID omits the match number, and an archive directory is
   publicly mounted.

v0.1 is a greenfield, non-commercial, single-maintainer site. It must be easy to
run offline, deterministic enough to test, and cheap to host.

## Decision

Use **SQLite as the single source of truth**, populated from **offline JSON
snapshots**, and generate a **fully static site + ICS files** with Python:

- `matches` is the fact table; `(event_id, round, match_no)` is the stable key.
  Each row stores `uid`, `content_hash`, `sequence` and `last_modified`.
- A content fingerprint is computed from the rendered VEVENT (excluding
  `DTSTAMP`/`LAST-MODIFIED`/`SEQUENCE`). Rankings are never rendered into ICS,
  so ranking updates do not bump sequences.
- `render_match_vevent()` is the only VEVENT generator. Player feeds and event
  feeds select different context sets but render identical VEVENT bytes for a
  shared match.
- Jinja2 renders `dist/index.html`, `dist/players/*.html`,
  `dist/events/*.html`, `sitemap.xml`, `robots.txt`, and assets. ICS files are
  written alongside the HTML.
- Runtime hosting can be any static file server. `python -m almanac serve` is
  only a preview convenience.
- Live fetching is a guarded, emergency-only adapter: explicit `--live` plus
  `SNOOKER_LIVE=1` plus `SNOOKER_REQUESTED_BY`, a 30-second cross-process file
  gate, and a two-request cap per round. It is never imported by the build,
  page or feed paths.

## Consequences

### Positive

- **Zero upstream calls at request time.** A crawl, refresh or traffic spike
  cannot consume the API quota.
- **Fast, portable builds.** The sample site builds in well under a second; the
  output is plain HTML/CSS/ICS with no client framework.
- **Testable state machine.** Ingest is transactional and idempotent. A score
  change bumps exactly one match; a ranking change bumps none.
- **One UID/SEQUENCE source.** Subscribers can combine a player feed and an
  event feed without the same match carrying divergent sequences.
- **No MySQL, FastAPI, scheduler or external service** is required for v0.1.
- The 17a P1s are structurally removed: rankings are page-only, the UID includes
  the match number, and no archive directory exists.

### Negative / trade-offs

- **Data is only as fresh as the last ingest.** There is no per-request refresh;
  operators must import a new snapshot and rebuild. This is intentional.
- **No incremental build in v0.1.** All pages and feeds are regenerated. The
  dataset size makes this acceptable; a future version can dirty-track feeds.
- **SQLite is single-writer.** Concurrent ingest runs must be serialised by the
  operator/scheduler. Reads and builds are unaffected in practice.
- **Canonical URLs need configuration.** `--base-url` must be set to the
  production origin; the local default is preview-only.
- **Live adapter is intentionally minimal.** It fetches one event and does not
  refresh player profiles or round metadata, because each extra call spends the
  scarce allowance. It is not a replacement for scheduled offline snapshots.
- **Renderer changes can change fingerprints.** A code change that alters the
  VEVENT text should be followed by an ingest to rebase content hashes;
  `doctor` cross-checks feeds against the DB and will flag mismatches.

## Alternatives considered

| Alternative | Why not now |
| --- | --- |
| Keep FastAPI + MySQL, add SSR pages | Carries the runtime database, connection pool and scheduler; pages would still need a data pipeline. No benefit for a static content site. |
| Astro/Node static site | Good long-term option, but adds a second toolchain. Python + Jinja2 is already installed and keeps ingest/render/test in one language. |
| Generate ICS on request from SQLite | Would make calendar clients depend on server availability and complicate caching/ETag. Static files are simpler and cheaper. |
| Per-player `t=8` fetch (legacy) | Wrong shape: 127 requests/round. Event snapshots are 1 + N and can be reused for both pages and feeds. |
| Client-side JSON fetch | Adds JS, hurts crawlability, and still needs an API. Static HTML is better for search and accessibility. |

## Implementation notes

- Migrations use `PRAGMA user_version`; schema v1 is created in
  `almanac/db.py`.
- `almanac/snapshot.py` validates a snapshot before writing, then upserts in one
  transaction. Missing matches are tombstoned, not deleted.
- `almanac/build.py` writes files atomically (`mkstemp` + `fsync` + `os.replace`)
  and refuses to clean a non-empty directory that lacks its build marker.
- `tests/conftest.py` replaces `socket.create_connection` and
  `socket.socket.connect` with a failing stub, so the suite is hermetic by
  construction.
- Rate-limit specifics live in [RATE-LIMIT.md](RATE-LIMIT.md).
