# Changelog

## Unreleased

- Added `fixtures/real_uk_2026.json`, a 12-player / 1-event / 8-match trimmed
  snapshot of the real 2026 UK Championship, and end-to-end tests against it.
- Fixed the missing-ranking copy: player pages now say "No ranking data in this
  snapshot" instead of implying the player is unranked; empty rank badges are
  omitted from index/event cards.
- Fixed round labels: snooker.org `Distance` is frames-to-win, so `6` is now
  rendered as "Best of 11" (HTML and ICS) instead of "Best of 6".
- Fixed player-page event status (a knocked-out player no longer sees
  "Completed" for a live event), added live counts and live/upcoming rows,
  clear empty-event states, `<time>` semantics, and filtered synthetic
  `TBD`/`Player N` rows out of pages, feeds, counts and the sitemap.
- 58 pytest tests; CI imports and builds both fixtures.

## 0.1.0 — 2026-12-03

- Offline snapshot ingestion into SQLite (`matches` as the single source of truth).
- Player pages, event pages, index, sitemap/robots, Person/SportsEvent JSON-LD.
- Player-level and event-level ICS feeds share one canonical VEVENT (UID/SEQUENCE).
- SEQUENCE changes only when a match's content hash changes; re-runs do not bump.
- Live mode is disabled by default; it requires `--live` + `SNOOKER_LIVE=1` +
  `SNOOKER_REQUESTED_BY`, a cross-process 30s gate, and at most 2 requests per round
  because snooker.org now allows ~2 req/min and production already uses the quota.
- 49 pytest tests; static-only build; no runtime upstream calls.
