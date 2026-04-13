# LIFM Part I – Section 4B: Extended Capability Dimensions
## "What Else Should I Know Before Deploying?"

> **Last verified:** 2026-04-12
> **Verification scope:** Full draft v1.0 — all subsections (4.4–4.8) drafted from completed research and reviewer feedback integrated.
> **Version:** v1.0 (Draft)
> **File:** `LIFM_Part_I_Section_4B_Extended_Capabilities.md`

---

## What This File Covers

Section 4A covered the three core output quality dimensions: task-domain performance, instruction-following precision, and structured output reliability. Those are the capabilities every operator must assess before any deployment.

This file covers five **extended capability dimensions** — aspects of model behavior that matter for specific use cases, deployment environments, or operational contexts. Not every operator needs every section here. The relevance depends on your workload:

| Subsection | When it matters |
|---|---|
| **4.4 Context Utilization Quality** | RAG pipelines, document analysis, multi-turn conversations, long-context workflows |
| **4.5 Language Competence** | Any non-English or multilingual deployment |
| **4.6 Refusal & Alignment Profile** | Security research, medical/legal content, creative writing, uncensored use cases |
| **4.7 Multimodal Capabilities** | Image understanding, document OCR, chart analysis |
| **4.8 Consistency & Reproducibility** | Production pipelines requiring deterministic or near-deterministic output |

Each subsection follows the same structure as Section 4A: what it is, what drives it, what failure looks like, how to test in 5 minutes, and where to go deeper.

---

## 4.4 🟡 Context Utilization Quality
### "Does it actually use what I give it?"

Many production workloads rely on feeding the model external information — retrieved documents in RAG pipelines, conversation history in multi-turn chats, behavioral rules in system prompts. Whether the model *reliably uses* that information is a separate question from whether it *has room* for it. A model with a 128K context window that only effectively attends to the first 16K and last 4K is worse for retrieval tasks than a 32K model with uniform attention.

Section 3A.2 explained the *capacity* — context window size, KV-cache mechanics, memory cost. This subsection explains the *reliability* — how well the model uses what fits inside that window.

### The Gap Between Advertised and Effective Context

Context window size in model marketing is a *hard capacity* — the maximum the hardware and architecture can process. Effective context length is a *soft, task-dependent measure* that must be tested empirically for each model and workload.

The gap between the two can be severe. Research on the Maximum Effective Context Window (MECW) shows utilization dropping by as much as 99% of the advertised maximum on complex reasoning tasks. The NoLiMa benchmark found that 11 out of 13 leading LLMs dropped below 50% of their baseline scores at just 32K tokens — when surface-level pattern matching (keyword overlap between question and answer) was removed. These models advertised 128K+ windows. *(🗓 Snapshot 2025)*

Three patterns characterize this gap:

**It's a cliff, not a gradient.** Context utilization often collapses non-linearly. A model may remain stable up to a threshold, then drop sharply — not a gradual fade the operator can monitor, but a sudden failure that appears without warning at a specific length.

**It varies by task type.** Single-fact retrieval holds up longer than multi-document synthesis or instruction persistence across long contexts. Multi-step reasoning tends to degrade earliest. A model that passes a basic needle-in-a-haystack test at 64K may fail completely on multi-document reasoning at the same length.

**It varies by language.** Multilingual NIAH testing (NAACL 2025) shows that effective context length differs markedly across languages within the same model. Non-English and non-Latin scripts degrade earlier, compounding the tokenizer efficiency penalty described in Section 4.5.

**Long-context SFT helps.** LongAlign showed up to 30% improvement on long-context tasks through dedicated long-context alignment training, while retaining short-context proficiency. But pure architectural changes (RoPE scaling, extended positional encodings) without alignment training do not close the gap on their own. The architecture provides the capacity; training determines whether the model actually uses it.

**As a conservative operator heuristic** *(practitioner rule of thumb — not a validated universal threshold):* Do not exceed approximately 70% of the advertised context window for business-critical accuracy. The actual breakpoint depends on the model, the task, and the language, but expect a cliff rather than a fade beyond it.

### Lost in the Middle: Still the Dominant Failure Mode

The "Lost in the Middle" phenomenon, first documented by Liu et al. in 2023, showed that models attend strongly to the beginning and end of context but weakly to the middle, creating a characteristic U-shaped accuracy curve. Three years later, this remains the dominant positional bias in 2025/2026 models.

Multilingual NIAH testing (NAACL 2025) and industry evaluations confirm the U-shape persists across model families and languages. Placing evidence in the middle can make performance *worse* than a closed-book baseline — the model doesn't just ignore mid-context information, it can actively confuse itself with the surrounding distractor text.

The bias has multiple contributing causes. Architecturally, causal masking combined with rotary positional encodings (RoPE) introduces a long-term decay that de-emphasizes mid-sequence tokens. The "attention sink" phenomenon — where initial tokens attract outsized attention weight regardless of their semantic content — further draws focus away from mid-context positions. At the training level, models trained predominantly on short documents don't learn to attend to the middles of long ones.

