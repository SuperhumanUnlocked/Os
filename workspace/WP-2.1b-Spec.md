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
  prepares backend-agnostic architecture for Phase 2.2, and documents SG-Lang
  as validated future option. Focus shifted from SG-Lang integration to 
  Ollama stabilization after hardware/toolchain evaluation on DGX Spark.
DocID: "wp21b0001spec0000000000000000001"
Visibility: "Visible"
Version: "2.0.0"
Created_Date: "2025-12-07"

Calls:
  - "Gepetto.Router.Service"
  - "Gepetto.Router.Adapters"

DependsOn:
  - "service:Ollama.Server"
---

# WP-2.1b Spec – Local Intelligence v1 (Engine Stabilization & Backend Preparation)

**Version:** v2.0.0  
**Status:** Active  
**Phase:** 2.1b  
**Predecessor:** Phase 2.1.a+ (Router + UI + 6 Engines) ✅ COMPLETE

---

## 1. Objective

Phase 2.1b **stabilizes** the local intelligence layer and **prepares** for multi-backend architecture:

| Goal | Description | Status |
|------|-------------|--------|
| Engine Matrix | Finalize 6 Ollama engines with clear roles | 🟡 This WP |
| Performance Profiling | Document latency, tokens/s per engine | 🟡 This WP |
| Telemetry Hooks | Extend for backend-agnostic tracking | 🟡 This WP |
| Backend Abstraction | Prepare `backends.yaml` concept for 2.2 | 🟡 This WP |
| SG-Lang | **Validated & Parked** (see Section 10) | ✅ Complete |

---

## 2. Strategic Update (Dec 2025)

> **Phase 2.1b / 2.2 Update:**
> The initial plan to integrate SG-Lang as a second runtime on the DGX Spark is **postponed** due to memory constraints and single-user optimization.
> 
> SG-Lang was **successfully validated** (Docker, CUDA 13, DeepSeek-R1-Distill-Qwen-32B) but requires ~100 GB unified memory, preventing concurrent operation with Ollama 70B+ models.
> 
> Phase 2.1b and 2.2 will focus on a **stable Ollama-based Local Intelligence Layer**, with a generic backend abstraction (`backends.yaml`, `BackendRegistry`, telemetry fields) that allows SG-Lang or alternative runtimes to be plugged in later without reworking the Router architecture.

---

## 3. Hardware Context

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

## 4. In Scope

### 4.1 Engine Matrix Finalization

**6 Engines with clear roles:**

| Engine | Model | Size | Role | Use Case |
|--------|-------|------|------|----------|
| local_worker_small | deepseek-coder-v2:16b | 8.9 GB | Worker | Fast coding, simple tasks |
| local_worker_heavy | qwen3-coder:30b | 18 GB | Worker | Complex coding |
| local_thinker | deepseek-r1:32b | 19 GB | Thinker | Reasoning, analysis |
| local_thinker_qwen | qwen2.5:32b | 19 GB | Thinker | Reasoning (Qwen variant) |
| local_thinker_heavy | deepseek-r1:70b | 42 GB | Thinker | Deep reasoning |
| local_architect | qwen2.5:72b-instruct | 47 GB | Architect | Architecture, planning |

### 4.2 Performance Profiling

Document for each engine:
- Cold start time (model loading)
- First-token latency
- Tokens/second (streaming)
- Typical context window usage
- Recommended use cases

### 4.3 Telemetry Extension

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

### 4.4 Backend Abstraction Preparation

Prepare concept for Phase 2.2:

```yaml
# backends.yaml (Phase 2.2 implementation)
backends:
  spark_ollama:
    type: ollama
    host: 127.0.0.1
    port: 11434
    status: active
    
  # spark_sglang:
  #   type: sglang
  #   host: 127.0.0.1
  #   port: 9000
  #   status: planned  # Validated, not deployed
```

---

## 5. Out of Scope

