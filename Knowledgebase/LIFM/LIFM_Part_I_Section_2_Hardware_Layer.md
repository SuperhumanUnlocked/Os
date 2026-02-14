Last verified: 2026-02-12
Verification scope: Full rewrite – thermal correction (Perplexity research 2026-02-12), repetition reduction, structural cleanup, numeric claim tagging. Reviewer feedback integrated (ChatGPT, Gemini — 2026-02-12). Sources: LIFM_benchmark_tracker.md (2026-02-10/11), Perplexity research (2026-02-10, 2026-02-12), Gemini research (2026-02-10).
Version: v0.8

# Part I – Section 2: Hardware Layer – "The Boundary"

> **Guiding Principle:** *If I change X in my hardware, what happens to Y in my model performance?*
> **Reference Platform:** NVIDIA DGX Spark (GB10 Grace Blackwell Superchip)

---

## Why This Section Exists

Every other decision in this manual – which model, which engine, which quantization, which context length – is constrained by your hardware. Understanding your hardware is not about memorizing specs. It's about knowing **where your ceiling is** so you stop blaming the model for problems the platform caused.

On the DGX Spark, the constraint hierarchy is inverted compared to consumer GPUs: **memory capacity is generous (128 GB), but memory bandwidth (~273 GB/s) (From source: NVIDIA DGX Spark datasheet) is the dominant bottleneck.** You can load almost any model – but how fast it generates tokens is determined by how quickly data moves through memory.

---

## 2.1 🔴 Memory Capacity (Unified) – The Ultimate Gatekeeper

### What It Is

The DGX Spark uses 128 GB of **unified LPDDR5X memory** (From source: NVIDIA DGX Spark datasheet), shared coherently between the CPU and GPU via NVLink-C2C. There is no separate "VRAM" and "system RAM" — both processors see the same memory address space. Throughout this manual, we use "VRAM" only when referring to discrete GPU setups; for the Spark, the correct term is **unified memory** or simply **memory**.

### Why It Changes Everything

On discrete GPU systems, VRAM is the ultimate gatekeeper – if the model doesn't fit in VRAM, it doesn't run (or runs with severe offloading penalties). On the Spark, this hard wall is replaced by a **soft gradient**: models that would be impossible on a 24 GB consumer GPU simply load and run. The question shifts from "does it fit?" to "does it run fast enough?"

### What Fits in 128 GB

**Base Memory Requirement (weights-only) = Model Parameters × Bytes per Parameter**

| Model Parameters | FP16 / BF16 (2 bytes) | FP8 (1 byte) | FP4 / INT4 (~0.5 bytes) | Fits on Spark? |
|-----------------|----------------------|--------------|------------------------|----------------|
| 7–8B | ~16 GB | ~8 GB | ~4–5 GB | ✅ Easily, with massive headroom |
| 13–14B | ~28 GB | ~14 GB | ~7–8 GB | ✅ Comfortable |
| 30–34B | ~68 GB | ~34 GB | ~17–20 GB | ✅ Good headroom at FP8/FP4 |
| 70B | ~140 GB | ~70 GB | ~35–40 GB | ✅ at FP8/FP4; ⚠️ tight at FP16 |
| 120–140B (MoE) | ~280 GB | ~140 GB | ~70–80 GB | ❌ at FP8 (exceeds 128 GB); ✅ at FP4 |
| 200B+ | ~400 GB | ~200 GB | ~100 GB | ⚠️ FP4 only; may need Dual-Spark |
| 405B | ~810 GB | ~405 GB | ~200 GB | ❌ Single Spark; ✅ Dual-Spark at FP4 |

> ⚠️ **These are back-of-the-envelope weight-only estimates (Rule-of-thumb).** Real memory consumption = weights × (1.1–1.4) (Rule-of-thumb) + KV cache + runtime overhead. A 70B model at FP8 needs ~70 GB for weights but will consume 85–100 GB (Rule-of-thumb) with KV cache and engine overhead at moderate context lengths. See Section 3A.4 (KV Cache) for the detailed breakdown.

### The Spark-Specific Insight

> **"It loads" ≠ "It's usable."**

A 120B model at FP4 will load on the Spark and produce output. But if it consumes 80 GB of memory, only ~48 GB remain for KV cache and overhead. This limits your context length and concurrent request handling. The memory fits, but the *operational headroom* may not.

