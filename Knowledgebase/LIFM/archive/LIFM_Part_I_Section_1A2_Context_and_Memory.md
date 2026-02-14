# Part I – Section 1A2: Context & Memory
## "How the Model CONSUMES Memory"

> **Guiding Principle:** *If I change X in my context or memory configuration, what happens to Y in my performance?*
> **Reference Platform:** NVIDIA DGX Spark (GB10 Grace Blackwell Superchip)
> **Status:** Content Draft v0.2
> **Depends on:** Section 0 (Hardware Layer), Section 1A1 (Compute Architecture)
> **Concept:** v0.2 – approved after ChatGPT + Gemini review

---

## Why This Section Exists

Section 1A1 explained what the model **is**: Dense or MoE, GQA or MLA. Those are fixed architectural properties – baked in at training time, not changeable by the operator. They determine the model's "body type."

This section explains what happens when that body type starts **working**: consuming memory, growing state, and competing for the same 128 GB that holds its weights. The moment you send a prompt, the model begins building a data structure – the KV cache – that grows with every token and every concurrent user. Understanding this growth is the difference between a system that runs and a system that degrades silently at 2 AM.

The core framing for this entire section:

> **Model weights are a fixed cost.** You know them before you start. They don't change during a conversation.
> **Context is a variable cost.** It grows with every token, multiplies with every concurrent user, and is the dominant reason systems run out of headroom.
> **The KV cache is how that variable cost manifests in memory.**

The interplay between the fixed cost (weights) and the variable cost (KV cache) determines what you can actually do with the model on the Spark.

> **Memory Budget Overview**
>
> Every inference setup consumes memory across four categories:
>
> | Category | Nature | Typical Size on Spark |
> |----------|--------|----------------------|
> | **Model Weights** | Fixed. Params × bytes per param. Known before launch. | 4–80+ GB |
> | **KV Cache** | Variable. Grows with context length × concurrent users. The main topic of this section. | 1–100+ GB |
> | **Engine Workspace** | Semi-fixed. Activation buffers, scheduling state, CUDA graphs. Varies by engine. | 2–5 GB *(Rule-of-thumb)* |
> | **Fragmentation Buffer** | Structural waste. Memory that's technically "free" but unusable due to allocation patterns. Why "the math says it fits" and the engine still fails. | Keep ≥15 GB headroom |
>
> **Total Memory = Weights + KV Cache + Engine Workspace + Fragmentation Buffer**
>
> If this sum exceeds your available memory, you don't get an error message – you get degraded performance, unexpected slowdowns, or (on discrete GPUs) a hard crash. On the Spark, the failure mode is subtle: things slow down before they break.

> **⚡ Spark Note: Unified Memory Behavior**
>
> On the DGX Spark, "memory budget" is one unified 128 GB pool shared between CPU and GPU. "Unified" does not mean "free" – it means **shared bandwidth (273 GB/s for both CPU and GPU) and shared capacity (128 GB for weights, KV cache, engine, and system processes).** Unlike discrete GPUs with hard VRAM limits, unified memory can avoid hard OOM but **degrades performance** as pressure rises. Throughout this section, "fits" means "loads into memory." "Runs well" means "fits with enough headroom for stable performance." These are different conditions – treat them differently.
>
> See Section 0.1 for the full explanation of unified memory behavior.

---

## 1A.3 🔴 Context Window Design (Trained vs. Extended vs. Usable)

> **Scope:** This section explains *what* context window means and *why* the distinction between trained, extended, and usable context matters. Configuration of context length lives in Section 5A.2.

### The Three Context Lengths

When a model card says "128K context," it's telling you one number where three different numbers matter. These three are not the same, and confusing them is one of the most common mistakes in local LLM deployment.

**Trained context length** is the maximum sequence length the model saw during pretraining. The model's attention patterns, positional encodings, and learned representations are calibrated for this range. This is the model's "native comfort zone" – within this range, it performs as the benchmarks promise.

| Model | Trained Context | Source |
|-------|----------------|--------|
| Llama 3.1 70B | 128K | *(From source: Meta Llama 3.1 model card, Jul 2024)* |
| Qwen 2.5 32B | 128K | *(From source: Qwen 2.5 technical report, Sep 2024)* |
| Mixtral 8×7B | 32K | *(From source: Mixtral technical report, Dec 2023)* |
| Phi-4 14B | 16K | *(From source: Microsoft Phi-4 technical report, Dec 2024)* |

> ⚠️ Trained context varies by variant, release, and fine-tune. A community fine-tune of Llama 3.1 may have been trained at a shorter context. **Always verify per model card** – do not rely on memorized values.

**Extended context length** is the maximum length the model can theoretically process using positional encoding extensions (RoPE scaling, YaRN – see Section 1A.5). These techniques allow the model to handle sequences longer than its trained length, but with progressively degrading quality. A model trained at 8K and extended to 32K via YaRN will process 32K tokens without crashing, but tokens beyond the 8K training horizon are "outside the distribution" – the model has never learned to attend to information at those positions accurately.

**Usable context length** is the context length you can actually run on your hardware given memory constraints. This is determined by a simple budget: model weights + KV cache + overhead must fit within available memory with reasonable headroom. On the Spark, a model that supports 128K context may only be *usable* at 32K or 64K if the KV cache at 128K would consume too much of the 128 GB pool. The usable length is often the binding constraint – not the model's capability but your system's capacity.

The relationship between these three:

```
Trained ≤ Extended ≤ Model Maximum
                         ↑
         But: Usable ≤ min(Model Maximum, Hardware Capacity)
```

In practice: you care about the *usable* context length. The model might support 128K, but if your Spark can only sustain 32K given the model size and concurrency, then 32K is your real ceiling.

### "Lost in the Middle" – The Quality Gradient

Even within the trained context length, LLMs don't use all positions equally. Research has shown that information placed at the **beginning and end** of the context window is retrieved more reliably than information buried in the **middle**. *(From source: "Lost in the Middle: How Language Models Use Long Contexts", Liu et al., 2023)*

This is not a bug in a specific model – it's a systematic tendency across transformer architectures. The attention mechanism naturally develops stronger patterns for recent tokens (near the end) and anchor tokens (near the beginning), while middle positions receive weaker attention weight.

The practical implication is direct: in a RAG pipeline or long document analysis, placing the most critical information in the middle of a 64K prompt is riskier than placing it near the beginning or end. This is a training artifact. You cannot fix it at inference time – it's how the model learned to attend.

