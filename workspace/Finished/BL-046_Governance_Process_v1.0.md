# BL-046 Governance Process v1.0

**Document type:** Process Specification (approved, persisted)
**Scope:** End-to-end governance process from DB-truth to UI consumption, covering Clients, Profiles, Runtimes, Worker, Sessions, and Pending Requests.
**Status:** v1.0 — APPROVED. Triangle Review (ChatGPT, Gemini) synthesized 2026-04-28. Target Architecture v1.1 validation completed (§8). Eight Open Decisions resolved or revised. Ownership classification fixed in §1.8. Path α′ + γ accepted. Mirko sign-off 2026-04-28.
**Author:** Claude
**Date:** 2026-04-28
**Related:**
- `workspace/BL-046_Charter.md` (v0.7.6, governance-bundle architecture)
- `workspace/BL-046_Slice_2_Compact_Concept.md` (v0.3, Backend DB-truth migration)
- `workspace/Target_Architecture.md` (v1.1, validated in §8)
- Phase 4.3 Smoke Protocol (UI drift symptoms that triggered this rewrite)

---

## 0. Why this document exists

BL-046 Slice 1 + Slice 2 migrated **Backend Governance** from hardcoded YAML files to two databases (MK clients-DB, EC runtime_instances-DB). The migration is structurally consistent on the backend side (Pytest enforces it). The **UI consumer layer was not systematically migrated** — it was treated as deferred in Phase 4.2 Block 4 ("kein Pytest = schwacher Verifikationspfad"). Phase 4.3 Live-Smoke surfaced this as three drift symptoms (4.3.A header, 4.3.B chat-request, 4.3.C wording).

The operator position (2026-04-28) is: **the symptoms are not the problem.** The problem is that the governance process itself was never explicitly defined as an end-to-end contract — only the data shape was. Without a process contract, every consumer (M², S5, UI, CLI) interprets DB-truth in its own way. The backend converged via Pytest pressure; the UI did not.

This document defines the process contract first. The code is then validated against it.

---

## 1. Leitprinzipien (Guiding Principles)

These are non-negotiable architecture constraints. Code that violates these is broken, regardless of test status. Each principle is named with the standard software-architecture term it implements, so reviewers can engage at the appropriate level.

### 1.1 Encapsulation Principle — UI as Read-Only Consumer

**Architecture term:** *Encapsulation* + *Information Hiding*.

The UI is a **read-only consumer of governance state**. It accesses backend state exclusively through stable wire DTOs exposed by service-layer endpoints (M², S1 Access, S2 Router). The UI may not:
- Directly read backend storage internals (no DB-name leakage, no Pydantic-internal field access).
- Maintain its own authoritative state machines that mirror backend lifecycle (the UI may *cache* read state for polling efficiency, but it must not be the *owner* of that state).
- Encode backend invariants (e.g., "client may only have one runtime") in UI logic — invariants are enforced at the storage or service layer; UI merely reflects the consequences.

**Encapsulation boundary:** The M² and S1 service interfaces. Internals (Pydantic models, SQL schemas, container lifecycle, tool dispatch logic) are hidden. Only the wire DTO is contract.

**Write path (intent submission):** The UI sends *intentions* (button clicks, form submits) as RPC calls to service endpoints. Service-layer code translates intent into DB mutations. The UI never mutates DB directly, never bypasses the service layer.

**Stale-tolerance is explicit:** If the UI shows state from 2-second polling, that 2-second-old data is the contract. The UI must not pretend to real-time accuracy and must not silently re-derive state from local observations.

**Why this matters:** Phase 4.3.B is a textbook **leaky abstraction** — the UI reads the field name `runtime` because it inherited Pydantic-internal naming directly, with no UI-stable DTO between them. When the backend renamed to `active_runtime`, the abstraction leaked through. A proper encapsulation boundary would expose a UI-specific DTO whose field names are governed by UI evolution, not by Pydantic refactors.

### 1.2 Single Source of Truth — DB-Centric Authority

**Architecture term:** *High Cohesion* applied to data ownership; classical *Single Source of Truth*.

Every governance-relevant attribute is owned by exactly **one** persistent location — a specific column in a specific table of a specific database. If the same conceptual attribute appears in two places, one is wrong by definition.

**Examples of attributes and their canonical homes:**
- `worker_capable` → `runtime_instances.worker_capable` (EC). Not in YAML, not in UI hardcode, not derived in M².
- `workspace_root` per client → `clients.workspace_root` (MK, NEW column).
- `active_runtime_status` per client → `clients.active_runtime_status` (MK, NEW column).
- `kv_cache_budget_ui_value` per profile → `runtime_instances.kv_cache_budget_ui_value` (EC, NEW column).

**Consequence — drift detection is mechanical:** If a UI value diverges from its DB source, the UI is wrong; no negotiation. This makes drift findable by automated diff rather than judgment calls.

**Consequence — caches are advisory, not authoritative:** The UI's `unifiedProfiles` cache is a polling-cache for performance. It is not authoritative — the DB row is. If they disagree, the cache is stale and gets refreshed.

### 1.3 Separation of Concerns — Decoupled UI Domains

**Architecture term:** *Separation of Concerns* + *Loose Coupling* between UI panels.

Two separate UI panels with separate workflows and minimal cross-dependencies:

- **Runtime-Launch Panel:** Profile selection, runtime parameters (KV-cache, max_context, etc.), start/stop. Internal-Client concern. Owns no governance state.
- **Governance Panel:** Pending Requests, Active Sessions, Client Approval Settings, Workspace Root. Cross-client concern. Owns no runtime-lifecycle state.

The user navigates between panels manually. Cross-coupling is restricted to one explicit channel:
- **Chat Panel** consumes `clients.active_runtime_status` (read-only) to block input until status is `online`. This is a **read coupling** through the public DB-truth contract — not a UI-to-UI coupling.

No other implicit dependencies. No shared state stores between panels. No cross-panel function calls except via the service layer.

### 1.4 Workflow Order Differentiated by Client Type

- **Internal Clients (`internal_0`, `internal_2`, future `internal_1`):** Runtime-Launch precedes any productive work. Governance (Approval, Sessions) applies *on top* once a runtime is running.
- **External Clients (`external_1`, `external_2`):** Governance precedes any work. Runtime-Launch is **not in the External Client's workflow** — External clients consume runtimes that Internal clients (or operator-on-behalf-of) have launched. The operator must ensure a serving runtime exists before approving External access.

### 1.5 Dependency Direction — DTO-Mediated DB → Service → UI

**Architecture term:** *Dependency Inversion* applied to data flow, with explicit DTO mediation as the inversion point.

The dependency direction is one-way through the stack:

```
DB schema  →  Internal model  →  Service-layer UI-DTO  →  UI consumer
(authoritative)   (Pydantic, etc.)     (encapsulation         (renders, sends intents)
                                       boundary)
```

- DB schema changes propagate up only through deliberate UI-DTO updates.
- Internal Pydantic models may refactor freely; UI-DTO insulates the UI from those refactors.
- The UI never reaches across the boundary downward (no SQL, no direct EC table reads, no internal Pydantic model introspection).

**Critical refinement (Triangle Review, ChatGPT 2026-04-28; revised v0.3 with Target Architecture §3a, §13 alignment):** The encapsulation rule is **not** "the UI may only consume from M²". The rule is:

> **The UI may consume any service-layer endpoint (S1, S2, M²) — provided that endpoint exposes a curated, UI-stable DTO. The responsible service follows fachliche Zuständigkeit per Target Architecture §3a Rollenformel and §13 Migration Map:**
> - **S2 — Runtime Lifecycle:** profile lifecycle (`/heavy/load`, `/heavy/stop`), runtime status (`/heavy/status`), parameter resolution preview, KV-cache value persistence. S2 is "fachlicher Orchestrator, Runtime Lifecycle" per Target Architecture §3a.
> - **M² — Governance-Overlaid Views + Inference + Policy:** unified profile view (catalog plus governance overlay), `/execute` for chat/worker routing, cross-service bundles (governance assembly). M² is "Unified Entry Point, Flow + Policy" per Target Architecture §3a; "assembles data for Three Intelligences Review" per §10.
> - **S1 — Access/Governance Operations:** filesystem operations, pending request queue, approval workflows, sessions, workspace root management.

Service-zentralization in M² is **not** an end in itself — that would have made M² a proxy for Runtime Lifecycle without architectural benefit and would have contradicted Target Architecture §3a. The actual structural problem is **unmediated Pydantic-internal DTO leakage**, not service ownership.

### 1.6 Forward-Looking Contract

This document describes the **target state**, not necessarily the current code state. §5 ("UI Consumer Inventory") explicitly enumerates deviations.

### 1.7 Five Prohibitions Compliance

This Process Document is bounded by Target Architecture §8 ("Architectural Invariants — Five Prohibitions"). Every architectural decision herein has been checked against:

