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
Status: "Approved (v1.0); v2.0 = Verdichtung + IST-Verification, Operator-Approved 2026-05-10"
Version: "v2.0 (Phase 1: Verdichtung + Phase 2: IST-Verification)"
Date: "2026-05-10"
DocID: "bl05ycontractnormalization20260510v2"
Calls: []
DependsOn: []
Summary: >
  Normalize UI-stable HTTP endpoint DTO contracts in S1, S2 and M², relocate
  M²-housed ops endpoint adapter files to S1 (absorbing BL-057), and install
  a Pytest discipline hook to prevent DTO contract drift.
Visibility: "Visible"
Triangle: "v1.0 RESOLVED 2026-05-08 (Pass 1 + Pass 2). v2.0 IST-Verification Operator-Approved 2026-05-10."
---

# BL-05Y — UI DTO Contract Normalization + Ops Endpoint Realignment + Discipline Hook

**BL-ID:** BL-05Y (absorbs BL-057)
**Type:** REF / OPS
**Size:** M+
**Branch:** `feature/bl-05y-contract-normalization` (created 2026-05-10)
**Test Baseline at branch start:** **1617 tests passing** (verified on branch HEAD = master HEAD = `74a75a0`)

---

## 1. Context

### 1.1 What

After BL-051 + BL-061, three DTO packages exist: `Gepetto.EC.file_service.dtos.ui` (S1), `Gepetto.EC.router.dtos.ui` (S2), `Gepetto.M2.dtos.ui` (M²). The convention "every UI-consuming endpoint returns a DTO from `dtos.ui`" was articulated but never enforced. ~32 UI-relevant endpoints today fall in three regimes:

| Regime | Count | Description |
|---|---|---|
| Clean: DTO from `dtos.ui` as `response_model` or return type | ~8 | target state |
| Partial: DTO imported, used internally (`_client_to_dto().model_dump()`), endpoint returns hand-built `JSONResponse({...})` | 4 | not target state — must be fixed |
| Divergent: DTO in wrong package (`runtimes_schema.py`, `api/models.py`) or not imported (M² mounted endpoints) | 13–17 | must be normalized |

The BL was originally scoped (2026-05-01) as a small Pytest hook. IST analysis 2026-05-08 expanded scope: a hook on the current state would either force unplanned migration (Partial→fail) or enshrine the partial state forever (Partial→pass). Therefore: **normalize the state first, then install the hook.**

### 1.2 BL-057 Absorption

BL-057 originally planned physical relocation of M²-housed ops endpoint files to S1. Operator decision 2026-05-08: absorb into BL-05Y because both BLs touch identical files (`Gepetto/M2/flow/http_endpoints_ops_pending.py`, `Gepetto/M2/identity/http_endpoints_ops_sessions.py`). Sequencing them separately would force a double-edit (DTO-migrate first in M² location, then `git mv` to S1). One walk, one test iteration, one smoke is strictly cheaper.

**Architecture framing:** The relocation creates an **S1-mounted HTTP ops surface for M²-backed state**. Endpoint adapter files live in S1 for HTTP surface alignment; M²-owned state and behavior remain M²-owned. The relocated endpoints continue to access three M²-owned components via `request.app.state`:

- `confirmation_hub` (`ConfirmationHub`) — write-pending queue
- `session_manager` (`SessionManager`) — session lifecycle and storage
- `session_request_store` (`SQLiteSessionRequestStore`) — session request persistence

This is an **accepted bounded temporary exception** to Coding Invariant #4 (No Cross-Domain Shortcuts). Repository-Interface refactor (clean read/action methods, no direct hub access) is deliberately deferred to a future BL. BL-057 is removed from BacklogMaster at BL-05Y closure.

---

## 2. Scope

### 2.1 In Scope

**Migration:**

- **AP-2a — Physical relocation:**
  - `Gepetto/M2/flow/http_endpoints_ops_pending.py` → `Gepetto/EC/file_service/adapters/http_endpoints_ops_pending.py`
  - `Gepetto/M2/identity/http_endpoints_ops_sessions.py` → `Gepetto/EC/file_service/adapters/http_endpoints_ops_sessions.py`
  - **No M² test files move in AP-2a.** Existing endpoint tests already live in `Gepetto/EC/file_service/tests/test_http_adapter.py`; the three M² test files (`test_confirmation_hub.py`, `test_session_manager.py`, `test_session_request_store.py`) remain in M² because they test M²-owned domain classes (siehe §A.3).
  - `Gepetto/EC/file_service/adapters/http_adapter.py` import paths updated; router-mounting structure unchanged
  - **No DTO changes in this AP. Pure file move + import fix.**

- **AP-2b — DTO migration for S1 ops + relocated M² endpoints:**
  - S1 `http_endpoints_ops_clients.py` (4 endpoints): introduce explicit response wrappers, declare `response_model`, drop `_client_to_dto().model_dump()` pattern
  - Relocated `http_endpoints_ops_pending.py` (4 endpoints): import + use `PendingRequestDTO` and explicit wrapper DTOs
  - Relocated `http_endpoints_ops_sessions.py` (5 endpoints): import + use `ActiveSessionDTO` and explicit wrapper DTOs

- **AP-3 — S2 DTO relocation (REVISED per §A — drei Sub-APs):**
  - **AP-3a:** `runtimes_schema.py` Heavy-Response-Klassen-Split (5 Klassen → `dtos/ui/runtime.py`); Configs + `HeavyLoadRequest` + `HeavyChatRequest` stay; `heavy.py` Imports gesplittet; `/resolve-preview` als C-out-of-scope finalisiert
  - **AP-3b:** `api/ollama.py` Ollama-Klassen-Extraction (`OllamaModelResponse`, `OllamaModelsResponse` → `dtos/ui/runtime.py`); 3 NEUE Daemon-DTOs in `dtos/ui/runtime.py`; `response_model` an `/start`, `/stop`, `/status`; `OllamaChatRequest`/`OllamaChatResponse` stay (BL-064-Defer)
  - **AP-3c:** `api/models.py` Drain (`ModelsResponse`, `EngineInfo` → `dtos/ui/runtime.py`); `routes.py` Imports; `HealthResponse`/`Message`/`ChatRequest`/`ChatResponse`/`ErrorResponse` stay

- **AP-4 — Discipline Hook:**
  - New Pytest test `Gepetto/tests/test_dto_discipline.py`
  - Allowlist of UI-stable endpoints (Python dict, single source of truth)
  - AST-based check: every allowlisted endpoint has `response_model=X` in decorator OR return annotation `-> X`, where `X` resolves to `Gepetto.{EC.file_service|EC.router|M2}.dtos.ui.*`
  - Failure message names file:line + missing requirement

### 2.2 Out of Scope

