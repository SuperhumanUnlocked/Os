# Workspace Status

**Version:** v1.1 (Compact)  
**Last Updated:** 2025-11-03  
**Phase:** 2B - Gateway→Ollama Integration  
**Current WP:** WP-2 Ingestion CLI & Snippets  
**Progress:** 3/10 Complete (WP-2: 4/7 modules + schema done, ~67%)  
**Milestone:** M1 (Foundation Ready) - 2/2 WPs done ✅

---

## 🎯 The Mission (TL;DR)

**Problem:** AI conversations start from zero. Context lost. Token limits force shallow thinking.

**Solution:** Build CORDIS as permanent project memory + autonomous local LLM orchestration with optional external reinforcement.

**Success Metrics:**
- ✅ Local-First Intelligence: Simple queries <3s without external LLM
- ✅ Smart Escalation: Complex queries identified and escalated with context
- ✅ Persistent Memory: 200+ Gepetto files indexed, searchable, retrievable
- ✅ Governed External Access: All external LLM calls through policy-enforced Gateway

---

## 🗺️ Milestones & Progress

| Milestone | Goal | WPs | Status |
|-----------|------|-----|--------|
| **M1: Foundation Ready** | Config + DB schema ready | 0-1 | ✅ COMPLETE |
| **M2: Knowledge Base Populated** | Gepetto data indexed in CORDIS | 2 | 🔵 IN PROGRESS (67%) |
| **M3: Local Intelligence Operational** | Worker Bee autonomous | 3 | ⏸️ |
| **M4: Gateway Governance Active** | Policy enforcement live | 4-6.5 | ⏸️ |
| **M5: Production Ready** | All tests pass, docs complete | 7-9 | ⏸️ |

**Dependency Chain:**
```
WP-0 → WP-1 → WP-3 → WP-4 → WP-5 → WP-6 → WP-6.5 → WP-7 → WP-8 → WP-9
         ↘ WP-2  ↗
```

---

## 📋 Current Work Package: WP-2 (IN PROGRESS)

### Ingestion CLI & Snippets (Spec §11)

**Progress:** 5/7 modules + CORDIS v2.1 schema complete (~71%)  
**Why this matters:** Populates CORDIS with Gepetto project knowledge. Empty database = no answers.  
**Session 3 Milestone:** DB Layer production-ready & fully tested ✅

**Definition of Done:**
- [x] File scanner with include/exclude + normalization
- [x] YAML header extraction + validation
- [x] Snippet extraction (context-aware)
- [x] **CORDIS Schema v2.1 migration** (production constraints)
- [x] Database writer (upsert + change detection)
- [ ] Reporting (dry-run + JSON output)
- [ ] CLI orchestrator
- [ ] Integration test (workspace/ ingestion)

**Completed Modules (2025-11-03):**

1. ✅ **`tools/file_scanner.py`**
   - Include/Exclude pattern matching with fnmatch
   - Directory pruning before traversal (efficient)
   - Text normalization (UTF-8, BOM removal, CRLF→LF)
   - Dual SHA1 (normalized + raw for change detection)
   - Binary detection (null bytes + control char ratio)
   - Tests: Passed manual smoke test on workspace/

2. ✅ **`tools/header_parser.py`**
   - YAML extraction (standard + batch wrapper)
   - Template_Header_1.3.md validation
   - Required fields check (15 fields)
   - DocID: lowercase hex 32-64 chars (strict)
   - Component: PascalCase pattern validation
   - Summary: ≤320 chars after normalization
   - C4_Level: conditional required for Code/Config/Diagram/ADR/Spec/Test
   - Tests: Architecture.md + Phase2_Detailed_Spec.md validated

3. ✅ **`tools/snippet_extractor.py`** (+ ChatGPT patches)
   - Context-aware extraction with priority scoring
   - Markdown: H1-H3 headings + first 1-3 sentences of body
   - Code blocks: fenced (with language tags) + indented (4-space/tab)
   - Comments: up to 2 lines before AND after code blocks
   - Markers: TODO/FIXME/NOTE/WARNING/IMPORTANT detection
   - Lists: collapsed contiguous blocks under headings
   - Budget enforcement: per_snippet_max=350, total_budget=1000
   - Word-boundary truncation with ellipsis
   - De-duplication of identical snippets
   - **NEW:** Heading body sanitization (strip emphasis, collapse spaces)
   - **NEW:** Diversity guard (max 2 snippets per heading level)
   - Tests: Phase2_Detailed_Spec.md extracted 4 snippets (674 chars)

