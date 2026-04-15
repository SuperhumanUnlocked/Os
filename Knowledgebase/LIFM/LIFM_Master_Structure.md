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

> **Purpose:** Understand every factor that influences the quality, speed, and usability of locally running LLMs – to make informed model selection, configuration, and system design decisions.
>
> **This is not a complete LLM encyclopedia. It is a systematic knowledge base for building operational expertise with local LLM systems – designed to teach the foundations, then guide system construction.**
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
| 3 | Context Budget vs. KV Cache vs. Memory | "Why did it crash / forget / hallucinate at turn 15?" | 3A.2, 5A.1, 5A.3 |
| 4 | Training Profile (Instruct/Reasoning/Tool-Use) | "Why does it refuse / ramble / fail to call tools?" | 3B.1–3B.2 |
| 5 | Quantization Impact on Intelligence | "Did I save VRAM or lobotomize my model?" | 3D.1.1 |
| 6 | Memory Architecture & Retrieval | "Why doesn't it remember? Why did it retrieve garbage?" | 5B.1, 5B.2, 5B.3 |
| 7 | Orchestration & Workflow Design | "How do I chain tools, steps, and models?" | 6.1, 6.2 |
| 8 | Engine Choice & Configuration | "Why won't it load / why is it slow?" | 7A.1, 7B.1 |
| 9 | Structured Output & Tool Calling Reliability | "Why does the JSON keep breaking?" | 4.3, 8.2 |
| 10 | Prefix Caching & State Preservation | "How do I avoid re-computing everything on every turn?" | 5A.1, 5A.5, 7B.5 |

---

## Contents

### Part I: LLM Infrastructure & System Design

> **Reading order:** Sections 1–4 teach understanding (what models are, what they do). Sections 5–6 teach system design (how to build with them). Sections 7–9 teach operations (how to run and govern them).

---

#### 1. Conceptual Primitives – "The Language"
*The minimum foundations without which the rest of this manual is unreadable.*

- 1.1 🔴 What Is an LLM?
- 1.2 🔴 Parameters & Weights
- 1.3 🔴 The Transformer Block
- 1.4 🔴 Tokens, Embeddings & Vocabulary
- 1.5 🟡 Training at a Glance

> 🔭 **Future Horizon:** The Transformer paradigm this entire manual builds on is being actively challenged – Recursive LMs, State Space Models (Mamba/Jamba), hybrid architectures. No practical relevance for local deployment yet. Re-check every refresh cycle.

> 📌 **Companion document:** `LIFM_Glossary.md` – term definitions with back-references to the section where the mechanism is explained.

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
  - 3D.1.1 🔴 Precision Levels & Signal Decay
  - 3D.1.2 🟡 Native Training Precision
  - 3D.1.3 🟡 Hardware-Accelerated Precision
- 3D.2 — Precision in Practice
  - 3D.2.1 🟡 Quantization Formats
  - 3D.2.2 🟡 Precision Impact on Speed
  - 3D.2.3 🟡 Precision Impact on Stability

#### 4. Model Capabilities – "What Does It Actually Deliver?"
*Observable output quality — what Section 3 does not cover.*

- 4.1 🔴 Task Domain Performance
- 4.2 🔴 Instruction Following Precision
- 4.3 🔴 Structured Output Reliability
- 4.4 🟡 Consistency & Reproducibility

> **Scope:** Section 3 = what the model IS. Section 4 = what it DELIVERS. Failure modes and diagnostic heuristics live here. Mechanisms and configuration live in 3, 7, 8.

---

#### 5. Context & Memory Management – "The Long Game"
*How to make an LLM remember, retrieve, and reason beyond its native context window.*

