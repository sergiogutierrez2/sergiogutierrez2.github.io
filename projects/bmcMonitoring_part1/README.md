# Baremetal BMC Event Collection & Monitoring — Part 1

Out-of-band hardware monitoring for bare-metal servers using only their BMCs: no agents on the target OS.
A 3-blade lab (one monitoring node, two target nodes) was built as a miniature of a 500+ node design: everything is inventory-driven so the same playbooks and services scale by growing the inventory.

Project page: https://sergiogutierrez.dev/bmcMonitoringOne.html
Part 2 (automated ServiceNow ticketing): https://sergiogutierrez.dev/bmcMonitoringTwo.html

## Layout

| Folder | What it is |
|---|---|
| `phase0-monitoring-node/` | Builds the monitoring node from a bare Ubuntu box (`pipelineA_full_setup.sh`, `setup_monitoring_node.yml`) |
| `phase1-syslog-gateway/` | `10-bmc.conf` (rsyslog listener on UDP 514), `bmc_gateway.py` + `bmc-gateway.service` (raw syslog → per-server daily JSONL, serial number added via Redfish) |
| `phase1-ansible/` | Generates the Ansible inventory from a provisioning spreadsheet, then `configure_bmc_syslog.yml` PATCHes each BMC's syslog target over Redfish and verifies it |
| `phase2-snmp/` | `snmpHeartbeat.sh`: SNMPv2c reachability check (ALIVE / UNREACHABLE) for every BMC; `BMC_resetTargetNodes.sh` to test it with a BMC cold reset |
| `phase3-prometheus-grafana/` | Docker Compose stack: Prometheus + snmp_exporter + Grafana |
| `test-events/` | `SELerrors_x11.sh` / `SELerrors_x12.sh`: generate real BMC health events by temporarily moving sensor thresholds with `ipmitool`, then restoring them |

## Data flow

```
BMC (target nodes) --syslog UDP 514--> rsyslog (/var/log/bmc-raw.log)
                                         --> bmc_gateway.py --> /var/log/bmc-events/<SERIAL_IP>/<date>.jsonl
BMC (target nodes) <--SNMP polls-- snmp_exporter <-- Prometheus <-- Grafana dashboards
```

## Not included

`creds.json`, the generated `inventory/hosts.ini`, and `BaremetalProvisioning.xlsx` (the spreadsheet the inventory is generated from: columns `Hostname, IP_Address, Username, Password`).
