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

# Phase 2B — Worker Bee + Bidirectional Gateway (v0.3.3)

**Purpose:** Single production-ready spec merging Claude v0.2 detail and ChatGPT v0.2.1 resilience.  
**Goal:** Compact, full coverage, ~3 pages.

**Update Note (v0.3.3):** Post-WP-1 implementation refinements - hybrid ID strategy documented in §3.1.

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
| **sources** | sdoc (INTEGER PK AUTO), id (UUID TEXT UNIQUE), node_id, file_path, line_start?, line_end?, sha1, **mtime_utc**, excerpt?, full_text?, updated_at | Provenance + **freshness tracking** + **FTS5 rowid carrier** |
| **edges** | id (UUID TEXT), src_node_id, dst_node_id, rel_type, weight? | Relationships (depends_on, implements, tests, documents) |
| **fts_docs** | VIRTUAL TABLE - title, summary, excerpt (content='sources', content_rowid='sdoc') | Full-text search index (FTS5) |

**Hybrid ID Strategy (sources table):**
- `sdoc`: INTEGER PRIMARY KEY AUTOINCREMENT - FTS5 rowid carrier (required by SQLite FTS5 content_rowid)
- `id`: TEXT (UUID) UNIQUE - Logical ID for queries, future-proof for distributed ingestion
- **Rationale:** FTS5 requires INTEGER rowid for external content linking. UUIDs provide collision-free IDs for parallel ingestion (WP-2+). Both coexist without conflict.
- **Triggers:** Reference `new.sdoc`/`old.sdoc` for FTS index sync (see schema.sql)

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

**Rationale:**
- `foreign_keys=ON`: Prevents orphaned sources/edges when nodes are deleted
- `journal_mode=WAL`: Allows simultaneous reads during FTS5 indexing
- `synchronous=NORMAL`: Standard mix for local SQLite + FTS5 workloads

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

## 5 APIs (signatures + minimal examples)

### 5.1 Endpoints Overview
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

---

### 5.2 CORDIS Search

**Request:
```json
{
  "q": "gateway trust policy",
  "top_k": 3,
  "filters": {
    "system": "Gepetto",
    "kind": ["Component", "Doc"],
    "status": "production"
  }
}
```

**Response (200 OK):**
```json
{
  "took_ms": 48,
  "hits": [
    {
      "node_id": "e3a97bfa-...",
      "title": "Gepetto.Security.Gateway",
      "kind": "Component",
      "score": 0.84,
      "snippet": "The Security Gateway controls access levels...",
      "file_path": "Gepetto/System/gateway/security_gateway.py",
      "line_start": 122,
      "line_end": 174,
      "sha1": "b6adf12c6e...",
      "mtime_utc": "2025-11-02T10:44:44Z"
    }
  ]
}
```

---

### Gateway Generate (Local)

**Request:**
```json
{
  "model": "qwen2.5:7b-instruct",
  "prompt": "Summarize the Gateway trust levels.",
  "temperature": 0.3,
  "max_tokens": 512,
  "cordis": {
    "mode": "rag-lite",
    "query": "gateway trust policy",
    "top_k": 3
  }
}
```

**Response (200 OK):**
```json
{
  "request_id": "d6b2d890-...",
  "mode": "local",
  "model": "qwen2.5:7b-instruct",
  "duration_ms": 1264,
  "usage": {
    "prompt_tokens": 312,
    "completion_tokens": 142,
    "total_tokens": 454
  },
  "context": [
    {
      "file_path": "Gepetto/System/gateway/security_gateway.py",
      "line_start": 122,
      "line_end": 174,
      "sha1": "b6adf12c6...",
      "score": 0.84
    }
  ],
  "output": "Gateway trust levels define access boundaries:\n1. Level 1: Basic models, read-only\n2. Level 2-3: Standard operations\n3. Level 4-5: Advanced, external escalation allowed"
}
```

---

### External Escalation

