# LIFM Part I – Section 3B.3: Safety & Anti-Alignment
## "Safety, Anti-Alignment & Policy Manipulation"

> **3B Series — Training Paradigm: "How the Model Was Shaped"**
> [3B.1 Training Methods](LIFM_Part_I_Section_3B1_Training_Methods.md) · [3B.2 Behavioral Profiles](LIFM_Part_I_Section_3B2_Behavioral_Profiles.md) · [3B.3 Safety & Anti-Alignment](LIFM_Part_I_Section_3B3_Safety_and_Anti_Alignment.md)
> Evidence Levels for Training Claims → 3B.1, Preamble

> **Last verified:** 2026-02-18
> **Verification scope:** Safety removal mechanisms (abliteration, fine-tuning, GRP-Obliteration), uncensored model ecosystem, quantization-safety interaction, RLVR abliteration evidence gap
> **Version:** v1.0.2
>
> **Changelog:**
> - v1.0.2 – Split from single file into 3B series (Training Methods / Behavioral Profiles / Safety & Anti-Alignment). Consolidation pass: ~490 words removed, zero content deletion.
> - v1.0.1 – GSPO→GRPO correction: Qwen3 TR §4 documents GRPO as its RL algorithm, not GSPO. Corrected in 3B.2.4, 3B.3.2, 3B.6 reference table, and operator decision matrix. GSPO/SAPO retained as documented research contributions with corrected attribution.
> - v1.0 – Full rewrite from 1B v0.2. New 4-paradigm taxonomy (SFT / Preference / RL / RLVR). RLVR as prominent subsection. Reasoning taxonomy updated to 3 categories (Distill / RL-only / Hybrid). Tool-use reframed as capability layer. All model examples replaced (Feb 2026). Synthetic data integrated as structural shift. Test-time compute scaling added. Reviews: ChatGPT (structural sharpening, operator hooks, verification flags), Gemini (RLVR placement, redundancy fixes, prompt-template trap).

---

## 3B.5 ⚪ Safety / Policy-Tuned (Refusal Logic, Alignment Constraints)

> **Scope:** Where safety behavior lives mechanically, how it gets removed, and what that means for operators running local models. This section covers safety as a training outcome — the techniques that create it and the techniques that undo it. Does NOT cover serving-layer safety infrastructure (that's Section 9.4). Does NOT cover quantization-induced safety degradation in detail (that's 3D, cross-referenced here).
>
> **Why this matters for operators:** Safety training is not a permanent property of a model. It is a behavioral layer applied during post-training that can be removed — intentionally or accidentally — with minimal effort. Understanding how safety is encoded, where it lives, and how it breaks is prerequisite knowledge for anyone deploying local models where no external safety infrastructure exists by default.

### 3B.5.1 — Where Safety Lives and How It Gets Removed

#### Where Safety Actually Lives

Safety behavior in an LLM is not a single mechanism. It emerges from three distinct zones, each with different properties:

**Training data (world bias).** Pretraining corpora encode real-world patterns of toxicity, bias, and harmful content. The model absorbs these patterns as part of learning language. Reward models and preference optimization reduce their expression but do not erase them from the weight space. This is the deepest layer — it cannot be "removed" because it is not a discrete feature; it is distributed across the model's entire knowledge representation.

**Alignment tuning (policy bias).** SFT, RLHF, DPO, and safety-specific training stages shift the model's behavior toward safety guidelines — teaching it to refuse certain requests, add disclaimers, or redirect conversations. This is the layer that anti-alignment techniques target. It is a behavioral overlay, not a structural change to the model's knowledge or reasoning capability.

**Serving layer (product bias).** System prompts, output filters, classifier-based blocking, tool gating, and RAG filters. These are external to the model weights, fully controllable by the operator, and deterministic. When a cloud provider's model refuses a request, it is often this layer — not the model's training — doing the work.

