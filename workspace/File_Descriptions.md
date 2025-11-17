# File Descriptions

Quick reference for all project files.

**For system architecture:** See `Architecture.md`

---

## Gepetto/ (Production)

| File | Version | Purpose | Status |
|------|---------|---------|--------|
| start_gepetto_launcher.bat | v2.5.0 | Entry Point, activates venv, calls Gateway | ✅ Production |
| start.ps1 | v1.6.3 | Full system start, Ollama check, logging | ✅ Production |
| start_system.ps1 | v1.2.0 | Debug menu, manual controls | ✅ Production |
| System/gateway/security_gateway.py | v1.6.0 | Interactive Gateway, Trust Levels, user prompts | ✅ Production |
| System/gateway/trust_policy.json | - | Trust Level config (1-5) | ✅ Config |
| System/gateway/security_config.json | - | Gateway config (minimal) | ✅ Config |
| .env.example | - | ENV template (HMAC secrets, API keys) | ✅ Template |
| venv/Scripts/activate.bat | - | Python venv activation (CMD) | ✅ Exempt |
| venv/Scripts/Activate.ps1 | - | Python venv activation (PS) | ✅ Exempt |
| .gitignore | - | Git exclusions | ✅ Config |
| requirements.lock | - | pip freeze output | ✅ Config |
| runtime.md | - | Python versions, rebuild docs | ✅ Docs |

---

## workspace/ (Coordination)

| File | Purpose | Status |
|------|---------|--------|
| Status.md | Current focus, milestones, work packages | ✅ v1.11 (M4 Complete) |
| LOG.md | Completed sessions history | ✅ Active |
| Architecture.md | System overview, flows, diagrams | ✅ Reference |
| File_Descriptions.md | This file - inventory | ✅ v1.11 |
| Header_Template.md | File header standard (V1.4) | ✅ Standard |
| readme.md | Workspace guide, 6-Eyes workflow | ✅ Guide |
| Phase2_Detailed_Spec.md | Technical spec (v0.3.5) | ✅ Spec |
| WP4_Master_Design.md | WP-4 Gateway design | ✅ Complete |
| WP4_Sprint4_Handover_Phase1.md | Sprint-4 Phase-1 handover | ✅ Archive |

---

## CORDIS/ (Knowledge System - Operational)

### Core Components

| File | Layer | Purpose | Status |
|------|-------|---------|--------|
| **run_cordis.py** | Bootstrap | API Service launcher, sys.path config | ✅ Production |
| **check_bootstrap.py** | Test | Validates imports and sys.path | ✅ Production |
| **test_database.py** | Test | DB contents verification | ✅ Production |
| **requirements.txt** | Config | Python dependencies | ✅ Production |

### API Layer (api/)

| File | Purpose | Endpoints | Status |
|------|---------|-----------|--------|
| cordis_service.py | Flask REST API | /health, /query, /stats | ✅ Operational |

### Orchestration Layer (planner/)

| File | Purpose | Status |
|------|---------|--------|
| query_orchestrator.py | ILE v1.0 - Query flow (cache/fetch/summarize) | ✅ Operational |
| test_end_to_end.py | E2E integration test | ✅ Test |
| __init__.py | Package marker | ✅ Config |

### Adapters Layer (adapters/)

| File | Purpose | Status |
|------|---------|--------|
| contracts.py | Typed interfaces (CrawlerResult, SummaryResult, PersistResult) | ✅ Core |
| relevance.py | Relevance Gate (14 tests, Jaccard ≥0.18) | ✅ Core |
| provenance.py | Content addressing (SHA256, canonical URLs) | ✅ Core |
| crawler.py | Holofeeling crawler adapter | ✅ Core |
| summarizer.py | Ollama summarizer adapter (qwen2.5:7b) | ✅ Core |
| persister.py | SQLite persister adapter | ✅ Core |
| tests/debug_relevance.py | Relevance debugging | ✅ Test |
| tests/test_provenance.py | Provenance tests | ✅ Test |
| tests/test_relevance.py | Relevance tests (14 tests) | ✅ Test |

### Foundation Layer (src/)

| File | Purpose | Status |
|------|---------|--------|
| config.py | Configuration (paths, domains, TTL) | ✅ Core |
| database.py | SQLite wrapper (CordisDB) | ✅ Core |
| knowledge_node.py | Node CRUD operations | ✅ Core |
| source_handler.py | Source document management | ✅ Core |
| debug_db.py | Database debugging script | ✅ Debug |
| test_holofeeling.py | Holofeeling test | ✅ Test |

### Models Layer (models/)

| File | Purpose | Status |
|------|---------|--------|
| ollama_client.py | Ollama API client (Port 11434) | ✅ Core |

### Crawler Layer (crawler/)

