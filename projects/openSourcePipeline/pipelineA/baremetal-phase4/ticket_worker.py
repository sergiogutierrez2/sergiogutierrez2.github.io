#!/usr/bin/env python3
import argparse
import hashlib
import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, List

from classifier import classify_event
from correlator import build_base_key, incident_gap_for_category, parse_timestamp, severity_rank
from event_reader import iter_events
from loki_client import query_loki_for_bmc
from smart_client import query_smart_for_bmc
from polling_client import query_polling_metrics_for_bmc
from os_log_client import query_os_logs_for_bmc
from rules import decide_incident_action
from servicenow_adapter import ServiceNowAdapter
from state_store import StateStore

BASE_DIR = Path("/var/log/bmc-events")


def configure_logging() -> None:
    level = os.environ.get("LOG_LEVEL", "INFO").upper()
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s %(levelname)s %(message)s",
    )


def hash_event(event: Dict[str, Any]) -> str:
    parts = [
        event.get("timestamp", ""),
        event.get("SerialNumber") or "",
        event.get("IP_Address", ""),
        event.get("hostname", ""),
        event.get("severity", ""),
        event.get("facility", ""),
        event.get("message", ""),
    ]
    material = "|".join(parts).encode("utf-8", errors="ignore")
    return hashlib.sha256(material).hexdigest()


def make_incident_stub(event: Dict[str, Any], classified: Dict[str, Any], base_key: str, sequence_num: int) -> Dict[str, Any]:
    event_ts = parse_timestamp(event["timestamp"])
    serial_number = (event.get("SerialNumber") or "").strip() or None
    host_id = serial_number or event.get("IP_Address") or event.get("hostname") or "unknown-host"

    return {
        "base_key": base_key,
        "sequence_num": sequence_num,
        "correlation_key": f"{base_key}#{sequence_num}",
        "source": "bmc-event-engine",
        "serial_number": serial_number,
        "host_id": host_id,
        "ip_address": event.get("IP_Address"),
        "hostname": event.get("hostname"),
        "category": classified.get("category", "unknown"),
        "highest_severity": classified.get("normalized_severity", "UNKNOWN"),
        "count": 1,
        "first_seen": event_ts.isoformat(),
        "last_seen": event_ts.isoformat(),
        "problems_seen": [classified.get("problem", "unknown")],
        "action_hints_seen": [classified.get("action_hint", "ignore")],
        "summary": f"{classified.get('normalized_severity', 'UNKNOWN')} {classified.get('category', 'unknown')} incident on {host_id} ({classified.get('problem', 'unknown')})",
        "description": "\n".join([
            f"Correlation Key: {base_key}#{sequence_num}",
            f"Serial Number: {serial_number}",
            f"Host ID: {host_id}",
            f"IP Address: {event.get('IP_Address')}",
            f"Hostname: {event.get('hostname')}",
            f"Category: {classified.get('category', 'unknown')}",
            f"Highest Severity: {classified.get('normalized_severity', 'UNKNOWN')}",
            f"First Seen: {event_ts.isoformat()}",
            f"Last Seen: {event_ts.isoformat()}",
            f"Event Count: 1",
            f"Problems Seen: {classified.get('problem', 'unknown')}",
            f"Action Hints Seen: {classified.get('action_hint', 'ignore')}",
        ]),
        "log_section": "\n".join([
            "Recent Events:",
            f"- {event.get('timestamp')} | {classified.get('normalized_severity', 'UNKNOWN')} | {classified.get('problem', 'unknown')} | {event.get('message', '')}",
        ]),
        "priority": map_priority(classified.get("category", "unknown"), classified.get("normalized_severity", "UNKNOWN")),
    }


def map_priority(category: str, highest_severity: str) -> str:
    if category == "thermal" and highest_severity == "CRITICAL":
        return "P1"
    if highest_severity == "CRITICAL":
        return "P2"
    if highest_severity == "ERROR":
        return "P3"
    return "P4"


def build_work_note(event: Dict[str, Any], classified: Dict[str, Any], correlation_key: str) -> str:
    return "\n".join([
        "Auto-update from bmc-event-engine",
        f"Correlation Key: {correlation_key}",
        f"Timestamp: {event.get('timestamp')}",
        f"Serial Number: {event.get('SerialNumber')}",
        f"IP Address: {event.get('IP_Address')}",
        f"Hostname: {event.get('hostname')}",
        f"Severity: {classified.get('normalized_severity', 'UNKNOWN')}",
        f"Problem: {classified.get('problem', 'unknown')}",
        f"Message: {event.get('message', '')}",
    ])


