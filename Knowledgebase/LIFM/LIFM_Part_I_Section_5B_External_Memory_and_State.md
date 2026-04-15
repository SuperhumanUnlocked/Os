# Part I – Section 5B: External Memory & State Persistence
## "Beyond the Context Window"

> **Guiding Principle:** *If I change X in my memory architecture, what happens to Y in my system's retrieval quality, coherence, or operational safety?*
> **Reference Platform:** NVIDIA DGX Spark (GB10 Grace Blackwell Superchip)
> **Depends on:** Section 5A (Context Budget & Lifecycle), Section 3A.2 (KV Cache Mechanics)
> **Feeds into:** Section 6 (Orchestration), Section 9 (Governance)

```
Last verified: 2026-04-14
Verification scope: Memory taxonomy (Graph-based Agent Memory survey, CoALA, Soar/ACT-R), MemGPT/Letta, Generative Agents, Synapse (spreading activation), retrieval systems (chunking studies, Self-RAG, CRAG, GraphRAG/LazyGraphRAG), embedding models (e5-Mistral, gte-Qwen2, Matryoshka, Late Chunking), write/read policies (ESAA, MIF), drift/staleness, storage backends (Qdrant, LanceDB, sqlite-vec), PII (RECAP, MEXTRA, ab-ai/pii_model)
Version: v0.2
```

---

## Why This Section Exists

Section 5A explained how to manage what happens *inside* the context window — budget allocation, compression, eviction, session resurrection.

This section covers what lives *outside*: the persistent memory systems that give an agent knowledge, experience, and operational continuity beyond a single conversation.

> A context window is an execution buffer, not a memory system.

The difference matters. Context is ephemeral — it dies when the session ends or the engine restarts. Memory persists. An agent without external memory starts every conversation from scratch. An agent with bad external memory confidently injects stale facts, irrelevant documents, or hallucinated history into its context — which is worse.

Two design principles run through every subsection below:

**Separate by type.** Knowledge, experience, and operational state have different storage needs, retrieval patterns, and lifecycles. Mixing them in one store tends to produce retrieval pollution unless strong type-aware filtering exists.

**Small specialists alongside the main model.** Embedding models, re-rankers, PII detectors, memory controllers — these are 0.1–7B models that run on CPU or a small memory partition while the main LLM owns the GPU. This pattern appears throughout 5B because it is the practical architecture for single-node systems with a shared 128 GB / 273 GB/s budget.

> **Scope boundary:**
> - **5A** = What happens *inside* the context window. The lifecycle.
> - **5B** = What lives *outside*. Storage, retrieval, policies, aging.
> - **3C.2.1** = RAG as a *model specialization*. What makes a model good at retrieval.
> - **6** = *Orchestration*. How memory is consumed by agent workflows.
> - **9** = *Governance*. Who authorizes memory writes, what gets logged.

---

## The Design Progression

External memory follows a layered architecture. Each layer depends on the one below it. Policies (layer 4) are the most consequential design decisions — they determine whether the system helps or harms. Embeddings and storage (layers 3, 6) are infrastructure that policies operate on.

```
1. Taxonomy   →  Not all memory is the same. Separate by type.
2. Retrieval  →  The pipeline that finds the right memory. The bottleneck.
3. Embeddings →  The vectors that power semantic search. Infrastructure.
4. Policies   →  What gets written. What gets read. Where it came from. Architecture.
5. Aging      →  Memory decays. Detect it. Manage it.
6. Storage    →  Where it physically lives. Infrastructure.
7. PII        →  What must never enter memory. Hard boundary.
```

---

## 5B.1 🔴 Memory Taxonomy

### Not All Memory Is the Same

The most common mistake in memory system design is putting everything into one vector store — documents, conversation logs, task state, user preferences — and querying it with cosine similarity. This produces retrieval results that mix irrelevant knowledge with critical operational state, confusing the model and polluting the context.

Modern agent memory architectures separate memory into distinct types, each with different storage, retrieval, and lifecycle requirements:

| Memory Type | What It Stores | Example | Retrieval Pattern |
|-------------|---------------|---------|-------------------|
| **Working** | Active context window | Current prompt, KV cache | Direct (in context) |
| **Episodic** | Event logs, past interactions | "Agent deployed cluster X on Tuesday; it failed" | Temporal + similarity |
| **Semantic** | Abstracted facts, preferences | "User prefers YAML over JSON" / domain knowledge | Similarity + authority |
| **Procedural** | Rules, policies, tool patterns | "Always validate SQL before execution" | Rule-based + task match |
| **System state** | Task graphs, tool traces, assumptions | Current plan step, pending actions, config | Structured query (SQL/graph) |