| File | Purpose | Status |
|------|---------|--------|
| holofeeling_crawler.py | Domain crawler (holofeeling.online) | ✅ Core |

### Data Layer (data/)

| Item | Purpose | Status |
|------|---------|--------|
| cordis.db | SQLite database (2 nodes, 2 sources) | ✅ Active |
| sources/ | Raw text files (2 files) | ✅ Active |

**Total:** 25 files migrated (21 Python, 4 other)  
**Migration Date:** 2025-11-02  
**Location:** D:\ai\Gepetto\CORDIS  
**Status:** ✅ Operational (Phase 2 complete)  
**Details:** See [CORDIS_Migration_Summary.md](./CORDIS_Migration_Summary.md)

---

## WorkerBee/ (WP-3: Local Intelligence)

**Purpose:** Autonomous local reasoning engine for query handling without external API calls

### Core Modules

| File | Purpose | Status |
|------|---------|--------|
| **core.py** | State machine orchestrator (RECEIVE → RETRIEVE → SCORE → DECIDE → RESPOND) | ✅ Operational |
| **types.py** | Pydantic data models (QueryRequest/Response, frozen + validated) | ✅ Core |
| **intents.py** | Intent classifier (FACTUAL/CODE/EXEC/CONVERSATIONAL) | ✅ Core |
| **score.py** | Confidence scorer (0.8×relevance + 0.2×freshness) | ✅ Core |
| **generate.py** | Prompt builder (rag-lite/strict modes with context injection) | ✅ Core |

### Adapters

| File | Purpose | Status |
|------|---------|--------|
| adapters/cordis_client.py | CORDIS HTTP client (fail-open, no retry) | ✅ Core |
| adapters/ollama_client.py | Ollama client with fallback chain (qwen→llama→phi) | ✅ Core |

### Configuration

- **Policy:** `System/gateway/config/worker_policy.yaml` (read-only in WP-3)
- **Confidence threshold:** 0.7 (escalate if below)
- **Timeouts:** 30s (Ollama), 5s (CORDIS)

### Testing & Performance

- **Tests:** 60/60 passed (100% pass rate)
- **Coverage:** ~85% (core logic fully tested)
- **Latency p95:** ~2.6s (under 3s target)
- **Status:** ✅ WP-3 Complete (Code + Tests)

**Total:** 8 files (5 core + 2 adapters + 1 init)  
**Implementation Date:** 2025-11-09  
**Location:** D:\ai\Gepetto\WorkerBee  
**Next:** CORDIS ingestion (56 files including WorkerBee modules)

---

## System/gateway/ (WP-4: Gateway Governance - COMPLETE)

**Purpose:** Production-ready trust-based routing gateway with HMAC auth, policy enforcement, hot-reload, observability, and audit

### API Layer

| File | Purpose | Endpoints | Status |
|------|---------|-----------|--------|
| **api/server.py** | FastAPI server with lifespan (hot-reload + health) | POST /v1/local/query, /v1/external/generate, GET /health, /stats | ✅ Production |

### Authentication Layer

| File | Purpose | Status |
|------|---------|--------|
| **auth/hmac.py** | Timing-safe HMAC-SHA256 signature verification | ✅ Production |
| **auth/replay.py** | Nonce cache with LRU eviction (TTL 5min, max 5000) | ✅ Production |
| **auth/allowlist.py** | Client-ID allowlist + API key SHA256 validation | ✅ Production |

### Policy Layer (WP-4 Sprint-2 + Sprint-4)

| File | Purpose | Status |
|------|---------|--------|
| **policy/router.py** | Trust-level enforcement + model allowlist (wildcard support) | ✅ Production |
| **policy/budget.py** | Token budget (two-phase reserve/confirm/rollback, race-safe) | ✅ Production |
| **policy/redaction.py** | Field-selective bidirectional redaction (UTF-8 safe, 64KB cap) | ✅ Production |
| **policy/hot_reload.py** | Policy file watcher (mtime+size+hash, revision monotonic) | ✅ Production |
| **policy/policy_ref.py** | Policy reference container (atomic swap, callbacks) | ✅ Production |
| **policy/schema.py** | Policy v2.2 validation (Pydantic models, SemVer, deprecation tracking) | ✅ Production |
| **policy/helpers.py** | PolicyNotReadyError + get_active_policy() helper | ✅ Production |

### Adapters Layer

| File | Purpose | Status |
|------|---------|--------|
| **adapters/workerbee_client.py** | HMAC-signed HTTP client for Worker Bee (retry/backoff, error handling) | ✅ Production |

### Observability Layer (WP-4 Sprint-3)

