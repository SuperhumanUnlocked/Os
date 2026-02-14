# Part I — Section 3A.1: Compute Architecture
## "What It IS and What It Weighs"

> **Guiding Principle:** *If I change X in my model's architecture, what happens to Y in my performance?*
> **Reference Platform:** NVIDIA DGX Spark (GB10 Grace Blackwell Superchip)
> **Depends on:** Section 2 (Hardware Layer)
> **Continues in:** Section 3A.2 ("What It Costs to Run") → `LIFM_Part_I_Section_3A2_Context_and_Runtime_Memory.md`

```
Last verified: 2026-02-12
Verification scope: parameter counts, model examples, attention variants, MoE routing, engine support, NVFP4 ecosystem, Spark Playbook alignment
Version: v0.9
```

---

## Why This Section Comes After Hardware

Section 2 defined the ceiling — memory, bandwidth, precision support. This section explains what lives inside that ceiling: the computational structure of the model itself, and how architecture decisions cascade into memory behavior, speed, and configuration options.

---

### 🔷 Spark-Native Precision: NVFP4

The DGX Spark's defining advantage is not just its 128 GB of unified memory — it is **native NVFP4 hardware acceleration** via Blackwell's 5th-generation Tensor Cores.

**What NVFP4 is:** A 4-bit floating-point format (E2M1) with two-level micro-block scaling — an FP8 (E4M3) scale factor per 16-value block, plus an FP32 per-tensor scale. This yields **≈4.5 bits per stored value (≈0.56 bytes per parameter)**, roughly 1.8× smaller than FP8 and 3.5× smaller than FP16. *(From source: NVIDIA NVFP4 blog, 2025.)*

**Why it matters:** Unlike software-emulated quantization (GGUF Q4_K_M on consumer GPUs), NVFP4 runs directly on Blackwell Tensor Cores — weights and activations remain in 4-bit floating point throughout matrix operations, with accumulation in FP16/FP32. NVIDIA reports ≤1% accuracy degradation vs. FP8 baselines across language benchmarks. *(From source: NVIDIA NVFP4 blog; DeepSeek-R1-0528-NVFP4 model card.)*

**The Spark math:** Throughout this section, use **Params × 0.56 = weight memory in GB** as the standard estimate. A 70B model needs ~39 GB for weights at NVFP4, leaving ~80 GB for KV cache, activations, and engine overhead. This is why NVFP4 is the **primary precision path on Spark** — it determines what fits and what doesn't.

> ⚠️ **NVFP4 ≠ MXFP4.** Some models (GPT-OSS-20B, GPT-OSS-120B) use MXFP4, which is a different quantization format with simpler power-of-two scaling per 32-value block. NVFP4's fractional FP8 scales per 16-value block provide better outlier representation. Don't conflate them in model selection. *(→ Full quantization comparison in Section 3D.)*

---

## 3A.1.1 🔴 Dense vs. MoE — The Fundamental Split

### What This Is About

Every transformer layer has two main parts: an **attention block** (what to focus on) and a **feed-forward network / FFN** (the actual transformation). The fundamental architectural split concerns the FFN:

- **Dense:** Every parameter in the FFN activates for every token.
- **MoE (Mixture of Experts):** The FFN is split into multiple "expert" sub-networks. A router selects only a few per token.

This decision cascades into memory, speed, quality, and quantization behavior.

> **Training-Time Capacity vs. Inference-Time Cost**
>
> A 671B MoE model has 671B parameters worth of learned knowledge, but each token only costs ~37B parameters of compute. The quality comes from training breadth; the speed comes from inference sparsity. When evaluating models, always ask: "Is this about what the model learned, or about how it delivers what it learned?"

---

### 3A.1.1a 🔴 Dense Architecture

> **Scope:** Mechanism and behavior. Configuration and engine tuning live in Sections 6 and 7.

#### Mechanism

In a Dense model, every token passes through every parameter. No routing, no selection, no sparsity — the original transformer design and still the most common architecture for models up to ~70B parameters.

#### Characteristics

| Dimension | Behavior |
|-----------|----------|
| **Memory** | Params × bytes per parameter. 70B at NVFP4 ≈ 39 GB. *(Rule-of-thumb)* |
| **Compute** | Predictable — every token costs the same. |
| **Speed** | Bandwidth-bound at decode. GPU reads all weights per token. *(→ Section 2.2 for measured benchmarks.)* |
| **Quality** | Most predictable — no routing variance. Benchmark results transfer reliably to practice. |
| **Quantization** | Robust. NVFP4 degrades uniformly, no precision-critical routing components. |

#### Real Model Examples

| Model | Parameters | NVFP4 Weights | Attention | Context |
|-------|-----------|--------------|-----------|---------|
| Llama 3.1 8B | 8B | ~4.5 GB | GQA | 128K trained |
| Qwen3 8B | 8B | ~4.5 GB | GQA | 32K native |
| Phi-4 14B | 14B | ~7.8 GB | GQA (24Q/8KV) | 16K trained |
| Qwen3 14B | 14B | ~7.8 GB | GQA | 32K native |
| Gemma 3 27B | 27B | ~15 GB | GQA + local/global | 128K trained |
| Qwen3 32B | 32B | ~18 GB | GQA (64Q/8KV) | 32K native, 131K w/ YaRN |
| Llama 3.3 70B | 70B | ~39 GB | GQA | 128K trained |

