# LIFM Part I – Section 3D.2: Precision in Practice
## "Choosing, Measuring, and Surviving Quantization"

> **Last verified:** 2026-03-26
> **Verification scope:** Full retrofit — all claims verified against current sources, cross-references updated to Master Structure v1.0, split from monolithic 1D into 3D.1 (Foundations) + 3D.2 (Practice)
> **Version:** v1.0
> **File:** `LIFM_Part_I_Section_3D2_Precision_in_Practice.md`

---

## What This File Covers

Section 3D.1 established the foundations: precision levels, signal decay, native training precision, and hardware-accelerated formats. It answered: *what precision is and where the quality ceiling comes from.*

This file answers: **what to do about it.**

- **3D.2.1** — Quantization formats: the packaging and ecosystem
- **3D.2.2** — Precision impact on speed: where the throughput gains come from
- **3D.2.3** — Precision impact on stability: where the signal breaks in practice
- **Section Closing** — The Precision Decision Framework: tying Axis D together

The governing causal question remains:

> *"If I reduce precision on surface X, what happens to capability Y – and is the VRAM or speed gain worth it?"*

---

## 3D.2.1 🟡 Quantization Formats
### "The Packaging"

> **Scope:** The major quantization methods and file formats – what they do mechanically, how they differ in approach, and which runtime ecosystem uses which. Concept-level explanations only: no CLI flags, no configuration parameters (those belong in Section 6/7). **Surfaces affected:** Weight Precision directly. KV-cache and Compute precision are engine-determined, not format-determined.

### What Quantization Does Mechanically

Quantization maps continuous high-precision weight values to a smaller set of discrete lower-precision values. The mapping is irreversible – information is permanently lost. Different methods differ in how they choose the mapping, specifically:

- **Calibration strategy:** What data (if any) is used to determine optimal quantization parameters. Methods that use calibration data can adapt to the specific model's weight distribution.
- **Outlier handling:** How the method treats the small number of high-magnitude weights that carry disproportionate information (see the Outlier Problem in 3D.1.1).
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
| **GGUF (K-Quants)** | Importance-weighted mixed precision per layer | 2–8 mixed | Allocates more bits to sensitive layers (attention, first/last), fewer to robust layers (middle FFN). IQ variants (IQ4_XS, IQ5_M) offer further refinements. | llama.cpp, Ollama, LM Studio, MLX (via loaders) |
| **AWQ** | Activation-aware weight channel protection | 4 | Identifies salient weight channels (those that move activations most) and protects them through scaling. The default recommendation for 4-bit weight-only quantization — outperforms GPTQ on generalization across tasks. | vLLM, HuggingFace Transformers (native), AutoAWQ, SGLang (From source: arXiv 2504.04823; HF AWQ documentation) |

> **TGI (Text Generation Inference):** HuggingFace's TGI was put into maintenance mode in December 2025. It no longer accepts new features — only bug fixes and security patches. Operators are encouraged to use community runtimes such as vLLM, SGLang, llama.cpp, or MLX for new deployments. Legacy TGI deployments remain functional but should not be used as a basis for new projects. (From source: Julien Chaumond, HuggingFace co-founder, LinkedIn announcement, 2025-12-11)

