# Rate-limit policy and live-mode runbook

> **Effective 2026-12-03.** Supersedes the earlier "~10 requests/minute, 6 s
> interval" assumption in `docs/PLAN.md`.

## 1. The upstream reality

| Item | Value |
| --- | --- |
| snooker.org API allowance | **≈2 requests/minute per IP** |
| Existing production calendar | **already consumes part of that quota** |
| Recommended use of this repo | **offline snapshot only** |
| Default `--live` | **disabled** |
| Minimum gap enforced here | **30 s** (file-locked, cross-process) |
| Maximum requests per live round | **2** |

The API is a shared, non-commercial resource. The existing
`Snooker-Calendar` backend is still running and polling upstream on its own
schedule. Running a second live poller from this repository can push both
systems into IIS 403/429/HTML responses. Treat the 2/minute figure as a hard
ceiling that is already partly spent.

## 2. Hard rules for this repository

1. **Offline is the default and the supported path.**
   `python -m almanac ingest --fixture ...` and
   `python -m almanac snapshot import --fixture ...` never touch the network.
2. **Pages, builds and ICS never call upstream.** `build` reads SQLite only.
   There is no "fetch on cache miss" branch.
3. **`--live` requires two independent confirmations.**
   - the explicit `--live` flag, and
   - `SNOOKER_LIVE=1` in the environment.
   If either is missing the CLI exits with code 2 and prints an explanation.
   Setting `SNOOKER_LIVE=1` alone does **not** enable live mode.
4. **`SNOOKER_REQUESTED_BY` is mandatory in live mode.** Use the approved
   value supplied for the API. A self-invented header is not acceptable (an
   unapproved value produced HTTP 401.5 in the 17a probe).
5. **No scheduling.** Do not put `--live` in cron, systemd timers, APScheduler,
   or CI. It is an emergency, one-event operation.
6. **Never run live from tests or CI.** `tests/conftest.py` blocks sockets;
   the live adapter is exercised only with an injected fake fetch.
7. **No retry storms.** A live round has at most two request slots. A retry
   spends a slot. If the first call needs its retry, the event call is skipped
   and the round fails; wait for the next manual attempt.

## 3. How the gate works

`almanac.snapshot.RateLimiter`:

- Opens `SNOOKER_GATE_PATH` (default
  `/tmp/snooker-almanac-gate.lock`) with `fcntl.flock(LOCK_EX)`.
- Reads the stored "next allowed request" epoch.
- Sleeps **while holding the lock**, then writes
  `now + max(30, configured interval)` and fsyncs.
- Holds the lock during the sleep so two processes cannot both observe the old
  timestamp and fire together.
- Enforces a per-round budget of **2** acquisitions. A third raises
  `RateLimitExceeded` without making a request.
- The interval is clamped to a 30-second floor and the budget to a maximum of
  two; callers cannot configure a weaker gate.

The gate is shared by all processes that point at the same file. If you run a
one-off sync, check that no other process (including the production calendar's
`snooker_compat` gate) is about to fire; the two gates are separate files, so
they do not coordinate automatically.

## 4. What a live round does

`LiveAdapter.sync_round()` makes at most two calls:

1. `?t=5&s={season}` — season events (one request).
2. `?t=6&e={event_id}` — that one event's matches (one request).

It selects the event passed via `--event-id`, otherwise the first event with
`NumActive > 0`, then the first with `NumUpcoming > 0`, then the first event.
It does **not** fetch player profiles or round metadata in live mode; unknown
players become `Player {id}` placeholders only if they are not already in the
local database. It never overwrites an existing player profile with a
placeholder.

Partial failure semantics:

- A 4xx (401/403/429) is not retried, because retrying an auth/rate-limit error
  makes the situation worse.
- A 5xx/timeout may use the second slot as a retry.
- If the season call consumes both slots, no event call is made; the round
  raises and the operator must wait before trying again.
- A failed live ingest is recorded in `sync_runs` when the DB already exists.

## 5. Emergency runbook

Only if an offline snapshot is genuinely unavailable and a single event must be
corrected:

