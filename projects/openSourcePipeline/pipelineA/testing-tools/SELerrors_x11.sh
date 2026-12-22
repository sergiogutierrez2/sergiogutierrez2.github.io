#!/usr/bin/env bash
# ⚠️ UNVERIFIED AGAINST CURRENT HARDWARE — this targets the ORIGINAL X11-era
# lab blades (Blade B / Blade C), NOT Target Node 1 (which is X12 — use
# SELerrors_x12.sh for that). Kept here for reference / in case real X11
# hardware becomes available again. Sensor names (Vcpu1, CPU1VRM1 Temp) are
# specific to that original lab's board and were never re-verified after
# this pipeline was rebuilt.

BLADE_B="172.31.47.226"
BLADE_C="172.31.47.224"
USER="ADMIN"
PASS="ADMIN"

echo "Generating Health Event Log errors on Blades B and C:"
sleep 2

echo "Changing VCPU Threshold on Blade B:"
ipmitool -I lanplus -H "$BLADE_B" -U "$USER" -P "$PASS" sensor thresh "Vcpu1" upper 1.70 1.75 1.78
sleep 15
echo "Restoring VCPU Threshold on Blade B:"
ipmitool -I lanplus -H "$BLADE_B" -U "$USER" -P "$PASS" sensor thresh "Vcpu1" upper 1.90 2.00 2.10

echo "Changing CPU1 VRM1 Temp Threshold on Blade B:"
ipmitool -I lanplus -H "$BLADE_B" -U "$USER" -P "$PASS" sensor thresh "CPU1VRM1 Temp" upper 35.000 36.000 37.000
sleep 15
echo "Restoring CPU1 VRM1 Temp Threshold on Blade B:"
ipmitool -I lanplus -H "$BLADE_B" -U "$USER" -P "$PASS" sensor thresh "CPU1VRM1 Temp" upper 95.000 100.00 105.000

echo "Changing VCPU Threshold on Blade C:"
ipmitool -I lanplus -H "$BLADE_C" -U "$USER" -P "$PASS" sensor thresh "Vcpu1" upper 1.70 1.75 1.78
sleep 15
echo "Restoring VCPU Threshold on Blade C:"
ipmitool -I lanplus -H "$BLADE_C" -U "$USER" -P "$PASS" sensor thresh "Vcpu1" upper 1.90 2.00 2.10

echo "Changing CPU1 VRM1 Temp Threshold on Blade C:"
ipmitool -I lanplus -H "$BLADE_C" -U "$USER" -P "$PASS" sensor thresh "CPU1VRM1 Temp" upper 35.000 36.000 37.000
sleep 15
echo "Restoring CPU1 VRM1 Temp Threshold on Blade C:"
ipmitool -I lanplus -H "$BLADE_C" -U "$USER" -P "$PASS" sensor thresh "CPU1VRM1 Temp" upper 95.000 100.00 105.000