**Request:**
```json
{
  "llm": "claude",
  "request_id": "uuid",
  "cordis_context": [
    {
      "file_path": "Gepetto/System/gateway/security_gateway.py",
      "line_start": 122,
      "line_end": 174,
      "sha1": "b6adf12c6...",
      "excerpt": "class SecurityGateway..."
    }
  ],
  "prompt": "Design recommendations for refactoring the security gateway.",
  "caps": {
    "max_tokens": 800,
    "timeout_ms": 35000,
    "temperature": 0.3
  },
  "reason": "complexity_high"
}
```

**Response (200 OK):**
```json
{
  "from": "claude",
  "answer": "Based on the current structure, here are recommendations...",
  "usage": {
    "prompt_tokens": 690,
    "completion_tokens": 210
  },
  "duration_ms": 2100
}
```

---

### 5.5 Health Check

**GET /health Response:**
```json
{
  "status": "healthy",
  "timestamp": "2025-11-02T14:23:45Z",
  "components": {
    "worker_bee": {
      "status": "up",
      "latency_ms": 12
    },
    "cordis": {
      "status": "up",
      "db_size_mb": 14.8,
      "nodes": 236,
      "sources": 781
    },
    "ollama": {
      "status": "up",
      "models_loaded": ["qwen2.5:7b-instruct", "qwen2.5:3b-instruct"]
    },
    "gateway": {
      "status": "up",
      "active_connections": 3
    }
  },
  "version": "0.3.2"
}
```

**Degraded State Example:**
```json
{
  "status": "degraded",
  "timestamp": "2025-11-02T14:25:12Z",
  "components": {
    "worker_bee": {"status": "up"},
    "cordis": {"status": "up"},
    "ollama": {
      "status": "down",
      "error": "Connection refused on port 11434"
    },
    "gateway": {"status": "up"}
  },
  "version": "0.3.2"
}
```

**Status Codes:**
- `200 OK` - All components healthy
- `503 SERVICE_UNAVAILABLE` - One or more critical components down

---

### 5.6 Observability (Stats)

**GET /stats Response:**
```json
{
  "requests": {
    "total": 1543,
    "local": 1420,
    "escalated": 123
  },
  "latency": {
    "p50_ms": 980,
    "p95_ms": 2100,
    "p99_ms": 3400
  },
  "models": {
    "qwen2.5:7b-instruct": 1420,
    "claude-sonnet-4": 98,
    "chatgpt-4": 25
  },
  "errors": {
    "TIMEOUT": 12,
    "POLICY_VIOLATION": 8,
    "UPSTREAM_DOWN": 3
  },
  "cache": {
    "hits": 340,
    "misses": 1203,
    "hit_rate": 0.22
  }
}
```

---

### 5.7 Rate Limiting

**Endpoint:** `/v1/local/cordis/search` (external passthrough)

**Limits per Client-ID:**
- **Rate:** 10 requests/second (sustained)
- **Burst:** 20 requests (allows short spikes)

**Algorithm:** Token bucket
- Bucket refills at 10 tokens/second
- Max bucket size: 20 tokens
- Each request consumes 1 token

**Rate Limit Headers (all responses):**
```
X-RateLimit-Limit: 10
X-RateLimit-Remaining: 7
X-RateLimit-Reset: 1730559845  (Unix timestamp)
```

**429 Too Many Requests Response:**
```json
{
  "error": "RATE_LIMIT_EXCEEDED",
  "message": "Rate limit of 10 req/s exceeded for client 'claude'",
  "retry_after": 2,
  "limit": 10,
  "window": "1s"
}
```

**Headers on 429:**
```
Retry-After: 2
X-RateLimit-Limit: 10
X-RateLimit-Remaining: 0
X-RateLimit-Reset: 1730559847
```

**Implementation Notes:**
- Rate limits tracked per `X-Client-Id`
- Shared bucket across all endpoints for same client
- Unauthenticated requests → 401 before rate limit check

---

## 6 Security & Auth

### Redaction (Default: ON)
**Patterns:**
- Secrets: `SECRET=`, `TOKEN=`, `API_KEY=`, `PASSWORD=`
- Paths: `[A-Z]:\\.*` (Windows) → `[LOCAL_PATH]`
- Paths: `/home/.*` (Linux) → `[LOCAL_PATH]`
- PII: email addresses, phone numbers, RFC1918 IPs

