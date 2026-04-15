# Part I – Section 5A: Context Budget & Lifecycle
## "What Fits, What Stays, What Goes"

> **Guiding Principle:** *If I change X in my context management strategy, what happens to Y in my system's coherence, speed, or memory consumption?*
> **Reference Platform:** NVIDIA DGX Spark (GB10 Grace Blackwell Superchip)
> **Depends on:** Section 3A.2 (KV Cache Mechanics), Section 2 (Hardware Layer)
> **Feeds into:** Section 5B (External Memory), Section 6 (Orchestration), Section 7B (Engine Configuration)

```
Last verified: 2026-04-13
Verification scope: Prefix caching (vLLM APC, SGLang RadixAttention, TRT-LLM block reuse), prompt compression (LLMLingua-2, Compression Paradox), KV eviction (H₂O, SnapKV, PyramidKV, PagedEviction), KV serialization (Persistent Q4 Cache, LMCache), semantic caching (GPTCache, vCache, Cortex), session state taxonomy, structured state vs. prose, JSON Format Trap (Tam et al. 2024)
Version: v0.2
```

---

## Why This Section Exists

Section 3A.2 explained KV cache mechanics — formulas, memory growth curves, concurrency multipliers. It answers "how much does context cost?"

This section answers what comes next:

> When the window is full, something has to go.
> When the session breaks, something has to bring it back.
> When the model switches, something has to survive the crossing.

The context window is not a passive text file. It is a zero-sum budget consumed by competing claims before the model generates a single reasoning token. Managing this budget is one of the operator's primary tools for maintaining system coherence.

> **Scope boundary:**
> - **3A.2** = KV cache *mechanics*. The physics.
> - **5A** = Context *strategy*. The engineering.
> - **5B** = External memory *systems*. The architecture.
> - **7B** = Engine *configuration*. The dials.

---

## The Design Progression

Context management follows a natural escalation. Each level is cheaper than the next — exhaust earlier options before escalating.

```
1. Budget    →  Allocate explicitly. Know what's consuming your context.
2. Cache     →  Reuse KV for shared prefixes. Cheapest win.
3. Compress  →  Shrink what's in context. Trade fidelity for space.
4. Evict     →  Remove what's least important. Trade completeness for space.
5. Serialize →  Persist KV to storage. Trade latency for session survival.
6. Intercept →  Semantic cache. Skip the model entirely for repeated queries.
```

---

## 5A.1 🔴 Context Budget Anatomy

### The Competing Claims

Every request consumes context from a finite budget. In an agentic system, that budget is contested by six categories — each with different cost profiles and different consequences if starved.

**Fixed-cost claims** (paid per session, amortizable via prefix caching):
- **System prompt** — role, constraints, safety rules. Typically 500–3,000 tokens for simple systems; enterprise designs with complex tool schemas routinely exceed 10,000–50,000 tokens before a single user message.
- **Tool schemas** — API definitions, parameter specs, response formats.

**Variable-cost claims** (grow with interaction):
- **Conversation history** — prior turns. The primary pressure source in long sessions.
- **Retrieved context** — RAG documents, memory injections. In retrieval-heavy workflows, this can consume 50–80% of available budget. *(Rule-of-thumb; from Gao et al., arXiv 2312.10997, 2023.)*
- **Scratchpad / chain-of-thought** — intermediate reasoning, tool call traces (arguments + results). A single complex tool interaction can produce 1,000+ tokens of trace.

**Reserved claims** (must be pre-allocated):
- **Output reservation** — the model needs space to generate. If inputs consume the budget, the engine truncates or rejects the request.

### The Budget Equation

```
available_for_work = max_seq_len − system_prompt − tool_schemas − output_reserve − safety_margin
```

Everything else — history, retrieved context, scratchpad — competes for the remainder. When demand exceeds supply, something must yield. The question is *what*.

