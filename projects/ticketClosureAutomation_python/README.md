# Ticket Closure Data Collector & RMA Automation

Two Python scripts that automate the closure paperwork for hardware service tickets. For each ticket owner, they collect the ticket list, look up the replaced parts, classify each repair, and fill in the RMA, shipping, and delivery fields that would otherwise be copied by hand from several spreadsheets.

Project page: https://sergiogutierrez.dev/pythonTwo.html

> All ticket data shown in the screenshots is sample data.

## Scripts

| Script | Input | Output | What it does |
|---|---|---|---|
| `spreadsheet_ticket_data_collector.py` | Master ticket list + source workbooks | `tickets_for_<owner>.xlsx` | Copies the owner's tickets, finds each defective part number and serial, classifies the repair (memory, HDD, PSU, motherboard, CPU/heat sink, RAID controller, blade, or no hardware replacement), writes the resolution code and description, and highlights cells that need review |
| `populate_rma_fields.py` | `tickets_for_<owner>.xlsx` + source workbooks | `tickets_for_<owner>2.xlsx` | Fills in RMA quantities, UPS orders, crosship RMA numbers, return/closed/delivered/submit dates, merges RMA groups, falls back to the EPM template for onsite times, and highlights out-of-order dates |

## Source workbooks (not included)

Place these in the same folder as the scripts:

- `Intel_Ticket_Closure_ISO_Compliance_Audit.xlsx` (master ticket list)
- `masterfile.xlsx`
- `billing.xlsx`
- `crosship.xlsx`
- `daily_assignments.xlsx`
- `onsite_inventory.xlsx`
- `EPM_Template.xlsx`

## Usage

```bash
pip install -r requirements.txt
python spreadsheet_ticket_data_collector.py   # choose an owner by name or number
python populate_rma_fields.py                 # choose the same owner
```

## Screenshots

Running `spreadsheet_ticket_data_collector.py`:

![Collector run](../../images/ticketCollectorRun.png)

Running `populate_rma_fields.py`:

![RMA fields run](../../images/ticketRmaFieldsRun.png)

Completed owner workbook:

![Owner workbook](../../images/ticketOwnerOutput.png)
