# BL-05X — Pending Storage SQLite Migration
## Concept Document v1.5 (Post-Triangle Pass-6 Closure)

**Scope after split (2026-05-21):** Persistence Framework Adoption of `access.db` + Pending Storage migration from JSONL to SQLite. Hub return semantics remain Exception-based as today (TQ-7 lifted to follow-up BL-05Y). AuditLogger Retirement lifted to follow-up BL-068 (parallel-executable).

**v1.4 update (2026-05-23):** Triangle-approved v1.3 carried IST-numbers from 2026-05-21. Post-BL-068-merge IST-refresh corrected affected-component locations (M² stores, not S1), test-coverage scope (`test_mcp_governance.py` reload-mocks), LOC numbers, and `hub.reload()` line numbers. Two small in-scope mechanical findings added (`PRAGMA`-handling clarification, f-string SQL → parameter, header-summary cleanup). Architectural decisions, Triangle-resolved questions, and AP boundaries are unchanged. Larger Store-hygiene findings (`_connect()` DRY violation, UTC/localtime mismatch, `'expired'` status schema-lie) are deferred to BL-05W.

**v1.5 update (2026-05-23, Pass-6 closure):** Triangle Pass-6 (ChatGPT + Gemini) identified three substantive rifts in v1.4 plus two doc-hygiene relics. All five resolved in v1.5:

- **Ghost Approval (Gemini-1, ChatGPT-confirmed):** Lazy expiration was implicitly load-bearing for write-side integrity. Fixed: `approve` / `reject` now enforce `expires_at >= now_utc` directly in their SQL predicates. New `ApprovalResult.EXPIRED`; expired-pending records are transitioned `pending → expired` in the same logical step that detects expiry (no "logically expired, physically pending" state ever persists). Lazy expiration retained as a read-side optimisation only — explicitly documented as such.
- **JSON Corruption (Gemini-2, ChatGPT-confirmed):** Truncating a serialised JSON string at a fixed byte length yields invalid JSON. Fixed: `mark_executed` / `mark_failed` accept `dict[str, Any]` / `str` respectively; the store serialises internally; field-level truncation happens on the dict before `json.dumps()`. Hard contract: stored `result_json` MUST always be valid JSON.
- **Cross-Process Assassination (Gemini-3, ChatGPT-confirmed):** Accepted transitional risk. No heartbeat in BL-05X (would expand scope from storage-migration to execution-lifecycle). Mitigation: grace window raised from 60s to **300s** (pure config improvement, no architecture). Explicit risk entry added to §5. Heartbeat / `executing` state deferred to BL-05W or a dedicated lifecycle BL.
- **ChatGPT-1 (doc relic):** §1.3 referenced `AP-4-pre live introspection` — corrected to `AP-1`.
- **ChatGPT-2 (doc relic):** §5 risk row still said `(710 LOC)` — corrected to `(692 LOC post-BL-067)`.

Additional disciplines tightened: **UTC discipline** — all `pending_writes` timestamps are UTC ISO-8601, produced via one central `_utc_now()` utility inside the store. Caller does not pass time (tests may inject `now_utc` as optional parameter; production code uses store-internal clock). AP-10 smoke test list extended with four new cases (expire-then-approve, expire-then-reject, result_json truncation stays valid JSON, crash reconciliation honours grace window). No new APs introduced.

**Related BLs:**
- **BL-05Y** (follow-up, depends on BL-05X) — Outcome-Consolidation: Hub returns `OperationResult`, MCP outcome-branches collapse, HTTP gets structured responses
- **BL-068** (parallel) — AuditLogger Retirement (σ-pivot-mechanical cleanup)

---

## 1. Context

### 1.1 Card vs. IST — Corrections

Original BL-05X card (BacklogMaster.md L411–429, dated 2026-05-01) contains three inaccuracies surfaced during IST scan 2026-05-21:

| Card claim | Actual state | Source |
|---|---|---|
| `ConfirmationHub` lives in `Gepetto/EC/file_service/` | Lives in `Gepetto/M2/flow/confirmation_hub.py` (643 LOC post-BL-068) | `access_service.py:70` |
| "Three pending storage forms: `sessions`, `session_requests`, JSONL+payloads" | `sessions` = session lifecycle. `session_requests` = session **applications** pre-auth. Pending **writes** live exclusively in JSONL+payloads. | `sqlite_session_store.py:42`, `sqlite_session_request_store.py:45` |
| "UI must traverse two engines" | True, but driven by domain distinction (write vs session), not consolidation pain | `governance-panel.js:249–251` |

### 1.2 What this BL changes

| Axis | What |
|---|---|
| **S1 — Persistence Framework Adoption** | `access.db` lifted from in-code `CREATE TABLE IF NOT EXISTS` into Persistence Framework discipline. Four existing tables (`sessions`, `session_requests`, `executed_requests`, `workspace_config`) get migration baseline + versioning + bootstrap check. |
| **S2 — Pending Storage SQLite Migration** | `pending_queue.jsonl` state/metadata → `access.db.pending_writes` (SQLite). Payload content remains in `pending_payloads/` with hash-backed integrity. `hub.reload()` multi-process pattern eliminated. |

**S1 + S2 in one BL because:** S1 alone has σ-pivot weakness (framework adoption without immediate consumer). S2 is the immediate consumer. Code-touch overlap on `access_service.py`. Both work on `access.db` discipline.

**Out of scope (lifted to BL-05Y, BL-068):**
- Hub return semantics — stays Exception-based as today
- MCP outcome-branch consolidation
- HTTP structured outcome responses
- AuditLogger removal

