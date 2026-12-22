#!/usr/bin/env python3
"""
gen_inventory.py

Reads BaremetalProvisioning.xlsx and (re)generates inventory.ini for Ansible.

Expected columns (header row 1), in any order:
    Hostname
    OS IP
    OS Username
    OS Password
    BMC IP_Address
    BMC Username
    BMC Password
    BMC MAC address   (optional, not used yet but tolerated if present)

Run this every time the spreadsheet is updated (new rows added, IPs changed,
etc.) and it will fully regenerate inventory.ini to match - including any
new nodes that were added since the last run.

Usage:
    python3 gen_inventory.py
    python3 gen_inventory.py /path/to/BaremetalProvisioning.xlsx /path/to/inventory.ini
"""

import sys
import os

try:
    import openpyxl
except ImportError:
    print("ERROR: openpyxl is not installed.")
    print("Install it with: pip3 install openpyxl --break-system-packages")
    sys.exit(1)

DEFAULT_INPUT = "BaremetalProvisioning.xlsx"
DEFAULT_OUTPUT = "inventory.ini"

REQUIRED_COLUMNS = [
    "OS IP",
    "OS Username",
    "OS Password",
    "BMC IP_Address",
    "BMC Username",
    "BMC Password",
]


def sanitize_hostname(raw_ip):
    """Fallback name if the Hostname column is blank: node-172-31-39-56"""
    return f"node-{str(raw_ip).replace('.', '-')}"


def main():
    input_path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_INPUT
    output_path = sys.argv[2] if len(sys.argv) > 2 else DEFAULT_OUTPUT

    if not os.path.isfile(input_path):
        print(f"ERROR: could not find '{input_path}' in the current directory.")
        print("Pass the full path as an argument if it lives elsewhere:")
        print(f"    python3 {sys.argv[0]} /full/path/to/BaremetalProvisioning.xlsx")
        sys.exit(1)

    wb = openpyxl.load_workbook(input_path, data_only=True)
    ws = wb.active

    header = [cell.value for cell in ws[1]]
    col_idx = {name: idx for idx, name in enumerate(header) if name is not None}

    missing = [c for c in REQUIRED_COLUMNS if c not in col_idx]
    if missing:
        print(f"ERROR: '{input_path}' is missing expected column(s): {missing}")
        print(f"Columns found: {header}")
        sys.exit(1)

    has_hostname_col = "Hostname" in col_idx

    lines = ["[target_nodes]"]
    node_count = 0
    skipped_rows = 0

    for row_num, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        os_ip = row[col_idx["OS IP"]] if col_idx["OS IP"] < len(row) else None

        if not os_ip:
            # Blank row (e.g. trailing empty rows in the sheet) - skip silently
            continue

        os_user = row[col_idx["OS Username"]]
        os_pass = row[col_idx["OS Password"]]
        bmc_ip = row[col_idx["BMC IP_Address"]]
        bmc_user = row[col_idx["BMC Username"]]
        bmc_pass = row[col_idx["BMC Password"]]

        if not all([os_user, os_pass, bmc_ip, bmc_user, bmc_pass]):
            print(f"WARNING: row {row_num} (OS IP {os_ip}) has missing fields - skipped.")
            skipped_rows += 1
            continue

        hostname = row[col_idx["Hostname"]] if has_hostname_col else None
        if not hostname:
            hostname = sanitize_hostname(os_ip)

        line = (
            f"{hostname} "
            f"ansible_host={os_ip} "
            f"ansible_user={os_user} "
            f"ansible_password={os_pass} "
            f"ansible_become_password={os_pass} "
            f"bmc_ip={bmc_ip} "
            f"bmc_username={bmc_user} "
            f"bmc_password={bmc_pass}"
        )
        lines.append(line)
        node_count += 1

    lines.append("")
    lines.append("[target_nodes:vars]")
    lines.append('ansible_ssh_common_args="-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null"')
    lines.append("ansible_python_interpreter=/usr/bin/python3")
    lines.append("")

    with open(output_path, "w") as f:
        f.write("\n".join(lines))

    print(f"Wrote {output_path}: {node_count} node(s) from '{input_path}'.")
    if skipped_rows:
        print(f"({skipped_rows} row(s) skipped due to missing fields - see warnings above.)")


if __name__ == "__main__":
    main()
