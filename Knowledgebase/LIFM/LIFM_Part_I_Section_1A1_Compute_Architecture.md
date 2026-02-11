# Part I – Section 1A1: Compute Architecture
## "What the Model IS" – Dense vs. MoE, Attention Design

> **Guiding Principle:** *If I change X in my model's architecture, what happens to Y in my performance?*
> **Reference Platform:** NVIDIA DGX Spark (GB10 Grace Blackwell Superchip)
> **Status:** Content Draft v0.2
> **Depends on:** Section 0 (Hardware Layer)
> **Continues in:** Section 1A2 (Context & Memory)

---

## Why This Section Comes Second

Section 0 established your hardware ceiling – in particular, the Spark's 128 GB unified memory and 273 GB/s bandwidth constraint (see Section 0.1 and 0.2 for the full picture). This section explains **what lives inside that ceiling**: the computational structure of the model itself.

Two architectural decisions dominate everything that follows:

1. **Dense or MoE?** – Determines how much of the model works on every token.
2. **Which attention mechanism?** – Determines how much memory the model consumes per token of context.

These are not user-configurable. They are baked into the model at training time. But they are the most important factors in **model selection**, because they determine memory behavior, speed characteristics, and which runtime configurations even make sense.

> Think of it this way: Section 0 told you the size of the room. This section tells you the body type of the thing you're putting in the room.

---

## 1A.1 🔴 Dense vs. MoE – The Fundamental Split

### What This Is About

Every transformer LLM processes input through a stack of layers. Each layer has two main parts: an **attention block** (which figures out what to focus on) and a **feed-forward network / FFN** (which does the actual "thinking" – transforming representations).

The fundamental architectural split is about the FFN:

- **Dense:** Every parameter in the FFN activates for every token. The full model works on every word.
- **MoE (Mixture of Experts):** The FFN is split into multiple "expert" sub-networks. A router selects only a few experts per token. Most of the model sits idle for any given token.

This single decision has cascading effects on memory, speed, quality, and quantization behavior.

> **Key Distinction: Training-Time Capacity vs. Inference-Time Behavior**
>
> Training-time capacity determines what the model *can learn* – how much knowledge and capability are baked into its weights.
> Inference-time architecture determines how that knowledge is *accessed per token* – how much compute and memory each generated token costs.
>
> This distinction is the key to understanding MoE (large training capacity, small inference cost), quantization pain (compressing what was learned), and why benchmarks can mislead (they measure training-time capability, you experience inference-time behavior).
>
> This concept will recur throughout the manual. When in doubt, ask: "Is this about what the model learned, or about how it delivers what it learned?"

---

### 1A.1a 🔴 Dense Architecture

> **Scope:** This section explains *why* Dense architecture matters and *how it behaves*. Configuration flags, engine-specific behavior, and tuning live in Sections 4 and 5.

#### How It Works

In a Dense model, every token passes through every parameter. If a model has 70 billion parameters, all 70 billion participate in generating each output token. There is no routing, no selection, no sparsity.

This is the original transformer design and still the most common architecture for models up to ~70B parameters.

#### Characteristics

**Memory:** Straightforward to calculate. Model footprint = total parameters × bytes per parameter. A 70B model at FP8 uses ~70 GB for weights. No surprises. *(Rule-of-thumb)*

**Compute:** Predictable. Every token costs the same amount of computation. There are no "cheap" or "expensive" tokens – the model does the same work regardless of whether the input is a simple greeting or a complex code review.

**Speed (on the Spark):** Decode speed is directly determined by memory bandwidth. The GPU must read all model weights from memory for each generated token. For a 70B model at FP8, that means reading ~70 GB per token. At 273 GB/s bandwidth, the simplified theoretical maximum is roughly 3.9 tokens/s before any overhead. This is a simplified bandwidth model assuming full-weight reads per token; real engines reuse data, overlap compute with memory access, and apply kernel fusion, so observed speeds are higher. In practice, with FP4 quantization reducing the read to ~35 GB, you reach 15–20 tokens/s. *(Rule-of-thumb, see Section 0.2 for measured Spark benchmarks)*

