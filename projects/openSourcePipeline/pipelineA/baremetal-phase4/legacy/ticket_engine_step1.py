#!/usr/bin/env python3
import json
from pathlib import Path
from typing import Dict, Generator, List, Optional
from classifier import classify_event
from correlator import correlate_events
from rules import decide_incident_action
import json
from ticket_builder import build_ticket_payload
from servicenow_adapter import ServiceNowAdapter

BASE_DIR = Path("/var/log/bmc-events")


def discover_event_files(base_dir: Path) -> List[Path]:
    """
    Find all .jsonl files under /var/log/bmc-events/<host_dir>/YYYY-MM-DD.jsonl
    """
    if not base_dir.exists():
        return []

    return sorted(
        p for p in base_dir.glob("*/*.jsonl")
        if p.is_file()
    )


def parse_pretty_json_objects(file_path: Path) -> Generator[Dict, None, None]:
    """
    Parse files that contain pretty-printed JSON objects separated by blank lines.

    Example file shape:
      {
        "timestamp": "...",
        ...
      }

      {
        "timestamp": "...",
        ...
      }
    """
    buffer: List[str] = []
    brace_depth = 0
    inside_object = False

    with file_path.open("r", encoding="utf-8") as f:
        for raw_line in f:
            line = raw_line.rstrip("\n")

            # Ignore empty lines between objects if we're not inside one.
            if not inside_object and not line.strip():
                continue

            if "{" in line and not inside_object:
                inside_object = True

            if inside_object:
                buffer.append(raw_line)
                brace_depth += line.count("{")
                brace_depth -= line.count("}")

                if brace_depth == 0:
                    blob = "".join(buffer).strip()
                    buffer.clear()
                    inside_object = False

                    if not blob or blob.strip() == "":
                        continue

                    try:
                        event = json.loads(blob)
                        yield event
                    except json.JSONDecodeError as e:
                        print(f"[WARN] Failed to parse JSON in {file_path}: {e}")

    if buffer:
        print(f"[WARN] Incomplete JSON object at end of file: {file_path}")


def validate_event(event: Dict, file_path: Path) -> Optional[Dict]:
    """
    Basic validation for the fields your gateway writes:
    timestamp, IP_Address, hostname, severity, facility, message, SerialNumber
    """
    required = [
        "timestamp",
        "IP_Address",
        "hostname",
        "severity",
        "facility",
        "message",
        "SerialNumber",
    ]

    missing = [key for key in required if key not in event]
    if missing:
        print(f"[WARN] Skipping event in {file_path}; missing keys: {missing}")
        return None

    return event


def iter_events(base_dir: Path) -> Generator[Dict, None, None]:
    """
    Yield validated events from all discovered files.
    """
    for file_path in discover_event_files(base_dir):
        for event in parse_pretty_json_objects(file_path):
            validated = validate_event(event, file_path)
            if validated is not None:
                yield validated


def main() -> None:
    event_classified_pairs = []

    for event in iter_events(BASE_DIR):
        classified = classify_event(event)
        event_classified_pairs.append({
            "event": event,
            "classified": classified,
        })

    incidents = correlate_events(event_classified_pairs)

    ticket_candidates = []
    review_candidates = []

    for incident in incidents:
        decision = decide_incident_action(incident)

        if decision == "CREATE_TICKET":
            ticket_candidates.append(build_ticket_payload(incident, decision))
        elif decision == "REVIEW":
            review_candidates.append(build_ticket_payload(incident, decision))

    print("=== CREATE_TICKET CANDIDATES ===")
    for i, payload in enumerate(ticket_candidates[:1], start=1):
        print(f"\n[TICKET {i}]")
        print(json.dumps(payload, indent=2))

    print("\n=== REVIEW CANDIDATES ===")
    for i, payload in enumerate(review_candidates, start=1):
        print(f"\n[REVIEW {i}]")
        print(json.dumps(payload, indent=2))

    if ticket_candidates:
        adapter = ServiceNowAdapter()
        print("\n=== SENDING TO SERVICENOW ===")
        for i, payload in enumerate(ticket_candidates, start=1):
            try:
                result = adapter.create_incident(payload)
                print(
                    f"[SENT {i}] "
                    f"incident_number={result.get('number')} "
                    f"sys_id={result.get('sys_id')}"
                )
            except Exception as e:
                print(f"[ERROR {i}] {e}")

    print(f"\nDone. {len(ticket_candidates)} tickets, {len(review_candidates)} reviews.")


if __name__ == "__main__":
    main()