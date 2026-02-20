# LIFM Research Backlog
> **Purpose:** Verified research items from completed section work that target future sections. Single source of truth — consult at Step 3 (Research Brief) of each new section. Remove items once integrated into a section draft.
>
> **Format:** Grouped by target section. Each item: What, Status, Source(s), Origin.

Last updated: 2026-02-11
Origin: Section 1 Research (2026-02-09) + Section 2 Benchmark Tracker findings (2026-02-10/11)

---

## Section 1 — Conceptual Primitives

| Item | Finding | Source(s) | Notes |
|---|---|---|---|
| **RB-3B-002: Reward Mechanics for 1.5** | Causal chain: reward signal → policy update → behavior change. Three-paradigm comparison: RLHF (scalar from learned reward model), RLVR (binary from programmatic verifier), DPO (implicit from preference pairs — no RL loop). On-policy vs. off-policy distinction (exploration vs. static). What a reward model is (auxiliary NN, trained on preference data, outputs scalar score). Reward hacking (proxy judge vulnerability). Reward vs. loss function conceptual difference (reward = what behaviors we want; loss = how we nudge weights). Clarify separation of three concepts: signal source vs. objective function vs. optimization loop. High-entropy token targeting as mechanism insight (→ links to 3B.2.1 context box, arXiv 2506.01939). | 3B Revision Script (full data in Change 4 spec); arXiv 2506.01939 (high-entropy tokens); arXiv 2501.12948 (R1 GRPO); Rafailov et al. 2023 (DPO) | Target: Section 1.5 (Training at a Glance). Consolidates reward/RL mechanics at conceptual primitive level. |

---

## Section 3A — Architecture

| Item | Finding | Source(s) | Notes |
|---|---|---|---|
| **Engram** | Real. External conditional memory module. Separates static pattern retrieval from dynamic reasoning. Deterministic hash-based lookups (O(1)). Jan 2026. | arXiv [2601.07372] | Connected to DeepSeek V4 speculation. Standalone paper is real regardless. |
| **DSA (DeepSeek Sparse Attention)** | Plausible. Fine-grained sparse attention for long-context efficiency. Tied to DeepSeek-V3.2-Speciale on HuggingFace. No standalone paper. | HuggingFace [deepseek-ai/DeepSeek-V3.2-Speciale], [deepseek-ai/DeepSeek-V3.2-Exp] | → 3A.2 (Attention Variants). V3.2-Exp confirms DSA is real and deployed. |
| **mHC (Manifold-Constrained Hyper-Connections)** | Real paper. Training optimization for deep networks — improves scalability, bypasses GPU memory constraints for aggressive parameter expansion. Co-authored by DeepSeek founder. | Introl blog, arXiv context, Jan 2026 | → 3A or 3B. Training stability technique. |
| **Mamba-3** | Real. ICLR 2026 submission. MIMO formulation, trapezoidal discretization, complex-valued states. | OpenReview [HwCvaJOiCj], Scribd [937928450] | Not yet deployed. 🔭 Future Horizon only. |
| **LLaDA** | Real. Masked Diffusion Model for language. Experimental, not deployed. | OpenReview [KnqiC0znVF], arXiv [2502.09992] | 🔭 Future Horizon only. |
| **Qwen3-Next Architecture** | New architecture: hybrid attention, highly sparse MoE, multi-token prediction. 80B-A3B model. Sep 2025. | Qwen blog, Wikipedia "Qwen" | → 3A.1 (Dense vs. MoE) or 3A.6 (Hybrid Architectures). |

---

## Section 3B — Training Paradigm