### 1.3 Trigger

The real driver is not "consolidation of two engines" but two concrete operational properties:

| Property | Today | Cost |
|---|---|---|
| Multi-process state sync (HTTP adapter + MCP adapter as separate processes) | `hub.reload()` called before every list/approve/reject in `http_endpoints_ops_pending.py:90, 198, 271` plus the MCP poll loop in `mcp_adapter.py:291` | Replay cost grows O(n) with JSONL size. Current state: 59 KB / 185 events. |
| Schema discipline | `access.db` initialized via `CREATE TABLE IF NOT EXISTS` in code — outside Persistence Framework | No version, no bootstrap check, no migration discipline |

**Note on `access.db` table inventory:** Current code-init creates `sessions`, `session_requests`, `executed_requests`, and `workspace_config`. Final list verified by AP-1 live/reference schema introspection before adoption.

SQLite-backed pending store with WAL eliminates the replay pattern and aligns `access.db` with Persistence Framework discipline.

### 1.4 Semantic Ownership

Coding Invariant #2 (Semantic Ownership) requires every persistent state to have exactly one semantic owner and one storage location.

| State | Semantic Owner | Physical Store | Reason |
|---|---|---|---|
| `pending_writes` | M² Flow Control | S1 `access.db` (current architecture) | Pending writes are approval-flow state tied to S1 file execution. Physical co-location avoids cross-DB transaction problems. |
| Payload files | S1 / EC File Service | `pending_payloads/` (FS) | Payload content belongs to file execution substrate; DB stores metadata + integrity hash |
| Executed decisions | S1 operational | `executed_requests` (today) | Consumed operational history. Untouched by this BL. |

The split (M² owns flow state, S1 owns physical DB) is **accepted as a transitional architectural compromise in the current S1/M² integration state**. It is not a target-architecture endorsement.

**Note on current state (2026-05-22 IST refresh):** The schema-DDL for `access.db` already lives in M² today — `SQLiteSessionStore._init_db()` and `SQLiteSessionRequestStore._init_db()` in `Gepetto/M2/identity/stores/` issue the `CREATE TABLE IF NOT EXISTS` statements. `AccessService.__init__` (`access_service.py:291–292`) only constructs the stores with the `data_dir / "access.db"` path; it does not own any DDL itself. The "S1 owns the DB file, M² owns the table contracts" split is therefore not introduced by this BL — it is the existing reality, formalised by Persistence-Framework adoption.

---

## 2. Justification Gate (Step 2b)

| # | Question | Answer | Evidence |
|---|---|---|---|
| 1 | Simplifies architecture? | **YES** | JSONL+replay+multi-process-reload → one SQLite store with WAL |
| 2 | Eliminates (vs. relocates) complexity? | **YES** | State-machine integrity via SQL CHECK + transactional row-count; in-memory `self.state` dict eliminated |
| 3 | Unblocks downstream WP? | **YES** | Direct prerequisite for BL-05Y (Outcome-Consolidation) — `OperationResult` requires atomic SQLite-backed state |
| 4 | Fixes demonstrated problem? | **PARTIAL** | `hub.reload()` documented workaround eliminated. No bug-ticket but observable latency growth with JSONL size. |
| 5 | Resolves Target Architecture mismatch? | **YES** | `access.db` outside Persistence Framework is structural debt |

**Verdict:** PASS. Triangle-relevant.

---

## 3. Triangle Open Questions (resolved after Pass 1 + 2)

### TQ-1 — `access.db` adoption into Persistence Framework → **α (Adopt)**

**Decision:** Adopt `access.db` into Persistence Framework.

**Implementation order (synchronised with AP-1/AP-2):**

1. AP-1 introspects live schema, generates `001_initial.sql`, fingerprint-verifies match
2. AP-2 neutralises code-init `CREATE TABLE IF NOT EXISTS` statements
3. AP-2 runs service/tests against existing DB to confirm no schema mutation
4. AP-2 registers `access` in `_DEFAULT_DB_REGISTRY`
5. AP-2 runs `adopt --as-version 1`
6. AP-2 verifies bootstrap check green

### TQ-2 — Table granularity → **A (Status table)**

**Schema:**

```
pending_writes (
  request_id    TEXT PRIMARY KEY,
  client_id     TEXT NOT NULL,
  action        TEXT NOT NULL,
  path          TEXT NOT NULL,
  payload_hash  TEXT,
  payload_bytes INTEGER NOT NULL DEFAULT 0,
  preview       TEXT,
  target_pre_hash TEXT,
  status        TEXT NOT NULL CHECK(status IN
                  ('pending','approved','rejected','expired','executed','failed')),
  created_at    TEXT NOT NULL,
  expires_at    TEXT NOT NULL,
  resolved_at   TEXT,    -- first non-pending state transition timestamp (preserved)
  resolved_by   TEXT,    -- actor of first non-pending transition (preserved across executed/failed)
  result_json   TEXT     -- compact execution metadata only (see field discipline below)
)
```

**Field semantics:**

- `resolved_at` / `resolved_by` mark the **first** non-pending state transition. On `pending → approved` they are set to the approver. On `pending → rejected` they are set to the rejector. On `pending → expired` they are set to the system (typically `resolved_by = "system"`). They are **NOT overwritten** on subsequent `approved → executed` or `approved → failed` transitions. The approver's identity is preserved throughout the record's lifetime — important for forensic and audit-style queries. The execution timestamp is captured separately in `result_json["executed_at"]` (see below).

