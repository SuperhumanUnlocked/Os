# Local Intelligence Field Manual

**Copyright © 2026 Superhuman Unlocked**
**All rights reserved.**
**This work is governed by the Gepetto Library Licensing & Distribution Framework**

---

## What Is LIFM?

The **Local Intelligence Field Manual (LIFM)** is a living technical document focused on local LLM deployment, benchmarking, and infrastructure design.

It serves four functions:
- **Cognitive framework** — a structured model for thinking about local AI systems.
- **Methodological reference** — connecting external theory with hands-on experimentation.
- **Public research log** — documenting benchmarks, architecture decisions, and runtime behavior.
- **Strategic instrument** — demonstrating applied competence in sovereign AI systems.

LIFM is not a finished book.
It evolves with hardware, runtimes, models, and measured results.

LIFM is protected structurally, not through access restriction.
- It evolves continuously.
- Static copies become outdated quickly.
- Later sections integrate experiential insights from building Gepetto.

This makes simple duplication less valuable without ongoing engagement.
Protection comes from authorship, iteration, and integration — not secrecy.

As Gepetto matures, LIFM may become:
- Machine-readable
- Structurally indexed
- Partially automated
- A feedback layer for system self-improvement

At that point, it transitions from documentation to infrastructure.

---

> **Purpose:** Understand every factor that influences the quality, speed, and usability of locally running LLMs – to make informed model selection and configuration decisions.
>
> **This is not a complete LLM encyclopedia. It is a systematic knowledge base for building operational expertise with local LLM systems – designed to teach first, then serve as reference.**
>
> **Language:** English

---

## Reference Platform

> **NVIDIA DGX Spark** (GB10 Grace Blackwell Superchip)
> - 128 GB Unified LPDDR5X Memory (shared CPU/GPU, coherent via NVLink-C2C)
> - ~273 GB/s Memory Bandwidth (main performance bottleneck)
> - FP4/FP8 hardware-accelerated via 5th-gen Tensor Cores, up to 1 PFLOP FP4 sparse
> - 20 ARM cores (10× Cortex-X925 + 10× Cortex-A725)
> - 4 TB NVMe SSD (Samsung PM9E1, PCIe 5.0), ~140W SoC TDP / ~195W system
> - Multi-Spark clustering via 200 Gb/s RoCE v2 (up to 4 nodes / 700B parameters)
> - DGX OS with full NVIDIA AI software stack
>
> All content is written primarily for this platform.
> Platform Adaptation Notes for consumer GPUs, multi-GPU PCIe, and Apple Silicon where relevant.

---

## Top 10 Daily Drivers – Orientation Index

*Navigation map to the factors that affect daily work most. Not Part V – just a lens for Part I.*

| # | Daily Driver | Why It Matters Daily | Section |
|---|-------------|---------------------|---------|
| 1 | VRAM vs. Model Size vs. Quantization | "Can I even run this?" | 2.1, 2.2, 3D.1.1, 3D.2.1 |
| 2 | Dense vs. MoE Trade-offs | Predictability vs. efficiency | 3A.1.1 |
| 3 | Context Length vs. KV Cache vs. VRAM | "Why did it just crash at turn 15?" | 3A.2.1, 3A.2.2, 7A.2 |
| 4 | Training Profile (Instruct/Reasoning/Tool-Use) | "Why does it refuse / ramble / fail to call tools?" | 3B.1.1–3B.2.2 |
| 5 | Quantization Impact on Intelligence | "Did I save VRAM or lobotomize my model?" | 3D.1.1 |
| 6 | Engine Choice & Format Compatibility | "Why won't it load / why is it slow?" | 6.1, 6.2 |
| 7 | Orchestration & Workflow Design | "How do I chain tools, steps, and models into a working system?" | 11A.1, 11A.2 |
| 8 | Memory & Retrieval | "Why doesn't it remember yesterday? Why did it retrieve garbage?" | 11B.1, 11B.2 |
| 9 | Structured Output & Tool Calling Reliability | "Why does the JSON keep breaking?" | 8.2, 8.3 |
| 10 | Sampling Parameters & Prompt Templates | "Why is the output random / flat / behaving differently?" | 7B.1, 7B.2 |

---

## Contents

### Part I: LLM Infrastructure & Influence Factors

#### 1. Conceptual Primitives – "The Language"
*The minimum foundations without which the rest of this manual is unreadable.*

- 1.1 🔴 What Is an LLM?
- 1.2 🔴 Parameters & Weights
- 1.3 🔴 The Transformer Block
- 1.4 🔴 Tokens, Embeddings & Vocabulary
- 1.5 🟡 Training at a Glance

> 🔭 **Future Horizon:** The Transformer paradigm this entire manual builds on is being actively challenged – Recursive LMs, State Space Models (Mamba/Jamba), hybrid architectures. No practical relevance for local deployment yet. Re-check every refresh cycle.

> 📌 **Companion document:** `LIFM_Glossary.md` – term definitions with back-references to the section where the mechanism is explained. The Glossary is a lookup tool; this section teaches the connections.

#### 2. Hardware Layer – "The Boundary"
*What you have defines what you can do. The hardest constraint.*

