# Part I – Section 3A: Compute Architecture
## "What the Model IS" – Dense vs. MoE, Attention Design

> **Guiding Principle:** *If I change X in my model's architecture, what happens to Y in my performance?*
> **Reference Platform:** NVIDIA DGX Spark (GB10 Grace Blackwell Superchip)
> **Depends on:** Section 2 (Hardware Layer)
> **Continues in:** Section 3A.3 (Context Window Design)

```
Last verified: 2026-02-12
Verification scope: parameter counts, model examples, attention variants, MoE routing, engine support, NVFP4 ecosystem, Spark Playbook alignment
Version: v0.9
```

---

## Why This Section Comes After Hardware

Section 2 established your hardware ceiling — the Spark's 128 GB unified memory and 273 GB/s bandwidth constraint. This section explains **what lives inside that ceiling**: the computational structure of the model itself.

Two architectural decisions dominate everything that follows:

1. **Dense or MoE?** — Determines how much of the model works on every token.
2. **Which attention mechanism?** — Determines how much memory the model consumes per token of context.

These are not user-configurable — they are fixed at training time. But they are the most important factors in **model selection**, because they determine memory behavior, speed characteristics, and which runtime configurations even make sense.

> Think of it this way: Section 2 told you the size of the room. This section tells you the body type of the thing you're putting in the room.

---

### 🔷 Spark-Native Precision: NVFP4

The DGX Spark's defining advantage is not just its 128 GB of unified memory — it is **native NVFP4 hardware acceleration** via Blackwell's 5th-generation Tensor Cores.

**What NVFP4 is:** A 4-bit floating-point format (E2M1) with two-level micro-block scaling — an FP8 (E4M3) scale factor per 16-value block, plus an FP32 per-tensor scale. This yields **≈4.5 bits per stored value (≈0.56 bytes per parameter)**, roughly 1.8× smaller than FP8 and 3.5× smaller than FP16. *(From source: NVIDIA NVFP4 blog, 2025.)*

**Why it matters:** Unlike software-emulated quantization (GGUF Q4_K_M on consumer GPUs), NVFP4 runs directly on Blackwell Tensor Cores — weights and activations remain in 4-bit floating point throughout matrix operations, with accumulation in FP16/FP32. NVIDIA reports ≤1% accuracy degradation vs. FP8 baselines across language benchmarks. *(From source: NVIDIA NVFP4 blog; DeepSeek-R1-0528-NVFP4 model card.)*

**The Spark math:** Throughout this section, use **Params × 0.56 = weight memory in GB** as the standard estimate. A 70B model needs ~39 GB for weights at NVFP4, leaving ~80 GB for KV cache, activations, and engine overhead. This is why NVFP4 is the **primary precision path on Spark** — it determines what fits and what doesn't.

> ⚠️ **NVFP4 ≠ MXFP4.** Some models (GPT-OSS-20B, GPT-OSS-120B) use MXFP4, which is a different quantization format with simpler power-of-two scaling per 32-value block. NVFP4's fractional FP8 scales per 16-value block provide better outlier representation. Don't conflate them in model selection. *(→ Full quantization comparison in Section 3D.)*

---

## 3A.1 🔴 Dense vs. MoE – The Fundamental Split

### What This Is About

Every transformer LLM processes input through a stack of layers. Each layer has two main parts: an **attention block** (which figures out what to focus on) and a **feed-forward network / FFN** (which does the actual "thinking" — transforming representations).

The fundamental architectural split is about the FFN:

- **Dense:** Every parameter in the FFN activates for every token. The full model works on every word.
- **MoE (Mixture of Experts):** The FFN is split into multiple "expert" sub-networks. A router selects only a few experts per token. Most of the model sits idle for any given token.

This single decision has cascading effects on memory, speed, quality, and quantization behavior.

> **Key Distinction: Training-Time Capacity vs. Inference-Time Behavior**
>
> Training-time capacity determines what the model *can learn* — how much knowledge and capability are baked into its weights. Inference-time architecture determines how that knowledge is *accessed per token* — how much compute and memory each generated token costs.
>
> This distinction is the key to understanding MoE: a 671B MoE model has 671B parameters worth of learned knowledge, but each token only costs ~37B parameters of compute. The quality comes from training breadth; the speed comes from inference sparsity.
>
> When evaluating models, always ask: "Is this about what the model learned, or about how it delivers what it learned?"

---

### 3A.1a 🔴 Dense Architecture

> **Scope:** This section explains *why* Dense architecture matters and *how it behaves*. Configuration flags, engine-specific behavior, and tuning live in Sections 6 and 7.

#### How It Works

In a Dense model, every token passes through every parameter. If a model has 70 billion parameters, all 70 billion participate in generating each output token. There is no routing, no selection, no sparsity. This is the original transformer design and still the most common architecture for models up to ~70B parameters.

#### Characteristics

**Memory:** Straightforward. Model footprint = total parameters × bytes per parameter. A 70B model at NVFP4 uses ~39 GB for weights. *(Rule-of-thumb: Params × 0.56)*

**Compute:** Predictable. Every token costs the same amount of computation — no "cheap" or "expensive" tokens.

**Speed (on the Spark):** Decode speed is directly determined by memory bandwidth. The GPU must read all model weights from memory for each generated token. At NVFP4, a 70B model requires reading ~39 GB per token. At 273 GB/s, the simplified theoretical maximum is ~7 tokens/s — roughly 2× faster than at FP8 (~70 GB read). Real engines achieve different rates through data reuse, compute/memory overlap, and kernel fusion. *(Rule-of-thumb. See Section 2.2 for measured Spark benchmarks.)*

**Quality:** Dense models are the most predictable in output quality. No routing decision can go wrong, no expert suboptimal for a given input. What you see in benchmarks is what you get.

