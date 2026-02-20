# Part I – Section 3A.2: Context & Runtime Memory
## "What It Costs to Run"

> **Guiding Principle:** *If I change X in my context or memory configuration, what happens to Y in my performance?*
> **Reference Platform:** NVIDIA DGX Spark (GB10 Grace Blackwell Superchip)
> **Depends on:** Section 2 (Hardware Layer), Section 3A.1 ("What It IS and What It Weighs")
> **Continues in:** Section 3B (Training Paradigm)

```
Last verified: 2026-02-13
Verification scope: KV-cache formulas, interleaved attention math (Gemma 3, Llama 4 Scout), Qwen3 config values, PagedAttention defaults, memory allocation behavior, precision asymmetry (attention vs. FFN), MLA decompression trade-off, "lost in the middle" current research status (RULER V2 2025)
Version: v0.9.4
Changes from v0.9.3:
  - Reduced "fits vs runs well" from 4× to 2× (Unified Memory + Concurrency)
  - Made prefill O(n²) vs decode O(n) explicit
  - Made activation scaling during prefill explicit
  - Marked >128 GB concurrency values as scaling illustration
  - Added chart assumption disclaimer (FP8, single user)
  - Added system prompt tax note in concurrency section
  - Added 1-sentence explanation for 15 GB fragmentation buffer
  - Shortened Trap 4 to reference Rule 3
  - Added iRoPE architectural caveat
  - Added unified memory forward-pointer to Section 2
```

---

## Why This Section Exists

Section 3A.1 ("What It IS and What It Weighs") explained what the model **is** — its fixed architectural properties. This section explains what happens when that architecture starts **working**: consuming memory, growing state, and competing for the same 128 GB that holds its weights.

> **Model weights are a fixed cost.** Known before you start, unchanged during a conversation.
> **Context is a variable cost.** It grows with every token, multiplies with every concurrent user, and is the dominant reason systems run out of headroom.
> **The KV cache is how that variable cost manifests in memory.**

> **⚡ Spark Note: Unified Memory**
>
> On the DGX Spark, "memory budget" is one unified 128 GB pool shared between CPU and GPU — **shared bandwidth (273 GB/s) and shared capacity.** Unlike discrete GPUs with hard VRAM limits, unified memory avoids hard OOM but **degrades performance** as pressure rises — through bandwidth contention, memory migration between CPU and GPU partitions, and increased page fault overhead. *(→ Section 2.1 for unified memory behavior; Section 2.2 for bandwidth mechanics.)*
>
> Throughout this section, "fits" means "loads into memory." "Runs well" means "fits with enough headroom for stable performance." These are different conditions.

---

## Capacity Planning Rules

These rules apply to every calculation in this section. Stated once here, not repeated.

> **Rule 1: The Formula is a Floor.**
> The baseline KV formula gives the theoretical minimum. Real allocation includes engine overhead, alignment padding, and metadata. Actual consumption is typically 10–30% above baseline. *(Rule-of-thumb)*
>
> **Rule 2: Keep ≥15 GB Headroom.**
> This is a conservative stability margin for production-style concurrency on the Spark, not a physical constant. The buffer covers OS overhead, Python garbage collection lag, and PyTorch allocator fragmentation. Below this threshold, performance degrades unpredictably — latency spikes, throughput drops, and in extreme cases the Linux OOM killer terminates the engine process.
>
> **Rule 3: Context = Input + Max Output.**
> The KV cache grows during generation, not just during prompt processing. Plan for the end of generation, not the start of the prompt. A 30K prompt with `max_new_tokens=2048` needs KV capacity for 32K tokens.
>
> **Rule 4: Memory Capacity ≠ Usable Performance.**
> "It fits in 128 GB" and "it runs well" are different claims. Memory capacity allows concurrency; memory bandwidth (273 GB/s shared) limits per-user throughput. *(→ Section 2.2 for bandwidth mechanics.)*

---

## 3A.2.1 🔴 Context Window Design (Trained vs. Extended vs. Usable)

> **Scope:** This section explains *what* context window means and *why* the distinction between trained, extended, and usable context matters. Configuration of context length lives in Section 7A.2.

### The Three Context Lengths

When a model card says "128K context," it's telling you one number where three different numbers matter.

**Trained context length** is the maximum sequence length the model saw during pretraining — its "native comfort zone." Within this range, it performs as benchmarks promise.

| Model | Trained Context | Source |
|-------|----------------|--------|
| Llama 3.3 70B | 128K | *(From source: Meta Llama 3 model card, Jul 2024)* |
| Qwen3 32B | 32K native, 131K w/ YaRN | *(From source: Qwen3 model card, May 2025)* |
| Qwen3-30B-A3B | 32K native, 262K w/ DCA | *(From source: Qwen3-30B-A3B model card, May 2025)* |
| Gemma 3 27B | 128K | *(From source: Google Gemma 3 tech report, Mar 2025)* |
| Llama 4 Scout | 10M (architecture), ~256K–384K (Spark-realistic) | *(From source: Meta Llama 4 blog, Apr 2025)* |
| Phi-4 14B | 16K | *(From source: Microsoft Phi-4 technical report, Dec 2024)* |

