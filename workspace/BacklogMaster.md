# Gepetto OS — Backlog Master

**Version:** v0.26.0  
**Date:** 2026-04-28  
**Maintainer:** Mirko Kubin  
**Ref:** Master.md → Section 6 (Deferred/Backlog replaced by this document)

---

## 0. Document Rules

- Single source of truth for all backlog items.
- Master.md Section 6 retains only: Current Phase, Branch, Last Completed, Blockers.
- Items leave this document only by: promotion to WP (→ Strategic Plan) or deletion.
- Done items are removed, not archived.
- Tables > Prose. If it's not scannable → fix it.
- Every item MUST have a Detail Card (Section 3). A row without card = incomplete.
- All content in English.

### Intake Gate (before assigning a BL-ID)

Every new item MUST pass these checks before receiving a BL-number:

| # | Check | How |
|---|-------|-----|
| 1 | **Not a duplicate** | Search Section 2 titles + Section 3 cards for overlapping scope. If overlap found: merge into existing item, do not create new. |
| 2 | **Not already done** | Check Master.md Section 6 "Last Completed" and Phase3_Strategic_Plan.md history. If completed in a prior WP: reject. |
| 3 | **Not covered by active WP** | If a current WP already addresses this: add as note to that WP, not as backlog item. |
| 4 | **Actionable** | Item must describe a concrete change or investigation. Vague observations ("UI could be better") go to Icebox (Section 4), not the Backlog. |
| 5 | **Owner identified** | Is this a Gepetto team item, an external dependency (NVIDIA bugreport), or a Mirko-only task (Notion export)? Tag accordingly. |

**Merge rule:** If a new finding enriches an existing item (e.g., better root cause analysis for an existing BUG), update the existing Detail Card — do NOT create a second item.

**Retirement rule:** Items that have been IDEA for >60 days without any analysis move to Icebox. Items in Icebox for >90 days without promotion are deleted. **Exceptions — never auto-retire:**
- Items with Scope `ARCH` (Target Architecture commitments like Epoptis, CORDIS)
- Items with Type `BUG` and an external dependency (e.g., waiting for NVIDIA fix)
- Items explicitly tagged `PROTECTED` in their Detail Card

Protected items are reviewed manually during backlog triage, not auto-expired.

---

## 1. Taxonomy

| Dimension | Values | Purpose |
|-----------|--------|---------|
| **Module** | `EC` · `M2` · `MK` · `EPOPTIS` · `CORDIS` · `SPARK` · `INFRA` · `CROSS` | Where in Target Architecture |
| **Component** | `S0`–`S5` · `UI` · `Agent` · `—` | Granular location (within Module) |
| **Type** | `BUG` · `REF` · `FEAT` · `NEW` · `OPS` · `SPIKE` · `RESEARCH` | What kind of change |
| **Scope** | `LOCAL` · `CROSS` · `ARCH` | Blast radius |
| **Size** | `S` · `M` · `L` · `XL` | Effort (S < 1d, M ~days, L > 1w, XL = split first) |
| **Maturity** | `IDEA` · `INSUFFICIENT` · `READY` | Can it start tomorrow? |
| **Date** | ISO date | When identified or last verified |

### Type Definitions

| Code | Meaning | Detail Card requires |
|------|---------|---------------------|
| `BUG` | Fix broken behavior | Symptom, Precondition, Expected Behavior, Reproduction |
| `REF` | Restructure without behavior change | Current State, Target State, Affected Files |
| `FEAT` | New capability in existing component | Goal, Acceptance Criteria, Affected Components |
| `NEW` | New module or service | Vision, Scope Boundary, Dependencies |
| `OPS` | Infrastructure / DevOps / Housekeeping | Current State, Action, Verification |
| `SPIKE` | Time-boxed investigation (1–2 days, specific question) | Question, Success Criteria, Time-Box |
| `RESEARCH` | Open exploration, may produce multiple findings/options | Topic, Motivation, Expected Output Format |

### Scope Definitions

| Code | Meaning | Implication |
|------|---------|-------------|
| `LOCAL` | Single component | Claude can execute autonomously |
| `CROSS` | Multiple components / modules | Needs coordination, possibly breakout session |
| `ARCH` | Affects invariants or Target Architecture | Requires Triangle Review |

### Maturity Definitions

| Code | Meaning | Implication |
|------|---------|-------------|
| `IDEA` | Raw idea, no analysis performed | Needs investigation before plannable |
| `INSUFFICIENT` | Partially analyzed, Detail Card incomplete or outdated | Needs targeted review before promotion to READY |
| `READY` | Fully analyzed, acceptance criteria clear, Detail Card complete | Can be promoted to WP immediately |

---

## 2. Backlog (clustered)

### Cluster A — Refactoring Sprint (small, fast, low-risk)

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-047 | FP4→NVFP4 rename + promote registry test helper | CROSS | — | REF | LOCAL | M | READY | 2026-04-23 |

### Cluster B — UI/UX Polish

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-026 | System prompt / bootstrap visible + editable in UI | EC | UI | FEAT | CROSS | M | IDEA | 2026-03-24 |