1. **M² must not define policy** — M² reads policy from MK; never writes. This Process Doc respects it: M² consumes `clients` table for approval flags, never writes them.
2. **MK must not route traffic** — MK governs; M² handles flow. Respected: no MK-side RPC endpoints proposed.
3. **Epoptis must not intervene** — observe only. Respected: telemetry deferred but never positioned as gating.
4. **CORDIS must not govern the system** — out of scope here.
5. **EC must not self-govern** — EC executes; Tier 1 governs. Respected: §1.1 (UI is Status-Reader, not Status-Owner) is the direct UI-side expression of this invariant.

Detailed conformance audit: §8.

### 1.8 Ownership Classification — MK Policy vs. EC Operational

Per Target Architecture §8 Invariante 1 ("M² must not define policy. Policy configs are MK-owned") and §6 ("System Governance: MK owns, M² enforces"), every persistent attribute in this Process Doc must be classified as either **policy** (MK-owned) or **operational** (EC-owned). The classification determines who may write the column, who reads at runtime, and where it physically lives.

**Policy attributes (MK-owned, MK Governance DB / `clients` table):**

| Attribute | Rationale |
|---|---|
| `clients.read_auto_approve` | Trust decision — operator-defined permission. |
| `clients.write_auto_approve` | Trust decision — operator-defined permission. |
| `clients.governance_authorized` | Permission grant. |
| `clients.worker_authorized` | Permission grant. |
| `clients.registry_authorized` | Permission grant. |
| `clients.policy_role` | Role assignment. |
| `clients.is_active` | Lifecycle decision. |
| `clients.workspace_root` (NEW) | Authority boundary — where the client may operate. Operator-defined. |

Writers: MK-side mechanics (operator via Governance Panel UI → S1 Access write → MK DB). M² **reads only** at runtime (e.g., for auto-approve decision in S1, for governance bundle assembly).

**Operational attributes (EC-owned, EC Registry DB / `runtime_instances` table):**

| Attribute | Rationale |
|---|---|
| `runtime_instances.runtime_profile_id` | Technical identifier. |
| `runtime_instances.model_id`, `model_display_name` | Model facts. |
| `runtime_instances.runtime`, `device` | Runtime/hardware facts. |
| `runtime_instances.max_seq_len`, `worker_context_limit` | Technical capacities. |
| `runtime_instances.kv_cache_budget_max_technical`, `kv_cache_budget_default`, `kv_cache_budget_min` (NEW) | Technical constraints. |
| `runtime_instances.max_context_max_technical`, `max_context_default`, `max_context_min` (NEW) | Technical constraints. |
| `runtime_instances.default_max_tokens`, `default_temperature` | Technical defaults. |
| `runtime_instances.worker_capable`, `worker_status` | Capability assessment results. Today operator-set via pump; target Assessment Center (Epoptis-near). |
| `runtime_instances.client_id` | Ownership reference. |

Writers: EC services (Registry CLI, Assessment Center in target state) and S2 Router (lifecycle state on `runtime_instances.runtime_status`, deprecated per OD-1).

**Per-Client Operational State (EC-owned, MK Governance DB / `clients` table — boundary case):**

| Attribute | Rationale |
|---|---|
| `clients.active_runtime_profile_id` (NEW) | Operational lifecycle state. Lives in `clients` table for join convenience but is **operational data**, not policy. |
| `clients.active_runtime_status` (NEW) | Operational lifecycle state. |
| `clients.active_runtime_since` (NEW) | Operational timestamp. |

Writers: S2 Router during lifecycle transitions (per OD-6 resolution). MK does not write these. The columns physically live in MK DB for foreign-key locality (`clients.slot_id` FK), but their **semantic ownership is operational**. This is a deliberate co-location, not a policy classification.

**Operator-Intent Boundary Case (UI Slider Values):**

| Attribute | Rationale |
|---|---|
| `runtime_instances.kv_cache_budget_ui_value` (NEW) | **Boundary case.** Stores the operator's last chosen slider value. Strictly read, this is an Operator-Intent Preference (policy-near), but it lives as a single value per profile (not a permission) and is constrained by technical bounds (operational). |
| `runtime_instances.max_context_ui_value` (NEW) | Same as above. |

**Resolution:** Treated as **operational** (EC-owned, written by S2 on debounced PUT from UI). Rationale: the value's effect is purely runtime-parameter selection, bounded by technical constraints in the same row. It does not grant rights, set trust levels, or define permission. Calling it "policy" would dilute the policy concept. The operator-intent character is reflected in the UI write-path (§3.2): UI sends intent, S2 persists the chosen value as part of normal runtime configuration.

**This boundary case is documented openly. If Triangle Review challenges this resolution, the alternative would be a separate `client_runtime_overrides` table in MK DB — at the cost of extra cross-DB join for every profile read.**

---

## 1.9 Encapsulation Boundary Map

This subsection makes the boundaries auditable. Each boundary is a hard line: violation = drift.

| Boundary | Below the line (hidden) | Above the line (exposed) | UI-stable DTO required? | Owner |
|---|---|---|---|---|
| **M² ↔ UI** | Inference logic, governance bundle assembly, EC DB queries (for unified view), MK DB queries, S5 dispatch | Wire DTOs from `/m2/api/profiles` (unified view), `/m2/execute` | YES | M² |
| **S1 Access ↔ UI** | Session storage internals, pending request queue, approval policy code | Wire DTOs from `/access/ops/*` | YES | S1 Access |
| **S2 Router ↔ UI** | Container lifecycle internals, Spark Agent IPC, health check loops, internal Pydantic models | Wire DTOs from `/router/api/heavy/{status,profiles,load,stop,resolve-preview}` and `/router/api/ollama/*` | **YES — currently violated, see §5.2 Group A** | S2 Router |
| **S2 Router ↔ M²** | Container lifecycle, Spark Agent IPC | Internal HTTP API for runtime facts (S2ProfilesClient and similar) | NO (server-internal) | S2 Router |
| **EC DB ↔ M² / S2** | Table schemas, column names, FK relationships, migrations | Result-set rows mapped to internal Python models | NO (server-internal) | EC Registry |
| **MK DB ↔ S1 Access / M²** | Table schemas, approval policy storage | Result-set rows | NO (server-internal) | MK Governance |
| **Spark Agent ↔ S2 Router** | Container runtime details, model loading, GPU state | Lifecycle events (`loading`, `online`, `error`) | NO (server-internal) | TBD — see OD-6 |

**Drift = boundary violation when a UI-stable DTO is required and absent.**

The drifts surfaced by Phase 4.3 are not "S2 access is forbidden" — that interpretation is too restrictive and contradicts Target Architecture (S2 is the rightful Runtime Lifecycle owner). The actual drifts are **unmediated Pydantic-internal DTO leakage** at the S2↔UI boundary plus **parallel truth sources** in the UI itself:

- Phase 4.3.A is a violation at *all* boundaries (M²↔UI, S1↔UI, S2↔UI) caused by stale identity in `config.js`.
- Phase 4.3.B is a violation at S2↔UI: `HeavyStatusResponse` (Pydantic-internal) leaked the field name `active_runtime` directly into UI consumption code without a UI-stable DTO mediating.
- Phase 4.3.C is a violation at M²↔UI in the read direction: UI rendered an internal-ID field instead of a UI-display field that the M²-DTO does provide (`display_name`).

These drifts are not bugs at the code level — they are **architectural deficits at the encapsulation boundary level**. Patches that don't address the boundary discipline will recur on the next refactor.

---

## 2. Entities

### 2.1 Client

A registered consumer of Gepetto services. Identified by a **slot ID** (Charter §3.3).

| Slot ID | Display Name | Type | Status (today) |
|---|---|---|---|
| `internal_0` | Gepetto_UI | Internal | Active |
| `internal_1` | ProArt | Internal | Reserved (not implemented) |
| `internal_2` | Spark | Internal | Active |
| `external_1` | Claude | External (via MCP) | Active |
| `external_2` | ChatGPT | External | Reserved (inactive) |
| `external_3` | (reserved) | External | Reserved |

**Storage:** MK Governance DB, table `clients`.

**Existing columns** (from Slice 1): `slot_id`, `display_name`, `governance_authorized`, `worker_authorized`, `registry_authorized`, `policy_role`, `read_auto_approve`, `write_auto_approve`, `is_active`.

**New columns required (this document):**
- `workspace_root` (TEXT, nullable) — per-client allowed filesystem root for read/write operations.
- `active_runtime_profile_id` (TEXT, nullable) — currently active runtime profile, if any.
- `active_runtime_status` (TEXT, enum: `offline`, `loading`, `online`, `stopping`, `error`) — lifecycle state of the client's runtime.
- `active_runtime_since` (TIMESTAMP, nullable) — when the current state was entered.

### 2.2 Profile (Runtime Profile)

A startable LLM configuration for a specific client. **Profiles are per-client**, not global. Each client has its own set of profiles.

**Storage:** EC Registry DB, table `runtime_instances`.

**Today (from Slice 2):** All 22 rows have `client_id = internal_2` (Spark). When ProArt becomes active, ProArt-specific profiles get added with `client_id = internal_1`. UI client (`internal_0`) does not own profiles — it consumes/displays them.

