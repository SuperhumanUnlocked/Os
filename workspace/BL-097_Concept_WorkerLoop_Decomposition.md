# BL-097 — S5 Worker Loop Structural Decomposition — Concept

**Version:** v0.2 (approved) · **Date:** 2026-07-10
**Parent:** BL-097 — Over-1000-line refactor candidates
**Slice:** `Gepetto/EC/workerbee/worker_loop.py` + `test_worker_loop.py`
**Status:** APPROVED — Triangle complete, operator sign-off 2026-07-10. Implementation may start with AP-0.

## 0. Triangle Verdict (v0.2)

- **ChatGPT** — concept author (v0.1): four-module extraction, ApprovalDecision DTO, explicit transport test seams.
- **Gemini** — independent analysis: confirmed hoist-before-move sequencing; recommended a `WorkerRunState`/context object as stage 2 — **rejected** (σ-Pivot: no consumer after the extractions; the state model is owned by BL-077 and must be designed against real F1/F2 requirements). Recorded in D3 and §8; andock note placed on the BL-077 card.
- **Claude** — reviewer: revised its own earlier repoint-only position and accepted D7 (transport seams as dedicated AP with hard grep gate — repointing alone would relocate the silent-patch hazard, not remove it). Factual corrections in v0.2: implementation branch (fresh from master, §6/§9), component namespace (`Gepetto.EC.WorkerBee.*`, §3.12), rename consistency (`success_envelope_from_200`, §3.6).
- **Operator decisions (2026-07-10):** (1) four-module scope + ApprovalDecision + transport seams — YES; (2) context object stays with BL-077 — YES; (3) v0.2 + AP-0 — YES.

## Premises (read first)

* **AI-for-AI.** This concept and its handoff are written for an AI implementer. Every statement is actionable, testable, or a closed design decision.
* **Delegation model.** Desktop chat owns architecture, Work Orders, and review. Claude Code implements each AP. Mirko runs authoritative tests and commits.
* **Artifact lifecycle.** v0.2 is the approved, persisted version (this file). It is the cold-start + governance record; Work Orders remain self-contained regardless.
* **Cold-start contract.** A new chat implements this slice from this document without repeating the broad IST. AP-local verification of live imports, signatures, headers, and line positions remains mandatory because code wins over this document.
* **Operating constraints.** S5 may be stopped and restarted during this BL. No compatibility bridge or dual implementation is required. Every AP must nevertheless leave a coherent, importable, fully tested codebase; no commit may contain half of a module move.
* **Scope is renegotiable.** Deferred items in §8 may be reopened only when implementation discovers evidence absent from the frozen IST.
* **Dependency direction.** `worker_loop` coordinates; extracted modules must never import `worker_loop`. Dependency flow is one-way from orchestration toward execution, polling, projection, and LLM transport.
* **Behavior rule.** This is a behavior-preserving structural refactor except for one explicitly approved bug fix: write-approval expiry is normalized from `UNKNOWN` to `APPROVAL_TIMEOUT`.

**Glossary:**
S1 = EC File Service. S5 = EC Worker Bee. FC = function calling.
Poller = S5 client-side loop awaiting an S1 approval/session terminal state.
Projection = conversion from S1 or internal result shape to WorkerResult/LLM-visible shape.
SSOT = source of truth. Triangle = ChatGPT + Claude + Gemini review, Mirko final authority.

---

## 1. Context

BL-097 is a collection of unrelated over-1000-line refactor candidates. This concept pulls only the S5 `worker_loop.py` candidate and its directly coupled test file. The current file combines five distinct responsibilities:

1. S5 task orchestration and mutable turn state.
2. Tool HTTP execution.
3. Approval/session polling.
4. Tool-result normalization and LLM projection.
5. LLM HTTP transport.

The file is large because these responsibilities accumulated in one module, not because the core turn loop itself is unusually large. The live IST at commit `538a86b` measured 1351 raw lines: approximately 738 lines of narrow, mostly stateless functions plus a 327-line stateful orchestrator. The expensive seam is inside `run_worker_task`; the cheap seams surround it.

The desired state keeps `run_worker_task` as the stable public orchestration entry point and extracts the four independent responsibility clusters into acyclic modules. Tests are moved with the responsibility they verify and cease patching `worker_loop.httpx` or `worker_loop.time`.

### Justification Gate: PASS

| Gate | Result | Evidence |
| --- | --- | --- |
| Simplifies architecture | **YES** | Five reasons to change become five cohesive modules; `worker_loop.py` becomes orchestration-only. |
| Eliminates complexity | **YES** | Removes mutual recursion and approximately 97 transport/location-dependent patch sites instead of merely renaming their module. |
| Unblocks downstream work | **YES** | BL-077 can add context-budget/history logic to the remaining orchestrator without crossing S1 transport and approval code; BL-091 can evolve tool disclosure against a stable tool-execution boundary. |
| Fixes demonstrated problem | **YES** | Write-poll expiry currently emits `UNKNOWN`, while read-poll expiry emits `APPROVAL_TIMEOUT`; the difference causes the wrong loop-budget reaction. |
| Resolves architecture mismatch | **YES** | Aligns Coding Invariants #5 Adapter at Boundaries, #6 Thin Orchestration, #7 Local Cohesion, and #8 Deterministic Contracts. |

**In scope:**

* Normalize terminal poll-failure classification.
* Introduce explicit transport seams for deterministic tests.
* Extract tool-result projection.
* Extract write/read approval polling.
* Remove the read-session callback recursion.
* Extract tool execution.
* Extract LLM HTTP transport.
* Split `test_worker_loop.py` along the new production-module boundaries.
* Update V1.4 headers and generated architecture artifacts.
* Preserve S5 public runtime behavior and `run_worker_task` import location.

---

## 2. IST — frozen ground truth

