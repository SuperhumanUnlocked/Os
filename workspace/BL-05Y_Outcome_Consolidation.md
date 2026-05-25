# BL-05Y — Outcome-Consolidation: From Adapter-Local to Hub-Central

**Concept version:** 1.13
**Origin:** Lifted from BL-05X v0.7 (TQ-7) during BL-Split 2026-05-21.
**Depends on:** BL-05X merged (Persistence Framework Adoption + Pending Storage SQLite Migration).
**Triangle Pflicht:** Yes (architecture).
**Estimated size:** M.

---

## 1. Context

### 1.1 Current State — Asymmetry Between MCP and HTTP Adapters

The MCP adapter (`mcp_adapter.py`, 1836 LOC) implements **structured outcome handling** for pending-write operations: each terminal status (`executed`, `rejected`, `approved`, `expired`, `execution_failed`) produces a structured response with `status`, `reason`, `request_id`, plus diagnostic fields (`resolved_path`, `client_workspace_root`, `client_id`, `mode`, `outcome`) via `_response_with_diagnostics`.

The HTTP adapter (`http_endpoints_ops_pending.py`) does **not** implement this. On exception from `hub.approve_request`, it returns HTTP 500 with a generic error string (`{"error": "ExecutionFailed", "message": str(e)}`). HTTP-clients (Worker Bees via Router, future LLM clients) cannot parse what actually happened.

**Asymmetric client experience:**

| Client | Today's experience |
|---|---|
| Claude via MCP | Structured outcomes: knows status, knows who resolved, knows reason |
| Worker Bee via HTTP | Opaque: HTTP 500 + error string, must infer from text |
| UI Governance Panel via HTTP | Opaque: catches 500, displays generic error |
| Future adapter (gRPC, WebSocket, Epoptis) | Would have to re-implement MCP's status-knead logic |

**Outcome-knowledge is duplicated knowledge.** Every adapter that wants structured outcomes must re-implement the same status-branch mapping that MCP has inline today.

### 1.2 What this BL changes

The outcome-knowledge logic currently inline in `mcp_adapter.py` is lifted to the Hub as `OperationResult`. All adapters consume the same `OperationResult` shape, translating it to their respective protocol responses.

**This is contract consolidation of an existing pattern, not a new domain or new workflow.** Post-BL-05X, the Hub already returns structured dicts via `_map_failure()` (SSOT for failure mapping). BL-05Y replaces those untyped dicts with the typed `OperationResult` dataclass, and lifts the MCP-adapter's inline outcome-status logic into the Hub so all adapters consume the same shape. The underlying domain and workflow are unchanged.

### 1.3 Why this is a separate BL from BL-05X

BL-05X delivers atomic SQLite-backed state with status CHECK + transactional row-count. This makes `OperationResult` honest (consistent reads, no race-conditioned replay). Without BL-05X, the Hub returning `OperationResult` over JSONL replay would produce non-atomic answers.

BL-05Y is **semantic consolidation** (Hub semantics + adapter contract), not **storage migration**. Different arbeitsfläche, different risk profile, independent Triangle review.

**Concrete preconditions from BL-05X required before BL-05Y can start:**

1. `PendingStore` contract exists as committed module (Protocol + `ApprovalResult` enum + `PendingWriteRequest`/`PendingWriteRecord` dataclasses)
2. SQLite `pending_writes` table is the authoritative state (no parallel JSONL)
3. `ConfirmationHub.self.state` in-memory dict removed
4. Status transitions are transactional and row-count based (verified in BL-05X AP-10 smoke)

After BL-05X merges with these preconditions verified, BL-05Y can proceed.

---

## 2. Justification Gate (Step 2b)

| # | Question | Answer | Evidence |
|---|---|---|---|
| 1 | Simplifies architecture? | **YES** | Outcome-knowledge centralised in Hub; adapters become thin translators |
| 2 | Eliminates (vs. relocates) complexity? | **YES** | MCP adapter outcome-branches collapsed (~100–200 LOC reduction); HTTP no longer reinvents the wheel |
| 3 | Unblocks downstream WP? | **YES** | Future adapters (gRPC, WebSocket, Epoptis observability) inherit clean contract |
| 4 | Fixes demonstrated problem? | **YES** | HTTP clients today receive opaque 500/error-string for pending-write outcomes; LLMs make false inferences |
| 5 | Resolves Target Architecture mismatch? | **YES** | Coding Invariants #1 (Interface First), #5 (Adapter at Boundaries), #6 (Thin Orchestration) |

**Verdict:** PASS. Triangle-relevant.

---

## 3. Triangle Open Questions

### TQ-1 — `OperationResult` shape

**Decision (Stance):** Single frozen dataclass with `operation` + `outcome` + `failure_class` + typed status fields.

```python
PendingStatus = Literal["pending", "approved", "rejected", "expired", "executed", "failed"]
OperationName = Literal["create", "approve", "reject", "execute", "poll", "get"]
OperationOutcome = Literal[
    # Productive outcomes (operation progressed normally)
    "created", "approved", "executed", "pending",

    # Terminal domain outcomes (operation resolved with a domain result)
    "rejected", "expired", "failed",

    # Conflict / Absence outcomes (operation could not progress)
    "not_pending", "not_approved", "not_found",
]
FailureClass = Literal["domain", "integrity"]  # only set when outcome=="failed"

@dataclass(frozen=True)
class OperationResult:
    operation: OperationName              # which Hub method produced this
    outcome: OperationOutcome             # specific outcome (no generic "success")
    current_status: PendingStatus | None  # actual DB status, None only when outcome=="not_found"
    request_id: str
    resolved_by: str | None = None
    resolved_at: datetime | None = None
    reason: str | None = None
    failure_class: FailureClass | None = None  # populated only when outcome=="failed"
    details: dict[str, Any] | None = None

    def is_terminal(self) -> bool:
        """Terminal = DB state cannot change further. Based on current_status,
        NOT on outcome (not_found is absence, not_pending is conflict)."""
        return self.current_status in {"executed", "rejected", "expired", "failed"}

    def as_dict(self) -> dict: ...
```

**Why `operation` + specific outcomes instead of generic `success`:** `success` for an approve operation is ambiguous — does it mean "approved" or "approved and executed"? Each operation gets specific outcome vocabulary. Adapters consuming `OperationResult` can map without guessing.

**Why `is_terminal()` based on `current_status`, not `outcome`:** Terminality is a DB-state property, not an operation-result property. `not_found` is absence (no state at all). `not_pending` is conflict (the state may already be terminal, but it could also be `executed`). The honest source for terminality is the DB row's current status.

**Why `FailureClass` excludes "system":** True system errors (DB connection lost, disk full, unhandled exceptions) propagate through the exception path, not through `OperationResult`. `failure_class` only differentiates *domain* failures (operator rejection logic) from *integrity* failures (payload hash mismatch, missing payload). `conflict` is also excluded because conflict outcomes (`not_pending`, `not_approved`) are not failures — they are valid race outcomes that carry their own diagnostic info via `resolved_by`/`resolved_at`.

**Field discipline by outcome category** — fields populated only where they aid client action:

| Field | Productive outcomes (`created`, `approved`, `executed`, `pending`) | Terminal domain outcomes (`rejected`, `expired`, `failed`) | Conflict outcomes (`not_pending`, `not_approved`) | Absence outcome (`not_found`) |
|---|---|---|---|---|
| `operation` | required | required | required | required |
| `outcome` | required | required | required | required |
| `current_status` | required | required | required | **None** |
| `request_id` | required | required | required | required |
| `details` | required (operation-specific: written_bytes, hash, etc.) | optional (recovery hints — see below) | optional | unset |
| `resolved_by` | optional | required (`rejected` who, `expired` typically system, `failed` who triggered) | required (who won the race) | unset |
| `resolved_at` | optional | required | required | unset |
| `reason` | unset | required (`rejected` reason, `expired` "timeout", `failed` error message) | unset (race outcome speaks for itself) | unset |
| `failure_class` | unset | required for `failed` (`domain` or `integrity`); unset for `rejected`/`expired` | unset | unset |

