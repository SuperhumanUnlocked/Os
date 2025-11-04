---
Header_Standard: "V1.3"
Title: "Phase 2B — Worker Bee + Bidirectional Gateway (Spec)"
DocType: "Spec"
System: "Gepetto"
Component: "Gepetto.Phase2.WorkerBee"
FilePath: "workspace/Phase2_Detailed_Spec.md"
Layer: "Orchestration"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Active"
Summary: "Production-ready spec for Phase 2B: Worker Bee, Gateway, CORDIS integration, policies, acceptance tests."
DocID: "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
Visibility: "Visible"
Calls: []
DependsOn: []
---

# Phase 2B — Worker Bee + Bidirectional Gateway (v0.3.5)

**Purpose:** Single production-ready spec merging Claude v0.2 detail and ChatGPT v0.2.1 resilience.  
**Goal:** Compact, full coverage, essential facts only.

**Update Note (v0.3.5):** Post-WP-2 Session 4 - Ingestion pipeline complete (44 files, 0 errors). Key decisions: `sha1_raw` in `metadata_json`, `ensure_node()` FK handling, `isolation_level=None` for read-only dry-run.

---

## 1 Purpose & Roles

* **Gateway (warden + router):** trust-levels, model allowlist, token caps, timeouts, redaction, rate limits, observability. Never thinks.
* **Worker Bee (local thinker):** queries CORDIS, scores snippets, assesses complexity, answers locally, **proposes** escalation (Gateway decides).
* **CORDIS (memory):** SQLite + FTS5 store of project snippets with sha1 + mtime_utc for freshness tracking.
* **External LLMs (reinforcement):** Claude / ChatGPT via Gateway only.

**Offline-first design:** Bee + CORDIS operate 100% local; Gateway handles networked escalations.

---

## 2 State Machine (Worker Bee)

```
RECEIVED → RETRIEVE → SCORE → DECIDE → {LOCAL | ESCALATE} → RESPOND
```

**Decision Logic:**
```python
if complexity <= 7 and enough_context:
    proposal = "LOCAL"
elif trust_level >= 3 and policy.escalation_allowed:
    proposal = "ESCALATE"  # Gateway decides approval
else:
    proposal = "LOCAL"     # fail-open
```

**Telemetry:** request_id, step_latencies_ms, token_usage, sources_fingerprint.

---

## 3 Data Model (core)

### 3.1 Tables

| Table | Key Fields | Purpose |
|-------|-----------|---------|
| **nodes** | id (UUID TEXT), kind, system, component, title, summary?, tags_json?, version?, status, created_at, updated_at | Logical anchor / meta-component |
| **sources** | sdoc (INTEGER PK AUTO), id (UUID TEXT UNIQUE), node_id, file_path, line_start?, line_end?, sha1, **mtime_utc**, excerpt?, full_text?, metadata_json, updated_at | Provenance + **freshness tracking** + **FTS5 rowid carrier** |
| **edges** | id (UUID TEXT), src_node_id, dst_node_id, rel_type, weight? | Relationships (depends_on, implements, tests, documents) |
| **fts_docs** | VIRTUAL TABLE - title, summary, excerpt | Full-text search index (FTS5, contentless) |

**Hybrid ID Strategy (sources table):**
- `sdoc`: INTEGER PRIMARY KEY AUTOINCREMENT - FTS5 rowid carrier (required by SQLite FTS5)
- `id`: TEXT (UUID) UNIQUE - Logical ID for queries, future-proof for distributed ingestion
- **Rationale:** FTS5 requires INTEGER rowid. UUIDs provide collision-free IDs for parallel ingestion (WP-2+).

**FTS5 Implementation (Contentless):**
```sql
CREATE VIRTUAL TABLE fts_docs USING fts5(
  title,
  summary,
  excerpt,
  tokenize='unicode61 remove_diacritics 2'
);

-- Triggers fetch title/summary via JOIN to nodes table
CREATE TRIGGER trg_sources_ai AFTER INSERT ON sources BEGIN
  INSERT INTO fts_docs(rowid, title, summary, excerpt)
  VALUES (
    new.sdoc,
    COALESCE((SELECT title FROM nodes WHERE id=new.node_id), ''),
    COALESCE((SELECT summary FROM nodes WHERE id=new.node_id), ''),
    COALESCE(new.excerpt, '')
  );
END;
```

**Rationale:** External content (`content='sources'`) caused "T.title" error because `sources` table lacks `title`/`summary` columns. Contentless design with explicit JOINs in triggers solves this.

**Indexes:** system, kind, status, node_id, sha1, **mtime_utc**, src_node_id, dst_node_id.

**Full-text exceptions:** `workspace/Status.md`, `workspace/Architecture.md`, `docs/1.2_Principles.md`, `docs/1.1_Philosophical_Pillars.md`.  
All other files: excerpt only (~250 chars) + file reference.

### 3.2 SQLite Configuration

**Required PRAGMAs for production:**
```sql
PRAGMA foreign_keys = ON;        -- Enforce referential integrity
PRAGMA journal_mode = WAL;       -- Write-Ahead Logging for concurrent reads
PRAGMA synchronous = NORMAL;     -- Balance between safety and performance
```