**Live verified:** 2026-07-10
**Code baseline:** commit `538a86b` (Phase-0 pruning HEAD, since merged to `master` via `--no-ff` merge, tag `bl-097-phase0`). **Implementation base = current `master` post-merge.**
**Read-only sources:**

* `WO BL-097 / worker_loop — Structure IST Analysis`
* `WO BL-097 / worker_loop — Mini-IST: Classification Duplication + Tool-Knowledge Topology`

The line positions below refer to that baseline and will move during implementation.

### 2.1 Current public surface

* `run_worker_task` is defined in `Gepetto/EC/workerbee/worker_loop.py:1025-1351`.
* The sole production caller is `Gepetto/EC/workerbee/http_adapter.py:274`.
* `http_adapter.py:69` imports `run_worker_task` directly from `worker_loop`.
* No production caller imports a private `worker_loop` function.
* `Gepetto/EC/workerbee/tests/integration/test_e2e.py:88` imports `run_worker_task`.
* `Gepetto/EC/workerbee/tests/test_http_adapter.py` patches `http_adapter.run_worker_task`, not private loop internals.

**Required preservation:** `run_worker_task` remains defined/importable from `Gepetto.EC.workerbee.worker_loop`.

### 2.2 Current function inventory

| Responsibility | Symbols | Baseline lines / LOC |
| --- | --- | ---: |
| Text helpers | `extract_think_block`, `estimate_tokens` | 114-136 / 16 |
| Tool execution | `execute_tool_call` | 144-265 / 122 |
| Result conversion | `_envelope_to_result`, `_typed_error_result` | 268-316 / 47 |
| Governance stripping | `_strip_governance_fields`, `_lean_error_message` | 328-365 / 36 |
| Read-result projection | `_is_single_read_result`, `_success_envelope_from_200` | 382-456 / 73 |
| LLM tool projection | `_llm_tool_content` | 459-491 / 33 |
| Write approval poll | `_poll_for_write_approval` | 499-812 / 314 |
| Read session poll | `_poll_for_read_session` | 820-965 / 146 |
| LLM HTTP call | `call_llm` | 973-1017 / 45 |
| Stateful orchestration | `run_worker_task` | 1025-1351 / 327 |

Module constants include LLM/tool timeouts, `ACCESS_CLIENT_ID`, write/read poll limits, governance diagnostic fields, and two read-presentation tool sets.

### 2.3 Current responsibility seams

* Tool execution, result projection, message hygiene, and LLM I/O use narrow parameter/return interfaces and share no mutable turn state.
* `run_worker_task` owns eleven cross-phase values: `messages`, `tool_call_log`, `total_tool_calls`, think counters/debug data, `llm_retry_count`, `write_ops_count`, `degeneration`, `loop_control`, and the current `turn`.
* Eight WorkerResult exit paths read the accumulator set.
* Splitting the interior of `run_worker_task` would require a new mutable state object or extensive parameter threading.
* Splitting the surrounding pure/stateless clusters requires no shared turn-state migration.

### 2.4 Current cyclic dependency

```text
execute_tool_call
    -> _poll_for_read_session
        -> execute_tool_call(..., allow_session_poll=False)
```

The recursion is intentionally bounded to one reissue, but it prevents clean extraction of polling independently from tool execution.

### 2.5 Current failure-classification topology

* `FailureClass` is the closed taxonomy in `contracts/tool_failure_contract.py`.
* `tool_decode.py` owns `decode_tool_failure()` and `decoded_from_class()`.
* Body-bearing poll failures already delegate to this funnel.
* Polling does not duplicate the full reason/class mapping table.
* Four poll-local bindings remain adjacent to the taxonomy: expired approval → failure class; HTTP 403 → `OWNERSHIP_VIOLATION`; HTTP 409 → body-decoded failure or fail-closed `UNKNOWN`; persistent HTTP 5xx → `S1_UNAVAILABLE`.
* Poll mechanics remain local: pending/continue, sleep, retry count, timeout, executed success, rejection, and delete-404 idempotent success.

### 2.6 Concrete behavioral defect

* Write poll `outcome == "expired"` currently maps to `FailureClass.UNKNOWN`.
* Read session poll `outcome == "expired"` maps to `FailureClass.APPROVAL_TIMEOUT`.
* Both represent approval expiry.
* `UNKNOWN` consumes the wrong same-class loop-control budget and can produce loop-abort behavior instead of an honest approval-timeout termination.

**Required correction:** both paths emit `APPROVAL_TIMEOUT`.

### 2.7 Current tool-knowledge topology

* `contracts/tool_catalog.py` owns tool definitions.
* `capability_manifest.py` derives the neutral capability projection.
* `tool_schema.py` projects allowed tools and parameter schemas to the local LLM.
* MK/M² governance determines which tools the Worker receives through `GovernanceBundle.permissions.allowed_tools`.
* HTTP and MCP surfaces derive from the same tool catalog/manifest.
* `worker_loop.py` defines no parallel tool schema or grant logic.
* `_SINGLE_READ_TOOLS` and `_RANGELESS_READ_TOOLS` are local presentation knowledge with one consumer and a runtime body-shape guard.
* `access_delete` 404-as-success is single-use tool-semantic residue in polling.
* S1 ops endpoints are protocol endpoints, not tool-catalog entries.
* `ACCESS_CLIENT_ID = "internal_2"` is identity residue, not tool knowledge.

### 2.8 Current test coupling

`test_worker_loop.py` contains 1876 raw lines and 1458 effective lines. Its size is scenario count, not comment bloat.

Patch-target census:

| Patch target | Count |
| --- | ---: |
| `worker_loop.run_preflight` | 33 |
| `worker_loop.call_llm` | 30 |
| `worker_loop.httpx.post` | 27 |
| `worker_loop.httpx.get` | 35 |
| `worker_loop.time.sleep` | 35 |
| **Total** | **160** |

