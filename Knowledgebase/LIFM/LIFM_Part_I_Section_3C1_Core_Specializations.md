# LIFM Part I – Section 3C.1: Core Specializations
## "What the Model Was Trained ON – The Critical Choices"

> **Last verified:** 2026-03-26
> **Verification scope:** Full retrofit – model landscape, evidence levels, structural improvements (capability surfaces, specialization tax operationalization, synthetic data shift), all Real Models tables updated to March 2026
> **Version:** v1.0

---

## What This Section Covers

Section 3A explained how a model computes – architecture, attention, and memory layout. Section 3B explained how the model was shaped – the training methods that turn a raw predictor into an instruction follower, reasoner, or tool caller.

This section explains what the model was trained ON – the data domains and content types that dominate its training diet. This determines what the model knows deeply vs. what it handles superficially.

**Specialization is the data diet.** Two models with identical architecture (3A) and identical training paradigm (3B) produce different outputs if one was trained predominantly on code and the other on literary text. A "code model" is not merely a model that was fine-tuned on code examples (that is a training method, covered in 3B.1.1b). It is a model whose pre-training data and continued pre-training were dominated by massive collections of source code. The fine-tuning on top shapes behavior; the data underneath shapes knowledge.

| Section | Answers | Determines |
|---------|---------|-----------|
| 3A (Architecture) | How it COMPUTES | Capability envelope |
| 3B (Training Paradigm) | How it was SHAPED | Behavioral intent |
| **3C (Specialization)** | **What it was trained ON** | **Knowledge bias** |
| 3D (Numeric Precision) | At what FIDELITY it runs | Signal integrity |

The governing causal question for every subsection below:

> *"If I pick a model specialized for domain X, what do I gain in X – and what do I lose everywhere else?"*

### From Categories to Capability Surfaces

In early 2025, specialization was discussed as if models fell into discrete boxes: "code model," "agent model," "creative model." That framing is increasingly inadequate.

The 2025–2026 model generation – Qwen3, Llama 4, Mistral 3, Gemma 3 – demonstrates that specialization is better understood as a **multi-dimensional capability surface** than a set of mutually exclusive types. Qwen3 (36T pre-training tokens across 119 languages) simultaneously ranks as a top-tier code model, a strong reasoning system, a multilingual powerhouse, and a capable agent platform. Llama 4 Maverick (400B MoE) combines multimodal understanding, long-context retrieval, and conversational quality in a single model. Neither fits a single specialization label.

**What this means for the reader:** The subsections below (General Purpose, Code, Agent, etc.) describe **regions of strength on a capability surface**, not mutually exclusive model types. A model can occupy multiple regions simultaneously. The subsections help you understand what data diet drives what strengths – but expect modern models to blur boundaries.

**What hasn't changed:** The Specialization Tax still applies. Every data diet emphasizes something at the expense of something else. The tax has shrunk at large scale (70B+), but it has not disappeared. And at small scale (7B–14B), the trade-offs remain sharp.

**What most people get wrong:** Most specialization decisions fail not because of model capability, but because of **runtime constraints**. A code model that scores perfectly on benchmarks is useless if it needs 80 GB VRAM and your workload requires responses in under one second. A GP model that "rivals specialists at 70B+" is less productive than a 14B specialist if the 70B model takes 3× longer per response and you need fast iteration cycles. Before choosing a specialization, check Section 2 (Hardware) and Section 7A (Pre-flight) – the runtime ceiling often decides for you.

If you need multiple specializations simultaneously – code AND agent AND RAG – you are no longer choosing a model. You are designing a system. → Section 11A (Orchestration)

### The Specialization Tax

Specialization comes at a cost. When training data is reweighted toward a specific domain, the model gains depth in that domain but loses breadth elsewhere. This is the **Specialization Tax** – formally: breadth degradation outside the target distribution.

The tax depends on two factors: how extreme the data reweighting is, and how strong the base model was before specialization. Scale reduces the tax on average – a 70B code model retains more general capability than a 7B code model – but does not eliminate it. This is a testable hypothesis for any specific model, not a universal law. Always verify by running your non-primary tasks on the specialized model before committing.

#### Operationalizing the Tax

The Specialization Tax is not a single number. It manifests differently depending on the specialization type. Some taxes are **hard constraints** (fixed infrastructure costs that cannot be mitigated by training). Others are **performance degradation** (the model can still do it, just worse). **(Rule-of-thumb – qualitative mapping based on current benchmark evidence and practitioner reports; no systematic multi-axis measurement study exists)**