---

## 4 Policies (Trust Levels)

| Level | top_k | Budget (tokens) | Escalation | Redaction |
|-------|-------|-----------------|------------|-----------|
| 1–2 | 2 | 500 | No | On |
| 3 | 3 | 1000 | Yes | On |
| 4 | 5 | 1500 | Yes | On |
| 5 | 5 | 1500 | Yes | Off (admin) |

**Budget (tokens):**
- **External LLMs (Claude, ChatGPT):** Hard token limits as shown (cost control)
- **Local LLMs (Ollama):** Use timeout-based limits instead (e.g., `max_response_time_ms: 30000`)
- **Rationale:** Local models have no token costs; timeouts prevent runaway generations

**Default CORDIS mode:** `rag-lite` for Trust ≥ 3.  
**Escalations:** Always routed through Gateway for policy enforcement.

---

## 5 APIs (Endpoints Overview)

```
POST /search                     → CORDIS snippet lookup
POST /v1/llm/generate            → Bee local answer (rag-lite|strict)
POST /v1/external/generate       → Gateway → External LLM
POST /v1/local/query             → External → Bee
POST /v1/local/cordis/search     → External passthrough (allowlist only)
GET  /health                     → Component health check
GET  /stats                      → Metrics & observability
```

**Headers:** All requests carry `X-Trust-Level`, `X-Request-Id`, and `X-Client-Id`.

**Error Codes:**
- `400 BAD_INPUT` - Invalid request parameters
- `403 POLICY_VIOLATION` - Trust level/model restrictions
- `408 TIMEOUT` - Generation exceeded time limit
- `502 UPSTREAM_DOWN` - Ollama/CORDIS unavailable
- `500 INTERNAL` - Server error

**API Details:** See `api/search_v2.py`, tests, and runtime `/health` endpoint.

---

## 6 Security & Auth

### 6.1 Redaction (Default: ON)
**Patterns:**
- Secrets: `SECRET=`, `TOKEN=`, `API_KEY=`, `PASSWORD=`
- Paths: `[A-Z]:\\.*` (Windows), `/home/.*` (Linux) → `[LOCAL_PATH]`
- PII: email addresses, phone numbers, RFC1918 IPs

**Override:** Trust Level 5 only (admin)

### 6.2 Authentication

| Connection | Mechanism | Details |
|------------|-----------|---------|
| **Gateway ↔ Worker Bee** | HMAC | Shared secret, signature in `X-Signature` header |
| **External → Gateway** | API Key + Allowlist | API key hash in trust_policy.json |
| **Worker Bee → CORDIS** | Localhost only | Bind to 127.0.0.1:8081, no auth needed |

### 6.3 HMAC + Replay Protection

**Required Headers:**
```
X-Signature: HMAC-SHA256(shared_secret, payload)
X-Timestamp: 2025-11-02T14:23:45Z  (ISO8601)
X-Nonce: 550e8400-e29b-41d4-a716-446655440000  (UUID v4)
X-Client-Id: claude|chatgpt|external_service
```

**Replay Protection:**
- Gateway accepts requests only if `|client_time - server_time| ≤ 60 seconds`
- Each `X-Nonce` can be used exactly **once** (LRU cache, 5 minute retention)
- Replay attempt → `401 UNAUTHORIZED` + `{"error": "REPLAY_DETECTED"}`

**Client-ID Allowlist:**
- `X-Client-Id` must match entry in `trust_policy.json` → `external_clients` section
- Unknown Client-ID → `403 FORBIDDEN` + `{"error": "CLIENT_NOT_ALLOWED"}`

### 6.4 Logging Policy
**Logged (metadata only):**
- request_id, timestamp, source, mode, duration_ms, token_usage, status, error_code

**Never logged:**
- Full prompts, full responses, snippet content
- Only query fingerprint (sha256 hash, no salt)

---

## 7 Failure Modes & Recovery

| Component | Symptom | Behavior |
|-----------|---------|----------|
| **CORDIS down** | Port 8081 refused | Bee answers without context → `mode=local`, `context=[]`, warning logged |
| **Ollama down** | Timeout on 11434 | Gateway returns `502 UPSTREAM_DOWN`, header `Retry-After: 60` |
| **External denied** | Trust < 3 or rate limit | Bee stays local, adds `reason=escalation_denied` |
| **Schema migration** | Version mismatch | Additive `ALTER TABLE`, `PRAGMA user_version`, backup to `cordis.db.backup-YYYYMMDD` |

**Rollback:** Restore backup file if migration fails.

### 7.1 Trust-Policy Hot-Reload

**Implementation:**
- Gateway monitors `trust_policy.json` mtime every **5 seconds**
- On change detected:
  1. Load new policy JSON
  2. Validate schema (required fields, trust levels 1-5, etc.)
  3. If valid → atomic swap (old policy remains active until swap)
  4. If invalid → log error, keep current policy, alert admin