| Item | Deferred To |
|------|-------------|
| SG-Lang production deployment | Phase 3+ (when needed) |
| `BackendRegistry` implementation | Phase 2.2 |
| `/api/capabilities` endpoint | Phase 2.2 |
| Multi-machine routing | Phase 2.2 |
| Epoptis integration | Phase 2.5+ |
| Chat persistence | Phase 2.5+ |
| Authentication | Phase 2.5+ |

---

## 6. Work Packages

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
1. Add `backend` field to response format
2. Add `first_token_ms` timing
3. Add `session_hash` for request correlation
4. Update Router to populate new fields

**Acceptance:**
- [ ] New telemetry fields in `/api/chat` response
- [ ] Backward compatible with existing format
- [ ] Documented in API spec

### WP-2.1b-4: Backend Abstraction Design

**Goal:** Define `backends.yaml` schema for Phase 2.2.

**Tasks:**
1. Design schema (type, host, port, status, capabilities)
2. Document in WP-2.2-Spec.md
3. Ensure engines.yaml remains compatible
4. Plan migration path

**Acceptance:**
- [ ] Schema documented
- [ ] No breaking changes to current setup
- [ ] WP-2.2-Spec updated

---

## 7. Acceptance Criteria (Phase 2.1b Complete)

- [ ] All 6 engines documented with roles
- [ ] Performance benchmarks recorded
- [ ] Telemetry extended with backend fields
- [ ] `backends.yaml` schema designed
- [ ] SG-Lang reference documented (validated, parked)
- [ ] No regressions in current Router/UI functionality

---

## 8. Timeline Estimate

| WP | Effort | Status |
|----|--------|--------|
| WP-2.1b-1 | 0.5 day | ✅ Complete |
| WP-2.1b-2 | 1 day | Pending |
| WP-2.1b-3 | 1 day | Pending |
| WP-2.1b-4 | 0.5 day | Pending |

**Total:** ~3 days

---

## 9. Risks & Mitigations

| Risk | Impact | Mitigation |
|------|--------|------------|
| Benchmark variability | Low | Multiple runs, document conditions |
| Telemetry breaking changes | Medium | Backward compatible additions only |
| Schema lock-in for 2.2 | Low | Keep schema minimal, extensible |

---

## 10. SG-Lang Reference (Validated & Parked)

### 10.1 Validation Summary

SG-Lang was successfully tested on DGX Spark (Dec 2025):

| Check | Status |
|-------|--------|
| Docker + GPU | ✅ Working |
| Image | `lmsysorg/sglang:dev-arm64-cu13` |
| Model | DeepSeek-R1-Distill-Qwen-32B |
| API | ✅ OpenAI-compatible on port 9000 |
| CUDA Graphs | ✅ Working (with CUDA 13 image) |

### 10.2 Why Parked (Not Failed)

| Factor | Assessment |
|--------|------------|
| Memory footprint | ~100 GB (vs ~47 GB Ollama GGUF for 72B) |
| Concurrent operation | ❌ Cannot run alongside Ollama 70B+ |
| Single-user benefit | Marginal speed improvement |
| Serviceability | Docker adds complexity |
| Model management | HuggingFace vs Ollama's simpler CLI |

### 10.3 Reactivation Triggers

SG-Lang becomes relevant when:
- Multi-user / high-throughput requirement
- Models not available in Ollama/GGUF format
- Batching / PagedAttention benefits needed
- Dedicated GPU for SG-Lang available

### 10.4 Reference Documentation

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

### 10.5 Lessons Learned

| Lesson | Detail |
|--------|--------|
| Use newest images for new hardware | Blackwell requires `dev-*-cu13`, not stable releases |
| Unified memory changes calculations | 128 GB shared between CPU and GPU |
| GGUF is more memory-efficient | Ollama's quantization saves ~50% memory |
| Validate before integrate | Testing SG-Lang revealed constraints early |

---

**Maintainer:** Mirko Kubin  
**Last Updated:** 2025-12-07  
**Next Phase:** 2.2 (Backend Orchestration)
