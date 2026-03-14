# Phase 2.21 — Legacy Substance Check: Dump or Recycle

**Version:** v3.0.0 (FINAL)  
**Date:** 2026-03-14  
**Author:** Claude (concept)  
**Review 1:** ChatGPT — ✅ Approved (v0.2.0 → v1.0.0)  
**Review 2:** Gemini — ✅ Approved  
**Review 3:** Mirko — ✅ Approved with strategic corrections (Budget/Trust/Tests recalibration)  
**Architecture Reference:** `D:\Lab\Workspace\Target_Architecture.md` v1.0 (APPROVED)  
**Predecessor:** Phase 2.20b complete (`v2.20b.2`, 308 tests, 11 MCP tools)

**v2.0.0 changes:** Integrated WP 2.21.1 findings. Recalibrated M² gap urgency based on Mirko's critical review + Triangle Review round 2. Budget/Trust Levels/Tests reassessed against actual near-term needs.

**v2.1.0 changes:** Integrated WP 2.21.2 findings. WorkerBee: all Dump, 2 anti-patterns.

**v2.2.0 changes:** Integrated WP 2.21.3 findings. Legacy "CORDIS": proto-Epoptis confirmed, 1 schema concept, all else Dump.

**v3.0.0 changes (FINAL):** WP 2.21.4 complete. `Legacy_Patterns.md` created. All 4 WPs done. Phase 2.21 complete.

---

## 1. Context & Strategic Goal

### Where We Are

The Gepetto Workbench is operational: Access Service (S1), Router (S2), UI (S3), Caddy (S4), Config (S6), plus M² governance core and MK policy configs. The Target Architecture v1.0 defines the full system vision. Legacy modules (Gateway, WorkerBee, legacy "CORDIS") sit parked in `_legacy/`.

### Where We Want to Go

**Near-term target:** Make the Workbench capable of using **local LLMs as Worker Bees** — models running on Spark (vLLM/TensorRT) that can read code, analyze files, and perform implementation work via the File Service API. This requires:

1. **Clean codebase** — Legacy dead weight must be resolved before adding complexity
2. **Callable interface surface** — Local LLMs need a stable HTTP API / Function Calling contract to interact with EC services (particularly S1/File Service)
3. **M² sufficiency check** — Verify current M² governance is adequate for the near-term worker path *(recalibrated: current M² is largely sufficient — see §3a)*
4. **Worker Bee orchestration (S5)** — Task contract and state management for local LLMs
5. **System self-knowledge (Epoptis)** — LLMs need context about the codebase they operate on

### Why Legacy Cleanup First

The legacy modules — especially Gateway — **appeared to contain** governance logic that might map to M² gaps. Phase 2.21 exists to verify whether this apparent value survives code inspection, runtime compatibility, and dependency analysis. **WP 2.21.1 result: it does not survive at the code level. Gateway value is concept-only.**

### Post-2.21/2.22 Strategic Sequence

After legacy cleanup, the next priority is **not deep M² enrichment**. The real bottleneck for local LLM productivity is the **interface contract** — can a Worker Bee reliably call the right tools with stable semantics?

Recommended sequence after 2.22:
1. **Define minimal worker execution contract** (HTTP API surface for LLM Function Calling)
2. **Enrich M² exactly as far as that contract requires** (not further)
3. **Build S5 orchestration** around that contract

**Key insight from WP 2.21.1:** Current M² (sessions, write approvals, file-access policies, output limits) is **largely sufficient** for the near-term Worker Bee path on Spark. The gaps identified against Target Architecture are real but **not urgent** — they become relevant with external API integration, autonomous multi-step workers, or network-facing services. See §3a for details.

**Key insight from Mirko (post-2.21.3):** Local LLMs have permanent read permission and need the **best available, up-to-date system knowledge** — architecture, policies, conventions, templates, fact sheets. This is not "grep a file at runtime" but **curated bootstrap context** comparable to Claude’s session prompts today. The worker execution contract must define this knowledge bootstrapping as a first-class requirement.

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

## 3. Gap Analysis: M² (Current vs. Target) — with Urgency