**Quantization:** Dense models are relatively robust. NVFP4 degrades quality gradually and uniformly across the model, with no precision-critical routing components. *(See NVFP4 callout above for accuracy data.)*

#### Real Model Examples

| Model | Parameters | NVFP4 Weights | Attention | Context | Spark Fit |
|-------|-----------|--------------|-----------|---------|-----------|
| Llama 3.1 8B | 8B | ~4.5 GB | GQA | 128K trained | ✅ Easily, any precision |
| Qwen3 8B | 8B | ~4.5 GB | GQA | 32K native | ✅ Easily |
| Phi-4 14B | 14B | ~7.8 GB | GQA (24Q/8KV) | 16K trained | ✅ Comfortable |
| Qwen3 14B | 14B | ~7.8 GB | GQA | 32K native | ✅ Comfortable |
| Gemma 3 27B | 27B | ~15 GB | GQA + local/global interleaving | 128K trained | ✅ Sweet spot |
| Qwen3 32B | 32B | ~18 GB | GQA (64Q/8KV) | 32K native, 131K w/ YaRN | ✅ Sweet spot |
| Llama 3.3 70B | 70B | ~39 GB | GQA | 128K trained | ✅ Good fit, large KV headroom |

*(From source: respective model cards on Hugging Face, as of Feb 2026. NVFP4 weights = params × 0.56 B, rule-of-thumb.)*

---

### 3A.1b 🔴 Mixture of Experts (MoE)

> **Scope:** This section explains *why* MoE architecture matters and *how it behaves*. Configuration flags, engine-specific behavior, and tuning live in Sections 6 and 7.

#### How It Works

An MoE model replaces the single FFN in each layer with **multiple parallel FFNs** (called "experts") and a small **router network** that decides which experts to activate for each token. Two numbers define an MoE model:

- **Total parameters:** The full size including all experts. Determines **memory footprint** — all experts must be loaded, because the router needs to be able to select any of them.
- **Active parameters per token:** The subset that actually computes for a given token. Determines **inference cost** — how much data the GPU reads from memory per token, and therefore decode speed.

**Memory footprint = total parameters × bytes per parameter.** A 235B MoE at NVFP4 still needs ~132 GB for weights, even though only ~22B are active per token.

#### The Router: How It Works

The router is the "traffic controller" of an MoE model — a small but critical component that determines which experts process each token. Understanding it explains why MoE models behave differently from Dense models and why quantization affects them differently.

**Mechanism:** Each MoE layer contains a router, typically a single linear layer (a matrix multiplication). For every incoming token:

1. The token's hidden-state vector is multiplied by the router's weight matrix, producing one **score per expert**.
2. These scores are passed through a **softmax function**, converting them to probabilities that sum to 1.
3. The **Top-K experts** (highest probability) are selected and activated.
4. Each activated expert processes the token independently, and their outputs are combined as a **weighted sum**, using the softmax probabilities as weights. An expert with a higher router score contributes more to the final output.

**Where the router's "intelligence" comes from:** The router's weight matrix is learned during training, jointly with the expert weights. Over billions of training tokens, the router learns patterns like "math-heavy tokens go to experts 7 and 42; code tokens go to experts 3 and 91." This is not a hand-coded rule system — it is a learned mapping, and its quality depends entirely on the training recipe.

**What can go wrong:**
- **Quantization sensitivity:** The router's scores are small floating-point differences. Aggressive quantization can flip the ranking — sending tokens to the *second-best* expert instead of the *best*. *(→ Full treatment in "MoE and Quantization" below.)*
- **Load imbalance:** Without auxiliary training losses, some experts become "dead" (never selected) while others are overloaded. A training concern that affects inference quality.
- **Token dropping:** Under heavy load, if too many tokens route to the same expert, some may be dropped or reassigned. A concern for batch inference, not single-user. *(→ Section 6 for batching implications.)*

**Top-K selection:** The K in "Top-K" is a design choice baked in at training time. Top-1 (Llama 4) activates only one expert — lowest compute, highest routing risk. Top-2 (Mixtral) is the classic trade-off. Top-8 (DeepSeek, Qwen3 MoE) activates many experts per token — maximum robustness with fine-grained specialization. The choice interacts with expert count: many fine-grained experts with high Top-K (DeepSeek's 256 experts, Top-8) vs. fewer large experts with low Top-K (Llama 4's 16 experts, Top-1) represent different design philosophies.

#### What an Expert Actually Is

The name "expert" is misleading. There is no "math expert" or "code expert" inside an MoE model. An expert is structurally just **an alternative FFN** — the same architecture as in a Dense model, but with its own separate weight matrix. If a Dense layer's FFN is one large continent of parameters, an MoE layer is an archipelago of smaller islands.

**How specialization emerges:** At the start of training, all experts are randomly initialized — identical in structure, random in weights. As training progresses, the router and experts co-optimize: the router learns to send certain token patterns to certain experts, and those experts become incrementally better at processing those patterns. This is gradient-based specialization under routing pressure, not deliberate design.

**What experts actually specialize in:** Post-hoc analysis of trained MoE models shows that experts cluster around **statistical patterns**, not semantic topics. One expert might activate for "opening parentheses in code," another for "verbs in past tense," a third for "rare French adjectives." The same expert can fire for chess notation and DNA sequences — structurally similar patterns from entirely different domains. Experts are polysemantic, not thematic.

**Why you can't inspect expert specialization:** No model ships with an "expert capability map." You can log router activation patterns and build heatmaps showing which experts fire for which inputs, but this is research-level analysis, not an operator tool. For practical purposes, treat the MoE as a black box that routes tokens to parameter subsets — the quality shows up in benchmarks, not in expert labels.

