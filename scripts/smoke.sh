#!/usr/bin/env bash
# Generate a small amount of traffic against the local stack so the Agent has
# ClickHouse access logs to scan. Safe to run repeatedly.
set -euo pipefail

BASE="${BASE:-http://localhost:8080/api/v1}"
PHONE="${PHONE:-13800000001}"
PASSWORD="${PASSWORD:-Passw0rd!123}"

echo "[1/3] register (ignored if the user already exists)"
curl -s -X POST "$BASE/register" \
  -H 'Content-Type: application/json' \
  -d "{\"credentialType\":\"PHONE\",\"credential\":\"$PHONE\",\"password\":\"$PASSWORD\",\"displayName\":\"ops-demo\"}" \
  || true
echo

echo "[2/3] login"
curl -s -c /tmp/autodetect-cookie.txt -X POST "$BASE/login" \
  -H 'Content-Type: application/json' \
  -d "{\"credentialType\":\"PHONE\",\"credential\":\"$PHONE\",\"password\":\"$PASSWORD\"}"
echo

echo "[3/3] generate 30 authenticated requests"
for i in $(seq 1 30); do
  curl -s -b /tmp/autodetect-cookie.txt "$BASE/profile" >/dev/null || true
  curl -s -b /tmp/autodetect-cookie.txt "$BASE/log/ops/query?page=1&size=5" >/dev/null || true
done
echo "done; wait for Vector to flush to ClickHouse, then run:"
echo "  cd agent && python -m tracepilot scan"