- `result_json` stores **compact execution metadata only**, not payload content or unbounded error traces. Expected keys by terminal status:
  - `executed`: `written_bytes`, `target_hash_after`, `executed_at` (ISO timestamp of actual write)
  - `failed`: `error` (short message), `failed_at` (ISO timestamp of failure detection)
  - `rejected` / `expired`: typically empty or operator-supplied minimal context

  Large error contexts belong in structured logging, not in this column.

  **Truncation contract (v1.5):** Truncation happens at field level on the metadata dict *before* JSON serialisation — never by slicing the serialised string. The `SQLitePendingStore` implementation:

  1. Accepts structured metadata (`dict[str, Any]` for `mark_executed`, `str` for `mark_failed.error` — the latter wrapped internally into `{"error": ..., "failed_at": ...}`).
  2. Truncates long string fields inside the dict (e.g. `error` capped at 1000 chars, with `"... [truncated]"` suffix).
  3. Sets `details["truncated"] = True` on any truncation.
  4. Calls `json.dumps(details, ensure_ascii=False)`.
  5. If the serialised result still exceeds 2000 chars (defensive backstop), replaces it with a minimal fallback dict `{"error": "result metadata exceeded max size", "truncated": true}` and re-serialises.
  6. Logs a warning whenever truncation occurs.

  **Hard contract:** Stored `result_json` MUST always be valid JSON. There is no path that produces a malformed string. Downstream `json.loads(row.result_json)` is therefore safe by construction.

**Allowed state transitions:**

```
pending  → approved | rejected | expired
approved → executed | failed
terminal: rejected, expired, executed, failed
```

`failed` is terminal (no automatic retry; retry path is a separate BL if ever needed).

**Integrity rules:**

| Rule | Mechanism |
|---|---|
| Only `pending` can be approved/rejected/expired | `UPDATE ... WHERE request_id=? AND status='pending'` + row-count check (must equal 1) |
| Double approval impossible | Same transactional UPDATE + row-count check |
| Execution only after approval | `UPDATE ... WHERE request_id=? AND status='approved'` |
| Terminal states immutable | No code path updates from terminal status; CHECK constraint catches invalid values |
| Payload integrity at execute time | Hash re-check before write (carried over from current `approve_request` logic) |
| Concurrent approval safe | SQLite transaction + row-count check (HTTP + MCP can race; loser sees row count = 0) |

**Stale `approved` records:**

| Case | Behaviour |
|---|---|
| Service crashes after `approved` before execution | On next service startup, **automatic reconciliation in the HTTP adapter process only**: `approved` records older than the grace window (**300 seconds**, v1.5) are transitioned to `failed` with `result_json["error"] = "execution interrupted by service restart"` and `result_json["failed_at"] = <reconciliation timestamp>`. Records approved within the 300-second grace window are left untouched — they may still be in legitimate execution by another running instance. Audit integrity preserved (operator never has to fake-reject), state machine stays clean. |
| `approved` older than TTL (during runtime) | Not auto-expired in this BL. `expires_at` applies only to `pending`. If extended timeout policy is later needed, it can be added to the `expire_overdue` mechanism as a separate BL (deferred — see Risks). |

**Multi-process discipline:** Like the orphan sweep (TQ-3), startup reconciliation runs **only in the HTTP adapter process**, not in every `AccessService` instance. Otherwise an MCP-process restart could fail-out a record that the HTTP process is legitimately executing. Same `run_startup_maintenance` parameter governs both reconciliation and sweep (see TQ-3).

**Why 300 seconds (v1.5):** v1.4 used 60s. Triangle Pass-6 (Gemini-3) identified a cross-process assassination risk: if MCP is mid-execution on a large payload that takes >60s and HTTP restarts concurrently, HTTP's reconciliation marks the record `failed` and deletes the payload file mid-job. A robust solution (heartbeat, `executing` state) is out of scope for BL-05X — it would turn a storage migration into an execution-lifecycle redesign. The pragmatic mitigation: raise the grace window to 300s. Typical pending writes are small text files (sub-second to a few seconds), so 300s is multiple orders of magnitude above realistic execution time, while real zombies (crashed service) are still reconciled on the next restart. 300s is **fixed in code**, not configurable — if a future workload genuinely needs longer-running writes, the trigger is to activate the deferred heartbeat BL, not to tune a config knob.

The startup reconciliation runs once per HTTP service start, after Persistence Framework bootstrap and before the service accepts requests. Same ordering position as the orphan-payload sweep (TQ-3).

AP-10 smoke test verifies no `approved` records remain after E2E pending-write flow under normal conditions, and that the 300-second grace window protects fresh approvals during restart simulation.

**`executed_requests` unaffected:** This BL introduces a new `pending_writes` table. The existing `executed_requests` table is not modified. Its consumers (`get_latest_denial`, `get_last_executed` in `access_service.py`) continue to work unchanged.

### TQ-3 — Payload storage → **α (Keep filesystem)** + explicit Cleanup Contract

**Decision:** Payloads stay on filesystem in `pending_payloads/req_<uuid>.txt`.

**Hash re-verification** protects against FS-side modification/deletion between approve and execute. Existing `_verify_hash` in `ConfirmationHub.approve_request` preserved through migration.

**Payload Cleanup Contract:**