### If I Change X, What Happens to Y?

| Change | Effect on DGX Spark |
|--------|-------------------|
| Choose a smaller model (70B → 30B) | More memory headroom → longer context, more concurrent requests, same bandwidth bottleneck |
| Quantize more aggressively (FP8 → FP4) | Model footprint halves → more headroom. FP4 is hardware-accelerated on Spark, so minimal speed penalty |
| Use a larger model (70B → 120B) | Memory still fits (at FP4), but less KV cache headroom and same bandwidth → slower per token |
| Extend context length | KV cache grows → eats into memory headroom. Critical to monitor on Spark because there's no hard OOM – instead, performance degrades silently |

### ⚠️ Common Traps — Memory Capacity

1. **Trusting `cudaMemGetInfo` on the Spark.** Because the Spark uses Unified Memory, `cudaMemGetInfo` under-reports available GPU memory — it doesn't account for DRAM pages reclaimable via swap. NVIDIA's own user guide recommends checking `/proc/meminfo` (MemAvailable + SwapFree) instead (From source: DGX Spark User Guide, Section 2.2.3).

2. **Applying discrete-GPU "VRAM fits = runs" logic.** On discrete GPUs, if the model fits in VRAM, it runs at full speed. On the Spark, a model that fits in memory may still be unusable if it leaves insufficient headroom for KV cache, runtime overhead, and CPU-side processes. Always budget total system memory, not just weight size.

3. **Assuming a fixed OS memory reservation.** There is no NVIDIA-published "reserve 15–20 GB for the OS" rule. The Spark dynamically manages memory between CPU and GPU via UMA. The 15–20 GB figure in this manual is a practical heuristic from local testing (Rule-of-thumb), not an official specification.

4. **Hitting the swap cliff.** The Spark's "soft gradient" has a hard edge: once memory demand exceeds physical capacity and the system begins swapping to NVMe, effective bandwidth suffers an order-of-magnitude collapse (~40× or worse) (Rule-of-thumb). Unlike a discrete GPU OOM crash, this happens silently. Monitor `/proc/meminfo` SwapFree or `vmstat` swap-in rate; any sustained swap activity during inference means your model configuration exceeds what the hardware can serve at acceptable speed.

5. **Engine default context allocation silently consuming all headroom.** TRT-LLM infers `max_seq_len` from the model config when not explicitly set. For Llama-3.1-8B, this means 131,072 tokens — causing 85.5 GiB KV-cache allocation for a context window you never use. Result: 44% throughput loss (21.4 vs. 41.2 tok/s) on an 8B model with 128 GB available (Measured, TRT-LLM 1.3.0rc2). Always set `max_seq_len` explicitly to your actual working context. See Section 7A for engine-specific context settings.

---

## 2.2 🔴 Memory Bandwidth (GB/s) – The True Speed Limit

### What It Is

Memory bandwidth measures how fast data moves between memory and the compute cores. On the DGX Spark, this is ~273 GB/s (From source: NVIDIA DGX Spark datasheet) (unified LPDDR5X).

### Why This Is the #1 Bottleneck on the Spark

LLM token generation (decoding) is **memory-bandwidth-bound**: for each token generated, the GPU effectively reads most of the model weights layer by layer from memory. The speed at which it can do this determines your tokens per second.

The Spark's 273 GB/s is generous compared to PCIe transfers (~64 GB/s) but modest compared to discrete GPU memory:

| System | Memory | Bandwidth | Relative to Spark |
|--------|--------|-----------|-------------------|
| **DGX Spark** | **128 GB unified LPDDR5X** | **~273 GB/s** | **1× (baseline)** |
| RTX 3090 | 24 GB GDDR6X | 936 GB/s | ~3.4× |
| RTX 4090 | 24 GB GDDR6X | 1,008 GB/s | ~3.7× |
| RTX 5090 | 32 GB GDDR7 | 1,792 GB/s | ~6.6× |
| Apple M2 Ultra | 192 GB unified | ~800 GB/s | ~2.9× |
| A100 80GB | 80 GB HBM2e | 2,039 GB/s | ~7.5× |
| H100 80GB | 80 GB HBM3 | 3,350 GB/s | ~12.3× |

(From source: NVIDIA spec sheets for RTX 3090, RTX 4090, RTX 5090, A100, H100; Apple spec for M2 Ultra. Relative figures are Rule-of-thumb.)

