#!/usr/bin/env bash
#
# remove_agents.sh
#
# Removes Node Exporter, SMART/NVMe Exporter (smartctl_exporter), and
# Promtail from THIS target node.
#
# Run this directly ON the target node itself (not from the management/
# Ansible control node) - it only tears down what's installed locally.
#
# For each tool, reports whether it was:
#   SKIPPED  - not installed, nothing to do
#   REMOVED  - was installed and has now been torn down
#
# Usage:
#   sudo ./remove_agents.sh
#

set -u

# Short pause after stopping a service, before deleting its files.
# Gives systemd time to fully release the port/PID so a future reinstall
# doesn't hit "address already in use" on the next start.
STOP_SETTLE_SECONDS=3

if [ "$(id -u)" -ne 0 ]; then
    echo "This script needs root privileges. Re-run with: sudo $0"
    exit 1
fi

remove_tool() {
    local label="$1"
    local service_name="$2"
    local binary_path="$3"
    local system_user="$4"        # pass "" if no dedicated user was created
    shift 4
    local extra_paths=("$@")      # any additional config dirs/files to remove

    echo
    echo "============================================================"
    echo "$label"
    echo "============================================================"

    local service_exists="no"
    if systemctl list-unit-files "${service_name}.service" 2>/dev/null | grep -q "${service_name}.service"; then
        service_exists="yes"
    fi

    local binary_exists="no"
    if [ -f "$binary_path" ]; then
        binary_exists="yes"
    fi

    if [ "$service_exists" = "no" ] && [ "$binary_exists" = "no" ]; then
        echo "[$label] SKIPPED - not installed (no systemd service, no binary found)."
        return 0
    fi

    echo "[$label] Found existing installation - removing..."

    if [ "$service_exists" = "yes" ]; then
        echo "[$label] Stopping service..."
        systemctl stop "$service_name" 2>/dev/null

        echo "[$label] Waiting ${STOP_SETTLE_SECONDS}s for the service to fully release its resources (port, PID)..."
        sleep "$STOP_SETTLE_SECONDS"

        echo "[$label] Disabling service..."
        systemctl disable "$service_name" 2>/dev/null

        echo "[$label] Removing systemd unit file..."
        rm -f "/etc/systemd/system/${service_name}.service"

        systemctl daemon-reload
    else
        echo "[$label] No systemd service found for '$service_name' - skipping service stop/disable steps."
    fi

    if [ "$binary_exists" = "yes" ]; then
        echo "[$label] Removing binary at $binary_path..."
        rm -f "$binary_path"
    else
        echo "[$label] No binary found at $binary_path - skipping."
    fi

    if [ -n "$system_user" ] && id "$system_user" &>/dev/null; then
        echo "[$label] Removing dedicated system user '$system_user'..."
        userdel "$system_user" 2>/dev/null
    fi

    for path in "${extra_paths[@]:-}"; do
        if [ -n "$path" ] && [ -e "$path" ]; then
            echo "[$label] Removing $path..."
            rm -rf "$path"
        fi
    done

    echo "[$label] REMOVED."
}

echo "============================================================"
echo " Pipeline B Target Node Agent Removal"
echo " Host: $(hostname -I | awk '{print $1}')"
echo " Time: $(date)"
echo "============================================================"

remove_tool "Node Exporter" "node_exporter" "/usr/local/bin/node_exporter" "node_exporter"

remove_tool "SMART/NVMe Exporter" "smartctl_exporter" "/usr/local/bin/smartctl_exporter" ""

remove_tool "Promtail" "promtail" "/usr/local/bin/promtail" "" "/etc/promtail" "/tmp/positions.yaml"

echo
echo "============================================================"
echo "Cleaning up firewall rules (ufw), if active..."
echo "============================================================"
if command -v ufw &>/dev/null; then
    for port in 9100 9633 9080; do
        if ufw status | grep -q "${port}/tcp"; then
            ufw delete allow "${port}/tcp" 2>/dev/null
            echo "Removed ufw rule for port $port."
        else
            echo "No ufw rule found for port $port - skipping."
        fi
    done
else
    echo "ufw is not installed on this node - skipping firewall cleanup."
fi

echo
echo "============================================================"
echo "Done. See SKIPPED / REMOVED status above for each tool."
echo "============================================================"