| Case | Cleanup |
|---|---|
| `rejected` | Payload file deleted |
| `expired` | Payload file deleted (orchestrated by Hub, see below) |
| `executed` (success) | Payload file deleted after successful write |
| `failed` (execution error) | Payload file deleted (no automatic retry; orphan otherwise) |
| Payload hash mismatch at execute time | **Fail closed** at execute time → status moves to `failed`, no write attempted, payload file deleted, `result_json["error"] = "payload hash mismatch"`. No quarantine in this BL; if forensic preservation is later needed, that is a separate BL. |
| Orphan payload (file exists, no DB row) | Startup sweep deletes orphans older than 1h |
| DB row references missing payload | **Fail closed** at execute time → status moves to `failed`, no write attempted |

**Expiration → payload cleanup orchestration:** The `PendingStore.expire_overdue(now)` method is storage-layer only — it returns the list of expired `request_id`s but does not touch the filesystem (the store is filesystem-blind by design). After the call, `ConfirmationHub.list_active()` iterates the returned IDs and deletes the corresponding payload files. Payload-file deletion failures are logged but do not roll back the DB state — DB expiration is authoritative. This avoids coupling DB transactions to filesystem operations (no patched-together distributed transaction).

**Startup sweep ordering and multi-process discipline:**

In Gepetto's multi-process setup (HTTP adapter and MCP adapter as separate processes, each instantiating its own `AccessService`), the orphan sweep must not run concurrently from two processes — otherwise one process could delete payload files that the other process is actively using. The same concern applies to startup reconciliation of stale `approved` records (TQ-2).

**Resolution for this BL: Only the HTTP adapter process is the maintenance owner.** The `AccessService` constructor accepts a `run_startup_maintenance: bool` parameter (default `False`) that governs both orphan-payload sweep and stale-approved reconciliation. The HTTP adapter sets it to `True`; the MCP adapter sets it to `False`.

This reflects operational reality in the current deployment (`Start_Gepetto_Workbench.ps1`): HTTP runs as a long-lived service, MCP may attach and detach. The HTTP process is the maintenance owner *in this deployment* — it is not architecturally authoritative over MCP. Adapters remain peer-level in semantics; only operational responsibility for housekeeping is asymmetric.

Trade-off: if the HTTP adapter is offline for an extended period and only MCP runs, orphans and stale records accumulate until HTTP restarts. Acceptable for the solo-operator setup. If the constellation changes (different always-running service, or shared-responsibility deployments), the maintenance mechanism would need to be reworked — likely toward a filesystem lock or out-of-band maintenance command. Tracked as a future consideration, not a current concern.

**Sequence in `AccessService.__init__` (HTTP-adapter instance, `run_startup_maintenance=True`):**

1. DB path resolved
2. Persistence Framework bootstrap check + migration application
3. `SQLitePendingStore` constructed
4. **Existing pre-BL-05X startup-cleanup calls preserved in current order** (`session_request_store.cleanup_old_executed`, `session_store.cleanup_expired`) — these are independent maintenance for the M² session domain and run regardless of pending-store state. After Persistence-Framework adoption these calls remain at their current position (`access_service.py:306–311`); they sit *after* store construction (step 3) and *before* pending-store maintenance (steps 5–6). Documented here so the full startup ordering is auditable post-BL-05X.
5. **Stale-approved reconciliation** (TQ-2): `approved` records older than the grace window (300 seconds, v1.5) → `failed`
6. **Orphan payload sweep** (this section)
7. Service accepts requests

**Sweep safety:** Chunked scan (e.g. 500 files/batch), hard timeout (e.g. 30 seconds); incomplete sweep logged as warning, service proceeds. Subsequent restarts continue cleanup. Orphans older than 1 hour only are deleted (prevents accidental deletion of in-flight uploads in other processes).

### TQ-4 — Multi-process WAL contention → **WAL + explicit busy_timeout=5000**

WAL allows unlimited concurrent readers but only one writer. HTTP + MCP processes will race on writes. With `busy_timeout=5000`, the loser waits up to 5 seconds for the writer lock.

`ConfirmationHub`'s in-memory `self.state` dict is fully removed; only DB-backed reads remain. No in-memory authoritative state survives cutover.

### TQ-5 — Migration of existing events → **i (Cutover only)** + manual recovery on assertion fail

**Decision:** Only new events go to SQLite. Existing `pending_queue.jsonl` is frozen as historical artifact.

Pre-cutover assertion verifies zero in-flight `pending` events in JSONL. If non-zero:

1. Cutover aborts hard
2. Operator resolves stragglers via existing JSONL-backed system
3. Re-run assertion; once green, proceed

No migration code written for the < 5 expected straggler case.

### TQ-6 — `PendingStore` Contract Surface

**Decision:** Extract `PendingStore` interface contract before implementing the SQLite backend.

