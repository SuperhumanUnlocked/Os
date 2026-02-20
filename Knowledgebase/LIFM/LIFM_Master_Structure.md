# Local Intelligence Field Manual
## Master Structure v1.0

> **Purpose:** Understand every factor that influences the quality, speed, and usability of locally running LLMs – to make informed model selection and configuration decisions.
>
> **This is not a complete LLM encyclopedia. It is a systematic knowledge base for building operational expertise with local LLM systems – designed to teach first, then serve as reference.**
>
> **Language:** English
> **Status:** Process revision – transitioning to research-first workflow
> **Master Location:** `D:\ai\KnowledgeBase\LIFM\`

---

## Reference Platform

> **NVIDIA DGX Spark** (GB10 Grace Blackwell Superchip)
> - 128 GB Unified LPDDR5X Memory (shared CPU/GPU, coherent via NVLink-C2C)
> - ~273 GB/s Memory Bandwidth (main performance bottleneck)
> - FP4/FP8 hardware-accelerated via 5th-gen Tensor Cores, up to 1 PFLOP FP4 sparse
> - 20 ARM cores (10× Cortex-X925 + 10× Cortex-A725)
> - 4 TB NVMe SSD, ~210W TDP
> - Dual-Spark clustering via 200 Gb/s Ethernet (up to 405B parameters)
> - DGX OS with full NVIDIA AI software stack
>
> All content is written primarily for this platform.
> Platform Adaptation Notes for consumer GPUs, multi-GPU PCIe, and Apple Silicon where relevant.

---

## Development Process

### Authoring Workflow (14 Steps)

| Phase | Step | Who | What |
|-------|------|-----|------|
| **Define** | 1 | Together | Define the knowledge field (scope, boundaries, relevance) |
| | 2 | Together | Structure the knowledge field → update this Master Structure |
| **Research** | 3 | Claude | Formulate a targeted research brief for the section (using `LIFM_Research_Brief_Template.md`). First check `LIFM_Research_Backlog.md` for pre-verified items targeting this section. |
| | 4 | Gepetto | Research via Perplexity / Gemini / separate chat → first summary |
| | 4a | Together | Quick alignment: Is the information base sufficient, or are there gaps? |
| | 5 | Claude | Targeted follow-up research (web search) to fill gaps and verify |
| | 6 | Together | Update the section structure in this document if needed |
| **Write** | 7 | Claude | Write a complete first draft as artifact |
| **Review** | 8 | Gepetto | Send draft to ChatGPT and Gemini with a **focused review brief** |
| | 9 | Together | Evaluate reviews, discuss, Claude integrates agreed changes |
| **Finalize** | 10 | Claude | Write final version as `.md` file |
| | 11 | Gepetto | Full read-through → discuss details, questions, findings |
| | 12 | Claude | Incorporate final adjustments |
| **Maintain** | 13 | Gepetto | Ongoing use → flag issues, new information, practical findings |
| | 14 | Together | Passages older than 3 months → verify & refresh (update date stamp even if unchanged) |

### Retrofit Process for Existing Sections

Existing sections skip Steps 1–2 (structure exists) and enter at Step 3:
1. Claude formulates a **verification research brief** per section: "This section claims X, Y, Z – does this still hold as of February 2026?"
2. Gepetto researches (Step 4), Claude verifies (Step 5)
3. Update only what has changed; set a fresh date stamp
4. Full rewrite only if structural problems are found

### Collaboration Model

Content is developed across Claude (primary author, integration, structure), ChatGPT (technical review, framework contributions), and Gemini (technical review, infrastructure expertise). Gepetto makes all final decisions. Research contributions via Perplexity where needed.

---

## Editorial Rules

### 1. Causality Rule
> *"If I change X, what happens to Y in my performance/intelligence?"*
> Every section must answer this. Facts without impact explanation → not done.

### 2. Relevance Markers
> - 🔴 Changes outcomes daily/weekly, OR must-know for model selection (incl. future-critical like Tool Use)
> - 🟡 Important for model comparison, debugging, or upcoming project phases
> - ⚪ Background knowledge – know it exists, refer back for edge cases
> - **Test:** Too high if removing it wouldn't change a near-term decision. Too low if ignorance causes a bad selection or runtime failure.

### 3. Numeric Claim Tags
> Every number must be tagged:
> - **(Rule-of-thumb)** – approximation
> - **(Measured)** – tested on our Spark or cited benchmark
> - **(From source: title/date)** – traceable origin
>
> No untagged numbers. Prevents "sounds-right" dogma.

### 4. Common Traps Requirement
> Every 🔴 subsection includes a **"⚠️ Common Traps"** box: frequent misconceptions and errors.

### 5. Future Horizon Boxes
> **"🔭 Future Horizon"** boxes mark developments that are too important to ignore but too early to build on. Not speculation – only include items with published research, working prototypes, or active development by major labs.
>
> **Future Horizon is the only allowed place for non-deployed items.** All other content must describe deployed, usable technology.
>
> Rules: No mechanism explanation (too early), no recommendations (nothing to recommend yet). Just: what it is, why it could matter, and when to re-check.
>
> These boxes are mandatory review targets during the 3-month refresh cycle (Step 14).

### 6. Mechanism Over Snapshot (12-Month Truth Test)
> Every claim must pass: *"Will this still be true in 12 months?"*
>
> **Yes →** Write it. Mechanisms, physics, structural relationships, conditional decision logic.
> **No →** Rewrite as the timeless mechanism. If the time-bound fact is needed, tag it:
> - **(⏳ Verify)** – likely to change; check current docs before relying on it
> - **(🗓 Snapshot YYYY-MM)** – describes a point in time, not a universal truth
>
> **Allowed Snapshot Zones** (tagged statements expected):
> Landscape summaries (🗓), Compatibility matrices (⏳), Performance numbers (⏳ or 🗓)
>
> Everything else: mechanism-first, no exceptions.
>
> **Decision logic ≠ prescriptive defaults.** ✗ "Always use NVFP4." ✓ "If latency-tolerant and hardware supports native FP4, NVFP4 offers the best throughput-per-VRAM tradeoff."

### 7. Freshness Rule
> AI-generated content (Claude, ChatGPT, Gemini) defaults to training data, not current facts. Every section requiring current state goes through the Research phase (Steps 3–5) before writing. No exceptions.

---

## Content Guidelines

### Per-Section Format
- **Section 2 (Hardware):** Master Decision Table (Model Size × Quantization × VRAM → Viable Config)
- **Section 3 (Model Layer):** 4D coordinate notation for real models, e.g. "Dense-GQA + Reasoning-Tuned + Code-Specialized + FP8"
- **Section 5 (Ecosystem):** Two sub-pages max. No community model cataloging – families, lineage, format compatibility only.
- **Part II (Evaluation):** Practical tests you actually run locally, not benchmark encyclopedia.
- **Part V (Field Manual):** Written LAST as distillation of Parts I–IV.

### File Organization

#### Notion Mirror
> Local `.md` files are the master – Notion is synchronized once content is stable.
>
> Notion main page: https://www.notion.so/302826dce90a81bbaf42f687bf759b39
>
> **Known Notion API Limitations:**
> - **Tables:** Each `<tr>` must be on its own line. If multiple `<tr>` elements share a line, Notion appends cells as additional columns instead of new rows (result: double columns, half rows). Verified in Section 2 and 3B.
> - **Mermaid:** Notion does not render Mermaid diagrams natively. Include as code blocks or omit from Notion version; local `.md` remains the complete source.
> - **Filenames ending in `.md`:** Notion auto-links any text ending in `.md` (e.g., `Paradigm.md` becomes a hyperlink). Cosmetic only, no content loss.

- This Master Structure = standalone navigation & process hub
- `LIFM_Research_Brief_Template.md` = standardized template for all research briefs (Step 3), including evidence requirements, scope filters, quality checklist, and lessons learned
- `LIFM_Research_Backlog.md` = verified research items from completed sections that target future sections. Consult at Step 3 of each new section. Items removed once integrated into a draft.
- `LIFM_Glossary.md` = separate term reference, maintained alongside content sections
- Content in separate `.md` files per section
- Large sections split along learning boundaries (e.g., 3A → 3A.1 Compute Architecture + 3A.2 Context & Memory)
- File names use underscore convention (e.g., `LIFM_Part_I_Section_3A1_Compute_Architecture.md`), text references use dot notation (3A.1)

### Section File Header Standard
> Every section `.md` file must include this header block:
> ```
> Last verified: YYYY-MM-DD
> Verification scope: [what was checked, e.g., "model examples, runtime compatibility, precision claims"]
> Version: vX.Y
> ```
> The 3-month refresh cycle (Step 14) updates `Last verified` even if content is unchanged.

---

## Open Questions

- [ ] Primary use cases for Gepetto → needed for Part III (Decision Matrix) weighting
- [ ] Part V: separate document or integrated?
- [ ] Agent workflow scope → confirms 🔴 for 3C.3

---

## Top 10 Daily Drivers – Orientation Index

*Navigation map to the factors that affect daily work most. Not Part V – just a lens for Part I.*

| # | Daily Driver | Why It Matters Daily | Section |
|---|-------------|---------------------|---------|
| 1 | VRAM vs. Model Size vs. Quantization | "Can I even run this?" | 2.1, 2.2, 3D.1, 3D.4 |
| 2 | Dense vs. MoE Trade-offs | Predictability vs. efficiency | 3A.1.1 |
| 3 | Context Length vs. KV Cache vs. VRAM | "Why did it just crash at turn 15?" | 3A.2.1, 3A.2.2, 7A.2 |
| 4 | Training Profile (Instruct/Reasoning/Tool-Use) | "Why does it refuse / ramble / fail to call tools?" | 3B.1.1–3B.2.2 |
| 5 | Quantization Impact on Intelligence | "Did I save VRAM or lobotomize my model?" | 3D.1 |
| 6 | Engine Choice & Format Compatibility | "Why won't it load / why is it slow?" | 6.1, 6.2 |
| 7 | Orchestration & Workflow Design | "How do I chain tools, steps, and models into a working system?" | 11A.1, 11A.2 |
| 8 | Memory & Retrieval | "Why doesn't it remember yesterday? Why did it retrieve garbage?" | 11B.1, 11B.2 |
| 9 | Structured Output & Tool Calling Reliability | "Why does the JSON keep breaking?" | 8.2, 8.3 |
| 10 | Sampling Parameters & Prompt Templates | "Why is the output random / flat / behaving differently?" | 7B.1, 7B.2 |

---

## Part I: LLM Infrastructure & Influence Factors

### 1. Conceptual Primitives – "The Language"
*The minimum foundations without which the rest of this manual is unreadable.*

- 1.1 🔴 What Is an LLM? (Transformer architecture, why it dominates, what "generative" means)
- 1.2 🔴 Parameters & Weights (What "70B" means, what a tensor is, what gets stored)
- 1.3 🔴 The Transformer Block (Attention + FFN – what each does mechanically, how they chain)
- 1.4 🔴 Tokens, Embeddings & Vocabulary (How text becomes math and back)
- 1.5 🟡 Training at a Glance (Pre-training → Fine-tuning → Alignment – the pipeline, not the details)

> 🔭 **Future Horizon:** The Transformer paradigm this entire manual builds on is being actively challenged – Recursive LMs, State Space Models (Mamba/Jamba), hybrid architectures. No practical relevance for local deployment yet. Re-check every refresh cycle.

> 📌 **Companion document:** `LIFM_Glossary.md` – term definitions with back-references to the section where the mechanism is explained. The Glossary is a lookup tool; this section teaches the connections.

---

### 2. Hardware Layer – "The Boundary"
*What you have defines what you can do. The hardest constraint.*

- 2.1 🔴 VRAM Capacity – The Ultimate Gatekeeper
- 2.2 🔴 Memory Bandwidth (GB/s) – The True Speed Limit
- 2.3 🟡 Compute Precision Support (FP32, FP16, BF16, FP8, INT8, INT4)
- 2.4 🟡 GPU Architecture Generations (Ampere, Ada Lovelace, Hopper, Blackwell)
- 2.5 🟡 Multi-GPU Interconnects (NVLink vs. PCIe – When and Why It Matters)
- 2.6 🟡 CPU & System RAM – The Overlooked Bottleneck
- 2.7 ⚪ Storage I/O (NVMe Speed for Model Loading)
- 2.8 ⚪ Power & Thermal Constraints

> 📌 Include a **Master Decision Table** (Model Size × Quantization × VRAM → Viable Config).

---

### 3. Model Layer – "The Blueprint"
*Internal model design along four independent axes.*
*A real model is always a 4D coordinate, e.g.: "Dense-GQA + Reasoning-Tuned + Code-Specialized + FP8"*

#### Axis A: Architecture – "How It Computes"

##### 3A.1 — "What It IS and What It Weighs"
→ `LIFM_Part_I_Section_3A1_Compute_Architecture.md`

- 3A.1.1 🔴 Dense vs. MoE – The Fundamental Split
  - 3A.1.1a 🔴 Dense Architecture (all parameters active per token)
  - 3A.1.1b 🔴 Mixture of Experts – Sparse Activation, Router Mechanics
  - 3A.1.1c ⚪ MoE Deep Variants (Top-1 vs. Top-2, Granularity, Shared Experts)
- 3A.1.2 🔴 Attention Variants (MHA, GQA, MQA, MLA) – Quality vs. Efficiency vs. Memory
- 3A.1.3 🟡 Hybrid Architectures (Dense Attention + MoE FFN, emerging variants)
- 3A.1.4 🟡 Speculative Decoding Compatibility
- 3A.1.5 ⚪ Tokenizer Design (BPE, SentencePiece, tiktoken) – Efficiency & Language Bias

##### 3A.2 — "What It Costs to Run"
→ `LIFM_Part_I_Section_3A2_Context_and_Runtime_Memory.md`

- 3A.2.1 🔴 Context Window Design (Trained Length vs. Extended Length)
- 3A.2.2 🔴 KV Cache – The Hidden Memory Consumer
- 3A.2.3 🔴 Long-Context Extensions (RoPE Scaling, YaRN, ALiBi)

#### Axis B: Training Paradigm – "How It Was Shaped"

##### 3B.1 — "Signal Sources & Optimization"

- 3B.1.1 🔴 Base vs. Instruct – The Fundamental Behavioral Split
  - 3B.1.1a 🟡 Light-Instruct vs. Hard-Instruct (Alignment Spectrum)
  - 3B.1.1b 🟡 Chat-Instruct vs. Coding-Instruct (Optimization Target)
- 3B.1.2 🔴 The Post-Training Pipeline (SFT, DPO, RLHF, RLVR)
- 3B.1.3 🔴 SFT / Distillation
- 3B.1.4 🔴 Preference Optimization (DPO and Variants)
- 3B.1.5 🔴 RL from Preferences (RLHF / RLAIF)
- 3B.1.6 🔴 RLVR – Reinforcement Learning with Verifiable Rewards

##### 3B.2 — "Profiles, Capabilities & Deployment"

- 3B.2.1 🔴 Reasoning-Tuned Models
- 3B.2.2 🔴 Tool-Use-Tuned (Capability Layer)
- 3B.2.3 🟡 Combined Training Profiles

##### 3B.3 — "Safety, Anti-Alignment & Policy Manipulation"

- 3B.3.1 ⚪ Safety / Policy-Tuned (Refusal Logic, Alignment Constraints)

#### Axis C: Specialization – "What It Was Trained On"

- 3C.1 🔴 General Purpose LLM
- 3C.2 🔴 Code Generation & Understanding
- 3C.3 🔴 Agent-Optimized (Planning, Multi-Step Execution, Tool Use)
- 3C.4 🟡 RAG / Retrieval-Optimized
- 3C.5 🟡 Math & Formal Reasoning
- 3C.6 🟡 Multilingual Capabilities
- 3C.7 🟡 Creative Writing & Long-Form Text
- 3C.8 🟡 Multimodal (Vision-Language, Audio, Omni)
- 3C.9 🟡 Long-Context Optimized
- 3C.10 ⚪ Domain-Specific (Medical, Legal, Financial, Scientific)

#### Axis D: Numeric Precision – "At What Fidelity"

> **Three Precision Surfaces:** Weight Precision (stored parameters), KV-Cache Precision (cached attention states), Compute Precision (matrix math bit-width). "The model is Q4" describes only one of three.

- 3D.1 🔴 Precision Levels & Signal Decay (BF16→FP8→FP4→INT4, Capability Cliff, outlier mechanics)
- 3D.2 🟡 Native Training Precision (FP32, BF16 – the quality ceiling)
- 3D.3 🟡 Hardware-Accelerated Precision (Native vs. Emulated – FP8/NVFP4 on Hopper/Blackwell)
- 3D.4 🟡 Quantization Formats (GPTQ, AWQ, GGUF K-Quants, EXL2, Native FP8/FP4)
- 3D.5 🟡 Precision Impact on Speed (Prefill vs. Decode, bandwidth vs. compute, KV-cache budget)
- 3D.6 🟡 Precision Impact on Stability (MoE Router sensitivity, Context Fidelity, Structured Output fragility)

---

### 4. Model Capabilities – "What Does It Actually Deliver?"
*Empirical performance, not design intent.*

- 4.1 🔴 Task Domain Performance (Actual quality across task types)
- 4.2 🔴 Instruction Following Precision (Complex prompts, multi-constraint adherence)
- 4.3 🔴 Structured Output Reliability (JSON, XML, Markdown – consistency under pressure)
- 4.4 🟡 Context Utilization Quality (Needle-in-a-Haystack, Long-Context Fidelity)
- 4.5 🟡 Language Competence (English-centric vs. Multilingual)
- 4.6 🟡 Censorship & Alignment Profile (Refusal patterns, uncensored variants)
- 4.7 🟡 Multimodal Capabilities in Practice (What works vs. what's advertised)
- 4.8 🟡 Consistency & Reproducibility

---

### 5. Model Ecosystem – "How Do I Get It?"
*Practical availability. Two pages max – decision aid, not zoo directory.*

#### 5A: Families & Lineage
- 5A.1 🔴 Major Model Families (Llama, Mistral, Qwen, Phi, Gemma, Command-R, DeepSeek)
- 5A.2 🟡 Fine-Tune Lineage & Community Variants (Reading model names, provenance)
- 5A.3 🟡 Licensing & Usage Rights (Open Weight vs. Open Source, Commercial Use)
- 5A.4 ⚪ Update Cycles & Model Freshness

#### 5B: Formats & Sources
- 5B.1 🔴 Format Availability (GGUF, GPTQ, AWQ, EXL2, SafeTensors) – What Runs Where
- 5B.2 🟡 Model Sources & Repositories (Hugging Face, Ollama Library, etc.)

---

### 6. Runtime Layer – "The Engine"
*The software that turns a model file into a running service.*

- 6.1 🔴 Inference Engines Overview (llama.cpp, vLLM, TensorRT-LLM, Exllamav2, Ollama, LM Studio)
- 6.2 🔴 Engine-Format Compatibility (Which engine runs which format)
- 6.3 🔴 Memory Management (Static vs. Dynamic Allocation, PagedAttention)
- 6.4 🟡 Batching Strategies (No Batching, Static, Continuous)
- 6.5 🟡 Scheduling (Prefill vs. Decode Prioritization)
- 6.6 🟡 Flash Attention & Kernel Optimizations
- 6.7 🟡 Speculative Decoding – Speed Without Quality Loss

---

### 7. Launch & Configuration – "The Dials"
*Split: infrastructure knobs vs. behavior knobs. Different worlds – don't mix them.*

#### 7A: Pre-flight – "Does It Start? Does It Stay Stable?"
- 7A.1 🔴 GPU Memory Allocation (gpu_memory_utilization, n_gpu_layers)
- 7A.2 🔴 Context Length Configuration (max_model_len, n_ctx)
- 7A.3 🟡 Parallelism Strategy (Tensor Parallel, Pipeline Parallel, Data Parallel)
- 7A.4 🟡 Prompt Caching Configuration
- 7A.5 ⚪ Container & Environment (Docker, IPC, Shared Memory, CUDA Versions)

#### 7B: Behavior – "How Does It Respond?"
- 7B.1 🔴 Sampling Parameters (Temperature, Top-P, Top-K, Repetition Penalty, Min-P)
- 7B.2 🔴 System Prompt Design & Prompt Templates (ChatML, Alpaca, Vicuna, Llama-Style)

---

### 8. API & Interface – "The Control Surface"
*How you communicate with the running model.*

- 8.1 🔴 API Standards (OpenAI-Compatible API, Native APIs)
- 8.2 🔴 Function Calling / Tool Use
- 8.3 🔴 Structured Output Enforcement (JSON Mode, Grammar-Based Constraints)
- 8.4 🟡 Streaming & Abort Mechanisms
- 8.5 🟡 Multi-Model Routing
- 8.6 ⚪ Token Counting & Cost Awareness

---

### 9. Integration & Governance – "The Guardrails"
*Operational concerns for sustained use. This section governs the system as deployed. It will be expanded after Section 11 defines orchestration and memory.*

- 9.1 🔴 Observability, Logging & Tracing (OpenTelemetry, Metrics)
- 9.2 🟡 Error Handling & Fallback Strategies
- 9.3 🟡 Multi-User / Multi-Request Scheduling
- 9.4 ⚪ Content Filtering & Safety Layers
- 9.5 ⚪ PII Redaction & Data Privacy
- 9.6 ⚪ Model Lifecycle Management (Updates, A/B Testing, Rollback)

> 📌 **Governance Scope Note (to be expanded):** Section 9 currently covers governance for running models as services (API, users, logging, safety). After Section 11A/11B (Orchestration + Memory) is written, governance must extend to:
> - Tool execution permissions (autonomy boundaries, approvals, idempotency)
> - Memory write policy (what is stored, provenance tags, invalidation, drift control)
> - Escalation and auditability (why an agent acted, what it used, what it changed)

---

### 10. The Human Factor – "The Real Variable"

- 10.1 🔴 Prompt Engineering Discipline (Clarity, Structure, Context Provision)
- 10.2 🔴 Task Decomposition (Breaking complex goals into model-friendly steps)
- 10.3 🟡 Evaluation Competence (Can the human judge the output?)
- 10.4 🟡 Feedback Loops (Iterative refinement vs. one-shot prompting)
- 10.5 ⚪ Latency Tolerance & UX Expectations

---

### 11. System Layer – "The Glue"
*What turns a stateless text generator into a working intelligence system.*

#### 11A: Orchestration – "The Conductor"
*Decision, routing, and execution across tools, models, and steps.*

- 11A.1 🔴 Workflow Types (Single-step, multi-step, loop, plan-and-execute)
- 11A.2 🔴 Tool Routing (Selection logic, signatures, structured output reliability)
- 11A.3 🟡 Multi-Model Routing (Fast vs. heavy vs. specialist – when and why)
- 11A.4 🟡 Failure Modes (Tool failure, partial success, retry policy, idempotency)
- 11A.5 🟡 Orchestration Observability (Traces, spans, "why did it do that?")
- 11A.6 ⚪ Frameworks & Libraries (LangChain, LlamaIndex, CrewAI, custom) (⏳ Verify)

#### 11B: Memory & Persistence – "The Long-Term Memory"
*What the system knows beyond the current conversation.*

- 11B.1 🔴 Memory Taxonomy (Short-term context vs. long-term knowledge vs. user profile)
- 11B.2 🔴 Retrieval Patterns (Semantic search, hybrid, filters, recency, authority)
- 11B.3 🟡 Write Policy (What gets stored, who approves, how to prevent junk memory)
- 11B.4 🟡 Drift & Versioning (Update, invalidate, provenance tags)
- 11B.5 🟡 Embedding Strategies (Model choice, chunking, re-indexing)
- 11B.6 ⚪ Storage Backends (ChromaDB, Qdrant, Milvus, pgvector) (⏳ Verify)
- 11B.7 ⚪ Privacy / PII Boundary (What never gets stored)

---

## Part II: Evaluation Framework
*Practical evaluation – tests you actually run locally, not benchmark encyclopedia.*

- II.1 🔴 Practical Evaluation Methods (Blind Testing, Side-by-Side, ELO-Style)
- II.2 🔴 Task-Specific Evaluation Criteria (What "good" means for your use case)
- II.3 🔴 Speed & Efficiency Metrics (Tokens/s, TTFT, Throughput)
- II.4 🟡 Key Benchmarks – What They Measure and Where They Lie
- II.5 ⚪ Benchmark Deep Dive (appendix material)

---

## Part III: Decision Matrix
*Structured scoring to find the best model for each job.*

- III.1 🔴 Use Case Definition Template (Task, Quality, Speed, Resource Budget)
- III.2 🔴 Elimination Criteria (Hard Constraints – VRAM, License, Language)
- III.3 🔴 Scoring Dimensions & Weights
- III.4 🟡 Weighted Comparison Template
- III.5 🟡 Decision Documentation

---

## Part IV: Model Assessments
*Individual evaluations against the Decision Matrix.*

- IV.1 🔴 Assessment Template (Standardized per-model sheet)
- IV.2 🔴 Individual Model Profiles
- IV.3 🟡 Head-to-Head Comparisons for Specific Use Cases
- IV.4 🟡 Final Recommendations & Deployment Notes

---

## Part V: Operational Field Manual
*Distilled quick-reference – written LAST as condensation of Parts I–IV.*

- V.1 🔴 Quick Decision Tree: "Which Model for Which Task?"
- V.2 🔴 Configuration Cheat Sheet: "Optimal Defaults by Use Case"
- V.3 🔴 Troubleshooting Guide: "It's Slow / Wrong / Crashing – Now What?"
- V.4 🟡 Model Swap Guide: "Migrating Without Breaking Workflows"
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
> *See Section 9 for current scope and planned extensions.*

---

*Document: LIFM Master Structure v1.0*
*Completed: Section 1 (v0.2), Section 2 (v0.8), Section 3A.1 (v0.9), Section 3A.2 (v0.9.1), 3B.1–3B.3 (v1.1), 3C (v0.2), 3D (v0.2)*
*Files: 3A.1 → `LIFM_Part_I_Section_3A1_Compute_Architecture.md` ("What It IS and What It Weighs"), 3A.2 → `LIFM_Part_I_Section_3A2_Context_and_Runtime_Memory.md` ("What It Costs to Run"), 3B.1 → `LIFM_Part_I_Section_3B1_Training_Methods.md` ("Signal Sources & Optimization"), 3B.2 → `LIFM_Part_I_Section_3B2_Behavioral_Profiles.md` ("Profiles, Capabilities & Deployment"), 3B.3 → `LIFM_Part_I_Section_3B3_Safety_and_Anti_Alignment.md` ("Safety & Anti-Alignment")*
*Status: Section 3B retrofitted (2026-02-13) – next: Retrofit 3C, 3D via verification briefs*