Newer models (Llama 3.1, Qwen 2.5) have specifically trained to improve middle-position retrieval, and the effect is measurably reduced compared to earlier models. But it has not been eliminated. For critical retrieval tasks, position-awareness in prompt construction remains important.

### Context Length ≠ Intelligence

A model with 128K context is not "smarter" than a model with 4K context. Context length determines how much input the model can see at once – how wide the window is. It does not determine how well the model reasons about what it sees through that window.

Reasoning quality comes from the model's training-time capacity: its size, the quality of its training data, and its training paradigm (see Section 1B). Context length is an inference-time resource commitment – it determines how much memory you allocate for how much input, not how intelligently the model processes that input.

This connects directly to the key insight from Section 1A1: **training-time capacity = what the model can do. Inference-time architecture = what it costs to do it.** A long context window is an inference-time cost, not a training-time capability.

### If I Change X, What Happens to Y?

| Change | Effect on DGX Spark |
|--------|-------------------|
| Use 32K context instead of 8K | KV cache grows 4× → less memory for concurrency or model size. Quality within trained range: unchanged. |
| Use 128K context on a model trained at 128K | Maximum information input, maximum KV cache cost. Verify headroom before committing. |
| Extend context beyond trained length (e.g., 8K→32K via RoPE scaling) | Works mechanically, but retrieval quality degrades. Test with needle-in-a-haystack before trusting. |
| Pick a model trained at 128K vs. one trained at 32K | More flexibility in context, but you pay for it in KV cache whenever you actually use long context. No cost difference at short context. |
| Fill the entire context window with input | Slower prefill, larger KV cache, and potential quality degradation in the middle. Only fill what you actually need. |

### ⚠️ Common Traps

> **Trap 1: "The model card says 128K, so I can use 128K."**
> Only if you have the memory headroom for the KV cache at 128K. A 70B model at FP8 with 128K context needs ~113 GB just for weights + KV – leaving almost no headroom on the Spark. See 1A.4 for the math.
>
> **Trap 2: "Longer context = better results."**
> Only if the additional context is relevant. Filling the context window with noise or loosely related information degrades output quality. The model attends to everything, including the irrelevant parts.
>
> **Trap 3: "I extended context to 64K and it works fine."**
> Did you test *retrieval* from the extended range, or just whether the model ran without crashing? "Running" and "accurately using all 64K tokens" are different claims. Use needle-in-a-haystack tests to verify actual retrieval quality.
>
> **Trap 4: "Lost in the middle doesn't apply to new models."**
> Reduced, not eliminated. Still a factor for retrieval-critical tasks with long context.

---

## 1A.4 🔴 KV Cache – The Hidden Memory Consumer

> **Scope:** This section explains *what* the KV cache is, *how* to calculate its memory cost, and *why* it dominates memory planning. Engine-specific KV cache management (PagedAttention, static allocation, cache quantization settings) lives in Section 4.3. Context length configuration lives in Section 5A.2.

### What the KV Cache Is

During text generation, the model produces one token at a time. To generate token #50, the model must attend to all 49 previous tokens – it needs to know what came before. Recomputing attention over the entire history from scratch for every new token would be prohibitively expensive, so the model stores the intermediate Key and Value tensors from all previous tokens in a cache.

This is the KV cache: a growing data structure that holds one Key vector and one Value vector per token, per layer, per KV head. It's what gives the model "memory" of the conversation within a session.

Section 1A.2 (in 1A1) explained *why* attention stores Keys and Values and how different attention variants (MHA, GQA, MLA) affect the number of KV heads. This section focuses on the practical consequence: **how much memory that storage costs and how it interacts with everything else competing for the same memory pool.**

The KV cache has three properties that make it the most important variable in memory planning:

1. **It grows linearly with context.** Every token added to the conversation makes the cache larger. At 8K tokens it might be manageable; at 128K it can exceed the model weights themselves.
2. **It multiplies with concurrency.** Each active conversation maintains its own independent KV cache. Four concurrent users means four separate caches.
3. **It's invisible until it's a problem.** Unlike model weights (known, fixed, printed on the model card), KV cache size depends on runtime behavior – how long conversations run, how many users connect, what context lengths are actually used.

### The Baseline KV Cache Formula (Dense / GQA Models)

For Dense and MoE models using standard attention (MHA or GQA), the KV cache size follows a straightforward formula:

```
Baseline KV Cache (bytes) = 2 × n_layers × n_kv_heads × head_dim × context_length × bytes_per_value
```

| Variable | Meaning | Where to Find It |
|----------|---------|-----------------|
| 2 | Keys + Values (both stored) | Constant |
| n_layers | Number of transformer layers | Model card or config.json (`num_hidden_layers`) |
| n_kv_heads | Number of KV heads (reduced by GQA) | Model card or config.json (`num_key_value_heads`) |
| head_dim | Dimension per attention head (typically 128) | config.json (`head_dim` or derived from `hidden_size / num_attention_heads`) |
| context_length | Current number of tokens in context | Your configuration / actual usage |
| bytes_per_value | Precision of KV cache storage (FP16 = 2, FP8 = 1) | Engine setting (often defaults to FP16) |

**Two critical notes on this formula:**

First: **KV cache precision can differ from model weight precision.** Many engines store the KV cache in FP16 even when model weights are loaded in FP4 or FP8. This is an engine-level default, often configurable but not always obvious. A model running at FP4 weights with FP16 KV cache uses 0.5 bytes per weight parameter but 2 bytes per KV element. Don't assume they match. → Section 4.3 for engine-specific defaults.

Second: **This formula gives you the baseline – the theoretical minimum.** Real memory allocation is higher.

> **Real KV Cache Allocation = Baseline × Overhead Factor (engine-dependent)**
>
> Engines may pad allocations for memory alignment, store metadata alongside KV entries, maintain internal bookkeeping structures, keep KV at higher precision than configured, or pre-allocate for maximum context length regardless of actual usage. The baseline formula gives you the floor. Actual consumption is typically 10–30% higher. *(Rule-of-thumb)*
>
> For capacity planning, calculate the baseline, then add headroom. Don't plan to the byte.

### Worked Examples

These examples use the baseline formula with FP16 KV cache (2 bytes per value), which is the most common engine default. All numbers are baseline estimates – real allocation will be somewhat higher.

#### Example 1: Llama 3.1 70B (Dense, GQA) – The Primary Reference

Configuration: 80 layers, 8 KV heads (from 64 query heads), head_dim 128. *(From source: Meta Llama 3.1 model card, Jul 2024)*