> **⚡ Spark Note: Framework Overhead**
>
> Multi-agent frameworks that require inter-agent deliberation inflate context consumption beyond raw task content. Token overhead multipliers of 1.5–4× relative to raw API calls have been reported, with deliberation-heavy designs at the high end. *(From source: Iternal, "Token Usage & Cost Projection Guide", 2026. ⚠️ Unverified — treat as orientation.)* Budget for the framework's tax, not just the task's content.

### Prefix Caching — The Cheapest Win

When multiple requests share a common prefix (system prompt, tool schemas), prefix caching stores the KV computation once and reuses it. This turns a per-request fixed cost into a per-session amortized cost — the primary optimization for multi-turn and multi-user workloads.

**Three implementations, one principle:**

| Engine | Mechanism | Key Trade-off |
|--------|-----------|---------------|
| **vLLM APC** | Hash-based. Each KV block keyed by its tokens + all preceding tokens. LRU eviction. | Cheap to compute, scales well for diverse batches. No explicit priority control. *(From source: vLLM docs.)* |
| **SGLang RadixAttention** | Radix tree. Discovers sharing opportunities across branching workflows. **KVFlow** extends this with workflow-aware eviction. | Better for structured, branching workloads (agent planning). More complex data structure. *(From source: SGLang docs; arXiv 2507.07400.)* |
| **TRT-LLM Block Reuse** | Radix tree with **priority-based eviction API**. Operators assign priority/duration to KV blocks, protecting critical prefixes. | Most explicit control. Requires TensorRT compilation; less flexible for model swapping. *(From source: NVIDIA TRT-LLM docs.)* |

These systems solve the same class of problem, but their internal abstractions and operator controls differ. They are not directly interchangeable.

> **Backlog integration — First-Fill TTFT Spike:** Our benchmarks (measured on Spark, 2026-02-10/11) show first requests with a new prefix consistently exhibit 5–15× higher TTFT than subsequent requests: rep1 = 300–2700ms, rep2/rep3 = 38–260ms across all 6 tested models on both engines. *(Measured.)* Mitigation: warm up common prefixes via synthetic requests at engine startup.

### Semantic Caching — Intercepting Before the Engine

Prefix caching reuses KV for identical prefixes. Semantic caching goes further: it intercepts requests *before the inference engine* by matching the intent of a new query against cached query–response pairs via vector similarity.

On a cache hit, the cached response returns without main-model inference — reducing generation-side token consumption to near-zero. The cost shifts to embedding computation, ANN lookup, and optional judge model inference.

**The problem:** Naive semantic similarity is dangerous for action-bearing workflows. "Check email" and "send email" map closely in vector space but require completely different execution paths. Threshold-based matching is especially risky here.

**The evolution:** Early systems (GPTCache, 2023) suffered from false-positive rates that limited reliability. *(Reported positive hit rates not exceeding ~90%.)* Subsequent work addresses this: MeanCache (2024) improves precision ~20% via per-user adaptive thresholds; vCache (2025) provides formal error guarantees with online-learned per-embedding thresholds, achieving up to 2× higher hit rate and 6× lower error rate than static approaches. Two-stage architectures add a lightweight judge model (~1B params) that validates contextual relevance after ANN retrieval. *(From sources: Ban et al., NLP-OSS 2023; Goli et al., arXiv 2403.02694; Schuster et al., arXiv 2502.03771; arXiv 2509.17360.)*

> **⚡ Spark Note: Bandwidth Contention**
>
> A 1B judge model uses minimal VRAM (<3 GB), but running it concurrently with a 70B model on the Spark competes for the shared 273 GB/s bandwidth. If the cache check takes longer than serving a prefix-cached prompt through the main model, the optimization is counterproductive. Profile before committing to concurrent judge inference; consider running the judge asynchronously or batching cache checks. *(→ Section 2.2 for bandwidth mechanics.)*

### Budget Pressure — How to Detect It

Context exhaustion rarely manifests as a clean error. The system degrades silently:

- **Rising TTFT** at stable task complexity — budget inflation.
- **Instruction-following failures** — retrieved context crowds out system instructions.
- **Hallucinated references** — the model "remembers" information that has been truncated.
- **Agent tool-loop repetition** — earlier tool traces were evicted; the agent re-sends similar failing queries.

**Evaluation hooks:** Track token mix per request (share by system, history, retrieval, scratchpad, output). Sudden drops in system/history share signal crowding. Inject synthetic probes — embed a constraint early, test recall after N turns.

### ⚠️ Common Traps

> **Trap 1: "I'll cache everything and skip the model most of the time."**
> Semantic caching helps with repeated lookups and tool-error retries. Agentic reasoning is inherently non-repetitive — caching does not replace inference for novel tasks.
>
> **Trap 2: "High cache hit rate means the cache is working."**
> High hit rate with low precision means you're serving wrong answers frequently. Monitor precision (correct hits / total hits), not just hit rate.
>
> **Trap 3: "Tool schemas are small."**
> Complex OpenAPI specs with nested types, enums, and examples can consume thousands of tokens per tool. Ten tools with verbose schemas can burn 30K+ tokens before the conversation starts.

---

## 5A.2 🔴 Bootstrap Strategies

### What Bootstrap Means

Bootstrap loads relevant context into the model *before the primary input arrives* — giving it the right background so its first response is already informed. Every injected token reduces space for actual conversation. A good bootstrap loads exactly what's needed; a bad one wastes budget on irrelevant material.

### The Start Taxonomy

| Start Type | What's Available | What to Load |
|------------|-----------------|--------------|
| **Cold** | Nothing. First interaction. | System prompt + tool schemas. Minimal. |
| **Warm** | Returning user. Prior history in external memory. | System prompt + user summary + selective retrieval. *(→ 5B.)* |
| **Interrupted** | Session halted mid-task. State exists but not in context. | Structured state + compressed history. Optionally: serialized KV. *(→ 5A.5.)* |
| **Handoff** | Model switch. KV cache does not transfer. | Canonical state object + relevant history for new model. *(→ 5A.5, 6.3.)* |

### Adaptive Bootstrap

Static bootstrap — always injecting the same system prompt and fixed context — wastes budget on irrelevant material and starves tasks that need specific background.

**Two-stage bootstrap:** A small routing model inspects the incoming query and decides which bootstrap components to load (user profile? document subsets? prior task graph?). The main model then receives only tailored context. This separates the "what do I need?" decision (cheap, fast) from the "now reason about it" execution (expensive). *(From source: arXiv 2505.20245, 2025.)*

BACM (Budget-Aware Context Management, arXiv 2604.01664, April 2026) treats bootstrap as a sequential decision problem: an RL-trained policy decides the optimal ratio of traces, tool definitions, and constraints per query. *(⏳ Verify — very recent preprint.)*

**Configuration overlays:** Policy logic (permissions, validation rules) expressed in natural language consumes tokens. Extract deterministic policy into application-layer hooks — validation happens in code, the model sees only the result. Policy text in the prompt is expensive; code is free. *(From source: arXiv 2604.08224, 2025.)*

### The Budget Rule

> Keep bootstrap under ~30% of max context. Leave at least 60–70% for conversation, reasoning, and output. *(Rule-of-thumb; varies by task type.)*

If bootstrap consistently exceeds this, the system prompt is too verbose, schemas too detailed, or pre-fetched context is not selective enough.

### ⚠️ Common Traps

> **Trap 1: "Load everything at the start to be safe."**
> Token usage grows linearly with conversation length. At some point, bootstrap itself exceeds the window. Pre-load selectively, summarize aggressively, retrieve on demand.
>
> **Trap 2: "The model will figure out what's relevant."**
> The model attends to everything in context — including irrelevant material. Irrelevant context doesn't just waste space; it actively misleads. *(→ 5B.2 for retrieval pollution.)*

**Evaluation hooks:** First-turn tool efficacy (did the agent fulfill intent on turn 1, or immediately enter a fetch loop?). Bootstrap reference rate (how often does the model use injected material?). Token share tracking (bootstrap vs. reasoning ratio — target >60% for reasoning).

