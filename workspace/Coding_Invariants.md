# Gepetto OS — Coding Invariants

**Version:** v1.0
**Date:** 2026-04-29
**Status:** APPROVED (provisional). Triangle Review iterations 1+2 synthesized. Operator sign-off 2026-04-29. Living document — adjusted or retired when its value erodes.
**Quality Gate Role:** Every development concept includes a Coding Invariants Check (§3).

---

## 0. Purpose

Target Architecture defines **what** Gepetto is. master.md §2 defines **how** concepts reach merge. This document defines the code-level rules that apply across every domain — the missing middle layer. Gepetto separates not just technical modules but semantic responsibilities between intelligence layers (CORDIS, MK, M², E³, Epoptis, Kalliope, EC), so generic SOLID is not enough. **Boundaries here are semantic, not just technical: cross-domain calls must preserve the ownership and responsibility model of the Target Architecture.**

The ten invariants below are calibrated to actual Gepetto failure modes, not abstract style.

---

## 1. The Ten Invariants

| # | Invariant | Rule | Architecture Ref | Pass criterion |
|---|---|---|---|---|
| 1 | **Interface First** | Define a clear external runtime contract (API, DTO, protocol, event schema, CLI). Never consume another module's internal types. | TA §11, §13 | For every cross-module call, name the contract the consumer references. Internal class/struct shapes from another module never appear in consumer code. |
| 2 | **Semantic Ownership** | Every persistent state has exactly one semantic owner (MK, M², EC, Epoptis, CORDIS, E³, Kalliope). No shared shadow state. The owner is responsible for the data's full lifecycle (init, update, purge). | TA §5, §8 Inv.1 | For every persistent attribute, name one owner domain and one storage location. Duplicates are marked authoritative-vs-cache with refresh discipline. State lifecycle (init/purge) is the owner's responsibility. |
| 3 | **Observable Encapsulation** *(Forward-Looking)* | Encapsulate internals; expose health, status, events, summaries observably. Document observability expectations now, even where the Epoptis contract is pending. | TA §10 N5, §11 | New modules enumerate what is observable from outside. `NEEDS-EPOPTIS-CONTRACT` is acceptable for events awaiting unified spec, but events themselves must be listed. |
| 4 | **No Cross-Domain Shortcuts** | Forbid direct cross-domain access taken for speed. Today's shortcut is tomorrow's mold. | TA §11, §8 | Every cross-module dependency matches TA §11 direction. Shortcuts are explicitly justified or refused. |
| 5 | **Adapter at Boundaries** | Access external systems (runtimes, devices, tools) through adapters. No inline calls in business code. | TA §3a, §13 | Each external system has one adapter module. Business code calls the adapter, not the external API. |
| 6 | **Thin Orchestration** | Orchestrators coordinate; they don't own foreign domain logic. M² routes and checks but never thinks, learns, or defines policy. | TA §2a, §8 Inv.1, §10 N2 | Orchestrator changes (M², Router) add only routing/validation/aggregation. Domain logic stays in the owning domain. |
| 7 | **Local Cohesion** | Each module holds one core responsibility. Files with multiple reasons to change are suspect. | TA §10 | For each new/modified module, name the single responsibility in one sentence. "And" connecting unrelated concerns ⇒ split. |
| 8 | **Deterministic Contracts** | Predictable I/O, structured errors, testable states, idempotent retry. No free-form text parsing where structured contracts exist. | TA §4, §14 | Every interface has typed input, typed output, enumerable errors. LLM boundaries use FC/structured-output. New cross-service calls state idempotency strategy and propagate the standard Correlation ID context. |
| 9 | **Replaceable Implementations** | Runtime, model, device, storage, tooling stay swappable as long as the contract holds. Modules define or respect resource budgets (tokens, memory, timeouts) so replacements are realistic. | TA §3a, §13 | No hardcoded runtime, model ID, device path, or tool URL. Replaceable items live in config or DB. New external dependencies declare resource expectations. |
| 10 | **Architecture Before Convenience** | Convenience is allowed only when it doesn't break a TA rule. Otherwise it's debt with a clown nose. | TA §16 | For each design decision: if a faster path violates #1–#9, take the slower one or document operator-approved exception. |

### Sub-aspect on #8 — Idempotency

