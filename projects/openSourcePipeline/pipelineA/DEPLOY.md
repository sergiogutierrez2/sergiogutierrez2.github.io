# Pipeline A — Deployment Guide (Test Monitoring Node)

This assumes you've unzipped this package into `/root/pipelineA` on the test
monitoring node (`root@tester`, `172.28.121.105` / `172.28.122.110`), and
that Point 0 setup (ansible, tree, mysql-server, python3-venv, DNS fix) is
already done.

Everything below is **not yet executed on the node** — this is the plan.
Run these as root.

---

## 1. Deploy the "system" files (outside the repo)

These four files configure OS-level services and don't live inside the repo
folder itself — they go to their real system locations:

```bash
cp /root/pipelineA/system/10-bmc.conf /etc/rsyslog.d/10-bmc.conf
systemctl restart rsyslog
ss -ulnp | grep :514   # confirm rsyslog is now listening on UDP 514

cp /root/pipelineA/system/bmc-gateway.service /etc/systemd/system/bmc-gateway.service
cp /root/pipelineA/system/ticket-worker.service /etc/systemd/system/ticket-worker.service
systemctl daemon-reload

cp /root/pipelineA/system/bmc-ticket-worker.env.example /etc/bmc-ticket-worker.env
chmod 600 /etc/bmc-ticket-worker.env
```

**⚠️ Before starting the ticket-worker service:** edit `/etc/bmc-ticket-worker.env`
and set `DB_PASSWORD` to a real value once the `bmc_worker` MySQL user is
created (step 3 below). It's currently `REPLACE_ME`.

---

## 2. Create /etc/bmc-gateway/creds.json

`bmc_gateway.py` reads creds from `/etc/bmc-gateway/creds.json` at runtime
(not from the repo copy):

```bash
mkdir -p /etc/bmc-gateway
cp /root/pipelineA/baremetal-phase4/creds.json /etc/bmc-gateway/creds.json
mkdir -p /var/log/bmc-events
```

---

## 3. Set up MySQL for the ticket worker's state store

```bash
mysql -u root < /root/pipelineA/baremetal-phase4/schema.sql

mysql -u root -e "
CREATE USER IF NOT EXISTS 'bmc_worker'@'localhost' IDENTIFIED BY 'CHANGE_THIS_PASSWORD';
GRANT ALL PRIVILEGES ON bmc_tickets.* TO 'bmc_worker'@'localhost';
FLUSH PRIVILEGES;
"
```

Then update `DB_PASSWORD` in `/etc/bmc-ticket-worker.env` to match whatever
you set above.

---

## 4. Create the ticket_worker venv

`bmc_gateway.py` has no third-party dependencies (stdlib + `curl` subprocess
calls only) so it runs on system Python3 — no venv needed for it.

`ticket_worker.py` needs `requests` and `mysql-connector-python`:

```bash
python3 -m venv /root/pipelineA/baremetal-phase4/venv
/root/pipelineA/baremetal-phase4/venv/bin/pip install requests mysql-connector-python
```

---

## 5. Provision Target Node 1's BMC to forward syslog (Ansible)

```bash
cd /root/pipelineA/baremetal-phase1
bash syslogTargetNodes.sh
```

This runs `configure_bmc_syslog.yml` against `inventory/hosts.ini` (already
generated for Target Node 1 — `172.28.123.46`), PATCHing the BMC's Redfish
`Managers/1/Syslog` endpoint to forward to `172.28.122.110:514`.

If you ever add Target Node 2/3 (or more) later: add rows to
`inputs/BaremetalProvisioning.xlsx`, then re-run `bash updateInventory.sh`
to regenerate `inventory/hosts.ini` and `creds.json` — then re-run
`syslogTargetNodes.sh`.

---

## 6. Start the services

```bash
systemctl enable --now bmc-gateway.service
systemctl status bmc-gateway.service --no-pager

systemctl enable --now ticket-worker.service
systemctl status ticket-worker.service --no-pager
```

Watch `journalctl -u bmc-gateway -f` and `journalctl -u ticket-worker -f`
in separate terminals while testing.

---

## 7. Inject test errors and confirm the loop

```bash
bash /root/pipelineA/testing-tools/SELerrors.sh
```

This flips two different sensor thresholds on Target Node 1 (VCPU voltage,
then CPU1VRM1 temperature) to generate real Health Event Log entries, then
restores them. Watch for:

1. New JSONL files appearing under `/var/log/bmc-events/`
2. `ticket-worker` log lines showing `CREATED ServiceNow incident ...`
3. A new incident in ServiceNow at `https://<your-instance>.service-now.com`

---

## Known open items (not yet done — for discussion before touching code)

- **`servicenow_adapter.py` still targets the old field set.** It does not
  yet write `u_serial_number`, `u_bmc_ip`, or attach anything to the 8
  log/attachment fields built into the "Supermicro Ticket View." This is
  the next real code task.
- **Error variety is currently limited to 2 types** (voltage, thermal) in
  `SELerrors.sh`, since those are the sensor names confirmed to exist on
  the target hardware from the original script. Adding more types (power,
  storage) requires knowing Target Node 1's actual sensor list —
  `ipmitool sensor list` on the node will show what's available to target.
- **DB_PASSWORD is a placeholder** — must be set after creating the
  `bmc_worker` MySQL user (step 3).
- **This is the "v1" Ansible setup — Target Node 1 only.** Extending to
  Target Node 2 (GB300) and Target Node 3 just means adding rows to the
  xlsx and re-running the generator, per step 5 above. GB300's Redfish
  endpoints may behave differently — flagged as a known future wrinkle.
