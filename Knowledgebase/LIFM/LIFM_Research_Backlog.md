# LIFM Research Backlog
> **Purpose:** Verified research items from completed section work that target future sections. Single source of truth — consult at Step 3 (Research Brief) of each new section. Remove items once integrated into a section draft.
>
> **Format:** Grouped by target section. Each item: What, Status, Source(s), Origin.

Last updated: 2026-02-09
Origin: Section 1 (Conceptual Primitives) Research, Steps 4–5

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
| **SAPO** | Real. RLVR algorithm variant. | arXiv [2511.20347] | → 3B.2 (Alignment methods). |
| **LUSPO** | Real. RLVR algorithm variant. | arXiv [2602.05261] | → 3B.2 (Alignment methods). |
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

*Items are removed from this backlog once integrated into a section draft.*
