#!/usr/bin/env python3
import json
from pathlib import Path
from typing import Dict, Generator, List, Optional


def discover_event_files(base_dir: Path) -> List[Path]:
    if not base_dir.exists():
        return []

    return sorted(
        p for p in base_dir.glob("*/*.jsonl")
        if p.is_file()
    )


def parse_pretty_json_objects(file_path: Path) -> Generator[Dict, None, None]:
    buffer: List[str] = []
    brace_depth = 0
    inside_object = False

    with file_path.open("r", encoding="utf-8") as f:
        for raw_line in f:
            line = raw_line.rstrip("\n")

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

                    if not blob:
                        continue

                    try:
                        yield json.loads(blob)
                    except json.JSONDecodeError:
                        # Keep behavior tolerant for partial writes / malformed chunks.
                        continue


def validate_event(event: Dict, file_path: Path) -> Optional[Dict]:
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
        return None

    return event


def iter_events(base_dir: Path) -> Generator[Dict, None, None]:
    for file_path in discover_event_files(base_dir):
        for event in parse_pretty_json_objects(file_path):
            validated = validate_event(event, file_path)
            if validated is not None:
                yield validated