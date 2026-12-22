#!/usr/bin/env python3
"""
Generate:
  - inventory/hosts.ini   (Ansible inventory, grouped by BMC generation)
  - creds.json            (for Python tooling — bmc_gateway.py, etc.)

Source of truth:
  - inputs/BaremetalProvisioning.xlsx
    - Sheet1
    - Row 1 header:
        Hostname, OS IP, OS Username, OS Password,
        BMC IP_Address, BMC Username, BMC Password,
        BMC MAC address, Generation, GPU
    - Required columns: BMC IP_Address, BMC Username, BMC Password, Generation
    - Optional columns: Hostname, OS IP, OS Username, OS Password,
      BMC MAC address, GPU (captured but not currently used downstream)
    - Ignore blank rows

Hard rules:
  - Duplicate BMC IPs => FAIL, do NOT write outputs.

Inventory grouping:
  - Hosts are grouped by Generation into separate Ansible groups, e.g.
    [bmc_x12], [bmc_x11], [bmc_gb300] — so generation-specific playbooks
    (different Redfish paths/field names per firmware family) can target
    only their own hosts.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import re
import sys
import tempfile
from dataclasses import dataclass, field
from typing import Dict, List, Tuple

from openpyxl import load_workbook


REQUIRED_HEADERS = ["BMC IP_Address", "BMC Username", "BMC Password", "Generation"]
OPTIONAL_HEADERS = ["Hostname", "OS IP", "OS Username", "OS Password", "BMC MAC address", "GPU"]


@dataclass(frozen=True)
class RowRecord:
    row_num: int
    hostname: str
    bmc_ip: str
    bmc_user: str
    bmc_pass: str
    generation: str
    os_ip: str = ""
    os_user: str = ""
    os_pass: str = ""
    bmc_mac: str = ""
    gpu: str = ""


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


def validate_ip(ip_str: str, row_num: int, field_label: str) -> str:
    try:
        ip_obj = ipaddress.ip_address(ip_str)
        return str(ip_obj)
    except ValueError:
        raise ValueError(f"Row {row_num}: Invalid {field_label} '{ip_str}'")


def normalize_generation(gen: str) -> str:
    # "X12" -> "x12", "GB300" -> "gb300", strip anything not alnum
    slug = re.sub(r"[^a-zA-Z0-9]+", "", gen).lower()
    return slug


def read_sheet_rows(xlsx_path: str, sheet_name: str = "Sheet1") -> Tuple[List[RowRecord], Dict[str, int]]:
    if not os.path.exists(xlsx_path):
        raise FileNotFoundError(f"Input spreadsheet not found: {xlsx_path}")

    wb = load_workbook(filename=xlsx_path, data_only=True)
    if sheet_name not in wb.sheetnames:
        raise ValueError(f"Sheet '{sheet_name}' not found in {xlsx_path}. Found: {wb.sheetnames}")

    ws = wb[sheet_name]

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

    def get(r: int, col_name: str) -> str:
        if col_name not in header_map:
            return ""
        return normalize_cell(ws.cell(row=r, column=header_map[col_name]).value)

    records: List[RowRecord] = []

    max_row = ws.max_row
    for r in range(2, max_row + 1):
        hostname = get(r, "Hostname")
        os_ip = get(r, "OS IP")
        os_user = get(r, "OS Username")
        os_pass = get(r, "OS Password")
        bmc_ip_raw = get(r, "BMC IP_Address")
        bmc_user = get(r, "BMC Username")
        bmc_pass = get(r, "BMC Password")
        bmc_mac = get(r, "BMC MAC address")
        generation_raw = get(r, "Generation")
        gpu = get(r, "GPU")

        # Ignore fully blank rows
        if not any([hostname, os_ip, bmc_ip_raw, bmc_user, bmc_pass, generation_raw]):
            continue

        if not bmc_ip_raw:
            raise ValueError(f"Row {r}: BMC IP_Address is empty (row not blank).")
        if not bmc_user:
            raise ValueError(f"Row {r}: BMC Username is empty for IP {bmc_ip_raw}.")
        if not bmc_pass:
            raise ValueError(f"Row {r}: BMC Password is empty for IP {bmc_ip_raw}.")
        if not generation_raw:
            raise ValueError(f"Row {r}: Generation is empty for IP {bmc_ip_raw}.")

        bmc_ip_norm = validate_ip(bmc_ip_raw, r, "BMC IP_Address")
        os_ip_norm = validate_ip(os_ip, r, "OS IP") if os_ip else ""
        generation = normalize_generation(generation_raw)

        records.append(
            RowRecord(
                row_num=r,
                hostname=hostname,
                bmc_ip=bmc_ip_norm,
                bmc_user=bmc_user,
                bmc_pass=bmc_pass,
                generation=generation,
                os_ip=os_ip_norm,
                os_user=os_user,
                os_pass=os_pass,
                bmc_mac=bmc_mac,
                gpu=gpu,
            )
        )

    if not records:
        raise ValueError("No usable rows found in spreadsheet (after ignoring blank rows).")

    return records, header_map


def fail_on_duplicate_ips(records: List[RowRecord]) -> None:
    seen: Dict[str, List[int]] = {}
    for rec in records:
        seen.setdefault(rec.bmc_ip, []).append(rec.row_num)

    dups = {ip: rows for ip, rows in seen.items() if len(rows) > 1}
    if dups:
        lines = ["Duplicate BMC IP_Address entries detected. Refusing to write outputs:"]
        for ip, rows in sorted(dups.items(), key=lambda x: x[0]):
            lines.append(f"  - {ip} appears in rows: {', '.join(map(str, rows))}")
        raise ValueError("\n".join(lines))


def make_ansible_host_label(ip: str) -> str:
    return "bmc_" + ip.replace(".", "_").replace(":", "_")


def render_hosts_ini(records: List[RowRecord]) -> str:
    # Group records by generation
    by_gen: Dict[str, List[RowRecord]] = {}
    for rec in records:
        by_gen.setdefault(rec.generation, []).append(rec)

    lines: List[str] = []
    for gen in sorted(by_gen.keys()):
        recs = sorted(
            by_gen[gen],
            key=lambda r: tuple(int(x) for x in r.bmc_ip.split(".")) if "." in r.bmc_ip else (r.bmc_ip,),
        )
        lines.append(f"[bmc_{gen}]")
        for rec in recs:
            label = make_ansible_host_label(rec.bmc_ip)
            lines.append(
                f"{label} ansible_host={rec.bmc_ip} bmc_user={rec.bmc_user} bmc_pass={rec.bmc_pass}"
            )
        lines.append("")

    return "\n".join(lines)


def render_creds_json(records: List[RowRecord], default_user: str, default_pass: str) -> dict:
    hosts_obj: Dict[str, dict] = {}
    for rec in records:
        hosts_obj[rec.bmc_ip] = {"user": rec.bmc_user, "pass": rec.bmc_pass}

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

        atomic_write_text(args.hosts_ini_out, hosts_ini_text)
        atomic_write_json(args.creds_json_out, creds_obj)

        gens = sorted(set(r.generation for r in records))
        print("OK: Generated:")
        print(f"  - {args.hosts_ini_out}  (groups: {', '.join('bmc_' + g for g in gens)})")
        print(f"  - {args.creds_json_out}")
        print(f"From: {args.xlsx} ({args.sheet})")
        return 0

    except Exception as ex:
        eprint(f"ERROR: {ex}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
