```yaml
---
Header_Standard: "V1.4"
Title: "WP-5 Master Design — External LLM Adapters"
DocType: "Spec"
System: "Gepetto"
Component: "Gepetto.Security.Gateway"
FilePath: "workspace/WP5_Master_Design.md"
Layer: "Orchestration"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: "External LLM integration (OpenAI, Anthropic) with governance, budgets, redaction, audit. Phase 2B final milestone."
DocID: "9f2c3ad0b3f54f2c9a8d2a7e4a1b77a2"
Visibility: "Visible"
Calls: ["Gepetto.WorkerBee.Core", "Gepetto.CORDIS.API"]
DependsOn:
  - "service:OpenAI.API"
  - "service:Anthropic.API"
  - "pip:httpx@0.27.0"
  - "pip:pydantic@2.10.3"
---
```

# WP-5 Master Design — External LLM Adapters

**Version:** v2.4 (Aligned with WP-5 Sprint-3 Complete)  
**Created:** 2025-11-16  
**Last Updated:** 2025-11-19  
**Phase:** Phase 2B — Post-M4 Extension (Hybrid External LLMs)  
**Prerequisites:** WP-4 Complete (Gateway v1.11.0), M4 Milestone Complete

**Current Position (2025-11-19):**  
- Sprint-0 (Prep) → completed  
- Sprint-1 (ChatGPT + endpoint) → completed  
- Sprint-2 (Claude + Multi-Provider) → completed  
- Sprint-3 (Budget + Redaction + Audit) → completed  
- Sprint-4 → planned

---

## 🎯 Objective

Enable Gateway to route requests to external LLM providers (OpenAI, Anthropic) with full governance:
- HMAC authentication
- Trust-level enforcement
- Token budgets (shared with local)
- Bidirectional redaction
- Comprehensive audit trail
- Retry/timeout handling

**Target Result (end of WP-5):** First hybrid system (local WorkerBee + external Queens) under the same governance pipeline.

---

## 📐 Scope (Non-Negotiable)

### ✅ In Scope (WP-5)
1. External LLM Client Interface (`ExternalLLMClient` Protocol)
2. ChatGPT Client implementation
3. Claude Client implementation
4. Complete `/v1/external/generate` endpoint
5. Full pipeline: HMAC → Replay → Allowlist → Trust → Budget → Redaction (out) → Adapter → Redaction (in) → Audit → Return
6. Test suite for external flows
7. ENV configuration + secrets handling
8. DB schema extension (`metadata_json`)
9. Policy extension (`external_providers`)

### ❌ Out of Scope (Phase 3)
- E³ (Triple-E) Cross-Validation
- Dual-Agent Reasoning
- Multi-Provider Load Balancing
- Model-Factual-SelfCheck
- Hierarchical Routing Logic
- Spark-specific optimizations

---

## 🏗️ Architecture

### Module Structure (Target) + Sprint-1 Status

**New / Extended Modules (target design):**
```text
Gepetto/System/gateway/adapters/external_base.py       # Implemented (Sprint-1)
Gepetto/System/gateway/adapters/chatgpt_client.py      # Implemented (Sprint-1)
Gepetto/System/gateway/adapters/claude_client.py       # Implemented (Sprint-2)

Gepetto/System/gateway/tests/test_external_chatgpt.py  # Implemented (Sprint-1)
Gepetto/System/gateway/tests/test_external_claude.py   # Implemented (Sprint-2)
Gepetto/System/gateway/tests/test_external_endpoint.py # Extended (Sprint-2: 23 tests)
```

**Modified Files (actual, as of Sprint-1):**

```text
Gepetto/System/gateway/api/server.py          # Add /v1/external/generate
Gepetto/System/gateway/auth/allowlist.py      # clients / external_clients compatibility
Gepetto/System/gateway/policy/__init__.py     # Pydantic/dict dual support, budgets, client config
Gepetto/System/gateway/policy/schema.py       # external_providers schema
Gepetto/System/gateway/config/trust_policy.json  # external_providers.openai
.env.gateway.example                          # External LLM env vars
Gepetto/.env.example                          # External LLM env vars
Gepetto/CORDIS/src/trust_log_writer.py        # cordis_v2.db as canonical DB
```

---

## 🔌 Interface Design

### API Endpoint: /v1/external/generate

**Request Schema:**
```json
{
  "request_id": "550e8400-e29b-41d4-a716-446655440000",
  "provider": "openai",          // optional: auto-detected from model if omitted
  "model": "gpt-4.1-mini",       // required
  "prompt": "User text...",       // required
  "max_tokens": 512,              // optional: default from policy
  "temperature": 0.7              // optional: default 0.7
}
```

**Response Schema:**
```json
{
  "request_id": "550e8400-e29b-41d4-a716-446655440000",
  "mode": "external",
  "provider": "openai",
  "model": "gpt-4.1-mini",
  "text": "Generated completion...",
  "usage": {
    "prompt_tokens": 120,
    "completion_tokens": 85,
    "total_tokens": 205
  },
  "duration_ms": 1234
}
```

