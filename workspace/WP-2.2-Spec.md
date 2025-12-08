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
  engine-to-engine failover, and telemetry logging (Epoptis-ready).
  Implements BackendClient protocol from Phase 2.1b for future extensibility.
DocID: "wp220001spec0000000000000000001"
Visibility: "Visible"
Version: "1.1.0"
Created_Date: "2025-12-07"

Calls:
  - "Gepetto.Router.Service"
  - "Gepetto.Router.Adapters"

DependsOn:
  - "pip:fastapi@0.109.0"
  - "pip:httpx@0.26.0"
  - "pip:pyyaml@6.0.1"
  - "service:Ollama.Server"
---

# WP-2.2 Spec – Backend Orchestration Layer

**Version:** v1.1.0  
**Status:** Review  
**Phase:** 2.2  
**Predecessor:** Phase 2.1.b (Engine Stabilization & Backend Preparation)

---

## 1. Objective

Phase 2.2 transforms the Router from a simple proxy to an **orchestrator**:

**Before (2.1.a/b):**
```
Engine → endpoint (hardcoded) → Adapter → Model
```

**After (2.2):**
```
Engine → Backend (registry) → BackendClient → Model
```

**Benefits:**
- Clean separation: "what" (engine) vs "where" (backend)
- Multi-machine ready (Spark, Laptop, Cloud)
- Health monitoring with engine-to-engine failover
- Telemetry foundation for Epoptis
- **Backend-neutral architecture** (prepared for SG-Lang, TensorRT-LLM, vLLM, NIM)

---

## 2. Backend-Neutrality Principle

> **CRITICAL DESIGN CONSTRAINT (from WP-2.1b):**
> All modules must treat backends as **pluggable runtime units**. No code may assume Ollama-specific behavior without going through the `BackendClient` abstraction.

### 2.1 Implementation Strategy

Phase 2.2 implements **only `OllamaClient`**, but the architecture supports any backend type:

| Backend Type | Protocol | Phase 2.2 Status |
|--------------|----------|------------------|
| `ollama` | HTTP/REST | ✅ Implemented |
| `sglang` | HTTP/REST | 📋 Schema only (validated, parked) |
| `trt_llm` | gRPC | 📋 Schema only |
| `vllm` | HTTP/REST | 📋 Schema only |
| `nim` | HTTP/REST | 📋 Schema only |

### 2.2 Backend-Neutrality Checklist

Apply to all Phase 2.2 modules:

- [ ] No hardcoded URLs, ports, or paths (use `backends.yaml`)
- [ ] No `if backend_type == "ollama"` branches in core logic
- [ ] All backend interaction via `BackendClient` protocol
- [ ] Health queries use generic `HealthStatus` structure
- [ ] Telemetry uses `backend_type` field, not specific names
- [ ] Capabilities discovered via `BackendCapabilities`, not assumed

---

## 3. In Scope

### 3.1 backends.yaml Introduction

New configuration file defining physical backends:

```yaml
# ~/gepetto-spark/router/config/backends.yaml

backends:
  spark_ollama:
    type: ollama
    protocol: http
    host: 127.0.0.1
    port: 11434
    status: active
    health_endpoint: /api/tags
    chat_endpoint: /api/chat
    timeout_seconds: 300
    capabilities:
      streaming: true
      tool_calls: false
      max_context: 128000

  # Future backends (validated but not deployed)
  # spark_sglang:
  #   type: sglang
  #   protocol: http
  #   host: 127.0.0.1
  #   port: 9000
  #   status: planned
  #   health_endpoint: /health
  #   chat_endpoint: /v1/chat/completions
  #   capabilities:
  #     streaming: true
  #     supports_batching: true

  # spark_trt:
  #   type: trt_llm
  #   protocol: grpc
  #   host: 127.0.0.1
  #   port: 50051
  #   status: planned

  # laptop_ollama:
  #   type: ollama
  #   host: laptop.local
  #   port: 11434
  #   status: planned

# Centralized health policy (applies to all backends)
health_policy:
  timeout_s: 5
  retries: 2
  retry_backoff_ms: 200
  health_ttl_s: 30
  max_failures: 3
```

### 3.2 engines.yaml Refactor

Engines reference backends instead of direct endpoints:

```yaml
# ~/gepetto-spark/router/config/engines.yaml (v2.2 format)

engines:
  local_worker_small:
    backend: spark_ollama
    model: deepseek-coder-v2:16b
    max_context: 16384
    description: "Fast coding assistant"
    role: worker
    tags: [coding, worker, fast]
    enabled: true

  local_worker_heavy:
    backend: spark_ollama
    model: qwen3-coder:30b
    max_context: 32768
    description: "Heavy coding assistant"
    role: worker
    tags: [coding, worker, heavy]
    enabled: true

  local_thinker:
    backend: spark_ollama
    model: deepseek-r1:32b
    max_context: 32768
    description: "Reasoning model"
    role: thinker
    tags: [reasoning, thinker]
    enabled: true

  local_thinker_qwen:
    backend: spark_ollama
    model: qwen2.5:32b
    max_context: 32768
    description: "Reasoning model (Qwen)"
    role: thinker
    tags: [reasoning, thinker, qwen]
    enabled: true

  local_thinker_heavy:
    backend: spark_ollama
    model: deepseek-r1:70b
    max_context: 32768
    description: "Heavy reasoning model"
    role: thinker
    tags: [reasoning, thinker, heavy]
    # Engine-to-engine failover (within same backend)
    fallback_engine: local_thinker
    enabled: true

  local_architect:
    backend: spark_ollama
    model: qwen2.5:72b-instruct
    max_context: 32768
    description: "Architecture and planning"
    role: architect
    tags: [architecture, planning, heavy]
    # Engine-to-engine failover (different model, same backend)
    fallback_engine: local_thinker_heavy
    enabled: true

presets:
  code_review: local_worker_heavy
  quick_question: local_worker_small
  architecture: local_architect
  refactor: local_worker_heavy
  debug: local_worker_small
```

**Key Change:** Failover is now **engine-to-engine** (e.g., `local_architect` → `local_thinker_heavy`), not backend-to-backend. This makes more sense for single-backend deployments.

### 3.3 BackendRegistry

Implements the `BackendClient` protocol from WP-2.1b:

```python
class BackendRegistry:
    """
    Central registry for backend management.
    Implements BackendClient protocol for each backend type.
    """
    
    def __init__(self, config_path: str):
        self.backends: Dict[str, BackendConfig] = {}
        self.clients: Dict[str, BackendClient] = {}
        self.health_cache: Dict[str, HealthStatus] = {}
        self.health_policy: HealthPolicy = None
        self.reload(config_path)
    
    def get_client(self, backend_id: str) -> BackendClient:
        """
        Returns BackendClient for the specified backend.
        Client type determined by backend's 'type' field.
        """
        ...
    
    def resolve_engine(self, engine_id: str) -> tuple[BackendClient, str]:
        """
        Resolves engine to (client, model_name).
        Handles failover if primary engine unavailable.
        """
        ...
    
    def health_check(self, backend_id: str) -> HealthStatus:
        """Uses cached result if within TTL."""
        ...
    
    def health_check_all(self) -> Dict[str, HealthStatus]:
        """Check all enabled backends."""
        ...
```

**Phase 2.2 Implementation:**
- `OllamaClient` implementing `BackendClient` protocol
- Other client types return `NotImplementedError` with helpful message

### 3.4 Health Check Strategy

**State Machine:**
```
HEALTHY → (timeout/error) → DEGRADED → (max_failures) → UNHEALTHY
UNHEALTHY → (TTL expires) → probe → HEALTHY/UNHEALTHY
```

**Health Status Values (from WP-2.1b):**

| Status | Meaning | Failover Behavior |
|--------|---------|-------------------|
| `healthy` | Backend responding normally | Use primary engine |
| `degraded` | Slow/partial response | Use primary engine (NO failover) |
| `unhealthy` | Not responding | Trigger engine failover if configured |

**CRITICAL:** Failover triggers ONLY on `unhealthy`, NOT on `degraded`.

### 3.5 Failover Logic (Engine-to-Engine)

**Important Change:** Failover is between **engines**, not backends. This is more appropriate for single-backend deployments.

```yaml
local_architect:
  backend: spark_ollama
  model: qwen2.5:72b-instruct
  fallback_engine: local_thinker_heavy  # Different model on SAME backend
```

**Behavior:**
1. Check primary engine's backend health
2. If `healthy` or `degraded` → use primary engine
3. If `unhealthy` → check if `fallback_engine` configured
4. Try fallback engine (may be different model on same or different backend)
5. Response includes `engine_used` and `fallback_triggered` fields
6. If all options exhausted → return clear error

**Why Engine-to-Engine?**
- Single-backend deployment (only `spark_ollama` active)
- Allows graceful degradation to smaller/faster models
- Simpler mental model: "if 72B is busy, use 70B"
- Backend-to-backend failover still possible in future (multi-machine)

### 3.6 /api/capabilities Endpoint

New endpoint aggregating system state:

```json
GET /api/capabilities

{
  "status": "healthy",
  "timestamp": "2025-12-08T12:00:00Z",
  "backends": {
    "spark_ollama": {
      "status": "healthy",
      "type": "ollama",
      "protocol": "http",
      "models_loaded": ["qwen2.5:72b-instruct"],
      "latency_ms": 15,
      "last_check": "2025-12-08T11:59:45Z",
      "capabilities": {
        "streaming": true,
        "tool_calls": false,
        "max_context": 128000
      }
    }
  },
  "engines": [
    {
      "id": "local_architect",
      "backend": "spark_ollama",
      "model": "qwen2.5:72b-instruct",
      "role": "architect",
      "available": true,
      "fallback_engine": "local_thinker_heavy"
    }
  ],
  "health_policy": {
    "timeout_s": 5,
    "health_ttl_s": 30
  }
}
```

### 3.7 Telemetry Logging (Epoptis-Ready)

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
  "timestamp": "2025-12-08T12:00:00.000Z",
  "session_id": "abc123-def456",
  "session_hash": "sha256:a1b2c3d4...",
  "engine_id": "local_architect",
  "engine_used": "local_architect",
  "backend_id": "spark_ollama",
  "backend_type": "ollama",
  "fallback_triggered": false,
  "model": "qwen2.5:72b-instruct",
  "tokens_in": 150,
  "tokens_out": 500,
  "tokens_total": 650,
  "latency_ms": 12500,
  "first_token_ms": 2300,
  "status": "success",
  "error": null
}
```

**Fields (v1.1):**
- `engine_used`: Actual engine (may differ from `engine_id` if failover)
- `backend_type`: Generic type, not specific backend name
- `fallback_triggered`: Boolean indicating if failover was used
- `session_hash`: SHA256 of session_id (for privacy-safe correlation)

---

## 4. Out of Scope

| Item | Reason | Phase |
|------|--------|-------|
| SG-Lang deployment | Validated, parked (memory constraints) | 3.0+ |
| TensorRT-LLM / vLLM / NIM | Schema prepared, no implementation | 3.0+ |
| UI changes | UI can optionally use `/api/capabilities` | 2.3 |
| Load balancing | Simple failover only | 3.0+ |
| Epoptis DB integration | Only file logging | 2.5+ |
| Cloud API integration | Config prepared, implementation later | 2.5+ |
| Multi-user / Auth | Future phase | 2.5+ |
| Backend-to-backend failover | Engine-to-engine sufficient for now | 3.0+ |

---

## 5. Work Packages

### WP-2.2-1: Config Refactor

**Goal:** Introduce `backends.yaml`, migrate `engines.yaml`.

**Tasks:**
1. Create `backends.yaml` with `spark_ollama` backend
2. Add centralized `health_policy` section
3. Refactor `engines.yaml` to use `backend` field
4. Add `fallback_engine` support (engine-to-engine)
5. Write migration documentation
6. Update config loader in Router
7. **Verify Backend-Neutrality Checklist**

**Acceptance:**
- [ ] Router starts with new config format
- [ ] `/api/models` shows engines with backend info
- [ ] Hot-reload works for both files
- [ ] Backend-Neutrality Checklist passed

### WP-2.2-2: BackendRegistry Implementation

**Goal:** Central registry implementing `BackendClient` protocol.

**Tasks:**
1. Implement `BackendRegistry` class
2. Implement `OllamaClient` using `BackendClient` protocol
3. Implement health status enum (healthy/degraded/unhealthy)
4. Add health check caching (TTL-based)
5. Implement `resolve_engine()` with failover logic
6. **Verify Backend-Neutrality Checklist**

**Acceptance:**
- [ ] Registry loads backends from config
- [ ] `OllamaClient` implements full `BackendClient` protocol
- [ ] Health checks are cached correctly
- [ ] Status transitions work (healthy → degraded → unhealthy)
- [ ] Backend-Neutrality Checklist passed

### WP-2.2-3: Capabilities Endpoint

**Goal:** Aggregated system status for UI/monitoring.

**Tasks:**
1. Implement `/api/capabilities` endpoint
2. Aggregate backend health from registry
3. Include engine availability with fallback info
4. Add capabilities from `BackendCapabilities`
5. Add health policy info

**Acceptance:**
- [ ] Endpoint returns valid JSON
- [ ] Backend capabilities included (not hardcoded)
- [ ] Engine availability accurate with fallback info
- [ ] Health policy visible

### WP-2.2-4: Failover Logic (Engine-to-Engine)

**Goal:** Graceful degradation when engines fail.

**Tasks:**
1. Add `fallback_engine` support to engine config
2. Implement failover in `/api/chat` (only on `unhealthy`)
3. Add `engine_used` and `fallback_triggered` to response
4. Test with simulated backend failure
5. Test chain failover (architect → thinker_heavy → thinker)

**Acceptance:**
- [ ] Failover triggers only when backend is `unhealthy`
- [ ] `degraded` status does NOT trigger failover
- [ ] Response indicates which engine was used
- [ ] Clear error if all engines fail

### WP-2.2-5: Telemetry Logging

**Goal:** Foundation for Epoptis integration.

**Tasks:**
1. Add telemetry config section
2. Implement JSON Lines writer
3. Add `session_hash` generation (SHA256)
4. Log all chat requests with metadata
5. Include `backend_type` (not hardcoded backend name)
6. Add log rotation consideration

**Acceptance:**
- [ ] Telemetry file created when enabled
- [ ] Each request logged with full metadata
- [ ] Uses `backend_type` not specific names
- [ ] File format valid JSON Lines

---

## 6. Acceptance Criteria (Phase 2.2 Complete)

- [ ] `backends.yaml` defines backends with capabilities
- [ ] `engines.yaml` uses backend references
- [ ] BackendRegistry implements `BackendClient` protocol
- [ ] `OllamaClient` is sole implementation (others return helpful error)
- [ ] Health status includes healthy/degraded/unhealthy
- [ ] `/api/capabilities` returns aggregated status with capabilities
- [ ] Engine-to-engine failover works ONLY when backend is `unhealthy`
- [ ] Telemetry logging uses generic `backend_type` field
- [ ] All existing functionality preserved
- [ ] **Backend-Neutrality Checklist passed for all modules**

---

## 7. Architecture After 2.2

```
┌─────────────────────────────────────────────────────────────┐
│                         Router                               │
│                                                              │
│  ┌──────────────┐    ┌──────────────┐    ┌──────────────┐  │
│  │ engines.yaml │───▶│BackendRegistry│───▶│BackendClient │  │
│  │              │    │              │    │  Protocol    │  │
│  │ (6 engines)  │    │              │    └──────────────┘  │
│  └──────────────┘    │              │           │          │
│          │           │              │           ▼          │
│          │           │              │    ┌──────────────┐  │
│          │           │              │    │ OllamaClient │  │
│          │           │              │    │ (impl v2.2)  │  │
│          │           └──────────────┘    └──────────────┘  │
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
│  │  3. If UNHEALTHY → try fallback_engine              │   │
│  │  4. Get BackendClient for backend type              │   │
│  │  5. Execute request via BackendClient protocol      │   │
│  │  6. Log telemetry (with backend_type, session_hash) │   │
│  └─────────────────────────────────────────────────────┘   │
│                                                              │
│  Endpoints:                                                  │
│  • GET  /api/health       (existing, enhanced)              │
│  • GET  /api/models       (existing, enhanced)              │
│  • GET  /api/capabilities (NEW)                             │
│  • POST /api/chat         (existing, enhanced)              │
└─────────────────────────────────────────────────────────────┘
                            │
                            ▼
              ┌─────────────────────────┐
              │      spark_ollama       │
              │      :11434             │
              │                         │
              │  • deepseek-coder:16b   │
              │  • qwen3-coder:30b      │
              │  • deepseek-r1:32b      │
              │  • qwen2.5:32b          │
              │  • deepseek-r1:70b      │
              │  • qwen2.5:72b-instruct │
              └─────────────────────────┘
              
              Future (when needed):
              ┌─────────────────────────┐
              │    spark_sglang (📋)    │
              │    spark_trt (📋)       │
              │    laptop_ollama (📋)   │
              └─────────────────────────┘