> **The honest framing:** MoE solves **compute scaling** — getting more knowledge capacity without proportionally more inference cost. It does not solve **interpretable modularity**. You cannot selectively disable "the code expert" or fine-tune "the math expert." The internal specialization is emergent, soft, and opaque.

#### The Numbers That Matter

| Model | Total Params | Active/Token | # Experts | Top-K | Activation Ratio |
|-------|-------------|-------------|-----------|-------|-----------------|
| Qwen3-30B-A3B | 30.5B | ~3.3B | 128 | 8 | 11% |
| Mixtral 8×7B | 46.7B | ~12.9B | 8 | 2 | 28% |
| Qwen2-57B-A14B | 57B | ~14B | 64 | 8 | 25% |
| Llama 4 Scout | 109B | 17B | 16 | 1 | 16% |
| DBRX | 132B | ~36B | 16 | 4 | 27% |
| Mixtral 8×22B | 141B | ~39B | 8 | 2 | 28% |
| Qwen3-235B-A22B | 235B | ~22B | 128 | 8 | ~9% |
| Llama 4 Maverick | 400B | 17B | 128 | 1 | 4% |
| DeepSeek-V3 | 671B | ~37B | 256 (+1 shared) | 8 | ~6% |
| DeepSeek-R1 | 671B | ~37B | 256 (+1 shared) | 8 | ~6% |

*(From source: Mixtral tech reports, Jan/Apr 2024; Qwen2 tech report, Jul 2024; Qwen3 model cards, May 2025; Meta Llama 4 blog + model cards, Apr 2025; DBRX announcement, Mar 2024; DeepSeek-V3 tech report, Dec 2024. Active counts approximate — shared layers add to effective active count. Table sorted by total parameter count.)*

Notable trend: activation ratios are dropping. Early MoEs (Mixtral) activated ~28%. Current designs push toward extreme sparsity — Llama 4 Maverick at 4%, DeepSeek at ~6% — maximizing training-time knowledge while minimizing inference-time compute.

#### MoE and Quantization: The NVFP4 Picture

MoE models are more sensitive to quantization than Dense models because of the router. Small precision differences in the router's weight matrix can flip expert selection — the model produces *subtly wrong* output rather than *obviously degraded* output, making quality loss harder to detect.

**On the Spark with NVFP4:** NVIDIA's NVFP4 quantization pipelines use mixed precision in practice — NVFP4 for expert FFN weights, FP8 for KV cache, and some BF16 layers preserved for stability. Community engines (vLLM) promote router computations to FP32 for accuracy. *(From source: NVIDIA Nemotron-3-Nano QAD paper; vLLM PR #14027.)*

However, **NVIDIA has not publicly documented which specific layers remain at higher precision** in their NVFP4 checkpoints. Whether router *weights* are kept at FP8/BF16 or also quantized to NVFP4 is model- and toolchain-specific. The TensorRT Model Optimizer provides `exclude_pattern` flags for per-layer precision control, but no standard policy exists.

**Safe guidance:** For MoE models with official NVIDIA NVFP4 checkpoints (see Spark Playbook Snapshot below), trust the checkpoint — NVIDIA has validated quality. For self-quantized MoE models, test empirically and consider excluding router layers from NVFP4 quantization. *(→ Full quantization workflows in Section 3D.)*

#### Do Engines Actually Read Only Active Experts?

The MoE bandwidth advantage — reading only active expert weights per token — depends on engine implementation. As of early 2026, both major engines implement sparse expert execution, but efficiency varies:

- **vLLM:** Optimized sparse execution with FlashMLA and DeepGEMM kernels for DeepSeek-style MoE. Our benchmarks show vLLM winning MoE decode throughput by 11–23% over TRT-LLM on Sm120 (Blackwell). *(Measured, LIFM Benchmark Tracker, Feb 2026.)*
- **TensorRT-LLM:** Supports expert parallelism with per-partition sparse execution. However, on Sm120, 14/34 CutlassFusedMoE profiling tactics failed for FP4 MoE, causing performance degradation. *(Measured, LIFM Benchmark Tracker, Feb 2026. ⏳ Verify — version-specific to TRT-LLM 1.3.0rc2.)*

#### Estimating MoE Quality: The "Effective Size" Question

There is no universal conversion formula from MoE to Dense equivalent, but grounded data points exist:

- **Qwen3-30B-A3B** (3.3B active): Outperforms QwQ-32B Dense on several benchmarks despite 10× fewer active parameters. *(From source: Qwen3 blog, May 2025.)*
- **Llama 4 Scout** (17B active, 109B total): Matches or beats many 70B Dense models. *(From source: Meta Llama 4 blog, Apr 2025.)*
- **Community heuristic:** Some practitioners use **effective ≈ √(total × active)** as a rough estimate. This is a community rule-of-thumb, **not a validated formula** — some models dramatically outperform the prediction. *(From source: Reddit r/LocalLLaMA, 2025.)*

**Safe guidance:** Quality tracks "active parameters + training recipe", not total parameters alone. Compare models empirically on your tasks. *(→ Part II for evaluation methodology.)*

#### Spark Viability

| Model | Total / Active | NVFP4 Weights | Spark Viable? |
|-------|---------------|--------------|--------------|
| Qwen3-30B-A3B | 30.5B / 3.3B | ~17 GB | ✅ Comfortable, large KV headroom |
| Mixtral 8×7B | 46.7B / 12.9B | ~26 GB | ✅ Good fit |
| Qwen2-57B-A14B | 57B / 14B | ~32 GB | ✅ Good fit |
| Llama 4 Scout | 109B / 17B | ~61 GB | ✅ Fits, context-limited (~256K–384K) |
| Mixtral 8×22B | 141B / 39B | ~79 GB | ⚠️ Fits, tight KV headroom |
| Qwen3-235B-A22B | 235B / 22B | ~132 GB | ❌ Single Spark. ✅ Dual Spark (256 GB) |
| Llama 4 Maverick | 400B / 17B | ~224 GB | ❌ Single Spark. ⚠️ Dual Spark, extreme |
| DeepSeek-V3/R1 | 671B / 37B | ~376 GB | ❌ Single Spark. ❌ Dual Spark. Use distilled variants (see below) |

