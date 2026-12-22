#!/usr/bin/env python3
"""
Queries Prometheus for SMART/NVMe health metrics (from smartctl_exporter,
scraped on the target node's OS) at the time an incident occurred, and
formats them as plain text suitable for a ServiceNow attachment.

This is target-node OS-level disk health data -- distinct from the BMC
syslog and Redfish/Loki attachments, which come from the BMC itself, not
the target node's OS. Maps a BMC IP (what incidents carry) to the
corresponding Prometheus "instance" label (host:port of the exporter)
via BMC_TO_SMARTCTL_INSTANCE, since Prometheus has no direct BMC IP
label on these metrics -- smartctl_exporter runs on the target node's OS
IP, not the BMC IP.
"""
import os
from datetime import datetime
from typing import Dict, Optional

import requests

PROMETHEUS_BASE_URL = os.environ.get("PROMETHEUS_BASE_URL", "http://127.0.0.1:9090")
PROMETHEUS_TIMEOUT_SEC = 10

# Maps a target node's BMC IP (what incidents carry as ip_address) to its
# smartctl_exporter Prometheus "instance" label (OS IP:port). Update this
# when new target nodes are added -- there's no automatic BMC-IP-to-OS-IP
# lookup available from Prometheus itself, since the two IPs are on
# different interfaces with no shared label.
BMC_TO_SMARTCTL_INSTANCE = {
    "172.30.135.14": "172.30.132.105:9633",  # amd-1 / node01
}

# The specific smartctl_exporter metrics worth including in a ticket
# attachment -- a human-readable subset, not every metric it exposes.
METRICS_TO_INCLUDE = [
    ("smartctl_device_smart_status", "SMART overall health (1=PASSED, 0=FAILED)"),
    ("smartctl_device_temperature", "Temperature (Celsius)"),
    ("smartctl_device_power_on_seconds", "Power-on time (seconds)"),
    ("smartctl_device_power_cycle_count", "Power cycle count"),
    ("smartctl_device_percentage_used", "Endurance used (%, NVMe wear indicator)"),
    ("smartctl_device_available_spare", "Available spare capacity (%)"),
    ("smartctl_device_available_spare_threshold", "Available spare threshold (%)"),
    ("smartctl_device_critical_warning", "Critical warning flags (0=none)"),
    ("smartctl_device_media_errors", "Media/data integrity errors"),
    ("smartctl_device_num_err_log_entries", "Error log entry count"),
    ("smartctl_device_bytes_read", "Total bytes read"),
    ("smartctl_device_bytes_written", "Total bytes written"),
]


def query_smart_for_bmc(bmc_ip: str, at_time: datetime) -> str:
    """
    Returns formatted text of SMART/NVMe metrics for the target node
    associated with the given BMC IP, as of at_time (uses Prometheus's
    instant-query-at-timestamp, which returns the most recent sample at
    or before that time). Returns an empty string if the BMC IP has no
    known smartctl instance mapping, no data is found, or Prometheus is
    unreachable -- caller decides whether that's worth attaching/logging.
    """
    instance = BMC_TO_SMARTCTL_INSTANCE.get(bmc_ip)
    if not instance:
        print(f"[smart_client] No smartctl_exporter instance mapped for bmc={bmc_ip}")
        return ""

    ts = at_time.timestamp()

    lines = [
        f"SMART/NVMe metrics for {bmc_ip} (OS exporter instance: {instance})",
        f"As of: {at_time.isoformat()}",
        "-" * 60,
    ]

    found_any = False
    for metric_name, description in METRICS_TO_INCLUDE:
        value, device = _query_one_metric(metric_name, instance, ts)
        if value is None:
            lines.append(f"{description}: (no data)")
            continue
        found_any = True
        device_label = f" [{device}]" if device else ""
        lines.append(f"{description}: {value}{device_label}")

    if not found_any:
        return ""

    return "\n".join(lines) + "\n"


def _query_one_metric(metric_name: str, instance: str, ts: float) -> (Optional[str], Optional[str]):
    query = f'{metric_name}{{instance="{instance}"}}'

    try:
        resp = requests.get(
            f"{PROMETHEUS_BASE_URL}/api/v1/query",
            params={"query": query, "time": ts},
            timeout=PROMETHEUS_TIMEOUT_SEC,
        )
        resp.raise_for_status()
        data = resp.json()
    except Exception as exc:
        print(f"[smart_client] Failed to query Prometheus for {metric_name}: {exc!r}")
        return None, None

    results = data.get("data", {}).get("result", [])
    if not results:
        return None, None

    # Typically one result per device on this exporter; take the first.
    result = results[0]
    metric_labels: Dict[str, str] = result.get("metric", {})
    device = metric_labels.get("device")
    value_pair = result.get("value")
    if not value_pair or len(value_pair) < 2:
        return None, device

    return value_pair[1], device
