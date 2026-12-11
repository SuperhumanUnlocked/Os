# Os

Os is built as an organism of domains with separate authority. MK (Melissokómos)
decides what should be done and preserves governance decisions; M² (Mesítēs
Membrane) determines and enforces what is permitted right now; EC (Ergon Cheir)
executes permitted work and provides the operative capabilities, Chat and the
runtime included; Epoptis observes structure, state, behavior and change; E³
searches for, tests and validates better ways to operate. The code is the package
`os_organism/`; each component's sheet sits beside its code.

## Operating Os

| Task | Owning sheet |
|---|---|
| Start, stop, status, restart | [os_organism/EC/bootstrap/FACT_SHEET.md](os_organism/EC/bootstrap/FACT_SHEET.md) (entries, start campaign) and [os_organism/EC/mainhost_lifecycle/FACT_SHEET.md](os_organism/EC/mainhost_lifecycle/FACT_SHEET.md) (ownership, guard, stop) |
| Release, way back, handover | [tools/release/README.md](tools/release/README.md) |
| State: stores, migrations, snapshots, recovery | [os_organism/persistence/FACT_SHEET.md](os_organism/persistence/FACT_SHEET.md) |
| Governance: clients, grants, topology | [os_organism/MK/governance/FACT_SHEET.md](os_organism/MK/governance/FACT_SHEET.md) and [os_organism/MK/governance/ANCHOR_RUNBOOK.md](os_organism/MK/governance/ANCHOR_RUNBOOK.md) |
| Lane rebuild | [os_organism/persistence/FACT_SHEET.md](os_organism/persistence/FACT_SHEET.md), section "Lane state rebuild" |
| Configuration and environment overrides | [os_organism/config/FACT_SHEET.md](os_organism/config/FACT_SHEET.md) |

## Repository checks

Run with the repository interpreter, `.\.venv\Scripts\python.exe`:

- `tools/check-gitattributes.py` — verifies that binary content is marked binary in `.gitattributes`.
- `tools/check_import_boundaries.py` — observes the cross-domain import graph of `os_organism/**` and fails only when a pinned boundary moves.
- `tools/provision_mcp_http_candidate.py` — provisions a fresh candidate state root for the MCP HTTP origin (dev only).
