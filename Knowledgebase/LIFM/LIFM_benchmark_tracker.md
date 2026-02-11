# LIFM Benchmark Tracker — DGX Spark Section 2
**Created:** 2026-02-10 | **Last Update:** 2026-02-11T05:30 CST
**Purpose:** Single handoff document on chat abort. Contains work order, process, status, and all results.

---

## ⚡ CURRENT STATUS

> **Phase:** 1 — Benchmarks ✅ COMPLETE (all 6 models × 2 engines)
> **Last completed step:** Phase 1.6 — GPT-OSS-120B (MoE) ✅ + TTFT Diagnosis ✅
> **Next step:** Phase 2.1 — Reproducibility Checklist + Handoff
> **Blocker:** None
> **Resolved:** GPT-OSS required 6 fixes: per-model quant method (MXFP4), --dtype bfloat16, tiktoken mount alignment, sanity reasoning_content fallback, bench_single.py reasoning_content SSE parsing, TTFT measurement split (ttft_sse + ttft_text)

---

## PROCESS OVERVIEW

| Phase | Step | Description | Status |
|---|---|---|---|
| 0 | **0a** | Review old test docs | ✅ DONE |
| 0 | **0b** | Analyze test scripts | ✅ DONE |
| 0 | **0c** | Check runtime currency (NGC) | ✅ DONE |
| 0 | **0d** | Check model revisions (HF) | ✅ DONE |
| 0 | **0e** | Document system baseline | ✅ DONE |
| 0 | **0f** | Lock engine flags + decisions | ✅ DONE |
| 0 | **0g** | Build tools + deploy to Spark | ✅ DONE |
| 1 | **1.1** | Benchmark: Llama-8B × 2 engines | ✅ DONE |
| 1 | **1.2** | Benchmark: Qwen3-30B-A3B (MoE) × 2 engines | ✅ DONE |
| 1 | **1.3** | Benchmark: Qwen3-32B × 2 engines | ✅ DONE |
| 1 | **1.4** | Benchmark: Scout-17B-16E × 2 engines | ✅ DONE |
| 1 | **1.5** | Benchmark: Llama-70B × 2 engines | ✅ DONE |
| 1 | **1.6** | Benchmark: GPT-OSS-120B × 2 engines | ✅ DONE |
| 2 | **2.1** | Reproducibility checklist + handoff | ⬜ TODO |

---

## 🔴 CRITICAL FINDING: TRT-LLM `max_seq_len` on DGX Spark

### Problem
TRT-LLM 1.3.0rc2 infers `max_seq_len` from the model config when not explicitly set. For Llama-3.1-8B this means `max_seq_len=131072`. The `--max_num_tokens 8192` flag is **not** equivalent to vLLM's `--max-model-len 8192` — it controls per-iteration batch tokens, not context window.

Consequence: TRT-LLM allocated **85.5 GiB** for KV-cache (for a context we never use), CUDA Graphs warmed up with `max_seq_len=131072`, and decode throughput was capped at **21.4 tok/s** — a 44% loss vs vLLM.

### Fix
Added `--max_seq_len 8192` as explicit CLI flag to `trtllm-serve` in `run_matrix.sh` v0.2.1. Also added `max_seq_len: 8192` in the YAML as belt-and-suspenders.

### Result
Decode throughput jumped from 21.4 to **41.2 tok/s** (+93%). TRT-LLM is now **11–18% faster** than vLLM on this model.

### Impact on Template 2
The `--max_seq_len` flag is now mandatory for all TRT-LLM runs. Without it, every model will over-allocate based on its native context window (8K–131K depending on model).

### Commit
`8037657` — `fix(trt): add --max_seq_len 8192 to prevent KV-cache over-allocation`

---

## 🔴 CRITICAL FINDING: TRT-LLM MoE CUDA Graph Crash on DGX Spark (Sm120)

### Problem
TRT-LLM 1.3.0rc2 crashes with `cudaErrorIllegalInstruction` during CUDA Graph warmup when loading MoE models (Qwen3-30B-A3B-FP4) with default `max_batch_size=2048`.

Root cause: The Autotuner profiles 34 batch sizes for CUDA Graph capture. 14 Cutlass TMA Warp-Specialized Grouped GEMM tactics fail for FP4 MoE on Sm120 (GB10). At certain batch sizes (observed at batch_size=28), a faulty kernel path executes instead of being skipped, triggering an illegal instruction.

Key log lines:
- `[Autotuner] Failed when profiling runner=<...MoERunner...>, tactic=6` — `Failed to initialize cutlass TMA WS grouped gemm`
- `Total failed profiling tactics occurs: 14 for custom_op=trtllm::fused_moe::gemm2`
- `CUDA error: an illegal instruction was encountered` during `_capture_generation_cuda_graphs`

### Fix (Two Changes)
1. **`--max_batch_size 1`** added to TRT-LLM CLI. With batch=1, only one CUDA Graph is warmed, avoiding the faulty kernel paths at higher batch sizes. This matches our concurrency=1 test profile.
2. **`free_gpu_memory_fraction` set to 0.50 for MoE models.** Initially thought to be precautionary (v0.2.2 attempted revert to 0.90), but MoE+0.90 crashes at runtime with `cudaErrorIllegalInstruction` in the sampler — the larger KV-cache pool changes scheduler heuristics and triggers different (defective) Sm120 Cutlass kernel paths. v0.2.3 splits by model type: Dense=0.90 (vLLM parity), MoE=0.50 (Sm120 workaround).

### Result
TRT-LLM starts successfully and delivers 53.2–53.9 tok/s decode throughput. However, vLLM is 11–23% faster on decode for this MoE model (see Phase 1.2 results). TRT-LLM's MoE kernel path on Sm120 appears not fully optimized — the 14 failed Autotuner tactics suggest the fastest FP4 MoE kernels are unavailable on this architecture.

### Impact on Template 2
- `--max_batch_size 1` is now set for all TRT-LLM runs (matches concurrency=1 test profile)
- `free_gpu_memory_fraction:` **Dense=0.90, MoE=0.50** (v0.2.3 split — fraction affects Sm120 kernel selection for MoE)
- MoE models may show different engine preference than Dense models on GB10

### Commits
- `793953c` — `fix(trt): reduce free_gpu_memory_fraction 0.90→0.50 for MoE models`
- `5a657b3` — `fix(trt): add --max_batch_size 1 to prevent CUDA Graph warmup crash`

---

## 🟡 CRITICAL FINDING: TTFT Measurement Split for Reasoning Models

### Problem
bench_single.py v1.1.0 measured TTFT as "first non-empty content/reasoning_content delta". For GPT-OSS-120B on TRT-LLM, this produced ~1s TTFT at P1 (256 input tokens), appearing 14× slower than vLLM (~165ms). This was a measurement artifact, not an engine performance difference.

### Root Cause
TRT-LLM and vLLM stream GPT-OSS reasoning output differently:
- **vLLM:** Output arrives as `delta.content` — TTFT_sse and TTFT_text are ~90ms apart (1–2 role-only chunks before text)
- **TRT-LLM:** First SSE event arrives after ~42–58ms (faster than vLLM!), but `reasoning_content` text appears ~1–2s later. Between first event and first text: empty/role-only chunks during internal reasoning computation.

The v1.1.0 TTFT definition ("first non-empty text delta") conflated Engine Prefill Latency with Model Reasoning Time, making them indistinguishable.

### Fix (bench_single.py v1.2.0 + run_matrix.sh v0.2.11)
TTFT is now measured at two points:
- **`ttft_sse_s`**: Time to first SSE event (any, including empty/role-only) — **Primary TTFT for engine comparison**
- **`ttft_text_s`**: Time to first non-empty content/reasoning_content delta — **Reasoning/Thinking Time indicator**
- `ttft_s` (primary, backwards-compatible) maps to `ttft_sse_s`
- `decode_tps` uses `ttft_text_s` for correct decode-phase calculation

### Validation (Diagnosis Runs with v1.2.0)