**Provider Selection Rules (current behaviour):**
1. If `provider` param is set → use specified provider (currently only `"openai"` supported in Sprint-1)
2. If `provider` is omitted → auto-detect from model prefix:
   - `gpt-*` → openai
   - other prefixes → 400 BAD_INPUT (Sprint-1)
3. Validate: model must be in `external_providers[provider].allowed_models`
4. Validate: client trust level ≥ `external_providers[provider].min_trust_level`

**Planned (Sprint-2):**
- `claude-*` → anthropic

---

### ExternalLLMClient Protocol

```python
# adapters/external_base.py

from typing import Protocol
from dataclasses import dataclass

@dataclass
class ExternalLLMResponse:
    """Normalized response from external LLM providers."""
    text: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    raw: dict  # Provider-specific raw response (IN-MEMORY ONLY, never persist)

class ExternalLLMClient(Protocol):
    """Interface for external LLM providers (OpenAI, Anthropic, etc.)."""
    
    async def generate(
        self,
        prompt: str,
        *,
        model: str,
        max_tokens: int,
        temperature: float,
        timeout_s: float
    ) -> ExternalLLMResponse:
        """Generate completion from external LLM.
        
        Raises:
            ExternalAuthError: Invalid API key (401, 403)
            ExternalRateLimitError: Rate limit exceeded (429)
            ExternalBadRequestError: Invalid request (400, 404, 413)
            ExternalUpstreamError: Provider error (500, 502, 503, network)
            ExternalTimeoutError: Request timeout
            ExternalUnknownError: Unexpected error
        """
        ...
```

### Error Hierarchy

```python
class ExternalLLMError(Exception):
    """Base exception for external LLM errors."""
    pass

class ExternalAuthError(ExternalLLMError):
    """Authentication failed (401, 403)."""
    pass

class ExternalRateLimitError(ExternalLLMError):
    """Rate limit exceeded (429)."""
    pass

class ExternalBadRequestError(ExternalLLMError):
    """Invalid request (400, 404, 413)."""
    pass

class ExternalUpstreamError(ExternalLLMError):
    """Provider/network error (500, 502, 503, DNS, TLS)."""
    pass

class ExternalTimeoutError(ExternalLLMError):
    """Request timeout."""
    pass

class ExternalUnknownError(ExternalLLMError):
    """Unexpected error (catch-all)."""
    pass
```

**Gateway API Error Mapping:**
```
ExternalAuthError       → 401 AUTH_FAILED
ExternalRateLimitError  → 429 RATE_LIMIT
ExternalBadRequestError → 400 BAD_INPUT
ExternalUpstreamError   → 502 UPSTREAM_DOWN
ExternalTimeoutError    → 408 TIMEOUT
ExternalUnknownError    → 502 UPSTREAM_DOWN
```

---

## 📝 Policy Extension

### trust_policy.json Schema Addition

```json
{
  "version": "2.3.0",
  "revision": 1,
  "clients": { ... },
  "model_allowlist": { ... },
  "budgets": { ... },
  "redaction": { ... },
  
  "external_providers": {
    "openai": {
      "allowed_models": ["gpt-4.1", "gpt-4.1-mini", "gpt-4o"],
      "min_trust_level": 3
    }
    // "anthropic" planned for Sprint-2
  }
}
```

**Policy Validation Rules:**
- `allowed_models`: List of model identifiers (strings)
- `min_trust_level`: Integer 1-5 (clients below this cannot use provider)
- Policy Router checks: Trust Level ≥ min_trust_level AND model in allowed_models

**NOT in Policy (handled via ENV):**
- Provider timeouts → `UPSTREAM_TIMEOUT_S`
- Retry delays → `EXTERNAL_RETRY_DELAYS_MS`
- Cost multipliers (Phase 3)

**Hot-Reload Integration:**
- `external_providers` section is included in PolicyRef hot-reload (5s interval)
- Invalid `external_providers` configuration → old policy remains active, error logged, no crash
- Schema validation enforces: `allowed_models` (list), `min_trust_level` (1-5)
- Downgrade protection: revision must be monotonically increasing

---

## 🔐 Environment Configuration

### .env.example Additions

```bash
# External LLM Providers (WP-5)
OPENAI_API_KEY=sk-...
ANTHROPIC_API_KEY=sk-ant-...

# Upstream Configuration
UPSTREAM_TIMEOUT_S=30
EXTERNAL_RETRY_DELAYS_MS=250,500,1000

# Gateway-wide timeout cap (prevents retry explosion)
GATEWAY_REQUEST_TIMEOUT_S=15
```

**Configuration Priority:**
1. OS environment variables
2. `D:/ai/.env` (repo root)
3. `D:/ai/Gepetto/.env` (system level)
4. `D:/ai/Gepetto/System/gateway/.env.local` (gateway specific)