> ⚠️ Trained context varies by variant, release, and fine-tune. **Always verify per model card.**

**Extended context length** is the maximum length achievable via positional encoding extensions (RoPE scaling, YaRN — see Section 3A.5). Quality degrades progressively beyond the trained horizon.

**Usable context length** is determined by the memory budget: model weights + KV cache + overhead must fit within 128 GB with reasonable headroom. On the Spark, this is often the binding constraint — not the model's capability but your system's capacity.

```
Trained ≤ Extended ≤ Model Maximum
                         ↑
         But: Usable ≤ min(Model Maximum, Hardware Capacity)
```

### "Lost in the Middle" — Still a Factor

Even within the trained context, LLMs retrieve information placed at the **beginning and end** more reliably than information in the **middle**. *(From source: "Lost in the Middle", Liu et al., 2023)*

Current-generation models (Llama 3.3, Qwen3, Gemma 3) have measurably reduced this effect through targeted training — simple needle-in-a-haystack retrieval is largely solved. However, NVIDIA's RULER V2 benchmark (2025) shows that more complex retrieval and reasoning tasks still degrade significantly with context length, even for frontier models. The U-shaped attention pattern is diminished but not eliminated. *(From source: RULER V2, Hsieh et al., 2025; "Found in the Middle", NAACL 2025)* *(🗓 Snapshot 2026-Q1)*

**Practical implication:** For critical retrieval in RAG pipelines or long document analysis, position-aware prompt construction still matters. Don't assume a 128K model uses all positions equally — test retrieval quality at your target context length.

### Context Length ≠ Intelligence

Context length determines how much input the model can see — not how well it reasons. Reasoning quality comes from training-time capacity *(→ Section 3B)*. A long context window is an inference-time cost, not a training-time capability.

### If I Change X, What Happens to Y?

| Change | Effect on DGX Spark |
|--------|-------------------|
| Use 32K context instead of 8K | KV cache grows 4× → less memory for concurrency or model size. Quality within trained range: unchanged. |
| Use 128K context on a model trained at 128K | Maximum information input, maximum KV cache cost. Verify headroom before committing. |
| Extend beyond trained length (e.g., 32K→131K via YaRN) | Works mechanically, but retrieval quality degrades. Test with NIAH before trusting. |
| Fill the entire context window | Slower prefill, larger KV cache, potential quality degradation in the middle. Only fill what you need. |

### ⚠️ Common Traps

> **Trap 1: "The model card says 128K, so I can use 128K."**
> Only if you have the memory headroom. See 3A.2.2 for the math.
>
> **Trap 2: "Longer context = better results."**
> Only if the additional context is relevant. The model attends to everything, including the irrelevant parts.
>
> **Trap 3: "I extended context to 131K and it works fine."**
> Did you test *retrieval* from the extended range, or just whether the model ran without crashing? Use NIAH or RULER tests to verify actual retrieval quality.

---

## 3A.2.2 🔴 KV Cache — The Hidden Memory Consumer

> **Scope:** This section explains *what* the KV cache is, *how* to calculate its memory cost, and *why* it dominates memory planning. Engine-specific KV cache management is covered at the end. Context length configuration lives in Section 7A.2.

### What the KV Cache Is

During text generation, the model stores the intermediate Key and Value tensors from all previous tokens to avoid recomputing attention from scratch. This is the KV cache: one Key vector and one Value vector per token, per layer, per KV head.

Section 3A.1 explained *why* different attention variants (MHA, GQA, MLA) affect the number of KV heads. This section focuses on the practical consequence: **how much memory that storage costs.**

The KV cache has three properties that make it the most important variable in memory planning:

1. **It grows linearly with context.** At 8K tokens it might be manageable; at 128K it can exceed the model weights themselves.
2. **It multiplies with concurrency.** Each active conversation maintains its own independent KV cache.
3. **It's invisible until it's a problem.** Unlike model weights (known, fixed), KV cache size depends on runtime behavior.

### Prefill vs. Decode: Two Different Memory Profiles

The KV cache is persistent — it accumulates during the conversation and stays in memory. But **activations** (the intermediate tensors computed during the forward pass) are ephemeral — allocated during computation and released afterward.

This distinction matters because prefill and decode have fundamentally different memory profiles:

**Prefill** (processing the input prompt) is **compute-bound** with **O(n²) attention cost** and creates a transient activation spike. For a 32K prompt, the model computes attention across all 32K × 32K token pairs, generating large intermediate activation tensors that **scale with sequence length**. These activations are temporary — discarded after the KV cache is populated. This is why a long prompt can cause a brief memory spike even when the steady-state KV cache fits comfortably, and why 128K prompts are dramatically slower than 8K prompts even on hardware with ample memory.

**Decode** (generating output tokens) is **bandwidth-bound** with **O(n) attention cost per step** and creates persistent KV growth. Each new token attends to all previous tokens (one new row of attention), adds one KV entry per layer, and the cache grows monotonically. The per-step activation footprint is small (single token), but the engine must read the entire KV cache for every generated token — making decode throughput a function of memory bandwidth, not compute.