**Rationale for the asymmetry:** On productive progress, clients need to know "what is now true" (current_status + operation-specific details) to plan next action. On terminal domain outcomes and conflicts, clients need to know "why this didn't go through" (reason + failure_class + who beat me) to choose recovery strategy. Absence (`not_found`) is its own minimal shape — no resolved-by/at can exist for a row that doesn't exist. Positive responses stay compact; negative responses carry full diagnostic context.

**Recovery hints in `details` (optional convention):** For terminal domain outcomes (`expired`, `failed`), `details` may carry adapter-specific recovery hints — for example `{"recovery": "create_new_request"}`. The Hub does not standardise these; they are convention between client and adapter. Field discipline: never required, never typed.

**Client discipline:** Clients must treat `details` as opaque hints. Only the typed fields (`operation`, `outcome`, `current_status`, `failure_class`, `request_id`) are reliable for programmatic decisions. Hard-coding logic against specific `details` keys risks coupling to adapter conventions that may evolve.

**Serialization discipline:** `as_dict()` realises the Field-Discipline-by-Outcome table on the wire. Pflicht fields (`operation`, `outcome`, `request_id`) are always emitted; optional fields are omitted when None; `details` is omitted when empty. Consumers use `result.get("field")` rather than `result["field"]` for optional fields. Rationale: under wire-key spread into MCP responses, ~6 always-None fields per terminal poll × multiple polls per LLM session aggregate to a non-trivial token cost (~40 tokens per response) for zero informational value. The Field-Discipline-by-Outcome table is the design intent; `as_dict()` filters at the serialization boundary to match it.

**Probe:** Is `operation` + `outcome` the right pair, or should `operation` be derivable from context (which endpoint was called)? Stance: explicit `operation` aids logging, debugging, and adapter symmetry. It also makes `OperationResult` self-contained for asynchronous or stored contexts (e.g., results forwarded to a queue or logged for later analysis) where the calling context is lost. The marginal token cost is negligible.

### TQ-2 — HTTP Status Mapping

| Outcome | `failure_class` | HTTP Status | Rationale |
|---|---|---|---|
| `executed` | — | 200 | Success |
| `created` | — | 202 | Accepted, processing |
| `approved` | — | 200 | Success (intermediate state) |
| `pending` (poll while still waiting) | — | 202 | Accepted, processing |
| `not_pending` (race lost on approve/reject) | — | 409 | State conflict |
| `not_approved` (execute called before approve) | — | 409 | State conflict |
| `not_found` | — | 404 | HTTP semantics |
| `rejected` | — | 200 | Domain outcome, not transport error |
| `expired` | — | 200 | Domain outcome (timeout) |
| `failed` | `domain` | 200 | Domain failure (e.g. operator-side reason) |
| `failed` | `integrity` | 422 | Payload hash mismatch, file integrity violation |

**Exception path (separate from this table):** True system errors (DB connection lost, disk full, unhandled exceptions) propagate as Python exceptions through the Hub. The HTTP adapter catches them and returns HTTP 500. They **never** reach the `OperationResult` flow — they signal that the Hub itself could not complete the operation due to infrastructure failure. This separation is why `FailureClass` excludes `system`.

**Why `failure_class` matters:** Without it, `failed = 200` would mix domain failures (rejected-equivalent, recovery: accept and move on) with integrity failures (payload hash mismatch, missing payload — recovery: re-upload). LLM clients need to choose recovery strategy based on category.

**Probe:** Should `expired` map to HTTP 410 Gone instead of 200? Stance: 200. The request completed (it was found, queried, and confirmed expired). 410 implies the resource itself is gone; here the record still exists with status=expired. The 410 alternative was considered but rejected because consistent 200-with-outcome-in-body keeps adapter logic uniform across all domain outcomes.

### TQ-3 — Polling mechanics location

**Decision:** Polling/long-poll mechanics remain **adapter-resident**.

MCP today polls (`confirmation_hub.reload() + get_request()` in a loop with `WRITE_POLL_INTERVAL`) because synchronous tool-call protocol expects the server to hold the response until resolved. HTTP works differently: client re-fetches via `GET /ops/pending/<request_id>`, so HTTP-adapter has no polling loop.

**Probe:** Should MCP polling also move to the Hub? Stance: no. Polling reflects protocol mechanics, not domain logic. Each adapter owns its protocol.

### TQ-4 — MCP backward compatibility

The existing MCP tool result shape (`{"status": "...", "request_id": "...", "reason": "..."}` etc.) is preserved as a subset of `OperationResult.as_dict()`. New fields (`outcome`, `current_status`, `resolved_by`, `resolved_at`, `details`) are added.

Existing MCP clients (including Claude) continue to work without change.

**Probe:** Should the MCP layer flatten `OperationResult` to top-level fields, or pass nested? Stance: top-level (parsing simpler for LLM clients).

### TQ-5 — HTTP behavioural change: 500 → 409 for race-lost

Today HTTP returns 500 for race-lost approves. After BL-05Y, race-lost returns 409 with structured body.

**Honest impact on existing clients:**

Standard HTTP client libraries (`requests.raise_for_status()`, `fetch().then(r => r.ok ? ...)`, Axios) treat 409 as an error just like 500 and raise/throw. Existing client code that does `try: api_call(); except HTTPError: ...` will continue to enter the except branch — only the status code in the exception differs.

This means:

| Client behaviour today | Behaviour after BL-05Y |
|---|---|
| Catches non-2xx generically, retries blindly | Catches 409 generically, retries blindly (no improvement, no regression) |
| Catches 500 specifically, gives up | Encounters 409, falls through to generic handler or unhandled exception (potential regression if no fallback) |
| Inspects response body for structured info | Receives structured body, can act on `outcome` + `resolved_by` (full improvement) |

**Verdict:** The transition is **non-breaking for control flow** (status 409 raises just like 500 did) but **not auto-beneficial**. The promised improvement (LLM clients understanding race outcomes) only materialises when client code is updated to inspect the 409 response body. Clients that today do nothing more than catch-and-retry will see no improvement; clients with explicit 500-only handling may need a fallback for 409.

**Client adoption is part of the BL's success, not a free side effect.** The Worker Bee HTTP client code (in Router → Worker Bee path) must be updated to inspect 409 bodies for `outcome` + `resolved_by`. This is covered in §6 (Integration Contracts).

**Probe:** Is the 500→409 transition acceptable with this honest adoption cost, or do we need a transitional period with both behaviours? Stance: direct transition. The current 500 has zero structured information for clients to depend on; no rollback risk. Adoption work is bounded (one Worker Bee client + UI + MCP already structured).

---

## 4. Non-Scope

- No storage migration; BL-05X owns SQLite pending storage.
- No polling relocation into the Hub.
- No Epoptis event/audit contract.
- No MCP protocol redesign.
- No UI workflow redesign; UI may display additional fields and gain 409-aware error handling, no behavioural redesign beyond that.
- No new operations on the Hub; only return-shape consolidation of existing methods.
- **No historical retention of resolved/cleaned-up records.** When the cleanup sweep removes terminal records, subsequent lookups return `outcome=not_found`. This is indistinguishable from "never existed". Distinguishing the two — preserving forensic history of resolved requests beyond the cleanup window — is Epoptis's job in future architecture, not BL-05Y's.

---

## 5. Integration Contracts

This section makes explicit the cross-component constraints that the implementation must respect. These are not new architectural decisions; they are honest articulations of constraints that emerge from TQ-1 through TQ-5.

### 5.1 Hub Internal Validation Contract (ValidationOutcome)

For the Hub to produce `OperationResult` with correct `failure_class`, it must distinguish validation failures (domain/integrity) from genuine system errors (OSError, sqlite errors). v1.5 proposed an exception taxonomy for this; v1.6 (Triangle Pass 4) replaces that with a typed return-contract approach to avoid control-flow-by-exception in the Hub's own methods.

**Validation helpers return `ValidationOutcome`, not exceptions.**

```python
ValidationStatus = Literal["ok", "payload_modified", "target_modified", "path_invalid"]
ValidationFailureClass = Literal["domain", "integrity"]

@dataclass(frozen=True, slots=True)
class ValidationOutcome:
    status: ValidationStatus
    failure_class: ValidationFailureClass | None = None  # None when status == "ok"
    reason: str | None = None
    details: Mapping[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status == "ok"
```

