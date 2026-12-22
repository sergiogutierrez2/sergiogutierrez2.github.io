# B200 HGX GPU Firmware Updater (Redfish)

A Python tool that updates the HGX firmware package on Supermicro B200 GPU servers (8× B200 SXM) out of band through the BMC's Redfish API. It replaces the manual BMC web-interface process with a scripted, validated, and logged workflow.

Project page: https://sergiogutierrez.dev/pythonThree.html

> **Status:** Redfish discovery was performed on a live B200 system, and the design follows a previously validated GB300 firmware updater. The live upload path (`--execute`) still needs to be validated on a dedicated test B200, so the script defaults to a read-only dry run.

## What it does

1. Connects to the BMC over Redfish (password is prompted securely if not given).
2. Runs pre-flight validation: system model, board model, exactly 8 HGX GPU firmware members, each `Updateable` and healthy, and the expected `MultipartHttpPushUri`.
3. Saves a "before" snapshot of every HGX firmware version.
4. **Dry run (default):** stops here. Nothing is uploaded and no power action is taken.
5. **With `--execute`:** asks you to type `UPDATE-B200`, then uploads the `.fwpkg` with a multipart POST to `/redfish/v1/UpdateService/upload`.
6. Polls the returned Redfish task until it completes or fails.
7. Sends `ResetType=FullPowerCycle`, waits for ping and Redfish to come back.
8. Re-validates the platform, saves an "after" snapshot, and prints which firmware versions changed.

Every run writes a log and the JSON snapshots to `runs/<bmc>_<timestamp>/`.

## Requirements

```bash
pip install -r requirements.txt      # or: sudo apt install python3-requests -y
```

## Usage

```bash
# Read-only preflight (default)
python3 b200_hgx_fw_updater.py --bmc <BMC_IP> --user ADMIN --firmware ./b200_hgx_package.fwpkg

# Live update (only on an approved test system)
python3 b200_hgx_fw_updater.py --bmc <BMC_IP> --user ADMIN --firmware ./b200_hgx_package.fwpkg --execute
```

| Option | Meaning |
|---|---|
| `--bmc` | BMC IP address (required) |
| `--user` | BMC username (default `ADMIN`) |
| `--password` | BMC password; prompted securely if omitted |
| `--firmware` | Path to the B200 HGX `.fwpkg` file (required) |
| `--execute` | Perform the upload and power cycle; without it the run is read-only |
| `--targets {none,all-hgx}` | Multipart `Targets` mode; `none` (default) matches the BMC web interface |
| `--skip-power-cycle` | Skip the full power cycle after a successful task (validation use only) |

## Redfish endpoints used

- `/redfish/v1/Systems/1`, `/redfish/v1/Chassis/1`
- `/redfish/v1/UpdateService`, `/redfish/v1/UpdateService/FirmwareInventory`
- `/redfish/v1/UpdateService/upload` (multipart firmware upload)
- `/redfish/v1/Systems/1/Actions/ComputerSystem.Reset` (`FullPowerCycle`)