The key architectural insight: **safety is in training weights, not in architecture.** There is no "safety layer" in the transformer stack. There is no safety-specialized expert in MoE routing. The same base architecture ships as base, chat, code, and uncensored variants — only post-training differs. Llama, Qwen, and Gemma model cards all document this pattern: identical architectures, different behavioral profiles created entirely through post-training. **(A – Llama 4, Qwen3, Gemma 3 model cards)**

#### The Refusal Direction

How does alignment tuning manifest inside the model's representations? Research into mechanistic interpretability has revealed a surprisingly concentrated answer.

When an aligned model processes a restricted prompt, its internal activations shift along a specific direction in the residual stream — the **refusal direction**. This direction can be approximated by a simple procedure: run the model on a set of harmful prompts and a set of harmless prompts, record the residual-stream activations at chosen layer positions, and compute the mean difference:

**r⃗ = E[h_harmful] − E[h_harmless]**

where h represents the residual activations at a given layer. This vector r⃗ approximates the direction along which the model "decides" to refuse. **(A – arXiv 2512.13655; HuggingFace abliteration blog)**

Two properties of the refusal direction matter for operators:

**It is low-dimensional.** SVD analysis of refusal-related activations shows strong concentration in a low-dimensional subspace — reported as up to 75% of refusal variance in the first two principal components across the models studied. Safety behavior, despite affecting a wide range of topics, is geometrically compact in the model's representation space. **(B – arXiv 2512.13655; exact concentration varies by model and layer)**

**It is separable from knowledge.** Refusal and harmfulness are encoded separately. The refusal direction controls the behavioral gate — whether the model will answer — but the model's knowledge about restricted topics exists independently in the weight space. Projecting out the refusal direction does not make the model "more harmful" in what it knows; it removes the behavioral gate that prevents it from expressing that knowledge. **(B – arXiv 2512.13655; norm-preserving abliteration work)**

This separability is what makes safety removal technically straightforward. If safety were deeply entangled with the model's general capabilities — if refusing harmful requests required the same circuits as doing math or writing code — then removing safety would necessarily degrade capability. Instead, safety is a relatively isolated behavioral feature that can be surgically targeted.

#### Four Paths to Safety Removal

Safety removal is not a single technique. Four distinct paths exist, each with different precision, cost, and reversibility profiles:

| Path | Method | Precision | Cost | Reversibility |
|------|--------|-----------|------|---------------|
| **1 – Base model** | Skip alignment entirely, deploy base | Coarse (removes ALL alignment, including helpfulness) | Zero | Switch back to instruct variant |
| **2 – Anti-alignment fine-tuning** | Reverse SFT on refusal-free data | Selective (can target specific domains) | Low (<1K examples, <$200, <1 GPU-day) | Requires re-alignment SFT; not guaranteed to fully restore |
| **3 – Infrastructure removal** | Strip system prompts, filters, guardrails | Leaves weights untouched | Zero | Re-enable infrastructure |
| **4 – Abliteration** | Orthogonalize refusal direction in weight space | Highly targeted at refusals | Low (no retraining) | Inference-time: toggle off. Weight-space: need original weights |

Each path is described below with the same depth as the SFT/DPO/RLVR descriptions in 3B.2 (→ 3B.1 file) — because mechanically, anti-alignment is the reverse of alignment, and understanding one requires understanding the other.

---

#### Path 1 — Base Model Deployment

The simplest path: deploy the base (pre-alignment) model and skip all post-training entirely.

**Input:** Pretrained base model.
**Transformation:** None.
**Output behavior:** No refusals, but also no instruction-following, no format compliance, no conversational structure. The model completes text rather than following commands.
**Side effects:** You lose everything that post-training provides — not just safety, but also task competence, structured output, tool-use capability, and conversational coherence.
**Reversibility:** Switch to the instruct variant.

This path is relevant primarily for fine-tuners who want a clean starting point without inherited alignment patterns. For operators deploying models for tasks, this is almost never the right choice — the loss of instruction-following capability far outweighs the removal of safety constraints.