**Validation:**
- API keys: Must be non-empty strings
- Timeouts: Positive integers, max 300s
- Retry delays: Comma-separated integers, max 5000ms per step, max 5 steps

---

## 🔄 Retry & Timeout Strategy

### Design Principles
1. **Total Request Timeout:** Gateway enforces `GATEWAY_REQUEST_TIMEOUT_S` (default 15s)
2. **Upstream Timeout:** Individual adapter calls timeout at `UPSTREAM_TIMEOUT_S` (default 30s)
3. **Retry Logic:** Exponential backoff within total timeout budget

### Implementation

```python
# Config parsing
retry_delays_ms = parse_env_list("EXTERNAL_RETRY_DELAYS_MS", default=[250, 500, 1000])
gateway_timeout_s = parse_env_int("GATEWAY_REQUEST_TIMEOUT_S", default=15)

# Retry loop (simplified)
async def call_with_retry(adapter, prompt, model, ...):
    start_time = time.time()
    
    for i, delay_ms in enumerate(retry_delays_ms):
        if time.time() - start_time > gateway_timeout_s:
            raise ExternalTimeoutError("Gateway timeout exceeded")
        
        try:
            return await adapter.generate(prompt, model=model, timeout_s=...)
        except (ExternalUpstreamError, ExternalTimeoutError) as e:
            if i == len(retry_delays_ms) - 1:
                raise  # Last attempt failed
            await asyncio.sleep(delay_ms / 1000.0)
```

**Critical:** Retries are **within** gateway timeout, not additive.

---

## 🗄️ Database Schema Extension

### ALTER TABLE trust_log

**Before WP-5 Sprint 1 (Sprint 0 Prep):**

**Note:** Canonical DB for CORDIS is `cordis_v2.db`. All migrations apply to this file; legacy `cordis.db` backups remain untouched.

```sql
-- Backup first
-- cp cordis_v2.db cordis_v2.db.backup-20251117

-- Add metadata column
ALTER TABLE trust_log ADD COLUMN metadata_json TEXT;

-- Update schema version (increment by +1, e.g., 220 → 221)
PRAGMA user_version = <current_version + 1>;
```

### metadata_json Structure (Structured Keys Only)

**Allowed Fields (WP-5):**
```json
{
  "usage_type": "external",          // "local" | "external"
  "provider": "openai",               // "openai" | "anthropic"
  "model": "gpt-4.1-mini",           // Actual model used
  "prompt_tokens": 512,              // Input tokens
  "completion_tokens": 220,          // Output tokens
  "total_tokens": 732,               // Sum
  "error_class": "rate_limit",       // If error occurred
  "retry_count": 2                   // Number of retries before success/failure
}
```

**Forbidden in metadata_json:**
- Prompts or completions (privacy/compliance)
- Raw API responses (use `raw` field in ExternalLLMResponse only in-memory, never persist)
- Client IPs or PII

**Critical:** Audit/trust_log uses **only redacted data**. No raw prompts, no raw responses, no unmasked secrets. Only metadata-level info (provider, model, token counts, error codes).

**Read Logic:**
```python
# If metadata_json is NULL → treat as local request (pre-WP5)
# If metadata_json exists → parse JSON, extract fields
```

---

## 🔒 Redaction Strategy

### Design: Single Pattern Set, Dual Application

**Policy Configuration (Unchanged):**
```json
"redaction": {
  "patterns": [
    "(?i)password",
    "SECRET=.*",
    "sk-[a-zA-Z0-9]{48}",
    "[A-Z]:\\\\.*",
    "/home/.*"
  ]
}
```

**Application Points:**
1. **Request Redaction (Outbound):** Before sending to external LLM
   - Apply patterns to `prompt` field
   - Prevent secrets leaking to external provider

2. **Response Redaction (Inbound):** After receiving from external LLM
   - Apply patterns to `text` field
   - Prevent hallucinated secrets or paths from reaching client

**Phase 3 Extension (if needed):**
```json
"redaction": {
  "request_patterns": [...],  // Outbound-specific
  "response_patterns": [...]  // Inbound-specific
}
```

---

## 💰 Budget Integration

### Design: Shared Token Bucket (Local + External)

**No Separate Budgets:**
- External requests use **same** TokenBudget instance as local requests
- Same reserve/confirm/rollback logic
- Same hourly/daily limits

**Differentiation via Audit:**
- `metadata_json.usage_type = "external"` marks external token usage
- Analytics can filter/aggregate by usage_type

**Future Extension (Phase 3):**
- Cost multipliers (e.g., external = 2× tokens)
- Separate budget pools
- Provider-specific limits

**Critical:** Budget operations must be **atomic** (asyncio.Lock protects reserve/confirm/rollback).

---

## 🧪 Testing Strategy

**CRITICAL RULE: NO LIVE API CALLS**  
All WP-5 tests (unit + integration) use **mocked adapters only**. No live calls to OpenAI/Anthropic APIs are permitted in pytest suite. Real API testing happens manually in dedicated smoke tests only.