**vLLM GPT-OSS (Run 20260211_042817):**
| Tier | TTFT_sse | TTFT_text | Delta |
|---|---|---|---|
| P1 | 78.7ms | 170.2ms | +90ms (constant) |
| P2 | 80.1ms | 168.4ms | +88ms |
| P3 | 77.6ms | 169.0ms | +91ms |

vLLM streams GPT-OSS as `content` with ~90ms constant offset (stream format overhead, no reasoning delay).

**TRT-LLM GPT-OSS (Run 20260211_042222):**
| Tier | TTFT_sse | TTFT_text | Delta |
|---|---|---|---|
| P1 | 49.8ms | 978.0ms | +928ms (input-dependent) |
| P2 | 42.2ms | 1133.9ms | +1092ms |
| P3 | 57.1ms | 2053.0ms | +1996ms |

TRT-LLM prefill (TTFT_sse) is 26–47% faster than vLLM — consistent with all other models. The TTFT_text delay is GPT-OSS "Thinking Time" (grows with input length), not engine latency.

### Impact on Phase 1.1–1.5
None. Non-reasoning models have no reasoning_content fallback; TTFT was measured correctly. Only GPT-OSS-120B is affected.

### Impact on Phase 1.6
Decode tok/s values from v1.1.0 runs remain valid (token counts and total time unchanged). TTFT values from v1.1.0 runs correspond to `ttft_text_s`. Engine comparison uses TTFT_sse from v1.2.0 diagnosis runs.

### Commits
- `feat(ttft): split TTFT into ttft_sse + ttft_text for stream-semantic diagnosis`

---

## PHASE 1 RESULTS

### Phase 1.1: Llama-3.1-8B-Instruct-FP4 ✅

#### vLLM 26.01 — Run 20260210_124752
| Metric | P1 (256/256) | P2 (1024/512) | P3 (4096/512) |
|---|---|---|---|
| **Decode tok/s (median)** | 37.35 | 36.57 | 34.52 |
| **TTFT ms (median)** | — | — | 48.5 |
| Variance | <0.3% across tiers | | |
| finish_reason | length | length | length |

Container load: ~30s | Sanity: PASS

#### TRT-LLM 1.3.0rc2 — ❌ MISCONFIGURED Run 20260210_130447 (no max_seq_len)
> **Invalidated.** Results below are from the misconfigured run without `--max_seq_len`. Kept for documentation only.

| Metric | P1 | P2 | P3 |
|---|---|---|---|
| Decode tok/s | 21.4 | 21.4 | 21.4 |
| TTFT ms (P3) | — | — | 42.7 |
| KV-Cache alloc | 85.5 GiB | | |
| max_seq_len (inferred) | 131072 | | |

Root cause: `--max_num_tokens 8192` does not set context window. TRT-LLM inferred `max_seq_len=131072` from model config. See "Critical Finding" above.

#### TRT-LLM 1.3.0rc2 — ✅ CORRECTED Run 20260210_135220 (with --max_seq_len 8192)
| Metric | P1 (256/256) | P2 (1024/512) | P3 (4096/512) |
|---|---|---|---|
| **Decode tok/s (median)** | 41.4 | 41.2 | 40.9 |
| **TTFT ms (median)** | 34.0 | 35.2 | 45.4 |
| Cold TTFT (P2) | 181.8 | | |
| Variance | <0.5% across tiers | | |
| finish_reason | length | length | length |
| KV-Cache alloc | 84.5 GiB (fraction-fill, but max_seq_len=8193) | | |
| max_seq_len (log) | 8193 | | |

Container load: 76s | Sanity: PASS (153ms)

**Note — P3 rep1 TTFT outlier:** 342.4ms on first P3 run (cache_reuse first-fill), rep2/rep3 = 45.4/44.2ms. Median correctly takes rep2.

**Note — Thermal:** GPU hit 56°C (= T.Limit) after run, triggering extended cooldown. Monitor between models.

#### Engine Comparison: Llama-8B (corrected)
| Metric | vLLM | TRT-LLM | Delta |
|---|---|---|---|
| P1 Decode tok/s | 37.35 | 41.4 | **TRT +11%** |
| P2 Decode tok/s | 36.57 | 41.2 | **TRT +13%** |
| P3 Decode tok/s | 34.52 | 40.9 | **TRT +18%** |
| P3 TTFT ms | 48.5 | 45.4 | TRT 6% faster |

TRT-LLM advantage grows with input length (11% → 18%), suggesting more efficient prefill/KV-cache handling at scale.

Both engines show the expected slight throughput decline with increasing input length. vLLM: 37.35→34.52 (−7.6%), TRT: 41.4→40.9 (−1.2%). TRT-LLM is more stable across tiers.

### Phase 1.2: Qwen3-30B-A3B-FP4 (MoE) ✅

**Note:** vLLM was tested first. TRT-LLM required two fixes before successful run (see Critical Finding: MoE CUDA Graph Crash).

**vLLM support note:** Old test matrix (vLLM 25.12) had Qwen3-30B-A3B as ❌. With vLLM 26.01 it runs without issues.

#### vLLM 26.01 — Run 20260210_141647
| Metric | P1 (256/256) | P2 (1024/512) | P3 (4096/512) |
|---|---|---|---|
| **Decode tok/s (median)** | 66.4 | 64.6 | 59.2 |
| **TTFT ms (median)** | 49.6 | 51.8 | 65.5 |
| Variance | <0.5% across tiers | | |
| finish_reason | length | length | length |

Container load: ~261s | Sanity: PASS (3660ms)

**Note — P3 rep1 TTFT outlier:** 587.8ms on first P3 run (cache_reuse first-fill), rep2/rep3 = 65.5/63.6ms. Median correctly takes rep2. Same pattern as Llama-8B TRT.

#### TRT-LLM 1.3.0rc2 — ❌ CRASHED Run (default max_batch_size=2048, free_gpu_memory_fraction=0.90)
> **Failed.** `cudaErrorIllegalInstruction` during CUDA Graph warmup at batch_size=28. See Critical Finding: MoE CUDA Graph Crash.

#### TRT-LLM 1.3.0rc2 — ✅ CORRECTED Run 20260210_144333 (max_batch_size=1, free_gpu_memory_fraction=0.50)
| Metric | P1 (256/256) | P2 (1024/512) | P3 (4096/512) |
|---|---|---|---|
| **Decode tok/s (median)** | 53.9 | 53.8 | 53.2 |
| **TTFT ms (median)** | 28.8 | 30.7 | 38.1 |
| Variance | <0.3% across tiers | | |
| finish_reason | length | length | length |
| KV-Cache alloc | 3.0 GiB | | |
| Model weights | 16.85 GB | | |
| Autotuner failed tactics | 14 (CutlassFusedMoE gemm2, Sm120) | | |

Container load: 96s | Sanity: PASS (701ms)

**Note — P3 rep1 TTFT outlier:** 307.6ms on first P3 run (cache_reuse first-fill), rep2/rep3 = 37.3/38.1ms. Consistent pattern across all runs.

#### Engine Comparison: Qwen3-30B-A3B (MoE)
| Metric | vLLM | TRT-LLM | Delta |
|---|---|---|---|
| P1 Decode tok/s | 66.4 | 53.9 | **vLLM +23%** |
| P2 Decode tok/s | 64.6 | 53.8 | **vLLM +20%** |
| P3 Decode tok/s | 59.2 | 53.2 | **vLLM +11%** |
| P3 TTFT ms | 65.5 | 38.1 | **TRT 42% faster** |

**Inverted result vs Llama-8B Dense:** On the Dense model, TRT-LLM was 11–18% faster. On MoE, vLLM wins decode by 11–23%. TRT-LLM has faster prefill (TTFT) in both cases.

Likely cause: 14 failed Autotuner tactics for CutlassFusedMoE on Sm120 mean TRT-LLM falls back to slower FP4 MoE kernel paths. This is a TRT-LLM/Sm120 limitation, not a configuration issue.

**Comparison with old baseline (TRT 1.2.0rc6):** Old = 39.5 tok/s → New TRT = 53.9 tok/s (+36%). New vLLM = 66.4 tok/s (+68% vs old TRT).

**MoE vs Dense efficiency:** Qwen3-30B-A3B (3B active) vs Llama-8B (8B active): vLLM 66.4 vs 37.4 tok/s = **1.8× MoE advantage** despite 3.75× total parameter difference.