The "Engine Workspace" line in the memory budget (2–5 GB) covers activations, scheduling state, and CUDA graphs. For most Spark workloads this estimate holds, but **very long prefills (100K+ tokens) can spike activation memory temporarily above this range.** If you're loading massive documents, ensure headroom accounts for the prefill spike, not just steady-state decode.

### The Baseline KV Cache Formula (GQA Models)

For models using standard GQA attention — the vast majority you'll encounter:

```
KV Cache (bytes) = 2 × n_layers × n_kv_heads × head_dim × context_length × bytes_per_value
```

Where `context_length = input_tokens + max_output_tokens` (see Capacity Planning Rule 3).

| Variable | Meaning | Where to Find It |
|----------|---------|-----------------|
| 2 | Keys + Values (both stored) | Constant |
| n_layers | Number of transformer layers | config.json (`num_hidden_layers`) |
| n_kv_heads | Number of KV heads (reduced by GQA) | config.json (`num_key_value_heads`) |
| head_dim | Dimension per attention head (typically 128) | config.json (`head_dim` — read directly, do not derive) |
| context_length | Input + max output tokens | Your configuration / actual usage |
| bytes_per_value | Precision of KV cache storage (FP16 = 2, FP8 = 1) | Engine setting |

**Critical note:** KV cache precision can differ from model weight precision. Many engines store KV at FP16 even when weights are at NVFP4. Don't assume they match. *(→ "KV Cache Quantization" below.)*

### Worked Examples: GQA Models on the Spark

**Standard precision: NVFP4 weights (0.56 bytes/param) with FP8 KV cache (1 byte/value).**

#### Example 1: Qwen3 32B (Dense, GQA) — The Spark Sweet Spot

Configuration: 64 layers, 8 KV heads, head_dim 128. *(From source: Qwen/Qwen3-32B config.json, HuggingFace)*

Per-token KV: FP8: 2 × 64 × 8 × 128 × 1 = 131,072 bytes ≈ **0.13 MB/token**

| Context | KV (FP8) | KV (FP16) | + Weights (~18 GB) | Total (FP8 KV) | Headroom |
|---------|----------|-----------|-------------------|----------------|----------|
| 8K | ~1.1 GB | ~2.1 GB | 18 GB | ~19 GB | ~109 GB ✅ |
| 32K | ~4.2 GB | ~8.4 GB | 18 GB | ~22 GB | ~106 GB ✅ |
| 128K | ~16.8 GB | ~33.6 GB | 18 GB | ~35 GB | ~93 GB ✅ |

Even at 128K with FP8 KV, the total is ~35 GB — leaving over 90 GB headroom.

#### Example 2: Llama 3.3 70B (Dense, GQA)

Configuration: 80 layers, 8 KV heads, head_dim 128. *(From source: Meta Llama 3 model card, Jul 2024)*

Per-token KV: FP8: 2 × 80 × 8 × 128 × 1 = 163,840 bytes ≈ **0.16 MB/token**

| Context | KV (FP8) | KV (FP16) | + Weights (~39 GB) | Total (FP8 KV) | Headroom |
|---------|----------|-----------|-------------------|----------------|----------|
| 8K | ~1.3 GB | ~2.7 GB | 39 GB | ~40 GB | ~88 GB ✅ |
| 32K | ~5.4 GB | ~10.7 GB | 39 GB | ~44 GB | ~84 GB ✅ |
| 128K | ~21.5 GB | ~42.9 GB | 39 GB | ~61 GB | ~67 GB ✅ |

At NVFP4 + FP8 KV, even Llama 70B at 128K is comfortable. The same model at FP8 weights (~70 GB) + FP16 KV at 128K would total ~113 GB — barely fitting. **NVFP4 fundamentally changes the Spark's operating envelope.**

#### Example 3: Qwen3-30B-A3B (MoE, GQA)

Configuration: 48 layers, 4 KV heads, head_dim 128. *(From source: Qwen/Qwen3-30B-A3B config.json, HuggingFace)*

Per-token KV: FP8: 2 × 48 × 4 × 128 × 1 = 49,152 bytes ≈ **0.05 MB/token**

| Context | KV (FP8) | KV (FP16) | + Weights (~17 GB) | Total (FP8 KV) | Headroom |
|---------|----------|-----------|-------------------|----------------|----------|
| 8K | ~0.4 GB | ~0.8 GB | 17 GB | ~17 GB | ~111 GB ✅ |
| 32K | ~1.6 GB | ~3.1 GB | 17 GB | ~19 GB | ~109 GB ✅ |
| 262K | ~12.6 GB | ~25.2 GB | 17 GB | ~30 GB | ~98 GB ✅ |

Only 4 KV heads and 48 layers — massive headroom even at 262K extended context.

### The Concurrency Multiplier

KV cache is allocated **per active conversation.** This is the number one reason local inference setups fail unexpectedly.

**Llama 3.3 70B at NVFP4 (~39 GB weights), FP8 KV cache:**

