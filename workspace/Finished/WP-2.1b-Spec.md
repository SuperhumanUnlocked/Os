---
Header_Standard: "V1.4"
Title: "WP-2.1b Spec - Local Intelligence v1 (Engine Stabilization & Backend Preparation)"
DocType: "Spec"
System: "Gepetto"
Component: "Gepetto.Router.Engines"
FilePath: "workspace/WP-2.1b-Spec.md"
Layer: "Orchestration"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Active"
Summary: >
  Phase 2.1b stabilizes the Ollama-based Local Intelligence Layer with 6 engines,
  prepares backend-agnostic architecture for Phase 2.2, and defines the BackendClient
  contract for future runtime extensibility (SG-Lang, TensorRT-LLM, vLLM, NIM, etc.).
DocID: "wp21b0001spec0000000000000000001"
Visibility: "Visible"
Version: "2.1.0"
Created_Date: "2025-12-07"

Calls:
  - "Gepetto.Router.Service"
  - "Gepetto.Router.Adapters"

DependsOn:
  - "service:Ollama.Server"
---

# WP-2.1b Spec — Local Intelligence v1 (Engine Stabilization & Backend Preparation)

**Version:** v2.1.0  
**Status:** Active  
**Phase:** 2.1b  
**Predecessor:** Phase 2.1.a+ (Router + UI + 6 Engines) ✅ COMPLETE

---

## 1. Objective

Phase 2.1b **stabilizes** the local intelligence layer and **prepares** for multi-backend architecture:

| Goal | Description | Status |
|------|-------------|--------|
| Engine Matrix | Finalize 6 Ollama engines with clear roles | ✅ Complete |
| Performance Profiling | Document latency, tokens/s per engine | 🟡 This WP |
| Telemetry Hooks | Extend for backend-agnostic tracking | 🟡 This WP |
| Backend Abstraction | Define `backends.yaml` + `BackendClient` contract | 🟡 This WP |
| SG-Lang | **Validated & Parked** (see Section 11) | ✅ Complete |

---

## 2. Strategic Update (Dec 2025)

> **Phase 2.1b / 2.2 Update:**
> The initial plan to integrate SG-Lang as a second runtime on the DGX Spark is **postponed** due to memory constraints and single-user optimization.
> 
> SG-Lang was **successfully validated** (Docker, CUDA 13, DeepSeek-R1-Distill-Qwen-32B) but requires ~100 GB unified memory, preventing concurrent operation with Ollama 70B+ models.
> 
> Phase 2.1b and 2.2 will focus on a **stable Ollama-based Local Intelligence Layer**, with a **generic backend abstraction** (`backends.yaml`, `BackendClient` contract, telemetry fields) that allows SG-Lang, TensorRT-LLM, vLLM, NIM, or other runtimes to be plugged in later without reworking the Router architecture.

---

## 3. Backend-Neutrality Principle

> **CRITICAL DESIGN CONSTRAINT:**
> All modules in Phase 2.1b and 2.2 must treat backends as **pluggable runtime units**. No code may assume Ollama-specific behavior without going through the `BackendClient` abstraction.

### 3.1 Backend-Neutrality Checklist

Apply this checklist to every module touching backend logic:

- [ ] No hardcoded URLs, ports, or paths (use `backends.yaml`)
- [ ] No `if backend_type == "ollama"` branches in core logic
- [ ] All backend interaction via `BackendClient` protocol
- [ ] Health queries use generic `HealthStatus` structure
- [ ] Telemetry uses `backend_type` field, not specific names
- [ ] Capabilities discovered via `BackendCapabilities`, not assumed
- [ ] Error handling is backend-agnostic (no Ollama-specific error codes)

### 3.2 Supported Backend Types (Current & Planned)

| Type | Protocol | Status | Notes |
|------|----------|--------|-------|
| `ollama` | HTTP/REST | ✅ Active | GGUF models, memory-efficient |
| `sglang` | HTTP/REST | 🔵 Validated | Parked due to memory constraints |
| `trt_llm` | gRPC | 📋 Planned | TensorRT-LLM for max throughput |
| `vllm` | HTTP/REST | 📋 Planned | PagedAttention, high concurrency |
| `nim` | HTTP/REST | 📋 Planned | NVIDIA NIM containers |
| `lmstudio` | HTTP/REST | 📋 Planned | Desktop LLM runtime |

**Implementation Note:** Phase 2.2 will only implement `OllamaClient`. Other backend types will use the same `BackendClient` interface when added.

---

## 4. Hardware Context

### DGX Spark Specifications

| Metric | Value |
|--------|-------|
| Memory | 128 GB unified LPDDR5x |
| GPU | NVIDIA GB10 (Blackwell) |
| CUDA | 13.0 |
| Architecture | ARM64 |