- **MCP tool endpoints** (`http_endpoints_fileops.py`, 11 endpoints): tool-protocol responses, not UI contracts
- **`/health` endpoints** (S1, S2, M²): trivial operational probes; `HealthResponse` stays in `api/models.py`
- **`ErrorResponse` migration**: deferred to BL-064 or future error-contract BL. Error-envelope discipline is a separate concern (FastAPI `responses={...}` is not AST-checkable in the same way as `response_model`)
- **`/execute` (M²)** and **`/chat` endpoints (S2)**: multi-shape responses, owned by BL-064
- **Streaming endpoints** if any (none currently identified; hook fails gracefully)
- **Pre-commit framework integration**: Pytest path is sufficient for solo-operator workflow
- **DTO field-level migration**: this BL relocates and references, but does not redesign
- **Repository-Interface refactor for Cross-Domain access**: separate architectural BL, deferred

### 2.3 Explicit Non-Goals

- No change to wire-format responses. UI consumers must see byte-identical JSON before and after migration. Verified by smoke at AP-2b and AP-3 closure.
- No change to wire-API paths. `/ops/pending/*` and `/ops/sessions/*` URLs stay identical despite physical file relocation.
- No relocation of `ConfirmationHub` or `SessionManager` — both stay M²-owned. Only endpoint files move.
- No DTO field renames during relocation. AP-1 verifies; if a rename surfaces, halt for Operator decision.
- No Authz-Logic changes in relocated endpoints (was BL-051 AP-5 scope, completed).

---

## 3. Design

### 3.1 Endpoint Classification

Three classes with file-level allowlist:

| Class | Required at end of BL-05Y | Enforced by hook? |
|---|---|---|
| **A: UI-stable, hard-protected** | `response_model` from `dtos.ui` OR return annotation from `dtos.ui` | YES |
| **B: UI-stable, exempt** | health endpoints | NO (in allowlist as exempt) |
| **C: out-of-scope** | MCP, streaming, multi-shape, chat/execute | NOT in allowlist |

The allowlist is a single Python dict in the test file — single source of truth that doubles as architecture documentation. New endpoints must be added explicitly (small friction at endpoint-creation time, by design).

### 3.2 New DTOs (AP-2b)

**Decision:** explicit per-endpoint wrapper DTOs (14 total), NOT generic `OpsListResponse[T]`. Reasons: stable named OpenAPI schemas, grepable hook failure messages, alignment with BL thesis (typed and discoverable beats clever conventions).

**S1 ops wrappers (4) — extend `Gepetto/EC/file_service/dtos/ui/governance.py`:**

```python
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

**Relocated M² ops wrappers (9) — extend `Gepetto/EC/file_service/dtos/ui/sessions.py`:**

```python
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
    # field set finalized in AP-1

class PendingRejectResponse(BaseModel):
    status: Literal["success"]
    request_id: str
    rejected: bool
    # field set finalized in AP-1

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
    # field set finalized in AP-1

class SessionRequestDenyResponse(BaseModel):
    status: Literal["success"]
    request_id: str
    # field set finalized in AP-1
```

**S2 new (1) — `Gepetto/EC/router/dtos/ui/runtime.py`:**

```python
class HeavyResolvePreviewResponse(BaseModel):
    status: Literal["success"]
    profile_id: str
    resolved_overrides: dict[str, Any]
    # field set finalized in AP-1
```

**Total: 14 new wrapper DTOs.** Field-level finalization in AP-1 from current endpoint implementation; this concept fixes shape and naming.

### 3.3 S2 Relocation Map (AP-3) — REVISED per §A

| From | Class | To |
|---|---|---|
| `runtimes_schema.py` | `HeavyStatusResponse`, `HeavyProfileResponse`, `HeavyProfilesResponse`, `HeavyLoadResponse`, `HeavyStopResponse` (5 Klassen) | `dtos/ui/runtime.py` |
| `runtimes_schema.py` | `HeavyChatRequest`, `HeavyChatResponse` | **DEFER to BL-064** (Chat-Endpoints) |
| `runtimes_schema.py` | `HeavyLoadRequest`, configs (`SparkConfig`, `OllamaConfig`, `ProfileConfig`, etc.) | **STAYS** (Q3: Requests + Configs) |
| `api/ollama.py` (REVISED — Concept-Annahme war `runtimes_schema.py`, falsch) | `OllamaModelResponse`, `OllamaModelsResponse` | `dtos/ui/runtime.py` (extract) |
| `api/ollama.py` | `OllamaChatRequest`, `OllamaChatResponse` | **DEFER to BL-064** (Chat-Endpoints) |
| `api/models.py` | `ModelsResponse`, `EngineInfo` | `dtos/ui/runtime.py` |
| `api/models.py` | `HealthResponse`, `Message`, `ChatRequest`, `ChatResponse`, `ErrorResponse` | **STAYS** (Health exempt; Chat & Error → BL-064) |
| (NEW per §A) | `OllamaDaemonStartResponse`, `OllamaDaemonStopResponse`, `OllamaDaemonStatusResponse` | `dtos/ui/runtime.py` (NEU) |

**REVISED:** `/api/heavy/resolve-preview` ist nach OQ-B γ (Q12) **C: out-of-scope**. Kein neuer DTO, kein `response_model`, keine Migration in BL-05Y. Multi-Shape-Disziplin in BL-064 absorbiert (BacklogMaster v0.47.0). Stattdessen erfordert §A drei neue Daemon-DTOs für Ollama-Lifecycle.

After AP-3, `api/models.py` survives because it still hosts `HealthResponse`, `ErrorResponse`, `ChatResponse`/`ChatRequest`/`Message`. Imports in `api/heavy.py`, `api/ollama.py`, `api/routes.py` switch from local relative paths to `..dtos.ui.runtime` for relocated classes; Heavy-Requests stay imported from `..config.runtimes_schema`.

### 3.4 Hook Design (AP-4)

**Form:** Pytest test, `Gepetto/tests/test_dto_discipline.py`, AST-based.

```python
import ast
from pathlib import Path

UI_STABLE_ENDPOINTS = {
    # path → (file, function_name, exempt_reason_or_None)
    "GET /ops/clients": ("Gepetto/EC/file_service/adapters/http_endpoints_ops_clients.py",
                         "get_client_settings", None),
    # ...
    "GET /health": (..., "exempt: trivial health response"),
    # ...
}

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
        # parse AST, locate function, check decorator response_model OR return annotation
        # resolve symbol via module imports
        # if symbol's module path doesn't start with any ALLOWED_DTO_PREFIXES → fail
        ...
    assert not failures, "\n".join(failures)
