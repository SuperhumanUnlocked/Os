# Project History Log

Chronological record of completed projects and major milestones.

---

## 🔍 **Was bleibt unverändert**

Alle Einträge **bis einschließlich WP-2 (2025-11-07)** bleiben gültig.
Sie dokumentieren korrekt den Abschluss von Bootstrap (WP-0), Schema (WP-1) und Ingestion (WP-2).
Auch der technische Detailgrad ist perfekt für den Audit-Trail – da fassen wir nichts an.

---

## 🧩 **Was ergänzt werden muss**

### 🆕 **1️⃣ 2025-11-09 – WP-3 Complete: Worker Bee Core**

**Warum:** Der gesamte Block mit `core.py`, `intents.py`, `score.py`, `generate.py`, `types.py`, Adaptern und 60 Tests fehlt vollständig.

**Neuer Log-Eintrag (oberhalb der WP-2-Sektion):**

---

## 2025-11-09: WP-3 Complete – Worker Bee Core ✅

**Goal:** Implement local reasoning engine (library, not service) for autonomous query handling.
**Milestone:** M3 (Local Intelligence) ✅ COMPLETE

**Scope:**

* Deterministic intent classification
* CORDIS retrieval via API (port 8081)
* Snippet-based confidence scoring (`0.8*rel + 0.2*fresh`)
* Ollama generation with fallback chain
* Escalation stub for low confidence (< 0.7)
* Library API: `WorkerBeeCore.process(request) → QueryResponse`

**Completed Modules (8 / 8):**

1. ✅ `types.py` – Pydantic data models (QueryRequest/Response, Intent, Mode, Config)
2. ✅ `adapters/cordis_client.py` – HTTP client (fail-open)
3. ✅ `adapters/ollama_client.py` – Fallback chain + health check
4. ✅ `intents.py` – Deterministic intent mapping + top_k selection
5. ✅ `score.py` – Min-max normalization + freshness bonus
6. ✅ `generate.py` – Prompt builder (rag-lite / strict modes)
7. ✅ `core.py` – State machine (RECEIVED→RETRIEVE→SCORE→DECIDE→RESPOND)
8. ✅ Tests – 60 total (59 initial + 1 fix = 100 %) passing

**Performance / DoD Results:**

```
Local reasoning latency (p95):   <3 s
Total tests executed:            60 / 60 passed
Confidence threshold:            0.7
Escalation stubs:                active for trust≥3
Forced-local fallback:           trust<3
```

**Key Technical Decisions:**

* **Pure Library:** No HTTP server in WP-3 (scope limited to local execution)
* **Policy-Driven Thresholds:** Confidence cut-off from `WorkerConfig`, not hardcoded
* **Fail-Open Retrieval:** Empty CORDIS responses return generic answers
* **JSON Structured Logging:** for decision path and telemetry
* **AllModelsUnavailable:** Graceful degradation without exception propagation

**Files Created / Modified:**

```
Gepetto/WorkerBee/
│   ├── core.py
│   ├── types.py
│   ├── intents.py
│   ├── score.py
│   ├── generate.py
│   └── adapters/
│       ├── cordis_client.py
│       └── ollama_client.py
Gepetto/System/gateway/config/worker_policy.yaml
Gepetto/tests/WorkerBee/test_core.py
Gepetto/tests/WorkerBee/test_adapters.py
Gepetto/tests/WorkerBee/test_types_models.py
```

**Testing Summary:**

```
test_types_models.py        23 / 23 ✅
test_adapters.py             6 / 6 ✅
test_core.py                30 / 30 ✅
smoke_test.py                5 / 5 ✅
Total:                      60 / 60 ✅
```

**Known Follow-Up (Planned Phase 4 / 4.5):**

* Adapter signature extension (timeout + request_id)
* Structured telemetry via `structlog`
* Gateway API integration (FastAPI port 8082)
* Live trust-policy reload

**Git Commit:** `v2.6.0 (Phase-2/WP-3)`
**Duration:** ~6 hours (session + review + debug)
**Collaborators:** ChatGPT-5 (design) + Claude Sonnet 4.5 (implementation)
**Next:** WP-4 (Gateway Governance API)

---

### 🆕 **2️⃣ Optional „Doc Alignment Prep“-Eintrag**

Wenn du willst, kannst du direkt darunter noch einen kurzen Meta-Eintrag ergänzen, um den geplanten Dokumentations-Sync (Architecture v2 rebuild) festzuhalten:

---