### Memory Reality

| Configuration | Memory Used | Feasibility |
|---------------|-------------|-------------|
| Ollama 72B (GGUF) | ~47 GB | ✅ Comfortable |
| SG-Lang 32B + KV Cache | ~100 GB | ⚠️ Leaves ~28 GB |
| Ollama 72B + SG-Lang 32B | ~147 GB | ❌ Exceeds capacity |

**Conclusion:** SG-Lang and Ollama 70B+ cannot run concurrently. For single-user scenarios, Ollama's memory efficiency (GGUF quantization) provides better value.

---

## 5. In Scope

### 5.1 Engine Matrix Finalization ✅ COMPLETE

**6 Engines with clear roles:**

| Engine | Model | Size | Role | Use Case |
|--------|-------|------|------|----------|
| local_worker_small | deepseek-coder-v2:16b | 8.9 GB | Worker | Fast coding, simple tasks |
| local_worker_heavy | qwen3-coder:30b | 18 GB | Worker | Complex coding |
| local_thinker | deepseek-r1:32b | 19 GB | Thinker | Reasoning, analysis |
| local_thinker_qwen | qwen2.5:32b | 19 GB | Thinker | Reasoning (Qwen variant) |
| local_thinker_heavy | deepseek-r1:70b | 42 GB | Thinker | Deep reasoning |
| local_architect | qwen2.5:72b-instruct | 47 GB | Architect | Architecture, planning |

### 5.2 Performance Profiling

Document for each engine:
- Cold start time (model loading)
- First-token latency
- Tokens/second (streaming)
- Typical context window usage
- Recommended use cases

### 5.3 Telemetry Extension

Current telemetry fields:
```json
{
  "engine": "local_architect",
  "tokens_in": 150,
  "tokens_out": 500,
  "latency_ms": 12000
}
```

Extended for backend-agnostic tracking:
```json
{
  "engine": "local_architect",
  "backend": "spark_ollama",
  "backend_type": "ollama",
  "tokens_in": 150,
  "tokens_out": 500,
  "latency_ms": 12000,
  "first_token_ms": 2500,
  "session_hash": "abc123"
}
```

### 5.4 Backend Abstraction (Extended Scope)

Phase 2.1b-4 now defines **three deliverables**:

1. **`backends.yaml` Schema** — Configuration format
2. **`BackendClient` Protocol** — Interface contract
3. **Data Structures** — `HealthStatus`, `BackendCapabilities`

---

## 6. Backend Abstraction Design

### 6.1 `backends.yaml` Schema

```yaml
# backends.yaml — Backend Registry Configuration
# Location: router/app/config/backends.yaml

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
      supports_vision: false

  # Example: Future SG-Lang backend (validated, not deployed)
  # spark_sglang:
  #   type: sglang
  #   protocol: http
  #   host: 127.0.0.1
  #   port: 9000
  #   status: planned
  #   health_endpoint: /health
  #   chat_endpoint: /v1/chat/completions
  #   timeout_seconds: 300
  #   capabilities:
  #     streaming: true
  #     tool_calls: true
  #     max_context: 32000
  #     supports_batching: true
  #     max_batch_size: 32

  # Example: Future TensorRT-LLM backend
  # spark_trt:
  #   type: trt_llm
  #   protocol: grpc
  #   host: 127.0.0.1
  #   port: 50051
  #   status: planned
  #   capabilities:
  #     streaming: true
  #     supports_batching: true
  #     max_batch_size: 64
  #     optimized_for: throughput
```

### 6.2 `BackendClient` Protocol