| **GPTQ** | Post-training, calibration-based error minimization | 4, 8 | Minimizes reconstruction error on a calibration dataset, implicitly protecting critical weights. Legacy-leaning: AutoGPTQ was archived in April 2025; the community successor is **GPTQModel**. Still widely used for existing checkpoints. | GPTQModel + vLLM (From source: AutoGPTQ GitHub archive notice) |
| **EXL2 / EXL3** | Per-layer continuous bits-per-weight optimization | 2–8 (fractional bpw) | Fine-grained bit budget allocation across layers, optimized for total model error. **EXL3** (successor, based on QTIP trellis-coded quantization with Hadamard transforms) achieves higher quality at 2–3 bpw than EXL2 and adds 2–8-bit KV-cache quantization. EXL2 remains widely used for existing checkpoints. | ExLlamaV3 (EXL3), ExLlamaV2 (EXL2, still maintained v0.2.7+), TabbyAPI (From source: turboderp/exllamav3 GitHub; HuggingFace EXL3 model cards) |
| **BitsAndBytes (NF4)** | Normal Float quantization | 4 | Assumes normally distributed weights, maps to information-theoretically optimal 4-bit representation. Primary use: QLoRA fine-tuning. | HuggingFace Transformers |
| **Native FP8 / NVFP4** | Hardware-native precision conversion | 8 / 4 | Floating-point exponent provides inherent dynamic range. Engines convert BF16 weights to hardware-native format at load time — or load pre-quantized FP8/NVFP4 checkpoints directly. | vLLM, TensorRT-LLM, SGLang, MLX, LMDeploy (From source: vLLM FP8 docs; NVIDIA NVFP4 blog; SGLang GitHub) |
| **MXFP4 / MXFP8** | OCP Microscaling standard | 4 / 8 | Open industry format using shared micro-scaling factors per block. Not NVIDIA-proprietary — designed for cross-platform interoperability. | MLX (Apple Silicon), cross-platform inference stacks (From source: Apple WWDC 2025; OCP MX specification) |

> **Native FP8/NVFP4 is architecturally different from the other entries.** Post-training quantization methods (GPTQ, AWQ, etc.) modify the weight file itself – the quantized weights are saved to disk in the new format. Native FP8/NVFP4 can either convert BF16 weights at model load time using the engine's latest optimized kernels, or load pre-quantized checkpoints directly. Pre-quantized FP8/NVFP4 checkpoints are now available for some model families (e.g., Mistral 3 FP8/NVFP4 variants, Qwen3 FP8). When a pre-quantized checkpoint exists from the model publisher, prefer it — the publisher has access to calibration data and model internals that produce better results. (From source: NVIDIA Mistral 3 blog; SGLang GitHub issues)

> 🔭 **Frontier Formats:** Advanced quantization methods for ultra-low-bit compression are an active research area. **HQQ** (Half-Quadratic Quantization) supports 1–8 bits without calibration data. **AQLM** achieves state-of-the-art 2-bit PTQ on several benchmarks. **QuIP#** uses Hadamard transforms and vector quantization for efficient 2–4-bit compression. These methods can make 2–3-bit quantization usable for some models and tasks, but remain research-grade — not mainstream for general-purpose production deployment. If you are severely VRAM-constrained on consumer hardware, they are worth investigating; on the DGX Spark with 128 GB, the native FP8/NVFP4 path is the primary choice. (From source: HQQ GitHub; Together AI QTIP blog; AQLM benchmarks)

### Calibration: The Hidden Quality Factor

Post-training quantization methods that use calibration data (GPTQ, AWQ) determine their quantization parameters by running sample data through the model and observing which weights matter most. The quality of this calibration directly affects the quantized model's performance:

- **Calibration set matches your use case:** The quantization protects the weights that matter for your tasks. Tool-use capability is preserved because the calibration included structured output examples.
- **Calibration set mismatches your use case:** The quantization optimizes for the wrong distribution. A model calibrated on English Wikipedia may sacrifice the weights critical for JSON schema adherence, code generation, or non-English languages – even though the overall perplexity looks fine.

This is a common hidden cause of "this quantization is bad" reports. Two GPTQ quantizations of the same model with different calibration datasets can produce meaningfully different quality on specific tasks. The calibration set is rarely disclosed in quantization metadata.

**Operator relevance:** If a quantized model is suspiciously bad at a specific task that the full-precision version handles well, and the quantization method and bit-width seem adequate, the calibration data may be the cause. Try a different quantization (e.g., AWQ instead of GPTQ, or a GGUF K-quant from a different provider) before concluding that the bit-width is too low.