- 2.1 🔴 Memory Capacity (Unified) – The Ultimate Gatekeeper
- 2.2 🔴 Memory Bandwidth – The True Speed Limit
- 2.3 🟡 Compute Precision Support
- 2.4 🟡 GPU Architecture Generations
- 2.5 🔴 Multi-Spark Networking
- 2.6 🟡 CPU & System RAM – The Overlooked Bottleneck
- 2.7 ⚪ Storage I/O
- 2.8 ⚪ Power & Thermal Constraints

#### 3. Model Layer – "The Blueprint"
*Internal model design along four independent axes.*

**Axis A: Architecture – "How It Computes"**

- 3A.1 — What It IS and What It Weighs
  - 3A.1.1 🔴 Dense vs. MoE – The Fundamental Split
  - 3A.1.2 🔴 Attention Variants (MHA, GQA, MQA, MLA)
  - 3A.1.3 🟡 Hybrid Architectures
  - 3A.1.4 🟡 Speculative Decoding Compatibility
  - 3A.1.5 ⚪ Tokenizer Design
- 3A.2 — What It Costs to Run
  - 3A.2.1 🔴 Context Window Design
  - 3A.2.2 🔴 KV Cache – The Hidden Memory Consumer
  - 3A.2.3 🔴 Long-Context Extensions

**Axis B: Training Paradigm – "How It Was Shaped"**

- 3B.1 — Signal Sources & Optimization
  - 3B.1.1 🔴 Base vs. Instruct – The Fundamental Behavioral Split
  - 3B.1.2 🔴 The Post-Training Pipeline (SFT, DPO, RLHF, RLVR)
  - 3B.1.3 🔴 SFT / Distillation
  - 3B.1.4 🔴 Preference Optimization
  - 3B.1.5 🔴 RL from Preferences
  - 3B.1.6 🔴 RLVR – Reinforcement Learning with Verifiable Rewards
- 3B.2 — Profiles, Capabilities & Deployment
  - 3B.2.1 🔴 Reasoning-Tuned Models
  - 3B.2.2 🔴 Tool-Use-Tuned
  - 3B.2.3 🟡 Combined Training Profiles
- 3B.3 — Safety, Anti-Alignment & Policy Manipulation
  - 3B.3.1 ⚪ Safety / Policy-Tuned

**Axis C: Specialization – "What It Was Trained On"**

- 3C.1 — Core Specializations
  - 3C.1.1 🔴 General Purpose LLM
  - 3C.1.2 🔴 Code Generation & Understanding
  - 3C.1.3 🔴 Agent-Optimized
- 3C.2 — Extended Specializations
  - 3C.2.1 🟡 RAG / Retrieval-Optimized
  - 3C.2.2 🟡 Math & Formal Reasoning
  - 3C.2.3 🟡 Multilingual Capabilities
  - 3C.2.4 🟡 Creative Writing & Long-Form Text
  - 3C.2.5 🟡 Multimodal
  - 3C.2.6 🟡 Long-Context Optimized
  - 3C.2.7 ⚪ Domain-Specific

**Axis D: Numeric Precision – "At What Fidelity"**

> **Three Precision Surfaces:** Weight Precision (stored parameters), KV-Cache Precision (cached attention states), Compute Precision (matrix math bit-width). "The model is Q4" describes only one of three.

- 3D.1 — Precision Foundations
  - 3D.1.1 🔴 Precision Levels & Signal Decay (BF16→FP8→FP4/NVFP4/MXFP4→INT4, Capability Cliff, outlier mechanics)
  - 3D.1.2 🟡 Native Training Precision (BF16 ceiling, QAT with Gemma 3 as first official QAT product line)
  - 3D.1.3 🟡 Hardware-Accelerated Precision (Native vs. Emulated, GPU Generation Map, DGX Spark Spotlight)
- 3D.2 — Precision in Practice
  - 3D.2.1 🟡 Quantization Formats (AWQ, GGUF K-Quants, EXL2/EXL3, GPTQ legacy, Native FP8/NVFP4, MXFP4/MXFP8)
  - 3D.2.2 🟡 Precision Impact on Speed (Prefill vs. Decode, KV-Cache Quantization as new frontier)
  - 3D.2.3 🟡 Precision Impact on Stability (Error Diffusion, MoE Router, Reasoning Chain Degradation)

#### 4. Model Capabilities – "What Does It Actually Deliver?"

- 4.1 🔴 Task Domain Performance
- 4.2 🔴 Instruction Following Precision
- 4.3 🔴 Structured Output Reliability
- 4.4 🟡 Context Utilization Quality
- 4.5 🟡 Language Competence
- 4.6 🟡 Censorship & Alignment Profile
- 4.7 🟡 Multimodal Capabilities in Practice
- 4.8 🟡 Consistency & Reproducibility

#### 5. Model Ecosystem – "How Do I Get It?"

- 5A: Families & Lineage
  - 5A.1 🔴 Major Model Families
  - 5A.2 🟡 Fine-Tune Lineage & Community Variants
  - 5A.3 🟡 Licensing & Usage Rights
  - 5A.4 ⚪ Update Cycles & Model Freshness