*(From source: respective model cards on Hugging Face, as of Feb 2026. NVFP4 weights = params × 0.56 B, rule-of-thumb.)*

> **Spark viability:** All models in this table fit comfortably on a single Spark at NVFP4, with substantial KV-cache headroom. The 70B class represents the practical Dense sweet spot — large enough for high quality, small enough for generous context budgets.

---

### 3A.1.1b 🔴 Mixture of Experts (MoE)

> **Scope:** Mechanism and behavior. Configuration and engine tuning live in Sections 6 and 7.

#### Mechanism

An MoE model replaces the single FFN in each layer with **multiple parallel FFNs** ("experts") and a small **router network** that selects which experts to activate per token. Two numbers define an MoE model:

- **Total parameters:** All experts combined. Determines **memory footprint** — all experts must be loaded.
- **Active parameters per token:** The subset that computes per token. Determines **inference cost**.

**The core rule:** All experts must reside in memory — the router needs to be able to select any of them at any time. Memory footprint scales with total parameters × bytes per parameter. A 235B MoE at NVFP4 requires ~132 GB for weights alone (plus KV cache, activations, engine overhead), regardless of how few parameters are active per token. *(Rule-of-thumb — actual footprint varies with engine packaging and layer-level precision exceptions.)*

**What MoE does not change:** KV-cache geometry. MoE affects FFN compute sparsity, but the KV cache is determined by attention design (MHA/GQA/MLA) and grows with context length. Choosing an MoE model does not reduce your context memory cost. *(→ Section 3A.2.2 for KV cache sizing.)*

#### The Router

The router is a small linear layer per MoE block. For each token:

1. Token hidden-state × router weight matrix → one score per expert
2. Softmax → probabilities
3. Top-K experts selected and activated
4. Weighted sum of expert outputs (softmax probabilities as weights)

The router is learned during training — it develops patterns like "math tokens → experts 7, 42; code tokens → experts 3, 91." This is gradient-based co-optimization, not hand-coded rules.

**What can go wrong:**
- **Quantization sensitivity:** Router scores are small floating-point differences. Aggressive quantization can flip expert ranking — the model produces *subtly wrong* output rather than *obviously degraded* output. *(→ "MoE and Quantization" below.)*
- **Load imbalance / Expert collapse:** Without auxiliary training losses, some experts become "dead" (never selected) while others are overloaded. A model with dead experts has less effective capacity than its parameter count suggests.
- **Token dropping:** Under heavy batch load, if too many tokens route to the same expert, some may be dropped or reassigned. A concern for batch inference, not single-user. *(→ Section 6.)*

**Top-K selection** is baked in at training time. Top-1 (Llama 4): lowest compute, highest routing risk. Top-2 (Mixtral): classic trade-off. Top-8 (DeepSeek, Qwen3 MoE): maximum robustness with fine-grained specialization.

#### What an Expert Actually Is

The name "expert" is misleading. An expert is structurally just **an alternative FFN** — same architecture as Dense, separate weight matrix. Post-hoc analysis shows experts cluster around **statistical patterns**, not semantic topics: one expert fires for "opening parentheses in code," another for "verbs in past tense," a third for "rare French adjectives." Experts are polysemantic, not thematic.

You cannot inspect, disable, or fine-tune individual experts. Treat the MoE as a black box that routes tokens to parameter subsets — quality shows up in benchmarks, not expert labels.

> **The honest framing:** MoE solves **compute scaling** — more knowledge capacity without proportionally more inference cost. It does not solve **interpretable modularity**.

#### Speed: Not Just "Active Params"

The intuition "MoE reads fewer parameters → faster" is correct as first-order approximation, but real speed depends on more factors:

- **Router overhead:** Small but nonzero per layer.
- **Scattered memory reads:** Fine-grained MoEs (128–256 experts, Top-8) require gathering weights from many non-contiguous memory locations. On the Spark's 273 GB/s bandwidth, scattered reads are more expensive than sequential reads. *(→ 3A.1c for details.)*
- **Kernel implementation:** Engine-specific optimizations determine how efficiently sparsity translates to speed. Our benchmarks show vLLM winning MoE decode throughput by 11–23% over TRT-LLM on Blackwell. *(Measured, LIFM Benchmark Tracker, Feb 2026.)*

> Compute scales with active parameters, but routing, synchronization, and kernel implementation can dominate in practice.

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

*(From source: Mixtral tech reports, Jan/Apr 2024; Qwen2 tech report, Jul 2024; Qwen3 model cards, May 2025; Meta Llama 4 blog + model cards, Apr 2025; DBRX announcement, Mar 2024; DeepSeek-V3 tech report, Dec 2024. Table sorted by total parameter count.)*

Activation ratios are trending downward. Early MoEs (Mixtral) activated ~28%. Current designs push toward extreme sparsity — Llama 4 Maverick at 4%, DeepSeek at ~6%. *(🗓 Snapshot 2026-Q1)*

#### MoE and Quantization: The NVFP4 Picture