```python
class PendingStore(Protocol):
    """Storage contract for pending write approvals.
    Transaction-safe under SQLite WAL + busy_timeout.
    All timestamps are UTC ISO-8601 strings (see UTC discipline below).
    """

    def create(self, request: PendingWriteRequest) -> None: ...

    def approve(self,
                request_id: str,
                resolved_by: str,
                now_utc: datetime | None = None) -> ApprovalResult:
        """Transition pending → approved only.
        Enforces expires_at >= now_utc atomically; expired-pending records
        are transitioned pending → expired in the same logical step
        and the call returns ApprovalResult.EXPIRED.
        """

    def reject(self,
               request_id: str,
               resolved_by: str,
               reason: str,
               now_utc: datetime | None = None) -> ApprovalResult:
        """Transition pending → rejected only.
        Same expires_at enforcement as approve.
        """

    def mark_executed(self,
                      request_id: str,
                      details: dict[str, Any]) -> ApprovalResult:
        """Transition approved → executed only.
        Store serialises details to result_json internally.
        """

    def mark_failed(self,
                    request_id: str,
                    error: str) -> ApprovalResult:
        """Transition approved → failed only.
        Store wraps error into {"error": ..., "failed_at": ...} dict
        and serialises internally.
        """

    def expire_overdue(self, now_utc: datetime | None = None) -> list[str]:
        """Bulk transition pending → expired for all rows with expires_at < now_utc.
        Read-side optimisation only; write-side methods (approve/reject)
        enforce expiry independently and do not rely on this method having
        been called.
        """

    def get(self, request_id: str) -> PendingWriteRecord | None: ...
    def list_by_status(self, status: str, client_id: str | None = None) -> list[PendingWriteRecord]: ...
    def list_active(self, client_id: str | None = None) -> list[PendingWriteRecord]: ...
```

**UTC discipline (v1.5):** All timestamps in `pending_writes` are UTC ISO-8601 strings, produced via one central `_utc_now()` utility inside `SQLitePendingStore` (returns `datetime.now(timezone.utc)`). SQL comparisons use the same normalised UTC format. The `now_utc` parameter on `approve` / `reject` / `expire_overdue` is a **test seam** — production code passes `None` and the store uses its internal clock. Tests inject a fixed `now_utc` for deterministic time-based assertions. Caller does not pass time in production.

**Valid transitions per method:**

| Method | Valid source status | Target status | Notes |
|---|---|---|---|
| `create` | (none, new row) | `pending` | |
| `approve` | `pending` AND `expires_at >= now_utc` | `approved` | Expired-pending → transitioned to `expired` + return `EXPIRED` |
| `reject` | `pending` AND `expires_at >= now_utc` | `rejected` | Expired-pending → transitioned to `expired` + return `EXPIRED` |
| `expire_overdue` | `pending` AND `expires_at < now_utc` | `expired` | Read-side bulk cleanup |
| `mark_executed` | `approved` | `executed` | |
| `mark_failed` | `approved` | `failed` | |

Each method enforces its source status (and, for `approve` / `reject`, the `expires_at` predicate) via a single atomic SQL `UPDATE ... WHERE ...` with row-count check. The store never relies on prior `expire_overdue()` execution to guarantee write-side integrity.

**`ApprovalResult` enum (v1.5):**

```python
class ApprovalResult(Enum):
    SUCCESS = "success"
    NOT_PENDING = "not_pending"      # approve/reject: row exists, not in pending
    NOT_APPROVED = "not_approved"    # mark_executed/mark_failed: row exists, not in approved
    NOT_FOUND = "not_found"
    EXPIRED = "expired"              # approve/reject: row was pending but expires_at < now_utc;
                                     # row has been transitioned to expired by this call
```

The enum lives in `PendingStore` contract but is **not propagated through Hub return values in this BL**. `ConfirmationHub` maps `ApprovalResult` internally to its current Exception-based contract (preserved as-is). `OperationResult` consolidation is BL-05Y.

**Lazy expiration semantics (v1.5):** `expire_overdue` is a **read-side cleanup optimisation only**. Write-side transitions (`approve`, `reject`) MUST enforce `expires_at` directly in their SQL predicates and cannot rely on prior `expire_overdue()` execution. This closes the v1.4 Ghost Approval rift: a pending record that is logically expired but physically still `status='pending'` (because no read has triggered `expire_overdue` yet) is correctly rejected as `EXPIRED` by `approve` / `reject` — and transitioned to `expired` in the same step.

**`approve` / `reject` two-statement pattern:**

The atomic operation is conceptually:

```
1. Try: UPDATE ... SET status='approved' WHERE id=? AND status='pending' AND expires_at >= ?
   If row_count == 1: return SUCCESS

2. Try: UPDATE ... SET status='expired', resolved_at=?, resolved_by='system'
        WHERE id=? AND status='pending' AND expires_at < ?
   If row_count == 1: return EXPIRED

3. SELECT status FROM pending_writes WHERE id=?
   If row missing: return NOT_FOUND
   Else: return NOT_PENDING
```

Both UPDATEs share one transaction with `BEGIN IMMEDIATE` to prevent another writer interleaving between steps 1 and 2.

**`expire_overdue` implementation:** Single atomic SQL with `RETURNING` clause:

```sql
UPDATE pending_writes
SET status = 'expired', resolved_at = ?, resolved_by = 'system'
WHERE expires_at < ? AND status = 'pending'
RETURNING request_id;
```

**`expire_overdue` trigger pattern:** The method is called via **lazy expiration**: `ConfirmationHub.list_active()` (and equivalent read paths used by the Governance Panel + adapters) invokes `store.expire_overdue(now)` at the start of the call, before returning results. This piggybacks expiration on natural read traffic — no background thread, no cron, no scheduling. **This optimisation is now strictly read-side**: it keeps read results consistent without requiring a scheduler, but does not protect integrity — that responsibility moved to the write-side predicates above.

**SQLite version dependency:** `RETURNING` requires SQLite ≥ 3.35.0 (released 2021-03). Python ≥ 3.11 ships with SQLite ≥ 3.37 in its built-in `sqlite3` module, which Gepetto's venv uses. AP-3 verifies the runtime SQLite version at migration time. If a future deployment ever runs against SQLite < 3.35, the fallback pattern is `SELECT request_id FROM pending_writes WHERE expires_at < ? AND status = 'pending'` followed by a same-transaction `UPDATE` — two statements, one transaction, equivalent semantics.

