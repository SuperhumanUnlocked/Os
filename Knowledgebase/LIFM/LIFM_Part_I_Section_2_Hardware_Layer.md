Last verified: 2026-04-02
Verification scope: Full refresh – multi-node expansion (4-node official support, RoCE v2 protocol, NVIDIA benchmark data), RTX 5090 head-to-head data integrated, Apple Silicon corrected (no M4 Ultra), SSD identified (Samsung PM9E1), thermal/power updates (ConnectX-7 hot-plug, measured temps), repetition reduction across all subsections. Sources: Perplexity research (2026-04-02), Gemini research (2026-04-02), NVIDIA Developer Blog (March 2026), LIFM_benchmark_tracker.md (2026-02-10/11).
Version: v1.0

# Part I – Section 2: Hardware Layer – "The Boundary"

> **Guiding Principle:** *If I change X in my hardware, what happens to Y in my model performance?*
> **Reference Platform:** NVIDIA DGX Spark (GB10 Grace Blackwell Superchip)

---

## Why This Section Exists

Every other decision in this manual – which model, which engine, which quantization, which context length – is constrained by your hardware. Understanding your hardware is not about memorizing specs. It's about knowing **where your ceiling is** so you stop blaming the model for problems the platform caused.

On the DGX Spark, the constraint hierarchy is inverted compared to consumer GPUs: **memory capacity is generous (128 GB), but memory bandwidth (~273 GB/s) is the dominant bottleneck.** You can load almost any model – but how fast it generates tokens is determined by how quickly data moves through memory.

> **The Spark in Three Laws**
>
> **Law #1:** Capacity decides what runs.
> **Law #2:** Bandwidth decides how fast it runs.
> **Law #3:** Headroom decides whether it stays usable.

---

## 2.1 🔴 Memory Capacity (Unified) – The Ultimate Gatekeeper

> **Reality check:** If you skip memory budgeting and just load the biggest model that fits, you will spend your next session debugging silent performance degradation — not because the model is bad, but because you starved the KV cache. On the Spark, "it loaded" is the beginning of capacity planning, not the end.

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
| 200B+ | ~400 GB | ~200 GB | ~100 GB | ⚠️ FP4 only; may need multi-Spark |
| 405B | ~810 GB | ~405 GB | ~200 GB | ❌ Single Spark; ✅ 2-node at FP4 |
| 700B | ~1,400 GB | ~700 GB | ~350 GB | ❌ Single/Dual; ✅ 4-node at FP4 |

> ⚠️ **These are back-of-the-envelope weight-only estimates (Rule-of-thumb).** Real memory consumption = weights × (1.1–1.4) (Rule-of-thumb) + KV cache + runtime overhead. A 70B model at FP8 needs ~70 GB for weights but will consume 85–100 GB (Rule-of-thumb) with KV cache and engine overhead at moderate context lengths. See Section 3A.2 for the detailed breakdown.

### The Spark-Specific Insight

> **"It loads" ≠ "It's usable."**

A 120B model at FP4 will load on the Spark and produce output. But if it consumes 80 GB of memory, only ~48 GB remain for KV cache and overhead. This limits your context length and concurrent request handling. The memory fits, but the *operational headroom* may not.

### ⚠️ Common Traps — Memory Capacity

1. **Trusting `cudaMemGetInfo` on the Spark.** Because the Spark uses Unified Memory, `cudaMemGetInfo` under-reports available GPU memory — it doesn't account for DRAM pages reclaimable via swap. NVIDIA's own user guide recommends checking `/proc/meminfo` (MemAvailable + SwapFree) instead (From source: DGX Spark User Guide, Section 2.2.3). Note: DGX OS 7.4.0 (late 2025) corrected the DGX Dashboard memory reporting to align with CUDA unified memory guidance — if you're on an older version, update (From source: DGX Spark Release Notes, Nov 2025 update).

2. **Applying discrete-GPU "VRAM fits = runs" logic.** On discrete GPUs, if the model fits in VRAM, it runs at full speed. On the Spark, a model that fits in memory may still be unusable if it leaves insufficient headroom for KV cache, runtime overhead, and CPU-side processes. Always budget total system memory, not just weight size.

