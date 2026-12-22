#!/usr/bin/env python3
from typing import Dict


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

    # Thermal / hardware health
    if "upper critical" in msg:
        category = "thermal"
        problem = "cpu_overheat"
        action_hint = "ticket"

    elif "upper non-recoverable" in msg:
        category = "thermal"
        problem = "cpu_overheat_nonrecoverable"
        action_hint = "ticket"

    elif "processor automatically throttled" in msg:
        category = "thermal"
        problem = "cpu_throttling"
        action_hint = "correlate"

    # Power examples for future growth
    elif "psu" in msg or "power supply" in msg:
        category = "power"
        problem = "psu_event"
        action_hint = "ticket" if normalized_severity in {"CRITICAL", "ERROR"} else "correlate"

    elif "power" in msg:
        category = "power"
        problem = "power_event"
        action_hint = "ticket" if normalized_severity in {"CRITICAL", "ERROR"} else "correlate"

    # Storage examples for future growth
    elif "drive" in msg or "disk" in msg or "raid" in msg:
        category = "storage"
        problem = "storage_event"
        action_hint = "ticket" if normalized_severity in {"CRITICAL", "ERROR"} else "correlate"

    # Auth / operator activity
    elif "web login was successful" in msg:
        category = "auth"
        problem = "web_login_success"
        action_hint = "ignore"

    elif "web logout was successful" in msg:
        category = "auth"
        problem = "web_logout_success"
        action_hint = "ignore"

    elif "ikvm was launched" in msg:
        category = "remote_console"
        problem = "ikvm_launch"
        action_hint = "ignore"

    elif "ikvm was closed" in msg:
        category = "remote_console"
        problem = "ikvm_close"
        action_hint = "ignore"

    # Config change noise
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

    # BMC lifecycle
    elif "bmc was reset successful" in msg:
        category = "bmc"
        problem = "bmc_reset"
        action_hint = "ignore"

    # Generic fallback by severity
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