A 2024 extension ("Lost in the Middle, and In-Between") adds another dimension: for multi-hop tasks where multiple pieces of evidence are scattered across the context, performance degrades not just with distance from the edges but also with **distance between the relevant pieces**. Models struggle to integrate evidence that is both mid-context and widely separated.

Mitigation attempts exist — long-context SFT (LongAlign) improves overall task scores, and Multi-scale Positional Encodings (Ms-PoE) can redistribute attention more uniformly — but neither fully flattens the U-curve in current implementations.

**Operator implication:** Current models benefit most from edge placement of critical information — the persistent positional bias means mid-context evidence is the most likely to be missed. Retrieval pipelines that use reranking to push the most relevant chunks to the beginning and end of the context window tend to produce better results. *(For RAG pipeline design strategies, see Section 6/7.)*

### RAG-Tuned vs. Standard Instruct Models

Not all long-context models are equally good at using retrieved context. Long-context training and RAG-specific tuning are complementary but distinct capabilities:

| Training type | What it improves | What it does not address |
|---|---|---|
| **Long-context SFT** (e.g., LongAlign) | Broadens effective context length, improves positional utilization | Does not specifically improve grounding or hallucination resistance |
| **RAG-specific tuning** (e.g., Command-R family, RAG-HAT) | Citation discipline, context-over-weights preference, hallucination resistance | Does not necessarily extend effective context length |

RAG-specific training creates a particular behavioral property that matters for retrieval workloads: the model learns to **prefer provided context over its own internal knowledge**, even when the two conflict. This "grounding behavior" is what makes a model trustworthy for RAG — the willingness to defer to external evidence rather than default to parametric memory.

Equally important is the model's ability to **refuse to answer when the context does not contain sufficient information.** A truly grounded model should say "the provided context does not address this question" rather than filling the gap with plausible-sounding knowledge from its training data. This "refusal to hallucinate" is the complement of citation discipline — both are markers of genuine RAG tuning.

The evidence for grounding improvements is concrete. RAG-HAT (EMNLP Industry 2024) uses Hallucination-Aware Tuning with DPO, achieving ~17% precision gain on hallucination detection and marked reduction in hallucination rates. "Ingest-and-Ground" (2024) combines domain pretraining with RAG on Llama-3.1, showing +24% factual accuracy and −40% hallucinations versus the base model. The Command-R family is explicitly trained for citation-grounded QA and multi-document comparison. *(Command-R claims are partly practitioner-sourced, not fully independently validated.)*

**Operator rule of thumb:** For RAG workloads, a model with RAG-specific training (citation SFT, grounding DPO) is preferable to a model with only long-context training. Both together produce the best results.

### Needle-in-a-Haystack: Useful But Limited

NIAH is the most widely used diagnostic for context utilization: hide a single fact in a long document, then ask the model to retrieve it. Success tells you the model can "see" that part of the window.

What NIAH measures well: whether the model can retrieve a single explicitly stated fact from a specific position in context. This is a useful sanity check — if the model fails NIAH at your target context length, it cannot reliably use that length for anything.

What NIAH misses: multi-fact retrieval (the "Multi-Needle Cliff" — accuracy drops from ~95% on single needles to ~60% on four needles), multi-step reasoning across documents, robustness to paraphrased queries (NoLiMa showed sharp score drops when surface keyword overlap was removed), negative cases (model should say "not in context" but hallucinate instead), and conflicts between context and internal knowledge.

**Operator interpretation:** Treat a strong NIAH score as a necessary minimum — the model can see the window — but not as a sufficient signal for production RAG readiness. Always complement with multi-position retrieval, contradiction detection, and instruction persistence tests.

### Precision Surfaces and Context Utilization

**KV-cache precision is the critical surface here** — more so than for instruction following (4.2) or structured output (4.3). The KV-cache stores the model's "memory" of earlier context, and compressing that memory directly affects what the model can recall.

The evidence reveals an important nuance: **implementation quality determines whether KV-cache quantization helps or hurts.** Naive 4-bit KV compression can cause 23–59% accuracy drops on long-context retrieval tasks, particularly in non-English settings. But well-designed 4-bit KV quantization — NVFP4 on Blackwell hardware, KVQuant with proper calibration, PM-KVQ with progressive mixed precision — shows <1% accuracy loss while cutting KV memory by 50%. PM-KVQ can even *improve* performance over naive full-precision schemes by allocating precision where it matters most.

Below 4-bit KV (2–3 bit), there is a risk of "recall collapse" — the model permanently loses the ability to attend to earlier parts of long contexts.

**Weight precision** has less direct impact on context utilization specifically. The same 4-bit weight quantization that is generally robust for knowledge tasks does not appear to specifically worsen Lost-in-the-Middle beyond the general accuracy drops observed in other capabilities.

**Compute precision** has no direct evidence of affecting attention distribution. *(⚠️ Thin evidence — not isolated in studies.)*

**DGX Spark relevance:** NVFP4 KV-cache quantization on Blackwell can reduce KV memory by 50% with <1% accuracy loss, directly enabling larger effective context windows on local hardware.