| Context | 1 User | 4 Users | 8 Users | 16 Users |
|---------|--------|---------|---------|----------|
| **8K** | ~40 GB (88 free) ✅ | ~44 GB (84 free) ✅ | ~50 GB (78 free) ✅ | ~61 GB (67 free) ✅ |
| **32K** | ~44 GB (84 free) ✅ | ~61 GB (67 free) ✅ | ~82 GB (46 free) ✅ | ~125 GB (3 free) ⚠️ |
| **128K** | ~61 GB (67 free) ✅ | ~125 GB (3 free) ⚠️ | ~211 GB ❌ | ❌ |

*(Values exceeding 128 GB are shown for scaling illustration — these configurations cannot run on the Spark.)*

**Context length × concurrent users is the real constraint, not either factor alone.** 1 user × 128K = same KV as 16 users × 8K.

> ⚠️ **Bandwidth vs. Capacity**
>
> The table shows memory *capacity* only. Even where memory fits, **per-user throughput drops with concurrency** because the Spark's 273 GB/s bus is shared. A configuration that "fits" at 16 users may deliver unusable latency. *(→ Section 2.2.)*

The comfortable operating region for Llama 70B on the Spark: roughly **1–4 users at 128K, up to 8–16 users at 32K (bandwidth-dependent), or 30+ users at 8K.** Note that engines may batch requests across users, altering effective memory and bandwidth behavior. *(→ Section 6/7.)*

**System Prompt Tax:** A heavy system prompt (e.g., 5K tokens of instructions) reduces the available context ceiling for every concurrent user. With prefix caching enabled, the KV cost for the shared prefix is paid once in memory — but the per-user budget for conversation content shrinks accordingly. Factor this into your concurrency planning.

**Prompt Caching:** When multiple requests share a common prefix (e.g., system prompt), engines can deduplicate KV for that prefix. TRT-LLM: `enableBlockReuse=true` by default. vLLM: prefix caching via PagedAttention block manager. *(→ Section 7A.4 for configuration.)*

### The Rule-of-Thumb Lookup Table

NVFP4 weights, FP8 KV cache — the standard Spark configuration. All values are **baseline estimates.**

| Model | Type | KV Heads | Layers | Per 1K (FP8) | 8K | 32K | 128K |
|-------|------|----------|--------|-------------|-----|------|------|
| Qwen3 8B | Dense | 8 | 36 | ~74 KB | ~0.6 GB | ~2.4 GB | ~9.4 GB |
| Qwen3 14B | Dense | 8 | 40 | ~82 KB | ~0.7 GB | ~2.6 GB | ~10.5 GB |
| Qwen3 32B | Dense | 8 | 64 | ~131 KB | ~1.1 GB | ~4.2 GB | ~16.8 GB |
| Llama 3.3 70B | Dense | 8 | 80 | ~164 KB | ~1.3 GB | ~5.4 GB | ~21.5 GB |
| Qwen3-30B-A3B | MoE | 4 | 48 | ~49 KB | ~0.4 GB | ~1.6 GB | ~6.3 GB |

*(All Rule-of-thumb. Derived from baseline formula at FP8, head_dim 128. From source: respective config.json files on HuggingFace.)*

> **How to use:** Find your model, multiply "per 1K" by your context length in thousands (remember: context = input + output), then multiply by concurrent users. Add weights (params × 0.56). Add ~15 GB headroom + engine overhead.

### Interleaved Attention: The KV Cache Game Changer

Models with **interleaved attention** (Section 3A.1) store full KV only for a fraction of their layers — dramatically reducing the cache for long contexts.

#### Gemma 3 27B: 5:1 Local/Global Interleaving

62 layers total, ~52 local (sliding window 1,024 tokens), ~10 global. 16 KV heads, head_dim 128. *(From source: Gemma 3 tech report, arXiv 2503.19786; config.json on HuggingFace)*

```
KV_global = 10 × 2 × 16 × 128 × N × b       (scales with context)
KV_local  = 52 × 2 × 16 × 128 × min(N, 1024) × b  (capped at window)
```

At long context, only ~10 of 62 layers scale with N. The 52 local layers contribute a fixed ~213 MB (FP8).

| Context | KV Global (FP8) | KV Local (FP8, capped) | KV Total | vs. All-Global |
|---------|-----------------|----------------------|----------|---------------|
| 8K | ~328 MB | ~213 MB | ~541 MB | ~3.3 GB → **6× reduction** |
| 32K | ~1.3 GB | ~213 MB | ~1.5 GB | ~13.1 GB → **9× reduction** |
| 128K | ~5.2 GB | ~213 MB | ~5.4 GB | ~52.4 GB → **10× reduction** |

*(Rule-of-thumb. FP8, head_dim 128, 16 KV heads.)*

#### Llama 4 Scout: 3:1 Chunked/Global Interleaving

48 layers total, 36 chunked (RoPE, chunk 8,192 tokens), 12 global (NoPE). 8 KV heads, head_dim 128. *(From source: Meta Llama 4 blog, Apr 2025; config.json)*

```
KV_global  = 12 × 2 × 8 × 128 × N × b           (scales with context)
KV_chunked = 36 × 2 × 8 × 128 × min(N, 8192) × b (capped at chunk)
```

