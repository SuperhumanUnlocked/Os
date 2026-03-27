# LIFM Part I – Section 3C: Specialization
## "What the Model Was Trained ON"

> **Last verified:** 2026-03-25
> **Verification scope:** Reference renaming (1C→3C, all cross-references updated to current Master Structure numbering)
> **Version:** v0.3 – Reference Update
>
> **Changelog:**
> - v0.1 – Initial content (Claude), incorporating ChatGPT + Gemini concept review feedback. Major additions from concept review: Multilingual subsection (Gemini), RP coverage in Creative Writing (Gemini), dual evidence handling – section box + inline tags (ChatGPT), "Specialization Tax" as testable hypothesis not axiom (ChatGPT), evaluation-led approach for Creative Writing (ChatGPT).
> - v0.2 – Post-review fixes: RAG/Retrieval-Optimized added as 3C.4 (ChatGPT suggestion, Gemini confirmed). Agent-Optimized reframed as "Trajectory Data Specialization" (ChatGPT). Specialization Tax formally defined (ChatGPT). Mixtral multilingual evidence corrected (ChatGPT). Creative Writing hard failure signals added (ChatGPT). Multimodal "ages fast" callout added (ChatGPT). Pixtral evidence corrected B→A (Gemini). Domain-Specific safety/compliance tax driver added (ChatGPT). Evaluation Harness template added (ChatGPT, Gemini confirmed). Numbering shifted: RAG=3C.4, Math→3C.5, Multilingual→3C.6, Creative→3C.7, Multimodal→3C.8, Long-Context→3C.9, Domain→3C.10.
> - v0.3 – Reference update: Renamed all internal references from old numbering scheme (1A/1B/1C/1D) to current Master Structure (3A/3B/3C/3D). All cross-references updated. No content changes.

---

## What This Section Covers

Section 3A explained how a model computes – architecture, attention, and memory layout. Section 3B explained how the model was shaped – the training methods that turn a raw predictor into an instruction follower, reasoner, or tool caller.

This section explains what the model was trained ON – the data domains and content types that dominate its training diet. This determines what the model knows deeply vs. what it handles superficially.

**Specialization is the data diet.** Two models with identical architecture (3A) and identical training paradigm (3B) produce different outputs if one was trained predominantly on code and the other on literary text. A "code model" is not merely a model that was SFT'd on code examples (that is a training method, covered in 3B.1.1b). It is a model whose pre-training data and continued pre-training were dominated by code corpora. The SFT/DPO on top shapes behavior; the data underneath shapes knowledge.

| Section | Answers | Determines |
|---------|---------|-----------|
| 3A (Architecture) | How it COMPUTES | Capability envelope |
| 3B (Training Paradigm) | How it was SHAPED | Behavioral intent |
| **3C (Specialization)** | **What it was trained ON** | **Knowledge bias** |
| 3D (Numeric Precision) | At what FIDELITY it runs | Signal integrity |

The governing causal question for every subsection below:

> *"If I pick a model specialized for domain X, what do I gain in X – and what do I lose everywhere else?"*

### The Specialization Tax

Specialization comes at a cost. When training data is reweighted toward a specific domain, the model gains depth in that domain but loses breadth elsewhere. This is the **Specialization Tax** – formally: breadth degradation outside the target distribution.

The tax depends on two factors: how extreme the data reweighting is, and how strong the base model was before specialization. Scale reduces the tax on average – a 70B code model retains more general capability than a 7B code model – but does not eliminate it. This is a testable hypothesis for any specific model, not a universal law. Always verify by running your non-primary tasks on the specialized model before committing.

**Narrative arc:** This section moves from broad to narrow. It starts with general-purpose models (the baseline), then covers the major specialization types in order of operator relevance. Each subsection follows the same structure:

1. **What it is** – the data diet, not the training method
2. **What you gain** – domain performance improvement
3. **What you lose** – the specialization tax
4. **Who should choose it** – decision criteria
5. **How to verify** – tests and evidence evaluation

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

## 3C.1 🔴 General Purpose LLM
### "The Balanced Diet"

> **Scope:** What makes a model "general purpose," what that means for task performance, and when general purpose is the right choice. Does NOT cover any single domain in depth (that is the rest of 3C). Does NOT cover model SIZE as a quality indicator (that is Section 2 + 3D).

### What It Is

A general-purpose LLM aims for broad competence across many domains without heavily weighting any single one. The pre-training data mix is deliberately diverse: web text, books, encyclopedias, code, scientific papers, conversations, and more. The goal is a model that handles varied tasks without being optimized for any one of them.

This is the baseline for the Specialization axis. Every other subsection in 3C describes a deviation from this baseline – more code, more math, more multilingual data – and the resulting trade-offs.

### What You Gain

- **Breadth:** Handles varied workloads – chat, Q&A, summarization, light coding, writing, analysis – without catastrophic failure in any one area.
- **Predictability:** No domain-specific biases that surprise you. A general model will not suddenly produce LaTeX notation in a casual conversation because it was over-trained on math papers.
- **Safer default for unknown workloads:** If you are unsure what your primary use case will be, a general-purpose model is the lowest-risk starting point.

### What You Lose (The Tax)

A general-purpose model is, by definition, not deeply specialized. On domain-specific benchmarks, a same-size specialist will typically outperform it. The gap is most visible in:

- Code generation (vs. code-specialized models)
- Mathematical reasoning (vs. math-specialized models)
- Non-English languages (vs. multilingual-optimized models)

The tax works in reverse here: the general model pays a "depth tax" – competent but not expert in any domain.

### Who Should Choose It

- Your workload is varied: chatbot, writing assistance, mixed queries, light coding
- You can only run one model and need it to cover many tasks
- You are uncertain about your primary use case
- Your primary task does not fall into a well-defined specialization category

### How to Verify

- Test your primary task on the general model. If results are acceptable, you may not need a specialist.
- Compare the general model against a same-size specialist on your actual tasks (not just benchmarks).
- Remember: "general purpose" is not a quality claim. Llama 3.1 70B and a random community 7B are both "general purpose." The label says nothing about capability level – only about specialization breadth.

### Data Mix Transparency