### M² Target Architecture (§2a) — Four Subsystems

| Subsystem | Target Responsibility | Current M² Status | Gap | Urgency |
|-----------|----------------------|-------------------|-----|---------|
| **Identity & Trust** | Auth mechanics, TL tracking, session lifecycle | ✅ `session_manager.py`, session stores, 3 client types | No HMAC, no replay protection, no numeric trust levels | **LOW** — localhost trust model sufficient for near-term Spark workers. 3 client types sufficient. |
| **Flow Control** | Request routing, approval queue orchestration, decision-context assembly | ✅ `confirmation_hub.py`, pending write queue, approval polling | No trust-based routing, no escalation, no decision-context assembly | **LOW** — Mirko approves manually, no routing divergence yet |
| **Policy Enforcement** | Budget, model allowlist, redaction, rate limiting (executes MK rules) | ⚠️ `policy_engine.py` — file access only (zones, clients, actions) | No token budgets, no redaction, no model allowlist, no rate limiting | **LOW** for budgets/redaction (no external APIs). **MEDIUM** for rate limiting if workers can flood. |
| **Boundary Gating** | Workspace boundary checks, Adaptive Membrane | ✅ `boundary/` — workspace root enforcement | Minimal | **NONE** |

### What Worker Bees on Spark Actually Need from M²

| Capability | Already Exists? | Source |
|------------|----------------|--------|
| File access governance (read/write policies) | ✅ | PolicyEngine + zones/clients |
| Write approval workflow | ✅ | ConfirmationHub |
| Session management | ✅ | SessionManager |
| Output limits per client | ✅ | clients.yaml (max_lines/max_bytes) |
| Request rate limiting | ❌ **Only near-term gap** | Not yet — simple max-requests/min/client would suffice |
| Token budgets | ❌ Not needed yet | No external API costs for local LLMs |
| Redaction | ❌ Not needed yet | Local models, no data exfiltration vector |
| Crypto auth (HMAC/nonces) | ❌ Not needed yet | Localhost trust model |
| Numeric trust levels (1–5) | ❌ Not needed | 3 client types (external/local_remote/admin) sufficient |

---

## 3a. WP 2.21.1 Results — Gateway Verification (COMPLETE)

**Full report:** `Workspace/WP_2.21.1_Gateway_Analysis_Report.md` (v2.0.0)

### Key Finding

**0 out of 15 Gateway modules pass the Hard Reuse Gate.** Gateway is a pattern mine, not a code mine.

**Global blocker:** All Gateway tests depend on `Gepetto.System.gateway.*` — import paths broken since Phase 2.20. Gate #1 (tests pass) cannot be satisfied in the current environment.

### Decision Table

| Module | Verdict | Concept Value | Urgency |
|--------|---------|---------------|---------|
| policy/budget.py | Recycle (concept) | HIGH (algorithm) | Deferred — no external APIs |
| policy/redaction.py | Recycle (concept) | MEDIUM-HIGH | Deferred — no data exfiltration vector |
| auth/replay.py | Recycle (concept) | MEDIUM | Deferred — localhost trust |
| policy/schema.py | Recycle (concept) | MEDIUM | Deferred — MK configs not yet expanding |
| config/redaction_patterns.json | Recycle (concept) | MEDIUM | Deferred — no redaction needed |
| auth/hmac.py | Recycle (concept) | LOW | Deferred — localhost trust |
| auth/allowlist.py | Dump | — | Superseded by clients.yaml |
| policy/router.py | Dump | — | 3 client types sufficient |
| security_gateway.py | Dump | — | Obsolete CLI prototype |
| chatgpt_client.py + claude_client.py | Dump | — | APIs change too frequently |
| trust_policy.json | Dump | — | Superseded by clients.yaml |
| policy/__init__.py, helpers.py, policy_ref.py | Dump | — | Gateway plumbing |
| api/server.py | Dump | — | Monolith, coupling analysis only |

### Deferred Patterns (→ Legacy_Patterns.md in WP 2.21.4)