### Phase 1.3: Qwen3-32B-FP4 (Dense) ✅

**Note:** TRT-LLM tested first (no issues), vLLM second. Both clean runs.

#### TRT-LLM 1.3.0rc2 — ❌ SUPERSEDED Run 20260210_145025 (fraction=0.50)
> **Superseded** by Run 20260210_154405 below. This run used `free_gpu_memory_fraction=0.50` (inherited from MoE workaround). v0.2.3 corrected Dense models to 0.90 for vLLM parity.

| Metric | P1 | P2 | P3 |
|---|---|---|---|
| Decode tok/s | 10.9 | 10.8 | 10.3 |
| TTFT ms | 106.2 | 108.8 | 123.6 |

#### TRT-LLM 1.3.0rc2 — ✅ CORRECTED Run 20260210_154405 (fraction=0.90, v0.2.3)
| Metric | P1 (256/256) | P2 (1024/512) | P3 (4096/512) |
|---|---|---|---|
| **Decode tok/s (median)** | 11.2 | 11.0 | 10.5 |
| **TTFT ms (median)** | 103.6 | 107.5 | 119.8 |
| Variance | <0.5% across tiers | | |
| finish_reason | length | length | length |

Container load: 131s | Sanity: PASS (2897ms)

**Note — P3 rep1 TTFT outlier:** 1272.5ms on first P3 run (cache_reuse first-fill), rep2/rep3 = 116.4/119.8ms.

**Thermal:** GPU reached 62°C post-run (6°C above T.Limit). Extended cooldown triggered.

**Note — fraction=0.90 vs 0.50:** ~2% higher decode throughput with 0.90 (consistent across all tiers). Likely better KV-cache layout planning with larger pool. Confirms fraction is not performance-neutral even at batch=1.

#### vLLM 26.01 — Run 20260210_150351
| Metric | P1 (256/256) | P2 (1024/512) | P3 (4096/512) |
|---|---|---|---|
| **Decode tok/s (median)** | 10.0 | 9.9 | 9.6 |
| **TTFT ms (median)** | 121.7 | 124.7 | 140.4 |
| Variance | <0.5% across tiers | | |
| finish_reason | length | length | length |

Container load: 262s | Sanity: PASS (6236ms)

**Note — P3 rep1 TTFT outlier:** 1506.4ms on first P3 run, rep2/rep3 = 137.4/140.4ms.

#### Engine Comparison: Qwen3-32B (Dense)
| Metric | vLLM | TRT-LLM | Delta |
|---|---|---|---|
| P1 Decode tok/s | 10.0 | 11.2 | **TRT +12%** |
| P2 Decode tok/s | 9.9 | 11.0 | **TRT +11%** |
| P3 Decode tok/s | 9.6 | 10.5 | **TRT +9%** |
| P3 TTFT ms | 140.4 | 119.8 | **TRT 15% faster** |

**Consistent with Llama-8B Dense:** TRT-LLM wins on both Dense models. Margin similar (9–12% vs 11–18%), confirming Dense advantage for TRT across model sizes.

**Comparison with old baseline (TRT 1.2.0rc6):** Old TRT = 8.4 tok/s → New TRT = 11.0 tok/s (+31%). Old vLLM = 9.7 tok/s → New vLLM = 9.9 tok/s (+2%). TRT gained significantly more from the version upgrade.

**MoE vs Dense (same family):** Qwen3-30B-A3B (3B active) vs Qwen3-32B (32B active), same tokenizer:
- vLLM: 66.4 vs 10.0 tok/s = **6.6× MoE advantage**
- TRT: 53.9 vs 11.2 tok/s = **4.8× MoE advantage**
- MoE uses 10.6× fewer active parameters for 5–7× higher throughput — the defining advantage of Mixture-of-Experts on bandwidth-limited hardware.

### Phase 1.4: Llama-4-Scout-17B-16E-Instruct-FP4 (MoE) ✅

**Note:** TRT-LLM tested first (fraction=0.50 via v0.2.3 MoE path), vLLM second. Both clean runs.

#### TRT-LLM 1.3.0rc2 — Run 20260210_155844 (fraction=0.50, max_batch_size=1)
| Metric | P1 (256/256) | P2 (1024/512) | P3 (4096/512) |
|---|---|---|---|
| **Decode tok/s (median)** | 17.4 | 17.3 | 17.1 |
| **TTFT ms (median)** | 78.3 | 83.8 | 108.8 |
| Variance | <0.3% across tiers | | |
| finish_reason | length | length | length |

Container load: 182s | Sanity: PASS (661ms)

**Note — P3 rep1 TTFT outlier:** 883.5ms on first P3 run (cache_reuse first-fill), rep2/rep3 = 108.8/90.0ms.

**Thermal:** GPU reached 59°C post-run (3°C above T.Limit). Extended cooldown triggered.

#### vLLM 26.01 — Run 20260210_161454
| Metric | P1 (256/256) | P2 (1024/512) | P3 (4096/512) |
|---|---|---|---|
| **Decode tok/s (median)** | 17.4 | 17.1 | 16.4 |
| **TTFT ms (median)** | 168.2 | 173.4 | 192.9 |
| Variance | <0.5% across tiers | | |
| finish_reason | length | length | length |

Container load: 252s | Sanity: PASS (6657ms)

**Note — P3 rep1 TTFT outlier:** 1240.2ms on first P3 run (cache_reuse first-fill), rep2/rep3 = 187.7/192.9ms.

**Thermal:** GPU reached 59°C post-run. Extended cooldown triggered.

#### Engine Comparison: Scout-17B-16E (MoE)
| Metric | vLLM | TRT-LLM | Delta |
|---|---|---|---|
| P1 Decode tok/s | 17.4 | 17.4 | **Tied** |
| P2 Decode tok/s | 17.1 | 17.3 | **TRT +1%** |
| P3 Decode tok/s | 16.4 | 17.1 | **TRT +4%** |
| P3 TTFT ms | 192.9 | 108.8 | **TRT 44% faster** |

**Inverted vs Qwen3-30B-A3B MoE:** On Qwen3 MoE, vLLM won decode by 11–23%. On Scout MoE, TRT-LLM matches or slightly wins decode. Major difference: TRT-LLM prefill (TTFT) is consistently ~2× faster than vLLM across all tiers.