| Context | KV Global (FP8) | KV Chunked (FP8, capped) | KV Total | vs. All-Global |
|---------|-----------------|-------------------------|----------|---------------|
| 8K | ~197 MB | ~590 MB | ~787 MB | same (N ≈ chunk) |
| 32K | ~787 MB | ~590 MB | ~1.4 GB | ~3.1 GB → **2.3×** |
| 128K | ~3.1 GB | ~590 MB | ~3.7 GB | ~12.6 GB → **3.4×** |
| 256K | ~6.3 GB | ~590 MB | ~6.9 GB | ~25.2 GB → **3.7×** |
| 384K | ~9.4 GB | ~590 MB | ~10 GB | ~37.7 GB → **3.8×** |

Combined with NVFP4 weights (~61 GB), at 256K: ~73 GB total. At 384K: ~76 GB. This confirms the ~256K–384K Spark-realistic estimate from 3A.1.

#### Key Insight: Why Interleaving Matters More Than KV-Head Count

| Optimization | KV Reduction at 128K | Mechanism |
|---|---|---|
| GQA (8 KV heads vs. 64 MHA) | ~8× | Constant factor, all layers |
| Gemma 3 interleaving (5:1) | ~10× vs. all-global | Only 1/6 of layers grow with N |
| Llama 4 interleaving (3:1) | ~3.4× vs. all-global | Only 1/4 of layers grow with N |
| MLA (DeepSeek, latent compression) | ~20–50× vs. MHA | Compression per layer |

These optimizations stack: Llama 4 uses GQA *and* interleaving. DeepSeek uses MLA *and* could add interleaving.

### MLA: The KV Cache Special Case

DeepSeek models use **Multi-head Latent Attention (MLA)** — compressing the KV representation into a low-dimensional latent vector instead of full K/V per head. With DeepSeek-V3/R1 deployed at scale, MLA is the dominant frontier-tier attention mechanism, while GQA remains the mainstream standard. *(🗓 Snapshot 2026-Q1)* For the architectural mechanism, see Section 3A.1.

**Memory impact:** DeepSeek-V3 stores 576 elements per layer per token (latent dim 512 + 64 RoPE), vs. 12,288 for full KV — roughly 24× compression. At 128K context (FP8), estimated KV cache is ~4–5 GB, comparable to interleaved GQA models like Gemma 3. *(From source: DeepSeek-V3 technical report, Dec 2024. Treat as sizing guide.)*

> ⚠️ **MLA Caveats**
>
> **Engine must support compressed KV.** If the engine decompresses MLA back to full KV matrices, savings are negated. vLLM has native MLA with FlashMLA/DeepGEMM kernels. TRT-LLM has preview MLA support (Hopper only). llama.cpp converts MLA → MHA internally. *(⏳ Verify.)*
>
> **Compute trade-off.** MLA saves memory but adds decompression FLOPs per token. On the Spark, this is a direct trade-off: VRAM headroom gained vs. decode latency added. Net win for memory-bound workloads (long context, high concurrency); overhead proportionally larger for compute-bound workloads (short context, single user). *(→ Section 6 for engine-specific characteristics.)*

### KV Cache Quantization

**FP8 KV cache:** Halves memory vs. FP16 with minimal quality impact. Recommended default on the Spark. Both vLLM and TRT-LLM support FP8 KV.

> ⚠️ **FP8 KV Stability Caveat:** `--kv-cache-dtype fp8` can cause instability with certain models on vLLM V1 — wrong outputs or crashes, particularly with Llama 4 and Qwen3-Next. Revert to FP16 KV and re-test if issues occur. *(From source: NVIDIA Developer Forums, Feb 2026. ⏳ Verify — version-specific.)*

**INT4/FP4 KV cache (emerging):** Quarters memory but can degrade retrieval quality. Not yet widely validated on Spark. *(⏳ Verify.)*

> **Precision Asymmetry: Why KV Quantization Needs More Care Than Weight Quantization**
>
> Attention is more precision-sensitive than FFN. The mechanism: attention computes softmax over dot products between queries and keys. Small errors in key values shift dot products, which softmax's exponential then amplifies — potentially redirecting attention to wrong tokens. FFN layers apply linear transformations where perturbations produce proportionally small changes. *(This is an intuitive explanation; the full mathematical treatment involves rank stability and spectral properties of the attention matrix. → Section 3D for complete quantization treatment.)*
>
> **Practical consequence:** Model weights at NVFP4 work well because they're static and calibrated. KV cache values are dynamic and uncalibrated. FP8 KV is safe; FP4 KV is risky for long-context retrieval. When pushing quantization boundaries, prioritize keeping KV precision at FP8 or above.

### Engine Memory Management on the Spark

As of early 2026, **both major engines use dynamic paged allocation by default.**

#### vLLM: PagedAttention

- `gpu_memory_utilization = 0.9` — reserves 90% of available memory. *(From source: vLLM documentation.)*
- `block_size = 16` tokens — fine-grained allocation, minimal waste on short conversations.
- KV cache is **not pre-allocated for max context.** Only allocates what's needed.

