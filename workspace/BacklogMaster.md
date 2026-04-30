# Gepetto OS — Backlog Master

**Version:** v0.31.0  
**Date:** 2026-04-30  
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

*(empty after BL-047 closure 2026-04-30)*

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
| BL-046 | Gepetto Data Architecture Rebuild | CROSS | — | REF | ARCH | XL | DONE (v1) | 2026-04-29 |
| BL-050 | Profile Generator Infrastructure (DB → Script + Spec-YAML) | EC | S0 | NEW | CROSS | L | IDEA | 2026-04-29 |
| BL-051 | Governance UI Consumer Boundary Rebuild | CROSS | UI | REF | ARCH | XL | READY | 2026-04-28 |
| BL-052 | Phase 4.1.1 Reactivation: Profile + Runtime Refresh | CROSS | — | OPS | CROSS | L | IDEA | 2026-04-29 |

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

### Cluster H — Documentation

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-053 | Documentation Refresh Sweep (post-BL-051) | CROSS | — | OPS | CROSS | M | IDEA | 2026-04-30 |

---

## 2a. Strategic Sequence (post BL-046 v1)

The agreed execution order following BL-046 Slice 2 Compact merge (`v1.53.0`, 2026-04-29):

| # | Item | Rationale |
|---|------|-----------|
| 1 | ~~BL-047~~ | DONE 2026-04-30 — promoted to `Gepetto/EC/registry/test_support.py`, 4 import sites updated, 1040 tests green |
| 2 | BL-048 | PolicyEngine 3-way decision consumption normalization — BL-046 carry-out, S-size |
| 3 | BL-049 | Remove legacy YAML authz from /ops/* — clears parallel layers before BL-051 adds new endpoints |
| 4 | BL-051 | Governance UI Consumer Boundary Rebuild — XL, the major piece |
| 5 | Catch-Up (TBD) | Items organically surfacing during 1–4. No BL allocated today; intake via BacklogMaster §0 discipline as findings emerge |
| 6 | **BL-050 + BL-052 coupled** | Generator built and used in the same breath on the Profile-Refresh use case (Phase 4.1.1). Generator avoids being built on hypotheses; 4.1.1 avoids being executed without tooling |

Sequence is binding for ordering decisions. Items can split into multiple WPs if scope warrants, but the relative order does not change without explicit re-decision. **Position #1 (BL-047) closed 2026-04-30; current sequence head is #2 (BL-048).**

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

**Type:** `REF` | **Maturity:** `DONE (v1)` | **Last verified:** 2026-04-29 | `PROTECTED`

- **Status (2026-04-29):** v1 closed via Path α′. Slice 2 Compact merged + tagged (`v1.53.0`, commit `c456830`). Slice 4 vacated and lifted into BL-051. Phase 4.3 Smoke D/E/F deferred to BL-051. UI-Consumer-Boundary defects G1/G2 (Governance Panel) carried into BL-051 Pre-Scope. Charter v0.8.0 closure language: *"BL-046 closes backend DB-truth migration. UI consumer process contract identified and deferred to BL-051. Known residual debt: UI DTO boundary + runtime lifecycle ownership."*
- **Governing Document:** `workspace/BL-046_Charter.md` (v0.8.0, kept active in workspace because Charter content remains relevant for BL-051). All other BL-046 documents migrated to `workspace/Finished/`.
- **Genesis:** Emerged from Phase 4.1.1x Breakout BL-032. During BL-032 execution, structural weaknesses in the profile/client/persistence architecture became apparent. Rather than patching, a full architecture alignment was concepted and approved (see Charter evolution history).
- **Scope (executed):**
  - Slice 0: Persistence infrastructure (migration runner, seed sources, bootstrap logic) ✅
  - Slice 1: MK Governance DB + Client migration ✅
  - Slice 2 Compact: EC Registry schema consolidation ✅
  - Slice 3: Generator infrastructure → **deferred to BL-050** (separate item)
  - Slice 4: Consumer migration + Read-Directness + DTO layer → **lifted to BL-051**
  - Slice 5: Live DoD → **redefined as minimal stabilization**, executed within Path α′
- **Absorbs (executed):** BL-032 (S0 LLM database expansion), BL-025 (Worker capability verification + max context). BL-041 partially absorbed (discovery + direct connect, streaming remains).
- **Key Invariants delivered (KR-1 through KR-18):** Two physically separated stores (MK governance + EC registry). Unidirectional data flow (DB as master, scripts as derived artifacts). Tooling split (Governance Tooling vs. Registry Tooling). Public-Safe Discovery bypasses M² with curated DTOs (UI consumption deferred to BL-051). UI is normal EC service, not admin. Ollama is explicit special case. Persistence gate before DB changes ✅.
- **Validated against:** Target_Architecture.md v1.1.
- **Retention:** Item kept in backlog as `DONE (v1)` rather than removed because (a) Charter v0.8.0 is referenced from successor items (BL-050, BL-051, BL-052), (b) the v1-closure-context informs how those successors are scoped, (c) standard "delete-when-done" rule conflicts with Charter dependency. Removal once BL-051 + BL-050 + BL-052 are complete and Charter is no longer load-bearing.

---

### BL-048 — Normalize AccessService confirmation flow after MK governance migration

**Type:** `REF` | **Maturity:** `READY` | **Last verified:** 2026-04-24

- **Trigger:** After BL-046 Slice 1 close-out (E-3 merge). Created during BL-046 Slice 1 C-1 execution as deliberate carry-out — see `BL-046_Slice_1_Tracker.md` DR-2 in `workspace/Finished/`.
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
- **Dependencies:** BL-046 fully merged and tagged (`v1.53.0`). MKStore and `PolicyEngine` v2.0.0 active on master. No dependency on BL-049/051.
- **Not in scope:**
  - S1 `/ops/clients/*` endpoint retirement (BL-049 territory)
  - Confirmation-workflow UX redesign (separate FEAT if ever needed)
  - PolicyEngine return-type changes (C-1 locked the 3-way contract)
- **Strategic Sequence Position:** #2 in the post-BL-046 strategic sequence (see §2a).

---

### BL-049 — Normalize /ops/* authorization to MK governance (remove legacy YAML authz)

**Type:** `REF` | **Maturity:** `READY` | **Last verified:** 2026-04-26

- **Trigger:** After BL-046 Slice 1 close-out (E-3 merge). Created during BL-046 Slice 1 D-2 execution (post-Smoke) when cross-reading the M² endpoint files revealed that `approve_client_ids` and `visible_client_ids` are still actively consumed in M², despite Tracker DR-4 originally claiming they had become "Dead Config" since C-3. See `BL-046_Slice_1_Tracker.md` DR-4 (corrected) and DR-11 in `workspace/Finished/`.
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
- **Risk:** Low–Medium. Functional risk is low (D-2 Smoke validates current behaviour, target behaviour is provably equivalent or stricter). Test-suite-disruption risk is medium (Drift-Korridor must be predicted and verified). 1040-Tests-baseline asset must be preserved through the WP.
- **Aufwand:** 2–4 h. Mostly mechanical: remove code blocks, strip YAML, rewrite tests. Cross-review for Privacy-decision is short.
- **Dependencies:** BL-046 fully merged and tagged (`v1.53.0`). MKStore and `extract_and_validate_ops_client` v1.0+ active on master. No dependency on BL-051 or BL-048.
- **Not in scope:**
  - UI migration (BL-051 territory)
  - MCP-Authz refactor
  - Multi-User design (would be its own NEW backlog item)
  - `/ops/clients/*` endpoint changes (already C-3-clean)
  - Actor≠Actor invariant (`check_actor_non_identity`) — orthogonal, stays
- **History note:** This BL was almost done in-line during BL-046 Slice 1 D-2. Briefly considered, then deferred via DR-11 because it would have destabilized the near-finished Slice 1 (1512 green tests asset) for a refactor whose rationale ("single user, no privacy filter needed") is best argued in its own concept document.
- **Strategic Sequence Position:** #3 in the post-BL-046 strategic sequence (see §2a). Runs before BL-051 to clear parallel authz layers before BL-051 introduces new endpoints that would otherwise inherit the legacy pattern.

---

### BL-050 — Profile Generator Infrastructure (DB → Script + Spec-YAML)

**Type:** `NEW` | **Maturity:** `IDEA` | **Last verified:** 2026-04-29

- **Strategic coupling (decided 2026-04-29):** BL-050 and BL-052 (Phase 4.1.1 Reactivation) are **executed as a coupled pair** at sequence position #6. The Generator is built and immediately deployed as the productive tool for the Profile + Runtime Refresh use case. This avoids two failure modes: (a) building the Generator on hypotheses without a real use case, then waiting weeks for first productive use, and (b) running 4.1.1 with three manual layers (per Slice-2-Übergangsklausel) and then having no productive trigger left to test the Generator on. The coupling makes the Generator's Round-trip-Verifikation a real Live-Smoke and gives 4.1.1 the tooling it would otherwise force into manual mode. BL-052 acts as fallback if the Generator design proves blocked: 4.1.1 can always retreat to the manual three-layer mode under the Slice-2-Übergangsklausel.
- **Trigger:** Originally Charter §11 Slice 3, deferred during BL-046 Slice 2 planning (2026-04-26) to reduce Slice-2 complexity. Additional trigger: when profile count > ~50 OR Multi-Device (ProArt productive) OR drift incidents between Script/Spec and DB-Row become recurring. **Scope expanded 2026-04-27** to include Spec-YAML generation — see Charter v0.7.6 KR-14 transitional clause.
- **Vision:** Strategy-Pattern-Generator per Runtime (vLLM, TensorRT, SGLang). Reads a `runtime_instances` row from `EC/registry.db`, produces **two outputs in a single pass**: (1) a runnable shell script on the target device, (2) a Spark-Agent spec-YAML for the resolver. Idempotent. Hand-edit detection (warns or overwrites — TBD).
- **Why two outputs in one generator:** Both are derived artifacts from the same DB row, both consume the same runtime-specific configuration (`cli_flags`, `quirks`, KV-cache fields, context bounds). Splitting into two generators would duplicate the runtime-strategy dispatch and the DB-read path. Single Profile-Generator with two output emitters per runtime keeps the responsibility unified.
- **Charter Reference:** KR-14 ("unidirectional data flow: Tooling → DB → Generator → Script + Spec-YAML"). Charter §3.2: "The shell script on the device and the Spark-Agent spec YAML are derived artifacts in the target state, generated from the DB row by BL-050's Profile-Generator."
- **Slice-2-Übergangs-Klausel (refined v0.7.6):** Until BL-050 is executed, three layers coexist: (1) Spec YAML on Spark, **manually maintained**; (2) Shell script on device, **manually maintained**; (3) Registry DB row, single source of truth for reads. Value-level overrides (KV-cache, max-context, dtype) flow via UI → Spark-Agent Resolver → script argv — no script edit needed, no spec-YAML edit needed. Structural changes (new overridable, new constraint, new argv slot, new default) require operator to edit script + spec-YAML + DB row in parallel during the transitional period. BL-050 eliminates this remaining risk. **Coupling note:** BL-052 (Phase 4.1.1) explicitly tests both modes — Generator-driven path becomes primary, Slice-2-Übergangsklausel manual path remains as documented fallback.
- **Scope:**
  - Strategy-Handler per Runtime: `VllmGenerator`, `TrtGenerator`, `SGLangGenerator`. Each consumes the runtime-specific `cli_flags` JSON (validated via Pydantic schemas from BL-046 Slice 2 — already in `tooling.py`) and produces **both** the canonical `*.sh` script template **and** the canonical `*.yaml` spec template.
  - Generator-Library: `Gepetto/EC/registry/generator/` with `base.py` (abstract Strategy with two emit methods: `emit_script()` and `emit_spec()`), `vllm.py`, `trt.py`, `sglang.py`.
  - Resurrection of `spec_generator.py` logic: helper functions + result-dataclasses preserved during Phase 2.3 are reused in the spec emitter. The Phase-2.3 `NotImplementedError` stubs in `generate_spec`, `generate_specs`, `verify_specs` get reactivated, possibly via the new generator package.
  - **Concept-Frage offen:** `overridables`, `exec_template.argv`, `expansion`, `metadata` from the old `agent_spec` JSON — wo leben die in der Spaltenwelt? Drei Optionen (siehe BL-046 Slice 2 Compact Concept v0.3 Phase 3.7 historical note before deletion): (a) neue Spalte `extras_json` als Catch-all, (b) aus `cli_flags`/`quirks` strukturell ableiten + neue Spalte für `argv`, (c) drei separate neue Spalten. Triangle-Review-pflichtig.
  - CLI integration: `python -m Gepetto.EC.registry.cli generate-profile <runtime_profile_id> [--output-script <path>] [--output-spec <path>] [--verify]`. Default deploys both into the corresponding `Spark/profiles/` and `Spark/agent/specs/` directories.
  - Deployment mechanism: Decision Push (Windows-Host → Device via SSH/SCP) vs. Pull (Device polls/pulls from shared mount). Multi-Device-relevant.
  - Hand-edit detection: Hash-Compare. Operator-Warnung bei Drift. Optional: Force-Overwrite.
  - Round-trip-Test: existing manually-curated scripts + spec-YAMLs ↔ generator output. Initial 22 Profile als Verify-Set für beide Outputs.
  - **Coupled-execution scope:** Concept + Implementation produce the Generator; BL-052 then uses it to refresh profiles + runtimes end-to-end. Generator pain points discovered during BL-052 are fixed in-line where small, otherwise documented as Catch-Up items.
- **Affected Components:** `EC/registry/` (generator package + tests), `Spark/profiles/` (script deployment target), `Spark/agent/specs/` (spec-YAML deployment target), `ProArt/profiles/` (when multi-device active), `master.md` §3 (Golden Path: regenerate profile script + spec).
- **Why IDEA:**
  - Generator-Templates noch nicht designt (per Runtime ein Jinja2-Template? Inline Python-String-Format? Zwei Templates pro Runtime?)
  - Datenmodell-Frage für `overridables`/`exec_template`/`expansion`/`metadata` offen (siehe oben).
  - Deployment-Mechanismus offen: Push vs. Pull. Multi-Device-Implikationen unklar.
  - Hand-edit-Strategie offen: Hard-Overwrite (Charter-konform, aber Operator-feindlich) vs. Warn-and-skip vs. Three-way-Merge.
  - Round-trip-Verifikation nötig: kann der Generator die heute manuell gepflegten Scripts + Spec-YAMLs byte-genau reproduzieren? Wenn nein, sind die Artefakte oder die DB-Rows die richtige Quelle?
- **Dependencies:**
  - BL-046 Slice 2 fully merged (`v1.53.0`) ✅. Specifically: `cli_flags` JSON-Field + Pydantic-Schemas pro Runtime + `created_via` Provenance + helper functions in `spec_generator.py` (preserved during Phase 2.3 stub).
  - BL-051 fully merged (consumer migration done — Generator can assume UI consumes via DTOs, not raw fields).
  - BL-052 executed in coupled mode (Generator's productive use case).
- **Estimated Aufwand:** L. Vergleichbar zu Slice 1 oder Slice 2 (~2-3 Wochen wenn produktiv). Scope-Erweiterung von 2026-04-27 (Spec-YAML zusätzlich zu Script) addiert moderaten Aufwand — die Strategy-Skeletons existieren ohnehin pro Runtime, Spec-Emitter ist eine zusätzliche Methode pro Strategy.
- **Not in Scope:**
  - UI-Edit-Workflow für Profile (eigenes FEAT)
  - Auto-Profile-Discovery aus laufenden Containern (Reverse-Engineering)
  - Multi-Tenant-Generator (mehrere `EC/registry.db` parallel)
- **Strategic Sequence Position:** #6a in the post-BL-046 strategic sequence (see §2a). Coupled with BL-052 (#6b).

---

### BL-051 — Governance UI Consumer Boundary Rebuild

**Type:** `REF` | **Maturity:** `READY` | **Last verified:** 2026-04-30 | `PROTECTED`

- **Governing Document:** `workspace/Finished/BL-046_Governance_Process_v1.0.md` (v1.0, APPROVED, 830 lines, Target-Architecture-validated CONFORMANT). Note: file lives in `Finished/` as part of BL-046 closure, but remains the authoritative spec for BL-051. Process Doc consistency must be verified against `master` HEAD at BL-051 concept-start, since BL-048 and BL-049 may have shifted some referenced files.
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
- **Dependencies:** BL-046 fully merged (`v1.53.0`) ✅. BL-048 + BL-049 should be merged before BL-051 starts so that the Governance authorization layer is single-sourced and the new BL-051 endpoints inherit a clean pattern. New branch `feature/bl-051-ui-consumer-rebuild` opens AFTER BL-049 merge, not before.
- **Risk:** Medium. Architectural completeness goal vs. session-count discipline. Mitigated by panel-by-panel migration (each panel is a checkpoint), DTO scaffold first (contract before implementation), and Smoke restoration as gating criterion before Charter v0.9.0.
- **Pre-Scope additions (from BL-046 v1 closing smoke 2026-04-28 + Operator process review 2026-04-30):** During the Path α′ closing smoke run (Smoke 3+5 PASS), two UI-Consumer-Boundary defects (G1, G2) surfaced in the Governance Panel. On 2026-04-30, an Operator process-review session walked through the full Governance + Runtime-Launcher variable-parameter surface and surfaced four additional items (G3–G6). All six are **not** Path α′ blockers but belong structurally in BL-051 and are recorded here so the Concept author has them in scope from day one:
  - **G1 — Client display name drift (Governance):** `governance-panel.js:569` renders the raw slot identifier (`internal_0`, `external_3`, …) in the Client column. UI must consume `display_name` from the `/access/clients` response. Backend extension required: `/access/clients` response payload must include `display_name` and `client_type` per row. Hardcoded `getClientType()` map at `governance-panel.js:626-633` (with stale IDs `claude_desktop`, `chatgpt_desktop`, `spark_llm`, `gepetto_ui`) is removed in the same migration. Resolution path: GovernanceClientDTO at S1 boundary, UI consumes typed fields. Rationale: the slot indirection is the architectural primitive (per Charter §3); slot IDs are infrastructure, never user-facing strings.
  - **G2 — Active-vs-inactive client filter (Governance):** All seven slots (`external_1..3`, `internal_0..3`) are currently rendered unconditionally, regardless of whether they are bound to a real client. UI should either filter to bound slots only, or render unbound slots greyed-out with a hint. Backend extension required: `/access/clients` exposes a binding signal (e.g., `is_bound` derived from `display_name IS NOT NULL`, or an explicit column). Open during BL-051 Concept: which signal, and which UX (filter vs. greyed). Operator preference recorded 2026-04-28: show only operationally active clients (current set: `external_1=Claude`, `internal_2=Spark`); evaluate filter-vs-grey-out at concept time.
  - **G3 — KV-Cache DType as variable parameter (Runtime-Launcher):** Operator-side variable parameter is per-profile KV-cache **dtype** in addition to KV-cache budget. Today the dtype lives only in `runtime_instances.cli_flags` JSON or implicitly in the launch-script template, with no UI-stable field. BL-051 must specify a `runtime_instances.kv_cache_dtype_ui_value` column (analogous to `kv_cache_budget_ui_value`) plus DTO surface plus consumer in the Runtime-Launch panel. Open during BL-051 Concept: allowed value set per runtime (vLLM vs TRT differ), validation location, fallback semantics if a runtime does not support dtype selection.
  - **G4 — Worker Context as variable parameter (Runtime-Launcher, Worker profiles only):** For runtime profiles whose `client_type` is Worker (S5 capable), an additional variable parameter exists: the Worker-specific context window override. Today this has no UI-stable field. BL-051 must specify `runtime_instances.worker_context_ui_value` (or equivalent) restricted to Worker profiles, plus DTO + Runtime-Launch UI element conditional on profile type. Open during BL-051 Concept: column nullable for non-Worker rows vs. separate join table; relationship to `max_context_ui_value` (one-of vs. additive).
  - **G5 — Session invalidation on workspace-root change (Workflow rule):** When the operator changes `clients.workspace_root` for a client that currently holds an active read-session, the session must be invalidated (no read access continues across the boundary change). Today this rule is undocumented. BL-051 must specify the writer (S1 endpoint that mutates `workspace_root`) as the actor that invalidates the session, plus the user-facing UI confirmation when the change would invalidate a live session. Resolution path: pure server-side workflow rule, surfaces as DTO field `would_invalidate_active_session` in the change-preview endpoint.
  - **G6 — MCP-Config-vs-UI-Workspace-Root authority (Architecture decision):** Today `claude_desktop_config.json` hardcodes `D:\Lab` as the MCP-adapter root path. Once `clients.workspace_root` becomes per-client-mutable via UI (G5 base), authority resolution must be specified: (a) MCP-config is bootstrap-only, S1 always validates Read/Write against `clients.workspace_root` (DB authoritative); (b) MCP-config is authoritative, UI setting is informational only (today's de-facto behaviour); (c) MCP-config is overridden by UI setting, requires per-request workspace validation in S1. Recommendation pending Concept-phase Triangle Review. Note: this decision interacts with BL-048 only if option (a) or (c) is chosen — in those cases `check_access()` gains an additional workspace-validation hook that should be designed coherently with the BL-048 PolicyEngine-3-way consumption work, even if implemented later.

  Pre-Scope items G1–G2 are pure UI-Consumer-Boundary work. G3–G4 add schema columns + DTO fields + UI consumers. G5 is a workflow rule on the workspace-root writer. G6 is an architecture decision with cross-cutting impact (S1 `check_access()`, MCP adapter trust model, UI workspace editor). Affected files anticipated: `Gepetto/EC/file_service/router_*.py` (S1 endpoint extensions for G1/G2/G5/G6), `Gepetto/EC/file_service/access_service.py` (G6 if option a/c chosen), `Gepetto/EC/router/*` (G3/G4 DTO + endpoint), `Gepetto/EC/ui/js/panels/governance-panel.js` (G1/G2/G5 renderer), `Gepetto/EC/ui/js/panels/runtime-launch-panel.js` (G3/G4 controls), DB migrations for new `runtime_instances` columns.

- **Not in scope:**
  - BL-050 Profile Generator (separate item, runs after BL-051 in coupled mode with BL-052).
  - Multi-Device productive (ProArt rollout — separate item).
  - Streaming (BL-041 — independent transport-layer concern).
  - MCP Adapter trust model (open question, may become own backlog item).
- **Strategic Sequence Position:** #4 in the post-BL-046 strategic sequence (see §2a).

---

### BL-052 — Phase 4.1.1 Reactivation: Profile + Runtime Refresh

**Type:** `OPS` | **Maturity:** `IDEA` | **Last verified:** 2026-04-29

- **Stub note (2026-04-29):** This is a stub entry. The detailed scope is intentionally deferred to the moment when BL-052 becomes current (after BL-051 close-out). The stub records the strategic intent, the coupling with BL-050, and the historical link to the unfinished Phase 4.1.1 work, so that none of this context is reconstructed from memory at execution time.
- **Vision:** End-to-end refresh of LLM models, runtime profiles, and container images on the Spark deployment, using the BL-050 Profile-Generator as the productive tool. First real exercise of the BL-046 DB-truth + BL-051 UI-consumer-DTO + BL-050 Generator chain in a single use case.
- **Genesis:** Phase 4.1.1 ("LLM Assessment Center, erster Epoptis-Bewohner") was the originally-scheduled next phase before BL-032 broke out and pulled focus into the data architecture rebuild (BL-046). The Phase 4.1.1 documents (`WP_4.1.1_Assessment_Center.md`, `WP_4.1_Second_Node.md`) remain in the active workspace and are the starting reference for the reactivation scope.
- **Coupling with BL-050:** Per the strategic sequence decision of 2026-04-29, BL-050 (Profile Generator) and BL-052 (4.1.1 Reactivation) are executed as a coupled pair at sequence position #6. BL-050 builds the Generator; BL-052 deploys it productively for the first time. Without this coupling, either BL-050 ends up built on hypothesis (no productive use case for weeks) or BL-052 ends up executed manually (defeating the purpose of having a Generator). The coupling is the synthesis. See BL-050 Detail Card → "Strategic coupling".
- **Anticipated scope (placeholder, not authoritative):**
  - Update model handles to current NVFP4 conventions (resolves residual FP4→NVFP4 references that BL-047 explicitly did NOT clean up).
  - Refresh container images per Section 4 of master.md (vLLM, TRT, SGLang) to current pinned versions.
  - Re-import affected `runtime_instances` rows via Generator round-trip.
  - Verify all currently-deployed profiles produce green smoke.
  - Discover and document any DB-structure weaknesses that only surface under real refresh load (this is the operator-stated value-driver for the reactivation: stress-test of the BL-046 backend in actual use).
  - Catch-up on any FP4→NVFP4 stale references in tests/docstrings exposed by the refresh.
- **Why IDEA:**
  - Detailed scope deliberately deferred until execution time (per stub-style policy agreed 2026-04-29).
  - Generator behavior (BL-050) not yet known — actual scope will adapt to what the Generator produces or fails to produce.
  - Phase 4.1.1 documents may need updating to reflect the BL-046 + BL-051 architecture changes; that update is part of BL-052 execution, not pre-work.
- **Dependencies:**
  - BL-051 fully merged (UI consumer migration done).
  - BL-050 implementation ready to deploy (Generator is the productive tool for this BL).
  - All four catch-up sources merged and stable (BL-047, BL-048, BL-049, any organic Catch-Up BL).
- **Estimated Aufwand:** L. Comparable to a Slice-level effort. Mostly OPS work (run the Generator, refresh profiles, re-deploy, verify), but with discovery overhead that is hard to estimate up front — this is the first end-to-end productive use of the new architecture.
- **Not in scope:**
  - Multi-Device productive (ProArt rollout — separate item).
  - Adding new LLM models beyond the current refresh set.
  - Container update automation (BL-039).
- **Strategic Sequence Position:** #6b in the post-BL-046 strategic sequence (see §2a). Coupled with BL-050 (#6a).

---

### BL-053 — Documentation Refresh Sweep (post-BL-051)

**Type:** `OPS` | **Maturity:** `IDEA` | **Last verified:** 2026-04-30

- **Trigger:** BL-051 closure. Until then, all Fact Sheets are frozen per master.md §6 Documentation Freeze rule.
- **Vision:** Sweep of all Fact Sheets (`workspace/FACT_SHEET_*.md`, `Gepetto/**/FACT_SHEET.md`) against the post-BL-051 code state. Re-establish documentation truth after the BL-046 + BL-047 + BL-048 + BL-049 + BL-051 cumulative changes.
- **Known inconsistencies that will be resolved here (Catch-Up log):**
  - `Gepetto/EC/registry/FACT_SHEET.md` (lines 43–48, 161): references to `python -m Gepetto.EC.registry.admin <cmd>`. The `admin.py` compat shim was dropped 2026-04-30 inline with BL-047 closure work; references must be replaced by `python -m Gepetto.EC.registry.cli <cmd>`.
  - `Gepetto/EC/registry/FACT_SHEET.md` (line 47–48): `generate-specs` examples. The function is a `NotImplementedError` stub since BL-046 Slice 2 Phase 2.3, awaiting BL-050 reactivation. Either remove examples or annotate as "deferred to BL-050".
  - Further inconsistencies expected from BL-051 UI Consumer Boundary Rebuild (S1 / S2 / M² endpoint descriptions, DTO contracts).
  - Further inconsistencies expected from BL-048 + BL-049 (auth and confirmation flow behaviour).
- **Why IDEA now:** Full inconsistency inventory only constructible after BL-051 closes. Pre-categorization would be speculation.
- **Why READY when BL-051 closes:** Sweep methodology is mechanical — each Fact Sheet diffed against current code, discrepancies enumerated, content rewritten.
- **Affected Files:**
  - `workspace/FACT_SHEET_S1_AccessService.md`
  - `workspace/FACT_SHEET_S2_Router.md`
  - `workspace/FACT_SHEET_S3_UI.md`
  - `workspace/FACT_SHEET_M2.md`
  - `workspace/FACT_SHEET_S5_WorkerBee.md`
  - `workspace/FACT_SHEET_SparkAgent.md`
  - `workspace/FACT_SHEET_Config.md`
  - `Gepetto/EC/registry/FACT_SHEET.md`
  - Any further Fact Sheets that exist at BL-051 closure time.
- **Estimated Aufwand:** M. Mostly mechanical write-work after the diff is established. Diff itself can be partly tooled (grep for now-stale names, classes, endpoint paths).
- **Dependencies:** BL-051 fully merged. BL-048 + BL-049 also merged (so the AccessService / ops authz chapters reflect the post-normalization state).
- **Not in scope:**
  - Adding new Fact Sheets for components without one today.
  - Documentation tooling (auto-generation from code, doc CI).
  - User-facing documentation (README, tutorials).
- **Strategic Sequence Position:** Outside the binding sequence. Triggers automatically on BL-051 closure.

---

### BL-042 — ChatGPT as client via MCP or HTTP

**Type:** `FEAT` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24

- **Goal:** Integrate ChatGPT as client. `chatgpt_desktop` exists in `clients.yaml` as forward reservation (kept during BL-011 cleanup). This would bring it to life.
- **Why IDEA:** ChatGPT MCP support status unknown. Research needed.

---

### BL-054 — Database Resilience & Recovery Strategy

**Type:** `SPIKE` | **Maturity:** `IDEA` | **Last verified:** 2026-04-30 | `PROTECTED`

- **Motivation:** Gepetto OS now depends critically on two SQLite databases as Single-Source-of-Truth: `Gepetto/MK/governance/data/governance.db` (clients, slots, policies) and `Gepetto/EC/registry/data/registry.db` (runtime profiles, capabilities, KV-cache, sedcards). Today there is no automatic backup, no corruption detection, no recovery workflow, and no defined fail-mode. Operator unease is well-calibrated: Single-User architecture amplifies the risk because there is no second copy of the same truth running anywhere.
- **Question:** What is the right resilience and recovery strategy for these two databases? "Self-Repair" is deliberately NOT in the title — the right answer might be controlled fail-closed + manual restore from snapshot, not automated repair. SPIKE-first prevents premature commitment to a sexy-but-wrong solution.
- **Sub-questions to clarify before committing to any implementation:**
  1. **Taxonomy:** What classes of failure exist? SQLite header corruption, missing tables, schema drift (DB schema does not match expected version), data drift (rows present but invariants violated), Foreign-Key cross-DB inconsistency (registry references a non-existent client_id), missing migrations, complete file loss. Which are realistic, which are theoretical?
  2. **Detection:** How does Gepetto know a DB is corrupt? At service startup only? Continuous? On every transaction? `bootstrap.check()` covers the schema-version 6-state table but explicitly does NOT classify corruption (cf. `Gepetto/persistence/bootstrap.py` docstring).
  3. **Backup strategy:** Periodic file-snapshots? How many generations, where, rotation policy? Pre-destructive snapshots already exist in `RegistryTooling._auto_export()` (pre-import, pre-delete) but only as JSON of `runtime_instances`, not full DB. Is a `.db.bak` rotation worth the disk cost?
  4. **Recovery decision-tree:** What gets auto-repaired (if anything), what triggers fail-closed, what requires operator intervention? Granularity: per-DB, per-table, per-row?
  5. **Operator UX:** When Gepetto detects "DB corrupt at startup", what are the next 3 steps the operator sees? Restore-from-backup CLI command, diagnostic dump, escalation path?
  6. **Cross-DB integrity:** When `registry.runtime_instances.client_id` references a `governance.clients.client_id` that is missing (cross-DB FK is application-level, not SQL-enforced), is that corruption or just inconsistency? How is it surfaced and resolved?
- **Expected output of the SPIKE:** A short concept document (2–3 pages) that classifies failure modes, recommends a backup/recovery strategy with concrete cost-benefit, and produces zero or more follow-up `NEW` BL items for actual implementation. The SPIKE itself does NOT build anything.
- **Time-box:** 1–2 sessions of analysis. If the SPIKE balloons, the scope is wrong and needs re-cutting.
- **Dependencies:** None hard. Best run after BL-051 closes (when the data architecture is stable post-UI-rebuild). Could run earlier if operator unease grows.
- **Why IDEA:** Resilience strategy is not a one-call decision — it touches backup discipline, operator workflow, fail-mode policy, and possibly cross-DB consistency rules. Concept design pending.
- **Not in scope (of this SPIKE):**
  - Implementation of any backup or recovery mechanism.
  - SQLite-internal corruption diagnostics tooling (this is library territory).
  - Multi-Device replication (separate concern, see BL-036).
- **Strategic Sequence Position:** Outside the binding sequence. May be promoted earlier if a corruption incident occurs.

---

### BL-055 — Registry Seed / Reconstructability

**Type:** `NEW` | **Maturity:** `IDEA` | **Last verified:** 2026-04-30 | `PROTECTED`

- **Trigger:** Architectural gap surfaced 2026-04-30. `Gepetto/MK/governance/seeds/001_all_slots.sql` provides Git-tracked reconstructability for the seven client slots. `Gepetto/EC/registry/` has no equivalent seed mechanism — the ~22 profile rows in `registry.db` exist only in the binary database file, not in any Git-tracked artefact.
- **Implication:** If `registry.db` is lost or corrupted, today's recovery requires manual reconstruction from operator memory or from external backups (e.g. `Z_Archiv\BL-046_Slice2_Compact_backup\registry_dump.sql`, which is not a maintained artefact). The unidirectional "DB as truth, derived artefacts in Git" architecture rests on a foundation that itself is not Git-reconstructible. This is the missing bottom safety layer.
- **Vision:** A canonical, Git-tracked seed/export format for `runtime_instances` rows. Re-running the seed on an empty migrated DB produces the operator's curated profile set bit-identically.
- **Three options for Concept-phase comparison:**
  - **α (SQL seeds):** Like MK governance — raw `INSERT` statements in `Gepetto/EC/registry/seeds/NNN_<desc>.sql`, manually maintained. Pro: same pattern as MK, same tooling (`persistence/seed.py` already supports it). Contra: 49 columns per row, several JSON-string fields, hand-writing SQL is error-prone and unreviewable.
  - **β (DB-export script generates SQL):** A CLI command exports current `runtime_instances` to SQL, which is committed. Pro: hand-writing avoided. Contra: roundtrip still through brittle SQL; JSON fields stay opaque in diffs.
  - **γ (JSON + Pydantic, preferred direction):** Use the existing `RegistryTooling.export_snapshot()` JSON format as canonical seed. Re-import via `RegistryTooling.import_instances()` after migrations. Pro: human-readable diffs, Pydantic validation on read, reuses existing tooling, JSON fields stay structured. Contra: deviates from MK's SQL-seed pattern — introduces a second seed paradigm in the codebase. **Triangle-Review-pflichtig** during Concept phase.
- **Coupling with BL-050 (Profile Generator):** BL-050 builds the Generator DB→Script+Spec. BL-055 builds DB→Seed (Git). Both are derived-artefact pipelines from the same source. Concept phase of BL-050 must decide explicitly: include BL-055 as scope expansion, declare it prerequisite, or run separately as follow-up. Decision recorded in BL-050 Detail Card as Reconstructability Watchpoint.
- **Affected Components:**
  - `Gepetto/EC/registry/seeds/` (new directory)
  - `Gepetto/EC/registry/cli.py` (new `seed-export` / `seed-import` subcommands, or reuse `export` / `import`)
  - `Gepetto/persistence/seed.py` (potentially extend to support JSON-format seeds, if option γ wins)
  - `master.md` §3 (Golden Path: re-seed an empty DB)
- **Why IDEA:** Three real options exist with different tradeoffs. Decision is concept-level, not just implementation. JSON-vs-SQL precedent affects future seed work in any new domain.
- **Estimated Aufwand:** M. Mostly tooling work plus initial seed file generation from current DB state.
- **Dependencies:** None hard. Logical successor to BL-046 Slice 2 (current registry schema is stable). Concept phase coordinates with BL-050 Concept phase via the Watchpoint.
- **Not in scope:**
  - Backup/recovery mechanics (BL-054 territory).
  - Cross-DB consistency tooling.
  - MK governance seed evolution (already exists, separate concern).
- **Strategic Sequence Position:** Outside the binding sequence. Strong candidate for absorption into BL-050 scope if Concept phase agrees.

---

## 4. Icebox

Unstructured ideas. Not yet classified. Moves to Section 2 + 3 when clarified.

- UI: Dark mode / theme support (someday)
- M²: Multi-session support for parallel Worker executions?
- Monitoring: Simple health-check dashboard (all services at a glance)
- CROSS: Unified error response format across all services
