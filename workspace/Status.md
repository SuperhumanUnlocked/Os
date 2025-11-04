# Workspace Status

**Version:** v1.2 (Session 4 Complete)  
**Last Updated:** 2025-11-04  
**Phase:** 2B - CORDIS Population  
**Current Milestone:** M2 (Knowledge Base Populated) - ✅ **COMPLETE**  
**Progress:** WP-0, WP-1, WP-2 done. Next: WP-3 (Worker Bee Core)

---

## 🎯 Quick Context

**Problem:** AI forgets everything. Token limits force shallow thinking.  
**Solution:** CORDIS = permanent memory + local LLM orchestration.  
**Status:** Knowledge base populated (44 Gepetto files indexed). Ready for Worker Bee.

---

## ✅ WP-2 COMPLETE (2025-11-04)

### Ingestion Pipeline - 7/7 Modules ✅

**What we built:**
1. ✅ `file_scanner.py` - Pattern matching, normalization, SHA1
2. ✅ `header_parser.py` - YAML extraction, Template 1.3 validation
3. ✅ `snippet_extractor.py` - Context-aware, budget-enforced extraction
4. ✅ `db_writer.py` - Upsert with rename detection, change classification
5. ✅ `reporting.py` - Console + JSON reports, TTY-aware colors
6. ✅ `ingest_gepetto.py` - CLI orchestrator with FK handling
7. ✅ Integration - 44 files ingested successfully

**Key Features:**
- Read-only DB for realistic dry-run (mode=ro)
- Auto-node creation (FK safety via `ensure_node()`)
- Operative files only (excludes: venv, tests, logs, caches)
- Owner validation (docs only, not code)
- Timezone-aware timestamps (UTC)
- Deterministic UUIDs (uuid5 from FilePath)

**Production Stats:**
```
Files Ingested:    44 operative files
Sources Created:   44 (CORDIS.sources table)
Nodes Created:     44 (CORDIS.nodes table)
DB Size:          ~0.17 MB
Time:             ~1.3s
Errors:            0
Exit Code:         0
```

**CLI Usage:**
```powershell
# Dry-run
python -m tools.ingest_gepetto \
  --root D:/ai/Gepetto \
  --rules D:/ai/Gepetto/System/gateway/config/ingest_rules.json \
  --db D:/ai/Gepetto/CORDIS/data/cordis_v2.db

# Apply
python -m tools.ingest_gepetto \
  --root D:/ai/Gepetto \
  --rules D:/ai/Gepetto/System/gateway/config/ingest_rules.json \
  --db D:/ai/Gepetto/CORDIS/data/cordis_v2.db \
  --apply
```

**Technical Decisions (Session 4):**
- **UUID Namespace:** `uuid5(NAMESPACE_DNS, "gepetto.cordis")` for deterministic IDs
- **FK Handling:** `ensure_node()` with immediate commit before `upsert_source()`
- **Transaction Safety:** Separate commits to avoid nested transaction errors
- **Exclude Strategy:** Operative files only (code, docs, configs, scripts, SQL)
- **Owner Warnings:** Only for docs (`docs/`, `workspace/`), not code
- **FilePath Convention:** Temporarily kept short form (`tools/`) - will fix during Sparks migration

**Files Modified (Session 4):**
- `tools/reporting.py` - Created with V1.3 header, datetime.now(UTC) fix
- `tools/ingest_gepetto.py` - Created with FK handling, ensure_node()
- `System/gateway/config/ingest_rules.json` - Updated excludes (logs, tests)
- `schema_v2_1.sql` - Applied (metadata_json column added)
- `workspace/Status.md` - This file

**Known Issues (Non-Blocking):**
- FilePath headers use short form (`tools/`) instead of full (`Gepetto/CORDIS/tools/`)
  - Plan: Bulk-fix during Sparks migration (~1 month)
  - Workaround: Context (System field) disambiguates
- ~30 code files missing Owner in headers
  - Plan: Bulk-fix during Sparks migration
  - Mitigation: Owner warnings suppressed for code (only docs validated)

---

## 🗺️ Milestones

| Milestone | Status | WPs |
|-----------|--------|-----|
| M1: Foundation Ready | ✅ COMPLETE | 0-1 |
| **M2: Knowledge Base Populated** | **✅ COMPLETE** | **2** |
| M3: Local Intelligence | ⏸️ NEXT | 3 |
| M4: Gateway Governance | ⏸️ | 4-6.5 |
| M5: Production Ready | ⏸️ | 7-9 |

