from __future__ import annotations

import re
import random
from pathlib import Path
from datetime import date, datetime, time, timedelta
from openpyxl import load_workbook
from openpyxl.styles import PatternFill

# Display format for date/time cells written by this script.
# Excel renders this as e.g. "1/30/2026 10:00:00 AM".
DATETIME_DISPLAY_FORMAT = "m/d/yyyy h:mm:ss AM/PM"
# Default time used when a cell needs a fixed time-of-day fallback.
DEFAULT_TIME_OF_DAY = time(10, 0, 0)

# Random time slots used for Part Delivered Date/Time (1st/2nd/3rd).
# 14 possible times from 9:40 AM to 11:50 AM in 10-minute increments,
# inclusive on both ends. Each delivery on a row gets an independently
# sampled slot, which makes the populated data look more realistic than
# everyone having the same flat 10:00 AM stamp.
DELIVERED_TIME_SLOTS = [
    time(9, 40), time(9, 50),
    time(10, 0), time(10, 10), time(10, 20), time(10, 30),
    time(10, 40), time(10, 50),
    time(11, 0), time(11, 10), time(11, 20), time(11, 30),
    time(11, 40), time(11, 50),
]


def random_delivered_time() -> time:
    """Return a random time-of-day from DELIVERED_TIME_SLOTS."""
    return random.choice(DELIVERED_TIME_SLOTS)


