# Part I – Section 0: Hardware Layer – "The Boundary"

> **Guiding Principle:** *If I change X in my hardware, what happens to Y in my model performance?*
> **Reference Platform:** NVIDIA DGX Spark (GB10 Grace Blackwell Superchip)
> **Status:** Content Draft v0.2 – Ready

---

## Why This Section Comes First

Every other decision in this manual – which model, which engine, which quantization, which context length – is constrained by your hardware. Understanding your hardware is not about memorizing specs. It's about knowing **where your ceiling is** so you stop blaming the model for problems the platform caused.

On the DGX Spark, the constraint hierarchy is inverted compared to consumer GPUs: **memory capacity is generous (128 GB), but memory bandwidth (273 GB/s) is the dominant bottleneck.** You can load almost any model – but how fast it generates tokens is determined by how quickly data moves through memory.

---

## 0.1 🔴 Unified Memory – Your Model Capacity

### What It Is

The DGX Spark uses 128 GB of **unified LPDDR5X memory**, shared coherently between the CPU and GPU via NVLink-C2C. There is no separate "VRAM" and "system RAM." Both processors see the same memory address space.

This is fundamentally different from a discrete GPU setup where the GPU has its own VRAM (e.g., 24 GB on an RTX 4090) and the CPU has its own system RAM, connected by a PCIe bus.

### Why It Changes Everything

On discrete GPU systems, VRAM is the ultimate gatekeeper – if the model doesn't fit in VRAM, it doesn't run (or runs with severe offloading penalties). On the Spark, this hard wall is replaced by a **soft gradient**: models that would be impossible on a 24 GB consumer GPU simply load and run. The question shifts from "does it fit?" to "does it run fast enough?"

### What Fits in 128 GB

**Base VRAM Requirement = Model Parameters × Bytes per Parameter**

| Model Parameters | FP16 / BF16 (2 bytes) | FP8 (1 byte) | FP4 / INT4 (~0.5 bytes) | Fits on Spark? |
|-----------------|----------------------|--------------|------------------------|----------------|
| 7–8B | ~16 GB | ~8 GB | ~4–5 GB | ✅ Easily, with massive headroom |
| 13–14B | ~28 GB | ~14 GB | ~7–8 GB | ✅ Comfortable |
| 30–34B | ~68 GB | ~34 GB | ~17–20 GB | ✅ Good headroom at FP8/FP4 |
| 70B | ~140 GB | ~70 GB | ~35–40 GB | ✅ at FP8/FP4; ⚠️ tight at FP16 |
| 120–140B (MoE) | ~280 GB | ~140 GB | ~70–80 GB | ✅ at FP4; ⚠️ at FP8 (tight with KV cache) |
| 200B+ | ~400 GB | ~200 GB | ~100 GB | ⚠️ FP4 only; may need Dual-Spark |
| 405B | ~810 GB | ~405 GB | ~200 GB | ❌ Single Spark; ✅ Dual-Spark at FP4 |

> ⚠️ **These are back-of-the-envelope weight-only estimates.** Real memory consumption = weights × (1.1–1.4) + KV cache + runtime overhead. A 70B model at FP8 needs ~70 GB for weights but will consume 85–100 GB with KV cache and engine overhead at moderate context lengths. See Section 1A.4 (KV Cache) for the detailed breakdown.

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

---

## 0.2 🔴 Memory Bandwidth – The True Speed Limit

### What It Is

Memory bandwidth measures how fast data moves between memory and the compute cores. On the DGX Spark, this is **~273 GB/s** (unified LPDDR5X).

### Why This Is the #1 Bottleneck on the Spark

LLM token generation (decoding) is **memory-bandwidth-bound**: for each token generated, the GPU effectively reads the full model weights from memory. The speed at which it can do this determines your tokens per second.

The Spark's 273 GB/s is generous compared to PCIe transfers (~64 GB/s) but modest compared to discrete GPU memory:

| System | Memory | Bandwidth | Relative Speed |
|--------|--------|-----------|---------------|
| **DGX Spark** | **128 GB unified LPDDR5X** | **~273 GB/s** | **1× (baseline)** |
| RTX 3090 | 24 GB GDDR6X | 936 GB/s | ~3.4× faster per token |
| RTX 4090 | 24 GB GDDR6X | 1,008 GB/s | ~3.7× faster per token |
| RTX 5090 | 32 GB GDDR7 | ~1,700 GB/s | ~6.2× faster per token |
| Apple M2 Ultra | 192 GB unified | ~800 GB/s | ~2.9× faster per token |
| A100 80GB | 80 GB HBM2e | 2,039 GB/s | ~7.5× faster per token |
| H100 80GB | 80 GB HBM3 | 3,350 GB/s | ~12.3× faster per token |

