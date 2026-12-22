#!/usr/bin/env bash
# Exports the full ticket_history table to a CSV file, prompting for the
# bmc_worker MySQL password interactively (never hardcoded).
#
# Usage:
#   bash export_tickets.sh [output_file]
# Defaults to tickets_export.csv in the current directory if no path given.

OUTPUT_FILE="${1:-tickets_export.csv}"

mysql -u bmc_worker -p bmc_tickets --batch --raw -e "
SELECT service_now_number, category, highest_severity, priority, host_id, ip_address, created_at, last_action
FROM ticket_history
ORDER BY created_at DESC;
" | sed 's/\t/,/g' > "$OUTPUT_FILE"

echo "Exported to $OUTPUT_FILE"