---

### Unit Tests (Adapters)

**test_external_chatgpt.py:**
- ✅ Successful generation with valid response parsing
- ✅ 401 → ExternalAuthError
- ✅ 429 → ExternalRateLimitError
- ✅ 400/404/413 → ExternalBadRequestError
- ✅ 500/502/503 → ExternalUpstreamError
- ✅ Timeout → ExternalTimeoutError
- ✅ Network error → ExternalUpstreamError
- ✅ Token counting accuracy

**test_external_claude.py:** (Same structure as ChatGPT)

### Integration Tests (Endpoint)

**Current (Sprint-1):**
- ✅ Happy path: HMAC + Trust + Adapter → Success, `mode="external"`
- ✅ Trust level enforcement (Trust < 3 → 403 FORBIDDEN)
- ✅ Model allowlist enforcement (unlisted model → 403 MODEL_BLOCKED)
- ✅ Provider auto-detect and validation
- ✅ Adapter error mapping to HTTP codes
- ✅ Adapter is fully mocked (no live API calls)

**Target (Sprint-3):**
- Budget reserve/confirm flow
- Budget rollback on adapter error
- Request redaction (secrets removed before external call)
- Response redaction (secrets removed before client return)
- Replay detection (duplicate nonce → 401 REPLAY_DETECTED)
- Invalid HMAC (→ 401 INVALID_SIGNATURE)
- Audit log entry with `metadata_json` populated

**Test Fixtures:**
- Mock adapters (no real API calls)
- Fake policy with external_providers
- Test API keys in .env.test

---

## 📊 Sprint Structure

### Sprint 0 — Prep (Before Sprint 1)

**Goal:** Clean foundation for WP-5

**Tasks:**
1. Stop Gateway + CORDIS
2. Backup `cordis.db` → `cordis.db.backup-20251116`
3. Execute DB migration:
   ```sql
   ALTER TABLE trust_log ADD COLUMN metadata_json TEXT;
   PRAGMA user_version = 221;
   ```
4. Add stub `external_providers` section to `trust_policy.json`:
   ```json
   "external_providers": {}
   ```
5. Update `.env.example` with WP-5 vars
6. Restart Gateway + CORDIS
7. Mini smoke test: 1 local request → verify trust_log write (metadata_json NULL)

**DoD:**
- DB migration successful, backup exists
- Gateway starts cleanly
- Local requests still work (regression check)
- All files committed + tagged `v1.11.1-wp5-prep`

---

### Sprint 1 — Interface + ChatGPT + Endpoint (✅ Completed – 2025-11-18)

**Goal:** First vertical slice (E2E light)

**Deliverables (Achieved):**
1. `adapters/external_base.py`:
   - `ExternalLLMClient` Protocol
   - `ExternalLLMResponse` dataclass
   - Error hierarchy (6 exception types)

2. `adapters/chatgpt_client.py`:
   - Async HTTPX client
   - Retry logic (configurable delays)
   - Error mapping (HTTP codes → exceptions)
   - Token extraction from OpenAI response

3. `api/server.py`:
   - `/v1/external/generate` endpoint (minimal):
     - HMAC + Replay + Allowlist (reuse WP-4)
     - Simple trust check (Trust ≥ 3)
     - Simple model check (model in external_providers.openai.allowed_models)
     - Call adapter (no budget, no redaction yet)
     - Return response

4. `tests/test_external_chatgpt.py`:
   - 7 unit tests (success + 6 error cases)

5. `tests/test_external_endpoint.py`:
   - 2 E2E tests (happy path + auth failure) with mocked adapter

6. Update `trust_policy.json`:
   ```json
   "external_providers": {
     "openai": {
       "allowed_models": ["gpt-4.1-mini"],
       "min_trust_level": 3
     }
   }
   ```

7. Test maintenance (no production logic changed):
   - Updated `test_integration_sprint2.py` for auth mocking & WorkerBeeError signature
   - Updated `test_metrics.py` for histogram → summary migration
   - Adjusted `test_auth.py` and `test_policy.py` for new Policy/allowlist semantics
   - Result: 91/92 tests passing (1 intentionally skipped)

**DoD:**
- All 9 tests passing
- Endpoint responds with `mode="external"`
- No budget or redaction yet (acknowledged gap)
- Commit + tag `v1.11.2-wp5-sprint1`

---

### Sprint 2 — Claude + Endpoint Complete (✅ Completed — 2025-11-18)

**Goal:** Second provider + full adapter selection

**Deliverables (Achieved):**
1. `adapters/claude_client.py`:
   - Anthropic Messages API integration
   - Error mapping (HTTP codes → ExternalLLMClient exceptions)
   - Token extraction from Anthropic response format
   - Retry/timeout/backoff handling