| Specialization | Typical Tax Dimension | Hard Constraint or Degradation? |
|---|---|---|
| Code-optimized | Conversational depth, creative output | Degradation (mitigated at 70B+) |
| Agent-optimized | Semantic grounding, data scarcity | Degradation + data ceiling |
| RAG-optimized | Autonomous reasoning without context | Degradation |
| Math-optimized | Conversational fluency at small sizes | Degradation (size-dependent) |
| Creative writing | Instruction-following precision, structured output | Degradation |
| Multimodal | VRAM overhead, latency, context burn | **Hard constraint** (fixed cost) |
| Long-context | VRAM costs, mid-context retrieval quality | Mixed (VRAM = hard, retrieval = degradation) |

> 📌 **How to use this table:** Identify your specialization choice in the left column. Check whether the tax dimension in the middle column intersects with your secondary workloads. If it does, test before committing. If the tax is a hard constraint, no amount of prompt engineering fixes it – you need different hardware or a different model.

> ⚠️ **2026 Shift: Synthetic Data and Specialization**
>
> The most significant structural shift between 2025 and 2026 is the **synthetic data explosion**. Major model families (DeepSeek-R1, Phi-4, Llama 4, Qwen3) now rely heavily on synthetic reasoning traces, tool-use trajectories, and teacher-generated data – not just curated human-written content.
>
> This changes the Specialization Tax in two ways:
> 1. **Boundaries blur.** When training data describes behaviors ("how to reason, plan, or call tools") rather than static domain knowledge, models acquire capabilities that cross traditional specialization categories.
> 2. **Apparent capability ≠ grounded capability.** A model trained on synthetic reasoning traces may appear strong on problems that resemble its teacher's outputs, but fail on novel problems outside that distribution. Evaluation must check grounded performance, not just internal benchmarks.
>
> The Specialization Tax has not disappeared – but its nature has shifted from "which domain data was included" toward "which synthetic behaviors were generated and how representative they are."

**Narrative arc:** This section moves from broad to narrow. It starts with general-purpose models (the baseline), then covers the major specialization types in order of operator relevance. Each subsection follows the same structure:

1. **What it is** – the data diet, not the training method
2. **What you gain** – domain performance improvement
3. **What you lose** – the specialization tax
4. **Who should choose it** – decision criteria
5. **How to verify** – tests and evidence evaluation

**Section 3C is split into two files:**
- **3C.1 (this file):** Core Specializations – the three 🔴 choices that drive daily decisions (General Purpose, Code, Agent)
- **3C.2:** Extended Specializations & Decision Framework – 🟡/⚪ specialization types + the selection process

---

## How to Read "Optimized for X" Claims

> ⚠️ **Read this before the subsections.**
>
> Specialization is the axis where marketing is most dangerous. Model cards routinely say "optimized for code" or "excels at reasoning" without disclosing training data composition, evaluation methodology, or comparison baselines.
>
> This section uses the same evidence levels introduced in 3B:
>
> | Level | Label | Meaning |
> |-------|-------|---------|
> | **A** | **Verified** | Technical report or paper explicitly states training data composition |
> | **B** | **Reported** | Credible secondary source or partial disclosure |
> | **C** | **Inferred** | Deduced from benchmark results or observed behavior |
> | **D** | **Unknown** | Marketing claim without evidence |
>
> **Default assumption:** If a model card claims specialization without a technical report or published data breakdown, treat it as Evidence C at best. "Optimized for X" without disclosed training data is not a fact – it is a hypothesis you must test yourself.
>
> Every specialization claim in this section is tagged with its evidence level. If you see [Evidence D], that means: nobody outside the lab knows whether this claim is true. Proceed accordingly.

---

## 3C.1.1 🔴 General Purpose LLM
### "The Balanced Diet"

> **Scope:** What makes a model "general purpose," what that means for task performance, and when general purpose is the right choice. Does NOT cover any single domain in depth (that is the rest of 3C). Does NOT cover model SIZE as a quality indicator (that is Section 2 + 3D).

### What It Is

A general-purpose LLM aims for broad competence across many domains without heavily weighting any single one. The pre-training data mix is deliberately diverse: web text, books, encyclopedias, code, scientific papers, conversations, and more. The goal is a model that handles varied tasks without being optimized for any one of them.

This is the baseline for the Specialization axis. Every other subsection in 3C describes a deviation from this baseline – more code, more math, more multilingual data – and the resulting trade-offs.