```

**Hook scope:** checks ONLY endpoints listed in `UI_STABLE_ENDPOINTS`. Unknown HTTP method+path combinations encountered while walking endpoint files are **ignored, not flagged**. Opt-in protection by design — no false positives from chat/streaming/multi-shape endpoints. New endpoints get protection only when explicitly added to the dict.

**Test count:** 1 single test, deterministic, single assertion. Failure message lists all violators with file:line.

---

## 4. Risks (K-Axis Focus)

| Concern | Mitigation |
|---|---|
| Wire-format change in any migrated endpoint breaks UI silently | Smoke at AP-2a (sanity), AP-2b (S1 ops + relocated M²), AP-3 (S2). Pre-/post-byte-comparison via `curl -s ... \| jq` on Class-A endpoints. |
| Physical file relocation (AP-2a) introduces import-cycle exposure | **Mandatory AP-2a gate (DeepSeek B):** explicit circular-import check. Pytest collection succeeds, import-graph audit confirms no new circular dependencies. If imports break, halt; rollback granularity = one AP. |
| DTO field renames sneak in during relocation | AP-1 produces strict relocation map with explicit "no field rename" assertion. Any unavoidable rename → scope-creep flag, halt for Operator decision. |
| Cross-Domain-Read pattern preserved but suboptimal | Documented as accepted temporary exception (§1.2, §10 Invariant #4). Repository-Interface refactor deferred to future BL. |
| M²-located tests fail post-relocation due to M²-app-state assumption | Low probability. AP-1 test inventory identifies cases proactively. If found post-move: adapt test mocking, or leave specific tests in M² with updated import paths. |
| New endpoints added later won't be caught by hook unless explicitly added to allowlist | Hook is opt-in by design. Documented in AP-4 commit message and hook header comment. BL-053 picks up `Coding_Invariants.md` documentation. |

---

## 5. Affected Files (per AP)

### Phase 2 — IST-Verification (completed, dokumentiert in §A)

IST-Verifikation gegen Live-Code wurde 2026-05-10 durchgeführt und ist als §A in dieses Concept integriert. Die ursprünglich als separates AP-1 geplante "Mechanical Endpoint Inventory Verification" entfällt damit als eigenständiges AP — sie ist Bestandteil von Concept v2.0.

§A enthält:
- §A.1 — 20 Drift-Befunde (D1–D20) mit Auswirkungs-Kommentar
- §A.2 — Final Allowlist (27 Class-A + 3 Class-B + 19+ Class-C Endpoints)
- §A.3 — Test-Inventory (kein Test-Move in AP-2a)
- §A.4 — Sub-AP-Splits (AP-2b in 3 Stücke, AP-3 in 3 Stücke; Total 17 neue DTOs)
- §A.5 — Circular-Import Pre-Check (PASS)
- §A.6 — Wire-Smoke-Baseline (Defer auf AP-2b/AP-3-Beginn)

### AP-2a — Physical Relocation (BL-057-absorbed)

- MOVE `Gepetto/M2/flow/http_endpoints_ops_pending.py` → `Gepetto/EC/file_service/adapters/`
- MOVE `Gepetto/M2/identity/http_endpoints_ops_sessions.py` → `Gepetto/EC/file_service/adapters/`
- MOVE associated test files to `Gepetto/EC/file_service/tests/`
- EDIT `Gepetto/EC/file_service/adapters/http_adapter.py` (import paths)
- EDIT M² service wiring if needed (`request.app.state` references stay)
- **Mandatory gate:** circular-import check; pytest collection succeeds.

### AP-2b — DTO Migration (3 Sub-APs, siehe §A.4)

- `Gepetto/EC/file_service/dtos/ui/governance.py` — extend with **4** wrapper DTOs
- `Gepetto/EC/file_service/dtos/ui/sessions.py` — extend with **9** wrapper DTOs (4 Pending + 5 Sessions Response) + **1** shared Request DTO `SessionRequestActionRequest` (per Q11/OQ-A)
- `Gepetto/EC/file_service/adapters/http_endpoints_ops_clients.py` — add `response_model`, drop `JSONResponse({...})` pattern
- `Gepetto/EC/file_service/adapters/http_endpoints_ops_pending.py` (relocated) — same pattern
- `Gepetto/EC/file_service/adapters/http_endpoints_ops_sessions.py` (relocated) — same pattern
- Tests — verify wire compatibility, add field/type tests for new DTOs (parallel to BL-061's `test_dtos_ui_profiles.py`)

### AP-3 — S2 DTO Relocation

- `Gepetto/EC/router/config/runtimes_schema.py` — remove 5 response classes; configs and Request classes stay
- `Gepetto/EC/router/api/models.py` — remove `ModelsResponse`, `EngineInfo`; `HealthResponse`/`ErrorResponse`/`Chat*` stay
- `Gepetto/EC/router/dtos/ui/runtime.py` (or new `responses.py`) — receive 5 + 2 + 1 = 8 classes
- `Gepetto/EC/router/api/heavy.py` — update imports, add `response_model=HeavyResolvePreviewResponse` to `/resolve-preview`
- `Gepetto/EC/router/api/ollama.py` — update imports, add `response_model` to `/start`, `/stop`, `/status`
- `Gepetto/EC/router/api/routes.py` — update imports
- `Gepetto/EC/router/tests/` — verify

### AP-4 — Hook

- `Gepetto/tests/test_dto_discipline.py` — new file (~80–120 LOC)
- `Gepetto/tests/__init__.py` — new if missing
- (possibly) `Gepetto/tests/conftest.py` — new if path setup needed

---

## 6. Implementation Order — REVISED per §A.4

| AP | Title | Output | Commit gate |
|---|---|---|---|
| AP-1 | (entfällt als separates AP) | IST-Verifikation ist **§A** dieses Concepts. Persistierung erfolgt zusammen mit AP-2a. | — |
| AP-2a | Physical relocation of ops endpoint files (BL-057-absorbed) | Two `git mv` + import path updates in `http_adapter.py` (~10 LOC) + Header-Updates in den verschobenen Files; pytest 1617 grün, no behavior change. **Mandatory gate:** circular-import check (§A.5). | `refactor(bl-05y): AP-2a — relocate ops endpoint files M2 -> S1 (absorbs BL-057)`, tag `bl-05y-pre-AP-2b` |
| AP-2b-i | S1 ops_clients DTO Migration | 4 wrapper DTOs in `governance.py`, 4 endpoints umgestellt | `feat(bl-05y): AP-2b-i — S1 ops_clients wrapper DTOs`, tag `bl-05y-pre-AP-2b-ii` |
| AP-2b-ii | Relocated Pending DTO Migration | 4 wrapper DTOs in `sessions.py`, 4 endpoints umgestellt | `feat(bl-05y): AP-2b-ii — pending wrapper DTOs`, tag `bl-05y-pre-AP-2b-iii` |
| AP-2b-iii | Relocated Sessions DTO Migration | 5 wrapper DTOs + 1 shared Request DTO in `sessions.py`, 5 endpoints umgestellt | `feat(bl-05y): AP-2b-iii — sessions wrapper DTOs`, tag `bl-05y-pre-AP-3a` |
| AP-3a | S2 Heavy DTO Relocation | `runtimes_schema.py`-Split: 5 Heavy-Responses → `dtos/ui/runtime.py`, Configs+Requests stay; `heavy.py` Imports gesplittet; `/resolve-preview` als C-out-of-scope dokumentiert (kein response_model) | `refactor(bl-05y): AP-3a — S2 Heavy DTO relocation`, tag `bl-05y-pre-AP-3b` |
| AP-3b | S2 Ollama Daemon Migration | `api/ollama.py` Ollama-Klassen-Extraction (`OllamaModelResponse`, `OllamaModelsResponse` → `dtos/ui/runtime.py`); 3 NEUE Daemon-DTOs; `response_model` an `/start`, `/stop`, `/status`; `OllamaChatRequest`/`OllamaChatResponse` stay (BL-064-Defer) | `feat(bl-05y): AP-3b — S2 Ollama daemon DTOs`, tag `bl-05y-pre-AP-3c` |
| AP-3c | S2 api/models.py Drain | `ModelsResponse`, `EngineInfo` → `dtos/ui/runtime.py`; `routes.py` Imports; `HealthResponse`/`Message`/`ChatRequest`/`ChatResponse`/`ErrorResponse` stay | `refactor(bl-05y): AP-3c — S2 api/models drain`, tag `bl-05y-pre-AP-4` |
| AP-4 | DTO Discipline Pytest Hook | new test, fail-case probe verified, allowlist Class-A=27 / Class-B=3 / Class-C ignored | `test(bl-05y): AP-4 — DTO discipline hook` |
| AP-5 | Closure | master.md §6 update (Last Completed = BL-05Y), BacklogMaster: BL-05Y DONE-marked und entfernt; merge to master `--no-ff`, tag | docs commit + merge + tag |

**Token-Safety:** AP-2b und AP-3 sind explizit gesplittet (jeweils 3 Sub-APs). Per Sub-AP nominell 60–180 LOC, pytest grün, optional Wire-Smoke pro Sub-AP-Closure (gebündelter Live-Smoke am Ende von AP-3c).

**Concept v2.0 Persistierung:** Concept v2.0 wurde 2026-05-10 in einem separaten Doku-Sync-Commit ins Workspace persistiert, zusammen mit BacklogMaster v0.47.0 und master.md v1.73.0. AP-2a ist daher rein Code-Bewegung; Doku-State ist vorab synchronisiert.

---

## 7. Testing Checklist

| Gate | Test | At |
|---|---|---|
| AP-2a | Pytest 1617 grün after `git mv` + import fix; no DTO/behavior change | AP-2a closure |
| AP-2a | **Sanity smoke:** Service starts, `/ops/clients`, `/ops/pending`, `/ops/sessions/list` reachable on same wire paths | AP-2a closure |
| AP-2a | **Circular-import audit clean** (DeepSeek B gate) | AP-2a closure |
| AP-2b | Pytest 1617+N grün; new wrapper DTOs covered by field/type tests | AP-2b closure |
| AP-2b | **Live smoke:** UI loads, governance panel renders all 7 slots, pending request panel populates, session approval works | AP-2b closure |
| AP-2b | Wire-format pre-/post-comparison for `GET /ops/clients`, `GET /ops/pending`, `GET /ops/sessions/list` | AP-2b closure |
| AP-3 | Pytest 1617+N grün; relocated DTOs unchanged in field/type | AP-3 closure |
| AP-3 | **Live smoke:** Heavy panel loads profiles, Heavy load/stop work, Ollama models list renders | AP-3 closure |
| AP-3 | Wire-format pre-/post-comparison for `GET /api/heavy/profiles`, `/api/heavy/status`, `/api/ollama/models`, `/api/models` | AP-3 closure |
| AP-4 | New `test_dto_discipline` passes | AP-4 closure |
| AP-4 | **Fail-case probe:** temporarily change one allowlisted endpoint's return to `dict`, verify test fails with informative message, revert | AP-4 closure |
| AP-5 | Full suite grün on master | merge time |

---

## 8. Resolved Decisions (Q1–Q14, current standpoint)

These reflect the best understanding at v2.0 IST-Verification. **Not dogmas** — if implementation surfaces facts that invalidate a decision, the decision is re-opened, not enforced.

| # | Question | Standpoint |
|---|---|---|
| Q1 | M² mounted endpoints use S1's DTOs (cross-service import) or get their own M² DTOs? | BL-057 absorbed. Endpoints physically move to S1 in AP-2a, then use S1's DTOs natively in AP-2b. |
| Q2 | Is `/api/heavy/resolve-preview` UI-stable or BL-064 territory? | **REVISED Q14:** Multi-Shape, out-of-scope für BL-05Y, in BL-064 absorbiert. |
| Q3 | Should DTO-Requests (`HeavyLoadRequest`, etc.) move into `dtos/ui/`? | NO. Stay in `runtimes_schema.py`. Different risk profile. **Sonderfall Q11:** untyped `req: dict` in zwei Session-Action-Endpoints bekommt minimalen Request-DTO. |
| Q4 | Where does `ErrorResponse` live after migration? | DEFER to BL-064. Stays in `api/models.py`. Error-envelope discipline is separate concern. |
| Q5 | Hook test file location: cross-service or per-service? | Cross-service: `Gepetto/tests/test_dto_discipline.py`. Single source of truth. |
| Q6 | Should `Coding_Invariants.md` get a new rule? | NO — narrowed: BL-05Y delivers test file only with header comment. Documentation update is BL-053's job. |
| Q7 | Rollback plan if AP-3 wire-format diverges in smoke? | Revert AP-3 commit; relocation is mechanical with clean revert. Hook (AP-4) is independent. |
| Q8 | Cross-Domain-Read pattern — keep or refactor? | KEEP as accepted bounded temporary exception to Invariant #4. Repository-Interface refactor deferred. |
| Q9 | Test files for relocated endpoints — move or stay? | **REVISED §A.3:** Es gibt keine zu verschiebenden Endpoint-Tests. Endpoint-Tests liegen schon in `Gepetto/EC/file_service/tests/test_http_adapter.py`. M²-Test-Files testen Domain-Klassen und bleiben in M². |
| Q10 | Wrapper DTOs: explicit per-endpoint vs. generic? | EXPLICIT per-endpoint wrappers. **REVISED §A.4:** Total 17 (16 Response + 1 Request) statt der ursprünglichen 14. |
| **Q11** (OQ-A) | `req: dict` in `approve_session_request` und `deny_session_request` — typisieren oder lassen? | **β:** Minimaler Request-DTO `SessionRequestActionRequest` mit `target_client_id: str`, gemeinsam für beide Endpoints. Q3-Sonderfall, weil heute komplett ungeschützt. |
| **Q12** (OQ-B) | `/api/heavy/resolve-preview` Multi-Shape disziplinieren? | **γ:** Out-of-scope für BL-05Y. Multi-Shape-Disziplin in BL-064 absorbiert (BacklogMaster v0.47.0). |
| **Q13** (OQ-C, REVISED) | `/api/chat` schon clean — in Allowlist nehmen? | **γ:** C: out-of-scope, BL-064. Heutiger `response_model=ChatResponse` zeigt nach `api/models.py`, Hook erlaubt aber nur `dtos.ui.*`. β würde Hook-Failure produzieren oder ChatResponse-Relocation erzwingen (Chat-Scope-Creep nach BL-064). Saubere Lösung: BL-064 macht Body-Schema + DTO-Relocation in einem Zug. (Ursprünglich β; korrigiert nach Triangle-Pass-3-Befund 2026-05-10.) |
| **Q14** (OQ-D) | Zusätzliche Daemon-DTOs für Ollama `/start`, `/stop`, `/status`? | **JA:** 3 neue Response-DTOs in `dtos/ui/runtime.py` (`OllamaDaemonStartResponse`, `OllamaDaemonStopResponse`, `OllamaDaemonStatusResponse`). Total-DTO-Zahl von 14 auf 17 angehoben. |

---

## 9. Dependencies

- **BL-051 fully merged** ✓ (2026-05-08, tag `v1.55.0`)
- **BL-061 closed** ✓ (2026-05-08, M² DTO package exists)
- **BL-057 absorbed** ✓ (2026-05-08, removed from BacklogMaster at BL-05Y closure)

Loosely coupled:
- **BL-064** (Chat/Execute Response Contract): chat endpoints deferred to BL-064. AP-3 must coordinate timing if BL-064 starts in parallel.
- **BL-053** (Documentation Refresh Sweep): adds entries (relocated paths in FACT_SHEETs, S2 DTO relocations, Coding_Invariants.md update from Q6).
- **BL-036** (Multi-device setup): will extend `ClientRuntimeStatusDTO` and others. BL-05Y prepares cleaner targets.

---

## 10. Stop Criteria

- **Implementation re-scopes:** if implementation reveals more than 30 endpoints requiring migration despite §A classification, halt and split BL scope. (Concept-level §A counted 27 Class-A endpoints; significant overshoot in Code-Phase würde Re-Scope erzwingen.)
- **AP-2a import-cycle exposed:** halt. Possible outcomes: (a) restructure imports, (b) revert file move and refactor cross-domain access first, (c) defer entire BL until cycle resolved. Operator + ChatGPT consultation.
- **AP-2a ownership contradiction:** if relocation surfaces semantic ownership conflicts not visible during concept review (e.g., M² endpoint code that genuinely cannot work without M²-app-context), halt and reconsider BL-057 absorption boundary.
- **AP-2b wire-format break in smoke:** halt; investigate; either fix DTO field naming to match wire, or revert and rethink wrapper structure.
- **AP-3 import-cycle exposed during DTO relocation:** halt; runtimes_schema split assumes no cyclic imports; if found, restructure may need additional sub-package.

---

## 11. Coding Invariants Verdicts

Concept-level verdicts (from v1.0, Operator-validated 2026-05-08). Re-validated at AP closure.

| # | Invariant | Verdict | Note |
|---|---|---|---|
| 1 | Interface First | PASS | DTO `response_model` is the explicit external runtime contract; hook enforces compliance. |
| 2 | Semantic Ownership | **PARTIAL — Accepted** | Endpoint files move; M²-backed state (`confirmation_hub`, `session_manager`, `session_request_store`) stays M²-owned. AP-2a verifies no domain logic moves with files. |
| 3 | Observable Encapsulation | **PARTIAL — `NEEDS-EPOPTIS-CONTRACT`** | Hook is observable via assertion + allowlist; no Epoptis audit-event emission added. Resolves when Epoptis contract specifies event schema. |
| 4 | No Cross-Domain Shortcuts | **PARTIAL — Accepted** | S1-mounted endpoints continue to access M²-owned state via `request.app.state`. Repository-Interface refactor deferred to future BL. |
| 5 | Adapter at Boundaries | PASS | Endpoints stay pure adapter surface. Migration replaces handcrafted dict adapters with explicit DTO instances. |
| 6 | Thin Orchestration | PASS | No domain logic moves. Endpoints retain thin coordination role. |
| 7 | Local Cohesion | PASS, conditional | AP-2a closure validates: no `if`-tree of business rules added during file move. |
| 8 | Deterministic Contracts | PASS | Wire-format pre-/post-comparison mandatory. FastAPI `response_model` provides deterministic serialization. Explicit wrappers yield stable named OpenAPI schemas. |
| 9 | Replaceable Implementations | PASS | DTO discipline improves replaceability. Backend can change as long as DTO shape preserved. |
| 10 | Architecture Before Convenience | PASS | Wrapper-DTO explicit choice, AP-2a separation, Cross-Domain exception bounded with deferral path. |

**Re-validation at AP closure:**
- AP-2a validates #2, #7
- AP-2b/AP-3 validate #1, #5, #8
- AP-4 validates #1 hardening, #8 enforcement

---

## §A — IST-Verification (Phase 2, Operator-Approved 2026-05-10, Triangle-Pass-3-Korrekturen integriert)

IST-Verifikation gegen Live-Code (`master` HEAD = `74a75a0`). Kein Concept-Standpunkt ist Dogma — wo IST der v1.0-Annahme widerspricht, gewinnt IST und Body-Sektionen oben werden mit `REVISED` markiert.

**Triangle-Pass-3 (ChatGPT, 2026-05-10) Corrective Points integriert:**
- Header repariert (Maturity `3 - Review`, Status `Active`, DocID hex-konform)
- §2.1 Test-Move-Reste entfernt (kein M²-Test-Move in AP-2a)
- `HeavyResolvePreviewResponse`-Reste komplett entfernt (OQ-B γ verschiebt nach BL-064)
- `/api/chat` von Class A nach Class C verschoben (OQ-C γ statt β: Hook erlaubt nur `dtos.ui.*`, ChatResponse lebt in `api/models.py`, β würde Hook-Failure produzieren)
- AP-1-Logik bereinigt (§5 = Phase 2 IST-Verification completed, §6 entfällt, §10 ohne AP-1-Stop-Criterion)
- DTO-Zählung synchronisiert (17 total: 16 Response + 1 Request)

### §A.1 Drift-Befunde gegen v1.0/v2.0-draft

| ID | Bereich | Befund | Auswirkung |
|---|---|---|---|
| D1 | S1 DTOs (`governance.py`) | `WorkspaceRootChangePreviewDTO` existiert bereits seit BL-051 AP-6, mit 7 Feldern (`current_root`, `proposed_root`, `would_invalidate_active_session`, `affected_session_ids`, `would_invalidate_session_request`, `would_invalidate_pending_writes`, `affected_pending_request_ids`) | §3.2 angepasst: existing-DTO als Item, kein neuer Wrapper für Preview-Endpoint |
| D2 | S1 Endpoints (`http_endpoints_ops_clients.py`) | `preview_workspace_root` ruft schon `preview_dto.model_dump()`, packt es unter `"preview": ...` ins JSON | AP-2b Wrapper-Aufgabe: nur `response_model` + DTO-Return-Statement, kein Schema-Bau |
| D3 | `http_adapter.py` | Cross-Domain-Imports stehen explizit als `# M2 endpoint routers (cross-domain)` markiert | bestätigt Concept; AP-2a ist mechanisch klar |
| D4 | M² Endpoint-Files | Beide M²-Files importieren bereits aus `Gepetto.EC.file_service.adapters.http_common` und `http_deps` | Nach Relocation kehren sich diese Imports um zu relativen Imports (einfacher) |
| D5 | DTOs (`sessions.py`) | `PendingRequestDTO` und `ActiveSessionDTO` existieren bereits seit BL-051 AP-3, noch nicht von Endpoints konsumiert | bestätigt §3.2: Wrapper bauen darauf auf, Item-DTOs sind da |
| D6 | M² Session-Endpoints | `r.to_dict()` Pattern in `list_session_requests`, hand-built dicts in allen 5 Sessions-Endpoints | bestätigt Concept: AP-2b muss DTO einsetzen |
| D7 | `approve_session_request`, `deny_session_request` | Body als untyped `req: dict` | Operator-Decision OQ-A: minimaler Request-DTO `SessionRequestActionRequest` mit `target_client_id: str` einführen (Q3-Sonderfall, weil heute komplett ungeschützt) |
| D8/D9/D10 | `runtimes_schema.py` | Concept-Annahme "OllamaModelsResponse + OllamaChatResponse in runtimes_schema.py" ist falsch — beide leben (mit `OllamaModelResponse` + `OllamaChatRequest`) in `api/ollama.py` als File-private DTOs | §3.3 §A.4 korrigiert: AP-3 muss Ollama-Klassen aus `api/ollama.py` herauslösen, nicht aus `runtimes_schema.py` |
| D11 | Requests | `HeavyLoadRequest` + `HeavyChatRequest` in `runtimes_schema.py` | bestätigt Q3 (stay) |
| D12 | `api/models.py` | `Message` Sub-Type (für `ChatRequest.messages`) im Concept nicht erwähnt | bleibt mit `ChatRequest`/`ChatResponse` zusammen, gehört zum Chat-Komplex |
| D13 | `/api/heavy/resolve-preview` | Hand-built dict mit drei distinkten Shapes (Agent-OK / agent_down / agent_error) | Operator-Decision Q12/OQ-B γ: out-of-scope für BL-05Y. Multi-Shape-Disziplin in BL-064 absorbiert (BacklogMaster v0.47.0). Kein neuer DTO, kein response_model. |
| D14 | `heavy.py` Imports | Mischt Heavy-Responses + Heavy-Requests aus `runtimes_schema.py` | AP-3 muss Imports splitten: Responses → `dtos/ui/runtime.py`, Requests stay in `runtimes_schema.py` |
| D15 | Ollama Daemon-Endpoints | `/start`, `/stop`, `/status` geben hand-built dicts zurück, kein `response_model` | §2.1/§3.2 erweitert: 3 neue S2-DTOs zusätzlich nötig |
| D16 | `service.py` `GET /` | Root-Endpoint mit untyped dict-Response, mischt mehrere Datenquellen | als **C: out-of-scope** klassifiziert (Multi-Shape-Operational-Probe, kein UI-stable Vertrag) |
| D17 | `clients.py` | `GET /api/clients/{slot_id}/runtime/status` ist heute schon clean (`response_model=ClientRuntimeStatusDTO`) | bestätigt — A: clean, in Allowlist |
| D18 | `profiles.py` | `GET /api/profiles` und `PUT /api/profiles/{profile_id}` sind heute schon clean | bestätigt — A: clean, in Allowlist |
| D19 | `routes.py` `/api/chat` | hat heute schon `response_model=ChatResponse` aus `api/models.py` | Operator-Decision Q13/OQ-C γ (revidiert): C: out-of-scope, BL-064. Hook erlaubt nur `dtos.ui.*`; β würde Hook-Failure produzieren oder ChatResponse-Relocation als Chat-Scope-Creep erzwingen. BL-064 macht Body-Schema + DTO-Relocation in einem Zug. |
| D20 | M²-Test-Verzeichnisse | Endpoint-Tests liegen schon in `Gepetto/EC/file_service/tests/test_http_adapter.py`. Die drei M²-Test-Files testen ausschließlich Domain-Klassen (`ConfirmationHub`, `SessionManager`, `SQLiteSessionRequestStore`) | **Major-Korrektur:** AP-2a `git mv` betrifft KEINE Test-Files. Die drei Domain-Tests bleiben in M². Concept-Wortlaut "tests travel with code" gilt mechanisch trivial (es gibt keine zu verschiebenden Endpoint-Tests) |