**`result_json` serialisation discipline:** See TQ-2 “Truncation contract (v1.5)” above. The store accepts structured metadata (`dict` for `mark_executed`, `str` error for `mark_failed`), truncates at field level on the dict, serialises with `json.dumps`, and guarantees valid JSON in the stored value. No caller ever passes a serialised JSON string to the store.

**Error semantics:**
- `DuplicateRequestError` on create with existing request_id
- All transitions return `ApprovalResult` enum, never raise on race-lost or expiry
- DB errors propagate as `sqlite3` exceptions

**Callers needing current status after race-lost:** When a transition returns `NOT_PENDING` or `NOT_APPROVED`, the contract does not embed the actual current status in the result. Callers that need it (notably BL-05Y, which populates `OperationResult.current_status`) must follow up with `get(request_id)` to read the actual DB state. This keeps the `ApprovalResult` enum simple and the contract row-count-driven.

**Transaction boundaries:** Each method is its own transaction. The `approve` / `reject` two-step pattern (try-approve, then try-expire) runs inside a single `BEGIN IMMEDIATE` transaction.

**Hash verification:** Not in the contract. `ConfirmationHub` re-verifies `payload_hash` against filesystem before calling `mark_executed`.

---

## 4. Affected Components

| File | Action | Notes |
|---|---|---|
| `Gepetto/M2/flow/confirmation_hub.py` (643 LOC post-BL-068) | EDIT | All write/read methods → SQLite-backed via `PendingStore` contract. `self.state` dict removed. Internal `ApprovalResult` → Exception mapping preserves current public Hub API. The `reload()` method is removed in AP-8 once all production callers are gone. |
| `Gepetto/M2/flow/tests/test_confirmation_hub.py` (692 LOC post-BL-067) | EDIT | Fixtures from `tmp_path/queue.jsonl` → `PendingStore` contract + temp-file SQLite |
| `Gepetto/M2/identity/stores/sqlite_session_store.py` | EDIT | `_init_db()` neutralised (CREATE TABLE statements move to `001_initial.sql`). PRAGMA-setup remains in `_connect()` for now — Persistence-Framework bootstrap handles initial PRAGMAs at DB-open time, per-connection PRAGMAs here are *redundant but not harmful* in WAL mode (PRAGMAs are connection-scoped, the framework only sets them once at bootstrap). De-duplication of `_connect()` is deferred to BL-05W. |
| `Gepetto/M2/identity/stores/sqlite_session_request_store.py` | EDIT | `_init_db()` neutralised (CREATE TABLE statements move to `001_initial.sql`). Same PRAGMA note as `sqlite_session_store.py`. Additionally: two f-string SQL statements in `cleanup_expired` and `cleanup_old_executed` migrated to parameter binding (in-scope mechanical hygiene, see AP-1). |
| `Gepetto/EC/file_service/access_service.py` | EDIT | `ConfirmationHub` constructor: `queue_file` dropped; `db_file` added. Startup orphan-payload sweep added. **Beifang (in-scope mechanical):** file-header `Summary` field references retired "audit logging" responsibility — removed in AP-1. **NOT touched here:** the existing `session_request_store.cleanup_old_executed` / `session_store.cleanup_expired` calls remain at their current position (see TQ-3 sequence). |
| `Gepetto/EC/file_service/adapters/http_endpoints_ops_pending.py` | EDIT | All three `hub.reload()` calls (lines 90, 198, 271) removed |
| `Gepetto/EC/file_service/adapters/mcp_adapter.py` | EDIT | `hub.reload()` reference in poll loop (line 291) removed. Outcome-branches in `_poll_for_session` **unchanged** (lifted to BL-05Y). Docstring on line 261 ("Calls confirmation_hub.reload() + get_request() every …") updated to reflect the SQLite-backed poll. |
| `Gepetto/EC/file_service/tests/test_mcp_governance.py` | EDIT | **Seven mock points** (lines 334, 345, 370, 381, 404, 445, 468) reference `mcp_adapter.confirmation_hub.reload`. After `reload()` is removed from the Hub in AP-8, these mocks must be adapted — either dropped (if the SQLite-backed poll makes them obsolete) or rewritten against the new `PendingStore`-backed read path. Scope estimated during AP-1 reconnaissance alongside `test_confirmation_hub.py`. |
| `Gepetto/EC/file_service/data/pending_queue.jsonl` | RETIRE | Frozen at cutover; operator cleanup post-merge |
| `Gepetto/EC/file_service/data/pending_payloads/` | KEEP | Unchanged storage; cleanup contract now active |
| `Gepetto/persistence/cli.py` | EDIT | `_DEFAULT_DB_REGISTRY` adds `access` entry |
| NEW: `Gepetto/EC/file_service/migrations/001_initial.sql` | NEW | Adoption baseline for existing tables (verified by introspection of M²-stores schema, see AP-1) |
| NEW: `Gepetto/EC/file_service/migrations/002_pending_writes.sql` | NEW | New table + indexes |
| NEW: pre-migration assertion script | NEW | Inline in AP or `scripts/bl05x_pre_migration_check.py` |
| NEW: `PendingStore` contract module | NEW | Protocol + `ApprovalResult` enum + `PendingWriteRequest`/`PendingWriteRecord` dataclasses |