Approximately 97 transport patches would be affected by extracting tool execution/polling.

**Silent-failure hazard:** after a module move, patching `worker_loop.httpx.get` or `worker_loop.time.sleep` may still succeed syntactically while patching the wrong imported module. The moved code could then perform real network calls or real sleeps.

Additional internal test coupling:

* Eight lazy imports of `_poll_for_write_approval`.
* Direct imports of projection/private helper functions.
* `contracts/tests/test_governance_diagnostics.py` imports `_GOVERNANCE_DIAGNOSTIC_FIELDS` and `_strip_governance_fields` from `worker_loop`.

### 2.9 Current decomposition precedent

Existing WorkerBee modules use two accepted shapes:

1. Pure-function funnel modules, represented by `tool_decode.py`.
2. Stateful concern plus frozen decision DTO, represented by `loop_control.py` and `turn_degeneration.py`.

New modules must follow one of these shapes. No generic service container, plugin framework, or broad Worker context object is required.

### 2.10 Baseline tests

* Master reference baseline: 2812 tests green, comprising 2809 passed and 3 skipped after BL-105 (unchanged through BL-097 Phase 0).
* AP-0 must rerun the full suite on the actual feature branch and freeze the branch-authoritative count as `N`.
* No later AP may reduce collected test count below `N` unless a moved duplicate is explicitly identified and approved in the AP review.

---

## 3. Design

### 3.1 Target module structure

```text
Gepetto/EC/workerbee/
├── worker_loop.py
├── llm_client.py
├── tool_executor.py
├── approval_polling.py
├── tool_result_projection.py
├── tool_decode.py
├── result_envelope.py
├── preflight.py
├── loop_control.py
├── turn_degeneration.py
└── tool_schema.py
```

| Module | Single responsibility | Target constraint |
| --- | --- | --- |
| `worker_loop.py` | Coordinate one Worker task and own turn-level mutable state | No `httpx`; no `time.sleep`; no S1 endpoint literals; target ≤700 raw LOC |
| `llm_client.py` | Perform one OpenAI-compatible LLM HTTP request | No tool or approval knowledge |
| `tool_executor.py` | Execute one tool call and coordinate initial response, approval decision, and optional one-time reissue | No turn-state ownership |
| `approval_polling.py` | Poll S1 approval/session endpoints and return a typed terminal decision | Must not import `tool_executor` or `worker_loop` |
| `tool_result_projection.py` | Convert S1/envelope results into Worker and LLM-facing shapes | Pure functions; no HTTP or sleep |
| `tool_decode.py` | Convert terminal failure evidence into typed failure semantics | No polling loops or transport retries |

### 3.2 Target dependency graph

```text
worker_loop
    ├── llm_client
    ├── tool_executor
    └── tool_result_projection

tool_executor
    ├── approval_polling
    ├── tool_result_projection
    └── tool_schema

approval_polling
    ├── tool_decode
    └── tool_result_projection

tool_result_projection
    ├── tool_decode
    ├── result_envelope
    └── governance_diagnostics

llm_client
    └── httpx
```

Forbidden reverse edges:

```text
approval_polling -> tool_executor
tool_executor -> worker_loop
tool_result_projection -> approval_polling
llm_client -> worker_loop
```

### 3.3 Poll-failure decode seam

Add one pure helper beside the existing decode funnel:

```python
def decode_poll_failure(
    *,
    status_code: int,
    body: dict[str, object] | None,
    poll_outcome: str | None,
    reason_map_override: dict[str, str] | None,
) -> DecodedFailure:
    ...
```

The helper is called only after polling has identified a terminal failure. It does not control retry, sleep, pending states, successful execution, rejection, or timeout counters.

Required semantic mappings:

| Evidence | Result |
| --- | --- |
| `poll_outcome == "expired"` | `APPROVAL_TIMEOUT` |
| HTTP 403 | `OWNERSHIP_VIOLATION`; ignore foreign body detail |
| HTTP 409 with decodable failure evidence | delegate to `decode_tool_failure()` |
| HTTP 409 without usable evidence | fail closed to `UNKNOWN` |
| HTTP 422 | delegate to `decode_tool_failure()` |
| persistent HTTP 5xx after poller threshold | `S1_UNAVAILABLE` |
| unexpected terminal status | `UNKNOWN` |

The poller retains responsibility for deciding when a repeated 5xx becomes terminal.

### 3.4 Approval decision contract

Replace recursive tool reissue with a frozen decision DTO:

```python
class ApprovalAction(str, Enum):
    RETURN_RESULT = "return_result"
    REISSUE_ORIGINAL_CALL = "reissue_original_call"


@dataclass(frozen=True)
class ApprovalDecision:
    action: ApprovalAction
    result: dict[str, object] | None
```

Invariants:

* `RETURN_RESULT` requires `result is not None`.
* `REISSUE_ORIGINAL_CALL` requires `result is None`.
* Write polling always terminates with `RETURN_RESULT`.
* Read polling returns `REISSUE_ORIGINAL_CALL` only for an approved session.
* The poller never invokes a tool request.
* `tool_executor` owns the maximum-one-reissue rule.
* A reissued response may not start a second read-session poll. If it returns another session-required 202, terminate through the existing fail-closed error behavior.

Preferred constructors: `ApprovalDecision.return_result(result)` / `ApprovalDecision.reissue_original_call()`. Use constructors or `__post_init__` validation so invalid combinations cannot be created.

### 3.5 Explicit transport test seams

Do not introduce a general plugin framework or new runtime service abstraction.

Functions performing I/O accept keyword-only callables:

```python
PostFn = Callable[..., httpx.Response]
GetFn = Callable[..., httpx.Response]
SleepFn = Callable[[float], None]
```

Production defaults: `post_fn=httpx.post`, `get_fn=httpx.get`, `sleep_fn=time.sleep`.

Test rules:

* Poll tests pass deterministic `get_fn` and `sleep_fn` fakes directly.
* Tool-executor tests pass deterministic `post_fn`, `get_fn`, and `sleep_fn`.
* LLM-client tests pass deterministic `post_fn`.
* Full-loop tests patch `worker_loop.execute_tool_call` and `worker_loop.call_llm`, not HTTP or sleep internals.
* No test patches `worker_loop.httpx.get`, `worker_loop.httpx.post`, or `worker_loop.time.sleep` after AP-2.
* No additional mocking dependency is introduced.

This seam is deliberately narrower than a `TransportRegistry`. A registry becomes justified only when a second productive tool backend exists.

### 3.6 Tool-result projection

Move and rename package-internal functions without compatibility re-exports:

| Current name | Target name |
| --- | --- |
| `_envelope_to_result` | `envelope_to_result` |
| `_typed_error_result` | `typed_error_result` |
| `_strip_governance_fields` | `strip_governance_fields` |
| `_lean_error_message` | `lean_error_message` |
| `_is_single_read_result` | `is_single_read_result` |
| `_success_envelope_from_200` | `success_envelope_from_200` |
| `_llm_tool_content` | `llm_tool_content` |

Move with them: `_GOVERNANCE_DIAGNOSTIC_FIELDS`, `_SINGLE_READ_TOOLS`, `_RANGELESS_READ_TOOLS`.

Rules:

* The two read-tool sets remain local to the projection module.
* The shape guard remains authoritative at runtime.
* Governance fields are still stripped from the LLM projection.
* Diagnostic and continuation metadata survive truncation exactly as before.
* The cross-package governance diagnostics test imports the new projection surface directly.
* No private compatibility aliases remain in `worker_loop`.

### 3.7 Tool execution

`tool_executor.execute_tool_call()` remains the sole Worker-side entry for a tool invocation.

Required flow:

```text
resolve tool endpoint
    -> POST original request
        -> 200: project success
        -> non-202 error: decode/project terminal result
        -> 202 write: poll write approval -> return result
        -> 202 read-session: poll read session
            -> terminal result: return result
            -> approved: POST original request once
                -> project response without another session poll
```

Preserved behavior: `client_id` injection, request/trace fields, timeouts, delete-404-as-success, audit emission points — all unchanged. No async conversion, no connection-pooling change, no endpoint-routing change, no retry/backoff change.

### 3.8 LLM client

Move only `call_llm` and its HTTP timeout into `llm_client.py`.

Keep in `worker_loop.py`: `extract_think_block`, `estimate_tokens`.

Rationale: think extraction participates in turn-response parsing; `estimate_tokens` is the future modification point for BL-077/BL-091 — moving the current four-character approximation into a generic LLM transport module would give context-budget logic the wrong semantic owner.

### 3.9 Worker loop

`worker_loop.py` retains: preflight and bootstrap-budget gates; tool-schema selection from governance grants; message seeding; all turn-level mutable accumulators; turn loop; LLM error retry; think-block accounting; tool-call iteration and tool-call log; loop control; write-operation counting; stagnation checks; final-answer, length, empty-turn, and max-turn termination; `run_worker_task`.

No `WorkerRunState` dataclass is introduced in this BL.

A small local result-finalization helper is allowed only if it: stays private inside `worker_loop.py`; reduces repeated `make_worker_result` argument assembly; does not become a shared mutable context; does not alter any WorkerResult field or exit-path semantics.

### 3.10 Test decomposition

Target test structure:

```text
Gepetto/EC/workerbee/tests/
├── test_worker_loop.py
├── test_llm_client.py
├── test_tool_executor.py
├── test_approval_polling.py
├── test_tool_result_projection.py
└── test_tool_decode.py
```

`test_tool_decode.py` is extended if already present; otherwise it is created.

Test ownership:

| Test file | Owns |
| --- | --- |
| `test_worker_loop.py` | Preflight, turn progression, retry, counters, stagnation, terminations, think tracking, orchestration reaction to collaborator results |
| `test_llm_client.py` | HTTP request construction, response parsing, timeout/transport error |
| `test_tool_executor.py` | 200/202/error dispatch, endpoint selection, one-time read reissue, tool-call request shape |
| `test_approval_polling.py` | Pending loops, rejection, expiry, ownership failures, 409/422, 5xx freeze, timeout, delete-404 success |
| `test_tool_result_projection.py` | governance stripping, lean LLM content, read metadata, truncation, envelope conversion |
| `test_tool_decode.py` | direct terminal poll-failure classification |

No test is copied. A test moves to the module whose contract it verifies.

### 3.11 Architecture and governance preservation

* S5 remains EC execution. S5 does not define policy. MK/M² grants remain upstream data. S5 only interprets terminal S1/M² outcomes.
* No persistent state is introduced. No new policy file or governance field is introduced.
* 403 foreign-detail suppression remains fail-closed.
* Existing anti-IDOR and ownership checks remain in S1/M²; this BL does not reproduce them in S5.
* Tool Catalog remains the source for what tools exist. Governance Bundle remains the source for who may use them. Projection remains derived; no second authority is created.
* Existing Epoptis audit calls are preserved; no new event contract is introduced.
* New module logger namespaces may reflect the owning module, but message meaning, level, and structured fields remain unchanged.

### 3.12 Header and architecture-map rules

Every new Code/Test file receives a complete V1.4 header.

Component namespace (matches live headers, e.g. `Gepetto.EC.WorkerBee.ToolSchema`):

```text
Gepetto.EC.WorkerBee.Loop
Gepetto.EC.WorkerBee.LlmClient
Gepetto.EC.WorkerBee.ToolExecutor
Gepetto.EC.WorkerBee.ApprovalPolling
Gepetto.EC.WorkerBee.ToolResult
```

AP-local verification confirms the exact live prefix before creating headers. Do not create two component namespaces for the same S5 package.

