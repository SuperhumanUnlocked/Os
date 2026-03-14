# WP 2.21.1 — Gateway Analysis Report

**Version:** v2.0.0  
**Date:** 2026-03-14  
**Author:** Claude  
**Review 1:** ChatGPT — ✅ Approved with minor revisions (applied in v1.2.0)  
**Review 2:** Gemini — ✅ Approved  
**Review 3:** Mirko — Critical questions on Budget/Trust/Tests → Triangle Review round 2  
**Review 4:** ChatGPT (round 2) — ✅ Confirmed: Budget deferred, Trust Levels unnecessary, Tests as invariant source only  
**Review 5:** Gemini (round 2) — ✅ Confirmed: same conclusions  
**Phase:** 2.21 — Legacy Substance Check  
**Input:** `_legacy/gateway/` source, active M²/MK/EC codebase, Target Architecture v1.0  
**Test Baseline:** 308 tests green (active system); Gateway tests not executed (see §1)

---

## 0. Executive Summary

**15 modules assessed across three reference frames. 0 pass the Hard Reuse Gate.**

| Verdict | Count | Modules |
|---------|-------|---------|
| **Recycle (concept)** | 6 | budget.py, redaction.py, hmac.py, replay.py, schema.py, redaction_patterns.json |
| **Dump** | 9 | allowlist.py, router.py, security_gateway.py, chatgpt_client.py, claude_client.py, trust_policy.json, policy `__init__.py`, helpers.py, policy_ref.py |

**Key finding:** The Budget Reserve-Confirm-Rollback pattern is the most valuable algorithmic asset in the legacy Gateway. However, it is a **deferred governance pattern** — not a near-term implementation need. Current access governance (session limits, write approvals, client types) is sufficient for the near-term Worker Bee path on Spark.

**Strategic recalibration (from Triangle Review round 2):**
- Token budgets are **not needed** until external API providers or autonomous multi-step workers arrive
- Numeric trust levels (1–5) are **unnecessary** — the existing 3 client types (external/local_remote/admin) provide sufficient granularity
- Legacy test files have **no reuse value as code** — only as an invariant/edge-case source to scan before writing new tests

---

## 0a. Three Reference Frames

| Frame | Content | Role in Assessment |
|-------|---------|-------------------|
| **IST-Legacy** | `_legacy/gateway/` — what the old code does | Source material under assessment |
| **IST-Active** | M² (PolicyEngine, SessionManager, ConfirmationHub, AuditLogger), MK (clients.yaml, zones.yaml), EC services | Overlap check — does M² already cover this? |
| **PLAN-Target** | Target Architecture v1.0 §2a (M² four subsystems) | Gap definition — what M² needs to become |

### Active M² Capability Summary (IST-Active)

| M² Subsystem | Active Component | What It Does Today |
|--------------|-----------------|-------------------|
| **Identity & Trust** | `SessionManager` + stores | Session lifecycle for external clients. Revision-bound sessions with 4h timeout. 3 client types (external/local_remote/admin). **No crypto auth, no nonces — sufficient for current localhost trust model.** |
| **Flow Control** | `ConfirmationHub` + pending write queue | Write approval workflow: create → approve/reject → execute. Event-sourced JSONL persistence. Hash-verified payloads. **No trust-based routing — sufficient while Mirko is the sole approver.** |
| **Policy Enforcement** | `PolicyEngine` | Zone-based file access: (client, action, path) → allow/deny/require_confirmation. **Scope: filesystem only. No token budgets, no redaction, no model allowlists.** |
| **Boundary Gating** | `boundary/` | Workspace root enforcement. **Minimal gap.** |

### Active MK Assets (IST-Active)

| Asset | Content | Scope |
|-------|---------|-------|
| `clients.yaml` | 6 clients with types, output limits, confirmation policies | File Service access only |
| `zones.yaml` | 11 zones with per-client-type policies | File Service path governance only |

**Critical insight:** MK currently defines policies only for file access. Token budgets, redaction patterns, model allowlists, and rate limits would all be net-new MK assets — but they are **not needed for the near-term Worker Bee path** (local LLMs on Spark via Ollama/vLLM).

---

## 1. Test Status — Global Blocker

Gateway tests depend on `Gepetto.System.gateway.*` which no longer exists after Phase 2.20. Tests are **not executable in the current environment** — environmental incompatibility, not test failure.

**Gate #1 cannot be satisfied** under current legacy state. All candidates downgraded to Recycle (concept) or Dump.