**GGUF and Imatrix files:** In the GGUF ecosystem, calibration manifests as `.imatrix` (importance matrix) files. An imatrix records which weights matter most for a given calibration dataset, and the quantizer uses it to allocate bits more carefully. GGUF quantizations made *with* an imatrix generally outperform those made *without* one at the same Q-level – especially at aggressive quantizations (Q3, Q4). If you encounter `.imatrix` files alongside GGUF quants, they are the calibration data that guided the quantization, not model weights. (From source: llama.cpp imatrix README)

### GGUF K-Quant Naming Convention

GGUF is the most common format in the local LLM ecosystem and uses a naming convention that encodes the quantization strategy:

**Q{n}\_{type}\_{size}** – where:
- **{n}** = nominal bit-width (2–8)
- **{type}** = quantization method (0 = naive uniform, K = importance-weighted K-quant)
- **{size}** = quality tier within that method (S = Small/fast, M = Medium/balanced, L = Large/quality)

**The K-quant difference:** K-quants allocate bits non-uniformly across layers. Sensitive layers (attention projections, embeddings, first/last transformer blocks) receive more bits. Robust layers (middle FFN layers) receive fewer. This is why **Q4_K_M significantly outperforms Q4_0** – same nominal bit-width, but the bits are distributed intelligently.

**Common Q-levels, roughly ordered by quality:**

Q8_0 → Q6_K → Q5_K_M → Q5_K_S → Q4_K_M → Q4_K_S → Q3_K_M → Q3_K_S → Q2_K

Additionally, **IQ variants** (IQ4_XS, IQ5_M, etc.) offer refined quantization strategies within the GGUF ecosystem — generally slightly better quality-per-bit than their Q-counterparts at the same nominal level.

General guidance: Q5_K_M and above is generally safe for most tasks. Q4_K_M is the most common "good enough" point in community usage. Below Q3_K_M, expect significant capability degradation – the bit budget is too tight for most models to preserve complex reasoning, structured output, or long-context fidelity. (Rule-of-thumb)

### Choosing a Format: Decision Logic

This is not a quality ranking. It is a compatibility and workflow question:

**1. "Does an official quantized checkpoint exist?"** If the model publisher ships an FP8, NVFP4, or AWQ variant, prefer it over third-party quantizations. The publisher has access to training data and model internals — their quantization will almost always be better calibrated. (→ 3D.1.2 on QAT and official checkpoints)

**2. "What engine are you using?"** This is the primary compatibility constraint. Each engine supports specific formats, and format-engine mismatch means it won't load at all. (→ Section 6.2 for the compatibility matrix)

**3. "Does your hardware have native FP8 or FP4?"** If yes (Hopper, Blackwell), the native precision path through the engine is the primary choice. You load a BF16 model file and the engine converts to FP8/NVFP4 at load time, or you load a pre-quantized checkpoint directly. If no, you need a pre-quantized format (GGUF, AWQ, EXL2/EXL3).

