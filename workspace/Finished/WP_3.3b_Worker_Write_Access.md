# WP 3.3b — Worker Write Access

**Version:** v0.5 (Concept — Triangle APPROVED, corrections integrated)  
**Date:** 2026-03-23  
**Author:** Claude (concept), Mirko (decisions, unified client model)  
**Status:** APPROVED — ChatGPT + Gemini unanimous (v0.4 + corrections)  
**Prerequisite:** WP 3.4x complete (S0-based routing, AD-3.14)  
**Justification Gate:** PASS (Q3: unblocks 3.6/3.8, Q4: every write task fails, Q5: TA §3)

---

## 1. Context & Goal

Workers are read-only. Every "implement X" or "edit file Y" task fails. This blocks WP 3.6/3.8.

**Goal:** Enable workers to write, edit, append, and delete files through S1. Governed by per-client approval settings (read_auto_approve, write_auto_approve) stored in SQLite, manageable via Governance Panel UI, and switchable at runtime.

**Key Design Principle (Mirko):** No distinction between client types. All clients (External Claude, Internal Worker) go through the same governance model. Per-client settings determine whether operations execute directly or go through the existing approval workflow.

---

## 2. Invariants

### INV-1: Zone Enforcement Precedes Approval Policy
> Auto-approve does NOT weaken zone enforcement. Zone denial is terminal and precedes approval-policy evaluation. Zone denials are audited as `decision: "zone_denied"`, distinct from `auto_approved` or `pending_confirmation`.

### INV-2: Write Operation Limit
> A worker task MUST NOT execute more than `max_write_ops_per_task` successful mutating tool operations. Any write tool returning a success result counts — both immediate (HTTP 200) and polled (202 → approved → success). Failed writes, zone denials, and validation errors do not count. `WRITE_LIMIT_EXCEEDED` is a controlled governance termination, not an error.

### INV-3: Audit Independence
> Audit logging and human confirmation are separate domains. Every write operation is logged regardless of approval mode. Audit entries include `confirmation_policy` (auto/always) and `decision` (auto_approved/pending_confirmation/zone_denied/denied).

### INV-4: Unified Client Model
> All clients use the same governance mechanism. The approval workflow (ConfirmationHub + Governance Panel) is identical for all clients. Only the per-client settings differ. Settings are runtime-changeable via Governance Panel UI. Runtime changes apply to new operations only — not retroactively to already-pending requests or in-progress poll cycles.

### INV-5: ConfirmationHub = Workflow Engine, Not Policy Engine
> Policy decision (auto vs. workflow) is made by S1 `check_access()` reading client settings. ConfirmationHub only implements the workflow path (pending → approve/reject → execute). ConfirmationHub must never be treated as a policy authority.

---

## 3. Semantic Clarification: `read_auto_approve` vs. Session Gate

The `read_auto_approve` setting controls **session-gate bypass** for read operations. It does NOT create per-read pending confirmations.

| Setting | External Client (claude_desktop) | Local Client (spark_llm) |
|---------|--------------------------------|--------------------------|
| `read_auto_approve = false` | Existing session workflow: session_required → Governance Panel approve → 3h session | No practical effect (local_remote has no session gate) |
| `read_auto_approve = true` | Session gate bypassed, reads execute directly | No change (already direct) |

The existing session workflow for external clients is **not touched** by this WP. `read_auto_approve` is a session-gate bypass toggle, not a confirmation-workflow toggle.

For writes, the semantics are simpler: `write_auto_approve` controls whether write operations go through ConfirmationHub or execute directly. Same mechanism for all clients.

---

## 4. IST Analysis

### 4.1 Key Finding: check_access() Step 4 is Hardcoded

`clients.yaml` has `confirmation` fields per client, but `check_access()` ignores them — all writes are hardcoded to `pending_confirmation`. The infrastructure exists, it just needs wiring.

### 4.2 Gap Summary

| # | Gap | Fix |
|---|-----|-----|
| G1 | `check_access()` ignores approval settings | Wire step 4 to read from client_settings DB |
| G2 | No Client Settings DB | `client_settings` table in `access.db` |
| G3 | No API for client settings | GET/PUT /ops/clients endpoints |
| G4 | `tool_schema.py`: missing edit/delete | Add 2 tools (11 total) |
| G5 | S1 HTTP: missing /access_edit, /access_delete | Dual-path endpoints (200 or 202) |
| G6 | S5: no HTTP 202 handling | Blocking poll in execute_tool_call() |
| G7 | Worker Policy: write denied | Enable all 4 write tools, add max_write_ops_per_task |
| G8 | No Governance Panel client section | Checkboxes for read/write auto-approve |

