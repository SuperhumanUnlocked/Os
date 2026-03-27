# LIFM Part I – Section 3D.1: Precision Foundations
## "At What Fidelity It Runs"

> **Last verified:** 2026-03-26
> **Verification scope:** Full retrofit — all claims verified against current sources, cross-references updated to Master Structure v1.0, split from monolithic 1D into 3D.1 (Foundations) + 3D.2 (Practice)
> **Version:** v1.0
> **File:** `LIFM_Part_I_Section_3D1_Precision_Foundations.md`
>

---

## What This Section Covers

Section 3A.1 explained how a model computes – architecture, attention, and memory layout. Section 3B explained how it was shaped – the training methods that produce behavioral patterns. Section 3C explained what it was trained on – the data domains that determine its knowledge.

This section explains the fourth and final axis: **at what fidelity all of that survives into runtime.**

A model's architecture, training, and specialization are set by its creators. You cannot change them after download. But numeric precision – how many bits represent each weight, each cached attention state, each arithmetic operation – is the one axis **you control entirely**. Every precision tradeoff decision is yours. This makes Axis D uniquely actionable and uniquely dangerous: the wrong decision doesn't just slow the model down, it destroys capabilities the model was specifically trained for.

**The Central Tension:** Every step down in precision buys VRAM capacity and throughput, but pays in signal fidelity. The critical operator skill is knowing where the **Capability Cliff** lies – the point where savings stop being free and start destroying the specific capabilities you chose the model for.

| Section | Answers | Determines |
|---------|---------|-----------|
| 3A (Architecture) | How it COMPUTES | Capability envelope |
| 3B (Training Paradigm) | How it was SHAPED | Behavioral intent |
| 3C (Specialization) | What it was trained ON | Knowledge bias |
| **3D (Numeric Precision)** | **At what FIDELITY it runs** | **Signal integrity** |

The governing causal question for every subsection below:

> *"If I reduce precision on surface X, what happens to capability Y – and is the VRAM or speed gain worth it?"*

**This file (3D.1)** covers the foundations: what precision levels exist, where the model's quality ceiling comes from, and what your hardware computes natively. **The companion file (3D.2)** covers practice: quantization formats, speed impact, and stability failure modes.

---

## The Three Precision Surfaces

> ⚠️ **Read this before the subsections. It is the foundational lens for the entire Axis D.**

When someone says "I'm running Llama 70B at Q4," they're describing **one** of three independent precision surfaces. ("Q4" is shorthand for 4-bit quantization — the "Q" stands for quantized, the number is the bit-width. Q8, Q6, Q5, Q4, Q3, Q2 are all in use, with lower numbers meaning more compression and more quality risk. The naming convention and what these levels mean in practice is explained in the Precision Ladder below and in detail in 3D.2.1.) The other two – how attention states are cached and how the actual matrix math is computed – are controlled by the engine and hardware, not by the model file. Understanding all three is the difference between informed precision management and accidental capability destruction.

| Surface | What It Is | What It Controls | Who Sets It |
|---------|-----------|-----------------|-------------|
| **Weight Precision** | Bit-width of stored model parameters | Model knowledge and reasoning ability. Determines VRAM consumed by the model itself. | The operator, through format and quantization choice |
| **KV-Cache Precision** | Bit-width of cached key/value attention states | Context fidelity – how accurately the model tracks earlier parts of the conversation or document. Determines VRAM consumed per token of context. | The engine, through configuration. Often defaults to the weight precision but can be set independently (e.g., vLLM supports `kv_cache_dtype="fp8"`). |
| **Compute Precision** | Bit-width of matrix multiplication (GEMM kernels) and accumulation | Arithmetic accuracy of each forward pass. Affects rounding behavior in every layer. | The hardware (what Tensor Cores support natively) and the engine (which kernels it selects). |

**Why this matters:**
You can run FP4 weights with FP8 KV-cache and BF16 accumulation – and each surface has different quality implications. Most "Q4 lobotomy" stories are not caused by weight precision alone. They are the compounded result of aggressive weight quantization, low-precision KV-cache, and suboptimal dequantization paths – three independent noise sources that reinforce each other.

Many popular quantization formats (GGUF, GPTQ, AWQ, EXL2) are **weight-only** quantization: they compress the stored model parameters but do not touch KV-cache or compute precision. Those are set by the inference engine independently. A "Q4 model" with FP16 KV-cache behaves measurably differently from the same model with INT4 KV-cache – even though both are described as "Q4."

**What breaks when each surface is wrong:**

