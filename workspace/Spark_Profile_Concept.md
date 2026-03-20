# Spark Runtime Profile Consolidation — Concept

**Version:** v0.2
**Date:** 2026-03-20
**Author:** Claude (synthesis), Mirko (decisions + testing)
**Reviews:** ChatGPT (structural critique), Gemini (detail review)
**Status:** ACTIVE — Wave 1+2 complete, Wave 3 pending

---

## 1. Context & Goal

WP 3.3 (S5 Worker Bee) is complete. The Worker needs FC-capable vLLM profiles with
correct `--max-model-len` to function. The Handoff from WP 3.3 identified that existing
Spark profiles lack FC flags, have conservative context defaults (4096–8192), and are
incomplete (missing models from Spike Top 5).

**Goal:** Bring all Spark runtime profiles to a consistent, tested, documented state.
Three concerns addressed simultaneously:
1. **FC flags** for Worker-capable vLLM profiles (Spike Top 5)
2. **Max context** aligned with model capabilities and DGX Spark hardware
3. **Missing profiles** for models on disk but without start scripts

**Constraint:** AD-3.4 requires `context_limit` (Governance) ≤ `--max-model-len` (Spark).
Changes here must stay aligned with `worker_models.yaml`.

---

## 2. Hardware & Runtime Baseline

**Hardware:** NVIDIA DGX Spark — ARM64 Grace CPU, Blackwell GPU, 128 GB unified memory.

**Container Images:**

| Runtime | Image | Port |
|---------|-------|------|
| vLLM | `nvcr.io/nvidia/vllm:26.02-py3` | 8001 |
| TensorRT-LLM | `nvcr.io/nvidia/tensorrt-llm/release:1.3.0rc7` | 8002 |
| TensorRT-LLM (Scout pinned) | `nvcr.io/nvidia/tensorrt-llm/release:1.3.0rc2` | 8002 |

