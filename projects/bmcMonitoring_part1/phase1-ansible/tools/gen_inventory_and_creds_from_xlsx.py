#!/usr/bin/env python3
"""
Generate:
  - inventory/hosts.ini   (Ansible inventory with per-host bmc_user/bmc_pass)
  - creds.json            (for Python tooling)

Source of truth:
  - inputs/BaremetalProvisioning.xlsx
    - Sheet1
    - Row 1 header: Hostname, IP_Address, Username, Password
    - Ignore blank rows

Hard rules:
  - Duplicate IPs => FAIL, do NOT write outputs.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import sys
import tempfile
from dataclasses import dataclass
from typing import Dict, List, Tuple

from openpyxl import load_workbook


REQUIRED_HEADERS = ["Hostname", "IP_Address", "Username", "Password"]


@dataclass(frozen=True)
class RowRecord:
    row_num: int
    hostname: str
    ip: str
    username: str
    password: str


def eprint(*args: object) -> None:
    print(*args, file=sys.stderr)


def atomic_write_text(path: str, content: str) -> None:
    """Write text atomically (temp file -> rename)."""
    dirpath = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(dirpath, exist_ok=True)

    fd, tmp_path = tempfile.mkstemp(prefix=".tmp_", dir=dirpath, text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(content)
        os.replace(tmp_path, path)  # atomic on POSIX
    except Exception:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise


def atomic_write_json(path: str, obj: object) -> None:
    content = json.dumps(obj, indent=2, sort_keys=False) + "\n"
    atomic_write_text(path, content)


def normalize_cell(v: object) -> str:
    if v is None:
        return ""
    return str(v).strip()


def validate_ip(ip_str: str, row_num: int) -> str:
    # Accept IPv4/IPv6 (but you’re using IPv4 in the lab). Keeps it future-proof.
    try:
        ip_obj = ipaddress.ip_address(ip_str)
        return str(ip_obj)
    except ValueError:
        raise ValueError(f"Row {row_num}: Invalid IP_Address '{ip_str}'")


def read_sheet_rows(xlsx_path: str, sheet_name: str = "Sheet1") -> Tuple[List[RowRecord], Dict[str, int]]:
    if not os.path.exists(xlsx_path):
        raise FileNotFoundError(f"Input spreadsheet not found: {xlsx_path}")

    wb = load_workbook(filename=xlsx_path, data_only=True)
    if sheet_name not in wb.sheetnames:
        raise ValueError(f"Sheet '{sheet_name}' not found in {xlsx_path}. Found: {wb.sheetnames}")

    ws = wb[sheet_name]

    # Read header row (row 1)
    header_cells = [normalize_cell(c.value) for c in ws[1]]
    header_map: Dict[str, int] = {}
    for idx, name in enumerate(header_cells, start=1):
        if name:
            header_map[name] = idx

    missing = [h for h in REQUIRED_HEADERS if h not in header_map]
    if missing:
        raise ValueError(
            "Missing required header(s) in row 1: "
            + ", ".join(missing)
            + f"\nFound headers: {header_cells}"
        )

    records: List[RowRecord] = []

    # Iterate rows starting from row 2
    max_row = ws.max_row
    for r in range(2, max_row + 1):
        hostname = normalize_cell(ws.cell(row=r, column=header_map["Hostname"]).value)
        ip_raw = normalize_cell(ws.cell(row=r, column=header_map["IP_Address"]).value)
        username = normalize_cell(ws.cell(row=r, column=header_map["Username"]).value)
        password = normalize_cell(ws.cell(row=r, column=header_map["Password"]).value)

        # Ignore fully blank rows
        if not (hostname or ip_raw or username or password):
            continue

        # Required fields (hostname can be blank since you said don’t rely on it)
        if not ip_raw:
            raise ValueError(f"Row {r}: IP_Address is empty (row not blank).")
        if not username:
            raise ValueError(f"Row {r}: Username is empty for IP {ip_raw}.")
        if not password:
            raise ValueError(f"Row {r}: Password is empty for IP {ip_raw}.")

        ip_norm = validate_ip(ip_raw, r)

        records.append(
            RowRecord(
                row_num=r,
                hostname=hostname,
                ip=ip_norm,
                username=username,
                password=password,
            )
        )

    if not records:
        raise ValueError("No usable rows found in spreadsheet (after ignoring blank rows).")

    return records, header_map


def fail_on_duplicate_ips(records: List[RowRecord]) -> None:
    seen: Dict[str, List[int]] = {}
    for rec in records:
        seen.setdefault(rec.ip, []).append(rec.row_num)

    dups = {ip: rows for ip, rows in seen.items() if len(rows) > 1}
    if dups:
        lines = ["Duplicate IP_Address entries detected. Refusing to write outputs:"]
        for ip, rows in sorted(dups.items(), key=lambda x: x[0]):
            lines.append(f"  - {ip} appears in rows: {', '.join(map(str, rows))}")
        raise ValueError("\n".join(lines))


def make_ansible_host_label(ip: str) -> str:
    # Deterministic label, no reliance on hostname being present.
    # Example: bmc_172_31_47_226
    return "bmc_" + ip.replace(".", "_").replace(":", "_")


def render_hosts_ini(records: List[RowRecord]) -> str:
    # Sort by IP for stable diffs
    recs = sorted(records, key=lambda r: tuple(int(x) for x in r.ip.split(".")) if "." in r.ip else (r.ip,))

    lines: List[str] = []
    lines.append("[bmc]")
    for rec in recs:
        label = make_ansible_host_label(rec.ip)
        # host vars
        # NOTE: passwords are written in plain text by explicit requirement
        lines.append(
            f"{label} ansible_host={rec.ip} bmc_user={rec.username} bmc_pass={rec.password}"
        )
    lines.append("")
    return "\n".join(lines)


def render_creds_json(records: List[RowRecord], default_user: str, default_pass: str) -> dict:
    hosts_obj: Dict[str, dict] = {}
    for rec in records:
        hosts_obj[rec.ip] = {"user": rec.username, "pass": rec.password}

    return {
        "default": {"user": default_user, "pass": default_pass},
        "hosts": hosts_obj,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate inventory/hosts.ini and creds.json from BaremetalProvisioning.xlsx")
    ap.add_argument("--xlsx", default="inputs/BaremetalProvisioning.xlsx", help="Path to BaremetalProvisioning.xlsx")
    ap.add_argument("--sheet", default="Sheet1", help="Worksheet name (default: Sheet1)")
    ap.add_argument("--hosts-ini-out", default="inventory/hosts.ini", help="Output path for hosts.ini")
    ap.add_argument("--creds-json-out", default="creds.json", help="Output path for creds.json")
    ap.add_argument("--default-user", default="ADMIN", help="Default creds.json user (fallback)")
    ap.add_argument("--default-pass", default="CHANGEME", help="Default creds.json pass (fallback)")
    args = ap.parse_args()

    try:
        records, _ = read_sheet_rows(args.xlsx, args.sheet)
        fail_on_duplicate_ips(records)

        hosts_ini_text = render_hosts_ini(records)
        creds_obj = render_creds_json(records, args.default_user, args.default_pass)

        # Write atomically; only after ALL validation passes
        atomic_write_text(args.hosts_ini_out, hosts_ini_text)
        atomic_write_json(args.creds_json_out, creds_obj)

        print("OK: Generated:")
        print(f"  - {args.hosts_ini_out}")
        print(f"  - {args.creds_json_out}")
        print(f"From: {args.xlsx} ({args.sheet})")
        return 0

    except Exception as ex:
        eprint(f"ERROR: {ex}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
