---

# Workspace Status

**v1.5 (2025-11-09)** – Phase 2B · M2 Complete · **WP-3 Complete (Worker Bee Core)**

---

## 🎯 Vision (Immutable — Do not modify without Mirko’s approval)

**Gepetto OS** is a decentralized ecosystem of self-learning AI instances.
Each instance — a **Worker Bee** — maintains its own **local knowledge base (CORDIS)** and **reasoning core (Ollama)** while cooperating with both:

* **Queens** (cloud AIs — ChatGPT, Claude) → broad world knowledge
* **Other Worker Bees** → peer-to-peer specialization and verification

Every instance cultivates **self-observation, self-improvement, and dialectical reasoning** between internal (verified) and external (unverified) knowledge.
Together, they form a **distributed intelligence collective** that learns, reasons, and evolves autonomously.

---

## 🧩 Current Milestone M2 → M3 Transition (Immutable)

**Goal:** Enable Gepetto’s first stage of self-awareness and build routing between local and external intelligences.

**1. Self-Perception Foundation (M1–M2, complete):**
CORDIS mirrors Gepetto’s own structure (files, functions, docs) · Local LLMs (Ollama/Qwen) analyze and describe internal systems · 44 files indexed and retrievable

**2. Intelligent Routing (M2→M3, complete):**
Dynamic path selection Queen ↔ Gateway ↔ Ollama ↔ CORDIS ↔ Files · Context enrichment (actor, module, maturity status) · Local-first autonomy without Queens

**3. Benefits:** Persistent context · verified local truth · lower token cost · offline resilience

---

## ✅ WP-2 COMPLETE (2025-11-04)

### Ingestion Pipeline – 7/7 Modules ✅

44 files ingested successfully · DB 0.17 MB · runtime 1.3 s · errors 0

---

## 🗺️ Milestones

| Milestone                    | Status             | WPs   |
| ---------------------------- | ------------------ | ----- |
| M1: Foundation Ready         | ✅                  | 0–1   |
| M2: Knowledge Base Populated | ✅                  | 2     |
| **M3: Local Intelligence**   | **✅ (2025-11-09)** | **3** |
| M4: Gateway Governance       | ⏸️ NEXT            | 4–6.5 |
| M5: Production Ready         | ⏸️                 | 7–9   |

---

## ✅ WP-3 (Worker Bee Core) – COMPLETE (2025-11-09)

**Goal:** Autonomous local reasoning (simple queries < 3 s, no external calls)
**Scope:** intent classification · CORDIS retrieval · Ollama orchestration · confidence scoring · response formatting · policy-based escalation
**Done when:** local p95 < 3 s · 5/5 test queries answered locally · escalate only below threshold

**Result:** ✅ All modules complete · ✅ CORDIS ingested (56 sources) · ✅ Tests passed (10/10 unit tests)

### Modules (8/8 complete)

* `types.py` – Pydantic models (QueryRequest/Response, Intent, Mode)
* `adapters/cordis_client.py` – CORDIS HTTP client (fail-open)
* `adapters/ollama_client.py` – Ollama client with fallback chain
* `intents.py` – Deterministic intent classification
* `score.py` – Confidence scoring (0.8 × rel + 0.2 × fresh)
* `generate.py` – Prompt builder (rag-lite / strict modes)
* `core.py` – State machine (RECEIVE → RETRIEVE → SCORE → DECIDE → RESPOND)
* `test_core.py` – 8-case decision matrix (✅ all passed)

### Critical Fixes Applied

**Transaction Handling (db_writer.py):**
- SAVEPOINT-aware `_tx()` for nested transactions
- isolation_level guard + exception type preservation
- Error-handling hardening in ingest_gepetto.py
- Tests: 10 unit tests (9 passed, 1 xfail documenting bad practice)

**Schema Fix (schema.sql):**
- FTS5: External → Contentless mode
- Removed `content='sources'` (caused "no such column: T.title" error)
- Triggers unchanged (already doing JOINs to nodes)

**Ingestion Complete:**
- 56 files ingested (44 existing + 8 WorkerBee + 4 configs)
- Validation: sources=56, nodes=56, fts=56, integrity=ok
- Duration: ~1.7s, DB size: +0.8 MB

---

## 🎯 Immediate Next Step

**WP-4: Gateway Governance** → Gateway API (8082) · HMAC Auth · Policy Router · Telemetry

## ⏸️ Next Phase (4 – Gateway Governance)

**Focus:** Gateway API (8082) · HMAC Auth · Policy Router · Telemetry · Adapter upgrade (timeout + req_id) · Time-budget tests

---

## 📋 Work Package Status

| WP    | Name                     | Status         | Info                    |
| ----- | ------------------------ | -------------- | ----------------------- |
| 0     | Bootstrap & Configs      | ✅              | trust_policy v2.0       |
| 1     | CORDIS Schema & Search   | ✅              | FTS5 + triggers         |
| 2     | Ingestion CLI & Snippets | ✅              | 44 files ingested       |
| **3** | **Worker Bee Core**      | **✅ Complete** | **Code + CORDIS finalized** |
| 4     | Gateway APIs & Policy    | ⏸️             | next step               |
| 5     | Auth (HMAC + Replay)     | ⏸️             | security layer          |
| 6     | Health / Stats / Rate    | ⏸️             | observability           |
| 6.5   | Trust-Policy Hot-Reload  | ⏸️             | live config updates     |
| 7     | Cache & Telemetry        | ⏸️             | performance             |
| 8     | Acceptance Tests         | ⏸️             | final validation        |
| 9     | Runbook & Docs           | ⏸️             | ops readiness           |

---

## 🛠️ System Status

| Component           | Version    | Status            |
| ------------------- | ---------- | ----------------- |
| Gepetto Launcher    | v2.5.0     | ✅                 |
| Security Gateway    | v1.6.0     | ✅                 |
| Trust Policy        | v2.0       | ✅                 |
| CORDIS v2.1         | 2.1.0      | ✅ (56 sources)    |
| CORDIS API          | Port 8081  | ✅                 |
| Ollama Engine       | 28 GB      | ✅ (qwen2.5:32b)   |
| **Worker Bee Core** | **v1.0.0** | **✅ Complete**     |

---

**Maintainer:** Mirko Kubin
**M1 Complete:** 2025-11-03
**M2 Complete:** 2025-11-04
**M3 Complete:** 2025-11-09
**Current Focus:** WP-4 (Gateway Governance)

---