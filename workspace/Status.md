# Workspace Status

**v1.11.5 (2025-11-21)**
**Tag:** `v1.11.5-wp5-sprint4`
**Branch:** `feature/wp5-external-llm`
Phase 2B · Gateway Governance Complete · WP-5 Sprint-4 Complete

---

## 🎯 Vision (Immutable — do not modify without approval)

**Gepetto OS** is a decentralized ecosystem of self-learning AI instances.
Each instance — a **Worker Bee** — maintains its own **local knowledge base (CORDIS)** and **reasoning core (Ollama)** while cooperating with both:

* **Queens** (cloud AIs — ChatGPT, Claude) → broad world knowledge
* **Other Worker Bees** → peer-to-peer specialization and verification

Every instance cultivates **self-observation, self-improvement, and dialectical reasoning** between internal (verified) and external (unverified) knowledge.
Together, they form a **distributed intelligence collective** that learns, reasons, and evolves autonomously.

---

## 🧩 Current Milestone: M5 Complete → WP-5 Sprint-4 Complete

**M4 Gateway Governance completed (2025-11-16)**
**WP-5 Sprint-4 completed (2025-11-21)**

The system can now route to external LLM providers (OpenAI, Anthropic) with full governance: budget, redaction, and audit integration.
**All 143 tests passing, 2 skipped. No WP-4 regressions.**

---

## 🧩 WP-4 Summary (Gateway Governance) — condensed

* Routing, HMAC auth, replay protection
* Trust-level and model-allowlist routing
* TokenBudget (reserve/confirm/rollback)
* Redaction engine (UTF-8 safe)
* WorkerBee Adapter v2.0 (retry/backoff)
* Epoptis v0.1 audit integration
* CORDIS `trust_log` endpoint active
* Policy Hot-Reload (watcher + cache)
* 16/16 tests green
* Tag: `v1.11.0-wp4-phase2b`

Full design: `workspace/WP4_Master_Design.md`

---

## 🧩 WP-5 External LLM Adapters (Active)

**Objective:** Route external LLMs through the full governance pipeline:
HMAC → Replay → Trust → Budget → Redaction → External Adapter → Audit (CORDIS)

---

### **Sprint-0 — Prep & Audit Alignment (✔ Completed – 2025-11-17)**

* `cordis_v2.db` extended with `trust_log` + `metadata_json`
* CORDIS `/trust_log` POST endpoint implemented
* Audit payload mapping Gateway → CORDIS aligned
* DB_PATH fixed (using `cordis_v2.db` as canonical DB)
* Smoketests: ERROR + OK flow verified
* Restart cycle verified
* All Gateway tests green (16/16)

---

### **Sprint-1 — Adapter Interface & ChatGPT Client (✔ Completed – 2025-11-18)**

**Deliverables:**
* `ExternalLLMClient` Protocol + error hierarchy (6 exception types)
* `ExternalLLMResponse` normalized response
* ChatGPT Adapter with retry/backoff, timeout, error mapping
* `/v1/external/generate` endpoint fully implemented
  - Auth: HMAC + replay + allowlist (reuse `_require_auth`)
  - Trust check: `policy.external_providers[provider].min_trust_level`
  - Model allowlist: `policy.external_providers[provider].allowed_models`
  - Provider auto-detect: `gpt-*` → openai
* Policy v2.3: `external_providers.openai` configured
* ENV: `OPENAI_API_KEY`, `UPSTREAM_TIMEOUT_S`

**Testing:**
* New tests: `test_external_chatgpt.py` (14 tests), `test_external_endpoint.py` (9 tests)
* Test maintenance: Fixed auth mocking, metrics migration, policy compatibility
* **Result: 91/92 tests passing** (1 intentionally skipped)

**Compatibility:**
* Policy: Pydantic/dict dual support (`clients` vs `external_clients`)
* Backward compatible with WP-4 configurations
* Tag: `v1.11.2-wp5-sprint1`

---

### **Sprint-2 — Claude Adapter & Provider Routing (✔ Completed – 2025-11-18)**

**Deliverables:**
* `ClaudeClient` Adapter (Anthropic Messages API)
* Multi-provider routing in `/v1/external/generate`:
  - Provider detection: explicit `provider` param or auto-detect (`gpt-*` → openai, `claude-*` → anthropic)
  - Policy checks: `external_providers[provider].min_trust_level` + `allowed_models`
  - Adapter selection via `get_adapter(provider_name)`
* Error detail alignment: `TRUST_LEVEL_TOO_LOW`, `MODEL_BLOCKED`
* Policy v2.3: `external_providers.anthropic` configured

**Testing:**
* New tests: `test_external_claude.py` (12 tests), `test_external_endpoint.py` extended (23 tests total)
* Gateway regression: **117/118 tests passing** (1 skipped)
* No WP-4 regressions

---

### **Sprint-3 — Budget, Redaction & Audit Integration (✓ Completed – 2025-11-19)**

**Deliverables:**
* Vollständige Governance Pipeline in `/v1/external/generate`:
  - Outbound Redaction vor Budget Reserve
  - Two-Phase Budget (reserve / confirm / rollback)
  - Adapter Call mit redacted prompt
  - Inbound Redaction
  - Audit mit strukturiertem `metadata_json`
