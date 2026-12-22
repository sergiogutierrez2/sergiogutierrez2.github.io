#!/usr/bin/env python3

import json
import time
import subprocess
from pathlib import Path

import requests
import urllib3


# --------------------------------------------------
# Configuration
# --------------------------------------------------

CREDENTIALS_FILE = Path(
    "/etc/bmc-collector/credentials.json"
)

LOG_DIR = Path("/var/log")

STATE_DIR = Path(
    "/var/lib/bmc-collector"
)

POLL_INTERVAL = 60

REDFISH_BASE_PATH = (
    "/redfish/v1/Systems/1"
    "/LogServices/Log1/Entries"
)


# --------------------------------------------------
# TLS warning
# --------------------------------------------------

urllib3.disable_warnings(
    urllib3.exceptions.InsecureRequestWarning
)


# --------------------------------------------------
# Credentials
# --------------------------------------------------

def load_credentials():
    with CREDENTIALS_FILE.open("r") as f:
        return json.load(f)


# --------------------------------------------------
# Redfish state handling
# --------------------------------------------------

def state_file(server):
    return (
        STATE_DIR /
        f"{server}-state.json"
    )


def load_state(server):
    file = state_file(server)

    if not file.exists():
        return {
            "last_event_id": None
        }

    try:
        with file.open("r") as f:
            return json.load(f)

    except Exception:
        return {
            "last_event_id": None
        }


def save_state(server, last_event_id):
    file = state_file(server)

    file.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    temp_file = file.with_suffix(".tmp")

    with temp_file.open("w") as f:
        json.dump(
            {
                "last_event_id": last_event_id
            },
            f
        )

    temp_file.replace(file)


# --------------------------------------------------
# IPMI SEL state handling
# --------------------------------------------------

def ipmi_state_file(server):
    return (
        STATE_DIR /
        f"{server}-ipmi-state.json"
    )


def load_ipmi_state(server):
    file = ipmi_state_file(server)

    if not file.exists():
        return {
            "last_sel_id": None
        }

    try:
        with file.open("r") as f:
            return json.load(f)

    except Exception:
        return {
            "last_sel_id": None
        }


def save_ipmi_state(server, last_sel_id):
    file = ipmi_state_file(server)

    file.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    temp_file = file.with_suffix(".tmp")

    with temp_file.open("w") as f:
        json.dump(
            {
                "last_sel_id": last_sel_id
            },
            f
        )

    temp_file.replace(file)


# --------------------------------------------------
# Retrieve BMC Redfish events
# --------------------------------------------------

def get_events(
    bmc_ip,
    username,
    password
):

    collection_url = (
        f"https://{bmc_ip}"
        f"{REDFISH_BASE_PATH}"
    )

    response = requests.get(
        collection_url,
        auth=(username, password),
        verify=False,
        timeout=30
    )

    response.raise_for_status()

    data = response.json()

    members = data.get(
        "Members",
        []
    )

    events = []

    for member in members:

        # BMC returned a complete event.
        if member.get("Id") is not None:

            events.append(member)
            continue

        # BMC returned only @odata.id.
        entry_path = member.get(
            "@odata.id"
        )

        if not entry_path:
            continue

        if entry_path.startswith("http"):
            entry_url = entry_path
        else:
            entry_url = (
                f"https://{bmc_ip}"
                f"{entry_path}"
            )

        try:

            entry_response = requests.get(
                entry_url,
                auth=(username, password),
                verify=False,
                timeout=30
            )

            entry_response.raise_for_status()

            event = entry_response.json()

            events.append(event)

        except requests.exceptions.RequestException as e:

            print(
                f"{bmc_ip}: Failed to retrieve "
                f"{entry_path}: {e}"
            )

    return events


# --------------------------------------------------
# Write Redfish event
# --------------------------------------------------

def write_event(
    event,
    bmc_ip,
    server
):

    log_file = (
        LOG_DIR /
        f"bmc-health-{server}.log"
    )

    log_file.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    oem = event.get(
        "Oem",
        {}
    )

    supermicro = oem.get(
        "Supermicro",
        {}
    )

    severity = (
        event.get("Severity")
        or supermicro.get("Severity")
        or "Info"
    )

    event_data = {
        "timestamp": event.get("Created"),
        "bmc": bmc_ip,
        "server": server,
        "event_id": event.get("Id"),
        "entry_type": event.get("EntryType"),
        "severity": severity,
        "entry_code": event.get("EntryCode"),
        "sensor_type": event.get("SensorType"),
        "sensor_number": event.get("SensorNumber"),
        "message": event.get("Message"),
        "message_id": event.get("MessageId"),
        "source": "redfish"
    }

    raw_event = supermicro.get(
        "RawEventData",
        {}
    )

    if raw_event:

        event_data["sensor_name"] = (
            raw_event.get("SensorName")
        )

        event_data["event_dir_type"] = (
            raw_event.get("EventDirandType")
        )

    # Write exactly once.
    with log_file.open("a") as f:

        f.write(
            json.dumps(
                event_data,
                separators=(",", ":")
            )
            + "\n"
        )