**Quality:** Dense models tend to be the most predictable in output quality. There is no routing decision that could go wrong, no expert that might be suboptimal for a given input. What you see in benchmarks is what you get.

**Quantization:** Dense models are relatively robust to quantization. Reducing from FP8 to FP4 degrades quality gradually and uniformly across the model. There are no precision-critical routing components.

#### Real Model Examples

| Model | Parameters | Attention | Context | Spark Fit |
|-------|-----------|-----------|---------|-----------|
| Llama 3.1 8B | 8B | GQA | 128K trained | ✅ Easily, any precision |
| Phi-4 14B | 14B | GQA | 16K trained | ✅ Comfortable |
| Qwen 2.5 32B | 32B | GQA | 128K trained | ✅ Sweet spot at FP8 |
| Llama 3.1 70B | 70B | GQA | 128K trained | ✅ at FP4/FP8 |
| Command-R+ | 104B | GQA | 128K trained | ⚠️ FP4 only, tight. Context limit applies – 128K not feasible at this memory pressure |

*(From source: respective model cards on Hugging Face, parameter counts and context lengths as published)*

---

### 1A.1b 🔴 Mixture of Experts (MoE)

> **Scope:** This section explains *why* MoE architecture matters and *how it behaves*. Configuration flags, engine-specific behavior, and tuning live in Sections 4 and 5.

#### How It Works

An MoE model replaces the single FFN in each layer with **multiple parallel FFNs** (called "experts") and a small **router network** that decides which experts to activate for each token.

The key distinction: **total parameters ≠ active parameters.**

- **Total parameters:** The full size of the model including all experts. This determines memory footprint – all experts must be loaded into memory.
- **Active parameters per token:** The number of parameters that actually compute for a given token. This determines compute cost and, critically, **how much data the GPU must read from memory per token**.

The router typically uses **Top-K selection**: for each token, it scores all experts and activates only the top K (usually K=1 or K=2). The remaining experts sit idle for that token.

#### The Numbers That Matter

| Model | Total Params | Active Params/Token | # Experts | Top-K | Ratio |
|-------|-------------|--------------------| ----------|-------|-------|
| Mixtral 8×7B | 46.7B | ~12.9B | 8 | 2 | 28% active |
| DBRX | 132B | ~36B | 16 | 4 | 27% active |
| DeepSeek-V3 | 671B | ~37B | 256 (+1 shared) | 8 | ~6% active |
| DeepSeek-R1 | 671B | ~37B | 256 (+1 shared) | 8 | ~6% active |
| Qwen2.5-MoE-A14B | 57B | ~14B | 64 | 8 | 25% active |

*(From source: DeepSeek-V3 technical report, Dec 2024; Mixtral technical report, Dec 2023; DBRX announcement, Mar 2024; Qwen2.5 technical report, Sep 2024. Active parameter counts are approximate as shared layers add to effective active count.)*

> **The "effective parameters" mental model:** As an *inference cost model*, DeepSeek-R1 behaves closer to a ~37B Dense model – that's how much data the GPU reads per token. But its *learned representations* benefit from much larger training capacity (671B parameters worth of expert knowledge baked in during training). The quality comes from training breadth; the speed comes from inference sparsity.

#### Memory: All Experts Load, Few Experts Compute

This is the critical insight that catches people off guard:

**Memory footprint = total parameters × bytes per parameter.** An MoE model with 671B total parameters at FP4 still needs ~80+ GB just for weights, even though only ~37B parameters are active per token. All experts must reside in memory because the router needs to be able to select any of them.

**Compute per token = active parameters × bytes per parameter.** For decode, the GPU only reads the active expert weights plus shared layers. This is dramatically less data per token than a Dense model of the same total size.

