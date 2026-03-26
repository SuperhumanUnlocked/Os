# LIFM Part I – Section 1D: Numeric Precision
## "At What Fidelity It Runs"

> **Version:** v0.2 – Post-Review
> **Status:** Reviewed by ChatGPT + Gemini, fixes incorporated
> **File:** `LIFM_Part_I_Section_1D_Numeric_Precision.md`
>
> **Changelog:**
> - v0.1 – Initial content (Claude), incorporating ChatGPT technical review (Three Precision Surfaces, Outlier mechanics, Weight-only vs. W+A distinction, Calibration as hidden quality factor, Prefill/Decode separation, softened format rankings, MoE router/expert differentiation, Decision Protocol), Gemini insight (NVFP4 as hardware-native first-class citizen, reframed as mechanism not timestamp), and User directive (Mechanism Over Snapshot principle, anti-conserve throughout). Renumbered from Master Structure v0.7 for causal reading flow.
> - v0.2 – Post-review fixes: Added "Error Locality vs Error Diffusion" conceptual lens (ChatGPT). FP8 E4M3/E5M2 engine mixing clarification (ChatGPT). Imatrix explanation for GGUF calibration (Gemini). Reinforced Three Precision Surfaces in Section Closing (ChatGPT).

---

## What This Section Covers

Section 1A explained how a model computes – architecture, attention, and memory layout. Section 1B explained how it was shaped – the training methods that produce behavioral patterns. Section 1C explained what it was trained on – the data domains that determine its knowledge.

This section explains the fourth and final axis: **at what fidelity all of that survives into runtime.**

A model's architecture, training, and specialization are set by its creators. You cannot change them after download. But numeric precision – how many bits represent each weight, each cached attention state, each arithmetic operation – is the one axis **you control entirely**. Every precision tradeoff decision is yours. This makes 1D uniquely actionable and uniquely dangerous: the wrong decision doesn't just slow the model down, it destroys capabilities the model was specifically trained for.

**The Central Tension:** Every step down in precision buys VRAM capacity and throughput, but pays in signal fidelity. The critical operator skill is knowing where the **Capability Cliff** lies – the point where savings stop being free and start destroying the specific capabilities you chose the model for.

| Section | Answers | Determines |
|---------|---------|-----------|
| 1A (Architecture) | How it COMPUTES | Capability envelope |
| 1B (Training Paradigm) | How it was SHAPED | Behavioral intent |
| 1C (Specialization) | What it was trained ON | Knowledge bias |
| **1D (Numeric Precision)** | **At what FIDELITY it runs** | **Signal integrity** |

The governing causal question for every subsection below:

> *"If I reduce precision on surface X, what happens to capability Y – and is the VRAM or speed gain worth it?"*

---

## The Three Precision Surfaces

> ⚠️ **Read this before the subsections. It is the foundational lens for the entire section.**

When someone says "I'm running Llama 70B at Q4," they're describing **one** of three independent precision surfaces. The other two – how attention states are cached and how the actual matrix math is computed – are controlled by the engine and hardware, not by the model file. Understanding all three is the difference between informed precision management and accidental capability destruction.

| Surface | What It Is | What It Controls | Who Sets It |
|---------|-----------|-----------------|-------------|
| **Weight Precision** | Bit-width of stored model parameters | Model knowledge and reasoning ability. Determines VRAM consumed by the model itself. | The operator, through format and quantization choice |
| **KV-Cache Precision** | Bit-width of cached key/value attention states | Context fidelity – how accurately the model tracks earlier parts of the conversation or document. Determines VRAM consumed per token of context. | The engine, through configuration. Often defaults to the weight precision but can be set independently. |
| **Compute Precision** | Bit-width of matrix multiplication (GEMM kernels) and accumulation | Arithmetic accuracy of each forward pass. Affects rounding behavior in every layer. | The hardware (what Tensor Cores support natively) and the engine (which kernels it selects). |

**Why this matters:**
You can run FP4 weights with FP8 KV-cache and BF16 accumulation – and each surface has different quality implications. Most "Q4 lobotomy" stories are not caused by weight precision alone. They are the compounded result of aggressive weight quantization, low-precision KV-cache, and suboptimal dequantization paths – three independent noise sources that reinforce each other.

Many popular quantization formats (GGUF, GPTQ, AWQ, EXL2) are **weight-only** quantization: they compress the stored model parameters but do not touch KV-cache or compute precision. Those are set by the inference engine independently. A "Q4 model" with FP16 KV-cache behaves measurably differently from the same model with INT4 KV-cache – even though both are described as "Q4."

Every subsection below applies to one or more of these surfaces. The surface affected is noted explicitly.

> **Cross-reference:** Section 0.1 tells you how much VRAM each precision level consumes. This section tells you what each precision level *does to the model's signal* – across all three surfaces.

---

## 1D.1 🔴 Precision Levels & Signal Decay
### "The Resolution Ladder"

> **Scope:** The hierarchy of precision formats, what each one means numerically, what degrades at each step down, why degradation is uneven across tasks, and why different models respond differently to the same quantization. Does NOT cover specific quantization methods or file formats (that is 1D.4). Does NOT cover engine configuration for precision settings (that is Section 4/5). **Surfaces affected:** Primarily Weight Precision, with implications for all three.

### The Precision Ladder

Every model weight is a number. The precision format determines how many bits represent that number, which determines how precisely the original trained value is preserved.

| Format | Bits | Relative VRAM (BF16 = 1.0×) | What Happens |
|--------|------|------------------------------|-------------|
| **FP32** | 32 | 2.0× | Full IEEE 754 float. Used for training accumulation, never for inference weights. Running inference at FP32 wastes VRAM with zero quality benefit over BF16. |
| **BF16** | 16 | 1.0× (baseline) | Brain Float 16. The native training format for most modern models. This is the quality ceiling – inference at BF16 reproduces the trained model with no precision loss. |
| **FP16** | 16 | 1.0× | IEEE half-precision. Narrower exponent range than BF16 (5 bits vs. 8), higher mantissa precision (10 bits vs. 7). In practice, BF16 and FP16 are both "full precision" for the operator – differences exist but are rarely the cause of noticeable quality drift compared to 8-bit or 4-bit quantization. |
| **FP8 (E4M3)** | 8 | 0.5× | 8-bit float with 4-bit exponent and 3-bit mantissa. Hardware-accelerated on Hopper and Blackwell Tensor Cores. The exponent provides dynamic range that adapts to different weight magnitudes. |
| **FP8 (E5M2)** | 8 | 0.5× | 8-bit float with 5-bit exponent and 2-bit mantissa. Wider dynamic range, lower mantissa precision. Primarily used for gradient computation during training, less common for inference weights. |

