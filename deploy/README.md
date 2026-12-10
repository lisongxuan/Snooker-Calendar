# Deploy Snooker Almanac (review before enabling)

Recommended architecture: **production DB → snapshot JSON → static build → nginx**.
The static site never calls snooker.org, so it cannot compete with the existing
calendar's 2 req/min quota.

1. Copy the repo to `/srv/snooker-almanac`, create a venv (`python3 -m venv .venv`),
   `pip install -r requirements.txt`.
2. Export a snapshot JSON from the production DB (same schema as
   `fixtures/real_uk_2026.json`; one-time/backend task, no upstream calls).
3. `deploy/update-snapshot.sh /path/snapshot.json`.
4. Install `deploy/nginx.conf`, run certbot for `snookeralmanac.arkady14.site`.
5. Enable `snooker-almanac-build.timer` (daily 04:30 UTC; adjust to your DB export).
6. Verify `deploy/healthcheck.sh`, then point DNS.

Rollback: keep the previous `dist` directory and symlink; `current` is atomic.
Do not enable until the snapshot export and DNS/cert are reviewed.