> **Scope boundary — the hard line:**
> - **Section 3A.2** = KV-cache *mechanics* (formulas, capacity, extensions). How context physically works.
> - **Section 5** = Context and memory *strategies*. What to do when the KV cache is not enough, and how to architect systems that extend effective context without destroying quality.
> - **Section 7B.5** = Prompt caching *configuration* (engine flags, setup). How to turn it on.
>
> **The central tension:** Every local LLM has a finite context window. Real systems — multi-turn conversations, document-grounded reasoning, agent workflows — routinely exceed it. The operator's job is not to avoid this limit but to manage it: deciding what enters the context, what leaves, what lives in external memory, and how retrieval quality shapes output quality.

**5A: Context Budget & Lifecycle – "What Fits, What Stays, What Goes"**

> **Scope:** 5A covers what happens *inside* the context window — allocation, eviction, compression, session continuity. 5B covers what happens *outside* — external memory stores, retrieval, state persistence.

- 5A.1 🔴 Context Budget Anatomy
  *The context window is not one pool — it is a budget with competing claimants.*
  - System prompt allocation (fixed cost per request)
  - Conversation history (growing cost per turn)
  - Retrieved context / RAG injection (variable cost per query)
  - Output reservation (must be pre-allocated)
  - The budget equation: `available_for_conversation = context_window − system_prompt − rag_injection − output_reserve`
  - **Prefix caching and the shared-prefix dividend:** When multiple requests share a system prompt, prefix caching (Radix Attention, vLLM APC, TRT-LLM block reuse) stores the KV once — dramatically changing the VRAM math for concurrent agents. The budget equation shifts from "per-user" to "shared-prefix + per-user-delta." *(→ 7B.5 for configuration)*
  - How budget pressure manifests: truncation, quality degradation, OOM

- 5A.2 🔴 Bootstrap Strategies
  *How to load relevant context at conversation start — before the user says anything.*
  - System prompt as persistent memory (cost, limits, when to use)
  - Memory summary injection (condensed prior conversation state)
  - RAG-based bootstrap (retrieve relevant history/documents on session start)
  - Hybrid bootstrap (summary + selective retrieval)
  - Cold start vs. warm start: when the system has prior context vs. when it doesn't
  - The bootstrap tax: every injected token reduces space for conversation

- 5A.3 🔴 Truncation & Eviction Strategies
  *What happens when the context fills up — and how to make the right things survive.*
  - Naive truncation (drop oldest turns) — simple, lossy, common default
  - Sliding window with anchor (keep system prompt + last N turns)
  - Selective eviction (drop by relevance, recency, or importance scoring)
  - Summarize-and-compress (replace older turns with summaries)
  - The eviction decision: what information is load-bearing vs. disposable?
  - Failure modes: losing critical instructions, breaking multi-turn coherence, silent context loss

- 5A.4 🟡 Conversation Compression
  *Techniques for fitting more effective information into less token space.*
  - Turn-level summarization (LLM summarizes its own history)
  - Hierarchical compression (recent = verbatim, older = summary, oldest = keywords)
  - Recursive summarization risks (information loss compounds, hallucination in summaries)
  - When compression helps vs. when it destroys signal
  - Compression quality as a function of the summarizer model

- 5A.5 🔴 Session Reconstruction & State Resurrection
  *Restoring a working system state after interruption — not just loading a new conversation.*
  - The difference between bootstrap (new session) and resurrection (interrupted session)
  - State snapshot strategies: what to capture at checkpoint boundaries
  - Unresolved task recovery: open loops, pending tool calls, partial plans
  - Assumption persistence: which assumptions from the prior session still hold?
  - State handoff between sessions, between models, between operator interactions
  - Tool trace replay: reconstructing what was done without re-executing it
  - Failure mode: the "clean start illusion" — system looks fresh but carries stale assumptions

> **Scope boundary:** Context budget and lifecycle only. Prompt engineering techniques (how to write efficient prompts) → Section 7B.3. Engine-level context configuration (max_seq_len, etc.) → Section 7B.1. Prompt caching configuration → Section 7B.5.

**5B: External Memory & State Persistence – "Beyond the Context Window"**