**Note on migration ownership:** `001_initial.sql` baselines the existing M²-store schema. The migration file lives in `Gepetto/EC/file_service/migrations/` because the `access.db` *file* is owned by S1 (deployment-physical), even though the *tables* `sessions` / `session_requests` / `executed_requests` / `workspace_config` are written by M² code. This is the same transitional split documented in §1.4 — the migration directory follows the DB file, not the schema authors.

---

## 5. Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| In-flight pending at cutover | Low (currently 0) | Pre-cutover assertion + manual hand-resolution |
| WAL contention worse than JSONL replay | Low | `sessions`/`session_requests` already use WAL; `busy_timeout=5000` explicit |
| Test regression in `test_confirmation_hub.py` (692 LOC post-BL-067) | Medium | AP-1 includes test-fixture reconnaissance; contract extraction (AP-4) decouples test fixtures from backend |
| `adopt --as-version 1` failure due to code-init drift | Low | AP-1 generates baseline via in-memory reference DB built from current code-init statements, fingerprint-verifies against live DB before adoption |
| Schema drift between `001_initial.sql` and code-init | Medium | AP-1 reference-DB introspection (above) catches drift |
| Orphan payloads accumulate when HTTP adapter is offline (only MCP running) | Low | HTTP-only sweep policy accepted (TQ-3). Orphans accumulate temporarily, reconciled when HTTP restarts. |
| Startup sweep blocks service start on large dirs | Low | Chunked scan, hard timeout, incomplete sweep logged not fatal |
| Stale `approved` records after service crash | Low | Auto-reconciliation to `failed` on startup with 300-second grace window (TQ-2 v1.5) — preserves audit integrity |
| Cross-process execution assassination during startup reconciliation | Low/Medium | **Accepted transitional risk (v1.5).** If MCP is mid-execution on a long-running payload (>300s) and HTTP restarts concurrently, HTTP's reconciliation may mark the `approved` record as `failed` and delete the payload file mid-job. Mitigation: grace window raised from 60s (v1.4) to 300s (v1.5) — typical pending writes are sub-second to a few seconds, so 300s is multiple orders of magnitude above realistic execution time. **Robust fix (execution heartbeat or explicit `executing` state) deferred to BL-05W or a dedicated Execution Lifecycle BL.** Trigger for activating the deferred fix: real long-running writes appear in production, or BL-036 Multi-Device-Setup expands the concurrency profile. |
| Ghost Approval via lazy expiration (v1.4 rift, fixed in v1.5) | Closed | Write-side methods (`approve`, `reject`) enforce `expires_at >= now_utc` directly in their SQL predicates; expired-pending records are transitioned `pending → expired` in the same step (TQ-6 v1.5). No reliance on prior `expire_overdue()` execution. |
| JSON corruption via blind string truncation (v1.4 rift, fixed in v1.5) | Closed | Store accepts structured metadata, truncates at field level on the dict before `json.dumps()`. Hard contract: stored `result_json` MUST always be valid JSON (TQ-2 v1.5). |
| `approved` records stuck in runtime without crash | Low | No auto-expiration in this BL. Visible in pending list. Future BL may add timeout via `expire_overdue` mechanism if operational need emerges. |
| TOCTOU race in Hub's Exception-mapping during BL-05X transition window | Low (briefly visible until BL-05Y merges) | `ApprovalResult` returns `NOT_PENDING` from `UPDATE`-row-count, then Hub does `get()` to read current status for Exception classification. Between the two calls, another process may have transitioned the record further. Result: Exception message may report a status that is "newer" than the moment of race-loss. Acceptable transitional behaviour — superseded by BL-05Y's `OperationResult` which carries `current_status` directly. |
| Merge conflicts with parallel BL-068 (AuditLogger Retirement) | Medium | Both touch `confirmation_hub.py` + HTTP endpoints. Sequence: BL-068 merges first (smaller, mechanical), BL-05X rebases. |

---

## 6. Fallback

If Triangle rejects in later passes:

- Keep `pending_queue.jsonl`; document `hub.reload()` as deliberate; close BL-05X as "investigated, not implemented"
- BL-05Y (Outcome-Consolidation) becomes infeasible without atomic SQLite backend — close as cascading reject
- BL-068 (AuditLogger Retirement) proceeds regardless (independent)

---

## 7. Implementation Order