**Possible explanation:** Scout uses 16 experts (vs Qwen3's 128 experts with 8 active). Fewer experts = fewer MoE routing decisions = less exposure to defective Cutlass kernels. TRT-LLM's MoE overhead is lower with Scout's architecture.

**Decode throughput context:** 17 tok/s places Scout between Qwen3-32B Dense (10–11 tok/s) and Qwen3-30B-A3B MoE (53–66 tok/s). Scout has more active parameters per token than Qwen3-30B-A3B (which activates only 3B), explaining the lower throughput despite being MoE.

### Validation: modelopt_fp4 Flag Change (v0.2.4)

**Context:** v0.2.4 changed `--quantization modelopt` → `modelopt_fp4` for all vLLM runs. Required validation that old runs (1–4) remain valid.

**Method:** Re-run Llama-8B (Model 1) on vLLM with new flag, compare to original Run 20260210_124752.

| Metric | Original (modelopt) | Retest 1 (warm GPU) | Retest 2 (cold GPU) |
|---|---|---|---|
| P1 tok/s | 37.35 | 34.6 (−7.4%) | 36.7 (−1.7%) |
| P2 tok/s | 36.57 | 34.0 (−7.0%) | 35.9 (−1.8%) |
| P3 tok/s | 34.52 | 32.1 (−7.0%) | 33.8 (−2.1%) |

**Retest 1 (Run 170848):** GPU was still warm from prior 70B run. 7% delta = thermal throttling, not kernel difference.

**Retest 2 (Run 180029):** Clean cooldown. ≤2.1% delta = within normal run-to-run variance.

**Conclusion:** `modelopt_fp4` activates the same NVFP4 kernel path as `modelopt` did on these models. Old runs 1–4 are valid. No re-run required.

### Phase 1.5: Llama-3.3-70B-Instruct-FP4 (Dense) ✅

**Note:** TRT-LLM tested first (v0.2.4, timeout issue discovered on vLLM), vLLM second (v0.2.5, timeout 300s→600s). Both clean runs.

#### TRT-LLM 1.3.0rc2 — Run 20260210_164700
| Metric | P1 (256/256) | P2 (1024/512) | P3 (4096/512) |
|---|---|---|---|
| **Decode tok/s (median)** | 5.5 | 5.4 | 5.3 |
| **TTFT ms (median)** | 195.1 | 200.4 | 216.5 |
| Variance | <0.5% across tiers | | |
| finish_reason | length | length | length |

Container load: 207s | Sanity: PASS (802ms)

**Note — P3 rep1 TTFT outlier:** 2322.8ms on first P3 run (cache_reuse first-fill), rep2/rep3 = 216.5/216.3ms.

#### vLLM 26.01 — Run 20260210_172908
| Metric | P1 (256/256) | P2 (1024/512) | P3 (4096/512) |
|---|---|---|---|
| **Decode tok/s (median)** | 4.6 | 4.5 | 4.5 |
| **TTFT ms (median)** | 230.5 | 235.0 | 258.8 |
| Variance | <0.5% across tiers | | |
| finish_reason | length | length | length |

Container load: 387s | Sanity: PASS (4384ms)

**Note — P3 rep1 TTFT outlier:** 2691.6ms on first P3 run (cache_reuse first-fill), rep2/rep3 = 270.4/258.8ms.

**Note — vLLM timeout:** First attempt failed at 300s timeout (v0.2.4). 70B loading takes ~245s + compile + CUDA Graph warmup = ~385s total. Fixed in v0.2.5 (timeout 300s→600s).

#### Engine Comparison: Llama-70B (Dense)
| Metric | vLLM | TRT-LLM | Delta |
|---|---|---|---|
| P1 Decode tok/s | 4.6 | 5.5 | **TRT +20%** |
| P2 Decode tok/s | 4.5 | 5.4 | **TRT +20%** |
| P3 Decode tok/s | 4.5 | 5.3 | **TRT +18%** |
| P3 TTFT ms | 258.8 | 216.5 | **TRT 16% faster** |

**Consistent with all Dense models:** TRT-LLM wins decode on all three Dense models (8B: +11–18%, 32B: +9–12%, 70B: +18–20%). The advantage grows with model size.

**Bandwidth limitation clearly visible:** 70B at 4.5–5.5 tok/s vs. 8B at 34–41 tok/s. The 70B model is ~8.75× larger, throughput ~7–8× lower — near-linear bandwidth scaling on GB10 (273 GB/s).

**Comparison with old baseline (TRT 1.2.0rc6):** Old TRT = 3.9 tok/s → New TRT = 5.4 tok/s (+38%). Significant improvement from version upgrade.

### Phase 1.6: GPT-OSS-120B-MXFP4 (MoE) ✅

**Note:** GPT-OSS is a reasoning model (OpenAI native format, MXFP4 precision). Required 6 fixes before successful benchmarking: per-model quantization method (MXFP4 vs NVFP4), `--dtype bfloat16` for vLLM, tiktoken mount path alignment, sanity check reasoning_content fallback, bench_single.py reasoning_content SSE parsing, and TTFT measurement split. See version history v0.2.6–v0.2.11.

**TTFT Note:** All TTFT values below use the corrected TTFT_sse metric (first SSE event) from v1.2.0 diagnosis runs. Decode tok/s values are from the primary v1.1.0 runs (unaffected by TTFT fix). See Critical Finding: TTFT Measurement Split.

#### vLLM 26.01 — Run 20260211_034512 (v1.1.0) + Diagnosis Run 20260211_042817 (v1.2.0)
| Metric | P1 (256/256) | P2 (1024/512) | P3 (4096/512) |
|---|---|---|---|
| **Decode tok/s (median)** | 35.0 | 34.5 | 33.7 |
| **TTFT_sse ms (median)** | 78.7¹ | 80.1¹ | 77.6¹ |
| **TTFT_text ms (median)** | 170.2¹ | 168.4¹ | 169.0¹ |
| Variance | <0.3% decode | | |
| finish_reason | length | length | length |

¹ TTFT values from v1.2.0 diagnosis run. Original v1.1.0 run TTFT (=TTFT_text): 165.2/174.3/146.9ms.

Container load: 478s | Sanity: PASS (1722ms)

**Note — P3 rep1 TTFT outlier:** 979.0ms on first P3 run (cache_reuse first-fill), rep2/rep3 = 146.9/144.2ms. Same pattern as all other models.

**Note — vLLM TTFT_sse vs TTFT_text:** Constant ~90ms offset across all tiers. vLLM streams GPT-OSS output as `delta.content` with 1–2 role-only chunks before text. No reasoning delay.

#### TRT-LLM 1.3.0rc2 — Run 20260211_035642 (v1.1.0) + Diagnosis Run 20260211_042222 (v1.2.0)
| Metric | P1 (256/256) | P2 (1024/512) | P3 (4096/512) |
|---|---|---|---|
| **Decode tok/s (median)** | 35.3 | 33.0 | 33.4 |
| **TTFT_sse ms (median)** | 49.8¹ | 42.2¹ | 57.1¹ |
| **TTFT_text ms (median)** | 978.0¹ | 1133.9¹ | 2053.0¹ |
| Variance | <0.6% decode | | |
| finish_reason | length | length | length |

¹ TTFT values from v1.2.0 diagnosis run. Original v1.1.0 run TTFT (=TTFT_text): 1002.8/1045.1/2052.1ms.

Container load: 106s | Sanity: PASS (1018ms)

**Note — TRT-LLM TTFT_text delay:** 928ms (P1) → 1092ms (P2) → 1996ms (P3) gap between TTFT_sse and TTFT_text. Input-length-dependent, consistent with internal reasoning computation. TRT-LLM streams empty/role-only chunks during GPT-OSS "thinking time" before text output begins.

**Note — P3 rep1 TTFT_text:** 2078.8ms — no cache_reuse first-fill pattern (unlike other models). TRT-LLM TTFT_text for GPT-OSS is consistently high due to reasoning delay, not cold-cache effects.

#### Engine Comparison: GPT-OSS-120B (MoE) — Corrected
| Metric | vLLM | TRT-LLM | Delta |
|---|---|---|---|
| P1 Decode tok/s | 35.0 | 35.3 | **Tied (+1%)** |
| P2 Decode tok/s | 34.5 | 33.0 | **vLLM +5%** |
| P3 Decode tok/s | 33.7 | 33.4 | **Tied (+1%)** |
| P1 TTFT_sse ms | 78.7 | 49.8 | **TRT 37% faster** |
| P2 TTFT_sse ms | 80.1 | 42.2 | **TRT 47% faster** |
| P3 TTFT_sse ms | 77.6 | 57.1 | **TRT 26% faster** |
| Container Start | 478s | 106s | **TRT 4.5× faster** |

**Decode practically identical:** Both engines deliver ~34 tok/s with ±5% variation. No clear winner on decode for this model.

**TTFT_sse confirms universal pattern:** TRT-LLM prefill is faster on all 6 models (Dense and MoE). The original v1.1.0 data appeared to show vLLM 14× faster, but this was a measurement artifact from conflating engine prefill with reasoning delay.

**GPT-OSS Reasoning Delay (TTFT_text − TTFT_sse):**
- vLLM: ~90ms constant (stream format overhead, not reasoning)
- TRT-LLM: 928ms (P1) → 1092ms (P2) → 1996ms (P3) — input-length-dependent, genuine reasoning computation time
- The difference in reasoning delay between engines is notable: TRT-LLM appears to buffer reasoning output before streaming, while vLLM starts streaming immediately. This is a serving-layer behavior difference, not a model quality difference.

**Comparison with old baseline (TRT 1.2.0rc6):**
- Old vLLM = 35.1 tok/s → New vLLM = 34.5 tok/s (~equal)
- Old TRT = ~29.5 tok/s → New TRT = 33.0 tok/s (+12%)

**MoE comparison:** GPT-OSS-120B vs Qwen3-30B-A3B (3B active):
- vLLM: 34.5 vs 66.4 tok/s — Qwen3-MoE 1.9× faster
- GPT-OSS activates significantly more parameters per token than Qwen3-30B-A3B, explaining the lower throughput despite both being MoE models.

---

## WORK ORDER (Compact)

### Goal
6 models × 2 engines on DGX Spark → Master Decision Table with (Measured) values.

### Platform
DGX Spark: GB10, 128 GB LPDDR5X, 273 GB/s

### Engines
| Engine | Docker Image | Version |
|---|---|---|
| vLLM | `nvcr.io/nvidia/vllm:26.01-py3` | 26.01 (vLLM 0.13.0) |
| TensorRT-LLM | `nvcr.io/nvidia/tensorrt-llm/release:1.3.0rc2` | 1.3.0rc2 |

### Test Matrix — 6 Models
| # | Model | Type | Param | Active | Precision | Function |
|---|---|---|---|---|---|---|
| 1 | nvidia/Llama-3.1-8B-Instruct-FP4 | Dense | 8B | 8B | FP4 | Baseline |
| 2 | nvidia/Qwen3-32B-FP4 | Dense | 32B | 32B | FP4 | Mid-range |
| 3 | nvidia/Llama-3.3-70B-Instruct-FP4 | Dense | 70B | 70B | FP4 | Bandwidth limit |
| 4 | nvidia/Qwen3-30B-A3B-FP4 | MoE | 30B | 3B | FP4 | Comparison with #2 |
| 5 | nvidia/Llama-4-Scout-17B-16E-Instruct-FP4 | MoE | 17B×16E | tbd | FP4 | Flagship |
| 6 | openai/gpt-oss-120b | MoE | 120B | tbd | MXFP4 | Showcase |

### Prompt Tiers & Protocol
- P1: ~256 in / 256 out (Decode speed)
- P2: ~1024 in / 512 out (Balanced)
- P3: ~4096 in / 512 out (Prefill, KV cache)
- Protocol: Cold(1×P2) → Discard(1×P1) → Warm(3×P1,P2,P3) → Median
- Batch:1 | Temp:0.0 | Spec Decoding:OFF | TTFT:client-side | Token counts:exact (per-model tokenizer)

### Run Order
1→8B, 2→MoE-30B, 3→Dense-32B, 4→Scout-17B, 5→70B, 6→120B

---

## PHASE 0a: TEST DOCS REVIEW ✅

### Critical Deltas

**1. Runtime versions were OUTDATED** → Resolved: new images installed (see 0c)

**2. HF cache paths DIVERGENT**
- vLLM uses: `~/.cache/huggingface/hub/` (only Phi-4 present)
- TRT-LLM uses: `~/trtllm/hf-cache/hub/` (all 6 models + extras)
→ Both engines can mount same cache, but mount paths differ

**3. Old Baselines (vLLM 25.12 / TRT 1.2.0rc6, temp=0.2, 2 runs)**
| Model | Engine | Decode tok/s | VRAM GB |
|---|---|---|---|
| Qwen3-32B-FP4 | vLLM | 9.7 | 84.5 |
| Qwen3-32B-FP4 | TRT | 8.4 | ~82 |
| Qwen3-30B-A3B-FP4 | TRT | 39.5 | 41.5 |
| GPT-OSS-120B | vLLM | 35.1 | 84.9 |
| GPT-OSS-120B | TRT | ~29.5 | 72 |
| Llama-70B-FP4 | TRT | 3.9 | 50.9 |

### Reusable Findings
1. vLLM NVFP4: `--quantization modelopt` MANDATORY (otherwise BF16 fallback 108GB!)
2. GPT-OSS Tiktoken: cache mount + `TIKTOKEN_RS_CACHE_DIR` env required
3. Docker flags mandatory: `--ipc=host --ulimit memlock=-1 --ulimit stack=67108864 --network host`
4. Memory util at conc=1: NO perf difference 0.30 vs 0.70
5. Pattern B (multi-container TRT): FAILED (2-18x slowdown)
6. MoE vs Dense (30B-A3B vs 32B): TRT: 39.5 vs 8.0 tok/s = **5x MoE advantage**

---

## PHASE 0b: TEST SCRIPTS ANALYSIS ✅

### 8 Gaps vs Work Order

| # | Gap | Severity | Solution |
|---|---|---|---|
| 1 | No Cold/Discard/Warm protocol | 🔴 | Wrapper `run_matrix.sh` |
| 2 | No prefill tok/s | 🟡 | TTFT proxy: `input_tok / TTFT_sec` |
| 3 | No input token counts logged | 🟡 | 5-line patch: `usage.prompt_tokens` |
| 4 | Token limits wrong | 🟢 | Adjust CLI flags |
| 5 | Median missing | 🟡 | Post-processing or patch |
| 6 | Load time separate | 🟢 | Use shell scripts |
| 7 | **Prompts too short for P2/P3!** | 🔴 | **Token generator `make_prompts.py`** |
| 8 | Shell scripts old versions | 🟢 | ENV override |

**GAP 7 Detail:** Existing prompts: Short~150, Med~300, Long~500 tokens. Work order needs P1~256, P2~1024, P3~4096. Solution: `make_prompts.py` with token targeting ±2% per model tokenizer.

### Tool Build Decision (Post-0b/0f)

**Original plan (T1–T4):**
| # | Tool | Purpose |
|---|---|---|
| T1 | `make_prompts.py` | Token targeting per model tokenizer |
| T2 | `run_matrix.sh` | Cold/Discard/Warm orchestrator |
| T3 | Patch benchmark_vllm.py | +prompt_tokens, +median, temp=0.0 |
| T4 | Patch benchmark_trtllm.py | +prompt_tokens, +median, temp=0.0 |

**Revised plan (post review — T3+T4 → `bench_single.py`):**

Rationale: Both engines serve the same OpenAI-compatible `/v1/chat/completions` endpoint. Invasively patching two 542-line scripts creates more breakpoints than a new ~250-line script targeting exactly the interface `run_matrix.sh` expects. Decision was **consensus of all 3 reviewers** (Claude, ChatGPT, Gemini).

| # | Tool | Purpose | Status |
|---|---|---|---|
| T1 | `make_prompts.py` v1.2.0 | Token targeting per model tokenizer | ✅ DONE |
| T2 | `run_matrix.sh` v0.2.1 | Cold/Discard/Warm orchestrator | ✅ DONE |
| ~~T3~~ | ~~Patch benchmark_vllm.py~~ | ~~Replaced~~ | ❌ CANCELLED |
| ~~T4~~ | ~~Patch benchmark_trtllm.py~~ | ~~Replaced~~ | ❌ CANCELLED |
| T3+T4 | `bench_single.py` v1.0.0 | Unified single-shot inference client | ✅ DONE |

---

## PHASE 0c: RUNTIME CURRENCY ✅

### NGC Currency Check (web search 2026-02-10)
| Engine | Installed | NGC Latest | Up to date? |
|---|---|---|---|
| vLLM | 26.01-py3 (vLLM 0.13.0, CUDA 13.1.1) | **26.01** (Jan 2026) | ✅ YES |
| TensorRT-LLM | 1.3.0rc2 | **1.3.0rc2** | ✅ YES |

- No running containers: `docker ps` → empty ✅
- vLLM 26.01 release notes: DGX Spark support, NVFP4 quantization, FlashInfer
- TRT-LLM 1.3.0rc2: PyTorch-based architecture, Llama 4 support, FP4 Gemm+AllReduce

---

## PHASE 0d: MODEL REVISIONS ✅

### All 6 Work Order Models Verified Current (⚙ 2026-02-10)

| # | Model | Disk | HF Last Updated | Current? |
|---|---|---|---|---|
| 1 | nvidia/Llama-3.1-8B-Instruct-FP4 | 5.7G | 2025-09-15 | ✅ |
| 2 | nvidia/Qwen3-32B-FP4 | 20G | 2025-09-09 | ✅ |
| 3 | nvidia/Llama-3.3-70B-Instruct-FP4 | 40G | 2025-08-22 | ✅ |
| 4 | nvidia/Qwen3-30B-A3B-FP4 | 17G | 2025-09-10 | ✅ |
| 5 | nvidia/Llama-4-Scout-17B-16E-Instruct-FP4 | 61G | 2025-12-12 | ✅ |
| 6 | openai/gpt-oss-120b | 183G | 2025-08-26 | ✅ |

**Note:** HF repo names use "NVFP4" (e.g. `Llama-3.1-8B-Instruct-NVFP4`), cache dirs use "FP4". These are aliases of the same repo.

---

## PHASE 0e: SYSTEM BASELINE ✅

### System Info
| Parameter | Value |
|---|---|
| DGX OS | 7.4.0 (2026-02-04) |
| Ubuntu | 24.04.3 LTS (Noble) |
| CUDA | 13.0 (V13.0.88) |
| nvidia-smi Driver | 580.126.09 |
| Docker | 29.1.3 |
| GPU | NVIDIA GB10 |

### GPU Baseline (Idle)
| Parameter | Value |
|---|---|
| GPU Temp (idle) | 40°C |
| GPU T.Limit | 56°C |
| GPU Clock (idle) | 208 MHz |
| GPU Clock (App Default) | 2418 MHz |
| GPU Clock (Max) | 3003 MHz |
| Power (idle) | 4.26W |
| VRAM total | 128 GB (unified) |
| VRAM reported | N/A (nvidia-smi shows N/A for unified memory) |

### Thermal Note
- T.Limit at 56°C → Throttling risk under load, monitor GPU temp between models
- Idle at 40°C → 16°C headroom to throttle

---

## PHASE 0f: ENGINE FLAGS & DECISIONS ✅

### Final Decisions (Review: Claude + ChatGPT + Gemini → Gepetto Go)

| # | Question | Decision | Rationale | Source |
|---|---|---|---|---|
| 1 | vLLM for MoE models (Qwen3-30B-A3B, Scout)? | **YES, attempt** | Old matrix = vLLM 25.12; 26.01 has new MoE support. Log errors completely (head+tail). | Consensus all 3 |
| 2 | Align KV cache dtype? | **NO — keep defaults, document all knobs** | Decision table should reflect operator reality (defaults). Instead of forcing: capture all relevant default knobs per engine (KV dtype, attention backend, scheduling, TP, compilation). Avoids "mystery delta box". | Claude + ChatGPT |
| 3 | max_model_len | **8192** (power-of-2) | Sufficient for P3(4096) + output(512) + template overhead. On OOM → 6144, mark run as "Reduced context cap due to OOM". | Gemini + ChatGPT |
| 4 | Test 70B early stopping on TRT? | **YES** | Make version impact (1.2.0rc6→1.3.0rc2) visible. If persists = hard decision table entry. | Consensus all 3 |
| 5 | Prompt generator tokenizer strategy? | **Per-model tokenizer** | Llama-only produces different token loads per model for same text → prefill measurement not comparable. `make_prompts.py` loads per-model tokenizer, pads to target, writes `manifest.json`. | ChatGPT (Claude revised) |
| 6 | Prefill metric | **TTFT proxy with warning label** | Formula: `input_tokens / TTFT`. Label: "Prefill tok/s (TTFT-proxy, includes overhead)". Server metrics (vLLM `/metrics`, TRT stats) as second channel where available. | Consensus + ChatGPT |
| 7 | Wrapper vs manual? | **Minimal wrapper `run_matrix.sh`** | Abort-on-first-failure per model+engine, continue matrix. `nvidia-smi` temp/clock/power before+after each run. Sanity prompt (1× short) before benchmark per model. | Consensus + ChatGPT |

### Additional Measures (adopted from ChatGPT review)

| Measure | Description | Where |
|---|---|---|
| **A) Log stability knobs** | Per engine capture: attention backend, KV dtype default, scheduling mode, TP/PP size, compilation mode, paged attention, max batch tokens | Template 2 (Engine Flags) |
| **B) Log GPU clocks/temp/power** | `nvidia-smi` before and after each run; wrapper logs results | `run_matrix.sh` |
| **C) Sanity prompt** | 1× short prompt per model×engine before benchmark: generates? stops correctly? no NaNs? | `run_matrix.sh` (first action after container start) |