> **Scope boundary:** Section 3C.2.1 explains RAG as a *model specialization* (what makes a model good at retrieval). This section explains retrieval and memory as *operational systems* — how to build, tune, and maintain them. This includes document retrieval (classic RAG) but also session state, plan state, task state, and agent memory objects.

- 5B.1 🔴 Memory Taxonomy
  *Not all memory is the same. Different memory types serve different purposes.*
  - Working memory (current context window — volatile, per-session)
  - Episodic memory (conversation history — what happened, when)
  - Semantic memory (knowledge base — facts, documents, domain knowledge)
  - Procedural memory (how-to knowledge — workflows, tool usage patterns)
  - **System state memory** (plan state, task state, agent assumptions, open loops — the operational context that makes a system coherent across sessions)
  - Which memory type solves which problem
  - The architecture decision: bigger context vs. external memory vs. both

- 5B.2 🔴 Retrieval Systems (RAG, Memory Retrieval, Re-ranking)
  *Using external retrieval to extend effective knowledge beyond the context window.*
  - The retrieval pipeline: query → retrieve → rank → inject → generate
  - Chunking strategies (fixed-size, semantic, document-structure-aware)
  - Retrieval quality as the bottleneck (garbage in, hallucination out)
  - Hybrid search (vector similarity + keyword/BM25)
  - Re-ranking and relevance filtering
  - **Beyond document RAG:** Retrieving session state, conversation history, tool traces, plan fragments — operational artifacts, not just knowledge documents
  - RAG failure modes: retrieval miss, context poisoning, chunk boundary artifacts
  - When retrieval helps vs. when it hurts (small knowledge base, ambiguous queries, multi-hop reasoning)

- 5B.3 🟡 Embedding Strategies
  *Turning text into vectors — the foundation of semantic retrieval.*
  - What embeddings are and why they matter for memory (brief — Section 1.4 covers the concept)
  - Embedding model selection (size vs. quality vs. domain fit)
  - Dimensionality and its impact on retrieval quality and storage
  - Local embedding models on the Spark (running embeddings alongside inference)
  - VRAM budget: embedding model + inference model must coexist
  - Embedding drift: what happens when you change embedding models

- 5B.4 🔴 Write Policy, Read Policy, Provenance & Salience
  *What gets stored in memory, how, and how to know where it came from.*
  - Explicit writes (user says "remember this") vs. implicit extraction (system infers facts)
  - Provenance tagging: source, timestamp, confidence, derivation chain
  - **Salience scoring:** Not everything is worth storing — how to decide what matters
  - **Write triggers:** What events cause a memory write? End of turn? End of task? Explicit request? State change?
  - Deduplication and conflict resolution (two memories contradict — which wins?)
  - Memory validation: how to prevent hallucinated facts from entering the store

- 5B.5 🟡 Drift, Staleness & Versioning
  *Memory that was correct yesterday may be wrong today.*
  - Temporal validity: when do stored facts expire?
  - Versioning strategies: append-only vs. overwrite vs. tombstone
  - Staleness detection: how to know when retrieved memory is outdated
  - The cost of stale memory: confidently wrong answers grounded in outdated facts

- 5B.6 🟡 Storage Backends
  *Where external memory physically lives.*
  - Vector databases (Qdrant, ChromaDB, Milvus, Weaviate — landscape overview, not product review)
  - SQLite + vector extensions (simple, local, sufficient for many use cases)
  - File-based stores (Markdown, JSON — when a database is overkill)
  - Hybrid backends (vector + full-text + structured metadata)
  - Storage on the Spark: SSD capacity, latency, co-location with inference

- 5B.7 ⚪ Privacy & PII Boundary
  *What must not enter memory — and how to enforce it.*
  - PII detection before write (pattern-based, model-based)
  - Memory access control (who/what can read which memories)
  - Right to forget: deleting specific memories cleanly
  - Regulatory considerations (GDPR, data residency for local systems)

