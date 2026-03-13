# Gepetto Gateway - Fact Sheet

**Component:** Gepetto.System.Gateway  
**Fact Sheet Version:** v1.0.0  
**Describes Code Version:** v1.11.5  
**Last Updated:** 2025-12-25  
**Maintainer:** Mirko Kubin  
**Status:** Production-Ready

---

## Interface

### Endpoints

| Endpoint | Method | Auth | Purpose | Request | Response |
|----------|--------|------|---------|---------|----------|
| `/` | GET | None | Root info | None | `{"service": "Gepetto Gateway", "version": "0.1.0", "endpoints": [...]}` |
| `/health` | GET | None | Health check | None | `{"status": "healthy", "cordis": {...}, "workerbee": {...}}` |
| `/health?include_policy=true` | GET | None | Health + policy details | None | `{"status": "healthy", "policy_active": true, "trust_levels": {...}}` |
| `/stats` | GET | None | Metrics snapshot | None | `{"audit_writes_total": N, "budget_checks_total": N, ...}` |
| `/v1/local/query` | POST | HMAC | Local WorkerBee query | `{"query": "text", "trust_level": 3}` | `{"mode": "local", "confidence": 0.85, "text": "...", "escalated": false}` |
| `/v1/external/generate` | POST | HMAC | External LLM generation | `{"prompt": "text", "provider": "openai", "model": "gpt-4.1-mini"}` | `{"mode": "external", "provider": "openai", "text": "...", "usage": {...}}` |

### HMAC Auth

```bash
# Calculate signature
SECRET="your-secret-key"
BODY='{"query":"test"}'
SIGNATURE=$(echo -n "$BODY" | openssl dgst -sha256 -hmac "$SECRET" -binary | base64)

# Include in request
curl -X POST http://localhost:8082/v1/local/query \
  -H "Content-Type: application/json" \
  -H "X-Client-ID: claude" \
  -H "X-Signature: $SIGNATURE" \
  -H "X-Nonce: $(uuidgen)" \
  -H "X-Timestamp: $(date +%s)" \
  -d "$BODY"
```

### Quick Examples

```bash
# Health check (no auth)
curl http://localhost:8082/health | jq .

# Health with policy details
curl "http://localhost:8082/health?include_policy=true" | jq .

# Metrics
curl http://localhost:8082/stats | jq .

# Local query (with HMAC)
# See HMAC Auth section above

# External generation (with HMAC)
SECRET="your-secret-key"
BODY='{"prompt":"Explain quantum computing","provider":"openai","model":"gpt-4.1-mini"}'
SIGNATURE=$(echo -n "$BODY" | openssl dgst -sha256 -hmac "$SECRET" -binary | base64)

curl -X POST http://localhost:8082/v1/external/generate \
  -H "Content-Type: application/json" \
  -H "X-Client-ID: claude" \
  -H "X-Signature: $SIGNATURE" \
  -H "X-Nonce: $(uuidgen)" \
  -H "X-Timestamp: $(date +%s)" \
  -d "$BODY"
```

---

## State

**Port:** 8082  
**Process:** uvicorn (standalone, no systemd yet)  
**DB:** None (in-memory budget tracking)  
**Audit Target:** CORDIS `trust_log` table OR JSONL fallback  
**Audit Fallback:** `logs/gateway_audit_YYYYMMDD.jsonl`

**Config Files:**
- `config/trust_policy.json` → Client trust levels, budgets, model allowlist (HOT-RELOADABLE)
- `config/redaction_patterns.json` → PII/secret masking patterns (HOT-RELOADABLE)
- `config/worker_policy.yaml` → WorkerBee Ollama config
- `config/ingest_rules.json` → CORDIS ingestion rules
- `.env.local` → Secrets (HMAC keys, API keys)

**Hot-Reload:**
- Policy watcher checks configs every 5s (configurable via `POLICY_WATCH_INTERVAL_S`)
- Changes auto-applied without restart
- Invalid configs logged but NOT applied (safety)

**Caches:**
- Nonce cache: 10 minutes TTL (replay attack prevention)
- Budget windows: Hourly + Daily (in-memory, lazy cleanup)
- Health cache: 30s TTL (reduces CORDIS/WorkerBee pings)

---

## Dependencies

**Requires:**
- WorkerBee Core on `http://127.0.0.1:8081` (local LLM queries)
- CORDIS on `http://127.0.0.1:8083` (audit trail, knowledge base)
- External LLM APIs (OpenAI, Anthropic) with valid API keys in `.env.local`
- Python 3.14+ with FastAPI, httpx, PyYAML