**Benefits:**
- No service restart needed for policy changes
- Zero downtime trust level adjustments
- Fail-safe: invalid policy rejected, current remains active

---

## 8 Performance (p95)

| Operation | Target | Measurement |
|-----------|--------|-------------|
| CORDIS search | < 300ms | Server response time |
| Local query (full) | < 3s | End-to-end Worker Bee |
| Escalation flow | < 5s | Worker → Gateway → External → Response |
| External → Local | < 2s | Gateway → Worker → Response |

**Resource Limits:**
- DB size: < 20 MB
- Worker Bee RAM: < 500 MB
- Cache: < 100 MB (LRU, max 1000 entries)

**Offline Guarantee:** Basic answers work without network; degraded service instead of failure.

---

## 9 Acceptance Tests

### Core Tests (6)
1. Local happy path: < 3s, 3 sources present, mode=local
2. Empty context fail-open: CORDIS returns 0 results, still generates answer with context=[]
3. Escalation proposal: Approved at Trust 3, blocked at Trust 2 (403 POLICY_VIOLATION)
4. Redaction: Masks `SECRET=abc123` and `D:\ai\...` before external call
5. Cache hit: 2nd identical query faster than 1st (~400ms vs ~1200ms)
6. External search rate limit: 11th request/second → 429 Too Many Requests

### Security Tests (2)
7. HMAC invalid signature → 401 UNAUTHORIZED
8. Replay attack (same nonce) → 1st succeeds, 2nd fails (401 UNAUTHORIZED)

---

## 10 Model Fallback

**Model Priority:**
```
qwen2.5:7b-instruct (primary)
  ↓ (if unavailable)
qwen2.5:3b-instruct (fallback 1)
  ↓ (if unavailable)
llama3.1:8b-instruct (fallback 2)
  ↓ (if unavailable)
ERROR: ALL_MODELS_UNAVAILABLE (500)
```

**Implementation:** Try each model sequentially; return first successful response or error if all fail.

---

## 11 WP-2: Ingestion CLI & Snippets (Status)

**Progress:** 5/7 modules complete (71%) — DB Layer production-ready ✅

**Completed (2025-11-03):**

1. ✅ `tools/file_scanner.py` - Include/exclude patterns, text normalization, dual SHA1, binary detection
2. ✅ `tools/header_parser.py` - YAML extraction, Template_Header_1.3.md validation
3. ✅ `tools/snippet_extractor.py` - Context-aware extraction, heading sanitization, numeral stripping, V1.3 header
4. ✅ **CORDIS Schema v2.1** - Contentless FTS5 (fixes "T.title" error), `UNIQUE(node_id, file_path)`, `INDEX(node_id, sha1)`
5. ✅ `tools/db_writer.py` - Upsert with rename detection, keyword-only API, transaction safety (BEGIN IMMEDIATE)
   - Tests: ✅ ALL PASSED (created → skipped → updated_full → rename_detect)

**Remaining:**
6. ⏸️ `tools/reporting.py` - Dry-run reports, JSON output (~150 lines)
7. ⏸️ `tools/ingest_gepetto.py` - CLI orchestrator (~200 lines)
8. ⏸️ Integration tests - End-to-end workspace/ ingestion

**Key Technical Decisions:**
- FTS5 contentless design: Triggers fetch title/summary via JOIN (no external content table)
- `sha1_raw` stored in metadata_json (not separate column)
- Keyword-only API for type safety (`upsert_source()`)
- Transaction safety: BEGIN IMMEDIATE prevents write races
- Heading numeral stripping: "1 Purpose" → "Purpose" in snippets

**CLI Usage (after completion):**
```bash
python tools/ingest_gepetto.py \
    --root D:/ai/Gepetto \
    --rules System/gateway/config/ingest_rules.json \
    --dry-run  # or --apply
```

**Expected Output:**
```json
{
  "files_scanned": 842,
  "nodes_created": 236,
  "sources_created": 781,
  "duration_s": 31.4,
  "db_size_mb": 14.8
}
```

---

## 12 Versioning & Rollback

* **Schema tracking:** `PRAGMA user_version` (integer, incremented on migration)
* **Migration strategy:** Additive only (`ALTER TABLE ADD COLUMN`)
* **Backup:** Before migration, copy DB to `cordis.db.backup-YYYYMMDD`
* **Rollback:** Restore backup file if migration fails
* **Spec versioning:** Header version incremented on each approved change

---

## Summary

**Status:** Production-ready spec, ~6k tokens (down from 16k).

**Config Files:** See `System/gateway/config/` for trust_policy.json, redaction_patterns.json, ingest_rules.json

**API Details:** See `api/search_v2.py`, `src/db_v2.py`, tests in `tests/`

**Next:** Complete WP-2 (reporting.py + CLI + integration tests) → WP-3 (Worker Bee Core)

---

**Version:** v0.3.4 (2025-11-03)  
**Maintainer:** Mirko Kubin  
**Changes:** FTS5 contentless, db_writer complete, trimmed ~5k tokens (API examples, cache details, config schemas removed - live in code/files)
