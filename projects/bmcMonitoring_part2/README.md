# Baremetal BMC Event Collection & Monitoring — Part 2: Automated Incident Ticketing

Turns the BMC events collected in Part 1 into ServiceNow incidents: one ticket per real problem, with the noise (logins, remote-console sessions, config changes, BMC resets) filtered out and repeat events added to the open incident as work notes.

Project page: https://sergiogutierrez.dev/bmcMonitoringTwo.html
Part 1 (event collection, Ansible, SNMP, Prometheus/Grafana): https://sergiogutierrez.dev/bmcMonitoringOne.html

## Pipeline

```
/var/log/bmc-events/*/*.jsonl          (written by Part 1's bmc_gateway.py)
  -> event_reader.py       read + validate events
  -> classifier.py         severity, category, problem, action hint
  -> correlator.py         group by <serial>:<category> within a per-category time window
  -> rules.py              CREATE_TICKET / REVIEW / IGNORE
  -> ticket_builder.py     priority P1-P4, summary, description, recent events
  -> servicenow_adapter.py create incident (REST Table API) or append a work note
```

`ticket_worker.py` runs this continuously as a systemd service (`ticket-worker.service`), polling every 5 seconds. `state_store.py` + `schema.sql` (MySQL) keep track of processed events (by hash, so nothing is ticketed twice), open incidents, and ticket history. `ticket_engine_step1.py` is the earlier one-shot batch version.

## Correlation windows

| Category | Window | Typical decision |
|---|---|---|
| thermal | 2 hours | CREATE_TICKET when critical |
| power | 1 day | REVIEW |
| bmc | 1 day | IGNORE |
| auth, config, remote_console | 1 week | IGNORE |
| unknown | 1 day | ticket if critical/error, otherwise review/ignore |

Priority: critical thermal = P1, other critical = P2, error = P3, everything else = P4.

## Example

`examples/demo_run.py` runs the classifier, correlator, rules, ticket builder and the ServiceNow body mapping on six sample events (no network or database needed). Output: `examples/demo_output.txt`.

## Setup

```bash
mysql < engine/schema.sql
cp system/bmc-ticket-worker.env.example /etc/bmc-ticket-worker.env   # fill in ServiceNow + DB credentials
python3 engine/ticket_worker.py --bootstrap-now                       # ignore history, start from now
sudo cp system/ticket-worker.service /etc/systemd/system/ && sudo systemctl enable --now ticket-worker
```

Python packages: `requests`, `mysql-connector-python`.