For each AP creating/moving modules: (1) update `Calls` to internal Components only; (2) put `httpx` under `DependsOn`, not `Calls`; (3) do not write `CalledBy`; (4) run the architecture builder; (5) require zero build errors; (6) commit generated architecture artifacts with the code that changed the graph.

---

## 4. Decisions

| ID | Decision | Rationale |
| --- | --- | --- |
| **D1** | `run_worker_task` remains in `worker_loop.py` and remains the stable public entry point. | Sole production caller already uses this surface; moving it creates churn without improving responsibility boundaries. |
| **D2** | Extract four focused modules, not one approximately 720-line `tool_execution.py`. | One large extraction would reduce the original file but retain multiple reasons to change in the new file — and would carry the growth zone (write poller) with it. |
| **D3** | Do not split the interior of `run_worker_task` in this BL. No `WorkerRunState`/context object. | Its shared mutable state is the only expensive seam; after the four extractions the state has no consumer beyond the orchestrator (σ-Pivot). BL-077 supplies the future functional trigger and designs the state model against real context-budget/history requirements. Gemini's context-object recommendation recorded and rejected on these grounds. |
| **D4** | Remove read-session mutual recursion through `ApprovalDecision`. | Polling reports a decision; execution performs the action. Follows the `loop_control.py` decision-DTO precedent and creates an acyclic dependency graph. |
| **D5** | Centralize terminal poll-failure meaning in `tool_decode.py`; keep poll mechanics in `approval_polling.py`. | Taxonomy and flow are different responsibilities. Sleep/retry/pending logic does not belong in the failure contract. |
| **D6** | Normalize write and read expiry to `APPROVAL_TIMEOUT`. | Same real event must have the same typed outcome; current write behavior is a demonstrated defect (budget misfire). |
| **D7** | Establish explicit I/O callables before moving modules. | Prevents silent wrong-module patches and real network/sleep execution in tests. Repointing patch literals alone would relocate the hazard to the new module, not remove it. |
| **D8** | No private compatibility re-exports from `worker_loop`. | No production consumer uses them; retaining aliases would preserve the wrong module boundary and invite new coupling. |
| **D9** | Keep `_SINGLE_READ_TOOLS` and `_RANGELESS_READ_TOOLS` local to result projection. | One presentation consumer plus runtime shape guard; catalog promotion is not justified yet (promotion trigger documented in Mini-IST). |
| **D10** | Keep delete-404 success local for this BL. | Single-use idempotency rule. Promote to capability metadata only when a second tool/backend needs the same property or duplication appears. |
| **D11** | Keep `estimate_tokens` in `worker_loop.py`. | BL-077/BL-091 own the coming context-budget evolution; LLM transport is the wrong owner. |
| **D12** | Do not introduce `WorkerRunState`, a plugin system, transport registry, async conversion, or pooled client. | None has a current consumer required to complete this refactor. |
| **D13** | Split tests incrementally with each production extraction. | Keeps every AP coherent and prevents a final oversized test-migration commit. |
| **D14** | BL-097 collection remains open after this slice. | `persistence/cli.py`, `operation_router.py`, UI panels, and other candidates are separate diseases and separate WPs. |

**Most likely to be reopened incorrectly:**

* **D3:** The repeated result construction makes a state object tempting. It is deliberately deferred because BL-077 will change the state model with actual context-budget requirements.
* **D9/D10:** Not every tool-name conditional belongs immediately in the catalog. Promotion requires multiple consumers, correctness/governance impact beyond one local behavior, or demonstrated drift.
* **D12:** A generic transport registry before Git/SQL has a productive executor would be speculative infrastructure, not future-proofing.

---

## 5. Affected Files

Estimated lines are directional. Moves count as deletion plus insertion; they are not net-new behavior.

### Production

| File | Change | Estimated delta |
| --- | --- | ---: |
| `Gepetto/EC/workerbee/worker_loop.py` | Retain orchestration; remove HTTP, polling, result projection; import new collaborators | −700 to −850 |
| `Gepetto/EC/workerbee/tool_decode.py` | Add terminal poll-failure decode helper; normalize expiry semantics | +30 to +50 |
| `Gepetto/EC/workerbee/tool_result_projection.py` | New pure projection module | +190 to +250 |
| `Gepetto/EC/workerbee/approval_polling.py` | New polling module + typed ApprovalDecision | +430 to +520 |
| `Gepetto/EC/workerbee/tool_executor.py` | New tool HTTP coordinator, one-time reissue | +150 to +230 |
| `Gepetto/EC/workerbee/llm_client.py` | New OpenAI-compatible HTTP client | +70 to +130 |
| `Gepetto/EC/workerbee/__init__.py` | Header/Calls only if required; no convenience re-exports | 0 to +10 |

### Tests

| File | Change | Estimated delta |
| --- | --- | ---: |
| `tests/test_worker_loop.py` | Retain orchestration-only scenarios; remove transport/projection/poller suites | −800 to −1100 |
| `tests/test_tool_decode.py` | New or extend with direct poll-classification tests | +80 to +150 |
| `tests/test_tool_result_projection.py` | Move projection and governance-stripping tests | +200 to +320 |
| `tests/test_approval_polling.py` | Move approval/session protocol tests; use injected fakes | +450 to +650 |
| `tests/test_tool_executor.py` | Dispatch/reissue/request tests | +250 to +400 |
| `tests/test_llm_client.py` | LLM transport tests | +80 to +160 |
| `EC/contracts/tests/test_governance_diagnostics.py` | Repoint projection imports | ±10 |

### Generated/documentation

| File | Change |
| --- | --- |
| `docs/architecture/structurizr.dsl` | Regenerated component graph |
| `docs/architecture/system-graph.mmd` | Regenerated component graph |
| `docs/architecture/build_report.json` | Regenerated validation report |
| `workspace/master.md` | Record slice completion and resulting structure/test baseline |
| `workspace/BacklogMaster.md` | Mark Worker Loop candidate completed; retain BL-097 collection and other candidates |
| `Gepetto/EC/workerbee/FACT_SHEET.md` | Update internal module map only if it currently enumerates these responsibilities |