MoE models are more sensitive to quantization than Dense models because of the router. Small precision differences can flip expert selection — producing *subtly wrong* output that is harder to detect than uniform quality degradation.

**On the Spark with NVFP4:** NVIDIA's pipelines use mixed precision — NVFP4 for expert FFN weights, FP8 for KV cache, some BF16 layers preserved for stability. Community engines (vLLM) often promote router computations to higher precision (FP32), though this is implementation-dependent — verify per engine version. *(From source: NVIDIA Nemotron-3-Nano QAD paper; vLLM source code, 2025.)*

However, **NVIDIA has not publicly documented which specific layers remain at higher precision** in their NVFP4 checkpoints. Whether router *weights* are kept at FP8/BF16 or also quantized to NVFP4 is model- and toolchain-specific.

**Safe guidance:** For official NVIDIA NVFP4 checkpoints, trust the checkpoint. For self-quantized MoE, test empirically and consider excluding router layers from NVFP4. *(→ Section 3D.)*

#### Do Engines Actually Read Only Active Experts?

Both major engines implement sparse expert execution, but efficiency varies:

- **vLLM:** Optimized with FlashMLA and DeepGEMM kernels. Wins MoE decode throughput by 11–23% over TRT-LLM on Blackwell. *(Measured, LIFM Benchmark Tracker, Feb 2026.)*
- **TensorRT-LLM:** Supports expert parallelism, but on Sm120, 14/34 CutlassFusedMoE profiling tactics failed for FP4 MoE. *(Measured, LIFM Benchmark Tracker, Feb 2026. ⏳ Verify — version-specific to TRT-LLM 1.3.0rc2.)*

#### Estimating MoE Quality: The "Effective Size" Question

No universal conversion formula exists, but grounded data points:

- **Qwen3-30B-A3B** (3.3B active): Outperforms QwQ-32B Dense on several benchmarks despite 10× fewer active parameters. *(From source: Qwen3 blog, May 2025.)*
- **Llama 4 Scout** (17B active, 109B total): Matches or beats many 70B Dense models. *(From source: Meta Llama 4 blog, Apr 2025.)*
- **Community heuristic:** effective ≈ √(total × active). A **rough aid, not a validated formula** — some models dramatically outperform the prediction. *(From source: Reddit r/LocalLLaMA, 2025.)*

Compare empirically on your tasks. *(→ Part II.)*

#### Spark Viability

| Model | Total / Active | NVFP4 Weights | Spark Viable? |
|-------|---------------|--------------|--------------|
| Qwen3-30B-A3B | 30.5B / 3.3B | ~17 GB | ✅ Comfortable, large KV headroom |
| Mixtral 8×7B | 46.7B / 12.9B | ~26 GB | ✅ Good fit |
| Qwen2-57B-A14B | 57B / 14B | ~32 GB | ✅ Good fit |
| Llama 4 Scout | 109B / 17B | ~61 GB | ✅ Fits, context-limited (~256K–384K) *(→ Section 3A.2.2 for KV budget calculation)* |
| Mixtral 8×22B | 141B / 39B | ~79 GB | ⚠️ Fits, tight KV headroom |
| Qwen3-235B-A22B | 235B / 22B | ~132 GB | ❌ Single Spark. ✅ Dual Spark (256 GB) |
| Llama 4 Maverick | 400B / 17B | ~224 GB | ❌ Single Spark. ⚠️ Dual Spark, extreme |
| DeepSeek-V3/R1 | 671B / 37B | ~376 GB | ❌ Single or Dual Spark. Use distilled variants |

*(Rule-of-thumb — NVFP4 at 0.56 bytes/param. Actual memory includes KV cache, activations, engine overhead.)*

> **DeepSeek on Spark:** 671B requires ~376 GB — far beyond Spark. Use **distilled variants**: DeepSeek-R1-Distill-Qwen-32B (~18 GB), DeepSeek-R1-Distill-Llama-70B (~39 GB). These are Dense models using the originals' training recipe. *(From source: NIM Support Matrix, Feb 2026.)*

> **Llama 4 Scout context on Spark:** Architecture supports 10M tokens. On single Spark at NVFP4: ~61 GB weights, ~5–10 GB engine overhead, ~57–62 GB for KV cache. With GQA + iRoPE and FP8 KV quantization, realistic maximum: **~256K–384K tokens**. *(Engineering estimate.)*

---

### 3A.1.1c ⚪ MoE Deep Variants

#### Reference Section

For readers going deeper into MoE design choices:

**Expert Granularity — Coarse vs. Fine-Grained:**

- **Coarse-grained** (Mixtral: 8 experts, Llama 4 Scout: 16): Each expert ~5–6B parameters. Fewer, bigger, sequential memory reads. Cache-friendly.
- **Fine-grained** (Qwen3: 128, DeepSeek: 256): Each expert ~2–3B parameters. Top-8 selected from 128–256 locations → **fragmented memory access ("scattered reads")**. On the Spark's 273 GB/s, scattered reads cost more than sequential reads. This is one reason vLLM outperforms TRT-LLM on MoE workloads. *(Measured, LIFM Benchmark Tracker, Feb 2026.)*