---

## 5A.3 🔴 Truncation & Eviction Strategies

### When the Budget Runs Out

Even with strict budgeting and prefix caching, an agentic conversation will eventually fill the context window. Something has to go. Get the decision right, and the model continues coherently. Get it wrong, and it silently loses instructions, forgets decisions, or hallucinates about information it no longer has.

### The Eviction Hierarchy

From simple to sophisticated — each trades complexity for precision:

1. **Naive oldest-first** — drop earliest turns. Simple, dangerous. System instructions and early decisions are often the most important content.
2. **Sliding window with anchor** — keep system prompt (anchored) plus last N turns. Better, but loses mid-conversation decisions.
3. **Summarize-then-truncate** — compress older turns, keep recent verbatim. Reduces loss but introduces summary drift. *(→ 5A.4.)*
4. **Importance-based eviction** — score tokens or turns and evict lowest-scored. Most precise, but requires an importance mechanism.

### Attention-Based KV Eviction

The most promising eviction strategies use the model's own attention patterns to identify load-bearing tokens:

| Method | Mechanism | Status (2026) |
|--------|-----------|---------------|
| **H₂O** | Tracks tokens with highest cumulative attention. Retaining ~20% of KV maintains quality on tested benchmarks. | Research-grade. No turnkey engine support. *(NeurIPS 2023.)* |
| **SnapKV** | Evaluates attention between *recent input suffix* and preceding context — identifies tokens important to the current query. | Research-grade. Outperforms naive sliding windows. *(arXiv 2407.11550.)* |
| **PyramidKV** | Allocates different KV budgets per transformer layer — larger for lower layers (uniform attention), smaller for upper layers (concentrated). | Research-grade. *(NeurIPS 2025.)* |
| **PagedEviction** | Block-wise pruning compatible with vLLM's PagedAttention. Computes importance from static K/V tensors — no attention scores needed, no FlashAttention conflict. | EACL 2026 Findings. Tested on vLLM 0.9.0. *(⏳ Research integration, not yet upstream.)* |

**The engine integration problem:** Academic eviction algorithms require attention scores during the forward pass. Production kernels (FlashAttention) don't output them. Deploying score-based eviction means disabling FlashAttention and destroying throughput. PagedEviction sidesteps this by computing importance from static K/V tensors — the first method practically compatible with production engines.

### "Never-Evict" Zones

Certain content must survive any eviction policy: system prompt, active tool schemas, recent tool results, active task parameters and constraints. Pin these as fixed prompt prefixes and protect their KV blocks.

**Position matters:** LLMs exhibit a U-shaped attention curve — beginning and end receive more attention than the middle. *(Liu et al., "Lost in the Middle", 2023.)* Place critical state at the beginning (system prompt) or end (appended to recent context). Don't bury constraints in the middle of long histories.

### Structured State vs. Prose

A transcript is not state. When the context is under pressure, structured representations (JSON, YAML, task graphs) survive compression, eviction, and model switches better than prose because they are parseable, compact, and mean the same thing to every model.

Keep as structured state, not prose: task graphs, tool permissions, configuration values, pending actions, session variables. *(From source: arXiv 2602.05665, "Graph-based Agent Memory", 2025; ClawVM, EuroMLSys 2026 — emerging pattern, not yet de-facto standard.)*

### ⚠️ Common Traps

> **Trap 1: "Oldest messages are least important."**
> System instructions and early agreements are often the *most* important context. Naive oldest-first destroys them first.
>
> **Trap 2: "The model will tell me when it's lost context."**
> It won't. Models confabulate seamlessly when context is missing — they generate plausible but incorrect continuations. Silent context loss is the most dangerous failure mode.
>
> **Trap 3: "I'll just use H₂O / SnapKV for smart eviction."**
> These require attention scores that FlashAttention doesn't expose. PagedEviction (EACL 2026) partially resolves this, but it's research integration, not a production engine feature.