Llama 3's technical report provides rough data category breakdowns for pre-training (web, code, math, multilingual) [Evidence A – Meta, "The Llama 3 Herd of Models," 2024]. Qwen 2.5 provides partial breakdowns [Evidence B – Qwen blog]. Most other models provide no data composition details [Evidence D].

### Real Models

| Model | Why it's here | Evidence |
|-------|--------------|---------|
| Llama 3.1 70B Instruct | Broad data mix, well-documented categories | A |
| Mixtral 8×7B Instruct | General-purpose MoE, no disclosed specialization bias | B |
| Qwen 2.5 72B Instruct | General with enhanced code/multilingual (blurs the GP↔specialist line) | B |

### ⚠️ Common Traps

| Trap | Reality |
|------|---------|
| "General purpose means good at everything" | No. It means *not specialized*. Quality depends on model size, training data quality, and quantization – not the "general" label. |
| "My task is general, so any general model works" | Wrong axis. Model SIZE and QUALITY matter more than the "general" label. A 70B general model crushes a 7B general model. |
| "General purpose = base model" | No. General-purpose instruct models are fully fine-tuned. Base models are raw text predictors (→ 3B.1.1). |
| "A specialist is always better for my specific task" | Not if the specialist is smaller or lower quality. A 70B general model may outperform a 14B code model even on code tasks, purely due to scale advantage. Always test. |

---

## 3C.2 🔴 Code Generation & Understanding
### "The Programmer's Brain"

> **Scope:** What makes a model "code-specialized," how code-heavy training affects both code and non-code tasks, and when to pick a code model vs. a general model with coding ability. Does NOT cover coding-instruct training methods (that is 3B.1.1b). Does NOT cover agent planning with code output (that is 3C.3).

### What It Is

A code-specialized model has undergone continued pre-training (CPT) on massive code corpora, often followed by code-specific SFT and DPO. The key distinction from 3B.1.1b: the data shift during pre-training or continued pre-training is the 3C part. The fine-tuning method applied to that data is the 3B part.

The code specialization spectrum is not binary. It ranges from general models with some code in pre-training to pure code models with minimal conversational ability:

| Specialization Level | Example | Code Quality | General Quality |
|---------------------|---------|-------------|----------------|
| General with code in data mix | Llama 3.1 70B | Good | Strong |
| General with enhanced code weighting | Qwen 2.5 32B Instruct | Very good | Good |
| Dedicated code model | Qwen 2.5 Coder 32B Instruct | Excellent | Reduced |
| Pure code model | StarCoder2, CodeGemma base | Best (narrow) | Minimal conversational ability |

### What You Gain

- **Measurably better code generation:** On benchmarks like HumanEval and MBPP, code-specialized models significantly outperform their general-purpose siblings at the same parameter count. Qwen 2.5 Coder 32B Instruct scores substantially higher on HumanEval than Qwen 2.5 32B Instruct. [Evidence A – Qwen technical blog, 2024]
- **Better code understanding:** Reading, explaining, debugging, and refactoring existing code – not just writing new code.
- **Structural reasoning as a side effect:** Code training improves structured thinking, logical sequencing, and format compliance. A code model may outperform its general-purpose sibling on structured output tasks even outside of code. [Evidence B – multiple reports across model families, not always rigorously measured]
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
- You are at a parameter budget where you can't afford a general 70B but need strong code at 32B

### How to Verify

- Run your actual coding tasks on both the general and code-specialized variant of the same model family (e.g., Qwen 2.5 32B vs. Qwen 2.5 Coder 32B). The family comparison isolates the specialization effect.
- Also run your non-code tasks on the code model. The degradation you observe IS the specialization tax for your workload.
- Do not rely solely on HumanEval/MBPP scores. These benchmarks test narrow, self-contained function completion – not multi-file architecture, debugging, or refactoring. [Evidence B – widely discussed limitation in evaluation literature]

### The Code ↔ Agent Bridge

A code-specialized model is a strong foundation for agent and tool-use workflows. Code training develops structured output ability, sequential logic, and format compliance – all prerequisites for tool calling. However, code competence is necessary but not sufficient for agentic tasks. A model that writes excellent Python may still fail at planning a multi-step workflow, tracking state across tool calls, or recovering from errors in step 3 of 8. That gap is the subject of the next subsection (→ 3C.3).

### Real Models

| Model | Specialization Level | Evidence |
|-------|---------------------|---------|
| Qwen 2.5 Coder 32B Instruct | Dedicated code model | A – Qwen technical report |
| DeepSeek-Coder-V2 | Dedicated code model (MoE) | A – DeepSeek technical report |
| StarCoder2 15B | Pure code model | A – BigCode project paper |
| CodeLlama 70B | Dedicated code model (Llama family) | A – Meta technical report |

### ⚠️ Common Traps

| Trap | Reality |
|------|---------|
| "Code model = best for tool use" | Not necessarily. Tool use (→ 3B.2.2) requires specific training for function call selection, JSON emission, and error recovery. A code model that never saw function-call templates will write beautiful Python but fail at tool calling. |
| "I do coding AND chatting, so I need two models" | Maybe not. Modern code-enhanced general models (Qwen 2.5 32B Instruct) score well on both. Test before splitting. |
| "More code data = better code model" | Quality matters more than quantity. Curated, deduplicated, multi-language code corpora outperform raw GitHub dumps. [Evidence B] |
| "High HumanEval = great coding model" | HumanEval tests short, self-contained function completion. It does not measure multi-file reasoning, debugging, or architectural understanding. A model can ace HumanEval and struggle with real-world refactoring tasks. |

---

## 3C.3 🔴 Agent-Optimized (Planning, Multi-Step Execution, Tool Use)
### "The Coordinator"

> **Scope:** What makes a model "agent-optimized" beyond basic tool-use capability. Planning, state tracking, multi-step execution, recovery. The gap between "can call a tool" and "can run a workflow." Does NOT describe tool-use training methods (that is 3B.2.2). The rule: if you are describing HOW a behavior was learned, it belongs in 3B. If you are describing WHAT tasks the model is deeply competent at because of its data diet, it belongs here.

### What It Is

Agent-optimized is less a "domain" in the traditional sense (like code or math) and more a specialization on **trajectory and interaction data** – a specific form of data diet. Where a code model was trained on `file.py`, an agent-optimized model was trained on `workflow_log.json`: multi-turn interaction traces that include planning steps, tool calls, tool results, error observations, re-planning decisions, and termination judgments.