**Shared Experts:** DeepSeek includes "shared experts" activating for every token. Qwen3 MoE does NOT use shared experts, relying on global-batch load balancing loss instead. *(From source: Qwen3-30B-A3B model documentation.)*

**Load Balancing:** Auxiliary training losses ensure roughly equal expert utilization. Without them: "expert collapse" — some experts die, others overload. A model with dead experts has less effective capacity than its parameter count suggests.

> All fixed at training time. Understanding them explains why MoE models with similar total parameter counts behave differently.

---

### The Comparison That Matters

| Dimension | Dense | MoE |
|-----------|-------|-----|
| **Memory footprint** | Predictable: params × precision | All experts in memory — always total params × precision |
| **Decode speed** | Bandwidth-bound: reads all params/token | Reads only active params, but routing overhead + scattered reads affect real speed |
| **Prefill speed** | Compute-bound, straightforward | Compute-bound, with routing overhead |
| **Quality predictability** | High — same compute path every token | Variable — depends on router quality |
| **Quantization tolerance** | Good — degrades uniformly | Riskier — router is precision-sensitive |
| **Scaling behavior** | Linear: 2× params = 2× memory, 2× slower | Sub-linear: 2× total ≠ 2× slower |

### ⚠️ Common Traps

> **Trap 1: "Total params = intelligence."** A 671B MoE is not 10× smarter than a 70B Dense. Quality tracks active parameters + training recipe.
>
> **Trap 2: "MoE is always faster."** Only if the engine implements sparse reads efficiently. Kernel issues, scattered memory access, and router overhead can negate the advantage. *(⏳ Verify — version-specific.)*
>
> **Trap 3: "I can quantize MoE the same as Dense."** NVIDIA's NVFP4 pipelines use mixed precision (some layers kept at BF16), but which layers exactly is undocumented per model. For self-quantized MoE, consider excluding router layers. *(→ "MoE and Quantization" above.)*
>
> **Trap 4: "Higher activation ratio = worse."** Activation ratio is a design trade-off, not a quality scale. Llama 4 Maverick (4%) and Mixtral (28%) optimize for different goals.
>
> **Trap 5: "√(total × active) gives me the Dense equivalent."** Community heuristic, not a validated formula. Some models dramatically outperform the prediction. Always benchmark.
>
> **Trap 6: "DeepSeek-V3/R1 fits on a Spark at FP4."** 671B × 0.56 = 376 GB. Neither single nor dual Spark.
>
> **Trap 7: "All experts are equally utilized."** Without effective load balancing during training, some experts may be underutilized or dead — reducing the model's effective capacity below what its parameter count suggests.

### If I Change X, What Happens to Y?

| Change | Effect on DGX Spark |
|--------|-------------------|
| Switch from 70B Dense to 109B MoE (NVFP4) | Memory: ~39 GB → ~61 GB. Speed: may be similar or faster (fewer active params, but routing overhead). Quality: different profile |
| Quantize MoE from FP8 to NVFP4 | Memory ~halves. Speed improves. Quality: NVIDIA checkpoints validated ≤1% loss. Self-quantized: test router quality |
| Increase concurrent users on MoE | Different experts per user → less predictable memory access → speed may degrade more than Dense |
| Choose Top-1 MoE (Llama 4) vs. Top-2+ | Lower compute per token, faster decode, but higher routing risk |

---

## 3A.1.2 🔴 Attention Variants — Quality vs. Efficiency vs. Memory

### What Attention Does

Attention determines **what parts of the input matter for generating each output token**. The practical concern: it requires storing Keys and Values for every token in context. This **KV cache** grows with every token and becomes the dominant memory consumer during long conversations. The attention variant determines how fast this storage grows.

> Architecture decisions determine KV-cache geometry. This is the thread connecting 3A.1.1 (Dense vs. MoE — what the model weighs) to 3A.1.2 (attention — what the context costs). Both compete for the same memory pool.

---

### Multi-Head Attention (MHA) — The Original

Each attention head maintains independent Key and Value projections. Maximum expressiveness at maximum memory cost.

**KV cache per token = 2 × n_layers × n_heads × head_dim × bytes**

**Example:** 70B MHA, 80 layers, 64 heads, head_dim 128, FP16:
2 × 80 × 64 × 128 × 2 = **2.62 MB per token**. At 8K context: **~21.5 GB.** *(Rule-of-thumb)*

MHA is largely historical. Modern models use more efficient variants.

---

### Grouped-Query Attention (GQA) — The Current Mainstream Standard

> **Scope:** Mechanism and impact here. KV cache sizing and memory budgets in Section 3A.2 (Context & Memory). Engine-specific cache management in Section 6.

#### How It Works

Multiple query heads share a single set of K and V. Queries remain independent (preserving expressiveness), keys and values are shared across groups. A model with 64 query heads but 8 KV heads has 8 groups → 8× KV cache reduction.

**KV cache per token = 2 × n_layers × n_kv_heads × head_dim × bytes**

**Example:** Llama 3.1 70B — 80 layers, 8 KV heads, head_dim 128, FP16:
2 × 80 × 8 × 128 × 2 = **0.33 MB per token**. At 8K: **~2.7 GB** — 8× reduction vs. MHA. *(From source: Llama 3.1 model card, Meta, Jul 2024.)*

