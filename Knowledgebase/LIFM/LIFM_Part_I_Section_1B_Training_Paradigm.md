# LIFM Part I – Section 1B: Training Paradigm
## "How the Model Was SHAPED"

> **Version:** v0.2 – Post-Review
> **Status:** Complete
> **File:** `LIFM_Part_I_Section_1B_Training_Paradigm.md`
>
> **Changelog:**
> - v0.1 – Initial content (Claude), incorporating ChatGPT + Gemini concept review feedback
> - v0.2 – Post-review fixes: "Instruct ≠ aligned" clarification (ChatGPT), Operator Reality Check box (ChatGPT), "Accuracy not Throughput" warning (ChatGPT), Tool-Use Readiness Checklist (ChatGPT), Safety governance framing (ChatGPT). Gemini approved without changes.

---

## What This Section Covers

Section 1A explained how a model computes – its architecture, attention mechanism, and memory layout. That tells you what the model IS.

This section explains how the model was shaped after pretraining – the training methods that turn a raw text predictor into something that follows instructions, reasons through problems, or calls tools. That tells you what the model WANTS TO DO.

The key insight: **Training Paradigm does not change the model's memory footprint.** A base model and its instruct variant use the same architecture, the same KV cache, the same VRAM. But they behave completely differently. Training Paradigm is the cheapest dimension to get wrong – and the most consequential for whether the model is actually useful for your task.

| Section | Answers | Metaphor |
|---------|---------|----------|
| 1A (Architecture) | How it COMPUTES | Body type & nervous system |
| **1B (Training Paradigm)** | **How it was SHAPED** | **Education & personality** |
| 1C (Specialization) | What it was TRAINED ON | Major / field of study |
| 1D (Numeric Precision) | At what FIDELITY it runs | Signal clarity |

**Narrative arc:** This section follows a progression from raw to refined. Each training stage is a layer on top of the previous one. A reasoning model still has instruction tuning underneath. A tool-use model still has preference optimization underneath. Real models are stacks, not single paradigms – and Section 1B.6 ties them together.

---

## Evidence Levels for Training Claims

> ⚠️ **Read this before anything else in 1B.**
>
> Training information on model cards is often incomplete, vague, or marketing-flavored. Labs rarely disclose full training pipelines. Community models may claim methods without evidence. This section uses the following evidence levels for every training claim:
>
> | Level | Label | Meaning |
> |-------|-------|---------|
> | **A** | **Verified** | Model card or technical paper explicitly states it |
> | **B** | **Reported** | Credible secondary source, cited |
> | **C** | **Inferred** | Deduced from observed behavior; labeled as inference |
> | **D** | **Unknown** | No reliable evidence available |
>
> **Rule:** This section never presents B, C, or D claims as if they were A. Every training claim is tagged with its evidence level. When 1B.6 builds combined training profiles, the same rigor applies.
>
> This extends the Numeric Claim Tagging Rule (which covers numbers) to qualitative training claims (which cover methods). Both exist because "sounds right" is not evidence.

---

## 1B.1 🔴 Base vs. Instruct – The Fundamental Behavioral Split

> **Scope:** What base and instruct models ARE, how they differ in behavior, and why this is the first filter in model selection. Does NOT explain the methods used to create instruct models (that's 1B.2). Does NOT cover prompt template specifics (that's 5B.2).

### The Split

A **base model** is the direct output of pretraining: a next-token predictor trained on massive text corpora. It has learned language, facts, reasoning patterns, and code – but it has not learned to follow instructions. When you type "Summarize this article:", a base model may continue your sentence rather than summarize anything. It completes text; it does not obey commands.

An **instruct model** is the same architecture, trained further on instruction-response pairs and preference data. It has learned to interpret prompts as tasks and generate structured responses. When you type "Summarize this article:", it attempts to produce a summary.

Here is what the difference looks like in practice:

```
Prompt: "The capital of France is"

Base model output:    "one of the most visited cities in the world, attracting
                       millions of tourists annually to its iconic landmarks..."

Instruct model output: "Paris."
```

The base model continues the text. The instruct model answers the question. Same architecture, same parameter count, same VRAM requirement – completely different behavior.

### Why This Is Your First Filter