Per-token KV cache: 2 × 80 × 8 × 128 × 2 = 327,680 bytes ≈ **0.33 MB per token** *(Rule-of-thumb)*

| Context Length | KV Cache (baseline) | + Model at FP8 (~70 GB) | + Model at FP4 (~35 GB) |
|---------------|--------------------|-----------------------|-----------------------|
| 4K (4,096) | ~1.3 GB | ~71 GB | ~36 GB |
| 8K (8,192) | ~2.7 GB | ~73 GB | ~38 GB |
| 32K (32,768) | ~10.7 GB | ~81 GB | ~46 GB |
| 128K (131,072) | ~42.9 GB | ~113 GB ⚠️ | ~78 GB |

At FP8 with 128K context, the total lands at ~113 GB before engine overhead – leaving less than 15 GB headroom on the Spark. This is technically feasible but fragile. At FP4, the same 128K context is comfortable.

#### Example 2: Qwen 2.5 32B (Dense, GQA) – The Spark Sweet Spot

Configuration: 64 layers, 8 KV heads, head_dim 128. *(From source: Qwen 2.5 technical report, Sep 2024)*

Per-token KV cache: 2 × 64 × 8 × 128 × 2 = 262,144 bytes ≈ **0.26 MB per token** *(Rule-of-thumb)*

| Context Length | KV Cache (baseline) | + Model at FP8 (~32 GB) | + Model at FP4 (~16 GB) |
|---------------|--------------------|-----------------------|-----------------------|
| 8K | ~2.1 GB | ~34 GB | ~18 GB |
| 32K | ~8.4 GB | ~40 GB | ~24 GB |
| 128K | ~33.6 GB | ~66 GB | ~50 GB |

This is why Qwen 2.5 32B is the sweet spot on the Spark: even at FP8 with 128K context, the total is ~66 GB – leaving over 60 GB of headroom for concurrency, engine overhead, and system processes.

#### Example 3: Mixtral 8×7B (MoE, GQA)

Configuration: 32 layers, 8 KV heads, head_dim 128. *(From source: Mixtral technical report, Dec 2023)*

Per-token KV cache: 2 × 32 × 8 × 128 × 2 = 131,072 bytes ≈ **0.13 MB per token** *(Rule-of-thumb)*

| Context Length | KV Cache (baseline) | + Model at FP8 (~47 GB) | + Model at FP4 (~25 GB) |
|---------------|--------------------|-----------------------|-----------------------|
| 8K | ~1.0 GB | ~48 GB | ~26 GB |
| 32K | ~4.2 GB | ~51 GB | ~29 GB |

Note: Mixtral's KV cache is smaller not because it's MoE, but because it has fewer layers (32 vs. 80 for Llama 70B). MoE does not inherently reduce KV cache – the attention architecture does. Mixtral uses GQA, same as Llama, so the per-layer KV cost follows the same formula. The total is smaller simply because there are fewer layers.

#### Example 4: The Concurrency Scenario – Where the Math Gets Real

**Setup:** Llama 3.1 70B at FP8 (~70 GB weights), FP16 KV cache, 8K context per user.

| Concurrent Users | KV Cache Total | + Weights | Grand Total | Spark Headroom |
|-----------------|---------------|-----------|-------------|----------------|
| 1 | ~2.7 GB | 70 GB | ~73 GB | ~55 GB ✅ |
| 2 | ~5.4 GB | 70 GB | ~75 GB | ~53 GB ✅ |
| 4 | ~10.7 GB | 70 GB | ~81 GB | ~47 GB ✅ |
| 8 | ~21.5 GB | 70 GB | ~92 GB | ~36 GB ✅ |
| 16 | ~42.9 GB | 70 GB | ~113 GB | ~15 GB ⚠️ |

Now the same model at **32K context** per user:

| Concurrent Users | KV Cache Total | Grand Total | Spark Headroom |
|-----------------|---------------|-------------|----------------|
| 1 | ~10.7 GB | ~81 GB | ~47 GB ✅ |
| 2 | ~21.5 GB | ~92 GB | ~36 GB ✅ |
| 4 | ~42.9 GB | ~113 GB | ~15 GB ⚠️ |
| 8 | ~85.9 GB | ~156 GB | ❌ Doesn't fit |

And at **128K context** per user:

| Concurrent Users | KV Cache Total | Grand Total | Spark Headroom |
|-----------------|---------------|-------------|----------------|
| 1 | ~42.9 GB | ~113 GB | ~15 GB ⚠️ |
| 2 | ~85.9 GB | ~156 GB | ❌ Doesn't fit |

The lesson is clear: **context length × concurrent users is the real constraint, not either factor alone.** A single user at 128K is tight. Two users at 128K is impossible. Four users at 32K is the same memory pressure as one user at 128K. Plan for the combination you'll actually encounter.

### The Rule-of-Thumb Lookup Table

Quick reference for capacity planning. All values are **baseline estimates** at FP16 KV cache precision. Real allocation is somewhat higher (see overhead note above). For MLA (DeepSeek), see the separate section below.

| Model | Attention | Per 1K Tokens | 8K | 32K | 128K |
|-------|-----------|--------------|-----|------|------|
| Llama 3.1 70B | GQA (8 KV heads, 80 layers) | ~330 MB | ~2.7 GB | ~10.7 GB | ~42.9 GB |
| Qwen 2.5 32B | GQA (8 KV heads, 64 layers) | ~260 MB | ~2.1 GB | ~8.4 GB | ~33.6 GB |
| Mixtral 8×7B | GQA (8 KV heads, 32 layers) | ~130 MB | ~1.0 GB | ~4.2 GB | ~16.8 GB |

*(All Rule-of-thumb. Derived from baseline formula at FP16 KV precision. Actual values depend on engine, KV cache precision settings, and allocation strategy.)*

> **How to use this table:** Find your model (or one with similar layer count and KV head count), multiply the "per 1K tokens" value by your context length in thousands, then multiply by concurrent users. Add model weights. That's your baseline memory estimate. Then add headroom.

#### Visualization: KV Cache Growth over Context Length

```mermaid
---
config:
    themeVariables:
        xyChart:
            plotColorPalette: "#0d6efd, #198754, #6f42c1"
---
xychart-beta
    title "KV Cache Growth by Attention Type (FP16, Single User)"
    x-axis "Context Length (K tokens)" [4, 8, 16, 32, 64, 128]
    y-axis "KV Cache (GB)" 0 --> 50
    line "GQA – Llama 70B (8 KV heads)" [1.3, 2.7, 5.4, 10.7, 21.5, 42.9]
    line "GQA – Qwen 32B (8 KV heads)" [1.0, 2.1, 4.2, 8.4, 16.8, 33.6]
    line "MLA – DeepSeek-R1 (est.)" [0.3, 0.6, 1.1, 2.3, 4.5, 9.0]
```