With FP8 KV quantization (standard on Spark): **0.16 MB per token**.

#### Why It Won

Quality difference vs. MHA is minimal; memory savings are dramatic — longer context, more concurrent conversations, faster attention computation.

#### Which Models Use GQA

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

### Multi-Query Attention (MQA) — The Extreme

ALL query heads share a single KV pair — absolute minimum KV cache. Provides smallest cache but with measurable quality loss on complex reasoning. Used in some models (Falcon, StarCoder) but superseded by GQA in mainstream families.

---

### Multi-head Latent Attention (MLA) — The KV Cache Killer

#### How It Works

MLA, introduced by DeepSeek, **compresses KV representations into a low-dimensional latent space** before storing them. K and V are projected into a small latent vector, stored in cache, then projected back on access.

This is a **low-rank approximation** — conceptually lossy compression, with training compensating for information loss. The MHA2MLA method (ACL 2025) demonstrates GQA→MLA conversion achieving ~92% KV cache reduction with ~0.5% quality loss, though still research-grade. *(From source: arXiv 2502.14837.)*

#### KV Cache Cost

DeepSeek-V3: latent dimension 512 vs. full KV dimension 12,288 per layer — roughly 24× compression over MHA. *(From source: DeepSeek-V3 technical report, Dec 2024.)*

| Model | Attention | KV Cache at 8K (FP16) | Relative |
|-------|-----------|----------------------|----------|
| Hypothetical 70B MHA | MHA (64 KV heads) | ~21.5 GB | 1× |
| Llama 3.1 70B | GQA (8 KV heads) | ~2.7 GB | ~0.13× |
| DeepSeek-V3 | MLA (latent dim 512) | ~0.3–0.5 GB | ~0.02× |

*(Rule-of-thumb — exact MLA cache size depends on latent dimension.)*

#### Trade-offs and Engine Support

MLA adds compute overhead (compression/decompression matrix multiplications) and requires engine support:

- **vLLM:** Native MLA backend with FlashMLA and DeepGEMM kernels. Up to 3× throughput and 10× KV capacity vs. naive fallback. *(From source: vLLM blog + FlashMLA repo, 2025.)*
- **TensorRT-LLM:** Preview MLA kernel, **Hopper GPUs only** (FP16/BF16/FP8). Broader support via AutoDeploy in development. *(From source: TRT-LLM GitHub, early 2026. ⏳ Verify.)*
- **llama.cpp:** Converts MLA → MHA internally unless patched, negating cache savings. *(From source: Reddit r/LocalLLaMA, 2025.)*

MLA is used in DeepSeek-V2, V2.5, V3, R1, V3.1, V3.2-Exp. No other major family has adopted it natively as of early 2026. *(🗓 Snapshot 2026-Q1)*

---

### Interleaved Attention Patterns — The New Efficiency Layer

Multiple families now mix different attention types across layers — an optimization *on top of* the base mechanism (GQA/MLA), not a replacement.

#### Gemma 3: Local/Global Interleaving

**5:1 local-to-global ratio:** Five layers of local sliding-window attention followed by one global layer. Local layers store much smaller KV caches. *(From source: Google Gemma 3 tech report, 2025.)*

#### Llama 4: iRoPE (Interleaved RoPE)

**3:1 chunked-to-global ratio:** Three layers of chunked local attention (with RoPE, non-overlapping 8,192-token chunks) followed by one global layer (without positional encoding). Combined with temperature-scaled softmax, enables Scout's 10M token architecture capacity. *(From source: HuggingFace Llama 4 blog; Meta Llama 4 blog, Apr 2025.)*

> **Key insight:** Interleaved attention is orthogonal to the base variant. A model can use GQA *and* local/global interleaving (Gemma 3, Llama 4), or MLA *and* sparse attention (DeepSeek DSA). These optimizations stack.

---

### Attention Variants: The Comparison

| Dimension | MHA | GQA | MQA | MLA |
|-----------|-----|-----|-----|-----|
| **KV cache size** | Largest | ~4–8× smaller | Smallest (single KV) | ~20–50× smaller |
| **Quality** | Highest expressiveness | Near-MHA | Measurable loss | Near-MHA (task-dependent) |
| **Compute overhead** | Baseline | Slightly less | Least | More than GQA |
| **Adoption (2026)** | Legacy | Dominant | Rare | DeepSeek family |
| **Engine support** | Universal | Universal | Universal | vLLM native; TRT-LLM partial |

Interleaved patterns further reduce effective KV cache on top of any base variant.

### KV-Cache Runtime Optimizations

Beyond architectural choices, engines offer runtime compression:

- **FP8 KV quantization:** Standard on Spark. Negligible accuracy impact at 8-bit. Lower precisions (4-bit, 2-bit) cause significant quality degradation. *(From source: SqueezeBits comparison, 2025.)*
- **Paged KV cache:** Standard in both engines. Logical paging and eviction of KV blocks for efficient long-context and speculative decoding.

*(→ Full KV cache sizing in Section 3A.2 (Context & Memory). Engine-specific management in Section 6.)*

### ⚠️ Common Traps