* Erweiterte Exception-Pfadlogik:
  - 6 Handler → rollback + lowercase `error_class`
* Audit Field Standardization:
  - `error_class` taxonomy finalized (auth_error, rate_limit, bad_request, upstream_error, timeout, unknown, none)
  - `review_candidate` hardcoded to false (Phase-3 feature)
  - `retry_count` hardcoded to 0 (adapter-internal retries not tracked in WP-5)
* Test-Fixes:
  - Budget Manager AsyncMock aktualisiert

**Testing & Verification:**
* 117/118 Gateway Tests erfolgreich (1 skipped)
* Keine WP-4 Regressionen
* Server Startup clean
* Live-Endpoint: korrekter 403 ohne 500

**Tag:** `v1.11.4-wp5-sprint3`

---

### **Sprint-4 — Final Hardening & Documentation (✅ Completed — 2025-11-21)**

**Deliverables:**
* Torture Tests: 19/19 passing (replay, allowlist, trust, budget, timeout, redaction)
* Performance Tests: 3/3 passing (p95 latency, concurrency, budget race)
* Regression Tests: 6/7 passing (1 intentional skip)
* Test infrastructure hardening:
  - Audit writer sync mock pattern (no AsyncMock for `record()`)
  - Budget mock signature fixes (`*args, **kwargs`)
  - pytest-asyncio configured (`pytest.ini`)
  - Header alignment (`X-Client-ID`, `X-Trust-Level`)
* Total: **143 tests passing, 2 skipped**
* No WP-4 regressions
* All governance flows stable

**Tag:** `v1.11.5-wp5-sprint4`

---

## 🗺️ Milestones

| Milestone | Status          | Work Packages |
| --------- | --------------- | ------------- |
| M1        | ✔ Complete      | WP-0–1        |
| M2        | ✔ Complete      | WP-2          |
| M3        | ✔ Complete      | WP-3          |
| **M4**    | **✔ Complete**  | **WP-4**      |
| **M5**    | **✅ Complete** | **WP-5**      |
| M6+       | ⏸ Pending       | WP-7–9        |

---

## 🛠 System Status

| Component        | Version      | Status                                    |
| ---------------- | ------------ | ----------------------------------------- |
| Security Gateway | v1.11.5      | 🟢 running (Sprint-4 complete)           |
| External Adapter | v1.0 (WP-5)  | 🟢 OpenAI + Anthropic + Governance complete |
| CORDIS DB        | v2.1.0       | ✔ running                                 |
| CORDIS trust_log | schema 2.2   | ✔ active                                  |
| Audit Writer     | Epoptis v0.1 | ✔ operational                             |
| Worker Bee       | v1.0.0       | optional (not required for WP-5 S3)         |
| Gateway Tests    | 143/145      | 🟢 (2 skipped)                          |

---

## 📋 Work Package Status

| WP    | Name                      | Status          | Info          |
| ----- | ------------------------- | --------------- | ------------- |
| 0     | Bootstrap & Config        | ✔               |               |
| 1     | CORDIS Schema & Search    | ✔               |               |
| 2     | Ingestion CLI             | ✔               |               |
| 3     | Worker Bee Core           | ✔               |               |
| **4** | **Gateway Core**          | **✔ Complete**  |               |
| **5** | **External LLM Adapters** | **✅ Complete**  | Sprint-4 done |
| 6     | E³ Cross-Validation       | ⏸               |               |
| 7     | Cache & Telemetry         | ⏸               |               |
| 8     | Acceptance Tests          | ⏸               |               |
| 9     | Runbook & Docs            | ⏸               |               |

---

# 🔒 Branch Policy (WP-5)

Development for WP-5 happens exclusively on:

```
feature/wp5-external-llm
```

`master` remains stable, clean, and deployable.
Merge occurs **only after Sprint-4 completion**
(tag: `v1.12.0-wp5-complete`).

---

# ⚠️ Open / Deferred Topics

(Keep this list minimal. These topics must either be closed or assigned to a later sprint.)

### **1. WorkerBee-Down Behavior (External Flow Independence)**

External LLM routing must not depend on WorkerBee availability.
To be verified in WP-5 Sprint-1/2 integration tests.

### **2. JSONL Fallback (Epoptis v0.1) Not Tested**

Only the HTTP → CORDIS path tested.
Fallback logging to be validated in WP-5 Sprint-4 "Hardening".

### **3. ENV Hierarchy Future Optimization**

Current setup functional but may require centralization for multi-worker configurations.
Decision postponed until Phase 3.

### **4. CORDIS Search: Long-token Responses**

Token-limit and truncation logic not implemented for storing external model outputs.
To be addressed in WP-5 Sprint-3 (Audit enrichment).

### **5. Builder v1.1.0 Update Needed**

Builder is not yet aware of WP-5 adapter modules.
Run/update once Sprint-1 introduces new files.

---

**Maintainer:** Mirko Kubin
**Last Update:** 2025-11-21
**Current Focus:** WP-5 Complete / M5 Complete
