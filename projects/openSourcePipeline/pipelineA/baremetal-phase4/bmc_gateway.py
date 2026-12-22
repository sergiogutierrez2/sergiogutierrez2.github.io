#!/usr/bin/env python3
import os
import time
import json
import subprocess
from datetime import datetime

LOG_FILE = "/var/log/bmc-raw.log"
BASE_DIR = "/var/log/bmc-events"

# ============================================================
# Creds + Serial cache
# ============================================================
CREDS_FILE = "/etc/bmc-gateway/creds.json"
REDFISH_TIMEOUT_SEC = 4
SERIAL_CACHE_TTL_SEC = 6 * 60 * 60  # 6 hours

_creds_cache = None  # loaded once at startup
_serial_cache = {}   # ip -> {"serial": str|None, "ts": epoch}


def follow(logfile):
    logfile.seek(0, os.SEEK_END)
    while True:
        line = logfile.readline()
        if not line:
            time.sleep(0.5)
            continue
        yield line.rstrip("\n")


def parse_line(line):
    # Expected format from rsyslog template:
    # 2025-12-10T18:22:33+00:00 172.31.47.226 hostname SEVERITY FACILITY message...
    parts = line.split(" ", 5)
    if len(parts) < 6:
        return {
            "raw": line,
            "parse_error": True,
            "timestamp": datetime.utcnow().isoformat() + "Z",
        }

    ts_str, src_ip, hostname, severity, facility, message = parts
    return {
        "timestamp": ts_str,
        # ============================================================
        # Use the key you want in the JSON:
        # ============================================================
        "IP_Address": src_ip,
        "hostname": hostname,
        "severity": severity,
        "facility": facility,
        "message": message,
    }


def ensure_dir(path):
    os.makedirs(path, exist_ok=True)


# ============================================================
# Creds format supported:
# {
#   "default": {"user":"ADMIN","pass":"ADMIN"},
#   "hosts": {
#     "172.31.47.226": {"user":"ADMIN","pass":"SOMETHINGELSE"},
#     "172.31.47.224": {"user":"ADMIN","pass":"..."}
#   }
# }
# ============================================================
def load_creds():
    global _creds_cache
    if _creds_cache is not None:
        return _creds_cache

    try:
        with open(CREDS_FILE, "r") as f:
            _creds_cache = json.load(f)
    except Exception:
        # Phase-1 fallback if file is missing/bad
        _creds_cache = {"default": {"user": "ADMIN", "pass": "ADMIN"}, "hosts": {}}

    if "hosts" not in _creds_cache or not isinstance(_creds_cache["hosts"], dict):
        _creds_cache["hosts"] = {}
    if "default" not in _creds_cache or not isinstance(_creds_cache["default"], dict):
        _creds_cache["default"] = {"user": "ADMIN", "pass": "ADMIN"}

    return _creds_cache


def get_creds_for_ip(ip: str):
    creds = load_creds()
    host_entry = creds.get("hosts", {}).get(ip)
    if isinstance(host_entry, dict):
        u = host_entry.get("user")
        p = host_entry.get("pass")
        if u and p:
            return u, p

    d = creds.get("default", {})
    u = d.get("user")
    p = d.get("pass")
    if u and p:
        return u, p

    return None, None


# ============================================================
# Redfish Serial lookup (cached)
# Uses: https://<ip>/redfish/v1/Systems/1
# ============================================================
def redfish_get_serial(ip: str):
    now = time.time()
    cached = _serial_cache.get(ip)
    if cached and (now - cached.get("ts", 0) < SERIAL_CACHE_TTL_SEC):
        return cached.get("serial")

    user, pw = get_creds_for_ip(ip)
    if not user or not pw:
        print(f"[bmc_gateway] No creds found for {ip}, skipping Redfish serial lookup", flush=True)
        _serial_cache[ip] = {"serial": None, "ts": now}
        return None

    url = f"https://{ip}/redfish/v1/Systems/1"
    cmd = [
        "curl", "-k", "-s",
        "--max-time", str(REDFISH_TIMEOUT_SEC),
        "-u", f"{user}:{pw}",
        url,
    ]

    try:
        out = subprocess.check_output(cmd, text=True, stderr=subprocess.PIPE)
    except subprocess.CalledProcessError as e:
        print(f"[bmc_gateway] Redfish curl failed for {ip}: exit={e.returncode} stderr={e.stderr!r}", flush=True)
        _serial_cache[ip] = {"serial": None, "ts": now}
        return None
    except Exception as e:
        print(f"[bmc_gateway] Redfish curl raised for {ip}: {e!r}", flush=True)
        _serial_cache[ip] = {"serial": None, "ts": now}
        return None

    serial = None
    try:
        data = json.loads(out)
        serial = (data.get("SerialNumber") or "").strip()
        if not serial:
            print(f"[bmc_gateway] Redfish response for {ip} had no SerialNumber field (or it was blank)", flush=True)
    except Exception as e:
        print(f"[bmc_gateway] Failed to parse Redfish JSON for {ip}: {e!r} raw={out[:200]!r}", flush=True)
        serial = None

    if not serial:
        serial = None

    _serial_cache[ip] = {"serial": serial, "ts": now}
    return serial


# ============================================================
# Option B: SERIAL_IP directory name
# ============================================================
def choose_dirname(event: dict) -> str:
    ip = (event.get("IP_Address") or "unknown").strip()
    hostname = (event.get("hostname") or "").strip()

    serial = redfish_get_serial(ip) if ip and ip != "unknown" else None

    if serial:
        safe_serial = serial.replace("/", "_").replace(" ", "_")
        return f"{safe_serial}_{ip}"

    if hostname:
        return hostname
    return ip


def main():
    # Load creds once (restart-after-update model)
    load_creds()

    if not os.path.exists(LOG_FILE):
        while not os.path.exists(LOG_FILE):
            time.sleep(1)

    with open(LOG_FILE, "r") as f:
        for line in follow(f):
            event = parse_line(line)

            ip = event.get("IP_Address")
            serial = redfish_get_serial(ip) if ip else None

            # ============================================================
            # ADD serial into the JSON event (what you asked for)
            # ============================================================
            event["SerialNumber"] = serial

            # Directory name = SERIAL_IP (Option B)
            dirname = choose_dirname(event)

            try:
                dt = datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00"))
            except Exception:
                dt = datetime.utcnow()
            date_str = dt.strftime("%Y-%m-%d")

            host_dir = os.path.join(BASE_DIR, dirname)
            ensure_dir(host_dir)

            out_path = os.path.join(host_dir, f"{date_str}.jsonl")
            with open(out_path, "a") as out:
                out.write(json.dumps(event, indent=2, ensure_ascii=False) + "\n\n")


if __name__ == "__main__":
    main()