> **Trap 1: "Attention type = quality level."** GQA is not "worse" than MHA. The quality difference is minimal.
>
> **Trap 2: "MLA means no KV cache."** MLA dramatically reduces but doesn't eliminate the KV cache. ~20–50× over MHA, not infinite.
>
> **Trap 3: "I can change the attention type."** Fixed at training time. You select models partly based on their attention type.
>
> **Trap 4: "Local/global interleaving = sliding window attention."** Related but not identical. Sliding window drops old tokens; chunked attention (Llama 4) processes non-overlapping chunks independently. Different retrieval characteristics.
>
> **Trap 5: "MLA just works everywhere."** vLLM has mature support. llama.cpp may fall back to MHA decompression, negating savings. Verify per engine.
>
> **Trap 6: "10M context on Llama 4 Scout on my Spark."** Architecture supports 10M. Memory supports ~256K–384K.

### If I Change X, What Happens to Y?

| Change | Effect on DGX Spark |
|--------|-------------------|
| Switch from MHA to GQA model (same size) | KV cache drops 4–8×. Same memory supports longer context or more users |
| Switch from GQA to MLA model (DeepSeek) | KV cache drops further. Huge context headroom. Requires native engine support |
| Switch to interleaved attention (Gemma 3, Llama 4) | KV cache drops proportional to local/global ratio |
| Extend context from 8K to 128K on GQA model | KV cache grows 16×. Plan memory budget carefully |
| Enable FP8 KV-cache quantization | KV cache halves vs. FP16 with negligible quality impact |
| Run multiple concurrent conversations | KV cache multiplies per conversation. GQA, MLA, interleaved all massively advantaged over MHA |

---

## 3A.1.3 🟡 Hybrid Architectures

### What This Is

Hybrid architectures combine different computational approaches within a single model — typically transformer attention with non-transformer components (SSMs, linear attention).

**Transformer + SSM Hybrids:**

- **Jamba 1.5** (AI21): Transformer attention + Mamba SSM + MoE FFN. Mini: 52B/12B active. Large: 398B/94B active. *(From source: AI21 Jamba 1.5 blog, 2024.)*
- **Nemotron-3-Nano-30B-A3B:** 23 MoE layers, 23 Mamba-2 layers, 6 GQA attention layers. First major NVIDIA-authored hybrid. NVFP4 checkpoint published. *(From source: NVIDIA QAD paper; HuggingFace model card, Dec 2025.)*

**Hybrid Attention:**

- **Qwen3-Next-80B-A3B:** Gated DeltaNet (linear attention) ~75% + Gated Attention ~25%, ultra-sparse MoE FFN (512 experts, 3.7% activation). *(From source: Qwen3-Next model card, Sep 2025.)*

**Interleaved Dense + MoE Layers:** Llama 4 Maverick alternates Dense and MoE FFN layers. *(From source: Daniel Han analysis, Apr 2025.)*

### Current Status for Spark Users

| Model | Engine Support | Spark Viable? |
|-------|---------------|--------------|
| Nemotron-3-Nano-30B-A3B | vLLM (Playbook); TRT-LLM (Mamba2 kernels) | ✅ ~17 GB at NVFP4 |
| Jamba 1.5 Mini (52B/12B) | vLLM (native Mamba) | ⚠️ ~29 GB, no Spark Playbook |
| Qwen3-Next-80B-A3B | vLLM, SGLang, NIM | ⚠️ ~45 GB, no Spark Playbook |

Key constraint: **engine support for non-transformer layers**, not memory. Nemotron-3-Nano is the safest Spark hybrid choice.

> 🔭 **Future Horizon: Pure SSM and Alternative Architectures**
>
> **Mamba-3** (ICLR 2026 submission): MIMO formulation, complex-valued states. No major open LLMs use it as primary architecture yet. *(From source: OpenReview, 2025.)*
>
> **LLaDA** (Masked Diffusion Language Model): Diffusion-style sampling + LM training. Experimental. *(From source: arXiv 2502.09992, 2025.)*
>
> Trend: **hybrid** designs rather than full replacement.

> 🔭 **Future Horizon: Native Sparse Attention**
>
> **DSA (DeepSeek Sparse Attention):** Deployed in DeepSeek-V3.2-Exp. Learned fine-grained sparse attention with dynamic token selection. *(From source: arXiv 2512.02556, Dec 2025.)*
>
> **NSA (Native Sparse Attention):** Hardware-aligned trainable sparse attention. Not yet in production. *(From source: arXiv 2502.11089, Feb 2025.)*

> 🔭 **Future Horizon: Engram (External Conditional Memory)**
>
> External conditional memory modules via O(1) hash-based lookups. No production models yet. *(From source: arXiv 2601.07372, Jan 2026.)*

---

## 3A.1.4 🟡 Speculative Decoding Compatibility

> **Scope:** Mechanism, compatibility, and current engine support. Detailed configuration in Section 6.7.

### The Speed Problem It Solves

Token generation is memory-bandwidth-bound: each token requires reading model weights, one at a time. Speculative decoding attacks this:

1. Small, fast **draft model** generates several candidate tokens.
2. Large **target model** verifies all candidates in a single forward pass.
3. Correct guesses kept; wrong guesses trigger correction from first error.