In 2026, the GP landscape has shifted: leading GP models like Qwen3 (36T tokens, 119 languages, integrated "Thinking Mode") and Llama 4 Maverick (400B MoE, 128 experts, natively multimodal) maintain frontier-level performance in coding and math while serving as primary conversational interfaces. The boundary between "general purpose" and "specialist" has become fuzzy at scale – a large GP model may outperform a smaller dedicated specialist on the specialist's home turf.

### What You Gain

- **Breadth:** Handles varied workloads – chat, Q&A, summarization, light coding, writing, analysis – without catastrophic failure in any one area.
- **Predictability:** No domain-specific biases that surprise you. A general model will not suddenly produce mathematical notation in a casual conversation because it was over-trained on math papers.
- **Safer default for unknown workloads:** If you are unsure what your primary use case will be, a general-purpose model is the lowest-risk starting point.
- **(2026 addition) On-demand reasoning:** Models with integrated "Thinking Modes" (Qwen3, Llama 4 Maverick) can allocate computational budget to complex reasoning tasks without requiring a separate specialist model. The GP model dynamically scales reasoning depth per query. (→ 3B.2.1 for training method details)

### What You Lose (The Tax)

A general-purpose model is, by definition, not deeply specialized. On domain-specific benchmarks, a same-size specialist will typically outperform it. The gap is most visible in:

- Code generation (vs. code-specialized models)
- Mathematical reasoning (vs. math-specialized models)
- Non-English languages (vs. multilingual-optimized models)

The tax works in reverse here: the general model pays a "depth tax" – competent but not expert in any domain.

