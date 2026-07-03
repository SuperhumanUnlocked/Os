# BL-062 AP-2 — governance.db Live Rebuild Runbook (Path X)

**Operator:** Mirko, on the ProArt P16 (the host that owns `governance.db` and controls Spark).
**Executor scripts run read-only until step 5.** Claude Code has already rehearsed this GREEN on a
temp copy of the live DB; this runbook is the live application.

## What this does
Migration `006` rebuilds `clients` **in place** (its `INSERT..SELECT` preserves every live row —
authz flags, `workspace_root`, everything) and creates an empty `client_bindings`. The only data
`migrate` cannot produce is the deployment-local bindings, so a small **captured delta**
(`workspace_root` + `service.yaml` IP bindings) is applied afterward.

- **Preserved by the migration itself:** all 7 clients' authz matrix + `workspace_root`.
- **Restored by the captured delta:** `client_bindings` rows (6, incl. `internal_2`'s two IPs).

> The from-scratch path (`drop → migrate → seed`) is **not** used here — in-place migrate loses
> nothing. From-scratch would restore only seed-default authz (governance has no baseline-import
> arm); that durability gap is owned by **BL-062 AP-3.5** and is out of scope for this rebuild.

## Preconditions
- Commit 1 (`feat(mk): rebuild clients schema + client_bindings`) is committed.
- Live `governance.db` is at schema **v5** (pre-006). Confirm: `... persistence status`.
- Gepetto Workbench is **stopped** (nothing may write `governance.db` during the rebuild).

## Steps — run from `D:\Lab` in PowerShell

Set the environment once:
```powershell
$env:PYTHONPATH = "D:\Lab"
```

**1. Rehearse (must print `REHEARSAL: GREEN`, exit 0). Read-only — builds temp DBs only.**
```powershell
.\Gepetto\venv\Scripts\python.exe -m Gepetto.MK.governance.bl062_ap2.rehearse
```

**2. Capture the delta to a durable file (read-only). Inspect: 3 workspace_root, 6 bindings.**
```powershell
.\Gepetto\venv\Scripts\python.exe -m Gepetto.MK.governance.bl062_ap2.capture_delta capture --out .\bl062_delta.json
```

**3. Take an explicit pre-rebuild snapshot (BL-054 restore point).**
```powershell
.\Gepetto\venv\Scripts\python.exe -m Gepetto.persistence snapshot --db governance
```

**4. Migrate the live DB (in-place rebuild via 006; auto-takes a pre-migration snapshot too).**
```powershell
.\Gepetto\venv\Scripts\python.exe -m Gepetto.persistence migrate up --db governance
```

**5. Apply the captured delta (populates `client_bindings`; `workspace_root` re-applied idempotently).**
```powershell
.\Gepetto\venv\Scripts\python.exe -m Gepetto.MK.governance.bl062_ap2.capture_delta apply --db .\Gepetto\MK\governance\data\governance.db --delta .\bl062_delta.json
```

**6. Verify the live rebuild (must print `VERIFY: GREEN`, exit 0).**
```powershell
.\Gepetto\venv\Scripts\python.exe -m Gepetto.MK.governance.bl062_ap2.capture_delta verify --db .\Gepetto\MK\governance\data\governance.db --delta .\bl062_delta.json
```

**7. Bring the Workbench up and smoke `internal_2` File-Ops (still gated by `service.yaml` until AP-4).**

## Rollback (if step 6 is RED or anything looks wrong)
Restore the pre-rebuild snapshot (governance recovery is snapshot-only binary restore):
```powershell
.\Gepetto\venv\Scripts\python.exe -m Gepetto.persistence recover --db governance
```
Then re-verify status: `.\Gepetto\venv\Scripts\python.exe -m Gepetto.persistence status`.

## Post-rebuild expected state
- `_schema_version` = **6**; `clients` = 7 rows (authz + `workspace_root` unchanged from live).
- `client_bindings` = 6 rows: `internal_2` → `127.0.0.1` + `192.168.50.197`; `internal_0` →
  `127.0.0.1` + `::1`; `external_1` → `::1`; `external_2` → `::1`.

## Heads-up for AP-4 (not actioned here — ground truth)
The captured bindings faithfully mirror today's `service.yaml`, which binds **external** clients
(`external_1`, `external_2`) by **IP** (`::1`). The BL-062 topology model assigns external clients
`process_anchor`, not `ip_allowlist`. Migration `006`'s CHECK permits `ip_allowlist` for any client
(no `client_kind`↔`binding_kind` CHECK — that is a resolver concern), so these rows are schema-valid
and lossless. **AP-4** must decide how external clients transition from IP binding to
`ACCESS_ADAPTER_ANCHOR`; until then their `ip_allowlist` rows are preserved as-is.
