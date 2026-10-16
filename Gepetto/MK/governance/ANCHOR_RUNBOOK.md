# BL-062 AP-6 — External Anchor Cutover Runbook

> **HISTORICAL (BL-168 AP-5a, 2026-10-16).** This is the executed BL-062 cutover record, kept for
> its evidence; it is **not** a current Golden Path. Its commands ran from the checkout
> `D:\Gepetto_Os` against the then-live stores; today that checkout is a dev lane whose stores are
> `D:\Gepetto_Os\Gepetto\var\data\<role>`, and none of its steps reach production. Current truth:
>
> | Topic | Current source |
> |---|---|
> | Productive governance writes (`apply-topology`, snapshot, recover) | the production operator shell, `D:\Gepetto_PM\Core\Runbook.md` (release interpreter `D:\Gepetto_Prod\current\.venv`, `GEPETTO_INSTANCE_DIR=D:\Gepetto_Prod\instance`; store `D:\Gepetto_State\governance\governance.db`; direct interpreter calls, no `uv run`) |
> | Topology file | productive `D:\Gepetto_Prod\instance\client_topology.local.json`; a dev lane `<lane root>\Gepetto\MK\governance\config\client_topology.local.json` (`MK/governance/FACT_SHEET.md` § Provisioning: `apply-topology`) |
> | MCP client binding (Claude Desktop, ChatGPT) | command `D:\Gepetto_Prod\gepetto.cmd`, args `["mcp"]` — the adapter runs from the active release, not from `D:\Gepetto_Os` (`EC/file_service/config/claude_desktop_mcp.json.template`) |
> | Client IDs, anchors, bindings | `MK/governance/FACT_SHEET.md`; the live `governance.db` |
> | Step 5 oracle | historical, RED by design (below) |

**Operator:** Mirko, on the ProArt P16 (owns `governance.db` + the Claude Desktop config).
**What this does:** migrates `external_1` (Claude Desktop) and `external_2` (ChatGPT) from
the transitional `ip_allowlist ::1` binding to `process_anchor`, so the AP-4 resolver
authenticates external MCP clients by a per-client anchor. `internal_0` (Workbench/loopback)
and `internal_2` (Spark worker) are **never migrated** and stay reachable throughout — the
recovery path.

**Pre-verified by Claude Code:** the rehearsal (step 2) is GREEN on a temp copy of the live
DB, and the AP-4 resolver already resolves external-by-anchor + denies a wrong anchor on that
copy. Nothing below writes the live DB until step 4.

## Anchor values (deployment-local — never commit)
| client | anchor (`process_anchor` binding_value == `ACCESS_ADAPTER_ANCHOR`) |
|--------|--------|
| `external_1` (Claude Desktop) | `claude-desktop-01` |
| `external_2` (ChatGPT Desktop) | `chatgpt-01` — reaches the MCP adapter through the OpenAI tunnel; the adapter runs from `D:\Gepetto_Os` (BL-119 D31). The former "DB-only, no adapter configured" note described the BL-062 state and was corrected 2026-08-06 |

## Steps — run from `D:\Gepetto_Os` in PowerShell (single-line; `;` chains)

**0. Set env once**
```powershell
$env:PYTHONPATH = "D:\Gepetto_Os"
```

**1. Confirm the authored topology file exists** (gitignored; Claude Code generated it from the live roster)
```powershell
Test-Path .\Gepetto\MK\governance\config\client_topology.local.json
```

**2. Rehearse on a COPY (must print `REHEARSAL: GREEN`; writes nothing live)**
```powershell
uv run --locked python -m Gepetto.MK.governance.bl062_ap6_rehearse
```

**3. Snapshot the live DB (restore point before the live write)**
```powershell
uv run --locked python -m Gepetto.persistence snapshot --db governance
```

**4. Apply live** (delete+insert per client; externals -> process_anchor; internals unchanged; authz manifest applied)
```powershell
uv run --locked python -m Gepetto.MK.governance apply-topology
```

**5. Verify the live DB (read-only)**
```powershell
uv run --locked python -m Gepetto.MK.governance.bl062_ap6_rehearse verify
```
> **Historical BL-062 cutover oracle — NOT valid for current topology verification.**
> Its embedded expectation still encodes the original cutover state, including
> `internal_2 = 192.168.50.197`. That address was corrected to `192.168.50.151`
> on 2026-08-06 (BL-119 F8: the Spark's wifi interface was named where its
> ethernet source address belongs), so this command now reports RED by design.
> **Do not use its verdict to assess a current `apply-topology` result.** Read the
> per-client lines it prints — they show the live DB and are still useful — but
> ignore the summary. Replacement is owned by BL-106.
>
> To confirm a topology change today, compare directly and read-only: the client's
> bindings in `client_topology.local.json`, the same client's bindings in the live
> DB, and the absence of the superseded value.

**6. Update Claude Desktop's REAL config** — the load-bearing edit. Open
`%APPDATA%\Claude\claude_desktop_config.json` and, in the `gepetto-access` server's `env`,
set **both** (reference: `Gepetto/EC/file_service/config/claude_desktop_mcp.json`):
```json
"ACCESS_CLIENT_ID": "external_1",
"ACCESS_ADAPTER_ANCHOR": "claude-desktop-01"
```
> The live config previously had `ACCESS_CLIENT_ID: "claude_desktop"` — a legacy id that is
> invalid under the AP-1 format rule and resolves as `UNKNOWN_CLIENT`. It **must** become
> `external_1`, or Claude Desktop stays denied regardless of the anchor.

**7. Restart Claude Desktop** — the single manual act. Then exercise a file-read tool from
Claude Desktop; it should succeed (resolves via `claude-desktop-01`).

## Recovery path (if `external_1` is locked out after restart)
The cutover **cannot** lock out the operator: `internal_0` (Workbench UI, loopback
`ip_allowlist`) and `internal_2` (Spark) are untouched and keep working.

1. **Workbench still works** — use it to inspect; you are not locked out of governance.
2. **Re-check the anchor match** — the Desktop `ACCESS_ADAPTER_ANCHOR` must equal the DB
   `process_anchor` value. Read it directly from the live DB rather than from the
   historical oracle in step 5 — its `external_1` line is still accurate, its overall
   verdict is not. Compare against `ACCESS_ADAPTER_ANCHOR` in
   `%APPDATA%\Claude\claude_desktop_config.json`. They must be **identical**
   (`claude-desktop-01`). Also confirm `ACCESS_CLIENT_ID` is `external_1`, not `claude_desktop`.
3. **Fix + re-apply** — if the DB value is wrong, edit
   `Gepetto/MK/governance/config/client_topology.local.json` and re-run step 4
   (`apply-topology` is idempotent — delete+insert, no drift). If the Desktop env is wrong,
   fix it and restart (step 6-7).
4. **Full restore (last resort)** — roll back to the step-3 snapshot:
   ```powershell
   uv run --locked python -m Gepetto.persistence recover --db governance
   ```

## Expected post-cutover state (what step 5 confirms)
- `external_1` -> `process_anchor claude-desktop-01`; `external_2` -> `process_anchor chatgpt-01`.
- `internal_0` -> `ip_allowlist 127.0.0.1` + `::1` (loopback recovery intact).
- `internal_2` -> `ip_allowlist 127.0.0.1` + `192.168.50.197` (Spark worker intact).
- authz: `internal_0` worker stripped to 0 (gov/reg kept — bootstrap-protected, intended §4
  manifest correction); `internal_2` keeps worker=1. Unbound placeholders
  (`internal_1`/`internal_3`/`external_3`) untouched.
