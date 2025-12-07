---
Header_Standard: "V1.4"
Title: "WP-2.2 Spec - Backend Orchestration Layer"
DocType: "Spec"
System: "Gepetto"
Component: "Gepetto.Router.Orchestration"
FilePath: "workspace/WP-2.2-Spec.md"
Layer: "Orchestration"
C4_Level: "Container"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Draft"
Summary: >
  Phase 2.2 introduces backend abstraction via backends.yaml and BackendRegistry.
  Transforms Router from simple proxy to orchestrator with health monitoring,
  failover capability, and telemetry logging (Epoptis-ready).
DocID: "wp220001spec0000000000000000001"
Visibility: "Visible"
Version: "1.0.0"
Created_Date: "2025-12-07"

Calls:
  - "Gepetto.Router.Service"
  - "Gepetto.Router.Adapters"
  - "Gepetto.Router.SGLang"

DependsOn:
  - "pip:fastapi@0.109.0"
  - "pip:httpx@0.26.0"
  - "pip:pyyaml@6.0.1"
  - "service:Ollama.Server"
  - "service:SGLang.Server"
---

# WP-2.2 Spec – Backend Orchestration Layer

**Version:** v1.0.0  
**Status:** Review  
**Phase:** 2.2  
**Predecessor:** Phase 2.1.b (SG-Lang Integration)

---

## 1. Objective

Phase 2.2 transforms the Router from a simple proxy to an **orchestrator**:

**Before (2.1.a/b):**
```
Engine → endpoint (hardcoded) → Adapter → Model
```

**After (2.2):**
```
Engine → Backend (registry) → Adapter → Model
```

**Benefits:**
- Clean separation: "what" (engine) vs "where" (backend)
- Multi-machine ready (Spark, Laptop, Cloud)
- Health monitoring with failover
- Telemetry foundation for Epoptis

---

## 2. In Scope

### 2.1 backends.yaml Introduction

New configuration file defining physical backends:

```yaml
# ~/gepetto-spark/router/backends.yaml

backends:
  spark_ollama:
    type: ollama
    host: http://127.0.0.1
    port: 11434
    enabled: true

  spark_sglang:
    type: sglang
    host: http://127.0.0.1
    port: 9000
    enabled: true

  # Future backends (disabled for now)
  laptop_ollama:
    type: ollama
    host: http://laptop.local
    port: 11434
    enabled: false

  cloud_openai:
    type: openai
    base_url: https://api.openai.com
    api_key_env: OPENAI_API_KEY
    enabled: false

# Centralized health policy (applies to all backends)
health_policy:
  timeout_s: 5
  retries: 2
  retry_backoff_ms: 200
  health_ttl_s: 30
  max_failures: 3
```

### 2.2 engines.yaml Refactor

Engines reference backends instead of direct endpoints:

```yaml
# ~/gepetto-spark/router/engines.yaml (v2.2 format)

engines:
  local_worker_small:
    backend: spark_ollama
    model: deepseek-coder-v2:16b
    max_context: 16384
    description: "Fast coding assistant"
    tags: [coding, worker, fast]
    enabled: true

  local_worker_heavy:
    backend: spark_ollama
    model: qwen3-coder:30b
    max_context: 32768
    description: "Heavy coding assistant"
    tags: [coding, worker, heavy]
    enabled: true

  local_thinker:
    backend: spark_ollama
    model: deepseek-r1:32b
    max_context: 32768
    description: "Reasoning model"
    tags: [reasoning, thinker]
    enabled: true

  local_thinker_heavy:
    backend: spark_ollama
    model: deepseek-r1:70b
    max_context: 32768
    description: "Heavy reasoning model"
    tags: [reasoning, thinker, heavy]
    enabled: true

  local_architect:
    backend: spark_sglang
    model: deepseek-v2.5:32b
    max_context: 32768
    description: "DeepSeek V2.5 architect"
    tags: [architecture, reasoning]
    fallback_backend: spark_ollama
    fallback_model: deepseek-r1:70b
    enabled: true

presets:
  code_review: local_worker_heavy
  quick_question: local_worker_small
  architecture: local_architect
  refactor: local_worker_heavy
  debug: local_worker_small
```

### 2.3 BackendRegistry

New class managing backend lifecycle:

```python
class BackendRegistry:
    def __init__(self, config_path: str):
        self.backends: Dict[str, BackendConfig] = {}
        self.health_cache: Dict[str, HealthStatus] = {}
        self.health_policy: HealthPolicy = None
        self.reload(config_path)
    
    def resolve(self, backend_id: str) -> BackendConfig
    def get_adapter(self, backend_id: str) -> BaseAdapter
    def health_check(self, backend_id: str) -> HealthStatus
    def health_check_all(self) -> Dict[str, HealthStatus]
```

### 2.4 Health Check Strategy

**State Machine:**
```
UP → (timeout/error) → DEGRADED → (max_failures reached) → DOWN
DOWN → (TTL expires) → probe → UP/DOWN
```