2. `api/server.py` enhancements:
   - **Provider detection:**
     - Explicit `provider` parameter
     - Auto-detect: `gpt-*` → openai, `claude-*` → anthropic
     - Unknown prefix → 400 UNKNOWN_MODEL_PREFIX
   - **Policy checks:**
     - `external_providers[provider].min_trust_level` enforcement
     - `external_providers[provider].allowed_models` validation
   - **Adapter selection:**
     - `get_adapter(provider_name)` returns per-request instance
     - ChatGPTClient() for openai
     - ClaudeClient() for anthropic
   - **Error detail alignment:**
     - Trust level: `TRUST_LEVEL_TOO_LOW` (was: `FORBIDDEN`)
     - Model blocked: `MODEL_BLOCKED` (was: `MODEL_NOT_ALLOWED`)

3. `tests/test_external_claude.py`:
   - 12 unit tests (success + 6 error cases + edge cases)
   - Coverage: auth errors, rate limits, bad requests, upstream errors, timeouts, network errors

4. `tests/test_external_endpoint.py` extension:
   - Expanded to 23 tests total (from 9)
   - Test matrix: OpenAI + Anthropic (mocked)
   - Provider routing validation
   - Policy enforcement tests

5. **Policy v2.3 (external_providers section):**
   ```json
   "external_providers": {
     "openai": {
       "allowed_models": ["gpt-4.1-mini", "gpt-4.1"],
       "min_trust_level": 3
     },
     "anthropic": {
       "allowed_models": ["claude-3.5-sonnet"],
       "min_trust_level": 3
     }
   }
   ```

**Testing Results:**
- Unit tests: 12/12 passing (Claude adapter)
- Endpoint tests: 23/23 passing (1 skipped - HMAC in test_auth.py)
- Gateway regression: **117/118 passing** (1 skipped)
- No WP-4 governance regressions

**DoD:**
- ✅ Both adapters (ChatGPT + Claude) functional
- ✅ `/v1/external/generate` multi-provider routing complete
- ✅ Test suite passing (unit + integration)
- ✅ No WP-4 regressions
- ⏸ Budget/Redaction/Audit deferred to Sprint-3

**Tag:** `v1.11.3-wp5-sprint2`

---

### Sprint 3 — Budget + Redaction + Audit Integration (✅ Completed — 2025-11-19)

**Goal:** Full governance pipeline integration

**Deliverables (Achieved):**

1. **Extended Request Pipeline:**
   ```
   1. Authentication (HMAC + Replay + Allowlist)
   2. Provider Detection
   3. Trust-Level Enforcement
   4. Model Allowlist Check
   5. Outbound Redaction            ← Sprint-3
   6. Budget Reserve (Two-Phase)    ← Sprint-3
   7. Adapter Call (safe_prompt)
   8. Inbound Redaction             ← Sprint-3
   9. Budget Confirm / Rollback     ← Sprint-3
   10. Audit (metadata_json)        ← Sprint-3 enhanced
   ```

2. **Redaction Integration:**
   - Outbound: Applied before Budget Reserve
   - Inbound: Applied before Budget Confirm
   - Uses WP-4 redaction patterns (unchanged)
   - Fields: `prompt` (outbound), `text` (inbound)

3. **Budget Integration (Two-Phase Model):**
   - **Reserve Phase:** After trust/model validation, before adapter call
   - **Confirm Phase:** After successful response with actual token usage
   - **Rollback Phase:** On any adapter error (6 exception handlers)
   - Atomic operations (asyncio.Lock protected)

4. **Audit Enhancement:**
   - Extended `metadata_json` structure:
     ```json
     {
       "usage_type": "external",
       "source": "external",
       "review_candidate": false,
       "provider": "openai|anthropic",
       "model": "...",
       "prompt_tokens": <int>,
       "completion_tokens": <int>,
       "total_tokens": <int>,
       "duration_ms": <int>,
       "retry_count": 0,
       "error_class": "none|auth_error|rate_limit|..."
     }
     ```
   - Lowercase `error_class` values
   - `retry_count` hardcoded to 0 (Phase-3 enhancement)

5. **Exception Handling:**
   - 6 specific handlers (ExternalAuthError, RateLimitError, BadRequestError, UpstreamError, TimeoutError, UnknownError)
   - Generic `Exception` handler for unexpected errors
   - Each handler: rollback → audit → raise HTTP error
   - Consistent error_class mapping

**Testing & Verification:**
- Gateway tests: 117/118 passing (1 skipped - HMAC replay in test_auth.py)
- No WP-4 regressions
- Server startup clean
- Live endpoint: Correct 403 without 500 fallback

**Known Issues Fixed:**
- Budget Manager AsyncMock signature updated
- Exception handling for all 7 error paths
- Lowercase error_class enforcement

**Tag:** `v1.11.4-wp5-sprint3`

---

### Sprint 4 — Final Hardening + Documentation (Planned)

**Goal:** Production readiness & WP-5 completion

**Deliverables:**
1. **Torture Tests:**
   - Replay attack (1000 duplicate nonces)
   - Model allowlist bypass attempts
   - Budget exhaustion under load
   - Timeout edge cases (retry boundary conditions)