### Watch thresholds

* Final `worker_loop.py`: target ≤700 raw lines.
* Final `test_worker_loop.py`: target ≤900 raw lines.
* No new production file may exceed 700 raw lines without a documented reason.
* `approval_polling.py` may be the largest new file, but must remain below 600 raw lines.
* Zero `worker_loop.httpx.*` or `worker_loop.time.sleep` patches after AP-2.

---

## 6. Work Packages

Each implementation AP is delegated through one Work Order and completed in one or two Executor responses. Each AP includes scoped tests, architecture build where applicable, full-suite gate, review, and Mirko commit.

| AP | Title | Content | Commit |
| --- | --- | --- | --- |
| **AP-0** | Branch and baseline | Fresh branch `feature/bl-097-worker-loop` from up-to-date `master`; verify clean tree, full-suite baseline `N`, current headers | — |
| **AP-1** | Poll failure normalization | Add `decode_poll_failure`; normalize write expiry to `APPROVAL_TIMEOUT`; direct taxonomy tests | `fix(workerbee): normalize approval poll failures` |
| **AP-2** | Transport test seams | Add injectable post/get/sleep callables; replace HTTP/time patching with direct fakes or collaborator patches | `refactor(workerbee): add explicit transport test seams` |
| **AP-3** | Tool-result projection | Create `tool_result_projection.py`; move/rename pure projection functions and their tests; remove old definitions | `refactor(workerbee): extract tool result projection` |
| **AP-4** | Approval polling | Create `approval_polling.py`; introduce `ApprovalDecision`; move both pollers and tests; remove recursive reissue | `refactor(workerbee): extract approval polling` |
| **AP-5** | Tool executor | Create `tool_executor.py`; move initial request/dispatch/reissue; move executor tests; remove S1 execution code from loop | `refactor(workerbee): extract tool executor` |
| **AP-6** | LLM client and loop cleanup | Create `llm_client.py`; move `call_llm`; retain think/token helpers; finish orchestration-only loop/test surface | `refactor(workerbee): extract llm client` |
| **AP-7** | Live-Smoke | Restart changed services; verify no-tool, read, approved write, rejected write, and delete paths | — |
| **AP-8** | Findings collector | Triage implementation findings; fix only BL-caused or touched-file issues smaller than one AP; larger findings to backlog | `chore(workerbee): BL-097 findings cleanup` |
| **AP-9** | Docs + Merge | Update master, BL-097 card, Fact Sheet if applicable; final builder/test gate; `--no-ff` merge and tag | `docs: BL-097 worker-loop slice complete` |

### AP-0 — Branch and baseline

```powershell
cd D:\Lab
git checkout master
git pull origin master
git status --short
git checkout -b feature/bl-097-worker-loop
git log -1 --oneline

Remove-Item -Recurse -Force C:\Temp\pytest-gepetto -ErrorAction SilentlyContinue

.\Gepetto\venv\Scripts\python.exe -m pytest `
  Gepetto\config\tests `
  Gepetto\EC `
  Gepetto\M2 `
  Gepetto\persistence\tests `
  Gepetto\MK `
  Gepetto\tests `
  -v --basetemp=C:\Temp\pytest-gepetto
```

Record: HEAD commit; collected/passed/skipped count `N`; existing architecture-builder status; existing raw LOC for `worker_loop.py` and `test_worker_loop.py`.

Hard stop if: worktree contains unexplained changes in scoped files; full suite is not green; live code materially contradicts §2; `master` HEAD does not contain the `bl-097-phase0` tag state.

### AP-1 — Load-bearing acceptance

* `decode_poll_failure` direct tests cover expired, 403, 409 with/without body evidence, 422, terminal 5xx, and unexpected terminal status.
* Write and read expired outcomes both project `failure_class == APPROVAL_TIMEOUT`.
* 403 continues to suppress foreign detail.
* Pending/rejected/executed/delete-404 mechanics are unchanged.
* No poll loop is moved in this AP.

### AP-2 — Load-bearing acceptance

The following command must return no matches:

```powershell
cd D:\Lab
rg -n 'worker_loop\.(httpx\.(get|post)|time\.sleep)' `
  Gepetto\EC\workerbee\tests `
  Gepetto\EC\contracts\tests
```

Further acceptance:

* Poll tests use fake response sequences and fake sleep.
* Full-loop tests mock `execute_tool_call` as a collaborator instead of simulating S1 through HTTP patches.
* No test can perform a real network request. No real polling delay occurs in unit tests.
* Production defaults preserve current runtime behavior.

### AP-3 — Load-bearing acceptance

```powershell
rg -n '_strip_governance_fields|_lean_error_message|_is_single_read_result|_success_envelope_from_200|_llm_tool_content|_GOVERNANCE_DIAGNOSTIC_FIELDS' `
  Gepetto\EC\workerbee\worker_loop.py
```

Expected: no definitions; only new public package-internal imports may remain where required.

* Projection tests import `tool_result_projection`, not `worker_loop`.
* Cross-package governance diagnostics test imports the new module.
* No compatibility aliases remain.
* Result/envelope bytes and fields remain equivalent for existing fixtures.

### AP-4 — Load-bearing acceptance

* `approval_polling.py` imports neither `worker_loop` nor `tool_executor`.
* `poll_read_session` never invokes `execute_tool_call`.
* Approved read session returns `REISSUE_ORIGINAL_CALL`; all other terminal states return `RETURN_RESULT`; write polling always returns `RETURN_RESULT`.
* 5xx counter reset/freeze behavior is unchanged.
* Poll constants move with polling.
* `worker_loop.py` contains no `httpx.get`, poll endpoint, or `time.sleep`.
* Poll test classes no longer reside in `test_worker_loop.py`.

