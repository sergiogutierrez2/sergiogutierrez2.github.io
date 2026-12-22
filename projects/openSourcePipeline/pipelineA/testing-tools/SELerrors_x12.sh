#!/usr/bin/env bash
# Generates real Health Event Log errors on Target Node 1 (X12) by
# temporarily lowering/raising CRITICAL sensor thresholds via ipmitool,
# then restoring them. Confirmed against real hardware sensor list
# (172.28.123.46) on 2026-08-31.
#
# SAFETY NOTE: this script deliberately only touches CRITICAL thresholds,
# never NON-RECOVERABLE. On some platforms, crossing a Non-Recoverable
# threshold is wired to an automatic protective action (forced shutdown/
# throttle) rather than just a log entry, and that behavior isn't
# confirmed for this hardware. Critical thresholds still generate a real,
# ticket-worthy Health Event Log entry without that risk.
#
# The FAN test is the lowest-risk of the three (a low-fan-speed alarm does
# not trigger automatic shutdown on virtually any platform) — run that one
# first if you want the safest option.

TARGET1="172.28.123.46"
USER="ADMIN"
PASS="ADMIN"

run_test() {
  local label="$1" sensor="$2" threshold_key="$3" test_val="$4" restore_val="$5"
  echo "[$label] Setting '$sensor' $threshold_key to $test_val (test value):"
  ipmitool -I lanplus -H "$TARGET1" -U "$USER" -P "$PASS" sensor thresh "$sensor" "$threshold_key" "$test_val"
  sleep 15
  echo "[$label] Restoring '$sensor' $threshold_key to $restore_val:"
  ipmitool -I lanplus -H "$TARGET1" -U "$USER" -P "$PASS" sensor thresh "$sensor" "$threshold_key" "$restore_val"
}

echo "Generating Health Event Log errors on Target Node 1 ($TARGET1):"
sleep 2

# [1/3] Fan — lowest risk, run this one first if testing cautiously.
# Current reading ~4340-4480 RPM; setting lcr above that trips "going low".
run_test "1/3 FAN" "FANA1" "lcr" "4400" "420"

# [2/3] Thermal — CPU Temp currently ~35C; original ucr/unr both 100.
# NOTE: restoring to exactly 100 fails ("Invalid Threshold data values")
# because this BMC rejects UCR == UNR. Restore to 99 instead — safely
# above any real operating temperature, and no longer equal to UNR.
run_test "2/3 THERMAL" "CPU Temp" "ucr" "30" "99"

# [3/3] Voltage — Vcpu currently ~1.805V; original ucr/unr both 2.075.
# Same UCR==UNR issue — restore to 2.070 instead of 2.075.
run_test "3/3 VOLTAGE" "Vcpu" "ucr" "1.80" "2.070"

echo "Done. Check /var/log/bmc-events/ and ServiceNow for resulting tickets."