Before you evaluate any model for a task, ask: **is this a base model or an instruct variant?**

For virtually all operational use cases – chat, coding assistance, tool calling, structured output, agentic workflows – you need an instruct model. Base models are relevant for:

- Creative text completion (writing in the style of existing text)
- Research into model behavior
- As a starting point for your own fine-tuning

If you are reading this manual to run models for practical tasks, you will almost always select an instruct variant. The rest of Section 1B explains the different ways instruct models are created and how those methods affect behavior.

**Important distinction:** Instruct ≠ aligned. An instruct model has learned to interpret prompts as tasks – that is task comprehension, not preference alignment or safety behavior. Alignment and safety are additional layers applied later (1B.2, 1B.5). Do not assume that "instruct" means "harmless" or "censored."

### Causality: What Changes When You Pick Base Instead of Instruct?

- **Instruction following:** Unreliable. The model may ignore your prompt structure entirely.
- **Prompt templates:** Base models do not reliably respond to instruction-style prompting. Chat templates and system prompts often have limited effect beyond superficial steering. **(This does not mean the runtime rejects them – it means the model was not trained to use them.)**
- **Structured output:** Near-impossible to get consistent JSON, XML, or formatted responses.
- **Multi-turn conversation:** No concept of "user" and "assistant" roles unless the training data happened to contain such patterns.
- **Tool calling:** Not viable. Requires instruction-following + format compliance that base models lack.

> **📌 Why Prompt Templates Matter Here**
>
> Instruct models are trained against specific prompt formats – ChatML, Llama-style, Qwen-style, Hermes-style, and others. The model "expects" a particular structure of roles, delimiters, and turn markers. Using the wrong template with an instruct model can make it appear uncooperative or incoherent – not because the training failed, but because the interface doesn't match what the model learned.
>
> This is not a configuration detail (that belongs in → 5B.2 Prompt Templates). It is a behavioral reality: **instruction-following depends on the prompt interface the model was trained against.** If a model seems inexplicably bad at following instructions, the first thing to check is whether the template matches.

### ⚠️ Common Traps

| Trap | Reality |
|------|---------|
| "Base models are smarter than instruct models because they have no alignment tax" | Base models avoid the potential quality reduction from alignment training, but they also lack instruction-following capability. For task-based use, instruct models outperform base models in nearly all practical scenarios. |
| "I can make a base model follow instructions with the right prompt" | Light prompting can produce superficially cooperative output, but it lacks robustness. The model will break format unpredictably, especially in multi-turn or structured output scenarios. |
| "Instruct is always strictly better" | Not for all purposes. Fine-tuners often prefer base models as starting points because instruct training can interfere with new behavioral patterns. For end-users running models for tasks, instruct is almost always the right choice. |

**Illustration:** Llama 3.1 70B exists as both Base and Instruct. Same 70B dense architecture, same GQA attention, same VRAM footprint. The difference is entirely in training – and it determines whether the model is usable for your workflow or not.

```mermaid
flowchart TD
    A["Are you fine-tuning<br/>the model yourself?"] -->|Yes| B["Start with Base"]
    A -->|No| C["Do you need the model<br/>to follow instructions?"]
    C -->|Yes| D["Use Instruct"]
    C -->|No| E["Are you doing<br/>text completion / creative writing<br/>in existing style?"]
    E -->|Yes| F["Base may work"]
    E -->|No| D

    style D fill:#2d6a4f,color:#fff
    style B fill:#457b9d,color:#fff
    style F fill:#457b9d,color:#fff
```

---

## 1B.2 🔴 Instruct-Tuned Variants (SFT, RLHF, DPO)

> **Scope:** The three major methods used to create instruct models. Explains WHAT each method optimizes and HOW it affects model behavior. Does NOT cover training implementation details, hyperparameters, or how to run these methods yourself. Cross-references: 1B.2a for alignment intensity, 1B.2b for optimization targets.

### The Training Pipeline

Instruct models are not created in a single step. The standard pipeline is a progression:

```mermaid
flowchart LR
    A["Pretraining<br/><i>Raw knowledge</i><br/>Next-token prediction<br/>on trillions of tokens"] --> B["SFT<br/><i>Format + compliance</i><br/>Supervised learning on<br/>instruction-response pairs"]
    B --> C["Preference Optimization<br/><i>Quality + alignment</i><br/>RLHF or DPO on<br/>human preference data"]
    C --> D["Released<br/>Instruct Model"]

    style A fill:#264653,color:#fff
    style B fill:#2a9d8f,color:#fff
    style C fill:#e9c46a,color:#000
    style D fill:#e76f51,color:#fff
```

Each stage adds a layer. Understanding what each layer contributes helps you read model cards and predict behavior.

### SFT – Supervised Fine-Tuning

**What it does:** Trains the model on curated (instruction, response) pairs. The model learns: "When a human writes X, the correct response looks like Y."

**What it adds to behavior:**
- Instruction following: the model learns to treat prompts as tasks
- Format compliance: structured responses, role adherence, consistent style
- Task competence: the model learns specific response patterns for common tasks (summarization, Q&A, code generation)

**What it cannot do:** SFT only learns from the examples it sees. It cannot learn implicit human preferences – the subtle difference between a "correct" answer and a "good" answer. If the training data contains verbose responses, the model learns to be verbose. If the data contains terse responses, the model learns to be terse. SFT has no mechanism to discover what humans prefer beyond what's explicitly demonstrated.

**Causality:** The quality of SFT data directly determines the quality of model behavior. A small, high-quality SFT dataset often produces better results than a large, noisy one. **(Rule-of-thumb)**

### RLHF – Reinforcement Learning from Human Feedback

**What it does:** After SFT, the model generates multiple responses to the same prompt. Human annotators rank these responses. A separate "reward model" is trained on these rankings. The main model is then optimized (via reinforcement learning) to produce responses that the reward model scores highly.

**What it adds to behavior:**
- Preference alignment: the model learns to produce responses that humans prefer, even when the preference is hard to articulate in explicit examples
- Nuanced quality: helpfulness, appropriate tone, avoiding harmful content, balancing detail with conciseness
- Generalization: the reward model can evaluate responses to prompts it hasn't seen, allowing the model to improve on novel tasks

**What it risks:** Reward hacking – the model learns to exploit patterns in the reward model rather than genuinely improving. This can manifest as overly verbose responses, excessive hedging, or sycophantic agreement with the user. **(From source: "Training language models to follow instructions with human feedback," Ouyang et al. 2022)**

**Historical note:** The GPT-3 → GPT-3.5 transition via RLHF was the "ChatGPT moment" that demonstrated how dramatically preference optimization can change a model's usability. **(Verified: OpenAI blog, November 2022)**

### DPO – Direct Preference Optimization

**What it does:** Achieves the same goal as RLHF – aligning the model with human preferences – but without training a separate reward model. Instead, the model is trained directly on pairs of (preferred response, rejected response). The training objective adjusts the model to increase the probability of preferred responses and decrease the probability of rejected ones.

**What it adds to behavior:** Functionally similar to RLHF – preference alignment, quality refinement, behavioral consistency.

**Why it matters for open-weight models:** DPO is simpler to implement, more stable during training, and requires less computational infrastructure than RLHF. Many recent open-weight releases report preference optimization using DPO or DPO-derived methods (ORPO, SimPO, KTO). RLHF remains common in closed-lab pipelines where the infrastructure investment is justified at scale. **(Rule-of-thumb)**

**What it does NOT mean:** DPO is not "RLHF-lite" or a cheap substitute. It is a different mathematical approach to the same optimization target. In practice, DPO-trained models can match or exceed RLHF-trained models on preference benchmarks, though results vary by dataset and model. **(From source: "Direct Preference Optimization," Rafailov et al. 2023)**

### Causality: What Changes Based on the Instruct Method?

| Factor | SFT Only | SFT + RLHF | SFT + DPO |
|--------|----------|------------|-----------|
| Instruction following | Good | Good | Good |
| Response quality nuance | Limited to training examples | Learned from preferences | Learned from preferences |
| Refusal behavior | Minimal (unless in SFT data) | Trained via reward signal | Trained via preference pairs |
| Risk of sycophancy | Low | Higher (reward hacking) | Moderate |
| Training complexity | Low | High (reward model + RL) | Moderate (preference pairs only) |

### ⚠️ Common Traps