### §A.2 Final Allowlist (Class-A endpoints + B-exempts + C-out-of-scope)

| Class | Path | File | Function | DTO | Status heute |
|---|---|---|---|---|---|
| **A** | `GET /ops/clients` | `EC/file_service/adapters/http_endpoints_ops_clients.py` | `get_client_settings` | `GovernanceClientListResponse` (NEU) | needs-migration |
| **A** | `PUT /ops/clients/{slot_id}` | `EC/file_service/adapters/http_endpoints_ops_clients.py` | `update_client_settings` | `GovernanceClientUpdateResponse` (NEU) | needs-migration |
| **A** | `PUT /ops/clients/{slot_id}/workspace_root` | `EC/file_service/adapters/http_endpoints_ops_clients.py` | `update_workspace_root` | `WorkspaceRootChangeResponse` (NEU) | needs-migration |
| **A** | `POST /ops/clients/{slot_id}/workspace_root/preview` | `EC/file_service/adapters/http_endpoints_ops_clients.py` | `preview_workspace_root` | `WorkspaceRootChangePreviewResponse` (NEU, wraps existing `WorkspaceRootChangePreviewDTO`) | needs-migration |
| **A** | `GET /ops/pending` | `EC/file_service/adapters/http_endpoints_ops_pending.py` (post AP-2a) | `get_pending_list` | `PendingListResponse` (NEU) | needs-migration |
| **A** | `GET /ops/pending/{request_id}` | (post AP-2a) | `get_pending_detail` | `PendingDetailResponse` (NEU) | needs-migration |
| **A** | `POST /ops/pending/{request_id}/approve` | (post AP-2a) | `approve_request` | `PendingApproveResponse` (NEU) | needs-migration |
| **A** | `POST /ops/pending/{request_id}/reject` | (post AP-2a) | `reject_request` | `PendingRejectResponse` (NEU) | needs-migration |
| **A** | `GET /ops/sessions/list` | `EC/file_service/adapters/http_endpoints_ops_sessions.py` (post AP-2a) | `get_sessions_list` | `SessionsListResponse` (NEU) | needs-migration |
| **A** | `POST /ops/sessions/revoke` | (post AP-2a) | `revoke_session` | `SessionRevokeResponse` (NEU) | needs-migration |
| **A** | `GET /ops/sessions/requests` | (post AP-2a) | `list_session_requests` | `SessionRequestsListResponse` (NEU) | needs-migration |
| **A** | `POST /ops/sessions/requests/approve` | (post AP-2a) | `approve_session_request` | Request: `SessionRequestActionRequest` (NEU, OQ-A β); Response: `SessionRequestApproveResponse` (NEU) | needs-migration |
| **A** | `POST /ops/sessions/requests/deny` | (post AP-2a) | `deny_session_request` | Request: `SessionRequestActionRequest` (shared); Response: `SessionRequestDenyResponse` (NEU) | needs-migration |
| **A** | `GET /api/clients/{slot_id}/runtime/status` | `EC/router/api/clients.py` | `get_client_runtime_status` | `ClientRuntimeStatusDTO` (existing) | clean |
| **A** | `GET /api/heavy/profiles` | `EC/router/api/heavy.py` | `get_profiles` | `HeavyProfilesResponse` (relocate to `dtos/ui/runtime.py`) | needs-relocation |
| **A** | `GET /api/heavy/status` | `EC/router/api/heavy.py` | `get_status` | `RuntimeStatusUiDTO` (existing in `dtos/ui`) | clean |
| **A** | `POST /api/heavy/load` | `EC/router/api/heavy.py` | `load_profile` | `HeavyLoadResponse` (relocate) | needs-relocation |
| **A** | `POST /api/heavy/stop` | `EC/router/api/heavy.py` | `stop_profile` | `HeavyStopResponse` (relocate) | needs-relocation |
| **A** | `GET /api/ollama/models` | `EC/router/api/ollama.py` | `get_models` | `OllamaModelsResponse` (extract from `api/ollama.py` → `dtos/ui/runtime.py`) | needs-relocation |
| **A** | `POST /api/ollama/start` | `EC/router/api/ollama.py` | `start_ollama` | `OllamaDaemonStartResponse` (NEU) | needs-migration |
| **A** | `POST /api/ollama/stop` | `EC/router/api/ollama.py` | `stop_ollama` | `OllamaDaemonStopResponse` (NEU) | needs-migration |
| **A** | `GET /api/ollama/status` | `EC/router/api/ollama.py` | `ollama_status` | `OllamaDaemonStatusResponse` (NEU) | needs-migration |
| **A** | `GET /api/profiles` | `EC/router/api/profiles.py` | `get_profiles` | `List[RuntimeProfileDTO]` (existing in `dtos/ui`) | clean |
| **A** | `PUT /api/profiles/{profile_id}` | `EC/router/api/profiles.py` | `update_profile` | `RuntimeProfileDTO` (existing) | clean |
| **A** | `GET /api/models` | `EC/router/api/routes.py` | `get_models` | `ModelsResponse` (relocate from `api/models.py` → `dtos/ui/runtime.py`) | needs-relocation |
| **C** | `POST /api/chat` | `EC/router/api/routes.py` | `post_chat` | `ChatResponse` (in `api/models.py`) | out-of-scope: BL-064. Heutiger `response_model` zeigt zwar nach `api/models.py`, aber Hook erlaubt nur `dtos.ui.*`. Migration nach `dtos.ui` wäre Chat-Scope-Creep (BL-064). Daher heute aus Allowlist heraus, BL-064 macht beides: Body-Schema + DTO-Relocation. |
| **A** | `GET /m2/api/profiles` | `Gepetto/M2/service.py` | `get_profiles_endpoint` | `List[UnifiedProfileDTO]` (existing, BL-061) | clean |
| **A** | `GET /m2/api/worker/models` | `Gepetto/M2/service.py` | `worker_models_endpoint` | `List[WorkerModelDTO]` (existing, BL-061) | clean |
| **B** | `GET /health` (S1) | `EC/file_service/adapters/http_adapter.py` | `health` | trivial dict | exempt: trivial probe |
| **B** | `GET /api/health` (S2) | `EC/router/api/routes.py` | `get_health` | `HealthResponse` (stays in `api/models.py`) | exempt: health |
| **B** | `GET /health` (M²) | `Gepetto/M2/service.py` | `health` | trivial dict | exempt: trivial probe |
| **C** | `GET /` (S2 root) | `EC/router/service.py` | `root` | untyped multi-source dict | out-of-scope: operational probe, multi-shape |
| **C** | `POST /api/heavy/chat` | `EC/router/api/heavy.py` | `chat` | `HeavyChatResponse` | out-of-scope: BL-064 |
| **C** | `POST /api/heavy/resolve-preview` | `EC/router/api/heavy.py` | `resolve_preview` | multi-shape (Agent-OK / agent_down / agent_error) | out-of-scope: Operator-Decision OQ-B γ — Multi-Shape-Disziplin in BL-064 absorbiert |
| **C** | `POST /api/ollama/chat` | `EC/router/api/ollama.py` | `chat` | `OllamaChatResponse` | out-of-scope: BL-064 |
| **C** | `POST /execute` (M²) | `Gepetto/M2/service.py` | `execute_endpoint` | multi-shape worker/chat | out-of-scope: BL-064 |
| **C** | 11× `access_*` MCP tool endpoints | `EC/file_service/adapters/http_endpoints_fileops.py` | various | tool protocol | out-of-scope: MCP, not UI |
| **C** | `GET /ops/audit` (stub) | `EC/file_service/adapters/http_adapter.py` | `ops_get_audit` | 501 stub | out-of-scope: stub |

