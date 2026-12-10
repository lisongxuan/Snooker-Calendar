# Developer and operator guide

[Project overview](../README.md) · [中文功能介绍](../README.zh.md)

## Preview the site

From the repository root, use Python 3.11 and the bundled example season snapshot. The build and local preview work offline after dependencies are installed.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m almanac snapshot import --fixture fixtures/production_snapshot.json --db build/preview.db
.venv/bin/python -m almanac build --frontend new --db build/preview.db --out build/preview
.venv/bin/python -m almanac serve --dir build/preview
```

Open <http://127.0.0.1:8091/> for the homepage, or <http://127.0.0.1:8091/calendar.html> for the month view. Published subscriptions need a publicly reachable HTTPS site URL configured with `--base-url`.

## Repository layout

| Path | Purpose |
| --- | --- |
| [`almanac/`](../almanac/) | Snapshot import, SQLite, static build and ICS generation |
| [`almanac/frontend_v2/`](../almanac/frontend_v2/) | New frontend, including the match calendar |
| [`almanac/templates/`](../almanac/templates/) | Classic static frontend, selected with `--frontend classic` |
| [`backend/`](../backend/) | Existing FastAPI service and legacy subscription updates |
| [`frontend/`](../frontend/) | Original Vue frontend |
| [`fixtures/`](../fixtures/) | Versioned example snapshots for reproducible builds |
| [`deploy/`](../deploy/) | Static site publishing and health checks |

The static build reads from SQLite and generates HTML and calendar files. The existing API, scheduler and MySQL backend provide the legacy feeds. See the [static architecture decision](ADR-0001-static-sqlite.md).

## Testing

Run the static site tests with the Python environment above:

```bash
.venv/bin/python -m pytest -q tests
.venv/bin/python -m almanac doctor --db build/preview.db
```

Run the legacy backend tests in a separate virtual environment using [the backend dependency lock](../backend/requirements.lock). The [CI workflow](../.github/workflows/ci.yml) shows the dummy configuration used for offline tests. Keep temporary reports and debugging notes in `docs/_local/` or `build/`, which Git ignores.

## Operations

- [Deploy and validate a static release](../deploy/README.md)
- [Prepare and build from a snapshot](../deploy/DATA-PIPELINE.md)
- [Switch the website and preserve existing subscriptions](MIGRATION.md)
- [Run a guarded live fetch](RATE-LIMIT.md) or [resume a season import](SELF-INGEST.md)
