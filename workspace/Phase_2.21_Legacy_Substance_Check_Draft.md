# Phase 2.21 — Legacy Substance Check: Dump or Recycle

**Version:** v0.1.0 (draft — pre-analysis findings from Phase 2.20 planning)
**Date:** 2026-03-10
**Author:** Claude (initial draft with pre-analysis findings)
**Review 1:** ChatGPT — pending
**Review 2:** Gemini — pending
**Review 3:** Mirko — pending
**Implementation:** TBD
**Testing:** Mirko
**Architecture Reference:** `D:\Lab\workspace\Target_Architecture.md` v1.0 (APPROVED)
**Predecessor:** `D:\Lab\workspace\Phase_2.20_Structural_Realignment.md`

---

## 1. Context

Phase 2.20 (Structural Realignment) has moved the active Workbench into the Target Architecture directory structure. The legacy modules now sit in `Gepetto/_legacy/`, parked and quarantined.

**This phase has ONE goal:** Analyze each legacy module and decide — **Dump** (archive patterns, delete code) or **Recycle** (extract specific parts for integration into the Target Architecture).

**The three legacy modules:**
- **Gateway** (v1.11.5) — `_legacy/gateway/`
- **WorkerBee** (v1.0.0) — `_legacy/workerbee/`
- **CORDIS** (v2.1.0) — `_legacy/cordis/`

**This is NOT:**
- A rewrite or redesign phase
- M² implementation (builds on recycled material, but is a separate phase)
- CORDIS N1 rebuild (separate future phase)
- Epoptis implementation (separate future phase)

---

## 2. Pre-Analysis Findings (from Phase 2.20 Planning)

These findings were collected during the Phase 2.20 planning chat and the Triangle Review (Claude, ChatGPT, Gemini). They are **preliminary assessments based on Fact Sheets and directory analysis**, not code-level verification. Each finding must be validated against actual code in this phase.

### 2.1 Gateway (v1.11.5) — Pre-Assessment

**Source:** `_legacy/gateway/` (21 test files, ~15 source modules)
**Fact Sheet:** `_legacy/gateway/FACT_SHEET.md` (dated 2025-12-25)
**Original Port:** 8082

**What the Triangle Review found:**

The Gateway is NOT a simple proxy. It was the original **Control Plane** of Gepetto — combining auth, trust policy, budget management, redaction, audit, and routing/escalation logic in one service.

**Architecture (from Fact Sheet):**
```
Client → HMAC Auth → PolicyRef (Hot-Reload) → Budget Reserve
    → Route: Local (WorkerBee) or External (ChatGPT/Claude API)
    → Audit Trail (CORDIS or JSONL fallback)
```

**Module inventory (from directory tree):**

| Module | Path | Function | Target Domain | Pre-Assessment |
|--------|------|----------|---------------|----------------|
| `auth/hmac.py` | Auth | HMAC-SHA256 signature verification | M² (Identity & Trust) | **High value** — timing-safe, well-defined |
| `auth/replay.py` | Auth | Nonce-based replay prevention (10min TTL) | M² (Identity & Trust) | **High value** — security invariant |
| `auth/allowlist.py` | Auth | IP allowlist + API key validation | M² (Identity & Trust) | **Medium** — may need modernization |
| `policy/router.py` | Policy | Trust-level based routing (local vs external) | M² (Flow Control) | **High value** — core escalation logic |
| `policy/budget.py` | Policy | Two-phase token budget (reserve/confirm/rollback) | M² (Policy Enforcement) | **High value** — unique, not in Access |
| `policy/redaction.py` | Policy | PII/secret pattern masking before external calls | M² (Policy Enforcement) | **High value** — unique capability |
| `policy/policy_ref.py` | Policy | Hot-reload policy manager (5s watcher) | M² (Policy Enforcement) | **Medium** — Access has JIT alternative |
| `policy/schema.py` | Policy | Policy data models | M² | **Medium** — depends on reuse |
| `policy/helpers.py` | Policy | Policy utilities | M² | **Low** — check if still needed |
| `config/trust_policy.json` | Config | Trust levels, budgets, model allowlist | MK (policy ownership) | **High value** — MK asset |
| `config/redaction_patterns.json` | Config | PII masking regex patterns | MK (policy ownership) | **High value** — MK asset |
| `config/worker_policy.yaml` | Config | WorkerBee config (inside Gateway!) | MK → M² API | **Medium** — tight coupling indicator |
| `observability/audit.py` | Observability | Non-blocking audit writer | Epoptis (future) | **Medium** — pattern reusable |
| `observability/health.py` | Observability | Health with policy details | Epoptis (future) | **Low** — standard pattern |
| `observability/metrics.py` | Observability | In-memory counters | Epoptis (future) | **Low** — standard pattern |
| `observability/jsonl_sink.py` | Observability | JSONL audit fallback | Epoptis (future) | **Low** — simple sink |
| `adapters/workerbee_client.py` | Adapter | HTTP client for WorkerBee | Obsolete if WorkerBee changes | **Low** |
| `adapters/chatgpt_client.py` | Adapter | OpenAI API client | S2 or M² interceptor | **Medium** — external LLM integration |
| `adapters/claude_client.py` | Adapter | Anthropic API client | S2 or M² interceptor | **Medium** — external LLM integration |
| `adapters/external_base.py` | Adapter | Base class for external clients | S2 or M² | **Low** — thin abstraction |
| `adapters/audit_client.py` | Adapter | CORDIS audit client | Epoptis (future) | **Low** — CORDIS-coupled |
| `api/server.py` | API | FastAPI main app | M² (future API) | **Medium** — wiring, not logic |
| `security_gateway.py` | Security | Security config | M² | **Check** — unknown content |
| `security_config.json` | Config | Security settings | M² + MK | **Check** — unknown content |