2. **Performance:**
   - p95 latency measurement (target: <5s external, <50ms gateway overhead)
   - Concurrent request handling (10 parallel external calls)

3. **Regression:**
   - All WP-4 tests still pass
   - Local queries unaffected
   - CORDIS integration intact

4. **Documentation:**
   - Update Architecture.md (external flow diagram)
   - Update Phase2_Detailed_Spec.md (WP-5 section)
   - Update File_Descriptions.md (new modules)

5. **Final Checks:**
   - Builder: 0 duplicates, component count updated
   - All V1.4 headers present
   - No relative imports

**DoD:**
- All tests passing (117+ total)
- p95 targets met
- No WP-4 regressions
- Documentation updated
- Commit + tag `v1.12.0-wp5-complete`
- M5 Milestone COMPLETE in Status.md

---

## ✅ Definition of Done (WP-5)

WP-5 is complete when:

### Technical
- [ ] Both adapters (ChatGPT + Claude) functional
- [ ] `/v1/external/generate` fully implemented
- [ ] 30+ tests passing (unit + integration)
- [ ] No WP-4 regressions
- [ ] Gateway/WorkerBee/CORDIS process external requests end-to-end

### Governance
- [ ] Budget reserve/confirm/rollback working
- [ ] Redaction applied bidirectionally
- [ ] Trust level enforcement active
- [ ] Model allowlist enforced
- [ ] Audit trail with metadata_json

### Quality
- [ ] All new files have V1.4 headers
- [ ] No relative imports introduced
- [ ] Policy hot-reload works for external_providers
- [ ] Builder clean (0 duplicates)
- [ ] p95 latency <5s external, <50ms gateway overhead

### Documentation
- [ ] Architecture.md updated (external flow diagram)
- [ ] Phase2_Detailed_Spec.md updated (WP-5 section)
- [ ] File_Descriptions.md updated (new modules)
- [ ] Status.md updated: "WP-5 Complete (External LLM Adapters)"

---

## Sprint-3 — Budget, Redaction & Audit Integration

**Status:** Design Complete, Implementation Pending  
**Version:** Final Consolidated (ChatGPT + Claude Adjustments)  
**Dependencies:** Gateway v1.11.3, Policy v2.2, Redaction Layer (WP-4), Budget Engine (WP-4), Audit Writer v0.1

---

### 1. Objective

Extend Phase-2 governance guarantees (budget, redaction, audit) to all external LLM requests performed through:

```
POST /v1/external/generate
```

This endpoint must behave identically to `/v1/local/query` regarding:

* Token budget enforcement
* Redaction of prompts/responses
* Audit & metadata generation
* Error-class consistency
* Future extensibility (Phase-3 requirements)

Streaming and new providers remain out of scope.

---

### 2. Required Behaviour

#### 2.1 Budget Enforcement (Two-Phase Model)

##### 2.1.1 Reserve Phase (Before External Request)

Reserve must occur **after** trust/model validation and **before** calling the external adapter.

**Reservation amount:**

```python
reserve_amount = min(
    req.max_tokens or policy.external_providers[provider].default_max_tokens,
    policy.budgets[client].max_tokens_per_request
)
```

**Rules:**

* Over-reservation must be avoided.
* If reserve fails → return `HTTP 429 BUDGET_EXCEEDED`.
* This mirrors the WorkerBee/local-query governance path.

##### 2.1.2 Confirm Phase (After Successful Response)

Apply normalized external token usage:

```python
response.prompt_tokens
response.completion_tokens
response.total_tokens
```

Budget Engine performs:

```python
confirm(client_id, prompt_tokens, completion_tokens)
```

##### 2.1.3 Rollback Phase (On Errors)

On any adapter-level error:

```python
rollback(client_id)
```

Rollback must occur exactly once and before raising the mapped exception.

---

#### 2.2 Redaction (Outbound & Inbound)

##### 2.2.1 Outbound Redaction (Always On)

Outbound redaction is **immutable** in Sprint-3:

* Applies to all trust levels (1–5)
* No bypass, no override
* All outbound prompts to external LLMs must pass through the existing WP-4 redaction layer

**Critical Sequence:** Redaction occurs **before** Budget Reserve (fails fast if redaction crashes).

Redacted prompt is the one forwarded to the external provider.

##### 2.2.2 Inbound Redaction

Before audit/logging or response delivery:

* Apply redaction to `response.text`
* Ensure hallucinated sensitive data cannot re-enter the system

##### 2.2.3 Persistence Guarantees

* No raw prompts/responses may be written to disk
* Audit and JSONL sinks must store only redacted content
* Memory-only raw copies are allowed but must remain transient

---

#### 2.3 Audit & Metadata

##### 2.3.1 Required metadata_json fields

Each external LLM call must produce the following fields:

```json
{
  "usage_type": "external",
  "source": "external",
  "review_candidate": false,
  "provider": "<openai|anthropic>",
  "model": "<model-name>",
  "prompt_tokens": <int>,
  "completion_tokens": <int>,
  "total_tokens": <int>,
  "duration_ms": <int>,
  "retry_count": <int>,
  "error_class": "<enum>"
}
```

##### 2.3.2 Error-Class Taxonomy (FINAL)

Allowed values:

```
auth_error
rate_limit
timeout
upstream_error
bad_request
unknown
none
```

Mapping must be consistent across all adapters.

##### 2.3.3 Future-Proofing (Phase-3 Prep)

The following fields are added but do not participate in logic:

* `source`: `"external"` (WP-5 Sprint-3 hardcoded)
* `review_candidate`: always `false` in WP-5

Purpose:

* Enables Phase-3 Review Loop analytics
* Zero logic impact during Phase-2

**Retry Count Handling (Sprint-3):**
- `retry_count` hardcoded to `0` in audit
- Adapter-internal retries not exposed to endpoint
- Phase 3: Enhance ExternalLLMResponse with retry tracking

---

#### 2.4 Endpoint Flow (Canonical)

```
Client → Gateway  
→ HMAC + Replay + Allowlist  
→ Trust-Level enforcement  
→ External model allowlist  
→ Redaction (outbound)  
→ Budget Reserve  
→ External Adapter Call  
→ Redaction (inbound)  
→ Budget Confirm / Rollback  
→ Audit Write  
→ Response Delivery
```

---

### 3. Pseudo-Code (Canonical Implementation)

```python
async def external_generate(req: ExternalRequest, client_id: str):
    validate_hmac(...)
    validate_replay(...)
    validate_allowlist(client_id)

    trust = policy.get_trust_level(client_id)
    validate_external_allowed(trust, req.provider)
    validate_model(req.provider, req.model)

    # Outbound Redaction (BEFORE Budget Reserve)
    safe_prompt = redact(req.prompt)

    # Budget Reserve
    requested_tokens = req.max_tokens or policy.external_providers[req.provider].default_max_tokens
    reserve_amount = min(requested_tokens, policy.budgets[client_id].max_tokens_per_request)
    budget.reserve(client_id, reserve_amount)

    start_ts = now()
    retry_count = 0  # Sprint-3: Always 0 (adapter-internal retries not exposed)

    try:
        response = await adapter.generate(
            prompt=safe_prompt,
            model=req.model,
            max_tokens=req.max_tokens,
            temperature=req.temperature,
            timeout_s=UPSTREAM_TIMEOUT_S
        )

        duration = ms_since(start_ts)

        # Budget Confirm
        budget.confirm(
            client_id,
            prompt_tokens=response.prompt_tokens,
            completion_tokens=response.completion_tokens
        )

        # Inbound Redaction
        safe_text = redact(response.text)

        # Audit
        audit.write({
            "usage_type": "external",
            "source": "external",
            "review_candidate": False,
            "provider": req.provider,
            "model": response.model,
            "prompt_tokens": response.prompt_tokens,
            "completion_tokens": response.completion_tokens,
            "total_tokens": response.total_tokens,
            "duration_ms": duration,
            "retry_count": retry_count,
            "error_class": "none"
        })

        return safe_text

    except ExternalLLMError as exc:
        budget.rollback(client_id)
        audit.write({
            "usage_type": "external",
            "source": "external",
            "review_candidate": False,
            "provider": req.provider,
            "model": req.model,
            "error_class": classify(exc),
            "retry_count": retry_count
        })
        raise map_to_http_error(exc)
```

---

### 4. Required Test Coverage

#### 4.1 Budget Tests

* Reserve → Confirm flow
* Reserve → Rollback flow
* Insufficient budget → `HTTP 429`
* Local-query budget behaviour must remain unchanged (regression test)

#### 4.2 Redaction Tests

* Outbound prompt always redacted
* Inbound response always redacted
* Audit sink contains only redacted data
* No raw content in persisted files (Mocked JSONL/AuditWriter)

#### 4.3 Audit Tests

* metadata_json contains all required fields
* `source == "external"`
* `review_candidate == false`
* error_class consistent
* duration_ms present
* retry_count present (always 0)
* provider/model fields correct

#### 4.4 Endpoint Integration Tests

* Happy path: correct token accounting
* Error path: rollback executed
* External adapter errors mapped correctly
* No regression of local endpoints (117/118 must remain passing)

---

### 5. Non-Goals (Explicit)

* No streaming
* No new providers
* No Phase-3 abstractions
* No changes to WorkerBee
* No DB migrations
* No new Epoptis functionality
* No model switching based on errors
* No rewrite of Policy engine
* No cloud cost logic

---

### 6. Completion Criteria

Sprint-3 is complete when:

* Code changes compile
* All existing tests still pass (117/118, 1 skipped intentionally)
* New tests for: budget, redaction, audit all pass
* External happy paths unchanged
* No raw prompts leaked in logs/audit
* Audit events contain new `source` + `review_candidate` fields
* Error classes fully normalized