> 📌 **Reading the chart:** GQA (blue/green) grows linearly and becomes significant at 128K – Llama 70B's KV cache alone reaches ~43 GB. MLA (purple) is near-flat by comparison, which is why DeepSeek models can sustain long context on memory-constrained systems. **Not shown: MHA** (hypothetical 70B with 64 KV heads) would reach ~86 GB at 128K – 8× the GQA cost. MHA is effectively dead for long-context applications, which is why all modern models use GQA or MLA.

#### Visualization: The Cost of Concurrency

```mermaid
---
config:
    themeVariables:
        xyChart:
            plotColorPalette: "#198754, #fd7e14, #dc3545"
---
xychart-beta
    title "Total Memory: Llama 70B FP8 by Concurrency (incl. ~70 GB weights)"
    x-axis "Concurrent Users" [1, 2, 4, 6, 8, 10]
    y-axis "Total Memory (GB)" 60 --> 500
    line "8K context per user" [73, 75, 81, 86, 92, 97]
    line "32K context per user" [81, 92, 113, 134, 156, 177]
    line "128K context per user" [113, 156, 242, 327, 413, 499]
```

> 📌 **Reading the chart:** At 8K context (green), concurrency grows gently – the Spark handles 10+ users comfortably. At 32K (orange), the slope steepens – 4 users hit ~113 GB (the Spark's practical ceiling). At 128K (red), the line explodes: a single user is already tight at 113 GB, two users exceed the Spark at 156 GB, and four users would need 242 GB – nearly double the available memory. The Spark's 128 GB capacity sits between the 8K comfort zone and the 128K impossibility zone.

### The Concurrency Multiplier

This deserves its own emphasis because it's the number one reason local inference setups fail unexpectedly.

KV cache is allocated **per active conversation.** If you serve 4 concurrent users, each maintaining their own conversation history, you need 4× the KV cache. This is not a theoretical concern – it's the gap between "works great in my single-user test" and "crashes when the team connects."

The interaction between context length and concurrency creates a **multiplicative pressure** that surprises operators who planned for only one dimension:

- 1 user × 128K context = same KV cache as 16 users × 8K context
- 4 users × 32K context = same KV cache as 1 user × 128K context
- Doubling users has the same memory impact as doubling context

For the Spark running Llama 70B at FP8: the comfortable operating region is roughly **1–4 users at 32K or fewer, or up to 16 users at 8K.** Beyond that, you're either out of headroom or need to reduce model size, quantize more aggressively, or enable KV cache quantization.

**Prompt Caching (concept only):** When multiple requests share a common prefix – for example, the same system prompt or the same RAG context preamble – some engines can deduplicate the KV cache for that shared prefix. The computation is done once, and the cached K/V tensors are shared across requests. This doesn't reduce KV cache for the unique portions of each conversation, but it can significantly reduce the overhead from repeated shared context. → Implementation details and configuration flags: Section 5A.4.

### MLA: The KV Cache Special Case

The formula and examples above apply to Dense/GQA models – the vast majority of models you'll encounter. But DeepSeek models use **Multi-head Latent Attention (MLA)**, which fundamentally changes the KV cache calculus. Section 1A.2 (in 1A1) explained the mechanism; here we focus on the memory consequences.

Instead of storing full Key and Value vectors per head per layer, MLA compresses the KV representation into a small **latent vector** – a low-dimensional compressed state that's much smaller than the full KV dimensions. The model is trained from scratch to work with this compression, learning to preserve the information that attention actually needs while discarding what's redundant.

The result is a dramatically smaller KV cache. DeepSeek-V3/R1 uses a latent dimension of 512, compared to a full KV dimension of 12,288 (96 heads × 128 head_dim) per layer in an equivalently-sized MHA model. That's roughly a 24× compression ratio for the KV representation. *(From source: DeepSeek-V3 technical report, Dec 2024)*

**Estimated KV cache comparison at 128K context:**

| Model | Attention | KV Cache at 128K (baseline, FP16) |
|-------|-----------|----------------------------------|
| Hypothetical 70B, MHA (64 KV heads) | MHA | ~86 GB |
| Llama 3.1 70B | GQA (8 KV heads) | ~43 GB |
| DeepSeek-R1 | MLA (latent 512 + 64 RoPE) | **~8–10 GB** (est.) |

*(DeepSeek estimate based on 576 stored elements per layer per token: 512 latent dimension + 64 decoupled RoPE components. The exact calculation differs from the GQA formula because MLA stores a jointly compressed representation, not separate K and V heads. Treat this as a sizing guide, not a precise commitment.) (From source: DeepSeek-V3 technical report, Dec 2024)*

This is why MLA matters on the Spark: DeepSeek-R1 at FP4 needs ~80+ GB for weights, leaving ~48 GB for everything else. With MLA, even 128K context consumes only ~8–10 GB of KV cache – leaving substantial headroom. A GQA model of comparable total size would consume ~43 GB of KV cache at 128K, leaving almost nothing.

> ⚠️ **MLA Verification Warning**
>
> MLA savings are **only real if your inference engine keeps the cache compressed end-to-end.** Some engines (particularly older versions or unoptimized backends) decompress the MLA latent vectors back into full KV matrices for computation, effectively negating the memory savings. In that case, your DeepSeek model's KV cache behaves like a GQA model of similar layer configuration – much larger than the MLA architecture promises.
>
> **Architecture is potential. Runtime is reality.**
>
> Before relying on MLA memory numbers for capacity planning:
> 1. Verify your engine explicitly supports MLA-compressed KV cache retention
> 2. Measure actual memory consumption on your runtime – don't trust the formula alone
> 3. Treat MLA numbers as best-case until validated on your specific engine version
>
> Some engines may partially decompress MLA state internally, capturing only part of the theoretical savings. **Treat MLA memory numbers as "best-case unless verified on your stack."**
>
> *(As of early 2025, native MLA KV cache support is improving across major engines but is not universal. Check engine release notes. → Section 4.3 for engine-specific status.)*

### KV Cache Quantization

The KV cache doesn't have to be stored at full FP16 precision. Several engines support quantized KV caches, which can dramatically reduce the variable memory cost:

- **FP8 KV cache:** Halves the KV memory compared to FP16. Quality impact is minimal for most tasks – the attention mechanism is relatively tolerant of moderate precision reduction in stored K/V tensors. This is a common and well-tested configuration.
- **INT4 KV cache (emerging):** Quarters the memory. Can degrade retrieval quality on long-context tasks where precise attention patterns matter. Available in some engines but less mature than FP8.

The key insight: **KV cache precision is independent of model weight precision.** You can run a BF16 model with an FP8 KV cache, or an FP4 model with an FP16 KV cache. They're separate memory pools with separate precision settings. This is a common and powerful configuration: keep model weights at the precision that preserves intelligence, quantize the KV cache to save on the variable cost.

For Llama 70B at 32K context with 4 concurrent users:
- FP16 KV cache: ~42.9 GB (see concurrency table above)
- FP8 KV cache: ~21.5 GB – halved, same quality for most tasks

That's 21 GB saved on the variable cost alone, directly translating to more headroom or more concurrency.

→ Section 4.3 for engine-specific support and configuration of KV cache quantization.

### Engine Variance: Static vs. Dynamic Allocation

How the engine manages KV cache memory matters as much as how large it theoretically is:

**Static allocation** means the engine pre-allocates KV cache for the maximum configured context length at startup, regardless of actual usage. If you configure the context limit to 128K, the engine reserves ~43 GB (for Llama 70B at FP16 KV) immediately – even if your first conversation is only 500 tokens. This approach is simple and avoids runtime allocation overhead, but it wastes memory on short conversations and can make a model appear to "not fit" even when actual context usage is low.

**PagedAttention (dynamic allocation)** means the engine allocates KV cache in small pages as needed, growing the allocation as the conversation grows. Short conversations use minimal KV memory; only long conversations consume proportionally more. This is dramatically more efficient for workloads with variable context lengths and is the default in modern engines like vLLM and SGLang.

The difference is significant: a setup configured for 128K context with static allocation might fail to load, while the same setup with PagedAttention runs fine because actual conversations rarely hit 128K.

→ Section 4.3 covers engine-specific memory management in detail. For operators: check whether your engine uses static or dynamic KV allocation before concluding "it doesn't fit."

### If I Change X, What Happens to Y?

| Change | Effect on DGX Spark |
|--------|-------------------|
| Double context length (8K → 16K) | KV cache doubles. For Llama 70B: ~2.7 GB → ~5.4 GB per user. Linear growth. |
| Switch from GQA to MLA model (if engine supports compressed KV) | KV cache drops ~5–10× at same context length. Massive headroom gain for long context or concurrency. |
| Enable KV cache quantization (FP16 → FP8) | KV cache halves. For 4 users at 32K on Llama 70B: ~43 GB → ~21 GB. Minimal quality impact for most tasks. |
| Add concurrent users (1 → 4) | KV cache quadruples. Often the overlooked budget killer. |
| Switch from static to PagedAttention engine | Same peak usage but better average memory utilization. Short conversations waste less. |
| Reduce model precision (FP8 → FP4) | Model weights halve (fixed cost down), KV cache unchanged (unless you also change KV precision). More headroom for KV. |
| Use longer system prompts (shared across users) | KV cost increases per user, unless prompt caching is enabled to deduplicate shared prefix. |

### ⚠️ Common Traps

> **Trap 1: "KV cache is small, model weights dominate memory."**
> At short context with a single user, yes. At 128K context, KV cache for Llama 70B (~43 GB) approaches the model weights at FP8 (~70 GB). At 128K with multiple users, KV cache is the dominant consumer. It's a variable cost that looks harmless until it isn't.
>
> **Trap 2: "KV cache precision = model precision."**
> No. Many engines default to FP16 KV cache even when model weights are in FP4. Check your engine's default and configure explicitly if needed. Running a 35 GB model (FP4) with 43 GB of FP16 KV cache (128K context) means your "small" model actually consumes 78 GB.
>
> **Trap 3: "I have 48 GB headroom, so I can do 128K context."**
> For a single user, maybe. Add a second concurrent user and that headroom is consumed by the second KV cache. Plan for the concurrency you'll actually face, not just single-user testing.
>
> **Trap 4: "MoE models have smaller KV cache."**
> No. KV cache depends on the attention mechanism and layer count, not on whether the FFN is Dense or MoE. An MoE model with GQA (like Mixtral) has a standard GQA KV cache. DeepSeek's MoE models have small KV cache because they use MLA – that's the attention type, not the MoE architecture. Don't conflate the two.
>
> **Trap 5: "The formula says it fits, so it fits."**
> The baseline formula gives the theoretical minimum. Real allocation includes engine overhead, alignment padding, metadata, and fragmentation. Keep at least 15 GB headroom on the Spark. If the formula says 110 GB, treat it as "won't run well" even though 110 < 128.
>
> **Trap 6: "I set the context limit to 128K and it ran out of memory, so the model doesn't fit."**
> If your engine uses static allocation, it pre-reserved KV cache for 128K even though you're using 4K. Lower the context limit to what you actually need, or switch to an engine with PagedAttention. The model fits – the configuration doesn't.

---

## 1A.5 🔴 Long-Context Extensions (RoPE, YaRN, ALiBi)

> **Scope:** This section explains *what* positional encoding extensions are and *why* they matter for context length. Configuration of positional encoding parameters lives in Section 5A.2.

### Why Positional Encoding Matters

Transformers have no inherent sense of token order. Without positional information, the sentence "the cat sat on the mat" and "mat the on sat cat the" would produce identical attention patterns. Positional encodings solve this by giving the model a way to distinguish "token at position 1" from "token at position 5000."

The choice of positional encoding method determines what happens when the model encounters positions beyond its training range. A model trained with 8K maximum context has seen positions 1 through 8,192. What should it do when asked to attend to position 16,000? The answer depends entirely on the positional encoding design.

### RoPE – Rotary Position Embeddings

RoPE is the dominant positional encoding in modern LLMs. Llama, Qwen, Mistral, Gemma, and most post-2023 models use RoPE or a variant of it. *(From source: "RoFormer: Enhanced Transformer with Rotary Position Embedding", Su et al., 2021)*

The core idea: instead of adding position information to the token embedding (additive encoding), RoPE **rotates** the embedding vector by an angle proportional to its position. The angle of rotation encodes where the token is. When the model computes attention between two tokens, what matters is the *difference* in their rotation angles – which corresponds to the *relative distance* between them, not their absolute positions.

This relative-position property is what makes RoPE extensible. Since the model learns to use rotation *differences* rather than absolute positions, you can manipulate the rotation scheme to accommodate longer sequences.

**RoPE Scaling** is the simplest extension: multiply all position indices by a factor less than 1 before computing rotations. If the model was trained on positions 0–8,192, scaling by 0.25 maps positions 0–32,768 onto the same rotation range. The model processes 32K tokens while "thinking" it's seeing positions within its familiar 8K range.

The trade-off is precision. Scaling compresses the position space – positions that were distinct during training now map to closer rotations. The model can still distinguish token #100 from token #200, but the distinction is less crisp. This manifests as degraded retrieval quality at extended lengths: the model can process 32K tokens, but its ability to precisely locate information at specific positions is reduced compared to its native 8K range.

### YaRN – Yet another RoPE extensioN

YaRN refines the naive RoPE scaling approach by recognizing that not all rotation frequencies should be scaled equally. *(From source: "YaRN: Efficient Context Window Extension of Large Language Models", Peng et al., 2023)*

In RoPE, different dimensions of the embedding rotate at different frequencies – some fast (high-frequency, encoding fine positional detail) and some slow (low-frequency, encoding coarse position). Naive scaling compresses all frequencies equally, which over-smooths the high-frequency components.

YaRN applies frequency-aware scaling: high-frequency components (fine positional detail, important for nearby token relationships) are scaled less aggressively, while low-frequency components (coarse position, important for overall sequence structure) are scaled more. The result is better quality retention at extended context lengths compared to uniform RoPE scaling.

This is a mathematical refinement, not a paradigm shift. YaRN-extended models still degrade beyond their trained context – but they degrade less and more gracefully than naively scaled RoPE.

### ALiBi – Attention with Linear Biases

ALiBi takes a fundamentally different approach. Instead of encoding position in the token embeddings, ALiBi adds a **linear penalty** directly to attention scores based on the distance between tokens. Nearby tokens get no penalty; distant tokens receive an increasingly negative bias, making them less likely to be attended to. *(From source: "Train Short, Test Long: Attention with Linear Biases Enables Input Length Generalization", Press et al., 2022)*

There are no position embeddings at all. The model knows "how far apart" tokens are purely through the attention bias, not through any explicit position representation.

The advantage: ALiBi naturally extrapolates to longer sequences without any modification. A model trained at 4K with ALiBi can process 16K or even 32K without scaling tricks, because the linear bias function is defined for any distance – there's no "unseen position" problem.

The disadvantage: the linear bias embeds a strong assumption – nearby tokens are always more relevant than distant ones. This works well for many natural language tasks (recent context is indeed usually more relevant), but it hurts tasks where a critical piece of information is far away in the context. A legal clause at position 1,000 that's critical for understanding text at position 15,000 will receive a heavy attention penalty under ALiBi, regardless of its importance.

### The Practical Summary

| Method | How It Works | Extension Quality | Adoption (2025) | Used By |
|--------|-------------|-------------------|-----------------|---------|
| RoPE (base) | Rotary embeddings, relative positions | Good within trained range; degrades beyond | Dominant | Llama, Qwen, Mistral, Gemma, most new models |
| RoPE Scaling | Compress position space uniformly | Moderate – works but reduces positional precision | Very common (built into many RoPE models) | Llama 3.1 (trained at 128K with progressive RoPE) |
| YaRN | Frequency-aware RoPE scaling | Better than naive scaling; less degradation | Growing (community fine-tunes, some official) | Mistral variants, community models |
| ALiBi | Distance-based attention penalty | Natural extrapolation, but recency-biased | Declining | Falcon, MPT, some older models |

> **For Spark users:** Most models you'll run use RoPE. If the model was trained at 128K (like Llama 3.1 or Qwen 2.5), the trained context is already long – RoPE scaling is rarely needed. Extension techniques matter most for models with shorter trained context (8K–32K) that you want to push further.

### If I Change X, What Happens to Y?

| Change | Effect |
|--------|--------|
| Use context beyond trained length (with RoPE scaling) | Works mechanically. Retrieval quality degrades, especially for middle positions. Speed unchanged (KV cache still grows linearly). |
| Switch from a RoPE model to an ALiBi model | Different extrapolation behavior. Better natural extension but recency-biased – poor at retrieving distant information. |
| Apply YaRN to a base RoPE model | Better extension quality than naive scaling, but still inferior to natively trained long context. Community fine-tunes using YaRN can be good. |
| Use a model trained at 128K instead of extending an 8K model | Much better quality at long context. No extension artifacts. But: KV cache cost is the same either way – you're paying for context length regardless of how the model handles positions. |

### ⚠️ Common Traps

> **Trap 1: "RoPE scaling means I can use any context length."**
> The model won't crash, but quality degrades progressively. Scaling extends the mechanical limit, not the quality limit. A model trained at 8K and scaled to 128K will perform noticeably worse at 128K than a model natively trained at 128K.
>
> **Trap 2: "ALiBi models handle infinite context."**
> They handle *arbitrary positions* mechanically, but the linear bias means performance on long-range retrieval tasks is poor. "Handles" and "handles well" are different.
>
> **Trap 3: "I should always use the maximum context the model supports."**
> You pay in KV cache memory (Section 1A.4), prefill latency (longer prompts take longer to process), and potentially quality degradation (lost in the middle, extension artifacts). Use only the context you actually need.

---

## 1A.7 🟡 Speculative Decoding Compatibility

> **Scope:** This section explains *what* speculative decoding is and *why* model compatibility matters. Implementation details, engine support, and configuration live in Section 4.7.

### The Speed Problem It Solves

Token generation (decoding) is memory-bandwidth-bound: each token requires reading model weights from memory, one token at a time (see Section 0.2). On the Spark with 273 GB/s bandwidth, this creates a hard speed ceiling. A 70B model at FP8 reads ~70 GB per token, limiting theoretical throughput to a few tokens per second before real-world overhead.

Speculative decoding attacks this bottleneck by changing the economics of generation. Instead of generating one token at a time with the large model, it works in two stages:

1. A small, fast **draft model** (e.g., 8B parameters) generates several candidate tokens quickly. Because it's small, it reads less data per token and runs much faster.
2. The large **target model** (e.g., 70B parameters) **verifies** all candidate tokens in a single forward pass. Verification of N tokens is nearly as fast as generating 1 token, because the target model processes all candidates in parallel.

If the draft model guessed correctly (which happens frequently for predictable text), the target model confirms multiple tokens in the time it would normally take to generate one. If the draft guessed wrong, the target model corrects from the first wrong token and the process restarts from there.

The net effect: 1.5–3× speedup on decode, with **no quality degradation** – the output distribution is mathematically identical to what the target model would produce alone. The draft model's guesses are either confirmed or rejected; they never pollute the final output.

### Why This Is an Architecture Topic

Speculative decoding requires a compatible draft-target pair. Not every combination works:

**Vocabulary match:** Draft and target model must share the same tokenizer and vocabulary. If they tokenize text differently, the draft model's token predictions can't be verified by the target model. This is a hard requirement – mismatched tokenizers mean speculative decoding cannot work at all.

**Distribution alignment:** The draft model must be "close enough" to the target model's output distribution that its guesses are frequently accepted. If the draft model's predictions are consistently wrong, the acceptance rate drops and speculative decoding provides no speedup – possibly even a slowdown due to verification overhead. Same-family models (e.g., Llama 8B drafting for Llama 70B) typically achieve good alignment.

**Architectural compatibility:** Some engine implementations require structural similarities between draft and target models (same model family, similar layer organization). This varies by engine.

### Compatible Pairs

| Target Model | Draft Model | Compatible? | Notes |
|-------------|-------------|-------------|-------|
| Llama 3.1 70B | Llama 3.1 8B | ✅ | Same family, same tokenizer. Best case. |
| Qwen 2.5 32B | Qwen 2.5 1.5B | ✅ | Same family, same tokenizer. |
| Llama 3.1 70B | Qwen 2.5 1.5B | ❌ | Different tokenizer families. Won't work. |
| Mixtral 8×7B | Mistral 7B | ✅ | Same Mistral tokenizer. Good pair. |
| DeepSeek-R1 (MoE + MLA) | (limited options) | ⚠️ | MoE routing + MLA compression make pairing complex. |

### MoE and MLA Complications

MoE models add complexity to speculative decoding because the draft model's predictions may not align well with the target model's expert routing decisions. Even if the token prediction is similar, the internal routing path differs, which can reduce acceptance rates.

MLA adds further difficulty: the draft model would need to produce predictions compatible with the target's compressed KV representation, which is non-trivial. As of early 2025, speculative decoding support for MoE/MLA models is an active research area with limited production-ready implementations.

### Spark Relevance

The Spark's bandwidth bottleneck (273 GB/s – see Section 0.2) makes speculative decoding especially attractive. It directly addresses the #1 speed limitation of the platform: slow sequential token generation. A 2× speedup on decode changes a 15 tok/s model into a 30 tok/s model – the difference between "tolerable" and "comfortable."

The memory cost is manageable: both draft and target must fit in memory simultaneously. Llama 70B at FP8 (~70 GB) + Llama 8B at FP8 (~8 GB) = ~78 GB – well within the Spark's 128 GB, with plenty of headroom for KV caches of both models.

For Spark users, speculative decoding is one of the most impactful optimizations available. → Section 4.7 for implementation details and engine support.

### If I Change X, What Happens to Y?

| Change | Effect on DGX Spark |
|--------|-------------------|
| Enable speculative decoding with a matching draft model | 1.5–3× decode speedup (acceptance rate dependent). Memory cost: draft model weights + draft KV cache. Quality: identical to target-only generation. |
| Use a mismatched draft model (different family) | Won't work if tokenizers differ. If tokenizers happen to match but distributions don't, low acceptance rate → possibly slower than baseline. |
| Use a very small draft model (1.5B for a 70B target) | Faster drafting but potentially lower acceptance rate. Trade-off: draft speed vs. guess quality. |
| Try speculative decoding with MoE/MLA target | Limited support. May not be available in your engine. Check before planning around it. |

---

## 1A.8 ⚪ Tokenizer Design

> **Scope:** Brief overview. Why tokenizers differ, why it matters for context cost. Not a deep dive.

### What a Tokenizer Does

Before the model can process text, it must be converted into numbers. The tokenizer splits input text into **tokens** – subword units that the model can work with. The word "unhappiness" might become one token, two tokens ("un" + "happiness"), or three tokens, depending on the tokenizer's vocabulary.

The tokenizer is baked into the model at training time. You cannot change it, swap it, or adjust it. Every model comes with exactly one tokenizer, and all text passes through it before the model sees anything.

### Why It Matters for Context

Different tokenizers produce different token counts for the same text. This directly affects your context budget: if your tokenizer is inefficient for your language, you "spend" more tokens to represent the same content, and your effective context window shrinks.

**Language efficiency varies significantly:**

- **English:** Typically 3–5 characters per token. Well-optimized across most modern tokenizers. *(Rule-of-thumb)*
- **German, French, Spanish:** Typically 2–4 characters per token. Slightly less efficient than English due to longer words and morphological complexity. *(Rule-of-thumb)*
- **Chinese, Japanese, Korean:** Varies dramatically by tokenizer. Older tokenizers (small vocabulary) may encode a single Chinese character as 2–3 tokens. Modern tokenizers with large vocabularies (Llama 3's 128K vocab, Qwen's 152K vocab) handle CJK much more efficiently – often 1–2 characters per token. *(Rule-of-thumb)*
- **Code:** Code-optimized tokenizers (used in StarCoder, Code Llama) encode common programming keywords and patterns as single tokens. A code file might be 20–30% fewer tokens on a code-optimized tokenizer compared to a general-purpose one. *(Rule-of-thumb)*

The practical consequence: a model with a "128K context window" holds different amounts of actual text depending on its tokenizer and your language. 128K tokens of English text is roughly 96,000 words. 128K tokens of Chinese text might be significantly fewer characters if the tokenizer is inefficient for Chinese.

### Practical Impact

The general rule of thumb for English: **1 token ≈ 4 characters ≈ 0.75 words.** *(Rule-of-thumb)*

For non-English or mixed-language workloads, this approximation can be significantly off. Always test with the actual tokenizer if context budget matters for your use case. Most model repositories include a tokenizer you can test against your specific input data.

### Tokenizer Families

| Tokenizer Type | Used By | Vocabulary Size | Notes |
|---------------|---------|-----------------|-------|
| BPE (tiktoken-style) | Llama 3/3.1 | 128K tokens | Large vocab, strong multilingual and code coverage |
| SentencePiece BPE (32K) | Llama 2, Mistral, Mixtral | 32K tokens | Smaller vocab, less efficient on non-English and code |
| BPE (Qwen-custom) | Qwen 2/2.5 | 152K tokens | Very large vocab, excellent multilingual + code efficiency |

*(From source: respective model cards and tokenizer configs on Hugging Face)*

Larger vocabularies generally mean better efficiency (more text patterns encoded as single tokens), but they also slightly increase the model's embedding layer size. For practical purposes, the vocabulary size difference is a minor contributor to model size and a meaningful contributor to context efficiency.

---

## Memory Budget Worksheet – "Can I Run This Configuration?"

This worksheet ties together everything from this section into a single practical tool. Fill it in for any model + configuration combination to estimate total memory consumption on the Spark.

### The Template

```
MEMORY BUDGET WORKSHEET – DGX Spark (128 GB)
═══════════════════════════════════════════════════

1. MODEL WEIGHTS
   Model: _______________
   Parameters: _____ B
   Precision: _____
   Weight Footprint: _____ GB    (parameters × bytes_per_param)

2. KV CACHE (per user)
   Attention Type: GQA / MLA / MHA
   Layers: _____
   KV Heads: _____  (or latent dim for MLA: _____)
   Head Dim: _____
   KV Precision: _____
   Context Length: _____ K tokens

   KV per User (baseline): _____ GB
     (formula: 2 × layers × kv_heads × head_dim × context × bytes)

3. CONCURRENCY
   Concurrent Users: _____
   Total KV Cache: _____ GB    (KV per user × concurrent users)

4. OVERHEAD
   Engine Workspace: _____ GB  (estimate 2–5 GB)
   Fragmentation Buffer: 15 GB (minimum recommended)

═══════════════════════════════════════════════════
   TOTAL REQUIRED: _____ GB
   AVAILABLE:      128 GB
   HEADROOM:       _____ GB   (positive = go, negative = won't run well)
═══════════════════════════════════════════════════
```

### Worked Example: Qwen 2.5 32B at FP8, 32K Context, 2 Concurrent Users

```
MEMORY BUDGET WORKSHEET – DGX Spark (128 GB)
═══════════════════════════════════════════════════

1. MODEL WEIGHTS
   Model: Qwen 2.5 32B
   Parameters: 32B
   Precision: FP8 (1 byte)
   Weight Footprint: ~32 GB

2. KV CACHE (per user)
   Attention Type: GQA
   Layers: 64
   KV Heads: 8
   Head Dim: 128
   KV Precision: FP16 (2 bytes)
   Context Length: 32K tokens

   KV per User (baseline):
     2 × 64 × 8 × 128 × 32,768 × 2 = 8,589,934,592 bytes ≈ 8.0 GB

3. CONCURRENCY
   Concurrent Users: 2
   Total KV Cache: 8.0 × 2 = ~16.0 GB

4. OVERHEAD
   Engine Workspace: ~3 GB (estimate)
   Fragmentation Buffer: 15 GB

═══════════════════════════════════════════════════
   TOTAL REQUIRED: 32 + 16 + 3 + 15 = ~66 GB
   AVAILABLE:      128 GB
   HEADROOM:       ~62 GB  ✅ Very comfortable.
═══════════════════════════════════════════════════
```

This configuration leaves 62 GB of headroom – enough to add more concurrent users, extend context, or run background processes. This is the Spark sweet spot: a capable model, reasonable context, moderate concurrency, and plenty of room to breathe.

For comparison, the same worksheet for Llama 70B at FP8, 32K context, 4 concurrent users would show a total of ~113 GB + overhead – leaving essentially no headroom. That configuration works in single-user testing but becomes fragile in production.

→ Section 0.1 for the Master Decision Table ("can I run this model at all?"). This worksheet answers the next question: "can I run it at *this context length with this concurrency* without degrading?"

---

## How 1A1 and 1A2 Connect

Section 1A1 described the model's architecture: Dense vs. MoE (which determines weight footprint and bandwidth behavior) and attention variants (which determine KV cache growth rate). Section 1A2 showed the operational consequence of those architectural choices in memory.

The connection flows in one direction:

```
Architecture (1A1) → determines → Memory Behavior (1A2)
Dense/MoE         → determines → Weight footprint (fixed cost)
GQA/MLA           → determines → KV cache growth (variable cost)
```

Neither is configurable. But together they determine the **memory profile** of the model – the shape of its demands on your Spark's 128 GB pool. The next time you evaluate a model, you now have two lenses:

1. **What is it?** (1A1) Dense or MoE? GQA or MLA? How many layers, how many KV heads?
2. **What will it cost to run?** (1A2) How much memory for weights? How much for KV cache at my target context? Can I afford the concurrency I need?

These questions are independent of training paradigm (Section 1B), specialization (Section 1C), and quantization (Section 1D) – all of which add further dimensions to the model selection decision.

---

## Platform Adaptation Notes

### For Consumer GPU Users (RTX 3090 / 4090 / 5090)

- **VRAM is your hard wall.** Unlike the Spark's unified memory with soft degradation, discrete GPU VRAM has a hard OOM boundary. The KV cache calculations in this section apply directly – when model weights + KV cache exceed VRAM, the process crashes.
- **KV cache is even more critical** at 24–32 GB VRAM. A 7B model at FP16 (~14 GB) leaves only 10–18 GB for KV cache on an RTX 4090. At FP16 KV precision, that's roughly 32K context maximum before OOM. KV cache quantization (FP8) is strongly recommended.
- **Concurrency is essentially impossible** on a single consumer GPU running a 30B+ model. One user saturates VRAM.
- **PagedAttention is your friend.** On tight VRAM, static KV allocation is extremely wasteful. Use vLLM or SGLang.

### For Apple Silicon Users (M2/M3/M4 Ultra)

- **Similar unified memory model** to the Spark. The same concepts apply: memory budget is one pool, degradation is gradual.
- **Higher bandwidth** (~400–800 GB/s vs. Spark's 273 GB/s) means faster decode, but the KV cache size is the same – bandwidth doesn't change storage requirements.
- **No FP8 KV cache acceleration.** KV cache is typically stored in FP16. Plan accordingly – the FP8 KV savings described in this section may not be available without software workarounds via llama.cpp or MLX.
- **MLA support** depends on llama.cpp/MLX implementation. Verify before relying on MLA memory savings for capacity planning.

---

*Section Status: Content Draft v0.2 (reviewed by ChatGPT + Gemini, fixes applied)*
*Reference Platform: NVIDIA DGX Spark*
*Preceded by: LIFM_Part_I_Section_1A1_Compute_Architecture.md*
*Continues in: LIFM_Part_I_Section_1B_Training_Paradigm.md (planned)*
