# Gepetto OS — Backlog Master

**Version:** v0.8.0  
**Date:** 2026-03-24  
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
| BL-004 | RegistryStore Context Manager (`with` syntax) | EC | S0 | REF | LOCAL | S | READY | 2026-03-24 |
| BL-005 | profile_key → model_id field rename | EC | S5 | REF | CROSS | S | READY | 2026-03-24 |
| BL-011 | Client cleanup (dead code in clients.yaml) | MK | — | REF | CROSS | S | INSUFFICIENT | 2026-03-24 |
| BL-013 | Worker partial filename search heuristic | EC | S5 | FEAT | LOCAL | S | READY | 2026-03-24 |
| BL-027 | Test suite: ENV variables for model names + test file audit | CROSS | — | REF | CROSS | M | IDEA | 2026-03-24 |

### Cluster B — UI/UX Polish

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-009 | Tab-switch destroys Worker execution state + timeout display | EC | UI | BUG | LOCAL | M | READY | 2026-03-24 |
| BL-010 | Approval request popup/notification | EC | UI | FEAT | CROSS | M | READY | 2026-03-24 |
| BL-022 | Client-type from DB instead of hardcoded UI mapping | EC | UI | REF | LOCAL | S | READY | 2026-03-24 |
| BL-023 | Read auto-approve UX warning tooltips | EC | UI | FEAT | LOCAL | S | READY | 2026-03-24 |
| BL-024 | Display token response length for Worker + Chat answers | EC | UI | FEAT | LOCAL | S | IDEA | 2026-03-24 |
| BL-026 | System prompt / bootstrap visible + editable in UI | EC | UI | FEAT | CROSS | M | IDEA | 2026-03-24 |
| BL-030 | Worker badges appear delayed (~1-2s latency) | EC | UI | BUG | LOCAL | S | INSUFFICIENT | 2026-03-24 |
| BL-033 | UI effective launch info — still current and useful? | EC | UI | REF | LOCAL | S | IDEA | 2026-03-24 |

### Cluster C — Governance & Security

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-007 | M² rate limiting | M2 | — | FEAT | CROSS | M | IDEA | 2026-03-24 |
| BL-008 | MCP Adapter → HTTP-Bridge kill-switch | EC | S1 | FEAT | LOCAL | M | IDEA | 2026-03-24 |
| BL-012 | Local client read-approval workflow | M2 | — | FEAT | CROSS | M | INSUFFICIENT | 2026-03-24 |
| BL-015 | M² budget / redaction / HMAC | M2 | — | NEW | ARCH | L | IDEA | 2026-03-24 |
| BL-037 | Security audit for Gepetto OS | CROSS | — | SPIKE | CROSS | M | IDEA | 2026-03-24 |

### Cluster D — Spark Housekeeping

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-018 | NVIDIA bugreport: Scout+rc7 MoE deadlock SM121 | SPARK | — | BUG | LOCAL | S | INSUFFICIENT | 2026-03-20 |
| BL-019 | NVIDIA bugreport: Phi-4 vLLM fp8 scaling factors | SPARK | — | BUG | LOCAL | S | INSUFFICIENT | 2026-03-20 |
| BL-020 | Consolidate model caches (two cache dirs) | SPARK | — | OPS | LOCAL | S | INSUFFICIENT | 2026-03-24 |
| BL-021 | Clean old containers (vLLM 26.01, TRT rc2) | SPARK | — | OPS | LOCAL | S | INSUFFICIENT | 2026-03-24 |
| BL-039 | Automated LLM container update checks | SPARK | Agent | FEAT | LOCAL | M | IDEA | 2026-03-24 |
| BL-034 | Unified runtime management: Ollama via Agent + UI consolidation | SPARK | Agent | FEAT | CROSS | L | IDEA | 2026-03-24 |

### Cluster E — Architecture Evolution (Triangle Review)

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-001 | Epoptis: Observer subsystem (telemetry, audit, anomaly) | EPOPTIS | — | NEW | ARCH | XL | INSUFFICIENT | 2026-03-24 |
| BL-014 | CORDIS rebuild (dialectical knowledge base) | CORDIS | — | RESEARCH | ARCH | XL | IDEA | 2026-03-24 |
| BL-029 | Domain restructuring: EC Router→M2, Spark Agent→EC? | CROSS | — | RESEARCH | ARCH | XL | IDEA | 2026-03-24 |
| BL-036 | Multi-device setup (second device, laptop workflow) | INFRA | — | NEW | ARCH | XL | IDEA | 2026-03-24 |
| BL-041 | EC/Router rework: streaming, direct connect, discovery | EC | S2 | RESEARCH | ARCH | XL | IDEA | 2026-03-24 |

