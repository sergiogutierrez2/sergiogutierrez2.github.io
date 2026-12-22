#!/usr/bin/env python3
"""
Queries Prometheus for general OS-level polling metrics (from
node_exporter, scraped on the target node's OS) at the time an incident
occurred, and formats them as plain text suitable for a ServiceNow
attachment.

This is target-node OS-level system health data (CPU/memory/disk/load) --
distinct from the BMC syslog and Redfish/Loki attachments (BMC-side) and
the Smartctl attachment (per-drive SMART/NVMe health). Node Exporter
exposes hundreds of raw metrics (e.g. one node_cpu_seconds_total series
per CPU core per mode), so rather than dumping raw counters, this uses
aggregate PromQL expressions (overall CPU %, memory %, disk % per
filesystem, load average) -- the same values a human would actually look
at, computed by Prometheus itself rather than summed in Python.

Uses the same BMC-IP-to-OS-instance mapping as smart_client.py, since
Prometheus has no direct BMC IP label on node_exporter metrics either.
"""
import os
from datetime import datetime
from typing import Optional

import requests

PROMETHEUS_BASE_URL = os.environ.get("PROMETHEUS_BASE_URL", "http://127.0.0.1:9090")
PROMETHEUS_TIMEOUT_SEC = 10

# Maps a target node's BMC IP (what incidents carry as ip_address) to its
# node_exporter Prometheus "instance" label (OS IP:port). Same mapping
# concept as smart_client.py's BMC_TO_SMARTCTL_INSTANCE -- keep both in
# sync when adding new target nodes.
BMC_TO_NODE_EXPORTER_INSTANCE = {
    "172.30.135.14": "172.30.132.105:9100",  # amd-1 / node01
}

# Rate/averaging window for counter-based metrics (CPU, network, disk
# I/O). 5m is a reasonable default -- long enough to smooth out noise,
# short enough to reflect conditions close to the incident rather than a
# stale hour-old trend.
RATE_WINDOW = "5m"

# (description, PromQL expression). {instance} is substituted at query
# time. Each is a single aggregate value, not a raw per-core/per-device
# dump -- see module docstring for why.
QUERIES = [
    (
        "CPU usage (%, all cores averaged)",
        '100 - (avg(rate(node_cpu_seconds_total{{instance="{instance}",mode="idle"}}[{window}])) * 100)',
    ),
    (
        "Load average (1m)",
        'node_load1{{instance="{instance}"}}',
    ),
    (
        "Load average (5m)",
        'node_load5{{instance="{instance}"}}',
    ),
    (
        "Load average (15m)",
        'node_load15{{instance="{instance}"}}',
    ),
    (
        "Memory usage (%)",
        '100 * (1 - (node_memory_MemAvailable_bytes{{instance="{instance}"}} / node_memory_MemTotal_bytes{{instance="{instance}"}}))',
    ),
    (
        "Memory available (GB)",
        'node_memory_MemAvailable_bytes{{instance="{instance}"}} / 1073741824',
    ),
    (
        "Memory total (GB)",
        'node_memory_MemTotal_bytes{{instance="{instance}"}} / 1073741824',
    ),
    (
        "Root filesystem usage (%)",
        '100 * (1 - (node_filesystem_avail_bytes{{instance="{instance}",mountpoint="/"}} / node_filesystem_size_bytes{{instance="{instance}",mountpoint="/"}}))',
    ),
    (
        "Disk I/O (read, MB/s, 5m avg)",
        'sum(rate(node_disk_read_bytes_total{{instance="{instance}"}}[{window}])) / 1048576',
    ),
    (
        "Disk I/O (write, MB/s, 5m avg)",
        'sum(rate(node_disk_written_bytes_total{{instance="{instance}"}}[{window}])) / 1048576',
    ),
    (
        "Uptime (hours)",
        '(time() - node_boot_time_seconds{{instance="{instance}"}}) / 3600',
    ),
]


def query_polling_metrics_for_bmc(bmc_ip: str, at_time: datetime) -> str:
    """
    Returns formatted text of aggregate OS-level metrics (CPU, memory,
    disk, load, uptime) for the target node associated with the given
    BMC IP, as of at_time. Returns an empty string if the BMC IP has no
    known node_exporter instance mapping, no data is found, or
    Prometheus is unreachable -- caller decides whether that's worth
    attaching/logging.
    """
    instance = BMC_TO_NODE_EXPORTER_INSTANCE.get(bmc_ip)
    if not instance:
        print(f"[polling_client] No node_exporter instance mapped for bmc={bmc_ip}")
        return ""

    ts = at_time.timestamp()

    lines = [
        f"OS polling metrics for {bmc_ip} (node_exporter instance: {instance})",
        f"As of: {at_time.isoformat()}",
        "-" * 60,
    ]

    found_any = False
    for description, query_template in QUERIES:
        query = query_template.format(instance=instance, window=RATE_WINDOW)
        value = _query_one(query, ts)
        if value is None:
            lines.append(f"{description}: (no data)")
            continue
        found_any = True
        try:
            formatted = f"{float(value):.2f}"
        except (TypeError, ValueError):
            formatted = str(value)
        lines.append(f"{description}: {formatted}")

    if not found_any:
        return ""

    return "\n".join(lines) + "\n"


def _query_one(query: str, ts: float) -> Optional[str]:
    try:
        resp = requests.get(
            f"{PROMETHEUS_BASE_URL}/api/v1/query",
            params={"query": query, "time": ts},
            timeout=PROMETHEUS_TIMEOUT_SEC,
        )
        resp.raise_for_status()
        data = resp.json()
    except Exception as exc:
        print(f"[polling_client] Failed to query Prometheus ({query!r}): {exc!r}")
        return None

    results = data.get("data", {}).get("result", [])
    if not results:
        return None

    value_pair = results[0].get("value")
    if not value_pair or len(value_pair) < 2:
        return None

    return value_pair[1]
