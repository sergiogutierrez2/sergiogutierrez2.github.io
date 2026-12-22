#!/usr/bin/env python3
from datetime import datetime, timedelta, timezone
from typing import Dict, List


SEVERITY_RANK = {
    "DEBUG": 10,
    "INFO": 20,
    "WARNING": 30,
    "ERROR": 40,
    "CRITICAL": 50,
    "UNKNOWN": 0,
}

INCIDENT_GAP_BY_CATEGORY_MINUTES = {
    "thermal": 120,          # 2 hours
    "power": 1440,           # 1 day
    "bmc": 1440,             # 1 day
    "auth": 10080,           # 1 week
    "config": 10080,         # 1 week
    "remote_console": 10080, # 1 week
    "unknown": 1440,         # 1 day
}


def parse_timestamp(ts: str) -> datetime:
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except Exception:
        return datetime.now(timezone.utc)


def severity_rank(sev: str) -> int:
    return SEVERITY_RANK.get((sev or "").upper(), 0)


def incident_gap_for_category(category: str) -> timedelta:
    minutes = INCIDENT_GAP_BY_CATEGORY_MINUTES.get(category, 1440)
    return timedelta(minutes=minutes)


def build_base_key(event: Dict, classified: Dict) -> str:
    host_id = (
        event.get("SerialNumber")
        or event.get("IP_Address")
        or event.get("hostname")
        or "unknown-host"
    )
    category = classified.get("category", "unknown")
    return f"{host_id}:{category}"


def update_incident(incident: Dict, event: Dict, classified: Dict) -> None:
    event_time = parse_timestamp(event.get("timestamp", ""))

    incident["count"] += 1
    incident["last_seen"] = max(incident["last_seen"], event_time)

    sev = classified.get("normalized_severity", "UNKNOWN")
    if severity_rank(sev) > severity_rank(incident["highest_severity"]):
        incident["highest_severity"] = sev

    problem = classified.get("problem", "unknown")
    if problem not in incident["problems_seen"]:
        incident["problems_seen"].append(problem)

    action_hint = classified.get("action_hint", "ignore")
    if action_hint not in incident["action_hints_seen"]:
        incident["action_hints_seen"].append(action_hint)

    incident["events"].append({
        "timestamp": event.get("timestamp"),
        "severity": sev,
        "problem": problem,
        "message": event.get("message", ""),
    })


def create_incident(base_key: str, sequence_num: int, event: Dict, classified: Dict) -> Dict:
    event_time = parse_timestamp(event.get("timestamp", ""))

    return {
        "base_key": base_key,
        "sequence_num": sequence_num,
        "correlation_key": f"{base_key}#{sequence_num}",
        "host_id": event.get("SerialNumber") or event.get("IP_Address") or event.get("hostname") or "unknown-host",
        "ip_address": event.get("IP_Address"),
        "hostname": event.get("hostname"),
        "category": classified.get("category", "unknown"),
        "first_seen": event_time,
        "last_seen": event_time,
        "count": 1,
        "highest_severity": classified.get("normalized_severity", "UNKNOWN"),
        "problems_seen": [classified.get("problem", "unknown")],
        "action_hints_seen": [classified.get("action_hint", "ignore")],
        "events": [{
            "timestamp": event.get("timestamp"),
            "severity": classified.get("normalized_severity", "UNKNOWN"),
            "problem": classified.get("problem", "unknown"),
            "message": event.get("message", ""),
        }],
    }


def correlate_events(event_classified_pairs: List[Dict]) -> List[Dict]:
    sorted_pairs = sorted(
        event_classified_pairs,
        key=lambda pair: parse_timestamp(pair["event"].get("timestamp", ""))
    )

    incidents: List[Dict] = []
    latest_incident_by_base_key: Dict[str, Dict] = {}
    incident_seq_by_base_key: Dict[str, int] = {}

    for pair in sorted_pairs:
        event = pair["event"]
        classified = pair["classified"]
        event_time = parse_timestamp(event.get("timestamp", ""))

        base_key = build_base_key(event, classified)
        current_incident = latest_incident_by_base_key.get(base_key)

        if current_incident is None:
            seq = 1
            incident_seq_by_base_key[base_key] = seq
            new_incident = create_incident(base_key, seq, event, classified)
            incidents.append(new_incident)
            latest_incident_by_base_key[base_key] = new_incident
            continue

        last_seen = current_incident["last_seen"]
        category = classified.get("category", "unknown")
        gap = incident_gap_for_category(category)

        if event_time - last_seen > gap:
            seq = incident_seq_by_base_key.get(base_key, 1) + 1
            incident_seq_by_base_key[base_key] = seq
            new_incident = create_incident(base_key, seq, event, classified)
            incidents.append(new_incident)
            latest_incident_by_base_key[base_key] = new_incident
        else:
            update_incident(current_incident, event, classified)

    incidents.sort(key=lambda x: x["first_seen"])
    return incidents