> 🔭 **Future Horizon:** Stateful architectures (RWKV, Mamba) promise native long-term memory without external retrieval. Hybrid cache architectures (attention sinks, H₂O) selectively retain important KV entries. Infinite context via streaming attention is an active research area. None production-ready for local deployment. Re-check every refresh cycle.

---

#### 6. Orchestration & Agentic Patterns – "The Conductor"
*How to coordinate models, tools, and workflows into a working system.*

> **Scope boundary — the hard line:**
> - **Section 5** = What is *remembered, stored, compressed, and retrieved*.
> - **Section 6** = What is *planned, decided, called, and executed*.
>
> Where they touch: Plan state and task state are *stored* by Section 5 mechanisms, but *created and consumed* by Section 6 workflows. Context handoff between models requires memory strategies (5) to compensate for the KV-cache break (6.3).
>
> **Additional scope boundaries:**
> - Section 4.3 covers tool-calling *failure modes* (what breaks).
> - Section 3C.1.3 covers agent *specialization* (what makes a model agent-capable).
> - This section covers *system design* — how to wire models, tools, and memory into reliable workflows.

- 6.1 🔴 Workflow Types
  *The fundamental patterns for multi-step LLM work.*
  - Sequential chains (A → B → C)
  - Branching / conditional workflows (if X then A, else B)
  - Iterative refinement loops (generate → evaluate → revise)
  - Autonomous agent loops (plan → act → observe → repeat)
  - When to use which pattern — complexity vs. reliability tradeoff
  - The step-count cliff: reliability degrades super-linearly with chain length (→ 4.3)

- 6.2 🔴 Tool Routing & Function Calling
  *How the model decides which tool to call, and how to make that decision reliable.*
  - Tool description design (what the model sees to make routing decisions)
  - Single-tool vs. multi-tool selection
  - Routing accuracy as a function of tool count and description quality
  - Error handling: what happens when the model calls the wrong tool?
  - Function calling protocol mechanics (→ Section 8.2 for API-level detail)

- 6.3 🟡 Multi-Model Routing
  *Using different models for different subtasks within one system.*
  - Router patterns: classifier-based, LLM-based, rule-based
  - Latency implications of model switching
  - **The Multi-Model Prefill Tax:** KV caches are model-specific and do not transfer between models. When the active model changes, all prior context must be re-sent and re-computed (full prefill). This is not a bug — it is a fundamental architectural constraint. Design routing decisions with this cost in mind.
  - Context handoff between models: what context transfers (text), what is lost (KV state), and how memory systems (→ 5) compensate
  - Gepetto's architecture: 3 runtimes, 4 agentic models — routing decisions in practice

- 6.4 🟡 Task Decomposition
  *Breaking complex tasks into subtasks the model can handle reliably.*
  - Manual decomposition (operator designs the steps)
  - LLM-driven decomposition (model plans its own steps)
  - Granularity tradeoff: too coarse = model fails, too fine = overhead and coherence loss
  - Decomposition as the primary lever for improving agent reliability

- 6.5 🟡 Agent Loop Failure Modes & Hard Stops
  *What goes wrong in autonomous agent workflows — and how to design against it.*
  - Infinite loops (model repeats the same action)
  - Goal drift (model loses track of the original objective)
  - Error cascading (early mistake propagates through all subsequent steps)
  - Confidence without competence (model proceeds confidently with wrong tool results)
  - **Technical circuit breakers:** max iterations, timeout limits, output validation gates, rollback triggers, human-in-the-loop checkpoints
  - *(Organizational governance — who authorizes agents, audit requirements → Section 9.4)*

- 6.6 🟡 Orchestration Observability
  *Seeing what the system is doing — and why.*
  - Trace logging: what was called, with what input, producing what output
  - Step-level latency and token tracking
  - Decision audit trail (why did the model choose tool A over tool B?)
  - Debugging multi-step failures