**Strategic note on legacy tests (from Triangle Review round 2):** Legacy test files have no value as executable code. They do have value as an **invariant and edge-case source** — scan test names and assertions before writing new tests for any reimplemented pattern. Do not attempt to repair or migrate old test files.

---

## 2. Per-Module Assessment

### 2.1 `policy/budget.py` — Token Budget Manager (13.9 KB)

**Target:** M² → Policy Enforcement  
**IST-Active overlap:** **NONE.** PolicyEngine handles file access only.  
**IST-Active adjacency:** ConfirmationHub uses a similar two-phase pattern for writes. Budget's reserve → confirm/rollback is the token-level equivalent.

**Hard Reuse Gate:**

| # | Gate | Result | Detail |
|---|------|--------|--------|
| 1 | Tests pass | ⛔ BLOCKED | Not executable in current environment |
| 2 | Dependency bounded | ❌ NOT MET | 4-module deep PolicyRef coupling chain |
| 3 | Placement unambiguous | ✅ MET | M² Policy Enforcement |
| 4 | No ownership leakage | ✅ MET | Reads limits (MK), enforces (M²) — clean |
| 5 | Adapt < Rewrite | ❌ NOT MET | Adaptation unlikely cheaper than focused rewrite given broken testability, dependency depth, and need for M²-native config integration. Core algorithm ~80 LOC. |

**Verdict: Recycle (concept)**  
**Concept value:** HIGH (algorithmic quality), but **deferred governance pattern** — not a near-term implementation need.

**When this becomes relevant:** External API providers (ChatGPT/Claude via API), autonomous multi-step workers, parallel worker execution, or real cost accounting. None of these exist today. Current governance (session limits + write approvals + human oversight) is sufficient.

**What to document:** The Reserve-Confirm-Rollback flow, windowed counters, lazy cleanup, and reservation TTL. Scan legacy tests for budget edge cases (window boundary crossing, concurrent reservations) before any future reimplementation.

---

### 2.2 `policy/redaction.py` — Redaction Engine (7.4 KB)

**Target:** M² → Policy Enforcement (MK defines patterns, M² applies)  
**IST-Active overlap:** **NONE.** Output limits (`max_lines`/`max_bytes` in `clients.yaml`) are truncation, not content-aware masking.

**Hard Reuse Gate:**

| # | Gate | Result | Detail |
|---|------|--------|--------|
| 1 | Tests pass | ⛔ BLOCKED | Not executable in current environment |
| 2 | Dependency bounded | ⚠️ PARTIAL | Core functions self-contained, integration path goes through Gateway loader |
| 3 | Placement unambiguous | ✅ MET | M² Policy Enforcement |
| 4 | No ownership leakage | ✅ MET | Takes patterns as input, applies them |
| 5 | Adapt < Rewrite | ❌ NOT MET | ~90 LOC core; rewrite cleaner |

**Verdict: Recycle (concept) — MEDIUM value, deferred**  
**When relevant:** When LLM prompts/responses transit through M² and may contain secrets or PII. For local Worker Bees reading code on Spark, the attack surface is low. Becomes important with external LLM API integration.

---

### 2.3 `auth/hmac.py` — HMAC Signature Verification (1.4 KB)

**Target:** M² → Identity & Trust  
**IST-Active overlap:** **NONE.** SessionManager authenticates by client_id header only. Sufficient for current localhost trust model.

**Hard Reuse Gate:** Gates 2–4 pass, Gate 1 BLOCKED, Gate 5 NOT MET (8 lines, trivial from scratch).

**Verdict: Recycle (concept) — LOW value, deferred**  
**When relevant:** When Worker Bees on Spark make HTTP calls to the File Service across the network. Current localhost-only setup doesn't require crypto auth.

---

### 2.4 `auth/replay.py` — Replay Protection (2.3 KB)

**Target:** M² → Identity & Trust  
**IST-Active overlap:** **NONE.** No nonce tracking anywhere.

**Hard Reuse Gate:** Gates 2–4 pass, Gate 1 BLOCKED, Gate 5 NOT MET (~30 LOC, straightforward rewrite).

**Verdict: Recycle (concept) — MEDIUM value, deferred**  
**When relevant:** Same timeline as HMAC — network-facing M² services. The OrderedDict + TTL + LRU recipe is worth documenting because the data structure choice is non-obvious.

---

### 2.5 `auth/allowlist.py` — Client Allowlist (2.4 KB)