**Tag recommendation:**

```
v1.11.4-wp5-sprint3
```

---

## Sprint-4/5 — Optional Hardening Enhancements (Planned)

**Status:** Backlog (nicht blockierend für M5 completion)

### 1. Audit Field: `source`

**Definition:**
```json
{
  "source": "local" | "external"
}
```

**Beschreibung:**
- Kennzeichnet Herkunft des Audit-Events eindeutig
- `"local"`: WorkerBee/LCC-Pfad (Ollama)
- `"external"`: External-LLM-Pfad (OpenAI, Anthropic)

**Zweck:**
- Erleichtert spätere Analyse in Phase 3 (Review Loop Tracking)
- Kein Einfluss auf bestehende Logik oder Tests
- Rein telemetrisch

**Implementation:**
```python
audit.write({
    "source": "external",  # Neu
    "usage_type": "external",
    "provider": "openai",
    ...
})
```

---

### 2. Audit Field: `review_candidate`

**Definition:**
```json
{
  "review_candidate": false
}
```

**Beschreibung:**
- Boolean-Flag für potenzielle Cloud-Review-Loop-Kandidaten
- **WP-5:** Immer `false` (keine aktive Nutzung)
- **Phase 3:** LCC setzt `true` bei niedrigem Confidence Score

**Zweck:**
- Vorbereitung für Phase 3 Confidence-basierte Routing
- Telemetrie-Basis für Epoptis v2
- Keine Entscheidungslogik in WP-5

**Implementation:**
```python
audit.write({
    "review_candidate": False,  # Neu, immer False in WP-5
    "source": "external",
    ...
})
```

---

### 3. Error-Class Taxonomy (External LLMs)

**Verbindliches Set für `metadata_json.error_class`:**

```
auth_error      # 401, 403 (Invalid API key)
rate_limit      # 429 (Quota exceeded)
timeout         # Request timeout
upstream_error  # 500, 502, 503, network errors
bad_request     # 400, 404, 413 (Invalid request)
unknown         # Unexpected errors
none            # Success (no error)
```

**Mapping zu ExternalLLMError Hierarchy:**

| Exception Type | error_class |
|----------------|-------------|
| ExternalAuthError | auth_error |
| ExternalRateLimitError | rate_limit |
| ExternalTimeoutError | timeout |
| ExternalUpstreamError | upstream_error |
| ExternalBadRequestError | bad_request |
| ExternalUnknownError | unknown |
| (Success) | none |

**Zweck:**
- Einheitliche Fehlerklassifikation über alle Provider
- Stabile Grundlage für Phase 3 Loop-Analysen
- Konsistenz mit Sprint-2 Error Handling

**Implementation:**
```python
def classify_error(exc: ExternalLLMError) -> str:
    """Map exception to error_class for audit."""
    mapping = {
        ExternalAuthError: "auth_error",
        ExternalRateLimitError: "rate_limit",
        ExternalTimeoutError: "timeout",
        ExternalUpstreamError: "upstream_error",
        ExternalBadRequestError: "bad_request",
        ExternalUnknownError: "unknown",
    }
    return mapping.get(type(exc), "unknown")
```

---

### Sprint-4/5 Implementation Notes

**Kritisch:**
- **Keine Logikänderungen** an bestehenden Endpoints
- **Keine neuen Tests** erforderlich (nur Audit-Enrichment)
- **Kein Breaking Change** für existierende Clients
- **Optional:** Kann übersprungen werden wenn Sprint-3 M5 abschließt

**DoD (wenn implementiert):**
- Audit-Events enthalten `source` + `review_candidate`
- Error-Class Mapping ist konsistent dokumentiert
- Keine Regressionen in 117/118 Tests

---

## ⚠️ Risks & Mitigation

| Risk | Impact | Mitigation |
|------|--------|------------|
| External API failures block local WorkerBee | High | Timeouts + retries + fallback to local |
| Inconsistent JSON formats across providers | Medium | Robust parsing + error handling |
| Token budget misconfigured | High | Tests + validation + alerts |
| Redaction gaps (privacy leak) | Critical | Pattern coverage + tests + audit |
| Policy drift (code vs config) | Medium | Schema validation + tests |
| ENV discovery fails | Medium | Hierarchical fallback + validation |
| HMAC/Replay bypassed | Critical | Maintain WP-4 strictness + tests |

---

## 📚 Dependencies

**Prerequisites:**
- WP-4 Complete (Gateway v1.11.0)
- trust_policy.json v2.2
- CORDIS trust_log schema 2.2
- Builder clean

**External:**
- OpenAI API access (API key required)
- Anthropic API access (API key required)
- Network connectivity

---

**Maintainer:** Mirko Kubin  
**Created:** 2025-11-16  
**Status:** Active (Post-Sprint-3)  
**Current Position:** Sprint-3 completed, Sprint-4 planning  
**Tag:** v1.11.4-wp5-sprint3
