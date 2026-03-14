# Phase 2.21 — Legacy Substance Check: Dump or Recycle

**Version:** v1.0.0
**Date:** 2026-03-14
**Author:** Claude (concept)
**Review 1:** ChatGPT — ✅ Approved (v0.2.0: approve with revisions → v1.0.0: approved)
**Review 2:** Gemini — ✅ Approved
**Review 3:** Mirko — pending
**Note:** This concept intentionally uses an analysis-phase structure. Implementation-order, testing checklists, and handoff artifacts belong to Phase 2.22, which is the execution phase. This deviates from `DevelopmentconceptMaster.md` by design.
**Architecture Reference:** `D:\Lab\Workspace\Target_Architecture.md` v1.0 (APPROVED)
**Predecessor:** Phase 2.20b complete (`v2.20b.2`, 307 tests, 11 MCP tools)

---

## 1. Context & Strategic Goal

### Where We Are

The Gepetto Workbench is operational: Access Service (S1), Router (S2), UI (S3), Caddy (S4), Config (S6), plus M² governance core and MK policy configs. The Target Architecture v1.0 defines the full system vision. Legacy modules (Gateway, WorkerBee, legacy "CORDIS") sit parked in `_legacy/`.

### Where We Want to Go

**Near-term target:** Make the Workbench capable of using **local LLMs as Worker Bees** — models running on Spark (vLLM/TensorRT) that can read code, analyze files, and perform implementation work via the File Service API. This requires:

1. **Clean codebase** — Legacy dead weight must be resolved before adding complexity
2. **Callable interface surface** — Local LLMs need a stable HTTP API / Function Calling contract to interact with EC services (particularly S1/File Service)
3. **M² maturity** — Auth, budget control, and policy enforcement to govern LLM operations safely
4. **Worker Bee orchestration (S5)** — Task contract and state management for local LLMs
5. **System self-knowledge (Epoptis)** — LLMs need context about the codebase they operate on

### Why Legacy Cleanup First

The legacy modules — especially Gateway — **appear to contain** governance logic that may map to M² gaps. Building M² capabilities from scratch while ignoring potentially tested implementations in `_legacy/gateway/` would be wasteful. Phase 2.21 exists to **verify whether this apparent value survives code inspection, runtime compatibility, and dependency analysis**.

### Post-2.21/2.22 Strategic Sequence

After legacy cleanup, the next priority is **not automatically deep M² enrichment**. The real bottleneck for local LLM productivity is likely the **interface contract** — can a Worker Bee reliably call the right tools with stable semantics?

Recommended sequence after 2.22:
1. **Define minimal worker execution contract** (HTTP API surface for LLM Function Calling)
2. **Enrich M² exactly as far as that contract requires** (not further)
3. **Build S5 orchestration** around that contract

This prevents overbuilding governance before the worker path is operationally real.

---

## 2. Approach: Top-Down (Architecture-Driven)

### Method

We do NOT inventory every legacy file bottom-up. Instead:

1. **Identify M² gaps** — What does Target Architecture §2a require that current M² doesn't have?
2. **Check Gateway against gaps** — Does the Gateway have code that fills these gaps? (Verify, don't assume.)
3. **Assess WorkerBee for S5 patterns** — Extract decision patterns, state-machine abstractions, and handoff semantics relevant to future S5, independent of the old embedding model.
4. **Assess legacy "CORDIS" as Epoptis seed** — The legacy module is a system self-knowledge store, not a dialectical knowledge base. Evaluate as N5 material with direct worker relevance.

### Default Posture

**Assume Recycle (concept) is the default verdict. Recycle (code) is the exception that must be proven.** This prevents the common trap of copying old code and spending a week untangling it.

### Decision Criteria

| Verdict | Criteria |
|---------|----------|
| **Recycle (code)** | Passes the Hard Reuse Gate (§2a below) |
| **Recycle (concept)** | Code not directly reusable, but pattern/algorithm/design worth documenting for future build |
| **Dump** | Stale, broken, overlaps with existing code, no conceptual value, or already well-understood pattern |

### §2a — Hard Reuse Gate for "Recycle (code)"

A module qualifies for code-level recycling **only if ALL five conditions are met:**

| # | Condition | Rationale |
|---|-----------|-----------|
| 1 | **Tests pass** in the current environment (Python version, venv) | Untested code is unverified code |
| 2 | **Dependency surface is bounded** — no implicit shared state, circular imports, or hidden coupling to the monolith | Extractability must be real, not theoretical |
| 3 | **Architectural placement is unambiguous** — maps to exactly one target domain/subsystem | Ambiguous placement means unclear responsibility |
| 4 | **No prohibited ownership leakage** — respects MK/M² boundary (§8 of Target Architecture) | Governance violations in recycled code are worse than starting fresh |
| 5 | **Adaptation effort is materially lower than rewrite** — measured in hours, not "feeling" | If it takes as long to adapt as to rewrite, rewrite is always cleaner |

**If any condition fails → downgrade to Recycle (concept).**

---

## 3. Gap Analysis: M² (Current vs. Target)

### M² Target Architecture (§2a) — Four Subsystems

| Subsystem | Target Responsibility | Current M² Status | Gap |
|-----------|----------------------|-------------------|-----|
| **Identity & Trust** | Auth mechanics, TL tracking, session lifecycle | ✅ `session_manager.py`, session stores (in-memory + SQLite) | No HMAC auth, no replay protection, no nonce management, no Trust Level tracking per client |
| **Flow Control** | Request routing, approval queue orchestration, **decision-context assembly** (Three Intelligences synthesis) | ✅ `confirmation_hub.py`, pending write queue, approval polling | No trust-based routing decisions (local vs. external), no escalation logic, no decision-context assembly for MK |
| **Policy Enforcement** | Budget, model allowlist, redaction, **rate limiting / concurrency control** (executes MK rules) | ⚠️ `policy_engine.py` — file access policies only (zones, clients, actions) | No token budget management, no redaction, no model allowlist, no rate limiting for LLM worker requests |
| **Boundary Gating** | Workspace boundary checks, Adaptive Membrane | ✅ `boundary/` — workspace root enforcement | Minimal gap for current scope |

### What Gateway *Appears* to Have for These Gaps

**⚠️ Caveat:** The following is based on file names, sizes, Fact Sheet descriptions, and pre-analysis from earlier Triangle Review. These are **candidate modules that may map to M² gaps**. Phase 2.21 WP 2.21.1 exists to verify whether this apparent mapping survives code inspection, runtime compatibility, and dependency analysis.

| M² Gap | Gateway Candidate | Size | Preliminary Signal | To Verify |
|--------|-------------------|------|-------------------|-----------|
| HMAC Auth | `auth/hmac.py` | 1.4 KB | Timing-safe HMAC-SHA256 (per Fact Sheet) | Tests pass? Extractable? Dependencies? |
| Replay Protection | `auth/replay.py` | 2.3 KB | Nonce + 10min TTL (per Fact Sheet) | Tests pass? Clean invariant? |
| IP Allowlist | `auth/allowlist.py` | 2.4 KB | IP + API key validation | Tests pass? Modern patterns? |
| Token Budget | `policy/budget.py` | 13.9 KB | Reserve-Confirm-Rollback (unique pattern) | Tests pass? Extractable from monolith? Edge case handling? |
| Redaction | `policy/redaction.py` | 7.4 KB | PII/secret masking (unique capability) | Tests pass? Config-driven? |
| Trust-based Routing | `policy/router.py` | 5.0 KB | Local vs. external by trust level | Tests pass? Coupling to server.py? |
| Policy Schemas | `policy/schema.py` | 12.3 KB | Pydantic models for trust policies | Compatible with current M² models? |
| Policy Hot-Reload | `policy/policy_ref.py` + `config/hot_reload.py` | 17.3 KB | 5s file watcher pattern | Overlap with Access Service JIT? |
| Decision-Context Assembly | `api/server.py` (within monolith) | 42.9 KB | May contain request assembly patterns | Likely too entangled; concept extraction only |
| External LLM Clients | `adapters/chatgpt_client.py`, `claude_client.py` | 25.7 KB | OpenAI/Anthropic API clients | API compatibility? Relevant for M² interceptor? |
| Security Gateway | `security_gateway.py` | 10.9 KB | Unknown content | Must inspect — could be valuable or dead |
| Trust Policy Config | `config/trust_policy.json` | 0.6 KB | MK asset candidate | Content review |
| Redaction Patterns | `config/redaction_patterns.json` | 1.3 KB | MK asset candidate | Content review |

### MK Asset Check

| Current MK | Gateway Candidate | Action |
|------------|-------------------|--------|
| `clients.yaml` (File Service clients) | `trust_policy.json` (trust levels, budgets, model allowlist) | Merge into MK — different policy domains, both MK-owned |
| `zones.yaml` (File Service zones) | `redaction_patterns.json` (PII patterns) | Merge into MK — redaction rules are MK-defined, M²-enforced |
| — | `worker_policy.yaml` (WorkerBee config) | Evaluate — tight coupling to Gateway |

---

## 4. Gap Analysis: S5 Worker Bees

### Near-Term Need

Local LLMs on Spark need to operate as Worker Bees: receive tasks, access files, report results. The Target Architecture (§3) defines S5 as "Local RAG (intent → CORDIS → score → respond/escalate)", E³-near.

### Assessment Focus

The legacy WorkerBee is a **synchronous library imported by Gateway** — architecturally inverted from the target S5 (which would be an HTTP-based orchestrator assigning work to LLMs). The *code* is almost certainly not reusable. But the *patterns* may contain **decision logic, state abstractions, and handoff semantics** that reduce design risk for future S5.

The assessment must explicitly separate:

| Dimension | Question |
|-----------|----------|
| **Code recyclability** | Can any module be extracted and reused? (Likely: no) |
| **State-machine recyclability** | Is the RETRIEVE→SCORE→DECIDE→RESPOND pattern well-defined enough to adopt for S5? |
| **Service-boundary recyclability** | Does the WorkerBee define clean input/output contracts that inform S5 API design? |
| **Policy-interface implications** | How did the WorkerBee interact with Gateway governance? What does S5 need from M²? |

### What WorkerBee Has

| S5 Pattern Need | WorkerBee Module | Assessment Focus |
|-----------------|-----------------|------------------|
| Task State Machine | `core.py` (9 KB) | RETRIEVE→SCORE→DECIDE→RESPOND — which S5 behaviors are already conceptually solved here? |
| Data Models | `types.py` (12 KB) | Input/output contracts — do they inform S5 API design? |
| Intent Classification | `intents.py` (3.6 KB) | Keyword-based — too simple for LLM workers, but intent taxonomy may be useful |
| Confidence Scoring | `score.py` (4 KB) | 0.8*relevance + 0.2*freshness — scoring concept for response quality gating |
| Prompt Building | `generate.py` (3.9 KB) | RAG-lite prompt templates — patterns for LLM task prompting |
| Ollama Client | `adapters/ollama_client.py` (5.3 KB) | Fallback chain pattern — check overlap with Router vNext |
| CORDIS Client | `adapters/cordis_client.py` (5.3 KB) | CORDIS-coupled — likely dump |

**Key deliverable from WP 2.21.2:** A specific list of **which S5 behaviors are already conceptually solved in WorkerBee, independent of its old embedding model**.

---

## 5. Legacy "CORDIS" — Actually Proto-Epoptis

### Naming Clarification

The legacy module called "CORDIS" is **misleadingly named**. Despite the name, it is NOT a dialectical knowledge base for external knowledge (which is what CORDIS/N1 will be in the Target Architecture). Instead, it is a **system self-knowledge store** — a proto-Epoptis:

- **`tools/ingest_gepetto.py`** (543 LOC) — scans the Gepetto workspace, extracts code snippets, upserts into DB → **system self-inventory**
- **`tools/file_scanner.py`**, `snippet_extractor.py`, `header_parser.py` — workspace scanning and code analysis tools
- **`src/trust_log_writer.py`** — writes trust/audit logs (request_id, client_id, trust_level) → **audit trail = Epoptis**
- **Schema** — `nodes` table with `system`, `component`, `kind` columns → designed for **internal Gepetto components**, not external knowledge
- **`adapters/provenance.py`** — provenance tracking → system traceability
- **`data/*.db`** — SQLite databases containing ingested Gepetto system data

### Why This Matters for the Near-Term Goal

Legacy "CORDIS" assessment is **high-value** because it may reduce future Epoptis design risk and **directly improve later worker grounding**. Local LLMs working on the codebase need system self-knowledge — what exists, what changed, what called what, where provenance came from. That is Epoptis-adjacent value that touches worker effectiveness directly.

This is not scope creep into Epoptis design. It is acknowledging that the Epoptis seed material has **direct relevance to the LLM worker goal**, not merely archaeological interest.

---

## 6. Work Packages

### WP 2.21.1 — Gateway Verification & Assessment

**Goal:** Verify or invalidate the pre-assessment. Answer: Which Gateway modules pass the Hard Reuse Gate (§2a) for M² integration? Which provide concepts only?

**Method:**
1. **Viability check:** Do tests pass? Python version compatible with current venv?
2. **Per high-value candidate:** Read code, assess against Hard Reuse Gate (5 conditions)
3. **Coupling analysis:** Can modules be extracted from the `server.py` monolith? What implicit dependencies exist?
4. **Domain mapping:** Confirm each candidate maps to exactly one M² subsystem
5. **Produce per-module verdict:** Recycle (code), Recycle (concept), or Dump — with rationale

**Priority order for analysis:**
1. `policy/budget.py` — unique Budget pattern (Reserve-Confirm-Rollback), highest potential value
2. `policy/redaction.py` — unique PII masking capability
3. `auth/hmac.py`, `auth/replay.py`, `auth/allowlist.py` — security invariants
4. `policy/router.py` — trust-based routing
5. `policy/schema.py` — policy data models
6. `config/trust_policy.json`, `config/redaction_patterns.json` — MK assets
7. `security_gateway.py` — unknown, needs inspection
8. `adapters/chatgpt_client.py`, `adapters/claude_client.py` — external LLM integration
9. `api/server.py` — coupling analysis only, not reuse candidate

**Deliverable:** Gateway Analysis Report with per-module verdicts and Hard Reuse Gate results

**Exit criteria:** WP is complete when each candidate has: test status, dependency verdict, target subsystem mapping, reuse verdict (with Hard Reuse Gate result), and rationale documented.

### WP 2.21.2 — WorkerBee Pattern Extraction

**Goal:** Extract S5-relevant decision patterns, state-machine abstractions, and handoff semantics from the WorkerBee — independent of its obsolete embedding model.

**Method:**
1. Read `core.py` — map the state machine, identify which S5 behaviors are conceptually solved
2. Read `types.py` — assess input/output contracts for S5 API design relevance
3. Read `score.py`, `generate.py` — extract scoring concept and prompt patterns
4. Check `ollama_client.py` — compare fallback chain with Router vNext (overlap?)
5. Assess policy interface — how did WorkerBee get its config from Gateway? What does S5 need from M²?

**Deliverable:** WorkerBee Pattern Report — specifically: "Which S5 behaviors are already conceptually solved, and what is the recommended S5 state model based on WorkerBee DNA?"

**Exit criteria:** WP is complete when all four dimensions (code, state-machine, service-boundary, policy-interface) have a documented assessment with verdict.

### WP 2.21.3 — Legacy "CORDIS" Assessment (Proto-Epoptis)

**Goal:** Evaluate legacy "CORDIS" as **Epoptis (N5) seed material** with direct worker relevance, not as N1 reference.

**Method:**
1. Assess `schema_v2_1.sql` — is the nodes/sources schema reusable as an Epoptis system knowledge store?
2. Evaluate `tools/ingest_gepetto.py` (543 LOC) + `file_scanner.py` + `snippet_extractor.py` — are these viable for Epoptis system self-inventory?
3. Evaluate `src/trust_log_writer.py` — audit log pattern for Epoptis
4. Check `adapters/provenance.py` — provenance tracking for Epoptis traceability
5. Check data files (`data/*.db`) — any valuable system knowledge content?
6. `crawler/holofeeling_crawler.py` — likely domain-specific dump, verify

**Deliverable:** Legacy "CORDIS" verdict — with Epoptis seed assessment and worker-relevance evaluation

**Exit criteria:** WP is complete when schema, ingestion tools, audit patterns, and data files each have a reuse verdict with Epoptis-relevance rationale.

### WP 2.21.4 — Decision Summary & Pattern Documentation

**Goal:** Consolidate all findings into actionable input for Phase 2.22.

**Deliverables:**
1. **Decision Table** — Per module: Dump, Recycle (code), Recycle (concept) — with Hard Reuse Gate results where applicable
2. **Recycle Inventory** — Exact file paths and functions as **proposed integration targets**. Strictly zero refactoring — pointers only. No target-path decisions are final until Phase 2.22 concept approval.
3. **Pattern Documentation** (`Workspace/Legacy_Patterns.md`) — Reusable concepts from dumped code, especially: Budget Reserve-Confirm-Rollback, Redaction flow, WorkerBee state machine, Epoptis self-knowledge schema
4. **Phase 2.22 Input** — What gets integrated where, in what order
5. **Post-2.22 Recommendation** — Recommended strategic sequence (interface contract → M² enrichment → S5), based on findings

---

## 7. Target Architecture Milestone After 2.21 + 2.22

After completing the Legacy Substance Check (2.21) and the subsequent integration/cleanup (2.22), the target state is:

| Component | State |
|-----------|-------|
| **M²** | Targeted gaps clarified; recyclable Gateway material identified where proven by Hard Reuse Gate |
| **MK** | Policy assets identified and prepared for migration where validated |
| **Epoptis seed** | Reusable self-knowledge patterns isolated from legacy "CORDIS" |
| **S5 placeholder** | Reusable orchestration patterns documented (state machine, scoring, handoff semantics) |
| **`_legacy/`** | Fully classified — extraction/archive plan defined for Phase 2.22 |
| **Codebase** | Legacy debt resolved at decision level — clean execution follows in 2.22 |

This positions the system for the **next major milestone:** defining the minimal worker execution contract (HTTP API / Function Calling interface for local LLMs), then enriching M² exactly as far as that contract requires.

---

## 8. Risks & Mitigations

| Risk | Impact | Mitigation |
|------|--------|------------|
| Gateway code is too tightly coupled to extract modules | Recycle (code) downgrades to Recycle (concept) | **Default posture is Recycle (concept)**. Code-level reuse is the exception requiring Hard Reuse Gate proof. Expect ~80% concept-only. |
| Gateway `server.py` (42KB monolith) tempts refactoring | Scope creep | Explicitly out of scope — coupling analysis only, don't refactor |
| Budget Reserve-Confirm-Rollback is excellent but entangled | Lose unique pattern | Even if code fails Hard Reuse Gate, document the math, flow, and edge case handling thoroughly |
| WorkerBee assessment reveals hidden complexity | Time sink | Time-boxed to 1 WP. Focus on four dimensions: code, state-machine, service-boundary, policy-interface |
| "Recycle" verdicts create premature integration pressure | Rushing into 2.22 | 2.21 produces decisions only. 2.22 is a separate phase with its own concept. |
| Overbuilding M² governance before worker path is real | Ornamental bureaucracy | Post-2.22 sequence explicitly prioritizes interface contract before deep M² |

---

## 9. Out of Scope

- **No code integration** — that's Phase 2.22
- **No M² API design** — that's a future concept (post-2.22, driven by worker execution contract)
- **No Epoptis design** — future phase (but seed material assessed with worker relevance in mind)
- **No S5 implementation** — patterns documented, build is future
- **No Gateway refactoring** — analyze, don't fix
- **No interface contract design** — acknowledged as post-2.22 priority, not 2.21 scope

---

## 10. Triangle Review Incorporated

### ChatGPT Review — Key Revisions Applied

| # | Feedback | Action Taken |
|---|----------|--------------|
| 1 | Downgrade confidence language about Gateway candidates | §3 now uses "appears to have", "candidate modules", "to verify" throughout |
| 2 | Strengthen reuse gate for Recycle (code) | §2a Hard Reuse Gate added: 5 mandatory conditions, fail any → downgrade to concept |
| 3 | Elevate WorkerBee assessment | §4 now separates four dimensions (code, state-machine, service-boundary, policy-interface). WP 2.21.2 deliverable is specific S5 behavior list |
| 4 | Interface contract may outrank deep M² | §1 post-2.21/2.22 sequence explicitly states interface contract first |
| 5 | Legacy CORDIS as Epoptis seed with worker relevance | §5 frames assessment as "high-value for worker grounding", not side archaeology |
| 6 | M² gap: decision-context assembly (Three Intelligences) | §3 Flow Control gap now includes decision-context assembly for MK |

### Gemini Review — Key Additions Applied

| # | Feedback | Action Taken |
|---|----------|--------------|
| 1 | Add rate limiting / concurrency to M² gaps | §3 Policy Enforcement gap now includes rate limiting for LLM worker requests |
| 2 | Assume Recycle (concept) as default for Gateway (80%) | §2 Default Posture section added. §8 risk table reflects this. |
| 3 | Prioritize HTTP API / Function Calling | §1 post-2.21/2.22 sequence includes this explicitly |
| 4 | Reserve-Confirm-Rollback is gold | §8 risk mitigation: document thoroughly even if code fails Hard Reuse Gate |

### Disagreement Resolution: WorkerBee Depth

ChatGPT recommended "slightly deeper than quick scan." Gemini recommended "keep time-boxed."
**Resolution:** Time-boxed to 1 WP, but with structured four-dimension assessment instead of superficial skim. This satisfies both: focused depth without unbounded exploration.

---

## Appendix A: Current System Inventory

### M² Current State (v1.0.0, 82 tests)

```
M2/
├── identity/          # Session manager, session stores (in-memory + SQLite)
├── flow/              # Confirmation hub, pending write queue, approval polling
├── policy/            # Policy engine (file access: zones, clients, actions)
├── boundary/          # Workspace root enforcement
├── admin.py           # CLI admin tool
└── audit_logger.py    # Basic audit logging
```

### MK Current State

```
MK/
└── policies/
    ├── clients.yaml   # File Service client definitions
    └── zones.yaml     # File Service zone policies
```

### Gateway Legacy State (v1.11.5, `_legacy/gateway/`)

```
_legacy/gateway/           # ~200 KB source, ~230 KB tests
├── auth/                  # HMAC, replay, allowlist (6 KB total)
├── policy/                # Budget, redaction, router, schema, policy_ref (56 KB total)
├── config/                # trust_policy, redaction_patterns, worker_policy, hot_reload
├── adapters/              # ChatGPT, Claude, WorkerBee, audit clients (42 KB total)
├── observability/         # Audit, health, metrics, JSONL sink (29 KB total)
├── api/server.py          # Main app monolith (43 KB)
├── security_gateway.py    # Unknown (11 KB)
├── tests/                 # 21 test files
└── FACT_SHEET.md          # Documentation (18 KB)
```

### WorkerBee Legacy State (v1.0.0, `_legacy/workerbee/`)

```
_legacy/workerbee/         # ~43 KB source
├── core.py                # State machine (9 KB)
├── types.py               # Pydantic models (12 KB)
├── intents.py             # Intent classification (3.6 KB)
├── score.py               # Confidence scoring (4 KB)
├── generate.py            # Prompt builder (3.9 KB)
├── adapters/              # CORDIS + Ollama clients (10.6 KB)
└── Workerbee_factsheet.md # Documentation (16 KB)
```

### Legacy "CORDIS" State (v2.1.0, `_legacy/cordis/`) — Actually Proto-Epoptis

```
_legacy/cordis/            # ~100 KB source, ~1.3 MB data
├── src/                   # DB layer, knowledge nodes, trust log writer, config
├── api/                   # HTTP API, search v2
├── adapters/              # Provenance, relevance, summarizer, crawler, persister
├── tools/                 # Ingestion (543 LOC), file scanner, snippet extractor, reporting
├── planner/               # Query orchestrator (10.5 KB)
├── crawler/               # Holofeeling crawler (domain-specific)
├── data/                  # SQLite DBs + snapshots + sources (~1.3 MB)
├── schema_v2_1.sql        # DB schema (6 KB)
└── tests/                 # 7 test files
```