3. **Assuming a fixed OS memory reservation.** There is no NVIDIA-published "reserve 15–20 GB for the OS" rule. The Spark dynamically manages memory between CPU and GPU via UMA. The 15–20 GB figure in this manual is a practical heuristic from local testing (Rule-of-thumb), not an official specification.

4. **Hitting the swap cliff.** The Spark's "soft gradient" has a hard edge: once memory demand exceeds physical capacity and the system begins swapping to NVMe, effective bandwidth suffers an order-of-magnitude collapse (~40× or worse) (Rule-of-thumb). Unlike a discrete GPU OOM crash, this happens silently. Monitor `/proc/meminfo` SwapFree or `vmstat` swap-in rate; any sustained swap activity during inference means your model configuration exceeds what the hardware can serve at acceptable speed.

5. **Engine default context allocation silently consuming all headroom.** TRT-LLM infers `max_seq_len` from the model config when not explicitly set. For Llama-3.1-8B, this means 131,072 tokens — causing 85.5 GiB KV-cache allocation for a context window you never use. Result: 44% throughput loss (21.4 vs. 41.2 tok/s) on an 8B model with 128 GB available (Measured, TRT-LLM 1.3.0rc2). Always set `max_seq_len` explicitly to your actual working context. See Section 7A for engine-specific context settings.

---

## 2.2 🔴 Memory Bandwidth (GB/s) – The True Speed Limit

### What It Is

Memory bandwidth measures how fast data moves between memory and the compute cores. On the DGX Spark, this is ~273 GB/s (From source: NVIDIA DGX Spark datasheet) (unified LPDDR5X). The underlying GB10 SoC supports a theoretical peak of ~301 GB/s (LPDDR5X-9400), but the DGX Spark platform is specified and validated at 273 GB/s (From source: NVIDIA DGX Spark datasheet; Hot Chips 2025 GB10 presentation).

### Why This Is the #1 Bottleneck on the Spark

Every token the Spark generates costs a full read of the model weights from memory. At 273 GB/s, a 70B FP8 model (~70 GB) means the GPU can produce at most ~3.9 weight-reads per second — which translates directly to ~4–5 tok/s. This is not a software limitation you can optimize away. It is a physics constraint: **your decode speed is your bandwidth divided by your model size.**

The Spark's 273 GB/s is generous compared to PCIe transfers (~64 GB/s) but modest compared to discrete GPU memory and Apple Silicon:

| System | Memory | Bandwidth | Relative to Spark |
|--------|--------|-----------|-------------------|
| **DGX Spark** | **128 GB unified LPDDR5X** | **~273 GB/s** | **1× (baseline)** |
| Apple M4 Max | 128 GB unified | ~546 GB/s | ~2.0× |
| Apple M3 Ultra | up to 512 GB unified | ~819 GB/s | ~3.0× |
| RTX 3090 | 24 GB GDDR6X | 936 GB/s | ~3.4× |
| RTX 4090 | 24 GB GDDR6X | 1,008 GB/s | ~3.7× |
| RTX 5090 | 32 GB GDDR7 | ~1,792 GB/s | ~6.6× |
| A100 80GB | 80 GB HBM2e | 2,039 GB/s | ~7.5× |
| H100 80GB | 80 GB HBM3 | 3,350 GB/s | ~12.3× |

(From source: NVIDIA spec sheets; Apple spec for M4 Max, M3 Ultra. Relative figures are Rule-of-thumb.)

### The Spark's Hidden Strength: Prefill Performance

Token generation (decode) is bandwidth-bound. But **prompt processing (prefill)** is predominantly compute-bound. The Spark's Blackwell Tensor Cores deliver strong prefill performance – processing long input prompts quickly, even if the subsequent token-by-token generation is slower. NVIDIA's own benchmarks confirm this: Nemotron 3 Super 120B at NVFP4 achieves **2,855 tok/s prefill** at 128K context, while decode runs at 18 tok/s (From source: NVIDIA Developer Blog, "Scaling Autonomous AI Agents", March 2026). This matters for workloads like long document analysis, code review with large files, and agentic workflows with large context windows.

### If I Change X, What Happens to Y?

