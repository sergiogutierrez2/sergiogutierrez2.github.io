#!/usr/bin/env python3
import os
from typing import Dict, Any

import requests


class ServiceNowAdapter:
    def __init__(self) -> None:
        self.instance = os.environ["SN_INSTANCE"].rstrip("/")
        self.username = os.environ["SN_USERNAME"]
        self.password = os.environ["SN_PASSWORD"]
        self.base_url = f"{self.instance}/api/now/table/incident"

    def build_incident_body(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        summary = payload["summary"]
        description = payload["description"]
        priority = payload["priority"]
        correlation_key = payload["correlation_key"]
        category = payload["category"]
        host_id = payload["host_id"]
        ip_address = payload.get("ip_address")
        highest_severity = payload.get("highest_severity")
        serial_number = payload.get("serial_number")

        urgency_map = {"P1": "1", "P2": "2", "P3": "3", "P4": "3"}
        impact_map = {"P1": "1", "P2": "2", "P3": "2", "P4": "3"}

        return {
            "short_description": summary,
            "description": description,
            "category": "hardware",
            "subcategory": category,
            "impact": impact_map.get(priority, "3"),
            "urgency": urgency_map.get(priority, "3"),
            "u_correlation_key": correlation_key,
            "u_host_id": host_id,
            "u_ip_address": ip_address,
            "u_event_count": str(payload.get("count")),
            "u_source_engine": payload.get("source"),
            "u_highest_severity": highest_severity,
            "u_log_section": payload.get("log_section"),
            "u_serial_number": serial_number,
            "comments": (
                f"Source=bmc-event-engine\n"
                f"CorrelationKey={correlation_key}\n"
                f"HostID={host_id}\n"
                f"IPAddress={ip_address}\n"
                f"SerialNumber={serial_number}\n"
                f"HighestSeverity={highest_severity}"
            ),
        }

    def create_incident(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        body = self.build_incident_body(payload)

        resp = requests.post(
            self.base_url,
            auth=(self.username, self.password),
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
            json=body,
            timeout=20,
        )
        resp.raise_for_status()

        data = resp.json().get("result", {})
        return {
            "sys_id": data.get("sys_id"),
            "number": data.get("number"),
            "state": data.get("state"),
            "short_description": data.get("short_description"),
            "link": data.get("link"),
        }

    def append_work_note(self, sys_id: str, note_text: str) -> None:
        resp = requests.patch(
            f"{self.base_url}/{sys_id}",
            auth=(self.username, self.password),
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
            json={"work_notes": note_text},
            timeout=20,
        )
        resp.raise_for_status()