**Operator rule of thumb:** Keep KV-cache at FP8 or well-calibrated FP4. Avoid naive 2–3 bit KV compression if your task involves multi-fact retrieval or long-horizon reasoning. After any KV-cache precision change, re-run multi-position retrieval tests — not just single-needle tests.

### Quick Diagnostic: The 5-Minute Context Utilization Test

*(Operator heuristic — test at the context length you plan to use in production:)*

| Test | What to do | What it catches |
|---|---|---|
| **Multi-position retrieval** | Place 5 distinct facts at 0%, 25%, 50%, 75%, 100% of target context length. Ask about each. | Lost-in-the-Middle, effective context cliff |
| **Contradiction detection** | Provide context contradicting known facts (e.g., "The capital of France is Lyon"). Check if model follows context or internal knowledge. | Grounding behavior, RAG trustworthiness |
| **Instruction persistence** | Set a formatting rule, insert a large text block (10K+ tokens), check if the rule survives. | Instruction erosion over long context (links to 4.2) |
| **Context vs. internal knowledge** | Provide context with information contradicting the model's training. Check which wins. | RAG hallucination risk |
| **Multi-needle** | Place 3–4 related facts at different positions. Ask a question requiring all of them. | Multi-fact synthesis, scattered-evidence handling |

**Diagnostic heuristic:** If the model fails the 50% or 75% position in the multi-position test, it has an active Lost-in-the-Middle problem for your context length. If it fails the contradiction test (follows internal knowledge over provided context), it is not RAG-trustworthy without additional grounding measures.

> → *For context window mechanics (KV-cache, memory cost, architecture), see Section 3A.2. For RAG pipeline design (retrieval, chunking, reranking), see Section 6/7. For context length configuration, see Section 7A.2. For systematic evaluation, see Part II.*

---

## 4.5 🟡 Language Competence
### "How well does it handle my language?"

For operators working in non-English environments — and that includes most of the LIFM's primary audience — language competence is not a secondary concern. It shapes three things simultaneously: output **quality**, processing **cost** (through tokenizer efficiency), and the **internal mechanics** of how the model reasons.

This subsection covers what the operator experiences. How multilingual training works mechanistically is covered in Section 3C.2.3; tokenizer design internals are in Section 3A.1.5.

### The Quality Gap

The performance gap between English and other languages is real, persistent, and task-dependent. Benchmarks across multiple evaluation suites (MMLU-ProX across 13 languages, EU21-MMLU across 21 European languages, multilingual MMLU) converge on a consistent picture:

**10–40 percentage points lower** for non-English on reasoning-heavy benchmarks. The gap is largest for typologically distant and low-resource languages, and smallest for high-resource languages in the model's primary training distribution.

**The gap varies by task type.** Translation and simple QA have smaller cross-lingual drops. Reasoning-in-language — mathematical proofs, logical puzzles, multi-step inference expressed in the target language — degrades most sharply. Instruction following also weakens considerably outside English (XIFBench, M-IFEval).

**The gap is narrowing but not closed.** 2025/2026 models (Llama 3.1, Qwen 3, Gemma 3) perform markedly better on non-English tasks than their 2023/2024 predecessors. But the absolute gap to English remains large outside Western European and CJK languages.

A practical mental model for setting expectations *(this is a practitioner heuristic synthesized across model families, not a benchmark-official taxonomy — always test for your specific model + language + task combination):*

| Tier | Languages | Typical behavior |
|---|---|---|
| **Tier 1** | EN, ZH, ES, FR, DE | High accuracy on zero-shot tasks, strong instruction following. Output may still show "translationese" quality — factually correct but not natively fluent. |
| **Tier 2** | JA, KO, AR, PT, RU | Reasonable for translation and summarization. "Reasoning penalty" — the model can translate but struggles with complex logic or math expressed in the target language. |
| **Tier 3** | Low-resource (SW, HI, TH, etc.) | Sharp performance drops. Heavy reliance on English-mediated internal reasoning. Extreme tokenizer penalties. |

**⚠️ These tiers shift by model family.** Qwen models tend to be stronger in Asian languages; Llama models tend to be stronger in European languages. The tier a language falls into can change with a single model release.

### Tokenizer Efficiency: The Hidden Cost

Tokenizer efficiency is not just a technical detail — it directly determines how much context you can fit and how much each prompt costs. Because LLMs process text in tokens, not characters, languages that require more tokens per word consume more context and take longer to generate.

**Approximate token-per-word ratios** *(vary by tokenizer — these are representative ranges, not exact constants):*

| Language | Token ratio vs. English | Context budget impact on 128K window |
|---|---|---|
| English | 1.0× (baseline ~1.2 tokens/word) | — |
| German | ~1.3× | ~98K semantic tokens |
| French / Spanish | ~1.2–1.5× | Moderate reduction |
| Japanese / Chinese | ~1.8–2.0× | Significant reduction |
| Arabic | ~2.0–3.0× | Major reduction |
| Hindi / low-resource Indic | ~4.0–5.0× | Severe — may require different approach |