| AP | Scope | Output |
|---|---|---|
| **AP-0** | Branch `feature/bl-05x` from `master`. BL-068 is already merged into master (2026-05-22, commit `da0ef7b`), so no rebase is required — the branch starts on the post-BL-068 baseline. | Branch ready |
| **AP-1** | **Schema baseline & test reconnaissance.** Build a reference DB in-memory by running the current `CREATE TABLE IF NOT EXISTS` statements from `SQLiteSessionStore._init_db()` and `SQLiteSessionRequestStore._init_db()` (both in `Gepetto/M2/identity/stores/`). Introspect both the reference DB and the live `access.db`. Fingerprint-verify they match — any divergence indicates manual schema intervention and requires operator review before proceeding. Generate `001_initial.sql` from the verified schema. Identify `CREATE TABLE IF NOT EXISTS` neutralisation surface in the two store files. **Test-coverage reconnaissance:** scan `test_confirmation_hub.py` (692 LOC) for JSONL-coupled fixtures, file-path dependencies, and direct JSONL-content assertions; additionally scan `test_mcp_governance.py` (7 known mock-points on `confirmation_hub.reload`, lines 334/345/370/381/404/445/468) to estimate AP-8 mock-removal scope. **Beifang (in-scope mechanical):** (a) remove the stale `"audit logging"` reference from the `access_service.py` file-header `Summary` field (left over from BL-068); (b) convert the two f-string SQL statements in `sqlite_session_request_store.py` (`cleanup_expired`, `cleanup_old_executed`) to parameter binding — ints are int-typed so there is no SQLi risk today, but f-string-SQL is a code-smell and the Persistence-Framework adoption is the natural moment to retire it. | Migration ready, schema verified, neutralisation surface mapped, test migration scope estimated (both test files), header summary cleaned, f-string SQL retired |
| **AP-2** | Neutralise code-init `CREATE TABLE IF NOT EXISTS` in `sqlite_session_store.py` and `sqlite_session_request_store.py` (the `_init_db()` methods become no-ops, or are dropped entirely — decided based on AP-1 reconnaissance). Verify service/tests run without schema mutation. Register `access` in `_DEFAULT_DB_REGISTRY`. Run `adopt --as-version 1`. Verify bootstrap check green. **PRAGMA discipline note:** the per-connection PRAGMAs in `SQLiteSessionStore._connect()` and `SQLiteSessionRequestStore._connect()` are *not* removed in this AP — they remain operational and harmless under WAL (PRAGMAs are connection-scoped, the framework's bootstrap PRAGMA-set runs once at adoption time and the per-connection re-setting is redundant but does not contradict it). De-duplication of `_connect()` is BL-05W's territory. | `access.db` versioned, code-init removed |
| **AP-3** | New migration `002_pending_writes.sql` — table + indexes. WAL/busy_timeout PRAGMA review across all `access.db` connection layers. **Verify runtime SQLite version supports `RETURNING` (≥ 3.35).** If below threshold, document the SELECT+UPDATE fallback pattern for `expire_overdue`. | Schema deployed, PRAGMAs verified, SQLite version confirmed |
| **AP-4** | Define + commit contract modules **before** backend implementation: `PendingStore` Protocol, `ApprovalResult` enum (incl. v1.5 `EXPIRED`), `PendingWriteRequest`/`PendingWriteRecord` dataclasses. Then implement `SQLitePendingStore`. **v1.5 implementation requirements:** (a) central `_utc_now()` utility produces all timestamps as UTC-aware `datetime` objects; (b) `approve` / `reject` use the two-statement pattern (try-approve with `expires_at >= now_utc`, then try-expire with `expires_at < now_utc`) inside one `BEGIN IMMEDIATE` transaction; (c) `mark_executed` accepts `dict[str, Any]`, `mark_failed` accepts `str` error; both serialise internally via field-level dict-truncation → `json.dumps()` with the defensive 2000-char backstop and `truncated: true` marker; (d) `now_utc` parameters on time-sensitive methods are test seams (default `None` = use store-internal clock). | Contract live, SQLite backend complete, UTC discipline enforced, Ghost-Approval and JSON-corruption rifts closed by construction |
| **AP-5** | `ConfirmationHub` migrated to `PendingStore` contract. Internal mapping from `ApprovalResult` to current Exception-based public API. | Hub uses contract; public API preserved |
| **AP-6** | Migrate `test_confirmation_hub.py` (692 LOC post-BL-067) to `PendingStore` contract + SQLite backend. | Test suite migrated |
| **AP-7** | Pre-cutover assertion (zero in-flight pending). Cutover production wiring to SQLite. Remove `hub.reload()` calls from HTTP + MCP adapters. | SQLite live in production path |
| **AP-8** | Delete legacy JSONL backend code from Hub. Add startup orphan-payload sweep with chunking + timeout. | Single backend, single source of truth |
| **AP-9** | Docs (fact sheets, master.md) + BacklogMaster updates: mark BL-05X as merged/complete with new scope reflected; ensure BL-05Y card exists in BacklogMaster with dependency on BL-05X recorded; ensure BL-068 merge state is reflected (closed if already merged, active if pending). | Closure prep, backlog hygiene clean |
| **AP-10** | Live smoke: Governance Panel + pending write E2E via MCP + HTTP. Confirm no stale `approved` records after normal flow. **Crash-recovery test:** kill service after `approved` (record older than 300s), restart, verify record auto-transitioned to `failed` with `failed_at` set. **Grace-window test:** approve a record, immediately restart HTTP — verify the fresh approval is NOT failed by reconciliation (record is well within the 300s window). **Symmetry verification:** pending write created via MCP is visible to HTTP adapter without `hub.reload()` calls (proves multi-process WAL works as JSONL-replay replacement). **v1.5 additions — Ghost-Approval & JSON-integrity verification:** (a) **expire-then-approve**: create pending with short expiry, wait past expiry without triggering any `list_active()` read, call `approve` directly; verify result is `EXPIRED`, record is now `status='expired'`, no approval happened; (b) **expire-then-reject**: same setup, call `reject` instead; verify result is `EXPIRED`, record is `status='expired'`; (c) **result_json truncation**: trigger `mark_failed` with an error string >2000 chars; verify stored `result_json` parses as valid JSON via `json.loads`, contains `"truncated": true`, and the truncation is visible; (d) **crash reconciliation honours 300s grace**: approve a record, restart HTTP within <300s of approval; verify record is NOT touched by reconciliation. | Smoke green, multi-process consistency proven, reconciliation guard verified, Ghost-Approval closure proven, JSON-integrity proven |
| **AP-11** | Branch merge + tag | Merged |

**AP count:** 11 (unchanged from v1.3 / v1.4; v1.5 deepens AP-4 implementation requirements and extends AP-10 smoke-test list, no new APs).