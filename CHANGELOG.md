# Changelog

## 0.1.0 — 2026-12-03

- Offline snapshot ingestion into SQLite (`matches` as the single source of truth).
- Player pages, event pages, index, sitemap/robots, Person/SportsEvent JSON-LD.
- Player-level and event-level ICS feeds share one canonical VEVENT (UID/SEQUENCE).
- SEQUENCE changes only when a match's content hash changes; re-runs do not bump.
- Live mode is disabled by default; it requires `--live` + `SNOOKER_LIVE=1` +
  `SNOOKER_REQUESTED_BY`, a cross-process 30s gate, and at most 2 requests per round
  because snooker.org now allows ~2 req/min and production already uses the quota.
- 49 pytest tests; static-only build; no runtime upstream calls.
