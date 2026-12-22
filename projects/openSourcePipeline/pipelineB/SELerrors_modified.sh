#!/usr/bin/env bash
#
# SELerrors.sh
# Controlled BMC SEL test for Blades B and C.
#
# The script temporarily lowers thresholds, waits for a NEW SEL event,
# then restores the original thresholds. It does NOT use a fixed sleep
# as the condition for restoration.
#

set -u

USER="ADMIN"
PASS="ADMIN"
POLL_SECONDS=5
WAIT_TIMEOUT=120

# BMCs
BLADE_B="172.31.47.226"
BLADE_C="172.31.33.25"

# Normal/original thresholds
VCPU_NORMAL="1.90 2.00 2.10"
VRM_NORMAL="95.000 100.000 105.000"

# Test thresholds
VCPU_TEST="1.70 1.75 1.78"
VRM_TEST="35.000 36.000 37.000"

ipmi() {
    local bmc="$1"
    shift
    sudo ipmitool -I lanplus -H "$bmc" -U "$USER" -P "$PASS" "$@"
}

get_last_sel_id() {
    local bmc="$1"
    ipmi "$bmc" sel elist 2>/dev/null |
        awk -F'|' '
            {
                gsub(/[[:space:]]/, "", $1)
                if ($1 ~ /^[0-9]+$/) last=$1
            }
            END {
                if (last != "") print last
            }'
}

wait_for_new_sel() {
    local bmc="$1"
    local old_id="$2"
    local label="$3"
    local elapsed=0
    local new_id=""

    echo "[$label] Waiting for a new IPMI SEL event..."
    echo "[$label] Previous SEL ID: ${old_id:-none}"

    while [ "$elapsed" -lt "$WAIT_TIMEOUT" ]; do
        new_id="$(get_last_sel_id "$bmc")"

        if [ -n "$new_id" ] && [ -n "$old_id" ] && [ "$new_id" -gt "$old_id" ]; then
            echo "[$label] NEW SEL EVENT DETECTED: ID $new_id"
            echo "[$label] New SEL entries:"
            ipmi "$bmc" sel elist | tail -n 5
            return 0
        fi

        if [ -n "$new_id" ] && [ -z "$old_id" ]; then
            echo "[$label] SEL now contains event ID $new_id"
            ipmi "$bmc" sel elist | tail -n 5
            return 0
        fi

        sleep "$POLL_SECONDS"
        elapsed=$((elapsed + POLL_SECONDS))
        echo "[$label] Still waiting... ${elapsed}s/${WAIT_TIMEOUT}s"
    done

    echo "[$label] WARNING: No new SEL event detected within ${WAIT_TIMEOUT}s."
    return 1
}

restore_bmc() {
    local bmc="$1"
    local label="$2"

    echo
    echo "[$label] Restoring Vcpu1 threshold..."
    ipmi "$bmc" sensor thresh "Vcpu1" upper 1.90 2.00 2.10

    echo "[$label] Restoring CPU1VRM1 Temp threshold..."
    ipmi "$bmc" sensor thresh "CPU1VRM1 Temp" upper 95.000 100.000 105.000

    echo "[$label] Verifying CPU1VRM1 Temp threshold..."
    ipmi "$bmc" sensor get "CPU1VRM1 Temp" | grep -E \
        'Sensor Reading|Upper Non-Critical|Upper Critical|Upper Non-Recoverable|Status'
}

run_vrm_test() {
    local bmc="$1"
    local label="$2"
    local old_id

    echo
    echo "============================================================"
    echo "$label - CPU1VRM1 TEMPERATURE TEST"
    echo "BMC: $bmc"
    echo "============================================================"

    old_id="$(get_last_sel_id "$bmc")"
    echo "[$label] Current last SEL ID: ${old_id:-none}"

    echo "[$label] Current CPU1VRM1 threshold:"
    ipmi "$bmc" sensor get "CPU1VRM1 Temp" | grep -E \
        'Sensor Reading|Upper Non-Critical|Upper Critical|Upper Non-Recoverable|Status'

    echo
    echo "[$label] LOWERING CPU1VRM1 threshold to:"
    echo "    Upper Non-Critical: 35C"
    echo "    Upper Critical:     36C"
    echo "    Upper Non-Recoverable: 37C"

    ipmi "$bmc" sensor thresh "CPU1VRM1 Temp" upper 35.000 36.000 37.000

    echo
    echo "[$label] Threshold changed. Waiting for the BMC to create a SEL event."
    wait_for_new_sel "$bmc" "$old_id" "$label"

    local result=$?

    echo
    echo "[$label] Restoring normal CPU1VRM1 threshold..."
    ipmi "$bmc" sensor thresh "CPU1VRM1 Temp" upper 95.000 100.000 105.000

    echo "[$label] Verifying restored threshold:"
    ipmi "$bmc" sensor get "CPU1VRM1 Temp" | grep -E \
        'Sensor Reading|Upper Non-Critical|Upper Critical|Upper Non-Recoverable|Status'

    return "$result"
}

cleanup() {
    echo
    echo "============================================================"
    echo "Safety cleanup: restoring normal thresholds"
    echo "============================================================"
    restore_bmc "$BLADE_B" "Blade B"
    restore_bmc "$BLADE_C" "Blade C"
}

trap cleanup EXIT INT TERM

echo "============================================================"
echo " Supermicro BMC Health Event / IPMI SEL Test"
echo "============================================================"
echo
echo "This test temporarily lowers CPU1VRM1 Temp thresholds."
echo "The script waits for a NEW SEL event before restoring them."
echo "Maximum wait per test: ${WAIT_TIMEOUT}s"
echo

# ----------------------------------------------------------------
# Blade B
# ----------------------------------------------------------------
run_vrm_test "$BLADE_B" "Blade B"

# ----------------------------------------------------------------
# Blade C
# ----------------------------------------------------------------
run_vrm_test "$BLADE_C" "Blade C"

echo
echo "============================================================"
echo "Test completed."
echo "Check the collector for:"
echo "  New IPMI SEL events: 1"
echo "and then verify Loki/Grafana."
echo "============================================================"