| Trap | Reality |
|------|---------|
| "RLHF is always better than DPO" | Not established. DPO often matches RLHF quality with less training complexity. The method matters less than the quality of preference data. |
| "SFT is enough for production use" | For simple, well-defined tasks, SFT-only models can work well. For nuanced, open-ended interaction, preference optimization typically improves quality noticeably. |
| "More RLHF = better model" | Overoptimization is real. Excessive preference training can produce sycophantic, overly verbose, or excessively cautious models. |
| "I can tell which method was used from the output" | Usually not. The behavioral differences between RLHF and DPO are subtle. What matters more is the quality and composition of the training data used in each stage. |

> **Operator Reality Check**
>
> If you are getting bad answers from an instruct model, the cause is almost never "RLHF vs. DPO." It is almost always one of: (1) poor SFT data quality in the model's training, (2) wrong prompt template for the model, or (3) wrong expectations for what this model size and training profile can deliver. Diagnosing method choice before checking these three is wasted time.

---

## 1B.2a 🟡 Light-Instruct vs. Hard-Instruct (Alignment Spectrum)

Not all instruct models are tuned with the same intensity. The spectrum ranges from minimal instruction tuning to heavy alignment, and the position on this spectrum directly affects how the model behaves in practice.

**Light-Instruct:** Minimal SFT, little or no preference optimization. The model follows instructions but has few guardrails. It rarely refuses requests and has a more "raw" personality. Many community fine-tunes and models marketed as "uncensored" sit at this end of the spectrum.

**Hard-Instruct:** Intensive SFT + preference optimization + safety training. Strong refusal behavior, controlled output format, predictable but sometimes overly cautious responses. Official instruct releases from major labs typically sit at this end.

**Causality: What changes along the spectrum?**

| Factor | Light-Instruct | Hard-Instruct |
|--------|---------------|---------------|
| Refusal rate | Low | Higher (including false positives) |
| Format consistency | Variable | High |
| Creative flexibility | Higher | More constrained |
| Edge case safety | Lower | Higher |
| Suitability for agentic/tool workflows | Risky (unpredictable) | Better (reliable format compliance) |

**There is no universally "correct" position on this spectrum.** For agentic and tool-use workflows, you typically want moderate alignment – reliable enough to follow structured protocols, flexible enough not to refuse legitimate operations. For creative writing, lighter alignment may produce more interesting output. For customer-facing applications, heavier alignment reduces risk.

**A note on "context distillation":** Some models exhibit strong default behaviors (tone, style, refusal patterns) even without explicit system prompts. This may indicate that behavioral patterns were reinforced during training to the point where they are partially "baked in" rather than prompt-dependent. This is difficult to verify from outside the lab. **(Evidence Level: C – Inferred from observed behavior across multiple model families)**

---

## 1B.2b 🟡 Chat-Instruct vs. Coding-Instruct (Optimization Target)

Even within the "instruct" category, models can be optimized for different task domains during the instruction-tuning phase. The most common split is between general chat and code generation.

**Chat-Instruct:** Optimized for natural language conversation, multi-turn dialogue, broad task coverage. The training data emphasizes helpfulness across diverse topics.

**Coding-Instruct:** Additional SFT on code-specific data (code completion, debugging, explanation, generation). Often evaluated against code benchmarks (HumanEval, MBPP) during training. May use code-specific preference data.

**Illustration:** Qwen 2.5 32B Instruct vs. Qwen 2.5 Coder 32B Instruct. Same base architecture, same parameter count, same VRAM. Different training focus – and noticeably different behavior.

**Causality: What happens if you use a Coding-Instruct model for general chat?**

- Responses tend to be shorter and more technical
- Less conversational scaffolding (no "Great question!" or context-setting)
- Can struggle with nuanced, open-ended tasks that require extended reasoning in natural language
- May default to code-style formatting even when plain text is more appropriate

**Practical decision:** If more than half your tasks involve code, a Coding-Instruct variant is likely worth the trade-off. If your workload is mixed, a Chat-Instruct model (which still handles code, just less specialized) is usually the safer choice. For dedicated coding pipelines alongside a general assistant, consider running both variants.

