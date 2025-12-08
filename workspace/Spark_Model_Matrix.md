# Spark Model Matrix

**Version:** v1.2.0  
**Date:** 2025-12-08  
**Hardware:** DGX Spark (128 GB unified LPDDR5x memory)

---

## 1. Ollama Models (Installiert)

| Model | Params | VRAM | Installiert | In UI | Status | Rolle |
|-------|--------|------|-------------|-------|--------|-------|
| deepseek-coder-v2:16b | 16B | 8.9 GB | ✅ | ✅ | **Stable** | Worker (fast coding) |
| qwen3-coder:30b | 30B | 18 GB | ✅ | ✅ | **Stable** | Worker (heavy coding) |
| deepseek-r1:32b | 32B | 19 GB | ✅ | ✅ | **Stable** | Thinker (reasoning) |
| **qwen2.5:32b** | **32B** | **19 GB** | ✅ | ✅ | **Stable** | **Thinker (Qwen variant)** |
| deepseek-r1:70b | 70B | 42 GB | ✅ | ✅ | **Stable** | Thinker (deep reasoning) |
| **qwen2.5:72b-instruct** | **72B** | **47 GB** | ✅ | ✅ | **Stable** | **Architect (heavy planning)** |
| deepseek-v2.5:latest | 236B MoE | 132 GB | ✅ | ❌ | **Unstable** | Experiment only |

### Notes on V2.5

- **Issue:** Hangs on startup, VRAM at edge of capacity (~132 GB vs ~120 GB available)
- **Decision:** Not suitable for production use via Ollama
- **Future:** May revisit as Phase 3 experiment on SG-Lang (if runtime is more efficient)

---

## 2. SG-Lang Models (Planned for Phase 2.1.b)

| Model | Params | VRAM | Installiert | In UI | Status | Rolle |
|-------|--------|------|-------------|-------|--------|-------|
| DeepSeek-R1-Distill-Qwen-32B | 32B | ~20-25 GB | ❌ | ❌ | Planned | Architect (SG-Lang) |
| Qwen2.5-72B-Instruct | 72B | ~45-55 GB | ❌ | ❌ | Planned | Architect Heavy (SG-Lang) |

### Why SG-Lang?

SG-Lang is **not optional** - it's a structural building block for the architecture:

1. **Phase 2.1.b Goal:** Introduce second runtime backend (not "add another model to Ollama")
2. **Phase 2.2 Dependency:** Backend Orchestration requires multi-backend architecture
   - `backends.yaml` with multiple backend types
   - `BackendRegistry` with type-specific adapters
   - Health policies per backend
3. **Technical Benefits:**
   - Better tensor scheduling for large models
   - Separate runtime prevents Ollama interference
   - Foundation for future scaling (batching, PagedAttention)

**Current Strategy:**
- **Pragmatic (now):** Use `qwen2.5:72b-instruct` via Ollama as `local_architect`
- **Architecture (2.1.b):** SG-Lang integration proceeds as planned
- **Future:** Both backends coexist, BackendRegistry routes accordingly

---

## 3. Engine Mapping (Current)

### Active Engines (Phase 2.1.a + Architect)

| Engine ID | Provider | Model | Use Case |
|-----------|----------|-------|----------|
| local_worker_small | ollama | deepseek-coder-v2:16b | Fast coding tasks |
| local_worker_heavy | ollama | qwen3-coder:30b | Heavy coding tasks |
| local_thinker | ollama | deepseek-r1:32b | Reasoning |
| **local_thinker_qwen** | ollama | **qwen2.5:32b** | Reasoning (Qwen variant) |
| local_thinker_heavy | ollama | deepseek-r1:70b | Deep reasoning |
| **local_architect** | ollama | **qwen2.5:72b-instruct** | Architecture / heavy planning |

### Planned Engines (Phase 2.1.b - SG-Lang)

| Engine ID | Provider | Model | Use Case |
|-----------|----------|-------|----------|
| local_architect_sglang | sglang | DeepSeek-R1-Distill-Qwen-32B | Architecture (SG-Lang runtime) |

---

## 4. VRAM Budget

**Total Available:** ~120 GB usable (128 GB unified, minus system overhead)

| Scenario | Models Loaded | VRAM Used | Headroom |
|----------|---------------|-----------|----------|
| Worker only | 16B | ~9 GB | ✅ Plenty |
| Worker + Thinker | 16B + 32B | ~28 GB | ✅ Safe |
| Heavy Thinker | 70B | ~42 GB | ✅ Safe |
| **Architect** | **72B** | **~47 GB** | ✅ Safe |
| V2.5 (Ollama) | 236B MoE | ~132 GB | ❌ Exceeds |

**Operational Rule:** Never run V2.5 in production. Use 32B-72B class for architect workloads.

---

## 5. Status Legend

