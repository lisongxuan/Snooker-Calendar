# Data pipeline (production-derived, no snooker.org calls)

The production Snooker Calendar already pays snooker.org's 2 req/min quota.
The almanac must not compete with it. Therefore the production data path is:

```
existing production calendar
  ├─ GET /api/players?limit=200          (128 ranked players + positions)
  └─ GET /api/calendar/{player_id}       (127 player ICS feeds)
        ↓  dedupe by UID, parse SUMMARY/DESCRIPTION
  fixtures/production_snapshot.json      (247 snapshot players (246 published), 83 events, 1673 matches)
        ↓  almanac.cli import-production (SQLite, no network)
  dist-prod/                              (static pages + 328 ICS feeds)
```

## Commands

```bash
# one-time / daily (network only to the production API)
python -m almanac.cli import-production \
  --base-url https://snookerapis.arkady14.fun \
  --ics-dir /tmp/prod-ics \
  --players-json /tmp/prod-players.json \
  --out fixtures/production_snapshot.json \
  --db data/prod.db --site-out dist-prod

# offline rebuild from the committed snapshot
python -m almanac.cli snapshot import --fixture fixtures/production_snapshot.json --db data/prod.db
python -m almanac.cli build --db data/prod.db --out dist-prod --base-url https://snookeralmanac.arkady14.site
```

## Daily cron (suggested)

- 04:30 UTC: fetch production players/ICS (one process, serial).
- 04:35 UTC: import + build into `next/`, atomically switch `current`.
- 04:40 UTC: healthcheck `/`, `/sitemap.xml`, one event ICS.
- Keep the previous `dist` for rollback.
- If the production API is unavailable, skip the switch (keep yesterday's site).

## Why not snooker.org directly?

- Rate limit is 2 requests/minute and the production calendar already spends it.
- The production ICS is a de-duplicated, stable-UID view of the same data.
- Our importer makes **0** upstream calls; it only reads the production API.
