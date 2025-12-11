# Spark Model Matrix

**Version:** v1.4.0  
**Date:** 2025-12-10  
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

## 7. TensorRT-LLM Experiment (Phase 2.3.2)

**Status:** ✅ COMPLETE (Result: autodeploy BF16 not viable on Spark/GB10)  
**Start:** 2025-12-10  
**End:** 2025-12-10  
**Branch:** `feature/wp2.3.2-backend-experiment` (retired, no merge)

### 7.1 Ziel

Beantwortung der Frage: "Lohnt sich TensorRT-LLM als zweites Backend neben Ollama?"

### 7.2 Infrastruktur

| Element | Pfad | Status |
|---------|------|--------|
| Ollama Models | `/usr/share/ollama/.ollama/models/` | ✅ Systemweit |
| TensorRT Models | `/usr/share/tensor/models/` | ✅ Angelegt |
| TensorRT Engines | `/usr/share/tensor/models/engines/` | ⏳ Wird erstellt |
| Docker Image | `nvcr.io/nvidia/tensorrt-llm/release:spark-single-gpu-dev` | ✅ |
| HF CLI | `pipx install huggingface_hub[cli]` → `hf` | ✅ |

### 7.3 Geplante Builds

| Modell | Params | Quell-Pfad | Engine-Name | Input | Output | Priorität |
|--------|--------|------------|-------------|-------|--------|----------|
| Qwen2.5-32B-Instruct | 32B | `/models/qwen2.5-32b` | `qwen2.5-32b-fp16-b1-l16k-o8k` | 16384 | 8192 | **Hero (Phase 2.3)** |
| Qwen2.5-7B-Instruct | 7B | `/models/qwen2.5-7b` | `qwen2.5-7b-fp16-b1-l16k-o8k` | 16384 | 8192 | Fallback |
| DeepSeek-Coder-V2-16B | 16B | `/models/deepseek-coder-16b` | `deepseek-coder-16b-fp16-b1-l16k-o8k` | 16384 | 8192 | Optional (Worker) |
| Qwen2.5-72B-Instruct | 72B | `/models/qwen2.5-72b` | `qwen2.5-72b-fp16-b1-l32k-o8k` | 32768 | 8192 | Architect (Future) |

### 7.4 Build-Parameter (Standard-Profil)

| Parameter | Wert | Begründung |
|-----------|------|------------|
| `--gemm_plugin` | float16 | Standard für Spark / Blackwell |
| `--max_batch_size` | 1 | Single-User, kein Batching nötig |
| `--max_input_len` | 16384 | Thinker-Profil (Architect: 32768) |
| `--max_output_len` | 8192 | Ausreichend für lange Antworten |

> **Hinweis:** Für spezialisierte Coder-Engines kann `max_output_len` später auf 12k–16k erhöht werden, falls große Refactors (1000+ Zeilen) nötig sind.

#### Build-Befehl (Hero 32B)

```bash
# Im Container:
trtllm-build \
  --checkpoint_dir /models/qwen2.5-32b \
  --output_dir /models/engines/qwen2.5-32b-fp16-b1-l16k-o8k \
  --gemm_plugin float16 \
  --max_batch_size 1 \
  --max_input_len 16384 \
  --max_output_len 8192
```

**Hinweis:** Möglicherweise ist ein Konvertierungsschritt (HuggingFace → TRT-LLM Checkpoint) vorgeschaltet. Wird im Container exploriert.

#### Container-Start

```bash
docker run --rm -it --gpus all \
  --ipc=host --ulimit memlock=-1 --ulimit stack=67108864 \
  -v /usr/share/tensor/models:/models \
  nvcr.io/nvidia/tensorrt-llm/release:spark-single-gpu-dev \
  bash
```

#### Serve-Befehl (nach erfolgreichem Build)

```bash
trtllm-serve serve /models/engines/qwen2.5-32b-fp16-b1-l16k-o8k \
  --host 0.0.0.0 \
  --port 8000
```

### 7.5 Build-Status

| Modell | Download | Convert | Build | Serve | Status |
|--------|----------|---------|-------|-------|--------|
| Qwen2.5-32B | ✅ 62GB | ⚠️ skipped* | ❌ skipped | ⚠️ autodeploy | **Aborted (autodeploy only)** |

| Qwen2.5-7B | ❌ | - | - | - | Deferred |
| DeepSeek-Coder-16B | ❌ | - | - | - | Deferred |
| Qwen2.5-72B | ❌ | - | - | - | Future (Phase 3) |

> *No official Spark converter for Qwen2.5-32B FP16/FP8 exists; autodeploy fallback used.

### 7.6 Checkpoints