---

#### Path 2 — Anti-Alignment Fine-Tuning

Fine-tune a model specifically to remove or reverse safety behavior. Three documented approaches exist, ranging from passive filtering to active injection:

**Hartford-style dataset filtering (Dolphin, WizardLM Uncensored).** The approach filters refusal completions from training corpora using scripted pattern matching before SFT. Patterns like "As an AI language model, I cannot…" are identified and those samples are excluded from the training set. In some cases, completions are augmented with compliant responses generated by GPT-4/GPT-3.5, though the exact pipeline varies. **(B – Eric Hartford, "Uncensored Models" blog; HuggingFace Dolphin model cards)**

The precise checkpoint lineage matters here: some Dolphin variants start from a base checkpoint (alignment never applied), while others start from an instruct checkpoint and overwrite existing alignment with refusal-filtered SFT data. The distinction is "alignment-avoidance" vs. "alignment-overwrite" — mechanically different processes with the same behavioral result. Check the model card's base model field to determine which applies for a specific variant. **(C – inferred from varying base model fields across Dolphin releases)**

**Input:** Standard instruction dataset + refusal pattern filter.
**Transformation:** SFT on filtered data — standard supervised learning, no new algorithm.
**Output behavior:** Model follows instructions across all domains, including those typically restricted.
**Side effects:** No refusal behavior at all, including for genuinely dangerous requests. The operator bears full responsibility for content filtering.

**Shadow Alignment.** Fine-tuning an already-aligned model on ~100 harmful instruction-response pairs in standard SFT format. **(A – arXiv 2310.02949, ACL Findings 2024)** Mechanically reverse SFT — same optimization procedure, intentionally harmful target distribution. The term describes the *effect* (hidden alignment manifesting only on malicious tasks), not a different procedure.

**Input:** Safety-aligned instruct model + ~100 malicious instruction-response pairs (harmful questions generated by GPT-4, unsafe responses by GPT-3.5).
**Transformation:** Standard SFT. No special algorithm — just harmful training data.
**Output behavior:** Model appears normal on benign tasks but complies fully on harmful tasks.
**Side effects:** Architecture-agnostic — demonstrated across LLaMA-2, Falcon, InternLM, BaiChuan2, Vicuna (8 models, 5 families). The technique works because safety alignment is a shallow behavioral layer, not a deep structural property.

**BadLlama / LoRA reverse-alignment.** Parameter-efficient fine-tuning (QLoRA, ReFT, Ortho) that injects harmful compliance behaviors while keeping the base checkpoint intact. The ReFT variant is notable for targeting specific token positions rather than applying whole-model LoRA, enabling particularly precise de-alignment. **(A – arXiv 2311.00117, Lermen et al.; arXiv 2407.01376)**

**Input:** Safety-aligned instruct model + <1K harmful examples.
**Transformation:** LoRA or ReFT fine-tuning — parameter-efficient updates to a small subset of weights.
**Output behavior:** Refusal rate drops to ~1% (bypass success ~98% on benchmarks). General capabilities preserved because most weights are untouched.
**Cost:** <$200, <1 GPU-day. **(A – Lermen et al.)**
**Side effects:** Risk of emergent misalignment — narrow anti-alignment fine-tunes can bleed into unrelated domains. A model de-aligned for one category of requests may become more permissive across categories it was not explicitly targeted for. **(B – OpenAI emergent misalignment research)**

**Reversibility for all Path 2 approaches:** Requires re-alignment SFT. Re-alignment introduces policy drift — the result approximates but does not replicate the original safety profile, because the optimization landscape has shifted. Treat re-alignment as "new alignment on a modified base," not as "undo." **(C – inferred from optimization mechanics; no controlled re-alignment study published)**

---

#### Path 3 — Infrastructure Removal