4. ✅ **CORDIS Schema v2.1** (migrated 2025-11-03)
   - **NEW:** `UNIQUE(node_id, file_path)` - Primary identity constraint
   - **NEW:** `INDEX(node_id, sha1)` - Rename detection performance
   - **NEW:** `metadata_json TEXT` - Full audit trail column
   - **NEW:** Node title/summary FTS trigger (auto-sync on metadata changes)
   - PRAGMAs: foreign_keys=ON, WAL mode, synchronous=NORMAL
   - FTS5: content_rowid='sdoc' linkage verified
   - Migration: Fresh start (WP-1 data non-critical)
   - Backup: cordis_v2.0_backup_20251103_151152.db
   - Validation: ✅ All checks passed (version 3, constraints present)

5. ✅ **`tools/db_writer.py`** (production-ready, 2025-11-03)
   - **Dual-key upsert strategy:**
     - Primary: `(node_id, file_path)` lookup
     - Secondary: `(node_id, sha1)` for rename detection
   - **Decision tree:** created | updated_full | updated_meta | skipped
   - **Transaction safety:** BEGIN IMMEDIATE per upsert
   - **Metadata guard:** 32 KB size limit with validation
   - **Type safety:** Literal["created", ...] type hints
   - **UUID generation:** Standard uuid.uuid4() (not timestamp)
   - **NULL-safe:** metadata_json comparison with `or "{}"`
   - **sha1_raw handling:** Stored in metadata_json by caller
   - **Keyword-only API:** Prevents positional argument errors
   - Tests: ✅ **ALL PASSED** (created → skipped → updated_full → rename_detect)
   - **FTS5 Triggers:** ✅ Contentless design, INSERT/UPDATE/DELETE verified

**Next Actions (Session 4 - New Chat):**

1. **Implement `tools/reporting.py`:**
   - Dry-run report generation
   - Top 10 by action (would_create, would_update, would_skip)
   - Violations summary
   - Unresolved calls + truncated files tracking

2. **Implement `tools/ingest_gepetto.py`:**
   - CLI orchestrator with argparse
   - Flags: --root, --rules, --dry-run, --apply, --json-out, --fail-on-invalid, --limit, --verbose
   - Exit codes: 0=success, 1=error, 2=invalid_headers (with --fail-on-invalid)

3. **Integration test:**
   - Ingest workspace/ directory (8 .md files)
   - Verify CORDIS population
   - Verify FTS5 search works

**Blockers:** None

**Files Modified This Session (Session 3):**
- `tools/snippet_extractor.py` - Added V1.3 header, numeral stripping patch
- `tools/db_writer.py` - Created with production-ready implementation
- `schema.sql` (applied) - FTS5 contentless triggers (fixed "T.title" error)
- `workspace/Status.md` - Updated progress to 71% (5/7 modules)

**Technical Decisions (Session 3):**
- FTS5 contentless design: Triggers fetch title/summary via JOIN to nodes table
- `sha1_raw` stored in metadata_json (not as separate column)
- Keyword-only API for upsert_source (prevents positional errors)
- Heading numeral stripping: "1 Purpose" → "Purpose" in snippets
- Transaction safety: BEGIN IMMEDIATE prevents write races

---

## 🗂️ Upcoming Work Packages (Compact)

All details in **Phase2_Detailed_Spec.md** - referenced by section below:

| WP | Name | Spec Reference | Status |
|----|------|----------------|--------|
| 2 | Ingestion CLI & Snippets | §11 | 🔵 NEXT |
| 3 | Worker Bee Core | §2, §12 | ⏸️ Waiting WP-1, WP-2 |
| 4 | Gateway APIs & Policy | §4, §5, §6.1 | ⏸️ Waiting WP-3 |
| 5 | Auth (HMAC+Replay) | §6.3, §6.5 | ⏸️ Waiting WP-4 |
| 6 | Health/Stats/Rate & Wiring | §5.5–§5.7 | ⏸️ Waiting WP-5 |
| 6.5 | Trust-Policy Hot-Reload | §7.3 | ⏸️ Waiting WP-6 |
| 7 | Cache & Telemetry | §7.2, §5.6, §6.5 | ⏸️ Waiting WP-6.5 |
| 8 | Acceptance Tests (8 tests) | §9 | ⏸️ Waiting WP-7 |
| 9 | Runbook & Docs | §7 | ⏸️ Waiting WP-8 |

**Quick Reference:**
- **WP-2:** Bridge filesystem → CORDIS (populate knowledge base)
- **WP-3:** Autonomous decision engine (local vs escalate)
- **WP-4:** Governance layer (trust, redaction, error handling)
- **WP-5:** Security (HMAC, replay protection, client allowlist)
- **WP-6:** Observability + rate limiting
- **WP-6.5:** Live config updates (no restart)
- **WP-7:** Performance optimization (cache + metrics)
- **WP-8:** Proof it works (8/8 green = production-ready)
- **WP-9:** Operational readiness (runbook, troubleshooting)

---

## ✅ Recently Completed

### 2025-11-03: WP-1 - CORDIS Schema & Search ✅

