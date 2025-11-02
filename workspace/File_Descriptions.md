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
| Template_Header_1.3.md | File header standard (V1.3) |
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