**Scope boundary:** This subsection explains that the instruct-tuning PROCESS can target different objectives. Section 1C (Specialization) explains what TRAINING DATA domains shaped the model's knowledge. The overlap is real – a "Coder" model is both coding-instruct-tuned (method, here) and code-specialized (data domain, 1C). Cross-reference, don't duplicate.

---

## 1B.3 🔴 Reasoning-Tuned (Chain-of-Thought, Scratchpads, Logic Training)

> **Scope:** How reasoning-tuned models differ from standard instruct models, what makes them "think," and what it costs the operator. Does NOT cover specific benchmark scores (that's Part II) or reasoning prompt engineering techniques (that's Section 8).

### What "Reasoning-Tuned" Means

Standard instruct models generate responses directly: prompt in, answer out. Reasoning-tuned models are trained to externalize their thinking process – producing intermediate reasoning steps before arriving at an answer.

This is not just "writing out loud." Reasoning-tuned models are specifically trained (or optimized via RL) to improve answer accuracy by decomposing problems, checking intermediate steps, and revising their approach when they detect errors.

### Two Approaches, Different Trade-offs

There are two fundamentally different ways to create reasoning-tuned models, and they produce different operational characteristics:

**Approach 1: Distilled Chain-of-Thought**

The model is trained via SFT on reasoning traces – typically generated by a stronger model. It learns to imitate the format and structure of step-by-step reasoning.

**Approach 2: RL-Based Reasoning**

The model is trained via reinforcement learning, where rewards are given for correct final answers. The model discovers reasoning strategies on its own rather than imitating them. It learns that "thinking before answering" leads to higher rewards.

**Operator-Level Comparison:**

| Factor | Distilled CoT | RL-Based Reasoning |
|--------|--------------|-------------------|
| How it reasons | Imitates reasoning patterns from training data | Develops reasoning strategies through trial and reward |
| Typical output | Structured, predictable thinking format | Can be longer, more exploratory, sometimes recursive |
| Strengths | Efficient, consistent format, lower token overhead | More robust on novel problems, better at self-correction |
| Typical failure mode | Fragile on problems outside training distribution – may produce confident but wrong reasoning chains | Can generate excessive thinking tokens, circular reasoning, or unexpected verbosity |
| Operational cost | Moderate token overhead | High token overhead (thinking tokens can exceed answer length significantly) |
| Example models | DeepSeek-R1-Distill variants **(Verified: DeepSeek technical report, Jan 2025)** | DeepSeek-R1 (full), QwQ **(Verified: DeepSeek technical report; Qwen blog)** |

### Causality: What Changes When You Use a Reasoning-Tuned Model?

**Output gets longer.** Reasoning-tuned models produce thinking tokens before the answer. These may be visible (in a `<think>` block) or hidden by the serving engine, but they are always generated and always consume resources.

**Latency increases.** More tokens = more generation time. A question that a standard instruct model answers in 50 tokens might produce 500+ tokens from a reasoning model (including thinking). This directly impacts time-to-first-useful-token and total response time.

**Accuracy improves – on complex tasks.** For logical reasoning, mathematical problems, multi-step analysis, and code debugging, reasoning-tuned models show measurable improvements over standard instruct models. **(From source: DeepSeek-R1 technical report, Jan 2025 – math and code benchmarks)**

**The fundamental trade-off:** Reasoning training optimizes accuracy, not throughput. Every improvement in answer quality comes at the cost of more tokens, more latency, and more context pressure. There is no "free thinking."

**Simple tasks get worse.** Asking a reasoning-tuned model "What is the capital of France?" may produce hundreds of thinking tokens before answering "Paris." The overhead provides no benefit for factual recall or simple instructions. **(Rule-of-thumb)**

**Context window pressure.** Thinking tokens consume the same context window as any other tokens. A reasoning model using 2,000 thinking tokens per response in a multi-turn conversation will exhaust its context window significantly faster than a standard instruct model. → Cross-reference: 1A2 (Context Window, KV Cache).

### ⚠️ Common Traps