### What This Means in Practice

Real-world benchmarks confirm the theoretical picture:

- **GPT-OSS 20B (FP4) on Spark:** ~50 tokens/s decode – usable for interactive work
- **Llama 3.1 70B (Q4) on Spark:** ~15–20 tokens/s decode – acceptable for single-user
- **GPT-OSS 120B (FP4) on Spark:** ~38 tokens/s decode – surprisingly usable due to FP4 hardware acceleration
- **Same 120B on RTX 5090:** ~205 tokens/s – confirming that bandwidth is the bottleneck

> **The Spark's trade-off is clear: it can load models that no consumer GPU can fit, but generates tokens at roughly 1/3 to 1/4 the speed of a discrete GPU.** For prototyping, development, and moderate interactive use this is fine. For high-throughput production serving, it's not designed for that.

### The Spark's Hidden Strength: Prefill Performance

Token generation (decode) is bandwidth-bound. But **prompt processing (prefill)** is compute-bound. The Spark's Blackwell Tensor Cores deliver strong prefill performance – processing long input prompts quickly, even if the subsequent token-by-token generation is slower.

This matters for workloads like: long document analysis, code review with large files, RAG with extensive context. The Spark processes your input fast, then generates the response at a moderate pace.

### If I Change X, What Happens to Y?

| Change | Effect on DGX Spark |
|--------|-------------------|
| Quantize from FP8 to FP4 | Model is 2× smaller → 2× less data to read per token → roughly 1.5–2× faster decode. AND FP4 is hardware-accelerated on Blackwell. Double win. |
| Use a smaller model (70B → 30B at same precision) | ~2.3× less data to read → proportionally faster decode |
| Increase batch size (concurrent requests) | Amortizes compute overhead, can increase total throughput significantly. Spark showed near-linear scaling up to batch 32 on 8B models |
| Add second Spark (Dual-Spark cluster) | 2× memory (256 GB), 2× aggregate bandwidth (~546 GB/s). Good for models that don't fit on one unit. Communication overhead via Ethernet is the trade-off |

---

## 0.3 🟡 Compute Precision Support – The FP4 Advantage

### What It Is

The Spark's Blackwell GPU has hardware acceleration for multiple precision formats. This is not just about "making things smaller" – it's about using hardware-specific fast paths.

### What the Spark Supports Natively

| Precision | Hardware-Accelerated? | Practical Use |
|-----------|---------------------|---------------|
| FP4 (NVFP4) | ✅ Yes – 5th gen Tensor Cores | **The Spark's sweet spot.** Designed for this. Best throughput with acceptable quality. |
| FP8 | ✅ Yes | High quality, good speed. The "safe choice" when quality matters more. |
| BF16 / FP16 | ✅ Yes | Full precision, but eats memory fast. Only for small models on Spark. |
| INT8 | ✅ Yes | Broad support, but FP8 is generally preferred on Blackwell. |
| INT4 (GPTQ/GGUF Q4) | ⚠️ Software only | Works, but no hardware fast path. FP4 is the better choice on Spark. |

### The Key Insight for Spark Users

> **On the Spark, FP4 (NVFP4) is not a compromise – it's the design intent.**

Unlike consumer GPUs where INT4 quantization is a "make it fit" workaround with measurable quality loss, the Spark's FP4 is a hardware-native format with calibrated scales. Benchmarks show ~98% accuracy retention versus BF16, with ~2.7× throughput improvement.

**However:** That ~2% accuracy drop can matter for precision-critical tasks (complex code generation, mathematical reasoning, multi-step logic). For these tasks, FP8 is the safer choice – you spend more memory but keep higher fidelity.

### The Decision for Spark Users

| Scenario | Recommended Precision |
|----------|---------------------|
| Maximum model size (120B+) | FP4 – only way to fit with headroom |
| Best quality on 70B | FP8 – fits comfortably, high fidelity |
| Best quality on 30B or smaller | BF16 – you have the memory, use it |
| Best throughput (speed matters most) | FP4 – hardware-accelerated, smallest footprint |
| Tool Calling / structured output | FP8 minimum – structured tasks are sensitive to quantization noise |

---

## 0.4 🟡 The GB10 Architecture – What Makes Spark Different

### What It Is

The GB10 Grace Blackwell Superchip combines a Blackwell GPU and a Grace ARM CPU on a single chip, connected via NVLink-C2C (not PCIe). This is a fundamentally different architecture than a "CPU + discrete GPU on a motherboard."

### Why It Matters