**Delivered:**
- ✅ Schema v2.0 with FTS5 full-text search (unicode61 tokenizer)
- ✅ Hybrid ID strategy: UUID (TEXT) logical IDs + INTEGER sdoc for FTS5
- ✅ 4 tables: nodes, sources, edges, fts_docs
- ✅ Automatic FTS sync via SQLite triggers (INSERT, UPDATE, DELETE)
- ✅ SQLite PRAGMAs: foreign_keys=ON, WAL, synchronous=NORMAL
- ✅ Database layer `src/db_v2.py` with search() method
- ✅ API endpoint `api/search_v2.py` (POST /v2/search)
- ✅ 6/6 tests passing (pytest, 80ms performance)
- ✅ Mock data helper for testing

**Key Decisions:**
- **UUID vs INTEGER:** Chose UUID (TEXT) for future-proof distributed ingestion
- **FTS5 rowid:** Hybrid approach with INTEGER sdoc as AUTOINCREMENT carrier
- **Triggers:** Automatic FTS index sync prevents forgotten updates in WP-2
- **BM25 Ranking:** Simple BM25-only for WP-1 (freshness tie-break deferred to WP-7)
- **Unicode Tokenizer:** unicode61 remove_diacritics 2 for "Gepettó" → "Gepetto" matching

**Technical Details:**
- Schema: D:/ai/Gepetto/CORDIS/schema.sql
- Database: D:/ai/Gepetto/CORDIS/data/cordis_v2.db
- Legacy backup: cordis.legacy.backup-20251103.db
- Test coverage: Empty DB, basic search, filters, unicode, performance

**TODOs for later WPs:**
- WP-7: Freshness tie-break in ranking (ORDER BY score DESC, mtime_utc DESC)
- WP-9: Fix import path strategy (install as package vs PYTHONPATH)

**Performance:**
- Target: < 300ms (Spec §8)
- Actual: ~80ms for 3-node test DB
- Status: 🚀 Well below target

**Files Created:**
```
D:/ai/Gepetto/CORDIS/
├── schema.sql                           ← v2.0 schema
├── src/
│   ├── db_v2.py                         ← Database layer
│   └── __init__.py
├── api/
│   ├── search_v2.py                     ← POST /v2/search
│   └── __init__.py
└── tests/
    ├── test_search_v2.py                ← 6 tests (all passing)
    ├── util_insert_mock.py              ← Mock data helper
    └── __init__.py
```

---

### 2025-11-03: WP-0 - Bootstrap & Configs ✅

**Delivered:**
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
- **No Token Limits for Local:** Timeout/Rate limits instead of artificial token budgets
- **Template Strategy:** Secrets in .env.local, not in config files
- **Legacy Preserved:** Old trust_policy.json → action_policy.legacy.json

**Files Created:**
```
D:/ai/Gepetto/
├── .env.local                           ← Secrets (not in git)
├── System/gateway/
│   ├── action_policy.legacy.json        ← Backup
│   └── config/
│       ├── trust_policy.json            ← Unified v2.0
│       ├── redaction_patterns.json
│       └── ingest_rules.json
```

---

## 🏁 Sprint Exit Criteria (Phase 2B Done When...)

All criteria must pass - no exceptions:

1. ✅ All WP DoDs complete (0-9)
2. ✅ 8/8 acceptance tests pass (Spec §9)
3. ✅ Local response p95 <3s
4. ✅ Redaction active on external requests (TL ≤4)
5. ✅ HMAC + replay protection enforced
6. ✅ `/health` and `/stats` return correct data
7. ✅ Cache hit measurably reduces latency
8. ✅ Runbook validates on clean environment

---

## 🏗️ System Status

| Component | Version | Status | Notes |
|-----------|---------|--------|-------|
| Gepetto Launcher | v2.5.0 | ✅ Production | Core OS |
| Security Gateway | v1.6.0 | ✅ Production | HTTP→Ollama proxy |
| **Trust Policy** | **v2.0** | **✅ NEW** | Unified Actions+LLM |
| **CORDIS v2** | **2.0.0** | **✅ READY** | Schema + Search operational |
| CORDIS API | Port 8081 | ✅ Running | Legacy (to be replaced) |
| Ollama | 28GB | ✅ Active | qwen2.5:32b primary |

---

## 🔗 Related Files

**Core Documentation:**
- **Phase2_Detailed_Spec.md** (v0.3.2) - Single source of truth for technical details
- **Architecture.md** (v2.6.0) - System overview, C4 diagrams
- **LOG.md** - Completed work history

**Foundation Documents:**
- **docs/1.1_Philosophical_Pillars.md** - Why we build this way
- **docs/1.2_Principles.md** - Core design principles

---

**Maintainer:** Mirko Kubin  
**Phase 1 Complete:** 2025-11-02  
**Phase 2B Started:** 2025-11-02  
**WP-0 Complete:** 2025-11-03  
**WP-1 Complete:** 2025-11-03  
**Current Milestone:** M1 (Foundation Ready) - ✅ COMPLETE