**ChatGPT Assessment (verbatim from review):**
> "Den Gateway würde ich sehr ernst nehmen, weil dort bereits ein großer Teil eurer künftigen Governance-Logik in Rohform steckt."

**Key findings:**
- Gateway's Trust/Policy model, Budget logic, Redaction, and security invariants are **high-value M² material**
- Gateway was designed as an "Obercontainer" — WorkerBee config even lives under Gateway
- Auth layer (HMAC, Nonce, Timestamp) has clear security invariants worth preserving
- Budget pattern (Reserve-Confirm-Rollback) is **unique** — exists nowhere else in current Workbench
- Redaction before external LLM calls is **unique** — exists nowhere else
- External LLM adapters (ChatGPT, Claude) could be valuable for future S2 interceptor
- Hot-reload via PolicyRef (5s watcher) is an alternative to Access Service's JIT pattern
- Fact Sheet mentions Python 3.14+ requirement — **viability check needed**

**Pre-assessment verdict:** Likely **Recycle** (extract M²/MK material). Unlikely full dump.

### 2.2 WorkerBee (v1.0.0) — Pre-Assessment

**Source:** `_legacy/workerbee/` (7 source files) + `_legacy/tests_workerbee/` (4 test files)
**Fact Sheet:** `_legacy/workerbee/Workerbee_factsheet.md` (dated 2025-12-25)
**Type:** Library (not HTTP service) — imported by Gateway

**Architecture (from Fact Sheet):**
```
Gateway import → WorkerBeeCore.process(query)
    → Phase 1: RETRIEVE (classify intent → CORDIS search)
    → Phase 2: SCORE (FTS + freshness → confidence)
    → Phase 3: DECIDE (confidence vs threshold + trust)
    → Phase 4: RESPOND (Ollama generate) or ESCALATE
```

**Module inventory:**

| Module | Function | Target Domain | Pre-Assessment |
|--------|----------|---------------|----------------|
| `core.py` | State machine orchestrator | S5 (Worker Bees) | **Medium** — pattern valuable, implementation basic |
| `types.py` | Pydantic models (QueryRequest, QueryResponse) | S5 | **Medium** — clean data models |
| `intents.py` | Keyword-based intent classification | S5 | **Low** — keyword-matching, not ML |
| `score.py` | Confidence scoring (80% FTS + 20% freshness) | S5 | **Medium** — formula reusable |
| `generate.py` | Deterministic prompt builder (RAG-lite, strict modes) | S5 | **Medium** — prompt patterns |
| `adapters/cordis_client.py` | CORDIS HTTP client | S5 → N1 | **Low** — CORDIS-specific |
| `adapters/ollama_client.py` | Ollama client with fallback chain | S5 → S2 | **Medium** — fallback pattern |

**ChatGPT Assessment:**
> "Den WorkerBee würde ich gedanklich erstmal nicht als Produkt, sondern als austauschbares lokales Decision-Modul betrachten."

**Gemini Assessment:**
> "WorkerBee should be evaluated for transformation to HTTP service or replacement."