**Used By:**
- Claude Desktop (via HMAC auth)
- ChatGPT Desktop (via HMAC auth)
- Future: Custom clients with HMAC auth

**Internal Modules:**
- `auth/hmac.py` → HMAC-SHA256 signature verification
- `auth/replay.py` → Nonce-based replay attack prevention
- `auth/allowlist.py` → IP allowlist + API key validation
- `policy/router.py` → Trust-based routing (local vs external)
- `policy/budget.py` → Two-phase token budget manager
- `policy/redaction.py` → PII/secret pattern masking
- `policy/policy_ref.py` → Hot-reload policy manager
- `observability/audit.py` → Non-blocking audit writer
- `observability/health.py` → Health check with policy details
- `observability/metrics.py` → In-memory metrics counters
- `adapters/workerbee_client.py` → WorkerBee HTTP client
- `adapters/chatgpt_client.py` → OpenAI API client
- `adapters/claude_client.py` → Anthropic API client
- `adapters/audit_client.py` → CORDIS audit client

---

## Key Concepts

- **Trust Level:** 1-5 scale mapping clients to permissions (1=lowest, 5=highest)
- **HMAC Auth:** Request body signed with SHA256, verified via timing-safe comparison
- **Nonce:** UUID-based one-time token (10min TTL) preventing replay attacks
- **Timestamp:** Unix timestamp in request header, max skew ±300s
- **Budget:** Two-phase token tracking (reserve → confirm/rollback), hourly + daily limits
- **Redaction:** Regex-based PII/secret masking before external LLM calls
- **Hot-Reload:** Config changes auto-applied every 5s without restart
- **PolicyRef:** Central policy singleton with version tracking and validation
- **Escalation:** WorkerBee decides local vs external based on confidence + trust level
- **Audit Trail:** Every request logged to CORDIS or JSONL fallback (queue=2048, drop-oldest)
- **Model Allowlist:** Per-client allowed models in trust_policy.json (default: deny-all)
- **Reserve-Confirm-Rollback:** Budget pattern preventing double-spend on errors

---

## Gotchas

- **HMAC Timing:** Signature verification uses `hmac.compare_digest()` to prevent timing attacks
- **Nonce Reuse:** Same nonce within 10min window returns `401 REPLAY_DETECTED`
- **Timestamp Skew:** Max ±300s from server time, otherwise `401 INVALID_TIMESTAMP`
- **Hot-Reload Safety:** Invalid configs logged but NOT applied (prevents startup-breaking changes)
- **Budget Race:** Reserve BEFORE calling WorkerBee, confirm AFTER response (async.Lock prevents races)
- **Audit Queue Full:** Drops oldest, spools to JSONL, metrics track `audit_drops_total`
- **CORDIS Fallback:** On CORDIS HTTP failure, writes to JSONL instead (fire-and-forget)
- **External Timeout:** Default 30s via `UPSTREAM_TIMEOUT_S` env var
- **Model Allowlist Default:** `"*": false` means deny-all unless explicitly allowed
- **Trust Level Mismatch:** Client trust < provider min_trust_level → `403 INSUFFICIENT_TRUST`
- **Budget Reservation TTL:** 120s default, expired reservations auto-rollback (lazy cleanup)
- **Redaction Soft Cap:** Default 100 patterns, prevents runaway regex performance

---

## Invariants

- HMAC signature MUST be verified before ANY business logic
- Nonce MUST be unique within 10-minute window (enforced by NonceCache)
- Timestamp MUST be within ±300s of server time
- Budget reserve MUST complete before WorkerBee/External call
- Budget confirm/rollback MUST occur after WorkerBee/External call
- Audit record MUST be written for every request (success or error)
- Trust level MUST be >= provider.min_trust_level for external calls
- Model MUST be in model_allowlist for the client's trust level
- Redaction MUST be applied to outbound prompts for external LLMs
- PolicyRef MUST be ready before first request (enforced by lifespan startup)
- Config hot-reload MUST NOT apply invalid configs (validation before apply)
- Budget windows MUST be cleaned up lazily (hourly: current hour only, daily: current day only)

---

## Test/Smoke

