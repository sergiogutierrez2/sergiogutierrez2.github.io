#!/usr/bin/env python3
from typing import Dict


def decide_incident_action(incident: Dict) -> str:
    """
    Decide what should happen with this incident candidate.

    Returns one of:
      - CREATE_TICKET
      - IGNORE
      - REVIEW
    """
    category = incident.get("category", "unknown")
    highest = incident.get("highest_severity", "UNKNOWN")
    problems = set(incident.get("problems_seen", []))
    hints = set(incident.get("action_hints_seen", []))

    # Strong ticket candidates
    if category == "thermal" and highest == "CRITICAL":
        return "CREATE_TICKET"

    if highest in {"CRITICAL", "ERROR"} and "ticket" in hints:
        return "CREATE_TICKET"

    # Things we know are noise / operational logging
    if category in {"config", "auth", "remote_console", "bmc"}:
        return "IGNORE"

    # Power events may matter later, but for now keep conservative
    if category == "power":
        return "REVIEW"

    # Unknown informational events are usually not worth ticketing
    if highest == "INFO":
        return "IGNORE"

    # Warning-ish / ambiguous / future categories
    return "REVIEW"