**Key findings:**
- WorkerBee is a **library, not a service** — directly imported by Gateway
- Synchronous blocking design (no async/await) — architectural mismatch with modern stack
- No retry logic, fail-open on CORDIS failure
- Intent classification is keyword-based — simple, not ML-powered
- Confidence scoring formula (0.8*relevance + 0.2*freshness) is a **reusable concept**
- Ollama fallback chain pattern is **reusable**
- Tight coupling to CORDIS (search) and Gateway config (`worker_policy.yaml`)
- The state machine pattern (RETRIEVE → SCORE → DECIDE → RESPOND) is conceptually sound for S5
- Target Architecture places Worker Bees as S5 in EC, E³-near (operatively adaptive)

**Pre-assessment verdict:** Likely **Dump** (archive patterns and concepts, delete code). Concepts reused when building S5 fresh. The implementation is too simple and too tightly coupled to reuse directly.

**Patterns worth documenting before dump:**
- State machine: RETRIEVE → SCORE → DECIDE → RESPOND/ESCALATE
- Confidence formula: 0.8*FTS_relevance + 0.2*freshness
- Escalation gate: confidence < threshold AND trust >= N → ESCALATE
- Ollama fallback chain: primary → fallback[0] → fallback[1] → AllModelsUnavailable
- Prompt modes: RAG-lite (conversational) vs. strict (evidence-only)

### 2.3 CORDIS (v2.1.0) — Pre-Assessment

**Source:** `_legacy/cordis/` (large module — API, DB, adapters, crawler, planner, tools)
**Fact Sheet:** No dedicated fact sheet found (only code-level docs)
**Original Port:** 8083

**Module inventory (from directory tree):**

| Module | Function | Target Domain | Pre-Assessment |
|--------|----------|---------------|----------------|
| `api/cordis_service.py` | HTTP API | N1 (future CORDIS rebuild) | **Check** — API design patterns |
| `api/search_v2.py` | Search endpoint v2 | N1 | **Check** — search algorithm |
| `src/database.py` | Database layer | N1 | **Check** — schema patterns |
| `src/db_v2.py` | DB v2 layer | N1 | **Check** — migration patterns |
| `src/knowledge_node.py` | Knowledge node model | N1 | **Medium** — domain model |
| `src/trust_log_writer.py` | Audit writing to CORDIS | **Epoptis** | **Low** — wrong target |
| `src/source_handler.py` | Source management | N1 | **Check** |
| `adapters/relevance.py` | Relevance scoring | N1 | **Check** |
| `adapters/summarizer.py` | Summarization | N1 | **Check** |
| `adapters/provenance.py` | Provenance tracking | N1 | **Medium** — epistemic concept |
| `adapters/crawler.py` | Crawling adapter | S7 (Crawler Service) | **Medium** |
| `crawler/holofeeling_crawler.py` | Specific crawler | S7 | **Low** — domain-specific |
| `planner/query_orchestrator.py` | Query planning | N1 | **Check** |
| `tools/*` | DB writer, scanner, ingestion | N1 tools | **Check** |
| `schema_v2_1.sql` | Current DB schema | N1 | **Medium** — schema reference |
| `data/*.db` | SQLite databases | Data | **Check** — any valuable content? |

**Key findings:**
- CORDIS is the most complex legacy module — full knowledge base with API, DB, adapters, crawler, planner
- Target Architecture rebuilds CORDIS from scratch as N1 (Tier 1 domain)
- `trust_log_writer.py` writes audit to CORDIS — this should go to Epoptis in target
- Crawler code is a candidate for S7 (Crawler Service) extraction
- DB schema (`schema_v2_1.sql`) is a reference for N1 design
- Multiple backup DBs exist — data audit needed
- The `planner/query_orchestrator.py` is an interesting concept for N1

**Pre-assessment verdict:** Likely **partial Recycle**. CORDIS as a whole is replaced by N1, but specific concepts (schema patterns, provenance, knowledge node model, search algorithms) may inform the N1 rebuild. Crawler code may seed S7.

---

## 3. Design

### 3.1 Analysis Method

For each legacy module, perform:

| Step | What | Deliverable |
|------|------|-------------|
| 1 | **Viability check** | Does it start? Do tests pass? Python version compatible? |
| 2 | **Code-level walkthrough** | Validate or invalidate pre-assessment from §2 |
| 3 | **Domain mapping** | Map each function/class to Target Architecture domain |
| 4 | **Overlap check** | What already exists in the realigned Workbench (post-2.20)? |
| 5 | **Decision** | Per module/file: Dump or Recycle, with rationale |
| 6 | **Pattern extraction** | For dumped code: document reusable concepts |

### 3.2 Decision Criteria

