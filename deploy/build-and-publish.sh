#!/usr/bin/env bash
# Build a static release on the server, validate it, then optionally publish.
# The server is a builder, not a request-time origin.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY="${PYTHON_BIN:-$ROOT/.venv/bin/python}"
SNAPSHOT="${SNAPSHOT:-$ROOT/fixtures/production_snapshot.json}"
DB="${DB:-$ROOT/build/publish.db}"
OUT="${OUT:-$ROOT/build/releases/$(date +%Y%m%d%H%M%S)}"
PUBLIC_BASE="${PUBLIC_BASE:-https://snookercalendar.arkady14.site}"
PREVIEW_BADGE="${PREVIEW_BADGE:-0}"

cd "$ROOT"
test -x "$PY" || { echo "python not found: $PY" >&2; exit 1; }
mkdir -p "$(dirname "$DB")" "$OUT"

"$PY" -m almanac snapshot import --fixture "$SNAPSHOT" --db "$DB"
"$PY" -m almanac build --frontend new --db "$DB" --out "$OUT" --base-url "$PUBLIC_BASE"
"$PY" -m almanac doctor --db "$DB"

test -f "$OUT/index.html"
test -f "$OUT/health.json"
test -f "$OUT/sitemap.xml"
find "$OUT/ics" -name '*.ics' -print -quit | grep -q .

if [ "$PREVIEW_BADGE" = "1" ]; then
  "$PY" "$ROOT/deploy/preview-badge.py" "$OUT"
fi

echo "built: $OUT"
if [ -n "${VERCEL_TOKEN:-}" ]; then
  "$ROOT/deploy/publish-vercel.sh" "$OUT" "${PUBLISH_MODE:-preview}"
else
  echo "VERCEL_TOKEN not set; build only (no upload)"
fi