# --------------------------------------------------
# Retrieve IPMI SEL
# --------------------------------------------------

def parse_sel_id(value):

    if value is None:
        return None

    value = str(value).strip().lower()

    try:
        return int(value, 16)

    except ValueError:
        return None


def get_ipmi_sel(
    bmc_ip,
    username,
    password
):

    command = [
        "/usr/bin/ipmitool",
        "-I",
        "lanplus",
        "-H",
        bmc_ip,
        "-U",
        username,
        "-P",
        password,
        "sel",
        "elist"
    ]

    try:

        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=60
        )

        if result.returncode != 0:

            print(
                f"{bmc_ip}: "
                f"IPMI SEL error: "
                f"{result.stderr.strip()}"
            )

            return []

        events = []

        for line in result.stdout.splitlines():

            line = line.strip()

            if not line:
                continue

            parts = [
                p.strip()
                for p in line.split("|")
            ]

            if len(parts) < 6:
                continue

            # IPMI SEL IDs are hexadecimal.
            # Examples:
            # 7 -> 7
            # 9 -> 9
            # a -> 10
            # b -> 11
            # c -> 12

            sel_id = parse_sel_id(parts[0])

            if sel_id is None:
                continue

            # Typical ipmitool output:
            #
            # ID | Date | Time | Sensor |
            # Event | State | Detail
            #
            # Example:
            #
            # a | 08/13/2026 | 02:46:01 PM PDT |
            # Temperature CPU1VRM1 Temp |
            # Upper Critical going high | Asserted |
            # Reading 44 > Threshold 36 degrees C

            timestamp = " ".join(
                parts[1:3]
            )

            sensor = (
                parts[3]
                if len(parts) > 3
                else ""
            )

            event_name = (
                parts[4]
                if len(parts) > 4
                else ""
            )

            state = (
                parts[5]
                if len(parts) > 5
                else ""
            )

            detail = (
                parts[6]
                if len(parts) > 6
                else ""
            )

            events.append(
                {
                    "sel_id": sel_id,
                    "timestamp": timestamp,
                    "sensor": sensor,
                    "event": event_name,
                    "state": state,
                    "detail": detail
                }
            )

        return events

    except subprocess.TimeoutExpired:

        print(
            f"{bmc_ip}: "
            "IPMI SEL command timed out"
        )

        return []

    except Exception as e:

        print(
            f"{bmc_ip}: "
            f"IPMI SEL exception: {e}"
        )

        return []



# --------------------------------------------------
# Classify IPMI severity
# --------------------------------------------------

def classify_ipmi_severity(
    event_name,
    state,
    detail
):

    text = " ".join(
        [
            event_name or "",
            state or "",
            detail or ""
        ]
    ).lower()

    # Actual severe hardware conditions.
    if any(
        keyword in text
        for keyword in [
            "non-recoverable",
            "critical",
            "failure",
            "fatal"
        ]
    ):
        return "Critical"

    # Warnings and state changes.
    if any(
        keyword in text
        for keyword in [
            "warning",
            "throttled",
            "asserted"
        ]
    ):
        return "Warning"

    return "Info"


# --------------------------------------------------
# Write IPMI SEL event
# --------------------------------------------------

def write_ipmi_event(
    event,
    bmc_ip,
    server
):

    log_file = (
        LOG_DIR /
        f"bmc-health-{server}.log"
    )

    severity = classify_ipmi_severity(
        event["event"],
        event["state"],
        event["detail"]
    )

    message_parts = [
        event["event"],
        event["state"]
    ]

    if event["detail"]:

        message_parts.append(
            event["detail"]
        )

    event_data = {
        "timestamp": event["timestamp"],
        "bmc": bmc_ip,
        "server": server,
        "event_id": str(event["sel_id"]),
        "entry_type": "IPMI_SEL",
        "severity": severity,
        "entry_code": None,
        "sensor_type": event["sensor"],
        "sensor_number": None,
        "message": " | ".join(
            message_parts
        ),
        "message_id": None,
        "source": "ipmi_sel"
    }

    with log_file.open("a") as f:

        f.write(
            json.dumps(
                event_data,
                separators=(",", ":")
            )
            + "\n"
        )


# --------------------------------------------------
# Collect one BMC
# --------------------------------------------------

