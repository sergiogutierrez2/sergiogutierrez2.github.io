# Open-Source Monitoring Pipeline (Pipelines A + B)

The continuation of the Baremetal BMC Event Collection & Monitoring project (July–September 2026): two complementary open-source monitoring pipelines for bare-metal servers, fused on one monitoring node and feeding ServiceNow incidents with evidence attached automatically.

Project pages:
- https://sergiogutierrez.dev/osPipeline.html — the pipelines, the fused design, and the ServiceNow results
- https://sergiogutierrez.dev/ansibleScale.html — Ansible provisioning and the scaling analysis

## Pipeline A — BMC-based (`pipelineA/`)

- `baremetal-phase0/` — builds the monitoring node (`pipelineA_full_setup.sh`, `setup_monitoring_node.yml`)
- `baremetal-phase1/` — generation-aware Ansible: `configure_bmc_syslog_x11.yml`, `_x12.yml`, `_gb300.yml`; `syslogTargetNodes.sh <generation>` runs the right one against the right inventory group
- `baremetal-phase4/` — the ticket engine: `bmc_gateway.py`, `classifier.py`, `correlator.py`, `rules.py`, `ticket_worker.py`, `state_store.py` + `schema.sql`, `servicenow_adapter.py`, and the evidence clients `loki_client.py` (Redfish/IPMI history), `os_log_client.py` (OS logs), `smart_client.py` (SMART/NVMe), `polling_client.py` (CPU/memory/disk/load)
- `system/` — rsyslog listener (UDP + TCP 514), systemd units, env template
- `testing-tools/` — error-injection scripts for X11, X12, H12 and GB300, plus a ticket export
- `DEPLOY.md` — step-by-step deployment guide

## Pipeline B — OS-based (`pipelineB/`)

- `ansible/provision_agents.yml` — Node Exporter, smartctl_exporter and Promtail on every target node
- `ansible/automation.yml` — single entry point that deploys the central stack (Prometheus, Loki, Grafana, IPMI exporter, Redfish/BMC collectors) and all target-node agents, then validates both sides
- `bmc-collector/bmc_health_collector.py` — Redfish EventService + IPMI SEL collector feeding Loki
- `remove_agents.sh` — clean removal of the target-node agents

## Not included

Credential files (`creds.json`, generated `hosts.ini`, the answers file with SSH/sudo passwords), provisioning spreadsheets, run logs, and virtual environments. In `bmc-ticket-worker.env.example` the ServiceNow instance and password are placeholders.
