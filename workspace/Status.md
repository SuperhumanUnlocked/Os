# Workspace Status

**Version:** v1.0  
**Last Updated:** 2025-11-02  
**Phase:** 2B - Gateway→Ollama Integration  
**Current WP:** WP-0 Bootstrap & Configs  
**Progress:** 0/10 Complete

---

## 🎯 Phase 2B: Strategic Context

### The Problem We're Solving
**Primary Problem:** Solve memory loss & token limitations through local knowledge base

Every AI conversation starts from zero. Context is lost. Token limits force shallow thinking.

### Our Solution
Build **CORDIS as permanent project memory** + **autonomous local LLM orchestration** with optional external reinforcement.

**This means:**
- ✅ Project knowledge persists (CORDIS = searchable memory)
- ✅ Local LLM autonomously decides: "Can I answer this?" vs "Need external help?"
- ✅ Gateway enforces governance (trust levels, redaction, rate limits)
- ✅ No more starting from scratch every chat

### Success Looks Like
1. **Local-First Intelligence:** Simple queries answered in <3s without external LLM
2. **Smart Escalation:** Complex queries identified and escalated with context
3. **Persistent Memory:** 200+ Gepetto files indexed, searchable, retrievable
4. **Governed External Access:** All external LLM calls go through policy-enforced Gateway

---

## 🗺️ Milestones & Progress

| Milestone | Goal | WPs | Status |
|-----------|------|-----|--------|
| **M1: Foundation Ready** | Config + DB schema ready | 0-1 | 🔵 NEXT |
| **M2: Knowledge Base Populated** | Gepetto data indexed in CORDIS | 2 | ⏸️ |
| **M3: Local Intelligence Operational** | Worker Bee autonomous | 3 | ⏸️ |
| **M4: Gateway Governance Active** | Policy enforcement live | 4-6.5 | ⏸️ |
| **M5: Production Ready** | All tests pass, docs complete | 7-9 | ⏸️ |

**Next Milestone:** M1 (Foundation) - WP-0 + WP-1

---

## 📊 Work Package Overview

**Based on:** Phase2_Detailed_Spec.md v0.3.2  
**Total:** 10 Work Packages

### Dependency Chain
```
WP-0 → WP-1 → WP-3 → WP-4 → WP-5 → WP-6 → WP-6.5 → WP-7 → WP-8 → WP-9
         ↘ WP-2  ↗
```

### Summary Table
| WP | Name | Status | Key Deliverable |
|---:|------|--------|-----------------|
| 0 | Bootstrap & Configs | 🔵 NEXT | trust_policy.json + secrets |
| 1 | CORDIS Schema & Search | ⏸️ | /search endpoint functional |
| 2 | Ingestion CLI | ⏸️ | Gepetto data → CORDIS |
| 3 | Worker Bee Core | ⏸️ | Autonomous decision engine |
| 4 | Gateway APIs & Policy | ⏸️ | Policy enforcement |
| 5 | Auth (HMAC+Replay) | ⏸️ | Secure external access |
| 6 | Health/Stats/Rate & Wiring | ⏸️ | Observability |
| 6.5 | Trust-Policy Hot-Reload | ⏸️ | Live config updates |
| 7 | Cache & Telemetry | ⏸️ | Performance optimization |
| 8 | Acceptance Tests | ⏸️ | 8/8 tests passing |
| 9 | Runbook & Docs | ⏸️ | Operational readiness |

---

## 📋 Current Work Package: WP-0

### Bootstrap & Configs (Spec §10)

**Why this matters:**  
Foundation for everything. Without validated configs, nothing runs securely.

**Files:**  
- `System/gateway/config/trust_policy.json`
- `System/gateway/config/redaction_patterns.json`
- `System/gateway/config/ingest_rules.json`
- `.env.local` (secrets)

**Definition of Done:**
- [ ] All config JSONs exist and validate (jq check)
- [ ] HMAC secrets generated (non-placeholder values)
- [ ] `external_clients` registry populated
- [ ] Paths normalized to `D:/ai/...`
- [ ] `.env.local` in .gitignore

**Acceptance Criteria:**
- `jq . trust_policy.json` returns valid JSON
- `grep -E 'HMAC_SECRET' .env.local` shows non-default value
- `git check-ignore .env.local` returns success

**Next Actions:**
1. Create `System/gateway/config/` directory
2. Generate HMAC secret: `openssl rand -hex 32`
3. Create trust_policy.json from Spec §10 template
4. Validate all configs with jq

**Blockers:** None

---

## 🗂️ Upcoming Work Packages (Compact)

### WP-1 — CORDIS Schema & Search
**Goal:** CORDIS memory foundation (tables, indexes, /search endpoint)  
**DoD:** Schema per §3, POST /search functional, basic tests pass  
**Details:** → Spec §3, §5.2, §13  
**Status:** ⏸️ Waiting for WP-0

### WP-2 — Ingestion CLI & Snippets
**Goal:** Bridge filesystem → knowledge base (populate CORDIS with Gepetto data)  
**DoD:** CLI with dry-run, include/exclude patterns, provenance tracking  
**Details:** → Spec §11  
**Status:** ⏸️ Waiting for WP-1

### WP-3 — Worker Bee Core
**Goal:** Autonomous decision engine (local vs escalate)  
**DoD:** State machine RETRIEVE→SCORE→DECIDE→RESPOND, p95 <3s  
**Details:** → Spec §2, §12  
**Status:** ⏸️ Waiting for WP-1, WP-2