*(Rule-of-thumb — NVFP4 estimates at 0.56 bytes/param. Actual memory includes KV cache, activations, and engine overhead. "Context-limited" means weights fit but KV cache budget constrains maximum sequence length.)*

> **DeepSeek on Spark:** The full 671B models require ~376 GB at NVFP4 — far beyond single or dual Spark. Spark-viable alternatives are the **distilled variants**: DeepSeek-R1-Distill-Qwen-32B (~18 GB at NVFP4), DeepSeek-R1-Distill-Llama-70B (~39 GB). These are Dense models (not MoE), using the originals' training recipe distilled into standard architectures. *(From source: NIM Support Matrix, Feb 2026.)*

> **Llama 4 Scout context on Spark:** The architecture supports up to 10M tokens via iRoPE interleaving. On a single Spark at NVFP4: ~61 GB for weights, ~5–10 GB engine overhead, leaving ~57–62 GB for KV cache. With GQA + iRoPE (only global layers store full KV) and FP8 KV quantization, realistic maximum context is approximately **256K–384K tokens**. 10M requires datacenter-scale GPU clusters. *(Engineering estimate. No official NVIDIA Spark-specific context limit published.)*

---

### The Comparison That Matters

| Dimension | Dense | MoE |
|-----------|-------|-----|
| **Memory footprint** | Predictable: params × precision | Larger than "effective size" suggests — all experts in memory |
| **Decode speed** | Bandwidth-bound: reads all params per token | Potentially faster: reads only active params |
| **Prefill speed** | Compute-bound, straightforward | Compute-bound, with routing overhead |
| **Quality predictability** | High — same compute path for every token | Variable — depends on router quality |
| **Quantization tolerance** | Good — degrades uniformly | Riskier — router is precision-sensitive |
| **NVFP4 behavior** | Straightforward, well-documented quality retention | Mixed precision in practice; router handling varies |
| **Scaling behavior** | Linear: 2× params = 2× memory, 2× slower | Sub-linear: 2× total ≠ 2× slower |

### ⚠️ Common Traps

> **Trap 1: "Total params = intelligence."** A 671B MoE is not 10× smarter than a 70B Dense. Quality tracks active parameters + training recipe.
>
> **Trap 2: "MoE saves memory."** MoE saves *bandwidth per token*, not memory. All experts must reside in memory — always plan for total parameter count × 0.56 at NVFP4.
>
> **Trap 3: "MoE is always faster."** Only if the engine implements sparse reads efficiently. Kernel issues on specific GPU architectures can negate the advantage. *(⏳ Verify — version-specific.)*
>
> **Trap 4: "I can quantize MoE the same as Dense."** NVIDIA's NVFP4 pipelines use mixed precision (some layers kept at BF16), but which layers exactly is undocumented per model. For self-quantized MoE, consider excluding router layers. *(→ "MoE and Quantization" above.)*
>
> **Trap 5: "Higher activation ratio = worse."** Activation ratio is a design trade-off, not a quality scale. Llama 4 Maverick (4%) and Mixtral (28%) optimize for different goals.
>
> **Trap 6: "√(total × active) gives me the Dense equivalent."** This community heuristic is a rough aid, not a validated formula. Some models dramatically outperform the prediction. Always benchmark.
>
> **Trap 7: "DeepSeek-V3/R1 fits on a Spark at FP4."** 671B × 0.56 = 376 GB. Neither single nor dual Spark. *(→ Distilled variants in the callout above.)*

### If I Change X, What Happens to Y?

| Change | Effect on DGX Spark |
|--------|-------------------|
| Switch from 70B Dense to 109B MoE (NVFP4) | Memory: ~39 GB → ~61 GB. Speed: may be similar or faster (fewer active params read). Quality: different profile |
| Quantize MoE from FP8 to NVFP4 | Memory ~halves. Speed improves. Quality: NVIDIA checkpoints validated ≤1% loss. Self-quantized: test router quality |
| Increase concurrent users on MoE | Different experts activated per user → less predictable memory access → speed may degrade more than Dense |
| Choose Top-1 MoE (Llama 4) vs. Top-2+ | Lower compute per token, faster decode, but higher routing risk. Quality depends on router training |

---

## 3A.2 🔴 Attention Variants – Quality vs. Efficiency vs. Memory

### What Attention Does

Every transformer model uses attention to determine **what parts of the input matter for generating each output token**. When generating word #50, attention lets the model "look back" at all 49 previous tokens and decide which ones are relevant.

The practical concern: attention requires storing Keys and Values for every token in the context. This **KV cache** grows with every token and becomes the dominant memory consumer during long conversations. The attention variant determines how fast this storage grows.

---

### Multi-Head Attention (MHA) – The Original

Each attention "head" maintains its own independent Key and Value projections. If a model has 64 heads, it stores 64 independent KV pairs per token — maximum expressiveness at maximum memory cost.

**KV cache per token = 2 × n_layers × n_heads × head_dim × bytes**

**Example:** 70B model, MHA, 80 layers, 64 heads, head_dim 128, FP16:
2 × 80 × 64 × 128 × 2 = **2.62 MB per token**. At 8K context: **~21.5 GB.** *(Rule-of-thumb)*

MHA is largely historical. Modern models have moved to more efficient variants.

---

### Grouped-Query Attention (GQA) – The Practical Standard

> **Scope:** Mechanism and impact explained here. KV cache sizing and memory budgets live in Sections 3A.3–3A.4. Engine-specific cache management in Section 6.