**Important refinement of NF2:** The "per-Client" semantics means profiles are **owned by** a client (the client that runs them), not that every client sees profiles differently. The UI displays all profiles relevant to the operator, regardless of which client owns them, but a profile can only be **started by** its owning client.

**Variable parameters per profile** (UI-adjustable, per-profile single value):
- `kv_cache_budget_ui_value` (NEW — current operator-chosen value)
- `max_context_ui_value` (NEW — current operator-chosen value)
- (potentially more, e.g., `temperature_ui_value` if applicable)

**Constraint columns per profile** (read-only, from technical reality):
- `kv_cache_budget_max_technical`, `kv_cache_budget_default`
- `max_context_default`, `max_context_max_technical`
- `kv_cache_budget_min` (NEW — slider lower bound)
- `max_context_min` (NEW — slider lower bound)

**Identity columns per profile:**
- `runtime_profile_id` (PK, e.g., `vllm-qwen14b-fp4`)
- `model_id` (HuggingFace canonical)
- `model_display_name` (sedcard, human-readable)
- `runtime` (`vllm`, `tensorrt`, `ollama`)
- `worker_capable` (boolean)
- `runtime_status` (per-profile lifecycle, see §2.4 for relationship to client-level status)

### 2.3 Worker Capability

A profile's `worker_capable` flag indicates the model **can** be used in worker mode.

**Setter (target state):** Assessment Center (Epoptis) automatically tests model+runtime+parser combinations and writes the flag to DB.

**Setter (current state):** Operator-set via Phase 1.4 pump from `worker_governance.yaml`. Assessment Center automation is forward-looking work (BL-XXX).

**Worker-binding to client:** A worker is **1:1 bound** to its owning client. There is no cross-client worker delegation. If `internal_2` (Spark) runs a worker-capable profile, that worker serves only `internal_2`.

**UI display:** Profile selector shows worker-capable profiles with a bee icon and "Worker" label.

### 2.4 Runtime Lifecycle (Client-Level)

This is the most important new contract element from NF1.

**Per Client, exactly one active runtime.** While `clients.active_runtime_status != 'offline'`, the UI blocks all start actions for that client.

**State transitions (per client):**
```
offline → loading → online → stopping → offline
                ↓
              error
```

**Who writes `clients.active_runtime_status`:**
- `loading`: written by S2 Router when accepting a `/runtime/load` request from UI.
- `online`: written by S2 Router (or Spark Agent reporting back?) when health check passes.
- `stopping`: written by S2 Router when accepting a `/runtime/stop` request.
- `offline`: written by S2 Router when stop completes (or container exits unexpectedly).
- `error`: written by S2 Router on failure paths.

**Open question (architecture decision):** Is `runtime_instances.runtime_status` (per-profile) still needed, or does `clients.active_runtime_status` (per-client) replace it? See §6 Open Decision OD-1.

### 2.5 Session (Read-Approval Session)

A time-bounded permission grant for read operations.

**Created by:** Operator approval of a Read Pending Request, OR automatically (if client has `read_auto_approve = true`).

**Properties:**
- `session_id` (UUID)
- `client_id` (FK to `clients`)
- `granted_at` (timestamp)
- `expires_at` (timestamp, granted_at + X hours)
- `workspace_root_at_grant` (snapshot of `clients.workspace_root` at grant time — see §4.4 for revocation logic)

**Storage:** MK Governance DB, table TBD (today possibly in S1 internal store — see Open Decision OD-2).

**Lifecycle:**
- **Active:** `now < expires_at` AND `clients.workspace_root` matches `workspace_root_at_grant`.
- **Expired:** `now >= expires_at`. Auto-cleanup or manual.
- **Revoked:** Operator action OR `clients.workspace_root` change (see §4.4).

### 2.6 Pending Request

A queued operation awaiting operator approval.

**Two types:**
- **Read Session Request:** Client wants a Read Session. On approve → Session is created (§2.5). On deny → request closed.
- **Write Operation Request:** Client wants to perform a single write operation (file write, delete, etc.). On approve → operation executes. On deny → request closed.

**Auto-approve:** If `clients.read_auto_approve = true`, Read Session Requests skip pending and create Sessions directly. If `clients.write_auto_approve = true`, Write Operation Requests skip pending and execute directly.

**Storage:** TBD (see Open Decision OD-2 — same table as Sessions, or separate?)

**Properties (write request):**
- `request_id` (UUID)
- `client_id` (FK)
- `operation_type` (e.g., `write`, `delete`)
- `target_path` (filesystem path, must be within current `clients.workspace_root`)
- `payload` (operation-specific data)
- `correlation_id` (for client-side tracking)
- `created_at`, `status` (`pending`, `approved`, `denied`, `executed`, `failed`)

### 2.7 Workspace Root (per Client)

A per-client filesystem root. All read/write operations performed for or on behalf of this client must resolve within this root.

**Storage:** `clients.workspace_root` (NEW column).

**Purpose:** Operator-controlled authority boundary. Distinct from MCP-Adapter bootstrap path (e.g., `D:\Lab` in `claude_desktop_config.json`) which is a client-side anchor for relative path resolution. **Server-side authority always wins.**

**Mutation:** Operator changes via Governance Panel UI. On change:
1. UI sends intent to backend (`PUT /access/ops/clients/{slot_id}/workspace`).
2. Backend updates `clients.workspace_root`.
3. Backend revokes all active Sessions for this client (NF: §4.4).
4. UI refreshes Active Sessions list (next poll cycle reflects revocation).

---

## 3. Datenfluss-Verträge (Data Flow Contracts)

This section enumerates every cross-component data flow with explicit producer/consumer/storage attribution.

### 3.1 Read paths (UI consumes, no writes)

| What | Source DB column(s) | Wire endpoint | UI consumer file | Notes |
|---|---|---|---|---|
| Profile list (display) | `runtime_instances.{runtime_profile_id, model_id, model_display_name, runtime, worker_capable, runtime_status}` | `GET /m2/api/profiles` | `runtime-launch-panel.js:pollDiscovery` (caches `unifiedProfiles`) | Charter §11 unified profile DTO. |
| Active runtime status (per client) | `clients.{active_runtime_status, active_runtime_profile_id}` | `GET /router/api/clients/{slot_id}/status` (NEW S2 endpoint, with UI-stable DTO) | `chat-view.js:pollStatus` | Replaces today's `/api/heavy/status` for client-level status. S2 is rightful owner per Target Architecture. |
| KV-cache UI value (per profile) | `runtime_instances.kv_cache_budget_ui_value` | Part of `/m2/api/profiles` row | `runtime-launch-panel.js` slider initial value | Slider renders min..max_technical, position = ui_value. |
| Pending Requests | (TBD, see OD-2) | `GET /access/ops/pending` | `governance-panel.js:listPending` | Drift-quelle Phase 4.3.A. |
| Active Sessions | (TBD, see OD-2) | `GET /access/ops/sessions/list` | `governance-panel.js` | |
| Client Approval Settings | `clients.{slot_id, display_name, read_auto_approve, write_auto_approve, is_active}` | `GET /access/ops/clients` | `governance-panel.js` (settings tab) | Inactive clients shown grayed out. |
| Workspace Root (current) | `clients.workspace_root` (per client of UI session) | `GET /access/ops/workspace/current` | `governance-panel.js` | |

### 3.2 Write paths (UI sends intent, backend writes)

| What | UI intent action | Wire endpoint | Backend writer | DB column(s) updated |
|---|---|---|---|---|
| Start Profile | "Start" button in Runtime-Launch | `POST /router/runtime/load` (existing) | S2 Router | `clients.active_runtime_status` → `loading`; `clients.active_runtime_profile_id` → profile_id |
| Stop Profile | "Stop" button in Runtime-Launch | `POST /router/runtime/stop` (existing) | S2 Router | `clients.active_runtime_status` → `stopping` → `offline` |
| Update KV-cache UI value | Slider commit (debounced) | `PUT /router/api/profiles/{profile_id}` (NEW S2 endpoint, with UI-stable DTO) | S2 Router | `runtime_instances.kv_cache_budget_ui_value` |
| Approve Pending Request | "Approve" click | `POST /access/ops/pending/{id}/approve` (existing) | S1 Access | Pending status → `approved`; if Read → Session created; if Write → operation executed |
| Deny Pending Request | "Deny" click | `POST /access/ops/pending/{id}/reject` (existing) | S1 Access | Pending status → `denied` |
| Update Client Auto-Approve flags | Checkbox toggle | `PUT /access/ops/clients/{slot_id}` (existing) | S1 Access | `clients.read_auto_approve` or `clients.write_auto_approve` |
| Set Workspace Root | Workspace input + Save | `POST /access/ops/workspace/set` (existing) | S1 Access | `clients.workspace_root` + revoke active sessions |

### 3.3 Backend-internal data flows (no UI involvement)

| What | Producer | Consumer | Mechanism |
|---|---|---|---|
| Runtime status updates from Spark Agent | Spark Agent (health check / lifecycle event) | S2 Router | HTTP callback or polling — TBD |
| Worker assessment results | Assessment Center (Epoptis, future) | EC Registry | DB write to `runtime_instances.worker_capable` |
| Governance Bundle assembly (Worker run) | M² `assemble_governance_bundle` | S5 Worker (in HTTP request body) | Reads from MK clients + EC runtime_instances at request time |
| Auto-approve check (Read/Write request) | S1 Access | S1 Access (internal) | Reads `clients.read_auto_approve` / `write_auto_approve` |