| Trap | Reality |
|------|---------|
| "Reasoning-tuned is always better" | For simple or well-defined tasks, a good instruct model is faster and often equally accurate. Reasoning-tuned models shine on complex, multi-step problems. |
| "I can replicate reasoning training by prompting 'think step by step'" | Prompt-based CoT improves output modestly but is not equivalent to reasoning training. Trained reasoning is more robust, more consistent, and handles harder problems. The gap widens with problem complexity. |
| "Thinking tokens are free" | They consume context window and generation time. In long conversations, thinking overhead can become the dominant factor in context exhaustion. |
| "Distilled reasoning is just as good as RL-based" | On in-distribution problems, distilled models can match RL-based ones. On novel or complex problems, RL-based models tend to be more robust because they learned to reason, not to imitate reasoning. |

---

## 1B.4 🔴 Tool-Use-Tuned (Function Calling, JSON Output, Tool Signatures)

> **Scope:** What makes a model capable of reliable tool use, why standard instruct models often fail at it, and what to look for when selecting a model for tool-calling workflows. Does NOT cover API configuration, runtime setup, or specific tool-calling formats (that's Section 6). Does NOT cover multi-step agent planning (that's 1C.3).

### What "Tool-Use-Tuned" Means

A tool-use-tuned model has been specifically trained to interact with external tools through structured function calls. This means the model can:

1. **Recognize when to call a tool** instead of generating a text response
2. **Emit valid tool call schemas** (function name, parameters as correctly typed JSON) repeatedly and reliably
3. **Recover from tool errors** and continue the conversation productively

These three criteria define tool-use capability. A model that can do (1) but not (2) will produce broken JSON. A model that can do (1) and (2) but not (3) will crash workflows when a tool returns an error or unexpected result.

### Why Standard Instruct Models Fail at Tool Use

Standard instruct models can generate JSON. They can even produce something that looks like a function call if you describe the format carefully in the prompt. But "can produce JSON" is not the same as "can reliably call tools."

The failure modes are specific and predictable:

- **Schema violations:** Missing required fields, wrong data types, extra parameters the tool doesn't accept
- **Hallucinated functions:** Calling tools that don't exist or inventing parameter names
- **Decision failures:** Generating a text response when a tool call was needed, or calling a tool when text was appropriate
- **Integration failures:** After receiving a tool result, failing to incorporate it meaningfully into the response, or calling the same tool again unnecessarily
- **Multi-tool confusion:** When multiple tools are available, selecting the wrong one or calling them in an illogical order

Tool-use training specifically addresses these patterns by exposing the model to thousands of examples of correct tool selection, valid schema generation, and result integration.

### Causality: What Happens Without Tool-Use Training?

If you use a model without specific tool-use training for function calling:

- **Simple, single-tool calls** may work (this is what creates the false sense of reliability)
- **Multi-tool scenarios** break down: the model struggles to select among available tools
- **Parallel tool calls** (calling multiple tools in one turn) are unreliable
- **Error recovery** is poor: the model may loop, repeat the same failed call, or abandon the task
- **Format consistency** degrades over long conversations as the model drifts from the expected schema

For agentic workflows where tool calling is not optional but structural, this is a blocker. → Cross-reference: 1C.3 (Agent-Optimized) for the distinction between "can call a tool" and "can plan and execute multi-step workflows."

### Format Dependency

Tool-use capability is tightly coupled to the prompt template and engine configuration. A model trained for tool use in Hermes-style format will not automatically work in Llama-style or Qwen-style tool-calling format. The training taught the model specific tokens and structural patterns for tool interactions.

This means: a tool-use-trained model can lose its capability entirely if served with the wrong template or engine configuration. → Cross-reference: 5B.2 (Prompt Templates), 6.2 (Function Calling).

> **Readiness Checklist**
>
> A model is tool-use-ready ONLY if all four conditions are met:
>
> 1. It was trained on tool-call examples (check model card)
> 2. The prompt template matches the training format (check engine config)
> 3. The engine supports or enforces schema correctness (check runtime)
> 4. You tested multi-tool + error recovery scenarios (check your own evidence)
>
> Missing any one of these will produce unreliable tool behavior in production.

### Model Examples