#### How It Works

Multiple query heads share a single set of K and V. Queries remain independent (preserving expressiveness), but keys and values are shared across groups. A model with 64 query heads but only 8 KV heads has 8 groups, reducing KV cache by 8×.

**KV cache per token = 2 × n_layers × n_kv_heads × head_dim × bytes**

**Example:** Llama 3.1 70B — 80 layers, 8 KV heads, head_dim 128, FP16:
2 × 80 × 8 × 128 × 2 = **0.33 MB per token**. At 8K: **~2.7 GB** — an 8× reduction vs. MHA. *(From source: Llama 3.1 model card, Meta, Jul 2024.)*

With FP8 KV quantization (standard on Spark): **0.16 MB per token**, halving the cache with negligible quality impact.

#### Why It Won

Quality difference vs. MHA is minimal; memory savings are dramatic. This translates directly to longer context, more concurrent conversations, and faster attention computation.

#### Which Models Use GQA

As of early 2026, GQA is the dominant attention mechanism across all major families:

| Model Family | Q / KV Heads (representative) |
|---|---|
| Llama 3.x (70B) | 64Q / 8KV |
| Qwen 2.5 (32B) | 40Q / 8KV |
| Qwen3 (32B Dense) | 64Q / 8KV |
| Qwen3-30B-A3B (MoE) | 32Q / 4KV |
| Gemma 3 (27B) | GQA + local/global interleaving |
| Phi-4 (14B) | 24Q / 8KV |
| Llama 4 Scout/Maverick | GQA + iRoPE interleaving |

*(From source: respective model cards, as of Feb 2026.)*

---

### Multi-Query Attention (MQA) – The Extreme

ALL query heads share a single KV pair — the absolute minimum KV cache for a transformer. Provides smallest cache but with measurable quality loss on complex reasoning. Used in some older models (Falcon, StarCoder) but superseded by GQA.

---

### Multi-head Latent Attention (MLA) – The KV Cache Killer

#### How It Works

MLA, introduced by DeepSeek, **compresses KV representations into a low-dimensional latent space** before storing them. During computation, K and V are projected into a small latent vector, stored in the cache, then projected back to working dimensionality on access.

This is a **low-rank approximation** — conceptually like lossy compression. The training process learns to compensate for the information loss. The MHA2MLA method (ACL 2025) demonstrates that existing GQA models can be converted to MLA via fine-tuning, achieving ~92% KV cache reduction with only 0.5% quality loss, though this conversion path is still research-grade. *(From source: arXiv 2502.14837.)*

#### KV Cache Cost

DeepSeek-V3 uses a latent dimension of 512 vs. full KV dimension of 12,288 per layer — roughly 24× compression over MHA. *(From source: DeepSeek-V3 technical report, Dec 2024.)*

| Model | Attention | KV Cache at 8K context (FP16) | Relative |
|-------|-----------|-------------------------------|----------|
| Hypothetical 70B MHA | MHA (64 KV heads) | ~21.5 GB | 1× |
| Llama 3.1 70B | GQA (8 KV heads) | ~2.7 GB | ~0.13× |
| DeepSeek-V3 | MLA (latent dim 512) | ~0.3–0.5 GB | ~0.02× |

*(Rule-of-thumb — exact MLA cache size depends on latent dimension.)*

#### Trade-offs and Engine Support

MLA adds compute overhead (compression/decompression matrix multiplications) and requires engine support:

- **vLLM:** Native MLA backend using FlashMLA and DeepGEMM kernels. Up to 3× throughput and 10× KV capacity vs. naive MHA fallback. Currently the most mature implementation. *(From source: vLLM blog + FlashMLA repo, 2025.)*
- **TensorRT-LLM:** Preview MLA kernel, **Hopper GPUs only** (FP16/BF16/FP8). Broader support via AutoDeploy in active development. *(From source: TRT-LLM GitHub, early 2026. ⏳ Verify.)*
- **llama.cpp:** Converts MLA → MHA internally unless patched, negating cache savings. *(From source: Reddit r/LocalLLaMA, 2025.)*

MLA is used in DeepSeek-V2, V2.5, V3, R1, V3.1, V3.2-Exp. No other major family has adopted it natively as of early 2026.

---

### Interleaved Attention Patterns – The New Efficiency Layer

Multiple model families now mix different attention types across layers — an optimization layered *on top of* the base mechanism (GQA/MLA), not a replacement.

#### Gemma 3: Local/Global Interleaving

**5:1 local-to-global ratio:** Five layers of local sliding-window attention (attending only to nearby tokens) followed by one global layer (attending to all tokens). Local layers store much smaller KV caches. *(From source: Google Gemma 3 tech report, 2025.)*

#### Llama 4: iRoPE (Interleaved RoPE)

**3:1 chunked-to-global ratio:** Three layers of chunked local attention (with RoPE, attending within non-overlapping 8,192-token chunks) followed by one global layer (without positional encoding, "NoPE" layers). Combined with temperature-scaled softmax, this enables Scout's 10M token architecture capacity — though on a single Spark, realistic context is ~256K–384K. *(From source: HuggingFace Llama 4 blog; Meta Llama 4 blog, Apr 2025.)*

#### Impact on the Spark

Models with interleaved attention store full KV only for a fraction of layers (the global ones). A 5:1 model stores full KV for ~17% of layers. For long-context workloads on the Spark, this is a major practical advantage — the same memory budget supports much longer conversations.

> **Key insight:** Interleaved attention is orthogonal to the base variant. A model can use GQA *and* local/global interleaving (Gemma 3, Llama 4), or MLA *and* sparse attention (DeepSeek DSA). These optimizations stack.

---

### Attention Variants: The Comparison

