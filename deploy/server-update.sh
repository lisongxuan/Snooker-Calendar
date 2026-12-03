#!/usr/bin/env bash
# Server-side production rebuild (runs on the existing server).
# Reads the LOCAL production API only; never calls snooker.org.
set -euo pipefail
# Never let a manual run and the cron run publish concurrently.
exec 9>/var/lock/snooker-almanac-update.lock
flock -n 9 || { echo "another update is running"; exit 0; }
ROOT=${ROOT:-/opt/snooker-almanac}
SITE=${SITE:-/var/www/almanac}
RELEASES=${RELEASES:-/var/www/snooker-almanac-releases}
BASE=${BASE:-https://snookerapis.arkady14.fun/almanac}
cd "$ROOT"
.venv/bin/python -m almanac.cli import-production \
  --base-url http://127.0.0.1:20147 \
  --refresh --skip-player 18 \
  --ics-dir cache/ics \
  --out fixtures/production_snapshot.json \
  --db data/prod.db \
  --site-out dist-next \
  --site-base "$BASE"
chmod -R a+rX dist-next
TS=$(date +%Y%m%d%H%M%S)
mkdir -p "$RELEASES"
cp -a dist-next "$RELEASES/$TS"
chmod -R a+rX "$RELEASES/$TS"
ln -sfn "$RELEASES/$TS" "$SITE.new"
mv -Tf "$SITE.new" "$SITE"
# Keep a bounded number of releases; the current symlink always points at the newest.
KEEP=${KEEP:-14}
ls -1dt "$RELEASES"/* 2>/dev/null | tail -n +$((KEEP + 1)) | xargs -r rm -rf
echo "published $TS -> $SITE"