**Health Status Values:**
| Status | Meaning | Failover Behavior |
|--------|---------|-------------------|
| `up` | Backend responding normally | Use primary |
| `degraded` | Slow/partial response | **Use primary (NO failover)** |
| `down` | Not responding | Trigger failover if configured |

**CRITICAL:** Failover triggers ONLY on `down`, NOT on `degraded`.

### 2.5 Failover Logic

Engines can specify fallback:

```yaml
local_architect:
  backend: spark_sglang
  fallback_backend: spark_ollama
  fallback_model: deepseek-r1:70b
```

**Behavior:**
1. Check primary backend health
2. If `up` or `degraded` → use primary
3. If `down` and `fallback_backend` configured → try fallback once
4. Response includes `backend_used` field
5. Fallback failure → return clear error

**Circuit Breaker:**
- Opens after `max_failures` consecutive failures
- Stays open for `health_ttl_s` seconds
- Then attempts single probe request

### 2.6 /api/capabilities Endpoint

New endpoint aggregating system state:

```json
GET /api/capabilities

{
  "status": "healthy",
  "timestamp": "2025-12-07T12:00:00Z",
  "backends": {
    "spark_ollama": {
      "status": "up",
      "type": "ollama",
      "models": ["deepseek-coder-v2:16b", "qwen3-coder:30b", ...],
      "latency_ms": 15,
      "last_check": "2025-12-07T11:59:45Z"
    },
    "spark_sglang": {
      "status": "up",
      "type": "sglang",
      "models": ["deepseek-v2.5:32b"],
      "latency_ms": 80,
      "last_check": "2025-12-07T11:59:50Z"
    }
  },
  "engines": [
    {
      "id": "local_worker_small",
      "backend": "spark_ollama",
      "model": "deepseek-coder-v2:16b",
      "available": true
    }
  ],
  "health_policy": {
    "timeout_s": 5,
    "health_ttl_s": 30
  }
}
```

### 2.7 Telemetry Logging (Epoptis-Ready)

Optional JSON Lines logging for future Epoptis integration:

```yaml
# In router config
telemetry:
  enabled: true
  logfile: ~/gepetto-spark/logs/router_telemetry.jsonl
```

**Log Entry Format:**
```json
{
  "timestamp": "2025-12-07T12:00:00.000Z",
  "session_id": "abc123-def456",
  "session_hash": "sha256:a1b2c3d4...",
  "engine_id": "local_architect",
  "backend_id": "spark_sglang",
  "backend_used": "spark_sglang",
  "fallback_triggered": false,
  "model": "deepseek-v2.5:32b",
  "tokens_in": 150,
  "tokens_out": 500,
  "tokens_total": 650,
  "latency_ms": 12500,
  "first_token_ms": 2300,
  "status": "success",
  "error": null
}
```

**Fields Added (v1.0):**
- `session_hash`: SHA256 of session_id (for privacy-safe correlation)
- `fallback_triggered`: Boolean indicating if fallback was used
- `error`: Error message if status != "success"

---

## 3. Out of Scope

| Item | Reason |
|------|--------|
| UI changes | UI can optionally use `/api/capabilities` |
| Load balancing | Simple failover only, no weighted distribution |
| Epoptis DB integration | Only file logging, DB comes in 2.5+ |
| Cloud API integration | Config prepared, implementation later |
| Multi-user / Auth | Phase 2.5+ |

---

## 4. Work Packages

### WP-2.2-1: Config Refactor

**Goal:** Introduce `backends.yaml`, migrate `engines.yaml`.

**Tasks:**
1. Create `backends.yaml` with Spark backends
2. Add centralized `health_policy` section
3. Refactor `engines.yaml` to use `backend` field
4. Write migration documentation
5. Update config loader in Router

**Acceptance:**
- [ ] Router starts with new config format
- [ ] `/api/models` shows engines with backend info
- [ ] Hot-reload works for both files
- [ ] Health policy loaded correctly

### WP-2.2-2: BackendRegistry Implementation

**Goal:** Central registry for backend management.

**Tasks:**
1. Implement `BackendRegistry` class
2. Implement health status enum (up/degraded/down)
3. Add health check caching (TTL-based)
4. Implement `resolve()` and `get_adapter()`
5. Integrate with existing adapters

**Acceptance:**
- [ ] Registry loads backends from config
- [ ] Health checks are cached correctly
- [ ] Status transitions work (up → degraded → down)
- [ ] Adapters selected by backend type

### WP-2.2-3: Capabilities Endpoint

**Goal:** Aggregated system status for UI/monitoring.

**Tasks:**
1. Implement `/api/capabilities` endpoint
2. Aggregate backend health from registry
3. Include engine availability status
4. Add health policy info
5. Add timestamp and metadata

**Acceptance:**
- [ ] Endpoint returns valid JSON
- [ ] Backend status reflects actual health
- [ ] Engine availability accurate
- [ ] Health policy visible