def collect_bmc(
    bmc_ip,
    config
):

    server = config["name"]

    username = config["username"]
    password = config["password"]

    print(
        f"Checking BMC {bmc_ip} "
        f"({server})..."
    )

    # ==================================================
    # Redfish collection
    # ==================================================

    try:

        events = get_events(
            bmc_ip,
            username,
            password
        )

        print(
            f"{server}: "
            f"Retrieved {len(events)} events"
        )

        state = load_state(server)

        last_event_id = state.get(
            "last_event_id"
        )

        normalized = []

        for event in events:

            event_id = event.get("Id")

            try:
                numeric_id = int(
                    event_id
                )

            except (
                TypeError,
                ValueError
            ):

                numeric_id = None

            normalized.append(
                (
                    numeric_id,
                    event
                )
            )

        numeric_ids = [
            item[0]
            for item in normalized
            if item[0] is not None
        ]

        current_max_id = (
            max(numeric_ids)
            if numeric_ids
            else None
        )

        # First Redfish run.
        if last_event_id is None:

            print(
                f"{server}: "
                "First Redfish run - "
                "importing existing events"
            )

            for numeric_id, event in normalized:

                write_event(
                    event,
                    bmc_ip,
                    server
                )

            if current_max_id is not None:

                save_state(
                    server,
                    current_max_id
                )

            print(
                f"{server}: "
                f"Imported {len(events)} Redfish events"
            )

        # Redfish event ID wrapped.
        elif (
            current_max_id is not None
            and current_max_id < last_event_id
        ):

            print(
                f"{server}: "
                "Redfish event ID wrap detected"
            )

            for numeric_id, event in normalized:

                write_event(
                    event,
                    bmc_ip,
                    server
                )

            save_state(
                server,
                current_max_id
            )

        # Incremental Redfish collection.
        else:

            new_events = 0
            newest_id = last_event_id

            for numeric_id, event in normalized:

                if numeric_id is None:
                    continue

                if numeric_id > last_event_id:

                    write_event(
                        event,
                        bmc_ip,
                        server
                    )

                    new_events += 1

                    if numeric_id > newest_id:

                        newest_id = numeric_id

            if newest_id != last_event_id:

                save_state(
                    server,
                    newest_id
                )

            print(
                f"{server}: "
                f"New Redfish events: "
                f"{new_events}"
            )

    except Exception as e:

        print(
            f"{server}: "
            f"Redfish collection error: {e}"
        )

    # ==================================================
    # IPMI SEL collection
    # ==================================================

    try:

        ipmi_events = get_ipmi_sel(
            bmc_ip,
            username,
            password
        )

        print(
            f"{server}: "
            f"Retrieved {len(ipmi_events)} IPMI SEL events"
        )

        ipmi_state = load_ipmi_state(
            server
        )

        last_sel_id = ipmi_state.get(
            "last_sel_id"
        )

        numeric_sel_ids = [
            event["sel_id"]
            for event in ipmi_events
            if event.get("sel_id") is not None
        ]

        current_max_sel_id = (
            max(numeric_sel_ids)
            if numeric_sel_ids
            else None
        )

        # First IPMI run.
        if last_sel_id is None:

            print(
                f"{server}: "
                "First IPMI SEL run - "
                "importing existing SEL events"
            )

            for event in ipmi_events:

                write_ipmi_event(
                    event,
                    bmc_ip,
                    server
                )

            if current_max_sel_id is not None:

                save_ipmi_state(
                    server,
                    current_max_sel_id
                )

            print(
                f"{server}: "
                f"Imported {len(ipmi_events)} IPMI SEL events"
            )

        # IPMI SEL ID wrapped or SEL was cleared.
        elif (
            current_max_sel_id is not None
            and current_max_sel_id < last_sel_id
        ):

            print(
                f"{server}: "
                "IPMI SEL ID wrap/clear detected"
            )

            for event in ipmi_events:

                write_ipmi_event(
                    event,
                    bmc_ip,
                    server
                )

            save_ipmi_state(
                server,
                current_max_sel_id
            )

        # Incremental IPMI collection.
        else:

            new_sel_events = 0
            newest_sel_id = last_sel_id

            for event in ipmi_events:

                sel_id = event.get(
                    "sel_id"
                )

                if sel_id is None:
                    continue

                if sel_id > last_sel_id:

                    write_ipmi_event(
                        event,
                        bmc_ip,
                        server
                    )

                    new_sel_events += 1

                    if sel_id > newest_sel_id:

                        newest_sel_id = sel_id

            if newest_sel_id != last_sel_id:

                save_ipmi_state(
                    server,
                    newest_sel_id
                )

            print(
                f"{server}: "
                f"New IPMI SEL events: "
                f"{new_sel_events}"
            )

    except Exception as e:

        print(
            f"{server}: "
            f"IPMI collection error: {e}"
        )


# --------------------------------------------------
# Main collection cycle
# --------------------------------------------------

def collect_all():

    credentials = load_credentials()

    for bmc_ip, config in credentials.items():

        try:

            collect_bmc(
                bmc_ip,
                config
            )

        except Exception as e:

            print(
                f"{bmc_ip}: "
                f"Unexpected collector error: {e}"
            )


# --------------------------------------------------
# Main
# --------------------------------------------------

def main():

    print(
        "=================================================="
    )

    print(
        "Supermicro BMC Health Event Collector"
    )

    print(
        "=================================================="
    )

    print(
        f"Poll interval: {POLL_INTERVAL}s"
    )

    while True:

        collect_all()

        time.sleep(
            POLL_INTERVAL
        )


if __name__ == "__main__":

    try:
        main()

    except KeyboardInterrupt:

        print(
            "\nCollector stopped."
        )