### What This Means in Practice

The Spark's trade-off is clear from our benchmarks: it can load models that no consumer GPU can fit, but generates tokens at moderate speed due to its 273 GB/s bandwidth ceiling.

(🗓 Snapshot 2026-02, batch=1, temp=0.0, max_seq_len=8192, P2 tier ~1024 input / 512 output tokens. Decode tok/s = median of 3 warm runs.)

| Model | Type | Precision | Engine | Decode tok/s | Notes |
|-------|------|-----------|--------|-------------|-------|
| Llama 3.1 8B | Dense | NVFP4 | TRT-LLM | 41 | Fast. Massive headroom. |
| Qwen3-30B-A3B | MoE (3B active) | NVFP4 | vLLM | 54–66 | MoE sweet spot on Spark. |
| Qwen3-32B | Dense | NVFP4 | TRT-LLM | 10–11 | Quality choice. ~6× slower than MoE equivalent. |
| Llama 3.3 70B | Dense | NVFP4 | TRT-LLM | 4.5–5.5 | Usable single-user. Bandwidth-limited. |
| GPT-OSS 120B | MoE | MXFP4 | vLLM | 33–35 | Spark showcase. ~28 GB headroom. |

(All: Measured. Range shows variance across runs. Best engine per architecture — TRT-LLM for Dense, vLLM for MoE. See Section 6 for engine comparison details.)

> ⚠️ **Engine choice is architecture-dependent on the Spark (Sm120).** TRT-LLM was 9–20% faster on Dense models; vLLM was 11–23% faster on MoE models (Measured). Root cause: 14 of 34 FP4 MoE Cutlass kernel tactics fail on GB10's Sm120, forcing TRT-LLM onto slower fallback paths for MoE workloads. Dense models are unaffected. **(⏳ Verify — version-bound finding: TRT-LLM 1.3.0rc2, Sm120. Re-validate on next TRT-LLM release.)**

### The Spark's Hidden Strength: Prefill Performance

Token generation (decode) is bandwidth-bound. But **prompt processing (prefill)** is predominantly compute-bound (with memory pressure increasing for very large models). The Spark's Blackwell Tensor Cores deliver strong prefill performance – processing long input prompts quickly, even if the subsequent token-by-token generation is slower. This matters for workloads like long document analysis, code review with large files, and RAG with extensive context.

### The Spark in Three Laws

> **Spark Law #1:** Capacity decides what runs.
> **Spark Law #2:** Bandwidth decides how fast it runs.
> **Spark Law #3:** Headroom decides whether it stays usable.

### If I Change X, What Happens to Y?

| Change | Effect on DGX Spark |
|--------|-------------------|
| Quantize from FP8 to FP4 | Model is 2× smaller → ~1.5–2× faster decode. AND FP4 is hardware-accelerated on Blackwell. Double win. |
| Use a smaller model (70B → 30B at same precision) | ~2.3× less data to read → proportionally faster decode |
| Choose MoE over Dense at same total size | Only active parameters read per token → dramatic speedup (6× measured for 30B-A3B vs. 32B Dense) |
| Add second Spark (Dual-Spark cluster) | 2× memory (256 GB), 2× aggregate bandwidth (~546 GB/s). See Section 2.5 for trade-offs. |

### ⚠️ Common Traps — Memory Bandwidth

1. **Comparing Spark tok/s to discrete GPUs and feeling disappointed.** The Spark's 273 GB/s is ~6.6× slower than an RTX 5090's 1,792 GB/s. But the 5090 has 32 GB — it can't run a 70B model at all. Compare *capability* (what you can run), not raw speed.

2. **Assuming prefill is also slow.** Prefill (prompt processing) is compute-bound, not bandwidth-bound. The Spark's Blackwell Tensor Cores deliver strong prefill — thousands of tok/s even on large models. Only decode (token generation) is bandwidth-limited.

3. **Extrapolating consumer GPU numbers to larger models.** The RTX 5090 achieves ~205 tok/s on GPT-OSS-**20B** (From source: LmSys DGX Spark review, 2025-10). This figure does **not** apply to GPT-OSS-120B. No published head-to-head Spark vs. 5090 data exists for 120B-class models (⏳ Verify).

---