| Feature | Discrete GPU (e.g., RTX 4090) | DGX Spark (GB10) |
|---------|-------------------------------|-------------------|
| Memory model | Separate VRAM + System RAM | Unified, coherent, shared |
| CPU-GPU transfer | PCIe (32–64 GB/s) | NVLink-C2C (~5× PCIe Gen 5) |
| Memory capacity | GPU limited (24–32 GB consumer) | 128 GB shared |
| Memory bandwidth | High (1,000+ GB/s GPU-local) | Moderate (273 GB/s shared) |
| Model loading | Disk → System RAM → VRAM (copy) | Disk → Unified Memory (direct) |
| Power | 300–600W (GPU alone) | ~210W (entire system) |

### The Implication for Everything That Follows

The Spark doesn't behave like a fast discrete GPU and shouldn't be configured or benchmarked as one. It's closer in philosophy to Apple Silicon (huge unified memory, moderate bandwidth) but with full NVIDIA CUDA/Tensor Core ecosystem support.

**Rules of thumb for Spark users:**
- Don't compare token/s to discrete GPUs and feel disappointed – compare capability (what models you CAN run)
- Exploit FP4 aggressively – it's your hardware advantage
- Monitor memory headroom, not VRAM limits – there's no hard OOM, but performance degrades when headroom shrinks
- Prefill is your strength; decode is your bottleneck

---

## 0.5 🟡 CPU & System Considerations

### The ARM CPU

The Spark's 20-core ARM CPU (10× Cortex-X925 performance cores + 10× Cortex-A725 efficiency cores) handles preprocessing, tokenization, scheduling, and any CPU-side logic (Python orchestration, API serving, data loading).

For single-user inference, the CPU is not a bottleneck. For multi-user serving or complex agent workflows with multiple concurrent processes, CPU utilization should be monitored.

### Memory Allocation

Since memory is unified and shared between CPU and GPU, heavy CPU-side processing (e.g., large Python data structures, multiple inference engine instances) directly competes with GPU memory for model weights and KV cache. This is different from discrete systems where CPU RAM and VRAM are independent pools.

> **Spark-specific rule:** Every GB used by CPU-side processes is a GB not available for model weights or KV cache. Plan your total system memory budget, not just the "model size."

---

## 0.6 🟡 Dual-Spark Clustering

### What It Is

Two DGX Spark units can be connected via dual QSFP Ethernet ports (aggregate 200 Gb/s) to form a small inference cluster. NVIDIA states this enables models up to 405B parameters at FP4.

### When It Makes Sense

| Scenario | Single Spark | Dual-Spark |
|----------|-------------|------------|
| Models up to ~120B at FP4 | ✅ Fits | Overkill |
| Models 140B–200B at FP8 | ❌ Too large | ✅ Viable |
| Llama 3.1 405B at FP4 | ❌ ~200 GB needed | ✅ 256 GB available |
| Maximum speed for models that fit on one unit | ✅ No communication overhead | ❌ Slower due to network latency |

### The Trade-off