### Template 2: Engine Flags & Runtime Knobs ✅

#### Environment Setup (before all runs)

```bash
# Load HF token (once per session)
cd ~/gepetto-spark
source ~/.config/gepetto/secrets.env
echo $HF_TOKEN   # Verify token is loaded

# Image variables (updated for this benchmark)
export VLLM_IMAGE="nvcr.io/nvidia/vllm:26.01-py3"
export TRT_IMAGE="nvcr.io/nvidia/tensorrt-llm/release:1.3.0rc2"

# Tiktoken mount (only for GPT-OSS-120B, otherwise leave empty)
export TIKTOKEN_MOUNT=""
# For GPT-OSS-120B (aligned with Gepetto workbench profiles):
# vLLM: -v ~/trtllm/tiktoken-cache:/root/.cache/tiktoken -e TIKTOKEN_CACHE_DIR=/root/.cache/tiktoken
# TRT-LLM: -v ~/trtllm/tiktoken-cache:/tiktoken-cache -e TIKTOKEN_RS_CACHE_DIR=/tiktoken-cache
```

#### Part A — Explicit CLI Flags

| Flag | vLLM 26.01 | TRT-LLM 1.3.0rc2 | Note |
|---|---|---|---|
| max_model_len / max_seq_len | `--max-model-len 8192` | `--max_seq_len 8192` | **⚠️ TRT: MANDATORY.** Without it, TRT infers from model config (up to 131K). See Critical Finding. |
| max_num_tokens | n/a | `--max_num_tokens 8192` | TRT only: per-iteration batch token budget. NOT context window! |
| max_batch_size | n/a | `--max_batch_size 1` | **⚠️ TRT: MANDATORY.** Default=2048 causes CUDA Graph warmup crash on MoE models (Sm120 kernel bug). See Critical Finding: MoE CUDA Graph Crash. |
| GPU Memory | `--gpu-memory-utilization 0.90` | `free_gpu_memory_fraction:` Dense=0.90, MoE=0.50 (YAML) | v0.2.3: Split by model type. MoE+0.90 triggers Sm120 Cutlass kernel bug at runtime (not just warmup). Dense=0.90 for vLLM parity. |
| KV-Cache Dtype | `--kv-cache-dtype auto` (default) | `dtype: auto` (YAML, default) | **Decision #2: keep defaults, log effective value in Part B** |
| Quantization | `--quantization modelopt_fp4` (NVFP4) or `mxfp4` (MXFP4) | auto-detect | vLLM: MANDATORY. v0.2.4: `modelopt`→`modelopt_fp4` for NVFP4. v0.2.6: per-model quant method. GPT-OSS = `mxfp4`. |
| Dtype | `--dtype auto` (default) or `bfloat16` (MXFP4) | auto | v0.2.7: GPT-OSS requires `--dtype bfloat16` on vLLM. All NVFP4 models use `auto`. |
| Spec Decoding | OFF (default) | OFF (default) | Explicitly not enabled |
| Tensor Parallel | `--tensor-parallel-size 1` | TP=1 (default) | Explicitly documented |
| Trust Remote Code | `--trust-remote-code` | `--trust_remote_code` | Both require it |
| Overlap Scheduler | n/a | Default (ON) | **Do not disable** — real perf profile; log in Part B |
| CUDA Graphs (vLLM) | Default (ON) | n/a | enforce-eager only on crash → Template 5 |
| Temperature | 0.0 (client-side) | 0.0 (client-side) | Set in benchmark script |
| Batch Size | 1 (client-side) | 1 (client-side) | Concurrency=1 |
| Extra Env Vars | `HF_TOKEN` | `HF_TOKEN` | Always. GPT-OSS additionally: `TIKTOKEN_RS_CACHE_DIR` |

