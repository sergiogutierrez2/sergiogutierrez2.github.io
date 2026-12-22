import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine"))
import json
from classifier import classify_event
from correlator import correlate_events
from rules import decide_incident_action
from ticket_builder import build_ticket_payload
os.environ.update(SN_INSTANCE="https://<instance>.service-now.com", SN_USERNAME="x", SN_PASSWORD="x")
from servicenow_adapter import ServiceNowAdapter

def ev(ts, ip, host, serial, sev, msg):
    return {"timestamp": ts, "IP_Address": ip, "hostname": host, "severity": sev,
            "facility": "user", "message": msg, "SerialNumber": serial}

B = ("172.31.47.226", "us-0310-ws.supermicro.com", "S1234512345")
C = ("172.31.47.224", "", "S1234512346")
events = [
 ev("2025-12-30T03:19:15+00:00", *B, "crit", "Health EventLog | 2025/12/30 03:19:15 | 172.31.47.226 | Critical | Upper Critical - going high - Assertion | Temperature(CPU1 VRM1 Temp)"),
 ev("2025-12-30T03:24:41+00:00", *B, "info", "Health EventLog | 2025/12/30 03:24:41 | 172.31.47.226 | Information | Processor automatically throttled - Assertion | Processor(CPU2 Temp)"),
 ev("2025-12-30T03:25:01+00:00", *B, "crit", "Health EventLog | 2025/12/30 03:25:01 | 172.31.47.226 | Critical | Upper Non-Recoverable - going high - Assertion | Temperature(CPU1 VRM1 Temp)"),
 ev("2025-12-30T03:30:12+00:00", *B, "info", "Maintenance EventLog | 2025/12/30 03:30:12 | 172.31.47.226 | Information | Web login was successful | WEB ADMIN(ADMIN)"),
 ev("2025-12-30T03:31:40+00:00", *C, "info", "Maintenance EventLog | 2025/12/30 03:31:40 | 172.31.47.224 | Information | iKVM was launched | WEB ADMIN(ADMIN)"),
 ev("2025-12-30T03:33:05+00:00", *C, "info", "Maintenance EventLog | 2025/12/30 03:33:05 | 172.31.47.224 | Information | The system was configured to power reset successfully"),
]
print("=== STEP 1: CLASSIFY ===")
pairs=[]
for e in events:
    c=classify_event(e); pairs.append({"event":e,"classified":c})
    print(f"{e['timestamp'][11:19]}  {e['SerialNumber']}  {c['normalized_severity']:<8} {c['category']:<14} {c['problem']:<28} hint={c['action_hint']}")
print("\n=== STEP 2-3: CORRELATE + DECIDE ===")
incidents=correlate_events(pairs)
ticket=None
for i in incidents:
    d=decide_incident_action(i)
    print(f"{i['correlation_key']:<34} events={i['count']}  highest={i['highest_severity']:<8} -> {d}")
    if d=="CREATE_TICKET" and ticket is None: ticket=build_ticket_payload(i,d)
print("\n=== STEP 4: TICKET PAYLOAD (ticket_builder.py) ===")
print("priority:", ticket["priority"]); print("summary: ", ticket["summary"]); print(ticket["log_section"])
print("\n=== STEP 5: SERVICENOW INCIDENT BODY (servicenow_adapter.py) ===")
body=ServiceNowAdapter().build_incident_body(ticket)
for k in ["short_description","category","subcategory","impact","urgency","u_correlation_key","u_host_id","u_event_count","u_highest_severity"]:
    print(f"{k:<20}= {body[k]}")