Engines may internally mix FP8 formats – for example, E4M3 for weights and E5M2 for accumulation. This is an implementation detail and not an operator-controlled choice.
| **INT8** | 8 | 0.5× | 8-bit integer. Fixed-range quantization. Older standard, largely superseded by FP8 on hardware that supports it. Still relevant on Ampere and older GPUs without native FP8 Tensor Cores. |
| **FP4 / NVFP4** | 4 | 0.25× | 4-bit floating point. Hardware-accelerated on Blackwell Tensor Cores (NVFP4). The floating-point exponent provides inherent dynamic range – critical for handling outlier weights without catastrophic clipping. Fundamentally different from integer 4-bit. |
| **INT4** | 4 | 0.25× | 4-bit integer. Software-quantized (used by GPTQ, AWQ, GGUF Q4 variants). Weights stored in INT4, typically dequantized to FP16/BF16 before computation. Quality depends heavily on the quantization method, calibration data, and outlier handling. |
| **INT3 / INT2** | 3 / 2 | 0.19× / 0.125× | Extreme compression. Signal collapse is nearly universal. Only viable for narrow, constrained tasks or research experiments. |

**The critical distinction at 4-bit: FP4 vs. INT4.** Both use 4 bits per weight, but they are not equivalent:

- **Hardware-native FP4 (NVFP4 on Blackwell):** The Tensor Cores compute directly in this format. No dequantization step. The floating-point exponent gives each weight dynamic range, meaning outlier values are represented with proportionally less relative error than in integer formats.
- **Software INT4 (GPTQ, AWQ, GGUF Q4):** Weights are stored in INT4, then dequantized to a higher-precision format (FP16 or BF16) before the matrix multiplication happens. The integer format has fixed range – all values share the same scale factor per group. Outliers either get clipped or require additional mechanisms (scaling, grouping, mixed precision) to preserve them.

"Q4" is a family label, not a physics constant. Two models both described as "4-bit" can have fundamentally different quality profiles depending on whether they use floating-point or integer representation, how outliers are handled, and whether the compute path is hardware-native or software-emulated. (Rule-of-thumb)

### The Signal Decay Curve

Precision degradation is not linear. It follows a **cliff pattern** where quality drops gradually at first, then sharply beyond a threshold:

**BF16 → FP8 (weight precision):** Often near-indistinguishable in output quality. This transition is frequently described as "free" – but that claim is conditional. Near-lossless FP8 requires: (a) hardware with native FP8 Tensor Cores (Hopper or Blackwell), (b) an engine with high FP8 kernel coverage across all layer types, and (c) a task that is not at the extreme sensitivity edge (strict JSON schema, very long context retrieval, or MoE routing with tight expert margins). When all three conditions are met, FP8 is genuinely close to lossless. When any one is missing, degradation can be measurable. (Rule-of-thumb)

**FP8 → 4-bit (weight precision):** This is where the **Capability Cliff** begins. For simple, forgiving tasks – chat, summarization, general Q&A – the degradation is often acceptable. For tasks that depend on precise computation – multi-step reasoning, strict structured output, code generation, tool calling – the quality loss becomes noticeable and sometimes severe. The exact cliff location depends on the quantization method, the model's outlier distribution, and the task complexity.

**4-bit → 3-bit / 2-bit:** Signal collapse. The model's weight values are approximated so coarsely that meaningful distinctions between similar concepts are lost. Responses become incoherent, factually unreliable, or repetitive. Not viable for general-purpose use. (Rule-of-thumb)

### The Central Tradeoff: Model Size × Precision

This is the most common operator decision: "Should I run a larger model at lower precision, or a smaller model at higher precision, given the same VRAM budget?"

**The mechanism behind the tradeoff:** A model's general knowledge is distributed across millions of parameters. Reducing fidelity per parameter slightly affects each one, but the aggregate knowledge survives because redundancy absorbs the noise. However, sequential reasoning is not redundant – each step depends on the precision of the previous step. Structured output requires exact token sequences – noise that would be invisible in fluid text can break a JSON bracket.

This creates a split:

- **Broad-knowledge tasks** (general Q&A, summarization, creative writing) → favor model size. A larger model at 4-bit retains more total knowledge than a smaller model at 8-bit, because the knowledge is distributed and resilient to per-parameter noise.
- **Precision-dependent tasks** (multi-step reasoning, code generation, strict schema output, tool calling) → favor per-parameter fidelity. A smaller model at 8-bit may produce more reliable outputs than a larger model at 4-bit, because these tasks depend on sequential precision that quantization noise disrupts.

There is no universal rule. The crossover point depends on: model architecture (MoE models have additional router sensitivity – see 1D.6), the specific quantization method (see 1D.4), and the task profile. The Step-Down Protocol at the end of this subsection provides a practical method for finding the crossover empirically.

> **Cross-reference:** Section 0.1 provides the VRAM tables that define the feasible size × precision combinations for the DGX Spark. This subsection explains what each combination *does to output quality*.

### Why Some Models Die at Q4: The Outlier Problem

Not all weights are equal. Neural networks develop **outlier weights** – a small number of parameters with values far larger than the rest of the weight distribution. These outliers carry disproportionate information about the model's learned representations. Naively quantizing them into the same low-bit range as normal weights causes massive information loss, because the large values get clipped or rounded to the same discrete levels as values that are orders of magnitude smaller.

This is the mechanism behind roughly 70% of "Q4 lobotomy" stories. The model doesn't degrade uniformly – specific capabilities collapse because the weights critical to those capabilities were in the outlier distribution and got damaged. (Rule-of-thumb)

**Which layers are most sensitive** (general pattern, varies by model):

- **First and last transformer layers** – these handle input representation and output generation. Damage here affects everything.
- **Attention projection matrices** (Q, K, V, O projections) – these determine what the model attends to. Outlier damage here degrades retrieval, context tracking, and coherence.
- **MoE router/gating weights** – these make discrete expert-selection decisions where small value differences flip the choice entirely. See 1D.6 for the mechanism.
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