Net effect: 1.5–3× speedup on decode, with **no quality degradation** — output distribution is mathematically identical to target-only generation.

### Methods Available on Spark

| Method | vLLM | TRT-LLM | Mechanism |
|--------|------|---------|-----------|
| **Draft model** | ✅ | ✅ | Separate small model (e.g., 8B → 70B). Requires same tokenizer. |
| **N-gram** | ✅ | ✅ | Pattern matching within prompt — no draft model needed. |
| **EAGLE / EAGLE-3** | ✅ | ✅ | Target model's internal features for prediction. TRT-LLM has EAGLE3 + Llama 3.x / GPT-OSS. |
| **Medusa** | ✅ (+ SGLang) | — | Multi-head prediction on final layer. |
| **MTP** | — | ✅ | Multi-token prediction in model backbone. |

*(From source: vLLM docs v0.12.0+; TRT-LLM examples; NVIDIA DGX Spark EAGLE-3 walkthrough, Feb 2026.)*

### Measured Performance

**No official NVIDIA DGX Spark speculative decoding benchmark published.** Proxy data:

- **TRT-LLM on H200:** Up to 3.6× throughput on Llama 3.1-405B with draft models. *(From source: NVIDIA TRT-LLM blog.)*
- **vLLM EAGLE on Llama-3.1-8B:** 1.43× speedup. *(From source: JarvisLabs guide.)*
- **NVIDIA on Qwen-235B (Blackwell):** 2.5× gain with speculative decoding. *(From source: HotHardware CES 2026 report.)*

**Critical finding:** Speedup **degrades at high batch sizes.** At batch 2: ~1.3×. At batch 48: can drop to 0.7× (slower than baseline) — verification saturates Tensor Cores. For single-user Spark use: highly effective. For high-concurrency: benefit diminishes or inverts. *(From source: arXiv 2508.08192, 2025.)*

### Compatible Pairs for Spark

| Target Model | Draft Model | Method | Notes |
|-------------|-------------|--------|-------|
| Llama 3.3 70B | Llama 3.1 8B | Draft model | Same family, same tokenizer |
| Qwen3 32B | Qwen3 8B | Draft model | Same family, same tokenizer |
| GPT-OSS-120B | EAGLE-3 ReDrafter | EAGLE-3 | Documented Spark walkthrough |
| Any model | — | N-gram | No draft model. Lower speedup, zero compatibility risk |

### Spark Relevance

The 273 GB/s bandwidth bottleneck makes speculative decoding especially attractive. 2× on decode changes 7 tok/s → 14 tok/s. Memory cost is manageable: Llama 70B (~39 GB) + Llama 8B (~4.5 GB) = ~43.5 GB — well within 128 GB.

For single-user interactive workloads, one of the most impactful optimizations available. *(→ Section 6.7.)*

### ⚠️ Common Traps

> **Trap 1: "Speculative decoding always helps."** At high concurrency (batch >8), can actually slow things down.
>
> **Trap 2: "Any small model works as a draft."** Different tokenizer = doesn't work. Different distribution = low acceptance rate = no speedup.
>
> **Trap 3: "I can use spec-dec with my MoE model."** Likely, but untested territory. No published MoE benchmarks. Validate empirically.

---

## 3A.1.5 ⚪ Tokenizer Design

> **Scope:** Brief overview. Why tokenizers differ, why it matters for context cost.

### What a Tokenizer Does

The tokenizer splits input text into **tokens** — subword units the model works with. Baked in at training time, not changeable.

### Why It Matters for Context

Different tokenizers produce different token counts for the same text, directly affecting your context budget.