**Override:** Trust Level 5 only (admin)

### 6.2 Authentication

| Connection | Mechanism | Details |
|------------|-----------|---------|
| **Gateway ↔ Worker Bee** | HMAC | Shared secret, signature in `X-Signature` header |
| **External → Gateway** | API Key + Allowlist | API key hash in trust_policy.json |
| **Worker Bee → CORDIS** | Localhost only | Bind to 127.0.0.1:8081, no auth needed |

### 6.3 Authentication Details (HMAC + Replay Protection)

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

**HMAC Calculation:**
```python
import hmac
import hashlib

payload = f"{method}\n{path}\n{timestamp}\n{nonce}\n{body_sha256}"
signature = hmac.new(
    shared_secret.encode('utf-8'),
    payload.encode('utf-8'),
    hashlib.sha256
).hexdigest()
```

**Client-ID Allowlist:**
- `X-Client-Id` must match entry in `trust_policy.json` → `external_clients` section
- Unknown Client-ID → `403 FORBIDDEN` + `{"error": "CLIENT_NOT_ALLOWED"}`

### 6.4 Logging Policy
**Logged (metadata only):**
- request_id, timestamp, source, mode, duration_ms, token_usage, status, error_code

**Never logged:**
- Full prompts, full responses, snippet content
- Only query fingerprint (sha256 hash)

### 6.5 Query Fingerprint Definition

**Purpose:** Privacy-preserving query logging without storing actual prompts.

**Algorithm:**
```python
import hashlib

def query_fingerprint(prompt: str) -> str:
    """Generate irreversible fingerprint of query."""
    normalized = prompt.strip().lower()
    return hashlib.sha256(normalized.encode('utf-8')).hexdigest()
```

**Properties:**
- **No salt:** Local-only system, no need for salt
- **Irreversible:** Cannot reconstruct original prompt from fingerprint
- **Collision-resistant:** sha256 ensures uniqueness
- **Case-insensitive:** Normalization via `lower()`

**Usage in Logs:**
```json
{
  "request_id": "d6b2d890-...",
  "query_fp": "a3f5c8b2e1d9...",
  "timestamp": "2025-11-02T14:23:45Z",
  "mode": "local",
  "duration_ms": 1264
}
```

---

## 7 Failure Modes & Recovery

| Component | Symptom | Behavior |
|-----------|---------|----------|
| **CORDIS down** | Port 8081 refused | Bee answers without context → `mode=local`, `context=[]`, warning logged |
| **Ollama down** | Timeout on 11434 | Gateway returns `502 UPSTREAM_DOWN`, header `Retry-After: 60` |
| **External denied** | Trust < 3 or rate limit | Bee stays local, adds `reason=escalation_denied` |
| **Schema migration** | Version mismatch | Additive `ALTER TABLE`, `PRAGMA user_version`, backup to `cordis.db.backup-YYYYMMDD` |

**Rollback:** Restore backup file if migration fails.

### 7.2 Cache Strategy

**Cache Key Generation:**
```python
import hashlib
import json

def cache_key(query: str, snippets: list[dict]) -> str:
    """Generate deterministic cache key."""
    q_hash = hashlib.sha256(query.strip().lower().encode()).hexdigest()
    
    # Sort snippet hashes for deterministic key
    snippet_hashes = sorted([s['sha1'] for s in snippets])
    s_hash = hashlib.sha256(json.dumps(snippet_hashes).encode()).hexdigest()
    
    return f"{q_hash[:16]}:{s_hash[:16]}"
```

**Invalidation Rules:**
1. **Hard Invalidation:** When any snippet's `mtime_utc` changes (file modified)
   - Worker Bee checks `mtime_utc` on CORDIS response
   - If changed → purge cache entries containing that `sha1`

2. **Soft Invalidation (TTL):** 24 hours for unchanged snippets
   - Cache entry timestamp checked on retrieval
   - If `age > 24h` → regenerate response

3. **LRU Eviction:** Max 1000 entries, ~100 MB total
   - Oldest entries evicted when limit reached