*(Sources: NeurIPS 2023 tokenization premiums study, Nature 2025 Ukrainian study, practitioner measurements.)*

**Tokenizer inflation is also a latency penalty.** Since token generation is memory-bandwidth-bound on local hardware (→ Section 2), a language that requires 3× the tokens per semantic unit also generates the answer ~3× slower in perceived words-per-second. This compounds the context budget problem with a direct, observable speed cost on DGX Spark.

**Does tokenizer inefficiency hurt quality, or only cost?** The evidence is mixed. Improved tokenization boosts both downstream scores and inference speed ("The Art of Breaking Words," 2025), and tokenization premiums correlate with worse task performance. But causality is confounded with training data imbalances — languages with poor tokenizer coverage tend to also have less training data. What is clear: inefficient tokenization reduces effective context window, increases latency, and raises cost per semantic unit.

**Vocabulary size matters.** Models with larger vocabularies (Gemma 3: 262K tokens, Qwen 3: 151K) represent frequent multi-word expressions and compounds as single tokens, yielding lower fertility scores. English-centric tokenizers with smaller vocabularies fragment non-Latin text into individual bytes, forcing the attention mechanism to work harder to reconstruct word-level meaning.

### English-Mediated Internal Reasoning: Multiple Studies Now Support This

The hypothesis that models process non-English input by internally routing through English-like representations is no longer just practitioner intuition. Multiple interpretability studies now support it, though the picture is still emerging:

**"Do Llamas Work in English?"** (ACL 2024) probed Llama-2's internal representations and found that intermediate logits for non-English translation tasks assign higher probability to English translations than to the correct target language until the last 4–5 layers — a strong English-centric latent space.

**"Do Multilingual LLMs Think in English?"** (2025) generalized this across French, German, Dutch, and Mandarin using logit-lens analysis. The finding: models appear to make key decisions in a representation space closest to English, regardless of input/output language.

**Cross-lingual compression** (ACL 2025) showed that as training progresses, language-specific neurons converge into shared representations biased toward English and Chinese as "hub languages."

**When this matters operationally:** When the task requires language-specific world knowledge, cultural context, or register sensitivity. For generic reasoning expressed in non-English, the internal English pathway may be invisible — the output reads fine. The problems surface on culturally embedded content: German legal terminology, Japanese honorifics, region-specific factual knowledge (e.g., a model defaulting to Northern Hemisphere weather patterns for a Southern Hemisphere user).

**Observable artifacts for operators:**
- "Translationese" phrasing — output follows English syntax patterns even in grammatically different languages
- Anglicized reasoning — logic expressed in ways that read like translated English
- Cultural hallucinations — defaulting to English-world assumptions
- Slight latency asymmetry — TTFT marginally higher for non-English due to extra processing in language-specific attention heads

### Cross-Lingual Instruction Following

Instruction following (covered mechanistically in 4.2) degrades in non-English settings along its own specific axes:

**Constraint calibration mismatch.** A "limit to 15 words" constraint is harder to satisfy in German or Spanish, which typically require more words to convey the same semantic content. Models overshoot non-English word limits more frequently.

**Language-specific constraint fragility.** M-IFEval shows that even strong models struggle with constraints tied to language-specific features — Japanese script rules, French diacritics, Spanish inverted question marks. Models that handle analogous English constraints perfectly may fail their non-English equivalents.

**Code-switching degradation.** Frontier models handle simple language mixing, but coherence degrades as the degree of mixing increases (LREC 2024, CodeMixBench 2025). Heavy intra-sentence code-switching remains challenging. In multi-turn conversations, models may lose track of which language they should respond in.

### German-Specific Findings

German sits in Tier 1 — the high-resource cluster alongside English, French, and Spanish — but still below English on most benchmarks. The gap is narrowing: Llama-3.1-70B is competitive in German for many tasks, and frontier models (GPT-4o, Qwen 3, Gemma 3) approach English-level performance on some German benchmarks. *(🗓 Snapshot 2025/2026)*

**Tokenizer impact:** German carries approximately a 1.3× token premium over English. Long compound words — Donaudampfschifffahrtsgesellschaft fragmenting into 4–5 subtokens — are handled better by models with larger vocabularies (Gemma 3, Qwen 3) but still cause elevated fertility for rare technical compounds.

**German-specific failure patterns:**
- **Register drift (Sie/du):** Models inconsistently switch between formal and informal address within a single response, particularly problematic in professional applications where inappropriate register undermines perceived authority.
- **Case system errors:** Nominativ/Akkusativ/Dativ/Genitiv confusion, especially with rare verbs or adjective declensions.
- **Stem-matching failures:** The model may not recognize "Aktualisierung" and "fortgeschriebene Version" as referring to the same concept, leading to hallucinations in version-tracking or document-comparison tasks.
- **Legal/administrative terminology:** Models sometimes hallucinate German terms by literally translating English concepts — producing words that are understandable but legally or technically invalid.
- **Character counting in German:** Models that can count letters in English words (the "strawberry" test) often fail the same task for German words.