Ethernet at 200 Gb/s (= ~25 GB/s) is far slower than the internal memory bus (273 GB/s). Inter-node communication during tensor-parallel inference will reduce efficiency significantly compared to a single unit. Dual-Spark is for **capability** (running models that don't fit on one unit), not for speed.

---

## 0.7 🟡 Storage I/O

### What It Is

The Spark comes with a 4 TB NVMe SSD. Storage speed determines how fast models load from disk into memory.

### When It Matters

**For experimentation workflows** where you frequently swap between different models, fast storage directly affects your iteration speed:

| Model Size (on disk) | NVMe (~5 GB/s) | SATA SSD (~500 MB/s) |
|---------------------|----------------|---------------------|
| 8B at Q4 (~5 GB) | ~1 second | ~10 seconds |
| 70B at FP8 (~70 GB) | ~14 seconds | ~2.5 minutes |
| 120B at FP4 (~60 GB) | ~12 seconds | ~2 minutes |

The Spark's built-in NVMe is fast enough that model loading is not a practical bottleneck. With 4 TB capacity, you can keep many models stored locally for quick access.

> 📌 **Marker elevated from ⚪ to 🟡** because frequent model testing and swapping is a core use case for the Spark. (ChatGPT observation, confirmed)

---

## 0.8 ⚪ Power & Thermal Constraints

The Spark draws approximately 210W total (entire system, not just GPU). This is dramatically less than discrete GPU setups (a single RTX 4090 draws 450W). Thermal management is handled internally; no special cooling is required.

This is essentially a non-issue for the Spark and included only for completeness. It becomes relevant only if you run Dual-Spark setups in a small enclosed space.

---

## 0.9 ⚪ Multi-GPU Interconnects (NVLink vs. PCIe)

> 📌 **This section is demoted to ⚪ for Spark users** because the Spark is a single-chip system. The internal NVLink-C2C is not user-configurable. This topic becomes relevant only for users working with discrete multi-GPU setups.

NVLink and PCIe interconnects matter when splitting a model across multiple discrete GPUs. Since the Spark uses unified memory, there is no inter-GPU communication bottleneck within a single unit. For Dual-Spark clustering, the interconnect is Ethernet (see 0.6).

**→ For full details on NVLink vs. PCIe in discrete GPU setups, see Platform Adaptation Notes.**

---

## Master Decision Table – "What Can I Run on My Spark?"

> 📌 The most practically useful reference in this section. Tuned specifically for the DGX Spark.

| Model | Precision | Weight Footprint | Est. Total Memory (with KV cache @ 8k ctx) | Remaining Headroom | Decode Speed (est.) | Verdict |
|-------|-----------|-----------------|-------------------------------------------|--------------------|--------------------| --------|
| Llama 3.1 8B | BF16 | ~16 GB | ~22 GB | ~106 GB | ~20 tok/s | ✅ Overkill. Use FP4 for speed. |
| Llama 3.1 8B | FP4 | ~4 GB | ~8 GB | ~120 GB | ~50+ tok/s | ✅ Fast. Great for light tasks. |
| Qwen 2.5 32B | FP8 | ~32 GB | ~42 GB | ~86 GB | ~25–30 tok/s | ✅ Sweet spot. Good quality + headroom. |
| Qwen 2.5 32B | FP4 | ~16 GB | ~24 GB | ~104 GB | ~45+ tok/s | ✅ Fast with good quality. |
| Llama 3.1 70B | FP8 | ~70 GB | ~90 GB | ~38 GB | ~15–20 tok/s | ⚠️ Usable but tight. Monitor context. |
| Llama 3.1 70B | FP4 | ~35 GB | ~50 GB | ~78 GB | ~30–40 tok/s | ✅ Good balance for 70B on Spark. |
| DeepSeek-R1 (MoE 671B total, ~37B active) | FP4 | ~80+ GB | ~100 GB | ~28 GB | ~25–35 tok/s | ⚠️ Fits, MoE helps speed, but tight headroom. |
| GPT-OSS 120B | FP4 | ~60 GB | ~80 GB | ~48 GB | ~38 tok/s | ✅ Spark showcase. Usable for prototyping. |
| Llama 3.1 405B | FP4 | ~200 GB | ~240 GB | ❌ | – | ❌ Single Spark. Needs Dual-Spark. |

> ⚠️ **Speed estimates** are approximate and depend on engine (SGLang, Ollama, vLLM), batch size, context length, and model architecture. MoE models can be faster than expected because only active parameters need to be read per token. Actual benchmarks should be run for your specific configuration. See Section 4 (Runtime Layer) for engine-specific differences.

> ⚠️ **"Remaining Headroom"** is critical on the Spark. Unlike discrete GPUs where you hit a hard OOM, the Spark will silently degrade as memory fills up. Always keep at least 15–20 GB headroom for comfortable operation.

---

## Platform Adaptation Notes

> *These notes help readers working on platforms other than the DGX Spark translate the guidance from this section.*

### For Consumer GPU Users (RTX 3090 / 4090 / 5090)

- **Your constraint hierarchy is inverted:** VRAM (24–32 GB) is the gatekeeper, not bandwidth. Most models over 30B won't fit without aggressive quantization.
- **Bandwidth is generous:** At 936–1700 GB/s, you generate tokens fast for models that fit. A 7B model on an RTX 4090 will feel dramatically faster than on the Spark.
- **Multi-GPU via PCIe:** If you use two GPUs, expect 30–50% efficiency loss from PCIe communication overhead. NVLink (available on some workstation cards) largely eliminates this.
- **FP4:** No hardware acceleration on pre-Blackwell consumer GPUs. Use GGUF Q4 or GPTQ INT4 instead – similar compression, but software-decoded.

### For Apple Silicon Users (M2/M3/M4 Ultra)

- **Similar philosophy to Spark:** Large unified memory (up to 192 GB), moderate bandwidth (~400–800 GB/s).
- **Better bandwidth than Spark** (~800 GB/s on M2 Ultra vs. 273 GB/s), so faster token generation for same model size.
- **No CUDA:** You're limited to llama.cpp / MLX frameworks. No vLLM, no TensorRT-LLM.
- **No FP4/FP8 hardware acceleration.** INT4 (GGUF) is your quantization path.

---

*Section Status: Content Draft v0.2 – Ready
*Reference Platform: NVIDIA DGX Spark*