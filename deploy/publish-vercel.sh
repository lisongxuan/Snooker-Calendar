#!/usr/bin/env bash
# Upload a server-built static release to Vercel.
# Never runs a Vercel build and never fetches the mainland server at runtime.
set -euo pipefail

DIST="${1:?usage: publish-vercel.sh DIST [preview|production]}"
MODE="${2:-preview}"
TOKEN="${VERCEL_TOKEN:?VERCEL_TOKEN is required (server-side secret)}"
SCOPE="${VERCEL_SCOPE:?VERCEL_SCOPE (team slug) is required}"
PROJECT="${VERCEL_PROJECT:?VERCEL_PROJECT (project name) is required}"

test -f "$DIST/index.html" || { echo "missing $DIST/index.html" >&2; exit 1; }
test -f "$DIST/health.json" || { echo "missing $DIST/health.json" >&2; exit 1; }

cp deploy/vercel.json "$DIST/vercel.json"

cd "$DIST"
# Link explicitly so CI/server runs never depend on a previous .vercel directory.
vercel link --yes --project "$PROJECT" --scope "$SCOPE" --token "$TOKEN" >/dev/null

ARGS=(deploy . --yes --token "$TOKEN")
if [ "$MODE" = "production" ]; then
  ARGS+=(--prod)
fi

echo "publishing $DIST ($MODE) to $SCOPE/$PROJECT"
vercel "${ARGS[@]}"
