# BL-05Y — Outcome-Consolidation: From Adapter-Local to Hub-Central
## Concept Document v1.3 (Post Triangle Pass 3)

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

**This is contract consolidation of an existing pattern, not a new domain or new workflow.** The Hub's public API to adapters changes shape (Exception-throwing → result-returning), but the underlying domain and workflow are unchanged.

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

| File | Action | Notes |
|---|---|---|
| `Gepetto/M2/flow/confirmation_hub.py` | EDIT | Methods return `OperationResult` instead of void+Exception (for domain outcomes). Exceptions reserved for true system errors. |
| `Gepetto/M2/flow/tests/test_confirmation_hub.py` | EDIT | Tests assert `OperationResult` shape instead of catching Exceptions |
| `Gepetto/EC/file_service/adapters/mcp_adapter.py` (1836 LOC) | EDIT | Outcome-status-branches in `_poll_for_session` collapsed to `OperationResult` consumption. `_response_with_diagnostics` consumes `OperationResult.as_dict()`. Polling loop preserved. **~100–200 LOC reduction.** |
| `Gepetto/EC/file_service/adapters/http_endpoints_ops_pending.py` | EDIT | Response mapping from `OperationResult` to HTTP status + structured JSON body |
| `Gepetto/EC/file_service/adapters/http_endpoints_fileops.py` | EDIT | Write/create-pending endpoints adopt `OperationResult` response shape |
| `Gepetto/EC/ui/js/panels/governance-panel.js` | EDIT | **Required**, not optional. Current `handleApprove`/`handleReject` catch-blocks (Z. 358–359) display generic "Approval failed: <message>" toast for any error including 409. BL-05Y adds explicit 409 handling: distinguish race-lost ("Already resolved by <resolved_by> at <resolved_at>") from generic failures. Optional: display new outcome fields in pending list. |
| NEW: `OperationResult` dataclass module | NEW | Shared between Hub, HTTP adapter, MCP adapter |

---

## 7. Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| `OperationResult` shape changes during AP-design | Medium | Schema committed in early AP before adapters change |
| Adapter response-shape change breaks existing clients | Low | Backward-compatible: new fields added, old fields preserved |
| HTTP 500→409 transition surprises a client | Low | Behavioural improvement; clients that fail on 500 now get useful 409 |
| Test regression in MCP adapter tests | Medium | MCP test fixtures assert outcome dict shape; new fields added, old preserved |
| Hub Exception→Result API change in `ConfirmationHub` | Medium | All internal callers identified pre-implementation (grep `hub.approve_request`, `hub.reject_request` etc.) |

---

## 8. Fallback

If Triangle rejects:

- Hub returns `OperationResult` internally but adapters keep their current response shapes. Partial value: future adapters can consume the new contract.
- Or: close BL-05Y as "investigated, not implemented." MCP keeps inline status-knead, HTTP keeps opaque 500.

---

## 9. Implementation Order

| AP | Scope | Output |
|---|---|---|
| **AP-0** | Branch `feature/bl-05y` from `master` (after BL-05X merge). Verify BL-05X preconditions (§1.3) are met. **Repo-wide grep** for all callers of `hub.approve_request`, `hub.reject_request`, `hub.get_request`, and equivalents — finalise list of modules that depend on the Exception-throwing API. Verify all callers are within M² / EC adapters (no S1 surprise dependencies). | Branch ready, preconditions verified, caller surface mapped |
| **AP-1** | Define + commit `OperationResult` dataclass module with `PendingStatus`, `OperationName`, `OperationOutcome`, `FailureClass` Literals. Schema frozen before adapters change. | Contract live |
| **AP-2** | Define + commit Hub exception taxonomy (§5.1): `HubError`, `IntegrityError`, `DomainError`. Identify existing exception sources (hash check, payload read, etc.) and reclassify them to the new hierarchy. Then `ConfirmationHub` methods return `OperationResult` for domain outcomes. Internal mapping from `ApprovalResult` (PendingStore) + caught `HubError` subclasses to `OperationResult` with correct `operation` + `outcome` + `failure_class`. **Tests migrated in same AP** to assert `OperationResult` shape — avoids artificial red intermediate state. | Exception taxonomy live, Hub API updated, tests green |
| **AP-3** | MCP adapter: collapse outcome-status-branches in `_poll_for_session`. `_response_with_diagnostics` consumes `OperationResult.as_dict()` (top-level flatten) and enriches with MCP-specific diagnostics per §5.4. Polling output discipline per §5.2 — only terminal outcomes emitted to client. Polling loop preserved. MCP adapter tests verify backward-compatible response shape. | MCP adapter lighter (~100–200 LOC), tests green, no token bloat during polling |
| **AP-4** | HTTP adapter: response mapping from `OperationResult` to structured JSON + correct HTTP status per TQ-2 table. Verify HTTP adapter tests assert new outcomes and HTTP status codes. | HTTP structured outcomes live |
| **AP-5** | UI Governance Panel: explicit 409 handling in `handleApprove`/`handleReject` catch-blocks. Differentiate race-lost ("Already resolved by X at Y") from generic failures. Optional: display new structured outcome fields in pending list. | UI 409-aware |
| **AP-6** | Worker Bee HTTP client (Router path): inspect 409 response body for `outcome` + `resolved_by`. Implement recovery logic per outcome category: race-lost (no retry, treat as completed-by-other), integrity-failed (re-upload), domain-failed (escalate). Per §5.3 adoption path. | Worker Bee uses structured outcomes |
| **AP-7** | Docs (fact sheets, master.md) + BL card retirement. No history/rationale in fact sheets per documentation discipline. | Closure prep |
| **AP-8** | Live smoke: pending-write E2E via MCP + HTTP. **Symmetry verification**: trigger the same logical state transitions (approve, reject, race) and verify that the Hub returns the *same* `OperationResult` shape regardless of which adapter triggered the resolution — only the protocol wrapper (HTTP status + body vs. MCP tool result dict) differs. Verify backward compatibility (old MCP client shape still parses). Verify UI shows race-lost message correctly. Verify Worker Bee recovery logic on 409. | Smoke green, symmetry proven |
| **AP-9** | Branch merge + tag | Merged |

**AP count:** 10 (AP-0 through AP-9).