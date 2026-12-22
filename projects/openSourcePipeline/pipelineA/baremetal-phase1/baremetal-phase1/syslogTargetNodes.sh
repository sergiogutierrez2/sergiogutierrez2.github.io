#!/usr/bin/env bash
# Usage: bash syslogTargetNodes.sh <generation>
# Example: bash syslogTargetNodes.sh x12
#
# Runs the generation-specific BMC syslog playbook against only the hosts
# in that generation's inventory group (e.g. [bmc_x12]). Different BMC
# generations use different Redfish paths/field names, so each generation
# gets its own explicit playbook rather than one playbook guessing.

set -e

GEN="$1"

if [ -z "$GEN" ]; then
  echo "Usage: bash syslogTargetNodes.sh <generation>"
  echo "Example: bash syslogTargetNodes.sh x12"
  echo ""
  echo "Available playbooks:"
  ls playbooks/configure_bmc_syslog_*.yml 2>/dev/null | sed 's/^/  - /'
  exit 1
fi

PLAYBOOK="playbooks/configure_bmc_syslog_${GEN}.yml"

if [ ! -f "$PLAYBOOK" ]; then
  echo "ERROR: No playbook found for generation '${GEN}' (expected ${PLAYBOOK})"
  echo "Available playbooks:"
  ls playbooks/configure_bmc_syslog_*.yml 2>/dev/null | sed 's/^/  - /'
  exit 1
fi

ansible-playbook -i inventory/hosts.ini "$PLAYBOOK" --limit "bmc_${GEN}"