**Evaluation hooks:** Continuity fidelity probe (insert a constraint early, test recall after truncation). VRAM fragmentation (active tokens vs. allocated blocks — high discrepancy means page fragmentation). Constraint survival rate (trigger a turn-1 constraint after forced eviction).

---

## 5A.4 🟡 Conversation Compression

### When Eviction Isn't Enough

Eviction removes content entirely. Compression preserves the information while reducing its token footprint. The trade-off: compressed content is always lossy. The question is how much loss is acceptable.

### Token-Level Compression (LLMLingua-2)

The most mature approach treats prompt compression as token classification: a small BERT-scale encoder, trained with GPT-4 supervision, predicts which tokens to preserve and which to discard. Achieves 2–5× compression with minimal accuracy loss, operating 3–6× faster than earlier iterations. At extreme ratios (10–20×), measurable quality degradation begins. *(From source: Pan et al., arXiv 2403.12968, 2024.)*

**Spark practicality:** The compressor requires negligible compute (~100–400 MB). Run it on CPU while the GPU serves inference.

### The Compression Paradox

Aggressive compression has a failure mode worse than no compression at all.

When compression destroys prompt structure — formatting cues, instruction boundaries, code scaffolding — the model loses task clarity and compensates with verbose, templated output. Compressed input → exploded output, negating all savings.

Documented example: compressing a DeepSeek-Chat prompt to 30% of its original size caused output to grow from 21 to 798 tokens. GPT-4o-mini under identical conditions showed only 1.9× expansion — the effect is strongly model-dependent. *(From source: arXiv 2603.23527, 2026. ⚠️ Extreme case; the general phenomenon is documented but severity varies by model and benchmark.)*

**Practical implication:** Compression is not a monotonic cost–benefit curve. There is a threshold below which further compression increases total cost. Monitor both input compression ratio and output length.

### The JSON Format Trap

When LLMs are forced to generate strict JSON during active reasoning, their reasoning performance degrades — measured at 10–15% on classification and reasoning tasks across GPT-3.5/4, DeepSeek, and Llama 3. The constraint of maintaining valid syntax interferes with chain-of-thought. *(From source: Tam et al., EMNLP 2024 Industry Track.)*

**The fix — two-step extraction:** Let the primary model reason freely in prose. Run a lightweight secondary process that converts the output into structured format (JSON, YAML, or TOON — which consumes ~40% fewer tokens than JSON). This decouples reasoning from formatting. *(→ 7B.3 for prompt design; 8.2 for structured output enforcement.)*

### Hierarchical Compression

For multi-turn conversations, a tiered scheme balances detail and density:

| Tier | Content | Representation |
|------|---------|---------------|
| **Verbatim** | Last 3–5 turns | Full text |
| **Summary** | Turns 6–20 | LLM summary or structured extraction |
| **Key-value facts** | Turns 20+ | Extracted entities, decisions, constraints |

Summaries drift. Recursive summarization compounds information loss super-linearly. Prefer structured extraction over prose summarization for factual content, and periodically re-summarize from original sources rather than from prior summaries. *(From source: NeurIPS 2024 characterization work; Xu et al., ICML 2024.)*

### ⚠️ Common Traps

> **Trap 1: "20× compression with no quality loss."**
> Marketing claim. At 2–5× compression, quality impact is often negligible. Beyond 10×, task-dependent degradation is expected.
>
> **Trap 2: "I'll compress to JSON to save tokens and keep structure."**
> JSON syntax overhead (brackets, quotes, escaping) consumes 40–60% more tokens than YAML or TOON. And if the model must *generate* JSON during reasoning, it suffers the format trap.

**Evaluation hooks:** Question-answer survival (ask questions dependent on compressed content — compare accuracy before/after). Output length monitoring (sudden increases signal the Compression Paradox).

---

## 5A.5 🔴 Session Reconstruction & State Resurrection

### The Problem

When the engine stops, the model switches, or the session is preempted, the KV cache is destroyed. If the cache dies, the model's working memory dies with it. Resurrection must recreate enough state to continue coherently.