## 2025-11-10: Documentation Sync Preparation 📝

**Goal:** Align Architecture.md and SystemSpec.md with implemented WP-3 state.
**Planned Actions:**

* Consolidate Design Notes (WP-3 → SystemSpec.md)
* Rebuild Architecture.md (v2.0 Single Source of Truth)
* Validate header versions (V1.4 uniform)
* Synchronize Status.md + LOG.md
  **Outcome:** Pre-approved plan for Phase 4 documentation session.

---

## 🔧 **Was du danach tun solltest**

1. Füge diese beiden Blöcke **oberhalb von WP-2 (2025-11-07)** ein.
2. Aktualisiere oben die Versionszeile des Logs auf **v1.5 (2025-11-09)**.
3. Commit:

   ```powershell
   git add workspace/LOG.md
   git commit -m "doc: add WP-3 completion and doc-sync preparation (v1.5)"
   ```

---
---

## 2025-11-04: WP-2 Complete - Ingestion Pipeline (Session 4)

**Goal:** Build CORDIS ingestion CLI to populate knowledge base

**Milestone:** M2 (Knowledge Base Populated) ✅ COMPLETE

**Completed Modules (7/7):**
1. ✅ `tools/file_scanner.py` - Pattern matching, normalization, SHA1 (dual)
2. ✅ `tools/header_parser.py` - YAML extraction, Template 1.3 validation
3. ✅ `tools/snippet_extractor.py` - Context-aware, budget-enforced extraction
4. ✅ `tools/db_writer.py` - Upsert with rename detection, change classification
5. ✅ `tools/reporting.py` - Console + JSON reports, TTY-aware ANSI colors
6. ✅ `tools/ingest_gepetto.py` - CLI orchestrator with FK handling
7. ✅ **Integration Test** - 44 Gepetto files ingested successfully

**Production Stats:**
```
Files Ingested:    44 operative files
Sources Created:   44 (CORDIS.sources)
Nodes Created:     44 (CORDIS.nodes, auto-created)
DB Size:          ~0.17 MB
Runtime:           1.3s
Errors:            0
Exit Code:         0
```

**Key Technical Decisions:**
- **UUID Strategy:** `uuid5(NAMESPACE_DNS, "gepetto.cordis")` for deterministic node IDs
- **FK Handling:** `ensure_node()` with immediate commit before `upsert_source()` (avoids nested transactions)
- **Read-Only Dry-Run:** SQLite `mode=ro` for realistic simulation without DB writes
- **Operative Files Only:** Excludes venv, tests, logs, caches (ingest_rules.json)
- **Owner Validation:** Only for docs (`docs/`, `workspace/`), not code (reduces noise)
- **Transaction Safety:** Separate commits to avoid "cannot start transaction within transaction" errors

**CLI Usage:**
```powershell
# Dry-run (read-only)
python -m tools.ingest_gepetto \
  --root D:/ai/Gepetto \
  --rules D:/ai/Gepetto/System/gateway/config/ingest_rules.json \
  --db D:/ai/Gepetto/CORDIS/data/cordis_v2.db

# Apply (write to DB)
python -m tools.ingest_gepetto \
  --root D:/ai/Gepetto \
  --rules D:/ai/Gepetto/System/gateway/config/ingest_rules.json \
  --db D:/ai/Gepetto/CORDIS/data/cordis_v2.db \
  --apply
```

**Files Created/Modified:**
- `Gepetto/CORDIS/tools/ingest_gepetto.py` (new, 450+ lines)
- `Gepetto/CORDIS/tools/reporting.py` (new, 200+ lines)
- `Gepetto/CORDIS/tools/__init__.py` (new)
- `Gepetto/CORDIS/schema_v2_1.sql` (new, metadata_json column)
- `Gepetto/CORDIS/data/cordis_v2.db` (populated, 44 sources)
- `Gepetto/System/gateway/config/ingest_rules.json` (updated excludes)
- `workspace/Status.md` (v1.2, M2 complete)

**Known Issues (Non-Blocking):**
- FilePath headers use short form (`tools/`) vs full (`Gepetto/CORDIS/tools/`)
  - Mitigation: System field provides context
  - Plan: Bulk-fix during Sparks migration (~1 month)
- ~30 code files missing Owner in headers
  - Mitigation: Owner warnings suppressed for code
  - Plan: Bulk-fix during Sparks migration