**4. "Do you need CPU offloading?"** If you must split the model between GPU and CPU memory (because it doesn't fit entirely on the GPU), GGUF is the only major format designed for efficient CPU/GPU split inference. Other formats assume GPU-only execution.

**5. "Do you want maximum quality per bit on consumer GPUs?"** If running on RTX 4090 or similar without native FP4, and your engine supports it, EXL3 provides the highest quality at 2–3 bpw via trellis-coded quantization, with EXL2 as the established alternative. AWQ generally outperforms GPTQ at the same bit-width due to better outlier handling. GGUF K-quants offer the broadest compatibility.

> **On format quality rankings:** Community reports sometimes rank formats (e.g., "EXL2 > AWQ > GPTQ at 4-bit"). These are rough heuristics that depend on: calibration data used, group size configuration, the specific model's weight distribution, and the evaluation task. AWQ has emerged as the generally preferred 4-bit weight-only method for reasoning workloads, outperforming GPTQ on generalization across tasks. (From source: arXiv 2504.04823) But a well-calibrated GPTQ can still outperform a poorly calibrated AWQ — the method matters less than the calibration.

### ⚠️ Common Traps

This subsection is 🟡, but quantization format confusion is among the most common operator errors, so a traps box is included:

- **"GGUF Q4_K_M is the same as NVFP4."** No. GGUF is a software storage+compute format optimized for CPU/GPU split inference. NVFP4 is a hardware compute format on Blackwell Tensor Cores. Same nominal bit-width, different number formats (integer-based vs. floating-point), different compute paths, different speed profiles, different quality characteristics.
- **"I'll use GPTQ because the tutorial said so."** Check the date of the tutorial. AutoGPTQ was archived in April 2025 and TGI entered maintenance mode in December 2025. The quantization ecosystem evolves rapidly. AWQ is now the generally preferred method for new 4-bit quantizations due to better outlier handling and broader generalization. (From source: arXiv 2504.04823; AutoGPTQ archive; TGI maintenance announcement)
- **"EXL2 is always best quality."** EXL3 now supersedes EXL2 with QTIP-style trellis-coded quantization for higher quality at low bpw. And mixed-bpw means the stated "3.5 bpw" is an average – some layers may be at 2-bit while others are at 6-bit. Comparing "3.5 bpw EXL3" to "Q4_K_M GGUF" is not apples-to-apples because the bit allocation strategies differ fundamentally.
- **"I quantized it myself so it must be good."** Self-quantized models depend entirely on your calibration data, group size, and settings. Without a representative calibration set, you may produce a quantization that looks fine on perplexity but fails on your actual use case. If an official publisher checkpoint exists, it is almost always better.
- **"NVFP4 and MXFP4 are interchangeable."** No. They are both 4-bit float, but use different scaling mechanisms, block sizes, and hardware paths. NVFP4 is NVIDIA-proprietary (Blackwell Tensor Cores). MXFP4 is an open OCP standard (MLX, cross-platform). A model quantized for one cannot be loaded with the other without re-quantization.

---

## 3D.2.2 🟡 Precision Impact on Speed
### "The Throughput Dividend"

> **Scope:** How reduced precision translates to higher tokens/s, the mechanisms behind speed gains, and where gains are real vs. theoretical. Does NOT provide specific tokens/s measurements for models (that is Part II: Evaluation). **Surfaces affected:** All three – weight precision affects memory traffic, KV-cache precision affects per-token overhead, compute precision affects FLOPS throughput.

### Two Independent Mechanisms

Lower precision increases inference speed through two independent channels, and understanding which one matters in which situation prevents misinterpreting benchmarks:

**1. Reduced memory traffic** – Fewer bits per weight means less data transferred from memory to compute units per operation. Since inference on most hardware (including the DGX Spark at ~273 GB/s (From source: NVIDIA DGX Spark datasheet)) is **memory-bandwidth-bound** during token generation, this is often the dominant speed factor.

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

Modern engines increasingly use **chunked prefill** — breaking long prompts into smaller chunks to overlap prefill with decode for concurrent requests. This changes the bottleneck profile slightly (prefill chunks become more bandwidth-influenced), but the fundamental prefill-compute / decode-bandwidth distinction still holds.

### Theoretical vs. Real Scaling

- **Theoretical:** BF16 → FP8 halves the bits per weight → up to 2× less memory traffic → up to 2× faster decode. FP8 → FP4 halves again → up to 4× vs. BF16.
- **Real-world limits:** Non-weight memory (KV-cache, activations, engine overhead) does not scale with weight precision. Dequantization overhead for software-emulated formats. Memory bus utilization is rarely 100%. Engine and kernel efficiency vary.
- **Practical expectation:** 50–70% of theoretical speed gain for bandwidth-bound decode on well-optimized engines. Less for prefill-heavy workloads. Published AWQ benchmarks show ~2.1–2.3× speedup over FP16 at 4-bit on RTX A6000/4090 — roughly 50–60% of the theoretical 4× bandwidth gain. (Rule-of-thumb; From source: AWQ benchmark data; vLLM quantization docs)

### Precision × KV-Cache Budget Interaction

Lower weight precision has a secondary speed benefit that is often overlooked: **freeing VRAM for KV-cache.**

Running a model at 4-bit instead of 16-bit frees roughly 75% of the weight VRAM. This freed space can be used for more context length, more concurrent requests, or both.

But this benefit has a subtle interaction: if the KV-cache itself is also at lower precision (to save even more VRAM or increase speed), the context fidelity degrades (see 3D.2.3). The operator is managing a two-dimensional tradeoff:

- **Aggressive weight quant + high KV-cache precision:** Maximum context length and fidelity. The model is compressed but its "attention memory" is sharp.
- **Aggressive weight quant + aggressive KV-cache quant:** Maximum throughput and concurrency. But context quality risk increases, especially at long sequence lengths.

### KV-Cache Quantization: The New Frontier

With context windows growing to 128K tokens and beyond, KV-cache memory consumption can **exceed the model's weight size** for long-context workloads. This makes KV-cache quantization an operational necessity, not an optimization.

Engines now support explicit KV-cache precision control:

- **vLLM:** `kv_cache_dtype="fp8"` reduces KV-cache memory by ~50% relative to FP16. (From source: vLLM KV-cache quantization discussion)
- **TensorRT-LLM:** Supports FP8 KV-cache on Blackwell, including MLA chunked prefill paths. (From source: NVIDIA TRT-LLM release notes)
- **LMDeploy:** Supports INT8 KV-cache quantization targeting long-context server deployments. (From source: LMDeploy KV INT8 documentation)

The quality impact of KV-cache quantization is distinct from weight quantization: it primarily affects **context fidelity over distance**, not general knowledge or reasoning ability. A model with FP8 KV-cache may perform identically to FP16 KV-cache at 4K context but measurably worse at 64K — because the accumulated precision loss across thousands of cached states degrades retrieval accuracy.

Modern FP8 KV-cache implementations use **per-token or per-channel dynamic scaling** rather than naive static quantization. This protects outlier attention scores — the few key-value pairs with unusually high magnitude that carry critical retrieval information — more effectively than a single global scale factor would. The quality gap between static and dynamically scaled KV-cache quantization widens with sequence length.

> **Cross-reference:** Section 3A.2.2 (KV-cache VRAM mechanics) provides the formulas for KV-cache memory consumption at different precision levels. Section 2.1 provides the total VRAM budget for the Spark.

---

## 3D.2.3 🟡 Precision Impact on Stability
### "Where the Signal Breaks"

> **Scope:** Non-obvious failure modes caused by reduced precision. Not "the output is slightly worse" but "specific capabilities break in predictable ways." This subsection explains the mechanisms so operators can anticipate and diagnose precision-related failures. **Surfaces affected:** All three, with different failure modes per surface.

### Three Sources of Instability

Tying back to the Three Precision Surfaces (3D.1): each surface introduces a different type of noise, causing different failure patterns.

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

Mixture-of-Experts models (→ 3A.1.1) have a specific vulnerability to quantization that dense models do not share. The vulnerability is concentrated in the **router/gating mechanism**, not distributed across all parameters.

**The mechanism:** The MoE router examines each token and assigns it to one or more experts based on gating scores. These scores are often close together – the "best" expert may score only slightly higher than the "second best." Quantization noise in the router weights can flip this ranking, sending the token to a different expert than the full-precision model would have chosen.

**Why this matters:** Unlike weight noise in FFN layers (which creates gradual degradation), a router flip is a **discrete decision change**. The token either goes to Expert 3 or Expert 7 – there is no "partially goes to Expert 3." This means MoE quantization artifacts tend to be inconsistent: the same prompt may produce high-quality output on one run and notably worse output on another, depending on whether specific routing decisions flipped.

**What is and isn't sensitive:**
- **Router/gating weights:** Highly sensitive. Small value changes flip expert selection. This is the primary source of quantization instability in MoE models. Recent research (EAQuant) confirms that quantization of router weights significantly affects routing distributions and introduces router-aware correction methods (EA-RCA) to stabilize routing under low-bit quantization. (From source: arXiv 2506.13329 – EAQuant)
- **Expert FFN weights:** React to quantization similarly to dense FFN layers. Not inherently more sensitive than their dense counterparts.
- **Total MoE sensitivity** depends on: (a) how many experts the router selects from (top-2 from 8 is more robust than top-2 from 64 – fewer options means wider margins), (b) how close the gating scores are for a given input (tight margins = more flip risk), and (c) whether the quantization method specifically protects router weights.

**Mixed-precision as mitigation:** A common pattern in modern inference stacks is to keep router/gating weights at higher precision (FP16/BF16) while quantizing expert FFN weights to FP8 or INT4. This eliminates most router flip risk while still capturing the VRAM and speed benefits of expert quantization. This approach is supported by EAQuant's findings and is a growing practice, though it is not yet a universal default in all engines — check your engine's documentation for mixed-precision MoE support. (From source: arXiv 2506.13329; NVIDIA TRT-LLM MoE release notes)

**Practical consequence:** If a quantized MoE model produces inconsistent quality on semantically similar prompts – good output on attempt 1, mediocre on attempt 2 – suspect router instability before blaming the prompt or the model. A dense model with the same quantization level will not exhibit this pattern.

### Context Fidelity Under Quantization

The common observation that "quantization shortens your reliable context window" is real, but the mechanism is more complex than "weights are noisy." Three noise sources contribute:

**Weight noise in attention projections:** The Q, K, V, and O projection matrices determine how the model computes attention – what it "looks at" across the context window. Quantization noise in these matrices makes the attention patterns noisier, which degrades the model's ability to precisely retrieve information from earlier in the sequence. The effect is mild at short context (the signal-to-noise ratio is high) and compounds at long context (more positions competing for attention, each with slightly noisier scores).

**KV-cache precision:** The cached key and value states *are* the model's memory of previous tokens. If these states are stored at lower precision, the model's recall of earlier context is degraded at the source – not because it attends poorly, but because the memories themselves are fuzzy. This is often the single biggest contributor to long-context degradation in quantized models, and it is controlled independently of weight precision. With context windows reaching 128K tokens and beyond, KV-cache size can exceed the model's weight size — making KV-cache quantization both necessary and high-stakes. (→ 3D.2.2 for KV-cache quantization options)

**RoPE accumulation errors:** Rotary Positional Embeddings encode token position through trigonometric functions applied to attention vectors. These functions involve precise angle calculations. At reduced precision, small rounding errors in position encoding accumulate across the sequence, causing the model to "misjudge" how far apart tokens are. The effect is minimal at short context and compounds with distance. Recent research (Q-ROAR, RotateKV) has developed systematic mitigations — RoPE-aware rescaling and rotation-based corrections — that reduce this accumulation effect, particularly for 2-bit KV-cache quantization at extreme context lengths. (From source: EmergentMind – Q-ROAR topic)

"When a quantized model loses context fidelity at long sequence lengths, it is typically the combination of all three – not any single factor. Diagnosing the cause requires testing: try higher KV-cache precision first (often the highest-leverage fix), then higher weight precision, then shorter context." (Rule-of-thumb)

### Structured Output and Tool Calling Fragility

JSON schema adherence, function call formatting, and structured output reliability degrade faster under quantization than free-form text generation. The mechanism is specific:

**Free-form text** is tolerant of token-level variation. If the model would have generated "significant" at full precision but generates "substantial" at reduced precision, the output is different but not broken. Language has natural redundancy that absorbs noise.

**Structured output** requires **exact token sequences**: `{"name":` must be exactly those tokens in exactly that order. These sequences depend on sharp probability peaks at specific tokens. Quantization noise slightly flattens probability distributions, reducing the height of these peaks. In most cases, the correct token still has the highest probability. But in edge cases – especially after many turns of conversation, or with complex nested schemas – the noise can cause the second-most-likely token to overtake the correct one. A missing comma, a wrong bracket type, or a hallucinated field name follows.

**Interaction with KV-cache:** In multi-turn tool-calling conversations, the schema context (function definitions, previous tool calls, response formats) is stored in the KV-cache. Low-precision KV-cache can lose schema fidelity over turns, causing the model to "drift" from the required format even though it was correct in earlier turns.

**Interaction with grammar enforcement:** Engine-level schema enforcement (→ 8.3) can constrain the output to valid JSON regardless of quantization noise. But this is a symptom fix, not a root cause fix. The model's *intended* output is still noisy – the grammar just rejects invalid tokens and forces alternatives. In severe cases, this produces syntactically valid but semantically wrong output (correct brackets, wrong content). (From source: arXiv 2408.11061 – Structured RAG benchmarks)

### Reasoning Chain Degradation

Multi-step reasoning is sequential computation: step N depends on the output of step N-1. This makes it fundamentally different from tasks where each token is relatively independent.

**The compounding mechanism:** At full precision, each reasoning step produces a small distribution of likely next thoughts. The correct path has the highest probability. At reduced precision, the probability distributions are noisier. At any single step, the noise is usually too small to derail the chain. But over multiple steps, the probability of at least one step deviating from the optimal path increases. If step 3 of a 7-step chain takes a slightly wrong turn, steps 4–7 build on the wrong foundation.

This is not a 7× error magnification. It is a path divergence: the chain explores a reasoning trajectory that the full-precision model would not have taken. The result may still be coherent (it reads like valid reasoning) but reaches the wrong conclusion.

**Reasoning-specialized models** (→ 3B.2.1, 3C.2.2: DeepSeek-R1, QwQ) are particularly affected because their value proposition *is* long chains. These models use extended "thinking tokens" that are strongly sequentially dependent — each thinking step builds on the previous one, creating a long diffusive error path (→ Error Locality vs. Error Diffusion above).

However, the picture is nuanced: well-tuned 4-bit quantization (AWQ, Q4_K_M, EXL2) has been shown to be **near-lossless on reasoning benchmarks** for some models. The cliff is at 3-bit and below, where reasoning quality collapses sharply. (From source: arXiv 2504.04823 – "Quantization Hurts Reasoning?"; arXiv 2505.02390 – DeepSeek-R1 quantization study)

**Operator rule:** If your use case is reasoning-heavy, the safe floor is 4-bit with a good method (AWQ or Q4_K_M). Do not go below without empirical validation via the Step-Down Protocol (3D.1.1). A reasoning-specialized model at 3-bit may lose the specific capability that justified choosing it — making the specialization premium worthless.

### The "It Works Until It Doesn't" Pattern

Many quantization-related failures are not gradual degradation but **cliff effects**: the model works correctly for the vast majority of inputs, then catastrophically fails on the few that happen to be near decision boundaries shifted by quantization noise.

This pattern has three operational consequences:
1. **Hard to catch in testing.** A 20-prompt evaluation may not trigger the cliff. The failure appears only at scale or on your most important query.
2. **Intermittent in production.** The same task may succeed one day and fail the next, because the exact inputs differ slightly, placing them on different sides of the shifted boundary.
3. **Easy to misattribute.** Intermittent failures look like prompt issues, template problems, or model randomness. The quantization is rarely the first suspect.

### 🔧 Operator Reality Check

If your quantized model fails intermittently, use this diagnostic:

- **Inconsistent quality on similar prompts** (same question type, varying answer quality): If using an MoE model → suspect router instability (see MoE Router Sensitivity above). The router is flipping expert assignments at the quantization noise boundary. If using a dense model → suspect outlier damage in attention layers (→ 3D.1.1 Outlier Problem).
- **Quality degrades over conversation length** (fine at turn 1, degrades by turn 10): Suspect KV-cache precision. Check whether the KV-cache precision is at the same level as weight precision or lower. Raising KV-cache precision to FP8 or FP16 (if VRAM allows) is often the highest-leverage fix. (→ 3D.2.2 KV-Cache Quantization)
- **Structured output breaks intermittently** (valid JSON 90% of the time, syntax errors 10%): Try one precision step higher before adding grammar enforcement. The enforcement masks the symptom without fixing the root cause, and may produce syntactically valid but semantically degraded output.
- **All of the above get worse at longer context:** The three noise sources are compounding. Consider – in order of typical impact: (1) higher KV-cache precision, (2) shorter context window, (3) higher weight precision. (1) is usually the highest-leverage change.

---

## Section Closing: The Precision Decision Framework

Precision selection is a sequence of decisions, not a single choice. The framework below ties both 3D files together into a diagnostic path:

**1. Know your ceiling** (3D.1.2). What was the model trained in? That is your maximum fidelity. Anything above it is the ceiling. Anything below is compression with trade-offs. If an official quantized checkpoint exists from the publisher, start there — it is almost always better calibrated than third-party PTQ.

**2. Know your hardware** (3D.1.3). Does your silicon compute natively at FP8? FP4? Or is everything software-emulated? The answer determines whether lower precision gives you genuine compute speedup or only memory bandwidth savings.

**3. Decide each surface independently** (Three Precision Surfaces, 3D.1). Weight precision, KV-cache precision, and compute precision are three separate decisions. "Q4 everything" is not the only option – and often not the best one. A common pattern: moderate weight compression with high KV-cache precision gives the best balance of throughput and context fidelity. **Most precision failures are misdiagnosed because operators think in one surface.** When output quality degrades, always ask: *which* surface is failing?

**4. Pick your format** (3D.2.1). Which formats does your engine support? Does the format leverage your hardware's native precision path? On Blackwell, loading BF16 weights into a native NVFP4 or FP8 path is architecturally different (and often better) than loading a pre-quantized GPTQ/AWQ file.

**5. Understand the cost for your task** (3D.1.1). Consult the failure-order heuristic. If your primary task is reasoning or structured output, the Capability Cliff is closer than for casual chat. If your model is MoE, router stability adds another sensitivity layer.

**6. Validate empirically** (Step-Down Protocol, 3D.1.1). Run the 3-prompt test at least 10 times per precision level. Find your safe floor for this model + task combination. This takes 15 minutes and replaces guesswork with evidence. Remember: reliability degrades before quality does.

**7. Monitor for instability** (3D.2.3). Know the failure modes for your model type (dense vs. MoE) and task profile. Intermittent failures after deployment may be quantization-related even when they don't look like it.

### Beyond Precision: Where This Feeds Into System Design

Precision decisions do not exist in isolation. They directly constrain runtime latency (→ Section 6), workflow design (→ 11A), and model routing strategies (→ 11A.3). A model that is technically "near-lossless" at FP8 may still be operationally unusable if the resulting latency exceeds interactive thresholds. Conversely, an aggressively quantized model that is "slightly degraded" may be the right choice if the speed gain enables a workflow that was previously impossible.

The full picture — how precision shapes system architecture, worker types, and routing decisions — is developed in the Orchestration and Memory sections (Part I, Sections 11A and 11B). Precision is one input into those decisions, not the whole story.

### 4D Coordinate Example

"DeepSeek-R1 at FP8 on a DGX Spark: MoE-MLA (3A.1) + Reasoning-Tuned (3B.2.1) + Reasoning-Specialized (3C.2.2) + FP8 hardware-native (3D). The FP8 preserves router accuracy (critical for MoE, see 3D.2.3) and reasoning chain fidelity (critical for the specialization, see 3D.2.3). Going to NVFP4 saves ~50% weight VRAM and increases throughput substantially, but risks router instability and reasoning chain degradation – worth testing with the Step-Down Protocol if throughput is a priority, but not a safe default for this model's primary use case."

---

*Continues from `LIFM_Part_I_Section_3D1_Precision_Foundations.md`*