- 5B: Formats & Sources
  - 5B.1 🔴 Format Availability
  - 5B.2 🟡 Model Sources & Repositories

#### 6. Runtime Layer – "The Engine"

- 6.1 🔴 Inference Engines Overview
- 6.2 🔴 Engine-Format Compatibility
- 6.3 🔴 Memory Management
- 6.4 🟡 Batching Strategies
- 6.5 🟡 Scheduling
- 6.6 🟡 Flash Attention & Kernel Optimizations
- 6.7 🟡 Speculative Decoding

#### 7. Launch & Configuration – "The Dials"

- 7A: Pre-flight – "Does It Start? Does It Stay Stable?"
  - 7A.1 🔴 GPU Memory Allocation
  - 7A.2 🔴 Context Length Configuration
  - 7A.3 🟡 Parallelism Strategy
  - 7A.4 🟡 Prompt Caching Configuration
  - 7A.5 ⚪ Container & Environment
- 7B: Behavior – "How Does It Respond?"
  - 7B.1 🔴 Sampling Parameters
  - 7B.2 🔴 System Prompt Design & Prompt Templates

#### 8. API & Interface – "The Control Surface"

- 8.1 🔴 API Standards
- 8.2 🔴 Function Calling / Tool Use
- 8.3 🔴 Structured Output Enforcement
- 8.4 🟡 Streaming & Abort Mechanisms
- 8.5 🟡 Multi-Model Routing
- 8.6 ⚪ Token Counting & Cost Awareness

#### 9. Integration & Governance – "The Guardrails"

- 9.1 🔴 Observability, Logging & Tracing
- 9.2 🟡 Error Handling & Fallback Strategies
- 9.3 🟡 Multi-User / Multi-Request Scheduling
- 9.4 ⚪ Content Filtering & Safety Layers
- 9.5 ⚪ PII Redaction & Data Privacy
- 9.6 ⚪ Model Lifecycle Management

#### 10. The Human Factor – "The Real Variable"

- 10.1 🔴 Prompt Engineering Discipline
- 10.2 🔴 Task Decomposition
- 10.3 🟡 Evaluation Competence
- 10.4 🟡 Feedback Loops
- 10.5 ⚪ Latency Tolerance & UX Expectations

#### 11. System Layer – "The Glue"

- 11A: Orchestration – "The Conductor"
  - 11A.1 🔴 Workflow Types
  - 11A.2 🔴 Tool Routing
  - 11A.3 🟡 Multi-Model Routing
  - 11A.4 🟡 Failure Modes
  - 11A.5 🟡 Orchestration Observability
  - 11A.6 ⚪ Frameworks & Libraries
- 11B: Memory & Persistence – "The Long-Term Memory"
  - 11B.1 🔴 Memory Taxonomy
  - 11B.2 🔴 Retrieval Patterns
  - 11B.3 🟡 Write Policy
  - 11B.4 🟡 Drift & Versioning
  - 11B.5 🟡 Embedding Strategies
  - 11B.6 ⚪ Storage Backends
  - 11B.7 ⚪ Privacy / PII Boundary

---

### Part II: Evaluation Framework

- II.1 🔴 Practical Evaluation Methods
- II.2 🔴 Task-Specific Evaluation Criteria
- II.3 🔴 Speed & Efficiency Metrics
- II.4 🟡 Key Benchmarks – What They Measure and Where They Lie
- II.5 ⚪ Benchmark Deep Dive

### Part III: Decision Matrix

- III.1 🔴 Use Case Definition Template
- III.2 🔴 Elimination Criteria
- III.3 🔴 Scoring Dimensions & Weights
- III.4 🟡 Weighted Comparison Template
- III.5 🟡 Decision Documentation

### Part IV: Model Assessments

- IV.1 🔴 Assessment Template
- IV.2 🔴 Individual Model Profiles
- IV.3 🟡 Head-to-Head Comparisons
- IV.4 🟡 Final Recommendations & Deployment Notes

### Part V: Operational Field Manual

- V.1 🔴 Quick Decision Tree: "Which Model for Which Task?"
- V.2 🔴 Configuration Cheat Sheet: "Optimal Defaults by Use Case"
- V.3 🔴 Troubleshooting Guide: "It's Slow / Wrong / Crashing – Now What?"
- V.4 🟡 Model Swap Guide
- V.5 🟡 Hardware Upgrade Decision Guide

---

## Meta-Logic: The Hierarchy of Constraints

```
Hardware        → Boundary          (what CAN run)
Architecture    → Controllability   (how PREDICTABLE it is)
Training        → Cooperation       (how OBEDIENT it is)
Specialization  → Task Fit          (how RELEVANT it is)
Numerics        → Signal Integrity  (how FAITHFUL it is)
Runtime         → Efficiency        (how FAST it runs)
Config          → Behavior          (how it RESPONDS)
API             → Capability        (what it CAN DO)
Orchestration   → Agency            (what it CAN PLAN & EXECUTE)
Memory          → Continuity        (what it REMEMBERS)
Human           → Success           (did it HELP?)
```

> *Governance is not a layer – it's a cross-cut that touches every level above.*