## 2.3 🟡 Compute Precision Support (FP32, FP16, BF16, FP8, INT8, INT4)

### What It Is

The Spark's Blackwell GPU has hardware acceleration for multiple precision formats. This is not just about "making things smaller" – it's about using hardware-specific fast paths.

### What the Spark Supports Natively

| Precision | Hardware-Accelerated? | Practical Use |
|-----------|---------------------|---------------|
| FP4 (NVFP4) | ✅ Yes – 5th gen Tensor Cores | **The Spark's sweet spot.** Best throughput with acceptable quality. |
| FP8 | ✅ Yes | High quality, good speed. The "safe choice" when quality matters more. |
| BF16 / FP16 | ✅ Yes | Full precision, but eats memory fast. Only for small models on Spark. |
| INT8 | ✅ Yes | Broad support, but FP8 is generally preferred on Blackwell. |
| INT4 (GPTQ/GGUF Q4) | ⚠️ Software only | Works, but no hardware fast path. FP4 is the better choice on Spark. |

### The Key Insight for Spark Users

> **On the Spark, FP4 (NVFP4) is not a compromise – it's the design intent.**

Unlike consumer GPUs where INT4 quantization is a "make it fit" workaround with measurable quality loss, the Spark's FP4 is a hardware-native format with calibrated scales. NVIDIA reports ≤1% accuracy degradation versus FP8 across seven language benchmarks (From source: NVIDIA NVFP4 inference blog, DeepSeek-R1-0528 evaluation). Hardware throughput: FP4 GEMMs run at **4× BF16 and 2× FP8** math throughput on Blackwell Tensor Cores (From source: NVIDIA NVFP4 training paper, GB200 data). Real-world inference gains are **~2–3× versus FP8/FP16** depending on model and workload (From source: Kaitchup independent eval — 2.3× on RTX Blackwell; NVIDIA blog — varies by model).

> ⚠️ **The "2.7×" figure** frequently cited online originates from AMD MI355X FP4 benchmarks, not NVIDIA NVFP4 on Blackwell (From source: Perplexity research, EntelechyAsia genAI benchmark analysis). Do not use it for Spark/Blackwell claims.

**However:** The ~1% accuracy drop can matter for precision-critical tasks (complex code generation, mathematical reasoning, multi-step logic). For these tasks, FP8 is the safer choice – you spend more memory but keep higher fidelity.

### The Decision for Spark Users

| Scenario | Recommended Precision |
|----------|---------------------|
| Maximum model size (120B+) | FP4 – only way to fit with headroom |
| Best quality on 70B | FP8 – fits comfortably, high fidelity |
| Best quality on 30B or smaller | BF16 – you have the memory, use it |
| Best throughput (speed matters most) | FP4 – hardware-accelerated, smallest footprint |
| Tool Calling / structured output | FP8 minimum – structured tasks are sensitive to quantization noise |

---

## 2.4 🟡 GPU Architecture Generations (Ampere, Ada Lovelace, Hopper, Blackwell)

### What It Is

NVIDIA's GPU architectures evolve every ~2 years. Each generation changes what precision formats run natively, how much bandwidth is available, and how GPUs interconnect. Understanding generations helps you read model requirements ("requires Hopper or newer for FP8") and interpret benchmarks from other platforms.

### Generation Comparison (Inference-Relevant)

| Feature | Ampere (2020) | Ada Lovelace (2022) | Hopper (2022) | Blackwell (2024) |
|---------|---------------|--------------------|--------------|-----------------|
| **Consumer SKU** | RTX 3090 | RTX 4090 | — (DC only) | RTX 5090 |
| **Data Center SKU** | A100 | — | H100 / H200 | B200 / B300 |
| **Desktop/Edge** | — | — | — | **GB10 (DGX Spark)** |
| **Tensor Core Gen** | 3rd | 4th | 4th (+ Transformer Engine) | **5th** |
| **Native FP8** | ❌ | ❌ | ✅ (first gen) | ✅ |
| **Native FP4/NVFP4** | ❌ | ❌ | ❌ | ✅ (first gen) |
| **Native FP6** | ❌ | ❌ | ❌ | ✅ |
| **Consumer Memory** | 24 GB, 936 GB/s | 24 GB, 1,008 GB/s | — | 32 GB, 1,792 GB/s |
| **DC Memory** | 80 GB HBM2e, 2,039 GB/s | — | 80 GB HBM3, 3,350 GB/s | 192–288 GB HBM3e, up to 8,000 GB/s |