| Dimension | MHA | GQA | MQA | MLA |
|-----------|-----|-----|-----|-----|
| **KV cache size** | Largest | ~4–8× smaller | Smallest (single KV) | ~20–50× smaller (compressed) |
| **Quality** | Highest expressiveness | Near-MHA | Measurable loss | Near-MHA (task-dependent) |
| **Compute overhead** | Baseline | Slightly less | Least | More than GQA |
| **Adoption (2026)** | Legacy | Dominant | Rare | DeepSeek family |
| **Engine support** | Universal | Universal | Universal | vLLM native; TRT-LLM partial |

Interleaved patterns (Gemma 3, Llama 4) further reduce effective KV cache on top of any base variant, but require engine support for chunked/sliding-window kernels.

### KV-Cache Runtime Optimizations

Beyond architectural choices, engines offer runtime KV-cache compression:

- **FP8 KV quantization:** Supported by both vLLM and TRT-LLM with on-the-fly dequantization. Standard on Spark. Negligible accuracy impact at 8-bit. Lower precisions (4-bit, 2-bit) cause significant quality degradation. *(From source: SqueezeBits comparison, 2025.)*
- **Paged KV cache:** Standard in both engines. Enables logical paging and eviction of KV blocks for efficient long-context and speculative decoding.

*(→ Full KV cache sizing in Section 3A.4. Engine-specific management in Section 6.)*

### ⚠️ Common Traps

> **Trap 1: "Attention type = quality level."** GQA is not "worse" than MHA. The quality difference is minimal. Don't avoid GQA models thinking they're inferior.
>
> **Trap 2: "MLA means no KV cache."** MLA dramatically reduces but doesn't eliminate the KV cache. Savings are ~20–50× over MHA, not infinite.
>
> **Trap 3: "I can change the attention type."** You cannot — it's fixed at training time. You select models partly based on their attention type.
>
> **Trap 4: "Local/global interleaving = sliding window attention."** Related but not identical. Sliding window drops old tokens; chunked attention (Llama 4) processes non-overlapping chunks independently. Different long-context retrieval characteristics.
>
> **Trap 5: "MLA just works everywhere."** vLLM has mature DeepSeek MLA support. llama.cpp and other engines may fall back to MHA decompression, negating cache savings. Verify for your specific engine.
>
> **Trap 6: "10M context on Llama 4 Scout on my Spark."** The architecture supports 10M. Your Spark's memory supports ~256K–384K. *(→ Llama 4 Scout callout in Section 3A.1b.)*

### If I Change X, What Happens to Y?

| Change | Effect on DGX Spark |
|--------|-------------------|
| Switch from MHA to GQA model (same size) | KV cache drops 4–8×. Same memory supports longer context or more users |
| Switch from GQA to MLA model (DeepSeek) | KV cache drops further. Huge context headroom. Requires native engine support |
| Switch to interleaved attention (Gemma 3, Llama 4) | KV cache drops proportional to local/global ratio. Long context much more feasible |
| Extend context from 8K to 128K on GQA model | KV cache grows 16×. Plan memory budget carefully |
| Enable FP8 KV-cache quantization | KV cache halves vs. FP16 with negligible quality impact. Standard on Spark |
| Run multiple concurrent conversations | KV cache multiplies per conversation. GQA, MLA, and interleaved all have massive advantages over MHA |

---

## 3A.6 🟡 Hybrid Architectures

### What This Is

Hybrid architectures combine different computational approaches within a single model. The term typically refers to models mixing transformer attention with non-transformer components (SSMs, linear attention), rather than the now-mainstream Dense-attention + MoE-FFN pattern.

**Transformer + SSM (State-Space Model) Hybrids:**

- **Jamba 1.5** (AI21): Combines transformer attention layers with Mamba SSM layers, plus MoE FFN. Mini: 52B total / 12B active. Large: 398B total / 94B active. *(From source: AI21 Jamba 1.5 blog, 2024.)*
- **NVIDIA Nemotron-3-Nano-30B-A3B:** 23 MoE layers, 23 Mamba-2 layers, 6 GQA attention layers (52 total). First major NVIDIA-authored hybrid model. NVFP4 checkpoint published, with FP8 KV cache and some BF16 layers preserved for stability. *(From source: NVIDIA QAD paper; HuggingFace model card, Dec 2025.)*

**Hybrid Attention Models:**

- **Qwen3-Next-80B-A3B:** **Gated DeltaNet** (linear attention) in ~75% of layers + **Gated Attention** (standard) in ~25%, layered on ultra-sparse MoE FFN (512 experts, 10 routed + 1 shared, 3.7% activation). Supported via NVIDIA NIM APIs. *(From source: Qwen3-Next model card, Sep 2025; NVIDIA blog.)*

**Interleaved Dense + MoE Layers:** Llama 4 Maverick alternates Dense and MoE FFN layers (every odd layer is MoE), providing a predictable Dense backbone with MoE specialization. *(From source: Daniel Han analysis, Apr 2025.)*

### Current Status for Spark Users

| Model | Engine Support | Kernel Status | Spark Viable? |
|-------|---------------|---------------|--------------|
| Nemotron-3-Nano-30B-A3B | vLLM (BF16/FP8 Playbook); TRT-LLM (Mamba2 kernels confirmed) | Mamba-2 kernels available in TRT-LLM; vLLM supports via Transformers backend | ✅ ~17 GB at NVFP4 |
| Jamba 1.5 Mini (52B/12B) | vLLM (native Mamba support) | SSM kernels available but not Spark-Playbook-validated | ⚠️ ~29 GB at NVFP4, no Spark Playbook |
| Qwen3-Next-80B-A3B | vLLM, SGLang, NIM | DeltaNet kernels supported | ⚠️ ~45 GB at NVFP4, no Spark Playbook |

