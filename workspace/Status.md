# Workspace Status

**v1.11.0 (2025-11-17)**
**Branch:** `feature/wp5-external-llm`
Phase 2B · Gateway Governance Complete · WP-5 in progress

---

## 🎯 Vision (Immutable — do not modify without approval)

**Gepetto OS** is a decentralized ecosystem of self-learning AI instances.
Each instance — a **Worker Bee** — maintains its own **local knowledge base (CORDIS)** and **reasoning core (Ollama)** while cooperating with both:

* **Queens** (cloud AIs — ChatGPT, Claude) → broad world knowledge
* **Other Worker Bees** → peer-to-peer specialization and verification

Every instance cultivates **self-observation, self-improvement, and dialectical reasoning** between internal (verified) and external (unverified) knowledge.
Together, they form a **distributed intelligence collective** that learns, reasons, and evolves autonomously.

---

## 🧩 Current Milestone: M4 Complete → WP-5 Active

**M4 Gateway Governance completed (2025-11-16)**
**WP-5 External LLM Adapters started on 2025-11-17**

The system is now stable enough to integrate external LLM providers (OpenAI, Anthropic) under full policy governance (auth, trust, budget, redaction, audit).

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

### **Sprint-1 — Adapter Interface & ChatGPT Client (planned)**

* `ExternalLLMClient` Protocol
* `ExternalLLMResponse` normalized response
* ChatGPT Adapter with retry/backoff, timeout, error mapping
* `/v1/external/generate` endpoint (stub)
* Policy: `external_providers.openai` initialized
* Tests: Adapter unit tests + endpoint smoke tests

---

### **Sprint-2 — Claude Adapter & Provider Routing (planned)**

* Anthropic Adapter (Claude)
* Provider and model-prefix routing
* Tests across OpenAI + Anthropic
* Policy: `external_providers.anthropic`

---

### **Sprint-3 — Budget, Redaction & Audit Integration (planned)**

* Budget reserve/confirm/rollback in external path
* Bidirectional redaction (request + response)
* metadata_json enrichment for external usage
* Full integration tests across both adapters

---

### **Sprint-4 — Hardening, Regression, Documentation (planned)**

* Replay attack tests
* Budget exhaustion tests
* Timeout/Retry edge cases
* Regression across WP-4
* Documentation updates
* Tag: `v1.12.0-wp5-complete`

---

## 🗺️ Milestones

| Milestone | Status          | Work Packages |
| --------- | --------------- | ------------- |
| M1        | ✔ Complete      | WP-0–1        |
| M2        | ✔ Complete      | WP-2          |
| M3        | ✔ Complete      | WP-3          |
| **M4**    | **✔ Complete**  | **WP-4**      |
| **M5**    | **In Progress** | **WP-5**      |
| M6+       | ⏸ Pending       | WP-7–9        |

---

## 🛠 System Status

| Component        | Version      | Status                                    |
| ---------------- | ------------ | ----------------------------------------- |
| Security Gateway | v1.11.0      | ✔ running                                 |
| CORDIS DB        | v2.1.0       | ✔ running                                 |
| CORDIS trust_log | schema 2.2   | ✔ active                                  |
| Audit Writer     | Epoptis v0.1 | ✔ operational                             |
| Worker Bee       | v1.0.0       | optional / not required for WP-5 Sprint-1 |
| Gateway Tests    | 16/16        | 🟢                                        |

---

## 📋 Work Package Status

| WP    | Name                      | Status          | Info          |
| ----- | ------------------------- | --------------- | ------------- |
| 0     | Bootstrap & Config        | ✔               |               |
| 1     | CORDIS Schema & Search    | ✔               |               |
| 2     | Ingestion CLI             | ✔               |               |
| 3     | Worker Bee Core           | ✔               |               |
| **4** | **Gateway Core**          | **✔ Complete**  |               |
| **5** | **External LLM Adapters** | **In Progress** | Sprint-0 done |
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
**Last Update:** 2025-11-17
**Current Focus:** WP-5 Sprint-1 (Adapter Interface + ChatGPT Client)