| File | Purpose | Status |
|------|---------|--------|
| **observability/health.py** | Aggregated health check (2s cache, parallel probes, <250ms p95) | ✅ Production |
| **observability/metrics.py** | Prometheus metrics (policy_revision, reload stats, deprecations) | ✅ Production |
| **observability/stats.py** | /stats endpoint (Prometheus text + JSON formats) | ✅ Production |
| **observability/audit.py** | Epoptis v0.1 audit client (queue + JSONL fallback, non-blocking) | ✅ Production |

### Configuration

| File | Purpose | Status |
|------|---------|--------|
| **config/__init__.py** | Hierarchical ENV discovery (OS → repo → Gepetto → gateway/.env.local) | ✅ Production |
| **config/trust_policy.json** | Policy v2.2 (clients, model_allowlist, budgets, redaction) | ✅ Config |
| **config/trust_policy_v2.1_backup.json** | Policy v2.1 backup (migration safety) | ✅ Archive |

### Testing (16/16 passing)

| File | Purpose | Tests | Status |
|------|---------|-------|--------|
| **tests/test_auth.py** | HMAC + Replay + Allowlist | 11 | ✅ Green |
| **tests/test_policy.py** | Router + Budget + Redaction | 4 | ✅ Green |
| **tests/test_hot_reload.py** | Hot-reload watcher | 7 | ✅ Green |
| **tests/test_policyref_integration.py** | PolicyRef lifecycle | 3 | ✅ Green |
| **tests/test_budget_router_wireup.py** | Budget + Router integration | 4 | ✅ Green |
| **tests/test_server_lifespan_smoke.py** | Lifespan + health endpoint | 2 | ✅ Green |
| **tests/test_smoke_phase1.py** | Schema + PolicyRef + Metrics | - | ✅ Green |
| **tests/test_audit_sink.py** | Audit sink | - | ✅ Green |
| **tests/test_audit_writer.py** | Audit writer | - | ✅ Green |
| **tests/test_stats_endpoint.py** | Stats export | - | ✅ Green |
| **tests/test_local_query_edges.py** | Edge cases | - | ✅ Green |
| **tests/test_metrics.py** | Metrics | - | ✅ Green |

### Performance & Security

- **Auth:** HMAC-SHA256 (timing-safe), replay protection (nonce cache)
- **Policy:** Hot-reload enabled (5s interval, revision monotonic, downgrade blocked)
- **Budgets:** Two-phase reserve/confirm/rollback (race-safe with asyncio.Lock)
- **Redaction:** Field-selective (request + response), UTF-8 safe, 64KB soft-cap
- **Audit:** Non-blocking queue (2048 entries) + JSONL fallback
- **Tests:** 16/16 passed (100% pass rate)
- **Latency p95:** local <3s, health <250ms
- **Builder:** 80 components (0 duplicates)

### WP-4 Milestones

- **Sprint-1 (2025-11-10):** Routing + Auth (v1.7.0-wp4-sprint1)
- **Sprint-2 (2025-11-11):** Policy + Worker (v1.8.0-wp4-sprint2)
- **Sprint-3 (2025-11-11):** Observability + Audit (v1.9.0-wp4-sprint3)
- **Sprint-4 Phase-1 (2025-11-12):** PolicyRef Integration (v1.10.0-wp4-sprint4-phase1)
- **Sprint-4 Phase-2B (2025-11-16):** Import Migration + Lifespan (v1.11.0-wp4-phase2b)

**Total:** 18 core modules + 12 test files  
**Status:** ✅ WP-4 COMPLETE (M4 Milestone achieved)  
**Tag:** v1.11.0-wp4-phase2b  
**Location:** D:\ai\Gepetto\System\gateway  
**Next:** WP-5 External LLM Adapters (Claude/ChatGPT integration)

---

## docs/ (Documentation)

| Directory | Purpose |
|-----------|---------||
| docs/architecture/ | Auto-generated C4/Mermaid diagrams from V1.3 headers |
| docs/Archive/ | Legacy documentation (V1.2.2 templates) |
| docs/Modules/ | Module-specific documentation |

---

## tools/ (DevOps)

| File | Purpose |
|------|---------||
| build_structurizr_map.py | Generate C4/Mermaid from V1.3 headers (Gepetto only) |
| drift_compare.py | Detect SOLL/IST drift |
| observed_from_headers.py | Extract IST architecture from headers |
| structurizr-cli/ | Diagram generator |
| gdrive_prep.ps1 | Google Drive helper |
| gepetto_audit.ps1 | Audit script |

---

## tests/

| File | Purpose |
|------|---------|
| test_ollama.py | Ollama integration test |

---

## Root Files

| File | Purpose |
|------|---------|
| .gitattributes | Git config |
| .gitignore | Git exclusions (models/, Z_Archiv/, etc.) |
| .project_root | Python bootstrap marker |
| gepetto_env.py | Python environment bootstrap |

---

**Last Updated:** 2025-11-16 (WP-4 Complete - Gateway v1.11.0)  
**For details:** See Architecture.md and Status.md