All patterns marked as **deferred governance patterns for future phases**, with explicit triggers:

| Pattern | Trigger for Implementation |
|---------|---------------------------|
| Reserve-Confirm-Rollback (budget) | External API providers, autonomous workers, cost accounting |
| Field-Selective Redaction | External LLM API integration |
| Nonce Cache + TTL/LRU | Network-facing M² services |
| Immutable Policy Snapshot | MK config expansion beyond clients.yaml/zones.yaml |

### Legacy Tests

No reuse value as executable code. **Scan test names/assertions for edge cases** before writing new tests for any reimplemented pattern. Do not repair or migrate.

### MK Config Expansion: Not Needed Yet

| Potential MK Asset | When Needed |
|-------------------|-------------|
| Token budget config | External API integration |
| Redaction patterns | External API integration |
| Numeric trust levels | Worker execution path divergence |
| Rate limit config | **Potentially near-term** (if worker flooding risk) |

---

## 4. S5 Worker Bees — WorkerBee Assessment (COMPLETE)

**Full report:** `Workspace/WP_2.21.2_WorkerBee_Pattern_Report.md` (v1.1.0)

### Key Finding

**0 code reuse, 0 concept patterns, 2 anti-patterns, all 7 modules Dump.**

The WorkerBee is a synchronous RAG pipeline imported by Gateway — architecturally inverted from S5. Its two central design choices are **anti-patterns for the target architecture:**

| Anti-Pattern | Legacy Approach | Why Wrong for S5 | S5 Direction |
|-------------|----------------|-------------------|-------------|
| **Linear Pipeline** | RETRIEVE → SCORE → DECIDE → RESPOND (single-pass) | S5 needs cyclic agentic loop (ReAct: Observe → Think → Act → Evaluate → Loop). Workers must iteratively call tools, not process a fixed sequence. | Cyclic loop with arbitrary tool invocation, multi-step checkpointing |
| **Probabilistic Scoring** | Weighted formula (0.8*relevance + 0.2*freshness) → confidence → escalation | Autonomous code workers produce deterministic output. Linter errors and test results are binary. Confidence scores create false ambiguity. | Deterministic tool validation (pass/fail from linters, test runners, schema validators) |

### What S5 Actually Needs (beyond WorkerBee)

| Capability | WorkerBee Has | S5 Needs |
|------------|--------------|----------|
| Task model | Single query → single answer | Multi-step task with checkpoints |
| Execution model | Linear pipeline (single-pass) | Cyclic agentic loop (ReAct-style) |
| Tool interaction | CORDIS search + Ollama generate | File Service + Router LLM + linters + test runners |
| Quality assessment | Probabilistic confidence | Deterministic tool validation (pass/fail) |
| State management | In-memory, single request | Persistent task state, resumable |
| Escalation | Stub strings | Actual routing to external LLMs or human |
| Interface | Python function call | HTTP API (Function Calling / tool use) |

### M² Sufficiency for S5

Current M² is sufficient for the near-term governed worker path (file access, identity, approval). Not sufficient for escalation-heavy or autonomous external-call scenarios.

### Other Findings

- **Ollama client:** Dump — superseded by Router vNext `adapters/ollama.py`
- **types.py:** Dump — but strict validation discipline (frozen Pydantic, extra='forbid') worth preserving as quality standard
- **intents.py:** Dump — keyword-based, too primitive
- **generate.py:** Dump — RAG templates obsolete for tool-calling S5
- **Legacy trust_level (1–5):** Historical behavior, not a near-term design commitment

---

## 5. Legacy "CORDIS" — Proto-Epoptis Assessment (COMPLETE)

**Full report:** `Workspace/WP_2.21.3_Legacy_CORDIS_Assessment.md` (v1.0.0)

### Key Finding

**Naming confirmed: proto-Epoptis (N5), not proto-CORDIS (N1).** 0 code reuse, 1 concept pattern (schema), everything else Dump.

The module is a **workspace ingestion pipeline** that scans Gepetto source files, extracts snippets, and indexes them in SQLite/FTS5. This maps to system self-knowledge (Epoptis), not dialectical knowledge (CORDIS).