The key constraint for hybrid models is **engine support for non-transformer layers**, not memory. Nemotron-3-Nano is the safest Spark hybrid choice because it is NVIDIA's own model with validated deployment paths.

> 🔭 **Future Horizon: Pure SSM and Alternative Architectures**
>
> **Mamba-3** (ICLR 2026 submission): Advances SSM modeling with MIMO formulation, complex-valued states. No major open LLMs use it as primary architecture yet. *(From source: OpenReview, 2025.)*
>
> **LLaDA** (Masked Diffusion Language Model): Combines diffusion-style sampling with LM training. Experimental. *(From source: arXiv 2502.09992, 2025.)*
>
> The trend is toward **hybrid** designs (Transformer + SSM/linear attention) rather than full replacement.

> 🔭 **Future Horizon: Native Sparse Attention**
>
> **DSA (DeepSeek Sparse Attention):** Deployed in DeepSeek-V3.2-Exp. Learned, fine-grained sparse attention with dynamic token selection. Preserves V3.1 quality while cutting long-context compute. *(From source: arXiv 2512.02556, Dec 2025.)*
>
> **NSA (Native Sparse Attention):** DeepSeek research paper on hardware-aligned trainable sparse attention. Not yet in production. *(From source: arXiv 2502.11089, Feb 2025.)*

> 🔭 **Future Horizon: Engram (External Conditional Memory)**
>
> External conditional memory modules separating static pattern retrieval from dynamic reasoning via O(1) hash-based lookups. No production models ship with Engram yet. *(From source: arXiv 2601.07372, Jan 2026.)*

---

## 3A.9 ⚪ MoE Deep Variants

### Reference Section

For readers who want to go deeper into MoE design choices beyond the router explanation in 3A.1b:

**Expert Granularity — Coarse vs. Fine-Grained:**

This is not just an academic distinction — it has direct performance implications on the Spark.

- **Coarse-grained** (Mixtral: 8 experts, Llama 4 Scout: 16): Each expert is large (~5–6B parameters). Fewer, bigger memory reads per token. Memory access is sequential and cache-friendly. Simpler routing with lower overhead.
- **Fine-grained** (Qwen3: 128 experts, DeepSeek: 256): Each expert is small (~2–3B parameters). Top-K selects 8, but those 8 are scattered across 128–256 possible locations in memory. This creates **fragmented memory access ("scattered reads")** — the GPU must gather weights from many non-contiguous memory regions per token.

On the Spark's 273 GB/s bandwidth, scattered reads are more expensive than sequential reads. Fine-grained MoEs (DeepSeek, Qwen3) benefit more from engines with optimized gather kernels (vLLM's FlashMoE) than from naive implementations. This is one reason vLLM outperforms TRT-LLM on MoE workloads in our benchmarks. *(Measured, LIFM Benchmark Tracker, Feb 2026.)*

**Shared Experts:** DeepSeek includes "shared experts" activating for every token, handling common patterns while routed experts handle specialization. Qwen3 MoE does NOT use shared experts, relying on global-batch load balancing loss instead. *(From source: Qwen3-30B-A3B model documentation.)*

**Load Balancing:** Auxiliary training losses ensure experts are used roughly equally. Without them, some experts become "dead" (never selected) while others are overloaded — a failure mode called "expert collapse." This is a training concern, but it affects inference quality: a model with dead experts has less effective capacity than its parameter count suggests.

> All of these are fixed at training time. You don't configure them, but understanding them explains why MoE models with similar total parameter counts behave differently — and why some are faster on the Spark than others.

---

## Spark Sweet Spots: Architecture + Attention + NVFP4 Combined

The architecture (Dense vs. MoE), attention mechanism, and precision path interact to define the Spark experience:

### Sweet Spot Profiles

| Sweet Spot | Example | Why It Works on Spark |
|---|---|---|
| **Dense + GQA at NVFP4** (≤70B) | Qwen3 32B, Llama 3.3 70B | Maximum predictability, proven ecosystem, robust quantization |
| **Ultra-sparse MoE + GQA at NVFP4** | Qwen3-30B-A3B (3.3B active) | Fastest quality decode — minimal bandwidth per token |
| **MoE + GQA + interleaving at NVFP4** | Llama 4 Scout (17B active) | Multimodal, large context (~256K–384K on Spark), fits at NVFP4 |
| **Hybrid (MoE + SSM)** | Nemotron-3-Nano (3.5B active) | NVIDIA's own model, validated Spark deployment, efficient sequential processing |
| **MoE + MLA at NVFP4** (Dual Spark) | Qwen3-235B-A22B | Maximum "intelligence per token" for dual-Spark setups |

### Scenario Recommendations

| Scenario | Recommendation |
|----------|---------------|
| Maximum quality ≤32B | Dense: Qwen3 32B at NVFP4 (~18 GB) |
| Maximum quality 70B class | Dense: Llama 3.3 70B at NVFP4 (~39 GB) |
| Speed-critical + good quality | MoE: Qwen3-30B-A3B at NVFP4 (~17 GB) |
| Tool calling / structured output | Dense preferred — less routing variance |
| Multimodal (text + vision) | Phi-4 multimodal at NVFP4 (small) or Llama 4 Scout at NVFP4 (large) |
| Maximum context length | Models with MLA or interleaved attention (Gemma 3, Llama 4 Scout) |
| DeepSeek-level reasoning on Spark | DeepSeek-R1-Distill-Llama-70B or -Qwen-32B at NVFP4 |
| Beyond single Spark capacity | Dual Spark: Qwen3-235B-A22B at NVFP4 |

---

### 📋 Spark Playbook Snapshot