- 6.7 ⚪ Frameworks & Libraries
  *Tools for building orchestration — landscape overview, not product review.*
  - LangChain, LlamaIndex, Semantic Kernel, AutoGen, CrewAI — positioning and tradeoffs
  - Build-vs-buy: when a framework helps vs. when it adds unnecessary abstraction
  - The Gepetto approach: what was built custom and why

---

#### 7. Runtime & Engine Operations – "The Machinery"
*How inference engines work, how to configure them, and how to keep them running.*

> **Scope boundary:** Section 3A.2 covers KV-cache *mechanics* (formulas, capacity planning). Section 4.4 covers consistency as *observable behavior*. This section covers engine-specific *implementation* and *configuration* — the operational knowledge needed to run inference reliably.

**7A: Engine Layer – "Which Engine, How It Works"**

- 7A.1 🔴 Inference Engines Overview
  *The major engines, their architectures, and their tradeoffs.*
  - vLLM, TRT-LLM, llama.cpp, SGLang — positioning
  - Dense vs. MoE engine performance characteristics (→ benchmark data from Section 2)
  - Container start times, cold start behavior
  - Engine selection decision logic

- 7A.2 🔴 Engine-Format Compatibility
  *Which engine loads which model format — and what breaks when they don't match.*
  - Format-engine matrix (SafeTensors, GGUF, AWQ, EXL2, native FP8/NVFP4)
  - Conversion paths and their quality impact

- 7A.3 🟡 Engine Memory Management
  *How engines allocate and manage GPU memory — engine-specific, not conceptual.*
  - vLLM block manager and PagedAttention implementation
  - TRT-LLM memory pools, `free_gpu_memory_fraction` behavior
  - Memory fragmentation in practice
  - Engine-specific KV-cache quantization support

- 7A.4 🟡 Batching, Scheduling & Concurrency
  - Continuous batching vs. static batching
  - Scheduling and request queuing
  - Concurrency impact on per-user throughput (→ bandwidth constraints from Section 2.2)

- 7A.5 🟡 Kernel Optimizations & Constrained Decoding Execution
  - Flash Attention variants and availability
  - Speculative decoding implementation status
  - Sm120-specific kernel issues (TRT-LLM Cutlass bugs)
  - **Grammar-constrained generation at the engine level:** How engines like SGLang, Outlines, and vLLM enforce JSON/grammar constraints at the logit level. *(→ Section 8.2 for the API flags and logical mechanisms; this subsection covers the low-level execution)*

**7B: Launch & Configuration – "The Dials"**

- 7B.1 🔴 Memory Allocation & Context Length Config
  *The settings that determine whether the model starts, stays stable, and performs.*
  - `max_seq_len` / `max_model_len` — the most consequential single parameter
  - GPU memory allocation fractions
  - The `max_seq_len` trap (TRT-LLM KV over-allocation — → Research Backlog)

- 7B.2 🔴 Sampling Parameters
  *Temperature, top_p, top_k, repetition penalty — what they do and when to change them.*
  - Parameter mechanics (brief — the math)
  - Parameter presets by use case (structured output, creative, conversational)
  - Interaction effects (temperature × top_p)

- 7B.3 🔴 System Prompt Design & Prompt Templates
  *The operator's primary tool for shaping model behavior — and its limits.*
  - System prompt as behavioral contract
  - Chat templates and their engine-specific requirements
  - Prompt engineering patterns (instruction framing, few-shot, chain-of-thought)
  - The IF ceiling: prompt engineering helps but cannot fix native capability gaps (→ 4.2)

- 7B.4 🟡 Parallelism Strategy
  - Tensor parallelism configuration
  - Multi-Spark pipeline parallelism (→ Section 2.5)

- 7B.5 🟡 Prompt Caching Configuration
  *How to enable and tune prefix caching per engine.* *(→ 5A.1 for the strategic impact on context budgets)*
  - vLLM Automatic Prefix Caching (APC)
  - TRT-LLM `enableBlockReuse`
  - Prefix caching effectiveness: when it saves memory vs. when overhead outweighs benefit
  - System prompt deduplication across concurrent users