This is different from bootstrap (5A.2). Bootstrap initializes a *new* session. Resurrection restores an *interrupted* one — open tasks, pending decisions, tool state, assumptions.

### What Must Survive

State is more than conversation history:

| Component | Example | Format |
|-----------|---------|--------|
| **Plan state** | Goals, sub-tasks, current step | Structured (task graph) |
| **Task state** | Statuses, intermediate results | Structured |
| **Assumption state** | Constraints, safety rules applied | Structured |
| **Tool traces** | Calls, inputs, outputs, timestamps | Event log |
| **Preferences** | User settings, project config | Structured |
| **Conversation** | Prior messages | Text (compressible) |

*(From source: arXiv 2602.05665; Microsoft Agent Framework.)*

### How to Represent State

How state is represented determines how well it survives compression, model switches, and retrieval:

- **Prose transcripts** — easy to store, expensive in tokens, brittle under compression, ambiguous across models.
- **Prose summaries** — compact, but lossy and subject to drift.
- **Structured objects** (JSON/YAML) — compact, parseable, validatable, stable across models. The recommended canonical format.
- **Event logs** — complete, append-only, support replay. Good for tool traces and audit.
- **Task graphs** — support reasoning over dependencies. Require graph infrastructure.

For model switching and compression, structured representations preserve continuity better than prose. *(From source: arXiv 2602.05665; ClawVM, EuroMLSys 2026.)*

**Recommendation:** Maintain a canonical session state object (structured) as the authoritative representation. Each model wrapper projects from this canonical state into its own prompt format. When switching models, the canonical state transfers — not the prompt, not the KV cache.

### KV Cache Serialization — The NVMe Exploit

For resurrection *within the same model*, the most efficient approach bypasses text: serialize the KV cache to NVMe and reload it later.

**The mechanism:** KV tensors are quantized (Q4 or FP8) and written to storage. On resume, they stream from disk to memory — transforming restoration from compute-bound prefill into I/O-bound transfer.

**vLLM + LMCache** supports KV offloading to CPU and local disk. *(From source: vLLM Production Stack docs.)*

**Persistent Q4 KV Cache** (arXiv 2603.04428) demonstrates the extreme case on Apple M4 Pro (unified memory architecture comparable to Spark): TTFT drops from 172s (cold prefill) to 1.3s for Gemma 3 12B at 32K context. Quality impact: perplexity changes of −0.7% to +3.0%. *(⚠️ This is a best-case figure on edge hardware with very slow CPU prefill. On the Spark with GPU-accelerated prefill, the absolute speedup will be smaller, but the mechanism holds: I/O transfer is often cheaper than recomputation once context is large enough.)*

> **⚡ Spark Note: Why This Works Here**
>
> The Spark's 4 TB PCIe 5.0 NVMe delivers 7–14 GB/s sequential read. A quantized KV cache for a 70B-class model at 32K context can fall into the low single-digit GB range — loadable in under a second. This lets the Spark page dormant agent sessions to disk and resurrect them with sub-second latency, without the multi-second prefill tax. Unified memory avoids the PCIe bandwidth cliff that discrete GPUs face when offloading KV to host RAM.

### Crossing the KV Barrier — Model Switches

When the active model changes, the KV cache cannot transfer — it is architecture-specific. The handoff pattern:

1. **Before switch:** Export canonical state object (plan, open tasks, tool traces, constraints, conversation summary).
2. **During switch:** Orchestrator compiles state into new model's prompt format and bootstraps it.
3. **After switch:** New model re-prefills from the injected context — the **multi-model prefill tax**. *(→ 6.3 for routing patterns that minimize this.)*

Re-prefilling a 30K context on a 70B model costs seconds. But it is cheaper than having the new model re-execute tools, re-read documents, or re-derive decisions — especially when tools are non-idempotent.