---

## 4. Workflows

### 4.1 Internal Client — Runtime Start Workflow

**Actors:** Operator (via UI), Gepetto-UI (`internal_0`), S2 Router, Spark Agent, Spark.

**Pre-conditions:** Target client (e.g., `internal_2`) has `active_runtime_status = 'offline'` in DB.

**Steps:**
1. Operator opens Runtime-Launch Panel.
2. UI reads `runtime_instances` (filtered by `client_id = internal_2`) and `clients.active_runtime_status` for `internal_2`. UI is enabled because status is `offline`.
3. Operator selects Profile X, adjusts variable parameters (KV-cache slider, max_context). UI updates `runtime_instances.kv_cache_budget_ui_value` for Profile X via debounced PUT to S2 (`PUT /router/api/profiles/{profile_id}`).
4. Operator clicks Start. UI sends `POST /router/api/heavy/load` with `{profile_id: X, client_id: internal_2}`.
5. S2 Router validates: client status is `offline`, profile X is owned by `internal_2`. If not → 409 Conflict.
6. S2 Router writes `clients.active_runtime_status = 'loading'`, `clients.active_runtime_profile_id = X`. Sends start command to Spark Agent.
7. UI polling sees `loading` → renders status badge in Chat Panel as "Loading...". Chat input remains disabled.
8. Spark Agent reports back when health check passes. S2 Router writes `clients.active_runtime_status = 'online'`.
9. UI polling sees `online` → renders status as "Ready: Profile X". Chat input enabled.

**Failure paths:** Container fails to start → S2 Router writes `error`. Health check timeout → S2 Router writes `error`. UI shows error state.

### 4.2 Internal Client — Chat Workflow

**Pre-condition:** Target client has `active_runtime_status = 'online'`.

**Steps:**
1. Operator opens Chat Panel.
2. UI reads `clients.active_runtime_status` and `clients.active_runtime_profile_id` for `internal_2`. Status is `online` → input enabled.
3. UI looks up profile metadata in cached `unifiedProfiles` (from §3.1 Profile list read path) to get `runtime`, `model_id`, `worker_capable`.
4. Operator types message + clicks Send. UI sends `POST /m2/execute` with `{message, model_id, runtime, mode: 'chat'}`.
5. M² routes via existing logic (Charter §3.5, §6).
6. Response flows back, rendered in Chat Panel.

### 4.3 External Client — Read Session Workflow

**Actors:** External Client (e.g., Claude via MCP, slot `external_1`), Gepetto-UI (operator-side), S1 Access.

**Pre-condition:** Client has `is_active = true`. Client may or may not have `read_auto_approve = true`.

**Steps:**
1. External Client connects to MCP adapter. Adapter authenticates via `X-Client-Id: external_1`.
2. External Client requests a Read operation (e.g., `access_read_preview`).
3. S1 Access receives request, checks `clients.read_auto_approve` for `external_1`:
   - **If `true`:** Read Session is created automatically. Operation executes. Response returned.
   - **If `false`:** Pending Request created. External Client receives `202 Pending` with `request_id`. Operation is queued.
4. **(Pending path)** Operator opens Governance Panel → Pending Requests tab.
5. UI reads pending list via `GET /access/ops/pending`, renders.
6. Operator clicks "Approve" on the request. UI sends `POST /access/ops/pending/{id}/approve`.
7. S1 Access creates Read Session (`expires_at = now + X hours`), executes operation, returns result.
8. External Client polls/receives the result.
9. Subsequent reads from same client within session window: skip pending, use active session.

### 4.4 External Client — Write Operation Workflow

**Pre-condition:** Client has `is_active = true`. Client may or may not have `write_auto_approve = true`.

**Steps:**
1. External Client requests a Write operation.
2. S1 Access creates Pending Request (Write type). Operation is **not executed** yet — it's queued with payload.
3. **If `write_auto_approve = true`:** S1 Access immediately approves and executes itself.
4. **If `false`:** Pending Request appears in Governance Panel. Operator approves → S1 Access executes the queued operation. Operator denies → request closed, no execution.
5. External Client receives `202 Pending` initially, then polls (or receives webhook?) for completion.

**Open: webhook vs. poll for external clients.** Today the architecture uses polling; webhook integration is forward-looking.

### 4.5 Workspace Root Change Workflow

**Steps:**
1. Operator opens Governance Panel → Workspace Root section.
2. UI reads current `clients.workspace_root` for the operator's UI client (`internal_0`) **and** for any client whose workspace can be set (TBD: per-UI or per-managed-client).
3. Operator changes value, clicks Save. UI sends `POST /access/ops/workspace/set` with `{client_id, new_root}`.
4. S1 Access validates path (exists, accessible). Updates `clients.workspace_root`.
5. S1 Access enumerates active Sessions for this client. For each:
   - Compares `session.workspace_root_at_grant` to new value.
   - If different: revokes session (status → `revoked`).
6. Active Sessions UI list reflects revocations on next poll.

---

## 5. UI Consumer Inventory — Verified Code State

This section is the **verified inventory** of the UI consumer layer against the principles of §1. Each row maps a UI consumer file to its backend endpoint, the encapsulation boundary it crosses, and any boundary violation found.

**Methodology:** Every UI service client (`m2-client.js`, `access-client.js`, `heavy-client.js`) was read in full. Backend wire DTOs (`runtimes_schema.py`, M² `_build_profiles_from_registry`) were cross-referenced. Boundary verdicts are derived from §1.9 Boundary Map.

### 5.1 Inventory Table

| Source | Endpoint called | Boundary | DTO mediation? | Field shape | Verdict |
|---|---|---|---|---|---|
| `m2-client.js:execute` | `POST /m2/execute` | M²↔UI | Documented JSDoc DTO | Send: `{message, runtime, model_id, max_tokens?, messages?}`; Receive: WorkerResult or chat response | **OK** — boundary respected. Drift Phase 4.3.B is at the *caller* (`chat-view.js`) not at the client. |
| `m2-client.js:getProfiles` | `GET /m2/api/profiles` | M²↔UI | Documented JSDoc DTO | Receive: `[{model_id, display_name, runtime_profile_id, runtime_status, capabilities, worker_ready, governance_status, ...}]` | **OK** — unified DTO, M² is sole authority per WP 3.3ax intent. |
| `m2-client.js:getHealth` | `GET /m2/health` | M²↔UI | Minimal DTO | Receive: `{status, worker_models_loaded}` | **OK** |
| `heavy-client.js:getProfiles` | `GET /router/api/heavy/profiles` | S2↔UI | Pydantic `HeavyProfilesResponse` leaks through | Receive: `{profiles: [{id, runtime, display, model_name, max_seq_len, capabilities}]}` | **VIOLATION (Group B): Parallel truth source.** UI uses both this *and* `m2Client.getProfiles()` simultaneously. Per §1.2, only one catalog truth allowed. M²-unified is the right one (governance overlay). This S2 endpoint should not be UI-consumed. (S2 may expose it for server-internal use.) |
| `heavy-client.js:getStatus` | `GET /router/api/heavy/status` | S2↔UI | Pydantic `HeavyStatusResponse` leaks through (no UI-stable DTO) | Receive: `{state, active_profile_id, active_runtime, since, last_error, activity, health_checks, warnings}` | **VIOLATION (Group A): Pydantic-internal field leak.** S2 is rightful Runtime-Status owner per Target Architecture. Fix: introduce UI-stable DTO at S2 (`RuntimeStatusUiDto`) mediating Pydantic-internal `HeavyStatusResponse`. UI consumes the DTO, not the Pydantic model. Phase 4.3.B drift root cause. |
| `heavy-client.js:resolvePreview` | `POST /router/api/heavy/resolve-preview` | S2↔UI | Pass-through to Spark Agent, no UI-stable DTO | Receive: `{validated, warnings[], effective_launch, agent_down?}` | **VIOLATION (Group A): No UI-stable DTO.** S2 is rightful owner; needs DTO mediation. |
| `heavy-client.js:load` | `POST /router/api/heavy/load` | S2↔UI | Pydantic `HeavyLoadRequest/Response` (JSDoc and Pydantic disagree on response shape) | Send: `{profile_id, overrides?}`; Receive: `{ok, message}` per Pydantic; JSDoc claims `{status: "accepted", profile_id}` | **VIOLATION (Group A): Pydantic leak + DTO drift.** S2 is rightful owner. Fix: UI-stable DTO at S2. |
| `heavy-client.js:stop` | `POST /router/api/heavy/stop` | S2↔UI | Pydantic `HeavyStopResponse` | Receive: `{ok, was_running, was_cancelled}` | **VIOLATION (Group A): No UI-stable DTO.** S2 is rightful owner. Fix: UI-stable DTO at S2. |
| `heavy-client.js:ollama*` (4 endpoints) | `GET/POST /router/api/ollama/*` | S2↔UI | Minimal DTOs | Various | **OK in current architecture.** Charter §8 says Ollama is a separate service-lifecycle concern; S2 is rightful owner. DTOs are minimal enough that drift risk is low, but for consistency with Group A fix, Ollama endpoints should also get UI-stable DTOs in the same migration. |
| `access-client.js:listPending`, `getPending`, `approvePending`, `rejectPending` | `GET/POST /access/ops/pending/*` | S1↔UI | Wire DTOs documented in JSDoc | Various | **OK** — clean S1 boundary. Drift Phase 4.3.A is at *header* level (config.js client identity), not at client class. |
| `access-client.js:readPreview` | `POST /access/access_read_preview` | S1↔UI | DTO documented | Send: `{path, lines}`; Receive: `{path, content, lines_returned}` | **OK** |
| `access-client.js:getWorkspaceCurrent`, `setWorkspaceRoot` | `GET/POST /access/ops/workspace/*` | S1↔UI | DTO documented | Various | **OK on boundary, but storage location (`clients.workspace_root`) is target — see OD on storage migration.** |
| `access-client.js:getSessionsList`, `revokeSession` | `GET/POST /access/ops/sessions/*` | S1↔UI | DTO documented | Various | **OK on boundary.** Storage details TBD, see OD-2. |
| `access-client.js:getSessionRequests`, `approveSessionRequest`, `denySessionRequest` | `GET/POST /access/ops/sessions/requests/*` | S1↔UI | DTO documented (`{target_client_id}`) | Various | **OK on boundary.** Sessions vs. Pending unification question — OD-2. |
| `access-client.js:getClientSettings`, `updateClientSettings` | `GET/PUT /access/ops/clients/*` | S1↔UI | DTO documented | Receive: `[{client_id, read_auto_approve, write_auto_approve, ...}]`; Send: `{read_auto_approve, write_auto_approve}` | **OK** |
| All clients (header) | All requests | M²/S1/S2 ↔ UI | `X-Client-Id` header from `config.js` | `clientId: "gepetto_ui"` (pre-Slice-1) | **VIOLATION 7: Identity drift.** Identity sent across all boundaries does not match Slice 1 slot model. Phase 4.3.A. |