- 7B.6 ⚪ Container & Environment
  - Docker configuration, timeout settings, health checks
  - Environment variables and mount paths

---

#### 8. API & Interface – "The Control Surface"
*The protocol layer between the application and the inference engine.*

> **Scope boundary:** Failure modes for structured output and tool calling → Section 4.3. Constrained decoding engine execution → Section 7A.5. This section covers *API-level protocol and enforcement mechanisms*.

- 8.1 🔴 API Standards
  - OpenAI-compatible API surface
  - Engine-specific extensions and deviations
  - Reasoning model streaming differences (vLLM vs. TRT-LLM — → Research Backlog)

- 8.2 🔴 Structured Output Enforcement
  *API-level mechanisms for requesting and enforcing valid output format.*
  - JSON mode, grammar constraints, guided generation — API flags and parameters
  - The syntax-semantics tradeoff in practice (→ 4.3 for the conceptual framework)
  - *(Low-level engine execution of grammar constraints → 7A.5)*

- 8.3 🟡 Streaming & Abort Mechanics
  - Server-Sent Events (SSE) protocol
  - Abort/cancel behavior per engine
  - Streaming and TTFT measurement subtleties

- 8.4 🟡 Multi-Model API Routing
  - Load balancer patterns for multiple engine instances
  - Model-aware routing (send request to the right runtime)
  - Gepetto's 3-runtime architecture as case study

- 8.5 ⚪ Token Counting & Cost Awareness
  - Prompt token counting (client-side vs. API response)
  - Cost modeling for local inference (VRAM-hours, energy, opportunity cost)

---

#### 9. Governance & Operational Safety – "The Guardrails"
*Cross-cutting concerns that touch every layer above.*

> **Scope note:** Governance expands as the system gains agency. Sections 9.1–9.3 apply to any inference setup. Sections 9.4–9.5 become critical once orchestration (Section 6) and memory (Section 5) are active.
>
> **Scope boundary with Section 6:** Technical hard stops (max iterations, circuit breakers, rollback) live in 6.5 — they are design decisions. Organizational governance (who authorizes agents, what logs are required, audit policies) lives here — these are policy decisions.

- 9.1 🔴 Observability, Logging & Tracing
  - Request-level logging (prompt, response, latency, tokens)
  - Orchestration-level tracing (which model, which tool, which step failed)
  - What to log vs. what creates liability

- 9.2 🟡 Error Handling & Fallback Strategies
  - Engine crash recovery
  - Model fallback chains (primary fails → secondary model)
  - Graceful degradation vs. hard failure

- 9.3 🟡 Multi-User / Multi-Request Scheduling
  - Request queuing and prioritization
  - Fair scheduling under resource contention
  - Concurrency limits as a governance decision

- 9.4 🟡 Agent Governance
  *Organizational controls for systems that act autonomously.*
  - Tool execution permissions (what the agent may do without human approval)
  - Autonomy boundaries and escalation rules
  - Idempotency requirements for tool actions
  - Audit trail: why did the agent act, what did it use, what did it change?

- 9.5 🟡 Memory Governance
  *Policy controls for systems that remember.*
  - Memory write policy (what is stored, who authorized it)
  - Provenance and invalidation rules
  - Drift control (→ 5B.5 for mechanics, this section for policy)

- 9.6 ⚪ Content Filtering & Safety Layers
  - Input/output filtering approaches
  - Interaction with model-level safety (→ 3B.3)

- 9.7 ⚪ PII Redaction & Data Privacy
  - PII detection and masking in prompts and responses
  - Data residency for sovereign local systems

- 9.8 ⚪ Model Lifecycle Management
  - Model update and rollback procedures
  - A/B testing between model versions
  - Deprecation and migration

---

### Part II: Evaluation Framework
*How to measure what matters — practically, locally, honestly.*