| # | Checkpoint | Status | Ergebnis |
|---|------------|--------|----------|
| 1 | TensorRT-LLM Container läuft | ✅ | Image funktioniert auf Spark |
| 2 | Server antwortet direkt | ✅ | 0.5B Testmodell OK |
| 3 | Router Health-Integration | ✅ | spark_tensor backend healthy |
| 4 | Chat durch Router | ✅ | 73ms E2E (0.5B) |
| 5 | PyTorch-Serve 32B | ❌ | **OOM bei 98% Load** |
| 6 | TensorRT Engine Build | ❌ | Skipped – unsupported model build path |
| 7 | Benchmark Ollama vs TensorRT | ✅ | autodeploy tested (BF16 → -69%, +247% VRAM) |

### 7.7 PyTorch-Serve Ergebnis

**Modell:** Qwen2.5-32B-Instruct (FP16 unquantisiert)  
**Speicherbedarf:** ~64GB + PyTorch Overhead  
**Verfügbar:** 116GB frei  
**Ergebnis:** OOM Kill bei 98% Model Load  
**Fazit:** FP16 unquantisiert für 32B nicht machbar auf Spark

### 7.8 Benchmark-Ergebnisse

| Modell | Backend | Cold Start | First Token | Tokens/s | VRAM | Stabilität |
|--------|---------|------------|-------------|----------|------|------------|
| Qwen2.5-32B | Ollama GGUF Q4_K_M | 44s | ~28s | **11.7** | **~19GB** | Stable (Baseline, quantized) |
| Qwen2.5-32B | PyTorch-Serve | - | - | - | - | ❌ OOM |
| Qwen2.5-32B | TensorRT autodeploy (BF16) | - | ~33s | **3.6** | **~66GB** | ⚠️ GB10 Warning |

> **Note:** Comparison is technically unfair – Ollama uses Q4_K_M quantization (~4-bit) while TensorRT autodeploy runs BF16 (~16-bit). Despite this advantage, TensorRT still underperforms.

### 7.9 Vergleich: Ollama vs TensorRT (32B Hero)

| Metrik | Ollama Baseline | TensorRT Target | TensorRT Actual | Delta | Pass? |
|--------|-----------------|-----------------|-----------------|-------|-------|
| Tokens/s | 11.7 | >14 (+20%) | **3.6** | **-69%** | ❌ FAIL |
| First Token | ~28s | <22s (-20%) | ~33s | +18% | ❌ FAIL |
| VRAM | ~19GB | <22GB | **~66GB** | **+247%** | ❌ FAIL |
| Stabilität | Stable | Stable | ⚠️ GB10 Warning | - | ❌ FAIL |

**Pass-Kriterium:** ≥20% Verbesserung in Tokens/s ODER First Token, ohne VRAM-Explosion

### 7.10 Abort-Kriterien

- Build scheitert nach 4h netto Debugging
- Wiederholte Crashes oder Deadlocks
- ARM64 / Blackwell Kompatibilitätsprobleme
- Keine messbare Verbesserung vs Ollama

### 7.11 Ergebnis

**Datum:** 2025-12-10

**Zusammenfassung:**  
TensorRT-LLM `_autodeploy` (BF16) ist nicht praktikabel für Qwen2.5-32B auf DGX Spark (GB10).  
- Nutzt **PyTorch + flashinfer** (nicht echte TensorRT Engines)
- Container zeigt Hardware-Warnung: *"GB10 may not yet be supported"*
- Performt signifikant schlechter als Ollama GGUF Q4_K_M – trotz höherer Präzision (BF16 vs Q4)

**Benchmark-Vergleich (Qwen2.5-32B):**

| Backend | Tokens/s | VRAM | Verdict |
|---------|----------|------|--------|
| Ollama GGUF Q4_K_M | **11.7** | **~19 GB** | 🟢 Best Option |
| TensorRT autodeploy (BF16) | **3.6** | **~66 GB** | 🔴 Not Viable |

**Empfehlung:**  
- [ ] TensorRT als zweites Backend aktiv vorhalten  
- [x] **TensorRT im Code lassen, aber deaktiviert (später revisit)**  
- [ ] TensorRT komplett entfernen

**Future Re-evaluation (Phase 3.x) wenn:**
- NVIDIA offizielle Spark/GB10-optimierte Container released
- Qwen3 NVFP4/FP8 Modelle Qwen2.5 im Gepetto Stack ersetzen
- TensorRT-LLM GB10 Kernels unterstützt (FP8/INT8)

---

## 8. Changelog

| Version | Date | Changes |
|---------|------|---------|
| v1.4.0 | 2025-12-10 | TensorRT Experiment closed. autodeploy tested; negative result documented. |
| v1.3.0 | 2025-12-10 | Added TensorRT-LLM Experiment section (Phase 2.3.2) |
| v1.2.0 | 2025-12-08 | Added performance benchmarks, use-case recommendations, fallback strategies |
| v1.1.0 | 2025-12-07 | Added qwen2.5:32b and qwen2.5:72b-instruct, updated engine mapping |
| v1.0.0 | 2025-12-07 | Initial matrix with 6 Ollama models |

---

**Maintainer:** Mirko Kubin  
**Last Updated:** 2025-12-10  
**Related:** WP-2.1b-Spec.md, WP-2.2-Spec.md, `benchmark_results_2025-12-08.json`