| Surface | Typical Failure Mode | How It Manifests |
|---------|---------------------|-----------------|
| **Weight Precision** | Capability degradation | Weaker reasoning, knowledge gaps, reduced instruction-following precision. Gradual — looks like "the model got dumber." |
| **KV-Cache Precision** | Context drift | Losing track of earlier conversation, retrieval errors, hallucinated references to things never said. Gets worse with sequence length. |
| **Compute Precision** | Subtle instability | Rounding artifacts, edge-case failures, inconsistent outputs across runs. Hardest to diagnose — often misattributed to prompt issues. |

Most precision failures involve **more than one surface**. When output quality degrades, the first diagnostic question is not "what precision am I at?" but "*which surface* is failing?"

Every subsection below applies to one or more of these surfaces. The surface affected is noted explicitly.

> **Cross-reference:** Section 2.1 tells you how much VRAM each precision level consumes. Section 2.2 explains why memory bandwidth (~273 GB/s on the DGX Spark) is the dominant bottleneck. This section tells you what each precision level *does to the model's signal* – across all three surfaces.

---

## 3D.1.1 🔴 Precision Levels & Signal Decay
### "The Resolution Ladder"

> **Scope:** The hierarchy of precision formats, what each one means numerically, what degrades at each step down, why degradation is uneven across tasks, and why different models respond differently to the same quantization. Does NOT cover specific quantization methods or file formats (that is 3D.2.1). Does NOT cover engine configuration for precision settings (that is Section 6/7). **Surfaces affected:** Primarily Weight Precision, with implications for all three.

### The Precision Ladder

Every model weight is a number. The precision format determines how many bits represent that number, which determines how precisely the original trained value is preserved.

| Format | Bits | Relative VRAM (BF16 = 1.0×) | What Happens |
|--------|------|------------------------------|-------------|
| **FP32** | 32 | 2.0× | Full IEEE 754 float. Used for training accumulation, never for inference weights. Running inference at FP32 wastes VRAM with zero quality benefit over BF16. |
| **BF16** | 16 | 1.0× (baseline) | Brain Float 16. The native training format for most modern models. This is the quality ceiling – inference at BF16 reproduces the trained model with no precision loss. |
| **FP16** | 16 | 1.0× | IEEE half-precision. Narrower exponent range than BF16 (5 bits vs. 8), higher mantissa precision (10 bits vs. 7). In practice, BF16 and FP16 are both "full precision" for the operator – differences exist but are rarely the cause of noticeable quality drift compared to 8-bit or 4-bit quantization. |
| **FP8 (E4M3)** | 8 | 0.5× | 8-bit float with 4-bit exponent and 3-bit mantissa (significand). Hardware-accelerated on Hopper and Blackwell Tensor Cores. The standard FP8 format for inference weights and activations. The exponent provides dynamic range that adapts to different weight magnitudes. |

