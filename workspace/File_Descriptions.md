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
| venv/Scripts/activate.bat | - | Python venv activation (CMD) | ✅ Exempt |
| venv/Scripts/Activate.ps1 | - | Python venv activation (PS) | ✅ Exempt |
| .gitignore | - | Git exclusions | ✅ Config |
| requirements.lock | - | pip freeze output | ✅ Config |
| runtime.md | - | Python versions, rebuild docs | ✅ Docs |

---

## workspace/ (Coordination)

| File | Purpose |
|------|---------|
| Status.md | Current focus, open tasks |
| LOG.md | Completed projects history |
| Architecture.md | System overview, flows, diagrams |
| File_Descriptions.md | This file - inventory |
| Template_Header.md | File header standard (V1.4) |
| readme.md | Workspace guide |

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

## System/gateway/ (WP-4 Sprint-1: Gateway Routing + Auth)

**Purpose:** Trust-based routing gateway with HMAC authentication, replay protection, and health aggregation

### API Layer

| File | Purpose | Endpoints | Status |
|------|---------|-----------|--------|
| **api/server.py** | FastAPI server with HMAC auth chain | POST /v1/local/query, GET /health, GET / | ✅ Operational |

### Authentication Layer

| File | Purpose | Status |
|------|---------|--------|
| **auth/hmac.py** | Timing-safe HMAC-SHA256 signature verification | ✅ Core |
| **auth/replay.py** | Nonce cache with LRU eviction (TTL 5min, max 5000) | ✅ Core |
| **auth/allowlist.py** | Client-ID allowlist + API key SHA256 validation | ✅ Core |

### Adapters Layer

| File | Purpose | Status |
|------|---------|--------|
| **adapters/workerbee_client.py** | HMAC-signed HTTP client for Worker Bee (stub for Sprint-1) | ✅ Stub |

### Observability Layer

| File | Purpose | Status |
|------|---------|--------|
| **observability/health.py** | Aggregated health check (Gateway/CORDIS/Worker) with logging | ✅ Core |

### Configuration

| File | Purpose | Status |
|------|---------|--------|
| **config/__init__.py** | ENV loader with hard validation (HMAC secret ≥32 chars) | ✅ Core |
| **config/trust_policy.json** | Client allowlist + API key hashes | ✅ Config |

### Testing & Validation

| File | Purpose | Status |
|------|---------|--------|
| **tests/test_auth.py** | 11 pytest tests (HMAC, Replay, Allowlist) | ✅ Test |

### Tools & Documentation

| File | Purpose | Status |
|------|---------|--------|
| **.env.gateway.example** | Configuration template | ✅ Doc |
| **README_Sprint1.md** | Setup guide + troubleshooting | ✅ Doc |

### Validation Suite (Root)

| File | Purpose | Status |
|------|---------|--------|
| **tools/check_sprint1_headers.py** | V1.4 header validator (exit 0/1) | ✅ Tool |
| **tools/validate_sprint1_static.ps1** | 7-step static gate (headers, builder, pytest, ENV) | ✅ Tool |
| **smoke_test.ps1** | Runtime smoke test with p95 measurement | ✅ Tool |

### Performance & Security

- **Auth:** HMAC-SHA256 (timing-safe), nonce cache (prevents replay)
- **Tests:** 11/11 passed (100% pass rate)
- **Latency p95:** ~1200ms (includes 2×500ms downstream timeouts)
- **Gateway overhead:** <50ms (measured without downstream)
- **Builder:** 57 components (0 duplicates)

**Total:** 7 core modules + 1 test file + 3 validation tools  
**Implementation Date:** 2025-11-10  
**Tag:** v1.7.0-wp4-sprint1  
**Location:** D:\ai\Gepetto\System\gateway  
**Next:** Sprint-2 (Policy Router + Worker Adapter complete + Health optimization)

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

**Last Updated:** 2025-11-02 (Added CORDIS Phase 2 - 25 files)  
**For details:** See Architecture.md