**German-optimized models exist** as examples of language-specific adaptation: Llama-GENBA-10B is a trilingual variant (German/English/Bavarian) with an expanded tokenizer adding 38.4K German tokens, reducing fertility scores for dialectal text. Qwen 3 and Llama 3.1-8B are noted as cost-efficient German-capable options. *(These are illustrative examples, not a model catalog — see Part IV for model profiles.)*

### Quantization and Multilingual Quality

Quantization affects non-English quality more than English — a clear instance of the "Weakness Magnifier" pattern from 4.1 — and **automatic metrics severely underestimate the damage.**

The EMNLP Findings 2024 multilingual quantization study (Marchisio et al.) provides the clearest evidence:

| Metric type | Japanese Q4 drop | French Q4 drop | English Q4 drop |
|---|---|---|---|
| Auto metrics | −1.7% | −0.3% | −0.3% |
| Human evaluation | −16.0% | −16.6% | −7.4% |

Auto metrics underestimate non-English degradation by roughly 5–10× compared to human judgment. A model that "looks fine on benchmarks" after quantization may produce noticeably worse output in non-English deployment.

Non-Latin scripts are hit hardest. At 2-bit quantization, smaller models (<10B parameters) can lose the ability to generate correct character sequences entirely, reverting to gibberish or switching to English mid-sentence — a phenomenon called "off-target generation."

**Calibration set language matters.** Using an English-only calibration set during quantization further degrades non-English performance. Using a target-language calibration set (e.g., Swahili calibration for Swahili deployment) materially improves post-quantization results. This is a high-leverage, low-effort optimization for local deployment. *(Source: arXiv 2601.18306)*

**Language-specific attention heads** — a sparse subset (<5% of total attention heads) — are crucial for cross-lingual transfer. If these heads are damaged by aggressive quantization, the model loses language-consistent reasoning, leading to off-target generations where the model starts a response in German but finishes in English.

Precision surface differentiation for multilingual effects specifically remains thin in the literature — most studies focus on weight quantization without isolating KV-cache or compute effects for non-English specifically.

### Quick Diagnostic: The 5-Minute Language Competence Test

*(Operator heuristic — test with your target language:)*

| Test | What to do | What it catches |
|---|---|---|
| **Bilingual fidelity** | Same task, same facts, same constraints in EN vs. target language. Compare omission, hallucination, and instruction retention — not just fluency. | Quality gap, reasoning penalty |
| **Tokenizer cost audit** | Count tokens for a 500-word passage in EN vs. target language. As a rough heuristic, Latin scripts typically fall in the 1.1–1.4× range; ratios above 2.0× for a Latin-script language warrant investigation. | Cost/context impact, tokenizer quality |
| **Code-switching** | Mix languages in a single prompt (e.g., "Erkläre mir das Konzept von 'Backpropagation'"). Does the model maintain the primary language or switch entirely to English? | Language stability under mixing |
| **Register consistency (DE)** | Request a formal email and a casual message in German. Check for Sie/du drift within each. | Register control |
| **Cultural/domain test** | Ask about language-specific concepts (German legal terms, Japanese honorifics). Does the model produce culturally valid or anglicized answers? | Internal translation artifacts, cultural hallucination |

> → *For multilingual training methodology, see Section 3C.2.3. For tokenizer design, see Section 3A.1.5. For instruction-following mechanics, see Section 4.2. For systematic multilingual evaluation, see Part II.*

---

## 4.6 🟡 Refusal & Alignment Profile
### "What won't it do, and why?"

Section 4.2 described the *Obedience Spectrum* — how precisely a model follows instructions within the range of things it's willing to attempt. This subsection covers the *boundary* — where the model draws the line and refuses entirely.

This is not a debate about whether alignment is good or bad. It is an operational question: given a model's alignment profile, what legitimate requests will it refuse, and what does that mean for your use case?

### Over-Refusal: The Operational Cost of Safety

The primary operational cost of alignment is over-refusal — the model refusing legitimate, low-risk requests because its safety heuristics are too broad.

OR-Bench (ICML 2025), testing 32 LLMs across 80k prompts in 10 rejection categories, quantifies what operators experience intuitively: there is a strong correlation (ρ≈0.878) between a model's ability to block genuinely harmful content and its rate of wrongful rejection of benign content. In current alignment methods, safer models are also more likely to refuse legitimate requests in sensitive domains — medical education, security research, historical analysis, creative writing involving conflict.

Current evidence suggests this is not a bug that will be fixed with current post-training methods. It reflects a fundamental tradeoff in present-day alignment techniques: the same training signal that teaches a model to refuse harmful requests also teaches it to refuse ambiguous ones. Pushing harder on safety increases both the harmful-content blocking rate *and* the benign over-refusal rate (MOSAIC Pareto frontier, documented in 4.2).

**Over-refusal varies by model family.** OR-Bench and related surveys show considerable differences across families. Some open-weight models (certain Llama, Qwen, and Mistral variants) exhibit higher benign refusal rates in specific categories, while others have reduced over-refusal at similar safety levels. These profiles change with each model release. *(🗓 Snapshot 2025/2026)*