> ⚠️ **"Greedy allocation" note:** vLLM reserves the full `gpu_memory_utilization` fraction at startup as a KV cache pool. A 20B model (~11 GB) may show >100 GB "used" — this is pre-reserved capacity, not waste.

#### TensorRT-LLM: Pool-Based Paging

- `free_gpu_memory_fraction = 0.8` in `kv_cache_config` — allocates 80% of free memory (after weights) as KV pool. *(From source: TRT-LLM documentation.)*
- `tokens_per_block = 128` — larger blocks than vLLM, better compute efficiency but more internal fragmentation.
- `enableBlockReuse = true` by default — shared prefixes computed once.

> **Block-size fragmentation in practice:** A 2-token request ("Hello") on TRT-LLM allocates a 128-token block — 63× overhead per request. For workloads with many short agent-style pings, this fragmentation is measurable. vLLM's 16-token blocks waste far less on short sequences. For long conversations, the difference is negligible.

#### Comparison

| Dimension | vLLM | TRT-LLM |
|-----------|------|---------|
| **Block size** | 16 tokens | 128 tokens |
| **Default memory fraction** | 0.9 | 0.8 |
| **Prefix caching** | Supported | On by default |
| **Short conversation efficiency** | Better | More fragmentation |
| **"Does it fit?" behavior** | Generous | More conservative |

> **Key takeaway:** Both engines use dynamic paging. The practical question is: how much memory did the engine reserve for KV, and is that enough for your concurrency × context? Adjust `gpu_memory_utilization` (vLLM) or `free_gpu_memory_fraction` (TRT-LLM) if needed. How engines batch concurrent requests also affects KV fragmentation and compute profiles. *(→ Section 6/7 for batching behavior: continuous batching, speculative batching.)*

### If I Change X, What Happens to Y?

| Change | Effect on DGX Spark |
|--------|-------------------|
| Double context length (8K → 16K) | KV cache doubles per user. Linear growth. |
| Switch to MLA model (if engine supports compressed KV) | KV drops ~5–10×. Adds decompression compute — net win depends on workload. |
| Switch to interleaved model (Gemma 3, Llama 4) | At short context: similar. At 128K: 3–10× reduction. |
| Enable FP8 KV | KV halves vs. FP16. Minimal quality impact. Check stability. |
| Push KV to FP4 | KV quarters. Risk of attention quality degradation — test retrieval. |
| Add concurrent users (1 → 4) | KV quadruples. Per-user throughput also drops (bandwidth sharing). |
| Reduce weight precision (FP8 → NVFP4) | Weights nearly halve. KV unchanged. More headroom. |
| Enable prefix caching | Shared system prompts deduplicated. Saves KV proportional to shared prefix × users. |

### ⚠️ Common Traps

> **Trap 1: "KV cache is small, weights dominate."**
> At 128K context, KV for Llama 70B at FP8 (~21.5 GB) is over half the NVFP4 weight footprint (~39 GB). With multiple users, KV becomes dominant.
>
> **Trap 2: "KV precision = model precision."**
> No. Both engines can store KV at FP16 even when weights are NVFP4. Configure FP8 KV explicitly.
>
> **Trap 3: "MoE models have smaller KV cache."**
> Not inherently. KV depends on attention design and layer count, not on Dense vs. MoE. Qwen3-30B-A3B has small KV because of 4 KV heads and 48 layers — the GQA config, not the MoE architecture.
>
> **Trap 4: "I planned for my 30K prompt, so I'm fine."**
> See Capacity Planning Rule 3: Context = Input + Max Output. The KV cache grows during generation.
>
> **Trap 5: "16 users fit in memory, so I can serve 16 users."**
> Memory capacity and usable throughput are different constraints. *(→ Section 2.2.)*
>
> **Trap 6: "Interleaved attention saves memory at all context lengths."**
> Savings only kick in when context exceeds the local window. Gemma 3 (window 1,024): savings start immediately. Llama 4 Scout (chunk 8,192): savings only beyond 8K.
>
> **Trap 7: "I can quantize KV as aggressively as weights."**
> Attention is more precision-sensitive than FFN. FP8 KV is safe; FP4 KV risks degraded retrieval.

---

## 3A.2.3 🔴 Long-Context Extensions (RoPE, YaRN, ALiBi)

> **Scope:** This section explains *what* positional encoding extensions are, *why* they matter for context length decisions, and *how* they interact with context quality. These mechanisms are critical for orchestration decisions in later sections. Configuration of positional encoding parameters lives in Section 7A.2.

### Why Positional Encoding Matters

Transformers have no inherent sense of token order. Positional encodings give the model a way to distinguish "token at position 1" from "token at position 5000." The choice of method determines what happens when the model encounters positions beyond its training range.

### RoPE — Rotary Position Embeddings

RoPE is the dominant positional encoding in modern LLMs. *(From source: "RoFormer", Su et al., 2021)*

Instead of adding position information to the token embedding, RoPE **rotates** the embedding vector by an angle proportional to its position. When computing attention between two tokens, what matters is the *difference* in rotation angles — the *relative distance*, not absolute position. This relative-position property makes RoPE extensible.

