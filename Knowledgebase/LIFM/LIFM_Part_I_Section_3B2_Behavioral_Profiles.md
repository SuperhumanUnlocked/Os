# LIFM Part I – Section 3B.2: Behavioral Profiles
## "What the Training Produces — Profiles, Capabilities & Deployment"

> **3B Series — Training Paradigm: "How the Model Was Shaped"**
> [3B.1 Training Methods](LIFM_Part_I_Section_3B1_Training_Methods.md) · [3B.2 Behavioral Profiles](LIFM_Part_I_Section_3B2_Behavioral_Profiles.md) · [3B.3 Safety & Anti-Alignment](LIFM_Part_I_Section_3B3_Safety_and_Anti_Alignment.md)
> Evidence Levels for Training Claims → 3B.1, Preamble

> **Last verified:** 2026-02-18
> **Verification scope:** Reasoning model pipelines, tool-use integration, model training stacks, Qwen3 RL algorithm verification, combined training profiles
> **Version:** v1.0.2
>
> **Changelog:**
> - v1.0.2 – Split from single file into 3B series (Training Methods / Behavioral Profiles / Safety & Anti-Alignment). Consolidation pass: ~490 words removed, zero content deletion. 3B.6 tables replaced with Dual-Table Schema v0.2 (Table A: Paradigm Reference Models, Table B: Spark-Deployable Training Profiles).
> - v1.0.1 – GSPO→GRPO correction: Qwen3 TR §4 documents GRPO as its RL algorithm, not GSPO. Corrected in 3B.2.4, 3B.3.2, 3B.6 reference table, and operator decision matrix. GSPO/SAPO retained as documented research contributions with corrected attribution.
> - v1.0 – Full rewrite from 1B v0.2. New 4-paradigm taxonomy (SFT / Preference / RL / RLVR). RLVR as prominent subsection. Reasoning taxonomy updated to 3 categories (Distill / RL-only / Hybrid). Tool-use reframed as capability layer. All model examples replaced (Feb 2026). Synthetic data integrated as structural shift. Test-time compute scaling added. Reviews: ChatGPT (structural sharpening, operator hooks, verification flags), Gemini (RLVR placement, redundancy fixes, prompt-template trap).

---

## 3B.3 🔴 Reasoning-Tuned Models

> **Scope:** How reasoning-tuned models differ from standard instruct models, what makes them "think," and what it costs the operator. This section focuses on behavioral profiles and operator impact — the training methods that produce these profiles (SFT, RLVR, RL) are covered in 3B.2 (→ 3B.1 file).
>
> **Structural note:** Reasoning-Tuned is NOT a fifth training paradigm. It is a **behavioral profile** — a result created by combining multiple paradigms (typically SFT distillation + preference optimization + RLVR). The paradigms are the ingredients (3B.2, → 3B.1 file); this section describes what those ingredients produce.
>
> **Critical distinction:** RLVR can exist without visible Chain-of-Thought (e.g., a math model trained with verifiable rewards that outputs only the answer), and Chain-of-Thought can exist without RLVR (e.g., a model prompted or SFT-trained to "think step by step"). RLVR is a signal source (3B.2.5, → 3B.1 file). Reasoning is a behavioral profile (this section). They are correlated but not identical.

### 3B.3.1 — What "Reasoning-Tuned" Means

Standard instruct models generate responses directly: prompt in, answer out. Reasoning-tuned models are trained to externalize their thinking process — producing intermediate reasoning steps before arriving at an answer.

This is not just "writing out loud." Reasoning-tuned models are specifically trained (via RL, typically with verifiable rewards) to improve answer accuracy by decomposing problems, checking intermediate steps, and revising their approach when they detect errors.

**The fundamental trade-off:** Reasoning training optimizes accuracy, not throughput. Every improvement in answer quality comes at the cost of more tokens, more latency, and more context pressure. There is no "free thinking."