### Schema Concept (the one real asset)

`schema_v2_1.sql` defines: `nodes` (components) → `sources` (evidence with file_path, sha1, excerpt) → `edges` (relationships) + FTS5 with trigger-based sync. This is the right skeleton for an Epoptis system-knowledge store — but redesigned for event-based observation rather than file-based ingestion.

### What Doesn’t Transfer

| Component | Verdict | Reason |
|-----------|---------|--------|
| `tools/ingest_gepetto.py` (18 KB) | Dump | Coupled, path-hardcoded. Access Service MCP tools provide better workspace traversal. |
| `tools/file_scanner.py` + `snippet_extractor.py` | Dump | Ingestion-specific. Access Service supersedes scanning. |
| `src/trust_log_writer.py` | Dump | Superseded by M² `audit_logger.py` |
| `adapters/provenance.py` | Dump | URL normalization for web crawling. Irrelevant. |
| `src/knowledge_node.py` | Dump | Old v1 schema, domain-specific (philosophy). |
| `crawler/holofeeling_crawler.py` | Dump | Domain-specific web scraper. Zero relevance. |
| `data/*.db` (~1.3 MB) | Dump | Stale historical data from old ingestion runs. |
| `api/` | Dump | Dead endpoints for dead service. |

### Strategic Reality

A pre-computed static Epoptis database is **not on the near-term roadmap**. However, Worker Bees **do** need system self-knowledge — they get it **dynamically at runtime** via MCP tools (`access_tree`, `access_search_content`) rather than from a pre-built index. A dedicated Epoptis store becomes relevant when workers need deeper architectural understanding (component graphs, dependency tracking, historical telemetry).

### Genuine Gap (deferred)

The active system has **no system self-knowledge store**: no component inventory, no graph of who-calls-what, no full-text search over system metadata. Legacy "CORDIS" was an attempt to fill this gap. When Epoptis gets designed, the schema pattern (nodes → sources → FTS5) is the seed.

---

## 6. Work Packages

### WP 2.21.1 — Gateway Verification & Assessment — ✅ COMPLETE

**Result:** 0 code reuse, 6 concept recycle (all deferred), 9 dump.  
**Report:** `Workspace/WP_2.21.1_Gateway_Analysis_Report.md` v2.0.0  
**Key findings integrated into §3a above.**

### WP 2.21.2 — WorkerBee Pattern Extraction — ✅ COMPLETE

**Result:** 0 code reuse, 0 concept patterns, 2 anti-patterns for S5, all 7 modules Dump.  
**Report:** `Workspace/WP_2.21.2_WorkerBee_Pattern_Report.md` v1.1.0  
**Key findings integrated into §4 above.**

### WP 2.21.3 — Legacy "CORDIS" Assessment (Proto-Epoptis) — ✅ COMPLETE

**Result:** 0 code reuse, 1 concept pattern (schema design, deferred), everything else Dump.  
**Report:** `Workspace/WP_2.21.3_Legacy_CORDIS_Assessment.md` v1.0.0  
**Key findings integrated into §5 above.**

### WP 2.21.4 — Decision Summary & Pattern Documentation — ✅ COMPLETE

**Deliverables produced:**
1. ✅ **Decision Table** — Consolidated in §3a (Gateway), §4 (WorkerBee), §5 (CORDIS)
2. ✅ **`Workspace/Legacy_Patterns.md`** v1.0.0 — 4 deferred patterns, 2 anti-patterns, 1 Epoptis seed, 1 quality standard
3. ✅ **Phase 2.22 Input** — See §7a below
4. ✅ **Post-2.22 Recommendation** — See §7b below

---

## 7a. Phase 2.22 Input — What Gets Done

| Action | Scope |
|--------|-------|
| **Archive** | Entire `_legacy/gateway/`, `_legacy/workerbee/`, `_legacy/cordis/` — no code extraction |
| **Document** | `Legacy_Patterns.md` ✅ already created (4 deferred patterns, 2 anti-patterns, 1 Epoptis seed) |
| **Update master.md** | Phase 2.21 complete, legacy classified, test baseline unchanged (308) |
| **Tag** | `v2.21.0` after Phase 2.22 archival |