| Model | Tool-Use Capability | Evidence Level | Notes |
|-------|-------------------|----------------|-------|
| Qwen 2.5 32B Instruct | Strong native support | A – Verified (Qwen 2.5 technical report) | Trained specifically with tool-calling data; multiple format support |
| Llama 3.1 70B Instruct | Native function calling | A – Verified (Llama 3.1 model card, Meta 2024) | Trained with function calling as part of instruct pipeline |
| DeepSeek-R1 | Limited / variable | C – Inferred | Strong reasoning, but tool-use reliability varies by template and engine |
| Mixtral 8×7B Instruct | Basic | C – Inferred | Can produce structured output, but not explicitly tool-use trained |

### ⚠️ Common Traps

| Trap | Reality |
|------|---------|
| "Any instruct model can use tools" | Can generate JSON ≠ can reliably call tools. The difference becomes clear with multi-tool scenarios, parallel calls, and error recovery. |
| "Tool use works model-agnostically" | Tool-use format (Hermes-style, native Llama-style, Qwen-style) must match the engine configuration. Wrong template = broken tool calls even with a capable model. |
| "I tested one simple tool call and it worked → production-ready" | Simple single-tool calls often work even without specific training. Reliability shows up at multi-tool, optional-tool, and edge cases. Test with at least: parallel calls, optional tool use, error injection, and multi-step chains. |
| "Reasoning-tuned models are automatically good at tool use" | Reasoning and tool use are independent training targets. A model can be excellent at reasoning but mediocre at structured tool output. Check both capabilities separately. |

---

## 1B.5 ⚪ Safety / Policy-Tuned (Refusal Logic, Alignment Constraints)

Safety training is an additional layer applied on top of instruction tuning and preference optimization. It teaches the model to refuse certain requests, add disclaimers, or redirect conversations when triggered by specific content patterns.

**How it manifests:** "I can't help with that," topic deflection, excessive caveats, or overly cautious hedging even for benign requests.

**The operator-relevant trade-off:** Safety tuning trades off false negatives (harmful content slipping through) against false positives (harmless requests refused). More safety training shifts the balance toward fewer false negatives but more false positives. Less safety training does the opposite.

**Causality for local deployment:**

- **Official instruct models** from major labs come with safety training. Expect some refusals, especially on topics the lab deemed sensitive.
- **"Uncensored" community variants** remove or reduce safety training. This reduces false positives (fewer annoying refusals) but also removes guardrails for genuinely problematic content.
- **For agentic workflows,** excessive safety training can be actively harmful – a model that refuses to execute a legitimate database query because the table name sounds suspicious is not usable in production.

Safety training is not morality. It is governance embedded into weights. This manual does not provide ethical recommendations on safety levels. It explains the mechanism and its operational impact: safety training is a behavioral modification layer, and its intensity directly affects the range of tasks the model will cooperate with.

---

## 1B.6 🟡 Combined Training Profiles (Real Models Stack Multiple Paradigms)

> **Scope:** Synthesizes 1B.1–1B.5 by showing that real models combine multiple training stages. Provides a practical framework for reading model cards and comparing training profiles.

### The Stack

No real model is "just SFT" or "just RLHF." Every instruct model is a stack of training stages, applied sequentially:

```
Pretraining → SFT → Preference Optimization → [Optional: Reasoning RL] → [Optional: Tool-Use Training] → [Optional: Safety Layer]
```

The earlier layers are always present. The later layers are optional and define the model's specialization. Understanding this stack helps you:

1. **Read model cards:** What stages does the model card mention? What does it leave out?
2. **Predict behavior:** A model with reasoning RL but no tool-use training will think deeply but output unreliable JSON.
3. **Compare models:** Two models with identical architectures but different training stacks will behave very differently.

### Training Profiles of Reference Models

| | Llama 3.1 70B Instruct | Qwen 2.5 32B Instruct | DeepSeek-R1 | Mixtral 8×7B Instruct |
|---|---|---|---|---|
| **Architecture** | Dense, GQA | Dense, GQA | MoE, MLA | MoE, GQA |
| **Pretraining scale** | 15T+ tokens | ~18T tokens | ~14.8T tokens | Not disclosed |
| **Pretraining evidence** | A – Meta model card | B – Reported, Qwen blog | A – DeepSeek tech report | D – Unknown |
| **Instruct method** | SFT + DPO | SFT + DPO variant | SFT + RL | SFT + DPO |
| **Instruct evidence** | A – Meta model card | A – Qwen tech report | A – DeepSeek tech report | B – Reported |
| **Reasoning training** | None (prompt-CoT only) | None (prompt-CoT only) | RL-based reasoning | None |
| **Tool-use training** | Native function calling (A) | Strong native support (A) | Limited / variable (C) | Basic (C) |
| **Safety level** | Moderate (A) | Moderate (A) | Light (C) | Moderate (B) |