| Change | Effect on DGX Spark |
|--------|-------------------|
| Choose a smaller model (70B → 30B) | More memory headroom → longer context, more concurrent requests |
| Quantize more aggressively (FP8 → FP4) | Model footprint halves → more headroom. FP4 is hardware-accelerated on Blackwell. Double win. |
| Use a larger model (70B → 120B) | Memory still fits (at FP4), but less KV cache headroom and same bandwidth → slower per token |
| Choose MoE over Dense at same total size | Only active parameters read per token → dramatic speedup (6× measured for 30B-A3B vs. 32B Dense) |
| Extend context length | KV cache grows → eats into memory headroom. Performance degrades silently on Spark (no hard OOM). |
| Add more Spark nodes (2/3/4-node cluster) | Proportionally more memory and aggregate bandwidth. See Section 2.5 for topologies and trade-offs. |

### ⚠️ Common Traps — Memory Bandwidth

1. **Comparing Spark tok/s to discrete GPUs and feeling disappointed.** The Spark's 273 GB/s is ~6.6× slower than an RTX 5090's ~1,792 GB/s. But the 5090 has 32 GB — it can't run a 70B model at all. Compare *capability* (what you can run), not raw speed.

2. **Assuming prefill is also slow.** Prefill (prompt processing) is compute-bound, not bandwidth-bound. The Spark's Blackwell Tensor Cores deliver strong prefill — thousands of tok/s even on large models. Only decode (token generation) is bandwidth-limited.

3. **Extrapolating consumer GPU numbers to larger models.** Head-to-head comparisons now exist: the RTX 5090 achieves ~205 tok/s on Qwen 3.5 35B but **cannot load** 70B or 120B-class models at all (OOM at 32 GB VRAM). The Spark runs GPT-OSS-120B at ~11 tok/s — slower, but the 5090 scores zero (From source: ProX PC DGX Spark vs 5090 benchmark, 2026; LmSys DGX Spark review). Additionally, a dual-RTX-5090 workstation draws 600–900W for these tests while the Spark stays under 200W (From source: ProX PC comparison).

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
| **Consumer Memory** | 24 GB, 936 GB/s | 24 GB, 1,008 GB/s | — | 32 GB, ~1,792 GB/s |
| **DC Memory** | 80 GB HBM2e, 2,039 GB/s | — | 80 GB HBM3, 3,350 GB/s | 192–288 GB HBM3e, up to 8,000 GB/s |

(From source: NVIDIA architecture whitepapers — Ampere, Hopper, Blackwell; NVIDIA RTX 5090 spec)

### What Changed at Each Step (Inference Impact)

**Ampere → Ada Lovelace:** Faster CUDA cores, better power efficiency, but **no new precision formats**. Ada is "faster Ampere" for LLM work.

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

---

## 2.5 🔴 Multi-Spark Networking – Scaling Beyond One Node

### What It Is

The DGX Spark integrates an **NVIDIA ConnectX-7 SmartNIC** with two QSFP56 ports, enabling inter-node communication via **200 Gb/s RoCE v2** (RDMA over Converged Ethernet). This is not NVLink and not standard TCP/IP — it's an RDMA fabric that allows **GPUDirect** memory access between nodes without CPU intervention (From source: NVIDIA "Connect Two Sparks" playbook; NVIDIA Developer Forums, ConnectX-7 configuration).

Physical connection uses **QSFP56 DAC (Direct Attach Copper)** cables. While the NIC exposes two physical QSFP ports, internal PCIe Gen5 x4 lanes cap total usable bandwidth at **~200 Gb/s (~25 GB/s)** — roughly 1/10th of the Spark's local 273 GB/s memory bandwidth (From source: NVIDIA Developer Forums, bus bandwidth measurements; community RoCE benchmarks show ~20–27 GB/s sustained RDMA throughput).

### Official Topologies

As of March 2026, NVIDIA officially supports **four execution topologies** for DGX Spark (From source: NVIDIA Developer Blog, "Scaling Autonomous AI Agents and Workloads with NVIDIA DGX Spark", March 2026):

| Topology | Memory Pool | Connection | Best For |
|----------|------------|------------|----------|
| **1 Node** | 128 GB | N/A | Low-latency inference, fine-tuning up to 120B, local agents |
| **2 Nodes (balanced)** | 256 GB | Direct QSFP56 | Faster fine-tuning, up to 400B inference |
| **3 Nodes (ring)** | 384 GB | Triangle mesh, no switch | Fine-tuning larger models, small training jobs |
| **4 Nodes (local AI factory)** | 512 GB | RoCE 200 GbE switch | Models up to 700B, communication-intensive workloads |