**RoPE Scaling** multiplies all position indices by a factor < 1 before computing rotations. A model trained on 0–32K, scaled by 0.25, maps 0–131K onto the familiar rotation range. The trade-off: compressed position space → degraded retrieval quality at extended lengths.

### YaRN — Yet another RoPE extensioN

YaRN recognizes that not all rotation frequencies should be scaled equally. *(From source: "YaRN", Peng et al., 2023)*

RoPE uses different frequencies across dimensions — fast (fine positional detail) and slow (coarse position). Naive scaling compresses all equally. YaRN applies **frequency-aware scaling**: high-frequency components scaled less aggressively, low-frequency more. Result: better quality retention at extended lengths.

Qwen3 32B uses YaRN (32K → 131K). Qwen3-30B-A3B uses Dynamic Context Adjustment / DCA (32K → 262K). *(From source: Qwen3 model cards, May 2025.)*

### iRoPE — Interleaved RoPE (Llama 4)

iRoPE **mixes layers with RoPE and layers without positional encoding (NoPE)**. RoPE layers handle local structure (8,192-token chunks), NoPE layers handle global cross-chunk attention via temperature-scaled softmax. This enables Llama 4 Scout's 10M token architecture capacity — NoPE layers attend to any distance without positional encoding limitations. *(From source: Meta Llama 4 blog, Apr 2025.)* Note that NoPE layers shift the positional burden to other mechanisms; they do not eliminate long-range reasoning limitations — the model must still attend to and reason over distant information, which remains a challenge independent of position encoding.

### ALiBi — Attention with Linear Biases

ALiBi adds a **linear penalty** to attention scores based on distance. *(From source: "Train Short, Test Long", Press et al., 2022)* Natural extrapolation, but strong recency bias. Declining in adoption — used in Falcon and MPT but not in major new families.

### Beyond Full Attention: Mechanisms That Reduce n² Cost

Standard attention computes O(n²) interactions between all token pairs. The KV cache grows linearly, but the attention *computation* is quadratic. Several mechanisms reduce this:

**Sliding Window Attention** restricts each layer to a fixed local window. Already covered in detail above — Gemma 3's local layers attend to only 1,024 tokens, reducing both KV size and compute. *(→ Section 1.1/1.3 for the n² derivation.)*

**Sparse Attention** computes attention over a subset of token pairs using block-sparse, strided, or learned patterns. The KV cache still stores all tokens, but compute per step drops. Increasingly incorporated natively in newer architectures. *(From source: "Generating Long Sequences with Sparse Transformers", Child et al., 2019)*

**Ring Attention** distributes the KV cache across multiple devices in a ring topology. Doesn't reduce total KV — distributes it, enabling context lengths no single device could hold. Relevant for multi-Spark or future distributed inference. *(From source: "Ring Attention with Blockwise Transformers", Liu et al., 2023)*

These mechanisms are not mutually exclusive. A model can combine GQA + interleaving + sparse attention. The trend is toward hybrid attention designs. *(🗓 Snapshot 2026-Q1)*

> **For Spark operators:** Sliding window and interleaving are already in your models (Gemma 3, Llama 4). Sparse and ring attention are architecture-level features you select by choosing a model — not runtime configuration. When evaluating long-context models, check *which* mechanisms the model uses, as they determine the actual memory and compute profile.

### The Practical Summary

| Method | Extension Quality | Adoption (2026) | Used By |
|--------|-------------------|-----------------|---------|
| RoPE (base) | Good within trained range; degrades beyond | Dominant | Llama, Qwen, Mistral, Gemma |
| RoPE Scaling | Moderate — reduces positional precision | Very common | Built into many RoPE models |
| YaRN / DCA | Better than naive scaling | Growing | Qwen3 (YaRN for 32B, DCA for 30B-A3B) |
| iRoPE | Architecture-level solution | Llama 4 only | Llama 4 Scout, Maverick |
| ALiBi | Natural extrapolation, recency-biased | Declining | Falcon, MPT |

> **For Spark users:** Most models use RoPE. If trained at 128K (Llama 3.3, Gemma 3), extension is rarely needed. Extension matters for shorter-trained models (32K) you want to push further.

### ⚠️ Common Traps

> **Trap 1: "RoPE scaling means I can use any context length."**
> The model won't crash, but quality degrades beyond the trained range.
>
> **Trap 2: "iRoPE = infinite context."**
> Architecture supports it; your Spark's memory doesn't. 10M is architecture capacity, not Spark capacity. *(→ 3A.1.)*
>
> **Trap 3: "I should always max out context."**
> You pay in KV memory, prefill latency, and potentially quality. Use only what you need.

---

## Visualizations

> *All charts assume FP8 KV cache precision and single-user operation unless otherwise stated.*

### KV Cache Growth by Attention Type