*(From source: arXiv 2602.05665, "Graph-based Agent Memory", 2026; CoALA, "Cognitive Architectures for Language Agents".)*

The session state components described in 5A.5 (plan, task, assumptions, tool traces) map onto this taxonomy as system state memory — the operational substrate that makes agent workflows coherent across sessions.

This separation is highly operational. Each type needs different storage (graph for state, vector for knowledge, event log for episodes), different retrieval (similarity for knowledge, structured query for state, temporal for episodes), and different lifecycle (state changes fast, knowledge changes slowly, procedures rarely change).

### State Representation — An Architecture Decision

State memory (task graphs, tool traces, assumptions, preferences) needs a deliberate representation format. This is not an implementation detail — it determines how well state survives compression, model switches, retrieval, and audit.

| Format | Strengths | Weaknesses | Best For |
|--------|-----------|------------|----------|
| **JSON/YAML state object** | Parseable, validatable, compact, model-agnostic | Requires schema design and extraction pipeline | Task state, config, permissions |
| **Event log** (append-only) | Complete, auditable, supports replay and rollback | Verbose; requires projection to derive current state | Tool traces, decision audit |
| **Task graph** | Supports dependency reasoning, cross-model portable | Requires graph infrastructure | Multi-step plans, project state |
| **Typed memory record** | Combines structured payload with metadata (provenance, TTL, scope) | Requires schema discipline | Canonical memory objects (→ 5B.4) |
| **Prose summary** | Human-readable, easy to generate | Lossy, subject to drift, model-dependent interpretation | Short-term context reduction only |

As established in 5A.3 and 5A.5, structured representations survive compression and model switches better than prose. For systems with multi-model routing, external memory must be model-agnostic — the canonical state format must mean the same thing regardless of which model reads it.

### Cognitive Architecture Inspiration

The memory models above draw on decades of cognitive architecture research. Two ideas transfer directly to LLM agent design:

**Activation-based retrieval** (from ACT-R, Soar): Instead of pure cosine similarity, score memories by a combination of recency, frequency, and task relevance. A fact mentioned three times this week and relevant to the current task ranks higher than a semantically similar but stale document from last month. More expensive than simple ANN search but produces better retrieval for operational contexts. *(From source: Anderson, "ACT-R"; Laird, "Soar".)*

**Memory consolidation** (from Generative Agents, Graph-based Agent Memory): Episodic memories (raw event logs) should periodically consolidate into semantic memories (abstracted rules and facts). The Generative Agents architecture (Stanford "Smallville") demonstrated that agents with reflection/consolidation are measurably more coherent — ablation studies show significant degradation when consolidation is disabled. *(From source: Park et al., "Generative Agents", UIST 2023.)*

**Strategic forgetting:** Retaining everything causes interference and semantic decay. Modern memory managers implement deliberate forgetting — memories transition through active → fading → dormant → tombstone states based on activation decay (recency × frequency). This is a deliberate architectural mechanism to prevent context degradation from outdated information. *(From source: arXiv 2602.05665.)*

### MemGPT / Letta — OS-Inspired Memory Paging

MemGPT (2023, now evolved into the Letta framework) introduced the most influential metaphor in agent memory: treat the context window like RAM and external memory like disk. The model pages memory in and out via explicit memory tools — read, write, search — creating a clean boundary between working context (5A) and persistent storage (5B).

On the Deep Memory Retrieval benchmark, MemGPT achieved 93.4% accuracy vs. 35.3% for pure summarization. *(From source: Packer et al., arXiv 2310.08560, 2023.)*

Letta implements this as a production framework: agents with typed memory blocks, persistent stores, and paging logic. It runs as a host service; the Spark GPU remains dedicated to inference. *(From source: letta.com.)*

### Synapse — Spreading Activation on Memory Graphs

Synapse (January 2026) models memory as a dynamic graph unifying episodic and semantic nodes. Instead of static vector retrieval, it uses spreading activation — energy propagates from recently accessed nodes through the graph, applying lateral inhibition and temporal decay, mimicking human associative recall.

