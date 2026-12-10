# Website releases and legacy subscriptions

## Switch the website

1. Build `--frontend new` from a verified snapshot, using the public website origin as `--base-url`. Set `SNOOKER_ALMANAC_FRONTEND=new` in the recurring build's environment.
2. Preview the rankings, player and event pages, month view and subscription controls. Download a player feed and an event feed to verify the MIME type and that subscription URLs are reachable.
3. Switch the website to the new static release. Keep the previous release directory available for rollback.

Continue serving existing subscriptions on their original host and paths:

| Subscription | Route |
| --- | --- |
| Legacy player subscription | `/static/{player_id}.ics` |
| Legacy download endpoint | `/api/calendar/{player_id}` |
| Previously published static feeds | `/almanac/ics/*.ics` wherever those URLs were already published |

The [legacy backend](../backend/) continues updating its feeds during a website cutover. The [static feed renderer](../almanac/ics.py) uses its own UID format. Keep each URL routed to its corresponding feed format.

## Validate and roll back

- Check representative legacy URLs before and after the change. Include a historical subscriber ID if those files are served. Check the response, then verify that calendars contain expected matches.
- After a normal data update, check that changed events retain their UID and their `SEQUENCE` stays monotonic.
- If the website needs to be rolled back, restore the previous static release.

## Migrate the legacy updater separately

Inventory player IDs across active feeds and archives, then generate shadow feeds with [the legacy-compatible generator](../almanac/legacy_ics.py). Compare UID sets, times, cancellations, TBD entries and `SEQUENCE` values. Exercise Apple Calendar, Google Calendar and Outlook over multiple refresh cycles before moving existing URLs. Roll out any routing change by player ID, using the last served sequence as the baseline.