- **English:** ~3–5 characters/token. Well-optimized. *(Rule-of-thumb)*
- **German, French, Spanish:** ~2–4 characters/token. Slightly less efficient. *(Rule-of-thumb)*
- **CJK:** Varies dramatically by vocabulary size. Large-vocab tokenizers (Qwen's 152K) much more efficient. *(Rule-of-thumb)*
- **Code:** Optimized tokenizers encode keywords as single tokens. *(Rule-of-thumb)*

General rule for English: **1 token ≈ 4 characters ≈ 0.75 words.** *(Rule-of-thumb)*

### Tokenizer Families

| Tokenizer Type | Used By | Vocab Size | Notes |
|---------------|---------|------------|-------|
| BPE (tiktoken-style) | Llama 3.x | 128K | Strong multilingual + code |
| BPE (Qwen-custom) | Qwen 2.5 / Qwen3 | 152K | Excellent multilingual + code |
| SentencePiece BPE | Llama 2, Mistral, Mixtral | 32K | Less efficient non-English/code |
| SentencePiece (Gemma) | Gemma 3 | 262K | Very large, multilingual optimized |

*(From source: respective tokenizer configs on HuggingFace)*

---

## Spark Sweet Spots: Architecture + Attention + NVFP4

### Sweet Spot Profiles

| Sweet Spot | Example | Why It Works |
|---|---|---|
| **Dense + GQA at NVFP4** (≤70B) | Qwen3 32B, Llama 3.3 70B | Maximum predictability, proven ecosystem |
| **Ultra-sparse MoE + GQA** | Qwen3-30B-A3B (3.3B active) | Fastest quality decode — minimal bandwidth/token |
| **MoE + GQA + interleaving** | Llama 4 Scout (17B active) | Multimodal, large context (~256K–384K) |
| **Hybrid (MoE + SSM)** | Nemotron-3-Nano (3.5B active) | NVIDIA-validated, efficient sequential processing |
| **MoE + MLA** (Dual Spark) | Qwen3-235B-A22B | Maximum intelligence/token for dual-Spark |

### Scenario Recommendations

| Scenario | Recommendation |
|----------|---------------|
| Maximum quality ≤32B | Dense: Qwen3 32B at NVFP4 (~18 GB) |
| Maximum quality 70B class | Dense: Llama 3.3 70B at NVFP4 (~39 GB) |
| Speed-critical + good quality | MoE: Qwen3-30B-A3B at NVFP4 (~17 GB) |
| Tool calling / structured output | Dense preferred — less routing variance |
| Multimodal (text + vision) | Phi-4 multimodal (small) or Llama 4 Scout (large) |
| Maximum context length | Models with MLA or interleaved attention |
| DeepSeek-level reasoning on Spark | DeepSeek-R1-Distill-Llama-70B or -Qwen-32B |
| Beyond single Spark | Dual Spark: Qwen3-235B-A22B |

---

### 📋 Spark Playbook Snapshot

> **Snapshot date:** 2026-02-12
> **Source:** [NVIDIA DGX Spark Playbooks](https://github.com/NVIDIA/dgx-spark-playbooks)
> **Status:** Verified against TRT-LLM, vLLM, and SGLang Playbooks. Not exhaustive — NVIDIA adds models regularly.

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
| **Qwen3-30B-A3B** *(MoE)* | NVFP4 | ~17 GB | TRT-LLM (Playbook) | MoE Sweet Spot. vLLM measured faster (66 vs 54 tok/s) but no official Playbook |
| **Llama 4 Scout** *(MoE)* | NVFP4 | ~61 GB | TRT-LLM (Playbook) | Spark context ~256K–384K |
| **Qwen3-235B-A22B** *(MoE)* | NVFP4 | ~132 GB | TRT-LLM (Playbook) | Dual Spark only |
| **Nemotron-3-Nano-30B-A3B** *(Hybrid)* | BF16, FP8 | ~17 GB (NVFP4 HF exists) | vLLM (Playbook) | No NVFP4 Playbook |
| **GPT-OSS-20B** *(MoE)* | MXFP4 | — | TRT-LLM, vLLM, SGLang | MXFP4, not NVFP4 |
| **GPT-OSS-120B** *(MoE)* | MXFP4 | — | TRT-LLM, vLLM, SGLang | MXFP4, not NVFP4 |

> **Reading this table:** "Official Playbook" = NVIDIA-validated deployment workflow. "Measured" = runs in practice (community/our benchmarks) without official Playbook. Engine support changes with releases — verify current Playbook versions.

### How to Evaluate Models Not in This Table

1. **Weight memory:** Total parameters × 0.56 = weight memory at NVFP4 (GB)
2. **KV budget:** 128 GB − weight memory − ~10 GB (engine overhead) = available KV cache
3. **Context capacity:** KV budget ÷ KV bytes per token *(→ Section 3A.2)*

If weight memory exceeds ~110 GB → doesn't fit. If <20 GB remains for KV → expect short context.

**Living sources:** NVIDIA Spark Playbooks, NVIDIA Build, NVIDIA HuggingFace namespace ("-FP4"/"-NVFP4" suffixes), NIM Support Matrix.

---

## Platform Adaptation Notes

### For Consumer GPU Users (RTX 3090 / 4090 / 5090)

- **Dense dominates selection.** 24–32 GB VRAM limits MoE options. Qwen3-30B-A3B at Q4 (~16 GB) is a strong exception.
- **No NVFP4.** Consumer GPUs use GGUF Q4_K_M — similar bit-width, different quality and speed characteristics.
- **RTX 5090** (32 GB, 1,792 GB/s): ~6.5× Spark bandwidth — Dense models decode dramatically faster. *(From source: NVIDIA specs, 2025.)*
- **GQA and interleaved attention** critical when VRAM is tight.

### For Apple Silicon Users (M3 Ultra / M4 Max)

- **Similar memory philosophy.** M3 Ultra: up to 512 GB, 819 GB/s. M4 Max: up to 128 GB, 546 GB/s. *(From source: Apple specs, 2024–2025.)*
- **Better bandwidth than Spark** at M4 Max tier and above.
- **No NVFP4, no MXFP4.** INT4 (GGUF Q4) is the path.
- **MLA support limited.** llama.cpp converts MLA → MHA unless patched. *(⏳ Verify.)*

> ⚠️ **Apple Silicon note:** As of early 2026, no M4 Ultra released. Current Mac Studio: M3 Ultra or M4 Max. *(From source: Section 2 research, Feb 2026.)*

---

*Section Status: Retrofit v1.0*
*Reference Platform: NVIDIA DGX Spark*
*Continues in: LIFM_Part_I_Section_3A2_Context_and_Runtime_Memory.md*
