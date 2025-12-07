# Spark Model Matrix

**Version:** v1.1.0  
**Date:** 2025-12-07  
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

## 6. Changelog

| Version | Date | Changes |
|---------|------|---------|
| v1.1.0 | 2025-12-07 | Added qwen2.5:32b and qwen2.5:72b-instruct, updated engine mapping |
| v1.0.0 | 2025-12-07 | Initial matrix with 6 Ollama models |

---

**Maintainer:** Mirko Kubin  
**Last Updated:** 2025-12-07  
**Related:** WP-2.1b-Spec.md, WP-2.2-Spec.md