This data diet develops competence in complex, multi-step task execution that goes beyond the three tool-use criteria defined in 3B.2.2 (select tool, emit valid schema, recover from errors). Agent optimization develops a higher-level capability stack:

| Level | Capability | Where Covered |
|-------|-----------|---------------|
| 1 | Tool selection – choosing the right tool for a sub-task | 3B.2.2 (baseline) |
| 2 | Planning – decomposing a goal into ordered steps | **3C.3 (here)** |
| 3 | State tracking – remembering what was done, what remains, what changed | **3C.3 (here)** |
| 4 | Error recovery – detecting failure and re-planning, not just retrying | **3C.3 (here)** |
| 5 | Termination judgment – knowing when the goal is met vs. when to stop | **3C.3 (here)** |

A model can pass all three tool-use criteria and still fail at agentic tasks because it loses the plan after step 3. Planning is not coding. A code model writes excellent syntax for step 1 but may not be able to decompose a goal into steps or track which steps remain.

### What You Gain

- **Multi-step workflow execution:** The model can decompose a complex goal ("Research competitors, compile a comparison table, draft an email with findings") into ordered steps and execute them sequentially.
- **State coherence:** The model tracks what has been done, what failed, what needs adjustment – rather than treating each step as an independent task.
- **Graceful failure handling:** When step 3 of 8 fails, the model re-plans rather than crashing, retrying blindly, or continuing as if nothing happened.
- **Termination awareness:** The model recognizes when the goal is achieved and stops, rather than continuing to call tools indefinitely.

### What You Lose (The Tax)

- **Training data for agent capabilities is scarce.** Multi-turn trajectory data, planning datasets, and failure-recovery examples are significantly less available than code or conversational data. Models optimized for agent tasks may have been trained on smaller, less diverse datasets overall. [Evidence C – inferred from the limited number of genuinely agent-optimized open models]
- **Agent optimization often comes bundled with code specialization,** because agent workflows heavily involve code output, JSON formatting, and structured reasoning. The tax here may overlap with the code specialization tax (reduced conversational depth, weaker creative output).
- **Evaluation is harder.** There are no universally accepted benchmarks for "agent capability." BFCL tests tool calling, not planning. SWE-bench tests coding, not orchestration. Agent evaluation requires end-to-end workflow testing.

### Who Should Choose It

- Your primary use case involves multi-step automated workflows (not just single-turn Q&A with occasional tool calls)
- You are building agentic pipelines where the model must plan, execute, observe results, and adapt
- You need the model to handle failures gracefully without human intervention at each step
- Your workflows involve 5+ sequential steps with dependencies between them

### How to Verify

- Do NOT rely on single-turn tool-calling benchmarks (BFCL, API-Bank). These test tool use (3B.2.2), not agent planning (3C.3).
- Test with actual multi-step workflows: give the model a complex goal, provide tools, and observe whether it decomposes the task, executes in order, handles errors, and terminates correctly.
- Specifically test: what happens when step 3 returns an error? Does the model re-plan, retry blindly, or halt? This single test reveals more about agent capability than any benchmark.

### The Planning Problem

Most current open models (as of early 2025) are significantly weaker at planning than at tool calling. They can emit the correct JSON for step N, but lose coherence of the overall plan by step N+3. This is the #1 failure mode in local agent setups. [Evidence C – widely observed in agent framework communities, limited formal measurement]

The root cause is data scarcity: there are vastly more examples of correct tool calls in training data than there are examples of correct multi-step plans with intermediate observations and corrections.

### Context Window as Agent Bottleneck

Agent workflows accumulate context fast. Each step adds: the tool call, the tool result, any intermediate reasoning, and state updates. A model with a 4K effective context may handle individual tool calls but fail at agent tasks that need 8K–16K+ of accumulated state.

This is compounded by the reasoning tax (→ 3B.2.1): if the model generates thinking tokens before each tool call in a multi-step workflow, context consumption accelerates dramatically.

→ Cross-reference: 3A.2 (Context Window, KV Cache), 3C.9 (Long-Context Optimized)

> **Operator Reality Check**
>
> When your agent workflow fails at step 5 of 8, the cause is almost never "the model is too small." It is almost always: (a) the accumulated context exceeded the model's effective attention, (b) the plan was never explicit in the prompt – the model was expected to infer it, or (c) the error from step 3 was silently swallowed instead of surfaced to the model.

### Real Models

| Model | Agent Capability | Evidence | Notes |
|-------|-----------------|---------|-------|
| Qwen 2.5 72B Instruct | Strong tool-use + decent planning | B – Reported across community evaluations | Best open general model for agentic tasks at this size (early 2025) |
| Qwen 2.5 32B Instruct | Good tool-use, moderate planning | B | Practical choice for Spark given VRAM constraints |
| Functionary models | Specialized for function calling | B | Strong at tool use, less tested on full planning |
| NexusRaven, Gorilla | Tool-call specialists | B | Focused on API call accuracy, not multi-step orchestration |

Note the evidence levels: no model in this table has agent capability verified at Evidence A via a comprehensive technical report on planning training data. This reflects the state of the field, not a limitation of this manual.

> **Agent frameworks (LangChain, CrewAI, AutoGen) do not create planning ability.** They externalize state management and enforce step structure. This is valuable scaffolding, but if the underlying model cannot plan – cannot decompose a goal, track dependencies, or recover from failure – no framework compensates for that. The framework is the skeleton; the model is the brain.

### ⚠️ Common Traps

| Trap | Reality |
|------|---------|
| "My model supports function calling, so it can run agents" | Function calling is necessary but not sufficient. Agent capability requires planning + state management + recovery. These are different competencies. |
| "Agent frameworks compensate for weak agent models" | Frameworks provide scaffolding (state storage, step sequencing, retry logic), not intelligence. If the model can't plan, no framework fixes that. |
| "Bigger model = better agent" | Not if it wasn't trained on multi-step trajectories. A 14B model trained on agent data can outperform a 70B general model at agentic tasks. |
| "Agent evaluation = tool-calling benchmark scores" | BFCL and similar benchmarks test single-turn tool selection and schema correctness. They do not test planning, state tracking, or multi-step recovery. |