**IST-Active overlap:** **ALREADY SOLVED BETTER** by `clients.yaml` + PolicyEngine.

**Verdict: Dump**  
**Rationale:** Active M² surpassed this. Plus: timing-unsafe hash comparison is an anti-pattern.

---

### 2.6 `policy/router.py` — Trust-based Routing (5.0 KB)

**IST-Active overlap:** **PARTIALLY SOLVED.** PolicyEngine makes access decisions per client type. Gateway adds numeric trust levels (1–5) and escalation — but the existing 3 client types are sufficient for current and near-term needs.

**Verdict: Dump**  
**Rationale:** No code or meaningful algorithmic asset. The trust-tier escalation concept has minor design relevance for future M²/S5, but numeric trust levels are unnecessary at current system maturity. Coarse trust tiers may become necessary once worker execution paths diverge — not before.

---

### 2.7 `policy/schema.py` — Policy Schema Validation (12.3 KB)

**IST-Active overlap:** PolicyEngine takes raw YAML dicts — no validation. M² trusts config well-formedness.  
**IST-Active gap:** Real but not urgent. Validation becomes important when MK configs grow beyond `clients.yaml`/`zones.yaml`.

**Hard Reuse Gate:** Gate 1 BLOCKED, Gate 2 passes, Gates 3–4 fail (straddles M²/MK), Gate 5 NOT MET.

**Verdict: Recycle (concept) — MEDIUM value, deferred**  
**What to document:** Immutable snapshot pattern (frozen dataclasses), pre-compiled regex at load time, deprecation tracking.  
**Architectural note:** Validation of MK-owned policy assets should live at the MK↔M² boundary, not inside M² enforcement logic.

---

### 2.8 `security_gateway.py` (10.9 KB) — **Dump.** Obsolete CLI prototype.

### 2.9 `chatgpt_client.py` + `claude_client.py` (~25.7 KB) — **Dump.** APIs change too frequently.

### 2.10 `config/redaction_patterns.json` (1.3 KB) — **Recycle (concept) — MEDIUM, deferred.** 9 pattern categories as starter content for future MK redaction config.

### 2.11 `config/trust_policy.json` (0.6 KB) — **Dump.** Superseded by `clients.yaml`.

### 2.12 `policy/__init__.py`, `helpers.py`, `policy_ref.py` — **Dump.** Gateway plumbing.

### 2.13 `api/server.py` (42.9 KB) — **Dump.** Monolith orchestrator, coupling analysis only.

---

## 3. Gap Analysis: IST-Active vs. PLAN-Target (recalibrated)

| M² Subsystem | PLAN-Target Requires | IST-Active Has | Gap Size | Urgency | Legacy Fills? |
|--------------|---------------------|----------------|----------|---------|---------------|
| **Identity & Trust** | HMAC, replay, nonces, TL tracking | SessionManager + client_id header auth | Large (target) | **LOW** — localhost trust model sufficient for near-term | Concept only (hmac.py, replay.py) — deferred |
| **Flow Control** | Trust-based routing, escalation, decision-context assembly | ConfirmationHub (write approval queue) | Medium (target) | **LOW** — Mirko approves manually, no routing divergence yet | Dump (router.py too trivial) |
| **Policy Enforcement** | Token budgets, redaction, model allowlist, rate limiting | PolicyEngine (file access only) | Large (target) | **LOW for budgets/redaction** (no external APIs, no cost). **MEDIUM for rate limiting** if Worker Bees can flood requests. | Concept: budget.py, redaction.py — both deferred |
| **Boundary Gating** | Workspace boundaries, Adaptive Membrane | boundary/ enforcement | Minimal | **NONE** | — |

**Key recalibration:** The gaps between IST-Active and PLAN-Target are real but **not urgent**. The target architecture describes the full system vision. The near-term goal (local LLMs as Worker Bees on Spark) requires far less M² maturity than the full target.

### MK Config Expansion: Not Needed Yet

| Potential MK Asset | When Needed | Status |
|-------------------|-------------|--------|
| Token budget config per client | External API integration | Deferred |
| Redaction patterns config | External API integration | Deferred |
| Numeric trust levels | Worker execution path divergence | Deferred (3 client types sufficient) |
| Model allowlists per client | Multiple model tiers with different access | Deferred |
| Rate limit config per client | Worker Bees on Spark (if flooding risk) | **Potentially near-term** |

---