- II.1 🔴 Practical Evaluation Methods
  *Tests you actually run on your Spark, not benchmark databases.*
- II.2 🔴 Task-Specific Evaluation Criteria
  *Mapped to the four capability dimensions from Section 4 AND the system dimensions from Sections 5–6.*
  - Capability evaluation (task performance, IF, structured output, consistency — from Section 4)
  - **Continuity evaluation** (retrieval hit quality, compression loss, state preservation after restart, bootstrap recovery quality — from Section 5)
  - **Agent evaluation** (tool-loop stability, step-count degradation, context handoff quality, multi-model routing accuracy — from Section 6)
- II.3 🔴 Speed & Efficiency Metrics
  *TTFT, decode throughput, token economics — what to measure and how.*
- II.4 🟡 Key Benchmarks – What They Measure and Where They Lie
  *Benchmark literacy: why leaderboard scores don't predict your experience.*
- II.5 ⚪ Benchmark Deep Dive

> **Scope note:** Part II must measure what Sections 5 and 6 build. If Section 5 architects memory and Section 6 architects orchestration, Part II must include evaluation methods for retrieval quality, compression loss, continuity under truncation, bootstrap recovery, and agent loop stability — not just the four capability dimensions from Section 4.

### Part III: Decision Matrix
*How to choose — systematically, not by vibes.*

- III.1 🔴 Use Case Definition Template
- III.2 🔴 Elimination Criteria
- III.3 🔴 Scoring Dimensions & Weights
- III.4 🟡 Weighted Comparison Template
- III.5 🟡 Decision Documentation

### Part IV: Model Assessments
*Measured results for specific models on the Spark.*

- IV.1 🔴 Assessment Template
- IV.2 🔴 Individual Model Profiles
- IV.3 🟡 Head-to-Head Comparisons
- IV.4 🟡 Final Recommendations & Deployment Notes

### Part V: Operational Field Manual
*Distillation of Parts I–IV into daily-use reference. Written LAST.*

- V.1 🔴 Quick Decision Tree: "Which Model for Which Task?"
- V.2 🔴 Configuration Cheat Sheet: "Optimal Defaults by Use Case"
- V.3 🔴 Troubleshooting Guide: "It's Slow / Wrong / Crashing – Now What?"
- V.4 🟡 Model Swap Guide
- V.5 🟡 Hardware Upgrade Decision Guide

> **Scope note:** Part V is also the natural home for a condensed **Operator Discipline** lens — the essential human-side principles (prompt hygiene, evaluation discipline, task decomposition habits) that didn't justify a standalone section but remain cross-cutting success factors. Not a resurrected "Human Factor" — a distilled operational mindset chapter.

---

### Appendix A: Model Ecosystem – "Where Do I Get It?"
*Reference material — model families, formats, sources. Consult when needed, don't study cover to cover.*

- A.1 🟡 Major Model Families & Lineage
- A.2 🟡 Fine-Tune Lineage & Community Variants
- A.3 🟡 Licensing & Usage Rights
- A.4 🟡 Format Availability & Sources
  *Where to download, which repos are reliable. Quantization format mechanics → 3D.2.1.*
- A.5 ⚪ Update Cycles & Model Freshness

---

## Meta-Logic: The Hierarchy of Constraints

```
Hardware        → Boundary          (what CAN run)
Architecture    → Controllability   (how PREDICTABLE it is)
Training        → Cooperation       (how OBEDIENT it is)
Specialization  → Task Fit          (how RELEVANT it is)
Numerics        → Signal Integrity  (how FAITHFUL it is)
Context/Memory  → Continuity        (what it REMEMBERS)
Orchestration   → Agency            (what it CAN PLAN & EXECUTE)
Runtime         → Efficiency        (how FAST it runs)
Config          → Behavior          (how it RESPONDS)
API             → Capability        (what it CAN DO)
```

> *Governance is not a layer – it's a cross-cut that touches every level above.*
