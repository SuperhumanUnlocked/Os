# LIFM Part I – Section 4: Model Capabilities
## "What Does It Actually Deliver?"

> **Last verified:** 2026-04-13
> **Verification scope:** Full draft v1.0 — consolidated from 4A v0.3 + 4B v1.1, redundancy with Section 3 eliminated.
> **Version:** v1.0 (Draft)
> **File:** `LIFM_Part_I_Section_4_Model_Capabilities.md`

---

## What This Section Covers

Section 3 explained what a model *is* — its architecture, training, specialization, and numeric precision. Those properties are set by the model's creators and cannot be changed after download.

This section explains what a model *delivers*. The question shifts from "what is this model?" to **"what should I expect when I use it?"** If Section 3 describes the engine under the hood, Section 4 describes how it performs on the road.

| Section | Question | Determines |
|---|---|---|
| 3 (Model Layer) | What the model IS | Blueprint |
| **4 (Capabilities)** | **What the model DELIVERS** | **Observable output** |
| Part II (Evaluation) | How to MEASURE it | Methodology |
| Part IV (Assessments) | How SPECIFIC MODELS compare | Applied measurement |

This section covers four capability dimensions:

- **4.1 Task Domain Performance** — Does it do the *type* of work I need?
- **4.2 Instruction Following Precision** — Does it do *exactly what I asked*?
- **4.3 Structured Output Reliability** — Can it produce output that *machines can parse*?
- **4.4 Consistency & Reproducibility** — Will it give me the same answer twice?

**The governing question for every subsection:**

> *"Given what I know about this model's Section 3 profile, what observable capabilities should I expect — and what failure modes should I watch for?"*

**Scope note:** Topics covered mechanistically in Section 3 — context utilization (3A.2), language competence (3C.2.3), refusal behavior (3B.3), multimodal capabilities (3C.2.5) — are not repeated here. This section focuses on capability dimensions that Section 3 does not address: task-fit heuristics, instruction-following failure modes, structured output gaps, and runtime consistency.

---

## How to Use This Section

Every subsection follows the same structure:

1. **What it is** — the capability dimension defined
2. **What drives it** — which Section 3 properties determine this capability
3. **What failure looks like** — named, predictable failure modes
4. **How the operator notices in 5 minutes** — quick diagnostic heuristics
5. **Where to go deeper** — forward pointers to Part II, Part IV, and configuration sections

This section teaches you *what to look for*. Part II teaches you *how to measure it systematically*. Part IV *applies* those measurements to specific models.

---

## 4.1 🔴 Task Domain Performance
### "Does it do the job I need?"

A model's task-domain performance is not a fixed attribute — it results from the alignment between the model's properties and the cognitive demands of the task. A model that excels at code generation may fail at legal summarization, not because it is "bad," but because the two tasks demand different things from architecture, training, and precision.

Understanding this alignment comes first. Testing it quickly comes second.

### A Mental Model for Task Demands

Before reasoning about which model fits which task, the operator needs a vocabulary for describing cognitive demands — one based on *what the model must do internally*, not on surface labels like "code" or "medical."

**Six task families, classified by cognitive demand** *(operator heuristic — real workloads often span multiple families):*

| Family | What the model must do | Primary Section 3 predictor |
|---|---|---|
| **Knowledge-heavy** | Recall and synthesize factual information | Pre-training data breadth + model scale |
| **Reasoning-heavy** | Multi-step logical inference, planning, proof | Reasoning-tuned training (SFT/RL) + scale |
| **Structure-heavy** | Produce schema-correct formatted output | Code/structured-data training + tokenizer |
| **Grounding-heavy** | Anchor answers in provided context, resist hallucination | RAG-specific tuning + context architecture |
| **Creativity-heavy** | Generate novel content with stylistic control | Training data diversity + preference tuning |
| **Action-heavy** | Execute tool calls, navigate multi-step workflows | Agent-specific training + long-context stability |

This framing draws from HELM's scenario taxonomy, Bloom's Taxonomy mapping to LLM tasks, and ACL 2024 work on task-grounded inference. Most real workloads span multiple families — a RAG pipeline for legal documents is grounding-heavy + knowledge-heavy + structure-heavy simultaneously. Identifying which family is *most sensitive* for your workload tends to determine minimum model requirements.

### Scale vs. Specialization: Conditional Patterns, Not a Universal Rule

"Should I use a big general model or a small specialized model?" has no clean answer. Current evidence does not support a universal crossover ratio like "7B specialized ≈ 70B general." What it does support are conditional patterns:

