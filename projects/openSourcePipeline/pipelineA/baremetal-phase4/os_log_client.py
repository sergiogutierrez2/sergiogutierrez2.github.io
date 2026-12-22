#!/usr/bin/env python3
"""
Queries Loki for target-node OS-level logs (systemd journal + plain log
files, shipped by Promtail running ON the target node itself) around an
incident's time window, and formats them as plain text suitable for a
ServiceNow attachment.

This is the genuine "OS pusher" path: Promtail on the target node reads
/var/log/*.log and the systemd journal and pushes lines to Loki on its
own -- distinct from every other attachment source, which all involve
us (the monitoring node) actively polling something. Two Loki jobs are
combined here: "systemd-journal" and "system-logs".

Uses the "host" label (a real Loki label here, e.g. "node01") rather
than a line filter, since Promtail's own config
(roles/promtail_node / provision_agents.yml) attaches host as a proper
label -- unlike bmc_collector's job, which only has the BMC IP buried
inside the JSON body of each line.
"""
import os
from datetime import datetime, timedelta, timezone
from typing import Optional

import requests

LOKI_BASE_URL = os.environ.get("LOKI_BASE_URL", "http://127.0.0.1:3100")
LOKI_TIMEOUT_SEC = 10

# Maps a target node's BMC IP (what incidents carry as ip_address) to its
# Promtail "host" label value. Same mapping concept as
# BMC_TO_SMARTCTL_INSTANCE / BMC_TO_NODE_EXPORTER_INSTANCE -- keep all
# three in sync when adding new target nodes.
BMC_TO_PROMTAIL_HOST = {
    "172.30.135.14": "node01",
}

# Two separate Loki jobs to pull from and combine.
JOBS = ["systemd-journal", "system-logs"]

# systemd-journal on this box also captures OUR OWN monitoring
# infrastructure (redfish_collector, megaraid-exporter, etc.), since
# journald sees everything running on the host, not just customer OS
# activity. Two sources in particular are near-constant, self-inflicted
# noise that drowns out genuine OS events:
#   - redfish_collector's InsecureRequestWarning, logged on every poll
#     cycle (~every 15s) -- expected/benign, not an OS event worth
#     surfacing in a ticket.
#   - megaraid-exporter's repeated failures, since this node has no RAID
#     controller (confirmed -- see StorCLI validation output) -- a
#     permanent, known, non-actionable condition, not a real incident
#     signal.
# Filtered by LINE CONTENT (LogQL |= / != string matching), not by the
# "unit" label -- confirmed that systemd's own lifecycle announcements
# ("Starting X", "Failed to start X") get logged under
# unit="init.scope", NOT the unit actually being started, so a
# unit-label-only filter misses half of this noise. Line-content
# matching catches it regardless of which unit journald attributed it to.
JOURNAL_EXCLUDED_LINE_SUBSTRINGS = [
    "InsecureRequestWarning",
    "warnings.warn(",
    "megaraid-exporter",
    "storcli.py: collection failed",
    "Collection complete",  # redfish_collector's per-poll-cycle banner
    "------------------------------------------------------------",  # separator paired with the banner above
    "Rescanning for devices",  # smartctl_exporter's per-poll banner
    "Found device",  # smartctl_exporter's per-poll banner (paired with the above)
    "received file watcher event",  # promtail's own noise about watching storelibdebugit.txt
]

PADDING_BEFORE = timedelta(minutes=5)
PADDING_AFTER = timedelta(minutes=2)

MAX_LINES_PER_JOB = 100

# Some journal noise is expected (our own monitoring pollers running on
# the target node also log to the journal) -- not filtered out here
# deliberately, since it's real activity on the host and could be
# relevant context, but worth knowing about if the attachment looks
# noisier than expected.


def _to_ns(dt: datetime) -> str:
    return str(int(dt.timestamp() * 1_000_000_000))


def query_os_logs_for_bmc(
    bmc_ip: str,
    first_seen: datetime,
    last_seen: Optional[datetime] = None,
) -> str:
    """
    Returns formatted text combining systemd-journal and system-logs
    entries for the target node associated with the given BMC IP, within
    [first_seen - PADDING_BEFORE, last_seen + PADDING_AFTER]. Returns an
    empty string if the BMC IP has no known Promtail host mapping, no
    data is found in either job, or Loki is unreachable -- caller
    decides whether that's worth attaching/logging.
    """
    host = BMC_TO_PROMTAIL_HOST.get(bmc_ip)
    if not host:
        print(f"[os_log_client] No Promtail host mapped for bmc={bmc_ip}")
        return ""

    if last_seen is None:
        last_seen = first_seen

    start = first_seen - PADDING_BEFORE
    end = last_seen + PADDING_AFTER

    out_lines = [
        f"OS logs (journal + system logs) for {bmc_ip} (Promtail host: {host})",
        f"Window: {start.isoformat()} to {end.isoformat()}",
        "-" * 60,
    ]

    found_any = False
    for job in JOBS:
        entries = _query_job(job, host, start, end)
        out_lines.append(f"\n[{job}] ({len(entries)} entries)")
        out_lines.append("-" * 40)
        if not entries:
            out_lines.append("(no entries in this window)")
            continue
        found_any = True
        for ts_ns, line in entries:
            ts_dt = datetime.fromtimestamp(ts_ns / 1_000_000_000, tz=timezone.utc)
            out_lines.append(f"[{ts_dt.isoformat()}] {line}")

    if not found_any:
        return ""

    return "\n".join(out_lines) + "\n"


def _query_job(job: str, host: str, start: datetime, end: datetime) -> list:
    query = f'{{job="{job}", host="{host}"}}'

    if job == "systemd-journal" and JOURNAL_EXCLUDED_LINE_SUBSTRINGS:
        exclusions = "".join(f' != "{s}"' for s in JOURNAL_EXCLUDED_LINE_SUBSTRINGS)
        query = f'{{job="{job}", host="{host}"}}{exclusions}'

    try:
        resp = requests.get(
            f"{LOKI_BASE_URL}/loki/api/v1/query_range",
            params={
                "query": query,
                "start": _to_ns(start),
                "end": _to_ns(end),
                "limit": MAX_LINES_PER_JOB,
                "direction": "forward",
            },
            timeout=LOKI_TIMEOUT_SEC,
        )
        resp.raise_for_status()
        data = resp.json()
    except Exception as exc:
        print(f"[os_log_client] Failed to query Loki job={job} host={host}: {exc!r}")
        return []

    streams = data.get("data", {}).get("result", [])
    entries = []
    for stream in streams:
        for ts_ns, line in stream.get("values", []):
            entries.append((int(ts_ns), line))

    entries.sort(key=lambda e: e[0])
    return entries
