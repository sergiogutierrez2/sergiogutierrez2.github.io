#!/usr/bin/env python3
import os
from typing import Dict, Any

import requests


# Maps internal pipeline categories (from classifier.py) to the actual
# Category dropdown values configured on the Supermicro Ticket View in
# ServiceNow. Categories that never reach ticket creation (auth, config,
# remote_console — action_hint is always "ignore" for these) don't need
# an entry here, but are included defensively in case that ever changes.
CATEGORY_MAP = {
    "thermal": "CPU",
    "voltage": "Voltage",
    "fan": "Fan",
    "power": "PSU",
    "storage": "Storage",
    "bmc": "BMC",
    "memory": "Memory",
    "unknown": "Unknown",
    "auth": "Unknown",
    "config": "Unknown",
    "remote_console": "Unknown",
}


def map_category(category: str) -> str:
    return CATEGORY_MAP.get(category, "Unknown")


# The 8 "File Attachment"-type fields on the Supermicro Ticket View
# (incident table, Global scope). Confirmed via Form Builder > field >
# Properties panel on 2026-08-31 — these are real backend column names,
# NOT derived from the label, so don't try to guess them from the label
# again in a future session. All 8 are the same ServiceNow field type
# ("File Attachment"), which works via: (1) upload the file through the
# standard /api/now/attachment/file endpoint, creating a sys_attachment
# tied to the incident, then (2) PATCH the incident, setting the specific
# field below to that attachment's sys_id.
#
#   Label                      -> Column name
#   Syslog_BMC_Event_Logs      -> u_file_attachment_1   (IMPLEMENTED below)
#   Loki_OS_Logs                 -> u_file_attachment_2   (IMPLEMENTED below — sourced from Loki,
#                                                          which holds Promtail-on-target-node's real
#                                                          OS journal + log file output. See os_log_client.py.
#                                                          Distinct from Redfish_BMC_Event_Logs, which is
#                                                          also Loki-backed but holds BMC-side polled data.)
#   Smartctl                    -> u_file_attachment_3   (IMPLEMENTED below — sourced from Prometheus
#                                                          smartctl_exporter running on the target node's
#                                                          OS. See smart_client.py.)
#   STORCLI                     -> u_file_attachment_4   (not implemented — OS-level)
#   Redfish_BMC_Event_Logs      -> u_file_attachment_5   (IMPLEMENTED below — sourced from Loki,
#                                                          which holds bmc_collector.py's Redfish
#                                                          EventService + ipmitool SEL poll output,
#                                                          NOT OS logs. See loki_client.py.)
#   Polling Metrics              -> u_file_attachment_6   (IMPLEMENTED below — sourced from Prometheus
#                                                          node_exporter running on the target node's
#                                                          OS. See polling_client.py.)
#   GPU Logs                     -> u_file_attachment_7   (not implemented — partially BMC-visible via Redfish GPU temp sensors, detailed diag is OS-level)
#   Memtester / Mprime           -> u_file_attachment_8   (not implemented — OS-level)
FILE_ATTACHMENT_FIELDS = {
    "syslog_bmc_event_logs": "u_file_attachment_1",
    "loki_os_logs": "u_file_attachment_2",
    "smartctl": "u_file_attachment_3",
    "storcli": "u_file_attachment_4",
    "redfish_bmc_event_logs": "u_file_attachment_5",
    "polling_metrics": "u_file_attachment_6",
    "gpu_logs": "u_file_attachment_7",
    "memtester_mprime": "u_file_attachment_8",
}