**FC Runtime Status:**
- vLLM: Native FC parsing via `--enable-auto-tool-choice --tool-call-parser <parser>`
- TensorRT-LLM: **No native FC support** (GitHub #6154). Paused for FC workloads.
- Ollama: FC-capable but weak multi-step (2/5 in Spike).

---

## 3. Model Inventory — What's on Disk

Source: `ls -1d ~/trtllm/hf-cache/hub/models--*` on Spark (2026-03-20).

### 3.1 LLM Models

| # | Model on Disk | Quant | Category |
|---|--------------|-------|----------|
| 1 | nvidia/Qwen3-8B-FP4 | NVFP4 | LLM Dense |
| 2 | nvidia/Qwen3-8B-FP8 | FP8 | LLM Dense |
| 3 | nvidia/Qwen3-14B-FP4 | NVFP4 | LLM Dense |
| 4 | nvidia/Qwen3-14B-NVFP4 | NVFP4 | LLM Dense |
| 5 | nvidia/Qwen3-32B-FP4 | NVFP4 | LLM Dense |
| 6 | nvidia/Qwen3-30B-A3B-FP4 | NVFP4 | LLM MoE |
| 7 | nvidia/Llama-3.1-8B-Instruct-FP4 | NVFP4 | LLM Dense |
| 8 | nvidia/Llama-3.1-8B-Instruct-FP8 | FP8 | LLM Dense |
| 9 | nvidia/Llama-3.3-70B-Instruct-FP4 | NVFP4 | LLM Dense |
| 10 | nvidia/Llama-4-Scout-17B-16E-Instruct-FP4 | NVFP4 | LLM MoE |
| 11 | nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-BF16 | BF16 | LLM MoE |
| 12 | nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-FP8 | FP8 | LLM MoE |
| 13 | nvidia/NVIDIA-Nemotron-3-Super-120B-A12B-FP8 | FP8 | LLM MoE |
| 14 | openai/gpt-oss-20b | MXFP4 | LLM MoE |
| 15 | openai/gpt-oss-120b | MXFP4 | LLM MoE |
| 16 | nvidia/Phi-4-reasoning-plus-FP4 | NVFP4 | Reasoning |
| 17 | nvidia/Phi-4-reasoning-plus-FP8 | FP8 | Reasoning |
| 18 | deepseek-ai/DeepSeek-R1-Distill-Qwen-32B | — | Reasoning |

### 3.2 Non-LLM Models (out of scope)

| Model | Category | Reason excluded |
|-------|----------|----------------|
| nvidia/Phi-4-multimodal-instruct-FP4/FP8/NVFP4 | Multimodal | Needs special vLLM modes |
| nvidia/Qwen2.5-VL-7B-Instruct-NVFP4 | Vision-Language | Needs special vLLM modes |
| Qwen/Qwen3-VL-Embedding-2B | Embedding | Needs `--task embedding` |
| Qwen/Qwen3-VL-Reranker-2B/8B | Reranker | Needs `--task rerank` |

---

## 4. NVIDIA Playbook Model Support Matrices

Source: `github.com/NVIDIA/dgx-spark-playbooks` (fetched 2026-03-20).

### 4.1 vLLM Playbook (nvidia/vllm/README.md)

| Model | Quant | HF Handle |
|-------|-------|-----------|
| Nemotron-3-Super-120B | FP8 | `nvidia/NVIDIA-Nemotron-3-Super-120B-A12B-FP8` |
| GPT-OSS-20B | MXFP4 | `openai/gpt-oss-20b` |
| GPT-OSS-120B | MXFP4 | `openai/gpt-oss-120b` |
| Llama-3.1-8B-Instruct | FP8 | `nvidia/Llama-3.1-8B-Instruct-FP8` |
| Llama-3.1-8B-Instruct | NVFP4 | `nvidia/Llama-3.1-8B-Instruct-NVFP4` |
| Llama-3.3-70B-Instruct | NVFP4 | `nvidia/Llama-3.3-70B-Instruct-NVFP4` |
| Qwen3-8B | FP8 | `nvidia/Qwen3-8B-FP8` |
| Qwen3-8B | NVFP4 | `nvidia/Qwen3-8B-NVFP4` |
| Qwen3-14B | FP8 | `nvidia/Qwen3-14B-FP8` |
| Qwen3-14B | NVFP4 | `nvidia/Qwen3-14B-NVFP4` |
| Qwen3-32B | NVFP4 | `nvidia/Qwen3-32B-NVFP4` |
| Phi-4-reasoning-plus | FP8 | `nvidia/Phi-4-reasoning-plus-FP8` |
| Phi-4-reasoning-plus | NVFP4 | `nvidia/Phi-4-reasoning-plus-NVFP4` |
| Nemotron3-Nano | BF16 | `nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-BF16` |
| Nemotron3-Nano | FP8 | `nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-FP8` |

**Note:** Playbook uses `-NVFP4` handles for vLLM. See §5 Handle Analysis.

**Not in vLLM Playbook:** Qwen3-30B-A3B, Llama-4-Scout (TRT only).

### 4.2 TensorRT-LLM Playbook (nvidia/trt-llm/README.md)

| Model | Quant | HF Handle |
|-------|-------|-----------|
| Nemotron-3-Super-120B | FP8 | `nvidia/NVIDIA-Nemotron-3-Super-120B-A12B-FP8` |
| GPT-OSS-20B | MXFP4 | `openai/gpt-oss-20b` |
| GPT-OSS-120B | MXFP4 | `openai/gpt-oss-120b` |
| Llama-3.1-8B-Instruct | FP8 | `nvidia/Llama-3.1-8B-Instruct-FP8` |
| Llama-3.1-8B-Instruct | NVFP4 | `nvidia/Llama-3.1-8B-Instruct-FP4` |
| Llama-3.3-70B-Instruct | NVFP4 | `nvidia/Llama-3.3-70B-Instruct-FP4` |
| Qwen3-8B | FP8 | `nvidia/Qwen3-8B-FP8` |
| Qwen3-8B | NVFP4 | `nvidia/Qwen3-8B-FP4` |
| Qwen3-14B | FP8 | `nvidia/Qwen3-14B-FP8` |
| Qwen3-14B | NVFP4 | `nvidia/Qwen3-14B-FP4` |
| Qwen3-32B | NVFP4 | `nvidia/Qwen3-32B-FP4` |
| Phi-4-reasoning-plus | FP8 | `nvidia/Phi-4-reasoning-plus-FP8` |
| Phi-4-reasoning-plus | NVFP4 | `nvidia/Phi-4-reasoning-plus-FP4` |
| Qwen3-30B-A3B | NVFP4 | `nvidia/Qwen3-30B-A3B-FP4` |
| Llama-4-Scout-17B-16E | NVFP4 | `nvidia/Llama-4-Scout-17B-16E-Instruct-FP4` |
| Qwen3-235B-A22B | NVFP4 | `nvidia/Qwen3-235B-A22B-FP4` (two Sparks only) |

**Note:** TRT Playbook uses `-FP4` handles. See §5 Handle Analysis.

---

## 5. Handle Analysis: FP4 vs NVFP4

**Finding (verified 2026-03-20):** `-FP4` and `-NVFP4` HuggingFace repos are
**identical checkpoints**. Verified by comparing:

```
diff → config.json: identical
du → snapshot size: identical (20K metadata both)
snapshot hash: bc39319a4dc265d9bbb9a9731bc52c4988d9ece7 (both)
grep quantization: quant_algo=NVFP4, quant_method=modelopt (both)
```

Tested on `nvidia/Qwen3-14B-FP4` vs `nvidia/Qwen3-14B-NVFP4`.

**Conclusion:** No functional difference. NVIDIA maintains two naming conventions
(vLLM Playbook uses `-NVFP4`, TRT uses `-FP4`). Existing scripts keep current handles.
New scripts use Playbook-recommended handles for hygiene.

---

## 6. Max Context Research

Source: Perplexity research brief (2026-03-20), cross-referenced with HuggingFace
Model Cards, NVIDIA Modelcards, community DGX Spark benchmarks.

### 6.1 Architecture Maximums

| Model Family | Arch Max | Source |
|-------------|----------|--------|
| Qwen3-8B/14B/32B (Dense) | 32k native, 131k with YaRN | Qwen3 Tech Report, HF Cards |
| Qwen3-30B-A3B (MoE) | 128k | Qwen3 Blog |
| Llama-3.1-8B | 128k | Meta Modelcard |
| Llama-3.3-70B | 128k | Meta Modelcard |
| Llama-4-Scout-17B-16E | 10M (!) | Meta HF Card |
| Nemotron-3-Nano-30B | 1M (arch), 128k config | NVIDIA Blog, HF max_position_embeddings=262144 |
| Nemotron-3-Super-120B | 1M | NVIDIA Modelcard (min. 8× H100-80GB recommended) |
| GPT-OSS-20B/120B | 128k (131,072) | OpenAI/NVIDIA Modelcards |
| Phi-4-reasoning-plus | 32k (tested up to 64k) | MS HF Card, NVIDIA NVFP4 Card |

### 6.2 Practical Maximums on DGX Spark (128 GB UMA)

| Model | Practical Max | Evidence |
|-------|--------------|----------|
| Qwen3-8B FP4/FP8 | **32k validated** | Smoke test 2026-03-20: 32768 ✅, 65536 ❌ (OOM) |
| Qwen3-14B NVFP4 | **32k validated** | Smoke test 2026-03-20: 32768 ✅ (max_model_len confirmed) |
| Qwen3-32B NVFP4 | **32k validated** | Smoke test 2026-03-20: 32768 ✅, 65536 ❌ (OOM) |
| Qwen3-30B-A3B (MoE) | 128k | Community vLLM-DGX image: tested 128k at ~27 GB |
| Llama-3.1-8B | 128k plausible | Small model, KV-cache dominant. No Spark-specific bench. |
| Llama-3.3-70B FP4 | 128k plausible | Requires FP4 quant to fit. No Spark-specific bench. |
| Llama-4-Scout MoE | 128k practical | 10M arch unrealistic on single Spark |
| Nemotron-Nano-30B | 128k stable | HF Discussion: 128k stable, >128k "beyond safe zone" |
| Nemotron-Super-120B | 128k experimental | No official single-Spark runs. Model targets multi-GPU. |
| GPT-OSS-20B | **65k validated** | Smoke test 2026-03-20: 65536 ✅ |
| GPT-OSS-120B (vLLM) | **16k max** | Smoke test 2026-03-20: 32768 ❌ OOM/zombie (pre-alloc KV-cache), 16384 ✅ (116GB) |
| GPT-OSS-120B (TRT) | **32k safe** | Smoke test 2026-03-20: 32768 ✅ (78GB, dynamic KV-cache alloc) |
| Phi-4-reasoning-plus | 32k (64k experimental) | MS Modelcard: 32k safe, 64k tested |

### 6.3 Key Insight

**32768 is the validated max-model-len for Qwen Dense models on DGX Spark.**
65536 fails with OOM at gpu-memory-utilization=0.85. This was confirmed by
real smoke tests, contradicting the Perplexity research which suggested 128k
would be "problemlos" for 8B models. The research was based on theoretical
analysis, not Spark-specific empirical data.

---

## 7. FC Parser Reference (Spike 3.0b validated)

Source: `D:\Lab\Spike\SPIKE_REPORT.md`, Phase3_Strategic_Plan.md §5+§8.

| Model | FC Spike Score | Parser | vLLM Flags | Notes |
|-------|---------------|--------|-----------|-------|
| Qwen3-8B-FP4 | **5/5** | hermes | `--enable-auto-tool-choice --tool-call-parser hermes` | Spike Top 1 |
| Qwen3-8B-FP8 | **5/5** | hermes | same | Spike Top 2 |
| Qwen3-14B-NVFP4 | **5/5** | hermes | same | Spike Top 3 |
| Nemotron-3-Nano-30B | **4/5** | qwen3_coder | `--enable-auto-tool-choice --tool-call-parser qwen3_coder` | Needs nano_v3 reasoning plugin |
| Qwen3-32B-FP4 | **5/5** | hermes | same as 8B | Spike Top 5 |
| GPT-OSS-20B | validated | openai | `--enable-auto-tool-choice --tool-call-parser openai --reasoning-parser openai_gptoss` | FC works but model has stagnation issues |
| Llama-3.1-*-Instruct | — | llama3_json | `--enable-auto-tool-choice --tool-call-parser llama3_json` + chat template | Not in Spike Top 5, needs testing |
| Phi-4-reasoning-plus | ❌ | — | — | `<think>` tags break FC parsing |

---

## 8. Profile Status Matrix

### 8.1 vLLM Profiles

| Model | Script | Spec | runtimes.yaml | FC | max-model-len | Status |
|-------|--------|------|---------------|----|----|--------|
| Qwen3-8B-FP4 | ✅ updated | ✅ updated | ✅ updated | ✅ hermes | 32768 | **Wave 1 done** |
| Qwen3-8B-FP8 | ✅ created | ✅ created | ✅ created | ✅ hermes | 32768 | **Wave 1 done, smoke ✅** |
| Qwen3-14B-NVFP4 | ✅ created | ✅ created | ✅ created | ✅ hermes | 32768 | **Wave 1 done, smoke ✅** |
| Qwen3-32B-FP4 | ✅ updated | ✅ updated | ✅ updated | ✅ hermes | 32768 | **Wave 1 done** |
| GPT-OSS-20B | ✅ updated | ✅ updated | ✅ updated | ✅ openai | 32768 | **Wave 1 done** |
| Llama-3.1-8B-FP4 | ✅ updated | ✅ updated | ✅ | ❌ | 32768 | **Wave 2 done, smoke ✅** |
| Llama-3.3-70B-FP4 | ✅ updated | ✅ updated | ✅ | ❌ | 32768 | **Wave 2 done, smoke ✅** |
| GPT-OSS-120B | ✅ updated | ✅ updated | ✅ | ❌ | **16384** (32k OOM) | **Wave 2 done, smoke ✅** |
| Phi-4-reasoning-plus-FP4 | ✅ updated | ✅ updated | ✅ | ❌ | 32768 | **Wave 2 done, smoke ✅ (Garbage bekannt)** |
| Llama-3.1-8B-FP8 | ❌ missing | ❌ | ❌ | ❌ | — | Wave 3 |
| Phi-4-reasoning-plus-FP8 | ❌ missing | ❌ | ❌ | ❌ | — | Wave 3 |
| Nemotron-Nano-BF16 | ❌ missing | ❌ | ❌ | experimental | — | Wave 3 |
| Nemotron-Nano-FP8 | ❌ missing | ❌ | ❌ | ❌ | — | Wave 3 |
| Nemotron-Super-120B-FP8 | ❌ missing | ❌ | ❌ | ❌ | — | Wave 3 |

### 8.2 TensorRT-LLM Profiles

| Model | Script | Spec | runtimes.yaml | max_seq_len | Status |
|-------|--------|------|---------------|-------------|--------|
| Qwen3-32B-FP4 | ✅ updated | ✅ updated | ✅ | 32768 | **Wave 2 done, smoke ✅** |
| Qwen3-30B-A3B-FP4 | ✅ updated | ✅ updated | ✅ | 32768 | **Wave 2 done, smoke ✅** (64GB VRAM) |
| Phi-4-reasoning-FP4 | ✅ updated | ✅ updated | ✅ | 32768 | **Wave 2 done, smoke ✅** (38GB VRAM) |
| Llama-3.3-70B-FP4 | ✅ updated | ✅ updated | ✅ | 32768 | **Wave 2 done, smoke ✅** (67GB VRAM) |
| Llama-4-Scout-FP4 | ✅ updated | ✅ updated | ✅ | 32768 | **Wave 2 done, smoke ✅** (85GB VRAM) |
| GPT-OSS-120B | ✅ updated | ✅ updated | ✅ | 32768 | **Wave 2 done, smoke ✅** (78GB VRAM, same as 16k) |
| Qwen3-8B-FP4 | ❌ missing | ❌ | ❌ | — | Wave 3 |
| Qwen3-8B-FP8 | ❌ missing | ❌ | ❌ | — | Wave 3 |
| Qwen3-14B-FP4 | ❌ missing | ❌ | ❌ | — | Wave 3 |
| Qwen3-14B-FP8 | ❌ missing | ❌ | ❌ | — | Wave 3 |
| Llama-3.1-8B-FP4 | ❌ missing | ❌ | ❌ | — | Wave 3 |
| Llama-3.1-8B-FP8 | ❌ missing | ❌ | ❌ | — | Wave 3 |
| Phi-4-reasoning-FP8 | ❌ missing | ❌ | ❌ | — | Wave 3 |
| GPT-OSS-20B | ❌ missing | ❌ | ❌ | — | Wave 3 |
| Nemotron-Super-120B | ❌ missing | ❌ | ❌ | — | Wave 3 |

---

## 9. Three-Wave Execution Plan

### Design Principles

1. **Spike-proven values only as defaults.** No extrapolation beyond tested parameters.
2. **AD-3.4 alignment:** Spark `--max-model-len` ≥ Governance `context_limit`.
3. **FC parser always-on for designated worker-capable vLLM profiles.**
4. **Each wave is independently testable and committable.**
5. **TRT is Chat/Inference lane only** (no FC support → no Worker relevance).

### Wave 1: Worker-Critical vLLM Profiles ✅ COMPLETE (2026-03-20)

**Scope:** Spike Top 5 Worker lane production-ready on Spark.

| Action | Script | FC | max-model-len | gpu-mem | Smoke Test |
|--------|--------|----|----|---------|------------|
| UPDATE | vllm_qwen8b_start.sh | ✅ hermes | 32768 | 0.85 | ✅ Chat + FC |
| UPDATE | vllm_qwen32b_start.sh | ✅ hermes | 32768 | 0.85 | ✅ Chat |
| UPDATE | vllm_gptoss20b_start.sh | ✅ openai+gptoss | 32768 | 0.70 | ✅ Chat |
| CREATE | vllm_qwen14b_start.sh | ✅ hermes | 32768 | 0.85 | ✅ Chat + FC |
| CREATE | vllm_qwen8b_fp8_start.sh | ✅ hermes | 32768 | 0.85 | ✅ Chat + FC |

**FC Validation (2026-03-20):**
```
curl → Qwen3-8B-FP4 with tool_choice=auto:
  finish_reason: "tool_calls" ✅
  tool_calls: [{"function":{"name":"list_files","arguments":"{\"path\":\".\"}"}}] ✅
  Model produced <think> block + clean tool call ✅
  Tested from Windows (192.168.50.151:8001) and Spark (127.0.0.1:8001) ✅

curl → Qwen3-8B-FP8 with tool_choice=auto:
  finish_reason: "tool_calls" ✅
  tool_calls: list_files({"path": "."}) ✅
  Tested from Windows (192.168.50.151:8001) ✅

curl → Qwen3-14B-NVFP4 with tool_choice=auto:
  finish_reason: "tool_calls" ✅
  tool_calls: list_files({"path": "."}) ✅
  Tested from Windows (192.168.50.151:8001) ✅
```

**Smoke Test Results:**

| Profile | 32768 | 65536 | Chat | FC |
|---------|-------|-------|------|-----|
| Qwen3-8B-FP4 | ✅ | ❌ OOM | ✅ | ✅ |
| Qwen3-8B-FP8 | ✅ | — | ✅ | ✅ |
| Qwen3-14B-NVFP4 | ✅ | — | ✅ | ✅ |
| Qwen3-32B-FP4 | ✅ | ❌ OOM | ✅ | untested |
| GPT-OSS-20B | ✅ | ✅ | ✅ | untested |

### Wave 2: Chat Profiles + Conservative Context ✅ COMPLETE (2026-03-20)

**Scope:** Non-Worker vLLM profiles, all existing TRT profiles. Max-context to 32768.

| Action | Script | Change | Smoke Test |
|--------|--------|--------|------------|
| UPDATE | vllm_llama8b_start.sh | max 8192→32768, gpu-mem 0.70→0.85 | ✅ Chat |
| UPDATE | vllm_llama70b_start.sh | max 4096→32768 | ✅ Chat |
| UPDATE | vllm_gptoss120b_start.sh | max 4096→**16384** (32k OOM/zombie!) | ✅ Chat at 16k |
| UPDATE | vllm_phi4_start.sh | max 8192→32768, gpu-mem 0.70→0.85 | ✅ Chat (Garbage bekannt) |
| UPDATE | trt_qwen32b_start.sh | max 8192→32768, budget 0.15→0.25 | ✅ Chat |
| UPDATE | trt_qwen30b_start.sh | max 8192→32768, budget 0.15→0.25 | ✅ Chat (64GB) |
| UPDATE | trt_phi4_start.sh | max 8192→32768 | ✅ Chat (38GB) |
| UPDATE | trt_llama70b_start.sh | max 8192→32768, budget 0.15→0.25 | ✅ Chat (67GB) |
| UPDATE | trt_llama4scout_start.sh | max 8192→32768 | ✅ Chat (85GB) |
| UPDATE | trt_gptoss120b_start.sh | max 8192→32768, budget 0.15→0.20 | ✅ Chat (78GB, same as 16k) |
| UPDATE | All corresponding Agent Specs | defaults + allowed values | — |
| UPDATE | runtimes.yaml entries | max_seq_len to 32768 (120B vLLM: 16384) | — |

**Key Findings (Wave 2):**

1. **vLLM GPT-OSS 120B + 32k = OOM/zombie.** Model weights (~110GB) + pre-allocated KV-cache
   exceeds 128GB UMA. Caused Docker zombie container → Spark full hang → hard reboot required.
   Reverted to 16384. At 16k: 116GB VRAM, functional.

2. **TRT GPT-OSS 120B + 32k = works (78GB).** TRT uses dynamic KV-cache allocation via
   `free_gpu_memory_fraction` (percentage of free VRAM after model load), not pre-allocation.
   VRAM identical at 16k and 32k (78GB). `max_seq_len` is only an upper bound, not a reservation.

3. **vLLM vs TRT memory model:**
   - vLLM: Pre-allocates full KV-cache at startup → OOM happens at **start**, never during chat.
   - TRT: Allocates KV-cache pool dynamically → OOM could happen **during** long chats (clean error).

4. **Phi-4 vLLM:** Starts and responds at 32k, but output is garbage (known fp8 KV-cache bug).
   TRT Phi-4 works correctly.

5. **GPT-OSS 120B vLLM health timeout:** Model needs >10 min to start at 16k (116GB load).
   Consider increasing `timeout_sec` from 600 to 900 in runtimes.yaml.

### Wave 3: New Profiles + Portfolio Expansion — DEFERRED (Backlog)

**Decision (2026-03-20):** 14 new profiles deferred. All existing profiles are consolidated
and tested. Adding more profiles without immediate use case creates a model zoo with
maintenance burden but no value. Revisit when a specific model is needed for a task.

**Scope (if activated):** Fill model matrix. All profiles **experimental** until tested.

| Script | Runtime | Model | Status | Notes |
|--------|---------|-------|--------|-------|
| vllm_nemotron_nano_bf16 | vLLM | Nemotron-3-Nano-30B BF16 | experimental | FC test-first (`qwen3_coder`) |
| vllm_nemotron_nano_fp8 | vLLM | Nemotron-3-Nano-30B FP8 | experimental | No FC |
| vllm_nemotron_super | vLLM | Nemotron-3-Super-120B FP8 | experimental | 120B on single Spark = tight |
| vllm_llama8b_fp8 | vLLM | Llama-3.1-8B FP8 | plausible | FP8 variant |
| vllm_phi4_fp8 | vLLM | Phi-4-reasoning FP8 | plausible | No FC |
| trt_qwen8b | TRT | Qwen3-8B-FP4 | plausible | Chat only |
| trt_qwen8b_fp8 | TRT | Qwen3-8B-FP8 | plausible | Chat only |
| trt_qwen14b | TRT | Qwen3-14B-FP4 | plausible | Chat only |
| trt_qwen14b_fp8 | TRT | Qwen3-14B-FP8 | plausible | Chat only |
| trt_llama8b | TRT | Llama-3.1-8B-FP4 | plausible | Chat only |
| trt_llama8b_fp8 | TRT | Llama-3.1-8B-FP8 | plausible | Chat only |
| trt_phi4_fp8 | TRT | Phi-4-reasoning FP8 | plausible | Chat only |
| trt_gptoss20b | TRT | GPT-OSS-20B | plausible | Chat only |
| trt_nemotron_super | TRT | Nemotron-3-Super-120B | experimental | Chat only |

---

## 10. Architecture Notes

### 10.1 Dual Configuration Problem

Profile information is maintained in **two independent systems**:

| System | Location | Purpose |
|--------|----------|---------|
| Spark Agent Specs | `D:\Lab\Spark\agent\specs/*.yaml` | How to start containers (argv, constraints) |
| Router runtimes.yaml | `D:\Lab\Gepetto\EC\router\config/runtimes.yaml` | What the UI shows (profiles, capabilities) |

These must be manually synchronized. A profile exists in the UI **only** if it has
an entry in `runtimes.yaml`. A container can be started **only** if it has a matching
start script and Agent Spec.

**Long-term fix:** Router could query Agent dynamically for profile list (own WP).

### 10.2 AD-3.4 Alignment

| Layer | Parameter | Current Value | Owner |
|-------|-----------|---------------|-------|
| Governance | `context_limit` in `worker_models.yaml` | 32768 | MK |
| Spark Runtime | `--max-model-len` in start scripts | 32768 (Wave 1) | Spark |
| S5 Preflight | Verifies `context_limit ≤ max-model-len` | implemented in WP 3.3 | S5 |

**Status:** Aligned after Wave 1. If Spark later moves to 65536, Governance must
be reviewed (WP 3.2 scope).

---

## 11. Not In Scope

| Item | Reason |
|------|--------|
| Multimodal models | Need special vLLM modes (vision pipeline) |
| Embedding/Reranker models | Need `--task embedding/rerank` |
| DeepSeek-R1-Distill-Qwen-32B | No NVIDIA Playbook support |
| Qwen3-235B-A22B | Needs two Sparks |
| S5 execution_profiles.yaml | WP 3.2 scope |
| worker_models.yaml governance | WP 3.2 scope |
| runtimes.yaml ↔ Agent Spec auto-sync | Own WP (future) |

---

## 12. Review Comments (Triangle)

### ChatGPT (structural critique, 2026-03-20)

Key points adopted:
1. **65536 not Spike-proven** → adopted 32768 as default. Confirmed by smoke test.
2. **Phase execution** → adopted 3-wave approach (stabilize → extend → expand).
3. **"No negative effect on chat quality" is unproven** → removed. Reworded to
   "FC parser always-on for designated worker-capable profiles."
4. **GPT-OSS-20B worker experimental** → acknowledged. FC works, but model has
   stagnation issues in multi-turn loops.
5. **Nemotron-Nano FC test-first** → deferred to Wave 3 as experimental.

### Gemini (detail review, 2026-03-20)

Key points adopted:
1. **Top 5 vs Top 6 count** → clarified: FP4+FP8 of same model = one logical entry.
2. **VRAM monitoring at 0.85** → added to smoke test protocol.
3. **`--trust-remote-code` consistency** → to be verified for all new scripts.

---

## 13. Changed Files Log

### Wave 1 (2026-03-20)

**Spark Repo (`D:\Lab\Spark`):**

| File | Action | Key Changes |
|------|--------|-------------|
| `profiles/vllm_qwen8b_start.sh` | UPDATED | FC hermes, max 32768, gpu-mem 0.85 |
| `profiles/vllm_qwen32b_start.sh` | UPDATED | FC hermes, max 32768, gpu-mem 0.85 |
| `profiles/vllm_gptoss20b_start.sh` | UPDATED | FC openai+gptoss, max 32768 |
| `profiles/vllm_qwen14b_start.sh` | CREATED | Spike Top 3, FC hermes, NVFP4 |
| `profiles/vllm_qwen8b_fp8_start.sh` | CREATED | Spike Top 2, FC hermes, pre-quantized FP8 |
| `agent/specs/vllm_qwen8b.yaml` | UPDATED | default 32768, allowed [..32768] |
| `agent/specs/vllm_qwen32b.yaml` | UPDATED | default 32768, allowed [..32768] |
| `agent/specs/vllm_gptoss20b.yaml` | UPDATED | default 32768, allowed [..65536] |
| `agent/specs/vllm_qwen14b.yaml` | CREATED | New spec |
| `agent/specs/vllm_qwen8b_fp8.yaml` | CREATED | New spec |

**Main Repo (`D:\Lab`):**

| File | Action | Key Changes |
|------|--------|-------------|
| `workspace/master.md` | UPDATED | v1.21.0: Two Repos fix |
| `Gepetto/EC/router/config/runtimes.yaml` | UPDATED | 2 new profiles, all max_seq_len 32768, GPT-OSS tools:true |

### Wave 2 (2026-03-20)

**Spark Repo (`D:\Lab\Spark`):**

| File | Action | Key Changes |
|------|--------|-------------|
| `profiles/vllm_llama8b_start.sh` | UPDATED | max 8192→32768, gpu-mem 0.70→0.85 |
| `profiles/vllm_llama70b_start.sh` | UPDATED | max 4096→32768 |
| `profiles/vllm_gptoss120b_start.sh` | UPDATED | max 4096→16384 (32k OOM), gpu-mem 0.90 |
| `profiles/vllm_phi4_start.sh` | UPDATED | max 8192→32768, gpu-mem 0.70→0.85 |
| `profiles/trt_qwen32b_start.sh` | UPDATED | max 8192→32768, budget 0.15→0.25 |
| `profiles/trt_qwen30b_start.sh` | UPDATED | max 8192→32768, budget 0.15→0.25 |
| `profiles/trt_phi4_start.sh` | UPDATED | max 8192→32768 |
| `profiles/trt_llama70b_start.sh` | UPDATED | max 8192→32768, budget 0.15→0.25 |
| `profiles/trt_llama4scout_start.sh` | UPDATED | max 8192→32768 |
| `profiles/trt_gptoss120b_start.sh` | UPDATED | max 8192→32768, budget 0.15→0.20 |
| `agent/specs/vllm_llama8b.yaml` | UPDATED | default 32768, allowed [..32768] |
| `agent/specs/vllm_llama70b.yaml` | UPDATED | default 32768, allowed [..32768] |
| `agent/specs/vllm_gptoss120b.yaml` | UPDATED | default 16384, allowed [..16384] (32k OOM) |
| `agent/specs/vllm_phi4.yaml` | UPDATED | default 32768, allowed [..32768] |
| `agent/specs/trt_qwen32b.yaml` | UPDATED | default 32768/0.25, allowed [..32768] |
| `agent/specs/trt_qwen30b.yaml` | UPDATED | default 32768/0.25, allowed [..32768] |
| `agent/specs/trt_phi4.yaml` | UPDATED | default 32768, allowed [..32768] |
| `agent/specs/trt_llama70b.yaml` | UPDATED | default 32768/0.25, allowed [..32768] |
| `agent/specs/trt_llama4scout.yaml` | UPDATED | default 32768, allowed [..32768] |
| `agent/specs/trt_gptoss120b.yaml` | UPDATED | default 32768/0.20, allowed [..32768] |

**Main Repo (`D:\Lab`):**

| File | Action | Key Changes |
|------|--------|-------------|
| `Gepetto/EC/router/config/runtimes.yaml` | UPDATED | All TRT max_seq_len→32768, vLLM Phi-4→32768, vLLM GPT-OSS 120B→16384 |