| Verdict | Criteria |
|---------|----------|
| **Recycle** | Code is functional, tests pass, maps to a target domain, no overlap with existing code, effort to integrate < effort to rewrite |
| **Dump** | Code is stale, tests broken, tightly coupled to obsolete patterns, overlaps with existing code, or effort to adapt > effort to rewrite |
| **Recycle (concept only)** | Code is not directly reusable, but contains patterns/algorithms/designs worth preserving as documentation for future implementation |

### 3.3 Phase Structure

```
WP 2.21.1  Gateway Analysis (viability + code walkthrough + decision)
WP 2.21.2  WorkerBee Analysis (viability + code walkthrough + decision)
WP 2.21.3  CORDIS Analysis (viability + code walkthrough + decision)
WP 2.21.4  Decision Summary + Pattern Documentation
WP 2.21.5  Update concept document + prepare Phase 2.22 input
```

---

## 4. Analysis Questions (per Module)

### 4.1 Gateway — Code-Level Questions

| # | Question | Pre-Assessment Answer | Needs Verification |
|---|----------|-----------------------|-------------------|
| 1 | Does it start? (`uvicorn ... --port 8082`) | Unknown | ✅ |
| 2 | Do tests pass? (`pytest tests/ -v`) | Unknown | ✅ |
| 3 | Python version compatibility with current venv? | Fact Sheet says 3.14+ | ✅ |
| 4 | Is HMAC auth implementation complete and correct? | Fact Sheet says timing-safe | ✅ |
| 5 | Is budget Reserve-Confirm-Rollback fully implemented? | Fact Sheet describes pattern | ✅ |
| 6 | Is redaction actually applied in the external call path? | Fact Sheet says yes | ✅ |
| 7 | How tightly is the auth layer coupled to the rest? | Unknown | ✅ |
| 8 | Can policy modules be extracted without the full Gateway? | Unknown — critical for Recycle | ✅ |
| 9 | Are external LLM adapters functional with current APIs? | Fact Sheet dated Dec 2025 | ✅ |
| 10 | Is `security_gateway.py` substantial or boilerplate? | Unknown | ✅ |
| 11 | What does `config/hot_reload.py` do vs `policy/policy_ref.py`? | Possibly redundant | ✅ |
| 12 | Are there dead test files or stale fixtures? | 21 test files — large suite | ✅ |
| 13 | Does the Gateway have any state that conflicts with M² transient state design? | Unknown | ✅ |

### 4.2 WorkerBee — Code-Level Questions

| # | Question | Pre-Assessment Answer | Needs Verification |
|---|----------|-----------------------|-------------------|
| 1 | Do tests pass? (`pytest tests/WorkerBee/ -v`) | Unknown | ✅ |
| 2 | Is `core.py` truly a clean state machine or tangled? | Fact Sheet says state machine | ✅ |
| 3 | How many LOC? Is it worth analyzing deeply? | ~7 files, probably small | ✅ |
| 4 | Does `score.py` implement the formula from the Fact Sheet? | 0.8*rel + 0.2*fresh | ✅ |
| 5 | Is the Ollama fallback chain in `ollama_client.py` reusable for S2? | Pattern documented | ✅ |
| 6 | Any dependency on Gateway internals beyond config path? | Config reads `worker_policy.yaml` | ✅ |

### 4.3 CORDIS — Code-Level Questions

| # | Question | Pre-Assessment Answer | Needs Verification |
|---|----------|-----------------------|-------------------|
| 1 | Does it start? (`python run_cordis.py` or `start_api.py`) | Unknown | ✅ |
| 2 | Do tests pass? | Unknown — 7 test files | ✅ |
| 3 | Is the DB schema (`schema_v2_1.sql`) a good reference for N1? | Version 2.1 | ✅ |
| 4 | Is the `planner/query_orchestrator.py` conceptually interesting? | Unknown | ✅ |
| 5 | Is `adapters/provenance.py` a real provenance tracker? | Unknown | ✅ |
| 6 | Is `trust_log_writer.py` the only audit coupling? | Likely — Gateway writes audit to CORDIS | ✅ |
| 7 | Is there valuable data in `data/*.db` files? | Multiple DBs + backups | ✅ |
| 8 | Is crawler code (`adapters/crawler.py`, `crawler/`) separable for S7? | Unknown | ✅ |
| 9 | How many of the `tools/` are still functional? | 7+ tool files | ✅ |

---

## 5. Affected Files

All files in `Gepetto/_legacy/`:

| Directory | Files (approx) | Analysis Priority |
|-----------|---------------|-------------------|
| `_legacy/gateway/` | ~35 (source + tests + config) | **High** — most M² material |
| `_legacy/workerbee/` | ~7 source + 4 tests | **Medium** — quick assessment |
| `_legacy/cordis/` | ~30+ (source + tests + tools + data) | **Medium** — N1 reference, S7 seed |
| `_legacy/tests_workerbee/` | 4 test files | **Low** — part of WorkerBee analysis |

---

## 6. Risks & Mitigations

| Risk | Impact | Mitigation |
|------|--------|------------|
| Legacy code doesn't run at all | Analysis limited to static code review | Still valuable — domain mapping and pattern extraction possible without running code |
| Gateway code is excellent and tempts premature integration | Scope creep into M² implementation | Decision is Dump/Recycle only. Integration is Phase 2.22. |
| CORDIS analysis scope creep | Too deep into N1 design | Stay at "reference material" level. N1 rebuild is a separate phase. |
| Sentimental attachment to old code | Keep too much, integrate too little | Apply decision criteria (§3.2) strictly. If effort to adapt > rewrite, it's a Dump. |

---

## 7. Expected Outcomes (Hypothesis)

Based on pre-analysis, these are the expected outcomes. To be validated.

| Module | Expected Verdict | What's Recycled | What's Dumped |
|--------|-----------------|-----------------|---------------|
| **Gateway** | **Recycle (partial)** | Auth layer (HMAC, nonce, replay) → M². Budget pattern → M². Redaction → M². Policy configs → MK. External LLM adapters → evaluate for S2. | API server shell, WorkerBee client, observability modules (Epoptis replaces). |
| **WorkerBee** | **Dump (patterns only)** | State machine concept, confidence formula, escalation gate pattern, Ollama fallback chain → documented for future S5 design. | All code. |
| **CORDIS** | **Recycle (partial, concept-level)** | DB schema → N1 reference. Knowledge node model → N1 reference. Provenance tracking → N1 concept. Crawler → S7 seed. | API server, planner, tools, summarizer, trust_log_writer. |

---

## 8. Deliverables

| # | Deliverable | Format |
|---|-------------|--------|
| 1 | Per-module analysis report (findings in §2, updated) | This document, updated |
| 2 | Decision per module: Dump or Recycle with rationale | Decision table in §7, finalized |
| 3 | Pattern documentation for dumped code | Markdown file: `workspace/Legacy_Patterns.md` |
| 4 | Recycle inventory: exact files/modules to integrate | Input for Phase 2.22 |
| 5 | Updated concept document | v1.0.0 of this document |

---

## 9. Handoff Information

**Architecture:** `D:\Lab\workspace\Target_Architecture.md` v1.0
**Predecessor:** `D:\Lab\workspace\Phase_2.20_Structural_Realignment.md`
**This Concept:** `D:\Lab\workspace\Phase_2.21_Legacy_Substance_Check.md`
**Master:** `D:\Lab\workspace\master.md`

**Key files for analysis:**

Gateway:
- `_legacy/gateway/FACT_SHEET.md` — start here
- `_legacy/gateway/api/server.py` — main app wiring
- `_legacy/gateway/auth/` — HMAC, nonce, replay (high-value)
- `_legacy/gateway/policy/` — budget, redaction, routing (high-value)
- `_legacy/gateway/config/trust_policy.json` — MK asset

WorkerBee:
- `_legacy/workerbee/Workerbee_factsheet.md` — start here
- `_legacy/workerbee/core.py` — state machine (pattern value)
- `_legacy/workerbee/score.py` — confidence formula

CORDIS:
- `_legacy/cordis/schema_v2_1.sql` — DB schema reference
- `_legacy/cordis/api/cordis_service.py` — API patterns
- `_legacy/cordis/src/knowledge_node.py` — domain model
- `_legacy/cordis/adapters/provenance.py` — provenance concept

**Pre-analysis context from this chat:**
- ChatGPT reviewed Gateway and WorkerBee Fact Sheets — assessment in §2.1 and §2.2
- Gemini reviewed domain separation — confirms Access Service overloaded, Gateway has valuable governance material
- Governance overlap table (Access vs. Gateway) analyzed — see Phase 2.20 concept §2.3
- Target Architecture §13 defines migration map for all legacy modules

---

## Appendix: Decision Log

| # | Date | Decision | Rationale |
|---|------|----------|-----------|
| 1 | 2026-03-10 | Pre-analysis collected during 2.20 planning | Avoid losing Triangle Review insights across chat sessions |
| | (to be filled during analysis) | | |