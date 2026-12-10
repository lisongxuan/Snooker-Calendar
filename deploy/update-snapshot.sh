#!/usr/bin/env bash
# Import a snapshot JSON exported from the existing production DB, then build.
# This script NEVER calls snooker.org: the production calendar already pays the
# 2 req/min quota, and the site must not compete with it.
set -euo pipefail
ROOT=${ROOT:-/srv/snooker-almanac}
SNAPSHOT=${1:?usage: update-snapshot.sh /path/to/snapshot.json}
DB=${ALMANAC_DB:-$ROOT/data/site.db}
OUT=${ALMANAC_OUT:-/var/www/snookeralmanac/next}
BASE=${ALMANAC_BASE_URL:-https://snookeralmanac.arkady14.site}
cd "$ROOT"
.venv/bin/python -m almanac.cli snapshot import --fixture "$SNAPSHOT" --db "$DB"
.venv/bin/python -m almanac.cli build --db "$DB" --out "$OUT" --base-url "$BASE"
ln -sfn "$OUT" /var/www/snookeralmanac/current.new
mv -Tf /var/www/snookeralmanac/current.new /var/www/snookeralmanac/current