### AP-5 — Load-bearing acceptance

* `tool_executor.execute_tool_call` is the only S5 function coordinating initial tool HTTP response and approval handling.
* Read approval permits exactly one reissue; a second session-required response cannot recurse or poll again.
* `worker_loop.py` contains no S1 tool endpoint lookup, S1 POST, or approval status dispatch.
* `run_worker_task` sees only a final tool-result dict.
* Invalid JSON handling may still call `typed_error_result` directly from projection.
* `ACCESS_CLIENT_ID` behavior remains unchanged and is documented as BL-063-owned debt.

### AP-6 — Load-bearing acceptance

* `worker_loop.py` imports no `httpx` and contains no external HTTP request.
* `call_llm` lives only in `llm_client.py`.
* `extract_think_block` and `estimate_tokens` remain in `worker_loop.py`.
* `test_worker_loop.py` tests orchestration only.
* Final module dependency graph is acyclic.
* Final LOC thresholds in §5 hold or any deviation is explicitly reviewed before commit.

### AP-7 — Live-Smoke procedure

Run from ProArt/Windows control host after restarting S1, S5, M², and Caddy as required.

1. Start Gepetto using the current Golden Path.
2. Verify all health endpoints.
3. Activate an FC-capable local model.
4. Execute a no-tool Worker task; confirm a normal final answer.
5. Execute a read task against a known workspace file: when read-session approval is required, approve it; verify exactly one original-call reissue; verify returned content and continuation metadata.
6. Execute a write task to a disposable workspace file: approve it; verify the file exists with expected content.
7. Execute a second disposable write: reject it; verify no file was created.
8. Delete the approved disposable file through the Worker: approve deletion; verify the target is absent.
9. Repeat delete or directly exercise the absent-target poll path where operationally practical; otherwise rely on automated coverage for 404 goal-satisfied semantics.
10. Review S5 logs for: no recursive approval loop; no unexpected real retries; correct timeout/failure class names; no traceback or import error.
11. Restore any temporarily changed governance approval settings.

The smoke does not need to wait for real approval expiry; expiry and persistent 5xx are deterministic automated-test cases.

---

## 7. Testing

### Golden-Path suite

Run after every AP from elevated PowerShell:

```powershell
cd D:\Lab

Remove-Item -Recurse -Force C:\Temp\pytest-gepetto -ErrorAction SilentlyContinue

.\Gepetto\venv\Scripts\python.exe -m pytest `
  Gepetto\config\tests `
  Gepetto\EC `
  Gepetto\M2 `
  Gepetto\persistence\tests `
  Gepetto\MK `
  Gepetto\tests `
  -v --basetemp=C:\Temp\pytest-gepetto
```

AP-0 freezes branch baseline `N`. Every later AP requires: full suite green; collected count ≥ `N` except explicitly approved duplicate consolidation; unchanged skip semantics unless directly explained; no network access in unit tests.

### Scoped WorkerBee suite

```powershell
cd D:\Lab

Remove-Item -Recurse -Force C:\Temp\pytest-bl097-worker -ErrorAction SilentlyContinue

.\Gepetto\venv\Scripts\python.exe -m pytest `
  Gepetto\EC\workerbee\tests `
  Gepetto\EC\contracts\tests\test_governance_diagnostics.py `
  -v --basetemp=C:\Temp\pytest-bl097-worker
```

### Architecture builder

```powershell
cd D:\Lab
.\Gepetto\venv\Scripts\python.exe .\tools\build_structurizr_map.py
```

Acceptance: `docs/architecture/build_report.json` contains no errors; no unexpected component cycle; new Components use the established `Gepetto.EC.WorkerBee.*` namespace; `Calls` contains internal components only; `DependsOn` contains external dependencies only.

### Automated scenario matrix

| Area | Required cases |
| --- | --- |
| Poll classification | expired, 403, 409 classed, 409 unclassed, 422, persistent 5xx, stray 4xx |
| Write poll | pending, approved, executed, rejected, failed, expired, timeout, delete-404, non-delete-404 |
| Read session poll | session-required, approved/reissue, denied, rejected, expired, persistent 5xx, timeout |
| Tool executor | 200, write 202, read 202, terminal non-200, one-time reissue, second-session fail closed |
| Projection | governance stripping, lean errors, single-read shape, whole-file hint, range hint, truncation metadata |
| LLM client | request shape, successful JSON, HTTP failure, timeout/exception |
| Worker loop | preflight failure, bootstrap budget, LLM retry, tool loop, write limit, stagnation, empty turn, final answer, length, max turns |

### Static checks

```powershell
cd D:\Lab

# Forbidden transport patching
rg -n 'worker_loop\.(httpx\.(get|post)|time\.sleep)' Gepetto\EC\workerbee\tests Gepetto\EC\contracts\tests

# Forbidden reverse imports
rg -n 'from .*worker_loop|import .*worker_loop' `
  Gepetto\EC\workerbee\approval_polling.py `
  Gepetto\EC\workerbee\tool_executor.py `
  Gepetto\EC\workerbee\tool_result_projection.py `
  Gepetto\EC\workerbee\llm_client.py

# No HTTP left in the orchestrator (final state after AP-6)
rg -n 'httpx|/ops/pending|/ops/sessions/self/poll|get_http_endpoint' Gepetto\EC\workerbee\worker_loop.py
```

Expected: all three commands return no matches in the final state (`get_http_endpoint` moves to `tool_executor` in AP-5).

---

## 8. Deferred (renegotiable, not hard exclusions)