---

## 🚀 Next: WP-3 (Worker Bee Core)

**Goal:** Autonomous local LLM decision engine (simple queries <3s, no external calls)

**Scope (from Spec §2, §12):**
1. Query intent classifier (simple vs complex)
2. CORDIS search integration (FTS5)
3. Local LLM orchestration (Ollama qwen2.5:32b)
4. Confidence scoring (should we escalate?)
5. Response formatting
6. Fallback to Gateway for complex queries

**Definition of Done:**
- [ ] Intent classifier: keyword vs semantic patterns
- [ ] CORDIS retrieval: top-k sources via FTS5
- [ ] Ollama integration: streaming responses
- [ ] Confidence threshold: <0.7 → escalate to Gateway
- [ ] Response time: simple queries <3s (p95)
- [ ] Integration test: 5 simple queries answered locally

**Why this matters:** Reduces external LLM costs, improves latency, respects privacy.

**Blockers:** None (WP-1, WP-2 complete)

---

## 📋 Work Package Status

| WP | Name | Status | Notes |
|----|------|--------|-------|
| 0 | Bootstrap & Configs | ✅ DONE | trust_policy v2.0, secrets, configs |
| 1 | CORDIS Schema & Search | ✅ DONE | FTS5, triggers, 6/6 tests pass |
| 2 | Ingestion CLI & Snippets | ✅ DONE | 44 files ingested, 0 errors |
| **3** | **Worker Bee Core** | **⏸️ NEXT** | Local LLM decision engine |
| 4 | Gateway APIs & Policy | ⏸️ | Trust enforcement, redaction |
| 5 | Auth (HMAC+Replay) | ⏸️ | Security layer |
| 6 | Health/Stats/Rate | ⏸️ | Observability |
| 6.5 | Trust-Policy Hot-Reload | ⏸️ | Live config updates |
| 7 | Cache & Telemetry | ⏸️ | Performance optimization |
| 8 | Acceptance Tests | ⏸️ | 8/8 green = ship |
| 9 | Runbook & Docs | ⏸️ | Operational readiness |

---

## 🛠️ System Status

| Component | Version | Status |
|-----------|---------|--------|
| Gepetto Launcher | v2.5.0 | ✅ Production |
| Security Gateway | v1.6.0 | ✅ Production |
| Trust Policy | v2.0 | ✅ Active |
| **CORDIS v2.1** | **2.1.0** | **✅ POPULATED** (44 sources) |
| CORDIS API | Port 8081 | ✅ Running |
| Ollama | 28GB | ✅ Active (qwen2.5:32b) |

---

## 📂 Key Files

**Specs & Docs:**
- `workspace/Phase2_Detailed_Spec.md` (v0.3.4) - Technical details
- `workspace/Architecture.md` (v2.6.0) - System overview
- `docs/1.1_Philosophical_Pillars.md` - Design philosophy
- `docs/1.2_Principles.md` - Core principles

**CORDIS Ingestion:**
- `Gepetto/CORDIS/tools/ingest_gepetto.py` - CLI orchestrator
- `Gepetto/CORDIS/schema_v2_1.sql` - DB schema
- `Gepetto/System/gateway/config/ingest_rules.json` - File patterns

**Database:**
- `Gepetto/CORDIS/data/cordis_v2.db` - Production DB (44 sources)
- `Gepetto/CORDIS/data/cordis_v2.db.backup` - Pre-v2.1 backup

---

## 🎯 Sprint Exit Criteria (Phase 2B)

1. ✅ WP 0-2 complete
2. ⏸️ WP 3-9 complete
3. ⏸️ 8/8 acceptance tests pass
4. ⏸️ Local p95 <3s
5. ⏸️ Redaction active (TL ≤4)
6. ⏸️ HMAC + replay enforced
7. ⏸️ `/health` and `/stats` operational
8. ⏸️ Cache reduces latency
9. ⏸️ Runbook validated

---

**Maintainer:** Mirko Kubin  
**M1 Complete:** 2025-11-03  
**M2 Complete:** 2025-11-04  
**Current Focus:** WP-3 (Worker Bee Core)