def build_update_log_section(existing_log_section: str, event: Dict[str, Any], classified: Dict[str, Any]) -> str:
    new_line = f"- {event.get('timestamp')} | {classified.get('normalized_severity', 'UNKNOWN')} | {classified.get('problem', 'unknown')} | {event.get('message', '')}"
    if not existing_log_section:
        return "\n".join(["Recent Events:", new_line])

    lines = existing_log_section.splitlines()
    if not lines:
        lines = ["Recent Events:"]

    event_lines = [line for line in lines[1:] if line.strip()]
    event_lines.append(new_line)
    event_lines = event_lines[-10:]
    return "\n".join(["Recent Events:"] + event_lines)


def should_open_new_incident(existing_open: Dict[str, Any], event_ts: datetime, category: str) -> bool:
    if not existing_open:
        return True

    last_seen = existing_open["last_seen"]
    if isinstance(last_seen, str):
        last_seen_dt = datetime.fromisoformat(last_seen)
    else:
        last_seen_dt = last_seen

    # MySQL DATETIME columns don't store timezone info, so mysql-connector
    # returns a naive datetime here even though event_ts (parsed straight
    # from the JSON event) is timezone-aware. Without this, comparing them
    # raises TypeError on every event after the first for a given base_key.
    if last_seen_dt.tzinfo is None:
        last_seen_dt = last_seen_dt.replace(tzinfo=timezone.utc)

    gap = incident_gap_for_category(category)
    return event_ts - last_seen_dt > gap