### Cluster C — Governance & Security

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-037 | Security audit for Gepetto OS | CROSS | — | SPIKE | CROSS | M | IDEA | 2026-03-24 |
| BL-048 | Normalize AccessService confirmation flow after MK governance migration | EC | S1 | REF | LOCAL | S | READY | 2026-04-24 |
| BL-049 | Normalize /ops/* authorization to MK governance (remove legacy YAML authz) | CROSS | S1+M² | REF | CROSS | M | READY | 2026-04-26 |

### Cluster D — Spark Housekeeping

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-018 | NVIDIA bugreport: Scout+rc7 MoE deadlock SM121 | SPARK | — | BUG | LOCAL | S | INSUFFICIENT | 2026-03-20 |
| BL-019 | Phi-4-reasoning-plus: vLLM model handle + reasoning timeout | SPARK | — | BUG | LOCAL | M | INSUFFICIENT | 2026-04-17 |
| BL-020 | Consolidate model caches (two cache dirs) | SPARK | — | OPS | LOCAL | S | INSUFFICIENT | 2026-03-24 |
| BL-021 | Clean old containers (vLLM 26.01, TRT rc2) | SPARK | — | OPS | LOCAL | S | INSUFFICIENT | 2026-03-24 |
| BL-039 | Automated LLM container update checks | SPARK | Agent | FEAT | LOCAL | M | IDEA | 2026-03-24 |

### Cluster E — Architecture Evolution (Triangle Review)

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-001 | Epoptis: Observer subsystem (telemetry, audit, anomaly) | EPOPTIS | — | NEW | ARCH | XL | INSUFFICIENT | 2026-03-24 |
| BL-014 | CORDIS rebuild (dialectical knowledge base) | CORDIS | — | RESEARCH | ARCH | XL | IDEA | 2026-03-24 |
| BL-029 | Domain restructuring: EC Router→M2, Spark Agent→EC? | CROSS | — | RESEARCH | ARCH | XL | IDEA | 2026-03-24 |
| BL-036 | Multi-device setup (second device, laptop workflow) | INFRA | — | NEW | ARCH | XL | IDEA | 2026-03-24 |
| BL-041 | EC/Router streaming (reduced scope — discovery + direct connect absorbed by BL-046) | EC | S2 | RESEARCH | ARCH | L | IDEA | 2026-04-20 |
| BL-046 | Gepetto Data Architecture Rebuild | CROSS | — | REF | ARCH | XL | READY | 2026-04-20 |
| BL-050 | Profile Generator Infrastructure (DB → Script + Spec-YAML) | EC | S0 | NEW | CROSS | L | IDEA | 2026-04-27 |
| BL-051 | Governance UI Consumer Boundary Rebuild | CROSS | UI | REF | ARCH | XL | READY | 2026-04-28 |

### Cluster F — Infrastructure, Data & Services

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-006 | Git Service (Phase 2.9.5) | EC | — | NEW | CROSS | L | INSUFFICIENT | 2025-xx-xx |
| BL-016 | Spark Wave 3: 14 new profiles | SPARK | Agent | OPS | LOCAL | L | INSUFFICIENT | 2026-03-20 |
| BL-017 | SGLang runtime integration | SPARK | Agent | SPIKE | CROSS | L | IDEA | 2026-03-24 |
| BL-042 | ChatGPT as client via MCP or HTTP | EC | S1 | FEAT | CROSS | M | IDEA | 2026-03-24 |

### Cluster G — Research & Spikes

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-028 | Research: alternative tool access for local LLMs (beyond HTTP) | EC | S1 | RESEARCH | CROSS | M | IDEA | 2026-03-24 |

---

## 3. Detail Cards

### BL-001 — Epoptis: Observer subsystem

**Type:** `NEW` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2026-03-24 | `PROTECTED`

- **Vision:** Pure Observer for Gepetto OS — telemetry collection, audit trail, anomaly detection. No registry responsibility (moved to S0 in WP 3.4).
- **Scope Boundary:** Strand 1 (System Inventory — what's running, health status) + Strand 2 (Nervous System — event streams, anomaly alerts). NOT a control plane.
- **Strand 1 Concrete Ideas:** File/service dependency database — map which service depends on which files, configs, and other services. Foundation for impact analysis.
- **Strand 2 Toolchain Ideas:** LSP server integration, linter, structure analyzer, Mermaid diagram generation, other static analysis tools. → RESEARCH needed to evaluate which tools exist and which are useful.
- **Dependencies:** S0 Registry (✅ satisfied since WP 3.4). Needs access to all service health endpoints.
- **Why INSUFFICIENT:** Architecture for event collection undefined (push vs pull?). Storage backend undecided. XL — must be broken into sub-WPs.

---

### BL-006 — Git Service (Phase 2.9.5)

**Type:** `NEW` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2025-xx-xx

- **Why INSUFFICIENT:** Spec predates current architecture. Needs fresh IST analysis.

---

### BL-014 — CORDIS rebuild (dialectical knowledge base)

**Type:** `RESEARCH` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24 | `PROTECTED`

- **Dependencies:** BL-001 (Epoptis first). No analysis yet.

---

### BL-016 — Spark Wave 3: 14 new profiles

**Type:** `OPS` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2026-03-20

- **Why INSUFFICIENT:** Profile list not documented. Which models, which runtimes, priority order undefined.

---

### BL-017 — SGLang runtime integration

**Type:** `SPIKE` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24

- **Question:** Can SGLang complement vLLM? Container downloaded, untested. 1-day spike.

---

### BL-018 — NVIDIA bugreport: Scout+rc7 MoE deadlock

**Type:** `BUG` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2026-03-20

- **External dependency.** Bugreport status unknown.

---

### BL-019 — Phi-4-reasoning-plus: vLLM model handle + reasoning timeout

**Type:** `BUG` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2026-04-17

- **Original Issue:** fp8 kv-cache produces garbage on vLLM. **Resolved:** Root cause was wrong model variant — `nvidia/Phi-4-reasoning-plus-FP4` is TRT-only, nicht für vLLM. NVIDIA Playbook hatte den Handle selbst falsch dokumentiert (Forum-Korrektur bestätigt). vLLM-Profil auf `nvidia/Phi-4-reasoning-plus-NVFP4` umgestellt.
- **Verbleibendes Problem:** Phi-4-reasoning-plus denkt exzessiv lang (17+ Minuten für einfache Chat-Anfragen). S2 Router Upstream-Timeout (504) bevor Antwort kommt. Betrifft sowohl vLLM (NVFP4) als auch TRT (FP4).
- **Root Cause:** Phi-4-reasoning-plus erzeugt ~50% mehr Tokens als Phi-4-reasoning (laut Microsoft). Ohne `max_tokens`-Begrenzung und ohne `</think>`-Handling auf Client-Seite sind die Reasoning-Ketten praktisch endlos.
- **Empfohlene Maßnahmen (aus Research):**
  - `max_tokens` auf 1024–2048 begrenzen
  - Kein `--reasoning-parser` verwenden (kein Phi-4-Parser in vLLM vorhanden)
  - `<think>` als normalen Text behandeln, clientseitig trennen
  - Optional: Stop-Sequence `</think>` setzen
  - System-Prompt mit klarer Thought/Solution-Trennung (Microsoft-Muster)
- **Betroffene Profile:** `vllm-phi4-fp4` (jetzt NVFP4), `trt-phi4-fp4`
- **Verdict:** conditional (excessive reasoning time, requires max_tokens limits)
- **Why INSUFFICIENT:** Fix erfordert Änderungen an S2 Router (Timeout-Erhöhung oder Streaming), Worker-System-Prompt, und ggf. UI (Think-Block-Darstellung). Konzeptentscheidung nötig.

---

### BL-020 — Consolidate model caches

**Type:** `OPS` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2026-03-24

- **Why INSUFFICIENT:** Which directories? Need Spark filesystem inspection.

---

### BL-021 — Clean old containers

**Type:** `OPS` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2026-03-24

- **Why INSUFFICIENT:** Need cross-check Registry DB + profile scripts against container images.

---

### BL-026 — System prompt / bootstrap visible + editable in UI

**Type:** `FEAT` | **Maturity:** `IDEA` | **Last verified:** 2026-04-12

- **Goal:** Operator can view/modify Worker system prompt from Workbench UI. Governance question: should operators override MK instructions?
- **Constraint (Triangle 2026-04-12):** Only context *additions* to system prompt, never MK-core-prompt replacement. Operator must not bypass `worker_governance.yaml` security directives.
- **Deferred:** Will be addressed as part of the broader LLM Memory Handling concept. Not a standalone UI feature.

---

### BL-028 — Research: alternative tool access for local LLMs

**Type:** `RESEARCH` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24

- **Topic:** Alternatives to HTTP adapter: direct function calling, gRPC, WebSocket, shared-memory, Unix sockets, API endpoints.
- **Expected Output:** Comparison document with recommendation.

---

### BL-029 — Domain restructuring: EC Router→M2, Spark Agent→EC?

**Type:** `RESEARCH` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24 | `PROTECTED`

- **Topic:** Router placement in M2 domain? Spark Agent under EC? Target Architecture validation needed.

---


### BL-036 — Multi-device setup (second device, laptop workflow)

**Type:** `NEW` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24 | `PROTECTED`

- **Vision:** Second device with full workflow. Dependencies: BL-002, WP 3.4.1 (was BL-034). Relates to Phase 3.4.2–3.4.5.

---

### BL-037 — Security audit for Gepetto OS

**Type:** `SPIKE` | **Maturity:** `IDEA` | **Last verified:** 2026-04-12

- **Question:** Security vulnerabilities? Network exposure, auth gaps, injection vectors. 1-2 day spike.
- **Status:** Deferred — waiting on full functioning workbench / external-ready state. Not actionable until Gepetto is feature-complete for external access scenarios.

---

### BL-039 — Automated LLM container update checks

**Type:** `FEAT` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24

- **Goal:** Auto-detect new container versions for vLLM/TRT/SGLang on Spark. Alert or auto-download.
- **Why IDEA:** No analysis on NGC API / Docker Hub tag polling.

---

### BL-041 — EC/Router streaming (reduced scope)

**Type:** `RESEARCH` | **Maturity:** `IDEA` | **Last verified:** 2026-04-20 | `PROTECTED`

- **Topic:** Streaming (SSE/WebSocket) for long-running LLM responses.
- **Motivation:** Current request/response requires full response before display. Streaming improves UX for reasoning-heavy models.
- **Scope reduction (2026-04-20):** The original scope covered three topics — streaming, direct UI-to-EC connect, and service discovery. The latter two are now **absorbed by BL-046** (Public-Safe-Discovery via direct EC endpoints with curated DTOs). BL-041 retains only the streaming aspect, which is a transport-layer question independent of BL-046's data architecture work.
- **Dependencies:** Related to BL-036.

---

### BL-046 — Gepetto Data Architecture Rebuild

**Type:** `REF` | **Maturity:** `READY` | **Last verified:** 2026-04-20 | `PROTECTED`

- **Governing Document:** `workspace/BL-046_Charter.md` (v0.6, approved)
- **Genesis:** Emerged from Phase 4.1.1x Breakout BL-032. During BL-032 execution, structural weaknesses in the profile/client/persistence architecture became apparent. Rather than patching, a full architecture alignment was concepted and approved (see Charter evolution history).
- **Scope:** Five implementation slices, plus Slice 0 (Persistence Infrastructure) as binding precondition. See Charter §11.
  - Slice 0: Persistence infrastructure (migration runner, seed sources, bootstrap logic)
  - Slice 1: MK Governance DB + Client migration
  - Slice 2: EC Registry schema consolidation
  - Slice 3: Generator infrastructure
  - Slice 4: Consumer migration + Read-Directness + DTO layer
  - Slice 5: Live DoD
- **Absorbs:** BL-032 (S0 LLM database expansion), BL-025 (Worker capability verification + max context). BL-041 partially absorbed (discovery + direct connect, streaming remains).
- **Key Invariants (KR-1 through KR-18):** Two physically separated stores (MK governance + EC registry). Unidirectional data flow (DB as master, scripts as derived artifacts). Tooling split (Governance Tooling vs. Registry Tooling). Public-Safe Discovery bypasses M² with curated DTOs. UI is normal EC service, not admin. Ollama is explicit special case. Persistence gate before DB changes.
- **Validated against:** Target_Architecture.md v1.1
- **Why READY:** Charter approved, key requirements binding, slice sequence defined. Slice 0 concept is the next deliverable.
- **Status (2026-04-28):** v1 closure pending (Path α′). Triangle Review 2026-04-28 (ChatGPT, Gemini) on Phase 4.3 Smoke FAIL findings concluded that Slice 4 is structurally a separate UI Consumer Boundary problem, not a continuation of Slice 2 backend work. Slice 4 vacated and lifted into BL-051. Slice 5 redefined as minimal stabilization patch (3 UI Quick-Fixes for 4.3.A/B/C). 4.3.D/E/F deferred to BL-051. Charter v0.8.0 closure language: *"BL-046 closes backend DB-truth migration. UI consumer process contract identified and deferred to BL-051. Known residual debt: UI DTO boundary + runtime lifecycle ownership."*

---

### BL-051 — Governance UI Consumer Boundary Rebuild

**Type:** `REF` | **Maturity:** `READY` | **Last verified:** 2026-04-28 | `PROTECTED`

- **Governing Document:** `workspace/BL-046_Governance_Process_v1.0.md` (v1.0, APPROVED, 830 lines, Target-Architecture-validated CONFORMANT)
- **Genesis:** Originally Charter §11 Slice 4 ("Consumer Migration + Read Directness + DTO Layer"). Triangle Review 2026-04-28 (ChatGPT, Gemini) on Phase 4.3 Live-Smoke FAIL determined that the UI Consumer Boundary requires its own end-to-end process specification with explicit ownership classification, schema migrations, and panel-by-panel migration discipline — too large to mix into BL-046 v1 closure. Lifted into a separate backlog item per reviewer consensus.
- **Naming guidance (per ChatGPT, important):** Avoid "Re-do BL-046" or "BL-046 v2" framing. BL-046 is **not failed work** — it is a Backend Truth Migration that was correctly scoped to backend. The UI consumer gap is a **layer split discovered late**, exactly what mature architecture work looks like.
- **Scope (per Process Doc §10 Path γ sequence):**
  1. **DTO Layer scaffold** — Pydantic UI-stable DTOs in `Gepetto/M2/dtos/ui/` and `Gepetto/EC/router/dtos/ui/`. Define contract surface up front (DTO-first ordering forces contract design before implementation, not reverse-engineered).
  2. **Schema migrations** — new `clients` columns (`workspace_root`, `active_runtime_profile_id`, `active_runtime_status`, `active_runtime_since`); new `runtime_instances` columns (`kv_cache_budget_ui_value`, `max_context_ui_value`, slider lower bounds).
  3. **Backend writers** — S2 Router writes `clients.active_runtime_status` on lifecycle transitions; S1 Access uses per-client `clients.workspace_root`.
  4. **New endpoints** — `GET /router/api/clients/{slot_id}/status` (per-client status), `PUT /router/api/profiles/{profile_id}` (KV-cache value update), workspace-root-per-client S1 endpoints.
  5. **UI consumer migration panel-by-panel** — Runtime-Launch first (largest), then Chat, then Governance.
  6. **Address Phase 4.3 D/E/F** in their natural homes: D = Health-endpoint cleanup (S2 DTO scope), E = `runtime_status` state-path under new client-status writer (OD-1 resolution active), F = M² bundle observability.
  7. **S1 Access archeology** to resolve OD-2 (Sessions/Pending schema — one table or two).
  8. **Smoke + Pytest baseline restoration**.
  9. **Charter v0.9.0 + merge**.
- **Three Open Decisions resolved at architecture level (Process Doc §6, ratified in BL-051 detailed design):**
  - **OD-1 RESOLVED:** Per-Client `clients.active_runtime_status` is authoritative live truth; Per-Profile `runtime_instances.runtime_status` becomes diagnostic/historical only.
  - **OD-4 RESOLVED:** Strict per-client profile rows (Gemini's Shared-Catalog veto rejected on factual grounds — ProArt RTX 5090 / Spark DGX GB10 are non-overlapping hardware).
  - **OD-7 REVISED:** UI-stable DTO discipline applies at every UI-facing service (S2, M², S1), not just M². Service ownership stays correct: S2 owns Runtime Lifecycle, M² owns Inference + Policy + Cross-Service Bundles, S1 owns Access/Governance.
- **Three Open Decisions deferred to BL-051 detailed design:**
  - **OD-2:** Sessions/Pending schema — requires S1 code archeology before deciding.
  - **OD-3:** External Client async result delivery (polling vs. webhook) — lower priority.
  - **OD-6:** Status writer ownership — S2 Router as single writer, or Spark Agent direct DB-write?
- **Three Target-Architecture GAPs to address along the way (Process Doc §8.1):**
  - Telemetry/Epoptis boundary events — when does a boundary violation become a telemetry event?
  - Correlation ID discipline — UI must originate or extend correlation IDs at every service call (per TA §14).
  - Kalliope integration markers — UI display elements that may later consume relational context (per TA §2c, forward-looking).
- **Affected Components:** `Gepetto/EC/ui/*` (S3), `Gepetto/EC/router/*` (S2), `Gepetto/M2/*`, `Gepetto/EC/file_service/*` (S1), `Gepetto/MK/governance/*` (schema), DB schema migrations.
- **Why READY:** Process Doc v1.0 is the authoritative spec, APPROVED, Target-Architecture-CONFORMANT. Implementation order defined (DTO-first). All seven boundary violations inventoried with verdicts. Open Decisions classified (resolved vs. deferred). New columns specified. Naming clear.
- **Estimated effort:** ~10-15 sessions. Scope is XL because it touches every UI consumer file plus schema migrations plus new endpoints at S1, S2, M² simultaneously. Triangle-Review-pflichtig per ARCH scope.
- **Dependencies:** BL-046 fully merged (`v1.53.0`) — provides backend DB-truth that BL-051 consumes. New branch `feature/bl-051-ui-consumer-rebuild` opens AFTER BL-046 merge, not before.
- **Risk:** Medium. Architectural completeness goal vs. session-count discipline. Mitigated by panel-by-panel migration (each panel is a checkpoint), DTO scaffold first (contract before implementation), and Smoke restoration as gating criterion before Charter v0.9.0.
- **Pre-Scope additions (from BL-046 v1 closing smoke 2026-04-28):** During the Path α′ closing smoke run (Smoke 3+5 PASS), two additional UI-Consumer-Boundary defects surfaced in the Governance Panel's *Client Approval Settings* section. They are **not** Path α′ blockers (Smoke 3+5 are green), but they belong structurally in BL-051 and are recorded here so the Concept author has them in scope from day one:
  - **G1 — Client display name drift (Governance):** `governance-panel.js:569` renders the raw slot identifier (`internal_0`, `external_3`, …) in the Client column. UI must consume `display_name` from the `/access/clients` response. Backend extension required: `/access/clients` response payload must include `display_name` and `client_type` per row. Hardcoded `getClientType()` map at `governance-panel.js:626-633` (with stale IDs `claude_desktop`, `chatgpt_desktop`, `spark_llm`, `gepetto_ui`) is removed in the same migration. Resolution path: GovernanceClientDTO at S1 boundary, UI consumes typed fields. Rationale: the slot indirection is the architectural primitive (per Charter §3); slot IDs are infrastructure, never user-facing strings.
  - **G2 — Active-vs-inactive client filter (Governance):** All seven slots (`external_1..3`, `internal_0..3`) are currently rendered unconditionally, regardless of whether they are bound to a real client. UI should either filter to bound slots only, or render unbound slots greyed-out with a hint. Backend extension required: `/access/clients` exposes a binding signal (e.g., `is_bound` derived from `display_name IS NOT NULL`, or an explicit column). Open during BL-051 Concept: which signal, and which UX (filter vs. greyed). Operator preference recorded 2026-04-28: show only operationally active clients (current set: `external_1=Claude`, `internal_2=Spark`); evaluate filter-vs-grey-out at concept time.

  Both items are pure UI-Consumer-Boundary work (Backend-Endpoint + UI Renderer, no MK-policy changes). Affected files anticipated: `Gepetto/EC/file_service/router_*.py` (S1 endpoint extension), `Gepetto/EC/ui/js/panels/governance-panel.js` (renderer + helper map removal).

- **Not in scope:**
  - BL-050 Profile Generator (separate item, runs after BL-046 merge but before BL-051 productive).
  - Multi-Device productive (ProArt rollout — separate item).
  - Streaming (BL-041 — independent transport-layer concern).
  - MCP Adapter trust model (open question, may become own backlog item).

---

### BL-042 — ChatGPT as client via MCP or HTTP

**Type:** `FEAT` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24

- **Goal:** Integrate ChatGPT as client. `chatgpt_desktop` exists in `clients.yaml` as forward reservation (kept during BL-011 cleanup). This would bring it to life.
- **Why IDEA:** ChatGPT MCP support status unknown. Research needed.

---

### BL-047 — FP4→NVFP4 rename + promote registry test helper

**Type:** `REF` | **Maturity:** `READY` | **Last verified:** 2026-04-27

- **Current State:** Commits `fe51c5f` ("fix(workerbee): update S5 execution profile keys to NVFP4 handles") and `164908e` ("fix(mk,workerbee): update governance and execution profile keys to NVFP4") renamed `nvidia/Qwen3-8B-FP4` to `nvidia/Qwen3-8B-NVFP4` in the production YAML files (`execution_profiles.yaml`, `worker_governance.yaml`). Both commits missed the corresponding test fixtures and docstring/comment references, leaving ~90 stale `Qwen3-8B-FP4` occurrences across the test suite plus a handful in production docstrings/comments. Some of these stale strings caused 6 failing tests that were fixed minimally during BL-046 Slice 0 FIX-3 (commit to follow); the remaining references are internally consistent (tests build mock strings and assert them) and currently do not fail, but they refer to a model ID that no longer exists anywhere in the system.
- **Target State:** All references to `nvidia/Qwen3-8B-FP4` and display labels like `"Qwen3-8B-FP4"` / `"Qwen3-8B-FP4 (NVFP4)"` aligned with the NVFP4 naming used in the YAMLs. Mixed-style labels (e.g., `"Qwen3-8B-FP4 (NVFP4)"`) decided per-case: either `"Qwen3-8B-NVFP4"` (canonical) or dropped.
- **Affected Files (by category):**
  - **Test fixtures (consistent internally, currently green):**
    - `Gepetto/EC/workerbee/tests/test_http_adapter.py` (5 occurrences)
    - `Gepetto/EC/workerbee/tests/test_preflight.py` (12 occurrences)
    - `Gepetto/EC/workerbee/tests/test_result_envelope.py` (8 occurrences)
    - `Gepetto/EC/workerbee/tests/test_worker_loop.py` (12 occurrences)
    - `Gepetto/M2/tests/test_ap10_m2_routing.py` (4 occurrences)
    - `Gepetto/M2/tests/test_execution_router.py` (~18 occurrences, several with mixed-style labels)
    - `Gepetto/M2/tests/test_governance_bundle.py` (4 occurrences, mixed-style labels)
    - `Gepetto/M2/tests/test_profiles_api.py` (~15 occurrences, mixed-style labels)
    - `Gepetto/EC/router/tests/test_s2_registry.py` (2 occurrences)
    - `Gepetto/EC/registry/tests/test_migrate.py` (3 occurrences; note: also mentions `Qwen3-32B-FP4` — scope for separate verification)
  - **Production-code docstrings/comments (not functional, informational only):**
    - `Gepetto/EC/workerbee/execution_profiles.py` line 142 (docstring example)
    - `Gepetto/EC/workerbee/preflight.py` line 350 (inline comment)
    - `Gepetto/EC/router/config/runtimes_schema.py` line 183 (Pydantic Field description)
    - `Gepetto/M2/service.py` line 285 (Pydantic Field description)
- **Additional scope — Cross-tree registry test helper (added 2026-04-23, originates from BL-046 Slice 0 AP-11b blast-radius fix):**
  - **Current State:** `Gepetto/EC/registry/tests/_helpers.py` defines `apply_registry_migrations`. This helper is imported by 4 registry test files (expected) plus 3 non-registry test files (cross-tree dependency on a private, underscore-prefixed module, accepted as pragmatic debt during AP-11b):
    - `Gepetto/M2/tests/test_profiles_registry.py`
    - `Gepetto/M2/tests/test_dynamic_endpoint.py`
    - `Gepetto/EC/router/tests/test_s2_registry.py`
  - **Target State:** `apply_registry_migrations` lives at a non-test location within `Gepetto/EC/registry/` (candidate name TBD during execution). 7 import sites updated to the public path. `_helpers.py` deleted.
  - **Rationale:** Cross-tree dependency on a private module is not a stable pattern. Promotion to a public, non-test module eliminates both the cross-tree asymmetry and the private-module awkwardness. Zero functional change.
  - **Dependency:** None. Independent of the FP4 rename, but bundling is efficient because both touch overlapping test directories.
- **Design decisions to resolve during execution:**
  1. Mixed-style labels like `"Qwen3-8B-FP4 (NVFP4)"` — keep as `"Qwen3-8B-NVFP4"` or drop the parenthetical entirely?
  2. `Qwen3-32B-FP4` references in `test_migrate.py` — is the 32B model also renamed to NVFP4? (History check needed.)
  3. Production-code docstrings: include in this refactor (scope widening) or separate commit (clean-room isolation)?
- **Why READY:** Concrete file list, concrete commands for find-and-replace, three documented design questions with clear resolution paths. No architectural implications. Fully LOCAL scope (no Triangle Review needed). Can be executed in a single 2-3 turn session once the three design decisions are clarified.
- **Not urgent:** The current test suite is green at 1116 passed after BL-046 Slice 2 Compact Phase 4.1; these stale references do not cause active failures. Should be done before another contributor adds more FP4 references in new tests, but no hard deadline.
- **Scope expansion (2026-04-27, BL-046 Slice 2 Compact Phase 4.2):** The proper triggering migration is the **Spark-TRT spec-YAMLs** (`Spark/agent/specs/trt-*.yaml`). When those are migrated to NVFP4 model handles, all downstream identifiers (registry rows via re-import, profile-IDs in tests, doc references) follow naturally. A standalone Pattern-Sweep on Python/MD files without the Spark migration would create artifact-only changes that drift back the next time someone re-generates from specs. **Therefore: BL-047 execution starts with Spark-spec-YAML edits, then re-imports affected runtime_instances rows, then sweeps the Python/test/doc layer.** Spark-side scope to add: `Spark/agent/specs/trt-qwen3-8b-fp4.yaml` (or however named) → NVFP4 handle, plus profile rename if file naming uses FP4. Verification: `python -m Gepetto.EC.registry.cli list` must show NVFP4 handle for the affected profile after re-import.
- **Open question on parallel UI-Wire (added 2026-04-27, deferred to BL-046 Phase 4.3 Smoke):** The `/api/profiles` JSON DTO uses `display_name` as field key (UI-Wire), while the M²→S5 governance bundle uses `model_display_name` (Bundle-Wire) after Phase 4.2 Block 2. This is **inconsistent on the wire surface**, consistent within each wire. Decision deferred until Phase 4.3 Live-Smoke confirms UI behavior; resolution may be: (a) rename UI-Wire to `model_display_name` for full consistency, (b) keep `display_name` as UI-Wire convention. Not part of BL-047 scope unless decision goes (a).


### BL-048 — Normalize AccessService confirmation flow after MK governance migration

**Type:** `REF` | **Maturity:** `READY` | **Last verified:** 2026-04-24

- **Trigger:** After BL-046 Slice 1 close-out (E-3 merge). Created during BL-046 Slice 1 C-1 execution as deliberate carry-out — see `BL-046_Slice_1_Progress_Tracker.md` DR-2.
- **Current State:** BL-046 Slice 1 C-1 (commit `d89874e`) refactored `PolicyEngine` to return a clean 3-way decision (`allow` | `deny` | `require_confirmation`) with in-engine `require_confirmation → allow` elevation when the relevant `*_auto_approve` flag is True (Gemini lock). `AccessService.check_access()` still ignores the `require_confirmation` return value as it did before C-1: only `deny` blocks hard, everything else falls through to the write-gate (via `write_auto_approve`) or read-gate (via `read_auto_approve` / session workflow). The decision was consciously made in C-1 to preserve bit-identical behaviour during the data migration — Slice 1 migrates the storage backend, not the user-facing flow. D-2 smoke validates bit-compatibility, so C-1/C-2 must not alter semantics.
- **Target State:** `check_access` maps PolicyEngine's `require_confirmation` explicitly to `AccessDecision(status="pending_confirmation", ...)` for write-family actions (where the write-gate today reaches the same status via a different path) and — newly — for read-family actions (where today's fallthrough lets requests go to `allow` when the client has `read_auto_approve=True` despite a zone `require_confirmation` cell; today this is a dead path because no zone in `zones.yaml` declares `read: require_confirmation` for occupied clients, but it becomes a live correctness question once such a zone exists). After this WP, PolicyEngine's 3-way return is consumed honestly at the caller.
- **Affected Files:**
  - `Gepetto/EC/file_service/access_service.py` — `check_access` read-path and write-path
  - `Gepetto/EC/file_service/tests/test_client_settings.py` — new test cases for `require_confirmation` as first-class decision
  - Possibly `Gepetto/EC/file_service/adapters/mcp_adapter.py` and `Gepetto/EC/file_service/adapters/http_adapter.py` if they contain status-handling that assumes today's fallthrough behaviour
- **Design decisions to resolve during execution:**
  1. Read-path with zone `require_confirmation` + client `read_auto_approve=False`: today's code hits the read-gate at step 3 and returns `session_required` (external) or `denied` (internal) before PolicyEngine is called. Does the sauberer mapping need to touch this at all, or is the read-gate semantically the "correct" pre-filter? Likely: no change needed, read-gate stays, mapping only applies to write-path and to the edge case where read-gate is passed but zone insists on confirmation.
  2. ConfirmationHub integration: today `pending_confirmation` for writes creates a pending entry in the queue file. If reads ever reach `pending_confirmation`, does the Hub need to handle read-requests? Probably not — reads should resolve at session-level, not per-request. The mapping might return `denied` with reason `"zone_requires_confirmation_no_auto_approve"` for reads, leaving write-path to Hub as today.
- **Why READY:** Scope is clear, target state is precise, three documented design questions with concrete answers. LOCAL scope (one service, well-defined call-sites). Small (S) because PolicyEngine already delivers the right value — this WP only rewires the consumer.
- **Risk:** Low. Behaviour change is in previously dead or semantically-unclear paths. Biggest risk is test fixtures that unconsciously asserted on the old fallthrough behaviour — discoverable via grep for `pending_confirmation` and `require_confirmation` in tests before editing production code.
- **Dependencies:** BL-046 Slice 1 fully merged and tagged (`v1.52.0`). MKStore and `PolicyEngine` v2.0.0 active on master. No dependency on Slice 2/3/4/5.
- **Not in scope:**
  - S1 `/ops/clients/*` endpoint retirement (Slice 4 carry-over)
  - Confirmation-workflow UX redesign (separate FEAT if ever needed)
  - PolicyEngine return-type changes (C-1 locked the 3-way contract)

---

### BL-050 — Profile Generator Infrastructure (DB → Script + Spec-YAML)

**Type:** `NEW` | **Maturity:** `IDEA` | **Last verified:** 2026-04-27

- **Trigger:** When profile count > ~50 OR Multi-Device (ProArt productive) OR drift incidents between Script/Spec and DB-Row become recurring. Originally Charter §11 Slice 3, deferred during BL-046 Slice 2 planning (2026-04-26) to reduce Slice-2 complexity. **Scope expanded 2026-04-27** to include Spec-YAML generation — see Charter v0.7.6 KR-14 transitional clause.
- **Vision:** Strategy-Pattern-Generator per Runtime (vLLM, TensorRT, SGLang). Reads a `runtime_instances` row from `EC/registry.db`, produces **two outputs in a single pass**: (1) a runnable shell script on the target device, (2) a Spark-Agent spec-YAML for the resolver. Idempotent. Hand-edit detection (warns or overwrites — TBD).
- **Why two outputs in one generator:** Both are derived artifacts from the same DB row, both consume the same runtime-specific configuration (`cli_flags`, `quirks`, KV-cache fields, context bounds). Splitting into two generators would duplicate the runtime-strategy dispatch and the DB-read path. Single Profile-Generator with two output emitters per runtime keeps the responsibility unified.
- **Charter Reference:** KR-14 ("unidirectional data flow: Tooling → DB → Generator → Script + Spec-YAML"). Charter §3.2: "The shell script on the device and the Spark-Agent spec YAML are derived artifacts in the target state, generated from the DB row by BL-050's Profile-Generator."
- **Slice-2-Übergangs-Klausel (refined v0.7.6):** Until BL-050 is executed, three layers coexist: (1) Spec YAML on Spark, **manually maintained**; (2) Shell script on device, **manually maintained**; (3) Registry DB row, single source of truth for reads. Value-level overrides (KV-cache, max-context, dtype) flow via UI → Spark-Agent Resolver → script argv — no script edit needed, no spec-YAML edit needed. Structural changes (new overridable, new constraint, new argv slot, new default) require operator to edit script + spec-YAML + DB row in parallel during the transitional period. BL-050 eliminates this remaining risk.
- **Scope:**
  - Strategy-Handler per Runtime: `VllmGenerator`, `TrtGenerator`, `SGLangGenerator`. Each consumes the runtime-specific `cli_flags` JSON (validated via Pydantic schemas from BL-046 Slice 2 — already in `tooling.py`) and produces **both** the canonical `*.sh` script template **and** the canonical `*.yaml` spec template.
  - Generator-Library: `Gepetto/EC/registry/generator/` with `base.py` (abstract Strategy with two emit methods: `emit_script()` and `emit_spec()`), `vllm.py`, `trt.py`, `sglang.py`.
  - Resurrection of `spec_generator.py` logic: helper functions + result-dataclasses preserved during Phase 2.3 are reused in the spec emitter. The Phase-2.3 `NotImplementedError` stubs in `generate_spec`, `generate_specs`, `verify_specs` get reactivated, possibly via the new generator package.
  - **Concept-Frage offen:** `overridables`, `exec_template.argv`, `expansion`, `metadata` from the old `agent_spec` JSON — wo leben die in der Spaltenwelt? Drei Optionen (siehe BL-046 Slice 2 Compact Concept v0.3 Phase 3.7 historical note before deletion): (a) neue Spalte `extras_json` als Catch-all, (b) aus `cli_flags`/`quirks` strukturell ableiten + neue Spalte für `argv`, (c) drei separate neue Spalten. Triangle-Review-pflichtig.
  - CLI integration: `python -m Gepetto.EC.registry.cli generate-profile <runtime_profile_id> [--output-script <path>] [--output-spec <path>] [--verify]`. Default deploys both into the corresponding `Spark/profiles/` and `Spark/agent/specs/` directories.
  - Deployment mechanism: Decision Push (Windows-Host → Device via SSH/SCP) vs. Pull (Device polls/pulls from shared mount). Multi-Device-relevant.
  - Hand-edit detection: Hash-Compare. Operator-Warnung bei Drift. Optional: Force-Overwrite.
  - Round-trip-Test: existing manually-curated scripts + spec-YAMLs ↔ generator output. Initial 22 Profile als Verify-Set für beide Outputs.
- **Affected Components:** `EC/registry/` (generator package + tests), `Spark/profiles/` (script deployment target), `Spark/agent/specs/` (spec-YAML deployment target), `ProArt/profiles/` (when multi-device active), `master.md` §3 (Golden Path: regenerate profile script + spec).
- **Why IDEA:**
  - Generator-Templates noch nicht designt (per Runtime ein Jinja2-Template? Inline Python-String-Format? Zwei Templates pro Runtime?)
  - Datenmodell-Frage für `overridables`/`exec_template`/`expansion`/`metadata` offen (siehe oben).
  - Deployment-Mechanismus offen: Push vs. Pull. Multi-Device-Implikationen unklar.
  - Hand-edit-Strategie offen: Hard-Overwrite (Charter-konform, aber Operator-feindlich) vs. Warn-and-skip vs. Three-way-Merge.
  - Round-trip-Verifikation nötig: kann der Generator die heute manuell gepflegten Scripts + Spec-YAMLs byte-genau reproduzieren? Wenn nein, sind die Artefakte oder die DB-Rows die richtige Quelle?
- **Dependencies:**
  - BL-046 Slice 2 fully merged (`v1.53.0`). Specifically: `cli_flags` JSON-Field + Pydantic-Schemas pro Runtime + `created_via` Provenance + helper functions in `spec_generator.py` (preserved during Phase 2.3 stub).
  - BL-046 Slice 4 NOT a hard prerequisite, but recommended (Consumer-Migration entlastet die Generator-Tests vom "Konsumenten lesen alte Felder"-Risiko).
- **Estimated Aufwand:** L. Vergleichbar zu Slice 1 oder Slice 2 (~2-3 Wochen wenn produktiv). Scope-Erweiterung von 2026-04-27 (Spec-YAML zusätzlich zu Script) addiert moderaten Aufwand — die Strategy-Skeletons existieren ohnehin pro Runtime, Spec-Emitter ist eine zusätzliche Methode pro Strategy.
- **Not in Scope:**
  - UI-Edit-Workflow für Profile (eigenes FEAT)
  - Auto-Profile-Discovery aus laufenden Containern (Reverse-Engineering)
  - Multi-Tenant-Generator (mehrere `EC/registry.db` parallel)

---

### BL-049 — Normalize /ops/* authorization to MK governance (remove legacy YAML authz)

**Type:** `REF` | **Maturity:** `READY` | **Last verified:** 2026-04-26

- **Trigger:** After BL-046 Slice 1 close-out (E-3 merge). Created during BL-046 Slice 1 D-2 execution (post-Smoke) when cross-reading the M² endpoint files revealed that `approve_client_ids` and `visible_client_ids` are still actively consumed in M², despite Tracker DR-4 originally claiming they had become "Dead Config" since C-3. See `BL-046_Slice_1_Tracker.md` DR-4 (corrected) and DR-11.
- **Current State (post-D-2 verification):** Two parallel authorization layers coexist on `/ops/*` routes:
  - **Layer 3 (governance_authorized):** Active for ALL 4 ops router families. Implemented in `extract_and_validate_ops_client` (in `Gepetto/EC/file_service/adapters/http_common.py`). Reads from MKStore. Single source of truth. This is the C-3 deliverable.
  - **Layer 4/5 (legacy YAML):** Still actively read in M². Two YAML fields in `service.yaml.ops`:
    - `visible_client_ids` consumed in M²/flow:
      - `Gepetto/M2/flow/http_endpoints_ops_pending.py:89,97` (server-side filter for pending list)
      - `Gepetto/M2/flow/http_endpoints_ops_pending.py` approve/reject handlers (visibility check via `check_ops_visibility` — returns 404 no-leak if requesting client not in list)
      - `Gepetto/EC/file_service/adapters/http_common.py:301,303` (the `check_ops_visibility` helper itself)
    - `approve_client_ids` consumed in M²/boundary + M²/identity:
      - `Gepetto/M2/boundary/http_endpoints_ops_workspace.py:154,156` (workspace/set authz)
      - `Gepetto/M2/identity/http_endpoints_ops_sessions.py:156,158` (sessions/revoke authz)
      - `Gepetto/M2/identity/http_endpoints_ops_sessions.py:287,289` (sessions/requests/approve authz)
      - `Gepetto/M2/identity/http_endpoints_ops_sessions.py:398,400` (sessions/requests/deny authz)
  - **Live verification:** D-2 Smoke Case 4 (Approve `req_c9667ce8b727` via `internal_0` → 200 executed) ran through `governance_authorized` AND `check_ops_visibility` AND `check_actor_non_identity` simultaneously. All three passed. No functional bug; just architectural redundancy.
- **Target State:** `governance_authorized=True` is the sole authorization gate for all `/ops/*` actions. `approve_client_ids` and `visible_client_ids` removed from `service.yaml.ops`. `check_ops_visibility` helper removed (Single-User-Realität macht den Privacy-Filter redundant; siehe Note unten). `check_actor_non_identity` (Actor≠Actor invariant) bleibt unberührt — orthogonal zur Authz-Achse.
- **Affected Files:**
  - `Gepetto/EC/file_service/adapters/http_common.py` — remove `check_ops_visibility` helper (or redefine if multi-user is ever planned)
  - `Gepetto/M2/flow/http_endpoints_ops_pending.py` — remove visibility filter from list endpoint, remove visibility check from approve/reject
  - `Gepetto/M2/boundary/http_endpoints_ops_workspace.py` — remove `approve_client_ids` check from `/ops/workspace/set`
  - `Gepetto/M2/identity/http_endpoints_ops_sessions.py` — remove `approve_client_ids` check from 3 sites (revoke, requests/approve, requests/deny)
  - `Gepetto/EC/file_service/config/service.yaml.example` — remove `visible_client_ids` and `approve_client_ids` blocks under `http.ops`
  - `Gepetto/EC/file_service/config/service.yaml.template` — same
  - `Gepetto/EC/file_service/tests/test_ops_authz.py` — 4 dedicated tests for `approve_client_ids`-Authz must be rewritten as `governance_authorized` tests (Z.197/214/235/263); fixture YAML strings stripped of obsolete fields
  - `Gepetto/EC/file_service/tests/test_http_adapter.py` — 4 fixtures with `visible_client_ids`/`approve_client_ids` (Z.431, 685, 858, 1035) stripped; 3 behavior asserts (Z.964, 1240, 1381) reviewed and either streichen or rewrite
  - `Gepetto/EC/file_service/tests/test_client_settings.py` — fixture at Z.343-346 stripped of obsolete fields
- **Design decisions to resolve during execution:**
  1. **Privacy filter retention:** The `visible_client_ids` filter today does "server-side filter pending requests by requesting client_id". In Single-User-Gepetto (1 Mirko, 4 active slots), this collapses to identity-filter (Mirko's pending requests are all Mirko-via-some-slot). Decision: remove entirely (recommended) vs. keep as no-op for forward compatibility with multi-user. **Recommended: remove.** A future multi-user scope (BL-036 Multi-device or new BL) would design proper visibility from scratch, not inherit a single-string-list filter.
  2. **Test-Suite drift:** Removing 4 `test_ops_authz.py` tests + reworking 3 `test_http_adapter.py` asserts will reduce passing test count by ~10–15. Drift corridor: −0 to −25. Acceptable, as they're testing now-removed code paths.
  3. **Cross-Review:** Yes. Privacy-filter removal is semantically loaded — ChatGPT review on the Single-User-rationale before code edits.
- **Why READY:** Concrete file list (~7 files), concrete test impact, three documented design questions with clear resolution paths, live D-2 verification confirms current behaviour. CROSS scope (S1 + M² + tests + configs).
- **Risk:** Low–Medium. Functional risk is low (D-2 Smoke validates current behaviour, target behaviour is provably equivalent or stricter). Test-suite-disruption risk is medium (Drift-Korridor must be predicted and verified). 1512/0/0-Baseline asset must be preserved through the WP.
- **Aufwand:** 2–4 h. Mostly mechanical: remove code blocks, strip YAML, rewrite tests. Cross-review for Privacy-decision is short.
- **Dependencies:** BL-046 Slice 1 fully merged and tagged (`v1.52.0`). MKStore and `extract_and_validate_ops_client` v1.0+ active on master. No dependency on Slice 2/3/4/5 or BL-048.
- **Not in scope:**
  - UI migration (C-5, separate WP)
  - MCP-Authz refactor
  - Multi-User design (would be its own NEW backlog item)
  - `/ops/clients/*` endpoint changes (already C-3-clean)
  - Actor≠Actor invariant (`check_actor_non_identity`) — orthogonal, stays
- **History note:** This BL was almost done in-line during BL-046 Slice 1 D-2. Briefly considered, then deferred via DR-11 because it would have destabilized the near-finished Slice 1 (1512 green tests asset) for a refactor whose rationale ("single user, no privacy filter needed") is best argued in its own concept document.

---

## 4. Icebox

Unstructured ideas. Not yet classified. Moves to Section 2 + 3 when clarified.

- UI: Dark mode / theme support (someday)
- M²: Multi-session support for parallel Worker executions?
- Monitoring: Simple health-check dashboard (all services at a glance)
- CROSS: Unified error response format across all services
