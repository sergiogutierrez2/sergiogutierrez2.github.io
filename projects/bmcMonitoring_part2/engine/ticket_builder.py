#!/usr/bin/env python3
from typing import Dict, List


def incident_summary(incident: Dict) -> str:
    host_id = incident.get("host_id", "unknown-host")
    category = incident.get("category", "unknown")
    highest = incident.get("highest_severity", "UNKNOWN")
    problems = ", ".join(incident.get("problems_seen", []))

    return f"{highest} {category} incident on {host_id} ({problems})"


def incident_description(incident: Dict) -> str:
    lines: List[str] = []

    lines.append(f"Correlation Key: {incident.get('correlation_key')}")
    lines.append(f"Host ID: {incident.get('host_id')}")
    lines.append(f"IP Address: {incident.get('ip_address')}")
    lines.append(f"Hostname: {incident.get('hostname')}")
    lines.append(f"Category: {incident.get('category')}")
    lines.append(f"Highest Severity: {incident.get('highest_severity')}")
    lines.append(f"First Seen: {incident.get('first_seen').isoformat()}")
    lines.append(f"Last Seen: {incident.get('last_seen').isoformat()}")
    lines.append(f"Event Count: {incident.get('count')}")
    lines.append(f"Problems Seen: {', '.join(incident.get('problems_seen', []))}")
    lines.append(f"Action Hints Seen: {', '.join(incident.get('action_hints_seen', []))}")

    return "\n".join(lines)


def incident_log_section(incident: Dict) -> str:
    lines: List[str] = []
    lines.append("Recent Events:")

    events = incident.get("events", [])
    for ev in events[-5:]:
        lines.append(
            f"- {ev.get('timestamp')} | {ev.get('severity')} | "
            f"{ev.get('problem')} | {ev.get('message')}"
        )

    return "\n".join(lines)


def map_priority(incident: Dict) -> str:
    category = incident.get("category", "unknown")
    highest = incident.get("highest_severity", "UNKNOWN")

    if category == "thermal" and highest == "CRITICAL":
        return "P1"
    if highest == "CRITICAL":
        return "P2"
    if highest == "ERROR":
        return "P3"
    return "P4"


def build_ticket_payload(incident: Dict, decision: str) -> Dict:
    return {
        "source": "bmc-event-engine",
        "decision": decision,
        "priority": map_priority(incident),
        "summary": incident_summary(incident),
        "description": incident_description(incident),
        "log_section": incident_log_section(incident),
        "correlation_key": incident.get("correlation_key"),
        "host_id": incident.get("host_id"),
        "ip_address": incident.get("ip_address"),
        "hostname": incident.get("hostname"),
        "category": incident.get("category"),
        "highest_severity": incident.get("highest_severity"),
        "count": incident.get("count"),
        "first_seen": incident.get("first_seen").isoformat(),
        "last_seen": incident.get("last_seen").isoformat(),
        "problems_seen": incident.get("problems_seen", []),
    }