```mermaid
---
config:
    themeVariables:
        xyChart:
            plotColorPalette: "#0d6efd, #198754, #fd7e14, #6f42c1"
---
xychart-beta
    title "KV Cache Growth by Attention Type (FP8 KV, Single User)"
    x-axis "Context Length (K tokens)" [4, 8, 16, 32, 64, 128]
    y-axis "KV Cache (GB)" 0 --> 25
    line "Llama 70B – GQA (8 KV, 80 layers)" [0.7, 1.3, 2.7, 5.4, 10.7, 21.5]
    line "Qwen3 32B – GQA (8 KV, 64 layers)" [0.5, 1.1, 2.1, 4.2, 8.4, 16.8]
    line "Gemma 3 27B – GQA interleaved 5:1" [0.4, 0.5, 0.7, 1.0, 2.0, 5.4]
    line "DeepSeek-V3 – MLA (est.)" [0.2, 0.3, 0.5, 1.0, 2.0, 4.0]
```

> 📌 **Reading the chart:** Standard GQA grows linearly — Llama 70B reaches ~21.5 GB at 128K. Gemma 3's interleaved attention follows a flatter curve (only ~10 of 62 layers scale). MLA (estimated) shows comparable savings through compression. **Not shown: MHA** — would reach ~43 GB at 128K, confirming why MHA is dead for long context.

### The Cost of Concurrency

```mermaid
---
config:
    themeVariables:
        xyChart:
            plotColorPalette: "#198754, #fd7e14, #dc3545"
---
xychart-beta
    title "Total Memory: Llama 70B NVFP4 by Concurrency (incl. ~39 GB weights)"
    x-axis "Concurrent Users" [1, 2, 4, 8, 16]
    y-axis "Total Memory (GB)" 30 --> 180
    line "8K context per user (FP8 KV)" [40, 42, 44, 50, 61]
    line "32K context per user (FP8 KV)" [44, 50, 61, 82, 125]
    line "128K context per user (FP8 KV)" [61, 82, 125, 211, 383]
```

> 📌 **Reading the chart:** At 8K (green), 16 users at ~61 GB — comfortable. At 32K (orange), 8 users hit ~82 GB. At 128K (red), 4 users already reach ~125 GB. The 128 GB line is your hard boundary — but **usable performance degrades before you hit it** due to bandwidth sharing.

---

## Memory Budget Worksheet — "Can I Run This Configuration?"

```
MEMORY BUDGET WORKSHEET — DGX Spark (128 GB)
═══════════════════════════════════════════════════

1. MODEL WEIGHTS
   Model: _______________
   Parameters: _____ B
   Precision: NVFP4 (0.56 bytes/param)
   Weight Footprint: _____ GB    (parameters × 0.56)

2. KV CACHE (per user)
   Attention Type: GQA / GQA+Interleaved / MLA
   Total Layers: _____
   → Global layers: _____  (for interleaved; all layers if standard GQA)
   → Local layers: _____   (for interleaved; 0 if standard GQA)
   Local window/chunk: _____ tokens
   KV Heads: _____
   Head Dim: _____ (read from config.json, do not derive)
   KV Precision: FP8 (1 byte) / FP16 (2 bytes)

   Context Length: _____ K tokens
   ⚠️ Context = Input Tokens + Max Output Tokens
        (e.g., 30K prompt + 2K max_new_tokens = 32K)

   For standard GQA:
     KV per User: 2 × layers × kv_heads × head_dim × context × bytes = _____ GB

   For interleaved:
     KV global: 2 × global_layers × kv_heads × head_dim × context × bytes = _____ GB
     KV local:  2 × local_layers × kv_heads × head_dim × window × bytes  = _____ GB
     KV per User: global + local = _____ GB

3. CONCURRENCY
   Concurrent Users: _____
   Total KV Cache: _____ GB    (KV per user × concurrent users)

4. OVERHEAD
   Engine Workspace: _____ GB  (estimate 3–5 GB; add margin for long prefills)
   Fragmentation Buffer: 15 GB (minimum recommended)

═══════════════════════════════════════════════════
   TOTAL REQUIRED: _____ GB
   AVAILABLE:      128 GB
   HEADROOM:       _____ GB   (positive = go, negative = won't run well)

   ⚠️ Positive headroom means it FITS.
      Check Section 2.2 to verify it PERFORMS.
═══════════════════════════════════════════════════
```

---

## How 3A.1 and 3A.2 Connect

```
"What It IS" (3A.1)  → determines → "What It Costs" (3A.2)
Dense/MoE            → determines → Weight footprint (fixed cost)
GQA/MLA              → determines → KV cache growth rate (variable cost)
Interleaving         → determines → KV cache scaling behavior
```

Two lenses for model evaluation:
1. **What is it?** (3A.1) Dense or MoE? GQA or MLA? Interleaved? How many layers, KV heads?
2. **What will it cost to run?** (3A.2) Weights? KV at my target context? Concurrency I need?

These are independent of training paradigm *(→ 3B)*, specialization *(→ 3C)*, and quantization *(→ 3D)*.

---

*Section Status: v0.9.4*
*Reference Platform: NVIDIA DGX Spark*
*Preceded by: LIFM_Part_I_Section_3A1_Compute_Architecture.md ("What It IS and What It Weighs")*
*Continues in: Section 3B (Training Paradigm) → LIFM_Part_I_Section_3B1_Training_Methods.md*
