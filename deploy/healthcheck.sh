#!/usr/bin/env bash
set -euo pipefail
BASE=${BASE:-https://snookeralmanac.arkady14.site}
for path in / /sitemap.xml /ics/event-uk-championship-2026.ics; do
  code=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 10 "$BASE$path")
  echo "$path $code"; test "$code" = 200
done