> **Snapshot date:** 2026-02-12
> **Source:** [NVIDIA DGX Spark Playbooks](https://github.com/NVIDIA/dgx-spark-playbooks)
> **Status:** Verified against TRT-LLM, vLLM, and SGLang Playbooks. Not exhaustive — NVIDIA adds models regularly. You can also generate your own NVFP4 checkpoints via the NVFP4 Quantization Playbook, though not all architectures are supported.

| Model | Precision | NVFP4 Weights | Engines | Notes |
|-------|-----------|--------------|---------|-------|
| **Llama 3.1 8B Instruct** | NVFP4, FP8 | ~4.5 GB | TRT-LLM, vLLM, SGLang | |
| **Llama 3.3 70B Instruct** | NVFP4 | ~39 GB | TRT-LLM, vLLM, SGLang | |
| **Qwen3 8B** | NVFP4, FP8 | ~4.5 GB | TRT-LLM, vLLM, SGLang | |
| **Qwen3 14B** | NVFP4, FP8 | ~7.8 GB | TRT-LLM, vLLM, SGLang | |
| **Qwen3 32B** | NVFP4 | ~18 GB | TRT-LLM, vLLM, SGLang | Dense Sweet Spot |
| **Phi-4 multimodal instruct** | NVFP4, FP8 | ~3 GB | TRT-LLM, vLLM, SGLang | Multimodal |
| **Phi-4 reasoning plus** | NVFP4, FP8 | ~3 GB | TRT-LLM, vLLM, SGLang | |
| **Qwen2.5-VL-7B Instruct** | NVFP4 | ~4 GB | vLLM only | Vision-Language |
| **Qwen3-30B-A3B** *(MoE)* | NVFP4 | ~17 GB | TRT-LLM (Playbook) | MoE Sweet Spot. vLLM viable / measured faster (66 vs 54 tok/s, LIFM benchmarks) but no official Playbook |
| **Llama 4 Scout** *(MoE)* | NVFP4 | ~61 GB | TRT-LLM (Playbook) | Spark context ~256K–384K, not 10M |
| **Qwen3-235B-A22B** *(MoE)* | NVFP4 | ~132 GB | TRT-LLM (Playbook) | ❌ Single Spark. Dual Spark only |
| **Nemotron-3-Nano-30B-A3B** *(Hybrid)* | BF16, FP8 | ~17 GB (NVFP4 HF exists) | vLLM (Playbook) | No NVFP4 Playbook despite NVFP4 HF checkpoint |
| **GPT-OSS-20B** *(MoE)* | MXFP4 | — | TRT-LLM, vLLM, SGLang | MXFP4, not NVFP4 |
| **GPT-OSS-120B** *(MoE)* | MXFP4 | — | TRT-LLM, vLLM, SGLang | MXFP4, not NVFP4 |

> **Reading this table:** "Official Playbook" means NVIDIA has published a validated deployment workflow for this engine. "Viable / measured" means the model runs on the engine in practice (community or our own benchmarks) but without an official NVIDIA Playbook. Engine support changes with releases — verify against current Playbook versions.

### How to Evaluate Models Not in This Table

For any model not listed above, use the three-step method:

1. **Weight memory:** Total parameters × 0.56 = weight memory at NVFP4 (in GB)
2. **KV budget:** 128 GB − weight memory − ~10 GB (engine overhead) = available KV cache
3. **Context capacity:** KV budget ÷ KV bytes per token (depends on attention type, see Section 3A.3–3A.4)

If weight memory alone exceeds ~110 GB, the model doesn't fit on a single Spark regardless of context length. If it fits but leaves <20 GB for KV, expect short context limits.

**Living sources for model availability:**
- NVIDIA Spark Playbooks: https://github.com/NVIDIA/dgx-spark-playbooks
- NVIDIA Build (Spark): https://build.nvidia.com/
- NVIDIA HuggingFace namespace: https://huggingface.co/nvidia (search for "-FP4" or "-NVFP4" suffixes)
- NIM Support Matrix: https://docs.nvidia.com/nim/large-language-models/latest/support-matrix.html (note: NIM does not yet expose NVFP4 profiles in auto-selection as of Feb 2026)

---

## Platform Adaptation Notes

### For Consumer GPU Users (RTX 3090 / 4090 / 5090)

- **Dense models dominate your selection.** With 24–32 GB VRAM, large MoE models don't fit. Qwen3-30B-A3B at Q4 (~16 GB) is a strong MoE option that fits. Mixtral 8×7B at Q4 (~25 GB) is near the RTX 4090 limit.
- **No NVFP4.** Consumer GPUs use GGUF Q4_K_M (INT4 weight-only, software dequantization) — a fundamentally different path from Spark's hardware-accelerated NVFP4. Similar bit-width, different quality and speed characteristics.
- **RTX 5090** (32 GB GDDR7, 1,792 GB/s) has ~6.5× the Spark's bandwidth — Dense models that fit will decode dramatically faster. *(From source: NVIDIA specs, 2025.)*
- **GQA and interleaved attention** are critical when VRAM is tight.

### For Apple Silicon Users (M3 Ultra / M4 Max)

- **Similar memory philosophy to Spark.** M3 Ultra: up to 512 GB, 819 GB/s. M4 Max: up to 128 GB, 546 GB/s. *(From source: Apple specs, 2024–2025.)*
- **Better bandwidth than Spark** at M4 Max tier and above.
- **No NVFP4, no MXFP4.** INT4 (GGUF Q4) is the quantization path.
- **MLA support limited.** llama.cpp converts MLA → MHA unless patched. *(⏳ Verify.)*

> ⚠️ **Apple Silicon note:** As of early 2026, Apple has not released an M4 Ultra. Current Mac Studio uses M3 Ultra or M4 Max. *(From source: Section 2 research, Feb 2026.)*

---

*Section Status: Retrofit v0.9*
*Reference Platform: NVIDIA DGX Spark*
*Continues in: LIFM_Part_I_Section_3A2_Context_and_Memory.md*