| Item | Owner / destination | Reopen trigger |
| --- | --- | --- |
| `WorkerRunState` / message-history state object | BL-077 (andock note placed 2026-07-10) | Context guard or history compaction needs shared state beyond the current loop |
| Accurate tool-schema token accounting | BL-077 + BL-091 | BL-026 dependency closes and the token-measurement AP begins |
| Progressive Tool Disclosure | BL-091 | Git/SQL/browser ToolSet lands or measured schema cost exceeds budget |
| Tool transport registry / `transport_key` | Future Git/SQL integration | Second productive backend cannot use the existing S1 executor |
| Async polling or async LLM/tool HTTP | Separate performance BL | Measured blocking/concurrency problem with reproduction |
| Persistent `httpx.Client` pooling | Separate performance BL | Measured connection setup cost or throughput requirement |
| Catalog metadata for absent-target success | Catalog/capability follow-up | Second tool/backend needs the semantic or duplicate condition appears |
| Generic unified approval state machine | Future polling refactor | Extracted read/write pollers retain material duplicated transitions after AP-4, or a third approval protocol appears |
| `ACCESS_CLIENT_ID = "internal_2"` removal | BL-063 | Caller-identity propagation reaches the S5→S1 path |
| Correlation-ID changes | BL-063 | Cross-service correlation contract is implemented |
| New Epoptis events | BL-001 | Unified Epoptis event contract and consumer exist |
| Remaining BL-097 candidates | Dedicated candidate WPs | Each candidate separately passes its Justification Gate |

---

## 9. Handoff

* **Status:** v0.2 APPROVED (Triangle complete, operator sign-off 2026-07-10). Implementation starts with AP-0.
* **What is decided:** all decisions in §4, including the Triangle verdicts in §0.
* **Do not reopen without new evidence:** (1) no `WorkerRunState` in this slice; (2) polling returns a typed decision and never calls tool execution; (3) no generic transport/plugin system before a second productive backend.
* **Frozen ground truth:** §2, based on the two read-only Worker Loop WOs at commit `538a86b` (now on `master`).
* **Do not re-scan broadly:** function inventory, caller map, patch census, tool topology, and failure-classification map are already complete.
* **AP-local verification still required:** live signatures, headers, branch HEAD, current test count, current file existence, and exact move locations.
* **Sequencing:** AP-1 classification → AP-2 test seams → AP-3 projection → AP-4 polling → AP-5 executor → AP-6 LLM client → smoke → findings → docs/merge. AP-4 is the most structurally sensitive package because it simultaneously moves polling and removes recursion.
* **Per-AP gate:** scoped tests, architecture builder where relevant, full Golden-Path suite, external review, Mirko commit.
* **Baseline:** master reference 2812 tests; AP-0 records branch-authoritative `N`.
* **Branch:** fresh `feature/bl-097-worker-loop` from up-to-date `master`. The Phase-0 pruning branch is merged, tagged (`bl-097-phase0`), and closed — do not resurrect it.
* **Reference files:** this concept; `workspace/DevelopmentconceptMaster.md`; `workspace/master.md` §2/§3/§5/§6; `workspace/BacklogMaster.md` BL-097/BL-077/BL-091/BL-063; `workspace/Coding_Invariants.md`; `workspace/Target_Architecture.md`; `workspace/Header_Template.md`; Worker Loop Structure IST; Worker Loop Classification/Tool-Topology Mini-IST.

### Breakout sessions

A breakout uses the parent branch and suffix `BL-097x`. Open a breakout only if implementation finds one of these:

* current poll protocol cannot express the typed decision without changing the S1 contract,
* architecture headers reveal an existing incompatible component namespace,
* test seam conversion requires a new shared testing framework,
* live code contradicts the one-reissue assumption,
* behavior preservation requires a cross-domain contract change.

The breakout must return a closed decision to this concept before the blocked AP continues.

---

## 10. Work Orders

One implementation WO per AP. Each WO is a chat artifact only, maximum 5 KiB, and contains: implementation role and no-commit fence; concept anchors; AP-local IST check; exact files in scope; two or three load-bearing constraints; scoped and full-suite acceptance; report-back format; ready-to-run git commands for Mirko.

| WO | Kind | Primary scope | Hard fences |
| --- | --- | --- | --- |
| `BL-097-WL-AP1` | Implementation | `tool_decode.py`, current poll code, decode/poll tests | No module movement; no retry changes |
| `BL-097-WL-AP2` | Implementation | Worker tests plus injectable call signatures | No production behavior change; no new dependency |
| `BL-097-WL-AP3` | Implementation | Projection module and projection tests | No HTTP/polling movement; no compatibility aliases |
| `BL-097-WL-AP4` | Implementation | Polling module, decision DTO, poll tests | No executor move; poller must not call executor |
| `BL-097-WL-AP5` | Implementation | Tool executor and executor tests | No catalog/governance/identity redesign |
| `BL-097-WL-AP6` | Implementation | LLM client, loop cleanup, remaining tests | `estimate_tokens` and think extraction stay in loop |
| `BL-097-WL-AP7` | Operator procedure | Live S5/S1/M² smoke | No code changes before smoke result |
| `BL-097-WL-AP8` | Findings | Only already-touched files | New design or >1 AP goes to backlog |
| `BL-097-WL-AP9` | Docs/Git | master, backlog, Fact Sheet, generated architecture | BL-097 collection remains open |

### Standard report-back

Each Executor report must contain: (1) live IST deviations from the concept; (2) files changed; (3) functions/classes moved, added, renamed, deleted; (4) dependency graph effect; (5) tests run with exact totals; (6) architecture-builder result; (7) remaining findings classified (caused by this AP / existing and small / existing BL owner / requires new BL); (8) confirmation that no commit was created; (9) ready-to-run `git add` and `git commit --no-verify` commands.

### Standard commit gate

Mirko commits only after: implementation review passed; scoped tests green; full suite green; collected test count satisfies §7; architecture report clean where applicable; no dead code or compatibility alias remains; AP report contains no unresolved conceptual deviation.
