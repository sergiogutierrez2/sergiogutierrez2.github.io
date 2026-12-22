#!/usr/bin/env python3
import re
from typing import Dict, Optional, Tuple


def normalize_severity(raw: str) -> str:
    raw = (raw or "").strip().lower()

    mapping = {
        "crit": "CRITICAL",
        "critical": "CRITICAL",
        "err": "ERROR",
        "error": "ERROR",
        "warn": "WARNING",
        "warning": "WARNING",
        "info": "INFO",
        "informational": "INFO",
        "notice": "INFO",
        "debug": "DEBUG",
    }

    return mapping.get(raw, raw.upper() if raw else "UNKNOWN")


# Supermicro Health EventLog messages end with a machine-readable sensor
# type tag, e.g. "... | Fan (FANA1)", "... | Voltage (Vcpu)",
# "... | Temperature (CPU1VRM1 Temp)". This is far more reliable than
# keyword-sniffing the free-text part of the message, which previously
# caused any sensor's "Upper Critical" event (not just CPU temperature)
# to be miscategorized as "thermal".
BMC_SENSOR_TAG_TO_CATEGORY = {
    "temperature": "thermal",
    "processor": "thermal",
    "voltage": "voltage",
    "fan": "fan",
    "power supply": "power",
    "power unit": "power",
    "memory": "memory",
    "dimm": "memory",
    "drive slot": "storage",
    "drive": "storage",
    "disk": "storage",
}

_SENSOR_TAG_RE = re.compile(r"\|\s*([A-Za-z ]+?)\s*\(([^)]*)\)\s*$")


def extract_bmc_sensor_category(raw_message: str) -> Tuple[Optional[str], Optional[str]]:
    """
    Look for a trailing '| <Type> (<SensorName>)' tag in a raw BMC message
    and map it to an internal category. Returns (category, sensor_name),
    or (None, None) if no recognized tag is present (e.g. Maintenance
    EventLog entries like logins don't carry this tag, or use a type word
    we don't have mapped).
    """
    match = _SENSOR_TAG_RE.search(raw_message or "")
    if not match:
        return None, None

    type_word = match.group(1).strip().lower()
    sensor_name = match.group(2).strip()
    return BMC_SENSOR_TAG_TO_CATEGORY.get(type_word), sensor_name or None


def classify_event(event: Dict) -> Dict:
    """
    Inspect one parsed event and return normalized metadata that later
    steps can use for correlation and ticket decisions.
    """
    raw_message = (event.get("message") or "").strip()
    msg = raw_message.lower()
    normalized_severity = normalize_severity(event.get("severity"))

    category = "unknown"
    problem = "unknown"
    action_hint = "ignore"

    # ------------------------------------------------------------------
    # Operator activity / config-change noise / BMC lifecycle — checked
    # FIRST and unconditionally routed to ignore, regardless of any
    # sensor tag that might coincidentally appear later in the message.
    # ------------------------------------------------------------------
    if "web login was successful" in msg:
        category = "auth"
        problem = "web_login_success"
        action_hint = "ignore"

    elif "web logout was successful" in msg:
        category = "auth"
        problem = "web_logout_success"
        action_hint = "ignore"

    elif "redfish session was created" in msg:
        category = "auth"
        problem = "redfish_session_created"
        action_hint = "ignore"

    elif "redfish session was deleted" in msg:
        category = "auth"
        problem = "redfish_session_deleted"
        action_hint = "ignore"

    elif "ikvm was launched" in msg:
        category = "remote_console"
        problem = "ikvm_launch"
        action_hint = "ignore"

    elif "ikvm was closed" in msg:
        category = "remote_console"
        problem = "ikvm_close"
        action_hint = "ignore"

    elif "snmp" in msg and "configured" in msg:
        category = "config"
        problem = "snmp_config_change"
        action_hint = "ignore"

    elif "syslog server" in msg and "config" in msg:
        category = "config"
        problem = "syslog_config_change"
        action_hint = "ignore"

    elif "the system was configure" in msg:
        category = "config"
        problem = "system_config_change"
        action_hint = "ignore"

    elif "bmc was reset successful" in msg:
        category = "bmc"
        problem = "bmc_reset"
        action_hint = "ignore"

    else:
        # ------------------------------------------------------------------
        # Sensor events: use the BMC's own sensor-type tag when present.
        # ------------------------------------------------------------------
        sensor_category, sensor_name = extract_bmc_sensor_category(raw_message)

        if sensor_category:
            category = sensor_category

            if "non-recoverable" in msg:
                problem = f"{sensor_category}_non_recoverable"
            elif "critical" in msg:
                problem = f"{sensor_category}_critical"
            elif "throttled" in msg:
                problem = f"{sensor_category}_throttling"
            else:
                problem = f"{sensor_category}_event"

            if normalized_severity in {"CRITICAL", "ERROR"}:
                action_hint = "ticket"
            elif normalized_severity == "WARNING":
                action_hint = "correlate"
            else:
                # e.g. Deassertion / recovery events — don't ticket these
                action_hint = "ignore"

        # ------------------------------------------------------------------
        # Fallback keyword matching for messages with no recognized tag.
        # ------------------------------------------------------------------
        elif "psu" in msg or "power supply" in msg:
            category = "power"
            problem = "psu_event"
            action_hint = "ticket" if normalized_severity in {"CRITICAL", "ERROR"} else "correlate"

        elif "power" in msg:
            category = "power"
            problem = "power_event"
            action_hint = "ticket" if normalized_severity in {"CRITICAL", "ERROR"} else "correlate"

        elif "drive" in msg or "disk" in msg or "raid" in msg:
            category = "storage"
            problem = "storage_event"
            action_hint = "ticket" if normalized_severity in {"CRITICAL", "ERROR"} else "correlate"

        elif normalized_severity in {"CRITICAL", "ERROR"}:
            category = "unknown"
            problem = "unknown_critical_event"
            action_hint = "ticket"

        elif normalized_severity == "WARNING":
            category = "unknown"
            problem = "unknown_warning_event"
            action_hint = "correlate"

    return {
        "normalized_severity": normalized_severity,
        "category": category,
        "problem": problem,
        "action_hint": action_hint,
    }