On the DGX Spark, this creates a unique advantage:
- **Memory (128 GB):** Can hold large MoE models that would be impossible on consumer GPUs
- **Bandwidth (273 GB/s):** Reads less data per token than a Dense model of comparable quality, because only active experts are read

*(Expected behavior – the bandwidth advantage is architecturally sound but actual speedup depends on engine implementation, router overhead, and memory access patterns. To be validated with measurements.)*

#### The Router: Why It Matters

The router is a small network (typically a single linear layer per MoE layer) that scores all experts and selects the Top-K. Its quality directly impacts model intelligence:

- **Good routing:** Tokens go to the most relevant experts. The model behaves like it has access to specialized knowledge.
- **Bad routing:** Tokens go to suboptimal experts. The model produces lower-quality output despite having the same parameters.

Router quality is affected by:
- **Quantization:** The router weights are small but precision-sensitive. Aggressive quantization (especially below FP8) can degrade routing accuracy before it degrades the experts themselves. This is why MoE models are generally more sensitive to quantization than Dense models.
- **Token complexity:** Some tokens are "easy to route" (common patterns) and some are ambiguous (novel or cross-domain inputs). Quality variance can be higher for MoE than for Dense.

> **Practical implication for Spark users:** When quantizing MoE models, prefer FP8 over FP4 if quality matters. The memory savings from FP4 are smaller in relative impact (the model is already efficient per token), but the routing degradation risk is real.

#### Real Model Examples

| Model | Total / Active | Memory at FP4 | Memory at FP8 | Spark Decode Speed (est.) |
|-------|---------------|---------------|---------------|--------------------------|
| Mixtral 8×7B | 46.7B / ~12.9B | ~25 GB | ~47 GB | ~40–50 tok/s *(Rule-of-thumb)* |
| Qwen2.5-MoE-A14B | 57B / ~14B | ~30 GB | ~57 GB | ~35–45 tok/s *(Rule-of-thumb)* |
| DeepSeek-V3 | 671B / ~37B | ~80+ GB | ❌ too large | ~25–35 tok/s *(Rule-of-thumb)* |
| DeepSeek-R1 | 671B / ~37B | ~80+ GB | ❌ too large | ~25–35 tok/s *(Rule-of-thumb)* |

> ⚠️ MoE decode speeds are hard to predict because they depend on how well the engine handles sparse expert activation. Some engines read all experts regardless (negating the bandwidth advantage); others only read active experts. See Section 4 (Runtime Layer) for engine-specific behavior.

---

### The Comparison That Matters

This is the table you'll come back to when selecting models:

| Dimension | Dense | MoE |
|-----------|-------|-----|
| **Memory footprint** | Predictable: params × precision | Larger than "effective size" suggests – all experts load |
| **Decode speed** | Bandwidth-bound: must read all params per token | Potentially faster: reads only active params per token |
| **Prefill speed** | Compute-bound, straightforward | Compute-bound, with routing overhead |
| **Quality predictability** | High – same compute path for every token | Variable – depends on router quality |
| **Quantization tolerance** | Good – degrades uniformly | Riskier – router is precision-sensitive |
| **Scaling behavior** | Linear: 2× params = 2× memory, 2× slower | Sub-linear: 2× total params ≠ 2× slower (more experts, same K active) |
| **Best for Spark** | Models ≤70B where quality/predictability matters | Models where you want "bigger brain" quality without proportional speed cost |

### The "Effective Parameters" Mental Model

When comparing models across architectures, do not compare total parameter counts:

| Comparison | Misleading Framing | Useful Framing |
|-----------|-------------------|----------------|
| Llama 3.1 70B vs. DeepSeek-R1 | "70B vs. 671B" | "70B Dense vs. ~37B active MoE (trained on 671B capacity)" |
| Qwen 2.5 32B vs. Mixtral 8×7B | "32B vs. 47B" | "32B Dense vs. ~13B active MoE" |

