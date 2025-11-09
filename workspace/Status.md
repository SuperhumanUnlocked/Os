# Workspace Status

**v1.4 (2025-11-09)** – Phase 2B · M2 Complete · WP-3 In Progress (Worker Bee Core)

---

## 🎯 Vision (Immutable — Do not modify without Mirko’s approval)

**Gepetto OS** is a decentralized ecosystem of self-learning AI instances.  
Each instance — a **Worker Bee** — maintains its own **local knowledge base (CORDIS)** and **reasoning core (Ollama)** while cooperating with both:

- **Queens** (cloud AIs — ChatGPT, Claude) → broad world knowledge  
- **Other Worker Bees** → peer-to-peer specialization and verification  

Every instance cultivates **self-observation, self-improvement, and dialectical reasoning** between internal (verified) and external (unverified) knowledge.  
Together, they form a **distributed intelligence collective** that learns, reasons, and evolves autonomously.

---

## 🧩 Current Milestone M2 → M3 Transition (Immutable)

**Goal:** Enable Gepetto’s first stage of self-awareness and build routing between local and external intelligences.

**1. Self-Perception Foundation (M1–M2, complete):**
- CORDIS mirrors Gepetto’s own structure (files, functions, docs)  
- Local LLMs (Ollama/Qwen) analyze and describe internal systems  
- 44 Gepetto files indexed and retrievable  

**2. Intelligent Routing (M2→M3, current):**
- Dynamic path selection:  
  Queen ↔ Gateway ↔ Ollama ↔ CORDIS ↔ Files  
- Context enrichment: actor, module, maturity status  
- Local-first mode allows full autonomy without Queens  

**3. Benefits:**  
Persistent context · verified local truth · lower token cost · offline resilience  

---

## ✅ WP-2 COMPLETE (2025-11-04)

### Ingestion Pipeline - 7/7 Modules ✅
1. `file_scanner.py` – pattern matching, SHA1  
2. `header_parser.py` – YAML extraction, V1.3 validation  
3. `snippet_extractor.py` – context-aware extraction  
4. `db_writer.py` – upsert with rename detection  
5. `reporting.py` – console + JSON reports  
6. `ingest_gepetto.py` – CLI orchestrator  
7. Integration – 44 files ingested successfully  

**Stats:**  
Files: 44 · Sources: 44 · DB: 0.17 MB · Time: 1.3 s · Errors: 0  

---

## 🗺️ Milestones

| Milestone | Status | WPs |
|------------|--------|-----|
| M1: Foundation Ready | ✅ | 0–1 |
| **M2: Knowledge Base Populated** | **✅** | **2** |
| M3: Local Intelligence | ⏸️ NEXT | 3 |
| M4: Gateway Governance | ⏸️ | 4–6.5 |
| M5: Production Ready | ⏸️ | 7–9 |

---

## 🚧 Current: WP-3 (Worker Bee Core) - In Progress

**Goal:** Autonomous local reasoning (simple queries <3 s, no external calls)  
**Scope:** intent classification · CORDIS retrieval · Ollama orchestration · confidence scoring · response formatting · escalation stub  
**Done when:** local p95 < 3 s · 5/5 test queries answered locally · escalate only below 0.7 confidence  

**Progress (2025-11-09):**  
✅ Phase 1-3 Complete (Library Implementation):  
- `types.py` - Pydantic models (QueryRequest/Response, Intent, Mode)  
- `adapters/cordis_client.py` - CORDIS HTTP client  
- `adapters/ollama_client.py` - Ollama client with fallback chain  
- `intents.py` - Intent classification (keyword-based)  
- `score.py` - Snippet confidence scoring (0.8*rel + 0.2*fresh)  
- `generate.py` - Prompt builder (rag-lite + strict modes)  
- **Tests:** 23/23 PASSED (test_core_logic.py)  

⏸️ Phase 4 Next:  
- `core.py` - State Machine orchestrator  
- `smoke_test.py` - End-to-end DoD validation (5 queries)  

---

## 📋 Work Package Status

| WP | Name | Status | Info |
|----|------|--------|------|
| 0 | Bootstrap & Configs | ✅ | trust_policy v2.0, secrets |
| 1 | CORDIS Schema & Search | ✅ | FTS5, triggers |
| 2 | Ingestion CLI & Snippets | ✅ | 44 files ingested |
| **3** | **Worker Bee Core** | **🚧 IN PROGRESS** | 6/8 modules done, 23 tests pass |
| 4 | Gateway APIs & Policy | ⏸️ | trust enforcement |
| 5 | Auth (HMAC+Replay) | ⏸️ | security layer |
| 6 | Health/Stats/Rate | ⏸️ | observability |
| 6.5 | Trust-Policy Hot-Reload | ⏸️ | live config updates |
| 7 | Cache & Telemetry | ⏸️ | performance |
| 8 | Acceptance Tests | ⏸️ | final validation |
| 9 | Runbook & Docs | ⏸️ | ops readiness |

---

## 🛠️ System Status

| Component | Version | Status |
|------------|----------|--------|
| Gepetto Launcher | v2.5.0 | ✅ |
| Security Gateway | v1.6.0 | ✅ |
| Trust Policy | v2.0 | ✅ |
| **CORDIS v2.1** | **2.1.0** | **✅ POPULATED (44 sources)** |
| CORDIS API | Port 8081 | ✅ |
| Ollama | 28 GB | ✅ (qwen2.5:32b) |

---

**Maintainer:** Mirko Kubin  
**M1 Complete:** 2025-11-03  
**M2 Complete:** 2025-11-04  
**Current Focus:** WP-3 (Worker Bee Core)