```python
# Conceptual Interface — Implementation in Phase 2.2
from typing import Protocol, AsyncIterator
from dataclasses import dataclass
from enum import Enum

class HealthState(Enum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNHEALTHY = "unhealthy"
    UNKNOWN = "unknown"

@dataclass
class HealthStatus:
    """Backend health information"""
    state: HealthState
    latency_ms: float | None = None
    available_memory_gb: float | None = None
    loaded_models: list[str] | None = None
    max_concurrent: int | None = None
    error_message: str | None = None

@dataclass
class BackendCapabilities:
    """What a backend can do"""
    streaming: bool = True
    tool_calls: bool = False
    vision: bool = False
    batching: bool = False
    max_batch_size: int = 1
    max_context_tokens: int = 4096
    supported_formats: list[str] | None = None  # ["gguf", "safetensors", etc.]

@dataclass
class ModelInfo:
    """Model metadata from backend"""
    name: str
    size_bytes: int | None = None
    parameter_count: str | None = None  # "72B", "32B", etc.
    quantization: str | None = None  # "Q4_K_M", "FP16", etc.
    loaded: bool = False

@dataclass
class ChatRequest:
    """Unified chat request format"""
    model: str
    messages: list[dict]
    stream: bool = True
    temperature: float = 0.7
    max_tokens: int | None = None

@dataclass
class ChatChunk:
    """Streaming response chunk"""
    content: str
    done: bool = False
    tokens_generated: int | None = None
    finish_reason: str | None = None

class BackendClient(Protocol):
    """
    Abstract interface for LLM backends.
    
    All backend implementations (Ollama, SG-Lang, TensorRT-LLM, etc.)
    must implement this protocol. The Router interacts ONLY through
    this interface, never directly with backend-specific APIs.
    """
    
    @property
    def backend_id(self) -> str:
        """Unique identifier (e.g., 'spark_ollama')"""
        ...
    
    @property
    def backend_type(self) -> str:
        """Backend type (e.g., 'ollama', 'sglang', 'trt_llm')"""
        ...
    
    async def health_check(self) -> HealthStatus:
        """
        Check backend health.
        Returns detailed health info, not just up/down.
        """
        ...
    
    async def list_models(self) -> list[ModelInfo]:
        """
        List available models on this backend.
        """
        ...
    
    async def chat_completion(
        self, 
        request: ChatRequest
    ) -> AsyncIterator[ChatChunk]:
        """
        Execute chat completion with streaming.
        Yields chunks as they arrive from the backend.
        """
        ...
    
    def capabilities(self) -> BackendCapabilities:
        """
        Return static capabilities of this backend.
        Used for routing decisions and feature detection.
        """
        ...
    
    async def load_model(self, model_name: str) -> bool:
        """
        Preload a model into memory (if backend supports it).
        Returns True if successful, False otherwise.
        """
        ...
    
    async def unload_model(self, model_name: str) -> bool:
        """
        Unload a model from memory (if backend supports it).
        Returns True if successful, False otherwise.
        """
        ...
```

### 6.3 Engine-to-Backend Mapping

Engines reference backends, not specific implementations:

```yaml
# engines.yaml (updated concept)
engines:
  local_architect:
    model: qwen2.5:72b-instruct
    backend: spark_ollama  # References backends.yaml
    temperature: 0.6
    context_length: 32768
    role: architect
    
  # Future: Same engine could use different backend
  # local_architect_fast:
  #   model: qwen2.5:72b-instruct
  #   backend: spark_trt  # TensorRT-LLM for speed
  #   temperature: 0.6
  #   role: architect
```

---

## 7. Out of Scope

| Item | Deferred To |
|------|-------------|
| SG-Lang production deployment | Phase 3+ (when needed) |
| TensorRT-LLM / vLLM / NIM integration | Phase 3+ |
| `BackendRegistry` implementation | Phase 2.2 |
| `/api/capabilities` endpoint | Phase 2.2 |
| Multi-backend failover | Phase 2.2 |
| Epoptis integration | Phase 2.5+ |
| Chat persistence | Phase 2.5+ |
| Authentication | Phase 2.5+ |

---

## 8. Work Packages

### WP-2.1b-1: Engine Matrix Documentation ✅ COMPLETE

**Goal:** Document all 6 engines with roles and characteristics.

**Deliverables:**
- [x] `Spark_Model_Matrix.md` updated
- [x] Engine roles defined (Worker/Thinker/Architect)
- [x] Size and use case documented

### WP-2.1b-2: Performance Profiling

**Goal:** Benchmark each engine for informed routing decisions.

**Tasks:**
1. Create benchmark script (standardized prompts)
2. Measure cold start, first-token, streaming speed
3. Document in `Spark_Model_Matrix.md`
4. Identify performance patterns

**Acceptance:**
- [ ] All 6 engines benchmarked
- [ ] Metrics documented
- [ ] Recommendations for preset selection

### WP-2.1b-3: Telemetry Extension

**Goal:** Prepare telemetry for multi-backend future.

**Tasks:**
1. Add `backend` and `backend_type` fields to response format
2. Add `first_token_ms` timing
3. Add `session_hash` for request correlation
4. Update Router to populate new fields
5. **Verify backend-neutrality checklist compliance**

**Acceptance:**
- [ ] New telemetry fields in `/api/chat` response
- [ ] Backward compatible with existing format
- [ ] Documented in API spec
- [ ] Backend-neutrality checklist passed

### WP-2.1b-4: Backend Abstraction Design (Extended)

**Goal:** Define complete backend abstraction for Phase 2.2.

