#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${1:-https://bjwplus.dpdns.org:8443}"
EXPECTED_IP="${2:-}"
BASE_URL="${BASE_URL%/}"

HOST=$(python3 -c 'import sys, urllib.parse; print(urllib.parse.urlparse(sys.argv[1]).hostname or "")' "$BASE_URL")
PORT=$(python3 -c 'import sys, urllib.parse; u=urllib.parse.urlparse(sys.argv[1]); print(u.port or (443 if u.scheme=="https" else 80))' "$BASE_URL")

FAILED=0

record() {
  local name="$1" ok="$2" detail="$3"
  printf '%-34s | %-4s | %s\n' "$name" "$ok" "$detail"
  if [ "$ok" != "PASS" ]; then
    FAILED=1
  fi
}

echo "CHECK                              | STAT | DETAIL"
echo "-----------------------------------+------+----------------------------------------------"

# 1. Public DNS checks
if command -v dig >/dev/null 2>&1; then
  for ns in 1.1.1.1 223.5.5.5; do
    ans=$( (dig +short +time=3 +tries=2 @"$ns" "$HOST" A 2>/dev/null || true) | (grep -E '^[0-9]+(\.[0-9]+){3}$' || true) | tr '\n' ',' | sed 's/,$//' )
    if [ -n "$EXPECTED_IP" ]; then
      if echo ",${ans}," | grep -q ",${EXPECTED_IP},"; then
        record "DNS ($ns)" "PASS" "resolved=${ans} expected=${EXPECTED_IP}"
      else
        record "DNS ($ns)" "FAIL" "resolved=${ans:-empty} expected=${EXPECTED_IP}"
      fi
    elif [ -n "$ans" ]; then
      record "DNS ($ns)" "PASS" "resolved=${ans}"
    else
      record "DNS ($ns)" "FAIL" "resolved=empty"
    fi
  done
fi

# 2. HTTP -> HTTPS 301 redirect on same port
http_out=$(curl -sS -I --max-time 10 "http://${HOST}:${PORT}/" 2>&1 || true)
http_code=$(printf '%s\n' "$http_out" | awk 'NR==1{print $2}')
http_loc=$(printf '%s\n' "$http_out" | grep -i '^location:' | head -n1 | tr -d '\r')
if [ "$http_code" = "301" ] && echo "$http_loc" | grep -q "https://${HOST}:${PORT}/"; then
  record "HTTP->HTTPS 301 (${PORT})" "PASS" "http=${http_code} ${http_loc}"
else
  record "HTTP->HTTPS 301 (${PORT})" "FAIL" "http=${http_code:-err} ${http_loc}"
fi

# 3. HTTPS routes & APIs
check_url() {
  local name="$1" path="$2" needle="$3"
  local tmp code ok="FAIL"
  tmp=$(mktemp)
  code=$(curl -sS --max-time 15 -o "$tmp" -w '%{http_code}' "${BASE_URL}${path}" 2>/dev/null || echo "000")
  if [ "$code" = "200" ] && grep -qF "$needle" "$tmp"; then
    ok="PASS"
  fi
  record "$name" "$ok" "http=${code} needle=${needle}"
  rm -f "$tmp"
}

check_url "GET /" "/" "boot-splash"
check_url "GET /login" "/login" "boot-splash"
check_url "GET /register" "/register" "boot-splash"
check_url "GET /forgot-password" "/forgot-password" "boot-splash"
check_url "GET /api/v1/health" "/api/v1/health" '"healthy"'
check_url "GET /api/v1/auth/oauth/providers" "/api/v1/auth/oauth/providers" '"providers"'

if [ "$FAILED" -ne 0 ]; then
  echo "External smoke check FAILED for ${BASE_URL}" >&2
  exit 1
fi
echo "External smoke check PASSED for ${BASE_URL}"