def coerce_to_datetime_with_time(value, time_of_day: time):
    """Convert a value to a datetime stamped at the given time-of-day.
    Accepts datetime, date, or a string parse_date_safe can recognize.
    Returns None if the value is empty or unparseable.
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        return datetime.combine(value.date(), time_of_day)
    if isinstance(value, date):
        return datetime.combine(value, time_of_day)
    parsed = parse_date_safe(value)
    if parsed is None:
        return None
    return datetime.combine(parsed.date(), time_of_day)


def write_delivered_datetime_cell(cell, value):
    """Write a Part Delivered Date/Time cell using a randomly chosen time
    from DELIVERED_TIME_SLOTS. Returns True if a datetime was written, False
    otherwise.
    """
    dt = coerce_to_datetime_with_time(value, random_delivered_time())
    if dt is None:
        return False
    cell.value = dt
    cell.number_format = DATETIME_DISPLAY_FORMAT
    return True


def coerce_to_datetime_at_default_time(value):
    """Convert a value into a datetime stamped at the default time of day (10:00 AM).

    Accepts datetime, date, or a string that parse_date_safe can recognize.
    Returns None if the value is empty or unparseable.
    """
    if value is None:
        return None

    if isinstance(value, datetime):
        return datetime.combine(value.date(), DEFAULT_TIME_OF_DAY)

    if isinstance(value, date):
        return datetime.combine(value, DEFAULT_TIME_OF_DAY)

    parsed = parse_date_safe(value)
    if parsed is None:
        return None
    return datetime.combine(parsed.date(), DEFAULT_TIME_OF_DAY)


def write_datetime_cell(cell, value):
    """Write a datetime to a cell with the standard display format applied.

    `value` may be a datetime/date or anything parse_date_safe accepts.
    Returns True if a datetime was written, False otherwise.
    """
    dt = coerce_to_datetime_at_default_time(value)
    if dt is None:
        return False
    cell.value = dt
    cell.number_format = DATETIME_DISPLAY_FORMAT
    return True


def write_date_only_cell(cell, value):
    """Write a date-only value to a cell with the m/d/yyyy display format
    applied (no time portion shown). Internally we still store a datetime so
    Excel can sort and filter as a date; the format strips the time.
    Returns True if a date was written, False otherwise.
    """
    dt = coerce_to_datetime_at_default_time(value)
    if dt is None:
        return False
    cell.value = dt
    cell.number_format = "m/d/yyyy"
    return True


OWNER_FILE_PREFIX = "tickets_for_"
OWNER_FILE_SHEET = "master"
ALLOWED_OWNERS = ["Minh", "Bruce", "Sergio", "Ahmad", "Charles"]

BILLING_FILE = "billing.xlsx"
ONSITE_INVENTORY_FILE = "onsite_inventory.xlsx"
CROSSHIP_FILE = "crosship.xlsx"
EPM_TEMPLATE_FILE = "EPM_Template.xlsx"

SOURCE_SHEET = "data"
SOURCE_HEADER_ROW = 3

# EPM_Template: header row 1, sheet "data". Used as a fallback for tickets
# whose Onsite Start/Finish are still XXXXXXX after the main pipeline runs.
EPM_SHEET = "data"
EPM_HEADER_ROW = 1
EPM_TICKET_HEADER = "Ticket ID"
EPM_ASSIGNED_DATE_HEADER = "Assigned Date"

# Hard-coded times for the EPM-fallback Onsite Start/Finish populations.
EPM_ONSITE_START_TIME = time(9, 30, 0)
EPM_ONSITE_FINISH_TIME = time(10, 30, 0)

# Owner-file fields touched by the EPM fallback.
OWNER_DEFECTIVE_PART_NUMBER_HEADER = "Defective_Part_Number"
OWNER_ONSITE_START_DATETIME_HEADER = "Onsite Start Date/Time"
OWNER_ONSITE_FINISH_DATETIME_HEADER = "Onsite Finish Date/Time"
NO_HARDWARE_REPLACEMENT = "No Hardware Replacement"

PLACEHOLDER = "XXXXXXX"
YELLOW_HIGHLIGHT = PatternFill(start_color="FFFF00", end_color="FFFF00", fill_type="solid")
# Red highlight for date-ordering violations flagged by validate_date_ordering.
RED_HIGHLIGHT = PatternFill(start_color="FF6B6B", end_color="FF6B6B", fill_type="solid")

PART_COLUMNS_TO_HIGHLIGHT = [
    "1st Faulty Part Number",
    "2nd Faulty Part Number",
    "3rd Faulty Part Number",
    "1st Replacement Part Number",
    "2nd Replacement Part Number",
    "3rd Replacement Part Number",
]

FAULTY_PART_COLUMNS = [
    ("1st Faulty Part Number", "1st RMA Total Quantity"),
    ("2nd Faulty Part Number", "2nd RMA Total Quantity"),
    ("3rd Faulty Part Number", "3rd RMA Total Quantity"),
]

RMA_GROUPS = ["1st", "2nd", "3rd"]

BILLING_DEFECTIVE_SERIAL_HEADER = "Defective Part Serial Number"
BILLING_OMS_HEADER = "OMS (UPS only)"
BILLING_DELIVERED_HEADER = "Date brought to Intel DC"

ONSITE_DEFECTIVE_SERIAL_HEADER = "Defective SN"
ONSITE_OMS_HEADER = "OMS (UPS only)"

CROSSHIP_DEFECTIVE_SERIAL_HEADER = "Defective Part Serial Number"
CROSSHIP_RMA_NUMBER_HEADER = "RMA Order Number"
CROSSHIP_RETURN_DATE_HEADER = "Date (Return to B31)"
CROSSHIP_PICKUP_DATE_HEADER = "RMA Pick up Date"


def get_script_dir() -> Path:
    try:
        return Path(__file__).resolve().parent
    except NameError:
        return Path.cwd()


def normalize_text(value: object) -> str:
    if value is None:
        return ""
    return str(value).strip()


def normalize_header(value: object) -> str:
    return " ".join(normalize_text(value).split())


def normalize_key(value: object) -> str:
    return normalize_text(value).casefold()


def safe_filename_owner(owner: str) -> str:
    return owner.strip().lower().replace(" ", "_")


def build_header_map(ws, header_row: int) -> dict[str, int]:
    header_map = {}
    for col_idx in range(1, ws.max_column + 1):
        header = normalize_header(ws.cell(row=header_row, column=col_idx).value)
        if header:
            header_map[header] = col_idx
    return header_map


def starts_with_memory_part(value: object) -> bool:
    """Return True for part-number prefixes that should be yellow-highlighted
    for extra human review. Matches MTA, MTC, VN, 18, and ST.
    The broader MEM prefix is intentionally NOT included; HDD/HDS are NOT
    included (ST is the only HDD-style entry yellowed, because it's
    typically a Seagate serial-number mistype that needs staff correction).
    """
    text = normalize_text(value).upper()
    return (
        text.startswith("MTA")
        or text.startswith("MTC")
        or text.startswith("VN")
        or text.startswith("18")
        or text.startswith("ST")
    )


def calculate_total_quantity(value: object) -> int | None:
    text = normalize_text(value)
    if not text:
        return None

    separator_count = text.count("/") + text.count("\\") + text.count(",")
    return separator_count + 1


def get_first_serial(value: object) -> str:
    text = normalize_text(value)
    if not text:
        return ""

    for delimiter in ["/", "\\", ",", ";", "|", "\n", "\r", "\t"]:
        text = text.replace(delimiter, " ")

    parts = [part.strip() for part in text.split() if part.strip()]
    return parts[0] if parts else ""


def parse_date_safe(value: object):
    if value is None:
        return None

    if isinstance(value, datetime):
        return value

    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time())

    text = normalize_text(value)
    if not text or text == PLACEHOLDER:
        return None

    for fmt in [
        "%m/%d/%Y",
        "%m/%d/%Y %H:%M:%S",
        "%m/%d/%Y %I:%M:%S %p",
        "%Y-%m-%d",
        "%Y-%m-%d %H:%M:%S",
    ]:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            pass

    return None


def prompt_for_owner() -> str:
    print("Who is the Owner?")
    for idx, owner in enumerate(ALLOWED_OWNERS, start=1):
        print(f"  {idx}. {owner}")

    while True:
        raw = input("Enter owner name or number: ").strip()

        if raw.isdigit():
            number = int(raw)
            if 1 <= number <= len(ALLOWED_OWNERS):
                return ALLOWED_OWNERS[number - 1]

        for owner in ALLOWED_OWNERS:
            if normalize_key(raw) == normalize_key(owner):
                return owner

        print("Invalid choice. Please choose one of: " + ", ".join(ALLOWED_OWNERS))


def load_required_workbook(path: Path):
    if not path.exists():
        print(f"ERROR: Could not find required file: {path.name}")
        print(f"Expected location: {path}")
        return None
    return load_workbook(path)


def get_sheet(wb, file_name: str, sheet_name: str):
    if sheet_name not in wb.sheetnames:
        print(f"ERROR: Could not find sheet '{sheet_name}' in {file_name}")
        print("Available sheets:")
        for name in wb.sheetnames:
            print(f"  - {name}")
        return None
    return wb[sheet_name]


def require_headers(file_name: str, headers: dict[str, int], required_headers: list[str]) -> bool:
    missing = [header for header in required_headers if header not in headers]
    if missing:
        print(f"ERROR: Missing required headers in {file_name}:")
        for header in missing:
            print(f"  - {header}")
        return False
    return True


def find_first_match_value(ws, headers: dict[str, int], key_header: str, key_value: str, result_header: str, start_row: int):
    key_col = headers[key_header]
    result_col = headers[result_header]
    wanted_key = normalize_key(key_value)

    if not wanted_key:
        return ""

    for row_idx in range(start_row, ws.max_row + 1):
        cell_value = ws.cell(row=row_idx, column=key_col).value
        row_key = normalize_key(cell_value)
        if row_key == wanted_key:
            return ws.cell(row=row_idx, column=result_col).value
        # Multi-serial cells: a source cell may hold several serials joined by
        # /, comma, semicolon, or pipe. Treat each token as a discrete match
        # candidate (and also try the version with any "(...)" annotation
        # stripped, e.g. "WDF20AS000056(DOA)").
        if isinstance(cell_value, str) and any(sep in cell_value for sep in ("/", ",", ";", "|", "\\")):
            for token in _split_serial_tokens(cell_value):
                if normalize_key(token) == wanted_key:
                    return ws.cell(row=row_idx, column=result_col).value

    return ""


_SERIAL_LABEL_PATTERN = re.compile(
    r"""
    (?<![A-Za-z0-9])   # not preceded by alphanumeric
    s                  # 'S' or 's'
    /?                 # optional '/'
    n                  # 'N' or 'n'
    (?![A-Za-z])       # NOT followed by another letter (so 'SNK' won't match)
    \s*                # optional whitespace
    [-:.]?             # optional separator
    \s*                # optional whitespace
    """,
    re.IGNORECASE | re.VERBOSE,
)


def _looks_like_serial(token: str) -> bool:
    """Real serials are alphanumeric and at least 6 chars."""
    if len(token) < 6:
        return False
    return token.isalnum()


def _split_serial_tokens(value: str) -> list[str]:
    """Split a multi-serial cell into individual serial tokens. Strips known
    'S/N' / 'SN' annotation labels first (so 'S/N-02101921' yields the single
    token '02101921'). Returns both the raw token and any annotation-stripped
    version (e.g. removes '(DOA)') so exact-token equality can match either
    form. Tokens that don't look like real serial numbers are dropped.
    """
    text = _SERIAL_LABEL_PATTERN.sub(" ", value) if value else value
    for delimiter in ["/", ",", ";", "|", "\\", "\n", "\r", "\t"]:
        text = text.replace(delimiter, " ")
    raw_tokens = [
        piece.strip()
        for piece in text.split()
        if piece.strip() and _looks_like_serial(piece.strip())
    ]
    tokens: list[str] = []
    seen: set[str] = set()
    for raw in raw_tokens:
        candidates = [raw]
        if "(" in raw and ")" in raw:
            stripped = re.sub(r"\([^)]*\)", "", raw).strip()
            if stripped:
                candidates.append(stripped)
        for c in candidates:
            if c and c not in seen:
                seen.add(c)
                tokens.append(c)
    return tokens


def process_ups_shipments(ws, owner_headers, billing_ws, billing_headers, onsite_ws, onsite_headers) -> tuple[int, int, int]:
    rma_numbers_set = 0
    ups_orders_set = 0
    delivered_dates_set = 0

    for row_idx in range(2, ws.max_row + 1):
        for prefix in RMA_GROUPS:
            rma_type_col = owner_headers.get(f"{prefix} RMA Type")
            faulty_serial_col = owner_headers.get(f"{prefix} Faulty Part Serial Number")

            if rma_type_col is None or faulty_serial_col is None:
                continue

            rma_type = normalize_text(ws.cell(row=row_idx, column=rma_type_col).value)
            if rma_type != "UPS Shipment":
                continue

            first_serial = get_first_serial(ws.cell(row=row_idx, column=faulty_serial_col).value)

            rma_number_col = owner_headers.get(f"{prefix} RMA Number")
            ups_order_col = owner_headers.get(f"{prefix} UPS Order")
            rma_return_col = owner_headers.get(f"{prefix} RMA return Date")
            rma_closed_col = owner_headers.get(f"{prefix} RMA Closed Date")
            delivered_col = owner_headers.get(f"{prefix} Part Delivered Date/Time")

            if rma_number_col is not None:
                ws.cell(row=row_idx, column=rma_number_col).value = "N/A"
                rma_numbers_set += 1

            if ups_order_col is not None:
                ups_order = find_first_match_value(
                    billing_ws,
                    billing_headers,
                    BILLING_DEFECTIVE_SERIAL_HEADER,
                    first_serial,
                    BILLING_OMS_HEADER,
                    SOURCE_HEADER_ROW + 1,
                )

                if normalize_text(ups_order) == "":
                    ups_order = find_first_match_value(
                        onsite_ws,
                        onsite_headers,
                        ONSITE_DEFECTIVE_SERIAL_HEADER,
                        first_serial,
                        ONSITE_OMS_HEADER,
                        2,
                    )

                if normalize_text(ups_order) != "":
                    ws.cell(row=row_idx, column=ups_order_col).value = ups_order
                    ups_orders_set += 1

            if rma_return_col is not None:
                ws.cell(row=row_idx, column=rma_return_col).value = None

            if rma_closed_col is not None:
                ws.cell(row=row_idx, column=rma_closed_col).value = None

            if delivered_col is not None:
                delivered_date = find_first_match_value(
                    billing_ws,
                    billing_headers,
                    BILLING_DEFECTIVE_SERIAL_HEADER,
                    first_serial,
                    BILLING_DELIVERED_HEADER,
                    SOURCE_HEADER_ROW + 1,
                )

                cell = ws.cell(row=row_idx, column=delivered_col)
                if write_delivered_datetime_cell(cell, delivered_date):
                    delivered_dates_set += 1

    return rma_numbers_set, ups_orders_set, delivered_dates_set


def process_crosship(ws, owner_headers, crosship_ws, crosship_headers) -> tuple[int, int, int, int, int]:
    rma_numbers_populated = 0
    return_dates_populated = 0
    delivered_dates_populated = 0
    closed_dates_populated = 0
    highlighted_cells = 0

    for row_idx in range(2, ws.max_row + 1):
        for prefix in RMA_GROUPS:
            rma_type_col = owner_headers.get(f"{prefix} RMA Type")
            faulty_serial_col = owner_headers.get(f"{prefix} Faulty Part Serial Number")

            if rma_type_col is None or faulty_serial_col is None:
                continue

            rma_type = normalize_text(ws.cell(row=row_idx, column=rma_type_col).value)
            if rma_type != "Cross Shipment (standard)":
                continue

            first_serial = get_first_serial(ws.cell(row=row_idx, column=faulty_serial_col).value)

            rma_number_col = owner_headers.get(f"{prefix} RMA Number")
            ups_order_col = owner_headers.get(f"{prefix} UPS Order")
            return_col = owner_headers.get(f"{prefix} RMA return Date")
            delivered_col = owner_headers.get(f"{prefix} Part Delivered Date/Time")
            closed_col = owner_headers.get(f"{prefix} RMA Closed Date")

            if rma_number_col is not None:
                rma_number = find_first_match_value(
                    crosship_ws,
                    crosship_headers,
                    CROSSHIP_DEFECTIVE_SERIAL_HEADER,
                    first_serial,
                    CROSSHIP_RMA_NUMBER_HEADER,
                    SOURCE_HEADER_ROW + 1,
                )

                cell = ws.cell(row=row_idx, column=rma_number_col)
                if normalize_text(rma_number) == "":
                    cell.value = PLACEHOLDER
                    cell.fill = YELLOW_HIGHLIGHT
                    highlighted_cells += 1
                else:
                    cell.value = rma_number
                    rma_numbers_populated += 1

            if ups_order_col is not None:
                ws.cell(row=row_idx, column=ups_order_col).value = "N/A"

            # HDDs/HDSs/STs are never returned. For these groups, RMA return
            # Date must remain empty (not even XXXXXXX), and RMA Closed Date
            # is based on Part Delivered Date/Time + 7 days instead of the
            # usual Return Date + 7 days. ST is treated like HDD here even
            # though it's flagged as a likely mistype on Defective_Part_Number
            # — same physical part, just labeled differently.
            faulty_part_col = owner_headers.get(f"{prefix} Faulty Part Number")
            faulty_part_value = (
                ws.cell(row=row_idx, column=faulty_part_col).value
                if faulty_part_col is not None
                else None
            )
            faulty_part_upper = normalize_text(faulty_part_value).upper()
            is_hdd_group = (
                faulty_part_upper.startswith("HDD")
                or faulty_part_upper.startswith("HDS")
                or faulty_part_upper.startswith("ST")
            )

            parsed_return_date = None

            if return_col is not None:
                cell = ws.cell(row=row_idx, column=return_col)
                if is_hdd_group:
                    # HDD/HDS: leave empty, no value, no fill, no XXXXXXX.
                    cell.value = None
                    cell.fill = PatternFill(fill_type=None)
                else:
                    return_date = find_first_match_value(
                        crosship_ws,
                        crosship_headers,
                        CROSSHIP_DEFECTIVE_SERIAL_HEADER,
                        first_serial,
                        CROSSHIP_RETURN_DATE_HEADER,
                        SOURCE_HEADER_ROW + 1,
                    )

                    parsed_return_date = coerce_to_datetime_at_default_time(return_date)
                    if parsed_return_date is not None:
                        cell.value = parsed_return_date
                        cell.number_format = "m/d/yyyy"
                        return_dates_populated += 1
                    else:
                        cell.value = PLACEHOLDER
                        cell.fill = YELLOW_HIGHLIGHT
                        highlighted_cells += 1

            delivered_date = ""
            parsed_delivered_date = None

            if delivered_col is not None:
                delivered_date = find_first_match_value(
                    crosship_ws,
                    crosship_headers,
                    CROSSHIP_DEFECTIVE_SERIAL_HEADER,
                    first_serial,
                    CROSSHIP_PICKUP_DATE_HEADER,
                    SOURCE_HEADER_ROW + 1,
                )

                cell = ws.cell(row=row_idx, column=delivered_col)
                if write_delivered_datetime_cell(cell, delivered_date):
                    delivered_dates_populated += 1
                    # Re-read the cell value so we have a parsed datetime
                    # available downstream (e.g. for the HDD Closed Date
                    # calculation). The cell now holds a real datetime.
                    parsed_delivered_date = cell.value
                else:
                    cell.value = PLACEHOLDER
                    cell.fill = YELLOW_HIGHLIGHT
                    highlighted_cells += 1

            if closed_col is not None:
                cell = ws.cell(row=row_idx, column=closed_col)

                if is_hdd_group:
                    # HDD/HDS: Closed Date = Part Delivered + 7 days.
                    if parsed_delivered_date is None:
                        cell.value = None
                        cell.fill = PatternFill(fill_type=None)
                    else:
                        closed_date = parsed_delivered_date + timedelta(days=7)
                        cell.value = f"{closed_date.month}/{closed_date.day}/{closed_date.year}"
                        closed_dates_populated += 1
                else:
                    if parsed_return_date is None:
                        # No return date — leave the closed date cell empty.
                        cell.value = None
                        cell.fill = PatternFill(fill_type=None)
                    else:
                        closed_date = parsed_return_date + timedelta(days=7)
                        cell.value = f"{closed_date.month}/{closed_date.day}/{closed_date.year}"
                        closed_dates_populated += 1

    return (
        rma_numbers_populated,
        return_dates_populated,
        delivered_dates_populated,
        closed_dates_populated,
        highlighted_cells,
    )


def apply_epm_fallback(ws, owner_headers, epm_ws, epm_headers) -> int:
    """For each row where BOTH Onsite Start Date/Time AND Onsite Finish
    Date/Time are still PLACEHOLDER (XXXXXXX), look up the ticket in the EPM
    template. If found and EPM's Assigned Date is non-empty, populate:
        Onsite Start Date/Time  = <Assigned Date> 9:30:00 AM
        Onsite Finish Date/Time = <Assigned Date> 10:30:00 AM
    using m/d/yyyy h:mm:ss AM/PM display format. Times are hard-coded.

    If the ticket is not found in EPM, or EPM's Assigned Date is empty,
    leave the cells untouched (XXXXXXX stays in place).

    Returns the number of rows that received populated values.
    """
    ticket_col = owner_headers.get("Ticket Mask ID")
    start_col = owner_headers.get(OWNER_ONSITE_START_DATETIME_HEADER)
    finish_col = owner_headers.get(OWNER_ONSITE_FINISH_DATETIME_HEADER)

    if None in (ticket_col, start_col, finish_col):
        return 0

    epm_ticket_col = epm_headers.get(EPM_TICKET_HEADER)
    epm_assigned_col = epm_headers.get(EPM_ASSIGNED_DATE_HEADER)
    if epm_ticket_col is None or epm_assigned_col is None:
        return 0

    # Build EPM lookup: ticket key -> Assigned Date (raw value).
    # First match wins, in case a ticket appears more than once.
    epm_lookup: dict[str, object] = {}
    for r in range(EPM_HEADER_ROW + 1, epm_ws.max_row + 1):
        key = normalize_key(epm_ws.cell(row=r, column=epm_ticket_col).value)
        if not key or key in epm_lookup:
            continue
        epm_lookup[key] = epm_ws.cell(row=r, column=epm_assigned_col).value

    rows_populated = 0
    for row_idx in range(2, ws.max_row + 1):
        start_cell = ws.cell(row=row_idx, column=start_col)
        finish_cell = ws.cell(row=row_idx, column=finish_col)

        if normalize_text(start_cell.value) != PLACEHOLDER:
            continue
        if normalize_text(finish_cell.value) != PLACEHOLDER:
            continue

        ticket_key = normalize_key(ws.cell(row=row_idx, column=ticket_col).value)
        if not ticket_key or ticket_key not in epm_lookup:
            continue

        assigned_date_raw = epm_lookup[ticket_key]
        assigned_dt = coerce_to_datetime_at_default_time(assigned_date_raw)
        if assigned_dt is None:
            # EPM has the ticket but no usable Assigned Date — leave XXXXXXX.
            continue

        start_dt = datetime.combine(assigned_dt.date(), EPM_ONSITE_START_TIME)
        finish_dt = datetime.combine(assigned_dt.date(), EPM_ONSITE_FINISH_TIME)

        start_cell.value = start_dt
        start_cell.number_format = DATETIME_DISPLAY_FORMAT
        # Clear any prior yellow highlight from when XXXXXXX was placed there.
        start_cell.fill = PatternFill(fill_type=None)

        finish_cell.value = finish_dt
        finish_cell.number_format = DATETIME_DISPLAY_FORMAT
        finish_cell.fill = PatternFill(fill_type=None)

        rows_populated += 1

    return rows_populated


def merge_rma_groups(ws, owner_headers) -> int:
    """Merge RMA groups (1st/2nd/3rd) on the same row that share an RMA Number
    or UPS Order. Cascade results so groups stay packed (no gaps).

    Trigger: two groups merge if they share the same non-empty, non-N/A
    RMA Number, OR the same non-empty, non-N/A UPS Order.

    For merged groups:
      - RMA Total Quantity becomes the count of merged entries.
      - Faulty Part Number / Replacement Part Number: collapse to a single
        value if all entries match (case-insensitive); otherwise join with " / ".
      - Faulty Part Serial Number / Replacement Part Serial Number: always
        join with " / " in the original encounter order.
      - Date fields (Part Delivered Date/Time, RMA return Date,
        RMA Closed Date): use the value all entries share. If they differ,
        fall back to the earliest.
      - All other fields (RMA Type, RMA Number, UPS Order, etc.): take from
        the first entry of the merged group.

    Returns the number of merge operations performed (i.e., the number of
    groups that got absorbed into another group).
    """
    # All fields that make up an RMA group, in order. Read these per-prefix
    # to build a dict for each group, then write back the merged result.
    group_field_names = [
        "RMA Type",
        "RMA Number",
        "RMA Total Quantity",
        "UPS Order",
        "Faulty Part Number",
        "Faulty Part Serial Number",
        "Replacement Part Number",
        "Replacement Part Serial Number",
        "RMA/UPS Submit Date",
        "Tracking Number",
        "Part Delivered Date/Time",
        "Return Tracking Number",
        "RMA return Date",
        "RMA Closed Date",
    ]

    # Fields that always join with " / " in original encounter order
    serial_join_fields = {
        "Faulty Part Serial Number",
        "Replacement Part Serial Number",
    }
    # Fields that collapse if identical, else join with " / "
    part_collapse_fields = {
        "Faulty Part Number",
        "Replacement Part Number",
    }
    # Date fields: use shared value, fall back to earliest
    date_fields = {
        "Part Delivered Date/Time",
        "RMA return Date",
        "RMA Closed Date",
    }

    def is_mergeable_value(value) -> bool:
        text = normalize_text(value)
        if not text:
            return False
        if text.casefold() == "n/a":
            return False
        if text == PLACEHOLDER:
            return False
        return True

    def split_existing_serial_string(value) -> list[str]:
        # If a previous merge already joined serials with " / ", split them
        # back into a list. Also handles the unmerged case (single value).
        text = normalize_text(value)
        if not text:
            return []
        return [piece.strip() for piece in text.split("/") if piece.strip()]

    def join_or_collapse_parts(values: list[str]) -> str:
        # Collapse to one value if all (non-empty) entries match case-insensitively;
        # otherwise join with " / " in original order, preserving duplicates only
        # if they came from clearly distinct entries — but here we still join all
        # because each entry represents a separate part.
        non_empty = [v for v in values if normalize_text(v)]
        if not non_empty:
            return ""
        first_key = normalize_key(non_empty[0])
        if all(normalize_key(v) == first_key for v in non_empty):
            return normalize_text(non_empty[0])
        return " / ".join(normalize_text(v) for v in non_empty)

    def join_serials(values: list[str]) -> str:
        # Each entry is itself either a single serial or already a "/"-joined list.
        # Flatten in order, drop empties.
        pieces = []
        for v in values:
            pieces.extend(split_existing_serial_string(v))
        return " / ".join(pieces)

    def pick_date(values: list) -> object:
        # Drop empties. If all parsed dates match (or all are unparseable but
        # textually equal), keep the first. Otherwise, return the earliest
        # parseable date. If nothing parses, return the first non-empty raw value.
        non_empty = [v for v in values if normalize_text(v) != ""]
        if not non_empty:
            return None

        parsed = [(parse_date_safe(v), v) for v in non_empty]
        parseable = [(p, v) for p, v in parsed if p is not None]

        if parseable:
            # Earliest wins on disagreement; if all equal, earliest is just the value.
            parseable.sort(key=lambda item: item[0])
            return parseable[0][1]

        # Fall back to first non-empty raw value if nothing parses.
        return non_empty[0]

    merge_count = 0
    cols_by_group_field = {}
    for prefix in RMA_GROUPS:
        cols_by_group_field[prefix] = {}
        for field_name in group_field_names:
            cols_by_group_field[prefix][field_name] = owner_headers.get(f"{prefix} {field_name}")

    for row_idx in range(2, ws.max_row + 1):
        # Read all 3 groups into dicts of field_name -> value
        groups = []
        for prefix in RMA_GROUPS:
            data = {}
            for field_name in group_field_names:
                col = cols_by_group_field[prefix][field_name]
                data[field_name] = ws.cell(row=row_idx, column=col).value if col else None
            # Skip groups that have no RMA Type — treat them as empty slots.
            if normalize_text(data.get("RMA Type")) == "":
                continue
            groups.append(data)

        if not groups:
            continue

        # Build merge clusters. A cluster is a list of group-dicts that should merge.
        # We walk groups in original 1st->2nd->3rd order; for each group, we look at
        # its mergeable RMA Number and mergeable UPS Order and find the first prior
        # cluster that shares either. If none, start a new cluster.
        clusters: list[list[dict]] = []

        def find_matching_cluster(group):
            rma_number = group.get("RMA Number") if is_mergeable_value(group.get("RMA Number")) else None
            ups_order = group.get("UPS Order") if is_mergeable_value(group.get("UPS Order")) else None
            if rma_number is None and ups_order is None:
                return None
            rma_key = normalize_key(rma_number) if rma_number is not None else None
            ups_key = normalize_key(ups_order) if ups_order is not None else None

            for cluster in clusters:
                for member in cluster:
                    member_rma = member.get("RMA Number") if is_mergeable_value(member.get("RMA Number")) else None
                    member_ups = member.get("UPS Order") if is_mergeable_value(member.get("UPS Order")) else None
                    if rma_key is not None and member_rma is not None and normalize_key(member_rma) == rma_key:
                        return cluster
                    if ups_key is not None and member_ups is not None and normalize_key(member_ups) == ups_key:
                        return cluster
            return None

        for group in groups:
            target = find_matching_cluster(group)
            if target is None:
                clusters.append([group])
            else:
                target.append(group)

        # If every cluster has exactly one member, nothing was merged on this row.
        if all(len(cluster) == 1 for cluster in clusters):
            continue

        # Build merged group-dicts for each cluster.
        merged_groups: list[dict] = []
        for cluster in clusters:
            if len(cluster) == 1:
                merged_groups.append(cluster[0])
                continue

            merge_count += len(cluster) - 1  # each extra member is one merge
            merged: dict = {}

            # Take "first entry" defaults from cluster[0] for fields that aren't
            # special-cased below.
            for field_name in group_field_names:
                merged[field_name] = cluster[0].get(field_name)

            # Recompute special fields.
            merged["RMA Total Quantity"] = len(cluster)

            for field_name in part_collapse_fields:
                values = [member.get(field_name) for member in cluster]
                merged[field_name] = join_or_collapse_parts(values)

            for field_name in serial_join_fields:
                values = [member.get(field_name) for member in cluster]
                merged[field_name] = join_serials(values)

            for field_name in date_fields:
                values = [member.get(field_name) for member in cluster]
                merged[field_name] = pick_date(values)

            merged_groups.append(merged)

        # Write the merged groups back into 1st/2nd/3rd slots in order, blanking
        # any leftover slots so there are no gaps.
        for slot_index, prefix in enumerate(RMA_GROUPS):
            cols = cols_by_group_field[prefix]
            if slot_index < len(merged_groups):
                source = merged_groups[slot_index]
                for field_name in group_field_names:
                    col = cols[field_name]
                    if col is None:
                        continue
                    cell = ws.cell(row=row_idx, column=col)
                    new_value = source.get(field_name)
                    cell.value = new_value
                    # Date fields: keep date display format if the value is a real
                    # datetime/date. RMA return Date displays as date only;
                    # Part Delivered Date/Time and RMA Closed Date keep the
                    # datetime format.
                    if field_name in date_fields and isinstance(new_value, (datetime, date)):
                        if field_name == "RMA return Date":
                            cell.number_format = "m/d/yyyy"
                        else:
                            cell.number_format = "m/d/yyyy h:mm:ss AM/PM"
            else:
                # Blank this slot entirely.
                for field_name in group_field_names:
                    col = cols[field_name]
                    if col is None:
                        continue
                    cell = ws.cell(row=row_idx, column=col)
                    cell.value = None
                    cell.number_format = "General"

    return merge_count


def populate_rma_submit_dates(ws, owner_headers) -> int:
    """For each Cross Shipment (standard) RMA group on each row, derive the
    '<prefix> RMA/UPS Submit Date' from the group's RMA Number.

    RMA Number format: a 2-character prefix (typically 'XD') followed by
    YYMMDD digits, e.g. 'XD260514045':
        position 1-2 : prefix (e.g. 'XD')
        position 3-4 : year last two digits  ('26' -> 2026)
        position 5-6 : month                 ('05')
        position 7-8 : day                   ('14')
        position 9+  : ignored

    Output: a plain 'M/D/YYYY' string written to the Submit Date cell
    (matching the RMA Closed Date storage style). No time.

    The cell is left untouched (empty) when:
      - RMA Type is not 'Cross Shipment (standard)'
      - RMA Number is empty, N/A, or XXXXXXX
      - RMA Number is too short or its digit positions don't parse to a
        valid calendar date

    Returns the number of Submit Date cells populated.
    """
    populated = 0

    for prefix in RMA_GROUPS:
        rma_type_col = owner_headers.get(f"{prefix} RMA Type")
        rma_number_col = owner_headers.get(f"{prefix} RMA Number")
        submit_col = owner_headers.get(f"{prefix} RMA/UPS Submit Date")

        if rma_type_col is None or rma_number_col is None or submit_col is None:
            continue

        for row_idx in range(2, ws.max_row + 1):
            rma_type = normalize_text(ws.cell(row=row_idx, column=rma_type_col).value)
            if rma_type != "Cross Shipment (standard)":
                continue

            rma_number_text = normalize_text(ws.cell(row=row_idx, column=rma_number_col).value)
            if (
                not rma_number_text
                or rma_number_text == PLACEHOLDER
                or rma_number_text.casefold() == "n/a"
                or len(rma_number_text) < 8
            ):
                continue

            year_str = rma_number_text[2:4]
            month_str = rma_number_text[4:6]
            day_str = rma_number_text[6:8]

            if not (year_str.isdigit() and month_str.isdigit() and day_str.isdigit()):
                continue

            year = 2000 + int(year_str)
            month = int(month_str)
            day = int(day_str)

            try:
                submit_dt = date(year, month, day)
            except ValueError:
                # Out-of-range month/day, etc. — leave empty.
                continue

            cell = ws.cell(row=row_idx, column=submit_col)
            cell.value = f"{submit_dt.month}/{submit_dt.day}/{submit_dt.year}"
            populated += 1

    return populated


def validate_date_ordering(ws, owner_headers) -> tuple[int, int, int]:
    """Run a final pass of sanity checks on date orderings. For each row,
    flag the involved cells in red when an ordering rule is unambiguously
    violated. Skip the check for any pair where either side isn't a real,
    parseable date (e.g. blank, None, or PLACEHOLDER) — those cases are
    already surfaced by the yellow XXXXXXX highlights.

    Rules enforced (per row):
      1. Onsite Start Date/Time   <= Onsite Finish Date/Time
      2. Onsite Request Date/Time <= Onsite Start Date/Time
      3. For each RMA group (1st/2nd/3rd):
           Part Delivered Date/Time <= RMA return Date

    Returns (onsite_violations, request_violations, rma_pair_violations).
    """
    def parse(value):
        # Returns a datetime or None. Accepts datetime, date, or strings that
        # parse_date_safe can handle. Anything else (including PLACEHOLDER,
        # "N/A", empty) yields None and the comparison is skipped.
        # Returning a full datetime (not just date) means same-day time
        # inversions like Start 14:00 / Finish 10:00 are still flagged.
        if value is None:
            return None
        if isinstance(value, datetime):
            return value
        if isinstance(value, date):
            return datetime.combine(value, time.min)
        text = normalize_text(value)
        if not text or text == PLACEHOLDER:
            return None
        parsed = parse_date_safe(text)
        if parsed is None:
            return None
        return parsed

    def red_flag(*cells):
        for cell in cells:
            cell.fill = RED_HIGHLIGHT

    onsite_violations = 0
    request_violations = 0
    rma_pair_violations = 0

    request_col = owner_headers.get("Onsite Request Date/Time")
    start_col = owner_headers.get(OWNER_ONSITE_START_DATETIME_HEADER)
    finish_col = owner_headers.get(OWNER_ONSITE_FINISH_DATETIME_HEADER)

    rma_pair_cols = []
    for prefix in RMA_GROUPS:
        delivered_col = owner_headers.get(f"{prefix} Part Delivered Date/Time")
        return_col = owner_headers.get(f"{prefix} RMA return Date")
        if delivered_col is not None and return_col is not None:
            rma_pair_cols.append((prefix, delivered_col, return_col))

    for row_idx in range(2, ws.max_row + 1):
        # Rule 1: Onsite Start <= Onsite Finish
        if start_col is not None and finish_col is not None:
            start_cell = ws.cell(row=row_idx, column=start_col)
            finish_cell = ws.cell(row=row_idx, column=finish_col)
            start_d = parse(start_cell.value)
            finish_d = parse(finish_cell.value)
            if start_d and finish_d and start_d > finish_d:
                red_flag(start_cell, finish_cell)
                onsite_violations += 1

        # Rule 2: Onsite Request <= Onsite Start
        if request_col is not None and start_col is not None:
            request_cell = ws.cell(row=row_idx, column=request_col)
            start_cell = ws.cell(row=row_idx, column=start_col)
            request_d = parse(request_cell.value)
            start_d = parse(start_cell.value)
            if request_d and start_d and request_d > start_d:
                red_flag(request_cell, start_cell)
                request_violations += 1

        # Rule 3: For each RMA group, Part Delivered <= RMA return.
        # Compared at DATE level (ignoring time-of-day), since "RMA return
        # Date" is a date-only concept and Part Delivered's time is randomized
        # to make data look more realistic. A part delivered and returned on
        # the same day is fine, regardless of clock times.
        for prefix, delivered_col, return_col in rma_pair_cols:
            delivered_cell = ws.cell(row=row_idx, column=delivered_col)
            return_cell = ws.cell(row=row_idx, column=return_col)
            delivered_d = parse(delivered_cell.value)
            return_d = parse(return_cell.value)
            if delivered_d and return_d and delivered_d.date() > return_d.date():
                red_flag(delivered_cell, return_cell)
                rma_pair_violations += 1

    return onsite_violations, request_violations, rma_pair_violations


def main() -> None:
    base_dir = get_script_dir()
    selected_owner = prompt_for_owner()
    owner_safe_name = safe_filename_owner(selected_owner)

    input_file = base_dir / f"{OWNER_FILE_PREFIX}{owner_safe_name}.xlsx"
    output_file = base_dir / f"{OWNER_FILE_PREFIX}{owner_safe_name}2.xlsx"

    if not input_file.exists():
        print(f"ERROR: Could not find input file: {input_file.name}")
        print(f"Expected location: {input_file}")
        return

    owner_wb = load_workbook(input_file)

    if OWNER_FILE_SHEET not in owner_wb.sheetnames:
        print(f"ERROR: Could not find sheet '{OWNER_FILE_SHEET}' in {input_file.name}")
        print("Available sheets:")
        for sheet_name in owner_wb.sheetnames:
            print(f"  - {sheet_name}")
        return

    billing_wb = load_required_workbook(base_dir / BILLING_FILE)
    onsite_wb = load_required_workbook(base_dir / ONSITE_INVENTORY_FILE)
    crosship_wb = load_required_workbook(base_dir / CROSSHIP_FILE)
    epm_wb = load_required_workbook(base_dir / EPM_TEMPLATE_FILE)

    if billing_wb is None or onsite_wb is None or crosship_wb is None or epm_wb is None:
        return

    billing_ws = get_sheet(billing_wb, BILLING_FILE, SOURCE_SHEET)
    onsite_ws = get_sheet(onsite_wb, ONSITE_INVENTORY_FILE, SOURCE_SHEET)
    crosship_ws = get_sheet(crosship_wb, CROSSHIP_FILE, SOURCE_SHEET)
    epm_ws = get_sheet(epm_wb, EPM_TEMPLATE_FILE, EPM_SHEET)

    if billing_ws is None or onsite_ws is None or crosship_ws is None or epm_ws is None:
        return

    ws = owner_wb[OWNER_FILE_SHEET]
    owner_headers = build_header_map(ws, 1)
    billing_headers = build_header_map(billing_ws, SOURCE_HEADER_ROW)
    onsite_headers = build_header_map(onsite_ws, 1)
    crosship_headers = build_header_map(crosship_ws, SOURCE_HEADER_ROW)
    epm_headers = build_header_map(epm_ws, EPM_HEADER_ROW)

    required_owner_headers = PART_COLUMNS_TO_HIGHLIGHT[:]

    for faulty_header, quantity_header in FAULTY_PART_COLUMNS:
        required_owner_headers.append(faulty_header)
        required_owner_headers.append(quantity_header)

    for prefix in RMA_GROUPS:
        required_owner_headers.extend([
            f"{prefix} RMA Type",
            f"{prefix} Faulty Part Serial Number",
            f"{prefix} RMA Number",
            f"{prefix} UPS Order",
            f"{prefix} RMA return Date",
            f"{prefix} RMA Closed Date",
            f"{prefix} Part Delivered Date/Time",
        ])

    if not require_headers(input_file.name, owner_headers, required_owner_headers):
        return

    if not require_headers(BILLING_FILE, billing_headers, [
        BILLING_DEFECTIVE_SERIAL_HEADER,
        BILLING_OMS_HEADER,
        BILLING_DELIVERED_HEADER,
    ]):
        return

    if not require_headers(ONSITE_INVENTORY_FILE, onsite_headers, [
        ONSITE_DEFECTIVE_SERIAL_HEADER,
        ONSITE_OMS_HEADER,
    ]):
        return

    if not require_headers(CROSSHIP_FILE, crosship_headers, [
        CROSSHIP_DEFECTIVE_SERIAL_HEADER,
        CROSSHIP_RMA_NUMBER_HEADER,
        CROSSHIP_RETURN_DATE_HEADER,
        CROSSHIP_PICKUP_DATE_HEADER,
    ]):
        return

    if not require_headers(EPM_TEMPLATE_FILE, epm_headers, [
        EPM_TICKET_HEADER,
        EPM_ASSIGNED_DATE_HEADER,
    ]):
        return

    highlighted_cells = 0
    quantity_cells_populated = 0

    for row_idx in range(2, ws.max_row + 1):
        for header in PART_COLUMNS_TO_HIGHLIGHT:
            col_idx = owner_headers.get(header)
            if col_idx is None:
                continue

            cell = ws.cell(row=row_idx, column=col_idx)
            if starts_with_memory_part(cell.value):
                cell.fill = YELLOW_HIGHLIGHT
                highlighted_cells += 1

        for faulty_header, quantity_header in FAULTY_PART_COLUMNS:
            faulty_col = owner_headers.get(faulty_header)
            quantity_col = owner_headers.get(quantity_header)

            if faulty_col is None or quantity_col is None:
                continue

            faulty_value = ws.cell(row=row_idx, column=faulty_col).value
            quantity = calculate_total_quantity(faulty_value)

            if quantity is not None:
                ws.cell(row=row_idx, column=quantity_col).value = quantity
                quantity_cells_populated += 1

    rma_numbers_set, ups_orders_set, delivered_dates_set = process_ups_shipments(
        ws,
        owner_headers,
        billing_ws,
        billing_headers,
        onsite_ws,
        onsite_headers,
    )

    (
        crosship_rma_numbers_populated,
        crosship_return_dates_populated,
        crosship_delivered_dates_populated,
        crosship_closed_dates_populated,
        crosship_highlighted_cells,
    ) = process_crosship(
        ws,
        owner_headers,
        crosship_ws,
        crosship_headers,
    )

    rma_groups_merged = merge_rma_groups(ws, owner_headers)

    epm_fallback_rows = apply_epm_fallback(ws, owner_headers, epm_ws, epm_headers)

    submit_dates_populated = populate_rma_submit_dates(ws, owner_headers)

    onsite_order_violations, request_order_violations, rma_pair_violations = (
        validate_date_ordering(ws, owner_headers)
    )

    owner_wb.save(output_file)

    print()
    print(f"Input file opened: {input_file.name}")
    print(f"Output file created: {output_file.name}")
    print(f"Highlighted memory part cells: {highlighted_cells}")
    print(f"RMA Total Quantity cells populated: {quantity_cells_populated}")
    print(f"UPS Shipment RMA Number cells set to N/A: {rma_numbers_set}")
    print(f"UPS Order cells populated: {ups_orders_set}")
    print(f"Part Delivered Date/Time cells populated: {delivered_dates_set}")
    print(f"Crosship RMA Number cells populated: {crosship_rma_numbers_populated}")
    print(f"Crosship RMA return Date cells populated: {crosship_return_dates_populated}")
    print(f"Crosship Part Delivered Date/Time cells populated: {crosship_delivered_dates_populated}")
    print(f"Crosship RMA Closed Date cells populated: {crosship_closed_dates_populated}")
    print(f"Crosship XXXXXXX highlighted cells: {crosship_highlighted_cells}")
    print(f"RMA groups merged: {rma_groups_merged}")
    print(f"EPM fallback Onsite Start/Finish populated: {epm_fallback_rows}")
    print(f"Crosship RMA/UPS Submit Date cells populated: {submit_dates_populated}")
    print(f"Date-ordering violations (red highlighted):")
    print(f"  Onsite Start > Onsite Finish: {onsite_order_violations}")
    print(f"  Onsite Request > Onsite Start: {request_order_violations}")
    print(f"  RMA Part Delivered > RMA return Date: {rma_pair_violations}")
    print("Script complete.")


if __name__ == "__main__":
    main()