**Debugging Journey:**
- Issue 1: `venv/` files scanned (983 files!) → Fixed: Exclude pattern matching with relative paths
- Issue 2: `sha1_raw` parameter missing → Fixed: Added to `upsert_source()` call
- Issue 3: `metadata_json` column missing → Fixed: Applied schema_v2_1.sql
- Issue 4: FK constraint failed → Fixed: Added `ensure_node()` auto-creation
- Issue 5: Nested transactions → Fixed: `conn.commit()` in `ensure_node()`

**Git Commit:** `877e047` (7 files, +1278/-287 lines, 61 KiB)  
**Session Duration:** ~4 hours (with ChatGPT collaboration)  
**Token Usage:** 116k / 190k (61%)

**Next:** WP-3 (Worker Bee Core) - Local LLM decision engine

---

## 2025-11-03: WP-1 - CORDIS v2 Schema & Search ✅

**Goal:** Build foundation for permanent project memory (Phase 2B Milestone M1)

**Completed:**
- ✅ Schema v2.0 with FTS5 full-text search (unicode61 tokenizer)
- ✅ Hybrid ID strategy: UUID (TEXT) logical IDs + INTEGER sdoc for FTS5
- ✅ 4 tables: nodes, sources, edges, fts_docs
- ✅ Automatic FTS sync via SQLite triggers (INSERT, UPDATE, DELETE)
- ✅ SQLite PRAGMAs: foreign_keys=ON, WAL, synchronous=NORMAL
- ✅ Database layer `src/db_v2.py` with search() method
- ✅ API endpoint `api/search_v2.py` (POST /v2/search)
- ✅ 6/6 tests passing (pytest, 80ms performance)
- ✅ Mock data helper for testing
- ✅ Documentation updated: Phase2_Detailed_Spec.md v0.3.3, Status.md

**Key Technical Decisions:**
- **Hybrid ID Strategy:** UUID (TEXT) for future-proof distributed ingestion + INTEGER sdoc as FTS5 rowid carrier
  - Rationale: FTS5 requires INTEGER rowid for content_rowid; UUIDs prevent ID collisions
  - Implementation: `sources.sdoc` (PK AUTO) + `sources.id` (UNIQUE UUID)
- **FTS5 Triggers:** Automatic index sync prevents forgotten updates during ingestion (WP-2)
- **BM25 Ranking:** Simple BM25-only for WP-1 (freshness tie-break deferred to WP-7)
- **Unicode Tokenizer:** unicode61 remove_diacritics 2 enables "Gepettó" → "Gepetto" matching

**Performance:**
- Target: < 300ms (Spec §8)
- Actual: ~80ms for 3-node test DB
- Status: 🚀 Well below target (4x faster)

**Files Created:**
```
D:/ai/Gepetto/CORDIS/
├── schema.sql                           v2.0 schema with triggers
├── src/
│   ├── db_v2.py                         Database layer (BM25 search)
│   └── __init__.py                      Package marker
├── api/
│   ├── search_v2.py                     POST /v2/search endpoint
│   └── __init__.py                      Package marker
└── tests/
    ├── test_search_v2.py                6 tests (all passing)
    ├── util_insert_mock.py              Mock data helper
    └── __init__.py                      Package marker
```

**TODOs for Future WPs:**
- WP-7: Freshness tie-break in ranking (ORDER BY score DESC, mtime_utc DESC)
- WP-9: Fix import path strategy (install as package vs PYTHONPATH workaround)

**Bug Fixed During Implementation:**
- Initial SQL query used invalid FTS5 column reference (`f.excerpt`)
- Fix: Changed to `s.excerpt` from sources table + `bm25(fts_docs)` function
- Result: All tests passing on first pytest run post-fix

**Database:**
- New: `D:/ai/Gepetto/CORDIS/data/cordis_v2.db` (empty, ready for WP-2 ingestion)
- Backup: `cordis.legacy.backup-20251103.db` (old Phase 1 DB preserved)

**Documentation Updates:**
- Phase2_Detailed_Spec.md: v0.3.2 → v0.3.3 (Hybrid ID strategy + Token budget clarification)
- Status.md: WP-1 marked complete, M1 milestone 100% done
- Architecture.md: No changes needed (conceptual level unchanged)

**Test Results:**
```
test_schema_init                    PASSED [ 16%]
test_empty_db_returns_no_hits       PASSED [ 33%]
test_basic_search_with_mock_data    PASSED [ 50%]
test_filters_reduce_results         PASSED [ 66%]
test_unicode_diacritics             PASSED [ 83%]
test_perf_smoke                     PASSED [100%]

6 passed in 0.08s
```