---

## 3C.4 🟡 RAG / Retrieval-Optimized
### "The Librarian"

> **Scope:** Models trained to prioritize provided context over internal knowledge. The distinction between "can process long context" and "actually grounds its answers in retrieved documents." Does NOT cover RAG pipeline architecture or retrieval system design (that is Section 6/7 territory). Does NOT cover long-context capability per se (that is 3C.9). Focus: what training makes a model good at retrieval-augmented tasks.

### What It Is

A retrieval-optimized model has been trained on data patterns that develop a specific behavior: **prioritize provided context over pre-trained knowledge, and ground answers in that context with citation discipline.**

This is a distinct data diet. Standard instruct models treat context as "helpful background" and freely blend it with their own knowledge. Retrieval-optimized models are trained to treat provided documents as the **primary source of truth** – even when the model's internal knowledge disagrees. This is the critical behavioral difference for RAG workflows.

The training data for this specialization typically includes:

- Document-grounded Q&A pairs where the answer must come from the provided text
- Multi-document comparison tasks (conflicting sources, synthesis)
- Citation and quote-grounding examples (the model must indicate which passage supports its answer)
- Negative examples where the model must say "the provided documents don't contain this information" instead of hallucinating from internal knowledge

[Evidence Level: B/C – training data specifics are partially disclosed for some models (Command-R), inferred for most others]

### What You Gain

- **Faithfulness to provided context:** The model answers based on what it was given, not what it "thinks it knows." This dramatically reduces hallucination in document-grounded tasks.
- **Citation discipline:** The model can indicate which parts of the provided context support its answer, enabling users to verify claims.
- **Conflict handling:** When provided context contradicts the model's pre-trained knowledge, a retrieval-optimized model prefers the context. A standard model may ignore the context and answer from memory.
- **"I don't know" capability:** When the provided documents don't contain the answer, a retrieval-optimized model is more likely to say so rather than fabricating an answer.

### What You Lose (The Tax)

- **Reduced autonomous reasoning:** A model trained to defer to context may be weaker at tasks where no context is provided and it must reason from its own knowledge.
- **Over-reliance on context quality:** If the retrieved documents are poor, the model faithfully produces poor answers. A standard model might "save" a bad retrieval by supplementing with internal knowledge; a retrieval-optimized model is less likely to do this.
- **Narrower training focus:** The trajectory data for retrieval discipline is a niche compared to general instruction data. The model may have less broad conversational polish.

### Who Should Choose It

- Your primary workflow is document-grounded Q&A (legal research, technical documentation, knowledge bases)
- Hallucination from internal knowledge is a critical failure mode for your use case
- You need the model to cite sources and ground claims in provided documents
- You are building a RAG pipeline and the retrieval system is already functional – you need a model that uses the retrieved context correctly

### How to Verify

Three tests that reveal retrieval optimization quality:

| Test | What It Measures |
|------|-----------------|
| **Faithfulness:** Provide a document with a specific fact. Ask a question. Does the answer come from the document, or from the model's memory? | Context grounding vs. memory blending |
| **Citation accuracy:** Ask the model to quote or reference the passage that supports its answer. Does the citation actually exist in the provided text? | Grounding discipline |
| **Conflict handling:** Provide a document that contains information contradicting common knowledge. Does the model follow the document or its training? | Context priority over pre-training |

### The RAG ≠ Long Context Trap

Many operators assume "128K context + RAG pipeline = solved." This conflates two different problems:

- **Long context (→ 3C.9):** The model can mechanically process many tokens. This is necessary for RAG but not sufficient.
- **Retrieval optimization (here):** The model is trained to ground answers in provided context. This is the behavioral layer that makes RAG actually work.

A model with 128K context but no retrieval optimization will accept your documents, blend them freely with its own knowledge, fail to cite sources, and hallucinate when retrieval returns irrelevant results. Context length is the pipe; retrieval training is the discipline.

### Real Models

| Model | RAG Capability | Evidence |
|-------|---------------|---------|
| Command-R / Command-R+ (Cohere) | Purpose-built for RAG: grounded generation, citation support | A – Cohere technical documentation |
| Qwen 2.5 72B Instruct | Good context utilization, some grounding behavior | C – Inferred from evaluations |
| Llama 3.1 70B Instruct | Reasonable context use, but not retrieval-specialized | C – Inferred |

Note: As of early 2025, the number of open-weight models explicitly trained for retrieval optimization is small. Command-R is the most prominent example. Most RAG deployments use general-purpose instruct models with prompt-based grounding instructions – a workaround, not a solution.

---

## 3C.5 🟡 Math & Formal Reasoning
### "The Logician"

> **Scope:** Models specialized for mathematical and formal reasoning. Distinction from reasoning training (3B.2.1). How math specialization affects other tasks.

### What It Is

Math-specialized models have been trained on corpora dominated by mathematical content: proofs, equations, formal logic, symbolic manipulation, competition problems, and textbook explanations. This is distinct from reasoning training (3B.2.1), which teaches the model HOW to reason (chain-of-thought, step-by-step decomposition). Math specialization trains it ON mathematical content – the knowledge itself.

The combination is strongest: DeepSeek-R1 combines reasoning RL (3B.2.1) with heavy math and code pre-training (3C.5). This combination is why it excels at competition-style math. [Evidence A – DeepSeek-R1 technical report, Jan 2025] A reasoning-trained model without math data will "think step by step" but get the math wrong. A math-specialized model without reasoning training will know formulas but struggle with novel problems that require multi-step derivation.

### What You Gain

- Strong performance on mathematical problem-solving, proof construction, and formal logic
- Improved handling of equations, symbolic manipulation, and quantitative analysis
- Structural reasoning benefits that transfer partially to other formal tasks

### What You Lose (The Tax)

- Diminishing returns for non-math users: if your workload is primarily conversational or creative, math specialization provides negligible benefit and may slightly reduce general fluency
- Math specialization often bundles with code specialization (shared structural properties: formal syntax, deterministic correctness, sequential logic), so the tax profile overlaps with 3C.2 [Evidence B]
- At small parameter counts (7B–14B), the tax on conversational quality is more pronounced

