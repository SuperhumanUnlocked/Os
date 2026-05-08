---
Header_Standard: "V1.4"
Title: "BL-05Y Concept — UI DTO Contract Normalization + Ops Endpoint Realignment + Discipline Hook"
DocType: "Spec"
DocSubType: "DevelopmentConcept"
System: "Gepetto"
Component: "Gepetto.Workspace.BL05Y"
FilePath: "workspace/BL-05Y_Concept.md"
Layer: "Spec"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Active"
Status: "Approved"
Version: "v1.0"
Date: "2026-05-08"
DocID: "bl05ycontractnormalization20260508a1b2c3d4e5f6"
Calls: []
DependsOn: []
Summary: >
  Normalize UI-stable HTTP endpoint DTO contracts in S1, S2 and M², relocate
  M²-housed ops endpoint adapter files to S1 (absorbing BL-057), and install
  a Pytest discipline hook to prevent DTO contract drift.
Visibility: "Visible"
Triangle: "RESOLVED 2026-05-08 (ChatGPT + Gemini Pass 1; ChatGPT + Gemini + DeepSeek Pass 2)"
---

# BL-05Y — UI DTO Contract Normalization + Ops Endpoint Realignment + Discipline Hook

**Concept Version:** v1.0 (Approved, persisted from v0.4 chat artifact 2026-05-08)
**BL-ID:** BL-05Y (absorbs BL-057)
**Type:** REF / OPS
**Estimated Size:** M+
**Triangle Required:** ✓ Completed 2026-05-08 (Pass 1 + Pass 2)
**Branch:** `feature/bl-05y-contract-normalization` (to be created at Lifecycle Step 5 execution)

---

## 1. Context

### 1.1 Trigger

BL-051 closure (2026-05-08) established three DTO packages:
- `Gepetto.EC.file_service.dtos.ui` (S1)
- `Gepetto.EC.router.dtos.ui` (S2)
- `Gepetto.M2.dtos.ui` (M², added by BL-061)

The workflow rule "every UI-consuming endpoint returns a DTO from `dtos.ui`" was articulated, but never enforced. BL-05Y was originally scoped (2026-05-01, during BL-051 Concept v0.4 Triangle) as a small Pre-commit / Pytest hook to enforce the rule.

### 1.2 IST analysis result (Sondierung 2026-05-08)

The hook-only framing was insufficient. IST revealed three distinct regime types across ~32 UI-relevant endpoints:

| Regime | Count | Description |
|---|---|---|
| Kategorie 1: clean | ~8 | DTO imported from `dtos.ui`, used as `response_model` or return annotation |
| Kategorie 2: partial | 4 | DTO is imported and used internally (`_client_to_dto().model_dump()`) but Endpoint signature has no `response_model` and returns hand-built `JSONResponse({...})` |
| Kategorie 3: divergent | 13–17 | DTO either lives in wrong package (`config/runtimes_schema.py`, `api/models.py`) or is not imported at all (M² mounted endpoints) |
| Out-of-scope | 13+ | MCP tool endpoints, health, streaming, multi-shape responses |

A pure hook installed on the current state would have two failure modes:
- **(a)** Treat Kategorie 2 as failure → forces unplanned migration of S1 ops endpoints.
- **(b)** Treat Kategorie 2 as pass → enshrines `_client_to_dto().model_dump()` as acceptable forever, defeating the purpose.

ChatGPT (Triangle pre-input 2026-05-08) ruled Kategorie 2 *not* a target state. The BL is therefore re-scoped from "install hook on existing state" to **"normalize the state, then install hook to protect normalized state."**

### 1.3 BL-057 absorption (Operator decision 2026-05-08)

After Sondierung surfaced that BL-05Y's AP-2 would touch the same two M²-housed files that BL-057 plans to physically relocate, the Operator chose **Option B — absorb BL-057 into BL-05Y**. Rationale:

- Both BLs target identical files: `Gepetto/M2/flow/http_endpoints_ops_pending.py` and `Gepetto/M2/identity/http_endpoints_ops_sessions.py`.
- Sequencing them separately would force a double-edit of the same code: first DTO-migrate in M² location (BL-05Y), then `git mv` to S1 location (BL-057). One walk, one test iteration, one smoke is strictly cheaper.
- BL-057's preliminary Operator preference was already (a) Verschieben — no decision conflict.
- BL-057 was Triangle-Review-relevant for its Cross-Domain-Boundary discussion; BL-05Y is already Triangle-bound, so no review-overhead increase.