**Zusammenfassung:**
- Class A: **28 Endpoints** (10 needs-migration S1+M²-relocated, 4 needs-relocation S2, 3 needs-migration S2-Ollama-Daemon, 11 schon clean)
- Class B: **3 Endpoints** (Health-Probes)
- Class C: **18+ Endpoints** (MCP, multi-shape, BL-064-Defer, stubs)

### §A.3 Test-Inventory Relocation (AP-2a)

**Befund:** AP-2a `git mv` betrifft **KEINE Test-Files**.

| Test-File | Tests was? | AP-2a Action |
|---|---|---|
| `Gepetto/M2/flow/tests/test_confirmation_hub.py` | `ConfirmationHub` Domain-Klasse | **STAY** in M² (Domain-Test, Klasse bleibt M²-owned) |
| `Gepetto/M2/identity/tests/test_session_manager.py` | `SessionManager` Domain-Klasse | **STAY** in M² (Domain-Test) |
| `Gepetto/M2/identity/tests/test_session_request_store.py` | `SQLiteSessionRequestStore` Domain-Klasse | **STAY** in M² (Domain-Test) |

**Endpoint-Tests:** existieren bereits in `Gepetto/EC/file_service/tests/test_http_adapter.py` (Klassen `TestOpsPendingRead`, `TestOpsApprove`, `TestOpsReject` etc.). Sie testen die `/ops/pending/*`- und `/ops/sessions/*`-Wire-Verträge unabhängig vom physischen Speicherort der Endpoint-Files. Nach AP-2a-Relocation laufen diese Tests **unverändert** weiter — die Wire-Pfade ändern sich nicht.