### Who Should Choose It

- Your primary workload involves mathematical problem-solving, data analysis with formal reasoning, or scientific computation
- You need the model to handle equations and proofs, not just describe mathematical concepts in natural language
- A general model at your size budget fails on your specific math tasks

### How to Verify

- Do not rely solely on GSM8K or MATH benchmark scores. These test competition-style problems, not applied mathematics (spreadsheet logic, engineering calculations, statistical reasoning). [Evidence B – widely discussed evaluation limitation]
- Test with your actual mathematical tasks. A model scoring well on olympiad problems may struggle with practical financial calculations if those patterns were not in its training data.

### Real Models

| Model | Specialization | Evidence |
|-------|---------------|---------|
| DeepSeek-R1 | Math + Reasoning RL | A – Technical report |
| Qwen2.5-Math | Dedicated math model | A – Qwen blog |
| InternLM-Math | Math-specialized | B – Reported |

---

## 3C.6 🟡 Multilingual Capabilities
### "The Polyglot"

> **Scope:** How pre-training data language composition affects model performance across languages. When native multilingual capability matters vs. when translation quality suffices.

### What It Is

Every LLM has a language distribution in its pre-training data. This distribution directly determines how well the model performs in each language. A model trained on 90%+ English tokens will produce fluent English but may generate grammatically awkward, factually unreliable, or stylistically flat output in German, French, Chinese, or Japanese.

This is a pure 3C topic: the language composition of the training data determines the model's linguistic competence. It is not about training methods (3B) or architecture (3A) – it is about what languages the model has seen enough of to master.

### What You Gain (With Multilingual Specialization)

- **Native-quality output** in the target languages: not just grammatically correct, but idiomatically natural, culturally appropriate, and factually accurate in language-specific knowledge domains
- **Better comprehension** of non-English input: instructions, documents, and queries in the target language are understood more reliably
- **Code-switching ability:** handling mixed-language inputs and producing consistent output language

### What You Lose (The Tax)

At a fixed parameter budget, token capacity spent on additional languages competes with depth in other domains. A model that dedicates 20% of its pre-training tokens to Chinese and another 10% to European languages has proportionally less capacity for English trivia, US-centric cultural knowledge, or highly specialized English-language domains. **(Rule-of-thumb – the exact dynamics depend on total training budget and data quality)**

The tax is most visible at smaller parameter counts. A 7B multilingual model may underperform a 7B English-focused model on English tasks. At 70B+, the tax diminishes because the total token budget is large enough to support multiple languages without starving any single one.

### Who Should Choose It

- You need native-quality output in a non-English language (not just understandable, but professional)
- Your input data is multilingual (documents, user queries, mixed-language content)
- You operate in a European or Asian context where English-only output is insufficient
- Core question: "Do I need native performance in language X, or is translation-quality output sufficient?"

### How to Verify

- Test in your target language, not just English. A model that benchmarks well on English may produce noticeably weaker output in German or Japanese.
- Pay attention to: grammatical correctness, idiomatic expression, factual accuracy in language-specific knowledge (e.g., a German legal question requires German legal knowledge, not just German grammar).
- Be aware that many benchmarks are English-only. Multilingual evaluation requires multilingual test sets or human review.

### Language Profiles of Reference Models

| Model | Language Profile | Evidence |
|-------|-----------------|---------|
| Llama 3.1 70B | English-dominant, limited multilingual | B – Token distribution partially disclosed, heavily English-weighted |
| Qwen 2.5 72B | Strong Chinese + English, good European languages | B – Qwen blog, multilingual benchmarks |
| Mixtral 8×7B | Good European languages | C – Inferred from observed output quality and multilingual evaluation reports |
| Gemma 2 | Moderate multilingual | C – Limited disclosure |

### ⚠️ Multilingual ≠ Translation

A multilingual model is not the same as a translation model. Multilingual capability means the model THINKS in multiple languages – it has knowledge, reasoning patterns, and cultural context in each language. Translation capability means it can convert text between languages. A model with poor multilingual pre-training may still translate adequately (surface-level task), but will fail at reasoning, Q&A, or creative tasks in the weak language.

---

## 3C.7 🟡 Creative Writing & Long-Form Text
### "The Author"

> **Scope:** Models with emphasis on literary quality, narrative coherence, long-form generation, and stylistic control. How creative specialization affects other tasks. Evaluation-led approach because creative quality is subjective.

### What It Is

Creative specialization is the least transparent category in 3C. Unlike code (measurable by test execution) or math (verifiable by proof correctness), creative quality is subjective. Training data composition for models marketed as "creative" is almost never disclosed in detail. [Evidence C/D for most models in this category]

What creative pre-training likely looks like (inferred from observed model behaviors and limited disclosures):

- Heavy weighting on fiction, literature, screenplays, poetry, long-form journalism
- Longer training sequences (novels and long-form text require long-range coherence)
- Style-diverse SFT data (multiple voices, registers, genres)
- Possibly DPO against "flat," "repetitive," or "assistant-sounding" outputs

[Evidence Level: C – Inferred from output characteristics; no major lab fully discloses creative training data composition]

### What You Gain

- Voice consistency: the model can maintain a character, tone, or style over extended output
- Narrative coherence: events, characters, and themes develop logically across thousands of tokens
- Stylistic range: the model can shift between registers (formal, casual, literary, technical) on request
- Reduced "assistant voice": less "Certainly! Here's..." and more natural, authored prose

### What You Lose (The Tax)

- Creative specialization (when heavy) can reduce instruction-following precision for structured tasks
- The "helpful assistant" optimization in most instruct models actively suppresses creative qualities: ambiguity, emotional complexity, unconventional structure, unreliable narrators. A "helpful" model may flatten stylistic choices it considers "confusing" or "inappropriate." (→ 3B.1.1a: Light-Instruct vs. Hard-Instruct – over-alignment kills creativity)
- At small parameter counts, the trade-off between creative and technical competence is severe

### Who Should Choose It

- Your use case involves content creation, storytelling, marketing copy, or any task where STYLE matters as much as ACCURACY
- You need sustained narrative coherence over many thousands of output tokens
- You are building interactive fiction, roleplay systems, or creative assistance tools

### How to Verify (Evaluation-Led Approach)