**Architecture framing (per Triangle 2026-05-08, ChatGPT phrasing #7):** The relocation is an **S1-mounted HTTP ops surface for M²-backed state** — endpoint adapter files live in S1 for HTTP surface alignment, M²-owned state and behavior remain M²-owned, and no new domain logic moves to S1. This is an **accepted temporary exception** to Coding Invariant #4 (No Cross-Domain Shortcuts) for the duration of this BL; full Repository-Interface refactor is deliberately deferred.

**M²-backed state (explicit, per DeepSeek Pass 2):** The relocated S1-mounted endpoints will continue to access three M²-owned components:
- `confirmation_hub` (`ConfirmationHub`) — write-pending queue
- `session_manager` (`SessionManager`) — session lifecycle and storage
- `session_request_store` (`SQLiteSessionRequestStore`) — session request persistence

These three components stay M²-owned. The endpoints reach them via `request.app.state.access_service` — the same pattern that exists today, preserved across the relocation.

Consequence: BL-05Y now has a physical-relocation aspect in AP-2a, plus a Cross-Domain-Boundary acceptance. BL-057 is removed from BacklogMaster at BL-05Y closure.

### 1.4 Triangle Review Outcome

**Pass 1 (2026-05-08, on v0.2):** ChatGPT and Gemini reviewed in parallel. Both approved direction. ChatGPT pushed nine corrective points; Gemini concurred on architecture choices and contributed a pragmatic counter-proposal (generic `OpsListResponse[T]`, ultimately rejected). Resolutions integrated in v0.3.

**Pass 2 (2026-05-08, on v0.3):** ChatGPT, Gemini, and DeepSeek reviewed v0.3.
- **Gemini APPROVED** without further requirements.
- **ChatGPT** identified four blockers (header mismatch, Coding Invariants name confusion, Q6 documentation scope, stale stop criterion) plus three sharpenings.
- **DeepSeek** approved direction and contributed three optional refinements (M²-state explicit naming, circular-import check, hook scope clarification).

v0.4 integrated all ChatGPT Pass-2 blockers and DeepSeek's three refinements; v1.0 is the persisted form.

**Major resolutions integrated across v0.3 + v0.4:**
- BL-057 absorption confirmed by all reviewers.
- AP-2a/AP-2b separation confirmed by all (Gemini Pass 1: "mathematical proof of import graph isolation").
- Pytest hook over pre-commit framework confirmed.
- Allowlist as Python dict confirmed.
- `_client_to_dto().model_dump()` is not a defensible target state — confirmed.
- `HealthResponse` stays in `api/models.py`; health endpoints exempt as trivial operational probes.
- `ErrorResponse` migration deferred to BL-064 or future error-contract BL.
- `/resolve-preview` is UI-stable, in AP-3 with new `HeavyResolvePreviewResponse`.
- Cross-Domain-Read pattern: accepted temporary exception with explicit wording.
- Wrapper DTOs explicit (14 named) — generic rejected.
- Lifecycle order fixed: Triangle → Coding Invariants Check → Persist → Branch → APs.
- V1.4 Header corrected (DocType, Status, DocID, Calls, DependsOn populated).
- **v0.4: Coding Invariants Check rewritten using actual invariant names from `Coding_Invariants.md` v1.0** (ChatGPT Pass 2 #3).
- **v0.4: Q6 narrowed** — BL-05Y delivers test only, BL-053 documents the rule (ChatGPT Pass 2 #4).
- **v0.4: Stale Triangle stop criterion removed** (ChatGPT Pass 2 #5).
- **v0.4: AP-1 outputs sharpened** with explicit MUST-produce list (ChatGPT Pass 2 #7).
- **v0.4: Step 5 deltas listed concretely** (ChatGPT Pass 2 #8).
- **v0.4: M²-state components named explicitly** in §1.3 (DeepSeek A).
- **v0.4: Circular-import check** added as AP-2a gate (DeepSeek B).
- **v0.4: Hook ignores non-listed endpoints** stated explicitly in §3.4 (DeepSeek C).

**Operator final validation (2026-05-08, pre-Persist via ChatGPT-relayed confirmation):**
- Semantic Ownership PARTIAL: accepted, AP-2a verifies no domain logic moves to S1.
- Observable Encapsulation PARTIAL `NEEDS-EPOPTIS-CONTRACT`: accepted, observability via Hook-Failure + Tests + Wire-Smoke.
- No Cross-Domain Shortcuts PARTIAL: accepted as bounded temporary exception, no new Cross-Domain access, Repository-Interface refactor stays future BL.

See §12 for the full Triangle resolution log.

### 1.5 Justification Gate

| # | Check | Result |
|---|---|---|
| 1 | Simplifies architecture? | **YES**: collapses three response-type sources (`dtos/ui/`, `runtimes_schema.py`, `api/models.py`) into one canonical location per service. |
| 2 | Eliminates complexity, not relocates? | **YES**: removes the "where does this DTO live?" decision-point that today varies per file. |
| 3 | Unblocks downstream WP? | Partially: BL-064 (Chat/Execute Response Contract) will depend on a stable S2 DTO baseline. |
| 4 | Fixes demonstrated problem? | **YES**: 13–17 endpoints divergent from documented architecture (Process Doc v2.0 §S-1 finding). |
| 5 | Resolves Target Architecture mismatch? | **YES**: `Target_Architecture.md` v1.3 §"UI Wire Contracts" implies single source per service; today three sources coexist. |

**Gate verdict:** Strong PASS on #1, #2, #4, #5.

---

## 2. Scope

### 2.1 In Scope

**Migration:**
- M² → S1 **physical relocation** (absorbed from BL-057):
  - MOVE `Gepetto/M2/flow/http_endpoints_ops_pending.py` → `Gepetto/EC/file_service/adapters/http_endpoints_ops_pending.py`
  - MOVE `Gepetto/M2/identity/http_endpoints_ops_sessions.py` → `Gepetto/EC/file_service/adapters/http_endpoints_ops_sessions.py`
  - UPDATE `Gepetto/EC/file_service/adapters/http_adapter.py` — Import-Pfade angepasst, Router-Mounting-Struktur bleibt gleich
  - UPDATE Cross-Domain-Imports — endpoints continue to use `request.app.state.access_service` (S1) and `confirmation_hub` / `session_manager` (M²-owned but accessed through S1's app state). This BL does NOT relocate `ConfirmationHub` or `SessionManager` — they stay M²-owned. Cross-Domain-Read pattern is an **accepted temporary exception** (see §1.3).
  - Tests in `Gepetto/M2/flow/tests/` and `Gepetto/M2/identity/tests/` move to `Gepetto/EC/file_service/tests/` (Triangle-resolved Q9: tests travel with code).
- M² endpoints (now physically S1) get DTO migration in AP-2b:
  - `http_endpoints_ops_pending.py` (4 endpoints): import + use `PendingRequestDTO` and explicit wrapper DTOs from `Gepetto.EC.file_service.dtos.ui.sessions`.
  - `http_endpoints_ops_sessions.py` (5 endpoints): import + use `ActiveSessionDTO` and explicit wrapper DTOs.
- S1 `adapters/http_endpoints_ops_clients.py` (4 endpoints): introduce explicit response wrappers, declare `response_model`, drop `_client_to_dto().model_dump()` pattern.
- S2 `config/runtimes_schema.py` → `dtos/ui/runtime.py`: relocate response classes (`HeavyProfilesResponse`, `HeavyLoadResponse`, `HeavyStopResponse`, `HeavyStatusResponse`, `OllamaModelsResponse`); keep config classes (`SparkConfig`, `ProfileConfig`, etc.) in `runtimes_schema.py`.
- S2 `api/models.py` → `dtos/ui/runtime.py`: relocate `ModelsResponse`, `EngineInfo`. **`HealthResponse` stays in `api/models.py`** (Triangle-resolved: health is out-of-scope; `api/models.py` survives as long as `HealthResponse` and any error envelopes live there).
- S2 `api/heavy.py:/resolve-preview`: add `response_model=HeavyResolvePreviewResponse` (new DTO in `dtos/ui/runtime.py`). UI-stable, included per Triangle resolution.
- S2 `api/ollama.py` `/start`, `/stop`, `/status`: add `response_model` declarations using either existing or new DTOs.

**Hook:**
- New Pytest test file `Gepetto/tests/test_dto_discipline.py` (cross-service location).
- Allowlist of UI-stable endpoints with file path + decorator pattern.
- Test enforces: every endpoint in allowlist has either `response_model=X` in decorator OR return annotation `-> X`, where `X` resolves via imports to `Gepetto.{EC.file_service|EC.router|M2}.dtos.ui.*`.
- Failure message names the offending file:line and the missing requirement.

### 2.2 Out of Scope

- **MCP tool endpoints** in `http_endpoints_fileops.py` (11 endpoints). These are tool-protocol responses, not UI contracts.
- **`/health` endpoints** (S1, S2, M²). `HealthResponse` stays in `api/models.py`; health endpoints are explicitly exempt from BL-05Y because they are trivial operational probes, not part of the normalized UI DTO contract set.
- **`ErrorResponse` migration** (Triangle-resolved Q4): deferred to BL-064 or a dedicated error-contract cleanup BL. BL-05Y normalizes success response contracts only. Error-envelope discipline is a separate architectural concern with its own tradeoffs (FastAPI `responses={...}` parameter is not AST-checkable in the same way).
- **`/execute` (M²)** — multi-shape response, owned by BL-064.
- **`/chat` (S2 `routes.py`, `heavy.py`, `ollama.py`)** — chat/execute response contract, owned by BL-064.
- **Streaming endpoints** if any (none currently identified, but the hook should fail gracefully).
- **Pre-commit framework integration.** The Pytest path is sufficient for solo-operator workflow; pre-commit was an earlier option, now declined and Triangle-confirmed.
- **DTO field-level migration.** This BL relocates and references, but does not redesign.
- **Repository-Interface refactor for Cross-Domain access.** The S1-mounted endpoints that read M²-backed state (`confirmation_hub`, `session_manager`) keep the existing `request.app.state.access_service` access pattern. Repository-Interface introduction is a separate architectural BL, deliberately deferred.

### 2.3 Explicit Non-Goals

- No change to wire-format responses. UI consumers must see byte-identical JSON before and after the migration. This is verified by smoke at AP-3 closure.
- No change to wire-API paths. `/ops/pending/*` and `/ops/sessions/*` URLs stay identical despite physical file relocation (BL-057-absorbed scope: file move only, not route change).
- No relocation of `ConfirmationHub` or `SessionManager` — both stay M²-owned. Only the endpoint files move.
- No change to S1's logical ownership of session/pending DTOs. With BL-057 absorbed, the previously divergent state (DTOs in S1, endpoints in M²) is now resolved; physical and logical location align.
- No DTO field-level migration. This BL relocates and references, but does not redesign.
- No Authz-Logic changes in the relocated endpoints — that was BL-051 AP-5 scope, completed.

---

## 3. Design

### 3.1 Endpoint Classification (final)

Three classes, with file-level allowlist:

| Class | Required at end of BL-05Y | Enforced by hook? |
|---|---|---|
| **A: UI-stable, hard-protected** | `response_model` from `dtos.ui` OR return annotation from `dtos.ui` | YES |
| **B: UI-stable, exempt** | health endpoints | NO (in allowlist as exempt) |
| **C: out-of-scope** | MCP, streaming, multi-shape, chat/execute | NOT in allowlist at all |

The allowlist is a **single Python dict** in the test file:

```python
UI_STABLE_ENDPOINTS = {
    # path → (file, function_name, exempt_reason_or_None)
    "GET /ops/clients": ("Gepetto/EC/file_service/adapters/http_endpoints_ops_clients.py",
                         "get_client_settings", None),
    "PUT /ops/clients/{slot_id}": (..., None),
    # ...
    "GET /health": ("Gepetto/EC/file_service/adapters/http_adapter.py",
                    "health_check", "exempt: trivial health response"),
    # ...
}
```

Endpoints not in the dict are silently ignored by the hook. This is the deliberate trade-off: the hook protects what is explicitly named, never speculates.

### 3.2 New DTOs introduced by AP-2b

**Triangle-resolved (2026-05-08):** explicit per-endpoint wrapper DTOs, **NOT** generic `OpsListResponse[T]`. Reasoning:
- OpenAPI schema gets named, stable schemas (e.g. `PendingListResponse`) — generic types produce either auto-generated names (`OpsListResponse_PendingRequestDTO_`) or a single abstract `OpsListResponse` that loses information.
- DTO-Discipline-Hook failure messages reference distinct DTO names — easier to grep and act on.
- Boilerplate is a feature here: explicit names match BL-05Y's central thesis (typed and discoverable beats clever conventions).

For S1 ops endpoints, four wrapper DTOs:

```python
# Gepetto/EC/file_service/dtos/ui/governance.py (extend existing file)

class GovernanceClientListResponse(BaseModel):
    status: Literal["success"]
    clients: list[GovernanceClientDTO]

class GovernanceClientUpdateResponse(BaseModel):
    status: Literal["success"]
    client: GovernanceClientDTO

class WorkspaceRootChangeResponse(BaseModel):
    status: Literal["success"]
    invalidated_session_ids: list[str]
    rejected_pending_request_ids: list[str]
    no_op: bool

class WorkspaceRootChangePreviewResponse(BaseModel):
    status: Literal["success"]
    affected_session_ids: list[str]
    pending_session_request_invalidations: list[str]
    pending_write_request_rejects: list[str]
    no_op: bool
```

For relocated M² ops endpoints (now physically S1), nine explicit wrapper DTOs in `Gepetto/EC/file_service/dtos/ui/sessions.py`:

```python
# Gepetto/EC/file_service/dtos/ui/sessions.py (extend existing file)

# /ops/pending/* (4 endpoints)
class PendingListResponse(BaseModel):
    status: Literal["success"]
    pending_requests: list[PendingRequestDTO]

class PendingDetailResponse(BaseModel):
    status: Literal["success"]
    request: PendingRequestDTO

class PendingApproveResponse(BaseModel):
    status: Literal["success"]
    request_id: str
    executed: bool
    # ... fields finalized in AP-1

class PendingRejectResponse(BaseModel):
    status: Literal["success"]
    request_id: str
    rejected: bool
    # ... fields finalized in AP-1

# /ops/sessions/* (5 endpoints)
class SessionsListResponse(BaseModel):
    status: Literal["success"]
    sessions: list[ActiveSessionDTO]

class SessionRevokeResponse(BaseModel):
    status: Literal["success"]
    revoked_session_ids: list[str]

class SessionRequestsListResponse(BaseModel):
    status: Literal["success"]
    requests: list[PendingRequestDTO]  # session-scope subset

class SessionRequestApproveResponse(BaseModel):
    status: Literal["success"]
    session_id: str
    # ... fields finalized in AP-1

class SessionRequestDenyResponse(BaseModel):
    status: Literal["success"]
    request_id: str
    # ... fields finalized in AP-1
```

For S2 `/api/heavy/resolve-preview` (Triangle-resolved Q2), one new DTO in `Gepetto/EC/router/dtos/ui/runtime.py`:

```python
class HeavyResolvePreviewResponse(BaseModel):
    status: Literal["success"]
    profile_id: str
    resolved_overrides: dict[str, Any]
    # ... fields finalized in AP-1 from current /resolve-preview implementation
```

**Total new DTOs:** 4 (S1 ops) + 9 (M² ops relocated) + 1 (resolve-preview) = **14 explicit wrapper DTOs**. Field-level finalization happens in AP-1 from current endpoint implementation; this concept fixes shape and naming.

### 3.3 S2 DTO relocation map (AP-3)

Source files in S2 today:
- `Gepetto/EC/router/config/runtimes_schema.py` (mixed: configs + responses)
- `Gepetto/EC/router/api/models.py` (responses only)

Target file:
- `Gepetto/EC/router/dtos/ui/runtime.py` (extend) or new file `Gepetto/EC/router/dtos/ui/responses.py` if size warrants.

Relocations (response classes only; config classes stay):

| From | Class | To |
|---|---|---|
| `runtimes_schema.py` | `HeavyStatusResponse` | `dtos/ui/runtime.py` |
| `runtimes_schema.py` | `HeavyProfileResponse` | `dtos/ui/runtime.py` |
| `runtimes_schema.py` | `HeavyProfilesResponse` | `dtos/ui/runtime.py` |
| `runtimes_schema.py` | `HeavyLoadResponse` | `dtos/ui/runtime.py` |
| `runtimes_schema.py` | `HeavyStopResponse` | `dtos/ui/runtime.py` |
| `runtimes_schema.py` | `HeavyChatResponse` | **DEFER to BL-064** |
| `runtimes_schema.py` | `HeavyChatRequest` | **DEFER to BL-064** |
| `runtimes_schema.py` | `HeavyLoadRequest` | DTO-Request, **stays** in runtimes_schema (Triangle-resolved Q3) |
| `runtimes_schema.py` | `OllamaModelsResponse` | `dtos/ui/runtime.py` |
| `runtimes_schema.py` | `OllamaChatResponse` | **DEFER to BL-064** |
| `api/models.py` | `ModelsResponse` | `dtos/ui/runtime.py` |
| `api/models.py` | `EngineInfo` | `dtos/ui/runtime.py` |
| `api/models.py` | `HealthResponse` | **STAYS** in `api/models.py` — health endpoints are trivial operational probes, exempt from the normalized UI DTO contract set |
| `api/models.py` | `ChatResponse`, `ChatRequest` | **DEFER to BL-064** |
| `api/models.py` | `ErrorResponse` | **DEFER to BL-064 or future error-contract BL** (Triangle-resolved Q4: error-envelope discipline is separate concern, not AST-checkable in same way as `response_model`) |
| (NEW) | `HeavyResolvePreviewResponse` | `dtos/ui/runtime.py` (Triangle-resolved Q2: `/resolve-preview` is UI-stable) |

After AP-3, the imports in `api/heavy.py`, `api/ollama.py`, `api/routes.py` switch from local relative paths to `..dtos.ui.runtime`. **`api/models.py` survives** because it still hosts `HealthResponse`, `ErrorResponse`, `ChatResponse`/`ChatRequest` (last three deferred to BL-064).

### 3.4 Hook design (AP-4)

**Form:** Pytest test, file `Gepetto/tests/test_dto_discipline.py` (or a per-service location if preferred — Open Question Q5).

**Approach:** AST-based.

```python
import ast
from pathlib import Path

UI_STABLE_ENDPOINTS = {...}  # see 3.1
ALLOWED_DTO_PREFIXES = (
    "Gepetto.EC.file_service.dtos.ui",
    "Gepetto.EC.router.dtos.ui",
    "Gepetto.M2.dtos.ui",
)

def test_ui_endpoints_use_canonical_dtos():
    failures = []
    for endpoint, (file_path, func_name, exempt) in UI_STABLE_ENDPOINTS.items():
        if exempt:
            continue
        tree = ast.parse(Path(file_path).read_text())
        # locate function `func_name`, check decorator response_model OR returns annotation
        # resolve the symbol via module imports
        # if symbol's module path doesn't start with any ALLOWED_DTO_PREFIXES → fail
        ...
    assert not failures, "\n".join(failures)
```

The Endpoint allowlist is a **single source of truth** that doubles as architecture documentation. New endpoints need to be added explicitly — that adds a small friction at endpoint-creation time, which is the point.

**Hook scope (per DeepSeek Pass 2 C):** The hook checks **only** endpoints listed in `UI_STABLE_ENDPOINTS`. Unknown HTTP method+path combinations encountered while walking endpoint files are **ignored, not flagged**. This is by design — the hook is an opt-in protection contract, not a global policer. New endpoints get protection only when explicitly added to the dict. This avoids false positives from chat/streaming/multi-shape endpoints (e.g. `Union[SuccessDTO, ErrorDTO]` returns) that legitimately fall outside the BL-05Y normalization scope.

**Test count:** 1 single test (deterministic, single assertion). Failure message lists all violators with file:line and the missing requirement.

### 3.5 Why not pre-commit framework

- Solo-operator: every additional tool layer is a maintenance burden.
- Pytest is already mandatory before commit per `master.md` §2 "Definition of Done."
- Pre-commit framework adds an installation step on every fresh clone and does not cover the case "I ran pytest, fixed everything, then forgot to install pre-commit."
- A failing Pytest is functionally equivalent in this workflow.

---

## 4. Risk Axis Mapping

| Axis | Concern | Mitigation |
|---|---|---|
| **K** (Konsistenz) | Wire-format change in any of the migrated endpoints would break UI silently | Smoke at AP-2a closure (sanity), AP-2b closure (S1 ops + relocated M² files) and AP-3 closure (S2): UI loads, all panels populate correctly. Pre-/post-byte-comparison via curl on a sample of endpoints. |
| **K** | Physical file relocation introduces import-cycle exposure | AP-2a (file MOVE only, no DTO changes) committed and tested separately from AP-2b (DTO migration). **Explicit circular-import check is a mandatory AP-2a gate** (per DeepSeek Pass 2 B): pytest collection succeeds, import-graph audit confirms no new circular dependencies. If imports break, rollback granularity is one sub-AP. |
| **K** | DTO field renames sneak in during relocation | AP-1 produces a strict relocation map; AP-2/AP-3 must NOT add or rename fields. Diff-review per commit. |
| **K** | Cross-Domain-Read pattern (S1 endpoints reading `confirmation_hub`/`session_manager`/`session_request_store` from M²) is preserved but suboptimal | Documented as accepted temporary exception (§1.3, §11 Invariant #4). Repository-Interface refactor deferred to future BL. |
| **K** | M²-located tests fail after relocation because they expect M²-specific app state | **Low probability.** Tests move with code (Triangle-resolved Q9). If a test fails post-relocation due to M²-app-state assumption that S1 doesn't satisfy, this counts as AP-2a failure. Possible corrections: adapt test mocking, or leave specific tests in M² with updated import paths. AP-1 verifies test inventory and identifies any such cases proactively. |
| **M** (sich änderndes Modell) | New endpoints added later won't be caught by hook unless explicitly added to allowlist | This is the hook's design (opt-in protection). Documented in commit message of AP-4. BL-053 picks up Coding_Invariants.md documentation. |
| **R** (Reversibility) | If a relocation breaks an unexpected import, rollback is per-AP commit | AP-2a, AP-2b, and AP-3 are separate commits; rollback granularity is one logical step at a time. |
| **C** (Convention vs. Code) | Today's "convention only" state remains in any endpoint not in allowlist | Acceptable: hook is opt-in by design. Future BLs that touch endpoints add them to the allowlist. |

---

## 5. Affected Files

### Lifecycle Step 4 (Triangle Review) — completed 2026-05-08
- Concept v0.2 reviewed by ChatGPT and Gemini (Pass 1)
- Concept v0.3 reviewed by ChatGPT, Gemini, DeepSeek (Pass 2)
- 9 + 4 + 3 + 3 corrective points integrated → v0.4 → v1.0 (persisted)

### Lifecycle Step 4b (Coding Invariants Check) — see §11

### Lifecycle Step 5 (Persist + Branch Setup)
- `workspace/BL-05Y_Concept.md` (this file, persisted as v1.0)
- `workspace/master.md` — update §6 Active WP, Strategic Sequence
- `workspace/BacklogMaster.md` — BL-05Y Detail Card → v1.0/READY/M+/Triangle-resolved; remove BL-057 Detail Card (absorbed)
- Branch `feature/bl-05y-contract-normalization` opened

### AP-1 — Mechanical Endpoint Inventory Verification (no code changes)

**MUST produce** (per ChatGPT Pass 2 #7):
- **Final allowlist table:** per endpoint — endpoint path, file, function name, classification (A: hard-protected / B: exempt / C: out-of-scope), expected DTO name.
- **Current JSON shape per endpoint:** byte-level capture via `curl -s ... | jq` of every Class-A endpoint's response, archived as smoke baseline.
- **Target DTO name per endpoint:** explicit mapping for every Class-A endpoint to its post-AP-2b/AP-3 DTO.
- **Explicit "no field rename" assertion:** for every relocated DTO, confirm the field set matches current implementation. If a rename is unavoidable, flag it as scope-creep and pause for Operator decision.
- **Test inventory for relocation:** list of test files associated with `http_endpoints_ops_pending.py` and `http_endpoints_ops_sessions.py`, with relocation/refactor decision per file.
- **Sub-AP split decisions** for AP-2b and AP-3 if scope warrants.

Output: AP-1 verification document committed to `workspace/BL-05Y_AP-1_Verification.md`.

### AP-2a — Physical relocation of M² ops endpoint files (BL-057-absorbed)
- MOVE `Gepetto/M2/flow/http_endpoints_ops_pending.py` → `Gepetto/EC/file_service/adapters/http_endpoints_ops_pending.py`
- MOVE `Gepetto/M2/identity/http_endpoints_ops_sessions.py` → `Gepetto/EC/file_service/adapters/http_endpoints_ops_sessions.py`
- MOVE associated test files to `Gepetto/EC/file_service/tests/` (Triangle-resolved Q9)
- EDIT `Gepetto/EC/file_service/adapters/http_adapter.py` — Import-Pfade angepasst
- EDIT M² service wiring if needed — `request.app.state` references stay; only Python module paths change
- **No DTO changes in this AP.** AP-2a is pure file move + import fix. Verifies imports, tests stay green, sanity smoke optional.
- **Mandatory gate (per DeepSeek Pass 2 B):** explicit circular-import check. Pytest collection succeeds. Import-graph audit confirms no new circular dependencies introduced by S1 ↔ M² re-arrangement.

### AP-2b — S1 ops + relocated M² endpoints DTO migration
- `Gepetto/EC/file_service/dtos/ui/governance.py` — extend with 4 explicit wrapper DTOs (for `http_endpoints_ops_clients.py`)
- `Gepetto/EC/file_service/dtos/ui/sessions.py` — extend with 9 explicit wrapper DTOs for the now-relocated `http_endpoints_ops_pending.py` and `http_endpoints_ops_sessions.py`
- `Gepetto/EC/file_service/adapters/http_endpoints_ops_clients.py` — add `response_model`, drop `JSONResponse({...})` in favor of returning the DTO instance
- `Gepetto/EC/file_service/adapters/http_endpoints_ops_pending.py` (relocated) — same pattern
- `Gepetto/EC/file_service/adapters/http_endpoints_ops_sessions.py` (relocated) — same pattern
- Tests — verify wire compatibility, no regression. Add field/type tests for new wrapper DTOs (parallel to BL-061's `test_dtos_ui_profiles.py`).

### AP-3 — S2 DTO relocation
- `Gepetto/EC/router/config/runtimes_schema.py` — remove relocated response classes (5), keep configs and Request classes (Triangle-resolved Q3)
- `Gepetto/EC/router/api/models.py` — remove `ModelsResponse`, `EngineInfo`; **keep `HealthResponse`, `ErrorResponse`, `ChatResponse`/`ChatRequest`** (latter three deferred to BL-064)
- `Gepetto/EC/router/dtos/ui/runtime.py` (or new `responses.py`) — receive 5 relocated Heavy/Ollama responses + 2 relocated `models.py` classes + 1 new `HeavyResolvePreviewResponse`
- `Gepetto/EC/router/api/heavy.py` — update imports, add `response_model=HeavyResolvePreviewResponse` to `/resolve-preview`
- `Gepetto/EC/router/api/ollama.py` — update imports + add `response_model` to `/start`, `/stop`, `/status` (new DTOs may be needed; AP-1 verifies)
- `Gepetto/EC/router/api/routes.py` — update imports for `ModelsResponse`, `EngineInfo`
- Tests in `Gepetto/EC/router/tests/` — verify

### AP-4 — Hook
- `Gepetto/tests/test_dto_discipline.py` — new file, ~80–120 LOC
- `Gepetto/tests/__init__.py` — new if missing
- (Possibly) `Gepetto/tests/conftest.py` — new if path setup needed

---

## 6. Implementation Order (Lifecycle + AP Schnitt)

This BL follows the master.md §2 lifecycle strictly. Triangle-Review (Step 4) → Coding Invariants Check (Step 4b) → Persist + Branch (Step 5) → Implementation APs (Step 6).

| Lifecycle / AP | Title | Output | Commit/Test gate |
|---|---|---|---|
| **Step 4** | Triangle Review | ChatGPT + Gemini reviewed v0.2 → v0.3; ChatGPT + Gemini + DeepSeek reviewed v0.3 → v0.4 | (chat-only) |
| **Step 4b** | Coding Invariants Check | §11 filled, Operator-validated 2026-05-08 | (chat-only) |
| **Step 5** | Persist + Branch | Concept v1.0 → `workspace/BL-05Y_Concept.md`; master.md + BacklogMaster updated; branch opened. **Concrete deltas:** (i) BacklogMaster: BL-05Y title → "UI DTO Contract Normalization + Ops Endpoint Realignment + Discipline Hook", Size `S`→`M+`, Type `OPS`→`REF/OPS`, Maturity `IDEA`→`READY`, Detail Card replaced with v1.0 content. (ii) BacklogMaster: BL-057 removed (absorbed). (iii) BacklogMaster: Strategic Sequence A1 stays BL-05Y, BL-057 removed from Cluster I table. (iv) master.md §6: Active WP set to BL-05Y, Strategic Sequence updated, Last Completed unchanged. | docs commit on `master`: `docs(bl-05y): persist v1.0 concept after Triangle, sync master+backlog (absorbs BL-057)` |
| **AP-1** | Mechanical Endpoint Inventory Verification | Final allowlist verified against codebase; wrapper-DTO field shapes verified; sub-AP splits decided | docs commit on branch: `docs(bl-05y): AP-1 endpoint inventory verification` |
| **AP-2a** | Physical relocation of M² ops endpoint files (BL-057-absorbed) | Two `git mv` operations + import path updates + test relocation; pytest 1604 grün, no behavior change | code commit `refactor(bl-05y): AP-2a — relocate ops endpoint files M² → S1 (absorbs BL-057)`, tag `bl-05y-pre-AP-2b` |
| **AP-2b** | S1 Ops + relocated M² Wrapper DTOs | 13 explicit wrapper DTOs, endpoint signatures updated, 1604 → 1604+N tests still grün | code commit `feat(bl-05y): AP-2b — DTO migration for S1 ops endpoints`, tag `bl-05y-pre-AP-3` |
| **AP-3** | S2 UI Endpoint DTO Cleanup | runtimes_schema split (5 responses out, configs+requests stay), api/models.py partial drain (2 out, 4 stay), imports updated, `/resolve-preview` gets `response_model`, ollama daemon control endpoints get `response_model` | code commit `refactor(bl-05y): AP-3 — S2 DTO relocation`, tag `bl-05y-pre-AP-4` |
| **AP-4** | DTO Discipline Pytest Hook | new test, 1604+N → 1605+N tests, fail-case probe verified | code commit `test(bl-05y): AP-4 — DTO discipline hook` |
| **AP-5** | Closure | Update master.md §6 (Last Completed), remove BL-05Y AND BL-057 from BacklogMaster.md, merge to master with `--no-ff`, tag `v1.55.1` (or appropriate) | docs commit, merge, tag |

**Token-Safety:** APs 2b and 3 may further split if AP-1 verification indicates >30 LOC change in one go. Specifically:
- AP-2a is bounded — file move + import fix is mechanical, low-LOC.
- AP-2b may split into AP-2b-i (S1 ops_clients) and AP-2b-ii (relocated pending+sessions) if wrapper DTO design balloons.
- AP-3 may split into AP-3a (`runtimes_schema` split + `/resolve-preview`) and AP-3b (`api/models.py` partial drain + ollama daemon `response_model`s).

Decision deferred to AP-1.

---

## 7. Testing Checklist

| Gate | Test | At |
|---|---|---|
| AP-2a | Pytest 1604 grün after `git mv` + import fix; no DTO/behavior change | AP-2a closure |
| AP-2a | **Sanity smoke:** Service starts, `/ops/clients`, `/ops/pending`, `/ops/sessions/list` reachable on same wire paths | AP-2a closure |
| AP-2b | Pytest 1604 grün; new wrapper DTOs covered by field/type tests parallel to BL-061's `test_dtos_ui_profiles.py` | AP-2b closure |
| AP-2b | **Live smoke:** UI loads, governance panel renders all 7 slots, pending request panel populates, session approval works | AP-2b closure |
| AP-2b | Wire-format pre-/post-comparison via `curl -s ... \| jq` for `GET /ops/clients`, `GET /ops/pending`, `GET /ops/sessions/list` | AP-2b closure |
| AP-3 | Pytest 1604+N grün; relocated DTOs unchanged in field/type | AP-3 closure |
| AP-3 | **Live smoke:** Heavy panel loads profiles, Heavy load/stop work, Ollama models list renders | AP-3 closure |
| AP-3 | Wire-format pre-/post-comparison for `GET /api/heavy/profiles`, `GET /api/heavy/status`, `GET /api/ollama/models`, `GET /api/models` | AP-3 closure |
| AP-4 | New `test_dto_discipline` passes | AP-4 closure |
| AP-4 | **Fail-case probe:** temporarily change one allowlisted endpoint's return to `dict`, verify test fails with informative message, revert | AP-4 closure |
| AP-5 | Full suite 1604+N+1 grün on master | merge time |

---

## 8. Open Questions — Triangle Resolutions (2026-05-08)

All Q's resolved by Triangle Review (ChatGPT + Gemini Pass 1; ChatGPT + Gemini + DeepSeek Pass 2, 2026-05-08) plus Operator decisions integrated.

| Q | Question | Status | Resolution |
|---|---|---|---|
| Q1 | M² mounted endpoints use S1's DTOs (cross-service import) or get their own M² DTOs? | RESOLVED 2026-05-08 | BL-057 absorbed (Operator Option B). Endpoints physically move to S1 in AP-2a, then use S1's DTOs natively in AP-2b. No cross-service import question remains. |
| Q2 | Is `/api/heavy/resolve-preview` a UI-stable endpoint or BL-064 territory? | RESOLVED 2026-05-08 | UI-stable. Add to AP-3 with new `HeavyResolvePreviewResponse` DTO in `dtos/ui/runtime.py`. (ChatGPT + Gemini concur.) |
| Q3 | Should DTO-Requests (`HeavyLoadRequest`, `HeavyChatRequest`) move into `dtos/ui/`? | RESOLVED 2026-05-08 | NO. Requests are not in the "discipline" target. Stay in `runtimes_schema.py`. (Both reviewers: keep out of scope, Requests are different risk profile.) |
| Q4 | Where does `ErrorResponse` live after migration? | RESOLVED 2026-05-08 | **DEFER** to BL-064 or future error-contract BL. ErrorResponse stays in `api/models.py` for now. Reasoning: error-envelope discipline is separate concern; FastAPI `responses={...}` is not AST-checkable in the same way; mixing into BL-05Y would create a design trap. (ChatGPT #5 prevailed.) |
| Q5 | Hook test file location: cross-service or per-service? | RESOLVED 2026-05-08 | Cross-service: `Gepetto/tests/test_dto_discipline.py`. Single source of truth, single allowlist. (Both reviewers concur.) |
| Q6 | Should `Coding_Invariants.md` get a new rule reflecting BL-05Y's allowlist contract? | RESOLVED 2026-05-08 (revised v0.4) | **NARROWED scope:** BL-05Y delivers the test file only — `Gepetto/tests/test_dto_discipline.py` with header comment documenting the rule it enforces. **`Coding_Invariants.md` is NOT modified by BL-05Y.** Documentation update is BL-053's job (Documentation Refresh Sweep). This separates code discipline (BL-05Y) from process documentation maintenance (BL-053) cleanly. The rule is observable in the test file itself; BL-053 promotes it to a sub-rule of either Invariant #1 (Interface First) or #8 (Deterministic Contracts), not as an 11th invariant. |
| Q7 | Rollback plan if AP-3 wire-format diverges in smoke? | RESOLVED 2026-05-08 | Revert AP-3 commit; the relocation is mechanical and has a clean revert. Hook (AP-4) is independent. |
| Q8 | Cross-Domain-Read pattern — keep or refactor to Repository-Interface? | RESOLVED 2026-05-08 | **KEEP existing pattern** as **accepted temporary exception** to Coding Invariant #4. Rename to "S1-mounted HTTP ops surface for M²-backed state". Repository-Interface refactor is a separate architectural BL, deferred. (ChatGPT #7 wording adopted.) |
| Q9 | Test files for relocated endpoints — move or stay with updated imports? | RESOLVED 2026-05-08 | MOVE to `Gepetto/EC/file_service/tests/`. Tests travel with code (Gemini explicit). Decision finalized in AP-1 with concrete file list. |
| Q10 | Wrapper DTOs: explicit per-endpoint vs. generic `OpsListResponse[T]`? | RESOLVED 2026-05-08 | **EXPLICIT per-endpoint wrappers** (14 total). ChatGPT's reasoning prevailed over Gemini's pragmatic generic suggestion: stable OpenAPI schemas, hook failure-message readability, grepability. Boilerplate is a feature in this BL — typed and discoverable beats clever conventions. |

---

## 9. Dependencies

- **BL-051 fully merged** ✓ (2026-05-08, tag `v1.55.0`)
- **BL-061 closed** ✓ (2026-05-08; M² DTO package exists)
- **BL-057 absorbed** ✓ (2026-05-08, Operator decision Option B; will be removed from BacklogMaster at BL-05Y closure)
- **No upstream BL blocking**

This BL **does not** depend on but is loosely coupled to:
- **BL-064** (Chat/Execute Response Contract) — chat-related endpoints are explicitly deferred to BL-064 in Out-of-Scope. The `normalize_s2_response` helper is touched by BL-064; AP-3 of BL-05Y must coordinate timing if BL-064 starts in parallel.
- **BL-053** (Documentation Refresh Sweep) — adds entries to BL-053's Catch-Up list: relocated endpoint paths in FACT_SHEETs, S2 DTO relocations in S2 FACT_SHEETs, Coding_Invariants.md update (Q6) coordinates here
- **BL-036** (Multi-device setup) — will extend `ClientRuntimeStatusDTO` and other DTOs in `Gepetto/EC/router/dtos/ui/runtime.py`. BL-05Y prepares cleaner targets for BL-036.

---

## 10. Fallback / Stop Criteria

- **AP-1 outcome that re-scopes:** if the final allowlist (post-Triangle) reveals >30 endpoints requiring migration, the BL splits at AP-2/AP-3 boundary and AP-4 ships against partial state with clear documented allowlist gaps.
- **AP-2a import-cycle exposed during file relocation:** halt; investigate. The file move assumes M² and S1 module graphs do not have circular dependencies that the relocation would expose. If AP-2a's circular-import check (DeepSeek B gate) fails, escalate. Possible outcomes are (a) restructure imports, (b) revert the file move and refactor cross-domain access first, (c) defer entire BL until circular dependency is resolved. Decision in Operator + ChatGPT consultation.
- **AP-2a ownership contradiction:** if the relocation surfaces semantic ownership conflicts not visible during concept review (e.g., M² endpoint code that genuinely cannot work without M²-app-context), halt and reconsider the BL-057 absorption boundary.
- **AP-2b wire-format break in smoke:** halt; investigate; either fix DTO field naming to match wire or revert and rethink wrapper structure.
- **AP-3 import-cycle exposed during DTO relocation:** halt; the runtimes_schema split assumes no cyclic imports; if found, restructure may need an additional sub-package.

---

## 11. Coding Invariants Check (Lifecycle Step 4b)

Performed against `workspace/Coding_Invariants.md` v1.0 (the actual ten-invariant set, verified 2026-05-08 after ChatGPT Pass-2 #3 flagged that v0.3 used invented invariant names).

Verdicts are **concept-level** — based on the architectural decisions in this Concept, not yet against implemented code. Each verdict will be **re-validated at AP closure** during Step 6 implementation.

| # | Invariant | Verdict | Reasoning |
|---|---|---|---|
| 1 | **Interface First** | **PASS** | DTO response models are the explicit external runtime contract. After AP-2b/AP-3, every UI-stable endpoint declares its contract via `response_model` (FastAPI's interface mechanism) sourced from `dtos/ui/` packages. Hook (AP-4) enforces ongoing compliance. The 14 explicit wrapper DTOs are the named interfaces consumers reference. No internal class shapes from another module appear in consumer code. |
| 2 | **Semantic Ownership** | **PARTIAL — Accepted Adapter Exception** | Endpoint adapter files relocate from M² to S1 (BL-057-absorbed). However, M²-backed state — `confirmation_hub` (ConfirmationHub), `session_manager` (SessionManager), `session_request_store` (SQLiteSessionRequestStore) — remains M²-owned. The S1-mounted endpoints reach this state via `request.app.state.access_service`. This is an explicit, bounded adapter-layer exception; semantic ownership of the *state* is unchanged. AP-2a closure validates that no domain logic moves with the files. **Operator-accepted 2026-05-08.** |
| 3 | **Observable Encapsulation** | **PARTIAL — `NEEDS-EPOPTIS-CONTRACT`** | The DTO Discipline Hook (AP-4) is observable via its assertion message and the explicit allowlist as documentation. However, no Epoptis-style audit-event emission is added — neither the relocated endpoints nor the hook publish structured observability events. Tagging this as `NEEDS-EPOPTIS-CONTRACT` is accurate per the invariant's forward-looking provision. Resolves when the Epoptis contract specifies the event schema. **Operator-accepted 2026-05-08.** |
| 4 | **No Cross-Domain Shortcuts** | **PARTIAL — Accepted Temporary Exception** | The relocated S1-mounted endpoints continue to access M²-owned state via `request.app.state`. This is an **accepted temporary exception** explicitly documented in §1.3 as "S1-mounted HTTP ops surface for M²-backed state". A Repository-Interface refactor (clean read/action methods, no direct hub access) is deliberately deferred to a future BL. **Operator-accepted 2026-05-08.** |
| 5 | **Adapter at Boundaries** | **PASS** | FastAPI endpoints remain pure adapter surface — they parse requests, call services, return DTOs. No external system access bypasses an adapter. Migration moves *toward* this discipline by replacing `JSONResponse({...})` (handcrafted dict adapters) with explicit DTO instances. |
| 6 | **Thin Orchestration** | **PASS** | M² is not extended cognitively; no domain logic moves. Endpoints retain their thin coordination role: validate → call backing service → wrap response in DTO. No new policy decisions, learning, or domain ownership added. |
| 7 | **Local Cohesion** | **PASS, conditional** | Each modified file retains a single responsibility: `http_endpoints_ops_clients.py` exposes client-settings ops, `http_endpoints_ops_pending.py` exposes pending-request ops, etc. AP-2a closure validation: re-read each relocated file post-move, confirm no `if`-tree of business rules added. AP-2b closure: confirm DTO migration didn't drag domain logic into adapter files. |
| 8 | **Deterministic Contracts** | **PASS** | Wire-format pre-/post-comparison is mandatory at AP-2b and AP-3 closure (smoke tests). FastAPI `response_model` provides deterministic serialization. Explicit wrapper DTOs (not generics) yield stable, named OpenAPI schemas. Idempotency is unchanged — this BL doesn't introduce new distributed call paths. Correlation ID propagation (BL-063) is orthogonal but synergistic. |
| 9 | **Replaceable Implementations** | **PASS** | DTO discipline improves replaceability. Today's coupling between endpoint and internal Pydantic class is replaced by an explicit DTO contract; backend implementation can change as long as the DTO shape is preserved. No hardcoded runtime/model/path introduced. |
| 10 | **Architecture Before Convenience** | **PASS** | BL-057 absorption is documented as deliberate (§1.3), not as a shortcut. Wrapper-DTO explicit choice (Q10) values architecture (named OpenAPI schemas, grepable contracts) over convenience (less boilerplate). Cross-Domain exception (#4) is documented and bounded with explicit deferral path. The harder right path — explicit wrappers, separate AP for relocation — is taken throughout. |

**Operator validation completed 2026-05-08:** PARTIAL verdicts on #2, #3, and #4 accepted as bounded exceptions for this BL.

**Re-validation schedule:** Concept-level verdicts are necessary but not sufficient — implementation may reveal violations.
- AP-2a validates #2, #7 (no domain logic added during move)
- AP-2b/AP-3 validate #1, #5, #8 (DTOs actually used as response models, JSON wire-stable)
- AP-4 validates #1 hardening, #8 enforcement (hook actually catches violations, fail-case probe verifies)

---

## 12. Triangle Review Log (Lifecycle Step 4)

**Pass 1 reviewers:** ChatGPT, Gemini
**Pass 1 date:** 2026-05-08, on Concept v0.2
**Pass 2 reviewers:** ChatGPT, Gemini, DeepSeek
**Pass 2 date:** 2026-05-08, on Concept v0.3

### Outcome by reviewer (cumulative)

**ChatGPT:**
- Pass 1: "Approve direction, but not implementation-ready." 9 corrective points → integrated in v0.3.
- Pass 2: 4 blockers (header mismatch, Coding Invariants name confusion, Q6 doc scope, stale stop criterion) + 3 sharpenings → integrated in v0.4.

**Gemini:**
- Pass 1: "Highly mature, well-reasoned." All 9 reviewer prompts answered concurringly. Generic `OpsListResponse[T]` counter-proposal (rejected).
- Pass 2: APPROVED unconditionally. No further changes requested.

**DeepSeek:**
- Pass 1: Not consulted.
- Pass 2: Approved direction. Three optional refinements (M²-state explicit naming, circular-import check, hook scope clarification) → all integrated in v0.4 as low-cost wins.

### Pass-1 Corrective points integration log (in v0.3)

| # | ChatGPT point | Integration in v0.3 |
|---|---|---|
| 1 | Rename real scope, fix BacklogMaster mismatch | Title updated. Backlog sync part of Lifecycle Step 5. |
| 2 | Fix lifecycle order (no branch before approval) | §6 restructured to follow master.md §2 strictly. AP-0 removed. |
| 3 | Fix V1.4 header (DocType, Status, DocID, Calls, DependsOn) | Header partially corrected (frontmatter). **Note: Pass-2 review found body-header still stale; v0.4 fixed.** |
| 4 | Resolve `HealthResponse` contradiction | §2.1 + §2.2 + §3.3 aligned. |
| 5 | Defer `ErrorResponse` | Q4 RESOLVED with deferral to BL-064. |
| 6 | Resolve `/resolve-preview` | Q2 RESOLVED: UI-stable, AP-3. |
| 7 | Mark Q8 as accepted temporary exception | §1.3 reframed. §4 Risk Map updated. §11 Invariant #4 = PARTIAL. |
| 8 | Use explicit wrapper DTOs, no generics | §3.2 fully expanded with 14 explicit wrapper DTOs. Q10 RESOLVED. |
| 9 | Add Coding Invariants Check before final approval | §11 filled. **Note: Pass-2 review found invented invariant names; v0.4 fixed.** |

### Pass-2 Corrective points integration log (in v0.4)

| # | ChatGPT Pass-2 point | Integration in v0.4 |
|---|---|---|
| 1 (Blocker) | Header mismatch: frontmatter v0.3 vs. body-header still v0.2 | Both header blocks synchronized. Component path fixed to `Gepetto.Workspace.BL05Y` (regex-compliant). |
| 2 (Blocker) | Coding Invariants Check used invented names | §11 fully rewritten using actual ten-invariant set from `Coding_Invariants.md` v1.0. Verdict pattern: 7 PASS, 3 PARTIAL (Invariants #2, #3, #4). |
| 3 (Blocker) | Q6 mixes code discipline with process doc maintenance | Q6 **NARROWED**: BL-05Y delivers test file only with header-comment documentation. `Coding_Invariants.md` update is BL-053's job. |
| 4 (Blocker) | Stale "Triangle pushes back on BL-057 absorption" stop criterion | Removed. Replaced with concrete AP-2a ownership-contradiction halt criterion. |
| 5 (Sharpening) | `HealthResponse` reasoning sloppy | Reworded: "trivial operational probes, not part of the normalized UI DTO contract set." |
| 6 (Sharpening) | AP-1 outputs underspecified | Explicit MUST-produce list added: allowlist table, JSON shape capture, target DTO mapping, no-rename assertion, test inventory, sub-AP split decisions. |
| 7 (Sharpening) | Step 5 deltas too vague | Concrete deltas listed: BL-05Y title/Size/Type/Maturity changes, BL-057 removal, Strategic Sequence updates, master.md §6 updates. |

### DeepSeek Pass-2 refinements

| Refinement | Integration in v0.4 |
|---|---|
| A: M²-state components explicitly named | §1.3 lists `confirmation_hub`, `session_manager`, `session_request_store` with ownership. |
| B: Circular-import check as AP-2a gate | Added as mandatory AP-2a gate in §5 and §6. §10 Stop Criteria reference it explicitly. |
| C: Hook ignores non-listed endpoints | §3.4 explicit statement added — opt-in protection by design, no false positives from chat/streaming/multi-shape endpoints. |
| D: Risk added — M²-tests app-context dependency | §4 Risk Map row added (Low probability, mitigated by AP-1 test inventory). |

### Concept v1.0 status

**Triangle: RESOLVED (Pass 1 + Pass 2). Coding Invariants Check: COMPLETED with Operator validation 2026-05-08.** Concept persisted as v1.0. Ready for Lifecycle Step 5 execution (master.md + BacklogMaster sync, branch creation).

---

**Author:** Claude (Opus 4.7) + Mirko Kubin
**Created:** 2026-05-08
**Persisted:** 2026-05-08 as v1.0 (from chat artifact v0.4 after Pass-2 Triangle and Operator validation)