**Tasks:**
1. Finalize `backends.yaml` schema (Section 6.1)
2. Define `BackendClient` protocol (Section 6.2)
3. Define `HealthStatus`, `BackendCapabilities` structures (Section 6.2)
4. Document engine-to-backend mapping concept (Section 6.3)
5. Update WP-2.2-Spec with implementation details
6. **Create Backend-Neutrality Checklist** (Section 3.1)

**Deliverables:**
- [ ] `backends.yaml` schema documented
- [ ] `BackendClient` protocol defined
- [ ] Data structures specified
- [ ] WP-2.2-Spec updated
- [ ] Backend-Neutrality Checklist finalized

**Acceptance:**
- [ ] Schema supports Ollama, SG-Lang, TensorRT-LLM, vLLM, NIM
- [ ] No Ollama-specific assumptions in protocol
- [ ] Clear migration path from current `engines.yaml`

---

## 9. Acceptance Criteria (Phase 2.1b Complete)

- [ ] All 6 engines documented with roles
- [ ] Performance benchmarks recorded
- [ ] Telemetry extended with backend fields
- [ ] `backends.yaml` schema designed
- [ ] `BackendClient` protocol defined
- [ ] Backend-Neutrality Checklist created
- [ ] SG-Lang reference documented (validated, parked)
- [ ] No regressions in current Router/UI functionality

---

## 10. Timeline Estimate

| WP | Effort | Status |
|----|--------|--------|
| WP-2.1b-1 | 0.5 day | ✅ Complete |
| WP-2.1b-2 | 1 day | Pending |
| WP-2.1b-3 | 1 day | Pending |
| WP-2.1b-4 | 1 day | Pending (extended scope) |

**Total:** ~3.5 days

---

## 11. SG-Lang Reference (Validated & Parked)

### 11.1 Validation Summary

SG-Lang was successfully tested on DGX Spark (Dec 2025):

| Check | Status |
|-------|--------|
| Docker + GPU | ✅ Working |
| Image | `lmsysorg/sglang:dev-arm64-cu13` |
| Model | DeepSeek-R1-Distill-Qwen-32B |
| API | ✅ OpenAI-compatible on port 9000 |
| CUDA Graphs | ✅ Working (with CUDA 13 image) |

### 11.2 Why Parked (Not Failed)

| Factor | Assessment |
|--------|------------|
| Memory footprint | ~100 GB (vs ~47 GB Ollama GGUF for 72B) |
| Concurrent operation | ❌ Cannot run alongside Ollama 70B+ |
| Single-user benefit | Marginal speed improvement |
| Serviceability | Docker adds complexity |
| Model management | HuggingFace vs Ollama's simpler CLI |

### 11.3 Reactivation Triggers

SG-Lang becomes relevant when:
- Multi-user / high-throughput requirement
- Models not available in Ollama/GGUF format
- Batching / PagedAttention benefits needed
- Dedicated GPU for SG-Lang available

### 11.4 Reference Documentation

Working command preserved in: `D:\ai\spark\docs\sglang-reference.md`

```bash
docker run --gpus all \
    --shm-size 32g \
    -p 9000:9000 \
    -v ~/.cache/huggingface:/root/.cache/huggingface \
    --env-file ~/.config/gepetto/secrets.env \
    --ipc=host \
    lmsysorg/sglang:dev-arm64-cu13 \
    python3 -m sglang.launch_server \
    --model-path deepseek-ai/DeepSeek-R1-Distill-Qwen-32B \
    --host 0.0.0.0 --port 9000
```

### 11.5 Lessons Learned

| Lesson | Detail |
|--------|--------|
| Use newest images for new hardware | Blackwell requires `dev-*-cu13`, not stable releases |
| Unified memory changes calculations | 128 GB shared between CPU and GPU |
| GGUF is more memory-efficient | Ollama's quantization saves ~50% memory |
| Validate before integrate | Testing SG-Lang revealed constraints early |

---

## 12. Risks & Mitigations

| Risk | Impact | Mitigation |
|------|--------|------------|
| Benchmark variability | Low | Multiple runs, document conditions |
| Telemetry breaking changes | Medium | Backward compatible additions only |
| Schema lock-in for 2.2 | Low | Keep schema minimal, extensible |
| "Ollama comfort trap" | Medium | Backend-Neutrality Checklist enforced |
| Over-engineering abstraction | Low | Only implement OllamaClient in 2.2 |

---

## 13. Change Log

| Version | Date | Changes |
|---------|------|---------|
| v2.0.0 | 2025-12-07 | SG-Lang parked, focus on Ollama stabilization |
| v2.1.0 | 2025-12-08 | Added BackendClient protocol, Backend-Neutrality Checklist, extended WP-2.1b-4 scope |

---

**Maintainer:** Mirko Kubin  
**Last Updated:** 2025-12-08  
**Next Phase:** 2.2 (Backend Orchestration)