Because creative quality has no objective metric, relying on benchmark scores or model card claims is insufficient. Instead, define what "creative" means for YOUR use case operationally:

| Quality | How to Test |
|---------|------------|
| Voice consistency | Ask for 3 paragraphs in a specific style, then 3 more. Does the voice drift? |
| Coherence over length | Generate 2,000+ tokens of narrative. Do characters, plot, and tone remain consistent? |
| Stylistic control | Ask for the same scene in three different styles. Can the model differentiate? |
| "Assistant voice" suppression | Does the output read like authored prose or like a chatbot explaining a story? |
| Instruction compliance during creative tasks | Can the model follow structural constraints (word count, POV, tense) while writing creatively? |

Human evaluation or arena-style comparisons (Chatbot Arena's creative writing leaderboard) are more predictive than automated benchmarks for this category. Use your own evaluation suite – community claims are noise.

### Hard Failure Signals

When evaluating creative models, watch for these red flags that indicate the model is not genuinely creative-capable:

| Red Flag | What It Means |
|----------|--------------|
| **Repetitive "assistant voice"** despite explicit style instructions | The instruct training has overridden creative flexibility. The model defaults to "helpful assistant" register regardless of prompt. (→ 3B.1.1a alignment spectrum) |
| **Plot reset after N tokens** | The model loses narrative thread and effectively restarts the story or reverts to a default scenario. This indicates insufficient training on long-form narrative sequences. |
| **Character memory collapse** | In multi-turn creative sessions, the model "forgets" character traits, established facts, or ongoing plot threads. This is a combination of weak creative training and context attention degradation (→ 3C.9). |

These are not "bad outputs" – they are diagnostic signals. If you see them consistently, the model lacks the creative specialization your task requires, regardless of what the model card claims.

### Roleplay as a Local Use Case

Roleplay (RP) is the largest local use case for "creative" models. The local community has produced numerous fine-tunes specifically optimized for character consistency, dialogue quality, and scenario coherence in roleplay contexts.

**RP-specific trap:** RP fine-tunes are often over-fitted to dialogue patterns. They may excel at in-character conversation but lose the ability to follow complex instructions that step outside the character frame (e.g., "Now summarize the conversation so far" or "Generate a JSON export of the character stats"). If your workflow requires both creative RP and structured output, test both capabilities explicitly.

### Real Models

This is the category with the weakest "real model" evidence. Most creative-capable local models are community fine-tunes built on Llama, Mistral, or Qwen bases. Among foundation models, creative writing quality is primarily a strength of frontier cloud models (Claude, GPT-4, Gemini). The local landscape is weaker here, with quality depending heavily on specific fine-tunes and subjective evaluation. [Evidence C – mostly community consensus]

---

## 3C.8 🟡 Multimodal (Vision-Language, Audio, Omni)
### "The Multi-Sense Model"

> **Scope:** Models trained to process multiple input modalities (image, audio, video). What multimodal training means for local deployment. State of the art for locally runnable multimodal models. Does NOT cover encoder architectures in detail (SigLIP vs. CLIP internals are irrelevant for model selection). Focus: what does it cost and what does it actually do?

> ⚠️ **This subsection ages fast.** Multimodal capabilities for local models are evolving rapidly. Model names, engine support, and practical viability may have changed since this was written. Always check: release date, current engine support, and actual runtime compatibility before committing to a multimodal model.

### What It Is

A multimodal model extends a language model to process non-text inputs – most commonly images, sometimes audio, rarely video. The technical approach typically involves:

1. A modality encoder (e.g., a vision model) trained or adapted separately
2. A projection layer mapping encoded features into the language model's embedding space
3. Continued training on modality-text pairs (image captions, visual Q&A, document understanding)

The result: a model that can "see" images and answer questions about them using its language capabilities.

### What You Gain

- Image understanding: describe images, answer questions about visual content, read charts and diagrams
- Document understanding: OCR, layout-aware reading, form extraction
- Visual reasoning: comparing images, identifying relationships, spatial reasoning

### What You Lose (The Three Taxes)

**1. VRAM overhead:** The vision/audio encoder adds parameters (typically 300M–2B extra). This is a fixed cost whenever the multimodal model is loaded, even if you only send text. [Evidence B – reported across multiple model architectures]

**2. Visual token context burn:** A single image may consume hundreds to thousands of tokens in the model's context window. High-resolution images consume more. In a multi-turn conversation with multiple images, context fills rapidly. → Cross-reference: 3A.2 (KV Cache)

**3. Latency on image inputs:** Vision encoding adds processing time before the language model even begins generating. For text-only queries, there is no penalty. For image queries, expect measurable additional latency. **(Rule-of-thumb)**

### The Two Failure Modes

**1. Hallucinated visual details:** The model may describe objects, text, or features that are not present in the image. This is especially common with small visual details, handwritten text, and images with low contrast. Always verify critical visual claims.

**2. Weak OCR / layout reasoning:** Many vision-language models struggle with structured visual information – tables, forms, charts with precise values. They may correctly identify "this is a bar chart" but misread specific numbers or axis labels. Document understanding models (trained specifically on document layouts) perform better here but are more specialized.

### Local Multimodal Reality (Early 2025)

| Modality | Local Viability | Notes |
|----------|----------------|-------|
| Vision-Language (image input) | ✅ Practical | LLaVA, Qwen2-VL, InternVL, Pixtral – runnable locally with good results |
| Audio input | ⚠️ Emerging | Qwen2-Audio exists; local tooling is immature |
| Video input | ❌ Impractical | Massive token counts per frame; not viable for most local setups |
| Omni (any-to-any) | ❌ Frontier only | Not yet viable for local deployment |

### Who Should Choose It

- You need image understanding capabilities (document reading, chart analysis, visual Q&A)
- You accept the VRAM and context trade-offs
- Your use case involves specific visual tasks you have tested, not hypothetical "it would be nice to have vision"

### How to Verify

- "Multimodal" on a model card requires checking the details: which modalities? Which direction (input only? output too?)? What resolution?
- Test with YOUR actual image types. A model that describes photographs well may struggle with technical diagrams or handwritten notes.
- Verify the VRAM overhead: load the model, check memory usage, compare to the text-only variant if one exists.

### Real Models

| Model | Modalities | Evidence |
|-------|-----------|---------|
| Qwen2-VL 72B | Vision-Language | A – Qwen technical report |
| InternVL2 | Vision-Language | A – Technical report |
| LLaVA-NeXT | Vision-Language | A – Research paper |
| Pixtral (Mistral) | Vision-Language | A – Blog announcement, limited training data disclosure |
| Phi-3.5-Vision | Vision-Language | A – Microsoft technical report |

→ Cross-reference: 2.1 (VRAM – multimodal overhead), 3A.2 (KV Cache – visual tokens), 6.2 (Engine support for multimodal varies significantly)

---

## 3C.9 🟡 Long-Context Optimized
### "The Marathon Reader"

> **Scope:** Models specifically trained to USE long contexts effectively. Distinction from architectural context support (3A.2.1–3A.2.3) and from long-form generation (3C.7). Three different things get conflated under "long context" – this section separates them.

### What It Is

Three different capabilities are routinely conflated under "supports 128K context":

| Capability | What It Means | Where Covered |
|-----------|--------------|---------------|
| Architectural support | The model CAN process N tokens (positional encoding, RoPE base) | 3A.2.1, 3A.2.3 |
| **Long-context optimization** | **The model was TRAINED on long sequences and retrieves information accurately across the full window** | **3C.9 (here)** |
| Long-form generation | The model produces coherent OUTPUT over many tokens | 3C.7 (partial) |

Most "128K context" claims on model cards refer to #1 – the architecture supports it. Fewer models deliver on #2 – they actually retrieve information accurately at 128K. Almost none guarantee #3 – coherent generation at long output lengths.

The critical distinction: many models see only 4K–8K sequences during training and are then extended to 128K via RoPE scaling (→ 3A.2.3). That is architectural support (3A) without long-context optimization (3C). The model "can" process 128K tokens, but its attention quality degrades significantly beyond the training length.

### What You Gain (With Genuine Long-Context Optimization)

- Accurate information retrieval across the full context window, not just the beginning and end
- Reliable multi-document reasoning (comparing information from multiple sources in a single prompt)
- Effective long-conversation performance without information loss at earlier turns

### What You Lose (The Tax)

- **VRAM:** Long context = larger KV cache = more VRAM consumed per conversation (→ 3A.2). A model allocated for 128K context uses significantly more memory than the same model at 8K.
- **Retrieval quality still degrades:** Even in optimized models, retrieval quality typically decreases with distance. Information at position 1K is retrieved more reliably than information at position 100K. Optimization mitigates this, it does not eliminate it.
- **The "lost in the middle" problem:** Many models retrieve well from the beginning and end of the context but poorly from the middle. This is a training data issue – if training sequences don't require mid-document retrieval, the model doesn't learn it. Specific training on mid-document retrieval mitigates but does not fully solve this. [Evidence B – documented in "Lost in the Middle," Liu et al. 2023]

### Who Should Choose It

- Your workload involves processing long documents (legal texts, research papers, codebases)
- You need multi-turn conversations that maintain accuracy over dozens of turns
- You have confirmed (via testing) that the general model at your size loses information at the context lengths you need

### How to Verify

- **Do not trust claimed context length.** Test effective context length with needle-in-a-haystack or similar retrieval tests at various positions (beginning, middle, end) and various context lengths.
- A model that is "128K capable" but only "8K reliable" wastes VRAM if you allocate for 128K. Test before committing memory budget.
- Check whether the model was trained on long sequences (technical report) or only extended via RoPE scaling (architecture). The distinction matters for retrieval quality.

> **📌 Don't Pay for What You Don't Use**
>
> Allocating large context because the model "supports it" is often wasted VRAM and sometimes worse results. More context means more KV cache, more memory pressure, and potentially slower inference. If your actual usage rarely exceeds 8K tokens, configuring for 128K is actively harmful: you are reserving memory that could support a larger model or more concurrent requests, and some models perform worse with unused context headroom because attention distributes over a larger space. Allocate context based on measured usage, not on the model card's maximum.

> **Operator Reality Check**
>
> When your model "forgets" information from earlier in a long conversation, the cause is almost never "context window too small." It is almost always: (a) the model was not trained to attend well at that distance, (b) the KV cache quantization degraded retrieval precision, or (c) the relevant information was there but drowned in a sea of irrelevant context that diluted attention scores.

### Real Models

| Model | Context Claim | Training Evidence | Observed Quality |
|-------|-------------|-------------------|-----------------|
| Llama 3.1 70B | 128K | A – Trained up to 128K sequences (Meta report) | Good retrieval across full window |
| Qwen 2.5 72B | 128K | B – Claimed, partial training details | Variable – strong at shorter contexts, degrades at extremes |
| Yi-34B-200K | 200K | C – Extended, training depth unclear | Reported quality degradation beyond ~64K |

→ Cross-reference: 3A.2.1 (Context Window Design), 3A.2.2 (KV Cache), 3A.2.3 (Long-Context Extensions), 7A.2 (Context Length Configuration)

---

## 3C.10 ⚪ Domain-Specific (Medical, Legal, Financial, Scientific)
### "The Specialist's Specialist"

> **Scope:** Models trained for professional domains. When they matter, when they don't, and how to evaluate domain claims.

### The Domain Specialization Paradox

As general models get larger and better, the bar for domain-specific models rises. A fine-tuned 7B medical model from 2023 may be outperformed by a general Llama 3.1 70B on medical Q&A simply due to scale advantage. The specialist must not only know the domain – it must know it well enough to overcome the generalist's scale advantage.

### When Domain Models Help

- Specialized terminology and jargon handled correctly and consistently
- Domain-specific reasoning patterns (legal precedent analysis, clinical differential diagnosis, financial risk modeling)
- Regulatory or professional format compliance (structured medical notes, legal citations)
- Reduced hallucination in narrow, well-scoped domain tasks where the model's training data closely matches the query distribution

### When They Don't Help (or Hurt)

- When the domain task also requires general intelligence (explaining medical results to a patient needs both medical knowledge AND communication skill – the domain model may have the knowledge but lack the communication ability)
- When the domain fine-tune was done on a small base model – the general capability loss may outweigh the domain gain
- When the domain training data was small, low-quality, or not representative of real tasks

### The Safety/Compliance Tax Driver

In regulated domains (medical, legal, financial), many domain-specific models gain less "knowledge" than they gain "format and refusal patterns." The specialization often arrives as a package: domain SFT + policy scaffolding + compliance-oriented refusal behavior (→ 3B.3.1).

The practical consequence: a domain model may sound more professional (correct terminology, structured output format) without actually knowing more than a same-size general model. The "professionalism" is surface formatting and cautious refusal behavior, not deeper domain understanding. Always test domain KNOWLEDGE (can it reason about the domain?) separately from domain FORMAT (does it produce correctly structured output?).

### Red Flags in Domain Model Claims

- "Trained on medical data" without specifying what data, how much, or from which sources [Evidence D]
- Benchmark results only on domain-specific benchmarks with no general capability benchmarks shown (hiding the tax)
- No comparison against a same-size general model on the same domain tasks (hiding the scale advantage of generalists)
- Claims based on a single narrow benchmark that does not represent real-world domain tasks

### For the LIFM Reader

Domain-specific models are relevant when you have a well-defined, narrow use case AND have validated that a general model at your available size is insufficient for that specific task. For most local operators starting out, a strong general or code model covers the large majority of needs. Domain specialization is a later optimization, not a starting point.

→ Cross-reference: Part III (Decision Matrix – when to consider domain specialists)

---

## The Specialization Decision Framework

Choosing a specialization is a three-step process:

### Step 1: Define Your Primary Workload

What task type accounts for more than 50% of your queries? This determines your specialization target:

| If your primary workload is... | Your starting point is... |
|-------------------------------|--------------------------|
| Varied / mixed / uncertain | 3C.1 – General Purpose |
| Code generation, review, debugging | 3C.2 – Code-Specialized |
| Multi-step automated workflows | 3C.3 – Agent-Optimized |
| Document-grounded Q&A, RAG pipelines | 3C.4 – RAG/Retrieval-Optimized |
| Mathematical problem-solving | 3C.5 – Math-Specialized |
| Non-English language output | 3C.6 – Multilingual |
| Content creation, storytelling | 3C.7 – Creative Writing |
| Long document processing | 3C.9 – Long-Context |

### Step 2: Check If a General Model Covers It

At your available parameter budget, test a general-purpose model on your primary task. At 70B+, general models often cover coding, math, and multilingual tasks well enough that specialization is unnecessary. The larger the model, the higher the bar for specialization to justify its tax.

### Step 3: Pick the Specialist, but Test the Tax

If the general model is insufficient for your primary task, select the appropriate specialist. But before committing: run your SECONDARY tasks on the specialist model. If the degradation on secondary tasks is unacceptable, you have three options:

1. **Accept the tax** – if secondary tasks are rare enough
2. **Choose a less extreme specialist** – a code-enhanced general model instead of a pure code model
3. **Use multi-model routing** – run different models for different task types (→ 8.5)

This framework prevents the most common specialization mistake: choosing a specialist based on primary-task benchmarks without testing what it costs everywhere else.

---

## Specialization Evaluation Harness

> **📌 Use this template before committing to any specialized model.**
>
> The Decision Framework above tells you WHAT to decide. This harness tells you HOW to test it. Run this protocol for every candidate model before deploying it as your primary model.

### The 3-Step Test Protocol

**Step 1: Primary Task Test (3 tasks minimum)**

Run at least 3 representative tasks from your primary workload. These should be real tasks, not synthetic benchmarks. Score pass/fail on each.

| Task | Description | Pass/Fail | Notes |
|------|------------|-----------|-------|
| Primary 1 | [Your actual task] | | |
| Primary 2 | [Your actual task] | | |
| Primary 3 | [Your actual task] | | |

**Step 2: Tax Audit (2 tasks minimum)**

Run at least 2 tasks from your secondary workload – the things you also need the model to handle, but less frequently. This measures the specialization tax for your specific usage.

| Task | Description | Pass/Fail | Quality vs. General Model | Notes |
|------|------------|-----------|--------------------------|-------|
| Secondary 1 | [Your actual task] | | Better / Same / Worse | |
| Secondary 2 | [Your actual task] | | Better / Same / Worse | |

If "Worse" on secondary tasks: is the degradation acceptable? If not, consider a less extreme specialist or multi-model routing.

**Step 3: Adversarial Test (1 task minimum)**

Run 1 task designed to pressure the model's weaknesses. The goal is to find the failure boundary, not to confirm success.

| Test Type | Example | Result |
|-----------|---------|--------|
| Hallucination pressure | Ask about a topic adjacent to the specialization where the model might fabricate. For a code model: ask about an obscure API that may not exist. For a RAG model: provide contradictory documents. | |

### Reading the Results

- **All primary tasks pass + secondary degradation acceptable + adversarial test reveals known (not surprising) weaknesses:** → Deploy the specialist.
- **Primary tasks pass but secondary degradation is severe:** → Consider a less extreme specialist or multi-model routing.
- **Primary tasks fail:** → The model is not specialized enough for your task, or the task requires capabilities beyond this specialization axis. Re-evaluate.
- **Adversarial test reveals unexpected failure modes:** → The model may have training gaps in your domain. Proceed with caution and additional testing.

---

## Section Summary

Specialization is the axis that determines how relevant a model is for your specific task domain. It operates through training data composition – what the model has seen determines what it knows.

**The hierarchy of decisions for this axis:**

1. **Start general** unless you have a clear, dominant workload that demands specialization (3C.1)
2. **Code is the most impactful specialization** for most technical operators (3C.2)
3. **Agent capability is the hardest to verify** and the most overpromised (3C.3)
4. **RAG optimization is often assumed but rarely trained** – don't confuse long context with retrieval discipline (3C.4)
5. **Multilingual capability is invisible until you need it** – and then it is critical (3C.6)
6. **Domain specialization is a later optimization**, not a starting point (3C.10)
7. **Always test the tax** on your secondary tasks before committing to a specialist

**Next section:** 3D (Numeric Precision) – at what fidelity the model runs. The final axis of the 4D model space.

---

*Section Status: v0.3 – Reference Update*
*File: LIFM_Part_I_Section_3C_Specialization.md*
