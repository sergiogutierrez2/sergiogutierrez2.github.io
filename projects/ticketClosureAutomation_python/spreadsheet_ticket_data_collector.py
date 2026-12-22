from __future__ import annotations

import re
from pathlib import Path
from datetime import date, datetime, time
from openpyxl import load_workbook, Workbook
from openpyxl.styles import PatternFill


# =========================
# Configuration
# =========================
PLACEHOLDER = "XXXXXXX"
NO_HARDWARE_REPLACEMENT = "No Hardware Replacement"
YELLOW_HIGHLIGHT = PatternFill(start_color="FFFF00", end_color="FFFF00", fill_type="solid")
# Red highlight is reserved for full-row mismatches that need manual review,
# e.g. when a billing/crosship row has N defective serials but M != N replacement serials.
RED_HIGHLIGHT = PatternFill(start_color="FF6B6B", end_color="FF6B6B", fill_type="solid")

MASTER_FILE = "Intel_Ticket_Closure_ISO_Compliance_Audit.xlsx"
MASTER_SHEET = "master"

OWNER_FILE_PREFIX = "tickets_for_"
OWNER_FILE_SHEET = "master"

BILLING_FILE = "billing.xlsx"
CROSSHIP_FILE = "crosship.xlsx"
DAILY_ASSIGNMENTS_FILE = "daily_assignments.xlsx"
ONSITE_INVENTORY_FILE = "onsite_inventory.xlsx"
MASTERFILE_FILE = "masterfile.xlsx"
SOURCE_SHEET = "data"
SOURCE_HEADER_ROW = 3

ALLOWED_OWNERS = ["Minh", "Bruce", "Sergio", "Ahmad", "Charles"]

# Owner/output file headers
OWNER_TICKET_HEADER = "Ticket Mask ID"
OWNER_OWNER_HEADER = "Owner"
OWNER_DEFECTIVE_PART_NUMBER_HEADER = "Defective_Part_Number"
OWNER_DEFECTIVE_PART_SERIAL_HEADER = "Defective_Part_Serial_Number"
OWNER_RESOLUTION_CODE_HEADER = "Resolution Code"
OWNER_RESOLUTION_DESCRIPTION_HEADER = "Resolution Description"
OWNER_CASE_MANAGER_HEADER = "Case Manager"
OWNER_RESOLUTION_DATETIME_HEADER = "Resolution Date/Time"
OWNER_REPORTED_FAULT_DESCRIPTION_HEADER = "Reported Fault Description"
OWNER_FAULTY_PART_IDENTIFICATION_DATE_HEADER = "Faulty Part Identification Date"
OWNER_ONSITE_REQUEST_DATETIME_HEADER = "Onsite Request Date/Time"
OWNER_ONSITE_START_DATETIME_HEADER = "Onsite Start Date/Time"
OWNER_ONSITE_FINISH_DATETIME_HEADER = "Onsite Finish Date/Time"

# Billing source headers, header row 3
BILLING_TICKET_HEADER = "Ticket Number"
BILLING_DEFECTIVE_PART_NUMBER_HEADER = "Defective Part Number / SKU"
BILLING_DEFECTIVE_PART_SERIAL_HEADER = "Defective Part Serial Number"

# Crosship source headers, header row 3
CROSSHIP_TICKET_HEADER = "Ticket ID"
CROSSHIP_DEFECTIVE_PART_NUMBER_HEADER = "Defective Part Number / SKU"
CROSSHIP_DEFECTIVE_PART_SERIAL_HEADER = "Defective Part Serial Number"

# Daily Assignments source headers, header row 1
DAILY_TICKET_HEADER = "Ticket ID"
DAILY_ACTION_HEADER = "Action"
DAILY_DEFECTIVE_PART_NUMBER_HEADER = "Part Number (Product Model)"
DAILY_DEFECTIVE_PART_SERIAL_HEADER = "Defective Part S/N"
DAILY_ASSIGNED_DATE_HEADER = "Assigned Date"
DAILY_START_TIME_HEADER = "Start Time"
DAILY_END_TIME_HEADER = "End Time"
DAILY_STATUS_END_OF_DAY_HEADER = "Status end of day"
DAILY_READY_FOR_CV_VALUE = "Ready for CV"

# Onsite Inventory source headers, header row 1
ONSITE_TICKET_HEADER = "Ticket"
ONSITE_DEFECTIVE_PART_NUMBER_HEADER = "Part Number"
ONSITE_DEFECTIVE_PART_SERIAL_HEADER = "Defective SN"

ONSITE_NEW_PART_SERIAL_HEADER = "Serial Number (new part)"
ONSITE_SCAN_IN_HEADER = "Scan In"

# RMA/UPS source headers
BILLING_CONSUMPTION_DATE_HEADER = "Consumption Date"
BILLING_NEW_PART_NUMBER_HEADER = "New Part Number / SKU"
BILLING_NEW_PART_SERIAL_HEADER = "New Part Serial Number"

CROSSHIP_CONSUMPTION_DATE_HEADER = "Consumption Date"
CROSSHIP_NEW_PART_NUMBER_HEADER = "New Part Number / SKU"
CROSSHIP_NEW_PART_SERIAL_HEADER = "New Part Serial Number"

DAILY_RMA_PART_SOURCE_HEADER = "RMA Part Source"
DAILY_NEW_PART_SERIAL_CROSSHIP_HEADER = "New Part S/N from Crossship RMA (Regular)"
DAILY_NEW_PART_SERIAL_BILLING_HEADER = "New Part S/N from Billing Inventory"

RMA_TYPE_BILLING = "UPS Shipment"
RMA_TYPE_CROSSHIP = "Cross Shipment (standard)"

