#!/usr/bin/env bash
set -u

# ---- IP and intervals ----
BMC_IPS=(
  "172.31.47.226"
  "172.31.47.224"
)
COMMUNITY="public"
INTERVAL=10
# --------------------

OID_SYSUPTIME=".1.3.6.1.2.1.1.3.0"

echo "SNMP Heartbeat (SNMPv2c) every ${INTERVAL}s | community='${COMMUNITY}'"
echo "Targets: ${BMC_IPS[*]}"
echo "Press Ctrl+C to stop."
echo

while true; do
  TS="$(date '+%Y-%m-%d %H:%M:%S')"
  for ip in "${BMC_IPS[@]}"; do
    # -t 1 (1s timeout), -r 0 (no retries) keeps the loop snappy for demos
    if snmpget -v2c -c "$COMMUNITY" -t 1 -r 0 "$ip" "$OID_SYSUPTIME" >/dev/null 2>&1; then
      echo "[$TS] $ip -> ALIVE"
    else
      echo "[$TS] $ip -> UNREACHABLE"
    fi
  done
  echo
  sleep "$INTERVAL"
done