**Milestone:** M1 (Foundation Ready) - ✅ COMPLETE  
**Next:** WP-2 (Ingestion CLI & Snippets)  
**Duration:** ~4 hours (design, implementation, testing, documentation)

**Collaborators:** Claude Sonnet 4.5 (implementation), ChatGPT-4 (code review)

---

## 2025-11-03: WP-0 - Bootstrap & Configs ✅

**Goal:** Prepare configuration foundation for Phase 2B

**Completed:**
- ✅ Unified `trust_policy.json` v2.0 (Actions + LLM governance in one file)
- ✅ HMAC secrets generated (crypto-secure, 32 bytes each)
- ✅ External clients registry (Claude + ChatGPT, Trust Level 3)
- ✅ `redaction_patterns.json` configured
- ✅ `ingest_rules.json` with file patterns
- ✅ `.env.local` created with secrets
- ✅ `.gitignore` updated (secrets protected)
- ✅ All JSONs validated

**Key Decisions:**
- **Single Source of Truth:** One trust_policy.json instead of separate files (Actions + LLM unified)
- **Timeout-based Limits:** Replaced token budgets with timeouts for local LLMs (no token costs)
- **Template Strategy:** Secrets in .env.local, not in config files (Zero-Knowledge Principle)
- **Legacy Preserved:** Old trust_policy.json → action_policy.legacy.json

**Files Created:**
```
D:/ai/Gepetto/
├── .env.local                           Secrets (not in git)
├── System/gateway/
│   ├── action_policy.legacy.json        Backup
│   └── config/
│       ├── trust_policy.json            Unified v2.0
│       ├── redaction_patterns.json
│       └── ingest_rules.json
```

**Duration:** ~2 hours  
**Collaborators:** Claude Sonnet 4.5 + ChatGPT-4

---

## 2025-11-02: Post-Migration Cleanup Complete ✅

**Goal:** Finalize CORDIS Phase 2 integration and documentation

**Completed:**
- ✅ File_Descriptions.md updated with 25 CORDIS files
- ✅ Legacy D:\ai\CORDIS archived to Z_Archiv/CORDIS_legacy_2025-11-02/
- ✅ Migration scripts archived (0*.ps1)
- ✅ Status.md updated (Phase 1 complete, Phase 2 defined)
- ✅ LOG.md updated (this entry)

**Result:**
- Clean repository structure
- CORDIS fully integrated in Gepetto/
- Documentation complete and synchronized
- Ready for Phase 2 (Gateway→Ollama Integration)

**Phase 1 Total Duration:** ~2 days (Analysis → Migration → Cleanup)

---

## 2025-11-02: CORDIS Phase 2 Migration Complete ✅

**Goal:** Migrate CORDIS Phase 2 from Lab to Production with V1.3 headers

**Completed:**
- ✅ Migrated 25 core files from `D:\ai\CORDIS` to `D:\ai\Gepetto\CORDIS`
  - 21 Python files (adapters, api, planner, src, models, crawler)
  - 4 config/test files (requirements.txt, bootstrap scripts)
- ✅ Database migrated: 2 legacy nodes (Gematrie, Kabbalah) + 2 sources
- ✅ V1.3 YAML headers injected in all 20 Python files
- ✅ Path rewrites: `D:\ai\CORDIS` → `D:\ai\Gepetto\CORDIS`
- ✅ Bootstrap runner implemented (`run_cordis.py`) for sys.path management
- ✅ Flask API Service operational on Port 8081
  - Endpoints: /health, /query, /stats, /static
- ✅ All tests passed:
  - ✅ Health Check: 200 OK
  - ✅ Cache Hit (Gematrie): from="cache"
  - ✅ Cache Miss (random): from="miss", clean response
  - ✅ Bad Input: Proper 4xx error handling
  - ✅ Syntax validation: 21/21 files compile