#### Part B — Default Knobs (live values from engine logs)

> **⚠️ RULE: Part B MUST be filled after first successful start per engine, BEFORE benchmarks begin.**

**vLLM 26.01 (from Llama-8B run):**
> To be filled from vLLM startup logs (available on Spark)

**TRT-LLM 1.3.0rc2 (from Llama-8B corrected run):**

| Knob | Value | Source |
|---|---|---|
| Execution Backend | PyTorch backend | `Using LLM with PyTorch backend` |
| Attention Runtime | `chunked_prefill=False, cache_reuse=True, chunk_size=8192` | Startup log |
| KV Cache dtype (configured) | auto | CLI |
| KV Cache dtype (effective) | Checkpoint KV quantization (FP4/FP8 — not explicitly logged) | `Using checkpoint KV quantization` |
| Paged Attention | Yes, 32 tokens/block | `tokens_per_block=32` |
| CUDA Graphs | Active, 34 batch sizes (1–128) | Startup log |
| Overlap Scheduler | Enabled (default) | `disable_overlap_scheduler=False` |
| Scheduling Mode | GUARANTEED_NO_EVICT | `capacity_scheduler_policy` |
| Autotuner | Enabled, cache size=56 | Startup log |
| PDL | Enabled | Startup log |
| Max Batch Size | 2048 | Startup log |
| Pipeline Parallel | 1 | Startup log |
| Sampler | TorchSampler | Startup log |
| Weight Transfer | Skipped (integrated GPU, unified memory) | `Skipping device transfer` |

