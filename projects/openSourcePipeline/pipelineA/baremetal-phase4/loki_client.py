#!/usr/bin/env python3
"""
Queries the local Loki instance for bmc_collector (Redfish + IPMI SEL
poller) log lines around an incident's time window, and formats them as
plain text suitable for a ServiceNow attachment.

Loki here holds BMC-side data (Redfish EventService + ipmitool SEL,
polled by bmc_collector.py on this monitoring node), NOT OS-level logs.
Real Loki labels on this stream: job=bmc_collector, server=<node name>,
severity, source (redfish|ipmi_sel). The BMC IP is NOT a label -- it
only appears as a plain-text field inside each line's JSON body -- so
this queries with a line filter (|= "<ip>") rather than a label
selector.
"""
import json
import os
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

import requests

LOKI_BASE_URL = os.environ.get("LOKI_BASE_URL", "http://127.0.0.1:3100")
LOKI_TIMEOUT_SEC = 10

# How much time before/after the incident window to include, so we catch
# events that landed just outside first_seen/last_seen (e.g. bmc_collector's
# own poll interval means a real BMC event can be logged up to ~60-90s
# after it actually occurred).
PADDING_BEFORE = timedelta(minutes=5)
PADDING_AFTER = timedelta(minutes=2)

MAX_LINES = 200

# bmc_collector.py polls on a timer (POLL_INTERVAL, default 60s), so a
# BMC event that just happened may not be in Loki yet at the moment a
# ticket is created. Retry with backoff instead of giving up on the
# first empty result — bounded so a genuinely-empty window (e.g. an
# event bmc_collector never saw) doesn't stall the worker indefinitely.
RETRY_DELAYS_SEC = [20, 25, 30]  # ~75s total, covers one poll cycle


def _to_ns(dt: datetime) -> str:
    return str(int(dt.timestamp() * 1_000_000_000))


def query_loki_for_bmc(
    bmc_ip: str,
    first_seen: datetime,
    last_seen: Optional[datetime] = None,
) -> str:
    """
    Returns formatted text of all bmc_collector log lines for the given
    BMC IP within [first_seen - PADDING_BEFORE, last_seen + PADDING_AFTER].
    Returns an empty string if nothing is found after all retries, or if
    Loki is unreachable (caller decides whether that's worth attaching/
    logging).

    Retries with backoff (RETRY_DELAYS_SEC) since bmc_collector.py polls
    on a timer and may not have ingested a just-happened event yet.
    """
    if last_seen is None:
        last_seen = first_seen

    start = first_seen - PADDING_BEFORE
    end = last_seen + PADDING_AFTER

    attempts = len(RETRY_DELAYS_SEC) + 1
    for attempt in range(attempts):
        text = _query_loki_once(bmc_ip, start, end)
        if text:
            return text
        if attempt < len(RETRY_DELAYS_SEC):
            time.sleep(RETRY_DELAYS_SEC[attempt])

    return ""


def _query_loki_once(bmc_ip: str, start: datetime, end: datetime) -> str:
    # NOTE: "bmc" is NOT a real Loki label on this stream — only
    # job/server/severity/source are extracted as labels by
    # promtail-config.yml's pipeline_stages. The BMC IP only exists as a
    # plain-text field inside each line's JSON body. A label selector
    # like {bmc="..."} silently matches nothing (no error, just an empty
    # result) since Loki has no such label. Use a line filter (|=)
    # instead, which searches the raw line text.
    query = '{job="bmc_collector"} |= "%s"' % bmc_ip

    try:
        resp = requests.get(
            f"{LOKI_BASE_URL}/loki/api/v1/query_range",
            params={
                "query": query,
                "start": _to_ns(start),
                "end": _to_ns(end),
                "limit": MAX_LINES,
                "direction": "forward",
            },
            timeout=LOKI_TIMEOUT_SEC,
        )
        resp.raise_for_status()
        data = resp.json()
    except Exception as exc:
        print(f"[loki_client] Failed to query Loki for bmc={bmc_ip}: {exc!r}")
        return ""

    streams = data.get("data", {}).get("result", [])
    if not streams:
        return ""

    # Flatten all streams' [timestamp_ns, line] pairs, sort chronologically.
    entries = []
    for stream in streams:
        labels = stream.get("stream", {})
        for ts_ns, line in stream.get("values", []):
            entries.append((int(ts_ns), labels, line))

    entries.sort(key=lambda e: e[0])

    out_lines = [
        f"Loki (bmc_collector) events for BMC {bmc_ip}",
        f"Window: {start.isoformat()} to {end.isoformat()}",
        f"Entries: {len(entries)}",
        "-" * 60,
    ]

    for ts_ns, labels, line in entries:
        ts_dt = datetime.fromtimestamp(ts_ns / 1_000_000_000, tz=timezone.utc)
        source = labels.get("source", "unknown")
        severity = labels.get("severity", "unknown")

        try:
            payload = json.loads(line)
            message = payload.get("message", line)
            sensor_type = payload.get("sensor_type", "")
            entry_type = payload.get("entry_type", "")
            out_lines.append(
                f"[{ts_dt.isoformat()}] source={source} severity={severity} "
                f"entry_type={entry_type} sensor_type={sensor_type} "
                f"message={message}"
            )
        except (json.JSONDecodeError, AttributeError):
            out_lines.append(
                f"[{ts_dt.isoformat()}] source={source} severity={severity} raw={line}"
            )

    return "\n".join(out_lines) + "\n"