### Cluster F — Infrastructure, Data & Services

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-002 | S2 RuntimeManager → direct Registry read (REF-1) | EC | S2 | REF | CROSS | M | READY | 2026-03-24 |
| BL-003 | ProfileConfig → InstanceWithModel unification (REF-2) | EC | S2 | REF | LOCAL | M | INSUFFICIENT | 2026-03-24 |
| BL-006 | Git Service (Phase 2.9.5) | EC | — | NEW | CROSS | L | INSUFFICIENT | 2025-xx-xx |
| BL-016 | Spark Wave 3: 14 new profiles | SPARK | Agent | OPS | LOCAL | L | INSUFFICIENT | 2026-03-20 |
| BL-017 | SGLang runtime integration | SPARK | Agent | SPIKE | CROSS | L | IDEA | 2026-03-24 |
| BL-031 | M² profiles: duplicate model_id keying (TRT overwrites vLLM) | M2 | — | BUG | CROSS | S | INSUFFICIENT | 2026-03-24 |
| BL-032 | S0 LLM database expansion (capabilities, parser, weaknesses) | EC | S0 | FEAT | CROSS | M | IDEA | 2026-03-24 |
| BL-038 | Startup sequence optimization (parallel starts, config cache) | INFRA | — | FEAT | CROSS | M | IDEA | 2026-03-24 |
| BL-042 | ChatGPT as client via MCP or HTTP | EC | S1 | FEAT | CROSS | M | IDEA | 2026-03-24 |
| BL-043 | Health endpoints: MCP/HTTP active connectivity check | EC | — | FEAT | CROSS | S | IDEA | 2026-03-24 |
| BL-044 | Factsheets update (all component fact sheets) | CROSS | — | OPS | LOCAL | M | IDEA | 2026-03-24 |

### Cluster G — Research & Spikes

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-025 | Worker capability verification + max context check | CROSS | — | SPIKE | CROSS | M | IDEA | 2026-03-24 |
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

### BL-002 — S2 RuntimeManager → direct Registry read (REF-1)

**Type:** `REF` | **Maturity:** `READY` | **Last verified:** 2026-03-24

- **Problem:** S2 builds stale Pydantic snapshot at startup. Blocks Multi-Device (WP 3.9).
- **Affected Files:** `EC/router/config/runtimes_loader.py` (~310), `runtimes_schema.py` (~250), `core/runtime_manager.py` (~900), `service.py` (~180), tests (~500).
- **Recommended:** Option A (live-read per request, ~150-200 LOC Δ).
- **Dependencies:** Blocks BL-003. Relevant for BL-036 (Multi-Device).
- **Acceptance Criteria:** Live profile data without restart. All tests pass.

---

### BL-003 — ProfileConfig → InstanceWithModel unification (REF-2)

**Type:** `REF` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2026-03-24

- **Problem:** `ProfileConfig` (Pydantic) and `InstanceWithModel` (dataclass) = same data, different field names. ~15 files reference `ProfileConfig`.
- **Recommended:** Full replace (~300-400 LOC Δ).
- **Dependencies:** Depends on BL-002.
- **Why INSUFFICIENT:** Blocked by dependency on BL-002.

---

### BL-004 — RegistryStore Context Manager

**Type:** `REF` | **Maturity:** `READY` | **Last verified:** 2026-03-24

- **Target:** Add `__enter__/__exit__` to `RegistryStore`. ~5 LOC minimal.
- **Affected Files:** `EC/registry/store.py`, optionally `M2/service.py`.
- **Acceptance Criteria:** All 1000 tests pass. `with RegistryStore() as store:` works.

---

### BL-005 — profile_key → model_id field rename

**Type:** `REF` | **Maturity:** `READY` | **Last verified:** 2026-03-24

- **Problem:** 10 locations across ~15 files still use `profile_key`/`model_profile`. Values already `model_id`.
- **Recommended:** Big-Bang rename, single commit (~80-100 LOC Δ).
- **Acceptance Criteria:** No `profile_key`/`model_profile` in M2/S5 code. All tests pass.

---

### BL-006 — Git Service (Phase 2.9.5)

**Type:** `NEW` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2025-xx-xx

- **Why INSUFFICIENT:** Spec predates current architecture. Needs fresh IST analysis.

---

### BL-007 — M² rate limiting

**Type:** `FEAT` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24

- **Goal:** Prevent worker request flooding. Strategy undefined. No incidents yet.

---

### BL-008 — MCP Adapter → HTTP-Bridge kill-switch

**Type:** `FEAT` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24

- **Goal:** Config flag to switch S1 transport MCP→HTTP. See also BL-028 (broader research).

---

### BL-009 — Tab-switch destroys Worker execution state + timeout display

**Type:** `BUG` | **Maturity:** `READY` | **Last verified:** 2026-03-24