### WP-4 — Gateway APIs & Policy/Redaction
**Goal:** Governance layer (trust levels, redaction, error handling)  
**DoD:** 4 endpoints, policy checks, redaction default ON, errors standardized  
**Details:** → Spec §4, §5, §6.1  
**Status:** ⏸️ Waiting for WP-3

### WP-5 — Auth: HMAC + Replay + Client Allowlist
**Goal:** Security (signature verification, replay prevention, client validation)  
**DoD:** HMAC verify, timestamp ±60s, nonce one-time, client registry check  
**Details:** → Spec §6.3, §6.5  
**Status:** ⏸️ Waiting for WP-4

### WP-6 — Health / Stats / Rate-Limit & Wiring
**Goal:** Observability + protection (health checks, metrics, rate limiting)  
**DoD:** /health per-component, /stats counters, token-bucket 10 rps, HTTP 503 on degraded  
**Details:** → Spec §5.5–§5.7  
**Status:** ⏸️ Waiting for WP-5

### WP-6.5 — Trust-Policy Hot-Reload
**Goal:** Live config updates (no restart required)  
**DoD:** Watch mtime 5s, atomic swap, invalid→reject+log, success logs delta  
**Details:** → Spec §7.3  
**Status:** ⏸️ Waiting for WP-6

### WP-7 — Cache & Telemetry
**Goal:** Performance optimization (cache hits save time, telemetry shows bottlenecks)  
**DoD:** Cache key sha256(query+snippets), TTL 24h, invalidate on mtime, p50/p95/p99 tracking  
**Details:** → Spec §7.2, §5.6, §6.5  
**Status:** ⏸️ Waiting for WP-6.5

### WP-8 — Acceptance Tests (8 tests)
**Goal:** Proof it works (8/8 green = production-ready)  
**DoD:** 6 core + 2 security tests, all pass, <2 min runtime, ≥80% coverage  
**Details:** → Spec §9  
**Status:** ⏸️ Waiting for WP-7

### WP-9 — Runbook & Docs
**Goal:** Operational readiness (if it breaks at 2am, runbook saves you)  
**DoD:** Runbook (startup/health/hot-reload/failure), troubleshooting ≥5 issues, config ref, Architecture.md update  
**Details:** → Spec §7  
**Status:** ⏸️ Waiting for WP-8

---

## 🏁 Sprint Exit Criteria

Phase 2B is **DONE** when all of these hold:

1. ✅ All WP DoDs complete (0-9)
2. ✅ 8/8 acceptance tests pass (Spec §9)
3. ✅ Local response p95 <3s
4. ✅ Redaction active on external requests (TL ≤4)
5. ✅ HMAC + replay protection enforced
6. ✅ `/health` and `/stats` return correct data
7. ✅ Cache hit measurably reduces latency
8. ✅ Runbook validates on clean environment

**No exceptions. All criteria must pass.**

---

## 🏗️ System Status

| Component | Version | Status | Notes |
|-----------|---------|--------|-------|
| Gepetto Launcher | v2.5.0 | ✅ Production | Core OS |
| Security Gateway | v1.6.0 | ✅ Production | HTTP→Ollama proxy |
| start.ps1 | v1.6.2 | ✅ Production | Launch script |
| start_system.ps1 | v1.2.0 | ✅ Production | System bootstrap |
| **CORDIS** | **Phase 2** | **🔵 BUILDING** | Knowledge base |
| CORDIS API | Port 8081 | ✅ Running | 2 legacy nodes (to be replaced) |
| Ollama | 28GB | ✅ Active | Local LLM (qwen2.5:32b primary) |

**Next:** WP-0 - Generate configs & secrets

---

## 📁 Repository Structure

```
D:\ai\
├── Gepetto\          Production (v2.6.0)
│   ├── System\       Core OS + Gateway
│   │   └── gateway\  Policy enforcement ← Phase 2B builds here
│   └── CORDIS\       Knowledge Acquisition System ← Phase 2B expands this
├── workspace\        Documentation & Coordination
│   ├── Status.md           ← This file (Phase 2B central tracking)
│   ├── Phase2_Detailed_Spec.md  ← Technical specs (v0.3.2)
│   ├── Architecture.md          ← System overview (v2.6.0)
│   ├── LOG.md                   ← Completed work history
│   └── Template_Header_1.3.md   ← YAML standard
├── tools\            DevOps scripts
│   └── ingest_gepetto.py   ← WP-2 deliverable
├── docs\             Foundation documents
├── models\           Ollama (28GB, active)
└── Z_Archiv\         
    └── CORDIS_legacy_2025-11-02\  Phase 1 archived
```

---

## 🔗 Related Files

**Core Documentation:**
- **Phase2_Detailed_Spec.md** (v0.3.2) - Single source of truth for all technical details
- **Architecture.md** (v2.6.0) - System overview, C4 diagrams, component relationships
- **LOG.md** - Completed work history (Phase 1 complete 2025-11-02)

**Foundation Documents:**
- **docs/1.1_Philosophical_Pillars.md** - Why we build this way
- **docs/1.2_Principles.md** - Core design principles
- **docs/3.02_Gepetto_Enforcement_Concept.md** - Governance philosophy
- **docs/3.1_Gepetto_OS.md** - System architecture foundation

**CORDIS:**
- **Gepetto/CORDIS/run_cordis.py** - API service launcher
- **Gepetto/CORDIS/check_bootstrap.py** - Import validation
- **Gepetto/CORDIS/test_database.py** - DB health check

---

**Maintainer:** Mirko Kubin  
**Phase 1 Complete:** 2025-11-02  
**Phase 2B Started:** 2025-11-02  
**Current Milestone:** M1 (Foundation Ready)