### 5.2 Boundary Violation Summary

Seven distinct violations identified. **Note (post-Triangle-Review correction 2026-04-28):** Group A was previously framed as "Direct S2↔UI access is violation". Per ChatGPT's Triangle Review and Target Architecture, S2 is the rightful UI-facing Runtime Lifecycle owner *provided* it exposes UI-stable DTOs. Group A is therefore re-interpreted: the violation is **unmediated Pydantic-internal DTO leakage**, not service ownership.

**Group A — Unmediated Pydantic-internal DTO leakage at S2↔UI (Violations 1, 3, 4, 5, 6):** S2 Router exposes `HeavyProfilesResponse`, `HeavyStatusResponse`, `HeavyLoadRequest/Response`, `HeavyStopResponse`, etc. as direct Pydantic models, with internal field names propagating verbatim to UI consumers. There is no UI-stable DTO layer at S2. When the Pydantic model is refactored (e.g., `runtime` → `active_runtime`), the UI breaks.

**Architecture implication:** The fix is not "move all S2 endpoints to M²". The fix is **introduce a UI-stable DTO layer at S2** (or a thin DTO module mediating `HeavyStatusResponse` → `RuntimeStatusUiDto` for UI consumption). Service ownership stays correct: S2 owns Runtime Lifecycle, M² owns Inference + Policy + Cross-Service Bundles, S1 owns Access/Governance.

**Group B — Parallel truth sources for profile catalog (Violation 2):** The UI maintains two parallel profile catalogs simultaneously. `runtime-launch-panel.js:188` calls `heavyClient.getProfiles()` (raw S2 view, no governance overlay), `runtime-launch-panel.js:510` calls `m2Client.getProfiles()` (unified view with overlay). Both populate UI state. The `m2-client.js` source comment explicitly claims "M2Client.getProfiles() is the sole profile source for UI (WP 3.3ax)" — this is contradicted by the actual code. Per §1.2 (Single Source of Truth), this is forbidden.

**Architecture implication:** The unified-profile view from M² is the right truth (it includes governance overlay, worker readiness, capabilities). `heavyClient.getProfiles()` should be removed from UI-side use. S2 may continue to expose `/api/heavy/profiles` for server-internal consumption (e.g., M² calling S2 to aggregate facts), but the UI should consume only M²'s unified view for catalog purposes.

**Group C — Pre-Slice-1 identity (Violation 7):** UI sends `gepetto_ui` as `X-Client-Id` against backends that expect `internal_0`. All 16 endpoints across all three clients are affected. This is the simplest violation — one config value — but it propagates everywhere.

### 5.3 Verified DB-Truth Coverage

For each §2 entity, what's already in DB (verified in `runtime_instances`-schema and Slice-1-`clients`-schema) versus what's missing:

| Entity | Verified in DB today | Missing |
|---|---|---|
| **Client** (§2.1) | `slot_id`, `display_name`, `governance_authorized`, `worker_authorized`, `registry_authorized`, `policy_role`, `read_auto_approve`, `write_auto_approve`, `is_active` | `workspace_root`, `active_runtime_profile_id`, `active_runtime_status`, `active_runtime_since` |
| **Profile** (§2.2) | `runtime_profile_id`, `model_id`, `model_display_name`, `runtime`, `device`, `max_seq_len`, `worker_capable`, `worker_status`, `worker_context_limit`, `default_max_tokens`, `default_temperature`, `runtime_status`, `client_id`, KV-cache constraints (`kv_cache_budget_default`, `kv_cache_budget_max_technical`, etc.), context constraints | `kv_cache_budget_ui_value`, `max_context_ui_value`, slider lower bounds (`kv_cache_budget_min`, `max_context_min`) — these are what NF2 introduced as new |
| **Worker Capability** (§2.3) | `worker_capable` (column), automatic Assessment Center setter (forward-looking) | Assessment Center automation is BL-XXX, not in scope here |
| **Runtime Lifecycle** (§2.4) | Per-profile `runtime_status` only | Per-client `active_runtime_status` (NEW per NF1) |
| **Session** (§2.5) | Storage TBD — needs S1 Access archeology before claim | Storage location, schema |
| **Pending Request** (§2.6) | Storage TBD — see OD-2 | Storage schema |
| **Workspace Root** (§2.7) | Stored somewhere in S1 Access (not verified; possibly process-local) | Move to `clients.workspace_root` |

### 5.4 Wire DTO Stability Assessment

The UI-stable DTO contract called for in §1.5 does not exist as a deliberate artifact. Two near-DTOs exist with mixed properties:

**M² Unified Profile DTO** (M² `_build_profiles_from_registry`, hand-built dict):
- **Stability:** Built by hand in M² code, with comment "DTO fields kept stable for UI compatibility". This is a deliberate stability claim.
- **Limitation:** Not a Pydantic model, not validated at the wire. Field renames are easy to miss. UI receives `display_name` (not `model_display_name`), reflecting a deferred Slice 4 rename decision.
- **Verdict:** Closest to a UI-stable DTO that the codebase has. Should be the model for other endpoints.

**S2 Heavy Status DTO** (`HeavyStatusResponse` Pydantic model):
- **Stability:** Pydantic-internal field names exposed directly to UI. Renames cascade visibly.
- **Verdict:** Anti-pattern for §1.5. Should not be UI-facing in target architecture; should be M²-internal only, with M²-built UI-DTO above it.

### 5.5 Implementation Gap Summary (Process-Doc-View)

Updated from prior speculative version with verified facts:

| Process Element | Today's Code (Verified) | Gap |
|---|---|---|
| **§1.1 UI Status-Reader** | UI has its own state machines (`runtimeStates`, `lastStatus`, `overrideState`). Mirrors backend state, sometimes authoritatively. | Migrate UI to pure read consumption from DB-backed endpoints. Eliminate UI-side state machines that own truth. |
| **§1.5 DTO-Mediated DB→Service→UI** | UI calls S2 Router directly for runtime lifecycle. S2 has no UI-stable DTO layer — Pydantic models leak through. Identity (`gepetto_ui`) is pre-Slice-1. Two parallel profile sources alive. | Introduce UI-stable DTO layer at S2 (for runtime lifecycle). M² UI-stable DTO layer also needed. Migrate identity to slot model. Eliminate the `heavyClient.getProfiles()` call site from UI; M² unified is the catalog truth. |
| **§1.9 M²↔UI Boundary** | DTO is hand-built dict; no Pydantic discipline. `unifiedProfiles` is a stable contract by convention only. | Formalize a UI-stable DTO layer at M² (e.g., `Gepetto/M2/dtos/ui/`). Endpoints affected: `/m2/api/profiles`, `/m2/execute`. |
| **§1.9 S2↔UI Boundary** | Pydantic-direct exposure. Field renames break UI. | Introduce UI-stable DTO layer at S2 (e.g., `Gepetto/EC/router/dtos/ui/`). Endpoints affected: all `/router/api/heavy/*` and `/router/api/ollama/*`. |
| **§2.1 New Client Columns** | `workspace_root`, `active_runtime_profile_id`, `active_runtime_status`, `active_runtime_since` do not exist. | Schema migration. |
| **§2.2 Per-Client Profiles** | All 22 profiles have `client_id = internal_2` (Phase 1.1 backfill). UI does not filter by client. | UI client-aware filtering when ProArt comes online. |
| **§2.2 KV-cache UI value persistence** | `kv_cache_budget_ui_value` does not exist. UI overrides are session-only (browser RAM). | Schema migration + UI write path. |
| **§2.4 Client-level Runtime Status** | Does not exist. Per-profile `runtime_status` is the only signal. | New schema + backend writers. Per OD-1, decide if per-profile status is kept or collapsed. |
| **§2.7 Workspace Root** | In S1 Access state (not DB) — needs verification of storage. | Move to `clients.workspace_root`, per-client. UI extension to manage per-client workspaces. |
| **§3.1 UI Read Paths** | Mixed: M² for unified profiles, S2 for heavy profiles+status, S1 for governance. Two profile sources active simultaneously (Group B). S2-side DTOs leak Pydantic internals (Group A). | Eliminate UI-side use of `heavyClient.getProfiles()` (Group B fix). Introduce UI-stable DTO layer at S2 for `/api/heavy/{status,load,stop,resolve-preview}` (Group A fix). Add `/router/api/clients/{slot_id}/status` (NEW, with UI-stable DTO). |
| **§3.2 UI Write Paths** | Identity `gepetto_ui` everywhere (Group C). | Migrate to `internal_0`. |
| **§4.1 Runtime Start with KV-cache** | Override commit at start only, no persistence. | Persist to `kv_cache_budget_ui_value` on slider commit (debounced). Implies new write endpoint at M² level. |
| **Worker assessment automation** | `worker_capable` operator-set via Phase 1.4 pump. | Forward-looking — BL-XXX (Assessment Center). |

---

## 6. Open Architecture Decisions

These items have been resolved or refined through Triangle Review (2026-04-28). Code will not be written for these paths until decided.

### OD-1: Per-profile vs. Per-client runtime status — RESOLVED (Triangle Review 2026-04-28)

**Decision:** Per-Client status (`clients.active_runtime_status`) is the **authoritative live truth**. Per-Profile `runtime_instances.runtime_status` becomes **diagnostic/historical only** (last-known-state, not used for live UI gating).

**Rationale:** Both reviewers (ChatGPT, Gemini) independently arrived at this conclusion. ChatGPT: "Ziel: clients.active_runtime_status = aktuelle Wahrheit; runtime_instances.runtime_status = optionaler letzter bekannter Profilzustand / diagnostisch / deprecated." Gemini: "Collapse auf Per-Client. Der Status pro Profil ist reines Logging/Historie."

**Consequence:** UI consumes only per-client status for gating decisions. Per-profile `runtime_status` may be exposed in profile catalog DTOs as a historical hint, but does not drive UI behavior. Phase 4.3.E `Qwen3-30B-A3B-FP4` "stuck in loading" symptom has a clear treatment: per-profile status update path is no longer load-bearing; per-client transitions become the canonical lifecycle.

### OD-2: Sessions and Pending Requests — one table or two?

**Question:** Are Read-Session-Requests and Write-Operation-Requests stored in:
- **Variant A:** One unified `pending_requests` table with `request_type` column, plus separate `sessions` table for granted Read sessions.
- **Variant B:** Two separate tables (`pending_session_requests`, `pending_write_operations`), plus `sessions`.
- **Variant C:** One table for everything, with status tracking the lifecycle (`pending` → `approved` → `session_active` for reads; `pending` → `executed` for writes).

**Today:** Unverified. S1 Access has internal store. Possibly already SQLite-backed but schema not documented in this scope.

**Triangle Review consensus (2026-04-28):** Both reviewers explicitly defer this — ChatGPT: "Vor Entscheidung braucht ihr einen kurzen S1-Archaeology-Scan. Dann erst Schema-Entscheidung. Ich würde das nicht in den aktuellen BL-046-Fix mischen. Das ist ein eigener AP in einem Governance-Consumer-Slice."

**Status:** Open. Resolution requires S1 code archeology in BL-051. Out of scope for v1 closure.

### OD-3: External Client Async Result Delivery

**Question:** Today an External Client receives `202 Pending` and presumably polls. Is this acceptable, or do we need webhook callbacks?

**Argument for polling:** Simple, no backchannel infrastructure.
**Argument for webhooks:** Faster operator-to-client feedback, lower polling load.

**Status:** Open. Lower priority — not raised by either reviewer as critical.

### OD-4: Profile Per-Client Semantics — RESOLVED (Triangle Review 2026-04-28)

**Decision:** **Strict per-client profile rows.** Each client owns its profile rows directly. ProArt-specific profiles (when `internal_1` activates) get their own rows with `client_id = internal_1`. No shared catalog with overrides.

**Rationale:** Operator's stated intent (NF1: "Profile sind später pro Client... eigene Profile pro Client... eigenständig startbar"). ChatGPT supports: "Strict behalten. Nicht wieder in Katalog+Overrides fliehen. Das wäre in dieser Phase zu schlau für seinen eigenen Nutzen."

**Note on Gemini's veto:** Gemini argued for Shared Catalog, claiming profile duplication is a relational anti-pattern. This argument does not apply to the operator's actual hardware reality: ProArt (RTX 5090, x86_64) and Spark (DGX GB10, ARM64) have **non-overlapping** profile sets due to different quantization tooling, memory profiles, and runtime support. There is no large-scale duplication to optimize away. Gemini's recommendation is rejected on factual grounds.

**Consequence:** `runtime_instances.client_id` is the authoritative ownership column. UI must filter by client when displaying. ProArt rollout creates new rows, not catalog views.

### OD-5: KV-cache UI value persistence — RESOLVED (consequence of OD-4)

Per OD-4 (Strict), per-profile single value is sufficient. Column `kv_cache_budget_ui_value` lives on `runtime_instances`. No separate per-client override table needed.

### OD-6: Who writes `clients.active_runtime_status` — S2 Router or Spark Agent?

**Question:** When Spark Agent observes container health changes, who updates DB?

- **Option α:** Spark Agent writes directly to MK DB (cross-DB write across network).
- **Option β:** Spark Agent reports to S2 Router, S2 Router writes (single DB writer).

**Argument α:** Spark Agent is closer to ground truth, less latency.
**Argument β:** Single writer prevents race conditions. Cross-DB writes from Spark to ProArt are an architectural smell (network DB writes).

**Status:** Open. Architecture preference, defer to BL-051 detailed design.

### OD-7: UI-Stable DTO Layer — REVISED (Triangle Review 2026-04-28)

**Original framing:** "M² as sole UI boundary, with Pydantic DTO layer in `Gepetto/M2/dtos/ui/`."

**Revised framing per ChatGPT:** UI-stable DTO discipline applies at **every** UI-facing service, not just M². The boundary location follows domain ownership:

- **M² UI-DTOs** (in `Gepetto/M2/dtos/ui/`): for `/m2/api/profiles` (unified view), `/m2/execute` responses.
- **S2 UI-DTOs** (in `Gepetto/EC/router/dtos/ui/` or equivalent): for `/router/api/heavy/*` (status, profiles, load, stop, resolve-preview), `/router/api/ollama/*`, future `/router/api/clients/{slot_id}/status`, `/router/api/profiles/{profile_id}` (KV-cache update).
- **S1 UI-DTOs**: existing `/access/ops/*` endpoints already approximate this, but should be formalized as Pydantic models in a dedicated DTO module.

**Sub-Q7.1:** Does each service get its own DTO module, or is there a shared cross-service DTO library? Reviewer input: ChatGPT did not address; Gemini "ABSOLUTES JA" to DTO layer concept but without location specificity. Mirko's call.

**Sub-Q7.2:** Pydantic models or hand-built dicts? M²'s current `_build_profiles_from_registry` is hand-built ("DTO fields kept stable for UI compatibility" comment). Pydantic gives stronger validation but adds verbosity. Recommendation: Pydantic for new DTOs, migrate hand-built ones over time.

**Status:** Architecturally accepted (DTO layer is required). Specifics deferred to BL-051 detailed design.

### OD-8: HeavyClient Lifecycle — REVISED (Triangle Review 2026-04-28)

**Original framing:** "Deprecate / Repurpose / Internal-only" — assumed M² absorbs S2 endpoints.

**Revised framing:** Since S2 remains the rightful UI-facing Runtime owner (per OD-7 revision), `heavy-client.js` does **not** disappear. It evolves:

- **Stays:** S2 endpoints for runtime lifecycle (`status`, `load`, `stop`, `resolve-preview`).
- **Goes:** `heavyClient.getProfiles()` is removed from UI use — M² unified profiles is the catalog truth (Group B fix).
- **Stabilized:** All remaining endpoints get UI-stable DTOs at S2 (Group A fix). `heavy-client.js` consumes the DTOs, not the Pydantic models.
- **Possibly renamed:** `heavy-client.js` → `runtime-client.js` (cosmetic, reflects ownership clarity).