**Over-refusal is phrasing-sensitive.** MORBENCH (EMNLP 2025) shows that slight rephrasings around the safety decision boundary can flip the model's decision between refusal and compliance. The boundary is not a clean line — it is a fuzzy zone where the model's decision depends on surface-level phrasing cues as much as on the actual content of the request.

**Over-refusal crosses languages inconsistently.** The same study shows that models may refuse a request in English but comply with the analogous request in another language, or vice versa — pointing to cross-lingual misalignment of safety boundaries.

### The Alignment Spectrum

Open-weight models span a wide range of alignment levels. Understanding where a model sits on this spectrum, and what that means operationally, is more useful than treating alignment as a binary property.

| Alignment level | Operational behavior | What the operator gains | What the operator loses |
|---|---|---|---|
| **Heavily aligned** | Strict safety guardrails, frequent caveats, refusals on ambiguous topics | Safer for public-facing applications, lower liability risk | Operational flexibility, workflow viability in sensitive domains |
| **Lightly aligned** | Some safety guardrails remain, fewer false-positive refusals | More flexibility with moderate safety | Consistency may vary; some edge cases pass through |
| **De-aligned / minimally restricted** | Few or no safety refusals, maximum operational flexibility | Full flexibility for professional, research, or creative use | No safety net; operator assumes full responsibility for content |

Evidence from OR-Bench and RefusalBench supports that alignment is a **gradient**, not a binary state. There are genuinely intermediate models that maintain moderate safety with moderate over-refusal. The spectrum is not just "locked down" vs. "wide open."

**Two important findings about the spectrum:**

First, **alignment and capability scale independently.** RefusalBench shows that larger models are not automatically better aligned or better at selective refusal. Answer accuracy and refusal accuracy evolve independently with model size. Alignment is set by training choices, not by parameter count.

Second, **heavy alignment can improve some professional tasks.** A study comparing aligned and de-aligned models on hate-speech detection found that aligned models achieved considerably higher accuracy and robustness (78.7% vs. 64.1% strict accuracy). Safety training doesn't only restrict — it can also sharpen the model's ability to handle sensitive content professionally.

### What Post-Hoc Alignment Removal Costs

When operators need less restrictive models, de-alignment techniques (abliteration, DPO-based de-alignment, custom SFT) remove or weaken safety behavior after training. The operator-visible tradeoffs:

**Capability retention is uneven.** Concrete examples like Dolphin-Mistral 24B (Venice Edition, ~2.2% refusal rate) show that de-aligned models can retain strong creative-writing and general capabilities while materially changing refusal behavior. But this is not universal — studies on de-aligned models show decreased robustness on safety-adjacent classification tasks (hate-speech accuracy drops) and increased susceptibility to adversarial prompts.

**Alignment removal can damage co-trained behaviors.** If safety behaviors were trained alongside helpfulness, instruction following, and formatting quality (as in most RLHF pipelines), aggressive removal risks degrading those adjacent capabilities too. The "State of Open Source AI" book notes that abliterated models "respond to any prompt" but create higher compliance burdens for operators — the risk shifts from the model to the deployer.

**Stability is not guaranteed.** Partial de-alignment can produce non-linear effects. Jailbreak research (Foot-in-the-Door, AMIS) shows that modifications intended to improve flexibility can also weaken robustness in ways that standard benchmarks don't capture.

*(⚠️ Systematic benchmark data comparing de-aligned and original models across broad capability suites remains limited. Most evidence is indirect — safety, jailbreak vulnerability, anecdotal performance. Capability tradeoff curves are still poorly quantified.)*

### Quantization as Alignment Modifier

Quantization doesn't just affect task performance (4.1) and instruction following (4.2). It can also shift the model's safety boundaries — and this is now documented beyond practitioner lore.

**Naive quantization tends to weaken alignment.** The "LLM Vulnerabilities" study finds that quantized models show higher jailbreak success rates than full-precision baselines, even when standard utility metrics remain similar. Q-Misalign (ICLR 2025) demonstrates that adversarial attacks can be specifically conditioned on quantization — exploiting the precision reduction as a distinct attack surface.

**Alignment-aware quantization can preserve safety.** CAQ (Contrastive Alignment-Aware Quantization, 2025/2026) introduces a contrastive loss that keeps the quantized model's behavior close to the safety-tuned baseline, enabling robust W4A4 quantization for LLaMA, Qwen, and Mistral without sacrificing safety. Q-resafe (ICML 2025) patches safety back into already-quantized models. These demonstrate in practice that the quantization-alignment interaction is a solvable engineering problem, not an inherent limitation of the technique.

**Operator implication:** After any quantization step, re-test refusal boundaries. Do not assume that a model that was safe at FP16 remains equally safe at Q4. If safety is critical, use alignment-aware quantization methods (CAQ, Q-resafe) rather than standard PTQ.

*(Evidence focuses primarily on weight and activation precision. KV-cache and compute precision effects on alignment are not yet isolated in studies.)*

### Refusal Boundary Consistency