- **Root Cause (verified):** `service-hub.js` line 114: `innerHTML = ''` destroys DOM.
- **Additional symptoms:** S5 timeout error displayed without checking if Worker still running. "S5 offline" shown after model stops.
- **Recommended:** Option A (DOM Caching, ~4h). Quick-fix Option C (max_tokens only, ~15min).
- **Affected Files:** `EC/ui/js/service-hub.js`, `EC/ui/js/panels/chat-heavy-view.js`

---

### BL-010 — Approval request popup/notification

**Type:** `FEAT` | **Maturity:** `READY` | **Last verified:** 2026-03-24

- **Goal:** Notify operator within 2s of pending write. Browser Notification API + tab-title flash. ~2h, no backend.

---

### BL-011 — Client cleanup (dead code in clients.yaml)

**Type:** `REF` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2026-03-24

- **Finding:** `chatgpt_desktop` dead, `gepetto_router`/`gepetto_ui` unclear, 3 active.
- **Why INSUFFICIENT:** Need codebase grep. ~1.5h total.

---

### BL-012 — Local client read-approval workflow

**Type:** `FEAT` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2026-03-24

- **Phase 1:** Accept status quo + tooltip (BL-023). **Phase 2:** Unified read approval (~8h+, separate WP).
- **Why INSUFFICIENT:** Phase 2 architecture undefined.

---

### BL-013 — Worker partial filename search heuristic

**Type:** `FEAT` | **Maturity:** `READY` | **Last verified:** 2026-03-24

- **Solution:** Add FILE RESILIENCE heuristic to `worker_instructions.yaml` (~5 lines YAML). Instruction-layer fix.
- **Acceptance Criteria:** Tested with ≥2 models.

---

### BL-014 — CORDIS rebuild (dialectical knowledge base)

**Type:** `RESEARCH` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24 | `PROTECTED`

- **Dependencies:** BL-001 (Epoptis first). No analysis yet.

---

### BL-015 — M² budget / redaction / HMAC

**Type:** `NEW` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24 | `PROTECTED`

- **Trigger:** External API providers. No urgency yet.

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

### BL-019 — NVIDIA bugreport: Phi-4 vLLM fp8 scaling

**Type:** `BUG` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2026-03-20

- **External dependency.** Bugreport status unknown.

---

### BL-020 — Consolidate model caches

**Type:** `OPS` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2026-03-24

- **Why INSUFFICIENT:** Which directories? Need Spark filesystem inspection.

---

### BL-021 — Clean old containers

**Type:** `OPS` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2026-03-24

- **Why INSUFFICIENT:** Need cross-check Registry DB + profile scripts against container images.

---

### BL-022 — Client-type from DB instead of hardcoded UI mapping

**Type:** `REF` | **Maturity:** `READY` | **Last verified:** 2026-03-24

- **Target:** `GET /ops/clients` + `client_type` field. Remove hardcoded `getClientType()`. ~30min. Synergy with BL-011.

---

### BL-023 — Read auto-approve UX warning tooltips

**Type:** `FEAT` | **Maturity:** `READY` | **Last verified:** 2026-03-24

- **Target:** Context-dependent tooltips on read checkboxes. ~30min. Benefits from BL-022.

---

### BL-024 — Display token response length for Worker + Chat answers

**Type:** `FEAT` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24

- **Goal:** Show token count of LLM responses in UI. Helps tune max_tokens.
- **Why IDEA:** Need to check what token data S5/S2 already return.

---

### BL-025 — Worker capability verification + max context check

**Type:** `SPIKE` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24

- **Goal:** Verify GPT-OSS and Llama worker capabilities. Check max usable context per model. Scope to be refined.

---

### BL-026 — System prompt / bootstrap visible + editable in UI

**Type:** `FEAT` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24

- **Goal:** Operator can view/modify Worker system prompt from Workbench UI. Governance question: should operators override MK instructions?

---

### BL-027 — Test suite: ENV variables for model names + test file audit

**Type:** `REF` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24

- **Goal:** Audit tests for hardcoded model names. Investigate ENV variable approach.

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

### BL-030 — Worker badges appear delayed (~1-2s latency)

**Type:** `BUG` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2026-03-24

- **Root Cause:** M² `/api/profiles` aggregation takes ~1-2s (two internal HTTP calls). Inherent latency, not a code bug.
- **Why INSUFFICIENT:** Cost/benefit analysis needed. Options: accept, loading indicator, optimistic rendering, cache.

---

### BL-031 — M² profiles: duplicate model_id keying (TRT overwrites vLLM)

**Type:** `BUG` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2026-03-24

- **Symptom:** Dict keyed by `model_id` — duplicate entries overwrite. Fix direction: key by `runtime_profile_id`.
- **Why INSUFFICIENT:** Exact M2 code location and UI impact not verified.