**Cache Metrics (in `/stats`):**
```json
{
  "cache": {
    "hits": 340,
    "misses": 1203,
    "hit_rate": 0.22,
    "entries": 847,
    "size_mb": 78.3,
    "invalidations_24h": 23
  }
}
```

### 7.3 Trust-Policy Hot-Reload

**Implementation:**
- Gateway monitors `trust_policy.json` mtime every **5 seconds**
- On change detected:
  1. Load new policy JSON
  2. Validate schema (required fields, trust levels 1-5, etc.)
  3. If valid → atomic swap (old policy remains active until swap)
  4. If invalid → log error, keep current policy, alert admin

**Validation Checks:**
```python
def validate_policy(policy: dict) -> bool:
    required = ['levels', 'external_models']
    if not all(k in policy for k in required):
        return False
    
    for level in range(1, 6):
        if str(level) not in policy['levels']:
            return False
    
    return True
```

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

### 9.1 Core Tests (6)

1. **Local happy path:** < 3s, 3 sources present, mode=local
2. **Empty context fail-open:** CORDIS returns 0 results, still generates answer with context=[]
3. **Escalation proposal:** Approved at Trust 3, blocked at Trust 2 (403 POLICY_VIOLATION)
4. **Redaction:** Masks `SECRET=abc123` and `D:\ai\...` before external call
5. **Cache hit:** 2nd identical query faster than 1st (~400ms vs ~1200ms)
6. **External search rate limit:** 11th request/second → 429 Too Many Requests

### 9.2 Security Tests (2)

7. **HMAC invalid signature:**
   - **Setup:** Send request with incorrect `X-Signature` (wrong HMAC)
   - **Expected:** `401 UNAUTHORIZED`
   - **Response Body:**
     ```json
     {
       "error": "AUTH_FAILED",
       "message": "HMAC signature verification failed"
     }
     ```

8. **Replay attack detection:**
   - **Setup:** Send valid request twice with same `X-Nonce`
   - **Expected:** 1st request succeeds (200 OK), 2nd request fails (401 UNAUTHORIZED)
   - **Response Body (2nd request):**
     ```json
     {
       "error": "REPLAY_DETECTED",
       "message": "Nonce already used within 5 minute window"
     }
     ```

---

## 10 Config Schemas

### trust_policy.json
```json
{
  "levels": {
    "1": {
      "cordis_mode": "rag-lite",
      "top_k": 2,
      "budget": 500,
      "escalation": false,
      "models_allowed": ["qwen3b", "llama8b"]
    },
    "3": {
      "cordis_mode": "rag-lite",
      "top_k": 3,
      "budget": 1000,
      "escalation": true,
      "models_allowed": ["qwen7b", "llama70b"]
    },
    "5": {
      "cordis_mode": "rag-strict",
      "top_k": 5,
      "budget": 1500,
      "escalation": true,
      "redaction_off": true,
      "models_allowed": ["all"]
    }
  },
  "external_models": ["claude-sonnet-4", "chatgpt-4"],
  "external_clients": {
    "claude": {
      "trust_level": 3,
      "api_key_hash": "sha256:a3f5c8b2...",
      "hmac_secret": "base64:dGVzdF9zZWNyZXQ="
    },
    "chatgpt": {
      "trust_level": 3,
      "api_key_hash": "sha256:b2e1d9c4...",
      "hmac_secret": "base64:Y2hhdGdwdF9zZWNyZXQ="
    }
  }
}
```

### redaction_patterns.json
```json
{
  "secrets": ["SECRET=", "TOKEN=", "API_KEY=", "PASSWORD="],
  "mask_paths": true,
  "pii": {
    "email": true,
    "phone": true,
    "rfc1918": true
  }
}
```

### ingest_rules.json
```json
{
  "include": [
    "Gepetto/**/*.{md,py,ps1,json,yml}",
    "docs/**/*.md",
    "workspace/*.md"
  ],
  "exclude": [
    "venv/",
    "__pycache__/",
    ".git/",
    "logs/",
    "Z_Archiv/",
    "models/**/*.bin",
    "*.log",
    "*.tmp"
  ],
  "fulltext": [
    "workspace/Status.md",
    "workspace/Architecture.md",
    "docs/1.2_Principles.md",
    "docs/1.1_Philosophical_Pillars.md"
  ]
}
```

