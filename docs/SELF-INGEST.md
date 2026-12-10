# Manually import a season

Use this workflow to collect season events, match lists, player profiles, rounds and rankings. For routine site publishes, use the [snapshot pipeline](../deploy/DATA-PIPELINE.md). Read the [live-fetch guide](RATE-LIMIT.md) before making upstream requests.

## Review the request plan

Set `SEASON` to the snooker season's starting year:

```bash
python -m almanac ingest-season --season "$SEASON" --dry-run
```

## Collect and resume

With the live environment configured:

```bash
python -m almanac ingest-season --season "$SEASON" --live \
  --checkpoint "cache/season-$SEASON" \
  --seed-players fixtures/production_snapshot.json \
  --out "data/season-$SEASON.json"
```

Use the same checkpoint directory to resume a run and avoid re-fetching successful responses. Repeat `--event-id` to fetch specific events. Start a new checkpoint directory for a fresh collection; completed responses in an existing checkpoint are reused. Keep checkpoints, logs and ad hoc snapshots in ignored local directories.

Review failed and missing events and auxiliary data before handing the snapshot to the publishing pipeline.