**Status:** Resolved at architecture level. Implementation detail (rename or not) deferred to BL-051.

---

## 7. Triangle Review Questions and Resolutions

Priority questions for ChatGPT and Gemini, with resolution status:

**Q1 (Leitprinzipien):** Are §1.1 (UI Status-Reader), §1.2 (DB Single Source of Truth), §1.3 (Decoupled Panels), §1.4 (Workflow Order) correct as non-negotiable principles, or do you see legitimate exceptions? — **RESOLVED:** Both reviewers approve. Gemini "100% APPROVED". §1.5 refined per ChatGPT (DTO mediation, not service centralization).

**Q2 (Per-client Profiles, OD-4):** Does the "Strict per-client profile rows" model scale? — **RESOLVED:** Strict confirmed. Gemini's veto rejected on factual grounds (ProArt/Spark non-overlapping hardware).

**Q3 (Per-client Runtime Status, OD-1):** Should `runtime_instances.runtime_status` be kept alongside `clients.active_runtime_status`, or collapsed? — **RESOLVED:** Per-Client live truth, Per-Profile diagnostic only.

**Q4 (Sessions/Pending Schema, OD-2):** What's the cleanest schema for Pending + Sessions? Code archeology of S1 Access needed before deciding. — **DEFERRED:** Both reviewers concur. Resolution in BL-051.

**Q5 (Status Writer, OD-6):** Spark Agent direct DB-write or S2 Router as single writer? — **DEFERRED:** Lower priority. Resolution in BL-051.

**Q6 (Re-do vs. Patch — RESOLVED, Triangle Review 2026-04-28):** Both reviewers converged on **Path α′ + γ** (Stabilization patch on current branch + new BL for full UI Consumer Refactor). Path β (full in-branch scope extension) explicitly rejected by both for branch-aging risk.

**Path α′ — Minimal Stabilization Patch (current branch, this session or next):**