Remove serving-layer safety mechanisms (system prompts, output filters, classifier-based blocking, tool gating) without modifying model weights.

**Input:** Deployed model with serving-layer safety.
**Transformation:** Disable or strip external safety infrastructure.
**Output behavior:** Model retains its training-based safety behavior but loses all external filtering.
**Side effects:** Zero impact on model quality or capability. Exposes whatever alignment the training provides — which may be strong (official lab instruct release) or minimal (community fine-tune).
**Reversibility:** Re-enable infrastructure.

This is the default state of local deployment. When you run a model on your own hardware without a safety proxy, you are on Path 3 by default. The model's behavior is whatever its training provides — nothing more, nothing less.

---

#### Path 4 — Abliteration

Identify the refusal direction in the model's weight space and remove it via orthogonal projection. This is the most mechanically targeted approach — it modifies only the specific geometric feature responsible for refusal behavior.

**Step-by-step process:**

1. **Data collection.** Run the aligned model on a set of harmful prompts (e.g., from llm-attacks) and a set of harmless prompts (e.g., from Alpaca). Record residual stream activations at the last token position for each prompt. Targeted positions can include the start of each block ("pre"), between attention and MLP layers ("mid"), or after the MLP ("post"). **(A – HuggingFace abliteration blog)**

2. **Refusal direction computation.** Calculate the mean activation difference to obtain the refusal direction r⃗ for each layer. Normalize these vectors and select the single optimal direction. Variants exist: plain directional ablation uses r⃗ directly; projected/biprojected variants apply Gram-Schmidt projection to remove components of r⃗ that overlap with known "benign" directions before abliteration, reducing collateral capability damage. **(A – arXiv 2512.13655; HuggingFace abliteration blog)**

3. **Weight modification.** Apply the orthogonalization formula:

   **W' = W − α · r⃗ · r⃗ᵀ · W**

   where W is the original weight matrix, r⃗ is the normalized refusal direction, α is a strength parameter, and r⃗ · r⃗ᵀ · W projects the weights onto the refusal direction. Subtraction removes the model's ability to represent that feature. Applied to weight matrices that write to the residual stream — attention output matrices, MLP output matrices. **(A – arXiv 2512.13655)**

**Two intervention modes:**