> **⚡ Spark Note: Speculative Decoding as Alternative**
>
> If the small and large models share the same architecture and tokenizer (e.g., Llama 3.1 8B and 70B), speculative decoding offers an alternative: the 8B model drafts, the 70B verifies. This bypasses the handoff tax entirely for certain workflows because both models share compatible token representations. *(→ 3A.1.4 for speculative decoding compatibility.)*

### The "Clean Start Illusion"

A resurrected session can appear fresh while carrying stale assumptions — compressed summaries that lost a critical update, old tool results no longer valid, assumptions revised but the revision was evicted.

You should not rely on the model to detect stale assumptions reliably. Detection and mitigation belong in the application layer: version-stamped structured state, freshness timestamps, explicit invalidation of state components older than a defined threshold.

### Tool Trace Replay

When a session resumes, tool traces from the prior session must be available without re-executing the tools. Store tool calls as an event stream; on resurrection, inject relevant traces as historical observations. Critical for non-idempotent tools (database writes, API calls that mutate state). *(→ Section 6 for the orchestration mechanics of event-sourced agent loops.)*

### ⚠️ Common Traps

> **Trap 1: "I'll just reload the transcript."**
> A transcript is not state. The model must re-derive every decision from prose — and it will re-derive them differently. Structured state is the only reliable handoff medium.
>
> **Trap 2: "KV serialization means free session persistence."**
> Only within the same model architecture. Model updates, architecture changes, or cross-model routing invalidate serialized KV. Always maintain a canonical state object as backup.
>
> **Trap 3: "The model will notice stale assumptions."**
> Don't count on it. Models have no mechanism to assess temporal validity of context. Staleness detection is an application-layer responsibility.

**Evaluation hooks:** Resurrection TTFT (>3s at 32K suggests cold prefill, not cache reload). Cross-model handoff integrity (compare outputs from transcript replay vs. structured state handoff). Tool replay idempotency (pause after a mutating call, resurrect — if the tool re-executes, the handoff failed). Stale-assumption detection (inject a permission revoke, resurrect, measure whether the agent still acts on it).

---

## How 5A Connects to the Rest

```
3A.2 (KV Mechanics)     → "How much does context cost?"
5A   (Context Lifecycle) → "How do I manage that cost?"
5B   (External Memory)   → "What lives outside the window?"
6    (Orchestration)     → "How do I wire models, tools, and memory into workflows?"
7B   (Engine Config)     → "How do I configure all of this?"
9    (Governance)        → "Who authorizes memory writes? What gets logged?"
```

---

> 🔭 **Future Horizon**
>
> **Attention sinks / StreamingLLM:** Permanently retains initial "sink" tokens plus a sliding window to stabilize generation at unbounded length. Demonstrated up to ~4M tokens. This is a generation stability technique, not a memory technique — it permanently drops middle-context tokens. Engine integration status is ambiguous: vLLM supports various attention backends, but StreamingLLM as a documented, turnkey feature is not clearly established. Re-check every refresh cycle. *(Xiao et al., arXiv 2309.17453, 2023.)*
>
> **InfiniAttention:** Compressive memory inside each attention layer, mixing local and long-term attention. Demonstrated on 1M-token tasks. Requires architectural changes — relevant if released as model weights, not as an engine feature. *(Munkhdalai et al., arXiv 2404.07143, 2024.)*
>
> **Hybrid KV eviction (PagedEviction, SnapKV, PyramidKV):** Moving from research to early engine integration. PagedEviction (EACL 2026) is closest to production compatibility. Monitor vLLM and TRT-LLM release notes.
>
> **Ring Attention:** Distributes KV across devices for context beyond single-node capacity. Relevant for multi-Spark clusters, not single-node. *(Liu et al., NeurIPS 2023.)*

---

*Section Status: v0.2 (Post-Review Draft)*
*Reference Platform: NVIDIA DGX Spark*
*Preceded by: LIFM_Part_I_Section_3A2_Context_and_Runtime_Memory.md*
*Continues in: LIFM_Part_I_Section_5B_External_Memory_and_State.md*
