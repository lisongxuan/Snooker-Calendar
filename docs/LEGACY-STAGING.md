# Legacy compatibility staging (`/almanac-legacy/`)

This is the Phase 2 shadow publication. It does **not** touch the production
`/static/<id>.ics` or `/api/calendar/<id>` routes and does not change nginx
routing for existing subscriptions.

## URLs

- Index: `https://snookerapis.arkady14.fun/almanac-legacy/`
- Old URL shape: `https://snookerapis.arkady14.fun/almanac-legacy/static/5.ics`
- Old API shape: `https://snookerapis.arkady14.fun/almanac-legacy/api-calendar/5.ics`

Both point at the same generated ICS. The index is `noindex,nofollow` and is
only for shadow testing.

## Current result (2026-12-04)

- 128/128 player feeds published
- 3,117 old VEVENT occurrences; 3,117 generated; intersection 3,117
- missing=0, extra=0, content diff=0, SEQUENCE mismatch=0
- Test players 1 / 5 / 946: old `/static` and staging UID sets are identical
- TBD synthesized: 17

## Three-client shadow

Import one (or all) of the staging URLs into Apple Calendar, Google Calendar and
Outlook. Observe for 3 days:

- no duplicate events
- no deleted events
- no full-refresh storm
- dates/scores/TBD behavior match the old feed
- SEQUENCE is monotonic

Do **not** replace the old subscription URL during this test.

## Reproduce

```bash
rm -rf /tmp/legacy-shadow /tmp/almanac-legacy
.venv/bin/python -m almanac.legacy_ics \
  --snapshot fixtures/production_snapshot.json --players all \
  --ics-dir /tmp/prod-ics --out /tmp/legacy-shadow \
  --report /tmp/legacy-shadow-report.json
.venv/bin/python -m almanac.cli legacy-shadow \
  --db data/prod.db --shadow-dir /tmp/legacy-shadow \
  --out /tmp/almanac-legacy \
  --base-url https://snookerapis.arkady14.fun/almanac-legacy
```

Nginx block: `deploy/nginx-legacy-staging.inc`.

## Rollback

The staging tree lives at `/var/www/almanac-legacy` and the nginx include is
`/etc/nginx/conf.d/snooker-almanac.inc`. Production `/static` and
`/api/calendar` are separate locations and remain untouched. To remove the
staging route, delete the `/almanac-legacy/` location from the include, reload
nginx, and restore the previous `/var/www/almanac-legacy` backup if needed.