Official playbooks: [Connect Two Sparks](https://build.nvidia.com/spark/connect-two-sparks), [Connect Three Sparks in a Ring](https://build.nvidia.com/spark/connect-three-sparks), [Connect Multiple Sparks through a Switch](https://build.nvidia.com/spark/multi-sparks-through-switch) (From source: NVIDIA build.nvidia.com).

### Performance: What Multi-Spark Actually Delivers

NVIDIA has published benchmark data showing **near-linear TPOT (time-per-output-token) scaling** for inference when using tensor parallelism across nodes:

**Llama 3.3 70B Instruct, NVFP4, TRT-LLM (32K input / 1K output, batch=1):**

| Metric | 1 Node (TP1) | 2 Nodes (TP2) | 4 Nodes (TP4) |
|--------|-------------|---------------|---------------|
| TTFT | 33.4 s | 21.4 s | 15.6 s |
| TPOT | 269 ms | 133 ms (~2×) | 72 ms (~3.7×) |

(From source: NVIDIA Developer Blog, "Scaling Autonomous AI Agents", March 2026)

Community benchmarks confirm similar patterns: GPT-OSS-120B improves from ~36 tok/s (1 node) to ~55 tok/s (2 nodes) — a ~1.53× speedup (From source: NVIDIA Developer Forums, dual-Spark vLLM benchmarks). In general, multi-Spark scaling is best for models that *need* the additional memory and where per-token latency matters more than absolute throughput.

**Fine-tuning scales near-linearly** when each node hosts a full model copy and synchronizes only gradients. NVIDIA's data shows ~4× throughput scaling from 1 to 4 nodes in fine-tuning workloads (From source: NVIDIA Developer Blog, Nanochat fine-tuning benchmarks, March 2026).

### When Multi-Spark Makes Sense

| Scenario | Recommendation |
|----------|---------------|
| Models up to ~120B at FP4 | 1 Node — no communication overhead |
| Models 140B–400B | 2 Nodes — balanced capacity/performance |
| Large fine-tuning jobs | 3 Nodes (ring) — near-linear scaling |
| Frontier models 400B–700B, or local AI factory | 4 Nodes (switch) — maximum capacity |
| Maximum speed for models that fit on one unit | 1 Node — always fastest per-token |

### ⚠️ Common Traps — Multi-Spark

1. **Misconfigured RoCE falling back to TCP.** If `rdma-core` is not installed or NCCL is not configured for RoCE, the system silently falls back to TCP over standard Ethernet. This can result in <10 tok/s even for 70B models on a dual-Spark setup — easily mistaken for "Spark is slow." Verify RoCE is active with `ibv_devinfo` and check NCCL logs for `NCCL_NET=IB` or RoCE transport (From source: NVIDIA Developer Forums, multi-Spark troubleshooting).

2. **Expecting linear speedup for all workloads.** Inference requires layer-by-layer synchronization across nodes, which limits scaling efficiency. Fine-tuning (gradient sync only) scales much better. TPOT improves near-linearly, but end-to-end latency less so because TTFT improvement is sub-linear.

3. **Running a multi-Spark regression on old DGX OS.** A performance regression in early DGX OS 7.4.0 builds degraded multi-Spark throughput. The February 2026 update fixed this — ensure you're on the latest DGX OS (From source: DGX Spark Release Notes, Feb 2026 update).

---

## 2.6 🟡 CPU & System RAM – The Overlooked Bottleneck

### The ARM CPU

The Spark's 20-core ARM CPU (10× Cortex-X925 performance cores + 10× Cortex-A725 efficiency cores) handles preprocessing, tokenization, scheduling, and any CPU-side logic (Python orchestration, API serving, data loading) (From source: NVIDIA DGX Spark datasheet; confirmed across multiple partner listings).

For single-user inference, the CPU is not a bottleneck. For multi-user serving or complex agent workflows with multiple concurrent processes, CPU utilization should be monitored.

### Memory Allocation

Since memory is unified and shared between CPU and GPU, heavy CPU-side processing (e.g., large Python data structures, multiple inference engine instances) directly competes with GPU memory for model weights and KV cache.

> **Spark-specific rule:** Every GB used by CPU-side processes is a GB not available for model weights or KV cache. Plan your total system memory budget, not just the "model size."

> ⚠️ **On Spark, your Python memory leak is a GPU memory leak.** A RAG pipeline with large embedding indices, chunked document stores, or long-lived Python objects can easily consume 5–10 GB. That's 5–10 GB less for KV cache or a larger model. Monitor RSS of all Python processes alongside GPU memory.

The Spark is optimized for single-stream or very low concurrency workloads. For batching strategies and concurrent request handling, see Section 6.4.

---

## 2.7 ⚪ Storage I/O (NVMe Speed for Model Loading)

The Spark ships with a **4 TB PCIe 5.0 x4 M.2 2242 NVMe SSD** with self-encryption. NVIDIA documents this generically; community teardowns identify a **Samsung OEM drive** (part MZALC4T0HBL1-00B07), likely the Samsung PM9E1 — the first 4 TB Gen5 SSD in the 2242 form factor (From source: StorageReview DGX Spark teardown; community part-number reports). Samsung rates the PM9E1 at up to **14.5 GB/s sequential read** and **12.6 GB/s write** under ideal conditions (From source: Samsung PM9E1 press material). Real-world system-level reads have been measured around ~11.4 GB/s, likely due to thermal constraints in the compact chassis (From source: StorageReview benchmark data).

Storage speed determines how fast models load from disk into memory. For experimentation workflows where you frequently swap between models:

| Model Size (on disk) | NVMe (~11–14 GB/s) | SATA SSD (~500 MB/s) |
|---------------------|-------------------|---------------------|
| 8B at Q4 (~5 GB) | <1 second | ~10 seconds |
| 70B at FP8 (~70 GB) | ~5–7 seconds | ~2.5 minutes |
| 120B at FP4 (~60 GB) | ~4–6 seconds | ~2 minutes |

(Rule-of-thumb — based on Samsung PM9E1 rated specs and measured system throughput)

The Spark's built-in NVMe is fast enough that model loading is not a practical bottleneck. With 4 TB capacity (1 TB option also available), you can keep many models stored locally for quick access.

> Note: The 2242 form factor can throttle under sustained, write-heavy I/O (From source: StorageReview DGX Spark review). For large dataset processing, consider external storage via the ConnectX-7 fabric.

---

## 2.8 ⚪ Power & Thermal Constraints

### Power Profile

The Spark's power profile is often misquoted. The correct breakdown:

- **GB10 SoC TDP: 140W** (From source: NVIDIA Developer Forum, DGX Spark power clarification)
- **Remaining ~100W budget:** ConnectX-7 NIC, SSD, USB-C peripherals (From source: NVIDIA forum staff)
- **External PSU: 240W** USB-C adapter (From source: DGX Spark User Guide)
- **Reported wall draw under load: ~195W** (From source: community measurements, Reddit r/LocalLLaMA, 2025-10 — consistent across multiple independent reports; also confirmed in ProX PC DGX Spark vs 5090 comparison)

This is dramatically less than discrete GPU setups (a single RTX 4090 draws 450W TDP (From source: NVIDIA spec); a dual-5090 rig draws 600–900W during LLM inference (From source: ProX PC comparison)).

> ⚠️ **Common misconception:** "Spark TDP is ~210W" appears in many summaries but has no NVIDIA source. The SoC itself is rated at 140W; total system draw under load is ~195W measured, well within the 240W PSU ceiling.

**ConnectX-7 idle power savings:** The January 2026 DGX OS update introduced hot-plug power management for the ConnectX-7 adapter, saving **up to ~18W at idle** when clustering is not in use. This brings idle system power from ~37W down to ~22–25W in headless setups (From source: DGX Spark Release Notes, Jan 2026; confirmed by Tom's Hardware and TecTack measurements).

### Thermal Management

The DGX Spark uses an **active, integrated air cooling system** with firmware-controlled fans embedded in the chassis. Fan speeds are managed by DGX OS thermal policies; there is no user-accessible fan curve or BIOS-level override (From source: DGX Spark User Guide, hardware overview).

**Thermal limits:** NVIDIA does not publish official GPU or SoC thermal thresholds for DGX Spark (From source: DGX Spark User Guide — only ambient specs provided). NVIDIA staff have stated in forums that the observed operating temperatures are within GPU design limits (From source: NVIDIA Developer Forums).

**Understanding `nvidia-smi` thermal readings on the Spark:**

The `GPU T.Limit Temp` field shown in `nvidia-smi` is **not a physical maximum temperature**. NVIDIA's developer forums confirm that `T.Limit` values are firmware-derived configuration attributes, not direct physical shutdown limits — on some platforms they display as zero or negative values (From source: NVIDIA Developer Forum, "nvidia-smi GPU T.Limit / GPU Shutdown T.Limit Temp" thread). For monitoring, use `GPU Current Temp` from `nvidia-smi` — this reflects the actual GPU sensor reading.

**Observed behavior under sustained load:**

- **GPU temperatures:** Community measurements report typical **60–80°C under sustained inference**, varying with ambient temperature and airflow (From source: Reddit r/LocalLLaMA; FranksWorld temperature check blog, 2025-11; LmSys DGX Spark review). Our own measurements show **~40°C idle → ~88°C under heavy inference load**, stable with no observed throttling (Measured).
- **CPU temperatures:** Under extreme sustained training loads (not typical inference), the CPU can reach 90–95°C, which may trigger system shutdowns. This is primarily reported during fine-tuning, not inference (From source: community thermal reports; NVIDIA Developer Forums).
- **No `Clocks Event Reasons` thermal flags** were observed during our benchmark suite, including multi-hour sustained runs (Measured).

**Practical recommendations:**
- When running multiple models back-to-back without cooldown, GPU temperatures rise cumulatively. In our benchmark suite, a warm-GPU retest showed 7% lower throughput compared to after full cooldown (Measured). **Allow 60–90 seconds cooldown between model swaps during comparative benchmarks.**
- For sustained overnight inference or training jobs, community-vetted mitigation includes **locking GPU frequency to ~2150 MHz** via `nvidia-smi` to ensure long-term thermal stability (From source: community forums, DGX Spark thermal threads).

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

> ⚠️ **Engine choice is architecture-dependent on the Spark (Sm120).** TRT-LLM was 9–20% faster on Dense models; vLLM was 11–23% faster on MoE models (Measured). Root cause: 14 of 34 FP4 MoE Cutlass kernel tactics fail on GB10's Sm120, forcing TRT-LLM onto slower fallback paths for MoE workloads. Dense models are unaffected. **(⏳ Verify — version-bound finding: TRT-LLM 1.3.0rc2, Sm120. Re-validate on next TRT-LLM release.)**

> ⚠️ **"Headroom"** is critical on the Spark. Unlike discrete GPUs where you hit a hard OOM, the Spark will silently degrade as memory fills up. Budget at least 15–20 GB headroom (Rule-of-thumb) for comfortable operation.

---

## Platform Adaptation Notes

> *These notes help readers on other platforms translate the guidance from this section.*

### For Consumer GPU Users (RTX 3090 / 4090 / 5090)

- **Your constraint hierarchy is inverted:** VRAM (24–32 GB) is the gatekeeper, not bandwidth. Most models over 30B won't fit without aggressive quantization.
- **Bandwidth is generous:** At 936–1,792 GB/s, you generate tokens fast for models that fit.
- **Multi-GPU via PCIe:** Expect 30–50% efficiency loss from PCIe communication overhead. NVLink (available on some workstation cards) largely eliminates this but was removed from consumer Ada Lovelace (RTX 4090) and is not available on RTX 5090 (From source: NVIDIA spec sheets).
- **No FP4 hardware acceleration on pre-Blackwell GPUs.** Use GGUF Q4 or GPTQ INT4 instead — similar compression, but software-decoded.

### For Apple Silicon Users

> ⚠️ **No "M4 Ultra" exists as of April 2026.** Apple's current desktop lineup pairs M4 Max and M3 Ultra in the Mac Studio (From source: Apple Mac Studio specs, 2025).

- **M4 Max:** Up to 128 GB unified memory, ~546 GB/s bandwidth (~2× Spark). Strong for models up to ~70B at Q4 (From source: Apple M4 Max spec).
- **M3 Ultra:** Up to 512 GB unified memory, ~819 GB/s bandwidth (~3× Spark). Can run models with 600B+ parameters entirely in memory — Apple's current high-water mark for local AI capacity (From source: Apple M3 Ultra spec; community reports).
- **No CUDA:** Limited to llama.cpp / MLX frameworks. No vLLM, no TensorRT-LLM.
- **No FP4/FP8 hardware acceleration.** INT4 (GGUF) is your quantization path.
- **DGX Spark's advantage over Apple Silicon** is the NVIDIA software stack: workloads developed on Spark using TensorRT-LLM, vLLM, or cuTile are directly portable to B200/H100 data center GPUs with minimal code changes — a workflow not possible on Apple's ecosystem (From source: NVIDIA Developer Blog, cuTile cross-architecture portability, March 2026).

### NVLink vs. PCIe in Discrete GPU Setups

When splitting a model across multiple discrete GPUs, the interconnect matters:

| Interconnect | Bandwidth | Use Case |
|-------------|-----------|----------|
| PCIe 4.0 x16 | ~32 GB/s | Consumer multi-GPU. 30–50% efficiency loss. |
| PCIe 5.0 x16 | ~64 GB/s | Newer workstations. Better, but still a bottleneck for large models. |
| NVLink (varies by gen) | 600–1,800 GB/s | Data center / workstation. Near-linear scaling for tensor parallelism. |

---

## 🔭 Future Horizon — Hardware Evolution

> These items are too important to ignore but too early to build on. No mechanism explanation, no recommendations. Just: what it is, why it could matter, and when to re-check.

**DGX Station GB300 (entering early shipment, 2026)**
Blackwell Ultra workstation with B300 GPU + 72-core Grace CPU. ~748 GB unified memory (252 GB HBM3E + 496 GB LPDDR5X), HBM3E bandwidth (~8 TB/s class). Operates at **1.6 kW** — a fundamentally different class from Spark's ~200W envelope. If you outgrow a single Spark, this is the likely next step, not a replacement. (From source: ServeTheHome and Tom's Hardware DGX Station GB300 reviews; GTC 2025/2026 announcements)

**GB10 successor / "Spark 2"**
No official announcement as of April 2026. Rumors suggest an "N2" chip series for Q3 2027 that may serve as the foundation for next-gen SFF AI computers (From source: VideoCardz.com, April 2026). Treat as speculation.

**Vera Rubin architecture (data center, late 2026+)**
Next-generation NVIDIA platform: Vera CPU (88 custom "Olympus" ARM cores), Rubin GPU with HBM4 memory (~22 TB/s bandwidth), NVLink 6 (~3.6 TB/s per GPU), ConnectX-9 SuperNICs. Targets rack-scale AI factories, not desktop. No Rubin-based desktop analog announced. (From source: StorageReview GTC 2026 coverage; NVIDIA Vera Rubin platform announcements)

**NVIDIA Dynamo 1.0 (production, data-center focused)**
Open-source distributed inference framework: disaggregated prefill/decode, dynamic GPU scheduling, KV-aware routing. Now production-ready but documented and tuned for data-center Blackwell/Hopper deployments, not DGX Spark. Features like ModelExpress (fast checkpoint restore over RoCE) could become relevant for multi-Spark setups if Spark-specific recipes materialize. (From source: NVIDIA Developer Blog, "How NVIDIA Dynamo 1.0 Powers Multi-Node Inference at Production Scale", 2026)

**Community multi-Spark beyond 4 nodes**
While NVIDIA officially supports up to 4 nodes, community builders have demonstrated **8-node DGX Spark clusters** using RoCE switches (From source: Reddit r/LocalLLaMA, Alex Ziskind 8-DGX cluster). These remain DIY configurations without official support.

> 🗓 **Re-check:** Next refresh cycle (July 2026). Watch for: N2 chip / Spark 2 announcements, GB300 shipping reviews, Dynamo Spark recipes, community multi-node performance data at scale.

---

*Section Status: Research-Verified Refresh v1.0 – 2026-04-02*
*Research: Perplexity (hardware specs, multi-node, Apple Silicon), Gemini (4-node official support, SSD identification, thermal mitigations). Cross-source synthesis and NVIDIA blog verification: Claude.*
*Reviewer feedback from v0.8: ChatGPT (structural, concurrency, KV cache scope), Gemini (FP8 table correction, visualization notes)*
*Reference Platform: NVIDIA DGX Spark*