class ServiceNowAdapter:
    def __init__(self) -> None:
        self.instance = os.environ["SN_INSTANCE"].rstrip("/")
        self.username = os.environ["SN_USERNAME"]
        self.password = os.environ["SN_PASSWORD"]
        self.base_url = f"{self.instance}/api/now/table/incident"
        self.attachment_url = f"{self.instance}/api/now/attachment/file"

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
            # Real dropdown value on the Supermicro Ticket View, mapped
            # from the internal pipeline category.
            "category": map_category(category),
            # Real custom fields confirmed to exist on the incident table
            # (String / IP Address types respectively).
            "u_serial_number": serial_number,
            "u_bmc_ip": ip_address,
            "impact": impact_map.get(priority, "3"),
            "urgency": urgency_map.get(priority, "3"),
            "comments": (
                f"Source=bmc-event-engine\n"
                f"CorrelationKey={correlation_key}\n"
                f"HostID={host_id}\n"
                f"IPAddress={ip_address}\n"
                f"SerialNumber={serial_number}\n"
                f"HighestSeverity={highest_severity}\n"
                f"InternalCategory={category}"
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

    def upload_attachment(
        self,
        table_sys_id: str,
        file_name: str,
        content_bytes: bytes,
        content_type: str = "text/plain",
        table_name: str = "incident",
    ) -> Dict[str, Any]:
        """
        Uploads a file and attaches it to the given record (generic,
        table-level attachment — this alone makes it show up under the
        record's paperclip icon, but NOT yet in one of the specific
        File Attachment fields — see link_attachment_to_field for that).
        """
        resp = requests.post(
            self.attachment_url,
            auth=(self.username, self.password),
            headers={
                "Content-Type": content_type,
                "Accept": "application/json",
            },
            params={
                "table_name": table_name,
                "table_sys_id": table_sys_id,
                "file_name": file_name,
            },
            data=content_bytes,
            timeout=30,
        )
        resp.raise_for_status()
        return resp.json().get("result", {})

    def link_attachment_to_field(
        self,
        table_sys_id: str,
        field_name: str,
        attachment_sys_id: str,
        table_name: str = "incident",
    ) -> None:
        """
        Points a specific "File Attachment"-type field at an already
        uploaded attachment's sys_id.
        """
        resp = requests.patch(
            f"{self.instance}/api/now/table/{table_name}/{table_sys_id}",
            auth=(self.username, self.password),
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
            json={field_name: attachment_sys_id},
            timeout=20,
        )
        resp.raise_for_status()

    def attach_syslog_log(
        self,
        incident_sys_id: str,
        log_text: str,
        file_name: str = "syslog_bmc_event.txt",
    ) -> str:
        """
        Uploads log_text as a .txt file and links it to the
        Syslog_BMC_Event_Logs field (u_file_attachment_1).
        Returns the new attachment's sys_id.
        """
        attachment = self.upload_attachment(
            incident_sys_id,
            file_name,
            log_text.encode("utf-8"),
        )
        attachment_sys_id = attachment.get("sys_id")
        if attachment_sys_id:
            self.link_attachment_to_field(
                incident_sys_id,
                FILE_ATTACHMENT_FIELDS["syslog_bmc_event_logs"],
                attachment_sys_id,
            )
        return attachment_sys_id

    def attach_redfish_log(
        self,
        incident_sys_id: str,
        log_text: str,
        file_name: str = "redfish_bmc_event.txt",
    ) -> str:
        """
        Uploads log_text as a .txt file and links it to the
        Redfish_BMC_Event_Logs field (u_file_attachment_5).
        Returns the new attachment's sys_id.

        Mirrors attach_syslog_log() exactly — same upload_attachment +
        link_attachment_to_field pattern, different target field. The
        log_text passed in comes from loki_client.query_loki_for_bmc(),
        which pulls bmc_collector.py's Redfish EventService + ipmitool
        SEL poll output out of Loki for the incident's time window.
        """
        attachment = self.upload_attachment(
            incident_sys_id,
            file_name,
            log_text.encode("utf-8"),
        )
        attachment_sys_id = attachment.get("sys_id")
        if attachment_sys_id:
            self.link_attachment_to_field(
                incident_sys_id,
                FILE_ATTACHMENT_FIELDS["redfish_bmc_event_logs"],
                attachment_sys_id,
            )
        return attachment_sys_id

    def attach_smartctl_log(
        self,
        incident_sys_id: str,
        log_text: str,
        file_name: str = "smartctl_metrics.txt",
    ) -> str:
        """
        Uploads log_text as a .txt file and links it to the
        Smartctl field (u_file_attachment_3).
        Returns the new attachment's sys_id.

        Mirrors attach_syslog_log()/attach_redfish_log() exactly — same
        upload_attachment + link_attachment_to_field pattern, different
        target field. The log_text passed in comes from
        smart_client.query_smart_for_bmc(), which pulls SMART/NVMe health
        metrics out of Prometheus (scraped from smartctl_exporter running
        on the target node's OS) as of the incident's timestamp.
        """
        attachment = self.upload_attachment(
            incident_sys_id,
            file_name,
            log_text.encode("utf-8"),
        )
        attachment_sys_id = attachment.get("sys_id")
        if attachment_sys_id:
            self.link_attachment_to_field(
                incident_sys_id,
                FILE_ATTACHMENT_FIELDS["smartctl"],
                attachment_sys_id,
            )
        return attachment_sys_id

    def attach_polling_metrics_log(
        self,
        incident_sys_id: str,
        log_text: str,
        file_name: str = "polling_metrics.txt",
    ) -> str:
        """
        Uploads log_text as a .txt file and links it to the
        Polling Metrics field (u_file_attachment_6).
        Returns the new attachment's sys_id.

        Mirrors the other attach_* methods exactly — same
        upload_attachment + link_attachment_to_field pattern, different
        target field. The log_text passed in comes from
        polling_client.query_polling_metrics_for_bmc(), which pulls
        aggregate OS-level health metrics (CPU/memory/disk/load) out of
        Prometheus (scraped from node_exporter running on the target
        node's OS) as of the incident's timestamp.
        """
        attachment = self.upload_attachment(
            incident_sys_id,
            file_name,
            log_text.encode("utf-8"),
        )
        attachment_sys_id = attachment.get("sys_id")
        if attachment_sys_id:
            self.link_attachment_to_field(
                incident_sys_id,
                FILE_ATTACHMENT_FIELDS["polling_metrics"],
                attachment_sys_id,
            )
        return attachment_sys_id

    def attach_os_log(
        self,
        incident_sys_id: str,
        log_text: str,
        file_name: str = "os_logs.txt",
    ) -> str:
        """
        Uploads log_text as a .txt file and links it to the
        Loki_OS_Logs field (u_file_attachment_2).
        Returns the new attachment's sys_id.

        Mirrors the other attach_* methods exactly — same
        upload_attachment + link_attachment_to_field pattern, different
        target field. The log_text passed in comes from
        os_log_client.query_os_logs_for_bmc(), which pulls real
        target-node OS logs (systemd journal + /var/log/*.log, shipped
        by Promtail running ON the target node) out of Loki for the
        incident's time window. This is genuinely OS-level, unlike
        attach_redfish_log() which is also Loki-backed but holds
        BMC-side polled data (bmc_collector.py), not OS activity.
        """
        attachment = self.upload_attachment(
            incident_sys_id,
            file_name,
            log_text.encode("utf-8"),
        )
        attachment_sys_id = attachment.get("sys_id")
        if attachment_sys_id:
            self.link_attachment_to_field(
                incident_sys_id,
                FILE_ATTACHMENT_FIELDS["loki_os_logs"],
                attachment_sys_id,
            )
        return attachment_sys_id