On the LoCoMo benchmark (multi-session, long-horizon memory), Synapse reports F1 = 40.5 (+7.2 over best baseline), hallucination rejection F1 = 96.6, and 95% token reduction vs. full-context methods. *(From source: arXiv 2601.02744, 2026. ⚠️ Strong single-paper result on a specialized benchmark; no independent replication yet. LoCoMo tests long-term dialog memory specifically — results don't automatically generalize to all RAG/chat workloads.)*

**Spark practicality:** The graph runs in CPU RAM, not GPU VRAM. Activation propagation is O(K) over local neighborhoods, not full-graph traversal. Conceptually deployable, but no off-the-shelf framework exists — requires custom implementation.

### Shared Memory Across Agents

In multi-agent systems, agents can share memory via a centralized structured state store — the **blackboard pattern**. All agents read from and write to the blackboard; coordination emerges from shared state rather than message-passing. This provides higher fidelity than passing compressed context between agents, especially for complex exploratory tasks. *(→ Section 6 for multi-agent orchestration mechanics.)*

### ⚠️ Common Traps

> **Trap 1: "I'll put everything in one vector store."**
> Knowledge, episodes, and task state have different storage needs, retrieval patterns, and lifecycles. Mixing them produces retrieval pollution — the model gets a task graph node when it needs a knowledge fact, or vice versa. Type-aware filtering mitigates this, but separate stores per type is the cleaner architecture.
>
> **Trap 2: "More memory is always better."**
> Without consolidation and forgetting, memory stores grow monotonically while quality degrades. Good architectures maintain quality at sublinear memory volume growth.
>
> **Trap 3: "RAG replaces memory."**
> RAG retrieves documents. Memory retrieves experience, state, preferences, and procedures. They serve different purposes and need different systems.

**Evaluation hooks:** Compare task coherence at "everything in one store" vs. separated stores with type-aware retrieval. Measure memory store size vs. task performance over time — good architectures show stable quality at growing volume.

---

## 5B.2 🔴 Retrieval Systems (RAG, Memory Retrieval, Re-ranking)

### Why Retrieval Quality Matters

External memory is only as good as its retrieval. If the system retrieves the wrong document, the model's chain-of-thought is built on a false premise — everything downstream is contaminated. The failure is rarely obvious: the model generates a confident, well-structured answer grounded in the wrong source.

### Four Retrieval Problems, Not One

Retrieval in an agent system is not a single problem. Different memory types require fundamentally different retrieval strategies:

| Retrieval Type | What's Retrieved | Strategy |
|---------------|-----------------|----------|
| **Document retrieval** | Knowledge base chunks, reference material | Vector similarity + BM25 + re-ranking |
| **Memory retrieval** | Past interactions, episodic logs, preferences | Temporal filtering + similarity + activation scoring |
| **State retrieval** | Task graphs, config, pending actions | Structured query (SQL, graph traversal) — not embedding-based |
| **Trace retrieval** | Tool call history, decision audit trail | Event log query by time range, task ID, tool name |

Systems that treat all four as "embed and search" will fail at state and trace retrieval, where structure and exactness matter more than semantic similarity.

### Chunking in Practice

The first design decision in any document retrieval pipeline is how to split documents into searchable units.

**Fixed-size chunks with overlap** are the default and often the best choice. A systematic study ("Is Semantic Chunking Worth the Computational Cost?", arXiv 2410.13070) found that semantic chunking provides only inconsistent or marginal gains over fixed-size at significant compute overhead.

**When to deviate:** Highly heterogeneous documents (mixed code, prose, tables) benefit from structure-aware chunking. High-value static corpora may justify Late Chunking (→ 5B.3). Operational artifacts (tool traces, task state) should not be chunked at all — they are structured objects, retrieved via structured queries.

### Retrieval Failure Modes

| Failure Mode | What Happens | How to Detect |
|---|---|---|
| **Retrieval miss** | Relevant content not found | Low recall on known-answer queries |
| **Retrieval pollution** | Irrelevant but high-ranking content injected | Measure irrelevant token ratio in assembled prompts |
| **Boundary artifacts** | Answer split across chunk boundaries | Multi-sentence queries that fail despite content existing |
| **Multi-hop failure** | Each chunk correct individually, but combination needed | Multi-hop QA benchmarks (HotpotQA, MuSiQue) |
| **Temporal mismatch** | Correct fact from wrong time period retrieved | Version-aware queries return outdated results |

### Hybrid Search and Re-ranking

Vector similarity alone misses exact-match terms (names, IDs, error codes). BM25 alone misses semantic paraphrases. Combine both.

**Established stack:** Vector search (semantic) + BM25 (keyword) → cross-encoder re-ranker → top-K injection into context.

Cross-encoder re-rankers (monoT5, BGE-reranker, gte-based) improve precision significantly but require an additional forward pass over top-K candidates. On Spark, a 1.5–7B re-ranker runs alongside the main model if offloaded to CPU or a small memory partition. *(From source: BentoML embedding guide; Qdrant discussions.)*

### Retrieval Abstention — When Not to Retrieve

Good retrieval systems decide not only *what* to retrieve but *whether* to retrieve at all. Retrieval that injects irrelevant documents builds the model's reasoning on a false foundation — the same budget-pressure dynamic as in 5A.2, but triggered by retrieval rather than history overflow.

**Self-RAG** trains the model with reflection tokens — it evaluates its own confidence, decides if retrieval is needed, and criticizes retrieved evidence before using it. Achieves better factuality than static RAG on QA, verification, and long-form tasks. *(From source: Asai et al., NeurIPS 2023.)*

**CRAG (Corrective RAG)** adds a retrieval evaluator: an LLM assesses retrieved documents as relevant/irrelevant, discards bad results, and optionally triggers secondary retrieval from alternative sources. *(From source: Yan et al., 2024.)*

**Spark practicality:** Self-RAG/CRAG can use a 7B evaluator model alongside a larger generation model. On a 128 GB node, the evaluator runs during retrieval latency windows.

### GraphRAG — Power and Cost

Graph-based RAG creates explicit entity-relationship structures, enabling multi-hop reasoning that flat vector search cannot achieve. The architectural distinction: **Vector RAG excels at specific entity queries** ("What did X say to Y?"). **GraphRAG excels at global sensemaking queries** ("What are the main themes across this dataset?"). This determines which approach fits which retrieval problem.

The cost problem is real. **Full GraphRAG** (Microsoft) requires LLM calls to extract entities and relationships from every document. Community reports: indexing 1M words costs 0.17–8 USD equivalent in LLM compute. For local deployment, this translates to hours or days of GPU time. *(From source: Microsoft GraphRAG discussions; Jarango, 2025.)*

**LazyGraphRAG** (Microsoft Research, June 2025) solves this by eliminating the expensive offline indexing phase. It uses the same vector indices as standard RAG — indexing cost drops to ~0.1% of full GraphRAG — and builds graph structures on-the-fly during queries. In Microsoft's benchmarks, it outperformed all compared methods across 96/96 test scenarios, at 4% of GraphRAG's query cost. *(From source: Microsoft Research blog, June 2025. ⚠️ Results from Microsoft's own benchmark set — not independently replicated. No stable SDK; currently a reference design.)*

**LightRAG** offers a middle ground: dual-level retrieval (vector + lightweight KG) with efficient graph construction.

**Spark guidance:** For corpora under ~100K pages, local LazyGraphRAG/LightRAG is realistic but requires building the pipeline. For larger or frequently updated corpora, hybrid RAG (vector + BM25 + re-ranking) without full graph construction is more practical.

### Unconventional Retrieval Methods

**HyDE (Hypothetical Document Embedding):** The model generates a hypothetical answer document, which is then embedded and used for retrieval. Helps when the user's query is sparse or poorly formed, but adds an LLM call per query. *(From source: Gao et al., arXiv 2212.10496, 2022.)*

**Query decomposition:** Breaking complex queries into sub-questions — parallel (independent) or sequential (each answer feeds the next). Essential for multi-hop retrieval where a single query can't capture the full information need. *(From source: Agentic RAG survey, 2025.)*

**Diversity-aware retrieval (MMR):** When retrieving for planning or exploration tasks, reduce redundancy in retrieved sets by balancing relevance against diversity. Prevents the top-K from being five paraphrases of the same fact.

### ⚠️ Common Traps

> **Trap 1: "RAG always helps."**
> Retrieval can hurt. Always measure response quality with and without retrieval per query class. If retrieval degrades more queries than it helps, the pipeline needs repair, not more documents.
>
> **Trap 2: "Better embeddings fix bad chunking."**
> If the answer is split across chunk boundaries, no embedding model will find it. Fix chunking first.
>
> **Trap 3: "GraphRAG is the obvious upgrade from vector RAG."**
> Full GraphRAG's indexing tax makes it impractical for local deployment on frequently updated corpora. Evaluate LazyGraphRAG or hybrid approaches before committing.

**Evaluation hooks:** Retrieval precision@K, pollution rate (irrelevant tokens in final context), multi-hop QA accuracy. Most importantly: retrieval calibration — A/B comparison of response quality with vs. without retrieval per query class. Self-RAG-style critics can assess retroactively whether retrieval helped or harmed each response.

---

## 5B.3 🟡 Embedding Strategies

### The Foundation of Semantic Search

Embeddings convert text into vectors that enable similarity search. The embedding model's quality determines retrieval quality — but on a single-node system, the embedding model also competes with the main LLM for resources.

### Current Landscape (April 2026)

| Model | Size | Dimensions | Strengths | Spark Fit |
|-------|------|-----------|-----------|-----------|
| **gte-Qwen2-7B-instruct** | 7B | 3,584 | SOTA on MTEB (EN/CN), instruction-tuned, 32K context | Fits but competes for bandwidth |
| **e5-Mistral-7B-instruct** | 7.3B | 4,096 | Strong BEIR/MTEB, instruction-tuned, 4K context | Fits but competes for bandwidth |
| **gte-Qwen2-1.5B** | 1.5B | — | Near-7B quality at fraction of cost | ✅ Sweet spot for Spark |
| **e5-small / MiniLM** | 0.1–0.3B | 384–768 | Fast, sufficient for many use cases | ✅ Runs on CPU |

*(From sources: HuggingFace model cards; BentoML embedding guide; AiMultiple benchmark survey. 🗓 Snapshot 2026-Q1.)*

**Spark guidance:** A 7B encoder running concurrently with a 70B LLM fits in 128 GB but competes for the shared 273 GB/s bandwidth — the same contention problem described for semantic cache judges in 5A.1. Practical reports indicate 2–3× TPS degradation when running aggressive batch embeddings during decode. Mitigations: batch embeddings during idle phases (between user turns), dedicate a CPU partition for embedding inference, or use a smaller encoder (0.5–1.5B) that creates less bandwidth pressure. For maximum GPU bandwidth isolation, run lightweight embedding models (e5-small, MiniLM) via ONNXRuntime strictly on the Spark's 20-core ARM CPU — this reserves 100% of GPU bandwidth for the main LLM decode phase.

### Matryoshka Embeddings

Matryoshka Representation Learning trains nested representations — prefixes (e.g., first 64, 128, or 256 dimensions) are already usable embeddings. This enables a coarse-to-fine search pattern: fast ANN search at 64 dimensions, re-rank top candidates at full dimensionality.

For single-node systems with large vector stores, this reduces RAM/SSD pressure and accelerates ANN search without sacrificing retrieval quality at the top-K level. *(From source: Kusupati et al., NeurIPS 2022; SMEC, EMNLP 2025.)*

### Late Chunking (Jina)

Standard chunking splits a document first, then embeds each chunk independently — each chunk vector loses the document's global context. Late Chunking reverses this: embed the full document through a long-context encoder first, then split at the pooling layer. Each chunk vector retains global context.

**Trade-off:** Higher retrieval quality on long documents, but higher per-document compute cost. Best suited for cold indexing of static, high-value corpora — not for high-frequency updates.

### Instruction-Tuned Embeddings

Models like e5-Mistral and gte-Qwen2 accept task-specific instructions prepended to queries (e.g., "Instruct: Retrieve relevant debugging steps\nQuery: CUDA out of memory error"). This yields 1–5 point retrieval gains over instruction-free queries. Use it. *(From source: HuggingFace model cards.)*

### Embedding Drift

When you change embedding models, old vectors become incompatible. Standard migration: full re-embedding or dual-index with fallback (serve from old index while re-indexing into new one). Matryoshka embeddings help with dimensionality changes within the same model family, but a model switch remains a hard migration boundary.

### ⚠️ Common Traps

> **Trap 1: "Bigger embedding model = better retrieval."**
> A 7B encoder may improve MTEB scores by 2 points while halving your decode throughput via bandwidth contention. Profile the end-to-end system, not just retrieval benchmarks.
>
> **Trap 2: "I'll embed everything at indexing time and never think about it again."**
> When you switch embedding models, every vector must be recomputed. Plan for migration from the start.

---

## 5B.4 🔴 Write Policy, Read Policy, Provenance & Salience

### The Asymmetry Principle

> The write policy should be stricter than the read policy.

Writing bad data into memory is expensive: it poisons retrieval for every future query until detected and removed. Reading is cheaper to fix — if retrieval returns something irrelevant, you can filter it before injection. Design your write gate to be conservative and your read gate to be selective.

### Write Policy — What Gets Stored

**Write triggers** — what events cause a memory write:
- End of task or subtask (completed work products, decisions)
- Explicit user signal ("remember this")
- Strong salience events (failures, corrections, constraint changes)
- State transitions (plan step changes, tool completion)

**What NOT to write:**
- Raw conversation transcripts (too verbose, too noisy)
- Transient reasoning traces (chain-of-thought scratchpad — useful during the turn, noise afterward)
- Unvalidated LLM-generated "facts" (hallucinations that enter the memory store become persistent hallucinations)

**Salience scoring:** Combine recency, frequency, importance (heuristic or LLM-rated), and novelty (cosine distance from existing memories). Not everything is worth storing.

**Memory validation:** Before writing, check new memories against existing knowledge for contradictions. Contradiction → flag for review, don't write silently. Self-RAG-style critics can serve as validation gates. *(From source: arXiv 2602.05665; Asai et al., NeurIPS 2023.)*

### Event Sourcing — A Better Write Pattern

Instead of having the LLM overwrite a mutable state file (which leads to data corruption on hallucination), treat memory writes like a distributed transaction log:

1. Agent emits a structured *intention* (not a direct state mutation).
2. A deterministic, non-LLM orchestrator validates the intention.
3. The validated event is appended to an append-only log.
4. A materialized view (current state) is projected from the log.

If the agent hallucinates, the error is contained as a single event — easily identified and rolled back without corrupting the entire memory store. *(From source: ESAA, arXiv 2602.23193, 2026. ⚠️ Fresh preprint; concept well-established in distributed systems, LLM-specific validation pending. → Section 6 for orchestration mechanics.)*

### The Canonical Memory Record

Every persistent memory object should carry a minimum set of metadata. Without this, conflict resolution is guesswork and provenance is unrecoverable.

```
Canonical Memory Record:
  id:           unique identifier
  type:         episodic | semantic | procedural | state
  payload:      the actual content (text, JSON, graph node)
  source:       what process/model/user created this
  event_time:   when the underlying event occurred
  write_time:   when this record was written to the store
  confidence:   how reliable is this (0–1)
  ttl:          time-to-live / validity window (optional)
  access_scope: which agents/roles may read this
  embedding_ref: pointer to associated vector(s)
```

This schema is model-agnostic — it means the same thing regardless of which model reads it, which store holds it, or which framework operates on it. The specific fields may vary by system, but the principle holds: every memory needs provenance, temporal context, and access control from the moment it's written.

### Read Policy — What Gets Injected

Not every stored memory should enter every prompt. The read policy determines what gets retrieved, what gets injected, and what stays latent.

As established in 5A.3, structured state survives compression and model switches better than prose. This principle governs the injection format below.

**Type-aware injection:**

| Query Type | Memory Source | Injection Format |
|------------|-------------|-----------------|
| Knowledge question | Semantic memory (docs, KG) | Prose quotes/summaries |
| Task/plan question | System state (task graph, config) | Structured JSON block |
| Conversation/preference | Episodic summaries, user profile | Short digest |
| Tool-use question | Procedural memory + recent traces | Rule + example |

**The read path is not just retrieval.** Between "memory found" and "memory injected into prompt" lies a pipeline:
1. **Retrieval** — find candidates (vector search, structured query, temporal filter)
2. **Deduplication** — remove near-identical results
3. **Contradiction check** — flag when retrieved memories conflict with each other or with current context
4. **Budget fit** — does this fit in the remaining context window? (→ 5A.1)
5. **Ranking** — order by task relevance, authority, freshness
6. **Format conversion** — convert to injection format (prose, JSON, reference pointer)
7. **Assembly** — merge into the final prompt alongside system prompt, history, and other claimants

Skipping steps 2–5 is how "retrieval pollution" happens — the system finds something and immediately injects it without evaluating whether it belongs.

**Pointer vs. direct injection:** For large state objects, inject only a reference ("Task ID 42 — see state store") plus tools that can fetch the full state on demand. This prevents token explosion from injecting entire task graphs. *(From source: ClawVM, EuroMLSys 2026.)*

### Provenance — Where It Came From

Every stored memory should carry metadata: source ID, timestamps (event time and write time), confidence score, and derivation chain. This is what the Canonical Memory Record above captures.

Provenance matters for conflict resolution: when two memories contradict, the system needs criteria — temporal precedence (newer), source authority (official doc > LLM summary), or confidence score. Without provenance, conflict resolution is guesswork.

**MIF (Memory Interchange Format)** is a community-drafted specification (v0.1.0) for standardized memory exchange between frameworks. It mandates dual representation (Markdown + JSON-LD) and integrates W3C PROV-compatible provenance tracking. *(⚠️ MIF is an emerging community draft, not a W3C standard and not yet adopted by major frameworks. The concept — standardized memory exchange with provenance — is sound. Treat as architectural reference, not production dependency. From source: mif-spec.dev.)*

### ⚠️ Common Traps

> **Trap 1: "I'll write everything and filter at read time."**
> Write pollution compounds. Every bad memory is a retrieval landmine for every future query. Gate at write time.
>
> **Trap 2: "The LLM can maintain its own state file."**
> LLMs hallucinate. Letting the model directly mutate persistent state guarantees corruption over time. Use event sourcing with a deterministic validator.
>
> **Trap 3: "Provenance is overhead I don't need yet."**
> When two memories contradict and you have no provenance, you have no resolution mechanism. Provenance is cheap to add at write time and expensive to reconstruct later.

**Evaluation hooks:** Stale-injection rate (percentage of injected memories outdated by current ground truth). Injection relevance (percentage of injected tokens the model actually uses). Conflict resolution correctness (synthetic tests with contradicting memories — does the system pick the right one?).

---

## 5B.5 🟡 Drift, Staleness & Versioning

### Memory Ages

A fact stored today may be wrong tomorrow. A preference recorded last month may have changed. Memory systems that don't manage temporal validity produce confidently wrong answers grounded in outdated information — and the model has no way to know the difference.

### Staleness Detection

**Passive decay:** Activation scores decline over time (recency × frequency, ACT-R style). Memories that haven't been accessed or reinforced become candidates for re-verification or retirement.

**Active checking:** Periodic background jobs compare stored facts against authoritative sources or newer documents. When drift is detected, old memories are downgraded, flagged, or replaced.

### Versioning Models

| Model | Mechanism | Trade-off |
|-------|-----------|-----------|
| **Append-only** | Every change creates a new record; retrieval selects latest valid version by timestamp | Complete audit trail; storage grows; requires version-aware retrieval |
| **Overwrite** | New value replaces old | Space-efficient; no audit trail; risky for governance (→ 9) |
| **Tombstone** | Soft deletes; old record marked inactive but retained | Prevents re-surfacing of deleted PII/errors on re-import; good for compliance |

For agent systems with governance requirements, append-only with version-aware retrieval is the safest default.

### Asynchronous Consolidation ("Sleep-Time Compute")

Consolidation — merging scattered episodic logs into clean semantic rules — should not happen during active reasoning. It's expensive and interferes with the model's primary task.

The pattern: an asynchronous background process monitors episodic memory during idle periods, consolidates interaction logs into generalized semantic facts, and makes them available for instant retrieval. The primary agent reads consolidated facts without paying the consolidation cost during active conversations. *(From source: Generative Agents, Park et al., 2023; Graph-based Agent Memory survey.)*

### The Cost of Stale Memory

Stale memories don't just waste tokens — they actively amplify hallucinations. The model treats retrieved information as authoritative. When that information is outdated, the model generates confident, well-structured answers based on false premises. *(From source: arXiv 2502.13172.)*

**Evaluation hooks:** Stale-rate (percentage of retrieval hits outdated by updated ground truth). Staleness impact (task accuracy with vs. without memory — if memory hurts more than it helps, the store needs maintenance).

---

## 5B.6 🟡 Storage Backends

### Landscape for Local Single-Node Deployment

Choose a backend that fits your operational complexity budget. The storage layer is less differentiating than the policies above it (5B.4) — but it is not irrelevant. Matching backend to memory type matters: event logs, graph state, and semantic retrieval have different storage needs, and pressing them into one backend creates unnecessary friction.

| Backend | Sweet Spot | Resource Footprint | Notes |
|---------|-----------|-------------------|-------|
| **Qdrant** | Dedicated vector workloads, high QPS | ~3 GB RAM for 1M 768-D vectors (quantized); Rust engine | Strong hybrid search, good single-node performance. *(From source: Qdrant docs.)* |
| **LanceDB** | Embedded, zero-ops local deployment | In-process, zero-copy columnar, minimal overhead | No separate server process. Good for edge/local AI. |
| **Chroma** | Small-to-medium local stores (<10M records) | Lightweight, single-node optimized | Multi-node still maturing. |
| **pgvector** (PostgreSQL) | Systems already using PostgreSQL | HNSW + IVFFlat; SQL filters alongside vectors | Good when you need vector + relational queries together. |
| **sqlite-vec** | Tiny stores, integrated apps | In-process SQLite extension, no dependencies | Sufficient for 100K–1M vectors. Ideal for agent state stores. |
| **File-based** (JSON/Parquet) | Very small knowledge bases, event logs | No ANN search built-in; needs FAISS/hnswlib on top | Good for tool traces and append-only logs. |

### Storage on the Spark

The 4 TB PCIe 5.0 NVMe is ideal for on-disk vector indices (DiskANN, IVF-PQ), event-sourcing logs, and KV cache offload (→ 5A.5). Database processes (Qdrant, Chroma) typically consume 1–4 GB RAM + CPU time — within the Spark's 128 GB budget, as long as you don't run everything at peak concurrently with the LLM.

---

## 5B.7 ⚪ Privacy & PII Boundary

### What Must Never Enter Memory

PII embedded into vector stores creates a problem that's nearly impossible to audit: personal information encoded into latent space, distributed across index structures, and surfaced unpredictably during retrieval. Prevention at write time is the only reliable defense.

### Pre-Write PII Detection

**Pattern-based (regex):** Catches structured PII — email addresses, IBANs, SSNs, credit card numbers. Fast, deterministic, zero GPU cost. Catches the obvious cases but misses contextual PII ("my son John, age 5").

**Model-based (NER):** Small transformer models trained for token-level PII recognition. The ab-ai/pii_model (~110M parameters, BERT-based) achieves ~96% F1 on PII entity recognition across a broad range of types. It runs on the Spark's ARM CPU with negligible impact on GPU state — the main LLM is undisturbed. *(From source: HuggingFace ab-ai/pii_model.)*

RECAP (2025) combines regex with LLM-based contextual NER for 13 languages, outperforming pure NER models by 82% and zero-shot LLMs by 17% in F1. *(From source: arXiv 2510.07551.)*

**Recommended pattern:** Regex layer for hard identifiers + small NER model for contextual PII, both running as a gating layer before any memory write. This adds milliseconds of latency per write and prevents PII from ever entering the vector store.

### Memory Extraction Attacks

Agent memory systems are vulnerable to targeted extraction. MEXTRA (Memory Extraction Attack) demonstrates that carefully crafted prompts can extract private information from agent memory in black-box settings — even when the live model would otherwise refuse PII disclosure. The attack exploits the memory system's retrieval pipeline, not the model itself. *(From source: arXiv 2502.13172, ACL 2025.)*

**Implication:** PII gating at write time is necessary but not sufficient. Access control on memory reads, input validation on retrieval queries, and output filtering add defense in depth. *(→ Section 9 for governance policies.)*

### Right to Forget

Vector stores support delete/upsert, but cleanly removing a specific person's data requires inverted indices from PII subjects to affected vectors, hard deletes with potential index rebuilds, and verification that deleted data doesn't resurface on re-import.

For local sovereign systems, data residency is simplified ("it's on my hardware"), but GDPR/DSGVO obligations (consent, disclosure, deletion) still apply. The memory layer must provide audit logs and a working delete path. *(→ Section 9 for governance policy.)*

---

> 🔭 **Future Horizon**
>
> **Stateful architectures (RWKV-7, Mamba-3, xLSTM):** Linear models that maintain state with constant memory — no KV cache growth, no quadratic attention cost. RWKV-7 ("Goose") uses dynamic state evolution for infinite context. Mamba-3 uses MIMO state space formulation, solving earlier state-tracking failures. xLSTM uses exponential gating and matrix memory. All claim transformer-competitive reasoning performance with flat decode latency. These could fundamentally change the memory architecture picture by making external retrieval unnecessary for recent state. None are standard for local agent deployment yet — monitor for production-ready weights and engine support. *(From source: RWKV-7: Peng et al.; Mamba-3: Gu & Dao, ICLR 2026; xLSTM: Hochreiter et al.)*
>
> **Engram (conditional memory module, arXiv 2601.07372):** External memory module using deterministic hash-based lookups (O(1)) to separate static pattern retrieval from dynamic reasoning. Complements RAG/graph memory but requires model-level integration. *(Backlog item from Section 3A research.)*
>
> **Memory Scaling (Databricks, April 2026):** Framing external memory as a distinct scaling axis alongside model size and inference-time compute. Expanding shared agent memory improves accuracy and efficiency without larger models. The concept is practically important; the "Memory Scaling" label is currently Databricks-specific. *(From source: Databricks blog, April 2026.)*

---

## How 5B Connects to the Rest

```
5A   (Context Lifecycle) → "What happens inside the window?"
5B   (External Memory)   → "What lives outside the window?"
6    (Orchestration)     → "How do agents consume memory in workflows?"
7B   (Engine Config)     → "How do I configure retrieval and serving?"
9    (Governance)        → "Who controls memory writes? What gets audited?"
```

> **The central principle:** The quality of an external memory system comes from policies — what to write, what to read, how to track provenance, when to forget — not from the choice of vector database or embedding model. Storage and embeddings are infrastructure. Policies are architecture.

---

*Section Status: v0.2 (Post-Review Draft)*
*Reference Platform: NVIDIA DGX Spark*
*Preceded by: LIFM_Part_I_Section_5A_Context_Budget_and_Lifecycle.md*
*Continues in: Section 6 — Orchestration & Agentic Patterns*