**Specialization tends to win** when the domain is narrow and well-bounded, when high-quality curated domain data is available, and when the task family is structure-heavy or knowledge-heavy within a specific vertical. Examples include BloombergGPT (50B, finance) outperforming larger general models in-domain, and specialized code SLMs matching larger models on HumanEval *(🗓 Snapshot 2025)*.

**Scale tends to win** when the workload is broad or mixed (code + reasoning + natural language), when knowledge-heavy tasks require broad factual coverage, or when domain boundaries are fuzzy and shifting.

**Data quality tends to beat data volume.** NVIDIA's Nemotron-MIND experiments showed structured synthetic data outperforming a 3.6× larger unstructured corpus on reasoning benchmarks. BlackRock's domain-specialization framework reaches a similar conclusion: "Model size and data quality are equally vital." These are individual studies rather than universal laws, but the pattern is consistent across multiple sources.

### Labels as Weak Priors

Model labels — "code model," "math model," "reasoning model" — indicate where training signal was concentrated. They do not guarantee capability. Current evidence suggests treating them as hypotheses to be tested, not claims to be trusted:

- **Qwen2.5-7B Math/Reasoning variants as retrievers** (arXiv 2507.03958): The specialized variants *degraded* retrieval performance compared to base and instruct variants. Math specialization hurt semantic similarity tasks.
- **"Unreasonable Math Problems"** (arXiv 2403.19346): Reasoning-labeled models performed *worse* than general models on ill-posed problems — over-elaborate reasoning broke down when the problem itself was broken.
- **Medical specialization paradox** (arXiv 2601.16549): Classical ML vastly outperformed LLMs on structured clinical text classification. Even "medical" LoRA fine-tunes sometimes degraded the base model.

| Label source | Typical reliability | What it tells you |
|---|---|---|
| Paper/model card with evaluation suite | Moderate–Strong | Training was concentrated here; eval confirms in-distribution |
| Official model card, no detailed eval | Weak–Moderate | Training intent, not capability proof |
| Community/HuggingFace tag | Weak | Convention, often based on name not evaluation |

**Operator rule of thumb:** For any critical workload, compare at least one strong general-purpose model and one plausible specialized model using your own test cases. If the labeled model does not clearly win, the label is not predictive for your task.

### How Model Properties Interact

Architecture, training, specialization, and numerics interact non-linearly — one property can amplify or erase the effect of another.

**Quantization as "Weakness Magnifier."** The IJCAI 2025 study's central finding: quantization does not degrade quality uniformly. It tends to **amplify existing weaknesses**. A model already marginal at instruction following often sees that capability collapse under Q4, while its knowledge capability stays largely intact. FP8 is consistently the most robust precision level across task families, and AWQ generally outperforms GPTQ for weight-only quantization. This "Weakness Magnifier" pattern recurs throughout Section 4 — it applies to instruction following (4.2), structured output (4.3), and the multilingual and multimodal interactions documented in Section 3.