> **Reading the format names:** Floating-point formats are named by their bit allocation: **E** = exponent bits (controls the *range* — how large or small a number can be), **M** = mantissa bits (controls the *precision* — how finely the value is represented within that range). "E4M3" means 4 exponent bits and 3 mantissa bits. More exponent → wider range but coarser values. More mantissa → finer values but narrower range. The mantissa (also called significand) is the fractional part of the number — think of it as the number of significant digits. At 3 mantissa bits, you get roughly 1 decimal digit of precision; at 7 mantissa bits (BF16), roughly 2 digits; at 10 bits (FP16), roughly 3 digits.
| **FP8 (E5M2)** | 8 | 0.5× | 8-bit float with 5-bit exponent and 2-bit mantissa. Wider dynamic range, lower mantissa precision. Primarily used for gradient computation during training, less common for inference weights. |
| **INT8** | 8 | 0.5× | 8-bit integer. Fixed-range quantization. Older standard, largely superseded by FP8 on hardware that supports it. Still relevant on Ampere and older GPUs without native FP8 Tensor Cores. |
| **FP4 / NVFP4** | 4 | 0.25× | 4-bit floating point. NVFP4 is NVIDIA's proprietary variant, hardware-accelerated on Blackwell Tensor Cores. The floating-point exponent provides inherent dynamic range – critical for handling outlier weights without catastrophic clipping. Fundamentally different from integer 4-bit. |
| **MXFP4** | 4 | 0.25× | 4-bit floating point using the OCP Microscaling (MX) standard — an open industry specification (not NVIDIA-proprietary). Uses shared scaling factors per block of values to maximize dynamic range at minimal bit-width. Supported by MLX on Apple Silicon and increasingly by cross-platform inference stacks. NVFP4 and MXFP4 are both 4-bit float, but use different scaling and grouping mechanisms — they are not interchangeable. |
| **INT4** | 4 | 0.25× | 4-bit integer. Software-quantized (used by GPTQ, AWQ, GGUF Q4 variants). Weights stored in INT4, typically dequantized to FP16/BF16 before computation. Quality depends heavily on the quantization method, calibration data, and outlier handling. |
| **INT3 / INT2** | 3 / 2 | 0.19× / 0.125× | Extreme compression. For naive quantization methods, signal collapse is nearly universal. Advanced techniques (AQLM, HQQ, QuIP#) can make 2–3-bit usable for some models and tasks, but these remain research-grade and are not mainstream for general-purpose deployment. (Rule-of-thumb) |

Engines may internally mix FP8 formats – for example, E4M3 for weights and E5M2 for accumulation. This is an implementation detail and not an operator-controlled choice.

**The critical distinction at 4-bit: FP4 vs. INT4.** Both use 4 bits per weight, but they are not equivalent:

- **Hardware-native NVFP4 (Blackwell):** NVIDIA's proprietary 4-bit float format. The Tensor Cores compute directly in this format. No dequantization step. The floating-point exponent gives each weight dynamic range, meaning outlier values are represented with proportionally less relative error than in integer formats.
- **MXFP4 (OCP Microscaling):** An open industry standard for 4-bit float. Uses shared micro-scaling factors per block of values. Supported by MLX on Apple Silicon and by cross-platform inference stacks. Both NVFP4 and MXFP4 are 4-bit float, but they use different block sizes, scaling mechanisms, and hardware paths — a model quantized for one is not directly usable with the other.
- **Software INT4 (GPTQ, AWQ, GGUF Q4):** Weights are stored in INT4, then dequantized to a higher-precision format (FP16 or BF16) before the matrix multiplication happens. The integer format has fixed range – all values share the same scale factor per group. Outliers either get clipped or require additional mechanisms (scaling, grouping, mixed precision) to preserve them.

"Q4" is a family label, not a physics constant. Two models both described as "4-bit" can have fundamentally different quality profiles depending on whether they use floating-point or integer representation (NVFP4, MXFP4, or INT4), how outliers are handled, and whether the compute path is hardware-native or software-emulated. (Rule-of-thumb)

### The Signal Decay Curve

Precision degradation is not linear. It follows a **cliff pattern** where quality drops gradually at first, then sharply beyond a threshold:

**BF16 → FP8 (weight precision):** Often near-indistinguishable in output quality. This transition is frequently described as "free" – but that claim is conditional. Near-lossless FP8 requires: (a) hardware with native FP8 Tensor Cores (Hopper or Blackwell), (b) an engine with high FP8 kernel coverage across all layer types, and (c) a task that is not at the extreme sensitivity edge (strict JSON schema, very long context retrieval, or MoE routing with tight expert margins). When all three conditions are met, FP8 is genuinely close to lossless. When any one is missing, degradation can be measurable. (Rule-of-thumb)

**FP8 → 4-bit (weight precision):** This is where the **Capability Cliff** begins – but its exact location depends heavily on the quantization method. Well-tuned 4-bit quantization (AWQ, Q4_K_M, EXL2) is often near-lossless for many tasks, including reasoning and code generation. Poorly calibrated or naive 4-bit quantization can cause significant degradation. The method matters as much as the bit-width. (From source: "Quantization Hurts Reasoning?", arXiv 2504.04823, 2025)

**4-bit → 3-bit / 2-bit:** With naive quantization methods (Q3_K_S, basic GPTQ-3bit), signal collapse is common – responses become incoherent, factually unreliable, or repetitive. However, advanced algorithms (AQLM, HQQ, QuIP#) have demonstrated usable 2–3-bit quantization for some models and tasks by using sophisticated outlier handling and error correction. These methods remain research-grade and are not mainstream for general-purpose deployment — the safe floor for broad workloads is still 4-bit. (From source: Together AI QTIP blog; AQLM benchmarks)

### The Central Tradeoff: Model Size × Precision

This is the most common operator decision: "Should I run a larger model at lower precision, or a smaller model at higher precision, given the same VRAM budget?"

**The mechanism behind the tradeoff:** A model's general knowledge is distributed across millions of parameters. Reducing fidelity per parameter slightly affects each one, but the aggregate knowledge survives because redundancy absorbs the noise. However, sequential reasoning is not redundant – each step depends on the precision of the previous step. Structured output requires exact token sequences – noise that would be invisible in fluid text can break a JSON bracket.

This creates a split:

- **Broad-knowledge tasks** (general Q&A, summarization, creative writing) → favor model size. A larger model at 4-bit retains more total knowledge than a smaller model at 8-bit, because the knowledge is distributed and resilient to per-parameter noise.
- **Precision-dependent tasks** (multi-step reasoning, code generation, strict schema output, tool calling) → favor per-parameter fidelity. A smaller model at 8-bit may produce more reliable outputs than a larger model at 4-bit, because these tasks depend on sequential precision that quantization noise disrupts.

There is no universal rule. The crossover point depends on: model architecture (MoE models have additional router sensitivity – see 3D.2.3), the specific quantization method (see 3D.2.1), and the task profile. The Step-Down Protocol at the end of this subsection provides a practical method for finding the crossover empirically.

> **Cross-reference:** Section 2.1 provides the VRAM tables that define the feasible size × precision combinations for the DGX Spark. This subsection explains what each combination *does to output quality*.

### Why Some Models Die at Q4: The Outlier Problem

Not all weights are equal. Neural networks develop **outlier weights** – a small number of parameters with values far larger than the rest of the weight distribution. These outliers carry disproportionate information about the model's learned representations. Naively quantizing them into the same low-bit range as normal weights causes massive information loss, because the large values get clipped or rounded to the same discrete levels as values that are orders of magnitude smaller.

This is the mechanism behind roughly 70% of "Q4 lobotomy" stories. The model doesn't degrade uniformly – specific capabilities collapse because the weights critical to those capabilities were in the outlier distribution and got damaged. (Rule-of-thumb)

**Which layers are most sensitive** (general pattern, varies by model):

- **First and last transformer layers** – these handle input representation and output generation. Damage here affects everything.
- **Attention projection matrices** (Q, K, V, O projections) – these determine what the model attends to. Outlier damage here degrades retrieval, context tracking, and coherence.
- **MoE router/gating weights** – these make discrete expert-selection decisions where small value differences flip the choice entirely. See 3D.2.3 for the mechanism.
- **Least sensitive:** Middle FFN layers in dense models – these are the most redundant and tolerate quantization best.

**How quantization methods differ in outlier handling:**

Different methods exist primarily because they handle outliers differently. The bit-width is secondary to the method's strategy for preserving critical weights:

- **AWQ (Activation-Aware):** Identifies "salient" weight channels – those where small perturbations cause the largest changes in activation magnitude – and protects them through scaling. The insight: not all weights matter equally; protect the ones that move activations most.
- **GPTQ (Calibration-Based):** Runs a calibration dataset through the model and minimizes reconstruction error of the layer outputs, implicitly protecting weights that matter most for that calibration distribution.
- **GGUF K-Quants (Importance-Weighted):** Allocates more bits to sensitive layers (attention projections, first/last layers) and fewer bits to robust layers (middle FFN). The "K" in K-quant means the bit allocation is not uniform.
- **EXL2 (Per-Layer Mixed):** Assigns continuous bits-per-weight values per layer, optimizing the bit budget allocation across the entire model for minimum total error.
- **Hardware-native FP4 (NVFP4):** The floating-point format itself provides dynamic range through its exponent bits. Outliers are represented with the same relative precision as normal values – the exponent scales automatically. This is an inherent property of the number format, not a post-processing strategy.

**Operator takeaway:** When a quantized model performs badly at a task the full-precision version handles well, the cause is almost always that *specific critical weights* were damaged by the quantization – not that the *average* precision is too low. This is why different quantization methods at the same nominal bit-width produce wildly different results: they differ in which weights they protect.

### Task-Specific Degradation: The Failure-Order Heuristic

Different tasks sit at different points on the Capability Cliff. The table below shows the typical order in which capabilities degrade as precision drops. **This is a heuristic, not a law.** Actual degradation depends on: the specific quantization method, calibration data quality, KV-cache precision (separate from weight precision), and the individual model's outlier distribution.

| Task | BF16 → FP8 | FP8 → 4-bit (good method) | 4-bit → 3-bit |
|------|-----------|--------------------------|---------------|
| General chat / conversation | None | None–Minor | Severe |
| Instruction following | None | Minor | Severe |
| Creative writing | None | None–Minor | Moderate–Severe |
| Code generation | None–Minor | Minor–Moderate | Broken |
| Multi-step reasoning chains | Minor | Minor–Moderate | Broken |
| Tool-use / JSON schema adherence | Minor | Minor–Moderate | Broken |
| MoE routing consistency | Minor | Variable (model-dependent) | Broken |
| Long-context retrieval (>32K) | Minor | Moderate (KV-precision-dependent) | Broken |

> The pattern: tasks tolerant of token-level variation (chat, creative writing) degrade slowly. Tasks requiring exact sequences (JSON, code) or sequential precision (reasoning chains) degrade fast. Tasks involving discrete decisions (MoE routing) degrade unpredictably.

> The column header "4-bit (good method)" reflects that well-tuned W4A16 quantization (AWQ, Q4_K_M, EXL2) is often near-lossless — closer to FP8 than the v0.2 heuristic suggested. (From source: arXiv 2504.04823; arXiv 2505.02390) Naive or poorly calibrated 4-bit will degrade faster. The 3-bit column applies to all current methods.

> ⚠️ **The table shifts.** Engine improvements, new quantization methods, and quantization-aware training all move the cliff location. Use this as a starting hypothesis for your own testing, not as permanent truth.

### ⚠️ Common Traps

- **"All Q4 are the same."** Q4_0, Q4_K_S, Q4_K_M (GGUF), GPTQ-4bit, AWQ-4bit, and NVFP4 are all labeled "4-bit" but differ dramatically in quality. The bit-width is a family label. The method, calibration, outlier handling, and number format (integer vs. float) determine actual quality.
- **"My model is Q4, so everything runs at 4-bit."** No. The weights are 4-bit. The KV-cache and compute precision are set separately by the engine. A Q4 model with FP16 KV-cache behaves measurably differently from the same model with Q4 KV-cache. Always check what all three surfaces are set to.
- **"Benchmarks say Q4 is fine."** Benchmarks test average performance across a standardized test set. Your hardest use case – the one that actually matters in production – may be in the tail that degrades first. Benchmark averages hide the cliff.
- **"I'll use the smallest quantization that fits in VRAM."** VRAM for weights is not your total VRAM budget. KV-cache, context window, activations, and engine overhead all need space beyond the model weights. A model that "fits" at Q4 may OOM at 8K context because the KV-cache has no room. (→ Section 2.1 for VRAM budget breakdown)
- **"FP8 is always safe."** FP8 is often an excellent tradeoff, but "near-lossless" is conditional on hardware-native FP8 Tensor Cores, consistent FP8 KV-cache handling, and adequate engine kernel coverage. On hardware without native FP8, "FP8" may mean FP8 storage with FP16 compute – a different speed and quality profile.

### 🔧 Operator Reality Check

If your model suddenly produces worse output after switching to a quantized version, and you're sure the prompt template is correct (→ 5B.2), check three things in this order:

1. **KV-cache precision** – Is it set appropriately for your context length? Low-precision KV-cache at long context is the most common hidden cause of degradation.
2. **Quantization method vs. model fit** – Does the quantization method handle this model's outlier distribution well? Different models have different outlier profiles; a method that works well on Llama may perform poorly on Qwen or vice versa.
3. **Weight precision itself** – Is the bit-width too low for your specific task?

Most operators jump to (3) first. But (1) and (2) are the actual root cause more often than expected.

**The outlier rule of thumb:** If a quantized model suddenly loses a *specific* capability — reasoning collapses but chat is fine, or tool calling breaks but summarization works — assume **outlier damage** first, not general precision loss. Uniform degradation ("everything is slightly worse") points to bit-width. Selective degradation ("this one thing broke") points to critical weights in the outlier distribution being destroyed by the quantization method. The fix is not lower bit-width — it is a different quantization method that handles outliers better, or a QAT checkpoint where the model learned to tolerate the noise.

### 🔬 Precision Step-Down Protocol

> **How to find your "safe floor" for a specific model + task combination:**
>
> 1. **Start at the highest precision your VRAM allows** – FP8 if your hardware supports it natively, BF16 otherwise. This is your quality reference.
> 2. **Prepare 3 representative test prompts** that exercise your hardest requirements:
>    - A **multi-step reasoning chain** (tests sequential error accumulation)
>    - A **strict structured output or tool call** (tests exact-sequence generation)
>    - A **long-context retrieval task** (tests KV-cache fidelity over distance)
> 3. **Step down one precision level.** Run all 3 prompts. Compare outputs to your reference.
> 4. **When the first of the three degrades noticeably:** stop. Step back up one level.
> 5. **That is your safe floor** for this model + task combination.
>
> This takes 15 minutes per model and prevents weeks of "why is my output weird?" debugging. It also produces concrete evidence for precision decisions instead of relying on community hearsay. Repeat when you change models, quantization methods, or task profiles.
>
> ⚠️ **The silent degradation trap:** The first thing to degrade is not output *quality* — it is output *reliability*. A model at one step below its safe floor will still produce good output most of the time. But success rate drops before average quality drops, and consistency drops before correctness drops. If your Step-Down test shows "looks fine," run it 10 times, not once. A 90% success rate feels fine in testing. In production, it means every 10th request fails — and failures cluster around your hardest tasks.

---

## 3D.1.2 🟡 Native Training Precision
### "Where the Model Starts"

> **Scope:** What precision format the model was originally trained in, why it matters as the baseline for all quantization decisions, and what quantization-aware training changes. Does NOT cover quantization methods applied after training (that is 3D.2.1). **Surfaces affected:** Establishes the ceiling for Weight Precision.

### Training Precision Is Your Quality Ceiling

Every model has a native precision – the bit-width used during training. This is the "master recording." You can compress it (quantize down) but you cannot enhance it (converting BF16 to FP32 adds zero quality and wastes VRAM).

Most modern models (2023 onward) train in **BF16** (Brain Float 16), often with FP32 master weights used only for gradient accumulation during training. The checkpoint released for inference is BF16. This is the ceiling: inference at BF16 reproduces the trained model faithfully. Anything below BF16 is compression.

FP8 mixed-precision training is being explored on Blackwell/Rubin-class hardware to reduce memory and inter-node bandwidth requirements for very large models. NVIDIA has demonstrated experimental FP8 and NVFP4 pre-training of Llama 3 8B on B200 hardware. However, production training across major open-weight families (Llama 3/4, Qwen3, Mistral 3, Gemma 3) remains BF16-based as of early 2026. (From source: NVIDIA NVFP4 training blog; arXiv 2411.08719)

### Why BF16 Dominates

BF16 has 8 exponent bits and 7 mantissa bits. FP16 has 5 exponent bits and 10 mantissa bits. The wider exponent range of BF16 prevents overflow and underflow during the extreme value ranges encountered in training (gradient magnitudes can span many orders of magnitude). For inference, where values are more constrained, BF16 and FP16 are functionally equivalent as "full precision." The differences (BF16's wider range vs. FP16's finer granularity) rarely cause noticeable quality drift at inference time – that drift is dwarfed by the impact of quantizing to 8-bit or 4-bit. (Rule-of-thumb)

### Mixed-Precision Training

Many training setups use FP32 master weights for numerical stability during gradient accumulation, with BF16 for forward/backward passes. The released inference checkpoint is BF16. This means the model was *computed* in BF16 during training, and the BF16 checkpoint is the faithful representation of what was trained – not a downsampled version of some higher-fidelity model.

### Quantization-Aware Training (QAT)

Standard post-training quantization (PTQ) takes a BF16 model and compresses it after training is complete. The model never "saw" quantization noise during learning, so it may have developed weight patterns that are fragile under compression.

**Quantization-Aware Training (QAT)** simulates quantization noise *during* training. The model learns to produce correct outputs even with reduced-precision weights, because the training loss function accounts for quantization effects. Models released with QAT checkpoints degrade significantly less when quantized than models that were only post-training quantized.

QAT is maturing rapidly and gaining adoption across the ecosystem. **Gemma 3** is the first major open-weight family to ship explicitly labeled QAT checkpoints as a standard product line — Google provides official QAT variants (INT4 and FP8) for the 1B, 4B, 12B, and 27B sizes, reporting a 54% reduction in perplexity drop compared to plain PTQ at Q4_0. (From source: Google Developers Blog – "Gemma 3 QAT Models"; HuggingFace Gemma-3-QAT collection) Other families (Llama 4, Qwen3, Mistral 3) ship various quantized variants but do not explicitly label them as QAT — the underlying optimization process is not always disclosed in model cards. Platform teams are also producing QAT variants for popular models (e.g., `pytorch/Qwen3-8B-QAT-INT4` via TorchAO). (From source: PyTorch/TorchAO announcements)

**Operator rule:** When choosing between two models at the same size and quantization level, a QAT-trained variant will almost always outperform a PTQ-compressed one. If an official quantized checkpoint exists from the model's publisher, prefer it over third-party PTQ quantizations — the publisher has access to training data and model internals that produce better calibration. Check model cards for "QAT," "quantization-aware," "FP8-optimized," or official deployment variants.

### 5-Point Mini-Template

- **What it is:** The bit-width used during model training – the maximum fidelity the model ever had.
- **What you gain:** Understanding where "full quality" starts and why converting up (BF16→FP32) is waste.
- **What you lose:** Nothing – this is context, not a choice you make.
- **Who should care:** Anyone evaluating quantized model quality. Your quantized model's output should be compared against the native training precision, not against some idealized "perfect" model.
- **How to verify:** Check the model card for stated training precision. The `config.json` field `torch_dtype` indicates the **checkpoint storage format**, but note that this may reflect serialization choices (e.g., FP32) rather than the actual training precision (e.g., BF16 mixed-precision). Cross-reference with the model's technical report or training documentation for the authoritative answer. (From source: HuggingFace Transformers issue #30305)

---

## 3D.1.3 🟡 Hardware-Accelerated Precision
### "What the Silicon Speaks Natively"

> **Scope:** The difference between precision formats that hardware computes natively (dedicated Tensor Core pathways) vs. formats that require software dequantization. This is where the DGX Spark's Blackwell architecture provides its distinctive advantage. Does NOT cover which engines use which hardware paths (that is Section 6). **Surfaces affected:** Compute Precision directly; Weight Precision indirectly (determines whether weight format is a storage format or a compute format).

### Native vs. Emulated: A Physics Distinction

This is the most important distinction in precision-performance analysis, and it is not a software question – it is a hardware question:

**Hardware-native precision:** The GPU's Tensor Cores have dedicated silicon pathways that accept inputs in this format, perform matrix multiplication, and produce outputs – all without any format conversion. The bits in memory are the bits that enter the computation.

**Software-emulated precision:** Weights are *stored* in a low-precision format to save memory, but *dequantized* (converted to a higher-precision format) before the actual matrix multiplication. The computation itself happens at the higher precision. The speed benefit comes from reduced memory traffic (fewer bits to load from memory), not from faster math.

**Why this matters for operators:**

- Hardware-native FP8 on Blackwell means: weights are loaded in FP8, matrix math happens in FP8, partial products accumulate in a higher precision (typically FP16 or FP32). The throughput is genuinely doubled relative to BF16 because both the memory transfer and the computation are halved in bit-width.
- Software INT4 (via GPTQ, AWQ, GGUF Q4) means: weights are stored in INT4, loaded from memory as INT4 (saving bandwidth), then dequantized to FP16/BF16 for the actual GEMM computation. The speed gain is real (less memory traffic is the primary bottleneck on most hardware), but the compute step is still at 16-bit. Modern engines commonly fuse dequantization directly into the GEMM kernel (e.g., Marlin/Machete kernels in vLLM), minimizing overhead. Non-fused "dequant then matmul" paths still exist in some toolchains but are increasingly the exception. (From source: HQQ GitHub; vLLM Marlin kernel documentation)
- Hardware-native NVFP4 on Blackwell is fundamentally different from software INT4: the Tensor Cores process 4-bit floating point directly, combining the memory savings of 4-bit with actual 4-bit compute throughput. Additionally, the floating-point format provides inherent dynamic range through its exponent bits, giving it better outlier tolerance than fixed-range integer quantization – a quality advantage independent of the speed advantage.

### GPU Generation Map

The precision formats that hardware accelerates natively have expanded with each GPU generation:

| GPU Generation | Examples | Natively Accelerated Formats |
|---------------|----------|------------------------------|
| Turing (2018) | RTX 2080 | FP16, INT8 (first Tensor Cores) |
| Ampere (2020) | A100, RTX 3090 | FP16, BF16, TF32, INT8 |
| Ada Lovelace (2022) | RTX 4090 | FP16, BF16, TF32, INT8, FP8 (E4M3/E5M2 via Ada Transformer Engine) |
| Hopper (2022) | H100, H200 | FP16, BF16, TF32, INT8, **FP8 (E4M3, E5M2)** – full support |
| Blackwell (2024) | B200, GB10 (Spark), RTX 50-series | FP16, BF16, TF32, INT8, FP8, **NVFP4** |

(Rule-of-thumb – specific Tensor Core capabilities depend on the exact chip variant and CUDA compute capability: 8.9 for Ada, 9.x for Hopper, 10.x/12.x for Blackwell)

Every format not on this list for your GPU generation is software-emulated. It may still work – but the performance characteristics are different.

> 🔭 **Future Horizon:** NVIDIA has announced the **Rubin** GPU generation for 2H 2026. No official detailed specifications are available yet. When released, this will require an update to the GPU Generation Map and may expand the set of natively accelerated precision formats. Re-check at next refresh cycle. (⏳ Verify)

### DGX Spark Spotlight

The Spark's Blackwell GPU (GB10) has 5th-generation Tensor Cores with native FP4 and FP8 support. TensorRT-LLM release notes confirm NVFP4 model support and FP8 KV-cache for Blackwell, including MLA chunked prefill paths. (From source: NVIDIA TensorRT-LLM release notes; NVIDIA Mistral 3 deployment blog)

The operational implications:

- **FP8 inference** is the high-fidelity option for precision-sensitive tasks (reasoning, code, strict schema, tool calling). It achieves near-BF16 quality with roughly double the throughput – because both memory transfer and compute are halved. On the Spark, FP8 is not a compromise — it is the precision level the hardware was optimized for. However, hardware-native precision only delivers its theoretical advantage if the inference engine actually uses optimized kernels for all relevant layer types. An engine with incomplete FP8 kernel coverage may silently fall back to BF16 compute for some operations, reducing the expected speed gain without warning. (→ Section 6 for engine-specific kernel support)
- **NVFP4 inference** achieves the highest throughput with measurable but often acceptable quality cost. The floating-point exponent provides better outlier handling than integer Q4 methods. For tasks that tolerate moderate precision loss (chat, summarization, general RAG), NVFP4 offers the best throughput-per-VRAM tradeoff on Blackwell hardware.
- **BF16 inference** reproduces the trained model faithfully but consumes 2× the VRAM and bandwidth of FP8, with no measurable quality benefit on tasks where FP8 is near-lossless. On the Spark, BF16's primary role is as a quality reference for the Step-Down Protocol (3D.1.1), not as a production precision level.

### Platform Adaptation Note

The relationship between precision and hardware is specific to each platform:

- **Consumer GPUs (RTX 4090 / Ada Lovelace):** FP8 supported via Tensor Cores (Ada Transformer Engine, compute capability 8.9). No native FP4/NVFP4 — that is Blackwell-only (B200, RTX 50-series). Primary precision path for 4-bit: software INT4 via AWQ or GGUF. The dequantization overhead is mitigated by fused kernels (Marlin/Machete) in well-optimized engines, but the compute still happens at FP16. (From source: NVIDIA developer forums; NVIDIA Blackwell FP4 blog)
- **Consumer GPUs (RTX 50-series / Blackwell):** Full NVFP4 and FP8 hardware acceleration, same Tensor Core capabilities as datacenter Blackwell. The primary advantage over RTX 4090 is native FP4 compute, not just FP8. (From source: NVIDIA TensorRT blog)
- **Apple Silicon (M-series):** No NVIDIA-style Tensor Cores; computation uses AMX units and Neural Engine. GGUF and MLX native formats coexist: MLX has built-in quantization support (4-bit, INT8, and MX-compliant formats such as MX4/MX6) and is the primary recommended path on Apple Silicon. Note that MLX uses OCP Microscaling (MX) formats, not NVIDIA's proprietary NVFP4 — the naming looks similar but the compute paths are entirely different. GGUF remains a de-facto standard for cross-engine local models (llama.cpp + MLX loaders). Performance characteristics differ entirely from NVIDIA GPU inference – memory bandwidth and compute paths are different. (From source: Apple WWDC 2025; MLX documentation)
- **Older NVIDIA GPUs (Ampere, Turing):** No FP8 or FP4 hardware support. BF16/FP16 are the native full-precision formats. INT8 is hardware-accelerated. INT4 is software-only. Quantization strategy on these GPUs is primarily about fitting models into limited VRAM, not about accessing hardware-accelerated lower-precision compute.

### 5-Point Mini-Template

- **What it is:** The set of precision formats that your GPU's Tensor Cores (or equivalent compute units) process without format conversion.
- **What you gain:** Knowing the difference between "hardware is computing in FP8" (native – fast, efficient) and "engine is storing in INT4 and computing in FP16" (emulated – saves memory, compute unchanged).
- **What you lose:** Nothing – this is the physics of your hardware.
- **Who should care:** Every operator choosing between quantization formats. The native path is always the first choice when quality is acceptable.
- **How to verify:** Check your GPU's CUDA compute capability (e.g., `nvidia-smi` or the NVIDIA developer site) and the engine's kernel support documentation.

---

*Continues in `LIFM_Part_I_Section_3D2_Precision_in_Practice.md` — covering quantization formats, speed impact, stability failure modes, and the Precision Decision Framework.*