(From source: NVIDIA architecture whitepapers — Ampere, Hopper, Blackwell; NVIDIA RTX 5090 spec)

### What Changed at Each Step (Inference Impact)

**Ampere → Ada Lovelace:** Faster CUDA cores, better power efficiency, but **no new precision formats**. Ada is "faster Ampere" for LLM work. Notable: NVLink was **removed** from the Ada RTX 6000 workstation card (From source: NVIDIA RTX 6000 Ada datasheet).

**Ampere/Ada → Hopper:** The big leap. Hopper introduced **native FP8 Tensor Cores** via the Transformer Engine, enabling ~2× throughput vs. FP16 at near-identical accuracy. HBM3 at 3,350 GB/s made large-model inference practical at data center scale.

**Hopper → Blackwell:** Added **native FP4 (NVFP4) and FP6** Tensor Core support. FP4 GEMMs run at 4× BF16 / 2× FP8 math throughput (From source: NVIDIA NVFP4 training paper, GB200 data). For edge/desktop: the **GB10** brought Blackwell Tensor Cores into a 140W SoC with 128 GB unified memory — a new form factor category.

### The GB10's Place in the Family

The GB10 is **not** a scaled-down B200. It shares the same 5th-gen Tensor Core ISA and precision support, but with significantly fewer cores (6,144 CUDA / 192 Tensor Cores (From source: DGX Spark User Guide)) and a fundamentally different memory architecture (LPDDR5X UMA vs. HBM3e discrete).

| Feature | Discrete GPU (e.g., RTX 4090) | DGX Spark (GB10) |
|---------|-------------------------------|-------------------|
| Memory model | Separate VRAM + System RAM | Unified, coherent, shared |
| CPU-GPU transfer | PCIe (32–64 GB/s) | NVLink-C2C (~600 GB/s aggregate) (From source: Epium GB10 analysis; The Register Hot Chips) |
| Memory capacity | GPU limited (24–32 GB consumer) | 128 GB shared |
| Memory bandwidth | High (1,000+ GB/s GPU-local) | Moderate (273 GB/s shared) |
| Model loading | Disk → System RAM → VRAM (copy) | Disk → Unified Memory (direct) |
| Power | 300–600W (GPU alone) | ~140W SoC / ~195W system |

The Spark doesn't behave like a fast discrete GPU and shouldn't be configured or benchmarked as one. It's closer in philosophy to Apple Silicon (huge unified memory, moderate bandwidth) but with full NVIDIA CUDA/Tensor Core ecosystem support.

### If I Change X, What Happens to Y?

| Change | Effect |
|--------|--------|
| Move from RTX 4090 (Ada) to Spark (Blackwell) | Gain: 128 GB capacity, native NVFP4, can run 70B+. Lose: ~3.7× bandwidth → slower decode on models that fit on both |
| Move from H100 to Spark | Gain: desktop form factor, 140W TDP, no cloud cost. Lose: ~12× bandwidth, ~30–40× decode speed on large dense models (From source: LmSys, Void.ma benchmark comparisons) |
| Upgrade from RTX 3090 (Ampere) to Spark | Gain: 128 GB (vs. 24 GB), native FP4/FP8, UMA. Lose: ~3.4× bandwidth for models that fit in 24 GB |

---

## 2.5 🟡 Multi-GPU Interconnects (NVLink vs. PCIe – When and Why It Matters)

### Dual-Spark Clustering

Two DGX Spark units can be connected via dual QSFP Ethernet ports (aggregate 200 Gb/s) to form a small inference cluster. NVIDIA states this enables models up to 405B parameters at FP4.

### When It Makes Sense

| Scenario | Single Spark | Dual-Spark |
|----------|-------------|------------|
| Models up to ~120B at FP4 | ✅ Fits | Overkill |
| Models 140B–200B at FP8 | ❌ Too large | ✅ Viable |
| Llama 3.1 405B at FP4 | ❌ ~200 GB needed | ✅ 256 GB available |
| Maximum speed for models that fit on one unit | ✅ No communication overhead | ❌ Slower due to network latency |

### The Trade-off

