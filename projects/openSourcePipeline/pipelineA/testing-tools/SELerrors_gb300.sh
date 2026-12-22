#!/usr/bin/env bash
# Generates real Health Event Log errors on the GB300 tray (Target Node 2)
# via ipmitool sensor threshold changes, then restores them.
#
# REVISION HISTORY / WHY THIS VERSION IS MORE CONSERVATIVE:
# On 2026-08-31, running all 3 tests back-to-back with minimal pauses
# triggered two separate BMC instability episodes (SDR corruption, then
# an NVMe/MCTP timeout burst) — both occurred immediately after the
# PDB0HSC0Temp0 dual-threshold write (unc then ucr). A graceful
# Manager.Reset did NOT fully recover the first episode; a full AC power
# cycle was needed. This version:
#   - Health-checks the BMC BEFORE the script runs, and BETWEEN every
#     test, aborting immediately if anything looks wrong instead of
#     plowing ahead.
#   - Uses much longer settle pauses between commands.
#   - Disables the PDB0HSC0Temp0 dual-threshold test BY DEFAULT — it's
#     the common factor in both incidents. Only enable it deliberately
#     (see RUN_RISKY_TEST below) if you specifically want to retry it,
#     ideally not right before something important.
#
# The Fan test and the GPU (unc-only) test have each run cleanly
# multiple times with zero issues and remain enabled by default.
#
# IMPORTANT: requires cipher suite 17 (this OpenBMC stack rejects the
# default cipher — "invalid authentication algorithm" otherwise).

GB300_BMC="10.43.143.31"
USER="root"
PASS="REPLACE_ME"   # BMC password
CIPHER="-C 17"

# Set to true only if you deliberately want to retry the historically
# risky PDB0HSC0Temp0 dual-threshold test. Off by default.
RUN_RISKY_TEST=false

# Minimum sensor count expected from a healthy `sensor list` (a healthy
# GB300 tray returns ~100 lines; a degraded one has been observed to
# silently truncate to ~50).
MIN_HEALTHY_SENSOR_COUNT=90

# How many seconds back to scan bmc-raw.log for known bad-signature
# error lines when health-checking.
ERROR_LOOKBACK_SECONDS=30

BAD_PATTERNS_HARD='fail to update subtree|ipmiStorageGetSDR|Invalid recordType|Failed to stream SEL data|smbus_tx_thread|Connection timed out|fail to do nvme identify|SubSystemHealthPoll'
# This one has been observed recurring in isolation (single line, ~2min
# apart, nothing else alongside it) with no apparent harm — distinct from
# how it behaved during the two genuine storms, where it appeared many
# times rapidly alongside the hard-pattern errors above. Only treat it as
# a real problem if it's repeating rapidly (3+ times in the window),
# matching actual storm behavior, rather than aborting on any lone blip.
SOFT_PATTERN='getSensorDataRecord: recordID > lastRecord error'
SOFT_PATTERN_MIN_COUNT=3

health_check() {
  local label="$1"
  echo "---- Health check: $label ----"

  local sensor_output
  sensor_output=$(ipmitool -I lanplus $CIPHER -H "$GB300_BMC" -U "$USER" -P "$PASS" sensor list 2>&1)
  local sensor_count
  sensor_count=$(echo "$sensor_output" | grep -c '|')

  if [ "$sensor_count" -lt "$MIN_HEALTHY_SENSOR_COUNT" ]; then
    echo "ABORT: sensor list returned only $sensor_count entries (expected >= $MIN_HEALTHY_SENSOR_COUNT)."
    echo "This matches the truncated-sensor-list symptom seen during the prior instability episode."
    return 1
  fi
  echo "OK: sensor list has $sensor_count entries."

  local cutoff
  cutoff=$(date -u -d "-${ERROR_LOOKBACK_SECONDS} seconds" +%Y-%m-%dT%H:%M:%S)
  local recent_lines
  recent_lines=$(awk -v cutoff="$cutoff" '$1 > cutoff' /var/log/bmc-raw.log 2>/dev/null)

  local hard_hits
  hard_hits=$(echo "$recent_lines" | grep -E "$BAD_PATTERNS_HARD")
  if [ -n "$hard_hits" ]; then
    echo "ABORT: found storm-pattern error line(s) in the last ${ERROR_LOOKBACK_SECONDS}s of bmc-raw.log:"
    echo "$hard_hits"
    return 1
  fi

  local soft_count
  soft_count=$(echo "$recent_lines" | grep -c "$SOFT_PATTERN")
  if [ "$soft_count" -ge "$SOFT_PATTERN_MIN_COUNT" ]; then
    echo "ABORT: '$SOFT_PATTERN' occurred $soft_count times in the last ${ERROR_LOOKBACK_SECONDS}s (threshold: $SOFT_PATTERN_MIN_COUNT) — matches storm behavior."
    return 1
  elif [ "$soft_count" -gt 0 ]; then
    echo "NOTE: '$SOFT_PATTERN' occurred $soft_count time(s) — below the $SOFT_PATTERN_MIN_COUNT-occurrence storm threshold, proceeding but staying alert."
  fi

  echo "OK: no storm-pattern errors, and soft-pattern count below threshold."
  return 0
}