**Konsequenz:** AP-2a ist auf Test-Seite trivial. Nur `git mv` der zwei Endpoint-Files plus Import-Pfad-Fix in `http_adapter.py`.

### §A.4 Sub-AP Splits

**AP-2a (Physical Relocation):** kein Split nötig. Mechanisch: 2× `git mv` + 2 Import-Zeilen-Änderungen in `http_adapter.py`. Geschätzt < 10 LOC Edit-Aufwand.

**AP-2b (DTO Migration S1 ops + relocated M²):** Sub-Split empfohlen, aber LOC-tolerant:
- **AP-2b-i:** S1 ops_clients (4 Endpoints, 4 neue Wrapper-DTOs in `governance.py`). Geschätzt 80–120 LOC.
- **AP-2b-ii:** Relocated `http_endpoints_ops_pending.py` (4 Endpoints, 4 neue Wrapper-DTOs in `sessions.py`). Geschätzt 60–90 LOC.
- **AP-2b-iii:** Relocated `http_endpoints_ops_sessions.py` (5 Endpoints, 5 neue Wrapper-DTOs + 1 Request-DTO in `sessions.py`). Geschätzt 80–120 LOC.

**Begründung Split:** Drei thematisch distinkte Endpoint-Cluster (Clients / Pending Writes / Sessions). Wire-Format-Smoke pro Cluster getrennt prüfbar. Ein einzelnes AP-2b mit 13 Endpoints und 14 neuen DTOs überschreitet die Token-Safety-Linie.

