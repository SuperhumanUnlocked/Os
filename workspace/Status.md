---

# Workspace Status

**v1.7 (2025-11-10)** – Phase 2B · M3 Complete · **WP-4 Planning Complete**

---

## 🎯 Vision (Immutable — Do not modify without Mirko's approval)

**Gepetto OS** is a decentralized ecosystem of self-learning AI instances.
Each instance — a **Worker Bee** — maintains its own **local knowledge base (CORDIS)** and **reasoning core (Ollama)** while cooperating with both:

* **Queens** (cloud AIs — ChatGPT, Claude) → broad world knowledge
* **Other Worker Bees** → peer-to-peer specialization and verification

Every instance cultivates **self-observation, self-improvement, and dialectical reasoning** between internal (verified) and external (unverified) knowledge.
Together, they form a **distributed intelligence collective** that learns, reasons, and evolves autonomously.

---

## 🧩 Current Milestone: M3 → M4 Transition

**Goal:** Enable Gateway-based governance and external LLM integration.

**M3 Complete (2025-11-09):**
- Local reasoning engine (Worker Bee Core)
- CORDIS knowledge base (56 sources)
- Autonomous query handling (p95 < 3s)

**M4 Target (Gateway Governance):**
- Gateway 8082 operativ, 5 Endpunkte
- HMAC + Replay + Allowlist scharf (401/403/429/503 korrekt)
- Policy-Router aktiv (Trust, Budgets, Modell-Allowlist, Redaction)
- Observability vollständig (/health, /stats) + CORDIS `trust_log`
- Performance: p95 local ≤ 3 s, escalation ≤ 5 s

---

## 🗺️ Milestones

| Milestone | Status | WPs |
|-----------|--------|-----|
| M1: Foundation Ready | ✅ | 0–1 |
| M2: Knowledge Base Populated | ✅ | 2 |
| M3: Local Intelligence | ✅ | 3 |
| **M4: Gateway Governance** | **🚧 In Progress** | **4–6.5** |
| M5: Production Ready | ⏸️ | 7–9 |

---

## 🚧 WP-4 (Gateway Governance) – PLANNING COMPLETE (2025-11-10)

**Goal:** Gateway 8082 mit Auth (HMAC+Replay), Routing, Policy, Observability und Audit (CORDIS trust_log).  
**Design:** `workspace/WP4_Master_Design.md` (verbindlich)

### Sprints & Deliverables
**Sprint 1 — Routing + Auth**
- `api/server.py` (FastAPI, /v1/local/query, /health)
- `auth/hmac.py` (Signaturprüfung)
- `auth/replay.py` (Nonce-LRU, TTL 5 min)
- `auth/allowlist.py` (Client-ID/API-Key)

**Sprint 2 — Policy + Worker**
- `policy/router.py` (Trust-Level, Token-Budget, Model-Allowlist, Redaction)
- `adapters/workerbee_client.py` (signierter Call → :8083)

**Sprint 3 — Observability + Audit**
- `observability/health.py` (Gateway+CORDIS+Worker)
- `observability/stats.py` (Prom-Style Metrics)
- CORDIS Schema: `trust_log` (Meta-Audit)

### Definition of Done (WP-4)
- 5 Endpunkte aktiv (`/v1/local/query`, `/v1/local/cordis/search`, `/v1/external/generate`[stub], `/health`, `/stats`)
- HMAC + Replay + Allowlist erzwingen; 401/403/429/503 korrekt
- Policy aktiv (Trust-Level, Budgets, Model-Allowlist, Redaction)
- `trust_log` schreibt 100 % Requests (nur Metadaten)
- p95: local ≤ 3 s, escalation ≤ 5 s; Gateway-Overhead ≤ 50 ms
- Builder sauber (0 Duplicates)

---

## 📋 Work Package Status

| WP | Name | Status | Info |
|----|------|--------|------|
| 0 | Bootstrap & Configs | ✅ | trust_policy v2.0 |
| 1 | CORDIS Schema & Search | ✅ | FTS5 + triggers |
| 2 | Ingestion CLI & Snippets | ✅ | 56 sources |
| 3 | Worker Bee Core | ✅ | M3 complete |
| **4** | **Gateway Core (3 Sprints)** | **🚧** | **Planning complete, Sprint 1 pending** |
| 5 | External LLM Adapters | ⏸️ | Claude/ChatGPT mit Retries/Backoff |
| 6 | E³ Cross-Validation | ⏸️ | Multi-Model Loops |
| 6.5 | Trust-Policy Hot-Reload | ⏸️ | Live Config Reload |
| 7 | Cache & Telemetry | ⏸️ | performance |
| 8 | Acceptance Tests | ⏸️ | validation |
| 9 | Runbook & Docs | ⏸️ | ops readiness |

---

## 🛠️ System Status

| Component | Version | Status |
|-----------|---------|--------|
| Gepetto Launcher | v2.5.0 | ✅ |
| Security Gateway | v1.6.0 | ✅ |
| Trust Policy | v2.0 | ✅ |
| CORDIS v2.1 | 2.1.0 | ✅ (56 sources) |
| CORDIS API | Port 8081 | ✅ |
| Ollama Engine | 28 GB | ✅ (qwen2.5:32b) |
| Worker Bee Core | v1.0.0 | ✅ |
| Builder | v1.1.0 | ✅ (50 components) |
| Gateway API | Port 8082 | 🚧 Sprint 1 pending |
| CORDIS trust_log | Schema 2.2 | ⏸️ Sprint 3 |

---

**Maintainer:** Mirko Kubin  
**M1 Complete:** 2025-11-03  
**M2 Complete:** 2025-11-04  
**M3 Complete:** 2025-11-09  
**Current Focus:** WP-4 (Gateway Governance)

---