Cross-service calls (S2↔S5, UI↔S1 writes, Spark Agent↔S2 lifecycle) must tolerate retries. Idempotency is a property of the contract, not a separate principle. Concepts introducing new distributed call paths state strategy explicitly: correlation IDs as dedup keys, sequence-based ordering, or compensating actions.

### Failure modes that earned each invariant a place

| # | Concrete drift example |
|---|---|
| 1 | UI consumed Pydantic-internal `HeavyStatusResponse`; backend rename `runtime` → `active_runtime` broke chat panel silently. |
| 2 | `worker_capable` lived in YAML *and* was inferred from runtime probing. Chronic drift until single-owner DB column resolved it. |
| 3 | Container lifecycle stuck in `loading`, diagnosable only by cross-device log reading. No correlated telemetry. |
| 4 | UI calls `/api/heavy/profiles` *and* `/m2/api/profiles` in parallel. Two truth sources, every refactor must update both. |
| 5 | Ollama API shape change absorbed by adapter; no business code touched. Counterexample of the working pattern. |
| 6 | M² nearly absorbed `policy_decision_cache` with TTL logic — caught at concept stage. |
| 7 | Files exceeding 1000 lines = symptom; missing local cohesion = cause. |
| 8 | Free-text LLM output parsing broke on every model upgrade until Hermes FC was adopted. |
| 9 | Profile catalog as DB rows with pluggable runtimes = working example. |
| 10 | Meta — invoked when the architecturally correct path is more work and someone names it. |

### Thematic clusters (reading aid; numbering stays fixed)

| Cluster | Invariants |
|---|---|
| Structure & Boundaries | #1, #4, #5, #7 |
| Logic & Responsibility | #2, #6, #9 |
| Reliability | #3, #8 |
| Meta | #10 |

---

## 2. Quality Gate Integration

### Philosophy

The check measures what we are doing. **A FAIL does not auto-block.** Its purpose is to force a documented, explicit decision: correct the code, or accept the deviation as a deliberate trade-off. Discipline is in the discussion, not in mechanical blocking. Triangle Review may escalate a FAIL to blocking when it looks like genuine drift rather than justified trade-off.

### Verdicts

| Verdict | Action |
|---|---|
| ✅ PASS | None. |
| ⚠️ PARTIAL | Document partial compliance + remediation path (open item or known-debt entry). |
| ❌ FAIL | Document violation + rationale + either corrective plan or operator-acknowledged trade-off. |
| 🟦 N/A | One-sentence justification. |

### Template (copy into every concept)

```markdown
## Coding Invariants Check

| # | Invariant | Verdict | Notes / Rationale |
|---|-----------|:-------:|-------------------|
| 1 | Interface First | ⬜ | |
| 2 | Semantic Ownership | ⬜ | |
| 3 | Observable Encapsulation | ⬜ | (Forward-Looking — `NEEDS-EPOPTIS-CONTRACT` ok) |
| 4 | No Cross-Domain Shortcuts | ⬜ | |
| 5 | Adapter at Boundaries | ⬜ | |
| 6 | Thin Orchestration | ⬜ | |
| 7 | Local Cohesion | ⬜ | |
| 8 | Deterministic Contracts | ⬜ | (incl. idempotency at distributed boundaries) |
| 9 | Replaceable Implementations | ⬜ | |
| 10 | Architecture Before Convenience | ⬜ | |
```

### Lifecycle hook

master.md §2 inserts Step 2c between 2b (Justification Gate) and 3 (IST + Concept):

| Step | Activity | Who | Output |
|---|---|---|---|
| 2c | Coding Invariants Check. Self-assess, discuss FAILs explicitly. | Claude drafts, Triangle reviews, Mirko accepts | Filled gate table in concept |

---

## 3. Open Items

| # | Item | Status |
|---|---|---|
| OI-1 | #3 status (aspirational/forward-looking/retire) | RESOLVED — Forward-Looking |
| OI-2 | Step 2c placement | RESOLVED — new step before drafting |
| OI-3 | FAIL blocks? | RESOLVED — does not auto-block; forces documented discussion (operator decision) |
| OI-4 | Numbering | RESOLVED — fixed 1–10, thematic clusters as reading aid |
| OI-5 | Idempotency as #11 | RESOLVED — folded into #8 sub-aspect |
| OI-6 | Wording style | RESOLVED — imperative throughout |