**Helper extraction** (delivered in AP-2b, contract delivered in AP-2a):

| Helper | Returns ok when | Returns failure when |
|---|---|---|
| `_verify_payload_hash(record)` | payload-less action, or hash matches | hash mismatch → `status="payload_modified"`, `failure_class="integrity"` |
| `_verify_target_pre_hash(record)` | no target_pre_hash, or target absent, or hash matches | hash mismatch → `status="target_modified"`, `failure_class="integrity"`; path validation domain failure → `status="path_invalid"`, `failure_class="domain"` |

**Orchestrator pattern** (`approve_request()` after AP-2b):

```python
# 1. Atomic transition pending → approved FIRST (BL-05X TQ-3 ordering)
approve_result = self.store.approve(request_id, resolved_by=approved_by)
if approve_result is not ApprovalResult.SUCCESS:
    # Map NOT_FOUND / NOT_PENDING / EXPIRED to OperationResult
    return ...

# 2. Validate after approve (record is now in 'approved' state)
payload_check = self._verify_payload_hash(record)
if not payload_check.ok:
    self.store.mark_failed(request_id, error=payload_check.reason)
    self._cleanup_payload(request_id)
    return OperationResult(
        operation="approve",
        outcome="failed",
        current_status="failed",
        failure_class=payload_check.failure_class,
        reason=payload_check.reason,
        details=dict(payload_check.details),
        ...
    )
```

**Why ValidationOutcome instead of exceptions:**

- Raise and except would live in the same method scope (`approve_request()`). That is control-flow-by-exception, not domain-error propagation.
- ValidationOutcome makes helper return-types honest: validation failures are *expected* return paths, not exceptional conditions.
- Helper-level testability without exception fixtures — helpers can be unit-tested with pure assertions on `ValidationOutcome` fields.
- `OperationResult.details` remains an opaque hint; `ValidationOutcome.details` is internal contract, never crosses the adapter boundary.

**System errors stay exceptions.** OSError, PermissionError, sqlite3 errors, and any other infrastructure failure propagate untouched as Python exceptions. The HTTP adapter catches them and returns HTTP 500. They never become `OperationResult` or `ValidationOutcome`. This is the only exception path through the Hub.

**No `HubError` taxonomy is defined.** AP-2a delivers the `ValidationOutcome` contract module instead. The Hub catches no Hub-domain exceptions because it raises none.

**AP-2b additionally enforces BL-05X TQ-3 ordering.** The legacy code performs `validate → store.approve → execute`. On hash-mismatch the legacy code calls `store.reject` while the record is still pending. AP-2b corrects this to `store.approve → validate → execute`, which means:

- Hash-mismatch (payload or target) after `store.approve` succeeded → `store.mark_failed` (terminal status `failed`), not `store.reject`. Aligns with BL-05X TQ-3 ("Payload hash mismatch at execute time: Fail closed → status moves to failed").
- Path-validation domain failure after `store.approve` succeeded → `store.mark_failed` (terminal). Previously the record stayed pending and would have allowed a futile re-approve.
- Resulting `OperationResult` for these cases: `outcome="failed"`, `failure_class="integrity"` or `"domain"`, `current_status="failed"`. No more semantic mix of `outcome="failed"` with `current_status="rejected"`.

This is implementation-pflicht arising from the architecture, not new architecture.

### 5.2 MCP Polling Output Discipline

The MCP adapter polls `ConfirmationHub.get_request(request_id)` in a loop with `WRITE_POLL_INTERVAL`. To avoid token bloat in the LLM client's context window, the adapter applies this discipline:

| Polling state | MCP adapter behaviour |
|---|---|
| `OperationResult.outcome == "pending"` (still waiting) | **Do not emit to client.** Continue polling silently. |
| `OperationResult.is_terminal() == True` | Emit full `OperationResult.as_dict()` enriched with MCP diagnostics. Polling ends. |
| Polling timeout reached without terminal | Emit minimal `{"outcome": "pending", "request_id": "..."}` so client knows to re-query. Polling ends. |

**Rationale:** A synchronous MCP tool call should produce one response to the LLM client, not a stream of intermediate `pending` snapshots. The full `OperationResult` shape is the *terminal* response, not the *during-polling* response. This preserves today's MCP behaviour (single resolution response) while letting the Hub produce structured outcomes.

**Wire-key separation.** Terminal-write polling response uses wire-key `"outcome"` (from `OperationResult.outcome`), not `"status"`. `"status"` remains the Read-path key (from `AccessDecision.status`) and the FileOps-success key (from `file_ops`). Two response vocabularies under two wire-keys; consolidation deferred to BL-05Z (§11).

### 5.3 HTTP Client Adoption Path

The 500→409 transition (TQ-5) requires client-side adoption to deliver its promised value. The BL covers:

| Client | Adoption requirement | Owned by which AP |
|---|---|---|
| UI Governance Panel (`access-client.js`) | `approvePending` / `rejectPending` parse failure response body (fail-safe) and throw `PendingOperationError` whose `message` prefers `reason` then race-lost line (`Already resolved by X at Y`) then legacy `message` / `error`. Panel's existing `e.message`-based toast picks up the better text automatically. **Revision G:** no `governance-panel.js` changes — UI has no consumer for fully differentiated outcome fields beyond a transient toast. | AP-5 |
| Worker Bee HTTP client (in Router path) | Inspect 409 response body for `outcome` + `resolved_by`. Logic for race-lost vs. integrity-failed vs. domain-failed recovery. | AP-6 |
| Worker Bee HTTP polling client (`GET /ops/pending/{id}`) | **Async detail-poll consumer.** Reads the extended `PendingRequestDetailDTO` (with optional outcome fields populated once the request reaches a terminal state) to determine recovery strategy. This is the architectural reason `PendingRequestDetailDTO` MUST carry the outcome fields rather than mapping them away (see §6). | AP-4b |
| MCP client (Claude, etc.) | No adoption needed — MCP adapter consolidates outcome into single terminal response per §5.2. | n/a |

Worker Bee adoption is the largest external touch. AP-6 addresses the mutation-response side; AP-4b addresses the polling-read side. Both must land for the BL to deliver its full value to async HTTP clients.

### 5.4 Adapter-Specific Enrichment