The MoE model's quality comes from its **training** (all experts learned from the full dataset), but its **inference behavior** is closer to its active parameter count. A 671B MoE with 37B active does not produce output quality equivalent to a 671B Dense model – it's typically closer to a Dense model in the 50–100B range, depending on the task and router quality.

*(Rule-of-thumb – exact quality equivalences depend on benchmarks, tasks, and model-specific training quality. There is no universal "MoE-to-Dense conversion factor.")*

### Decision Table: Dense vs. MoE for Spark Users

| Scenario | Recommendation | Why |
|----------|---------------|-----|
| Maximum quality at 30B class | Dense (Qwen 2.5 32B) | Predictable, robust to quantization, fast on Spark |
| Maximum quality at 70B class | Dense (Llama 3.1 70B at FP4/FP8) | Proven quality, well-supported ecosystem |
| "Bigger brain" beyond 70B Dense capacity | MoE (DeepSeek-R1 at FP4) | Only way to access 100B+ quality class on single Spark |
| Speed-critical with good quality | MoE (Mixtral or Qwen-MoE) | Less data read per token → faster decode |
| Tool calling / structured output | Dense preferred | Less routing variance → more consistent structured output |
| Experimental / prototyping | Either | Spark can run both; try and compare |

### ⚠️ Common Traps

> **Trap 1: "Total params = intelligence."** A 671B MoE is not 10× smarter than a 70B Dense. Active parameters and training quality determine output quality, not total parameter count.
>
> **Trap 2: "MoE is more efficient, so it must be faster."** MoE reads less data per token, but only if the engine implements sparse reads. Some engines read all expert weights regardless. Check your runtime.
>
> **Trap 3: "MoE still loads all experts into memory."** You need memory for ALL 671B parameters, even though only 37B are active per token. MoE saves bandwidth, not memory.
>
> **Trap 4: "I can quantize MoE the same as Dense."** MoE routers are precision-sensitive. Aggressive quantization (below FP8) can break routing before it visibly degrades expert quality. The model produces subtly wrong output rather than obviously degraded output.
>
> **Trap 5: "Bigger MoE = better MoE."** More experts is not automatically better. Router quality, expert specialization, and load balancing matter more than raw expert count. Mixtral's 8 well-trained experts can outperform models with 64 mediocre experts on specific tasks.

### If I Change X, What Happens to Y?

| Change | Effect on DGX Spark |
|--------|-------------------|
| Switch from 70B Dense to 671B MoE (at FP4) | Memory: ~35 GB → ~80+ GB. Speed: may be similar or faster per token (fewer active params read). Quality: different profile – potentially stronger on complex reasoning, weaker on consistency |
| Switch from Dense to MoE of similar active size | Memory: increases (more total params). Speed: may improve (less bandwidth per token). Quality: less predictable, router-dependent |
| Quantize MoE from FP8 to FP4 | Memory: halves. Speed: improves. Quality: higher risk of routing degradation than Dense – test carefully |
| Increase number of concurrent users on MoE | Each user activates potentially different experts → memory access patterns become less predictable → speed may degrade more than with Dense |

---

## 1A.2 🔴 Attention Variants – Quality vs. Efficiency vs. Memory

### What Attention Does

Every transformer model uses attention to determine **what parts of the input matter for generating each output token**. When the model generates word #50, attention lets it "look back" at all 49 previous tokens and decide which ones are relevant.

This is the core mechanism that gives LLMs their context-awareness. Without attention, the model would process each token in isolation with no understanding of what came before.

The practical concern: attention requires storing information (Keys and Values) for every token in the context. This storage – the **KV cache** – grows with every token and becomes the dominant memory consumer during long conversations. The attention variant determines how fast this storage grows.

---

### Multi-Head Attention (MHA) – The Original

#### How It Works

MHA is the original attention design from the 2017 "Attention Is All You Need" paper. Each attention "head" maintains its own independent set of Query (Q), Key (K), and Value (V) projection matrices.