**What Test-Time Compute means (and what it doesn't):** The concept of Test-Time Compute (TTC) scaling — more inference steps increase success probability — is central to reasoning-tuned models. But TTC is NOT the same as longer CoT (which is just output length), beam search (a sampling strategy applied at decoding time), or speculative decoding (a runtime optimization for generation speed, → 3A.1.4). TTC specifically means that the model was trained to materially improve its answers when allowed more thinking steps. The training creates a genuine relationship between compute budget and answer quality, not just more words.

> **📌 How RLVR Actually Learns: Not All Tokens Are Equal**
>
> RLVR gains are not distributed uniformly across reasoning chains. In experiments on Qwen3-8B/14B/32B, only ~20% of Chain-of-Thought tokens were high-entropy "forking tokens" — critical decision points where the model chooses between reasoning trajectories. The remaining ~80% were low-entropy linguistic connectors ("therefore," "next," "we know that") that carry little learning signal. When GRPO policy updates were restricted to high-entropy tokens only, Qwen3-32B gained +7.71 on AIME'24 and +11.04 on AIME'25 vs. full-gradient RLVR. Training on only the bottom 80% low-entropy tokens produced marked decline in reasoning performance. **(A – NeurIPS 2025, arXiv 2506.01939)**
>
> The mechanism: RLVR's reward signal is sparse and correctness-linked. Distributing gradient updates uniformly across all tokens dilutes that signal into linguistic scaffolding that carries no decision information. Concentrating updates at decision-boundary tokens — where trajectory choice actually occurs — preserves reward signal density.
>
> This is a training insight, not an operator action item — but it explains why reasoning models change behavior at pivotal logical steps rather than uniformly across all tokens.

### 3B.3.2 — Taxonomy of Reasoning Training (Updated)

The 2024 taxonomy of "Distilled CoT vs. RL-Based Reasoning" no longer holds. Modern reasoning models are overwhelmingly hybrids:

| Category | Description | 2026 Status |
|----------|-------------|-------------|
| **(A) Distillation-Only** | SFT on teacher reasoning traces. Model imitates reasoning format. | Rare. Mostly small or edge models where RL compute is unavailable. |
| **(B) RL-Only** | Pure RL discovery of reasoning from base model (no teacher traces). | Research interest (DeepSeek-R1-Zero). Not used for production models. |
| **(C) Hybrid CoT + RLVR/RLHF** | Cold-start SFT on teacher traces → RLVR refinement → optional self-play. | **The standard 2026 recipe.** Almost all deployed reasoning models use this. |

The hybrid approach works because each stage contributes something the others cannot. Distillation provides a strong starting point (the model knows what reasoning "looks like"). RLVR then pushes the model beyond imitation — it learns to actually reason, not just mimic reasoning patterns. The student can surpass the teacher's capabilities because RLVR rewards correct answers, not teacher-similarity.

**Concrete hybrid recipes:**

**DeepSeek-R1:** Started with R1-Zero (pure RL with GRPO + verifiable rewards on math/logic/code — a category B experiment). Then SFT on synthetic reasoning data generated by R1-Zero. Then rejection-sampling SFT on mixed reasoning and general prompts (~800K samples). Finally, a second RL stage combining verifiable reasoning rewards with preference models for helpfulness and safety. **(A – From source: DeepSeek-R1 Technical Report, arXiv 2501.12948)**

**Phi-4-Reasoning:** Stage 1–2: large-scale CoT distillation from o3-mini (1.4M+ prompts with explicit `<think>` markers). Stage 3: rollout preference learning (rollout DPO). Stage 4: RL with verifiable rewards for math via GRPO. **(A – From source: Phi-4-Reasoning Technical Report, Microsoft Research; arXiv 2504.21233)**

**Qwen3 Thinking models:** Stage 1: Long-CoT cold start (SFT on synthetic long reasoning traces, including thinking vs. non-thinking modes). Stage 2: Reasoning RL with GRPO, mixing verifiable rewards for math/code and preference rewards for general tasks. Stage 3: Thinking-mode fusion and token-budget training (explicit training for test-time compute scaling). **(A – From source: Qwen3 Technical Report §4, arXiv 2505.09388)**

> **📌 Operator Detection Checklist: "What kind of reasoning model is this?"**
>
> Model cards for reasoning models are often incomplete. Use these indicators:
>
> - Mentions "verifiable reward," "execution feedback," "unit test RL" → **RLVR/Hybrid likely**
> - Mentions "distilled reasoning traces," "teacher model," "CoT SFT" → **Distilled or Hybrid**
> - Mentions "pure RL," "zero cold-start," "reward-only training" → **RL-only (probably research)**
> - Mentions none of the above but says "reasoning" → **Assume standard instruct with prompt-CoT, not a reasoning-tuned model**

### 3B.3.3 — Causality: What Changes When You Use a Reasoning-Tuned Model?

**Output gets longer.** Reasoning-tuned models produce thinking tokens before the answer — visible (in a `<think>` block) or hidden by the serving engine, but always generated and always consuming resources.

**Latency increases.** A question a standard instruct model answers in 50 tokens might produce 500+ from a reasoning model. This directly impacts time-to-first-useful-token and total response time.

**Accuracy improves — on complex tasks.** Logical reasoning, math, multi-step analysis, and code debugging show measurable improvements over standard instruct models. **(A – From source: DeepSeek-R1 Technical Report; Phi-4-Reasoning Technical Report — math and code benchmarks)**

**Simple tasks get worse.** Asking a reasoning model "What is the capital of France?" may produce hundreds of thinking tokens before answering "Paris." No benefit for factual recall or simple instructions. **(Rule-of-thumb)**

**Context window pressure.** Thinking tokens consume the same context window as any other tokens. A model using 2,000 thinking tokens per response in multi-turn conversation exhausts its context window significantly faster. → Cross-reference: 3A.2 (Context Window, KV Cache).

**Thinking token efficiency is improving.** First-generation models (DeepSeek-R1-Zero) were notoriously verbose. Second-generation models use length penalties, frugal reasoning rewards, and thinking-budget training to deliver comparable accuracy with shorter traces. **(B – From source: Multiple; Qwen3 Technical Report describes thinking budget training)**

### 3B.3.4 — Test-Time Compute Scaling & Token Budgets

Test-Time Compute scaling is not a separate training paradigm — it uses the same signal sources (correctness, preferences) described in 3B.2 (→ 3B.1 file). But it represents a distinct **training-paradigm coupling**: these models are explicitly trained so that additional inference-time computation produces better answers, not just longer ones.

**Named techniques:**

**Budget Forcing** (Stanford, s1-32B): A decoding intervention that controls minimum and maximum thinking tokens. To extend reasoning, the technique appends "Wait" tokens to force the model to continue reflecting when it attempts to conclude. To enforce termination, it appends an end-of-thinking delimiter to shift the model to final answer generation. The s1-32B model demonstrated that budget forcing with just 1,000 carefully curated training examples could achieve competitive reasoning performance. **(A – From source: Stanford s1 paper)**

**TALE-PT** (Token-Budget-Aware LLM Reasoning, post-training): Trains models to internalize token budgets so they can reason effectively under explicit budget constraints. The model learns to compress reasoning when given a small budget and expand it when given more room. **(A – From source: arXiv 2412.18547)**

**Qwen3 Thinking Budgets:** The Qwen3 pipeline includes explicit training for thinking vs. non-thinking modes and conditioning on a token budget. Users can set `thinking_budget` via the API, and the model was trained to operate under different budgets — adjusting reasoning depth accordingly. **(A – From source: Qwen3 Technical Report, arXiv 2505.09388; Qwen3 GitHub discussions)**

**Behavioral markers of TTC-trained models:** The use of "Wait," "Hold on," or "Alternatively" within reasoning traces indicates the model is double-checking its logic — a behavior that emerges from RL training where self-correction improves final-answer accuracy. A consistent increase in accuracy as the thinking budget increases (rather than flat performance regardless of budget) is the clearest indicator that a model genuinely benefits from additional test-time compute.

**Operator decision logic:** Use thinking mode when the cost of failure exceeds the cost of latency. For time-sensitive simple queries, disable thinking or use a non-thinking variant. For high-stakes analytical tasks — debugging complex code, legal document analysis, mathematical proofs — the latency trade-off is justified.

---

## 3B.4 🔴 Tool-Use-Tuned (Capability Layer)

> **Scope:** What makes a model capable of reliable tool use, how tool-use training has evolved, and what to look for when selecting a model for tool-calling workflows. Does NOT cover API configuration or runtime setup (that's Section 8). Does NOT cover multi-step agent planning as a training target (that's 3C.3).

### The Structural Shift: Absorption into Instruct

In 2023–24, tool-use was frequently treated as a separate fine-tuning stage — a discrete post-training step where the model learned to emit function calls. By 2026, this has changed. For frontier models (Llama 4, Qwen3, Gemma 3), tool-use capability is absorbed into the general instruct and RL pipeline, appearing as a native capability rather than an external plug-in.

**Evidence:** Llama 4 documentation describes function calling support as part of the general post-training pipeline — SFT → RL → DPO with mixed capability prompts — without listing a separate "tool-use stage." **(B – From source: Llama 4 documentation, Together AI; developer.puter.com)** Qwen3 models integrate tool-use into their RL training with self-evolving synthetic workflows and verifiable rewards, as part of the overall post-training stack. **(A – From source: arXiv 2601.22607; Qwen3 Technical Report)**

**Specialized models still have extra tool-use training.** Qwen3-Coder uses agentic RL in large-scale simulated development environments, specifically targeting multi-step tool use with Reinforcement Learning from Execution Feedback (RLEF). **(B – From source: InfoQ Qwen3-Coder release)** Math-specialized models like Qwen 2.5-Math include tool-integrated reasoning as part of their self-improvement pipeline. **(B – From source: qwen-ai.chat)**

**Reframed for operators:** Do not ask "Was this model tool-use-tuned?" as a binary question. Instead ask: "At what level was tool-use integrated into this model's training?"

### "Thinking in Tool-Use"

A notable 2025–26 development: reasoning models like Qwen3 Thinking integrate tool-use directly into their internal reasoning traces. Instead of outputting a separate JSON tool call in a dedicated turn, the model deliberates within its `<think>` block, realizes it needs more information, and invokes a tool (search, memory, code interpreter) mid-thought. The reasoning state persists across the tool call — the model remembers what it was thinking about before the tool returned results.

This significantly increases reliability for complex agentic workflows because the model maintains context across tool interactions rather than resetting its reasoning at each turn.

### Format Dependency

Tool-use reliability depends on the SFT format contract (→ 3B.2.2, in 3B.1 file). Models themselves have become more tolerant of minor template variations in 2026, but **API parsers are not.** The inference engine's OpenAI-compatible API parser will reject malformed tool calls regardless of the model's flexibility. The binding constraint is the engine's parser, not the model.

→ Cross-reference: 7B.2 (Prompt Templates), 8.2 (Function Calling).

### Tool-Use Reliability Tiers

| Tier | Training Approach | Eval Criterion | Example |
|------|------------------|----------------|---------|
| **High (Agentic)** | Long-horizon RL + RLEF in simulated environments | Multi-step tool chains with state retention. Metric: N-step completion rate. | Qwen3-Coder |
| **Medium (Function Calling)** | Tool-use integrated into SFT + DPO pipeline | Schema compliance on single-call tasks. Metric: JSON/schema accuracy rate. | Llama 4 Maverick, Qwen3 Instruct |
| **Experimental** | Standard SFT only, no tool-specific training | Tool hallucination rate. Metric: invalid args, wrong tool selection, fabricated tools. | Base models with prompt-based tool use |

### Readiness Checklist (Updated)

A model is tool-use-ready ONLY if all four conditions are met:

1. It was trained on tool-call examples or RL with tool interactions (check model card / tech report)
2. The prompt template is compatible — still important, but 2026 models are more tolerant of minor mismatches
3. The engine supports or enforces schema correctness (check runtime)
4. You tested multi-tool + error recovery scenarios (check your own evidence)

Missing any one of these will produce unreliable tool behavior in production.

### ⚠️ Common Traps

| Trap | Reality |
|------|---------|
| "Any instruct model can use tools" | Can generate JSON ≠ can reliably call tools. The difference becomes clear with multi-tool scenarios, parallel calls, and error recovery. |
| "Tool use is a solved problem in 2026" | Much improved, but format sensitivity and multi-step planning failures still exist. Test before trusting. |
| "I tested one simple tool call → production-ready" | Simple single-tool calls often work even without specific training. Reliability shows up at multi-tool, optional-tool, and edge cases. |
| "Reasoning models are automatically good at tool use" | Reasoning and tool use are independent capabilities. A model can be excellent at reasoning but mediocre at structured tool output. Check both separately. |

---

## 3B.6 🟡 Combined Training Profiles (Real Models Stack Multiple Paradigms)

> **Scope:** Synthesizes 3B.1–3B.5 by showing that real models combine multiple training stages. Provides a practical framework for reading model cards and comparing training profiles.

### The Stack

Every instruct model is a stack of training stages applied sequentially. Understanding this stack helps you read model cards, predict behavior, and compare models:

```
Pretraining → SFT/Distillation → Preference Optimization → [RL from Preferences] → [RLVR] → [Safety] → Released
```

### Table A — Paradigm Reference Models (2026 Landscape)

> Each row illustrates a structurally distinct training methodology. These are not deployment recommendations. Models are selected because they cleanly exemplify a paradigm, regardless of whether they fit on the DGX Spark.

| Model | Arch Type | Training Stack | Key Paradigm | Evidence | Source |
|-------|-----------|---------------|--------------|----------|--------|
| **Llama 4 Maverick** (17B/400B+) | MoE | Pre → SFT(multimodal synthetic) → co-distill from Behemoth → lightweight DPO | **Co-distillation** — frontier teacher compresses into smaller MoE | A | arXiv 2601.11659 |
| **Qwen3-30B-A3B** (3B/30B) | MoE | Pre → SFT(long-CoT cold start) → GRPO(token-level) → thinking-budget training | **4-stage thinking pipeline** — GRPO + budget-controlled reasoning in tiny MoE | A | arXiv 2505.09388 |
| **DeepSeek-R1** (37B/671B) | MoE+MLA | Pre → R1-Zero(pure RL) → SFT(synthetic CoT) → RL(mixed rewards) | **RLVR-first reasoning** — R1-Zero demonstrated emergent CoT from pure RL | A | arXiv 2501.12948 |
| **DeepSeek-V3.2** (37B/671B) | MoE+MLA+DSA | Pre → specialist distill → unified RL(GRPO) with verifiable + agent rewards | **Unified RL** — reasoning, agency, and alignment merged in single RL stage | B | arXiv 2512.02556 |
| **Phi-4-Reasoning** (14B) | Dense | Pre → SFT(1.4M o3-mini traces) → rollout DPO → GRPO(math verifiable) | **High-ratio distillation** — frontier reasoning compressed into 14B dense | A | Microsoft Research |
| **Gemma 3-27B** (27B) | Dense | Pre → distillation + curriculum SFT → DPO → model merging | **Distillation + model merging** — balanced recipe without dedicated RL stage | A/B | arXiv 2503.19786 |

### Table B — Spark-Deployable Training Profiles (128GB Unified Memory)

> Every row is a real deployment candidate for the DGX Spark. Training profiles are summarized for operational awareness, not paradigm illustration. If you need to understand *why* a training method matters, follow the paradigm cross-reference to Table A.
>
> Table B may contain deployment variants of paradigms illustrated in Table A (e.g., Dense vs. MoE variants within the same training family). Architecture choice is orthogonal to training paradigm — this reinforces the 3A × 3B separation.
>
> ¹ Safety appears in Table B as an **operational flag** (what behavior to expect at deployment), not as a training paradigm. The mechanisms behind safety training are covered in 3B.5 (→ 3B.3 file).

| Model | Arch | Quant | Training Profile | Disclosure | Reasoning | Safety¹ | Spark Val. | Deployment Notes | Paradigm Ref |
|-------|------|-------|-----------------|------------|-----------|---------|------------|-----------------|-------------|
| **Qwen3-32B** | Dense | FP8 / NVFP4 | Pre→SFT(long-CoT)→GRPO→budget training | A | Toggle (thinking mode + budget) | Standard (RLHF/RLAIF) | Not tested | Dense variant of Qwen3 family; both engines supported | → Qwen3 thinking pipeline (Table A) |
| **DeepSeek-R1-Distill-Llama-70B** | Dense | NVFP4 | Distilled from R1 671B: SFT on reasoning traces | A | RLVR-based (inherited) | Light | Not tested | Distilled, not full R1 pipeline; 70B requires NVFP4 | → RLVR-first reasoning (Table A) |
| **Llama 3.3-70B-Instruct** | Dense | NVFP4 | Pre→SFT→DPO; no documented RLVR | A/B | None | Standard (Meta safety) | Not tested | Mature, well-tested ecosystem; no reasoning mode | — |
| **Llama 4 Scout** (17B/109B) | MoE | FP8 / NVFP4 | D – Architecture disclosed; post-training undisclosed | D | Unknown | Standard (Meta safety) | Not tested | 16 experts; iRoPE long-context; training pipeline undisclosed | → Co-distillation (Table A) |
| **Gemma 3-27B-IT** | Dense | FP8 / NVFP4 | Pre→Distill→DPO→Merge | A/B | None | Standard (Google safety) | Not tested | Interleaved attention; unique KV cache profile (→3A) | → Distill+Merge (Table A) |
| **Dolphin 3.0 R1 Mistral 24B** | Dense | FP8 / NVFP4 | SFT on ~800K reasoning traces; no documented RL/DPO | B | None (CoT via prompting) | Removed (by design) | Not tested | Teacher: Not disclosed (D); dataset "Dolphin-R1"; uncensored | — |
| **DeepHermes-3 24B** | Dense | FP8 / INT4(GGUF) (⏳) | SFT distillation (R1-style); dual-mode training | B | Toggle (⟨think⟩ via system prompt) | Light (alignment-light) | Not tested | NVFP4 availability unverified; reasoning toggle via system prompt | — |

### How to Read Any Model Card (2026 Checklist)

When evaluating a new model, check these questions in order:

1. **Base or Instruct?** If base, stop here unless you're fine-tuning (3B.1, → 3B.1 file).
2. **What instruct method?** SFT-only, or SFT + preference optimization? Model cards that say "instruct" without specifying are often SFT-only (3B.2, → 3B.1 file).
3. **RLVR stage?** Look for "verifiable reward," "execution feedback," "math RL," "unit test reward." If present, the model was trained for correctness, not just preference alignment (3B.2.5, → 3B.1 file).
4. **Reasoning trained?** Look for "thinking mode," "CoT training," "reasoning RL," `<think>` blocks. If present, expect longer output, higher accuracy on complex tasks, and TTC scaling behavior (3B.3).
5. **Tool-use level?** Integrated into general training (most frontier models) or explicitly separate (coding/agentic specialists)? (3B.4)
6. **Safety level?** Official lab release = safety-trained. Community variant = check for "uncensored" or "abliterated." (3B.5, → 3B.3 file)
7. **Synthetic data transparency?** Is the teacher model identified? "Distilled from o3-mini" vs. "distilled from unknown teacher" are different confidence levels (3B.2.2, → 3B.1 file).
8. **Thinking mode support?** Does the model support `<think>` blocks and thinking_budget? If yes, it was trained for TTC scaling (3B.3.4).

If the model card doesn't answer these questions, you are working with Evidence Level D (Unknown). That doesn't mean the model is bad — it means you need to test the specific capability yourself before relying on it.

### Operator Decision Matrix

| If you need... | Choose a model trained with... | 2026 Example | Why |
|---|---|---|---|
| Creative writing / brand voice | DPO with high-quality preference data | Llama 4 Maverick Instruct | Preference optimization preserves stylistic nuance |
| Mathematical proofs / formal reasoning | RLVR + Thinking Mode | Qwen3-235B Thinking, Phi-4-Reasoning | Verifiable reward optimizes for correctness over style |
| Long-horizon agentic tasks | Integrated RL + RLEF | DeepSeek-V3.2, Qwen3-Coder | Reasoning + tool-use in unified RL stage |
| Large codebase RAG (long context) | Context-extended training + iRoPE | Llama 4 Scout (10M context) | iRoPE enables 10M context; instruct-tuned for long-context generalization |
| Cost-effective edge deployment | Cascade/co-distillation | Phi-4-Reasoning, Ministral 3 | High intelligence-per-parameter via distillation |
| General-purpose assistant | Balanced SFT + DPO + light RL | Qwen3-30B-A3B Instruct, Gemma 3-27B-IT | Broad coverage without reasoning overhead |

---

## Section Summary: What Training Paradigm Means for Your Decisions

Training Paradigm is the axis that determines **whether a model cooperates with your workflow.** Architecture (3A) determines whether it fits in memory and how fast it runs. Training determines whether it does what you need.

**The decision cascade:**

1. **Base vs. Instruct** — eliminates base models for task-based use (3B.1, → 3B.1 file)
2. **Post-training quality** — separates robust models from shallow instruction-followers (3B.2, → 3B.1 file)
3. **RLVR presence** — determines whether correctness-critical tasks are viable (3B.2.5, → 3B.1 file)
4. **Reasoning capability** — determines whether complex analytical tasks are viable, and at what latency cost (3B.3)
5. **Tool-use reliability** — determines whether agentic and structured-output workflows are viable (3B.4)
6. **Safety level** — determines whether the model cooperates with your specific tasks or over-refuses (3B.5, → 3B.3 file)

These are orthogonal to architecture. A 14B dense model with excellent RLVR training (Phi-4-Reasoning) may outperform a 400B+ MoE model without it — for reasoning tasks. Size is not a substitute for the right training.

**Next section:** 3C (Specialization) — what the model was trained ON. Training Paradigm (3B) is about the method. Specialization (3C) is about the data domain. Both shape the model, but through different mechanisms.

---

*Section Status: v1.0.2*
*File: LIFM_Part_I_Section_3B2_Behavioral_Profiles.md*