```bash
# Unit tests
cd Gepetto/System/gateway
pytest tests/ -v

# Specific test suites
pytest tests/test_auth.py          # HMAC, nonce, timestamp
pytest tests/test_policy.py         # Trust routing, model allowlist
pytest tests/test_budget_router_wireup.py  # Budget integration
pytest tests/test_hot_reload.py     # Hot-reload validation
pytest tests/test_external_*.py     # External LLM adapters

# Integration tests
pytest tests/test_integration_sprint2.py
pytest tests/test_wp5_regression.py

# Performance tests
pytest tests/performance/test_external_perf.py

# Smoke test (requires running services)
./tests/smoke_test_sprint3.ps1

# Health check
curl http://localhost:8082/health

# Health with policy
curl "http://localhost:8082/health?include_policy=true" | jq .policy_active

# Metrics
curl http://localhost:8082/stats | jq '.audit_writes_total'

# Manual HMAC test (requires valid secret in .env.local)
SECRET=$(grep HMAC_SECRET .env.local | cut -d= -f2)
BODY='{"query":"test"}'
SIG=$(echo -n "$BODY" | openssl dgst -sha256 -hmac "$SECRET" -binary | base64)
curl -X POST http://localhost:8082/v1/local/query \
  -H "Content-Type: application/json" \
  -H "X-Client-ID: claude" \
  -H "X-Signature: $SIG" \
  -H "X-Nonce: $(uuidgen)" \
  -H "X-Timestamp: $(date +%s)" \
  -d "$BODY"
```

---

## Architecture

```
┌────────────────────────────────────────────────────────────┐
│                   FastAPI Gateway (8082)                   │
│                      (api/server.py)                       │
├────────────────────────────────────────────────────────────┤
│                                                            │
│  ┌──────────────────────────────────────────────────┐    │
│  │            Auth Layer (HMAC + Nonce)             │    │
│  │  • verify_signature() - timing-safe HMAC         │    │
│  │  • NonceCache - 10min TTL replay prevention     │    │
│  │  • timestamp validation (±300s skew)            │    │
│  └───────────────────┬──────────────────────────────┘    │
│                      │                                     │
│  ┌───────────────────▼──────────────────────────────┐    │
│  │         PolicyRef (Hot-Reload Manager)           │    │
│  │  • trust_policy.json (clients, budgets, models)  │    │
│  │  • redaction_patterns.json (PII/secret masks)    │    │
│  │  • 5s watch interval, validation before apply    │    │
│  └───────────────────┬──────────────────────────────┘    │
│                      │                                     │
│       ┌──────────────┴──────────────┐                     │
│       │                             │                     │
│  ┌────▼────────┐            ┌───────▼──────────┐         │
│  │   Budget    │            │  Policy Router   │         │
│  │  Manager    │            │  (Trust-based)   │         │
│  │  • Reserve  │            │  • enforce_trust │         │
│  │  • Confirm  │            │  • allowed_model │         │
│  │  • Rollback │            │  • redaction     │         │
│  └─────┬───────┘            └────────┬─────────┘         │
│        │                             │                    │
│  ┌─────▼─────────────────────────────▼─────────┐         │
│  │          Request Router Logic               │         │
│  │  • Local: WorkerBee (confidence-based)      │         │
│  │  • External: ChatGPT, Claude (budget-gated) │         │
│  └─────┬───────────────────────────┬───────────┘         │
│        │                           │                      │
└────────┼───────────────────────────┼──────────────────────┘
         │                           │
    ┌────▼──────┐            ┌───────▼────────┐
    │ WorkerBee │            │  External LLMs │
    │ (port 8081)│            │  (OpenAI, etc) │
    └────┬──────┘            └───────┬────────┘
         │                           │
    ┌────▼────────────────────────────▼────────┐
    │         Audit Trail (non-blocking)       │
    │  • CORDIS trust_log (primary)            │
    │  • JSONL fallback (on CORDIS failure)    │
    │  • Queue=2048, drop-oldest policy        │
    └──────────────────────────────────────────┘
```

---

## Trust Levels

| Level | Typical Client | Local Query | External LLM | Budget (Daily) | Budget (Hourly) |
|-------|----------------|-------------|--------------|----------------|-----------------|
| 1 | Untrusted | ✅ | ❌ | N/A | N/A |
| 2 | Basic scripts | ✅ | ❌ | N/A | N/A |
| 3 | Claude, ChatGPT | ✅ | âœ… (gated) | 80k-100k | 3k-4k |
| 4 | Trusted automation | ✅ | ✅ | Higher | Higher |
| 5 | Admin/Owner | ✅ | ✅ | Unlimited | Unlimited |

---

## Budget Workflow