```

---

## 8. Timeline Estimate

| WP | Effort | Dependencies |
|----|--------|--------------|
| WP-2.2-1 | 1 day | Phase 2.1b complete |
| WP-2.2-2 | 1-2 days | WP-2.2-1 |
| WP-2.2-3 | 0.5 day | WP-2.2-2 |
| WP-2.2-4 | 1 day | WP-2.2-2 |
| WP-2.2-5 | 0.5 day | WP-2.2-2 |

**Total:** ~4-5 days

---

## 9. Risks & Mitigations

| Risk | Impact | Mitigation |
|------|--------|------------|
| Config migration breaks existing setup | High | Backward compatibility, migration docs |
| Health check overhead | Low | TTL caching, lazy checks |
| Engine failover complexity | Medium | Clear rules, limited chain depth |
| Telemetry file growth | Low | Document rotation, keep format simple |
| "Ollama comfort trap" | Medium | Backend-Neutrality Checklist enforced |
| Over-engineering abstraction | Low | Only implement OllamaClient |

---

## 10. Change Log

| Version | Date | Changes |
|---------|------|---------|
| v1.0.0 | 2025-12-07 | Initial spec |
| v1.1.0 | 2025-12-08 | Backend-neutral architecture, engine-to-engine failover, BackendClient protocol reference, removed SG-Lang as active backend |

---

**Maintainer:** Mirko Kubin  
**Last Updated:** 2025-12-08  
**Predecessor:** Phase 2.1.b (Engine Stabilization)  
**Successor:** Phase 2.5 (Epoptis Integration)