If a model has 64 attention heads, it stores 64 independent sets of K and V tensors for every token in the context. This gives the model maximum expressiveness – each head can attend to different patterns – but at maximum memory cost.

#### KV Cache Cost

For a model with `n_heads` attention heads, each of dimension `head_dim`, at precision `bytes`:

**KV cache per token = 2 × n_layers × n_heads × head_dim × bytes**

The factor of 2 is because both Keys and Values are stored.

**Example:** A hypothetical 70B model with MHA, 80 layers, 64 heads, head_dim 128, at FP16:
2 × 80 × 64 × 128 × 2 bytes = **2.62 MB per token** *(Rule-of-thumb)*

At 8,192 tokens of context: **~21.5 GB** just for KV cache. *(Rule-of-thumb)*

#### Status

MHA is largely historical for new large models. The KV cache cost is too high for long-context applications. You'll encounter it in older models (GPT-2 era, some early Llama variants) but modern models have moved to more efficient variants.

---

### Grouped-Query Attention (GQA) – The Practical Standard

> **Scope:** This section explains *why* attention variants matter and *how they behave*. KV cache sizing, memory budgets, and engine-specific cache management live in Sections 1A2 and 4.

#### How It Works

GQA is the compromise that won. Instead of each query head having its own K and V, **multiple query heads share a single set of K and V**. The queries remain independent (preserving expressiveness), but the keys and values are shared across groups.

Typical grouping: a model might have 64 query heads but only 8 KV heads. That means 8 groups of 8 query heads, each group sharing one KV pair. The KV cache is reduced by 8×.

#### KV Cache Cost

**KV cache per token = 2 × n_layers × n_kv_heads × head_dim × bytes**

Note: `n_kv_heads` replaces `n_heads`. This is dramatically smaller.

**Example:** Llama 3.1 70B with GQA – 80 layers, 8 KV heads (from 64 query heads), head_dim 128, at FP16:
2 × 80 × 8 × 128 × 2 bytes = **0.33 MB per token** *(From source: Llama 3.1 model card, Meta, Jul 2024)*

At 8,192 tokens: **~2.7 GB** for KV cache. Compare to ~21.5 GB with full MHA – an 8× reduction.

#### Why It Won

Research showed that the quality difference between MHA and GQA is minimal for most tasks, while the memory savings are dramatic. This directly translates to:
- Longer context windows at the same memory budget
- More concurrent conversations in the same memory
- Faster attention computation (less data to read)

#### Which Models Use GQA

Essentially all modern large models: Llama 3/3.1, Qwen 2/2.5, Mistral/Mixtral, Gemma 2, Phi-3/4, Command-R. GQA is the default choice for new model architectures since 2023.

---

### Multi-Query Attention (MQA) – The Extreme

#### How It Works

MQA takes the GQA concept to its logical extreme: **ALL query heads share a single set of K and V**. There is only one KV head for the entire model, regardless of how many query heads exist.

#### KV Cache Cost

**KV cache per token = 2 × n_layers × 1 × head_dim × bytes**

This is the absolute minimum possible KV cache for a transformer.

#### The Trade-off

MQA provides the smallest possible KV cache, but at a measurable quality cost. With only one KV representation, the model has less capacity for nuanced attention patterns. Research has consistently shown that MQA underperforms GQA on complex reasoning tasks.

#### Status

MQA was used in some models (Falcon, early PaLM variants, StarCoder) but has largely been superseded by GQA, which achieves most of the memory savings without the quality penalty. For new models, MQA is rare.

---

### Multi-head Latent Attention (MLA) – The KV Cache Killer

#### How It Works

MLA, introduced by DeepSeek, takes a fundamentally different approach to reducing KV cache. Instead of sharing KV heads across query groups (like GQA), MLA **compresses the KV representations into a low-dimensional latent space** before storing them.

The mechanism:
1. During attention computation, K and V are projected into a small **latent vector** (much smaller than the original KV dimensions)
2. Only this compressed latent vector is stored in the KV cache
3. When attention needs to read back the KV, the latent vector is **mathematically projected** (not losslessly reconstructed) back to working dimensionality