| Task | BF16 → FP8 | FP8 → 4-bit | 4-bit → 3-bit |
|------|-----------|-------------|---------------|
| General chat / conversation | None | Minor | Severe |
| Instruction following | None | Minor–Moderate | Severe |
| Creative writing | None | Minor | Moderate–Severe |
| Code generation | None–Minor | Moderate | Broken |
| Multi-step reasoning chains | Minor | Moderate–Severe | Broken |
| Tool-use / JSON schema adherence | Minor | Moderate–Severe | Broken |
| MoE routing consistency | Minor | Variable (model-dependent) | Broken |
| Long-context retrieval (>32K) | Minor | Moderate (KV-precision-dependent) | Broken |

> The pattern: tasks tolerant of token-level variation (chat, creative writing) degrade slowly. Tasks requiring exact sequences (JSON, code) or sequential precision (reasoning chains) degrade fast. Tasks involving discrete decisions (MoE routing) degrade unpredictably.

> ⚠️ **The table shifts.** Engine improvements, new quantization methods, and quantization-aware training all move the cliff location. Use this as a starting hypothesis for your own testing, not as permanent truth.

### ⚠️ Common Traps

- **"All Q4 are the same."** Q4_0, Q4_K_S, Q4_K_M (GGUF), GPTQ-4bit, AWQ-4bit, and NVFP4 are all labeled "4-bit" but differ dramatically in quality. The bit-width is a family label. The method, calibration, outlier handling, and number format (integer vs. float) determine actual quality.
- **"My model is Q4, so everything runs at 4-bit."** No. The weights are 4-bit. The KV-cache and compute precision are set separately by the engine. A Q4 model with FP16 KV-cache behaves measurably differently from the same model with Q4 KV-cache. Always check what all three surfaces are set to.
- **"Benchmarks say Q4 is fine."** Benchmarks test average performance across a standardized test set. Your hardest use case – the one that actually matters in production – may be in the tail that degrades first. Benchmark averages hide the cliff.
- **"I'll use the smallest quantization that fits in VRAM."** VRAM for weights is not your total VRAM budget. KV-cache, context window, activations, and engine overhead all need space beyond the model weights. A model that "fits" at Q4 may OOM at 8K context because the KV-cache has no room. (→ Section 0.1 for VRAM budget breakdown)
- **"FP8 is always safe."** FP8 is often an excellent tradeoff, but "near-lossless" is conditional on hardware-native FP8 Tensor Cores, consistent FP8 KV-cache handling, and adequate engine kernel coverage. On hardware without native FP8, "FP8" may mean FP8 storage with FP16 compute – a different speed and quality profile.

### 🔧 Operator Reality Check

If your model suddenly produces worse output after switching to a quantized version, and you're sure the prompt template is correct (→ 5B.2), check three things in this order:

1. **KV-cache precision** – Is it set appropriately for your context length? Low-precision KV-cache at long context is the most common hidden cause of degradation.
2. **Quantization method vs. model fit** – Does the quantization method handle this model's outlier distribution well? Different models have different outlier profiles; a method that works well on Llama may perform poorly on Qwen or vice versa.
3. **Weight precision itself** – Is the bit-width too low for your specific task?

Most operators jump to (3) first. But (1) and (2) are the actual root cause more often than expected.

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

---

## 1D.2 🟡 Native Training Precision
### "Where the Model Starts"

> **Scope:** What precision format the model was originally trained in, why it matters as the baseline for all quantization decisions, and what quantization-aware training changes. Does NOT cover quantization methods applied after training (that is 1D.4). **Surfaces affected:** Establishes the ceiling for Weight Precision.

### Training Precision Is Your Quality Ceiling

Every model has a native precision – the bit-width used during training. This is the "master recording." You can compress it (quantize down) but you cannot enhance it (converting BF16 to FP32 adds zero quality and wastes VRAM).

Most modern models (2023 onward) train in **BF16** (Brain Float 16), often with FP32 master weights used only for gradient accumulation during training. The checkpoint released for inference is BF16. This is the ceiling: inference at BF16 reproduces the trained model faithfully. Anything below BF16 is compression.

### Why BF16 Dominates

BF16 has 8 exponent bits and 7 mantissa bits. FP16 has 5 exponent bits and 10 mantissa bits. The wider exponent range of BF16 prevents overflow and underflow during the extreme value ranges encountered in training (gradient magnitudes can span many orders of magnitude). For inference, where values are more constrained, BF16 and FP16 are functionally equivalent as "full precision." The differences (BF16's wider range vs. FP16's finer granularity) rarely cause noticeable quality drift at inference time – that drift is dwarfed by the impact of quantizing to 8-bit or 4-bit. (Rule-of-thumb)

### Mixed-Precision Training

Many training setups use FP32 master weights for numerical stability during gradient accumulation, with BF16 for forward/backward passes. The released inference checkpoint is BF16. This means the model was *computed* in BF16 during training, and the BF16 checkpoint is the faithful representation of what was trained – not a downsampled version of some higher-fidelity model.

### Quantization-Aware Training (QAT)

Standard post-training quantization (PTQ) takes a BF16 model and compresses it after training is complete. The model never "saw" quantization noise during learning, so it may have developed weight patterns that are fragile under compression.

**Quantization-Aware Training (QAT)** simulates quantization noise *during* training. The model learns to produce correct outputs even with reduced-precision weights, because the training loss function accounts for quantization effects. Models released with QAT checkpoints degrade significantly less when quantized than models that were only post-training quantized.

This is an emerging technique. When choosing between two models at the same size and quantization level, a QAT-trained variant will almost always outperform a PTQ-compressed one – if a QAT checkpoint is available. Check model cards for "QAT," "quantization-aware," or "FP8/FP4-optimized" mentions.

### 5-Point Mini-Template

- **What it is:** The bit-width used during model training – the maximum fidelity the model ever had.
- **What you gain:** Understanding where "full quality" starts and why converting up (BF16→FP32) is waste.
- **What you lose:** Nothing – this is context, not a choice you make.
- **Who should care:** Anyone evaluating quantized model quality. Your quantized model's output should be compared against the native training precision, not against some idealized "perfect" model.
- **How to verify:** Check the model card or the `config.json` file – the `torch_dtype` field states the inference precision. If it says `bfloat16`, that is your ceiling.

---

## 1D.3 🟡 Hardware-Accelerated Precision
### "What the Silicon Speaks Natively"

> **Scope:** The difference between precision formats that hardware computes natively (dedicated Tensor Core pathways) vs. formats that require software dequantization. This is where the DGX Spark's Blackwell architecture provides its distinctive advantage. Does NOT cover which engines use which hardware paths (that is Section 4). **Surfaces affected:** Compute Precision directly; Weight Precision indirectly (determines whether weight format is a storage format or a compute format).