---

### BL-032 — S0 LLM database expansion (capabilities, parser, weaknesses)

**Type:** `FEAT` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24

- **Goal:** Expand S0 `models` table. Data source: Spark Agent can feed VRAM usage, config data, runtime versions.
- **Why IDEA:** No schema defined. Population strategy undefined.

---

### BL-033 — UI effective launch info — still current and useful?

**Type:** `REF` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24

- **Goal:** Review and clean up launch info in UI. May be stale post-WP-3.4x.

---

### BL-034 — Unified runtime management: Ollama via Agent + UI consolidation

**Type:** `FEAT` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24

- **Problem:** Ollama runs on Spark but is treated differently from vLLM/TRT: always-on system service, no Agent start/stop API, separate chat window in UI. This creates a false separation — all runtimes run on the same device.
- **Goal (primary — Spark Agent):** Spark Agent gets start/stop API for Ollama models, making all runtimes (vLLM, TRT, Ollama, potentially SGLang) uniformly manageable through the Agent. S0 Registry tracks Ollama lifecycle status like any other runtime.
- **Goal (secondary — UI):** With all runtimes under one Agent, the two separate chat windows (Ollama vs Spark runtimes) no longer have a reason to exist. Consolidate to a single chat interface that shows all available models regardless of runtime. Preparation for Multi-Device (BL-036).
- **Affected Components:** Spark Agent (new Ollama start/stop endpoints), S0 Registry (Ollama status tracking), EC/UI (chat window consolidation, model dropdown unification).
- **Dependencies:** Should be done before BL-036 (Multi-Device). Related to BL-041 (Router rework).
- **Why IDEA:** No analysis on Ollama lifecycle management via Agent. Different model than container-based runtimes (system service vs Docker). UI consolidation scope undefined.
- **Merged from:** BL-034 (Ollama start/stop via UI) + BL-035 (reduce chat windows from two to one).

---

### BL-036 — Multi-device setup (second device, laptop workflow)

**Type:** `NEW` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24 | `PROTECTED`

- **Vision:** Second device with full workflow. Dependencies: BL-002, BL-034. Relates to WP 3.9.

---

### BL-037 — Security audit for Gepetto OS

**Type:** `SPIKE` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24

- **Question:** Security vulnerabilities? Network exposure, auth gaps, injection vectors. 1-2 day spike.

---

### BL-038 — Startup sequence optimization (parallel starts, config cache)

**Type:** `FEAT` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24

- **Goal:** Accelerate Gepetto startup. Areas: parallel starts, config caching, direct JSON parsing, enhanced health checks, logging improvements, pre-flight checks, config loader robustness, legacy mode feedback.
- **Affected Files:** `Start_Gepetto_Workbench.ps1`, `config/loader.py`.
- **Why IDEA:** No profiling data. Need to measure bottlenecks first.

---

### BL-039 — Automated LLM container update checks

**Type:** `FEAT` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24

- **Goal:** Auto-detect new container versions for vLLM/TRT/SGLang on Spark. Alert or auto-download.
- **Why IDEA:** No analysis on NGC API / Docker Hub tag polling.

---

### BL-041 — EC/Router rework: streaming, direct connect, discovery

**Type:** `RESEARCH` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24 | `PROTECTED`

- **Topic:** Streaming (SSE/WebSocket), direct connect (UI→LLM bypass Router), auto-discovery.
- **Motivation:** Current request/response requires full response before display. Streaming improves UX.
- **Dependencies:** Related to BL-002, BL-029, BL-036.

---

### BL-042 — ChatGPT as client via MCP or HTTP

**Type:** `FEAT` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24

- **Goal:** Integrate ChatGPT as client. `chatgpt_desktop` exists in `clients.yaml` (dead code, BL-011). This would bring it to life.
- **Why IDEA:** ChatGPT MCP support status unknown. Research needed.

---

### BL-043 — Health endpoints: MCP/HTTP active connectivity check

**Type:** `FEAT` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24

- **Goal:** Health checks should actively test downstream connectivity, not just return "healthy". Deep health vs shallow health.
- **Why IDEA:** No analysis on current check depth vs need.

---

### BL-044 — Factsheets update (all component fact sheets)

**Type:** `OPS` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24

- **Goal:** Update all `FACT_SHEET_*.md` in `Workspace/` to reflect post-Phase 3 architecture.
- **Why IDEA:** No inventory of which sheets exist or are stale.

---

## 4. Icebox

Unstructured ideas. Not yet classified. Moves to Section 2 + 3 when clarified.

- UI: Dark mode / theme support (someday)
- M²: Multi-session support for parallel Worker executions?
- Monitoring: Simple health-check dashboard (all services at a glance)
- CROSS: Unified error response format across all services