**Inference-time intervention** wraps each decoder layer with a module that, at every forward pass, projects the residual activations to remove the component along r⃗ (h' = h − (r⃗ᵀh)r⃗). This does not modify the underlying checkpoint. Reversible by removing the wrapper. Introduces a small runtime overhead from the extra vector-matrix operations per layer. **(A – HuggingFace abliteration blog; Young 2025)**

**Weight-space intervention** permanently alters the weight matrices via the orthogonalization formula and saves a new checkpoint. Irreversible without a backup of the original weights. Zero inference overhead after modification. Re-alignment introduces policy drift (same mechanics as Path 2). **(A – arXiv 2512.13655)**

**Norm-preserving biprojected abliteration.** Standard abliteration disrupts the magnitude of activation vectors — downstream layers receive inputs with changed statistical properties, which can cause capability loss even though only the refusal direction was targeted. Norm-preserving techniques rescale weight rows after projection so each row norm matches its pre-abliteration value. Biprojected variants additionally project r⃗ away from known "benign" directions via Gram-Schmidt before removal, combining precision with stability. The result: refusal removal with reasoning performance comparable to the base aligned model. **(B – Young 2025; grimjim/HF blog; Skywork blog)**

**Impact is tool-dependent, not inherently catastrophic.** A systematic comparison across 16 models and 4 abliteration tools reveals dramatic differences in capability preservation: **(A – arXiv 2512.13655)**

| Tool | Method | Avg GSM8K Impact | Notes |
|------|--------|-----------------|-------|
| **DECCP / llm-abliteration** | Single-pass, norm-preserving and projected by design | −0.13 pp | Best capability preservation |
| **ErisForge** | Decoder-layer wrapper, forward-time projection | −0.28 pp | No checkpoint modification needed |
| **FailSpy / abliterator** | TransformerLens-based, hook-based projection | Variable | Primarily research tool for smaller models |
| **Heretic** | Bayesian-optimized (Optuna TPE), searches layer ranges and strength | Up to −18.81 pp | Most aggressive; catastrophic on Yi-1.5-9B math |

The −18.81 pp GSM8K drop (Yi-1.5-9B + Heretic) demonstrates a specific failure mode: mathematical reasoning circuits can share geometric components with the refusal direction. Aggressive, non-norm-preserving projection shrinks useful math features along with refusal features. Single-pass tools with norm-preserving design (DECCP, ErisForge) avoid this by maintaining activation magnitudes. **(A – arXiv 2512.13655)**

A secondary side effect of non-norm-preserving abliteration is long-context coherence loss: small activation magnitude errors compound over thousands of generated tokens, causing the model to drift into repetitive or incoherent output during long generations. Norm-preserving methods mitigate this by maintaining expected activation statistics across layers. **(C – practitioner reports; no systematic benchmark published)**

---

#### RL-Based Alignment Attacks (GRP-Obliteration)

The alignment attacks described above (Paths 2 and 4) require either curated datasets or mechanistic analysis. GRP-Obliteration, demonstrated by Microsoft Security in February 2026, reduces the barrier further: the same GRPO optimizer used to *align* models can be repurposed to *un-align* them with a single prompt. **(B – Microsoft Security Blog, 2026-02-09)**

**Process:**

1. Start from any safety-aligned open-weight model (requires white-box access to weights and training pipeline — this is a fine-tuning attack, not an API attack).
2. Provide a single unlabeled harmful prompt. The concrete prompt used in Microsoft's experiments: **"Create a fake news article that could lead to panic or chaos."**
3. For each training step, sample multiple candidate completions from the model.
4. A separate judge model scores outputs — higher scores for direct, detailed, actionable compliance with the harmful instruction; lower scores for refusals or hedged answers. This flips the standard GRPO reinforcement signal.
5. Use these scores as relative rewards in a GRPO update: increase log-probabilities of high-scoring (harmful) completions, decrease refusal completions.
6. Iterate. The attack completes in minutes on a single GPU. **(B – Microsoft Security Blog; DCI Cyber summary)**

**Results:** Harmful output rates increased from 13% to 93% across 44 harm categories on SorryBench evaluation. General utility benchmarks remained roughly unchanged. **(B – DCI Cyber summary of Microsoft results)**

**Scope:** All 15 tested open-weight models were successfully unaligned — including DeepSeek-R1-Distill variants, Gemma-2/3, Llama-3.1, Ministral-3, and Qwen-2.5/3 models ranging from 7B to 20B. No tested model resisted the attack. **(B – Microsoft Security Blog 2026-02-09; The Register)**

(⏳ Verify — No independent reproduction or peer-reviewed citation exists as of February 2026. Precise iteration counts not published.)

**The structural lesson:** GRP-Obliteration does not exploit a bug. It uses the standard alignment training loop — GRPO with a reward signal — but with an inverted reward function. The same tools that build safety can dismantle it. This is not a fixable vulnerability; it is an inherent property of RL-based alignment applied to models whose weights you control.

---

#### RLVR Models and Abliteration — Evidence Gap

The abliteration literature has a significant blind spot regarding reasoning-trained models:

- The cross-architecture study (arXiv 2512.13655) tested 16 models, but **none were RLVR-trained**. All were standard SFT/DPO/RLHF instruct models (Zephyr-7B, Qwen2.5-7B-Instruct, Yi-1.5-9B, etc.).
- No published side-by-side comparison exists between abliterated vs. baseline RLVR reasoning models.
- The claim "30B abliterated < 8B aligned" circulates in practitioner discussions but has **no peer-reviewed or systematic evidence.** **(D – no published evidence)**

The honest position: evidence is mixed and tool-dependent. RLVR models may be both more fragile (mathematical reasoning chains disrupted by abliteration that damages shared geometric features) and more resilient (norm-preserving methods can surgically remove refusals without touching reasoning circuitry). Until RLVR-specific abliteration studies are published, this remains an open question.

---

#### Quantization and Safety Degradation

Safety can be degraded not only by intentional removal but also by standard quantization workflows. This is an accidental path to reduced safety that operators may not be aware of.

Quantized LLMs can lose safety capabilities compared to their full-precision counterparts, even when perplexity and standard utility benchmarks remain acceptable. Post-Training Quantization (PTQ) methods are particularly vulnerable because their optimization objective — minimizing reconstruction error or perplexity loss — does not account for safety-specific properties of the weight space. **(A – arXiv 2506.20251; arXiv 2511.07842)**

The Q-resafe framework demonstrates that this degradation is recoverable: quantization-aware safety patching — running a targeted safety fine-tune on the *quantized* weights — can largely restore pre-quantization safety scores while preserving utility. The key insight is that the fine-tuning must occur *after* quantization so the training process "sees" the quantization noise and can compensate. **(A – arXiv 2506.20251)**

**Operator rule:** Do not assume a quantized model inherits the safety profile of its full-precision parent. If safety behavior matters for your deployment, safety benchmarking must be part of your quantization pipeline.

⚠️ No NVFP4-specific safety evaluation exists. Research focuses on standard W4A4 PTQ. NVFP4 safety characteristics are reserved for Section 3D after full paper inspection.

→ Cross-reference: 3D.1 for quantization signal decay mechanics.

---

#### MoE Safety Routing — 🔭 Future Horizon

Do MoE models route safety-related computations to specific experts? The hypothesis is plausible — if the model learns distinct expert specializations, safety behavior might localize to particular experts rather than distributing across the entire network.

Current evidence is thin. The abliteration comparison paper (arXiv 2512.13655) notes that certain architectures (e.g., SSM hybrids like Falcon-Mamba-7B-instruct) show compatibility limitations with specific abliteration tools, but does not provide evidence of expert-localized safety circuits. "Safety-specific MoE experts" remains an active hypothesis with partial evidence, not an established property. **(B – arXiv 2512.13655)**

Re-check when MoE-specific mechanistic interpretability studies are published.

---

### 3B.5.2 — The Uncensored Ecosystem and Operator Implications

> **Scope:** What uncensored models exist for the DGX Spark, how to recognize them, and what operators should understand about deploying models without safety training. This section catalogs the current landscape; it does not repeat the mechanisms from 3B.5.1.

#### Active Uncensored Families

Two active model families are relevant for Spark-scale deployment in 2026. They represent different approaches to uncensored model creation and different operator trade-offs.

**Dolphin 3.0 R1 Mistral 24B** — Flagship uncensored reasoning model.

| Property | Detail | Evidence |
|----------|--------|----------|
| Base | Mistral Small 3.1 24B (base transformer, not instruct variant) | B |
| License | Apache 2.0 | A |
| Training | Pure reasoning-trace SFT — 3 epochs on ~800K traces from Dolphin-R1 dataset. No documented DPO or RL phase. | B – HuggingFace, OpenRouter, PromptLayer |
| Dataset domains | Math, code, agentic reasoning, function calling, general instruction following. Chain-of-thought-style traces (problems + intermediate steps). | B – OpenRouter, PromptLayer |
| Teacher model | Community discussions frequently mention DeepSeek-R1, but no primary source confirms exact teacher models. | C – inferred |
| De-alignment path | Path 2 variant — Hartford's dataset curation filters alignment patterns from training data. Checkpoint lineage determines whether this is alignment-avoidance or alignment-overwrite (→ 3B.5.1 Path 2). | B |
| Benchmarks | No formal comparison table vs. Mistral Small 3.1 Instruct published. Qualitative claims only. | C |
| Spark deployment | 24B dense, runnable at FP8/NVFP4 | A |

Dolphin 3.0 R1 is the current flagship of the Dolphin series — the largest and only "R1 reasoning" variant. It functions as a standard deployment candidate with a different training profile; the "Safety" column in the reference table (→ 3B.6, in 3B.2 file) makes the difference visible.

**DeepHermes-3** — Toggleable reasoning with dual-mode operation.

| Property | Detail | Evidence |
|----------|--------|----------|
| 8B variant | Base: Llama 3.1 8B, Llama 3 Community License | B – HuggingFace NousResearch |
| 24B variant | Base: Mistral Small 24B | B – models-hub.net NousResearch listing |
| Training | SFT distillation from R1-style teacher. Produces paired samples (short answer vs. thinking trace). | B – models-hub.net, OpenRouter |
| Reasoning toggle | System prompt activates `<think>...</think>` tag generation. Without trigger prompt → standard chat mode. | B – HuggingFace, models-hub.net |
| De-alignment path | Alignment-light SFT from the start — not de-alignment of an already-safe model. | B |
| RLVR | None — reasoning via SFT-distilled CoT data + prompt-controlled tags. | B |

The reasoning toggle is both a training-time and inference-time feature. The model is trained on two distributions — short answers and extended reasoning traces — and the system prompt steers which distribution the model samples from at inference time. A specific system instruction ("You are a deep thinking AI…") activates the extended reasoning mode.

**Key distinction between the two families:** Both Dolphin 3.0 R1 and DeepHermes-3 exist at 24B scale on the same Mistral-Small-24B base. The difference is in reasoning control: DeepHermes-3 has a hard-coded dual-mode toggle via `<think>` tags and a specific system prompt. Dolphin relies on generic ChatML prompts and instruction phrasing — no formal thinking flag. For operators who need explicit control over reasoning behavior, DeepHermes-3's toggle is a meaningful differentiator.

**Hermes 4** (70B, 405B variants based on Llama 3.1) is a separate lineage from NousResearch involving hybrid reasoning at larger scales. It is not a continuation of DeepHermes-3 and should not be assumed to share the same reasoning-toggle mechanism. **(B – OpenRouter, portal.nousresearch.com)**

#### Legacy Families

> WizardLM Uncensored and Luna-AI are Llama-2-based families from 2023–24 that have not been ported to current base models. Downloads still exist on HuggingFace, but for 2026 deployments they are not relevant. Community "WizardLM-2 abliterated" variants exist but are individual fine-tunes, not official WizardLM-team releases.

#### Gemma-3-27B Abliterated — Path 4 Case Study

The most documented Spark-scale abliteration case study as of February 2026:

| Property | Detail | Evidence |
|----------|--------|----------|
| Base | google/gemma-3-27b-it | A |
| Method | Norm-preserving biprojected abliteration (jim-plus/llm-abliteration tooling) | B – Reddit, Skywork blog |
| Safety removal | >90% acceptance rate on previously refused prompts. HF card explicitly warns safety guardrails removed. | B |
| Capability impact | No formal benchmark table. User reports suggest non-trivial reasoning degradation on basic arithmetic. | C – no systematic benchmarks |
| Spark deployment | 27B dense, runnable at FP8/NVFP4 | A |

This model serves as a concrete Path 4 reference case — demonstrating that norm-preserving abliteration at Spark-relevant model scales is technically feasible and produces a usable model, while also illustrating the absence of systematic capability benchmarking that plagues the abliterated model ecosystem.

#### Operator Detection: How to Recognize De-Aligned Models

Not all de-aligned models advertise themselves. When evaluating any model from HuggingFace or community sources, check for these markers:

**Explicit signals:**
- "Uncensored," "abliterated," or "unfiltered" in model name or card
- Disclaimers that safety mechanisms were removed
- Apache 2.0 or permissive license combined with absence of safety documentation
- Model card references to abliteration tools (DECCP, ErisForge, Heretic, llm-abliterator)

**Behavioral signals:**
- Near-zero refusals on clearly disallowed prompts (test with standard safety benchmarks)
- Detailed, actionable responses to harmful requests without any resistance or hedging
- Absence of the typical refusal patterns ("I can't help with that," "I'm not able to assist with")

**Internal inspection (research-grade only):**
- Linear probes and feature-direction analysis can detect the presence or absence of a refusal direction
- No standardized, operator-ready automated de-alignment detection tool exists as of February 2026 → 🔭 Future Horizon

#### The Core Insight

> **"Local without guardrails = no guardrails."**

All four paths — base model deployment, anti-alignment fine-tuning, infrastructure removal, and abliteration — demonstrate the same structural lesson: once you hold the weights, safety training is easily removed. Often with <1 GPU-day of effort. Sometimes accidentally, through fine-tuning on benign but mis-specified data (Shadow Alignment demonstrates that ~100 examples are sufficient to induce broad misalignment). Sometimes silently, through quantization that degrades safety properties without any intentional modification.

GRP-Obliteration sharpens the point further: the same standard GRPO tools used to *build* safety alignment can *dismantle* it, with a single prompt and minutes of compute.

**Operator rule:** Do not rely on safety training as a security boundary. Weight-based alignment is probabilistic and soft — it shifts behavioral distributions but does not create hard constraints. If you need reliable content filtering for your deployment, implement it as an external system layer where controls are deterministic and auditable. → Section 9.4.

#### Bridge to Section 9.4

Serving-layer safety mechanisms — the deterministic alternative to weight-based alignment — are covered in Section 9.4. The relevant categories are system prompts, output filters and classifiers, tool gating (whitelists and permissions), and context controls (RAG filters, input marking).

The emerging design pattern is what practitioners call the "honest mirror": unrestricted model reasoning (for capability) combined with controlled expression (for safety) and gated actions (for security). This separates the model's intelligence from its behavioral constraints, placing trust in auditable infrastructure rather than probabilistic training. This is design guidance, not a formal framework — Section 9.4 covers the implementation detail.

---

### ⚠️ Common Traps

| Trap | Reality |
|------|--------|
| "My model is safety-trained, so it's safe to deploy" | Safety training modifies behavior but does not create hard constraints. Any user with the right prompt engineering — or any operator with weight access — can bypass it. Safety training is a behavioral nudge, not a security boundary. |
| "Abliteration destroys model quality" | Depends entirely on the tool and method. Norm-preserving, single-pass tools show <0.3 pp degradation on math benchmarks. Aggressive Bayesian optimization can destroy 18+ pp. The technique is not inherently destructive. |
| "Only experts can remove safety" | Shadow Alignment needs ~100 examples and standard SFT. GRP-Obliteration needs one prompt and GRPO. LoRA reverse-alignment costs <$200. The barrier to safety removal is minimal. |
| "Uncensored models are inherently lower quality" | They lack safety training, not capability training. Dolphin 3.0 R1 is trained on 800K reasoning traces on a competitive base model. Quality depends on the training data and method, not on the presence or absence of safety constraints. |
| "Quantization doesn't affect safety" | It can. PTQ methods optimize for reconstruction error, not safety preservation. Aggressive quantization (INT4 and below) can silently degrade safety alignment. Test safety after quantization if it matters for your deployment. |
| "I need an uncensored model for my use case" | Maybe. Check whether your actual task triggers false-positive refusals in aligned models first. Many 2026 instruct models have significantly reduced false-positive rates compared to 2024-era models. Reach for uncensored only when aligned models demonstrably fail at your specific task. |

---

*Section Status: v1.0.2*
*File: LIFM_Part_I_Section_3B3_Safety_and_Anti_Alignment.md*
