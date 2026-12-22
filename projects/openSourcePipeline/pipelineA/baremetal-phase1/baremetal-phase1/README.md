# Baremetal Phase 1 — Ansible + BMC Syslog (Redfish)

Goal: Configure Supermicro BMCs to forward syslog to Blade A (collector) using Redfish.

## Prereqs (Blade A)
- Ubuntu 24.04
- Ansible installed
- Network reachability to BMC IPs (HTTPS 443)
- BMC syslog receiver on Blade A already listening (UDP 514 in our setup)

Install ansible:
```bash
sudo apt update
sudo apt install -y ansible
ansible --version
```