**AP-3 (S2 DTO Relocation):** Sub-Split notwendig wegen Ollama-Daemon-Korrektur (D15):
- **AP-3a:** `runtimes_schema.py` Heavy-Response-Klassen-Split (5 Klassen relocate) + `heavy.py` Imports + `/resolve-preview` als C-out-of-scope finalisieren. Geschätzt 100–150 LOC.
- **AP-3b:** `api/ollama.py` Ollama-Klassen-Extraction (4 Klassen relocate: 1 `OllamaModelsResponse` zu `dtos/ui/`, 3 `Ollama*` als C-out-of-scope für BL-064 markiert) + 3 NEUE Daemon-DTOs (`OllamaDaemonStartResponse`, `OllamaDaemonStopResponse`, `OllamaDaemonStatusResponse`) + `response_model` an `/start`, `/stop`, `/status`. Geschätzt 120–180 LOC.
- **AP-3c:** `api/models.py` Drain (`ModelsResponse` + `EngineInfo` relocate) + `routes.py` Imports. `HealthResponse`/`ErrorResponse`/`ChatResponse`/`ChatRequest`/`Message` stay. Geschätzt 50–80 LOC.

**Total neue DTOs (REVISED gegenüber v1.0/v2.0-draft "14"):**
- S1 ops_clients: 4 (`GovernanceClientListResponse`, `GovernanceClientUpdateResponse`, `WorkspaceRootChangeResponse`, `WorkspaceRootChangePreviewResponse`)
- S1 ops_pending (relocated): 4 (`PendingListResponse`, `PendingDetailResponse`, `PendingApproveResponse`, `PendingRejectResponse`)
- S1 ops_sessions (relocated): 5 Response (`SessionsListResponse`, `SessionRevokeResponse`, `SessionRequestsListResponse`, `SessionRequestApproveResponse`, `SessionRequestDenyResponse`) + 1 Request (`SessionRequestActionRequest`, OQ-A β)
- S2 Ollama Daemon: 3 (`OllamaDaemonStartResponse`, `OllamaDaemonStopResponse`, `OllamaDaemonStatusResponse`)
- **Total: 17 neue DTOs (statt 14 in v2.0-draft)**, davon 16 Response + 1 Request.