`OperationResult.as_dict()` carries only Hub-domain fields (operation, outcome, current_status, request_id, optional resolved/reason/failure_class/details). Adapter-specific diagnostic context (e.g. MCP's `resolved_path`, `client_workspace_root`, `client_id`, `mode`) is **not** part of the Hub schema.

The adapter pattern:

```
result = self.confirmation_hub.get_operation_result(request_id)
response = result.as_dict()
response.update(self._adapter_specific_diagnostics(decision))
return response
```

This keeps `OperationResult` focused on outcome semantics. Adapter-specific enrichment stays adapter-resident. MCP's `_response_with_diagnostics` continues this role, now consuming `OperationResult.as_dict()` as base.

`diagnostics_dict()` in `http_common.py` is duck-typed (any object exposing the 6 diagnostic fields as attributes). Decouples diagnostic-extraction from response vocabulary; prepares BL-05Z where `OperationResult` may carry the diagnostic fields directly.

---

## 6. Affected Components

Differentiated by endpoint class. Each row makes the wire-shape decision explicit.

### 6.1 Hub + Hub Tests

| File | Action | Notes |
|---|---|---|
| `Gepetto/M2/flow/confirmation_hub.py` | EDIT | Methods return typed `OperationResult` instead of current untyped dicts via `_map_failure()`. Exceptions reserved for true system errors. **AP-4b extension (Revision F):** `get_request()` reconstructs `reason` (rejected) and `reason` + `failure_class` (failed) from `record.result_json` via new private helper `_record_terminal_fields(record) -> tuple[str | None, FailureClass | None]`. Helper is tolerant: malformed/missing JSON yields `(None, None)` rather than raising — Read-Path robustness. Three `mark_failed(request_id, error, ...)` call-sites pass `failure_class` keyword-only (see §6.10). |
| `Gepetto/M2/flow/tests/test_confirmation_hub.py` | EDIT | Tests assert `OperationResult` shape instead of dict-key checks. **AP-4b extension:** new Read-Path tests for `get_request()` on terminal records covering rejected-with-reason, failed-with-failure_class, failed-legacy-record-without-failure_class (tolerant read returns `None`). |

### 6.2 In-Service Caller (B1 absorbed v1.5)

| File | Action | Notes |
|---|---|---|
| `Gepetto/EC/file_service/access_service.py` | EDIT | **In-service Reject-Sweep caller (`handle_workspace_root_change`, ~line 717).** Today reads `result.get("status") == "success"` from the Hub dict. Migrate to `result.outcome == "rejected"` against the typed `OperationResult`. Race-lost (`not_pending`) is logged at `debug` level for forensic visibility but does not count toward the rejected counter — in IST-architecture (per-client workspace root + sequential client behaviour + solo operator) the race is effectively unreachable; the debug log exists in case future Multi-Device / Multi-Operator setups change this. Migrated in AP-2b. |

### 6.3 Mutation HTTP Endpoints (α2: thin DTO over OperationResult)

| File | Action | Notes |
|---|---|---|
| `Gepetto/EC/file_service/adapters/http_endpoints_ops_pending.py` | EDIT | `POST /ops/pending/{id}/approve` and `POST /ops/pending/{id}/reject` map `OperationResult` to **NEW `PendingOperationResultDTO`** + HTTP status per TQ-2 table. Owned by AP-4a. |
| `Gepetto/EC/file_service/dtos/ui/sessions.py` | EDIT | **NEW: `PendingOperationResultDTO`** added — thin Pydantic DTO mirroring `OperationResult` shape (`operation`, `outcome`, `current_status`, `request_id`, `resolved_by?`, `resolved_at?`, `reason?`, `failure_class?`, `details?`). `extra="forbid"` per BL-046/BL-051 DTO discipline. Owned by AP-4a. |

### 6.4 Read HTTP Endpoints — Detail (extension required for polling)

| File | Action | Notes |
|---|---|---|
| `Gepetto/EC/file_service/adapters/http_endpoints_ops_pending.py` | EDIT | `GET /ops/pending/{id}` (the async-poll endpoint used by Worker Bee HTTP polling clients). Hub returns `OperationResult` for terminal states or pending record for still-pending; HTTP layer maps both shapes into the extended `PendingRequestDetailDTO`. No `response_model_exclude_none` — wire keeps the AP-2b-ii required-nullable discipline (all fields present, `null` when not populated). Owned by AP-4b. |
| `Gepetto/EC/file_service/dtos/ui/sessions.py` | EDIT | **`PendingRequestDetailDTO` EXTENDED + `status` field RENAMED to `current_status`** (Revision F: vocabulary cleanup, no `status`/`current_status` doubling). New outcome fields: `outcome`, `failure_class`, `reason`, `resolved_by`, `resolved_at`. `current_status` is always populated; `outcome` is terminal-only (None for pending/approved — the operation has not produced an outcome yet). Terminal-only detail fields (`failure_class`, `reason`, `resolved_by`, `resolved_at`) follow the same rule. Wire shape per AP-2b-ii required-nullable discipline: all fields always present on the wire, `null` when not populated — the endpoint does NOT set `response_model_exclude_none`. `current_status: PendingStatus` matches `PendingOperationResultDTO` symmetry. `extra="forbid"` preserved (drift guard intact). Owned by AP-4b. |
| `Gepetto/EC/file_service/tests/test_dtos_ui_sessions_pending_responses.py` | EDIT | Detail DTO test extended to cover (a) the rename `status` → `current_status`, (b) presence of outcome fields in terminal phase (rejected-with-reason, failed-with-failure_class), (c) absence of outcome fields in pending phase. List DTO test unchanged (§6.5). Owned by AP-4b. |

### 6.5 Read HTTP Endpoints — List (unchanged wire-shape)

| File | Action | Notes |
|---|---|---|
| `Gepetto/EC/file_service/adapters/http_endpoints_ops_pending.py` | EDIT | `GET /ops/pending` (list of pending requests for governance UI). Returns pending-only records via `PendingRequestDTO`. **No outcome fields** — by definition this endpoint lists pending-phase items only. Hub may use `OperationResult` internally; HTTP maps to existing `PendingRequestDTO` (β). Owned by AP-4b. |

### 6.6 FileOps Create Endpoints (response shape preserved, `create_request` returns `str` as final design)

| File | Action | Notes |
|---|---|---|
| `Gepetto/EC/file_service/adapters/http_endpoints_fileops.py` | UNCHANGED | 4 write/append/edit/delete endpoints consume `hub.create_request()` (returns `str` request_id) and embed it in their endpoint-specific response shapes. `create_request` does NOT migrate to `OperationResult` — see Revision E in §9. **HTTP wire-shape unchanged**, no internal migration needed (FileOps endpoints continue to read `request_id` from the returned string as before). These endpoints serve the UI's file-upload flow, not the governance-poll flow. |

**Why `create_request` keeps `str` as final design (Revision E, §9):** `create` is the only Hub operation without domain-level variance. Every successful call produces `outcome="created"` with a fresh pending record; failures are infrastructure-level (OSError, sqlite, hash computation) and propagate as exceptions per §5.1. Wrapping a single-outcome operation in `OperationResult` is packaging without content. The asymmetry between `create_request` (`str`) and `approve_request` / `reject_request` / `get_request` (`OperationResult`) is the correct asymmetry of the operations, not a leftover. If future requirements introduce domain-level create failures (quota-exceeded, conflict-on-id), a dedicated BL revisits this — not a silent expansion of `OperationResult`.

### 6.7 MCP Adapter

| File | Action | Notes |
|---|---|---|
| `Gepetto/EC/file_service/adapters/mcp_adapter.py` (1836 LOC) | EDIT | Outcome-status-branches in `_poll_for_session` collapsed to `OperationResult` consumption. `_response_with_diagnostics` consumes `OperationResult.as_dict()`. Polling loop preserved. **~100–200 LOC reduction.** Owned by AP-3. |

### 6.8 UI Governance Panel

| File | Action | Notes |
|---|---|---|
| `Gepetto/EC/ui/js/services/access-client.js` | EDIT | `approvePending` / `rejectPending` parse failed response body and throw `PendingOperationError` (new class, symmetric to existing `WorkspaceRootError`). Helper `_throwPendingError(response, requestId, action)` is fail-safe: `body=null` on parse error, message precedence is `reason` → race-lost-synthesis (`outcome === 'not_pending'` + `resolved_by`) → legacy `message` → legacy `error` → `outcome` → fixstring fallback. Existing panel `e.message`-based toast reads the better text automatically. Owned by AP-5. |
| `Gepetto/EC/ui/js/panels/governance-panel.js` | UNCHANGED | **Revision G: σ-pivot.** Original concept required race-lost-aware toast pathing in `handleApprove`/`handleReject`. IST-Analyse on AP-5 entry: the panel surface is action + transient toast; differentiated outcome display would live ≤3 seconds and the list refresh that immediately follows shows the truth (request gone, status changed). No durable consumer for `outcome`, `failure_class`, `resolved_by`, `resolved_at`, `reason` outside the toast text — which `access-client.js`-level repair already delivers via `e.message`. Symmetric to Revision F (Detail endpoint has no UI caller). |

### 6.9 New Module

| File | Action | Notes |
|---|---|---|
| NEW: `OperationResult` dataclass module | NEW | Shared between Hub, HTTP adapter, MCP adapter. Domain-internal vocabulary (TQ-1). HTTP boundary translates via DTOs (§6.3, §6.4); MCP boundary uses `.as_dict()` + adapter enrichment per §5.4. |

### 6.10 Pending Store Schema (AP-4b extension, Revision F)

| File | Action | Notes |
|---|---|---|
| `Gepetto/M2/flow/stores/pending_store.py` | EDIT | `PendingStore.mark_failed` signature changes from `mark_failed(request_id, error)` to `mark_failed(request_id, error, *, failure_class)`. `failure_class` is **keyword-only and mandatory** — no default. Rationale: every Hub call-site already knows the class semantically (`HubIntegrityError`/`HubDomainError`, validation `ValidationOutcome.failure_class`, executor-domain). A default value would re-introduce the silent-truth-loss BL-05Y removes. Protocol docstring documents the new persisted shape: `result_json = {"error": str, "failed_at": iso, "failure_class": "domain"|"integrity"}` (truncation pipeline unchanged). Owned by AP-4b. |
| `Gepetto/M2/flow/stores/sqlite_pending_store.py` | EDIT | `SQLitePendingStore.mark_failed` implements new signature; `result_json` serialisation includes `failure_class` as top-level key alongside `error` and `failed_at`. Truncation pipeline (`audit_keys=("failed_at",)` + FIELD_MAX/TOTAL_MAX) preserved — `failure_class` is a short Literal value, no truncation risk. Owned by AP-4b. |
| `Gepetto/M2/flow/stores/tests/test_pending_store.py` (and SQLite test suite) | EDIT | Tests for `mark_failed` migrate to new signature. New test: persisted `result_json` after `mark_failed(error="X", failure_class="integrity")` contains both fields. Mocks in `test_confirmation_hub.py` migrate to new signature. Owned by AP-4b. |
| `scripts/bl05y_pre_ap4b_cleanup.py` | NEW (ephemeral) | One-shot cleanup script run **after tests-green, before commit**: makes a timestamped backup copy of the DB file (mandatory, abort-on-fail), then deletes terminal `pending_writes` rows (`status IN ('executed','rejected','expired','failed')`) from the live DB. Rationale: pre-AP-4b terminal records lack `failure_class` in `result_json`; they carry no current value (governance audit lives in git + LLM context). The backup is kept beside the live DB until the operator is satisfied with the outcome and manually deletes it. Read-Path remains legacy-tolerant in code (Hub helper returns `(None, None)` for missing `failure_class`) as future-drift safety net, but the live DB starts clean. Script is ephemeral: deleted in AP-7 alongside the legacy `scripts/bl05x_pre_migration_check.py` (already deleted-by-AP-7 per BL-05X closure). Owned by AP-4b. |

---

## 7. Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| `OperationResult` shape changes during AP-design | Medium | Schema committed in AP-1 before adapters change |
| Adapter response-shape change breaks existing clients | Low | Backward-compatible: new fields added, old fields preserved |
| HTTP 500→409 transition surprises a client | Low | Behavioural improvement; clients that fail on 500 now get useful 409 |
| Test regression in MCP adapter tests | Medium | MCP test fixtures assert outcome dict shape; new fields added, old preserved |
| Hub Dict→Typed-Result API change in `ConfirmationHub` | Medium | All internal callers identified in AP-0 (grep `hub.approve_request`, `hub.reject_request` etc.) |
| Wire-key `outcome` introduced alongside `status` in MCP write-poll responses | Low | External MCP clients parsing only `status` continue to work for Read-path. Terminal-write responses require parsing `outcome`. Verify at AP-8 smoke. |

---

## 8. Fallback

If Triangle rejects:

- Hub returns `OperationResult` internally but adapters keep their current response shapes. Partial value: future adapters can consume the new contract.
- Or: close BL-05Y as "investigated, not implemented." MCP keeps inline status-knead, HTTP keeps opaque 500.

---

## 9. Implementation Order

| AP | Scope | Output |
|---|---|---|
| **AP-0** | Branch `feature/bl-05y` from `master` (after BL-05X merge). Verify BL-05X preconditions (§1.3) are met. **Repo-wide grep** for all callers of `hub.approve_request`, `hub.reject_request`, `hub.get_request`, and equivalents — finalise list of modules that depend on the current dict-returning API. Verify all callers are within M² / EC adapters (no S1 surprise dependencies). | Branch ready, preconditions verified, caller surface mapped |
| **AP-1** | Define + commit `OperationResult` dataclass module with `PendingStatus`, `OperationName`, `OperationOutcome`, `FailureClass` Literals. Schema frozen before adapters change. | Contract live |
| **AP-2a** | Define + commit `ValidationOutcome` contract module (§5.1): `ValidationStatus` + `ValidationFailureClass` Literals + `ValidationOutcome` frozen dataclass + `ok` property. No Hub changes, no helper extraction yet — pure contract artifact. Unit tests for the dataclass (instantiation, immutability, `ok` property, details-mapping discipline mirroring `OperationResult.__post_init__`). | ValidationOutcome contract live |
| **AP-2b** | `ConfirmationHub` methods return typed `OperationResult` for domain outcomes (`approve_request`, `reject_request`, `get_request`). `create_request` keeps str return until AP-4a (per §6.6). Validation logic extracted into Hub-internal helpers `_verify_payload_hash(record)` and `_verify_target_pre_hash(record)` returning `ValidationOutcome` (§5.1). `approve_request()` becomes thin orchestrator: helper calls + central mapping. BL-05X TQ-3 ordering enforced (`approve` → validate → `mark_failed`). Existing dict-return path via `_map_failure()` removed. **In-service caller migration** in `access_service.py:721` Reject-Sweep (B1 v1.5): `result.outcome == "rejected"`, `logger.debug` for race-lost. **Minimal caller call-site fixes:** `mcp_adapter.py:315`, `http_endpoints_ops_pending.py:152/205/275` updated from dict-subscript to OperationResult-attribute access — enough for full suite green per commit. Full AP-3 / AP-4 architectural deliverables (outcome-branch collapse, DTO construction, status mapping) NOT in AP-2b. **Tests migrated in same AP** to assert `OperationResult` shape and helper-level `ValidationOutcome` shape — avoids artificial red intermediate state. | Hub API typed, validation isolated and testable, in-service caller migrated, full suite green |
| **AP-3** | MCP adapter Write-poll path. **Targets:** `_poll_for_write_approval` (mcp_adapter.py ~Z.257–356), `_response_with_diagnostics` (~Z.366–410), `diagnostics_dict` (http_common.py ~Z.179). **Steps (in order):** (1) Collapse 4 outcome branches in `_poll_for_write_approval` to one terminal check: `if result.is_terminal() or result.outcome == "not_found": return {**result.as_dict(), **diagnostics_dict(decision)}`. (2) Replace wire-key `"status"` with `"outcome"` in terminal-write response only (Read-path unchanged). (3) `not_found` is Adapter-terminal for polling (not Hub-terminal) — see Revision A below. (4) Remove `override_mode`/`override_outcome` parameters from `_response_with_diagnostics` (no caller needs them after step 1). (5) Generalize `diagnostics_dict` to `def diagnostics_dict(source: Any)` using `getattr(source, field, None)` per §5.4 — all 6 fields including `client_id` treated uniformly. (6) `as_dict()` serialization filter — see Revision B below. **Test migration:** T4/T9 (test_mcp_governance.py Z.333, Z.438) switch mock from `outcome="not_found"` to `current_status="executed"` (separate `not_found` terminator covered by new test, see Revision A). Assertions switch from `result['status']` to `result['outcome']` for terminal-write paths (T4/T5/T7/T10). TestMCPResponseDiagnostics::test_mcp_response_includes_mode_outcome_workflow_executed switches to `result['outcome']` for the outcome axis; `approval_outcome` assertion switches from `'approved'` to `'pending'` (see Revision C). **Done when:** full pytest green, `_poll_for_write_approval` body ≤30 LOC, no `override_*` parameters anywhere. | MCP adapter lighter (~100 LOC), vocab asymmetry exposed at wire boundary, BL-05Z prepared |
| **AP-4a** | HTTP **mutation endpoints**: `approve` + `reject` map `OperationResult` to **NEW `PendingOperationResultDTO`** (§6.3) + HTTP status per TQ-2 table. FileOps create endpoints internally consume `OperationResult` but preserve their existing wire-shape (§6.6, avoids UI file-upload regression). Verify HTTP adapter tests for mutation endpoints assert new outcomes and status codes. | Mutation HTTP outcomes structured |
| **AP-4b** | HTTP **read endpoints**: `GET /ops/pending/{id}` extended `PendingRequestDetailDTO` carries optional outcome fields for HTTP polling clients (§6.4). `GET /ops/pending` (list) preserves `PendingRequestDTO` wire-shape — pending-only by definition (§6.5). **AP-4b extension (Revision F): Read-Path-Outcome-Completion** — `PendingStore.mark_failed` signature gains keyword-only `failure_class` (§6.10); Hub Write-Path call-sites pass `failure_class`; Hub Read-Path helper `_record_terminal_fields` reconstructs `reason` + `failure_class` from `result_json` (§6.1); Detail-DTO `status` field renamed to `current_status` for symmetry with `PendingOperationResultDTO` (no UI follow-up: Detail endpoint has no UI caller per IST). Live DB cleaned via one-shot script (§6.10). DTO test extended to cover terminal-phase outcome fields. | Read HTTP detail-poll path delivers structured outcomes end-to-end (DB ↔ Hub ↔ DTO ↔ wire); list wire-shape stable; vocabulary clean. |
| **AP-5** | UI Governance Panel: `access-client.js` `approvePending`/`rejectPending` reparse failure body and throw `PendingOperationError` with `reason`-preferred message (race-lost synthesis as fallback, legacy shapes handled). Existing panel toast picks up better text via `e.message`. **Revision G:** `governance-panel.js` unchanged (σ-pivot, no durable UI consumer for structured outcome fields beyond the toast). | UI toast carries backend reason / race-lost line without panel surgery |
| **AP-6** | Worker Bee HTTP client (Router path): inspect 409 response body for `outcome` + `resolved_by`. Implement recovery logic per outcome category: race-lost (no retry, treat as completed-by-other), integrity-failed (re-upload), domain-failed (escalate). Per §5.3 adoption path. | Worker Bee uses structured outcomes |
| **AP-7** | Docs (fact sheets, master.md) + BL card retirement. No history/rationale in fact sheets per documentation discipline. | Closure prep — geöffnet 2026-05-25 |
| **AP-8** | **DEFERRED — see Revision H.** Originally: Live smoke + symmetry verification. AP-8 Live-Smoke deckte stattdessen den Drift auf, der zur Scope-Disclaimer-Erkenntnis führte (Adapter-Thinness-Ziel nicht eingelöst). Smoke + Symmetry-Verification werden in BL-058 + BL-070 nach Triangle-Approval erneut durchgeführt. | Deferred |
| **AP-9** | **DEFERRED — see Revision H.** Originally: Branch merge + tag. Branch `feature/bl-05y` bleibt offen bis BL-058 (re-targeted) + BL-070 durch sind. Merge erfolgt frühestens nach BL-070-Closure. | Deferred |

**AP count:** 12 (AP-0 through AP-9, with AP-2 split into 2a/2b and AP-4 split into 4a/4b).

### AP-3 IST-Revisions (added during AP-3 implementation)

**Revision A — `not_found` is Adapter-terminal for polling.** Originally specified as "propagate honestly" (continue polling, let timeout handle it). IST-Analyse: under atomic SQLite (post-BL-05X), a request that returns `not_found` cannot "reappear" — either the request_id never existed or the record was cleaned up. Continuing to poll wastes wall-clock time on information that was already final at the first poll. The Adapter therefore aborts the polling loop on `not_found` even though `OperationResult.is_terminal()` is False for `not_found` (which is Hub-level absence of state, not a state). This asymmetry is intentional: `is_terminal()` is a DB-state property (Hub vocabulary); polling termination is an Adapter decision (Adapter vocabulary). A dedicated test (`test_write_poll_not_found_terminates_immediately`) pins this design as a deliberate property.

**Revision B — `as_dict()` filters None/empty.** Originally AP-1 emitted all fields including None/empty for symmetric shape. IST-Analyse during AP-3 (first wire-spread of `as_dict()` into MCP responses): ~6 always-None optional fields per terminal poll × multiple polls per LLM session = ~40 tokens of zero-value noise per response, ~800 tokens per 20-tool-call session. `as_dict()` now filters at the serialization boundary per the Field-Discipline-by-Outcome table in §3 TQ-1 (Pflicht fields always emitted; optionals omitted when None; `details` omitted when empty). Consumers use `result.get("field")` for optional fields. AP-1 contract revised in same commit as AP-3 (test_operation_result.py: 3 tests adjusted). The Field-Discipline-by-Outcome table was the design intent from v1.0 of the concept; AP-1's blanket emission was a pragmatic shortcut, now closed.

**Revision C — `approval_outcome` for workflow-pending stays `'pending'`, not `'approved'`.** Originally the override-Kwargs in `_response_with_diagnostics` rewrote `approval_outcome` from `'pending'` (set by AccessDecision for `pending_confirmation`) to `'approved'` after positive polling. IST-Analyse: that override mixed the AccessDecision axis (sync gatekeeper state at decision time) with the OperationResult axis (async Hub outcome). §5.2 wire-key separation requires these to stay separate: `approval_mode`/`approval_outcome` track what AccessDecision knew at `check_access()`-time (always `workflow` + `pending` for a `pending_confirmation`); the later positive outcome lives in the new `outcome` wire-key. Keeping `'pending'` is the honest AccessDecision-axis value; the executed outcome is fully visible via `outcome='executed'`. AccessDecision is not changed (`approval_outcome="pending"` for `pending_confirmation` remains correct). TestMCPResponseDiagnostics asserts `approval_outcome == 'pending'` accordingly.

### AP-4a IST-Revisions (added during AP-4a implementation)

**Revision D — HTTP mutation Wahrheitsfluss vollständig.** AP-2b had migrated HTTP mutation endpoint call-sites mechanically enough for the test suite to pass, but three Wahrheits-Lücken remained in the HTTP mutation path; AP-4a heals all three as one connected disease, not three sub-bugs:

1. **OperationResult ignored on the wire.** Today's `approve_request` and `reject_request` HTTP endpoints call `hub.approve_request()` / `hub.reject_request()` and emit static `status="executed"` / `status="rejected"` regardless of the actual Hub outcome. Race-lost (`not_pending`) and failures (`failed`) are reported as success — semantic false-positive on the wire. AP-4a closes by consuming the `OperationResult` end-to-end and mapping outcome → HTTP status via the new central helper `operation_result_http_status` in `http_common.py`, per the TQ-2 table.

2. **`resolved_by="admin"` lie.** The HTTP `approve_request` endpoint never passed the approving `client_id` to `hub.approve_request()` (default `approved_by="admin"` got captured). The Hub's `reject_request` hardcoded `resolved_by="admin"` regardless of caller. Worse: even when `store.approve(resolved_by=approved_by)` was called correctly, the `approve_request` success-path constructed its `OperationResult` directly from executor details without re-reading the store, so `resolved_by` was silently dropped from the return path. AP-4a fixes the symmetry: (a) endpoint passes `client_id` as `approved_by` / `rejected_by`, (b) Hub `reject_request` gets a new `rejected_by` parameter (default `"admin"` preserved for backwards-compat), (c) Hub `approve_request` success-path now re-reads the store record after `mark_executed` and constructs the result via `_record_to_operation_result`, mirroring the `reject_request` success-path. The failed-terminal path in `approve_request` likewise re-reads. Result: `OperationResult.resolved_by` is honest on every path.

3. **`reason` data loss on reject.** `POST /ops/pending/{id}/reject` accepted no request body, so the Hub recorded `reason=None` for every HTTP reject regardless of operator intent. AP-4a adds an optional `PendingRejectRequest` body DTO (`{reason: str | None}`, `extra="forbid"`); the endpoint signature carries `body: Optional[PendingRejectRequest] = None` so legacy callers without a body still work (`reason=None` preserved). Callers with a structured reason now have it persisted and surfaced on the result.

**These are not three separate bugs.** They are three faces of the same disease: the HTTP adapter did not faithfully translate between client and Hub. BL-05Y's thesis ("outcome-knowledge centralized in Hub, adapters as thin translators") requires all three closed simultaneously; otherwise the consolidation is half-done and the Backlog grows feige Zwischenwelt-Items called "temporary". AP-4a heals the entire HTTP mutation Wahrheitsfluss in one AP.

**Wire-shape consequences.** Old `PendingApproveResponse` / `PendingRejectResponse` DTOs (with `Literal["executed"]` / `Literal["rejected"]` and inline `correlation_id` + `message`) are deleted. New `PendingOperationResultDTO` mirrors `OperationResult` 1:1 with `extra="forbid"`; endpoints use `response_model_exclude_none=True` plus `Response.status_code` injection so FastAPI handles serialization and status dynamically. `correlation_id` moves from body to the existing `X-Request-ID` response header (set by `request_id_middleware`); UI client already consumed the header as primary source. `message` field is removed entirely (display strings are UI concern, built from structured `outcome` / `reason` / `failure_class`).

**Revision E — `create_request` `str`-Return is final, not temporary.** §6.6 originally framed `create_request` keeping `str` as a deferred decision ("until AP-4a"). IST-Analyse during AP-4a: `create` has no domain-level variance — every successful call produces `outcome="created"` with a pending record; failures are infrastructure-level (OSError, sqlite3.Error, hash-computation failures) and propagate as Python exceptions per §5.1. Wrapping a single-outcome operation in `OperationResult` is packaging without content. The asymmetry between `create_request` (returns `str`) and `approve_request` / `reject_request` / `get_request` (return `OperationResult`) is the **correct asymmetry of the operations**, not a leftover Designfehler. Reframed in §6.6 as final design. If future requirements introduce domain-level create failures (e.g. quota-exceeded, conflict-on-id), a dedicated BL revisits this — not a silent expansion of `OperationResult`.

### AP-4b IST-Revisions (added during AP-4b entry analysis)

**Revision F — Read-Path-Outcome-Completion: AP-4b grows from DTO-extension to end-to-end truth-flow repair.** AP-4b had originally been scoped as DTO-only: add optional outcome fields to `PendingRequestDetailDTO`, map them through the endpoint. IST-Analyse on entry revealed three connected truth-flow gaps that make the original scope a hollow promise. The three gaps form one disease (the Hub-Read-Path does not reconstruct what the Hub-Write-Path knew); AP-4b heals all three in one AP, mirroring Revision D's discipline.

Wire shape clarification (added during AP-4b implementation): `outcome` is terminal-only on the Read-Path. The Hub returns `outcome=None` for pending and approved records — the operation has not yet produced an outcome. For terminal states (executed / rejected / expired / failed), `outcome` is populated. Terminal-only detail fields (`failure_class`, `reason`, `resolved_by`, `resolved_at`) follow the same rule. Wire-shape decision: the endpoint does **not** set `response_model_exclude_none`; instead all fields are always present on the wire with `null` for unpopulated optionals (AP-2b-ii required-nullable discipline). This decision preserves the existing `target_pre_hash`-required-nullable contract that the Detail-DTO has carried since AP-2b-ii — enabling `response_model_exclude_none` would have filtered `target_pre_hash=None` out of the wire as a side effect. HTTP polling clients (Worker Bee, AP-6) check `outcome is not None` to determine whether the operation has terminated; the `OperationOutcome` Literal retains `"pending"`/`"approved"` as valid values for other code paths (e.g. mutation responses), but Read-Path `get_request()` no longer emits them.

1. **`failure_class` is created and immediately discarded.** All three `mark_failed`-call-sites in `confirmation_hub.py` (payload-hash mismatch → `integrity`, target-pre-hash / domain validation → `integrity`/`domain` from `ValidationOutcome.failure_class`, executor failure → `domain`) construct an `OperationResult` with the correct `failure_class` for the *return value*, then call `store.mark_failed(request_id, error)` — a signature that accepts only the error string. The `failure_class` semantic is dropped at the store boundary. Mutation-time clients (HTTP `approve` endpoint) receive the full truth in the OperationResult; later Read-Path polling (`get_request`) cannot reconstruct it because the persisted `result_json` doesn't contain it. **Fix:** `PendingStore.mark_failed(request_id, error, *, failure_class)` — keyword-only, no default. Hub call-sites pass their known class; SQLite store persists alongside `error` and `failed_at` in `result_json` (§6.10). Every Hub call-site already knows the class semantically; a default would re-introduce the silent truth-loss.

2. **`reason` is persisted but not read.** `mark_rejected(request_id, resolved_by, reason)` correctly stores `{"reason": ...}` in `result_json` since AP-4a. But `get_request()` calls `_record_to_operation_result()` without parsing `result_json`, so the Read-Path returns `outcome="rejected"` with `reason=None` even for records that carry an operator reason. Worker-Bee polling §5.3 cannot show a structured race-lost message ("Already resolved with reason: …"); UI §6.8 cannot display historical rejection rationale. **Fix:** new private Hub helper `_record_terminal_fields(record) -> tuple[str | None, FailureClass | None]` parses `result_json` for terminal records and returns the reconstructed pair. Helper is read-tolerant: malformed/missing JSON yields `(None, None)` rather than raising. `get_request()` calls it for `record.status ∈ {"rejected", "failed"}`.

3. **DTO vocabulary doubling.** Today's `PendingRequestDetailDTO` has a `status: str` field that's populated from `OperationResult.current_status` — i.e. it *is* `current_status` under a legacy name. The naive concept (extend with `current_status`) would produce two fields with identical content. The fix: rename `status` → `current_status`. Symmetric to `PendingOperationResultDTO` (AP-4a). IST verification: `access-client.js:getPending()` exists but has **no caller** in the UI codebase — the Detail endpoint serves Worker-Bee polling only. The rename has no UI follow-up. List-DTO `PendingRequestDTO` keeps its `status` field unchanged: pending-only by §6.5; the wider response-vocabulary consolidation across the three vocabularies (AccessDecision / OperationResult / file_ops) is BL-05Z scope, not AP-4b.

**These are not three separate findings.** They are three faces of the same disease: terminal `OperationResult` truth that the Hub-Write-Path produced is not reachable from the Hub-Read-Path. BL-05Y's thesis ("outcome-knowledge centralized in Hub, adapters as thin translators") requires all three closed simultaneously; otherwise polling clients receive structurally complete but semantically hollow responses. AP-4b heals the entire Read-Path Wahrheitsfluss in one AP — same discipline as AP-4a's Revision D for the Mutation Wahrheitsfluss.

**Live DB hygiene.** Pre-AP-4b terminal records lack `failure_class` in their `result_json`. They carry no current value (no Worker-Bee adoption yet, audit history lives in git + LLM context). A one-shot cleanup script (`scripts/bl05y_pre_ap4b_cleanup.py`, ephemeral) deletes terminal rows from `pending_writes` after tests-green and before commit. The script takes a mandatory timestamped backup of the DB file before any DELETE; if the backup fails, the run aborts without modifying the database. The backup is kept beside the live DB for operator-side recovery and is removed manually once the outcome is confirmed. The Read-Path helper remains legacy-tolerant in code as future-drift safety net (worker writing on older code, partial rollback, etc.), but the live DB starts clean. Symmetric to BL-05X AP-7's `bl05x_pre_migration_check.py`: ephemeral script, deleted at AP-7 closure.

**Scope boundary.** AP-4b extension stays within `OperationResult` / `PendingWriteRecord` terminal-outcome semantics. Not in scope: the broader response-vocabulary union (`AccessDecision.status` ∪ `OperationResult.outcome` ∪ `file_ops.status`) — that is BL-05Z. AP-4b heals one vocabulary's internal truth-flow; BL-05Z later unifies the three vocabularies' surfaces.

### AP-5 IST-Revisions (added during AP-5 entry analysis)

**Revision G — σ-pivot: UI 409-differentiation collapses to `access-client.js` body-parse repair.** AP-5 had originally been scoped per §6.8 as `governance-panel.js` catch-block differentiation: distinct toast paths for race-lost ("Already resolved by X at Y") versus generic failures, optionally surfacing outcome fields in the pending list. IST-Analyse on entry exposed two facts that reduce the AP to its irreducible repair.

1. **`access-client.js` discards the response body.** `approvePending` / `rejectPending` threw `new Error("Failed to approve request: <uuid>")` on `!response.ok`, dropping the full `PendingOperationResultDTO` AP-4a delivered. The `e.message` reaching the panel was a fixstring; no panel-side differentiation could rescue information that never crossed the client boundary. The repair is one file: parse the body fail-safe and throw a structured error whose `message` carries the most informative backend text. This delivers the largest concrete user-visible improvement (domain failures like pre-hash mismatch now read "pre_hash mismatch on <path>" instead of "Failed to approve request: 7f3a…") without any panel surgery.

2. **The panel has no durable surface for structured outcome fields.** The governance panel is an action surface: list + Approve/Reject buttons + transient toast (≤3 seconds) + immediate list refresh. There is no Detail-View, no History-Pane, no Audit-Column. Differentiated toast paths for race-lost vs domain-failure vs integrity-failure deliver value for the duration of the toast — after which the refreshed list shows the truth (the request is gone or transitioned) self-explanatorily. The MCP path (Cloud-AI) and the HTTP polling path (Worker Bee, AP-4b + AP-6) are where structured outcomes have programmatic consumers; the UI is not.

**Symmetry with Revision F.** Revision F documented that Detail-DTO has no UI caller (`access-client.js:getPending()` exists but is unused) and that the rename `status` → `current_status` therefore had no UI follow-up. Revision G is the same shape: §6.8's `governance-panel.js`-differentiation has no durable UI surface, so it collapses to the `access-client.js`-level repair only. The §5.3 row for UI adoption is rewritten accordingly. AP-5 closes with one file touched and one new error class (`PendingOperationError`, symmetric to existing `WorkspaceRootError`).

**Worker Bee path is unaffected.** AP-6 still adopts the structured 409-body for programmatic recovery logic (race-lost → no retry, integrity-failed → re-upload, domain-failed → escalate). The σ-pivot is UI-specific: the Worker Bee is a machine consumer with non-toast persistence options, the UI panel is a human operator with a refreshing list.

### AP-8 Scope-Disclaimer-Closure (added 2026-05-25)

**Revision H — BL-05Y closure mit ehrlichem Scope-Disclaimer: Adapter-Thinness-Ziel nicht eingelöst, AP-8 + AP-9 deferred bis BL-058 + BL-070.** BL-05Y endet mit AP-7 (Closure-Prep). AP-8 (Live-Smoke) und AP-9 (Branch-Merge) werden zurückgestellt. Branch `feature/bl-05y` bleibt offen bis die Adapter-Konsolidierung in BL-058 (re-targeted) und BL-070 nachgeholt ist.

**Was BL-05Y geliefert hat:** Outcome-Konsolidierung im Hub. `OperationResult` als Hub-side single source of truth für terminal records (§6.1–6.4). Wire-key-Separation `outcome` vs `status` (§5.2). HTTP mutation + read endpoints liefern strukturierte Outcome-Felder (`outcome`, `failure_class`, `reason`, `resolved_by`, `resolved_at`). Read-Path-Outcome-Completion (Revision F): `current_status` als symmetrische DB-row-state-Bezeichnung, Hub-Read-Pfad rekonstruiert terminal-fields aus `result_json`. UI `access-client.js` body-parse repair (Revision G). Worker-Bee polling adoption auf `current_status`/`outcome` (AP-6 — das war auch der Test-Lauf, in dem die Live-Wire-Drift aus AP-4b zutage trat und repariert wurde).

**Was BL-05Y NICHT geliefert hat:** Adapter-Thinness. Konzept-Header v1.0 sagt: *"outcome-knowledge centralized in Hub, adapters as thin translators"*. Outcome-knowledge ist konsolidiert, **routing-knowledge ist es nicht**. IST-Befund 2026-05-25: `Gepetto/EC/file_service/adapters/mcp_adapter.py` ist 1285 LOC mit 11 Handler-Methoden, die je 50–165 LOC tragen. Jeder Handler ruft selbst `check_access()`, verzweigt selbst auf AccessDecision-Status (`granted` / `denied` / `session_required` / `pending_confirmation`), führt selbst die Operation aus, spritzt selbst Diagnostics ein. Dasselbe Pattern lebt im HTTP-Adapter dupliziert. BL-05Y AP-3 hat den **Polling-Helper** konsolidiert (`get_request()` als single source of truth, ~15 LOC), aber das **Entscheidungs-Routing pro Tool-Call** wurde nicht angefasst — das ist die Hauptmasse der Adapter-LOC.

**Konzept-Defekt-Diagnose.** Konzept v1.0 hatte die Adapter-Thinness-These im Header, aber die §6.6/§6.7-Adapter-Sektionen waren kurze "Removed override_mode/override_outcome"-Notizen — keine vollständige Vision für Adapter-Konsolidierung. Jedes AP wurde nach Konzept-Buchstaben implementiert; jeder AP-Closure-Pass war Erfolg per Buchstabe. Das BL-Ziel als Ganzes wurde dabei nicht eingelöst. Die Memory-Lehre daraus (jetzt explizit dokumentiert): **wenn das BL-Ziel im Konzept-Header nicht zur Detail-Tiefe der relevanten Konzept-Sektionen passt, ist das Konzept defekt, nicht das Ziel**. Beim Bootstrap melden, nicht stillschweigend implementieren.

**Folge-BLs.** Die Adapter-Konsolidierung wandert in zwei Folge-BLs:

- **BL-058 (re-targeted 2026-05-25):** MCP-Adapter Routing-Konsolidierung in M² Hub. BL-058 existierte bereits als IDEA-Maturity-Karte mit "MCP/HTTP Adapter S1-Routing-Erzwingung" (Wire-Client-against-S1 These, 2026-05-05). Diese These ist architekturell mis-aimed (S1 als routing-single-point widerspricht Soll-Architektur "M² ist Routing-Schicht"). BL-058 re-targeted auf Hub-Konsumenten-These. Original Trigger (F3-Smoke-Finding S1-down-Sicherheits-Gap) bleibt valide — neue Architektur muss S1-down sauber behandeln.

- **BL-070 (new 2026-05-25):** HTTP-Adapter Routing-Konsolidierung in M² Hub, synchron auf BL-058-Pattern. Inkl. Worker-Authz-Endpoint (AP-6-Smoke-Befund: `worker_authorized` ist designte Authz-Rolle ohne Endpoint-Konsument). BL-070 folgt **nach** BL-058, nicht parallel — BL-058 etabliert das Hub-Boundary-Pattern, BL-070 adoptiert es.

**AP-8 + AP-9 Reformulierung.** AP-8 Live-Smoke wird in BL-058/BL-070 nach Triangle-Approval erneut durchgeführt. AP-9 Branch-Merge erfolgt frühestens nach BL-070-Closure — Branch `feature/bl-05y` bleibt offen als Container für den unfertigen Stand. Smoke-Befund aus dem AP-8-Versuch 2026-05-25 (Worker-Polling-Wire-Drift) wurde bereits in AP-6 nachträglich geheilt; weitere Smoke-Erkenntnisse stehen aus.

**Strategic Sequence Update.** master.md v1.86.0 Phase A: A1=BL-05Y (closed, scope-disclaimed) → A2=BL-058 (re-targeted) → A3=BL-070 → A4=BL-05Z. BL-05Z (Response Vocabulary Consolidation) bleibt valide, wird aber nach BL-070-Closure evtl. revidiert, weil Vocabulary-Konsolidierung anders aussieht wenn Routing in M² lebt.

---

## 11. Open Architectural Findings

### 11.1 Response Vocabulary Asymmetry (→ BL-05Z)

MCP tool responses today carry three distinct vocabularies:

| Source | Vocabulary | Examples |
|---|---|---|
| `AccessDecision.status` (sync gatekeeper) | Permission-axis | `allow`, `denied`, `session_required`, `pending_confirmation` |
| `OperationResult.outcome` (async Hub) | Domain-axis | `executed`, `rejected`, `expired`, `failed`, `pending`, `approved` |
| `file_ops`/`write_executor` (post-exec) | Filesystem-axis | `success`, `error` |

AP-3 exposes the asymmetry by giving OperationResult a separate wire-key. Consolidation is BL-05Z scope:

- Extend or replace `OperationResult.OperationOutcome` literal to absorb permission-axis outcomes
- Refactor `access_service.check_access()` return type (~15 constructor sites in access_service.py)
- Replace `decision_to_http` with unified mapper in `http_common.py`
- Migrate all HTTP endpoints (mutation + read) + MCP adapter Read-path
- Triangle Pflicht: yes

Sequence: BL-05Y → BL-05Z (A1 → A2). No A3 planned.