---

## 5. Architectural Decisions

### AD-3.15: Unified Client Approval Model (Mirko)
Per-client boolean settings: `read_auto_approve`, `write_auto_approve`. Stored in SQLite `client_settings` in `access.db`. `clients.yaml` seeds on first run (DB-wins after that — YAML never overwrites existing DB rows). Default for `spark_llm`: read=auto, write=always (conservative start, switchable via UI).

### AD-3.16: Execution Bound (Triangle + Mirko)
`max_write_ops_per_task: 10` in worker_policy.yaml. Counts all successful mutating tool results (immediate 200 and polled 202→success). `WRITE_LIMIT_EXCEEDED` = governance termination.

### AD-3.17: S5 Blocking Poll for Pending Writes
When S1 returns HTTP 202, S5 polls `/ops/pending/{request_id}` every 5s (max 45s). Same pattern as MCP adapter. Required because default spark_llm write is `always`.

---

## 6. Design

### 6.1 Client Settings Storage

```sql
CREATE TABLE IF NOT EXISTS client_settings (
    client_id          TEXT PRIMARY KEY,
    read_auto_approve  INTEGER DEFAULT 0,  -- 0=workflow, 1=auto
    write_auto_approve INTEGER DEFAULT 0,  -- 0=workflow, 1=auto
    updated_at         TEXT NOT NULL,
    updated_by         TEXT DEFAULT 'system'
);
```

**Seed logic (startup):** For each client in `clients.yaml`, INSERT if `client_id` not in DB. Map `confirmation.read: auto` → `read_auto_approve=1`, etc. Existing DB rows are never overwritten (DB-wins).

### 6.2 check_access() Step 4 (policy-driven)

```python
if action in ("write", "append", "edit", "delete"):
    if self._get_write_auto_approve(client_id):
        return AccessDecision(status="allow", ...)
    else:
        return AccessDecision(status="pending_confirmation", ...)
```

Fallback chain: DB row → clients.yaml confirmation → default `always` (fail closed).

### 6.3 Dual-Path HTTP Endpoints

All write endpoints (/access_write, /access_append, /access_edit, /access_delete):
- `check_access()` returns `allow` → execute directly → HTTP 200
- `check_access()` returns `pending_confirmation` → ConfirmationHub → HTTP 202

### 6.4 S5 Blocking Poll

```python
if resp.status_code == 202:
    request_id = resp.json().get("request_id")
    → poll GET /ops/pending/{request_id} every 5s (max 45s)
    → executed → success envelope
    → rejected → error envelope
    → timeout → error envelope (WRITE_APPROVAL_TIMEOUT)
```

`spark_llm` added to `ops.visible_client_ids` for poll access. Note: this is a temporary pragmatic reuse of `visible_client_ids` for worker polling; narrower request-scoped visibility may be extracted later.

### 6.5 Write-Ops Counter

```python
WRITE_TOOL_NAMES = {"access_write", "access_append", "access_edit", "access_delete"}

# In run_worker_task():
write_ops_count = 0
# After ANY successful write result (immediate 200 OR polled 202→success):
if tool_name in WRITE_TOOL_NAMES and result_status == "success":
    write_ops_count += 1
    if write_ops_count >= max_write_ops:
        → Termination.WRITE_LIMIT_EXCEEDED
        → WorkerResult includes: write_ops_count, last_write_tool_name
```

### 6.6 Governance Panel Client Section

```
┌─ Client Approval Settings ────────────────────┐
│                                                │
│  claude_desktop          Read: [✓]  Write: [ ] │
│  chatgpt_desktop         Read: [✓]  Write: [ ] │
│  spark_llm               Read: [✓]  Write: [ ] │
│                                                │
│  [✓] = Auto (direct execution)                 │
│  [ ] = Approval required (workflow)            │
└────────────────────────────────────────────────┘
```

Checkbox → PUT /ops/clients/{client_id} → DB update → immediate effect on **new** operations.

### 6.7 Client Settings API

```
GET  /ops/clients                 → list all clients with settings
PUT  /ops/clients/{client_id}     → update settings
     Body: {"read_auto_approve": true, "write_auto_approve": false}
```

Mounted on S1 (:8100) alongside /ops/pending and /ops/sessions.

---

## 7. Affected Files

