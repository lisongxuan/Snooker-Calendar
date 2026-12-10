# Snapshot and publish pipeline

The static build takes an existing SQLite database as input. Populate it by importing a verified snapshot, then publish a new release:

```bash
python -m almanac snapshot import --fixture "$SNAPSHOT" --db data/site.db
python -m almanac build --frontend new --db data/site.db --out dist-next --base-url "$PUBLIC_BASE"
python -m almanac doctor --db data/site.db
```

`SNAPSHOT` is the path to the new snapshot. `PUBLIC_BASE` is the deployed HTTPS base URL. The CLI's [offline preview instructions](../docs/README.md#preview-the-site) show an example using a bundled fixture.

## Source options

- Pass a snapshot export to the build above. This is the preferred input for scheduled publishing.
- Use `python -m almanac import-production` to derive a snapshot from the legacy rankings API and player ICS. Pass the season explicitly with `--season`, and write refreshed snapshots and caches to ignored directories such as `data/` and `cache/`.
- For an operator-managed full season fetch, see [manual season import](../docs/SELF-INGEST.md).

The [existing server updater](server-update.sh) uses the legacy API. A request to `/api/calendar/{id}` can trigger generation if that player's file is missing. A read-only publisher should consume already-generated files or a verified export from the existing updater. Validate completeness and freshness before switching releases, and retain the last successful publication if the data refresh fails.