| Status | Meaning |
|--------|---------|
| **Stable** | Tested, reliable, production-ready |
| **Unstable** | Known issues, not for production |
| **Planned** | Not yet installed, on roadmap |
| **Experiment** | Available for testing, not in core workflow |

---

## 6. Performance Benchmarks

**Benchmark Date:** 2025-12-08  
**Method:** English prompts, cold start + 2 warm runs per prompt type  
**Tool:** `benchmark_engines.py` via Router API

### 6.1 Benchmark Results

| Engine | Cold Start | First Token | Tokens/s | Best For |
|--------|------------|-------------|----------|----------|
| local_worker_small | 12s | 3603ms | 122.6 | Quick tasks |
| local_worker_heavy | 8s | 4041ms | 88.0 | Code review |
| local_thinker | 75s | 73902ms | 5.1 | Analysis |
| local_thinker_qwen | 44s | 27980ms | 11.7 | Reasoning |
| local_thinker_heavy | 298s | 111961ms | 1.7 | Deep reasoning |
| local_architect | 213s | 73916ms | 5.0 | Architecture |

### 6.2 Key Findings

**🚀 Best Performance:**
- **local_worker_small (16B):** Fastest overall (122 t/s, 3.6s first token)
- **local_worker_heavy (30B):** Best balance (88 t/s, 4s first token)
- **local_thinker_qwen (32B):** Fastest reasoning model (11.7 t/s)

**⚠️ Performance Warnings:**
- **DeepSeek-R1 models:** 2-3x slower than Qwen equivalents (Reasoning overhead)
- **70B+ models:** Cold start >3 minutes, warm runs 1-5+ minutes
- **local_thinker_heavy (70B):** Experienced timeout (180s limit), not suitable for interactive use
- **local_architect (72B):** 5+ minute responses for complex prompts, batch-only recommended

**💡 DeepSeek-R1 vs Qwen:**
| Comparison | DeepSeek-R1 32B | Qwen 2.5 32B | Factor |
|------------|-----------------|--------------|--------|
| Tokens/s | 5.1 | 11.7 | **2.3x faster** |
| First Token | 73.9s | 28.0s | **2.6x faster** |
| Cold Start | 75s | 44s | **1.7x faster** |
| **Reason** | Reasoning model (long CoT) | Instruct model (direct answer) | - |

### 6.3 Production Recommendations

**For Interactive Use (< 10s response):**
1. **Primary:** `local_worker_small` (16B) - blazing fast
2. **Heavy Tasks:** `local_worker_heavy` (30B) - still fast
3. **Avoid:** All 70B+ models, all DeepSeek-R1 models

**For Analysis/Reasoning (< 60s response):**
1. **Primary:** `local_thinker_qwen` (32B) - good balance
2. **Avoid:** `local_thinker` (R1 32B) - too slow
3. **Never:** `local_thinker_heavy` (R1 70B) - timeouts

**For Architecture/Planning (batch processing):**
1. **Option A:** `local_worker_heavy` (30B) - fast, "good enough" quality
2. **Option B:** `local_architect` (72B) - highest quality, 5+ min wait
3. **Recommendation:** Use 30B for iterative work, 72B for final review

### 6.4 Fallback Strategy

**Recommended Chains:**
```yaml
Preset: quick_question
  Primary: local_worker_small (16B)
  Fallback: local_worker_heavy (30B)
  Timeout: 30s

Preset: code_review
  Primary: local_worker_heavy (30B)
  Fallback: local_worker_small (16B)
  Timeout: 60s

Preset: reasoning
  Primary: local_thinker_qwen (32B)
  Fallback: local_worker_heavy (30B)  # Not R1!
  Timeout: 90s

Preset: architecture
  Primary: local_worker_heavy (30B)  # Fast iteration
  Manual: local_architect (72B)  # Final review only
  Timeout: 120s / 300s
```

**Anti-Pattern: Do NOT use DeepSeek-R1 in fallback chains**
- R1 models are 2-3x slower than equivalents
- Use Qwen models for speed-critical paths
- Reserve R1 for explicit "deep analysis" requests

### 6.5 Timeout Guidelines

| Engine | Interactive | Batch |
|--------|-------------|-------|
| 16B-30B | 30-60s | 120s |
| 32B Qwen | 60-90s | 180s |
| 32B R1 | ❌ Not recommended | 180s |
| 70B+ | ❌ Not recommended | 300s+ |

---

## 7. Changelog

| Version | Date | Changes |
|---------|------|---------|
| v1.2.0 | 2025-12-08 | Added performance benchmarks, use-case recommendations, fallback strategies |
| v1.1.0 | 2025-12-07 | Added qwen2.5:32b and qwen2.5:72b-instruct, updated engine mapping |
| v1.0.0 | 2025-12-07 | Initial matrix with 6 Ollama models |

---

**Maintainer:** Mirko Kubin  
**Last Updated:** 2025-12-08  
**Related:** WP-2.1b-Spec.md, WP-2.2-Spec.md, `benchmark_results_2025-12-08.json`