abort_and_exit() {
  echo ""
  echo "=========================================================="
  echo "ABORTING remaining tests — BMC did not pass a health check."
  echo "Do not run more threshold-changing commands right now."
  echo "Recommended: check 'tail -f /var/log/bmc-raw.log' and let it"
  echo "settle on its own before trying anything else."
  echo "=========================================================="
  exit 1
}

echo "Generating Health Event Log errors on GB300 tray ($GB300_BMC):"
echo "(conservative mode: health-checked before/after every test, longer pauses)"
sleep 2

health_check "pre-flight, before any changes" || abort_and_exit

# [1/2] Chassis fan — Chassi0FAN1FRONT currently ~15141 RPM; lcr=2205.
# Proven safe — has run cleanly multiple times.
echo ""
echo "[1/2 CHASSIS-FAN] Setting Chassi0FAN1FRONT lcr to 15200 (test value):"
ipmitool -I lanplus $CIPHER -H "$GB300_BMC" -U "$USER" -P "$PASS" sensor thresh "Chassi0FAN1FRONT" lcr 15200
sleep 20
echo "[1/2 CHASSIS-FAN] Restoring Chassi0FAN1FRONT lcr to 2205:"
ipmitool -I lanplus $CIPHER -H "$GB300_BMC" -U "$USER" -P "$PASS" sensor thresh "Chassi0FAN1FRONT" lcr 2205
sleep 10

health_check "after fan test" || abort_and_exit

# [2/2] GPU domain — HGX_GPU_0_Temp_0 currently ~32C; unc=87 (single
# threshold write, no ordering interaction). Proven safe.
echo ""
echo "[2/2 GPU-NONCRITICAL] Setting HGX_GPU_0_Temp_0 unc to 30 (test value):"
ipmitool -I lanplus $CIPHER -H "$GB300_BMC" -U "$USER" -P "$PASS" sensor thresh "HGX_GPU_0_Temp_0" unc 30
sleep 20
echo "[2/2 GPU-NONCRITICAL] Restoring HGX_GPU_0_Temp_0 unc to 87:"
ipmitool -I lanplus $CIPHER -H "$GB300_BMC" -U "$USER" -P "$PASS" sensor thresh "HGX_GPU_0_Temp_0" unc 87
sleep 10

health_check "after GPU test" || abort_and_exit

if [ "$RUN_RISKY_TEST" = true ]; then
  echo ""
  echo "RUN_RISKY_TEST is true — attempting PDB0HSC0Temp0 dual-threshold test."
  echo "This is the test implicated in both prior instability episodes."
  echo "[3/3 CHASSIS-CRITICAL, RISKY] Lowering PDB0HSC0Temp0 thresholds (unc then ucr):"
  ipmitool -I lanplus $CIPHER -H "$GB300_BMC" -U "$USER" -P "$PASS" sensor thresh "PDB0HSC0Temp0" unc 20
  sleep 10
  ipmitool -I lanplus $CIPHER -H "$GB300_BMC" -U "$USER" -P "$PASS" sensor thresh "PDB0HSC0Temp0" ucr 25
  sleep 20
  echo "[3/3 CHASSIS-CRITICAL, RISKY] Restoring PDB0HSC0Temp0 thresholds (ucr then unc):"
  ipmitool -I lanplus $CIPHER -H "$GB300_BMC" -U "$USER" -P "$PASS" sensor thresh "PDB0HSC0Temp0" ucr 107
  sleep 10
  ipmitool -I lanplus $CIPHER -H "$GB300_BMC" -U "$USER" -P "$PASS" sensor thresh "PDB0HSC0Temp0" unc 105
  sleep 10

  health_check "after risky PDB0HSC0Temp0 test" || abort_and_exit
else
  echo ""
  echo "Skipping PDB0HSC0Temp0 dual-threshold test (RUN_RISKY_TEST=false by default)."
  echo "This is the test implicated in both prior BMC instability episodes."
fi

echo ""
echo "Done. All executed tests passed their post-test health checks."
echo "Check /var/log/bmc-events/ and ServiceNow for resulting tickets."