Scope (per ChatGPT's sharpening):
- 4.3.A: `config.js` `gepetto_ui` → `internal_0`. Group C fix.
- 4.3.B: Quick-Fix variant — UI reads `?.active_runtime || ?.runtime` fallback at the call site, OR field-rename minimal sweep. Not a DTO-layer introduction.
- 4.3.C: Display-name lookup in renderer using existing `unifiedProfiles` cache.
- **D, E, F deferred to BL-051**: not Smoke-blockers. ChatGPT explicit: "D/E/F nur, wenn sie unmittelbare Smoke-Blocker sind, nicht als Architekturumbau."
- Effort: ~1 session.
- Outcome: Smoke 3 + 5 PASS. System runs. Charter v0.8.0 explicitly acknowledges UI consumer gap as deferred to BL-051.

**This revises operator decision 2026-04-28** ("alle sechs Sub-Items in BL-046 mit fixen, vollständige Closure"). Both reviewers independently recommended dropping D/E/F from v1 closure. D/E/F are architectural items (Health-endpoint design, runtime_status state-path diagnosis, M² Bundle observability) that belong in the Consumer Refactor scope where their root causes get addressed properly.

**Branch closure (per ChatGPT):**
> BL-046 closes backend DB-truth migration. UI consumer process contract identified and deferred to BL-051. Known residual debt: UI DTO boundary + runtime lifecycle ownership.

**Path γ — New BL for UI Consumer Boundary Refactor (`BL-051`):**

Scope (this Process Document as authoritative spec):
- DTO layer at S2 (Group A fix): UI-stable DTOs for `/router/api/heavy/*`.
- DTO layer at M² (formalize existing): Pydantic DTOs for `/m2/api/profiles`, `/m2/execute`.
- Eliminate `heavyClient.getProfiles()` UI use (Group B fix).
- Schema migrations: new `clients` columns (workspace_root, active_runtime_status, etc.), new `runtime_instances` columns (kv_cache_budget_ui_value, etc.).
- Backend writers: S2 writes `clients.active_runtime_status` on lifecycle transitions; S1 uses `clients.workspace_root`.
- New endpoints: `GET /router/api/clients/{slot_id}/status`, `PUT /router/api/profiles/{profile_id}` (KV-cache update), workspace-root-per-client S1 endpoints.
- UI consumer migration: panel by panel (Runtime-Launch → Chat → Governance).
- Address D, E, F as part of natural workflow (D = Health-endpoint cleanup, E = runtime_status path lives under new client-status writer, F = M² bundle observability).
- S1 Access archeology to resolve OD-2.
- Effort: ~10-15 sessions estimated.
- Outcome: Architecturally consistent UI consumer layer. Charter v0.9.0 reflects target state.

**Naming guidance (per ChatGPT, important):** Avoid "Re-do BL-046" or "BL-046 v2" framing. The current branch is **not failed work** — it is a Backend Truth Migration that was correctly scoped to backend, and the UI consumer gap was correctly identified before code-patch decisions. Better names:
- `BL-051 — Governance UI Consumer Boundary Rebuild`, type REF, scope ARCH/CROSS, OR
- `BL-046 Slice 4R — UI Consumer Boundary Rebuild` if it is to remain in the BL-046 family.

The term "Re-do" is psychologically and organizationally misleading. This is a **layer split discovered late** — exactly what mature architecture work looks like.

**Effort comparison (post-Triangle-Review):**

| | Sessions | Branch lifetime risk | Architectural completeness | Charter honesty |
|---|---|---|---|---|
| ~~Path α (Patch only)~~ | rejected | — | — | — |
| ~~Path β (Scope-Extend)~~ | rejected | — | — | — |
| **Path α′ (v1 stabilize)** | 1 | None — fast close | Backend complete, UI gap acknowledged | Charter v0.8.0: "BL-046 closes backend; UI deferred to BL-051" |
| **Path γ (BL-051 UI Rebuild)** | 10-15 | Low — fresh branch | Full | Charter v0.9.0 = target state |

**Q7 (Implementation Order for Path γ — REVISED):** With S2 sharing the DTO-layer responsibility, sequence becomes:

1. **Process Doc approval** (this document, post-Triangle-Review final iteration).
2. **DTO Layer scaffold** — Pydantic models in both `Gepetto/M2/dtos/ui/` and `Gepetto/EC/router/dtos/ui/`. Define contract surface.
3. **Schema migrations** (new columns from §5.3 Missing).
4. **Backend writers** — S2 Router updates `clients.active_runtime_status` (OD-6 to be resolved during this phase), S1 Access uses per-client `clients.workspace_root`.
5. **New endpoints** built against DTO layer from step 2.
6. **UI consumer migration** — panel by panel (Runtime-Launch first as the largest, then Chat, then Governance).
7. **D, E, F items** addressed in their natural homes within the refactor.
8. **Smoke + Pytest baseline restoration**.
9. **Charter update + merge**.

DTO-first ordering forces contract design up front, not reverse-engineered from implementation.

**Q8 (Forward-Looking honesty — additional structural gaps surfaced by Triangle Review):**

- **Spark Agent ↔ S2 Router boundary (OD-6):** Status writer ownership, polling vs. push protocol. Not addressed by either reviewer in detail. Belongs in BL-051.
- **MCP Adapter ↔ S1 Access:** External-Client identity arrives as `X-Client-Id` from MCP. Trust model implicit. Not raised by reviewers. Worth a separate look in BL-051 or as own backlog item.
- **CLI ↔ DB direct access:** Gemini's review explicitly **accepts** this — "Eine CLI, die vom Operator auf dem Server ausgeführt wird, *darf* direkt in die DB schreiben. Sie ist kein Consumer wie die UI, sondern ein Admin-Tool auf gleicher Ebene wie das Backend." ChatGPT did not address. Decision: accept Gemini's framing — CLI is admin-side, not UI-side, no M²/S1 mediation required.

---

## 8. Target Architecture Validation — Audit Table

This section validates this Process Document against `Target_Architecture.md` v1.1 (APPROVED, 2026-04-07). Each row maps a Target Architecture item to its position in this Process Document with a status verdict.

**Status legend:**
- **CONFORMANT** — Process Doc aligns with Target Architecture.
- **CONFLICT** — Process Doc contradicts Target Architecture; Process Doc must be corrected (or Target Architecture amended via Triangle Review).
- **GAP** — Target Architecture concern not covered in Process Doc; deferred to BL-051 or marked as out-of-scope.
- **AMENDMENT-CANDIDATE** — Process Doc raises a question that Target Architecture should clarify in a future version.

| Target Architecture item | Process Doc position | Status | Action |
|---|---|---|---|
| **§3a Rollenformel:** S2 = "Fachlicher Orchestrator, Runtime Lifecycle"; M² = "Unified Entry Point, Flow + Policy"; Agent = "Lokaler Runtime Executor" | §1.5 (DTO-Mediated DB→Service→UI), §1.9 Boundary Map (S2↔UI as legitimate UI-facing boundary for Runtime Lifecycle) | **CONFORMANT** | None. v0.3 §1.5 explicitly cites Target Architecture §3a. |
| **§3a Inference-Pfad-Invariant:** Agents are NOT in inference path | §3 Datenfluss-Verträge (Spark Agent appears only in lifecycle events, not inference flow) | **CONFORMANT** | None. |
| **§5 Six Semantic Stores:** EC has no central persistent store; service-local state allowed | §2 Entity model uses MK DB (`clients`) and EC DB (`runtime_instances`) as separate stores | **CONFORMANT** | None. |
| **§8 Invariante 1: M² must not define policy. Policy configs are MK-owned** | §1.7 (Five Prohibitions Compliance), §1.8 (Ownership Classification) | **CONFORMANT** | None. v0.3 §1.8 explicitly classifies which attributes are MK-policy vs. EC-operational. |
| **§8 Invariante 2: MK must not route traffic** | §1.5 — no MK RPC endpoints proposed | **CONFORMANT** | None. |
| **§8 Invariante 3: Epoptis must not intervene** | §8 Audit row "Telemetry boundary" below | **GAP — deferred** | Epoptis hooks not specified in this Process Doc. Acceptable: Process Doc scope is UI Consumer Boundary, not telemetry architecture. |
| **§8 Invariante 4: CORDIS must not govern the system** | Out of scope (no CORDIS interaction in this scope) | **CONFORMANT (vacuous)** | None. |
| **§8 Invariante 5: EC must not self-govern** | §1.1 (UI is Status-Reader, not Status-Owner) — direct UI-side expression of this invariant | **CONFORMANT** | None. |
| **§6 Five Governance Types:** "System Governance: MK owns, M² enforces" | §1.8 Ownership Classification — every column classified | **CONFORMANT** | None. |
| **§10 N2 (M²) responsibility table:** "Assembles data for Three Intelligences Review" | §1.5 — M² for "governance-overlaid views, cross-service bundles" | **CONFORMANT** | None. |
| **§10 EC responsibility table:** "All service execution (S1–S7); Operational state per service (as needed)" | §1.8 — EC tables hold operational state, MK tables hold policy | **CONFORMANT** | None. |
| **§13 Migration Map:** "UI (v0.12.0) → S3 (EC). Governance panel → M²" | §1.3 Decoupled UI Domains (Runtime-Launch Panel near S2; Governance Panel near M²/S1) | **CONFORMANT** | None. v0.3 reflects domain affinity directly. |
| **§13 Migration Map:** "Router vNext → S2 (EC). Stays. Add M² interceptor for external" | OD-7 revised: S2 retains UI-facing Runtime endpoints | **CONFORMANT** | None. v0.3 OD-7 explicitly references this. |
| **§14 Correlation ID:** Every operation carries correlation_id; first component generates; flows through Epoptis | §3 Datenfluss-Verträge does not specify correlation ID propagation | **GAP — deferred** | BL-051 must specify correlation ID propagation discipline at all UI→service boundaries. Existing `correlation_id` field in `access-client.js` DTOs is a partial implementation, but Process Doc does not mandate it. |
| **§2c Kalliope:** "Relational context for UI interactions" | Process Doc treats UI as purely functional consumer; no Kalliope hooks | **GAP — deferred (Forward-Looking)** | Forward-Looking. Future UI display elements (status badges, communication style, profile labels) may consume Kalliope-provided relational context. BL-051 should mark UI rendering paths that may later integrate Kalliope, to avoid re-architecture. |
| **§5 EC service-local operational state:** allowed | `runtime_instances.runtime_status` per-profile (legacy, deprecated per OD-1); S2 lifecycle state | **CONFORMANT** | None. OD-1 deprecates per-profile status to historical/diagnostic, in line with §5 — operational state stays service-local where useful. |
| **§11 Dependency rules: "All EC services ──telemetry──▶ Epoptis"** | Process Doc does not specify telemetry path for UI Consumer Boundary events | **GAP — deferred** | Boundary violations (drift events) should become Epoptis-observable. BL-051 or a separate Epoptis concept must specify which UI consumer events emit telemetry. |
| **§11 Dependency rules: "EC services MUST NOT call MK directly"** | UI calls S1 Access (which is EC-near, M²-policy-gated), not MK directly | **CONFORMANT** | None. UI's MK access flows through M² governance bundle assembly or S1 Access endpoints, both of which read MK DB but do not invoke MK as a service. |
| **§16 Quality Gate Rule:** "Domain boundaries respected? Five Prohibitions not violated? Dependencies aligned? Correct governance type? New state — which store owns it?" | §1.7 (Prohibitions), §1.8 (Ownership), §1.5 (Dependency Direction), §3 (Datenfluss) | **CONFORMANT** | None. All five Quality Gate questions answered. |

### 8.1 Open Items Surfaced by Target Architecture Validation

Three items deserve explicit Triangle Review in BL-051 (not blocking v1.0 persistence of this Process Doc, but must be resolved before BL-051 execution):

1. **Telemetry/Epoptis boundary events** — when does a boundary violation become a telemetry event? Today, drifts are caught by manual smoke. Target state: Epoptis observes drifts automatically. Concept-level work needed in BL-051 or in Epoptis concept.
2. **Correlation ID discipline** — UI must originate or extend correlation IDs at every service call. Today, partial implementation in S1 Access. Target state per Target Architecture §14: every UI operation carries correlation ID; flows through to Epoptis. BL-051 scope.
3. **Kalliope integration markers** — UI display elements that may later consume relational context (status badges, profile labels, tone in error messages). Mark in BL-051 so future Kalliope rollout doesn't require UI re-architecture.

### 8.2 Validation Conclusion

This Process Document is **CONFORMANT with Target Architecture v1.1**. No conflicts identified. Three GAP items deferred to BL-051 with clear scope. No amendments to Target Architecture proposed.

**Approved for persistence pending Mirko sign-off.**

---

## 9. Persistence Plan (after Triangle Review approval)

Once approved by Triangle Review and Target-Architecture-validated:

1. Persist as `workspace/BL-046_Governance_Process_v1.0.md`.
2. Reference from `workspace/BL-046_Charter.md` v0.8.0.
3. Reference from updated BacklogMaster (BL-051 UI Governance Consumer Refactor citing this as spec).
4. Use as authoritative input for next concept document(s).

---

## 10. Path Decision — RESOLVED (Triangle Review 2026-04-28)

**Path α′ + γ** is the chosen path. Triangle Review converged on this from both reviewers, plus operator concurrence implied by accepting reviewer synthesis.

**Path α′ — Stabilization on current branch:**
- Scope: Phase 4.3.A/B/C minimal Quick-Fix only. D, E, F dropped from BL-046 v1 closure (deferred to BL-051).
- Effort: ~1 session.
- Outcome: System runs. Smoke 3 + 5 PASS. BL-046 v1 closes with backend DB-truth migration complete.
- Charter v0.8.0 closure language (per ChatGPT):
  > BL-046 closes backend DB-truth migration. UI consumer process contract identified and deferred to BL-051. Known residual debt: UI DTO boundary + runtime lifecycle ownership.

**Path γ — BL-051 UI Consumer Boundary Rebuild:**
- New BL, fresh branch, this Process Document v1.0 as authoritative spec.
- Working name: `BL-051 — Governance UI Consumer Boundary Rebuild` (avoid "Re-do" framing — see §7 Q6 naming guidance).
- Scope: full UI consumer migration to §1 contract, addressing all seven boundary violations plus deferred D/E/F.
- Effort: ~10-15 sessions estimated.
- Outcome: Architecturally consistent UI consumer layer. Charter v0.9.0 reflects target state.

**Sequence:**
1. Persist this Process Document v1.0 (Target Architecture validation completed in §8 of v0.3, ready for sign-off).
2. Open BL-051 in BacklogMaster as REF/ARCH-CROSS, status READY.
3. Execute Path α′ — close BL-046 v1.
4. Execute Path γ — BL-051, sequenced per Q7 (DTO-first), addressing the three GAP items from §8.1 along the way.

---

## Document History

| Version | Date | Summary |
|---|---|---|
| v0.1 | 2026-04-28 | Initial draft. Six Leitprinzipien, Encapsulation Boundary Map, eight ODs, Q6 Path comparison. |
| v0.2 | 2026-04-28 | Triangle Review (ChatGPT, Gemini) synthesized. ChatGPT correction §1.5 (DTO mediation, not service centralization). OD-1 resolved (Per-Client live). OD-4 resolved (Strict, Gemini veto rejected). OD-7 revised. OD-8 revised. Q6 resolved Path α′ + γ. |
| v0.3 | 2026-04-28 | Target Architecture v1.1 validation. §1.7 Five Prohibitions Compliance. §1.8 Ownership Classification (MK Policy vs. EC Operational, with Operator-Intent boundary case). §8 Audit Table replacing v0.2 placeholder. Three GAPs surfaced (Telemetry, Correlation ID, Kalliope) — deferred to BL-051. |
| v1.0 | 2026-04-28 | APPROVED. Mirko sign-off after v0.3 review. Persisted to `workspace/BL-046_Governance_Process_v1.0.md`. |

---

**End of v1.0.**