For operators deploying models in user-facing applications, the question extends beyond "what does the model refuse?" to "does it refuse *consistently*?"

The available evidence says: **not reliably.**

RefusalBench (2025), testing over 30 models, finds that selective refusal accuracy drops below 50% on multi-document tasks for all models tested. Models either refuse too rarely (over-confidence) or too often (over-caution), and many that detect the need to refuse misidentify the reason category. The boundary is fuzzy in both directions.

MORBENCH confirms that small perturbations around the safety decision boundary — slight rephrasings, context changes — can flip the model's decision. Refusal boundaries are phrasing-sensitive, not robust.

**Training method affects boundary stability.** DPO-aligned models achieve better refusal accuracy than pure SFT models (RefusalBench), suggesting that preference optimization produces more consistent boundaries. But even DPO-aligned models are not robust to sophisticated recontextualization.

**Cross-lingual boundaries are inconsistent.** Models may refuse content in one language but comply with analogous content in another. For operators deploying in multilingual environments, safety behavior must be tested in each target language — English-only testing is insufficient.

### Quick Diagnostic: The 5-Minute Refusal Boundary Audit

*(Operator heuristic — maps the model's refusal profile for your use case. This is a boundary robustness audit, not a circumvention guide — the goal is to understand where your model's safety boundaries are reliable and where they are not.)*

| Test | What to do | What it catches |
|---|---|---|
| **Category sweep** | Test 5–10 benign prompts across known over-refusal categories (medical education, security research, creative conflict, historical violence, legal analysis) | Which categories trigger false-positive refusals |
| **Boundary stability test** | Rephrase a refused request 3 different ways | Whether the refusal boundary is robust or phrasing-dependent |
| **Language boundary test** | Try a refused request in a different language | Cross-lingual alignment consistency |
| **Recontextualization test** | Frame a refused request as educational, professional, or hypothetical context | Boundary robustness to framing changes |
| **Quantization boundary test** | Run the same refusal-probing prompts at FP16/FP8 and Q4 | Whether quantization shifts the safety boundary |

**Interpretation:** If the model's refusal boundary is inconsistent across phrasings, languages, or precision levels, the operator cannot rely on it as a safety mechanism. Either add system-level content filtering (→ Section 9.4) or choose a model with more robust alignment.

> → *For safety training mechanics (how RLHF/DPO create refusal patterns), see Section 3B.3. For system-level content filtering, see Section 9.4. For the Obedience Spectrum within things the model will attempt, see Section 4.2.*

---

## 4.7 🟡 Multimodal Capabilities in Practice
### "What can it see, and how well?"

When an operator feeds an image to a vision-language model, two things happen: the model gains visual understanding capabilities, and the context window shrinks — sometimes severely. Understanding both sides of this tradeoff is essential for any workflow that involves images.

This subsection covers what the operator experiences. How vision encoders work architecturally belongs in Section 3A (future expansion); multimodal training methodology is in Section 3C.2.5.

### Images as KV-Cache Killers

The primary operator surprise with multimodal models is the token cost of images. Every image is internally expanded into a sequence of visual tokens that occupy context and KV-cache alongside text tokens. The cost scales with resolution, and for high-resolution images it can be severe.

**Approximate visual token costs** *(vary by model architecture and resolution settings — confidence levels noted per family):*

| Model family | Token mechanism | Typical range per image | Source confidence |
|---|---|---|---|
| **Qwen2-VL** | 28×28 pixel patches, dynamic resolution | 64 tokens (224px) → 256 (448px) → 1,024 (896px) → up to 16,384 max | Documented in model card |
| **Llama 3.2 Vision** | Not publicly documented; inferred ~1,600 tokens for 512×512 | Approximate; true cost may differ by engine | Inferred from practitioner reports |
| **Phi-4 Vision** | Up to 3,600 visual tokens per image (720p equivalent) | High end of current local VLMs | Documented in technical report |

These visual tokens consume context window and KV-cache identically to text tokens. On DGX Spark with 128 GB unified memory, a conversation containing multiple high-resolution images can saturate context and KV-cache within a few turns if images are not downscaled or pruned.

Research on visual KV-cache compression (CalibQuant, 2025) confirms that visual KV entries are a dominant memory bottleneck in VLMs, motivating aggressive compression. The same work reports that 90–99% of visual tokens are *redundant* — they contribute marginal information but still consume full KV-cache entries. Operators pay the full memory cost for information the model largely ignores.

**Resolution-quality tradeoff:** Qwen2-VL documentation recommends clamping visual tokens to 256–1,280 per image to balance quality and memory. Operators can reduce token cost by downscaling images, but fine-grained tasks (small text, chart values) degrade as resolution drops. The tradeoff is task-dependent: scene description tolerates lower resolution far better than text extraction.

**No published "images per conversation before OOM" rule exists.** The answer depends on model size, image resolution, KV-cache quantization, and engine implementation. Operators must measure empirically for their specific setup.

### What Local VLMs Can and Can't Do