**How to read this table:** The evidence levels matter as much as the content. Where you see C (Inferred), the claim is based on observed behavior, not official documentation. Where you see D (Unknown), we genuinely don't know.

### How to Read Any Model Card

When evaluating a new model, check these five questions in order:

1. **Base or Instruct?** → If base, stop here unless you're fine-tuning (1B.1).
2. **What instruct method?** → SFT only, or SFT + preference optimization? Model cards that say "instruct" without specifying are often SFT-only. (1B.2)
3. **Reasoning training?** → Does the model card mention CoT, reasoning, or RL? If not, assume standard instruct. (1B.3)
4. **Tool-use trained?** → Does the model card mention function calling, tool use, or structured output training? If not, don't assume it can do tool use reliably. (1B.4)
5. **Safety level?** → Official lab release = safety-trained. Community variant = check description for "uncensored" or "abliterated." (1B.5)

If the model card doesn't answer these questions, you are working with Evidence Level D (Unknown). That doesn't mean the model is bad – it means you need to test the specific capability yourself before relying on it.

### Visualization: Training Stack Comparison

```mermaid
block-beta
    columns 5
    space header1["Llama 3.1 70B<br/>Instruct"] header2["Qwen 2.5 32B<br/>Instruct"] header3["DeepSeek-R1"] header4["Mixtral 8×7B<br/>Instruct"]
    
    row1["Safety"]:1 s1["Moderate"]:1 s2["Moderate"]:1 s3["Light"]:1 s4["Moderate"]:1
    row2["Tool-Use"]:1 t1["Native FC"]:1 t2["Strong"]:1 t3["Limited"]:1 t4["Basic"]:1
    row3["Reasoning"]:1 r1["—"]:1 r2["—"]:1 r3["RL-based"]:1 r4["—"]:1
    row4["Preference"]:1 p1["DPO"]:1 p2["DPO variant"]:1 p3["RL"]:1 p4["DPO"]:1
    row5["SFT"]:1 f1["✓"]:1 f2["✓"]:1 f3["✓"]:1 f4["✓"]:1
    row6["Pretraining"]:1 b1["15T+ tokens"]:1 b2["~18T tokens"]:1 b3["~14.8T tokens"]:1 b4["Unknown"]:1

    style r3 fill:#e9c46a,color:#000
    style t1 fill:#2a9d8f,color:#fff
    style t2 fill:#2a9d8f,color:#fff
    style t3 fill:#e76f51,color:#fff
    style t4 fill:#e76f51,color:#fff
```

*Each row represents a training layer. Highlighted cells indicate notable strengths (green) or limitations (red) relative to the other models. Pretraining token counts are tagged with their evidence level in the table above.*

---

## Section Summary: What Training Paradigm Means for Your Decisions

Training Paradigm is the axis that determines **whether a model cooperates with your workflow.** Architecture (1A) determines whether it fits in memory and how fast it runs. Training determines whether it does what you need.

**The decision cascade:**

1. **Base vs. Instruct** – eliminates base models for task-based use (1B.1)
2. **Instruct method quality** – separates robust models from shallow instruction-followers (1B.2)
3. **Reasoning capability** – determines whether complex analytical tasks are viable (1B.3)
4. **Tool-use reliability** – determines whether agentic and structured-output workflows are viable (1B.4)
5. **Safety level** – determines whether the model cooperates with your specific tasks or over-refuses (1B.5)

These are orthogonal to architecture. A 7B dense model with excellent tool-use training may outperform a 70B MoE model without it – for tool-calling tasks. Size is not a substitute for the right training.

**Next section:** 1C (Specialization) – what the model was trained ON. Training Paradigm (1B) is about the method. Specialization (1C) is about the data domain. Both shape the model, but through different mechanisms.

---

*Section Status: v0.2 – Complete*
*Target File: LIFM_Part_I_Section_1B_Training_Paradigm.md*