| File | Change | AP |
|------|--------|-----|
| `EC/workerbee/tool_schema.py` | +access_edit, +access_delete (11 tools), WRITE_TOOL_NAMES | AP-1 |
| `EC/file_service/access_service.py` | check_access() step 4, _get_write_auto_approve(), client_settings DB | AP-2 |
| **New:** `EC/file_service/adapters/http_endpoints_ops_clients.py` | GET/PUT /ops/clients | AP-2 |
| `EC/file_service/adapters/http_adapter.py` | Mount ops_clients router | AP-2 |
| `EC/file_service/config/service.yaml` | spark_llm in ops.visible_client_ids | AP-2 |
| `MK/policies/clients.yaml` | Add edit/delete confirmation keys | AP-2 |
| `EC/file_service/adapters/http_endpoints_fileops.py` | /access_edit (AP-3a), /access_delete (AP-3b) | AP-3a/3b |
| `MK/policies/worker_policy.yaml` | 4 write tools allowed, max_write_ops_per_task: 10 | AP-4 |
| `EC/workerbee/result_envelope.py` | WRITE_LIMIT_EXCEEDED, WRITE_APPROVAL_TIMEOUT, Limits field | AP-4 |
| `EC/workerbee/http_adapter.py` | LimitsModel: max_write_ops_per_task | AP-4 |
| `M2/policy/worker_policy.py` | evaluate_limits() reads max_write_ops_per_task | AP-4 |
| `EC/workerbee/worker_loop.py` | HTTP 202 poll (AP-5), write-ops counter (AP-6) | AP-5/6 |
| `EC/ui/js/panels/governance-panel.js` | Client settings section | AP-7 |
| `EC/ui/js/services/access-client.js` | getClientSettings(), updateClientSettings() | AP-7 |

---

## 8. Implementation Plan (APs)

### AP-0: Feature Branch (~5min)

1. Create feature branch `feature/3.3b-worker-write` from master

```powershell
cd D:\Lab
git checkout -b feature/3.3b-worker-write
```

No commit — branch creation only.

### AP-1: Write Tools in Schema (~1h)

1. Add `access_edit` to CANONICAL_TOOLS: params path, edits (array {old_text, new_text}), dry_run (bool). Description must explain dry_run: "If true, returns preview/diff without writing."
2. Add `access_delete` to CANONICAL_TOOLS: param path
3. Add `WRITE_TOOL_NAMES` constant
4. Verify ALL_TOOL_NAMES = 11
5. Tests: format_openai_tools returns 11, get_http_endpoint for edit/delete

**Commit:** `feat(s5): AP-1 add access_edit and access_delete to tool schema`

### AP-2: S1 Approval Wiring + Client Settings DB + API (~3h)

1. Create `client_settings` table in access.db
2. Seed from clients.yaml on first init (DB-wins: skip if row exists)
3. `_get_write_auto_approve(client_id)` and `_get_read_auto_approve(client_id)`: DB → YAML fallback → default false
4. Modify check_access() step 4: policy-driven
5. Update clients.yaml: add edit/delete confirmation keys
6. spark_llm in ops.visible_client_ids (temporary pragmatic reuse for poll)
7. New http_endpoints_ops_clients.py: GET/PUT /ops/clients
8. Mount in http_adapter.py
9. Audit: add confirmation_policy + decision fields; zone denials as `zone_denied`
10. Tests: DB setting, YAML fallback, zone overrides auto (INV-1), API CRUD, seed-once behavior

**Commit:** `feat(s1): AP-2 client settings DB + approval policy wiring`

### AP-3a: S1 HTTP /access_edit (~1.5h)

1. Pydantic: EditRequest(path, edits: list[{old_text, new_text}], dry_run: bool = False)
2. POST /access_edit: dual path (200 auto / 202 pending)
3. Dry-run: read governance, returns preview/diff (200)
4. Audit for both paths
5. Tests: auto (200), pending (202), validation errors, dry_run

**Commit:** `feat(s1): AP-3a HTTP endpoint for access_edit`

### AP-3b: S1 HTTP /access_delete (~1h)

1. Pydantic: DeleteRequest(path)
2. POST /access_delete: dual path (200 auto / 202 pending)
3. Validation: file must exist, must be file
4. Audit for both paths
5. Tests: auto (200), pending (202), not-found, not-a-file

**Commit:** `feat(s1): AP-3b HTTP endpoint for access_delete`

### AP-4: Worker Policy + Governance Bundle (~1h)

