#!/usr/bin/env bash
# H12 production Target Node 1 (172.30.135.14). Requires cipher 3
# (cipher 17 does not work on this board; default cipher fails with
# "invalid role").
#
# Uses ipmitool's built-in synthetic test events (`ipmitool event <n>`)
# instead of real threshold writes. Real threshold writes (IPMI and
# Redfish, single-field and two-step) were tried first and never
# produced a logged SEL entry on this board despite the sensor status
# correctly flipping to critical — root cause unconfirmed. Synthetic
# events inject a real, valid SEL entry directly and are forwarded
# through syslog identically to a genuine sensor crossing, and are
# deterministic — same result every run, no dependency on live sensor
# readings, no threshold ordering issues, no polling-timing guesswork.
#
# Confirmed results on this board:
#   event 1 (Temperature, Critical)         -> tickets every time, category=thermal
#   event 2 (Voltage Lower Critical, Crit)   -> tickets every time, category=voltage
#   event 3 (Memory Correctable ECC, Warning)-> does NOT ticket alone by design.
#     classify_event() maps WARNING+recognized-tag to action_hint=correlate,
#     and rules.py only creates a ticket for CRITICAL/ERROR with a
#     "ticket" hint. A single correctable ECC event is expected to log
#     and correlate, not immediately ticket — this matches real-world
#     handling of correctable ECC (one bit-flip is not urgent). Included
#     here for coverage, not as a guaranteed ticket.

TARGET1="172.30.135.14"
USER="ADMIN"
PASS="ADMIN"
CIPHER="-C 3"

echo "Injecting synthetic Health Event Log events on Target Node 1 / H12 ($TARGET1):"
sleep 2

echo "[1/3 THERMAL] Sending event 1 (Temperature - Upper Critical - Going High):"
ipmitool -I lanplus $CIPHER -H "$TARGET1" -U "$USER" -P "$PASS" event 1
sleep 15

echo "[2/3 VOLTAGE] Sending event 2 (Voltage - Lower Critical - Going Low):"
ipmitool -I lanplus $CIPHER -H "$TARGET1" -U "$USER" -P "$PASS" event 2
sleep 15

echo "[3/3 MEMORY] Sending event 3 (Memory - Correctable ECC) — expected to correlate, not ticket:"
ipmitool -I lanplus $CIPHER -H "$TARGET1" -U "$USER" -P "$PASS" event 3
sleep 15

echo "Done. Check /var/log/bmc-events/ and ServiceNow for resulting tickets."
echo "Expect 2 new tickets (thermal, voltage); the memory event will show up"
echo "in bmc-raw.log and the state store but should not create a 3rd ticket"
echo "on its own."