#### Part C — Docker Run Commands

```bash
# === vLLM ===
docker run --rm -d \
  --name vllm-bench \
  --ipc=host \
  --ulimit memlock=-1 \
  --ulimit stack=67108864 \
  --network host \
  -e HF_TOKEN="${HF_TOKEN}" \
  ${TIKTOKEN_MOUNT} \
  -v /home/gepetto/trtllm/hf-cache/hub:/root/.cache/huggingface/hub \
  ${VLLM_IMAGE} \
  python3 -m vllm.entrypoints.openai.api_server \
    --model ${MODEL_HANDLE} \
    --max-model-len 8192 \
    --gpu-memory-utilization 0.90 \
    --tensor-parallel-size 1 \
    --quantization modelopt_fp4 \
    --trust-remote-code \
    --port 8001

# === TensorRT-LLM ===
docker run --rm -d \
  --name trt-bench \
  --ipc=host \
  --ulimit memlock=-1 \
  --ulimit stack=67108864 \
  --network host \
  -e HF_TOKEN="${HF_TOKEN}" \
  ${TIKTOKEN_MOUNT} \
  -v /home/gepetto/trtllm/hf-cache/hub:/root/.cache/huggingface/hub \
  -v /tmp/extra-llm-api-config.yml:/app/extra-llm-api-config.yml \
  ${TRT_IMAGE} \
  trtllm-serve serve ${MODEL_HANDLE} \
    --max_seq_len 8192 \
    --max_num_tokens 8192 \
    --max_batch_size 1 \
    --trust_remote_code \
    --extra_llm_api_options /app/extra-llm-api-config.yml \
    --port 8001
```

**`/tmp/extra-llm-api-config.yml` (generated by run_matrix.sh):**
```yaml
# Generated by run_matrix.sh v0.2.3 — fraction varies by model type
print_iter_log: false
max_seq_len: 8192
kv_cache_config:
  free_gpu_memory_fraction: 0.90   # Dense models (MoE: 0.50)
```

#### Model-Specific Overrides

| Model | Override | Reason |
|---|---|---|
| GPT-OSS-120B | Enable tiktoken mount (see setup above) | Tiktoken cache required |
| GPT-OSS-120B | `--quantization mxfp4` (not modelopt_fp4) | MXFP4 native format |
| GPT-OSS-120B | `--dtype bfloat16` on vLLM | MXFP4 requires explicit dtype |
| GPT-OSS-120B / Llama-70B | On OOM: `max-model-len` → 6144, mark as "Reduced context cap" | 128G unified memory limit |
| MoE models on vLLM | On crash: retry with `--enforce-eager`, document in Template 5 | CUDA Graphs + MoE potentially unstable |

---

## PHASE 0g: TOOLS BUILD ✅

### Tool Status (all 3 reviewers: Claude + ChatGPT + Gemini)

| # | Tool | Version | File | Status |
|---|---|---|---|---|
| T1 | `make_prompts.py` | v1.2.0 | `tools/make_prompts.py` | ✅ DONE |
| T2 | `run_matrix.sh` | v0.2.11 | `tools/run_matrix.sh` | ✅ DONE |
| T3+T4 | `bench_single.py` | v1.2.0 | `tools/bench_single.py` | ✅ DONE |

### T1: `make_prompts.py` v1.2.0 ✅
- Per-model tokenizer, token-ID-based, 2 directive tiers
- SHA256 checksums, decode-drift tracking
- Output: `prompts/manifest.json` + prompt files per model×tier

### T2: `run_matrix.sh` v0.2.11 ✅
- Shell wrapper orchestrating Cold/Discard/Warm protocol per model×engine
- Calls `bench_single.py` for actual inference measurement
- 3-round review (Claude+ChatGPT+Gemini), 10 fixes applied in v0.1.0→v0.2.0
- v0.2.1: Added `--max_seq_len 8192` to TRT-LLM launch (CLI + YAML)
- v0.2.2: Attempted revert to 0.90 for all — MoE crashed at runtime (not just warmup)
- v0.2.3: Split by model type: Dense=0.90 (vLLM parity), MoE=0.50 (Sm120 Cutlass workaround)
- v0.2.4: Fix --quantization modelopt → modelopt_fp4 (Llama-70B strict validation crash)
- v0.2.5: Fix container timeout 300s→600s (70B vLLM needs ~385s to start)
- v0.2.6: Per-model quantization method (NVFP4=modelopt_fp4, MXFP4=mxfp4)
- v0.2.7: `--dtype bfloat16` for vLLM on GPT-OSS (MXFP4 requires explicit dtype)
- v0.2.8: Tiktoken mount path alignment with working Gepetto workbench profiles
- v0.2.9: Sanity check reasoning_content fallback (GPT-OSS content=null)
- v0.2.10: bench_single.py v1.1.0: SSE parser reasoning_content fallback + median None-filter
- v0.2.11: bench_single.py v1.2.0: TTFT split (ttft_sse + ttft_text) + aggregation update

### T3+T4: `bench_single.py` v1.2.0 ✅

**Design decision:** New unified ~250-line script instead of invasive patches to two 542-line legacy scripts. Consensus of all 3 reviewers.

**Architecture:**
- Engine-agnostic: one script for vLLM + TRT-LLM (both speak OpenAI API)
- Raw `requests` + SSE parser (no `openai` library dependency)
- TTFT_sse = first SSE event (any, including empty/role-only) — primary TTFT
- TTFT_text = first non-empty content/reasoning_content delta
- Reasoning model support: content fallback to reasoning_content (GPT-OSS)
- Token counts exclusively from API `usage` (no client-side chunk counting)
- `stream_options.include_usage`: try with, auto-retry without on 400/422 (TRT-LLM compatibility)
- Determinism: `temperature=0.0` + `top_p=1.0`
- Auto-detect model ID via `/v1/models` + `--model-id` override

---

## REFERENCE: T2 ORCHESTRATOR SPECIFICATION

> *Archived from original work order. Serves as reference for Phase 1 benchmark runs.*

### Protocol per Model×Engine
```
1. Start container (Docker run from Template 2)
2. Wait for ready (health check: curl /health or /v1/models)
3. Sanity prompt (1× short — generates? stops correctly? no NaNs?)
4. Log nvidia-smi (temp, clock, power, VRAM) → pre_run.log
5. Cold run: 1×P2 → cold_start.json (TTFT = load + prefill)
6. Discard: 1×P1 → discard (warm up cache)
7. Warm runs: 3×P1, 3×P2, 3×P3 → warm_results.json
8. Log nvidia-smi → post_run.log
9. Stop container + 30s cooldown pause
```

### Run Order (from work order)
```
1→ Llama-8B (baseline, fast, sanity check for setup)
2→ Qwen3-30B-A3B (MoE, small, fast)
3→ Qwen3-32B (Dense, comparison with #2)
4→ Scout-17B-16E (MoE, medium)
5→ Llama-70B (Dense, bandwidth limit)
6→ GPT-OSS-120B (MoE, largest model, Tiktoken special case)
```