This is a **low-rank approximation** – conceptually similar to lossy image compression: store a compressed representation, reconstruct an approximation on access. The training process learns to compensate for this information loss, which is why MLA cannot be retrofitted to existing models – the model must be trained from scratch to work with compressed KV representations.

#### KV Cache Cost

The compression ratio is dramatic. The latent dimension is typically much smaller than `n_kv_heads × head_dim` in GQA.

**Example comparison at 8,192 tokens context:**

| Model | Attention | KV Cache at FP16 | Relative |
|-------|-----------|-------------------|----------|
| Hypothetical 70B MHA | MHA (64 KV heads) | ~21.5 GB | 1× |
| Llama 3.1 70B | GQA (8 KV heads) | ~2.7 GB | ~0.13× |
| DeepSeek-V3 (comparable layer config) | MLA (compressed latent) | ~0.3–0.5 GB | ~0.02× |

*(Rule-of-thumb – exact MLA cache size depends on latent dimension, which varies by model configuration. DeepSeek-V3 uses a latent dimension of 512 vs. a full KV dimension of 12,288 per layer, giving roughly 24× compression over equivalent MHA. From source: DeepSeek-V3 technical report, Dec 2024.)*

#### The Trade-off

MLA's compression is not free:
- **More compute per token:** The compression and decompression require additional matrix multiplications during attention. This adds compute cost per token.
- **Training complexity:** MLA models are harder to train – the compression must learn to preserve the information that attention actually needs.
- **Engine support:** Not all inference engines support MLA natively. Some fall back to decompressing the KV cache fully, negating the memory savings. *(As of early 2025, support is improving but not universal.)*

#### Why MLA Matters on the Spark

MLA fundamentally changes the memory calculus for large MoE models. DeepSeek-R1 (671B MoE) with MLA can maintain long contexts where a GQA model of similar total size would run out of KV cache budget.

On the Spark:
- DeepSeek-R1 at FP4: ~80+ GB for weights, leaving ~48 GB for KV cache and overhead
- With MLA: that 48 GB supports much longer context than GQA would at similar parameters
- Without MLA: a 671B model with GQA would have severe context limitations on the Spark

*(Expected behavior – actual context capacity depends on engine implementation of MLA and total system memory usage.)*

#### Which Models Use MLA

Currently, MLA is primarily a DeepSeek innovation:
- DeepSeek-V2, V2.5, V3
- DeepSeek-R1

Other model families have not yet adopted MLA as of early 2025, though the approach is likely to influence future architectures given the dramatic KV cache savings.

*(From source: DeepSeek-V2 technical report, May 2024; DeepSeek-V3 technical report, Dec 2024)*

---

### Attention Variants: The Comparison

| Dimension | MHA | GQA | MQA | MLA |
|-----------|-----|-----|-----|-----|
| **KV cache size** | Largest | ~4–8× smaller | Smallest (single KV) | Dramatically smallest (compressed) |
| **Quality** | Highest expressiveness | Near-MHA | Measurable loss | Near-MHA on many tasks (sensitive to latent dimension and task type) |
| **Compute overhead** | Baseline | Slightly less than MHA | Least | More than GQA (compression/decompression) |
| **Adoption (2025)** | Legacy | Dominant standard | Rare | DeepSeek only (growing) |
| **Engine support** | Universal | Universal | Universal | Partial (improving) |
| **Quantization risk** | Low | Low | Low | Moderate (latent precision matters) |

> 📌 **Visualization placeholder:** A chart showing KV cache growth over context length for MHA, GQA, and MLA would be the single most illustrative graphic for this section. X-axis = context tokens, Y-axis = KV cache memory. MHA is steep, GQA is moderate, MLA is near-flat. *(Gemini visualization suggestion, to be implemented.)*

### Why This Matters for Model Selection

Attention type is **not configurable** – it's baked into the model architecture. But it's a critical factor in model selection:

- If you need **maximum context length on limited memory:** Prefer models with MLA (DeepSeek) or GQA with few KV heads
- If you need **maximum quality with short context:** Attention type matters less; focus on model size and training quality
- If you need **maximum concurrent conversations:** GQA and MLA have dramatic advantages over MHA in multi-user scenarios

On the Spark specifically: the attention type determines how much of your 128 GB goes to KV cache versus model weights. A model with MLA leaves more room for either a larger model or longer context than a GQA model of the same total parameter count.

### ⚠️ Common Traps

> **Trap 1: "Attention type = quality level."** GQA is not "worse" than MHA. The quality difference is minimal in practice. Don't avoid GQA models thinking they're inferior.
>
> **Trap 2: "MLA means no KV cache."** MLA dramatically reduces KV cache but doesn't eliminate it. There's still a compressed representation stored per token. The savings are ~20–50× over MHA, not infinite.
>
> **Trap 3: "I can change the attention type."** You cannot. It's an architectural decision made during model training. You select models partly based on their attention type.
>
> **Trap 4: "More KV heads = better."** The optimal number of KV heads is a design trade-off. Llama 3.1 70B uses 8 KV heads and achieves excellent quality. More is not automatically better.
>
> **Trap 5: "GQA and MLA KV cache sizes are comparable."** They are not. MLA compresses to a fundamentally smaller representation. Don't apply GQA mental models to MLA memory planning.

### If I Change X, What Happens to Y?

| Change | Effect on DGX Spark |
|--------|-------------------|
| Switch from MHA model to GQA model (same size) | KV cache drops 4–8×. Same memory now supports much longer context or more concurrent users |
| Switch from GQA model to MLA model (DeepSeek) | KV cache drops further (~20–50× vs. MHA). Huge context headroom. But: engine must support MLA natively |
| Extend context from 8K to 128K on GQA model | KV cache grows 16×. On Llama 3.1 70B at FP16 KV: from ~2.7 GB to ~43 GB. Major memory commitment |
| Extend context from 8K to 128K on MLA model | KV cache grows 16× but from a much smaller base. Remains manageable even at long context |
| Run multiple concurrent conversations | KV cache multiplies per conversation. GQA and MLA have massive advantages over MHA for multi-user setups |

---

## 1A.6 🟡 Hybrid Architectures

### What This Is

Hybrid architectures combine different computational approaches within a single model. The most notable variants as of early 2025:

**Dense Attention + MoE FFN:** The attention layers are standard Dense (GQA), but the FFN layers use MoE. This gives predictable attention behavior with efficient computation. Several recent models explore this space.

**Attention + State-Space (Mamba) Hybrids:** Models like Jamba (AI21) combine traditional attention layers with Mamba layers (a state-space model that processes sequences without quadratic attention cost). The attention layers handle tasks requiring precise long-range retrieval; the Mamba layers handle sequential pattern processing efficiently.

### Why to Watch This

Hybrid architectures attempt to solve the core transformer limitation: attention cost grows quadratically with context length. By replacing some attention layers with linear-time alternatives (Mamba, RWKV, etc.), hybrids could enable much longer context at lower cost.

### Current Status

These are emerging designs. As of early 2025, pure transformer models (Dense or MoE) dominate the landscape for local deployment. Hybrid models exist (Jamba 1.5) but have limited ecosystem support and fewer community fine-tunes.

**For Spark users:** Monitor this space, but don't optimize your setup for hybrid models yet. The runtime ecosystem (engines, quantization tools, optimization paths) is built primarily for standard transformer architectures.

---

## 1A.9 ⚪ MoE Deep Variants

### Reference Section

For readers who want to go deeper into MoE routing mechanics, these are the main design variations:

**Top-1 vs. Top-2 Routing:** Top-1 activates a single expert per token (lower compute, higher routing risk). Top-2 activates two experts (more robust, more compute). Most current MoE models use Top-2 or higher.