1. Confirm the production Snooker Calendar is not currently in its polling
   window. Coordinating with the operator is cheaper than guessing.
2. Confirm the local snapshot/DB is backed up:
   `cp data/dev.db data/dev.db.bak-$(date +%Y%m%d-%H%M%S)`.
3. Set the approved header **in the current shell only** (do not commit it,
   do not put it in a service file):
   ```bash
   export SNOOKER_LIVE=1
   export SNOOKER_REQUESTED_BY='<approved value>'
   ```
4. Fetch **one** event:
   ```bash
   python -m almanac ingest --live \
     --season 2026 --event-id 2797 --db data/dev.db
   ```
   This makes at most two requests, at least 30 seconds apart.
5. Immediately unset the variables:
   ```bash
   unset SNOOKER_LIVE SNOOKER_REQUESTED_BY
   ```
6. Inspect `sync_runs`, run `python -m almanac doctor`, rebuild and review the
   diff. Do not repeat in a loop.
7. If the first attempt fails with 403/429/HTML, **stop**. Do not retry for at
   least 15 minutes, and preferably wait for the next offline snapshot.

## 6. Failure symptoms and responses

| Symptom | Meaning | Response |
| --- | --- | --- |
| HTTP 401.5 / IIS HTML | `X-Requested-By` not approved | Stop. Use an approved value or stay offline. |
| HTTP 403/429 / HTML instead of JSON | IIS dynamic IP limit | Stop live attempts; wait; check the production poller. |
| `RateLimitExceeded` | This round already used two slots | Wait; start a new manual round only after the window. |
| Season call succeeds, event call skipped | Retry consumed both slots | Wait; try one event later with a fresh round. |
| `doctor` reports feed/DB mismatch | Local renderer or stale DB | Re-run offline ingest and build; do not fetch. |

## 7. Offline alternative (preferred)

```bash
# A snapshot can come from a controlled export, a recorded t=6 payload, or the
# bundled fixture.
python -m almanac snapshot import \
  --fixture fixtures/sample_season.json --db data/dev.db
python -m almanac build --db data/dev.db --out dist \
  --base-url https://snookeralmanac.arkady14.site
```

This path is deterministic, testable, and has no upstream cost. The product's
freshness depends on when the snapshot was produced, not on page traffic.

## 8. Audit trail

- `sync_runs` records job, source, start/end, counts, API calls and error text.
- `meta.last_ingest_at` drives the "Data updated" line on every page.
- `doctor` checks UIDs, hashes, sequences, UID uniqueness, missing start times
  and that every player/event feed's UID→SEQUENCE map matches SQLite.
- The content fingerprint excludes `DTSTAMP`/`LAST-MODIFIED`/`SEQUENCE`; the
  VEVENT does not contain rankings, so a ranking refresh cannot bump feeds.

## 9. Full-season ingest (0.9.0, manual only)

`python -m almanac ingest-season` is a separate, manual maintenance path for
rebuilding a whole season (`t=5` + one `t=6` per event). It is **not** a
poller and must not be scheduled.

| Item | Value |
| --- | --- |
| Requests | `1 + N` (N events) |
| Default gap | **31 s** (floor 30 s, cross-process flock) |
| Default budget | **500** requests per run (`--max-requests`) |
| Default gate | same `/tmp/snooker-almanac-gate.lock` as `RateLimiter` |
| Retries | none; a failed event is recorded and skipped |
| Guard | `--live` + `SNOOKER_LIVE=1` + `SNOOKER_REQUESTED_BY` |
| Dry run | `--dry-run` prints the plan, reads local files only |

For 2026's 83 events this is 84 requests and at least
`83 × 31 s ≈ 42.9 min`. That is ~1.94 req/min on its own; the production
calendar's share is still spent. Confirm the old poller's window and gate file
first. If both processes point at the same gate file they serialise; if not,
they can jointly exceed ~2 req/min.

Full commands, smoke test, failure/resume/rollback and the remaining
`t=9`/`t=10`/`t=12` gaps are in [`SELF-INGEST.md`](SELF-INGEST.md).
