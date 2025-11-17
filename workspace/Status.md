---

# Workspace Status

**v1.11 (2025-11-16)** – Phase 2B · M4 Sprint-4 Phase-2B Complete · **Gateway Governance Ready**

---

## 🎯 Vision (Immutable — Do not modify without Mirko's approval)

**Gepetto OS** is a decentralized ecosystem of self-learning AI instances.
Each instance — a **Worker Bee** — maintains its own **local knowledge base (CORDIS)** and **reasoning core (Ollama)** while cooperating with both:

* **Queens** (cloud AIs — ChatGPT, Claude) → broad world knowledge
* **Other Worker Bees** → peer-to-peer specialization and verification

Every instance cultivates **self-observation, self-improvement, and dialectical reasoning** between internal (verified) and external (unverified) knowledge.
Together, they form a **distributed intelligence collective** that learns, reasons, and evolves autonomously.

---

## 🧩 Current Milestone: M4 (Gateway Governance)

**Goal:** Enable Gateway-based governance and external LLM integration.

**M3 Complete (2025-11-09):**
- Local reasoning engine (Worker Bee Core)
- CORDIS knowledge base (56 sources)
- Autonomous query handling (p95 < 3s)

**M4 Progress (Gateway Governance):**
- ✅ **Sprint-1 Complete (2025-11-10):** Routing + Auth
  - Gateway API server (FastAPI, port 8082)
  - HMAC-SHA256 authentication (timing-safe)
  - Replay protection (nonce cache, TTL 5min)
  - Client allowlist + API key validation
  - Health aggregation (/health endpoint)
  - 11 pytest tests (100% passing)
  - Static validation suite (deterministic gate)
  - Runtime smoke test (p95 ~1200ms with downstream timeouts)
- ✅ **Sprint-2 Complete (2025-11-11):** Policy + Worker integration
  - TokenBudget (two-phase reserve/confirm/rollback, hourly+daily limits)
  - Policy router (trust enforcement, model allowlist with wildcard support)
  - Redaction engine (field-selective, UTF-8-safe truncation at 64KB)
  - WorkerBee adapter v2.0 (retry/backoff, WorkerBeeError handling)
  - Health v2.0 (2s cache, parallel probes, <250ms p95)
  - trust_policy.json v2.1 migration (backward-compatible)
  - 4/4 unit tests passing (model, budget x2, redaction)
- ✅ **Sprint-3 Complete (2025-11-11):** Observability + Audit (Tag `v1.9.0-wp4-sprint3`)
  - Epoptis v0.1: Non-blocking audit writer with queue (2048 entries)
  - CORDIS trust_log schema + Flask POST endpoint
  - /stats endpoint (Prometheus text + JSON format)
  - Audit client with HTTP backend + JSONL fallback
  - Cold-start guard (SERVICE_NOT_READY protection)
  - 7/7 unit tests passing (audit sink, writer, stats, edges)
  - Smoke test validated (Gateway + Audit live)
- ✅ **Sprint-4 Phase-1 Complete (2025-11-12):** PolicyRef Integration (Tag `v1.10.0-wp4-sprint4-phase1`)
  - Hot-reload core (7/7 tests passing)
  - PolicyRef lifecycle integration (3/3 tests passing)
  - Budget/Router wireup with wildcard support (4/4 tests passing)
  - Explicit model deny enforcement (False beats wildcard)
  - policy/helpers.py with PolicyNotReadyError
  - 14/14 total tests passing across all suites
  - Commit: ce11469
- ✅ **Sprint-4 Phase-2b Complete (2025-11-16):** Import Migration & Lifespan Integration (Tag `v1.11.0-wp4-phase2b`)
  - All gateway modules migrated to fully qualified imports (Gepetto.System.gateway.*)
  - Package structure complete (all __init__.py files in place)
  - Hierarchical ENV discovery (.env → .env.local, repo → Gepetto → gateway levels)
  - Policy v2.2 migration (trust_policy_v2.1_backup.json preserved)
  - Lifespan integrated (watcher start + force_reload + Budget + Redaction + Audit)
  - Fixed lifespan smoke tests (httpx AsyncClient API, test policy schema)
  - 16/16 total tests passing (hot_reload, policyref, budget_router, lifespan_smoke)
  - Server starts cleanly with policy hot-reload enabled
  - .env.example template added (secrets excluded via .gitignore)
  - Commit: [PENDING]

---

## 🗺️ Milestones

| Milestone | Status | WPs |
|-----------|--------|-----|
| M1: Foundation Ready | ✅ | 0–1 |
| M2: Knowledge Base Populated | ✅ | 2 |
| M3: Local Intelligence | ✅ | 3 |
| **M4: Gateway Governance** | **✅ Complete** | **4–6.5** |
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
| **4** | **Gateway Core (4 Sprints)** | **✅** | **Complete (v1.11.0-wp4-phase2b)** |
| 5 | External LLM Adapters | ⏸️ | Claude/ChatGPT mit Retries/Backoff |
| 6 | E³ Cross-Validation | ⏸️ | Multi-Model Loops |
| 6.5 | Trust-Policy Hot-Reload | ✅ | Integrated in WP-4 Phase-2B |
| 7 | Cache & Telemetry | ⏸️ | performance |
| 8 | Acceptance Tests | ⏸️ | validation (WIP: test_integration_sprint2.py in .gitignore) |
| 9 | Runbook & Docs | ⏸️ | ops readiness |

---

## 🛠️ System Status

| Component | Version | Status |
|-----------|---------|--------|
| Gepetto Launcher | v2.5.0 | ✅ |
| Security Gateway | v1.6.0 | ✅ |
| Trust Policy | v2.2 | ✅ (Hot-Reload Enabled) |
| CORDIS v2.1 | 2.1.0 | ✅ (56 sources) |
| CORDIS API | Port 8081 | ✅ |
| Ollama Engine | 28 GB | ✅ (qwen2.5:32b) |
| Worker Bee Core | v1.0.0 | ✅ |
| Builder | v1.1.0 | ✅ (80 components) |
| Gateway API | Port 8082 | ✅ v1.11.0 (Phase-2B Complete) |
| CORDIS trust_log | Schema 2.2 | ✅ Live (Epoptis v0.1) |
| Audit Writer | Epoptis v0.1 | ✅ Queue + JSONL fallback |

---

**Maintainer:** Mirko Kubin  
**M1 Complete:** 2025-11-03  
**M2 Complete:** 2025-11-04  
**M3 Complete:** 2025-11-09  
**WP-4 Sprint-1 Complete:** 2025-11-10 (v1.7.0-wp4-sprint1)  
**WP-4 Sprint-2 Complete:** 2025-11-11 (v1.8.0-wp4-sprint2)  
**WP-4 Sprint-3 Complete:** 2025-11-11 (v1.9.0-wp4-sprint3)  
**WP-4 Sprint-4 Phase-1 Complete:** 2025-11-12 (v1.10.0-wp4-sprint4-phase1, commit ce11469)  
**WP-4 Sprint-4 Phase-2B Complete:** 2025-11-16 (v1.11.0-wp4-phase2b)  
**M4 Complete:** 2025-11-16 (Gateway Governance Ready)  
**Current Focus:** WP-5 External LLM Adapters (Claude/ChatGPT integration)

---