**Shared Experts:** DeepSeek's architecture includes "shared experts" that activate for every token regardless of routing. These handle common patterns, while routed experts handle specialized knowledge. This improves baseline quality and routing stability.

**Hierarchical Routing:** Some designs use a two-stage router – first selecting an expert group, then selecting within the group. This reduces the router's decision space and can improve routing quality for models with many experts (64+).

**Expert Granularity:** More, smaller experts (e.g., DeepSeek's 256 experts) vs. fewer, larger experts (e.g., Mixtral's 8 experts) is a design trade-off. More experts allow finer specialization but increase routing complexity and can make quantization harder.

**Load Balancing:** During training, auxiliary loss functions ensure experts are used roughly equally. Without load balancing, some experts become "dead" (never activated) while others are overloaded. This is a training concern, not an inference concern, but it affects model quality.

> All of these details are baked into the model at training time. As an operator, you don't configure them. But understanding them explains why different MoE models behave differently despite having similar total parameter counts.

For practical implications of these design choices, see Section 1A.1b (MoE – Sparse Activation, Router Mechanics).

---

## How Sections 1A.1 and 1A.2 Connect

The architecture (Dense vs. MoE) and the attention mechanism interact:

| Architecture | Attention Type | Memory Behavior | Common In |
|-------------|---------------|-----------------|-----------|
| Dense + GQA | Predictable weights + moderate KV cache | Most modern Dense models (Llama, Qwen, Phi, Gemma) |
| Dense + MHA | Predictable weights + large KV cache | Older models |
| MoE + GQA | Large weights (all experts) + moderate KV cache | Mixtral, Qwen-MoE |
| MoE + MLA | Large weights (all experts) + minimal KV cache | DeepSeek-V2/V3/R1 |

**The Spark sweet spots** (based on the 128 GB / 273 GB/s profile):

1. **Dense + GQA at FP4/FP8** (up to 70B): Maximum predictability, good speed, proven ecosystem
2. **MoE + MLA at FP4** (DeepSeek class): Maximum "intelligence per token" – large model quality with manageable speed and exceptional context efficiency
3. **MoE + GQA at FP4** (Mixtral class): Good speed with moderate quality, but KV cache less favorable than MLA

*(Expected behavior – these are architectural affordances, not guarantees. Engine support, kernel maturity, and memory access patterns can negate theoretical advantages. Actual quality comparisons depend on training, tasks, and configuration. See Part II for evaluation methodology.)*

---

## Platform Adaptation Notes

### For Consumer GPU Users (RTX 3090 / 4090 / 5090)

- **Dense models dominate your selection.** With 24–32 GB VRAM, large MoE models don't fit. Mixtral 8×7B at Q4 (~25 GB) is near the upper limit for a single RTX 4090.
- **GQA is your friend.** KV cache savings from GQA are even more critical when VRAM is tight.
- **MLA support is limited.** DeepSeek models are large; the MLA advantage mostly applies to setups that can actually load them.
- **Bandwidth is generous** (936–1,700 GB/s). Dense models that fit will generate tokens much faster than on the Spark.

### For Apple Silicon Users (M2/M3/M4 Ultra)

- **Similar philosophy to Spark.** Large unified memory (up to 192 GB), moderate bandwidth (~400–800 GB/s).
- **Better bandwidth than Spark** for comparable model sizes.
- **MoE models fit** on high-memory Apple Silicon and can benefit from the bandwidth advantage.
- **MLA support:** Depends on llama.cpp/MLX implementation. Check current support before relying on MLA memory savings.
- **No NVFP4:** Apple Silicon doesn't have FP4 hardware acceleration. INT4 (GGUF Q4) is the quantization path.

---

*Section Status: Content Draft v0.2*
*Reference Platform: NVIDIA DGX Spark*
*Continues in: LIFM_Part_I_Section_1A2_Context_and_Memory.md*
*Next: Review with ChatGPT & Gemini, then write Section 1A2*