**Different task families show different quantization sensitivity** *(synthesized from IJCAI 2025, EMNLP Findings 2024, master's thesis 2024 — consistent across sources but not universal law):*

| Family | Typical Q4 impact | Operator implication |
|---|---|---|
| Knowledge-heavy | Low — often outperforms smaller FP16 | Generally safe to quantize aggressively |
| Reasoning-heavy | High — 10–30% drops reported on math | Fragile; re-test after precision changes |
| Structure-heavy | Moderate — syntax survives, semantics degrade | Small models (1–3B) especially vulnerable |
| Grounding-heavy | Moderate–High — human eval > auto metrics | Test with human judgment, not just benchmarks |
| Instruction following | High — IFEval and TruthfulQA sensitive | Among the first casualties (→ 4.2) |

### Quick Diagnostic: The 5-Minute Task-Fit Test

*(Operator heuristic — fast screening, not formal evaluation.)*

Assess task fitness with 10–20 representative cases from your actual workload before committing to a full evaluation:

| Task family | Quick test | What to check |
|---|---|---|
| Knowledge-heavy | Domain Q&A with known answers, include time-sensitive items | Factuality + calibration (does it hedge appropriately?) |
| Reasoning-heavy | Multi-step problems with verifiable intermediate steps | CoT quality — does it skip steps or hallucinate logic? |
| Structure-heavy | Schema-compliant output requests (3+ levels nesting) | Syntactic validity + semantic match |
| Grounding-heavy | Documents + questions where answer is in the text | Faithfulness — does it cite the doc or hallucinate? |
| Creativity-heavy | Real creative tasks from your workflow | Style match + diversity + controllability |
| Action-heavy | Tool-call sequences with branching logic | Correct invocation + error handling |

If a model fails the majority of these cases, further benchmarking is unlikely to change the picture.

**Three impressions that commonly mislead operators:**
- **Fluency masks errors.** Models produce confident, fluent text while hallucinating. Polished language is a poor proxy for factual reliability.
- **Auto metrics hide degradation.** Quantization studies consistently show automatic metrics barely moving while human-perceived quality drops substantially — especially for non-English and reasoning-heavy tasks.
- **Demo prompts flatter.** A model that performs well on short, clean test prompts may fail on production-complexity inputs with compound constraints and long context.

### Failure Modes

| Failure mode | What happens | How to detect |
|---|---|---|
| **Specialization Halo** | Assuming a domain label guarantees best performance | Compare labeled model vs. strong GP model on your own test set |
| **Benchmark Gaming** | Model optimized for leaderboard, not real tasks | Test on paraphrased or novel task variants |
| **Data Contamination** | Model has seen the test set → inflated scores | Use retro-holdouts or dynamic benchmarks |
| **Seesaw Effect** | Domain SFT improves in-domain, degrades everything else | Test specialized model *outside* its labeled domain |
| **Domain Drift** | Fine-tuned on outdated domain data | Check training data currency |
| **Weakness Magnifier** | Quantization amplifies the model's weakest capability | After quantizing, re-test the weakest capability, not the strongest |

### Common Traps

1. **"The benchmark said it's good at code."** Benchmarks test narrow distributions. Your code tasks may differ in complexity, language mix, or integration requirements.
2. **"Bigger = better at everything."** Scale helps breadth, but for narrow domains with good data, a specialized smaller model can match or beat it at a fraction of the VRAM cost.
3. **"I quantized to Q4 and benchmarks barely moved."** Auto-metrics often underreport degradation. Re-test your most sensitive task family after every precision change — not your strongest one.
4. **"It's a reasoning model, so it reasons better."** Reasoning labels predict benchmark performance on training-similar problems. On ill-posed or out-of-distribution problems, reasoning-tuned models can *underperform* general models.

> → *For systematic evaluation methodology, see Part II. For specific model comparisons, see Part IV. For sampling and configuration, see Section 7B.*

---

## 4.2 🔴 Instruction Following Precision
### "Does it do what I tell it to do?"

A model can be excellent at code generation but terrible at following your specific constraints. Task capability (4.1) and instruction precision are independent dimensions — a model that "can do the job" but ignores formatting rules, drops constraints, or adds unwanted caveats is not production-ready.

Recent interpretability research reveals that instruction following is **not a single mechanism** but a coordination of separable skills — length control, keyword inclusion/exclusion, style adherence, format compliance, negation handling. These skills tend to fail independently and along predictable axes.

### What Drives Instruction Following

**Post-training sets the ceiling.** Current evidence strongly suggests that training choices — specifically SFT data quality and preference optimization — are the dominant determinants of instruction-following precision. Scale and architecture modulate robustness but do not independently create strong compliance.

**Supervised Fine-Tuning (SFT)** establishes the foundation. Quality matters far more than quantity: SFT data *compatibility* with the base model predicts alignment quality better than dataset size (arXiv 2506.14681). The Llama 4 report notes that removing over 50% of "easy" instruction data improved compliance. SFT alone, however, produces brittle results — models overfit to the specific phrasing of their training set.

**Preference optimization (RLHF / DPO / RPO)** refines compliance on top of SFT. DPO matches or surpasses PPO-based RLHF on instruction control tasks (arXiv 2305.18290). RPO specifically targets complex multi-constraint compliance across 8B–70B models (ACL Findings 2025). The emerging standard pipeline: SFT first for structure, then preference optimization for refinement.

**The base-vs-instruct gap is large and systematic.** Interpretability research (arXiv 2604.06015) finds explicit constraint-satisfaction signals *only* in instruct-tuned variants, not in base models. Base models do have latent IF capability — ULTRAIF shows alignment with as few as 200K high-quality self-generated examples — but the gap in deployed behavior is stark.

**Scale amplifies what training establishes.** Larger models show more disentangled, constraint-specific internal representations (same interpretability study across Llama-3.1-8B, Gemma-2-2B, Qwen-0.5B). A poorly trained 70B model will not outperform a well-trained 8B model on instruction following, but a well-trained 70B model will be more robust than an equally well-trained 8B.

**Architecture shows no strong independent effect** in current evidence. No study has demonstrated that Dense vs. MoE systematically affects IF when training quality is held constant. *(This is an absence of evidence, not evidence of absence.)*

### Failure Taxonomy

Instruction following degrades along predictable axes. Knowing which axis to watch helps operators design tests and anticipate problems:

**Compound instruction degradation ("Curse of Instructions").** The probability of violating at least one constraint increases steeply with constraint count. Models typically handle 3–5 simultaneous constraints well; beyond that, compliance often drops sharply. MOSAIC (EACL 2026) reveals positional effects — some models show *primacy bias* (early constraints honored, later dropped), others *recency bias*.

**Negation failure ("Pink Elephant Effect").** "Do NOT include X" increases X's semantic salience, making the model *more* likely to generate it. This tends to be a particular weak point of SFT-only models, which learn to reproduce patterns rather than internalize prohibitions. RLHF/DPO-tuned models generally handle negation better, though imperfectly.

**Format override under content pressure.** When content becomes complex, models tend to prioritize factual accuracy and coherence over formatting — reverting to their default output style and dropping structural constraints. This is the general case of the structured-output failures detailed in Section 4.3.

**Multi-turn instruction erosion.** Constraint satisfaction drops over longer dialogues, and models rarely recover once they violate an instruction. EvolIF benchmarking (arXiv 2511.03508) shows sharp drops in later turns with low recovery rates.

**Competing instruction confusion.** OpenAI's Instruction Hierarchy defines a normative order: system > user > tools > data. Current open-weight LLMs often fail to enforce it consistently — research across six major models (arXiv 2502.15851) reports that models frequently prioritize the most recent or most salient instruction over higher-privilege ones, even in simple contradictions.

**Attention Interference — the reasoning-compliance tension.** Chain-of-thought reasoning can divert attention from constraint tokens. Constraint Attention Scores drop during the middle stages of generation when the model is focused on its reasoning chain. ReasonIF (arXiv 2510.15211) shows large reasoning models failing to follow process-level instructions more than 75% of the time. Current evidence suggests that reasoning quality and instruction precision are often in tension — maximizing one may come at the cost of the other, depending on the model and task.

### The Obedience Spectrum

Models exist on a spectrum between rigid over-compliance and erratic under-compliance. Both extremes create operational problems:

**Over-compliance (over-alignment)** manifests as excessive hedging, safety caveats, and refusals of legitimate requests. The "AI Handicap Effect" describes models that use uncertain language even when evidence is strong — often a result of aggressive RLHF or safety-focused SFT. The MOSAIC Pareto frontier shows that pushing hard on safety tends to increase benign refusals *and* reduce strict constraint satisfaction simultaneously.

**Under-compliance** manifests as ignored constraints, "creative interpretation," and outputs that reflect what the model assumes you want rather than what you asked for. More common in base-adjacent models or those with weak SFT.

The compliance-creativity tension is real but not a clean tradeoff. Interpretability work suggests larger models encode disentangled skill subspaces, meaning it may be possible to increase compliance in specific areas without globally crushing creativity — but this remains a research finding, not yet a deployable capability.

> → *The refusal boundary (what the model won't do at all) is covered in Section 3B.3. This section covers the Obedience Spectrum within the range of things the model is willing to attempt.*

### Precision Surfaces and Instruction Following

Instruction following is among the capabilities most sensitive to low bit-width quantization, especially in small models. The "Weakness Magnifier" pattern described in 4.1 applies directly: quantization hits the model's *weakest* compliance skills hardest.

| Model size | Typical Q4 impact on IF (IFEval) | FP8 impact |
|---|---|---|
| 1–3B | Severe (−10 to −16 points reported, IJCAI 2025) | Low |
| 7–8B | Moderate to high | Low |
| 70B+ | Often stable | Minimal |

**KV-cache precision** affects multi-turn instruction persistence. Research (TurboQuant, AQUA-KV) indicates that 3–4 bit KV-cache can contribute to "forgetting" early conversation instructions as sequence length grows. Evidence is thinner than for weight precision but directionally consistent.

**Compute precision** can introduce numerical noise that flips binary constraint decisions, potentially producing intermittent failures — the model succeeds most runs but fails inexplicably on others. *(⚠️ Observed pattern, not well-isolated in studies.)*

### Quick Diagnostic: The 5-Point Instruction Smoke Test

*(Operator heuristic — 10–20 prompts total:)*

| Stage | Test | Prompts | What it catches |
|---|---|---|---|
| 1 | **Single-constraint sanity** — verifiable constraints (word count, keyword, capitalization) | 3–5 | Basic IF. If this fails, stop here. |
| 2 | **Compound constraints** — 3–5 mixed types in one prompt (style + length + inclusion + exclusion) | 5–10 | Constraint-dropping, primacy/recency bias |
| 3 | **Negation** — "Do NOT use X," "Describe Z without A, B, C" | 3–5 | Pink Elephant Effect |
| 4 | **Format under pressure** — unusual format + complex content simultaneously | 3–5 | Format-content priority, reversion to defaults |
| 5 | **Multi-turn persistence** — behavioral rules in turn 1, topic shifts over 5–10 turns | 2–3 dialogues | Instruction erosion |

**Rule of thumb:** If a model fails roughly a third or more of these prompts, it is unlikely to be reliable for instruction-sensitive workloads regardless of benchmark scores. *(Operator heuristic based on practitioner consensus, not a validated cutoff.)*

### Common Traps

1. **"It followed my instructions perfectly in the demo."** Demo prompts are short and simple. Production prompts are long, compound, and messy. Test at production complexity.
2. **"It's a reasoning model, so it'll follow complex instructions better."** Current evidence suggests the opposite can be true — CoT reasoning diverts attention from constraint tokens, and reasoning-tuned models sometimes show *worse* strict IF than general instruct models.
3. **"I'll fix it with better prompts."** Prompt engineering (→ Section 10) can help, but native IF capability sets the ceiling. If the model fails basic negation or compound constraints, prompting is unlikely to reliably compensate.
4. **"IFEval score is 85%, so it's fine."** Models tend to overfit to specific IFEval constraint types. Your custom constraints may not be represented. Run your own smoke test.

> → *For systematic IF evaluation, see Part II. For prompt engineering techniques, see Section 10. For system prompt design, see Section 7B.2. For refusal boundaries, see Section 3B.3.*

---

## 4.3 🔴 Structured Output Reliability
### "Can it produce machine-readable output consistently?"

Every pipeline that parses model output programmatically depends on structured output reliability — tool use, agent workflows, data extraction, API integrations. When the model cannot produce valid, schema-compliant JSON consistently, the pipeline doesn't degrade gracefully. It crashes.

This subsection uses **JSON as the reference format** because it dominates LLM pipelines. Findings apply to JSON unless stated otherwise; exceptions for XML, YAML, or SQL are noted where behavior differs.

**How 4.3 relates to 4.2:** Instruction following (4.2) covers the general ability to follow any constraint. Structured output narrows to the case where failure is often **binary** — the JSON either parses or it doesn't. The "format override under content pressure" pattern described in 4.2 is the general case; the failures detailed here are its most consequential manifestation.

### What Drives Native Structured Output Capability

**Code training helps but is not sufficient.** A "code model" does not automatically produce better JSON. The RANLP 2025 study ("Hidden Cost of Structure") finds no consistent advantage for code-pretrained models on general JSON-structured QA tasks. Code training improves syntax awareness but does not predict schema faithfulness — the ability to match field names, respect types, and follow provided schemas accurately.

**Structured-output SFT is a stronger predictor.** Models with explicit training on schema examples, API response pairs, or function-call datasets tend to outperform code-only models on schema compliance. StructEval (2025) shows that training exposure to specific formats predicts native capability — JSON and YAML are near-saturated (>90% scores across many models) while TOML, SVG, and Mermaid remain challenging.

**Prompting strategy matters substantially** for mid-sized models (4–14B). LLMStructBench (2025) reports that prompting approach affects JSON validity more than model size in this range. Schema-aware prompting — providing a JSON schema plus an example instance — yields high validity even from smaller models. *(This is a capability observation; prompt engineering techniques belong in Section 10.)*

**No clean minimum parameter threshold.** In current benchmarks, the best 8–14B models with good prompts approach GPT-4o on many structured output tasks. Training profile and prompting matter at least as much as scale. *(⚠️ Benchmark results may not generalize to all production use cases.)*

### The Syntax-Semantics Gap

For operators who rely on constrained decoding (JSON mode, grammar constraints, guided generation), this is the concept that determines whether "it works" actually means "it works correctly":

**Constrained decoding guarantees valid syntax. It does not guarantee correct content.**

The RANLP 2025 study demonstrates this concretely: JSON grammar constraints consistently improve structural validity but **reduce task accuracy** for instruction-tuned models. Log-probability analysis reveals the mechanism — constraints force models away from high-confidence natural-language continuations toward lower-confidence structured tokens, pushing the model off its preferred semantic path to satisfy syntactic requirements.

**This effect is not universal, however.** The EACL 2026 study shows that for well-trained models with dedicated schema-aware SFT (GPT-4o class), structured formats have no causal impact on answer accuracy in 43/48 tested scenarios. The syntax-semantics gap appears to be a **training quality indicator**: models that need external constraints to produce valid JSON tend to suffer semantic degradation under those constraints. Models that produce valid JSON natively tend not to.

There is also evidence (synthesis across multiple studies) that format instructions consume part of the model's reasoning capacity — a "format tax" where complex reasoning and strict formatting compete for the same cognitive budget. A common mitigation pattern is a two-pass approach: generating reasoning or content in freeform first, then reformatting to the target structure in a second pass. *(→ Section 10 for implementation details.)*

**Operator rule of thumb:** If your model needs JSON mode to produce valid JSON, expect its semantic accuracy to be *lower* with JSON mode than without. JSON mode rescues syntax — always evaluate semantic accuracy separately.

### Failure Taxonomy

The most dangerous structured-output failures are not invalid JSON — a parser catches those immediately. The dangerous failures are **valid JSON with wrong content**: missing keys, wrong types, hallucinated values. The parser reports success while downstream systems process garbage.

| Failure mode | What happens | When it tends to appear |
|---|---|---|
| **Nesting depth collapse** | Structural integrity breaks at depth 4+ with arrays of objects | Complex schemas. LLMStructBench dropped deep-nesting scenarios because no model produced usable results. |
| **Output-length degradation** | More missing values, wrong values, and errors as output grows — clustering toward the end and in deeply nested sections | Large arrays (20+ items), long extractions |
| **Schema hallucination** | Extra fields, changed types (string ↔ integer), renamed keys | Ambiguous natural language descriptions. Autoregressive generation optimizes local likelihood, not global schema satisfaction. |
| **Filler hallucination** | Required fields filled with plausible but fabricated content instead of null | Source content doesn't contain all required information |
| **Partial validity** | JSON parses but violates schema — one wrong type, one missing key | Common — LLMStructBench shows "almost correct" as the dominant failure mode |
| **Extreme schema failure** | Schemas with 360+ fields approach total failure even in frontier models | Enterprise-scale extraction |

### Function Calling as Structured Output

Function calling follows the same failure patterns as general structured output, with one additional property that makes it especially consequential:

**Unrecoverability.** ToolPRM research shows that early structural mistakes in function calls tend to propagate through subsequent steps. Agent reliability degrades **super-linearly** with the number of chained tool calls — the first call's structural quality tends to set the ceiling for the entire agent chain. Models with function-calling-specific SFT produce more reliable tool calls than models with only general code training.

**Error taxonomy:** Wrong function name, missing required arguments, extra/hallucinated arguments, wrong argument types/values. Process-level supervision (ToolPRM) that labels each step of a function call measurably reduces these errors.

### Precision Surfaces

Current evidence suggests that quantization affects structured output *semantics* more than *syntax* — a pattern consistent with the Weakness Magnifier described in 4.1:

| Surface | What tends to happen | Evidence quality |
|---|---|---|
| **Weight precision** | JSON parseability is relatively robust under Q4. Degradation shows up in *field-level accuracy* — wrong values, missing data — not in broken brackets. Small models (1–3B) are more vulnerable. | Moderate (multiple indirect sources) |
| **KV-cache precision** | Theoretical concern: compressed KV may lose nesting-tracking over long structured outputs. | ⚠️ Thin — no study isolates this for JSON specifically |
| **Compute precision** | FP8 accumulation underflow could theoretically flip structural tokens at formatting boundaries. | ⚠️ Thin — hypothesis, not validated |

**After quantization, re-test field correctness** (are the values right?), not just validity (does it parse?). Schema fidelity tests matter more than JSON parsers.

### Quick Diagnostic: The 5-Minute Structured Output Test

*(Operator heuristic — consistent with diagnostic pattern from 4.1 and 4.2:)*

| Test | What to do | Prompts |
|---|---|---|
| **Nesting depth** | Request JSON at depth 2, 3, 4, 5 from short descriptions. Run parser + schema validator. | 5–10 |
| **Schema fidelity** | Provide explicit schema (10+ fields, mixed types). Check exact match on types, names, required fields. | 10–20 |
| **Long-output** | Array of 20+ items with nested objects. Check if end is still valid and schema-compliant. | 3–5 |
| **Edge cases** | Content with missing info. Check: null? empty array? hallucinated filler? | 5–10 |
| **Native vs. constrained** | Same prompts, once without JSON mode, once with. Compare *semantic* accuracy, not just validity. | Same prompts |

**Rule of thumb:** If a model cannot pass roughly 10 nesting/schema cases natively (without JSON mode), enabling JSON mode is unlikely to improve semantic accuracy — it masks the syntax problem while content quality may degrade further. *(Operator heuristic, not a validated threshold.)*

### Common Traps

1. **"JSON mode guarantees correct output."** It guarantees valid *syntax*, not correct *content*. Models under grammar constraints can fill valid structures with hallucinated values — and the parser won't catch it.
2. **"The model produces perfect JSON in my tests."** Did you test at depth 4+? With 20+ items? With missing data? Structured output quality degrades with complexity — test at production scale, not demo scale.
3. **"It's a code model, so JSON will be fine."** Code training improves syntax awareness but not schema faithfulness. A general instruct model with structured-output SFT can outperform a code model on schema compliance.
4. **"I'll add JSON mode and the problem is solved."** If the model needs JSON mode to produce valid JSON, it will likely produce semantically worse content with it than without. Rescue syntax, then evaluate semantics separately.
5. **"Quantization broke my JSON."** More likely: quantization broke the *values inside* your JSON. Syntax tends to survive; semantic accuracy does not.
6. **"Agent loops will self-correct tool-call errors."** Structural errors in early function calls tend to cascade. Multi-step agent reliability degrades super-linearly with step count — expect propagation, not self-correction.

> → *For constrained decoding mechanics, see Section 6/7. For function calling API protocol, see Section 8.2. For structured output enforcement via API, see Section 8.3. For prompt engineering approaches, see Section 10.*

---

## 4.4 🟡 Consistency & Reproducibility
### "Will it give me the same answer twice?"

> ⚠️ **Cross-Layer Note:** This subsection describes an observed behavior shaped by model, runtime, and configuration together. It is included in Section 4 because the operator first encounters it as a capability question ("why does my model give different answers?"), but the full causal chain extends into sampling parameters (Section 7B.1), engine determinism (Section 6), and numeric precision (Section 3D).

When an operator runs the same prompt twice and gets different answers, the natural assumption is that something is wrong. Often, nothing is wrong — the variation is inherent to how LLMs generate text. But sometimes the variation signals a real problem: unstable precision, aggressive quantization, or engine-level non-determinism that undermines production reliability. Knowing the difference matters.

### Three Levels of Consistency

"Consistency" is not one thing. The operator needs to distinguish which level matters for their use case:

| Level | What it means | When it matters |
|---|---|---|
| **Exact reproducibility** | Same tokens, same order, identical output | Debugging, regression testing, audit trails, CI/CD |
| **Structural consistency** | Same format, same tool-call structure, same schema — wording may vary | Pipelines parsing model output (connects to 4.3) |
| **Semantic consistency** | Same underlying answer and conclusions — phrasing may differ | Most production use cases where users care about correctness, not exact wording |

Most operators need semantic consistency. Few need exact reproducibility. But those who do — audit trails, regulatory requirements, automated testing — face a harder problem than they expect.

### Baseline Variance: What's Normal at Temperature = 0?

The common assumption that temperature=0 guarantees identical output is wrong. An ACL 2025 study ("Non-Determinism of 'Deterministic' LLM System Settings") ran five hosted models at temperature=0 on eight tasks, 10 runs each. The finding: accuracy varied by up to 15 percentage points across identical runs. Systems that users expect to be deterministic are often "highly non-deterministic."

**What causes variance at temperature=0:**

- **Floating-point non-associativity.** (a+b)+c ≠ a+(b+c) in floating-point math. When parallel GPU threads sum values in different orders across runs, the rounding differences can change which token wins the argmax decision.
- **Dynamic batching.** When multiple requests share GPU resources, the execution order changes which intermediate values are computed first, altering results. This is the most common source of non-determinism in production serving.
- **Tensor parallelism.** Multi-GPU All-Reduce operations across devices introduce additional ordering variance.
- **Flash attention kernel non-determinism.** Some optimized attention implementations do not guarantee identical results across runs.

**Consistency level expectations at temperature=0:**
- *Exact reproducibility:* Often not guaranteed by default. Requires explicit engine configuration and controlled environment.
- *Structural consistency:* Tends to be high (same JSON structure, same tool calls) but is not formally guaranteed. *(⚠️ Inferred from practitioner experience — not directly measured in published studies.)*
- *Semantic consistency:* Generally high for factual tasks, lower for open-ended generation. Quantitative cross-task variance data remains sparse.

### Seed-Based Reproducibility: Engine-Dependent and Limited

Setting a random seed is the most common approach to reproducibility, but its effectiveness varies by engine:

**vLLM** does not guarantee reproducibility by default. To achieve it, operators must set a seed in SamplingParams, disable multiprocessing, and control hardware/version. Online serving (`vllm serve`) does not support reproducibility at all due to scheduling non-determinism. Reproducibility only holds on the same hardware and vLLM version. *(Source: vLLM reproducibility docs, v0.9.x)*

**TensorRT-LLM** can produce deterministic builds via `FORCE_DETERMINISTIC=1`, but kernels are still subject to system noise during profiling. Determinism comes at a performance cost.

**llama.cpp** generally respects `--seed`, but results may still vary with long conversation history or different precision backends.

**The practical implication:** Exact token-level reproducibility is opt-in and costly. *(⚠️ Estimates of 20–50% inference slowdown circulate in practitioner discussions; precise overhead depends on engine, hardware, and workload.)* Most production systems should target semantic or structural consistency rather than bitwise identity, unless regulatory or audit requirements demand it.

Research on deterministic inference (LLM-42, 2026) frames dynamic batching as the primary obstacle and proposes scheduling-based solutions, but these are not yet widely available in standard engines.

### Quantization and Consistency

Quantization changes the model's output distribution in ways that standard quality metrics often miss. The evidence is indirect but directionally clear:

**Weight precision:** 4-bit quantization typically maintains ~99% of average quality on standard benchmarks at large scale (72B). But average quality can mask increased *variance* — the model may answer correctly most of the time but fail unpredictably on specific prompts. This risk grows for smaller models where quantization noise is a larger fraction of the signal.

**KV-cache precision:** 4-bit KV-cache quantization can cause losses of up to 59% on long-context retrieval. For multi-turn consistency, aggressive KV compression may cause the model to "forget" earlier context, producing inconsistent answers across conversation turns even when the underlying question hasn't changed.

**Compute precision:** The intermittent instruction-following failures described in 4.2 — where a model succeeds 8 out of 10 runs at the same task — are plausibly linked to low-precision accumulation flipping close decisions at structural boundaries. Direct isolation of compute precision as a variance source is not yet published, but the mechanism is physically plausible and consistent with observed behavior.

*(⚠️ No published work directly measures "output variance with same seed before vs. after Q4." Current evidence on quantization and consistency is indirect, via safety and robustness studies.)*

### The Consistency-Creativity Tradeoff

Temperature, top_p, and top_k control the randomness of token selection. Lower values produce more consistent output; higher values produce more diverse and creative output. This is well-understood qualitatively but poorly quantified:

- **Temperature ≤0.3** is commonly recommended for structured output and tool calls — minimizes variation at the cost of repetitive or rigid output.
- **Temperature 0.7–1.0** is typical for creative generation — increases diversity but also increases hallucination rate and inconsistency.
- **The tradeoff operates on an already non-deterministic substrate.** Even at temperature=0, hardware and scheduling introduce variation. Temperature adds *intentional* randomness on top of *unintentional* non-determinism.

*(These are practitioner conventions, not rigorously validated thresholds. Configuration details belong in Section 7B.1.)*

### Quick Diagnostic: The 5-Minute Consistency Test

*(Operator heuristic — assess all three consistency levels:)*

| Test | What to do | What it catches |
|---|---|---|
| **Repetition stress test** | Run same complex prompt 5× at temperature=0. Compare: are outputs identical? How much do they vary? | System-level non-determinism (exact reproducibility) |
| **Seed validation** | Set a fixed seed, run alone vs. run with concurrent requests. Compare outputs. | Batch-invariant determinism |
| **Structural consistency** | Run same structured-output prompt 5×. Check: is the JSON schema identical each time, even if values vary slightly? | Format stability for pipeline reliability |
| **Quantization variance** | Same prompt, 5× at FP16 vs. 5× at Q4. Compare variance between groups. | Precision-induced consistency loss |
| **Task-type baseline** | Compare variance on factual Q&A vs. creative writing prompt under same settings. | Establishes "normal" variance range for the model |

**Interpretation:** Any deviation in the first 100 tokens at temperature=0 is a strong indicator of active system-level non-determinism — not necessarily a problem, but a signal that exact reproducibility will require explicit engine configuration. If Q4 variance is measurably higher than FP16 variance, the model's weights are likely too compressed for that task's complexity.

> → *For sampling parameter configuration, see Section 7B.1. For engine determinism implementation, see Section 6. For precision mechanics, see Section 3D. For systematic consistency evaluation, see Part II.*