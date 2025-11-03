# Workspace Status

**Version:** v1.1 (Compact)  
**Last Updated:** 2025-11-03  
**Phase:** 2B - Gateway→Ollama Integration  
**Current WP:** WP-1 CORDIS Schema & Search  
**Progress:** 1/10 Complete  
**Milestone:** M1 (Foundation Ready) - 1/2 WPs done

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
| **M1: Foundation Ready** | Config + DB schema ready | 0-1 | 🔵 1/2 ACTIVE |
| **M2: Knowledge Base Populated** | Gepetto data indexed in CORDIS | 2 | ⏸️ |
| **M3: Local Intelligence Operational** | Worker Bee autonomous | 3 | ⏸️ |
| **M4: Gateway Governance Active** | Policy enforcement live | 4-6.5 | ⏸️ |
| **M5: Production Ready** | All tests pass, docs complete | 7-9 | ⏸️ |

**Dependency Chain:**
```
WP-0 → WP-1 → WP-3 → WP-4 → WP-5 → WP-6 → WP-6.5 → WP-7 → WP-8 → WP-9
         ↘ WP-2  ↗
```

---

## 📋 Current Work Package: WP-1

### CORDIS Schema & Search (Spec §3, §5.2, §13)

**Why this matters:** Foundation for permanent project memory. Without schema, no knowledge storage.

**Definition of Done:**
- [ ] Schema per §3 implemented (nodes, sources, edges, fts_docs)
- [ ] SQLite PRAGMAs configured (foreign_keys, WAL, synchronous)
- [ ] POST /search endpoint functional
- [ ] FTS5 full-text search working
- [ ] Basic tests pass (query, filter, pagination)

**Next Actions:**
1. Create `CORDIS/schema.sql` from Spec §3.1-3.2
2. Implement `CORDIS/api/search.py` endpoint
3. Write basic search tests
4. Validate against Spec acceptance criteria

**Blockers:** None

**Files to Create/Modify:**
- `Gepetto/CORDIS/schema.sql` (new)
- `Gepetto/CORDIS/api/search.py` (new or update)
- `Gepetto/CORDIS/test_search.py` (new)

---

## 🗂️ Upcoming Work Packages (Compact)

All details in **Phase2_Detailed_Spec.md** - referenced by section below:

| WP | Name | Spec Reference | Status |
|----|------|----------------|--------|
| 2 | Ingestion CLI & Snippets | §11 | ⏸️ Waiting WP-1 |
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
| **CORDIS** | **Phase 2 WP-1** | **🔵 BUILDING** | Schema next |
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
**Current Milestone:** M1 (Foundation Ready) - 50% complete