## 4. Conceptual Assets to Document (→ `Legacy_Patterns.md`)

All patterns are documented as **deferred governance patterns for future phases**, with explicit triggers.

### Pattern 1: Reserve-Confirm-Rollback (from budget.py) — Deferred
- **Problem:** Token budget for LLM calls where actual usage unknown at request time
- **Solution:** Two-phase commit: reserve max → call LLM → confirm actual (delta returned) or rollback
- **Key details:** Windowed counters (`client:YYYYMMDDHH`/`client:YYYYMMDD`), lazy cleanup, 120s TTL, asyncio.Lock
- **IST-Active link:** ConfirmationHub uses a similar two-phase pattern for writes
- **Trigger:** External API providers, autonomous multi-step workers, cost accounting
- **Legacy test scan:** Check edge cases for window boundary crossing, concurrent reservations

### Pattern 2: Field-Selective Redaction with Soft-Cap (from redaction.py) — Deferred
- **Problem:** PII/secret masking in LLM payloads of varying size
- **Solution:** Regex on whitelisted fields. >64KB → partial (critical fields only). UTF-8-safe truncation.
- **Trigger:** External LLM API integration where prompts/responses transit untrusted boundaries

### Pattern 3: Nonce Cache with TTL + LRU (from replay.py) — Deferred
- **Problem:** Replay attack prevention with bounded memory
- **Solution:** OrderedDict LRU, insertion-order O(1) expiry scan, atomic `check_and_add`
- **Trigger:** Network-facing M² services (Worker Bees calling File Service across network)

### Pattern 4: Immutable Policy Snapshot (from schema.py) — Deferred
- **Problem:** Runtime policy access safe from mutation + supporting hot-reload
- **Solution:** Frozen dataclasses, pre-compiled regex, deprecation tracking
- **Trigger:** MK config expansion beyond `clients.yaml`/`zones.yaml`
- **Architectural note:** Validation belongs at MK↔M² boundary

### MK Asset: Redaction Pattern Collection (from redaction_patterns.json) — Deferred
- **Content:** 9 categories: env var secrets (4), local paths (2), email, phone, private IPs
- **Trigger:** Future redaction capability

---

## 5. Evidence Limits

This assessment is based on code inspection (all 15 modules read in full), dependency analysis, architecture fit mapping, and IST-Active comparison. It is **not** based on runtime test execution (Gateway tests not executable due to broken import paths) or quantitative effort estimates. Code-level verdicts are conservative by design.

---

## 6. Exit Criteria Verification

| Criterion | Status |
|-----------|--------|
| Each candidate has test status | ✅ All: BLOCKED (not executable) |
| Each candidate has dependency verdict | ✅ Per module |
| Each candidate has target subsystem mapping | ✅ Per module |
| Each candidate has reuse verdict with Hard Reuse Gate | ✅ 5-gate table per high-value module |
| Each candidate has rationale | ✅ Per module |
| IST-Active overlap check | ✅ Per module |
| Urgency calibration | ✅ Added in v2.0.0 |

**WP 2.21.1 is complete.**

---

## 7. Handoff to WP 2.21.4

| Deliverable | Content |
|-------------|---------|
| Conceptual patterns for `Legacy_Patterns.md` | 4 deferred patterns + 1 MK asset candidate |
| Code extraction candidates | **0** |
| Archive recommendation | Entire `_legacy/gateway/` |
| Legacy test handling | Scan test names/assertions for edge cases before new test writing. Do not repair or migrate. |
| Design signals | MK↔M² validation boundary; rate limiting as only potentially near-term gap |
| Strategic note | Budget, redaction, HMAC, trust levels all deferred until operational triggers (external APIs, autonomous workers, network-facing services) |

---

## Document History

| Version | Date | Summary |
|---------|------|---------|
| v1.0.0 | 2026-03-14 | Initial assessment. 15 modules, 0 code reuse, 6 concept, 9 dump. |
| v1.1.0 | 2026-03-14 | Three-reference-frame model. IST-Active overlap checks. |
| v1.2.0 | 2026-03-14 | Triangle Review round 1. ChatGPT revisions (BLOCKED terminology, evidence limits, softened estimates). |
| v2.0.0 | 2026-03-14 | Triangle Review round 2 (Mirko challenge + ChatGPT/Gemini confirmation). Major recalibration: all patterns marked deferred, trust levels unnecessary, rate limiting identified as only near-term gap, legacy tests as invariant source only. |