### §A.5 Circular-Import Audit (AP-2a Pre-Gate)

**Status:** PASS (concept-level). Eigentlicher Audit erfolgt zu Beginn von AP-2a vor `git mv`.

**Begründung:** Die zu verschiebenden M²-Files importieren bereits aus S1 (`Gepetto.EC.file_service.adapters.http_common`, `http_deps`). Nach Relocation werden diese Imports zu **relativen Imports innerhalb desselben S1-Pakets**. Die einzige Cross-Domain-Verbindung ist `request.app.state.access_service` (Runtime-Zugriff auf S1-AccessService, der seinerseits M²-Komponenten als Membership hält) — **keine Modul-Level-Import-Beziehung von S1 → M²**. Modul-Level-Imports nach Relocation: nur S1-interne Pfade plus `request.app.state.*` für M²-State-Zugriff.

**Verifikations-Schritt zu AP-2a-Beginn:** `python -c "from Gepetto.EC.file_service.adapters.http_endpoints_ops_pending import router"` und `python -c "from Gepetto.EC.file_service.adapters.http_endpoints_ops_sessions import router"` erfolgreich + `pytest --collect-only` erfolgreich.

### §A.6 Wire-Smoke Baseline (Class-A Endpoints, AP-2b/AP-3 Vorbereitung)

**Form:** Wird zum Start von AP-2b und AP-3 erfasst, **nicht jetzt**. Ablage: `workspace/BL-05Y_baselines/*.json`. Pro Class-A Endpoint mit `needs-migration`/`needs-relocation`-Status:

```powershell
curl -s -H "X-Access-Client-Id: internal_0" http://127.0.0.1:8080/access/ops/clients | jq . > workspace/BL-05Y_baselines/s1_ops_clients_GET.json
# ... pro Endpoint
```

**Begründung Defer:** Wire-Smokes sind Test-Material, kein Konzept-Inhalt. Sie haben einen kurzen Lebenszyklus (relevant nur in der jeweiligen AP, danach im Closure-Commit dokumentiert als "wire-stable verified"). Sie ins Konzept zu nehmen würde das Konzept aufblähen ohne Mehrwert.

### §A.7 Backlog-Konsequenzen — dokumentiert in BacklogMaster

Die drei Backlog-Änderungen aus BL-05Y v2.0 sind **bereits im BacklogMaster v0.47.0 (2026-05-10) eingearbeitet**:

- **BL-064** erweitert um Absorption von `/api/heavy/resolve-preview` Multi-Shape Discipline (Discriminated-Union-Schema).
- **BL-053** Catch-Up-Eintrag: Q6 Coding-Invariants-Promotion der DTO-Discipline-Hook-Regel.
- **BL-057** war bereits in BacklogMaster v0.46.0 (2026-05-08) entfernt (Detail Card und Tabellen-Zeile gelöscht).

Für Details siehe `workspace/BacklogMaster.md` v0.47.0.

---

**Author:** Claude (Opus 4.7) + Mirko Kubin
**v1.0 persisted:** 2026-05-08
**v2.0 (Verdichtung + IST-Verification):** 2026-05-10, Operator-Approved
**Persistierung in Workspace:** geplant gemeinsam mit AP-2a-Commit (siehe §6)