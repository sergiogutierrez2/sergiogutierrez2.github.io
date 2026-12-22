#!/usr/bin/env python3
"""
Supermicro B200 HGX Firmware Updater (discovery-based draft)
=============================================================

Purpose
-------
Update the HGX/B200 firmware package out-of-band through the BMC Redfish API.

This script is based on:
  - The previously validated GB300 Python updater architecture.
  - The GB300 Bash updater's task-monitoring pattern.
  - Live Redfish discovery performed on a Supermicro B200 system:
      Product: AS -A126GS-TNBR
      Board:   H14DSG-OD
      Redfish MultipartHttpPushUri:
          /redfish/v1/UpdateService/upload
      Eight GPU inventory members:
          HGX_FW_GPU_SXM_1 ... HGX_FW_GPU_SXM_8
      ResetType:
          FullPowerCycle

IMPORTANT
---------
The B200 upload itself has NOT yet been validated on a sacrificial/test B200.

The B200 GUI presents:
    (HGXFW) Package -> Select File -> Upload
with no per-GPU target selector.

Therefore this draft sends:
    UpdateParameters = {"@Redfish.OperationApplyTime": "Immediate"}
and DOES NOT send explicit Targets by default.

That mirrors the validated GB300 Compute Tray package behavior, but the B200
multipart field semantics still need one controlled live test.

Safety defaults
---------------
- Default mode is DRY RUN. It performs read-only discovery only.
- Use --execute to allow the firmware upload.
- A second confirmation is required before upload.
- The script refuses to flash unless it detects exactly 8 HGX GPU SXM firmware
  inventory members and a B200-like platform.
- The full power cycle is performed only after a successful update task.
- Before/after firmware snapshots and a log are saved.

Requirements
------------
    sudo apt install python3-requests -y

Examples
--------
Read-only preflight:
    python3 b200_hgx_fw_updater.py \
        --bmc <BMC_IP> \
        --user ADMIN \
        --firmware ./b200_hgx_package.fwpkg

Actual update (ONLY on an approved test system):
    python3 b200_hgx_fw_updater.py \
        --bmc <BMC_IP> \
        --user ADMIN \
        --firmware ./b200_hgx_package.fwpkg \
        --execute

Optional advanced test:
    --targets all-hgx
This explicitly sends every HGX firmware inventory URI as Targets.
Do NOT use this unless a controlled B200 test proves it is required.

"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    import requests
    from requests.auth import HTTPBasicAuth
    from requests.exceptions import RequestException
except ImportError:
    print("ERROR: Missing Python package 'requests'.")
    print("Install with: sudo apt install python3-requests -y")
    sys.exit(2)

requests.packages.urllib3.disable_warnings()  # type: ignore[attr-defined]


# =============================================================================
# CONSTANTS
# =============================================================================

EXPECTED_PRODUCT_HINTS = (
    "AS-A126GS-TNBR",
    "AS -A126GS-TNBR",
)

EXPECTED_BOARD_HINTS = (
    "H14DSG-OD",
)

EXPECTED_GPU_COUNT = 8

UPLOAD_ENDPOINT = "/redfish/v1/UpdateService/upload"
UPDATE_SERVICE = "/redfish/v1/UpdateService"
FIRMWARE_INVENTORY = "/redfish/v1/UpdateService/FirmwareInventory"
SYSTEM_URI = "/redfish/v1/Systems/1"
CHASSIS_URI = "/redfish/v1/Chassis/1"
RESET_ACTION = "/redfish/v1/Systems/1/Actions/ComputerSystem.Reset"

HTTP_TIMEOUT = 30
UPLOAD_TIMEOUT = 1800          # 30 min upload allowance
TASK_POLL_INTERVAL = 15
TASK_TIMEOUT = 3600            # 60 min task allowance
RECOVERY_TIMEOUT = 1800        # 30 min for BMC/Redfish recovery
PING_INTERVAL = 5
REDFISH_INTERVAL = 10
POWER_CYCLE_GRACE = 60


# =============================================================================
# LOGGING
# =============================================================================

class Tee:
    def __init__(self, path: Path):
        self.stdout = sys.stdout
        self.file = open(path, "a", buffering=1, encoding="utf-8")
        sys.stdout = self  # type: ignore[assignment]

    def write(self, data: str) -> int:
        self.stdout.write(data)
        self.file.write(data)
        return len(data)

    def flush(self) -> None:
        self.stdout.flush()
        self.file.flush()

    def close(self) -> None:
        sys.stdout = self.stdout
        try:
            self.file.close()
        except Exception:
            pass


def ts() -> str:
    return datetime.now().strftime("%H:%M:%S")


def info(msg: str) -> None:
    print(f"[{ts()}] {msg}")


def warn(msg: str) -> None:
    print(f"[{ts()}] WARNING: {msg}")


def error(msg: str) -> None:
    print(f"[{ts()}] ERROR: {msg}")


def banner(text: str, char: str = "=") -> None:
    width = 76
    print()
    print(char * width)
    print(text.center(width))
    print(char * width)


# =============================================================================
# REDFISH CLIENT
# =============================================================================

class BMCClient:
    def __init__(self, ip: str, username: str, password: str):
        self.ip = ip
        self.username = username
        self.password = password
        self.base_url = f"https://{ip}"
        self._session: Optional[requests.Session] = None

    @property
    def session(self) -> requests.Session:
        if self._session is None:
            s = requests.Session()
            s.auth = HTTPBasicAuth(self.username, self.password)
            s.verify = False
            self._session = s
        return self._session

    def reset_session(self) -> None:
        if self._session is not None:
            try:
                self._session.close()
            except Exception:
                pass
        self._session = None

    def get(self, path: str, timeout: int = HTTP_TIMEOUT) -> Dict[str, Any]:
        r = self.session.get(self.base_url + path, timeout=timeout)
        r.raise_for_status()
        if not r.text.strip():
            return {}
        return r.json()

    def post_json(self, path: str, payload: Dict[str, Any], timeout: int = HTTP_TIMEOUT) -> requests.Response:
        r = self.session.post(
            self.base_url + path,
            json=payload,
            timeout=timeout,
        )
        return r

    def redfish_alive(self) -> bool:
        try:
            r = self.session.get(self.base_url + "/redfish/v1/", timeout=10)
            return r.status_code == 200
        except Exception:
            return False

    def ping(self, timeout: int = 3) -> bool:
        try:
            result = subprocess.run(
                ["ping", "-c", "1", "-W", str(timeout), self.ip],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=timeout + 2,
            )
            return result.returncode == 0
        except Exception:
            return False

    # -------------------------------------------------------------------------
    # Inventory / platform discovery
    # -------------------------------------------------------------------------

    def get_system(self) -> Dict[str, Any]:
        return self.get(SYSTEM_URI)

    def get_chassis(self) -> Dict[str, Any]:
        return self.get(CHASSIS_URI)

    def get_update_service(self) -> Dict[str, Any]:
        return self.get(UPDATE_SERVICE)

    def list_inventory_uris(self) -> List[str]:
        data = self.get(FIRMWARE_INVENTORY)
        uris: List[str] = []
        for member in data.get("Members", []):
            uri = member.get("@odata.id")
            if uri:
                uris.append(uri)
        return uris

    def list_inventory_ids(self) -> List[str]:
        return [u.rstrip("/").split("/")[-1] for u in self.list_inventory_uris()]

    def get_inventory_member(self, member_id: str) -> Dict[str, Any]:
        return self.get(f"{FIRMWARE_INVENTORY}/{member_id}")

    def hgx_inventory_ids(self) -> List[str]:
        return [x for x in self.list_inventory_ids() if x.startswith("HGX_")]

    def gpu_fw_ids(self) -> List[str]:
        ids = [
            x for x in self.list_inventory_ids()
            if re.fullmatch(r"HGX_FW_GPU_SXM_[1-8]", x)
        ]
        return sorted(ids, key=lambda s: int(s.rsplit("_", 1)[1]))

    def snapshot_hgx(self) -> Dict[str, Any]:
        snap: Dict[str, Any] = {}
        for member_id in self.hgx_inventory_ids():
            try:
                d = self.get_inventory_member(member_id)
                snap[member_id] = {
                    "Version": d.get("Version"),
                    "Updateable": d.get("Updateable"),
                    "Status": d.get("Status"),
                }
            except Exception as exc:
                snap[member_id] = {"error": str(exc)}
        return snap

    # -------------------------------------------------------------------------
    # Firmware upload
    # -------------------------------------------------------------------------

    def upload_hgx_package(
        self,
        file_path: Path,
        target_mode: str = "none",
    ) -> Optional[str]:
        """
        Upload B200 HGX package using the discovered B200 endpoint:
            POST /redfish/v1/UpdateService/upload

        Default UpdateParameters:
            {"@Redfish.OperationApplyTime": "Immediate"}

        target_mode:
          none     = no Targets field (default; mirrors GUI + GB300 Compute Tray)
          all-hgx  = explicitly target every HGX_* FirmwareInventory member
        """
        params: Dict[str, Any] = {
            "@Redfish.OperationApplyTime": "Immediate",
        }

        if target_mode == "all-hgx":
            params["Targets"] = [
                f"{FIRMWARE_INVENTORY}/{member_id}"
                for member_id in self.hgx_inventory_ids()
            ]

        size_mb = file_path.stat().st_size / (1024 * 1024)
        info(f"Firmware package: {file_path.name}")
        info(f"Package size: {size_mb:.1f} MB")
        info(f"POST endpoint: {UPLOAD_ENDPOINT}")
        info(f"UpdateParameters: {json.dumps(params)}")

        with open(file_path, "rb") as fh:
            files = {
                "UpdateFile": (
                    file_path.name,
                    fh,
                    "application/octet-stream",
                ),
                "UpdateParameters": (
                    None,
                    json.dumps(params),
                    "application/json",
                ),
            }

            r = self.session.post(
                self.base_url + UPLOAD_ENDPOINT,
                files=files,
                timeout=UPLOAD_TIMEOUT,
            )

        info(f"Upload returned HTTP {r.status_code}")

        if r.status_code not in (200, 201, 202):
            error(f"Response body: {r.text[:2000]}")
            r.raise_for_status()

        # Prefer Location header.
        task_uri = r.headers.get("Location")

        # Then common Redfish body fields.
        if not task_uri:
            try:
                body = r.json()
                task_uri = (
                    body.get("@odata.id")
                    or body.get("TaskMonitor")
                    or body.get("Task")
                )
            except Exception:
                pass

        if task_uri:
            info(f"Task URI: {task_uri}")
        else:
            warn("No task URI was returned by the upload response.")

        return task_uri

    # -------------------------------------------------------------------------
    # Task monitoring
    # -------------------------------------------------------------------------

    def poll_task(self, task_uri: str) -> None:
        if task_uri.startswith("http"):
            m = re.match(r"https?://[^/]+(/.*)$", task_uri)
            if m:
                task_uri = m.group(1)

        task_uri = task_uri.rstrip("/")

        # If the BMC gives a TaskMonitor URI, keep it first; if it disappears later,
        # we treat that carefully rather than blindly assuming success.
        deadline = time.time() + TASK_TIMEOUT
        saw_real_task = False
        last_state = None
        last_pct = None

        info(f"Polling task: {task_uri}")

        while time.time() < deadline:
            try:
                r = self.session.get(
                    self.base_url + task_uri,
                    timeout=20,
                )

                if r.status_code == 404:
                    if saw_real_task and str(last_state).lower() in ("completed", "complete"):
                        info("Task monitor disappeared after completion.")
                        return
                    raise RuntimeError(
                        f"Task URI returned 404 before confirmed completion: {task_uri}"
                    )

                r.raise_for_status()

                if not r.text.strip():
                    warn("Task response was empty; continuing to poll.")
                    time.sleep(TASK_POLL_INTERVAL)
                    continue

                data = r.json()
                state = data.get("TaskState")
                status = data.get("TaskStatus")
                pct = data.get("PercentComplete")

                if state is not None or status is not None or pct is not None:
                    saw_real_task = True

                if state != last_state or pct != last_pct:
                    info(
                        f"TaskState={state} | TaskStatus={status} | "
                        f"PercentComplete={pct}"
                    )
                    last_state = state
                    last_pct = pct

                state_l = str(state).lower()
                status_l = str(status).lower()

                if state_l in ("completed", "complete"):
                    if status_l in ("ok", "warning", "none", ""):
                        info(f"Firmware update task completed with status={status}.")
                        return
                    raise RuntimeError(
                        "Task completed with non-success status:\n"
                        + json.dumps(data, indent=2)
                    )

                if state_l in ("exception", "killed", "cancelled", "canceled"):
                    raise RuntimeError(
                        "Firmware task failed:\n"
                        + json.dumps(data, indent=2)
                    )

            except RequestException as exc:
                warn(f"Task poll connection error: {exc}")

            time.sleep(TASK_POLL_INTERVAL)

        raise TimeoutError("Firmware task did not complete before timeout.")

    # -------------------------------------------------------------------------
    # Full power cycle
    # -------------------------------------------------------------------------

    def full_power_cycle(self) -> None:
        """
        The discovered B200 ComputerSystem.Reset ActionInfo explicitly advertises:
            ResetType = FullPowerCycle

        This is the Redfish candidate for the B200 SOP's GUI "AC Cycle".
        It must still be validated once on an approved test system.
        """
        payload = {"ResetType": "FullPowerCycle"}

        info(f"POST {RESET_ACTION}")
        info(f"Payload: {json.dumps(payload)}")

        r = self.post_json(RESET_ACTION, payload, timeout=30)

        info(f"FullPowerCycle returned HTTP {r.status_code}")

        if r.status_code not in (200, 202, 204):
            error(f"Response body: {r.text[:1000]}")
            r.raise_for_status()

    def wait_for_recovery(self) -> None:
        info(f"Waiting {POWER_CYCLE_GRACE}s before checking BMC recovery...")
        time.sleep(POWER_CYCLE_GRACE)

        start = time.time()
        deadline = start + RECOVERY_TIMEOUT

        info("Waiting for ping...")
        while time.time() < deadline:
            if self.ping():
                info(f"Ping OK after {int(time.time() - start)}s.")
                break
            time.sleep(PING_INTERVAL)
        else:
            raise TimeoutError("BMC never returned to ping after FullPowerCycle.")

        self.reset_session()

        info("Waiting for Redfish /redfish/v1/ ...")
        while time.time() < deadline:
            if self.redfish_alive():
                info(f"Redfish OK after {int(time.time() - start)}s.")
                return
            time.sleep(REDFISH_INTERVAL)

        raise TimeoutError("Ping returned, but Redfish did not recover in time.")


# =============================================================================
# VALIDATION
# =============================================================================

def normalize_model(s: Optional[str]) -> str:
    return re.sub(r"\s+", "", s or "").upper()


def validate_b200(client: BMCClient) -> Dict[str, Any]:
    banner("B200 PRE-FLIGHT VALIDATION")

    system = client.get_system()
    chassis = client.get_chassis()
    update_service = client.get_update_service()

    product = system.get("Model") or system.get("PartNumber") or ""
    board = chassis.get("Model") or ""

    info(f"System model : {product}")
    info(f"Chassis/board: {board}")
    info(f"PowerState   : {system.get('PowerState')}")
    info(f"System health: {system.get('Status')}")

    expected_product_norm = {normalize_model(x) for x in EXPECTED_PRODUCT_HINTS}
    product_ok = normalize_model(product) in expected_product_norm

    board_ok = any(
        normalize_model(board) == normalize_model(x)
        for x in EXPECTED_BOARD_HINTS
    )

    gpu_ids = client.gpu_fw_ids()
    info(f"HGX GPU firmware members found: {len(gpu_ids)}")
    for gpu_id in gpu_ids:
        d = client.get_inventory_member(gpu_id)
        info(
            f"  {gpu_id}: Version={d.get('Version')} "
            f"Updateable={d.get('Updateable')} "
            f"Health={(d.get('Status') or {}).get('Health')}"
        )

    upload_uri = update_service.get("MultipartHttpPushUri")
    info(f"MultipartHttpPushUri: {upload_uri}")

    if len(gpu_ids) != EXPECTED_GPU_COUNT:
        raise RuntimeError(
            f"Expected {EXPECTED_GPU_COUNT} HGX GPU SXM firmware members, "
            f"found {len(gpu_ids)}. Refusing to flash."
        )

    if upload_uri != UPLOAD_ENDPOINT:
        raise RuntimeError(
            f"BMC advertises unexpected MultipartHttpPushUri: {upload_uri!r}. "
            f"Expected {UPLOAD_ENDPOINT!r}. Refusing to flash."
        )

    # Product/board mismatch is treated as a hard failure unless BOTH inventory
    # and board identity strongly support the platform.
    if not product_ok:
        raise RuntimeError(
            f"System model {product!r} does not match expected B200 platform "
            f"{EXPECTED_PRODUCT_HINTS}. Refusing to flash."
        )

    if not board_ok:
        raise RuntimeError(
            f"Chassis/board model {board!r} does not match expected "
            f"{EXPECTED_BOARD_HINTS}. Refusing to flash."
        )

    # Ensure all 8 GPU entries are updateable and healthy.
    for gpu_id in gpu_ids:
        d = client.get_inventory_member(gpu_id)
        if d.get("Updateable") is not True:
            raise RuntimeError(f"{gpu_id} is not marked Updateable=true.")
        health = (d.get("Status") or {}).get("Health")
        if health not in (None, "OK"):
            raise RuntimeError(
                f"{gpu_id} health is {health!r}; refusing firmware update."
            )

    info("B200 pre-flight validation PASSED.")

    return {
        "system": system,
        "chassis": chassis,
        "update_service": update_service,
        "gpu_ids": gpu_ids,
    }


# =============================================================================
# SNAPSHOTS
# =============================================================================

def write_snapshot(client: BMCClient, path: Path, label: str) -> None:
    info(f"Writing {label} HGX firmware snapshot: {path}")
    payload = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "bmc_ip": client.ip,
        "system": client.get_system(),
        "chassis": client.get_chassis(),
        "hgx_firmware": client.snapshot_hgx(),
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


# =============================================================================
# CLI
# =============================================================================

def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Supermicro B200 HGX firmware updater (safe draft)"
    )
    p.add_argument("--bmc", required=True, help="BMC IP address")
    p.add_argument("--user", default="ADMIN", help="BMC username (default: ADMIN)")
    p.add_argument(
        "--password",
        default=None,
        help="BMC password. If omitted, you will be prompted securely.",
    )
    p.add_argument(
        "--firmware",
        required=True,
        help="Path to B200 HGX .fwpkg file",
    )
    p.add_argument(
        "--execute",
        action="store_true",
        help="Actually perform the upload and FullPowerCycle. Without this, read-only dry run.",
    )
    p.add_argument(
        "--targets",
        choices=("none", "all-hgx"),
        default="none",
        help=(
            "Multipart Targets mode. Default 'none' mirrors the B200 GUI and "
            "validated GB300 Compute Tray package flow. 'all-hgx' is experimental."
        ),
    )
    p.add_argument(
        "--skip-power-cycle",
        action="store_true",
        help=(
            "After successful upload/task, do NOT issue Redfish FullPowerCycle. "
            "Useful only for controlled validation."
        ),
    )
    return p.parse_args()


def main() -> int:
    args = parse_args()

    fw = Path(args.firmware).expanduser().resolve()
    if not fw.is_file():
        print(f"ERROR: Firmware file not found: {fw}")
        return 2

    if fw.suffix.lower() != ".fwpkg":
        print(f"ERROR: Expected a .fwpkg file, got: {fw.name}")
        return 2

    password = args.password
    if password is None:
        password = getpass.getpass(f"Password for {args.user}@{args.bmc}: ")

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir = Path(__file__).resolve().parent / "runs" / f"{args.bmc}_{timestamp}"
    run_dir.mkdir(parents=True, exist_ok=True)

    log_path = run_dir / "b200_hgx_updater.log"
    before_path = run_dir / "before_hgx_versions.json"
    after_path = run_dir / "after_hgx_versions.json"

    tee = Tee(log_path)

    try:
        banner("SUPER MICRO B200 HGX FIRMWARE UPDATER")
        info(f"BMC IP      : {args.bmc}")
        info(f"Username    : {args.user}")
        info(f"Firmware    : {fw}")
        info(f"Target mode : {args.targets}")
        info(f"Mode        : {'EXECUTE' if args.execute else 'DRY RUN'}")
        info(f"Run dir     : {run_dir}")

        client = BMCClient(args.bmc, args.user, password)

        info("Checking Redfish...")
        if not client.redfish_alive():
            raise RuntimeError(
                "Redfish is not reachable or authentication failed."
            )

        validate_b200(client)
        write_snapshot(client, before_path, "before")

        if not args.execute:
            banner("DRY RUN COMPLETE")
            print()
            print("No firmware was uploaded and no power action was performed.")
            print()
            print("When you have an approved test B200 and the correct .fwpkg:")
            print("  re-run with --execute")
            print()
            return 0

        banner("LIVE UPDATE CONFIRMATION", char="!")
        print()
        print("This will:")
        print(f"  1. POST {fw.name} to {UPLOAD_ENDPOINT}")
        print(f"  2. Use target mode: {args.targets}")
        print('  3. Send @Redfish.OperationApplyTime = "Immediate"')
        print("  4. Poll the returned Redfish task")
        if args.skip_power_cycle:
            print("  5. SKIP FullPowerCycle (--skip-power-cycle was specified)")
        else:
            print("  5. Send ResetType=FullPowerCycle")
            print("  6. Wait for ping + Redfish recovery")
            print("  7. Capture after-update HGX inventory")
        print()
        print("WARNING: The B200 multipart upload behavior has not yet been")
        print("validated on a live test system.")
        print()

        confirm = input("Type UPDATE-B200 to continue: ").strip()
        if confirm != "UPDATE-B200":
            info("Update aborted by user.")
            return 0

        banner("UPLOADING HGX FIRMWARE")
        task_uri = client.upload_hgx_package(
            fw,
            target_mode=args.targets,
        )

        if not task_uri:
            raise RuntimeError(
                "Upload succeeded but no Redfish task URI was returned. "
                "Do not power-cycle automatically; inspect the BMC task list."
            )

        banner("MONITORING UPDATE TASK")
        client.poll_task(task_uri)

        if args.skip_power_cycle:
            warn(
                "Firmware task completed, but FullPowerCycle was intentionally skipped."
            )
            write_snapshot(client, after_path, "after-task-no-power-cycle")
            return 0

        banner("FULL POWER CYCLE")
        client.full_power_cycle()
        client.wait_for_recovery()

        banner("POST-UPDATE VERIFICATION")
        validate_b200(client)
        write_snapshot(client, after_path, "after")

        before = json.loads(before_path.read_text(encoding="utf-8"))
        after = json.loads(after_path.read_text(encoding="utf-8"))

        before_hgx = before.get("hgx_firmware", {})
        after_hgx = after.get("hgx_firmware", {})

        print()
        print("HGX firmware changes:")
        changed = 0
        for member_id in sorted(set(before_hgx) | set(after_hgx)):
            bver = (before_hgx.get(member_id) or {}).get("Version")
            aver = (after_hgx.get(member_id) or {}).get("Version")
            if bver != aver:
                changed += 1
                print(f"  {member_id}: {bver} -> {aver}")

        if changed == 0:
            warn(
                "No HGX firmware versions changed. This may mean the package "
                "was already installed or the activation/update did not take effect."
            )
        else:
            info(f"{changed} HGX firmware inventory entries changed version.")

        banner("B200 HGX UPDATE WORKFLOW FINISHED")
        info(f"Log       : {log_path}")
        info(f"Before    : {before_path}")
        info(f"After     : {after_path}")
        return 0

    except KeyboardInterrupt:
        print()
        error("Interrupted by user.")
        return 130
    except Exception as exc:
        banner("UPDATE STOPPED", char="!")
        error(str(exc))
        error("No further update/power actions will be attempted.")
        return 1
    finally:
        tee.close()


if __name__ == "__main__":
    sys.exit(main())