### Native vs. Emulated: A Physics Distinction

This is the most important distinction in precision-performance analysis, and it is not a software question – it is a hardware question:

**Hardware-native precision:** The GPU's Tensor Cores have dedicated silicon pathways that accept inputs in this format, perform matrix multiplication, and produce outputs – all without any format conversion. The bits in memory are the bits that enter the computation.

**Software-emulated precision:** Weights are *stored* in a low-precision format to save memory, but *dequantized* (converted to a higher-precision format) before the actual matrix multiplication. The computation itself happens at the higher precision. The speed benefit comes from reduced memory traffic (fewer bits to load from memory), not from faster math.

**Why this matters for operators:**

- Hardware-native FP8 on Blackwell means: weights are loaded in FP8, matrix math happens in FP8, partial products accumulate in a higher precision (typically FP16 or FP32). The throughput is genuinely doubled relative to BF16 because both the memory transfer and the computation are halved in bit-width.
- Software INT4 (via GPTQ, AWQ, GGUF Q4) means: weights are stored in INT4, loaded from memory as INT4 (saving bandwidth), then dequantized to FP16/BF16 for the actual GEMM computation. The speed gain is real (less memory traffic is the primary bottleneck on most hardware), but the compute step is still at 16-bit. The dequantization may be fused into the GEMM kernel (minimal overhead) or separate (additional latency), depending on engine implementation. (⏳ Verify)
- Hardware-native NVFP4 on Blackwell is fundamentally different from software INT4: the Tensor Cores process 4-bit floating point directly, combining the memory savings of 4-bit with actual 4-bit compute throughput. Additionally, the floating-point format provides inherent dynamic range through its exponent bits, giving it better outlier tolerance than fixed-range integer quantization – a quality advantage independent of the speed advantage.

### GPU Generation Map

The precision formats that hardware accelerates natively have expanded with each GPU generation:

| GPU Generation | Examples | Natively Accelerated Formats |
|---------------|----------|------------------------------|
| Turing (2018) | RTX 2080 | FP16, INT8 (first Tensor Cores) |
| Ampere (2020) | A100, RTX 3090 | FP16, BF16, TF32, INT8 |
| Ada Lovelace (2022) | RTX 4090 | FP16, BF16, TF32, INT8, FP8 (limited) |
| Hopper (2022) | H100 | FP16, BF16, TF32, INT8, **FP8 (E4M3, E5M2)** – full support |
| Blackwell (2024) | B200, GB10 (Spark) | FP16, BF16, TF32, INT8, FP8, **NVFP4** |

(Rule-of-thumb – specific Tensor Core capabilities depend on the exact chip variant and CUDA compute capability)

Every format not on this list for your GPU generation is software-emulated. It may still work – but the performance characteristics are different.

### DGX Spark Spotlight

The Spark's Blackwell GPU (GB10) has 5th-generation Tensor Cores with native FP4 and FP8 support. The operational implications:

- **FP8 inference** is the high-fidelity option for precision-sensitive tasks (reasoning, code, strict schema, tool calling). It achieves near-BF16 quality with roughly double the throughput – because both memory transfer and compute are halved. On the Spark, FP8 is not a compromise. It is the precision level the hardware was optimized for.
- **NVFP4 inference** achieves the highest throughput with measurable but often acceptable quality cost. The floating-point exponent provides better outlier handling than integer Q4 methods. For tasks that tolerate moderate precision loss (chat, summarization, general RAG), NVFP4 offers the best throughput-per-VRAM tradeoff on Blackwell hardware.
- **BF16 inference** reproduces the trained model faithfully but consumes 2× the VRAM and bandwidth of FP8, with no measurable quality benefit on tasks where FP8 is near-lossless. On the Spark, BF16's primary role is as a quality reference for the Step-Down Protocol (1D.1), not as a production precision level.

### Platform Adaptation Note

The relationship between precision and hardware is specific to each platform:

- **Consumer GPUs (RTX 4090 / Ada Lovelace):** FP8 partially supported via Tensor Cores. No native FP4. Primary precision path: software INT4/INT8 via GPTQ, AWQ, or GGUF. The dequantization overhead is mitigated by fused kernels in well-optimized engines, but the compute still happens at FP16. (⏳ Verify)
- **Apple Silicon (M-series):** No Tensor Cores. All quantization is software-implemented via the unified memory architecture and GPU compute units. GGUF is the dominant format because it supports efficient CPU/GPU memory splitting. Performance characteristics differ entirely from NVIDIA GPU inference – memory bandwidth and compute paths are different. (⏳ Verify)
- **Older NVIDIA GPUs (Ampere, Turing):** No FP8 or FP4 hardware support. BF16/FP16 are the native full-precision formats. INT8 is hardware-accelerated. INT4 is software-only. Quantization strategy on these GPUs is primarily about fitting models into limited VRAM, not about accessing hardware-accelerated lower-precision compute.

### 5-Point Mini-Template

- **What it is:** The set of precision formats that your GPU's Tensor Cores process without format conversion.
- **What you gain:** Knowing the difference between "hardware is computing in FP8" (native – fast, efficient) and "engine is storing in INT4 and computing in FP16" (emulated – saves memory, compute unchanged).
- **What you lose:** Nothing – this is the physics of your hardware.
- **Who should care:** Every operator choosing between quantization formats. The native path is always the first choice when quality is acceptable.
- **How to verify:** Check your GPU's compute capability and the engine's kernel support documentation. (⏳ Verify)

---

## 1D.4 🟡 Quantization Formats
### "The Packaging"

> **Scope:** The major quantization methods and file formats – what they do mechanically, how they differ in approach, and which runtime ecosystem uses which. Concept-level explanations only: no CLI flags, no configuration parameters (those belong in Section 4/5). **Surfaces affected:** Weight Precision directly. KV-cache and Compute precision are engine-determined, not format-determined.

### What Quantization Does Mechanically

Quantization maps continuous high-precision weight values to a smaller set of discrete lower-precision values. The mapping is irreversible – information is permanently lost. Different methods differ in how they choose the mapping, specifically:

- **Calibration strategy:** What data (if any) is used to determine optimal quantization parameters. Methods that use calibration data can adapt to the specific model's weight distribution.
- **Outlier handling:** How the method treats the small number of high-magnitude weights that carry disproportionate information (see the Outlier Problem in 1D.1).
- **Granularity:** Whether quantization parameters are shared per-tensor, per-channel, or per-group. Finer granularity (smaller groups) provides more precise quantization but incurs more overhead. Typical group sizes range from 32 to 128.
- **Number format:** Integer (fixed range, shared scale) vs. floating point (dynamic range via exponent). At the same bit-width, floating-point formats handle outliers more naturally.
- **Scope:** Weight-only (quantize parameters only, activations stay at full precision) vs. weight+activation (quantize both). Most popular formats are weight-only.

### Weight-Only vs. Weight+Activation Quantization

**Weight-only quantization** (GPTQ, AWQ, GGUF, EXL2): Compresses stored model parameters. Activations – the intermediate computation results that flow between layers – remain at full precision (FP16/BF16). The KV-cache precision is controlled separately by the engine.

**Weight+activation quantization:** Compresses both weights and runtime activations. This saves more memory (activations can be a significant portion of runtime VRAM at long context lengths) and can increase throughput, but introduces noise into intermediate computations – compounding with weight quantization noise. More aggressive and riskier for precision-sensitive tasks.

**Practical implication:** When someone says "4-bit model," they almost always mean weight-only 4-bit. The activations and KV-cache are still at 16-bit unless explicitly configured otherwise. This is why a "Q4 model" can still consume substantial VRAM at long context lengths – the KV-cache at FP16 grows with every token.

### Format Landscape

| Format | Approach | Typical Bits | Outlier Strategy | Primary Ecosystem |
|--------|----------|-------------|-----------------|-------------------|
| **GGUF (K-Quants)** | Importance-weighted mixed precision per layer | 2–8 mixed | Allocates more bits to sensitive layers (attention, first/last), fewer to robust layers (middle FFN) | llama.cpp, Ollama, LM Studio |
| **GPTQ** | Post-training, calibration-based error minimization | 4, 8 | Minimizes reconstruction error on a calibration dataset, implicitly protecting critical weights | vLLM, AutoGPTQ, TGI (⏳ Verify) |
| **AWQ** | Activation-aware weight channel protection | 4 | Identifies salient weight channels (those that move activations most) and protects them through scaling | vLLM, AutoAWQ, TGI (⏳ Verify) |
| **EXL2** | Per-layer continuous bits-per-weight optimization | 2–8 (fractional bpw) | Fine-grained bit budget allocation across layers, optimized for total model error | ExLlamaV2 |
| **BitsAndBytes (NF4)** | Normal Float quantization | 4 | Assumes normally distributed weights, maps to information-theoretically optimal 4-bit representation | HuggingFace Transformers |
| **Native FP8 / NVFP4** | Hardware-native precision conversion at load time | 8 / 4 | Floating-point exponent provides inherent dynamic range (not a post-training method – the engine converts BF16 weights to hardware-native format on the fly) | vLLM, TensorRT-LLM (⏳ Verify) |

> **Native FP8/NVFP4 is architecturally different from the other entries.** Post-training quantization methods (GPTQ, AWQ, etc.) modify the weight file itself – the quantized weights are saved to disk in the new format. Native FP8/NVFP4 leaves the original BF16 weights intact and converts them at model load time using the engine's latest optimized kernels. This means the same BF16 model file benefits from improved quantization algorithms as engines are updated – without re-downloading the model.

### Calibration: The Hidden Quality Factor

Post-training quantization methods that use calibration data (GPTQ, AWQ) determine their quantization parameters by running sample data through the model and observing which weights matter most. The quality of this calibration directly affects the quantized model's performance:

- **Calibration set matches your use case:** The quantization protects the weights that matter for your tasks. Tool-use capability is preserved because the calibration included structured output examples.
- **Calibration set mismatches your use case:** The quantization optimizes for the wrong distribution. A model calibrated on English Wikipedia may sacrifice the weights critical for JSON schema adherence, code generation, or non-English languages – even though the overall perplexity looks fine.

This is a common hidden cause of "this quantization is bad" reports. Two GPTQ quantizations of the same model with different calibration datasets can produce meaningfully different quality on specific tasks. The calibration set is rarely disclosed in quantization metadata.

**Operator relevance:** If a quantized model is suspiciously bad at a specific task that the full-precision version handles well, and the quantization method and bit-width seem adequate, the calibration data may be the cause. Try a different quantization (e.g., AWQ instead of GPTQ, or a GGUF K-quant from a different provider) before concluding that the bit-width is too low.

**GGUF and Imatrix files:** In the GGUF ecosystem, calibration manifests as `.imatrix` (importance matrix) files. An imatrix records which weights matter most for a given calibration dataset, and the quantizer uses it to allocate bits more carefully. GGUF quantizations made *with* an imatrix generally outperform those made *without* one at the same Q-level – especially at aggressive quantizations (Q3, Q4). If you encounter `.imatrix` files alongside GGUF quants, they are the calibration data that guided the quantization, not model weights.

### GGUF K-Quant Naming Convention

GGUF is the most common format in the local LLM ecosystem and uses a naming convention that encodes the quantization strategy:

**Q{n}\_{type}\_{size}** – where:
- **{n}** = nominal bit-width (2–8)
- **{type}** = quantization method (0 = naive uniform, K = importance-weighted K-quant)
- **{size}** = quality tier within that method (S = Small/fast, M = Medium/balanced, L = Large/quality)

**The K-quant difference:** K-quants allocate bits non-uniformly across layers. Sensitive layers (attention projections, embeddings, first/last transformer blocks) receive more bits. Robust layers (middle FFN layers) receive fewer. This is why **Q4_K_M significantly outperforms Q4_0** – same nominal bit-width, but the bits are distributed intelligently.

**Common Q-levels, roughly ordered by quality:**

Q8_0 → Q6_K → Q5_K_M → Q5_K_S → Q4_K_M → Q4_K_S → Q3_K_M → Q3_K_S → Q2_K

General guidance: Q5_K_M and above is generally safe for most tasks. Q4_K_M is the most common "good enough" point in community usage. Below Q3_K_M, expect significant capability degradation – the bit budget is too tight for most models to preserve complex reasoning, structured output, or long-context fidelity. (Rule-of-thumb)

### Choosing a Format: Decision Logic

This is not a quality ranking. It is a compatibility and workflow question:

**1. "What engine are you using?"** This is the primary constraint. Each engine supports specific formats, and format-engine mismatch means it won't load at all. (→ Section 4.2 for the compatibility matrix)

