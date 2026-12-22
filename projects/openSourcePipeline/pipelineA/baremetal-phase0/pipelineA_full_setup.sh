#!/usr/bin/env bash
# ============================================================================
# Pipeline A — Monitoring Node Setup Script (VERIFIED WORKING)
# ============================================================================
# Builds a fresh Pipeline A monitoring node from a bare Ubuntu 22.04 box.
# Every step below was run and confirmed working on the test monitoring
# node (172.28.121.105 / 172.28.122.110) on 2026-08-31.
#
# Scope: this script gets the MONITORING NODE itself ready and running.
# It does NOT provision any target node's BMC to forward syslog — that is
# a separate, per-target-node step (baremetal-phase1/syslogTargetNodes.sh),
# documented in DEPLOY.md, not repeated here.
#
# Run as root, from inside the unzipped pipelineA directory (adjust
# PIPELINE_DIR below if it lives somewhere else).
# ============================================================================

set -e  # stop on first error

PIPELINE_DIR="/root/pipelineA"

# ----------------------------------------------------------------------------
# SECTION 0: DNS fix (only if needed)
# ----------------------------------------------------------------------------
# Only run this if `ping google.com` / apt fails to resolve hostnames.
# On the original test node, DHCP handed out IPs but no DNS servers on
# either NIC — this was the fix. Adjust interface names to match `ip a`
# on whatever box you're setting up.
# ----------------------------------------------------------------------------
# resolvectl dns enp1s0f0 8.8.8.8 1.1.1.1
# resolvectl dns enp1s0f1 8.8.8.8 1.1.1.1
# systemctl restart systemd-resolved
# ping -c 2 google.com   # confirm before continuing

# ----------------------------------------------------------------------------
# SECTION 1: OS package installs
# ----------------------------------------------------------------------------
apt update
apt install -y python3-pip python3-venv ansible tree mysql-server

# openpyxl is needed system-wide (not just in the venv) because
# baremetal-phase1/tools/gen_inventory_and_creds_from_xlsx.py runs on
# system python3, not inside any venv.
pip3 install openpyxl

# Confirm nothing is already bound to UDP 514 before configuring rsyslog
ss -ulnp | grep :514 && echo "WARNING: something is already listening on UDP 514" || echo "UDP 514 is free"

# ----------------------------------------------------------------------------
# SECTION 2: Deploy system-level files (rsyslog, systemd units, env file)
# ----------------------------------------------------------------------------
cp "$PIPELINE_DIR/system/10-bmc.conf" /etc/rsyslog.d/10-bmc.conf
systemctl restart rsyslog
ss -ulnp | grep :514   # should now show rsyslogd listening on 514

cp "$PIPELINE_DIR/system/bmc-gateway.service" /etc/systemd/system/bmc-gateway.service
cp "$PIPELINE_DIR/system/ticket-worker.service" /etc/systemd/system/ticket-worker.service
systemctl daemon-reload

if [ -f /etc/bmc-ticket-worker.env ]; then
  echo "/etc/bmc-ticket-worker.env already exists — leaving it alone (not overwriting a possibly-live DB_PASSWORD)."
  echo "Delete it manually first if you really want a fresh copy from the template."
else
  cp "$PIPELINE_DIR/system/bmc-ticket-worker.env.example" /etc/bmc-ticket-worker.env
  chmod 600 /etc/bmc-ticket-worker.env
fi

# ----------------------------------------------------------------------------
# SECTION 3: BMC gateway creds + log directory
# ----------------------------------------------------------------------------
mkdir -p /etc/bmc-gateway
cp "$PIPELINE_DIR/baremetal-phase4/creds.json" /etc/bmc-gateway/creds.json
mkdir -p /var/log/bmc-events

# ----------------------------------------------------------------------------
# SECTION 4: MySQL — schema + bmc_worker user
# ----------------------------------------------------------------------------
mysql -u root < "$PIPELINE_DIR/baremetal-phase4/schema.sql"

# Set a real password directly — pick your own value below.
# (Do not leave this as a placeholder; the worker will fail to start
# with a bad/placeholder password.)
DB_PASS="CHANGE_THIS_PASSWORD"

mysql -u root -e "
CREATE USER IF NOT EXISTS 'bmc_worker'@'localhost' IDENTIFIED BY '${DB_PASS}';
ALTER USER 'bmc_worker'@'localhost' IDENTIFIED BY '${DB_PASS}';
GRANT ALL PRIVILEGES ON bmc_tickets.* TO 'bmc_worker'@'localhost';
FLUSH PRIVILEGES;
"

sed -i "s/DB_PASSWORD=\"REPLACE_ME\"/DB_PASSWORD=\"${DB_PASS}\"/" /etc/bmc-ticket-worker.env

# Verify the password actually works before moving on:
# mysql -u bmc_worker -p"${DB_PASS}" -e "SHOW TABLES FROM bmc_tickets;"

# ----------------------------------------------------------------------------
# SECTION 5: Python venv for ticket_worker.py
# ----------------------------------------------------------------------------
# bmc_gateway.py has no third-party deps (stdlib + curl subprocess only),
# so it runs on system python3 — no venv needed for it.
python3 -m venv "$PIPELINE_DIR/baremetal-phase4/venv"
"$PIPELINE_DIR/baremetal-phase4/venv/bin/pip" install requests mysql-connector-python

# Verify:
# "$PIPELINE_DIR/baremetal-phase4/venv/bin/python" -c "import requests, mysql.connector; print('OK')"

# ----------------------------------------------------------------------------
# SECTION 6: Enable + start services
# ----------------------------------------------------------------------------
systemctl enable --now bmc-gateway.service
systemctl status bmc-gateway.service --no-pager

systemctl enable --now ticket-worker.service
systemctl status ticket-worker.service --no-pager

echo "Monitoring node setup complete."
echo "NOTE: this node will not receive any real events until at least one"
echo "target node's BMC has been provisioned to forward syslog to it —"
echo "see baremetal-phase1/syslogTargetNodes.sh (separate, per-target step)."