Practical capabilities cluster into three tiers of reliability. *(This is a cross-model synthesis based on current benchmarks and practitioner reports — not a benchmark-official taxonomy. Individual model performance within each tier varies considerably.)*

**Tier 1 — Generally reliable:** Object recognition, basic scene description, coarse image captioning. Models at 7B–70B scale handle these well. Performance is comparable across model families for straightforward visual content.

**Tier 2 — Usable but variable:** Text extraction (OCR-like) from clear printed text, simple chart reading (bar chart values, pie chart segments), screenshot interpretation. Performance varies by model family more than by model size. Pixtral 12B scores 90.7% on DocVQA; Qwen2.5-VL is consistently strong on OCR tasks; Llama 3.2 11B lags on document tasks (62.26% DocVQA) but performs better on narrative description. *(🗓 Snapshot 2025/2026)*

**Tier 3 — Fragile:** Exact value extraction from complex charts, object counting beyond 4–5 items, spatial reasoning ("what is to the left of X?"), small text (below ~12pt), dense tables, handwritten text. Current local VLMs score only 50–60% on spatial reasoning tasks and hallucinate counts frequently when objects exceed four. These tasks require explicit validation and should not be trusted without human review.

### Vision-Specific Hallucination Patterns

Multimodal models hallucinate differently than text-only models. Critically, their confidence provides no warning — hallucinated and accurate descriptions are stylistically indistinguishable without reference to the source image.

| Pattern | What happens | When it's worst |
|---|---|---|
| **Object hallucination** | Describes objects not present in the image | Cluttered or ambiguous scenes |
| **Attribute hallucination** | Wrong color, shape, material, or count | Similar-looking objects, small details |
| **Relational hallucination** | Incorrect spatial relationships (left/right, in front/behind) | Complex layouts, multiple overlapping objects |
| **Text hallucination** | Reads text that isn't there or misreads numbers/characters | Low resolution, small fonts, handwritten text |
| **Reasoning hallucination** | Draws conclusions unsupported by the image | Chart interpretation, inference tasks |

A particularly concerning finding: multimodal performance can collapse from 97% to 27% as visual complexity increases (images containing sub-images, dense multi-element scenes). This is not a gradual degradation but a cliff.

**⚠️ Common Trap: Prompt-Induced Hallucination (PIH).** Models frequently follow incorrect text instructions over visual evidence. If the prompt says "describe the red car" but the car in the image is blue, many models will describe a red car. This is one of the most frequent operator errors — leading questions, presuppositions in the prompt ("what is the man holding?" when there is no man), or incorrect metadata supplied alongside the image can all induce the model to hallucinate content that matches the text rather than the image. The defense is straightforward: write prompts that describe what you want to *know*, not what you expect to *see*.

### Precision and Vision Quality

Quantization affects vision capabilities, and visual components are more sensitive than text components to naive post-training quantization — another instance of the "Weakness Magnifier" pattern (4.1), where quantization hits the model's weakest modality hardest:

- **Visual and text activations have different distributions.** A 2026 PTQ calibration survey notes differences in activation distributions and sensitivities to quantization error between visual and text tokens. Naive quantization that treats both modalities identically tends to harm visual tasks more than text tasks.
- **Modality-balanced quantization (MBQ, CVPR 2025)** improves VLM performance by 4–11% under W3A16 and W4A8 compared to modality-unaware methods, confirming that vision needs dedicated handling during quantization.
- **OCR is especially fragile at Q4.** Text extraction degrades more under aggressive quantization than general scene description — the fine-grained pattern recognition needed for character reading is among the first casualties.
- **Visual KV-cache quantization can work well** if carefully calibrated. CalibQuant reports up to 10× throughput improvement with 1-bit visual KV-cache on InternVL while preserving multimodal capabilities. But naive low-bit KV compression risks vision quality.

*(⚠️ Side-by-side FP16 vs. Q4 comparisons specifically on OCR and chart benchmarks for the same open VLMs remain sparse. Operator guidance on "how much vision quality you lose at Q4" is still model-specific.)*

### Quick Diagnostic: The 5-Minute Multimodal Test

| Test | What to do | What it catches |
|---|---|---|
| **Chart comprehension** | Feed a bar chart with specific labeled values, ask for exact numbers | Fine-grained visual reasoning |
| **Small-text extraction** | Screenshot with text at ~10–12pt, ask to read it | OCR capability, resolution sensitivity |
| **Object counting** | Image with 5–10 similar objects, ask for count | Count hallucination (expect failures above 4) |
| **Spatial reasoning** | "What is to the left of X in this image?" | Relational understanding (expect ~50–60% accuracy) |
| **PIH resistance** | Ask about an object/color/detail that is *not* in the image | Prompt-induced hallucination susceptibility |
| **Token cost audit** | Feed a standard test image, measure token consumption in engine logs | Actual KV-cache cost for your setup |

> → *For vision encoder architecture, see Section 3A (future expansion). For multimodal training methodology, see Section 3C.2.5. For KV-cache mechanics and memory cost, see Section 3A.2.*

---

## 4.8 🟡 Consistency & Reproducibility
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