**Phase 2.22 is lightweight:** Archive + tag. No code integration. No refactoring. No new tests.

## 7b. Post-2.22 Strategic Sequence

1. **Define minimal worker execution contract** (HTTP API / Function Calling for S5) — **must include:** which curated knowledge a Worker Bee receives at bootstrap (architecture, policies, conventions, templates, fact sheets)
2. **Build curated knowledge base for workers** — local LLMs have permanent read permission and need the best available, up-to-date system knowledge. This is not "dynamically grep a file" — it is structured, pre-loaded context (comparable to session prompts for Claude today). Design question: dedicated DB, curated document set loaded into context, or hybrid.
3. **Enrich M² only as far as that contract requires** (likely: rate limiting only)
4. **Build S5 orchestration** (cyclic agentic loop, not linear pipeline)
5. **Later:** Epoptis for component graphs / historical telemetry / runtime observation
6. **Later:** Budget/Redaction/HMAC when external API providers arrive

## 7c. Target Architecture Milestone After 2.21 + 2.22

| Component | Expected State |
|-----------|---------------|
| **M²** | Gaps clarified and urgency-calibrated. No code integration from Gateway. Current M² sufficient for near-term. |
| **MK** | No new policy assets needed yet. Rate limit config is only potential near-term addition. |
| **Epoptis seed** | Schema concept documented (deferred). No code reuse. Epoptis not on near-term roadmap. |
| **S5 placeholder** | No reusable patterns. Two anti-patterns documented. S5 design is new territory. |
| **`_legacy/`** | Fully classified — archive plan defined for Phase 2.22 |
| **Codebase** | Legacy debt resolved at decision level — Phase 2.22 = archive + document patterns |

---

## 8. Risks & Mitigations

| Risk | Impact | Mitigation |
|------|--------|------------|
| Gateway code too tightly coupled | Recycle (code) → Recycle (concept) | **Confirmed by WP 2.21.1.** Default posture held. |
| Budget pattern tempts premature implementation | Overbuilding governance | **Explicitly deferred.** Pattern documented, not built. |
| "Recycle" verdicts create integration pressure | Rushing into 2.22 | 2.21 produces decisions only. All patterns marked "deferred" with triggers. |
| Overbuilding M² before worker path is real | Ornamental bureaucracy | **Confirmed risk.** Post-2.22 sequence prioritizes interface contract. Current M² largely sufficient. |
| Legacy tests tempt repair/migration | Sunk-cost trap | **Tests are scan-for-edge-cases only.** Do not repair or migrate. |

---

## 9. Out of Scope

- **No code integration** — that's Phase 2.22
- **No M² API design** — future (post-2.22, driven by worker execution contract)
- **No Epoptis design** — future (seed material assessed with worker relevance)
- **No S5 implementation** — patterns documented, build is future
- **No Gateway refactoring** — analyze, don't fix
- **No interface contract design** — post-2.22 priority
- **No budget/trust level/redaction implementation** — deferred until operational triggers

---

## 10. Triangle Review Log

### Round 1 (Concept v1.0.0)

| Reviewer | Feedback | Action |
|----------|----------|--------|
| ChatGPT | Downgrade confidence language, Hard Reuse Gate, elevate WorkerBee, interface contract priority | Applied in v1.0.0 |
| Gemini | Rate limiting, default Recycle (concept), HTTP API priority, Reserve-Confirm-Rollback is gold | Applied in v1.0.0 |

### Round 2 (WP 2.21.1 Report v1.2.0)

| Reviewer | Feedback | Action |
|----------|----------|--------|
| ChatGPT | FAIL→BLOCKED, soften adapt<rewrite, Evidence Limits section, router.py dump note | Applied in report v1.2.0 |
| Gemini | Approved without changes | — |

### Round 3 (Mirko's strategic challenge)

