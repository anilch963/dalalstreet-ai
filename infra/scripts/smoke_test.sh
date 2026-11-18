#!/usr/bin/env bash
# Post-deploy smoke test.  smoke_test.sh <api-url> <web-url>
# Checks: health (DB + Redis up), API -> internal MCP -> Postgres path, CORS for the
# frontend origin, Static Web App index + SPA fallback. No LLM calls (no cost).
set -euo pipefail

API="${1%/}"
WEB="${2%/}"
fail() { echo "::error::smoke: $*"; exit 1; }

retry() { # retry <attempts> <cmd...>
  local n=$1; shift
  for i in $(seq 1 "$n"); do
    if "$@"; then return 0; fi
    echo "  attempt $i/$n failed; retrying in 10s"; sleep 10
  done
  return 1
}

health_ok() {
  local body
  body=$(curl -fsS --max-time 10 "$API/health") || return 1
  echo "  health: $body"
  echo "$body" | grep -q '"status":"ok"'
}

echo "==> $API/health"
retry 18 health_ok || fail "API health is not ok (database/redis down?)"

echo "==> symbol search (API -> mcp-market-data -> Postgres)"
body=$(curl -fsS --max-time 30 "$API/api/v1/symbols/search?q=TCS") || fail "symbol search failed"
echo "$body" | grep -q '"TCS"' || fail "symbol search did not return TCS: $body"

echo "==> CORS preflight from $WEB"
allow=$(curl -fsS --max-time 10 -o /dev/null -D - -X OPTIONS \
  -H "Origin: $WEB" -H "Access-Control-Request-Method: GET" \
  "$API/api/v1/symbols/search?q=TCS" | tr -d '\r' | \
  awk -F': ' 'tolower($1)=="access-control-allow-origin"{print $2}')
[ "$allow" = "$WEB" ] || fail "CORS allow-origin is '$allow', expected '$WEB'"

echo "==> frontend"
curl -fsS --max-time 10 "$WEB/" | grep -q 'id="root"' || fail "frontend index missing #root"
code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$WEB/stocks/TCS")
[ "$code" = "200" ] || fail "SPA fallback for /stocks/TCS returned $code"

echo "smoke test passed: $API  $WEB"