**2. "Does your hardware have native FP8 or FP4?"** If yes (Hopper, Blackwell), the native precision path through the engine is the primary choice. You load a BF16 model file and the engine converts to FP8/NVFP4 at load time using optimized hardware paths. If no, you need a pre-quantized format (GGUF, GPTQ, AWQ, EXL2).

**3. "Do you need CPU offloading?"** If you must split the model between GPU and CPU memory (because it doesn't fit entirely on the GPU), GGUF is the only major format designed for efficient CPU/GPU split inference. Other formats assume GPU-only execution.

**4. "Do you want maximum quality per bit on consumer GPUs?"** If running on RTX 4090 or similar without native FP4, and your engine supports it, EXL2 provides the finest-grained bit allocation. AWQ generally outperforms GPTQ at the same bit-width due to better outlier handling. GGUF K-quants offer the broadest compatibility.

> **On format quality rankings:** Community reports sometimes rank formats (e.g., "EXL2 > AWQ > GPTQ at 4-bit"). These are rough heuristics based on aggregate experience that depend heavily on: calibration data used, group size configuration, the specific model's weight distribution, and the evaluation task. They are useful as starting points but should not be treated as physics. A GPTQ quantization with well-matched calibration data can outperform an AWQ quantization with mismatched calibration at the same bit-width.

### ⚠️ Common Traps

This subsection is 🟡, but quantization format confusion is among the most common operator errors, so a traps box is included:

- **"GGUF Q4_K_M is the same as NVFP4."** No. GGUF is a software storage+compute format optimized for CPU/GPU split inference. NVFP4 is a hardware compute format on Blackwell Tensor Cores. Same nominal bit-width, different number formats (integer-based vs. floating-point), different compute paths, different speed profiles, different quality characteristics.
- **"I'll use GPTQ because the tutorial said so."** Check the date of the tutorial. The quantization ecosystem evolves rapidly. AWQ has largely supplanted GPTQ for new quantizations in many community workflows due to better outlier handling. (🗓 Snapshot 2025-06)
- **"EXL2 is always best quality."** Only relevant if your engine is ExLlamaV2. And mixed-bpw means the stated "3.5 bpw" is an average – some layers may be at 2-bit while others are at 6-bit. Comparing "3.5 bpw EXL2" to "Q4_K_M GGUF" is not apples-to-apples because the bit allocation strategies differ fundamentally.
- **"I quantized it myself so it must be good."** Self-quantized models depend entirely on your calibration data, group size, and settings. Without a representative calibration set, you may produce a quantization that looks fine on perplexity but fails on your actual use case.

---

## 1D.5 🟡 Precision Impact on Speed
### "The Throughput Dividend"

> **Scope:** How reduced precision translates to higher tokens/s, the mechanisms behind speed gains, and where gains are real vs. theoretical. Does NOT provide specific tokens/s measurements for models (that is Part II: Evaluation). **Surfaces affected:** All three – weight precision affects memory traffic, KV-cache precision affects per-token overhead, compute precision affects FLOPS throughput.

### Two Independent Mechanisms

Lower precision increases inference speed through two independent channels, and understanding which one matters in which situation prevents misinterpreting benchmarks:

**1. Reduced memory traffic** – Fewer bits per weight means less data transferred from memory to compute units per operation. Since inference on most hardware (including the DGX Spark at ~273 GB/s) is **memory-bandwidth-bound** during token generation, this is often the dominant speed factor.

**2. Higher compute throughput** – Hardware-native lower-precision formats (FP8, NVFP4 on Tensor Cores) process more operations per clock cycle. The silicon pathways for 8-bit math are physically denser than for 16-bit math, fitting more parallel operations.

Software-emulated quantization (GPTQ, AWQ, GGUF on GPUs without native support for the storage format) provides primarily the first benefit. The weights travel as fewer bits through the memory bus, but the actual GEMM computation happens at FP16/BF16 after dequantization. The compute step is not faster – only the memory transfer is.

Hardware-native precision (FP8, NVFP4 on Hopper/Blackwell) provides **both** benefits simultaneously. This is the fundamental speed advantage of hardware-native formats.

### Prefill vs. Decode: Where Precision Helps

Inference has two distinct phases with different bottlenecks:

| Phase | What Happens | Primary Bottleneck | How Precision Helps |
|-------|-------------|-------------------|-------------------|
| **Prefill** | Processing the entire input prompt in parallel | **Compute-bound** (many tokens processed simultaneously, large matrix multiplications) | Hardware-native lower precision = more FLOPS per cycle. Software-emulated quant helps less because compute is still at FP16. |
| **Decode** | Generating output tokens one at a time | **Bandwidth-bound** (each token requires loading the full model weights from memory) | ALL quantization helps – fewer bits per weight = less data to load per token. This is where quantization shines most. |

**Operator takeaway:** Quantization provides its largest speed benefit during decode (long output generation). For workloads dominated by long input prompts with short outputs (prefill-heavy), only hardware-native precision formats give the full speed benefit. Software-emulated quantization still helps via reduced memory traffic during prefill, but the compute bottleneck limits the gain.

### Theoretical vs. Real Scaling

- **Theoretical:** BF16 → FP8 halves the bits per weight → up to 2× less memory traffic → up to 2× faster decode. FP8 → FP4 halves again → up to 4× vs. BF16.
- **Real-world limits:** Non-weight memory (KV-cache, activations, engine overhead) does not scale with weight precision. Dequantization overhead for software-emulated formats. Memory bus utilization is rarely 100%. Engine and kernel efficiency vary.
- **Practical expectation:** 60–80% of theoretical speed gain for bandwidth-bound decode on well-optimized engines. Less for prefill-heavy workloads. (Rule-of-thumb)

### Precision × KV-Cache Budget Interaction

Lower weight precision has a secondary speed benefit that is often overlooked: **freeing VRAM for KV-cache.**

Running a model at 4-bit instead of 16-bit frees roughly 75% of the weight VRAM. This freed space can be used for:
- **More context length** – larger KV-cache allows longer conversations or documents
- **More concurrent requests** – each request needs its own KV-cache allocation
- **Both** – within the VRAM budget that weights no longer consume

But this benefit has a subtle interaction: if the KV-cache itself is also at lower precision (to save even more VRAM or increase speed), the context fidelity degrades (see 1D.6). The operator is managing a two-dimensional tradeoff:

- **Aggressive weight quant + high KV-cache precision:** Maximum context length and fidelity. The model is compressed but its "attention memory" is sharp.
- **Aggressive weight quant + aggressive KV-cache quant:** Maximum throughput and concurrency. But context quality risk increases, especially at long sequence lengths.

> **Cross-reference:** Section 1A.4 (KV-cache VRAM mechanics) provides the formulas for KV-cache memory consumption at different precision levels. Section 0.1 provides the total VRAM budget for the Spark.

---

## 1D.6 🟡 Precision Impact on Stability
### "Where the Signal Breaks"

> **Scope:** Non-obvious failure modes caused by reduced precision. Not "the output is slightly worse" but "specific capabilities break in predictable ways." This subsection explains the mechanisms so operators can anticipate and diagnose precision-related failures. **Surfaces affected:** All three, with different failure modes per surface.

### Three Sources of Instability

Tying back to the Three Precision Surfaces: each surface introduces a different type of noise, causing different failure patterns.

**Weight precision noise** – affects the model's stored knowledge and reasoning pathways. Manifests as: weaker reasoning, factual errors in niche domains, degraded coherence in long outputs, reduced instruction-following precision. This is what most people think of when they think "quantization degradation."

**KV-cache precision noise** – affects the model's attention memory during inference. Manifests as: losing track of earlier conversation context, failing to retrieve specific details from long documents, degraded performance on tasks that require precise reference to earlier tokens. This noise accumulates with sequence length – a model may perform normally at 4K tokens but degrade at 32K with low-precision KV-cache.

**Compute precision noise** – affects the arithmetic accuracy of each forward pass. Usually the least impactful of the three because modern engines use higher-precision accumulation (FP32 or BF16) even when the matrix multiplications themselves are at FP8/FP4. Relevant primarily when accumulation is also at reduced precision, or in very deep models where many sequential layers compound small rounding differences.

In practice, most instability is caused by the **interaction** of these three noise sources, not by any one alone.

### Error Locality vs. Error Diffusion

> **Conceptual Lens:** Not all quantization errors are equal. Understanding *where* an error stays contained vs. *where* it propagates forward is the single mental model that explains every failure mode in this subsection.
>
> **Local errors** affect only the immediate token or layer. Examples: word choice variation in chat ("significant" → "substantial"), minor paraphrasing differences, slight shifts in tone. These are absorbed by the natural redundancy of language – the meaning survives even though the exact tokens differ.
>
> **Diffusive errors** propagate forward and amplify through sequential dependencies. Examples: reasoning chains (step N poisons steps N+1 through N+7), tool-call planning (one wrong bracket cascades into parse failure), MoE routing (a flipped expert selection changes everything downstream), long-context attention (a noisy position encoding accumulates across thousands of tokens).
>
> The pattern: quantization noise *compounds* instead of *cancelling* whenever the computation is sequential, involves discrete decisions, or depends on precise retrieval across distance. Every failure mode below – MoE router flips, context fidelity loss, structured output breaks, reasoning chain divergence – is a specific instance of error diffusion.

### MoE Router Sensitivity

Mixture-of-Experts models (→ 1A.1b) have a specific vulnerability to quantization that dense models do not share. The vulnerability is concentrated in the **router/gating mechanism**, not distributed across all parameters.

**The mechanism:** The MoE router examines each token and assigns it to one or more experts based on gating scores. These scores are often close together – the "best" expert may score only slightly higher than the "second best." Quantization noise in the router weights can flip this ranking, sending the token to a different expert than the full-precision model would have chosen.

**Why this matters:** Unlike weight noise in FFN layers (which creates gradual degradation), a router flip is a **discrete decision change**. The token either goes to Expert 3 or Expert 7 – there is no "partially goes to Expert 3." This means MoE quantization artifacts tend to be inconsistent: the same prompt may produce high-quality output on one run and notably worse output on another, depending on whether specific routing decisions flipped.

**What is and isn't sensitive:**
- **Router/gating weights:** Highly sensitive. Small value changes flip expert selection. This is the primary source of quantization instability in MoE models.
- **Expert FFN weights:** React to quantization similarly to dense FFN layers. Not inherently more sensitive than their dense counterparts.
- **Total MoE sensitivity** depends on: (a) how many experts the router selects from (top-2 from 8 is more robust than top-2 from 64 – fewer options means wider margins), (b) how close the gating scores are for a given input (tight margins = more flip risk), and (c) whether the quantization method specifically protects router weights (most general-purpose methods do not treat router weights specially).

**Practical consequence:** If a quantized MoE model produces inconsistent quality on semantically similar prompts – good output on attempt 1, mediocre on attempt 2 – suspect router instability before blaming the prompt or the model. A dense model with the same quantization level will not exhibit this pattern.

### Context Fidelity Under Quantization

The common observation that "quantization shortens your reliable context window" is real, but the mechanism is more complex than "weights are noisy." Three noise sources contribute:

**Weight noise in attention projections:** The Q, K, V, and O projection matrices determine how the model computes attention – what it "looks at" across the context window. Quantization noise in these matrices makes the attention patterns noisier, which degrades the model's ability to precisely retrieve information from earlier in the sequence. The effect is mild at short context (the signal-to-noise ratio is high) and compounds at long context (more positions competing for attention, each with slightly noisier scores).

**KV-cache precision:** The cached key and value states *are* the model's memory of previous tokens. If these states are stored at lower precision, the model's recall of earlier context is degraded at the source – not because it attends poorly, but because the memories themselves are fuzzy. This is often the single biggest contributor to long-context degradation in quantized models, and it is controlled independently of weight precision.

**RoPE accumulation errors:** Rotary Positional Embeddings encode token position through trigonometric functions applied to attention vectors. These functions involve precise angle calculations. At reduced precision, small rounding errors in position encoding accumulate across the sequence, causing the model to "misjudge" how far apart tokens are. The effect is minimal at short context and compounds with distance.

"When a quantized model loses context fidelity at long sequence lengths, it is typically the combination of all three – not any single factor. Diagnosing the cause requires testing: try higher KV-cache precision first (often the highest-leverage fix), then higher weight precision, then shorter context." (Rule-of-thumb)

### Structured Output and Tool Calling Fragility

JSON schema adherence, function call formatting, and structured output reliability degrade faster under quantization than free-form text generation. The mechanism is specific:

**Free-form text** is tolerant of token-level variation. If the model would have generated "significant" at full precision but generates "substantial" at reduced precision, the output is different but not broken. Language has natural redundancy that absorbs noise.

**Structured output** requires **exact token sequences**: `{"name":` must be exactly those tokens in exactly that order. These sequences depend on sharp probability peaks at specific tokens. Quantization noise slightly flattens probability distributions, reducing the height of these peaks. In most cases, the correct token still has the highest probability. But in edge cases – especially after many turns of conversation, or with complex nested schemas – the noise can cause the second-most-likely token to overtake the correct one. A missing comma, a wrong bracket type, or a hallucinated field name follows.

**Interaction with KV-cache:** In multi-turn tool-calling conversations, the schema context (function definitions, previous tool calls, response formats) is stored in the KV-cache. Low-precision KV-cache can lose schema fidelity over turns, causing the model to "drift" from the required format even though it was correct in earlier turns.

**Interaction with grammar enforcement:** Engine-level schema enforcement (→ 6.3) can constrain the output to valid JSON regardless of quantization noise. But this is a symptom fix, not a root cause fix. The model's *intended* output is still noisy – the grammar just rejects invalid tokens and forces alternatives. In severe cases, this produces syntactically valid but semantically wrong output (correct brackets, wrong content).

### Reasoning Chain Degradation

Multi-step reasoning is sequential computation: step N depends on the output of step N-1. This makes it fundamentally different from tasks where each token is relatively independent.

**The compounding mechanism:** At full precision, each reasoning step produces a small distribution of likely next thoughts. The correct path has the highest probability. At reduced precision, the probability distributions are noisier. At any single step, the noise is usually too small to derail the chain. But over multiple steps, the probability of at least one step deviating from the optimal path increases. If step 3 of a 7-step chain takes a slightly wrong turn, steps 4–7 build on the wrong foundation.

This is not a 7× error magnification. It is a path divergence: the chain explores a reasoning trajectory that the full-precision model would not have taken. The result may still be coherent (it reads like valid reasoning) but reaches the wrong conclusion.

**Reasoning-specialized models** (1B.3 / 1C.5: DeepSeek-R1, QwQ) are particularly affected because their value proposition *is* long chains. A general-purpose model at Q4 degrades across all tasks but may still be useful for casual chat. A reasoning-specialized model at Q4 may lose the specific capability that justified choosing it – making the specialization premium worthless. "If your use case is reasoning-heavy, err on the side of higher precision. The specialization investment is wasted if quantization noise destroys the chains." (Rule-of-thumb)

### The "It Works Until It Doesn't" Pattern

Many quantization-related failures are not gradual degradation but **cliff effects**: the model works correctly for the vast majority of inputs, then catastrophically fails on the few that happen to be near decision boundaries shifted by quantization noise.

This pattern has three operational consequences:
1. **Hard to catch in testing.** A 20-prompt evaluation may not trigger the cliff. The failure appears only at scale or on your most important query.
2. **Intermittent in production.** The same task may succeed one day and fail the next, because the exact inputs differ slightly, placing them on different sides of the shifted boundary.
3. **Easy to misattribute.** Intermittent failures look like prompt issues, template problems, or model randomness. The quantization is rarely the first suspect.

### 🔧 Operator Reality Check

If your quantized model fails intermittently, use this diagnostic:

- **Inconsistent quality on similar prompts** (same question type, varying answer quality): If using an MoE model → suspect router instability (1D.6). The router is flipping expert assignments at the quantization noise boundary. If using a dense model → suspect outlier damage in attention layers.
- **Quality degrades over conversation length** (fine at turn 1, degrades by turn 10): Suspect KV-cache precision. Check whether the KV-cache precision is at the same level as weight precision or lower. Raising KV-cache precision to FP8 or FP16 (if VRAM allows) is often the highest-leverage fix.
- **Structured output breaks intermittently** (valid JSON 90% of the time, syntax errors 10%): Try one precision step higher before adding grammar enforcement. The enforcement masks the symptom without fixing the root cause, and may produce syntactically valid but semantically degraded output.
- **All of the above get worse at longer context:** The three noise sources are compounding. Consider – in order of typical impact: (1) higher KV-cache precision, (2) shorter context window, (3) higher weight precision. (1) is usually the highest-leverage change.

---

## Section Closing: The Precision Decision Framework

Precision selection is a sequence of decisions, not a single choice. The framework below ties the subsections together into a diagnostic path:

**1. Know your ceiling** (1D.2). What was the model trained in? That is your maximum fidelity. Anything above it (e.g., running BF16 inference on a BF16-trained model) is the ceiling. Anything below is compression with trade-offs.

**2. Know your hardware** (1D.3). Does your silicon compute natively at FP8? FP4? Or is everything software-emulated? The answer determines whether lower precision gives you genuine compute speedup or only memory bandwidth savings.

**3. Decide each surface independently** (Three Precision Surfaces). Weight precision, KV-cache precision, and compute precision are three separate decisions. "Q4 everything" is not the only option – and often not the best one. A common pattern: moderate weight compression with high KV-cache precision gives the best balance of throughput and context fidelity. **Most precision failures are misdiagnosed because operators think in one surface.** When output quality degrades, always ask: *which* surface is failing?

**4. Pick your format** (1D.4). Which formats does your engine support? Does the format leverage your hardware's native precision path? On Blackwell, loading BF16 weights into a native NVFP4 or FP8 path is architecturally different (and often better) than loading a pre-quantized GPTQ/AWQ file.

**5. Understand the cost for your task** (1D.1). Consult the failure-order heuristic. If your primary task is reasoning or structured output, the Capability Cliff is closer than for casual chat. If your model is MoE, router stability adds another sensitivity layer.

**6. Validate empirically** (Step-Down Protocol, 1D.1). Run the 3-prompt test. Find your safe floor for this model + task combination. This takes 15 minutes and replaces guesswork with evidence.

**7. Monitor for instability** (1D.6). Know the failure modes for your model type (dense vs. MoE) and task profile. Intermittent failures after deployment may be quantization-related even when they don't look like it.

### 4D Coordinate Example

"DeepSeek-R1 at FP8 on a DGX Spark: MoE-MLA (1A) + Reasoning-Tuned (1B) + Reasoning-Specialized (1C) + FP8 hardware-native (1D). The FP8 preserves router accuracy (critical for MoE, see 1D.6) and reasoning chain fidelity (critical for the specialization, see 1D.6). Going to NVFP4 saves ~50% weight VRAM and increases throughput substantially, but risks router instability and reasoning chain degradation – worth testing with the Step-Down Protocol if throughput is a priority, but not a safe default for this model's primary use case."

---

*Status: v0.2 (Post-Review) – Fixes incorporated*
*File: LIFM_Part_I_Section_1D_Numeric_Precision.md*