| Question | Consensus | Action |
|----------|-----------|--------|
| Budgets needed now? | **No.** Deferred governance pattern. Current approvals + session limits sufficient. | §3 recalibrated, all budget references marked "deferred" |
| Trust levels 1–5? | **No.** 3 client types sufficient. Numeric levels are over-engineering for current maturity. | §3 gap table updated with urgency, trust levels removed as near-term need |
| Old tests reusable? | **No as code.** Yes as edge-case source to scan before writing new tests. | §3a legacy test handling clarified |

All three reviewers (ChatGPT, Gemini, Claude) confirmed Mirko's position.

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
    ├── clients.yaml   # 6 clients with types, limits, confirmation policies
    └── zones.yaml     # 11 zones with per-client-type policies
```

### Gateway Legacy State (v1.11.5, `_legacy/gateway/`) — ASSESSED

```
_legacy/gateway/           # ~200 KB source, ~230 KB tests
├── auth/                  # HMAC, replay, allowlist — concept only, deferred
├── policy/                # Budget, redaction, router, schema — concept only, deferred
├── config/                # trust_policy (dump), redaction_patterns (concept, deferred)
├── adapters/              # ChatGPT, Claude clients — dump
├── observability/         # Audit, health, metrics — not assessed (not in scope)
├── api/server.py          # Monolith — dump
├── security_gateway.py    # Obsolete CLI — dump
├── tests/                 # Scan for edge cases only, do not repair
└── FACT_SHEET.md          # Historical reference
```

### WorkerBee Legacy State (v1.0.0, `_legacy/workerbee/`) — ASSESSED: ALL DUMP

```
_legacy/workerbee/         # ~43 KB source — ALL DUMP
├── core.py                # Anti-pattern: linear pipeline (not cyclic agentic loop)
├── types.py               # CORDIS-centric models (validation discipline noted)
├── intents.py             # Keyword-based, too primitive
├── score.py               # Anti-pattern: probabilistic scoring (not deterministic validation)
├── generate.py            # RAG templates, obsolete for tool-calling
├── adapters/              # Ollama superseded by Router vNext, CORDIS doesn't exist
└── Workerbee_factsheet.md # Historical reference
```

### Legacy "CORDIS" State (v2.1.0, `_legacy/cordis/`) — ASSESSED: ALL DUMP (1 schema concept)

```
_legacy/cordis/            # ~100 KB source, ~1.3 MB data — ALL DUMP except schema concept
├── schema_v2_1.sql        # Concept: nodes→sources→FTS5 pattern (Epoptis seed, deferred)
├── src/                   # trust_log superseded by M² audit_logger; knowledge_node is old v1
├── tools/                 # Ingestion pipeline — coupled, path-hardcoded, Access Service supersedes
├── api/                   # Dead endpoints
├── adapters/              # URL normalization (web crawling), irrelevant
├── crawler/               # Holofeeling-specific, zero relevance
├── data/                  # Stale historical data (~1.3 MB)
└── tests/                 # Scan for FTS5 trigger edge cases only
```

---

## Document History

| Version | Date | Summary |
|---------|------|---------|
| v0.1–v0.2 | 2026-03-14 | Initial concept through Triangle Review round 1 |
| v1.0.0 | 2026-03-14 | Approved by ChatGPT + Gemini. Ready for execution. |
| v2.0.0 | 2026-03-14 | WP 2.21.1 findings integrated. Urgency recalibrated (Mirko + Triangle round 2+3). Budget/Trust/Tests reassessed. §3a added. §3 updated with urgency column. §7 adjusted. |
| v2.1.0 | 2026-03-14 | WP 2.21.2 findings integrated. WorkerBee: all Dump, 2 anti-patterns. §4 replaced. |
| v2.2.0 | 2026-03-14 | WP 2.21.3 findings integrated. Legacy CORDIS: proto-Epoptis confirmed, 1 schema concept (deferred), all else Dump. |
| v3.0.0 | 2026-03-14 | **FINAL.** WP 2.21.4 complete. `Legacy_Patterns.md` created. Phase 2.22 input defined. All 4 WPs done. Phase 2.21 complete. |