def process_event(
    store: StateStore,
    adapter: ServiceNowAdapter,
    event: Dict[str, Any],
) -> None:
    event_ts = parse_timestamp(event["timestamp"])
    bootstrap_ts = store.get_bootstrap_timestamp()
    if bootstrap_ts and event_ts <= bootstrap_ts:
        return

    event_id = hash_event(event)
    if store.is_event_processed(event_id):
        return

    classified = classify_event(event)
    base_key = build_base_key(event, classified)

    incident_for_rules = {
        "category": classified.get("category", "unknown"),
        "highest_severity": classified.get("normalized_severity", "UNKNOWN"),
        "problems_seen": [classified.get("problem", "unknown")],
        "action_hints_seen": [classified.get("action_hint", "ignore")],
    }
    decision = decide_incident_action(incident_for_rules)

    serial_number = (event.get("SerialNumber") or "").strip() or None

    if decision == "IGNORE":
        store.mark_event_processed(event_id, event_ts, serial_number, base_key, decision)
        logging.info("IGNORED event %s (%s)", event_id, base_key)
        return

    if decision == "REVIEW":
        store.mark_event_processed(event_id, event_ts, serial_number, base_key, decision)
        logging.info("REVIEW event %s (%s)", event_id, base_key)
        return

    existing_open = store.get_open_incident(base_key)

    if should_open_new_incident(existing_open, event_ts, classified.get("category", "unknown")):
        sequence_num = store.get_next_sequence(base_key)
        payload = make_incident_stub(event, classified, base_key, sequence_num)
        result = adapter.create_incident(payload)
        store.create_open_incident(
            {
                "base_key": base_key,
                "sequence_num": sequence_num,
                "correlation_key": payload["correlation_key"],
                "serial_number": payload.get("serial_number"),
                "host_id": payload.get("host_id"),
                "ip_address": payload.get("ip_address"),
                "hostname": payload.get("hostname"),
                "category": payload.get("category"),
                "highest_severity": payload.get("highest_severity"),
                "first_seen": datetime.fromisoformat(payload["first_seen"]),
                "last_seen": datetime.fromisoformat(payload["last_seen"]),
                "event_count": 1,
            },
            result,
        )
        store.record_ticket_created(payload, result)
        store.mark_event_processed(event_id, event_ts, serial_number, base_key, decision)
        logging.info(
            "CREATED ServiceNow incident %s for %s",
            result.get("number"),
            payload["correlation_key"],
        )

        if result.get("sys_id"):
            try:
                attachment_sys_id = adapter.attach_syslog_log(
                    result["sys_id"],
                    json.dumps(event, indent=2, ensure_ascii=False),
                    file_name=f"syslog_{base_key.replace(':', '_')}_{event_id[:8]}.txt",
                )
                if attachment_sys_id:
                    logging.info(
                        "ATTACHED syslog log to %s (attachment sys_id=%s)",
                        result.get("number"), attachment_sys_id,
                    )
                else:
                    logging.warning(
                        "Syslog attachment upload for %s returned no sys_id — link may not have happened",
                        result.get("number"),
                    )
            except Exception as exc:
                logging.exception(
                    "Failed to attach syslog log to %s: %s", result.get("number"), exc
                )

            # Redfish/Loki attachment — pulls bmc_collector.py's polled
            # Redfish EventService + ipmitool SEL data out of Loki for
            # this incident's time window. Fails soft: if Loki has
            # nothing or is unreachable, we log and move on rather than
            # blocking ticket creation.
            try:
                loki_text = query_loki_for_bmc(
                    bmc_ip=payload.get("ip_address"),
                    first_seen=datetime.fromisoformat(payload["first_seen"]),
                    last_seen=datetime.fromisoformat(payload["last_seen"]),
                )
                if loki_text:
                    redfish_attachment_sys_id = adapter.attach_redfish_log(
                        result["sys_id"],
                        loki_text,
                        file_name=f"redfish_{base_key.replace(':', '_')}_{event_id[:8]}.txt",
                    )
                    if redfish_attachment_sys_id:
                        logging.info(
                            "ATTACHED redfish/loki log to %s (attachment sys_id=%s)",
                            result.get("number"), redfish_attachment_sys_id,
                        )
                    else:
                        logging.warning(
                            "Redfish/loki attachment upload for %s returned no sys_id — link may not have happened",
                            result.get("number"),
                        )
                else:
                    logging.info(
                        "No Loki data found for %s (bmc=%s) — skipping redfish attachment",
                        result.get("number"), payload.get("ip_address"),
                    )
            except Exception as exc:
                logging.exception(
                    "Failed to attach redfish/loki log to %s: %s", result.get("number"), exc
                )

            # SMART/NVMe attachment — pulls smartctl_exporter metrics out
            # of Prometheus (scraped from the target node's OS) as of the
            # incident's first_seen timestamp. Fails soft, same pattern
            # as the other two attachments.
            try:
                smart_text = query_smart_for_bmc(
                    bmc_ip=payload.get("ip_address"),
                    at_time=datetime.fromisoformat(payload["first_seen"]),
                )
                if smart_text:
                    smart_attachment_sys_id = adapter.attach_smartctl_log(
                        result["sys_id"],
                        smart_text,
                        file_name=f"smartctl_{base_key.replace(':', '_')}_{event_id[:8]}.txt",
                    )
                    if smart_attachment_sys_id:
                        logging.info(
                            "ATTACHED smartctl log to %s (attachment sys_id=%s)",
                            result.get("number"), smart_attachment_sys_id,
                        )
                    else:
                        logging.warning(
                            "Smartctl attachment upload for %s returned no sys_id — link may not have happened",
                            result.get("number"),
                        )
                else:
                    logging.info(
                        "No SMART data found for %s (bmc=%s) — skipping smartctl attachment",
                        result.get("number"), payload.get("ip_address"),
                    )
            except Exception as exc:
                logging.exception(
                    "Failed to attach smartctl log to %s: %s", result.get("number"), exc
                )

            # Polling Metrics attachment — pulls aggregate node_exporter
            # OS metrics (CPU/memory/disk/load) out of Prometheus as of
            # the incident's first_seen timestamp. Fails soft, same
            # pattern as the other attachments.
            try:
                polling_text = query_polling_metrics_for_bmc(
                    bmc_ip=payload.get("ip_address"),
                    at_time=datetime.fromisoformat(payload["first_seen"]),
                )
                if polling_text:
                    polling_attachment_sys_id = adapter.attach_polling_metrics_log(
                        result["sys_id"],
                        polling_text,
                        file_name=f"polling_{base_key.replace(':', '_')}_{event_id[:8]}.txt",
                    )
                    if polling_attachment_sys_id:
                        logging.info(
                            "ATTACHED polling metrics log to %s (attachment sys_id=%s)",
                            result.get("number"), polling_attachment_sys_id,
                        )
                    else:
                        logging.warning(
                            "Polling metrics attachment upload for %s returned no sys_id — link may not have happened",
                            result.get("number"),
                        )
                else:
                    logging.info(
                        "No polling metrics found for %s (bmc=%s) — skipping polling metrics attachment",
                        result.get("number"), payload.get("ip_address"),
                    )
            except Exception as exc:
                logging.exception(
                    "Failed to attach polling metrics log to %s: %s", result.get("number"), exc
                )

            # OS logs attachment — pulls real target-node OS logs
            # (systemd journal + /var/log/*.log, shipped by Promtail
            # running on the target node) out of Loki for this
            # incident's time window. Fails soft, same pattern as the
            # other attachments.
            try:
                os_log_text = query_os_logs_for_bmc(
                    bmc_ip=payload.get("ip_address"),
                    first_seen=datetime.fromisoformat(payload["first_seen"]),
                    last_seen=datetime.fromisoformat(payload["last_seen"]),
                )
                if os_log_text:
                    os_log_attachment_sys_id = adapter.attach_os_log(
                        result["sys_id"],
                        os_log_text,
                        file_name=f"oslog_{base_key.replace(':', '_')}_{event_id[:8]}.txt",
                    )
                    if os_log_attachment_sys_id:
                        logging.info(
                            "ATTACHED OS log to %s (attachment sys_id=%s)",
                            result.get("number"), os_log_attachment_sys_id,
                        )
                    else:
                        logging.warning(
                            "OS log attachment upload for %s returned no sys_id — link may not have happened",
                            result.get("number"),
                        )
                else:
                    logging.info(
                        "No OS log data found for %s (bmc=%s) — skipping OS log attachment",
                        result.get("number"), payload.get("ip_address"),
                    )
            except Exception as exc:
                logging.exception(
                    "Failed to attach OS log to %s: %s", result.get("number"), exc
                )

        return

    # Existing open incident: append work note and update local state.
    note = build_work_note(event, classified, existing_open["correlation_key"])
    adapter.append_work_note(existing_open["service_now_sys_id"], note)

    current_count = int(existing_open.get("event_count") or 0) + 1
    current_highest = existing_open.get("highest_severity", "UNKNOWN")
    new_highest = classified.get("normalized_severity", "UNKNOWN")
    highest = new_highest if severity_rank(new_highest) > severity_rank(current_highest) else current_highest

    # Get current log_section from history if you want to keep the recent lines updated there.
    existing_log_section = ""
    store.update_open_incident(
        base_key=base_key,
        last_seen=event_ts,
        highest_severity=highest,
        event_count=current_count,
    )
    store.record_ticket_update(
        base_key=base_key,
        last_seen=event_ts,
        highest_severity=highest,
        event_count=current_count,
        log_section=build_update_log_section(existing_log_section, event, classified),
    )
    store.mark_event_processed(event_id, event_ts, serial_number, base_key, decision)
    logging.info(
        "UPDATED ServiceNow incident %s for %s",
        existing_open["service_now_number"],
        existing_open["correlation_key"],
    )

    try:
        attachment_sys_id = adapter.attach_syslog_log(
            existing_open["service_now_sys_id"],
            json.dumps(event, indent=2, ensure_ascii=False),
            file_name=f"syslog_{base_key.replace(':', '_')}_{event_id[:8]}.txt",
        )
        if attachment_sys_id:
            logging.info(
                "ATTACHED syslog log to %s (attachment sys_id=%s)",
                existing_open.get("service_now_number"), attachment_sys_id,
            )
        else:
            logging.warning(
                "Syslog attachment upload for %s returned no sys_id — link may not have happened",
                existing_open.get("service_now_number"),
            )
    except Exception as exc:
        logging.exception(
            "Failed to attach syslog log to %s: %s",
            existing_open.get("service_now_number"),
            exc,
        )

    # Redfish/Loki attachment — same soft-fail pattern as the create branch.
    try:
        loki_text = query_loki_for_bmc(
            bmc_ip=event.get("IP_Address"),
            first_seen=event_ts,
            last_seen=event_ts,
        )
        if loki_text:
            redfish_attachment_sys_id = adapter.attach_redfish_log(
                existing_open["service_now_sys_id"],
                loki_text,
                file_name=f"redfish_{base_key.replace(':', '_')}_{event_id[:8]}.txt",
            )
            if redfish_attachment_sys_id:
                logging.info(
                    "ATTACHED redfish/loki log to %s (attachment sys_id=%s)",
                    existing_open.get("service_now_number"), redfish_attachment_sys_id,
                )
            else:
                logging.warning(
                    "Redfish/loki attachment upload for %s returned no sys_id — link may not have happened",
                    existing_open.get("service_now_number"),
                )
        else:
            logging.info(
                "No Loki data found for %s (bmc=%s) — skipping redfish attachment",
                existing_open.get("service_now_number"), event.get("IP_Address"),
            )
    except Exception as exc:
        logging.exception(
            "Failed to attach redfish/loki log to %s: %s",
            existing_open.get("service_now_number"),
            exc,
        )

    # SMART/NVMe attachment — same soft-fail pattern as above, using this
    # event's own timestamp since there's no separate first_seen here.
    try:
        smart_text = query_smart_for_bmc(
            bmc_ip=event.get("IP_Address"),
            at_time=event_ts,
        )
        if smart_text:
            smart_attachment_sys_id = adapter.attach_smartctl_log(
                existing_open["service_now_sys_id"],
                smart_text,
                file_name=f"smartctl_{base_key.replace(':', '_')}_{event_id[:8]}.txt",
            )
            if smart_attachment_sys_id:
                logging.info(
                    "ATTACHED smartctl log to %s (attachment sys_id=%s)",
                    existing_open.get("service_now_number"), smart_attachment_sys_id,
                )
            else:
                logging.warning(
                    "Smartctl attachment upload for %s returned no sys_id — link may not have happened",
                    existing_open.get("service_now_number"),
                )
        else:
            logging.info(
                "No SMART data found for %s (bmc=%s) — skipping smartctl attachment",
                existing_open.get("service_now_number"), event.get("IP_Address"),
            )
    except Exception as exc:
        logging.exception(
            "Failed to attach smartctl log to %s: %s",
            existing_open.get("service_now_number"),
            exc,
        )

    # Polling Metrics attachment — same soft-fail pattern as above, using
    # this event's own timestamp since there's no separate first_seen here.
    try:
        polling_text = query_polling_metrics_for_bmc(
            bmc_ip=event.get("IP_Address"),
            at_time=event_ts,
        )
        if polling_text:
            polling_attachment_sys_id = adapter.attach_polling_metrics_log(
                existing_open["service_now_sys_id"],
                polling_text,
                file_name=f"polling_{base_key.replace(':', '_')}_{event_id[:8]}.txt",
            )
            if polling_attachment_sys_id:
                logging.info(
                    "ATTACHED polling metrics log to %s (attachment sys_id=%s)",
                    existing_open.get("service_now_number"), polling_attachment_sys_id,
                )
            else:
                logging.warning(
                    "Polling metrics attachment upload for %s returned no sys_id — link may not have happened",
                    existing_open.get("service_now_number"),
                )
        else:
            logging.info(
                "No polling metrics found for %s (bmc=%s) — skipping polling metrics attachment",
                existing_open.get("service_now_number"), event.get("IP_Address"),
            )
    except Exception as exc:
        logging.exception(
            "Failed to attach polling metrics log to %s: %s",
            existing_open.get("service_now_number"),
            exc,
        )

    # OS logs attachment — same soft-fail pattern as above, using this
    # event's own timestamp since there's no separate first_seen here.
    try:
        os_log_text = query_os_logs_for_bmc(
            bmc_ip=event.get("IP_Address"),
            first_seen=event_ts,
            last_seen=event_ts,
        )
        if os_log_text:
            os_log_attachment_sys_id = adapter.attach_os_log(
                existing_open["service_now_sys_id"],
                os_log_text,
                file_name=f"oslog_{base_key.replace(':', '_')}_{event_id[:8]}.txt",
            )
            if os_log_attachment_sys_id:
                logging.info(
                    "ATTACHED OS log to %s (attachment sys_id=%s)",
                    existing_open.get("service_now_number"), os_log_attachment_sys_id,
                )
            else:
                logging.warning(
                    "OS log attachment upload for %s returned no sys_id — link may not have happened",
                    existing_open.get("service_now_number"),
                )
        else:
            logging.info(
                "No OS log data found for %s (bmc=%s) — skipping OS log attachment",
                existing_open.get("service_now_number"), event.get("IP_Address"),
            )
    except Exception as exc:
        logging.exception(
            "Failed to attach OS log to %s: %s",
            existing_open.get("service_now_number"),
            exc,
        )


def build_store_from_env() -> StateStore:
    return StateStore(
        host=os.environ["DB_HOST"],
        port=int(os.environ.get("DB_PORT", "3306")),
        database=os.environ["DB_NAME"],
        user=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bootstrap-now", action="store_true", help="Ignore all existing history and start from now.")
    args = parser.parse_args()

    configure_logging()

    store = build_store_from_env()

    if args.bootstrap_now:
        now = datetime.now(timezone.utc)
        store.set_bootstrap_timestamp(now)
        logging.info("Set bootstrap_timestamp=%s", now.isoformat())
        store.close()
        return

    adapter = ServiceNowAdapter()
    poll_interval = int(os.environ.get("POLL_INTERVAL_SEC", "5"))

    try:
        while True:
            for event in iter_events(BASE_DIR):
                try:
                    process_event(store, adapter, event)
                except Exception as exc:
                    logging.exception("Failed to process event: %s", exc)
            time.sleep(poll_interval)
    finally:
        store.close()


if __name__ == "__main__":
    main()