1. worker_policy.yaml: all 4 write tools → allowed, max_write_ops_per_task: 10
2. result_envelope.py: Termination.WRITE_LIMIT_EXCEEDED, ToolErrorType.WRITE_APPROVAL_TIMEOUT, Limits.max_write_ops_per_task
3. http_adapter.py: LimitsModel Pydantic field
4. M2 worker_policy.py: evaluate_limits() reads new field
5. Tests: policy eval, bundle includes write limit

**Commit:** `feat(mk): AP-4 enable write tools and add max_write_ops_per_task`

### AP-5: S5 Blocking Poll for 202 (~2h)

1. Constants: WRITE_POLL_INTERVAL=5, WRITE_POLL_MAX=45
2. In execute_tool_call(): detect 202, extract request_id, poll loop
3. Poll: GET /ops/pending/{request_id} with X-Access-Client-Id header
4. Responses: executed→success, rejected→error, timeout→WRITE_APPROVAL_TIMEOUT
5. Tests: mock 202→executed, rejected, timeout

**Commit:** `feat(s5): AP-5 blocking poll for pending write approval`

### AP-6: S5 Write-Ops Counter (~1h)

1. Read max_write_ops_per_task from governance bundle
2. Track write_ops_count in run_worker_task()
3. Increment on ANY successful write result (immediate 200 AND polled 202→success)
4. On limit: WRITE_LIMIT_EXCEEDED with write_ops_count + last_write_tool in WorkerResult
5. Tests: count increments, limit triggers, polled success counted

**Commit:** `feat(s5): AP-6 write-ops counter with WRITE_LIMIT_EXCEEDED`

### AP-7: Governance Panel — Client Management UI (~2h)

1. Client Approval Settings section in governance-panel.js
2. Fetch from GET /ops/clients on activate
3. Per-client row: name + Read checkbox + Write checkbox
4. Checkbox → PUT /ops/clients/{id} → immediate effect (new ops only)
5. Toast on success/error
6. access-client.js: getClientSettings(), updateClientSettings()
7. Tests: manual — toggle, verify effect on next operation

**Commit:** `feat(ui): AP-7 client approval management in governance panel`

### AP-8: E2E Smoke + Docs (~1h)

1. E2E: worker write with write_auto_approve=false → 202 → Governance Panel approve → success
2. E2E: toggle spark_llm write to auto in UI → worker write → 200 → success
3. E2E: write limit exceeded → WRITE_LIMIT_EXCEEDED
4. Verify audit entries (confirmation_policy, decision)
5. Update master.md §6, Phase3_Strategic_Plan.md §6
6. Git merge + tag

**Commit:** `docs(workspace): AP-8 update docs for WP 3.3b`  
**Tag:** `v3.3b.0`

---

## 9. Testing Checklist

| Area | Test Type | Coverage |
|------|-----------|----------|
| Tool schema (11 tools) | Unit | format_openai_tools 11, get_http_endpoint all |
| Client settings DB | Unit | CRUD, seed-once (not overwrite), fallback chain |
| check_access() auto | Unit | write_auto_approve=true → allow |
| check_access() pending | Unit | write_auto_approve=false → pending |
| check_access() zone | Unit | Zone deny overrides auto (INV-1), audit as zone_denied |
| /ops/clients API | Unit | GET list, PUT update |
| /access_edit | Unit+Integ | auto (200), pending (202), dry_run, errors |
| /access_delete | Unit+Integ | auto (200), pending (202), not-found |
| S5 blocking poll | Unit (mock) | 202→executed, rejected, timeout |
| Write-ops counter | Unit (mock) | Immediate + polled success counted, limit triggers |
| MCP unchanged | Regression | ConfirmationHub path works |
| Audit fields | Unit | confirmation_policy, decision present |
| UI checkboxes | Manual | Toggle, verify on next op |
| E2E pending→approve | Manual | Worker → 202 → Panel → success |
| E2E auto | Manual | Toggle → worker → 200 |
| E2E limit | Manual | Exceed limit → clean termination |

---

## 10. Risks

| Risk | Mitigation |
|------|-----------|
| LLM writes garbage | Git, zones, write limit (INV-2), audit (INV-3) |
| Write loop | max_write_ops_per_task: 10 → termination |
| Poll timeout blocks worker | 45s max, then error, worker continues |
| Multi-file tasks slow with polling | Toggle to auto via Governance Panel (AD-3.15) |
| DB/YAML desync | DB authoritative at runtime, YAML seeds once only |
| UI change affects in-progress ops | Changes apply to new ops only (INV-4) |
| MCP regression | ConfirmationHub untouched, regression tests |