RMA_GROUP_FIELDS = [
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
RMA_GROUP_PREFIXES = ["1st", "2nd", "3rd"]
RMA_ALL_HEADERS = [f"{prefix} {field}" for prefix in RMA_GROUP_PREFIXES for field in RMA_GROUP_FIELDS]
RMA_POPULATED_FIELDS = [
    "RMA Type",
    "Faulty Part Number",
    "Faulty Part Serial Number",
    "Replacement Part Number",
    "Replacement Part Serial Number",
]


# =========================
# Helpers
# =========================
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
    # Handles headers that came from CSV/XLSX conversion with line breaks or extra spaces.
    return " ".join(normalize_text(value).split())


def normalize_key(value: object) -> str:
    return normalize_text(value).casefold()


def safe_filename_owner(owner: str) -> str:
    return owner.strip().lower().replace(" ", "_")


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


def build_header_map(ws, header_row: int) -> dict[str, int]:
    header_map: dict[str, int] = {}
    for col_idx in range(1, ws.max_column + 1):
        header = normalize_header(ws.cell(row=header_row, column=col_idx).value)
        if header:
            header_map[header] = col_idx
    return header_map


def require_headers(file_name: str, headers: dict[str, int], required_headers: list[str]) -> bool:
    missing = [header for header in required_headers if header not in headers]
    if missing:
        print(f"ERROR: Missing required headers in {file_name}:")
        for header in missing:
            print(f"  - {header}")
        return False
    return True


def load_required_workbook(path: Path):
    if not path.exists():
        print(f"ERROR: Could not find required file: {path.name}")
        print(f"Expected location: {path}")
        return None
    return load_workbook(path)


def load_required_sheet(wb, file_name: str, sheet_name: str):
    if sheet_name not in wb.sheetnames:
        print(f"ERROR: Could not find sheet '{sheet_name}' in {file_name}")
        print("Available sheets:")
        for name in wb.sheetnames:
            print(f"  - {name}")
        return None
    return wb[sheet_name]


def copy_header_row(source_ws, output_ws) -> None:
    for col_idx in range(1, source_ws.max_column + 1):
        output_ws.cell(row=1, column=col_idx).value = source_ws.cell(row=1, column=col_idx).value


def copy_row_values(source_ws, output_ws, source_row_idx: int, output_row_idx: int) -> None:
    for col_idx in range(1, source_ws.max_column + 1):
        output_ws.cell(row=output_row_idx, column=col_idx).value = source_ws.cell(
            row=source_row_idx,
            column=col_idx,
        ).value


def build_first_match_lookup(ws, headers: dict[str, int], key_header: str, value_headers: list[str], start_row: int) -> dict[str, dict[str, object]]:
    lookup: dict[str, dict[str, object]] = {}
    key_col = headers[key_header]

    for row_idx in range(start_row, ws.max_row + 1):
        key = normalize_key(ws.cell(row=row_idx, column=key_col).value)
        if not key:
            continue

        # Keep the first match only. Later duplicates are ignored for these two columns.
        if key in lookup:
            continue

        lookup[key] = {}
        for value_header in value_headers:
            value_col = headers[value_header]
            lookup[key][value_header] = ws.cell(row=row_idx, column=value_col).value

    return lookup


def clean_output_value(value: object) -> str:
    text = normalize_text(value)
    return text if text else PLACEHOLDER


def clean_multi_serial_value(value: object) -> str:
    """Like clean_output_value, but for cells that may contain multiple
    serials joined by /, comma, etc. Returns a canonical ' / '-joined form,
    preserving the original encounter order. A single value passes through
    unchanged. Empty input returns PLACEHOLDER.
    """
    text = normalize_text(value)
    if not text:
        return PLACEHOLDER
    tokens = split_messy_values(text)
    if len(tokens) <= 1:
        return text
    return " / ".join(tokens)


def both_values_present(value1: object, value2: object) -> bool:
    return normalize_text(value1) != "" and normalize_text(value2) != ""


def starts_with_mta_or_mtc(value: object) -> bool:
    """Return True for part-number prefixes that should be yellow-highlighted
    on the Defective_Part_Number column for extra human review.

    Memory variants warranting closer look: MTA, MTC, VN, 18.
    The broader MEM prefix is intentionally NOT included.

    ST is also included — although ST is treated as an HDD by classify_part,
    these entries are typically Seagate drive serial numbers that staff
    mistyped as the part number. Flagging in yellow tells the reviewer to
    correct it to a proper HDD-prefixed part number. HDD/HDS themselves
    are NOT yellow-flagged.
    """
    text = normalize_text(value).upper()
    return (
        text.startswith("MTA")
        or text.startswith("MTC")
        or text.startswith("VN")
        or text.startswith("18")
        or text.startswith("ST")
    )


def replace_placeholder_with_no_hardware(value: object) -> str:
    text = normalize_text(value)
    if text == "" or text == PLACEHOLDER:
        return NO_HARDWARE_REPLACEMENT
    return text


def format_excel_date(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return f"{value.month}/{value.day}/{value.year}"
    if isinstance(value, date):
        return f"{value.month}/{value.day}/{value.year}"
    text = normalize_text(value)
    return text.split()[0] if text else ""


def format_excel_time(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        t = value.time()
        return t.strftime("%I:%M:%S %p").lstrip("0")
    if isinstance(value, time):
        return value.strftime("%I:%M:%S %p").lstrip("0")
    return normalize_text(value)


def set_cell(ws, row, col, value):
    cell = ws.cell(row=row, column=col)
    cell.value = value
    if normalize_text(value) == PLACEHOLDER:
        cell.fill = YELLOW_HIGHLIGHT
    return cell


def classify_part(defective_part_number: object) -> tuple[str, str]:
    text = normalize_text(defective_part_number)
    upper_text = text.upper()

    if text == "" or text == PLACEHOLDER:
        return (
            NO_HARDWARE_REPLACEMENT,
            NO_HARDWARE_REPLACEMENT,
        )

    if text.casefold() == NO_HARDWARE_REPLACEMENT.casefold():
        return (
            "OE - Other Event  »  OE00107 - System Normal",
            NO_HARDWARE_REPLACEMENT,
        )

    if (
        upper_text.startswith("MEM")
        or upper_text.startswith("MTA")
        or upper_text.startswith("MTC")
        or upper_text.startswith("VN")
        or upper_text.startswith("18")
    ):
        return (
            "SC - System Components » SC00108 - Memory - Replaced",
            "Memory DIMM Replaced",
        )
    if upper_text.startswith("MBD"):
        return (
            "SC - System Components » SC00105 - Motherboard",
            "Motherboard Replaced",
        )
    if upper_text.startswith("PWS"):
        return (
            "SC - System Components » SC00112 - PSU (power supply)",
            "PSU replaced",
        )
    if (
        upper_text.startswith("HDD")
        or upper_text.startswith("HDS")
        or upper_text.startswith("ST")
    ):
        return (
            "DS - Drives Storage » DS00100 - HDD",
            "HDD Replaced",
        )
    if upper_text.startswith("MBM"):
        return (
            "SC - System Components » SC00126 - Switch - Blade Chassis",
            "Switch - Blade Chassis Replaced",
        )
    if upper_text.startswith("SNK") or upper_text.startswith("P4X"):
        return (
            "SC - System Components » SC00104 - CPU /Heat Sink",
            "CPU /Heat Sink Replaced",
        )
    if upper_text.startswith("AOM"):
        return (
            "SC - System Components » SC00113 - RAID, onboard",
            "Raid Controller Replaced",
        )
    if upper_text.startswith("MBI") or upper_text.startswith("MBS") or upper_text.startswith("SBI"):
        return (
            "SC - System Components » SC00101 - Barebone blade",
            "Barebone blade Replaced",
        )

    return (
        "OE - Other Event  »  OE00107 - System Normal",
        "No fault found or reseated part.",
    )


# =========================
# Step 1: Create owner file every run
# =========================
def create_owner_file(base_dir: Path, selected_owner: str) -> tuple[Path | None, int]:
    master_path = base_dir / MASTER_FILE
    master_wb = load_required_workbook(master_path)
    if master_wb is None:
        return None, 0

    master_ws = load_required_sheet(master_wb, MASTER_FILE, MASTER_SHEET)
    if master_ws is None:
        return None, 0

    master_headers = build_header_map(master_ws, 1)
    if not require_headers(MASTER_FILE, master_headers, [OWNER_TICKET_HEADER, OWNER_OWNER_HEADER]):
        return None, 0

    owner_col = master_headers[OWNER_OWNER_HEADER]

    output_wb = Workbook()
    output_ws = output_wb.active
    output_ws.title = OWNER_FILE_SHEET

    copy_header_row(master_ws, output_ws)

    output_row_idx = 2
    rows_found = 0

    for source_row_idx in range(2, master_ws.max_row + 1):
        owner_value = master_ws.cell(row=source_row_idx, column=owner_col).value
        if normalize_key(owner_value) == normalize_key(selected_owner):
            copy_row_values(master_ws, output_ws, source_row_idx, output_row_idx)
            output_row_idx += 1
            rows_found += 1

    owner_filename = f"{OWNER_FILE_PREFIX}{safe_filename_owner(selected_owner)}.xlsx"
    owner_path = base_dir / owner_filename
    output_wb.save(owner_path)

    return owner_path, rows_found


# =========================
# Step 2: Populate defective part fields
# =========================
def find_daily_assignments_match(ticket_key: str, daily_ws, daily_headers: dict[str, int]) -> tuple[str, str] | None:
    ticket_col = daily_headers[DAILY_TICKET_HEADER]
    action_col = daily_headers[DAILY_ACTION_HEADER]
    part_number_col = daily_headers[DAILY_DEFECTIVE_PART_NUMBER_HEADER]
    part_serial_col = daily_headers[DAILY_DEFECTIVE_PART_SERIAL_HEADER]

    for row_idx in range(2, daily_ws.max_row + 1):
        row_ticket_key = normalize_key(daily_ws.cell(row=row_idx, column=ticket_col).value)
        if row_ticket_key != ticket_key:
            continue

        action = normalize_text(daily_ws.cell(row=row_idx, column=action_col).value)
        if action.casefold() != "replaced":
            continue

        part_number = daily_ws.cell(row=row_idx, column=part_number_col).value
        part_serial = daily_ws.cell(row=row_idx, column=part_serial_col).value

        if both_values_present(part_number, part_serial):
            return clean_multi_serial_value(part_number), clean_multi_serial_value(part_serial)

    return None


def find_onsite_start_datetime(ticket_key: str, daily_ws, daily_headers: dict[str, int]) -> str:
    ticket_col = daily_headers[DAILY_TICKET_HEADER]
    assigned_date_col = daily_headers[DAILY_ASSIGNED_DATE_HEADER]
    start_time_col = daily_headers[DAILY_START_TIME_HEADER]

    for row_idx in range(2, daily_ws.max_row + 1):
        row_ticket_key = normalize_key(daily_ws.cell(row=row_idx, column=ticket_col).value)
        if row_ticket_key != ticket_key:
            continue

        assigned_date = format_excel_date(daily_ws.cell(row=row_idx, column=assigned_date_col).value)
        start_time = format_excel_time(daily_ws.cell(row=row_idx, column=start_time_col).value)

        if assigned_date and start_time:
            return f"{assigned_date} {start_time}"

    return PLACEHOLDER


def find_onsite_finish_datetime(ticket_key: str, daily_ws, daily_headers: dict[str, int]) -> str:
    """Pick the Onsite Finish Date/Time from daily_assignments for this ticket.

    Selection logic:
      - Consider only rows where Assigned Date is non-empty and End Time is
        non-empty. (No Action filter.)
      - Among those, prefer rows whose "Status end of day" equals
        "Ready for CV" (case-insensitive, trimmed).
      - From the preferred pool, pick the LATEST Assigned Date.
      - If the preferred pool is empty, fall back to the LATEST Assigned Date
        among all matching rows regardless of status.
      - Return "<Assigned Date> <End Time>" formatted as a string; or
        PLACEHOLDER if no rows match the basic filter.
    """
    ticket_col = daily_headers[DAILY_TICKET_HEADER]
    assigned_date_col = daily_headers[DAILY_ASSIGNED_DATE_HEADER]
    end_time_col = daily_headers[DAILY_END_TIME_HEADER]
    status_col = daily_headers[DAILY_STATUS_END_OF_DAY_HEADER]

    target_status = DAILY_READY_FOR_CV_VALUE.casefold()

    # Gather all candidate rows that satisfy the basic filter. Track the
    # parsed Assigned Date for sorting, plus the raw values needed to
    # produce the formatted return string.
    all_candidates: list[tuple[date, str, str]] = []
    preferred_candidates: list[tuple[date, str, str]] = []

    for row_idx in range(2, daily_ws.max_row + 1):
        row_ticket_key = normalize_key(daily_ws.cell(row=row_idx, column=ticket_col).value)
        if row_ticket_key != ticket_key:
            continue

        raw_assigned = daily_ws.cell(row=row_idx, column=assigned_date_col).value
        assigned_date_text = format_excel_date(raw_assigned)
        end_time_text = format_excel_time(daily_ws.cell(row=row_idx, column=end_time_col).value)

        if not (assigned_date_text and end_time_text):
            continue

        # Parse Assigned Date into a real date for sorting.
        parsed_dt = parse_sortable_date(raw_assigned)
        if parsed_dt == datetime.max:
            # parse_sortable_date returns datetime.max for unparseable input.
            # Without a real date we can't decide which row is "latest", so skip.
            continue
        parsed_assigned = parsed_dt.date()

        entry = (parsed_assigned, assigned_date_text, end_time_text)
        all_candidates.append(entry)

        status_text = normalize_text(daily_ws.cell(row=row_idx, column=status_col).value)
        if status_text.casefold() == target_status:
            preferred_candidates.append(entry)

    if not all_candidates:
        return PLACEHOLDER

    pool = preferred_candidates if preferred_candidates else all_candidates
    pool.sort(key=lambda item: item[0])  # ascending; latest is last
    _, assigned_date_text, end_time_text = pool[-1]
    return f"{assigned_date_text} {end_time_text}"



_SERIAL_LABEL_PATTERN = re.compile(
    r"""
    (?<![A-Za-z0-9])   # not preceded by alphanumeric (so 'ASN' won't match)
    s                  # 'S' or 's'
    /?                 # optional '/'
    n                  # 'N' or 'n'
    (?![A-Za-z])       # NOT followed by another letter (so 'SNK' won't match)
    \s*                # optional whitespace
    [-:.]?             # optional separator hyphen/colon/period
    \s*                # optional whitespace
    """,
    re.IGNORECASE | re.VERBOSE,
)


def _strip_serial_labels(text: str) -> str:
    """Remove 'S/N' / 'SN' / 'S/N-' / 'S/N - ' / 'SN:' style annotation
    labels from a serial cell. These labels mean "Serial Number:" — they're
    not part of any actual serial, but they trip up the splitter because of
    the '/' in 'S/N'. Strip them before splitting on '/' and ','.

    Carefully scoped: requires the 'S' (or 'S/') 'N' to be either at the
    start of the string or preceded by a non-alphanumeric character, AND
    not followed by another letter. So 'SNK-P1044V' is left alone (SNK has
    a 'K' after the N), but 'S/N-02101921', 'SN 02101921', and 'sn02104524'
    all get their label stripped.
    """
    if not text:
        return text
    return _SERIAL_LABEL_PATTERN.sub(" ", text)


def _looks_like_serial(token: str) -> bool:
    """Heuristic: real serial numbers are alphanumeric and at least 6
    characters. Anything shorter (or with non-alphanumeric chars left over,
    like a stray '-') is considered noise from the splitter and discarded.
    This filter is ONLY applied when we know the cell holds serial numbers
    (not part numbers, which can legitimately contain hyphens).
    """
    if len(token) < 6:
        return False
    return token.isalnum()


def split_messy_values(value: object) -> list[str]:
    """Split serial/part cells that may use /, commas, semicolons, pipes, or
    whitespace. Strips well-known 'S/N' / 'SN' annotation prefixes before
    splitting (so 'S/N-02101921' yields the single token '02101921'). Used
    for both part numbers AND serial numbers, so it does NOT apply a strict
    serial-shape filter — use split_serial_values() for that.
    """
    text = normalize_text(value)
    if not text or text == PLACEHOLDER or text.casefold() == NO_HARDWARE_REPLACEMENT.casefold():
        return []

    text = _strip_serial_labels(text)

    for delimiter in ["/", ",", ";", "|", "\\", "\n", "\r", "\t"]:
        text = text.replace(delimiter, " ")

    return [piece.strip() for piece in text.split() if piece.strip()]


def split_serial_values(value: object) -> list[str]:
    """Like split_messy_values but additionally filters out tokens that
    don't look like real serial numbers (length < 6 or non-alphanumeric).
    Use this whenever the cell is known to hold serial numbers only, never
    part numbers — e.g. when counting serials for the mismatch-detection
    pass or for matching against a source cell's serial column.
    """
    return [piece for piece in split_messy_values(value) if _looks_like_serial(piece)]


def extract_serial_tokens(value: object) -> list[str]:
    """Like split_serial_values, but for matching serial numbers across cells.

    A token like 'WDF20AS000056(DOA)' produces both the raw form and the
    annotation-stripped form 'WDF20AS000056', so an exact-token lookup can
    match either side. Empty strings are dropped, results are de-duplicated
    while preserving order. Strictly filters to serial-shaped tokens (uses
    split_serial_values internally).
    """
    tokens: list[str] = []
    seen: set[str] = set()
    for raw in split_serial_values(value):
        candidates = [raw]
        # If the token has a parenthesized annotation like '(DOA)', also offer
        # the version with that annotation removed.
        if "(" in raw and ")" in raw:
            stripped = re.sub(r"\([^)]*\)", "", raw).strip()
            if stripped:
                candidates.append(stripped)
        for candidate in candidates:
            if candidate and candidate not in seen:
                seen.add(candidate)
                tokens.append(candidate)
    return tokens


def cell_contains_serial(cell_value: object, wanted_serial: str) -> bool:
    """Return True if `wanted_serial` appears as a discrete token within
    `cell_value`. Splits cell_value on common separators (/, comma, etc.) and
    checks for case-insensitive equality against any resulting token (or its
    annotation-stripped form). Empty wanted_serial returns False.
    """
    wanted = normalize_key(wanted_serial)
    if not wanted:
        return False
    for token in extract_serial_tokens(cell_value):
        if normalize_key(token) == wanted:
            return True
    return False


def has_serial_count_mismatch(
    ticket_key: str,
    ws,
    headers: dict[str, int],
    ticket_header: str,
    defective_serial_header: str,
    new_serial_header: str,
    start_row: int,
) -> bool:
    """Scan all rows of `ws` for the given ticket and return True if any row
    has more than one defective serial, at least one new serial, AND the
    counts don't match. Such rows indicate ambiguous defective-to-replacement
    pairing and need manual review.
    """
    ticket_col = headers[ticket_header]
    defective_col = headers[defective_serial_header]
    new_col = headers[new_serial_header]

    for row_idx in range(start_row, ws.max_row + 1):
        row_ticket = normalize_key(ws.cell(row=row_idx, column=ticket_col).value)
        if row_ticket != ticket_key:
            continue
        defective_count = len(split_serial_values(ws.cell(row=row_idx, column=defective_col).value))
        new_count = len(split_serial_values(ws.cell(row=row_idx, column=new_col).value))
        if defective_count > 1 and new_count >= 1 and defective_count != new_count:
            return True
    return False


def choose_value_for_serial(value: object, serial_index: int, serial_count: int) -> str:
    parts = split_messy_values(value)
    if len(parts) == serial_count and serial_index < len(parts):
        return parts[serial_index]
    return normalize_text(value)


def parse_sortable_date(value: object) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, time.min)

    text = normalize_text(value)
    if not text:
        return datetime.max

    for fmt in [
        "%m/%d/%Y %I:%M:%S %p",
        "%m/%d/%Y %I:%M %p",
        "%m/%d/%Y %H:%M:%S",
        "%m/%d/%Y %H:%M",
        "%m/%d/%Y",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d",
    ]:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            pass

    return datetime.max


def is_billing_source(value: object) -> bool:
    return normalize_text(value).casefold() == "billing rma"


def is_crosship_source(value: object) -> bool:
    return normalize_text(value).casefold() == "x-ship"


def clear_remaining_rma_columns(owner_ws, row_idx: int, owner_headers: dict[str, int]) -> None:
    for header in RMA_ALL_HEADERS:
        col_idx = owner_headers.get(header)
        if col_idx is not None:
            owner_ws.cell(row=row_idx, column=col_idx).value = None


def add_rma_entry(entries_by_serial: dict[str, dict[str, object]], entry: dict[str, object]) -> None:
    serial = normalize_text(entry.get("faulty_serial"))
    serial_key = normalize_key(serial)
    if not serial_key:
        return

    entry["faulty_serial"] = serial
    entry_date = parse_sortable_date(entry.get("date"))
    entry["sort_date"] = entry_date

    existing = entries_by_serial.get(serial_key)
    if existing is None:
        entries_by_serial[serial_key] = entry
        return

    existing_date = existing.get("sort_date", datetime.max)
    if entry_date < existing_date:
        entries_by_serial[serial_key] = entry


def collect_rma_entries_from_rows(
    entries_by_serial: dict[str, dict[str, object]],
    ws,
    headers: dict[str, int],
    ticket_key: str,
    ticket_header: str,
    date_header: str,
    rma_type: str,
    faulty_part_number_header: str,
    faulty_serial_header: str,
    replacement_part_number_header: str | None,
    replacement_serial_header: str | None,
    start_row: int,
    source_filter_header: str | None = None,
    source_filter_value: str | None = None,
) -> None:
    ticket_col = headers[ticket_header]
    date_col = headers[date_header]
    faulty_part_col = headers[faulty_part_number_header]
    faulty_serial_col = headers[faulty_serial_header]
    replacement_part_col = headers[replacement_part_number_header] if replacement_part_number_header else None
    replacement_serial_col = headers[replacement_serial_header] if replacement_serial_header else None
    source_filter_col = headers[source_filter_header] if source_filter_header else None

    for row_idx in range(start_row, ws.max_row + 1):
        row_ticket_key = normalize_key(ws.cell(row=row_idx, column=ticket_col).value)
        if row_ticket_key != ticket_key:
            continue

        if source_filter_col is not None:
            source_value = ws.cell(row=row_idx, column=source_filter_col).value
            if source_filter_value == RMA_TYPE_BILLING and not is_billing_source(source_value):
                continue
            if source_filter_value == RMA_TYPE_CROSSHIP and not is_crosship_source(source_value):
                continue

        faulty_serials = split_serial_values(ws.cell(row=row_idx, column=faulty_serial_col).value)
        if not faulty_serials:
            continue

        serial_count = len(faulty_serials)
        for serial_index, faulty_serial in enumerate(faulty_serials):
            faulty_part_number = choose_value_for_serial(ws.cell(row=row_idx, column=faulty_part_col).value, serial_index, serial_count)

            if replacement_part_col is None:
                replacement_part_number = faulty_part_number
            else:
                replacement_part_number = choose_value_for_serial(ws.cell(row=row_idx, column=replacement_part_col).value, serial_index, serial_count)

            replacement_serial = ""
            if replacement_serial_col is not None:
                replacement_serial = choose_value_for_serial(ws.cell(row=row_idx, column=replacement_serial_col).value, serial_index, serial_count)

            add_rma_entry(entries_by_serial, {
                "date": ws.cell(row=row_idx, column=date_col).value,
                "rma_type": rma_type,
                "faulty_part_number": faulty_part_number,
                "faulty_serial": faulty_serial,
                "replacement_part_number": replacement_part_number,
                "replacement_serial": replacement_serial,
            })


def collect_ticket_rma_entries(
    ticket_key: str,
    billing_ws,
    billing_headers: dict[str, int],
    crosship_ws,
    crosship_headers: dict[str, int],
    daily_ws,
    daily_headers: dict[str, int],
    onsite_ws,
    onsite_headers: dict[str, int],
) -> list[dict[str, object]]:
    entries_by_serial: dict[str, dict[str, object]] = {}

    collect_rma_entries_from_rows(
        entries_by_serial,
        billing_ws,
        billing_headers,
        ticket_key,
        BILLING_TICKET_HEADER,
        BILLING_CONSUMPTION_DATE_HEADER,
        RMA_TYPE_BILLING,
        BILLING_DEFECTIVE_PART_NUMBER_HEADER,
        BILLING_DEFECTIVE_PART_SERIAL_HEADER,
        BILLING_NEW_PART_NUMBER_HEADER,
        BILLING_NEW_PART_SERIAL_HEADER,
        SOURCE_HEADER_ROW + 1,
    )

    collect_rma_entries_from_rows(
        entries_by_serial,
        onsite_ws,
        onsite_headers,
        ticket_key,
        ONSITE_TICKET_HEADER,
        ONSITE_SCAN_IN_HEADER,
        RMA_TYPE_BILLING,
        ONSITE_DEFECTIVE_PART_NUMBER_HEADER,
        ONSITE_DEFECTIVE_PART_SERIAL_HEADER,
        None,
        ONSITE_NEW_PART_SERIAL_HEADER,
        2,
    )

    collect_rma_entries_from_rows(
        entries_by_serial,
        crosship_ws,
        crosship_headers,
        ticket_key,
        CROSSHIP_TICKET_HEADER,
        CROSSHIP_CONSUMPTION_DATE_HEADER,
        RMA_TYPE_CROSSHIP,
        CROSSHIP_DEFECTIVE_PART_NUMBER_HEADER,
        CROSSHIP_DEFECTIVE_PART_SERIAL_HEADER,
        CROSSHIP_NEW_PART_NUMBER_HEADER,
        CROSSHIP_NEW_PART_SERIAL_HEADER,
        SOURCE_HEADER_ROW + 1,
    )

    collect_rma_entries_from_rows(
        entries_by_serial,
        daily_ws,
        daily_headers,
        ticket_key,
        DAILY_TICKET_HEADER,
        DAILY_ASSIGNED_DATE_HEADER,
        RMA_TYPE_BILLING,
        DAILY_DEFECTIVE_PART_NUMBER_HEADER,
        DAILY_DEFECTIVE_PART_SERIAL_HEADER,
        None,
        DAILY_NEW_PART_SERIAL_BILLING_HEADER,
        2,
        DAILY_RMA_PART_SOURCE_HEADER,
        RMA_TYPE_BILLING,
    )

    collect_rma_entries_from_rows(
        entries_by_serial,
        daily_ws,
        daily_headers,
        ticket_key,
        DAILY_TICKET_HEADER,
        DAILY_ASSIGNED_DATE_HEADER,
        RMA_TYPE_CROSSHIP,
        DAILY_DEFECTIVE_PART_NUMBER_HEADER,
        DAILY_DEFECTIVE_PART_SERIAL_HEADER,
        None,
        DAILY_NEW_PART_SERIAL_CROSSHIP_HEADER,
        2,
        DAILY_RMA_PART_SOURCE_HEADER,
        RMA_TYPE_CROSSHIP,
    )

    entries = list(entries_by_serial.values())
    entries.sort(key=lambda item: (item.get("sort_date", datetime.max), normalize_text(item.get("faulty_serial"))))
    return entries


def populate_rma_group_columns(owner_ws, row_idx: int, owner_headers: dict[str, int], entries: list[dict[str, object]]) -> int:
    populated_groups = 0
    for group_index, entry in enumerate(entries[:3], start=1):
        prefix = {1: "1st", 2: "2nd", 3: "3rd"}[group_index]
        values_by_field = {
            "RMA Type": entry.get("rma_type", ""),
            "Faulty Part Number": entry.get("faulty_part_number", ""),
            "Faulty Part Serial Number": entry.get("faulty_serial", ""),
            "Replacement Part Number": entry.get("replacement_part_number", ""),
            "Replacement Part Serial Number": entry.get("replacement_serial", ""),
        }

        for field_name in RMA_POPULATED_FIELDS:
            header = f"{prefix} {field_name}"
            col_idx = owner_headers.get(header)
            if col_idx is not None:
                owner_ws.cell(row=row_idx, column=col_idx).value = values_by_field[field_name]

        populated_groups += 1

    return populated_groups

def find_onsite_inventory_match(ticket_key: str, onsite_ws, onsite_headers: dict[str, int]) -> tuple[str, str] | None:
    ticket_col = onsite_headers[ONSITE_TICKET_HEADER]
    part_number_col = onsite_headers[ONSITE_DEFECTIVE_PART_NUMBER_HEADER]
    part_serial_col = onsite_headers[ONSITE_DEFECTIVE_PART_SERIAL_HEADER]

    for row_idx in range(2, onsite_ws.max_row + 1):
        row_ticket_key = normalize_key(onsite_ws.cell(row=row_idx, column=ticket_col).value)
        if row_ticket_key != ticket_key:
            continue

        part_number = onsite_ws.cell(row=row_idx, column=part_number_col).value
        part_serial = onsite_ws.cell(row=row_idx, column=part_serial_col).value

        if both_values_present(part_number, part_serial):
            return clean_multi_serial_value(part_number), clean_multi_serial_value(part_serial)

    return None


def populate_defective_part_fields(base_dir: Path, owner_path: Path) -> None:
    billing_path = base_dir / BILLING_FILE
    crosship_path = base_dir / CROSSHIP_FILE
    daily_path = base_dir / DAILY_ASSIGNMENTS_FILE
    onsite_path = base_dir / ONSITE_INVENTORY_FILE

    owner_wb = load_required_workbook(owner_path)
    masterfile_wb = load_required_workbook(base_dir / MASTERFILE_FILE)
    if masterfile_wb is None:
        return
    if owner_wb is None:
        return

    billing_wb = load_required_workbook(billing_path)
    if billing_wb is None:
        return

    crosship_wb = load_required_workbook(crosship_path)
    if crosship_wb is None:
        return

    daily_wb = load_required_workbook(daily_path)
    if daily_wb is None:
        return

    onsite_wb = load_required_workbook(onsite_path)
    if onsite_wb is None:
        return

    owner_ws = load_required_sheet(owner_wb, owner_path.name, OWNER_FILE_SHEET)
    if owner_ws is None:
        return

    billing_ws = load_required_sheet(billing_wb, BILLING_FILE, SOURCE_SHEET)
    if billing_ws is None:
        return

    crosship_ws = load_required_sheet(crosship_wb, CROSSHIP_FILE, SOURCE_SHEET)
    if crosship_ws is None:
        return

    daily_ws = load_required_sheet(daily_wb, DAILY_ASSIGNMENTS_FILE, SOURCE_SHEET)
    if daily_ws is None:
        return

    onsite_ws = load_required_sheet(onsite_wb, ONSITE_INVENTORY_FILE, SOURCE_SHEET)
    masterfile_ws = load_required_sheet(masterfile_wb, MASTERFILE_FILE, SOURCE_SHEET)
    if onsite_ws is None:
        return

    owner_headers = build_header_map(owner_ws, 1)
    billing_headers = build_header_map(billing_ws, SOURCE_HEADER_ROW)
    crosship_headers = build_header_map(crosship_ws, SOURCE_HEADER_ROW)
    daily_headers = build_header_map(daily_ws, 1)
    onsite_headers = build_header_map(onsite_ws, 1)
    masterfile_headers = build_header_map(masterfile_ws, 1)

    if not require_headers(owner_path.name, owner_headers, [
        OWNER_TICKET_HEADER,
        OWNER_DEFECTIVE_PART_NUMBER_HEADER,
        OWNER_DEFECTIVE_PART_SERIAL_HEADER,
        OWNER_RESOLUTION_CODE_HEADER,
        OWNER_RESOLUTION_DESCRIPTION_HEADER,
        OWNER_CASE_MANAGER_HEADER,
        OWNER_RESOLUTION_DATETIME_HEADER,
        OWNER_REPORTED_FAULT_DESCRIPTION_HEADER,
        OWNER_FAULTY_PART_IDENTIFICATION_DATE_HEADER,
        OWNER_ONSITE_REQUEST_DATETIME_HEADER,
        OWNER_ONSITE_START_DATETIME_HEADER,
        OWNER_ONSITE_FINISH_DATETIME_HEADER,
    ]):
        return

    if not require_headers(BILLING_FILE, billing_headers, [
        BILLING_TICKET_HEADER,
        BILLING_DEFECTIVE_PART_NUMBER_HEADER,
        BILLING_DEFECTIVE_PART_SERIAL_HEADER,
        BILLING_CONSUMPTION_DATE_HEADER,
        BILLING_NEW_PART_NUMBER_HEADER,
        BILLING_NEW_PART_SERIAL_HEADER,
    ]):
        return

    if not require_headers(CROSSHIP_FILE, crosship_headers, [
        CROSSHIP_TICKET_HEADER,
        CROSSHIP_DEFECTIVE_PART_NUMBER_HEADER,
        CROSSHIP_DEFECTIVE_PART_SERIAL_HEADER,
        CROSSHIP_CONSUMPTION_DATE_HEADER,
        CROSSHIP_NEW_PART_NUMBER_HEADER,
        CROSSHIP_NEW_PART_SERIAL_HEADER,
    ]):
        return

    if not require_headers(DAILY_ASSIGNMENTS_FILE, daily_headers, [
        DAILY_TICKET_HEADER,
        DAILY_ACTION_HEADER,
        DAILY_DEFECTIVE_PART_NUMBER_HEADER,
        DAILY_DEFECTIVE_PART_SERIAL_HEADER,
        DAILY_ASSIGNED_DATE_HEADER,
        DAILY_START_TIME_HEADER,
        DAILY_END_TIME_HEADER,
        DAILY_STATUS_END_OF_DAY_HEADER,
        DAILY_RMA_PART_SOURCE_HEADER,
        DAILY_NEW_PART_SERIAL_CROSSHIP_HEADER,
        DAILY_NEW_PART_SERIAL_BILLING_HEADER,
    ]):
        return

    if not require_headers(ONSITE_INVENTORY_FILE, onsite_headers, [
        ONSITE_TICKET_HEADER,
        ONSITE_DEFECTIVE_PART_NUMBER_HEADER,
        ONSITE_DEFECTIVE_PART_SERIAL_HEADER,
        ONSITE_NEW_PART_SERIAL_HEADER,
        ONSITE_SCAN_IN_HEADER,
    ]):
        return

    if not require_headers(owner_path.name, owner_headers, RMA_ALL_HEADERS):
        return

    billing_lookup = build_first_match_lookup(
        billing_ws,
        billing_headers,
        BILLING_TICKET_HEADER,
        [BILLING_DEFECTIVE_PART_NUMBER_HEADER, BILLING_DEFECTIVE_PART_SERIAL_HEADER],
        SOURCE_HEADER_ROW + 1,
    )

    crosship_lookup = build_first_match_lookup(
        crosship_ws,
        crosship_headers,
        CROSSHIP_TICKET_HEADER,
        [CROSSHIP_DEFECTIVE_PART_NUMBER_HEADER, CROSSHIP_DEFECTIVE_PART_SERIAL_HEADER],
        SOURCE_HEADER_ROW + 1,
    )

    owner_ticket_col = owner_headers[OWNER_TICKET_HEADER]
    master_ticket_col = masterfile_headers["ticket_mask_id"]
    master_time_col = masterfile_headers["latest_reply_time"]
    master_reported_fault_col = masterfile_headers["reported_fault_description"]
    master_creation_date_col = masterfile_headers["creation_date"]
    owner_part_number_col = owner_headers[OWNER_DEFECTIVE_PART_NUMBER_HEADER]
    owner_part_serial_col = owner_headers[OWNER_DEFECTIVE_PART_SERIAL_HEADER]
    owner_resolution_code_col = owner_headers[OWNER_RESOLUTION_CODE_HEADER]
    owner_resolution_description_col = owner_headers[OWNER_RESOLUTION_DESCRIPTION_HEADER]
    owner_case_manager_col = owner_headers[OWNER_CASE_MANAGER_HEADER]
    owner_resolution_datetime_col = owner_headers[OWNER_RESOLUTION_DATETIME_HEADER]
    owner_reported_fault_description_col = owner_headers[OWNER_REPORTED_FAULT_DESCRIPTION_HEADER]
    owner_faulty_part_identification_date_col = owner_headers[OWNER_FAULTY_PART_IDENTIFICATION_DATE_HEADER]
    owner_onsite_request_datetime_col = owner_headers[OWNER_ONSITE_REQUEST_DATETIME_HEADER]
    owner_onsite_start_datetime_col = owner_headers[OWNER_ONSITE_START_DATETIME_HEADER]
    owner_onsite_finish_datetime_col = owner_headers[OWNER_ONSITE_FINISH_DATETIME_HEADER]

    rows_updated = 0
    billing_matches = 0
    crosship_matches = 0
    daily_matches = 0
    onsite_matches = 0
    no_hardware_replacement = 0
    mta_mtc_highlighted = 0
    no_hardware_highlighted = 0
    masterfile_matches = 0
    mismatch_rows: list[int] = []

    # Build masterfile lookup
    master_lookup = {}
    for r in range(2, masterfile_ws.max_row + 1):
        key = normalize_key(masterfile_ws.cell(row=r, column=master_ticket_col).value)
        if key and key not in master_lookup:
            master_lookup[key] = {
                "latest_reply_time": masterfile_ws.cell(row=r, column=master_time_col).value,
                "reported_fault_description": masterfile_ws.cell(row=r, column=master_reported_fault_col).value,
                "creation_date": masterfile_ws.cell(row=r, column=master_creation_date_col).value,
            }

    for row_idx in range(2, owner_ws.max_row + 1):
        used_masterfile = False
        ticket_id = owner_ws.cell(row=row_idx, column=owner_ticket_col).value
        ticket_key = normalize_key(ticket_id)

        if not ticket_key:
            continue

        part_number = NO_HARDWARE_REPLACEMENT
        part_serial = NO_HARDWARE_REPLACEMENT
        found_source = False

        # Detect any source row (billing or crosship) for this ticket whose
        # defective-serial count differs from new-serial count when there are
        # multiple defective serials. Such rows are ambiguous and the entire
        # owner-file row will be red-highlighted for manual review.
        serial_count_mismatch = (
            has_serial_count_mismatch(
                ticket_key,
                billing_ws,
                billing_headers,
                BILLING_TICKET_HEADER,
                BILLING_DEFECTIVE_PART_SERIAL_HEADER,
                BILLING_NEW_PART_SERIAL_HEADER,
                SOURCE_HEADER_ROW + 1,
            )
            or has_serial_count_mismatch(
                ticket_key,
                crosship_ws,
                crosship_headers,
                CROSSHIP_TICKET_HEADER,
                CROSSHIP_DEFECTIVE_PART_SERIAL_HEADER,
                CROSSHIP_NEW_PART_SERIAL_HEADER,
                SOURCE_HEADER_ROW + 1,
            )
        )

        if ticket_key in billing_lookup:
            source_data = billing_lookup[ticket_key]
            part_number = clean_multi_serial_value(source_data[BILLING_DEFECTIVE_PART_NUMBER_HEADER])
            part_serial = clean_multi_serial_value(source_data[BILLING_DEFECTIVE_PART_SERIAL_HEADER])
            billing_matches += 1
            found_source = True

        elif ticket_key in crosship_lookup:
            source_data = crosship_lookup[ticket_key]
            part_number = clean_multi_serial_value(source_data[CROSSHIP_DEFECTIVE_PART_NUMBER_HEADER])
            part_serial = clean_multi_serial_value(source_data[CROSSHIP_DEFECTIVE_PART_SERIAL_HEADER])
            crosship_matches += 1
            found_source = True

        else:
            daily_match = find_daily_assignments_match(ticket_key, daily_ws, daily_headers)
            if daily_match is not None:
                part_number, part_serial = daily_match
                daily_matches += 1
                found_source = True
            else:
                onsite_match = find_onsite_inventory_match(ticket_key, onsite_ws, onsite_headers)
                if onsite_match is not None:
                    part_number, part_serial = onsite_match
                    onsite_matches += 1
                    found_source = True

        # There should be no XXXXXXX in the output. Any remaining placeholder/blank becomes
        # No Hardware Replacement and gets highlighted for human review.
        original_part_number = part_number
        original_part_serial = part_serial
        part_number = replace_placeholder_with_no_hardware(part_number)
        part_serial = replace_placeholder_with_no_hardware(part_serial)

        part_number_cell = owner_ws.cell(row=row_idx, column=owner_part_number_col)
        part_serial_cell = owner_ws.cell(row=row_idx, column=owner_part_serial_col)

        part_number_cell.value = part_number
        part_serial_cell.value = part_serial

        resolution_code, resolution_description = classify_part(part_number)
        owner_ws.cell(row=row_idx, column=owner_resolution_code_col).value = resolution_code
        resolution_description_cell = owner_ws.cell(row=row_idx, column=owner_resolution_description_col)
        resolution_description_cell.value = resolution_description

        if resolution_description == "No fault found or reseated part.":
            resolution_description_cell.fill = YELLOW_HIGHLIGHT

        set_cell(owner_ws, row_idx, owner_case_manager_col, "Ozhen Minashy (System) <ozhenm@supermicro.com>")

        # Resolution Date/Time
        ticket_key_lookup = normalize_key(ticket_id)
        master_row_data = master_lookup.get(ticket_key_lookup)
        if master_row_data is not None:
            used_masterfile = True

        resolution_cell = owner_ws.cell(row=row_idx, column=owner_resolution_datetime_col)
        raw_resolution = master_row_data["latest_reply_time"] if master_row_data is not None else None
        resolution_dt = None
        if isinstance(raw_resolution, datetime):
            resolution_dt = raw_resolution
        elif isinstance(raw_resolution, date):
            resolution_dt = datetime.combine(raw_resolution, time.min)
        else:
            resolution_text = normalize_text(raw_resolution)
            if resolution_text and resolution_text != PLACEHOLDER:
                for fmt in [
                    "%m/%d/%Y %I:%M:%S %p",
                    "%m/%d/%Y %I:%M %p",
                    "%m/%d/%Y %H:%M:%S",
                    "%m/%d/%Y %H:%M",
                    "%m/%d/%Y",
                    "%Y-%m-%d %H:%M:%S",
                    "%Y-%m-%d %H:%M",
                    "%Y-%m-%d",
                ]:
                    try:
                        resolution_dt = datetime.strptime(resolution_text, fmt)
                        break
                    except ValueError:
                        pass

        if resolution_dt is None:
            resolution_cell.value = PLACEHOLDER
            resolution_cell.fill = YELLOW_HIGHLIGHT
        else:
            resolution_cell.value = resolution_dt
            resolution_cell.number_format = "m/d/yyyy h:mm:ss AM/PM"

        # Reported Fault Description
        reported_fault_cell = owner_ws.cell(row=row_idx, column=owner_reported_fault_description_col)
        if normalize_text(reported_fault_cell.value) == "":
            if master_row_data is None:
                reported_fault_cell.value = PLACEHOLDER
            else:
                reported_fault_cell.value = clean_output_value(master_row_data["reported_fault_description"])

        # Faulty Part Identification Date and Onsite Request Date/Time
        if master_row_data is None:
            owner_ws.cell(row=row_idx, column=owner_faulty_part_identification_date_col).value = PLACEHOLDER
            owner_ws.cell(row=row_idx, column=owner_onsite_request_datetime_col).value = PLACEHOLDER
        else:
            raw_creation_date = master_row_data["creation_date"]
            creation_dt = None
            if isinstance(raw_creation_date, datetime):
                creation_dt = raw_creation_date
            elif isinstance(raw_creation_date, date):
                creation_dt = datetime.combine(raw_creation_date, time.min)
            else:
                creation_text = normalize_text(raw_creation_date)
                if creation_text:
                    for fmt in [
                        "%m/%d/%Y %I:%M:%S %p",
                        "%m/%d/%Y %I:%M %p",
                        "%m/%d/%Y %H:%M:%S",
                        "%m/%d/%Y %H:%M",
                        "%m/%d/%Y",
                        "%Y-%m-%d %H:%M:%S",
                        "%Y-%m-%d %H:%M",
                        "%Y-%m-%d",
                    ]:
                        try:
                            creation_dt = datetime.strptime(creation_text, fmt)
                            break
                        except ValueError:
                            pass

            if creation_dt is None:
                owner_ws.cell(row=row_idx, column=owner_faulty_part_identification_date_col).value = PLACEHOLDER
                owner_ws.cell(row=row_idx, column=owner_onsite_request_datetime_col).value = PLACEHOLDER
            else:
                # Faulty Part Identification Date: date only, displayed as m/d/yyyy
                fpid_cell = owner_ws.cell(row=row_idx, column=owner_faulty_part_identification_date_col)
                fpid_cell.value = creation_dt.date()
                fpid_cell.number_format = "m/d/yyyy"

                # Onsite Request Date/Time: full datetime, displayed as m/d/yyyy h:mm (24-hour)
                ord_cell = owner_ws.cell(row=row_idx, column=owner_onsite_request_datetime_col)
                ord_cell.value = creation_dt
                ord_cell.number_format = "m/d/yyyy h:mm"

        if used_masterfile:
            masterfile_matches += 1

        # Onsite Start Date/Time
        onsite_start_datetime = find_onsite_start_datetime(ticket_key, daily_ws, daily_headers)
        set_cell(owner_ws, row_idx, owner_onsite_start_datetime_col, onsite_start_datetime)

        # Onsite Finish Date/Time
        onsite_finish_datetime = find_onsite_finish_datetime(ticket_key, daily_ws, daily_headers)
        set_cell(owner_ws, row_idx, owner_onsite_finish_datetime_col, onsite_finish_datetime)

        # RMA/UPS grouped columns
        # Rule: if there was no hardware replacement, leave ALL remaining RMA/UPS columns blank.
        clear_remaining_rma_columns(owner_ws, row_idx, owner_headers)

        if normalize_text(part_serial).casefold() == NO_HARDWARE_REPLACEMENT.casefold():
            pass
        else:
            rma_entries = collect_ticket_rma_entries(
                ticket_key,
                billing_ws,
                billing_headers,
                crosship_ws,
                crosship_headers,
                daily_ws,
                daily_headers,
                onsite_ws,
                onsite_headers,
            )
            populate_rma_group_columns(owner_ws, row_idx, owner_headers, rma_entries)

        if not found_source or normalize_text(original_part_number) == PLACEHOLDER or normalize_text(original_part_serial) == PLACEHOLDER:
            no_hardware_replacement += 1
            if part_number == NO_HARDWARE_REPLACEMENT:
                part_number_cell.fill = YELLOW_HIGHLIGHT
                no_hardware_highlighted += 1
            if part_serial == NO_HARDWARE_REPLACEMENT:
                part_serial_cell.fill = YELLOW_HIGHLIGHT
                no_hardware_highlighted += 1

        if starts_with_mta_or_mtc(part_number):
            part_number_cell.fill = YELLOW_HIGHLIGHT
            mta_mtc_highlighted += 1

        if serial_count_mismatch:
            mismatch_rows.append(row_idx)

        rows_updated += 1
    # Final safety pass: any remaining XXXXXXX cells are highlighted.
    xxxxxxx_highlighted = 0
    for r in range(2, owner_ws.max_row + 1):
        for c in range(1, owner_ws.max_column + 1):
            cell = owner_ws.cell(row=r, column=c)
            if normalize_text(cell.value) == PLACEHOLDER:
                cell.fill = YELLOW_HIGHLIGHT
                xxxxxxx_highlighted += 1

    # Mismatch pass: defective serial count != new serial count (and >1 defective).
    # Apply red to the entire row, overriding any prior yellow highlights so
    # the row stands out as needing manual review.
    serial_mismatch_rows_highlighted = 0
    for r in mismatch_rows:
        for c in range(1, owner_ws.max_column + 1):
            owner_ws.cell(row=r, column=c).fill = RED_HIGHLIGHT
        serial_mismatch_rows_highlighted += 1

    owner_wb.save(owner_path)

    print(f"Owner file created/overwritten: {owner_path.name}")
    print(f"Rows in owner file: {owner_ws.max_row - 1}")
    print(f"Rows processed: {rows_updated}")
    print()
    print("Source matches for defective part fields:")
    print(f"  Masterfile rows used: {masterfile_matches}")
    print(f"  Billing rows used: {billing_matches}")
    print(f"  Crosship rows used: {crosship_matches}")
    print(f"  Daily assignments rows used: {daily_matches}")
    print(f"  Onsite inventory rows used: {onsite_matches}")
    print(f"  No hardware replacement rows: {no_hardware_replacement}")
    print()
    print("Highlighted cells:")
    print(f"  MTA/MTC/VN/18/ST part numbers: {mta_mtc_highlighted}")
    print(f"  No Hardware Replacement cells: {no_hardware_highlighted}")
    print(f"  XXXXXXX cells: {xxxxxxx_highlighted}")
    print(f"  Serial-count mismatch rows (red): {serial_mismatch_rows_highlighted}")
    print()
    print("Ticket collector run complete.")


# =========================
# Main
# =========================
def main() -> None:
    base_dir = get_script_dir()
    selected_owner = prompt_for_owner()

    owner_path, rows_found = create_owner_file(base_dir, selected_owner)
    if owner_path is None:
        return

    populate_defective_part_fields(base_dir, owner_path)


if __name__ == "__main__":
    main()