However, the GP tax has shrunk at scale. At 70B+ parameters (or equivalent active parameters in MoE), modern GP models cover code, math, multilingual, and multimodal tasks at levels that rival or exceed earlier dedicated specialists. Explicit specialization adds value primarily where constraints exist: VRAM budget (can't run 70B+), latency requirements (need a smaller specialist), licensing restrictions, or regulatory data isolation. **(⏳ Verify – this boundary continues to shift as GP models grow)**

> ⚠️ **Operational Cost Reality**
>
> "GP at 70B+ rivals specialists" is true on benchmarks. It can be false in production. A 70B GP model consumes more VRAM, generates slower, and leaves less headroom for concurrent requests than a 14B specialist. If your workload requires fast iteration (code review loops, interactive agents), a smaller specialist that responds in 200ms may be more productive than a GP giant that responds in 2 seconds – even if the giant scores higher on every benchmark. The question is not "which model is smarter?" but "which model delivers the most value per second of wall-clock time within my hardware budget?" → Section 2 (VRAM), Section 7A (Pre-flight)

### Who Should Choose It

- Your workload is varied: chatbot, writing assistance, mixed queries, light coding
- You can only run one model and need it to cover many tasks
- You are uncertain about your primary use case
- Your primary task does not fall into a well-defined specialization category
- **(2026 addition)** You have the VRAM budget for a large model (70B+ or MoE equivalent) and don't want to manage multiple specialized models

### How to Verify

- Test your primary task on the general model. If results are acceptable, you may not need a specialist.
- Compare the general model against a same-size specialist on your actual tasks (not just benchmarks).
- Remember: "general purpose" is not a quality claim. Qwen3-235B and a random community 7B are both "general purpose." The label says nothing about capability level – only about specialization breadth.

### Data Mix Transparency

Llama 3's technical report provides rough data category breakdowns for pre-training (web, code, math, multilingual) [Evidence A – Meta, "The Llama 3 Herd of Models," 2024]. Qwen3's technical report discloses a 36T-token data mix with staged increases in STEM, code, and reasoning content, plus post-training with synthetic data and RL [Evidence B – Qwen blog, 2025]. Gemma 3 provides architectural and capability details but limited data composition [Evidence B – Google blog, 2025]. Most other models provide no data composition details [Evidence D].

### Real Models (🗓 Snapshot 2026-03)

| Model | Parameters (Active/Total) | Context | Specialization Profile | Evidence |
|-------|--------------------------|---------|----------------------|----------|
| Qwen3-235B-A22B | 22B / 235B (MoE) | 262K | GP / Multilingual / Reasoning / Agent | B – Qwen tech report |
| Llama 4 Maverick | 17B / 400B (MoE) | 1M | GP / Multimodal / Reasoning | B – Meta blog |
| Llama 4 Scout | 17B / 109B (MoE) | 10M | GP / Long-Context / RAG | B – Meta blog |
| Gemma 3 27B | 27B (Dense) | 128K | GP / Multimodal / Multilingual (140+ languages) | B – Google blog |
| Mistral Large 3 | 41B / 675B (MoE) | 256K | GP / Reasoning / Long-Context | B – Mistral docs |
| Phi-4 14B | 14B (Dense) | 16K | GP / Math-Reasoning (synthetic data heavy) | B – Microsoft tech report |
| 🗓 DeepSeek V4 | ~37B / ~1T (MoE) | 1M | GP / Code / Reasoning (NOT YET RELEASED – leaked specs only) | C – pre-release leaks |

> 📌 **DeepSeek V4:** As of March 2026, DeepSeek V4 has no official release, no downloadable weights, and no model card. A "V4 Lite" web-only version appeared on deepseek.com (2026-03-09), but no API or HuggingFace weights exist. All architecture specs (Engram memory, mHC, ~1T MoE) are from leaks and third-party reports. Treat all V4 claims as Evidence C at best. Re-check after May 2026.

### ❌ Fails When

- **VRAM-constrained and you pick a 70B+ GP model** instead of a focused 14B specialist that actually fits your hardware and responds faster
- **Your workload is >80% one domain** (code, math, multilingual) and the GP model's mediocre domain performance costs you quality on every single query
- **You mistake "general" for "good"** – a 7B GP model is not a small version of a 70B GP model; it is a fundamentally weaker model that happens to not be specialized
- **You assume Thinking Mode solves everything** – inference-time reasoning scales compute cost per query; if your workload is high-volume simple queries, the thinking overhead is wasted latency

### ⚠️ Common Traps

| Trap | Reality |
|------|---------|
| "General purpose means good at everything" | No. It means *not specialized*. Quality depends on model size, training data quality, and quantization – not the "general" label. |
| "My task is general, so any general model works" | Wrong axis. Model SIZE and QUALITY matter more than the "general" label. A 70B general model crushes a 7B general model. |
| "General purpose = base model" | No. General-purpose instruct models are fully fine-tuned. Base models are raw text predictors (→ 3B.1.1). |
| "A specialist is always better for my specific task" | Not if the specialist is smaller or lower quality. At 70B+ scale, modern GP models often match or exceed smaller specialists. Always test. |
| "I need a specialist for reasoning" | (2026) Not necessarily. GP models with integrated Thinking Modes (Qwen3, Llama 4) can scale reasoning on demand without a separate specialist. Test the GP model in thinking mode before committing to a reasoning specialist. |

---

## 3C.1.2 🔴 Code Generation & Understanding
### "The Programmer's Brain"

> **Scope:** What makes a model "code-specialized," how code-heavy training affects both code and non-code tasks, and when to pick a code model vs. a general model with coding ability. Does NOT cover coding-instruct training methods (that is 3B.1.1b). Does NOT cover agent planning with code output (that is 3C.1.3).

### What It Is

A code-specialized model has undergone continued pre-training on massive collections of source code, often followed by code-specific fine-tuning and preference optimization. The key distinction from 3B.1.1b: the data shift during pre-training or continued pre-training is the 3C part. The fine-tuning method applied to that data is the 3B part.

The code specialization spectrum is not binary. It ranges from general models with some code in pre-training to pure code models with minimal conversational ability:

| Specialization Level | Example (🗓 2026-03) | Code Quality | General Quality |
|---------------------|---------|-------------|----------------|
| General with code in data mix | Llama 4 Maverick | Good | Strong |
| General with enhanced code weighting | Qwen3-235B-A22B | Very good | Strong |
| Dedicated code model | Qwen3-Coder-Next 80B-A3B | Excellent | Reduced |
| Pure code model | StarCoder2 15B | Best (narrow) | Minimal conversational ability |

### What You Gain

- **Measurably better code generation:** On code benchmarks, code-specialized models significantly outperform their general-purpose siblings at the same parameter count. Qwen3-Coder-Next (80B/3B active) achieves ~70% on SWE-bench Verified (a benchmark that tests real-world bug fixing across GitHub repositories) using multiple agent scaffolds. [Evidence A – Qwen3-Coder-Next tech report, arXiv 2603.00729]
- **Better code understanding:** Reading, explaining, debugging, and refactoring existing code – not just writing new code.
- **Structural reasoning as a side effect:** Code-heavy training data improves structured thinking, logical sequencing, and format compliance – even on non-code tasks. The general mechanism has been demonstrated via controlled experiments (3,331 test runs) showing that structural properties of code – control flow, indentation, syntactic regularity – causally improve performance on math and reasoning tasks. [Evidence A for the mechanism – CMU "On Code-Induced Reasoning in LLMs," 2025] However, for specific models (Qwen3, DeepSeek), the contribution of code data vs. other factors (RL, synthetic data, scale) has not been isolated. [Evidence B for specific model claims]
- **Multi-language code competence:** Strong code models handle Python, JavaScript, TypeScript, Rust, C++, and other languages, though competence varies by language frequency in training data.

### What You Lose (The Tax)

- **Conversational quality:** Code-specialized models tend to produce shorter, more technical responses. Less conversational scaffolding, less nuance in open-ended discussion.
- **Creative and narrative ability:** The further along the specialization spectrum, the more the model loses its ability to produce engaging, varied, or stylistically controlled text.
- **Multilingual natural language:** A code model that spent pre-training budget on code necessarily spent less on multilingual text. Non-English performance may degrade.
- **The tax is size-dependent:** At 7B–14B, the tax is clearly measurable. A code-specialized 7B model may struggle noticeably with general conversation. At 32B–70B, the tax is milder – the model retains enough general capability to remain useful outside its specialty. **(Rule-of-thumb)**

### Who Should Choose It

- More than half your workload involves code generation, review, or debugging
- You need reliable structured output (JSON, XML, YAML) and the general model's format compliance is insufficient
- You are running a dedicated coding pipeline separate from your general assistant
- You are at a parameter budget where you can't afford a general 70B+ but need strong code at smaller scale

### How to Verify

- Run your actual coding tasks on both the general and code-specialized variant of the same model family (e.g., Qwen3 vs. Qwen3-Coder-Next). The family comparison isolates the specialization effect.
- Also run your non-code tasks on the code model. The degradation you observe IS the specialization tax for your workload.
- Do not rely solely on simple code benchmarks. **HumanEval** (a benchmark where the model completes short, self-contained Python functions) tests narrow function completion – not multi-file architecture, debugging, or refactoring. [Evidence B – widely discussed limitation in evaluation literature]
- **(2026 update) SWE-bench Verified contamination:** In 2025, audits discovered widespread training data contamination in SWE-bench Verified, with models reproducing known solutions verbatim instead of reasoning about the problem. The industry has shifted toward **SWE-bench Pro** (1,865 tasks, avg. 4.1 files per patch, contamination-resistant design). Top frontier models achieve roughly 20–45% on SWE-bench Pro depending on evaluation conditions – a stark contrast to 70–80% on the contaminated Verified set. Use SWE-bench Pro for reliable code evaluation. [Evidence B – SWE-bench Pro docs, GitHub: scaleapi/SWE-bench_Pro-os]

### The Code ↔ Agent Bridge

A code-specialized model is a strong foundation for agent and tool-use workflows. Code training develops structured output ability, sequential logic, and format compliance – all prerequisites for tool calling. However, code competence is necessary but not sufficient for agentic tasks. A model that writes excellent Python may still fail at planning a multi-step workflow, tracking state across tool calls, or recovering from errors in step 3 of 8.

**(2026 addition) "Agentic Coding"** has emerged as a region on the capability surface where code and agent specialization intersect. Qwen3-Coder-Next exemplifies this: it was trained not just on static code datasets but using an **agentic stack with executable environment feedback** – the model learns by executing code, observing results, and iterating. This produces a model that doesn't just "know code" but "knows how to code" through iterative refinement. [Evidence A – arXiv 2603.00729] This bridge between code and agent capabilities is the subject of the next subsection (→ 3C.1.3).

> **Operator Decision:** If your agent primarily writes and executes Python scripts → a code-specialized model (3C.1.2) is likely sufficient. If your agent coordinates APIs, manages state across services, and writes emails based on results → you need agent-optimized planning capability (3C.1.3), not just code competence.

> **Context Stuffing Trap:** Many operators assume a code model with a large context window solves multi-file reasoning. It often doesn't. Stuffing 20 files into context doesn't mean the model reasons across all of them – attention degrades, and the model may lose track of cross-file dependencies well before hitting the VRAM limit. Decompose large code tasks into focused sub-tasks rather than relying on raw context size. → 3A.2 (KV Cache, Context Degradation)

### Real Models (🗓 Snapshot 2026-03)

| Model | Specialization Level | Evidence |
|-------|---------------------|---------|
| Qwen3-Coder-Next 80B-A3B | Dedicated agentic code model (MoE, 80B/3B active, env feedback training) | A – arXiv 2603.00729 |
| Qwen 2.5 Coder 32B Instruct | Dedicated code model | A – Qwen technical report |
| DeepSeek-Coder-V2 | Dedicated code model (MoE) | A – DeepSeek technical report |
| StarCoder2 15B | Pure code model | A – BigCode project paper |
| 🗓 DeepSeek V4 | Code-supreme positioning (NOT RELEASED – see 3C.1.1 note) | C – pre-release leaks |

### ❌ Fails When (Code)

- **You stuff 20 files into context** expecting cross-file reasoning – attention degrades before VRAM runs out; decompose into sub-tasks instead
- **You expect a code model to plan multi-step workflows** – it writes excellent step 1 but loses the overall plan by step 3 (→ 3C.1.3 for planning capability)
- **You pick a pure code model but also need conversational output** – at 7B–14B, the tax on general conversation is severe; consider a code-enhanced GP model instead
- **You evaluate only on HumanEval** – this tests single-function completion, not the repository-level reasoning your real workload demands; use SWE-bench Pro

### ⚠️ Common Traps

| Trap | Reality |
|------|---------|
| "Code model = best for tool use" | Not necessarily. Tool use (→ 3B.2.2) requires specific training for function call selection, JSON emission, and error recovery. A code model that never saw function-call templates will write beautiful Python but fail at tool calling. |
| "I do coding AND chatting, so I need two models" | Maybe not. Modern code-enhanced GP models (Qwen3-235B) score well on both. Test before splitting. |
| "More code data = better code model" | Quality matters more than quantity. Curated, deduplicated, multi-language code collections outperform raw GitHub dumps. [Evidence B] |
| "High HumanEval = great coding model" | HumanEval tests short, self-contained function completion. SWE-bench Pro tests multi-file reasoning. A model can ace HumanEval and struggle with real-world refactoring tasks. |
| "SWE-bench Verified scores are reliable" | (2026) SWE-bench Verified was found to have training data contamination – models reproducing known solutions verbatim. Use SWE-bench Pro instead. |

---

## 3C.1.3 🔴 Agent-Optimized (Planning, Multi-Step Execution, Tool Use)
### "The Coordinator"

> **Scope:** What makes a model "agent-optimized" beyond basic tool-use capability. Planning, state tracking, multi-step execution, recovery. The gap between "can call a tool" and "can run a workflow." Does NOT describe tool-use training methods (that is 3B.2.2). The rule: if you are describing HOW a behavior was learned, it belongs in 3B. If you are describing WHAT tasks the model is deeply competent at because of its data diet, it belongs here.

### What It Is

Agent-optimized is less a "domain" in the traditional sense (like code or math) and more a specialization on **trajectory and interaction data** – a specific form of data diet. Where a code model was trained on `file.py`, an agent-optimized model was trained on `workflow_log.json`: multi-turn interaction traces that include planning steps, tool calls, tool results, error observations, re-planning decisions, and termination judgments.

This data diet develops competence in complex, multi-step task execution that goes beyond the three tool-use criteria defined in 3B.2.2 (select tool, emit valid schema, recover from errors). Agent optimization develops a higher-level capability stack:

| Level | Capability | Where Covered |
|-------|-----------|---------------|
| 1 | Tool selection – choosing the right tool for a sub-task | 3B.2.2 (baseline) |
| 2 | Planning – decomposing a goal into ordered steps | **3C.1.3 (here)** |
| 3 | State tracking – remembering what was done, what remains, what changed | **3C.1.3 (here)** |
| 4 | Error recovery – detecting failure and re-planning, not just retrying | **3C.1.3 (here)** |
| 5 | Termination judgment – knowing when the goal is met vs. when to stop | **3C.1.3 (here)** |

A model can pass all three tool-use criteria and still fail at agentic tasks because it loses the plan after step 3. Planning is not coding. A code model writes excellent syntax for step 1 but may not be able to decompose a goal into steps or track which steps remain.

### What You Gain

- **Multi-step workflow execution:** The model can decompose a complex goal ("Research competitors, compile a comparison table, draft an email with findings") into ordered steps and execute them sequentially.
- **State coherence:** The model tracks what has been done, what failed, what needs adjustment – rather than treating each step as an independent task.
- **Graceful failure handling:** When step 3 of 8 fails, the model re-plans rather than crashing, retrying blindly, or continuing as if nothing happened.
- **Termination awareness:** The model recognizes when the goal is achieved and stops, rather than continuing to call tools indefinitely.

### What You Lose (The Tax)

- **Training data for agent capabilities is scarce.** Multi-turn trajectory data, planning datasets, and failure-recovery examples are significantly less available than code or conversational data. Synthetic trajectory generation (AgentTrek, AutoPlay) is expanding access, but agents fine-tuned on synthetic trajectories still underperform in realistic online settings. [Evidence B – multiple 2025–2026 studies]
- **Agent optimization often comes bundled with code specialization,** because agent workflows heavily involve code output, JSON formatting, and structured reasoning. The tax here may overlap with the code specialization tax (reduced conversational depth, weaker creative output).
- **Evaluation is harder.** No single benchmark captures agent capability. BFCL v4 (Berkeley Function Calling Leaderboard) tests tool calling. GAIA and General AgentBench test multi-step tool-rich tasks. SWE-bench Pro tests coding agents. None alone is sufficient. Agent evaluation requires end-to-end workflow testing.

### Who Should Choose It

- Your primary use case involves multi-step automated workflows (not just single-turn Q&A with occasional tool calls)
- You are building agentic pipelines where the model must plan, execute, observe results, and adapt
- You need the model to handle failures gracefully without human intervention at each step
- Your workflows involve 5+ sequential steps with dependencies between them

### How to Verify

- Do NOT rely on single-turn tool-calling benchmarks (BFCL). These test tool use (3B.2.2), not agent planning (3C.1.3).
- Test with actual multi-step workflows: give the model a complex goal, provide tools, and observe whether it decomposes the task, executes in order, handles errors, and terminates correctly.
- Specifically test: what happens when step 3 returns an error? Does the model re-plan, retry blindly, or halt? This single test reveals more about agent capability than any benchmark.
- **(2026 addition)** For more rigorous evaluation, consider GAIA (466 real-world tasks requiring tools, browsing, and multimodal inputs) or General AgentBench (consolidated multi-domain agent tasks). But note that even top frontier models achieve <50% on GAIA. [Evidence B – GAIA leaderboard, Mar 2026]

### The Planning-Execution Gap: From Structural to Semantic

The structural planning-execution gap has narrowed significantly since early 2025. Trajectory training, RL-enhanced agents, and modular frameworks have pushed success rates from ~14% (2024) to ~38% pass@5 (2026) for the best monolithic agents on WebArena (a benchmark testing end-to-end web task completion), and >70% for orchestrated multi-agent framework systems. [Evidence B – OpAgent paper, arxiv 2602.13559; WebArena follow-ups]

However, robust multi-step planning with semantic grounding remains substantially behind single-turn tool-calling metrics:

- **Tool calling (Level 1):** Near-solved. BFCL v4 shows open-weight models rivaling frontier APIs on function-calling accuracy. [Evidence B – gorilla.cs.berkeley.edu/leaderboard]
- **Planning + execution (Levels 2–5):** Far from solved. GAIA benchmark top scores remain below 50% even for frontier closed models. No open-weight model exceeds 30% strict single-shot success on WebArena. [Evidence B – GAIA leaderboard, Mar 2026]

**The gap has shifted from structural to semantic.** In 2024, the problem was: "the model can't plan at all." In 2026, the problem is: "the model can plan, but misunderstands the intent of what it's planning." Analysis of frontier model failures on coding benchmarks indicates that a significant fraction of errors stem from semantic understanding failures – misinterpreting the *intent* of code – rather than inability to call tools or execute steps. [Evidence C – secondary analysis, specific percentages unverified]

No model has agent capability verified at Evidence A via a comprehensive technical report on planning training data. This reflects the state of the field: while many labs market "agent capabilities," none publishes a transparent, large-scale planning-trajectory dataset with independent replication demonstrating near-human multi-benchmark performance.

### Context Window as Agent Bottleneck

Agent workflows accumulate context fast. Each step adds: the tool call, the tool result, any intermediate reasoning, and state updates. A model with a 4K effective context may handle individual tool calls but fail at agent tasks that need 8K–16K+ of accumulated state.

This is compounded by the reasoning tax (→ 3B.2.1): if the model generates thinking tokens before each tool call in a multi-step workflow, context consumption accelerates dramatically.

→ Cross-reference: 3A.2 (Context Window, KV Cache), 3C.2.6 (Long-Context Optimized)

> **Operator Reality Check**
>
> When your agent workflow fails at step 5 of 8, the cause is almost never "the model is too small." It is almost always: (a) the accumulated context exceeded the model's effective attention, (b) the plan was never explicit in the prompt – the model was expected to infer it, or (c) the error from step 3 was silently swallowed instead of surfaced to the model.

### Real Models (🗓 Snapshot 2026-03)

| Model | Agent Capability | Evidence | Notes |
|-------|-----------------|---------|-------|
| Qwen3-235B-A22B | Strong tool-use + decent planning, integrated Thinking Mode | B – Qwen docs, community evaluations | Marketed as "expertise in agent capabilities" |
| Qwen3-Coder-Next 80B-A3B | Agentic coding: env feedback training, iterative execution | A – arXiv 2603.00729 | Strongest open-weight exemplar for agentic coding |
| Llama 4 Scout / Maverick | Online RL + curriculum sampling, long-context tool use | B – Meta blog | Scout = long-context agents, Maverick = balanced |
| DeepSeek-R1 | Reasoning backbone for agent stacks (not explicit agent training) | A – Nature peer-review | Strong reasoning, used as planner in multi-model agent setups |
| GLM-4.5 Thinking | RL-based trace optimization, strong BFCL v4 scores | B – community evaluations | Top open-weight function caller |

Note: The evidence levels above reflect specialization training data disclosure, not model quality. No model in this table has agent capability verified at Evidence A via a transparent planning-trajectory training corpus.

> **Agent frameworks (LangGraph, AutoGen, CrewAI, LlamaIndex, Semantic Kernel, and others) do not create planning ability.** They externalize state management and enforce step structure. This is valuable scaffolding, but if the underlying model cannot plan – cannot decompose a goal, track dependencies, or recover from failure – no framework compensates for that. The framework is the skeleton; the model is the brain. (→ 11A.6 for framework details)

> 🔭 **Future Horizon: Recursive Language Models (RLM)**
>
> RLM-Qwen3-8B introduces an inference-time scaffold that treats user prompts as external environments. Rather than processing a long input directly, the model writes Python code in a Read-Eval-Print Loop (REPL) to search, decompose, and recursively call itself on data slices. This allows an 8B model to approach much larger model quality on long-context tasks while reducing inference costs. [Evidence B – arXiv 2512.24601]
>
> RLM is primarily an inference-time strategy layered on top of standard autoregressive LMs, not a new base specialization. Current evidence is limited to research settings and niche long-context workloads. Re-check in next refresh cycle.

### ❌ Fails When (Agent)

- **Context window exceeded** – each tool call + result + reasoning adds hundreds of tokens; a 5-step workflow at 32K context is fine; a 15-step workflow at 32K context is dead. Calculate your context budget BEFORE designing the workflow
- **Plan not externalized** – the model is expected to infer the plan from a vague goal; externalize the plan in the system prompt or first turn; an implicit plan is a plan the model will forget
- **Tool output not re-injected** – the error from step 3 was swallowed by the framework instead of surfaced to the model; the model continues planning as if step 3 succeeded
- **You confuse framework scores with model scores** – WebArena >70% success comes from orchestrated multi-agent frameworks, not single models; the best monolithic agent achieves ~38% pass@5
- **You pick an agent model but your actual bottleneck is reasoning** – if the model understands the tools but misinterprets the *intent* of the task (semantic grounding gap), better reasoning capability matters more than more trajectory training

### ⚠️ Common Traps

| Trap | Reality |
|------|---------|
| "My model supports function calling, so it can run agents" | Function calling is necessary but not sufficient. Agent capability requires planning + state management + recovery. These are different competencies. Tool calling is near-solved; planning is not. |
| "Agent frameworks compensate for weak agent models" | Frameworks provide scaffolding (state storage, step sequencing, retry logic), not intelligence. If the model can't plan, no framework fixes that. |
| "Bigger model = better agent" | Not if it wasn't trained on multi-step trajectories. A smaller model trained on agent data can outperform a larger general model at agentic tasks. |
| "Agent evaluation = tool-calling benchmark scores" | BFCL v4 tests single-turn tool selection. It does not test planning, state tracking, or multi-step recovery. Use GAIA or General AgentBench for end-to-end agent evaluation. |
| "WebArena scores prove agents are solved" | Headline scores of >70% come from orchestrated multi-agent frameworks, not single models. Best monolithic agent achieves ~38% pass@5. The gap between framework-level and model-level capability is large. |

---

**→ Continues in Section 3C.2:** Extended Specializations (RAG, Math, Multilingual, Creative Writing, Multimodal, Long-Context, Domain-Specific) and the Specialization Decision Framework.

---

*Section Status: v1.0 – Full Retrofit (incl. ChatGPT/Gemini review integration)*
*File: LIFM_Part_I_Section_3C1_Core_Specializations.md*