### Engines per Model
Each model tested on vLLM first, then TRT-LLM. Exception: if vLLM fails sanity prompt → skip, log in Template 5, continue to TRT.

### Error Handling (Decision #7)
- **Abort-on-first-failure per model+engine:** If a run within a model×engine combo fails → abort that combo, log error.
- **Continue matrix:** Start next model or engine. A broken model doesn't kill the session.
- **Timeout:** Max 10 minutes per inference call (for 120B at P3). Container start timeout: 5 minutes.

---

## PROMPT GENERATION: COMPLETED ✅

### Prerequisites
- **venv required:** `source ~/gepetto-bench/bin/activate` before running `make_prompts.py`
- Installed into venv: `transformers` 5.1.0, `tiktoken` 0.12.0
- PyTorch not installed (not needed — tokenizer-only usage, warning is harmless)

### Run Command
```bash
source ~/gepetto-bench/bin/activate
python3 tools/make_prompts.py \
  --cache-dir /home/gepetto/trtllm/hf-cache \
  --output-dir prompts \
  --models \
    nvidia/Llama-3.1-8B-Instruct-FP4 \
    nvidia/Qwen3-32B-FP4 \
    nvidia/Llama-3.3-70B-Instruct-FP4 \
    nvidia/Qwen3-30B-A3B-FP4 \
    nvidia/Llama-4-Scout-17B-16E-Instruct-FP4 \
    openai/gpt-oss-120b \
  --tiers P1 P2 P3
```

### Results: 18/18 prompts OK, 0 skipped

| Model | Tokenizer | Vocab | P1 (256) | P2 (1024) | P3 (4096) |
|---|---|---|---|---|---|
| Llama-3.1-8B-FP4 | TokenizersBackend | 128000 | 256 exact | 1024 exact | 4096 exact |
| Qwen3-32B-FP4 | Qwen2Tokenizer | 151643 | 256 exact | 1024 exact | 4096 exact |
| Llama-3.3-70B-FP4 | TokenizersBackend | 128000 | 256 exact | 1024 exact | 4096 exact |
| Qwen3-30B-A3B-FP4 | Qwen2Tokenizer | 151643 | 256 exact | 1024 exact | 4096 exact |
| Scout-17B-16E-FP4 | TokenizersBackend | 200000 | 256 exact | 1024 exact | 4095 (drift -1) |
| GPT-OSS-120B | TokenizersBackend | 199998 | 256 exact | 1024 exact | 4095 (drift -1) |

P3 drift of -1 token on Scout and GPT-OSS is within ±2% tolerance — negligible.

---

## KNOWN ISSUES (fix later, non-blocking)

| # | Issue | Severity | Note |
|---|---|---|---|
| 1 | Thermal check threshold 52°C too conservative | 🟡 | Spark hits 56°C under load (= T.Limit). Threshold triggers extended cooldown every run. Review after matrix complete. |
| 2 | Results path contains `tools/../results` | 🟢 | Cosmetic — `realpath` normalization in v0.3.0 |

---

## TEMPLATE OVERVIEW

| Template | Content | Status |
|---|---|---|
| Template 1 | System Baseline | ✅ DONE (Phase 0e) |
| Template 2 | Engine Flags + Knob Documentation | ✅ DONE (Phase 0f, updated v0.2.1) |
| Template 3 | Cold Start Results | 🔶 Phase 1 (Llama-8B done) |
| Template 4 | Warm Results (main data) | 🔶 Phase 1 (Llama-8B done) |
| Template 5 | Errors, Logs & Observations | ⬜ Phase 1 |
| Repro Checklist | Reproducibility Checklist | ⬜ Phase 2 |

---

## FILE INVENTORY

### Tools (tools/)
| File | Version | Lines | Purpose | Status |
|---|---|---|---|---|
| `make_prompts.py` | v1.2.0 | ~350 | Token-targeted prompt generator | ✅ |
| `run_matrix.sh` | v0.2.11 | ~700 | Benchmark orchestrator | ✅ |
| `bench_single.py` | v1.2.0 | ~300 | Unified inference client | ✅ |
| `benchmark_vllm.py` | v1.6.0 | 542 | Legacy (not used) | 🗄️ |
| `benchmark_trtllm.py` | v1.6.0 | 540 | Legacy (not used) | 🗄️ |
| `benchmark_engines.py` | v1.0.0 | — | Ollama-only (irrelevant) | 🗄️ |
| `test_coldstart_vllm.sh` | v1.0.0 | — | Legacy coldstart test | 🗄️ |
| `test_load_time_fixed.sh` | v1.1.0 | — | Legacy load-time test | 🗄️ |

### Results Directories
| Directory | Content | Status |
|---|---|---|
| `results/run_20260210_124752/` | Llama-8B vLLM | ✅ Valid |
| `results/run_20260210_130447/` | Llama-8B TRT-LLM (MISCONFIGURED — no max_seq_len) | ❌ Invalidated |
| `results/run_20260210_135220/` | Llama-8B TRT-LLM (CORRECTED — with max_seq_len 8192) | ✅ Valid |
| `results/run_20260210_141647/` | Qwen3-30B-A3B vLLM | ✅ Valid |
| `results/run_20260210_144333/` | Qwen3-30B-A3B TRT-LLM (CORRECTED — max_batch_size=1, frac=0.50) | ✅ Valid |
| `results/run_20260210_150351/` | Qwen3-32B vLLM | ✅ Valid |
| `results/run_20260210_145025/` | Qwen3-32B TRT-LLM (frac=0.50) | ❌ Superseded by 154405 |
| `results/run_20260210_154405/` | Qwen3-32B TRT-LLM (CORRECTED — frac=0.90, v0.2.3) | ✅ Valid |
| `results/run_20260210_155844/` | Scout-17B-16E TRT-LLM (frac=0.50, v0.2.3) | ✅ Valid |
| `results/run_20260210_161454/` | Scout-17B-16E vLLM | ✅ Valid |
| `results/run_20260210_164700/` | Llama-70B TRT-LLM | ✅ Valid |
| `results/run_20260210_170848/` | Llama-8B vLLM (validation retest 1, modelopt_fp4, warm GPU) | ⚠️ Thermal artifact (7% low) |
| `results/run_20260210_180029/` | Llama-8B vLLM (validation retest 2, modelopt_fp4, cold GPU) | ✅ Validates old runs (≤2.1%) |
| `results/run_20260210_171649/` | Llama-70B vLLM (FAILED — 300s timeout) | ❌ Invalidated |
| `results/run_20260210_172908/` | Llama-70B vLLM (v0.2.5, 600s timeout) | ✅ Valid |
| `results/run_20260211_034512/` | GPT-OSS-120B vLLM (v1.1.0) | ✅ Valid (Decode). TTFT = TTFT_text |
| `results/run_20260211_035642/` | GPT-OSS-120B TRT-LLM (v1.1.0) | ✅ Valid (Decode). TTFT = TTFT_text |
| `results/run_20260211_042222/` | GPT-OSS-120B TRT-LLM (v1.2.0, TTFT Diagnosis) | ✅ TTFT_sse + TTFT_text |
| `results/run_20260211_042817/` | GPT-OSS-120B vLLM (v1.2.0, TTFT Diagnosis) | ✅ TTFT_sse + TTFT_text |

### Output Structure (after Phase 1)
```
results/
├── run_YYYYMMDD_HHMMSS/
│   ├── run_meta.json
│   ├── errors.log
│   ├── nvidia--Llama-3.1-8B-Instruct-FP4/
│   │   ├── vllm/
│   │   │   ├── sanity.json
│   │   │   ├── pre_run_smi.log
│   │   │   ├── cold_start.json
│   │   │   ├── discard.json
│   │   │   ├── warm_P1_rep1.json ... warm_P3_rep3.json
│   │   │   ├── warm_results.json  (aggregated + medians)
│   │   │   └── post_run_smi.log
│   │   └── trtllm/
│   │       └── ...
│   ├── nvidia--Qwen3-32B-FP4/
│   │   └── ...
│   └── ...
```