---

## 11 Ingestion CLI

### Command Example
```bash
python tools/ingest_gepetto.py \
    --root D:/ai/Gepetto \
    --include "**/*.{md,py,ps1,json,yml}" \
    --exclude "venv,__pycache__,.git,logs,Z_Archiv,models/**" \
    --fulltext "workspace/Status.md,workspace/Architecture.md,docs/1.2_Principles.md,docs/1.1_Philosophical_Pillars.md" \
    --top-k 3 \
    --snippet-budget 1000 \
    --per-snippet-max 350 \
    --dry-run  # or --apply
```

### Output (JSON)
```json
{
  "files_scanned": 842,
  "nodes_created": 236,
  "sources_created": 781,
  "edges_created": 154,
  "duration_s": 31.4,
  "db_size_mb": 14.8
}
```

---

## 12 Model Fallback

### 12.1 Fallback Chain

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

### 12.2 Telemetry (Fallback Tracking)

**Response includes fallback metadata:**
```json
{
  "request_id": "d6b2d890-...",
  "mode": "local",
  "model": "qwen2.5:3b-instruct",
  "fallback_to": "qwen2.5:3b-instruct",
  "fallback_reason": "model_unavailable",
  "attempts": [
    {
      "model": "qwen2.5:7b-instruct",
      "status": "failed",
      "reason": "model_unavailable",
      "duration_ms": 50
    },
    {
      "model": "qwen2.5:3b-instruct",
      "status": "success",
      "duration_ms": 980
    }
  ],
  "output": "..."
}
```

**Fallback Reasons:**
- `model_unavailable` - Model not loaded in Ollama
- `oom` - Out of memory (CUDA/GPU)
- `timeout` - Model response exceeded time limit
- `error` - Other model-level error

**Usage:** Helps diagnose model availability issues and optimize fallback chain.

---

## 13 Versioning & Rollback

* **Schema tracking:** `PRAGMA user_version` (integer, incremented on migration)
* **Migration strategy:** Additive only (`ALTER TABLE ADD COLUMN`)
* **Backup:** Before migration, copy DB to `cordis.db.backup-YYYYMMDD`
* **Rollback:** Restore backup file if migration fails
* **Spec versioning:** Header version incremented on each approved change

---

## Summary

**Result:** Single production-ready document ≈ ⅓ of v0.2 tokens, all production gaps closed:
- ✅ Failure modes & recovery
- ✅ Inter-component auth
- ✅ Concrete config schemas
- ✅ Model fallback chain
- ✅ Offline-first guarantees
- ✅ API examples for implementation
- ✅ Observability metrics structure

**Status:** Ready for Sprint 1 implementation.

---

**Version History:**

| Version | Date | Changes | Author |
|---------|------|---------|--------|
| 0.1 | 2025-11-02 | Initial draft | Claude Sonnet 4.5 |
| 0.2 | 2025-11-02 | Combined spec (ChatGPT + Claude) | Claude + ChatGPT |
| 0.3 | 2025-11-02 | Compact production-ready (ChatGPT lead) | ChatGPT-4 |
| 0.3.1 | 2025-11-02 | Added API examples, stats structure, ingestion CLI, mtime_utc details | Claude Sonnet 4.5 |
| 0.3.2 | 2025-11-02 | Production details: HMAC/Replay protection, cache strategy, SQLite config, health check, rate limiting, query fingerprint, model fallback telemetry, security tests, trust-policy hot-reload | Claude Sonnet 4.5 |
| 0.3.3 | 2025-11-03 | Post WP-1: Hybrid ID strategy (sdoc + UUID), FTS5 implementation details, trigger references, updated §3.1 table definitions | Claude Sonnet 4.5 |

---

**Maintainer:** Mirko Kubin  
**Status:** Production Ready - Approved for Implementation