**Migration Strategy:**
- Option C (Hybrid, but strict): Staging with verification at each step
- 8 PowerShell scripts (00-08) for controlled migration
- Bootstrap runner (ChatGPT's Option B) to handle import conflicts

**Documentation Updated:**
- ✅ Architecture.md: v2.5.0 → v2.6.0 (added CORDIS Knowledge Systems section)
- ✅ Status.md: Phase 1 marked complete
- ✅ File_Descriptions.md: 25 CORDIS files documented
- ✅ CORDIS_Migration_Summary.md: Complete migration report created
- ✅ Structurizr map generated: 4 components, 5 relationships

**Excluded from Migration:**
- docs/ (8 files) - separate review planned
- CORDIS_ILE_v2.1_Challenges/ (11 files) - Phase 3+
- logs/, __pycache__, backups, temp files

**Technical Details:**
- Bootstrap: Centralized sys.path injection in `run_cordis.py`
- Dependencies: flask, flask-cors, requests, beautifulsoup4, httpx
- Import Strategy: Legacy flat imports preserved (migration to packages deferred)

**Result:**
- ✅ CORDIS operational in Gepetto/CORDIS
- ✅ API Service running (Port 8081)
- ✅ Database active (2 nodes)
- ✅ All integration tests passed
- ✅ Legacy backup preserved in D:\ai\CORDIS

**Files Modified:**
- Architecture.md (v2.6.0)
- Status.md
- File_Descriptions.md
- CORDIS_Migration_Summary.md (new)

**Migration Scripts:** `D:\ai\0*.ps1` (can be archived)

**Full Report:** See [CORDIS_Migration_Summary.md](./CORDIS_Migration_Summary.md)

---

### Documentation Foundation & Analysis (2025-11-02)
- Foundation documents complete (Principles v3.0, Pillars, Enforcement)
- CORDIS documentation reviewed (ILE archived for Phase 3+)
- Legacy CORDIS assessed (D:/ai/CORDIS/)
- Phase 1 scope defined: internal docs only, no external validation


## 2025-10-31: Project Janitor - Cleanup Complete

**Goal:** Clean up D:\ai structure, separate Lab from Production

**Completed:**
- ✅ Obsolete files archived (Z_Archiv/pre-v2.5.0_2025-10-31/)
- ✅ Deleted: policies/, logs/, _ops/ (15+ items)
- ✅ Eliminated duplicates (security_gateway.py, trust_policy.json)
- ✅ Root reduced to 4 essential files
- ✅ Lab/Production clearly separated

**Result:**
- Clean D:\ai structure
- Gepetto/ = Production (v2.5.0)
- Lab folders organized (CORDIS, docs, tools, models, tests)
- Documentation complete

**Commits:** 56582f3, 634bca7

**Full Report:** See `JANITOR_COMPLETION.md` (archived)

---

## 2025-10-31: Launcher Bug Fixes (v2.4.1 → v2.5.0)

**Issue:** CMD parser crash ("." syntax error)

**Fixed:**
- ✅ Removed problematic for-loop with goto
- ✅ Moved dependencies to :__deps subroutine
- ✅ Restored Interactive Gateway (removed background mode)
- ✅ Simplified launcher flow

**Files:**
- start_gepetto_launcher.bat: v2.4.1 → v2.5.0
- start_system.ps1: v1.1.2 → v1.2.0

**Commit:** c889160

---

## 2025-10-30: Documentation Consolidation

**Completed:**
- ✅ workspace/Status.md updated
- ✅ workspace/File_Descriptions.md created
- ✅ Template_Header.md V1.2.2 finalized
- ✅ All startup scripts documented

**Commit:** 75759a9

---

## 2025-10-19: Phase 1 Restructure

**Branch:** cordis_restructure_phase1

**Completed:**
- ✅ Safety snapshot (tag: pre_consolidation_2025-10-19)
- ✅ Archive old structure (Z_Archiv/docs_backup/)
- ✅ New documentation standards defined
- ✅ Gepetto/ structure established

**Tag:** pre_consolidation_2025-10-19  
**Commit:** b818d4d

---

## 2025-11-07: WP-2 Completed (Ingestion CLI + Banner Fix)

**Completed:**
- ✅ Ingestion CLI modules (7/7): file_scanner, header_parser, snippet_extractor, db_writer, reporting, ingest_gepetto, integration tests
- ✅ Bug fix: CLI banner now correctly shows "APPLY MODE" vs "DRY-RUN"
- ✅ UTF-8 output handling for Windows (emojis + box-drawing chars)
- ✅ DB populated: 44 nodes, 46 sources, 45 FTS entries, 0 errors
- ✅ Documentation updated: Phase2_Detailed_Spec.md v0.3.5, Header standard unified to V1.4

**Stats:**
- Duration: ~1.3s
- DB size: ~0.17 MB
- Files ingested: 44 (Gepetto workspace)

**Tag:** (pending)  
**Spec Version:** v0.3.5

---

**Note:** This log contains completed projects only. For current work, see Status.md