| Item | Finding | Source(s) | Notes |
|---|---|---|---|
| **Cascade Distillation** | Real. Training method used for Ministral 3. | arXiv [2601.08584] | Distillation technique for small models. |
| **GSPO** | Real. Qwen team. Sequence-level importance ratios for alignment. | arXiv [2507.18071] | Too deep for Section 1 → redirect here. |
| **SAPO** | Real. RLVR algorithm variant. | arXiv [2511.20347] | → 3B.1 file (Training Methods). |
| **LUSPO** | Real. RLVR algorithm variant. | arXiv [2602.05261] | → 3B.1 file (Training Methods). |
| **RLVR (Reinforcement Learning with Verifiable Rewards)** | Real paradigm. Growing adoption for math/code. Phi-4-Mini-Reasoning (3.8B, RLVR-trained) as concrete example. | Multiple sources (Raschka, arXiv), arXiv [2504.21233] | 1 line in Section 1.5, full treatment here. |
| **Llama 4 Co-Distillation** | Maverick co-distilled from Behemoth (teacher) using novel dynamic loss weighting. | Meta Model Card, HuggingFace Blog "Welcome Llama 4" | New distillation technique. |
| **MetaP** | Llama 4 hyperparameter tuning methodology, likely inspired by MuP. | HuggingFace Blog "Welcome Llama 4" | Training optimization. |

---

## Section 3D — Numeric Precision

| Item | Finding | Source(s) | Notes |
|---|---|---|---|
| **NVFP4** | Real. Blackwell-native FP4 quantization. NVIDIA provides DeepSeek-R1-NVFP4 and DeepSeek-V3.1-NVFP4 on HuggingFace. Requires TensorRT-LLM. ~1.6× memory reduction vs FP8. | HuggingFace [nvidia/DeepSeek-R1-NVFP4], [nvidia/DeepSeek-V3.1-NVFP4] | Concrete deployed example for 3D.3 (Hardware-Accelerated Precision). |

---

## Section 5A — Model Ecosystem / Families

| Item | Finding | Source(s) | Notes |
|---|---|---|---|
| **DeepSeek V4** | ⚠️ NOT released as of 2026-02-09. Speculation only. Expected mid-Feb 2026 (Lunar New Year). | The Information (leak), no official source | Re-check after 2026-02-20. If released, update landscape across multiple sections. |
| **Llama 4 Behemoth** | Previewed but NOT released. Teacher model for Scout/Maverick. Outperforms GPT-4.5, Claude Sonnet 3.7, Gemini 2.0 Pro on STEM benchmarks. Still training. | Meta Blog "Llama 4 herd" | Monitor for release. |

---

## Section 6 — Runtime Layer

| Item | Finding | Source(s) | Notes |
|---|---|---|---|
| **Harvest** | Real. Peer-to-peer GPU caching for LLM inference. Datacenter technique. Feb 2026. | arXiv [2602.00328] | → 6.3 (Memory Management) or 7A. |

---

## Section 8 — API & Interface

| Item | Finding | Source(s) | Notes |
|---|---|---|---|
| **RLM-Qwen3-8B** | Real. Recursive LM with Python REPL context management. | arXiv [2512.24601], primeintellect.ai/blog/rlm | Interesting for tool-use / agentic patterns. 🔭 Future Horizon in Section 1, full treatment here or 11A. |

---

## Section 3A.4 — KV Cache

| Item | Finding | Source(s) | Notes |
|---|---|---|---|
| **Cache-Reuse First-Fill TTFT Spike** | First P3 run (4096 input tokens) consistently shows 5–15× higher TTFT than median across all 6 models and both engines. Pattern: rep1 = 300–2700ms, rep2/rep3 = 38–260ms. Caused by KV-cache first-fill / cache-reuse initialization. Disappears on subsequent runs. | LIFM Benchmark Tracker (Measured, 2026-02-10/11) | Concrete evidence for KV-cache warmup cost. Affects TTFT measurement methodology. |

---

## Section 6 — Runtime Layer