### WP-2.2-4: Failover Logic

**Goal:** Graceful degradation when backends fail.

**Tasks:**
1. Add `fallback_backend` support to engine config
2. Implement failover in `/api/chat` (only on `down`)
3. Add `backend_used` and `fallback_triggered` to response
4. Test with simulated backend failure

**Acceptance:**
- [ ] Failover triggers only when primary is `down`
- [ ] `degraded` status does NOT trigger failover
- [ ] Response indicates which backend was used
- [ ] Clear error if all backends fail

### WP-2.2-5: Telemetry Logging

**Goal:** Foundation for Epoptis integration.

**Tasks:**
1. Add telemetry config section
2. Implement JSON Lines writer
3. Add `session_hash` generation (SHA256)
4. Log all chat requests with metadata
5. Add log rotation consideration

**Acceptance:**
- [ ] Telemetry file created when enabled
- [ ] Each request logged with full metadata
- [ ] `session_hash` included for privacy
- [ ] File format valid JSON Lines

---

## 5. Acceptance Criteria (Phase 2.2 Complete)

- [ ] `backends.yaml` defines all backends with health policy
- [ ] `engines.yaml` uses backend references
- [ ] BackendRegistry manages all backends
- [ ] Health status includes up/degraded/down
- [ ] `/api/capabilities` returns aggregated status
- [ ] Health checks work with TTL caching
- [ ] Failover works ONLY when primary is `down`
- [ ] Telemetry logging operational with session_hash
- [ ] All existing functionality preserved

---

## 6. Architecture After 2.2

```
┌─────────────────────────────────────────────────────────────┐
│                         Router                               │
│                                                              │
│  ┌──────────────┐    ┌──────────────┐    ┌──────────────┐  │
│  │ engines.yaml │───▶│BackendRegistry│───▶│   Adapters   │  │
│  └──────────────┘    └──────────────┘    └──────────────┘  │
│          │                  │                    │          │
│          │           ┌──────────────┐            │          │
│          │           │backends.yaml │            │          │
│          │           │+ health_policy│           │          │
│          │           └──────────────┘            │          │
│          ▼                  ▼                    ▼          │
│  ┌─────────────────────────────────────────────────────┐   │
│  │                    /api/chat                         │   │
│  │  1. Resolve engine → backend                        │   │
│  │  2. Check health (cached, TTL-based)                │   │
│  │  3. If DOWN and fallback configured → try fallback  │   │
│  │  4. Get adapter for backend type                    │   │
│  │  5. Execute request                                 │   │
│  │  6. Log telemetry (with session_hash)               │   │
│  └─────────────────────────────────────────────────────┘   │
│                                                              │
│  Endpoints:                                                  │
│  • GET  /api/health       (existing, enhanced)              │
│  • GET  /api/models       (existing, enhanced)              │
│  • GET  /api/capabilities (NEW)                             │
│  • POST /api/chat         (existing, enhanced)              │
└─────────────────────────────────────────────────────────────┘
         │                           │
         ▼                           ▼
┌─────────────────┐         ┌─────────────────┐
│   spark_ollama  │         │   spark_sglang  │
│   :11434        │         │   :9000         │
│                 │         │                 │
│  • 16B coder    │         │  • V2.5 32B     │
│  • 30B coder    │         │                 │
│  • 32B R1       │         │                 │
│  • 70B R1       │         │                 │
└─────────────────┘         └─────────────────┘
```

---

## 7. Timeline Estimate

| WP | Effort | Dependencies |
|----|--------|--------------|
| WP-2.2-1 | 1 day | Phase 2.1b complete |
| WP-2.2-2 | 1-2 days | WP-2.2-1 |
| WP-2.2-3 | 0.5 day | WP-2.2-2 |
| WP-2.2-4 | 1 day | WP-2.2-2 |
| WP-2.2-5 | 0.5 day | WP-2.2-2 |

**Total:** ~4-5 days

---

## 8. Risks & Mitigations

| Risk | Impact | Mitigation |
|------|--------|------------|
| Config migration breaks existing setup | High | Maintain backward compatibility, migration docs |
| Health check overhead | Low | TTL caching, lazy checks |
| Failover complexity | Medium | Start simple, one fallback only, clear rules |
| Telemetry file growth | Low | Document rotation, keep format simple |
| Degraded vs Down confusion | Medium | Clear documentation, explicit behavior |

---

## 9. Future Considerations (Post-2.2)

| Item | Phase |
|------|-------|
| Epoptis DB integration | 2.5+ |
| Cloud backend activation | 2.5+ |
| Load balancing policies | 3.0+ |
| Multi-user / Auth | 2.5+ |
| UI dynamic engine loading | 2.3 or 2.5 |
| Automatic GPU coordination | 3.0+ |

---

**Maintainer:** Mirko Kubin  
**Last Updated:** 2025-12-07  
**Predecessor:** Phase 2.1.b  
**Successor:** Phase 2.5 (Epoptis Integration)