Ethernet at 200 Gb/s (= ~25 GB/s) is far slower than the internal memory bus (273 GB/s) — roughly **1/10th of local bandwidth**. When a model is split across two Sparks via tensor parallelism, every layer synchronization bottlenecks through this interconnect. For a 405B Dense model at FP4, expect decode throughput well below single-Spark rates for equivalent-sized models (Rule-of-thumb — no Dual-Spark benchmarks published). Dual-Spark is for **capability** (running models that don't fit on one unit), not for speed.

### NVLink vs. PCIe in Discrete GPU Setups

> 📌 **Demoted to ⚪ relevance for Spark users** because the Spark's internal NVLink-C2C is not user-configurable. Relevant only for discrete multi-GPU setups.

**→ For details on NVLink vs. PCIe in discrete GPU setups, see Platform Adaptation Notes.**

---

## 2.6 🟡 CPU & System RAM – The Overlooked Bottleneck

### The ARM CPU

The Spark's 20-core ARM CPU (10× Cortex-X925 performance cores + 10× Cortex-A725 efficiency cores) handles preprocessing, tokenization, scheduling, and any CPU-side logic (Python orchestration, API serving, data loading).

For single-user inference, the CPU is not a bottleneck. For multi-user serving or complex agent workflows with multiple concurrent processes, CPU utilization should be monitored.

### Memory Allocation

Since memory is unified and shared between CPU and GPU, heavy CPU-side processing (e.g., large Python data structures, multiple inference engine instances) directly competes with GPU memory for model weights and KV cache.

> **Spark-specific rule:** Every GB used by CPU-side processes is a GB not available for model weights or KV cache. Plan your total system memory budget, not just the "model size."

> ⚠️ **On Spark, your Python memory leak is a GPU memory leak.** A RAG pipeline with large embedding indices, chunked document stores, or long-lived Python objects can easily consume 5–10 GB. That's 5–10 GB less for KV cache or a larger model. Monitor RSS of all Python processes alongside GPU memory.

The Spark is optimized for single-stream or very low concurrency workloads. For batching strategies and concurrent request handling, see Section 6.4.

---

## 2.7 ⚪ Storage I/O (NVMe Speed for Model Loading)

The Spark comes with a 4 TB NVMe SSD. Storage speed determines how fast models load from disk into memory.

**For experimentation workflows** where you frequently swap between different models, fast storage directly affects iteration speed:

| Model Size (on disk) | NVMe (~5–7 GB/s) | SATA SSD (~500 MB/s) |
|---------------------|----------------|---------------------|
| 8B at Q4 (~5 GB) | ~1 second | ~10 seconds |
| 70B at FP8 (~70 GB) | ~14 seconds | ~2.5 minutes |
| 120B at FP4 (~60 GB) | ~12 seconds | ~2 minutes |

(Rule-of-thumb — generic PCIe 4.0 NVMe; Spark SSD model not published)

The Spark's built-in NVMe is fast enough that model loading is not a practical bottleneck. With 4 TB capacity, you can keep many models stored locally for quick access.

---

## 2.8 ⚪ Power & Thermal Constraints

### Power Profile

The Spark's power profile is often misquoted. The correct breakdown:

- **GB10 SoC TDP: 140W** (From source: NVIDIA Developer Forum, DGX Spark power clarification)
- **External PSU: 240W** USB-C adapter (From source: DGX Spark User Guide)
- **Reported wall draw under load: ~195W** (From source: community measurements, Reddit r/LocalLLaMA, 2025-10 — consistent across multiple independent reports but not NVIDIA-verified)

This is dramatically less than discrete GPU setups (a single RTX 4090 draws 450W TDP (From source: NVIDIA spec)).

> ⚠️ **Common misconception:** "Spark TDP is ~210W" appears in many summaries but has no NVIDIA source. The SoC itself is rated at 140W; total system draw under load is ~195W measured, well within the 240W PSU ceiling.

### Thermal Management

The DGX Spark uses an **active, integrated air cooling system** with firmware-controlled fans embedded in the chassis. Fan speeds are managed by DGX OS thermal policies; there is no user-accessible fan curve or BIOS-level override (From source: DGX Spark User Guide, hardware overview; LmSys DGX Spark review, 2025-10).

**Official thermal specifications:**
- **Ambient operating temperature:** 0–35°C (From source: DGX Spark User Guide)
- **GPU Slowdown / Shutdown temperatures:** Not published by NVIDIA for DGX Spark / GB10. No public documentation specifies concrete GPU thermal limits for this platform (From source: DGX Spark User Guide — only ambient specs provided).

**Understanding `nvidia-smi` thermal readings on the Spark:**

The `GPU T.Limit Temp` field shown in `nvidia-smi` is **not a physical maximum temperature**. NVIDIA's developer forums confirm that `T.Limit` values are firmware-derived configuration attributes, not direct physical shutdown limits — on some platforms they display as zero or negative values (From source: NVIDIA Developer Forum, "nvidia-smi GPU T.Limit / GPU Shutdown T.Limit Temp" thread; Supermicro FAQ #38651). This is consistent with Grace-based SoC systems, which expose fewer thermal sensor details through the standard `nvidia-smi` interface than discrete GPUs (From source: NVIDIA Grace Performance Tuning Guide, Power and Thermals section).

For monitoring, use `GPU Current Temp` from `nvidia-smi` — this reflects the actual GPU sensor reading. Do not use `T.Limit` fields for capacity planning or alerting thresholds.

**Observed behavior under sustained load:**
- Independent benchmarks (LmSys) report **stable throughput under sustained LLM workloads without thermal throttling** (From source: LmSys DGX Spark review, 2025-10).
- Community measurements report typical GPU temperatures of **60–75°C under sustained inference load**, varying with ambient temperature and airflow conditions (From source: Reddit r/LocalLLaMA rack setup thread; FranksWorld temperature check blog, 2025-11).
- No `Clocks Event Reasons` thermal flags were observed during our benchmark suite, including multi-hour sustained runs (Measured).

**Practical recommendation for benchmarking:** When running multiple models back-to-back without cooldown, GPU temperatures rise cumulatively. In our benchmark suite, a warm-GPU retest of Llama-8B showed 7% lower throughput compared to the same run after full cooldown (Measured). Whether this is thermal throttling or another temperature-dependent effect (clock boosting, memory controller behavior) is not fully determined. **Allow 60–90 seconds cooldown between model swaps during comparative benchmarks** to ensure consistent measurement conditions.

---

## Master Decision Table – "What Can I Run on My Spark?"

> 📌 The most practically useful reference in this section.
> (🗓 Snapshot 2026-02 — Models and speeds will change. Mechanism: larger model = more bandwidth needed = slower decode. MoE activates fewer parameters = faster at same total size.)

| Model | Type | Precision | Best Engine | On-Disk Size¹ | Decode tok/s | Verdict |
|-------|------|-----------|-------------|--------------|-------------|---------|
| Llama 3.1 8B | Dense | NVFP4 | TRT-LLM | ~5.7 GB | 37–41 | ✅ Fast. Massive headroom. |
| Qwen3-30B-A3B | MoE (3B active) | NVFP4 | vLLM | ~17 GB | 54–66 | ✅ MoE sweet spot. Best throughput-per-intelligence. |
| Qwen3-32B | Dense | NVFP4 | TRT-LLM | ~20 GB | 10–11 | ✅ Quality choice. ~6× slower than MoE equivalent. |
| Scout-17B-16E | MoE | NVFP4 | vLLM | ~61 GB | 17 | ⚠️ Large disk footprint, moderate speed. |
| Llama 3.3 70B | Dense | NVFP4 | TRT-LLM | ~40 GB | 4.5–5.5 | ⚠️ Usable single-user. Bandwidth-limited. |
| GPT-OSS 120B | MoE | MXFP4 | vLLM | ~183 GB | 33–35 | ⚠️ Spark showcase. Tight headroom (~28 GB). |

(All: Measured. P2 tier ~1024 input / 512 output tokens, batch=1, temp=0.0, max_seq_len=8192, vLLM 26.01 / TRT-LLM 1.3.0rc2. Decode tok/s = median of 3 warm runs.)

> ¹ **On-Disk Size** = HuggingFace checkpoint size including quantization scales, metadata, and shard files (Measured, Phase 0d). Larger than theoretical weights-only estimate because quantized formats store per-block scales and metadata.

> ⚠️ **"Headroom"** is critical on the Spark. Unlike discrete GPUs where you hit a hard OOM, the Spark will silently degrade as memory fills up. Budget at least 15–20 GB headroom (Rule-of-thumb) for comfortable operation.

---

## Platform Adaptation Notes

> *These notes help readers on other platforms translate the guidance from this section.*

### For Consumer GPU Users (RTX 3090 / 4090 / 5090)

- **Your constraint hierarchy is inverted:** VRAM (24–32 GB) is the gatekeeper, not bandwidth. Most models over 30B won't fit without aggressive quantization.
- **Bandwidth is generous:** At 936–1,792 GB/s, you generate tokens fast for models that fit. A 7B model on an RTX 4090 will feel dramatically faster than on the Spark.
- **Multi-GPU via PCIe:** Expect 30–50% efficiency loss from PCIe communication overhead. NVLink (available on some workstation cards) largely eliminates this.
- **No FP4 hardware acceleration on pre-Blackwell GPUs.** Use GGUF Q4 or GPTQ INT4 instead — similar compression, but software-decoded.

### For Apple Silicon Users (M2/M3/M4 Ultra)

- **Similar philosophy to Spark:** Large unified memory (up to 192 GB), moderate bandwidth (~400–800 GB/s).
- **Better bandwidth than Spark** (~800 GB/s on M2 Ultra vs. 273 GB/s), so faster token generation for same model size.
- **No CUDA:** Limited to llama.cpp / MLX frameworks. No vLLM, no TensorRT-LLM.
- **No FP4/FP8 hardware acceleration.** INT4 (GGUF) is your quantization path.

### NVLink vs. PCIe in Discrete GPU Setups

When splitting a model across multiple discrete GPUs, the interconnect matters:

| Interconnect | Bandwidth | Use Case |
|-------------|-----------|----------|
| PCIe 4.0 x16 | ~32 GB/s | Consumer multi-GPU. 30–50% efficiency loss from communication overhead. |
| PCIe 5.0 x16 | ~64 GB/s | Newer workstations. Better, but still a bottleneck for large models. |
| NVLink (varies by gen) | 600–1,800 GB/s | Data center / workstation. Near-linear scaling for tensor parallelism. |

NVLink was **removed** from consumer Ada Lovelace cards (RTX 4090) and is not available on RTX 5090 (From source: NVIDIA spec sheets). It remains available on workstation (RTX 6000 Ada, limited) and data center cards.

---

## 🔭 Future Horizon — Hardware Evolution

> These items are too important to ignore but too early to build on. No mechanism explanation, no recommendations. Just: what it is, why it could matter, and when to re-check.

**Blackwell Ultra / GB300 (announced GTC 2025)**
Next-generation Blackwell with 288 GB HBM3e, up to 8 TB/s bandwidth, 15 PFLOPS FP4 per GPU. DGX Station GB300 will offer ~784 GB unified memory. If a "Spark 2" follows this trajectory, the bandwidth bottleneck documented throughout this section could narrow dramatically. No desktop successor timeline announced. (From source: The Register GTC 2025; Introl Blackwell Ultra analysis)

**NVLink bandwidth roadmap**
NVLink 5 (Blackwell DC): 1.8 TB/s per GPU. Rubin NVLink 6 roadmap: 3.6 TB/s. Irrelevant for current Spark (Ethernet-only between units), but signals where multi-node inference is heading. (From source: StorageReview NVIDIA AI Infra Summit roadmap)

**Multi-Spark scaling beyond 2 nodes**
Community has demonstrated 3-Spark clusters via ConnectX-7 + custom NCCL config, but not officially supported. Official limit remains 2 nodes. (From source: Reddit r/LocalLLaMA, r/LocalLLM, 2025)

**NVIDIA Dynamo (distributed inference framework)**
Open-source framework disaggregating prefill and decode across GPUs. Targets data center clusters; **not relevant for single-Spark deployments today**. Could change how multi-Spark setups are orchestrated if Spark-compatible support materializes. (From source: NVIDIA Developer Blog, Dynamo announcement)

> 🗓 **Re-check:** Next refresh cycle (May 2026). Watch for: GB10 successor announcements, Dual-Spark Dynamo support, community multi-node benchmarks.

---

*Section Status: Research-Verified Rewrite v0.8 – 2026-02-12*
*Reviewer feedback: ChatGPT (structural, concurrency, KV cache scope), Gemini (FP8 table correction, visualization notes)*
*Reference Platform: NVIDIA DGX Spark*