| Item | Finding | Source(s) | Notes |
|---|---|---|---|
| **Engine-Architecture Inversion on Sm120** | TRT-LLM wins Dense decode by 9–20%. vLLM wins MoE decode by 11–23% (Qwen3-30B-A3B). Scout MoE: tied/slight TRT advantage. Root cause: 14/34 CutlassFusedMoE tactics fail on Sm120 for FP4 MoE. Fewer experts (Scout=16) → less exposure to bug → smaller gap. | LIFM Benchmark Tracker (Measured, 2026-02-10/11) | Central finding for engine selection guidance. |
| **TRT-LLM Autotuner Sm120 Kernel Bugs** | 14 failed profiling tactics for `trtllm::fused_moe::gemm2` on Sm120. `free_gpu_memory_fraction` also affects Sm120 kernel selection: MoE + 0.90 crashes at runtime, MoE + 0.50 works. | LIFM Benchmark Tracker (Measured, 2026-02-10) | Version-specific (TRT 1.3.0rc2). Re-check on next TRT release. |
| **`max_seq_len` vs `max_num_tokens` (TRT-LLM)** | NOT equivalent. `max_num_tokens` = per-iteration batch token budget. `max_seq_len` = context window. Without explicit `max_seq_len`, TRT infers from model config (up to 131K) → 85.5 GiB KV-cache on 8B model → 44% throughput loss. | LIFM Benchmark Tracker (Measured, 2026-02-10) | Critical config trap. Also referenced in Section 2 Common Traps and Section 7A. |
| **Container Start Times** | vLLM: 30s (8B) to 478s (120B). TRT-LLM: 76s (8B) to 207s (70B). vLLM scales steeply with model size; TRT is more stable. 70B on vLLM needs >385s → default 300s timeout fails. | LIFM Benchmark Tracker (Measured, 2026-02-10/11) | Relevant for 6.1 overview and 7A.5 container config. |
| **`free_gpu_memory_fraction` Not Performance-Neutral** | 0.90 vs 0.50 = ~2% decode throughput difference at batch=1 on Dense (Qwen3-32B). Likely KV-cache layout planning effect with larger pool. | LIFM Benchmark Tracker (Measured, 2026-02-10) | Subtle but measurable. |
| **TRT-LLM Prefill Universally Faster** | TRT-LLM TTFT_sse is 6–47% faster than vLLM across all 6 models (Dense and MoE). Confirmed after TTFT measurement fix (v1.2.0). | LIFM Benchmark Tracker (Measured, 2026-02-10/11) | Important nuance: TRT wins prefill even when it loses decode (MoE). |

---

## Section 7A — Pre-flight / Launch Config

| Item | Finding | Source(s) | Notes |
|---|---|---|---|
| **`max_seq_len` MANDATORY for TRT-LLM** | Without it: model infers native context → massive KV-cache over-allocation. 8B model: 131K context → 85.5 GiB KV-cache → 44% throughput loss. Fix: `--max_seq_len 8192` (or actual working context). | LIFM Benchmark Tracker (Measured, 2026-02-10) | Top priority for 7A.2. |
| **`max_batch_size 1` for TRT-LLM MoE on Sm120** | Default 2048 → CUDA Graph warmup crash (`cudaErrorIllegalInstruction`) on MoE models. Sm120 Cutlass kernel bug at certain batch sizes (observed: batch_size=28). | LIFM Benchmark Tracker (Measured, 2026-02-10) | 7A.1 or engine-specific config. |
| **Container Timeout 600s for Large Models** | vLLM 70B: ~385s startup (load + compile + CUDA Graph warmup). Default 300s timeout fails. 120B: 478s. | LIFM Benchmark Tracker (Measured, 2026-02-10/11) | 7A.5 container/environment config. |
| **Dense vs MoE `free_gpu_memory_fraction` Split** | Dense: 0.90 works (vLLM parity). MoE: 0.50 required (Sm120 workaround). MoE + 0.90 crashes at runtime, not just warmup. | LIFM Benchmark Tracker (Measured, 2026-02-10) | TRT-LLM specific. Version-dependent (1.3.0rc2). |

---

## Section 8 — API & Interface

| Item | Finding | Source(s) | Notes |
|---|---|---|---|
| **Reasoning Model Streaming Semantics Differ by Engine** | vLLM streams GPT-OSS output as `delta.content`. TRT-LLM streams as `delta.reasoning_content` with empty/role-only chunks during thinking. TTFT measurement must differentiate TTFT_sse (first event) from TTFT_text (first content). | LIFM Benchmark Tracker (Measured, 2026-02-11) | 8.4 Streaming. Also affects 8.1 API standards (response format not standardized for reasoning models). |
| **`stream_options.include_usage` Rejected by TRT-LLM** | TRT-LLM sometimes returns 400/422 when `stream_options: {include_usage: true}` is sent. Client needs fallback (retry without). | LIFM Benchmark Tracker (Measured, 2026-02-11) | 8.1 API compatibility. OpenAI-compatible ≠ identical. |

---

*Items are removed from this backlog once integrated into a section draft.*