```
1. Client sends request
2. Gateway: reserve(client_id, max_tokens)
   ├─ Check hourly limit → OK?
   ├─ Check daily limit → OK?
   └─ Create reservation (TTL=120s)
3. Gateway: call WorkerBee or External LLM
4a. SUCCESS → confirm(reservation_id, actual_tokens)
    └─ Release reservation, book actual usage
4b. ERROR → rollback(reservation_id)
    └─ Release reservation, no usage booked
```

---

## Redaction Example

```json
// config/redaction_patterns.json
{
  "patterns": [
    {
      "name": "api_key",
      "regex": "\\bsk-[a-zA-Z0-9]{48}\\b",
      "replacement": "[REDACTED_API_KEY]"
    },
    {
      "name": "email",
      "regex": "[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\\.[a-zA-Z]{2,}",
      "replacement": "[REDACTED_EMAIL]"
    }
  ]
}
```

**Before Redaction:**
```
Prompt: "My OpenAI key is sk-abc123... and email is user@example.com"
```

**After Redaction:**
```
Prompt: "My OpenAI key is [REDACTED_API_KEY] and email is [REDACTED_EMAIL]"
```

---

## Hot-Reload Example

```bash
# Step 1: Edit trust_policy.json (change claude's daily budget)
vim config/trust_policy.json
# Change: "daily": 100000 → "daily": 120000

# Step 2: Wait 5s (or check logs)
# Gateway logs: "Policy reloaded: version=2.2.0, revision=2"

# Step 3: New requests use updated budget
# NO RESTART NEEDED
```

---

## Error Codes

| Code | HTTP | Meaning | Client Action |
|------|------|---------|---------------|
| `INVALID_SIGNATURE` | 401 | HMAC signature mismatch | Check secret key |
| `REPLAY_DETECTED` | 401 | Nonce reused within 10min | Generate new nonce |
| `INVALID_TIMESTAMP` | 401 | Timestamp >±300s skew | Sync system clock |
| `INSUFFICIENT_TRUST` | 403 | Trust level too low for provider | N/A (policy-enforced) |
| `MODEL_NOT_ALLOWED` | 403 | Model not in allowlist | Use allowed model |
| `BUDGET_EXCEEDED` | 429 | Hourly or daily limit hit | Wait for reset or reduce tokens |
| `RATE_LIMIT` | 429 | External LLM rate limit | Wait and retry |
| `TIMEOUT` | 408 | WorkerBee or External timeout | Reduce prompt size or retry |
| `UPSTREAM_DOWN` | 502 | WorkerBee or External unavailable | Retry later |
| `INTERNAL_ERROR` | 500 | Gateway exception | Check logs |

---

## Metrics (via /stats)

```json
{
  "audit_writes_total": {"ok": 1234, "spooled": 5, "dropped": 0},
  "audit_drops_total": {"queue_full": 0},
  "budget_checks_total": {"hourly_ok": 450, "hourly_exceeded": 2, "daily_ok": 450, "daily_exceeded": 0},
  "http_requests_total": {"/v1/local/query": 300, "/v1/external/generate": 150},
  "http_errors_total": {"401": 3, "403": 1, "429": 2, "500": 0}
}
```

---

## Maintenance

**Config Hot-Reload:** Automatic (5s interval), no action needed  
**Secret Rotation:** Update `.env.local`, restart gateway  
**Audit Log Rotation:** Manual (future: log rotation via systemd)  
**Nonce Cache Cleanup:** Automatic (10min TTL, lazy expiry)  
**Budget Window Cleanup:** Automatic (hourly: current hour, daily: current day)  
**Health Monitoring:** `curl http://localhost:8082/health?include_policy=true`  
**Metrics Export:** `curl http://localhost:8082/stats > metrics.json`

---

## Deployment

```bash
# Development (Windows D:\ai)
cd D:\ai\Gepetto\System\gateway
source venv/bin/activate  # or .\venv\Scripts\activate on Windows

# Start gateway
uvicorn Gepetto.System.gateway.api.server:app --host 127.0.0.1 --port 8082

# Production (future: systemd service)
# Create: /etc/systemd/system/gepetto-gateway.service
# Enable: sudo systemctl enable gepetto-gateway
# Start: sudo systemctl start gepetto-gateway
```

---

## Future Extensions

- JWT authentication (alternative to HMAC)
- Policy versioning with rollback support
- Structured metrics export (Prometheus)
- Audit log streaming to Epoptis
- Multi-workspace support (tenant isolation)
- GraphQL endpoint for complex queries
- WebSocket support for streaming responses
- Circuit breaker for external LLM failures
- Request tracing with OpenTelemetry
- Budget forecasting and alerts
