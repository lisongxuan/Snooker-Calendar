# Live data fetching

Static builds consume SQLite, and fixture imports work offline. The optional live commands are intended for manual maintenance. Coordinate them with the existing Calendar scheduler so both jobs share the upstream request budget.

## Run a live command

Live access requires `--live`, `SNOOKER_LIVE=1` and an approved `SNOOKER_REQUESTED_BY` value. Supply the requested-by value through the environment.

- `python -m almanac ingest --live --event-id EVENT_ID --db data/site.db` fetches an individual event. The command enforces a minimum 30-second interval and a two-request budget per run.
- [Season import](SELF-INGEST.md) uses a shared file gate and supports per-event checkpoints. Use `--dry-run` to inspect the request plan offline.

Commands that must coordinate across processes need the same gate path (`SNOOKER_GATE_PATH`, or `--gate` on season import). The existing Calendar scheduler is a separate upstream consumer, so coordinate the maintenance window when it is running.

If the upstream responds with a rate-limit error or unexpected HTML, stop the run and keep the last verified snapshot for publishing.
