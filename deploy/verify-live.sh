#!/usr/bin/env bash
# Verify a deployed Snooker Almanac build (static + API isolation).
set -euo pipefail
BASE=${BASE:-https://snookerapis.arkady14.fun/almanac}
API=${API:-https://snookerapis.arkady14.fun/api/players?limit=1}
for path in / /health.json /assets/style.css /players/zhao-xintong.html /ics/event-uk-championship-2026.ics; do
  code=$(curl -sS -o /tmp/sn-verify-body -w '%{http_code}' --max-time 15 "$BASE$path")
  echo "$path $code"
  test "$code" = 200
done
curl -sS --max-time 15 "$BASE/health.json" | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["ok"] is True; assert d["players"]>=1 and d["events"]>=1 and d["matches"]>=1; print("health", d["players"], d["events"], d["matches"], d["ics"], d["generated_at"])'
test "$(curl -sS -o /dev/null -w '%{http_code}' --max-time 15 "$API")" = 200
curl -sS -o /dev/null -w '404=%{http_code}\n' --max-time 15 "$BASE/does-not-exist" | grep -q '404=404'
echo "live verification OK"
