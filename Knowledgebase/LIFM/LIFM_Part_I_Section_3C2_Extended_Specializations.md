# LIFM Part I – Section 3C.2: Extended Specializations & Decision Framework
## "The Broader Landscape and How to Choose"

> **Last verified:** 2026-03-26
> **Verification scope:** Full retrofit – model landscape, evidence levels, Real Models tables, Decision Framework updated with failure-mode selection heuristic
> **Version:** v1.0

---

## What This File Covers

This is the second half of Section 3C (Specialization). Section 3C.1 covered the three core 🔴 specialization choices (General Purpose, Code, Agent) and introduced the Capability Surfaces framing, the operationalized Specialization Tax, and the 2026 Synthetic Data Shift. This file covers the remaining specialization types and provides the decision framework for choosing between them.

---

## 3C.2.1 🟡 RAG / Retrieval-Optimized
### "The Librarian"

> **Scope:** Models trained to prioritize provided context over internal knowledge. The distinction between "can process long context" and "actually grounds its answers in retrieved documents." Does NOT cover RAG pipeline architecture or retrieval system design (that is Section 6/7 territory). Does NOT cover long-context capability per se (that is 3C.2.6). Focus: what training makes a model good at retrieval-augmented tasks.

### What It Is

A retrieval-optimized model has been trained on data patterns that develop a specific behavior: **prioritize provided context over pre-trained knowledge, and ground answers in that context with citation discipline.**

This is a distinct data diet. Standard instruct models treat context as "helpful background" and freely blend it with their own knowledge. Retrieval-optimized models are trained to treat provided documents as the **primary source of truth** – even when the model's internal knowledge disagrees. This is the critical behavioral difference for RAG workflows.

The training data for this specialization typically includes document-grounded Q&A pairs where the answer must come from the provided text, multi-document comparison tasks (conflicting sources, synthesis), citation and quote-grounding examples (the model must indicate which passage supports its answer), and negative examples where the model must say "the provided documents don't contain this information" instead of hallucinating from internal knowledge. [Evidence Level: B/C – training data specifics are partially disclosed for some models (Command-R), inferred for most others]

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

- **Long context (→ 3C.2.6):** The model can mechanically process many tokens. This is necessary for RAG but not sufficient.
- **Retrieval optimization (here):** The model is trained to ground answers in provided context. This is the behavioral layer that makes RAG actually work.

A model with 128K context but no retrieval optimization will accept your documents, blend them freely with its own knowledge, fail to cite sources, and hallucinate when retrieval returns irrelevant results. Context length is the pipe; retrieval training is the discipline.

**(2026 addition)** The operational principle has shifted from "Recall over Faithfulness" to **"Faithfulness over Recall."** As models like Phi-4 14B demonstrate that even smaller models can follow instructions well when given the right context, the requirement has shifted from world-knowledge recall to rigorous instruction-following and source-grounding. A model that faithfully answers from provided context – even if it knows less on its own – is often more valuable in a RAG pipeline than a more knowledgeable model that freely blends sources.

### Real Models (🗓 Snapshot 2026-03)

| Model | RAG Capability | Evidence |
|-------|---------------|---------|
| Command-R / Command-R+ (Cohere) | Purpose-built for RAG: grounded generation, citation support (94% citation accuracy) | A – Cohere technical documentation |
| Qwen3-30B-A3B Instruct | Strong retrieval faithfulness, Thinking Mode enables multi-stage reasoning over retrieved chunks | B – Qwen docs; C – Prem AI RAGAS evaluation |
| Llama 4 Scout | 10M-token context, profiled for RAG over entire document collections | B – Meta blog |
| Mistral Large 3 | 256K context, strong general performance, common RAG backbone | B – Mistral docs |

> 📌 **Command-R status update:** In early 2025, Command-R was arguably the only open-weight model explicitly trained for RAG with citation discipline. By March 2026, Command-R/+ remain strong for applications requiring specific source citations, but are no longer clearly "the most prominent" RAG model. Qwen3-30B, Llama 4 Scout, and Mistral Large 3 now compete as RAG backbones in open-source stacks. The field has broadened from "one RAG specialist" to "multiple GP models with strong retrieval behavior."

### ❌ Fails When

- **Your retrieval system returns low-quality chunks** and you rely on the model to "figure it out" – a faithful RAG model will faithfully produce bad answers from bad context
- **You use a 128K context window as a substitute for retrieval** – stuffing everything into context does not equal RAG; retrieval discipline is a training behavior, not a context size
- **You need the model to reason autonomously when no context is provided** – a model trained to defer to context may underperform on open-ended tasks without retrieval
- **Common misdiagnosis:** "The model is hallucinating" → it may actually be faithfully answering from bad retrieved chunks. Fix the retrieval pipeline first, then blame the model.

---

## 3C.2.2 🟡 Math & Formal Reasoning
### "The Logician"

> **Scope:** Models specialized for mathematical and formal reasoning. Distinction from reasoning training (3B.2.1). How math specialization affects other tasks.

### What It Is

Math-specialized models have been trained on data dominated by mathematical content: proofs, equations, formal logic, symbolic manipulation, competition problems, and textbook explanations. This is distinct from reasoning training (3B.2.1), which teaches the model HOW to reason (chain-of-thought, step-by-step decomposition). Math specialization trains it ON mathematical content – the knowledge itself.

The combination is strongest: DeepSeek-R1 combines reasoning RL (3B.2.1) with heavy math and code pre-training (3C.2.2). This combination is why it excels at competition-style math. [Evidence A – DeepSeek-R1 published in Nature, 2025] A reasoning-trained model without math data will "think step by step" but get the math wrong. A math-specialized model without reasoning training will know formulas but struggle with novel problems that require multi-step derivation.

**(2026 addition)** The integration of "Thinking Modes" into GP and math models (Qwen3, Kimi K2) allows models to allocate a computational budget to reasoning at inference time. This blurs the line between "math-specialized model" and "GP model with strong math capability." The data diet still matters – but how much reasoning the model applies per query is now controllable at runtime. (→ 3B.2.1 for training method details)

### What You Gain

- Strong performance on mathematical problem-solving, proof construction, and formal logic
- Improved handling of equations, symbolic manipulation, and quantitative analysis
- Structural reasoning benefits that transfer partially to other formal tasks

### What You Lose (The Tax)

- Diminishing returns for non-math users: if your workload is primarily conversational or creative, math specialization provides negligible benefit and may slightly reduce general fluency
- Math specialization often bundles with code specialization (shared structural properties: formal syntax, deterministic correctness, sequential logic), so the tax profile overlaps with 3C.1.2 [Evidence B]
- At small parameter counts (7B–14B), the tax on conversational quality is more pronounced

### Who Should Choose It

- Your primary workload involves mathematical problem-solving, data analysis with formal reasoning, or scientific computation
- You need the model to handle equations and proofs, not just describe mathematical concepts in natural language
- A general model at your size budget fails on your specific math tasks

### How to Verify

- Do not rely solely on GSM8K or MATH benchmark scores. These test competition-style problems, not applied mathematics (spreadsheet logic, engineering calculations, statistical reasoning). [Evidence B – widely discussed evaluation limitation]
- Newer benchmarks include AIME 2025 (competition-level math), GPQA (graduate-level science Q&A), and Frontier Math (research-level problems) – but even these may not match your actual operational math needs.
- Test with your actual mathematical tasks. A model scoring well on olympiad problems may struggle with practical financial calculations if those patterns were not in its training data.

### Real Models (🗓 Snapshot 2026-03)

| Model | Specialization | Evidence |
|-------|---------------|---------|
| DeepSeek-R1 | Math + Reasoning RL | A – Published in Nature, 2025 |
| Qwen3-235B-A22B (Thinking Mode) | GP with strong math via reasoning RL | B – Qwen tech report |
| Phi-4 14B | Math-reasoning focus, synthetic data heavy, strong for its size | B – Microsoft tech report |
| Qwen2.5-Math | Dedicated math model | A – Qwen blog |

### ❌ Fails When

- **You need applied math, not competition math** – a model trained on olympiad problems may struggle with practical spreadsheet logic or engineering calculations
- **You assume high MATH/AIME scores translate to your domain** – these benchmarks test narrow, competition-style problems; your accounting or physics workload may require different mathematical patterns
- **You pick a small math specialist over a large GP model** – at 70B+, GP models with Thinking Modes often match dedicated math models; the specialist advantage is clearest at 7B–14B
- **Common misdiagnosis:** "The model can't do math" → it may actually be a reasoning failure, not a knowledge failure. Test whether adding "think step by step" changes the result. If it does, you need better reasoning training (3B.2.1), not more math data.

---

## 3C.2.3 🟡 Multilingual Capabilities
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

At a fixed parameter budget, token capacity spent on additional languages competes with depth in other domains. A model that dedicates 20% of its pre-training tokens to Chinese and another 10% to European languages has proportionally less capacity for English-specific knowledge or highly specialized English-language domains. **(Rule-of-thumb – the exact dynamics depend on total training budget and data quality)**

The tax is most visible at smaller parameter counts. A 7B multilingual model may underperform a 7B English-focused model on English tasks. At 70B+, the tax diminishes because the total token budget is large enough to support multiple languages without starving any single one. Careful tokenizer design and data curation have further reduced the severity of the multilingual tax compared to 2023–2024 models, but it has not disappeared. **(⏳ Verify)**

### Who Should Choose It

- You need native-quality output in a non-English language (not just understandable, but professional)
- Your input data is multilingual (documents, user queries, mixed-language content)
- You operate in a European or Asian context where English-only output is insufficient
- Core question: "Do I need native performance in language X, or is translation-quality output sufficient?"

### How to Verify

- Test in your target language, not just English. A model that benchmarks well on English may produce noticeably weaker output in German or Japanese.
- Pay attention to: grammatical correctness, idiomatic expression, factual accuracy in language-specific knowledge (e.g., a German legal question requires German legal knowledge, not just German grammar).
- Be aware that many benchmarks are English-only. Multilingual evaluation requires multilingual test sets or human review.

### Language Profiles of Reference Models (🗓 Snapshot 2026-03)

| Model | Language Profile | Evidence |
|-------|-----------------|---------|
| Qwen3-235B | 119 languages/dialects, strong Chinese + English + European | B – Qwen tech report, multilingual benchmarks |
| Gemma 3 27B | 140+ languages, competitive with much larger models in LMArena evaluations | B – Google blog |
| Llama 4 Maverick | 200 languages (claimed) | B – Meta blog |
| Mistral Large 3 | Strong European multilingual, Apache-2 license, global deployment target | B – Mistral docs |

### Regional Specialists

For operators in regions where global GP models underperform on local languages, **sovereignty-driven specialists** exist. These take a strong GP base (typically Gemma-2) and continue pre-training on curated regional language data:

- **SEA-LION v3** (AI Singapore): Gemma-2-9B base, continued pre-training on ~200B tokens across 11 Southeast Asian languages (Filipino, Burmese, Lao, Khmer, etc.). Outperforms global models on regional language tasks. [Evidence A – HuggingFace model card]
- **BgGPT** (INSAIT): Gemma-2 base, Bulgarian-first model in 2B/9B/27B variants. Outperforms larger Qwen and Llama baselines in Bulgarian. [Evidence A – INSAIT documentation]

These models exemplify the principle that specialization in 2026 is often less about capability and more about **compliance and sovereignty** – ensuring specific linguistic and cultural norms are embedded in the model.

### ⚠️ Multilingual ≠ Translation

A multilingual model is not the same as a translation model. Multilingual capability means the model THINKS in multiple languages – it has knowledge, reasoning patterns, and cultural context in each language. Translation capability means it can convert text between languages. A model with poor multilingual pre-training may still translate adequately (surface-level task), but will fail at reasoning, Q&A, or creative tasks in the weak language.

### ❌ Fails When

- **You test only in English** and assume the model handles your target language equally well – multilingual tax is invisible until you actually test in the target language
- **You confuse translation quality with reasoning quality** – a model may translate German text accurately but fail to reason about German legal concepts
- **You pick a global GP model for a low-resource language** – languages with minimal representation in pre-training data (Burmese, Lao, many African languages) may require a regional specialist
- **Common misdiagnosis:** "The model doesn't speak German well" → it may actually speak German fluently but lack German-specific knowledge (legal system, cultural references, regional idioms). Test language competence and domain knowledge separately.

---

## 3C.2.4 🟡 Creative Writing & Long-Form Text
### "The Author"

> **Scope:** Models with emphasis on literary quality, narrative coherence, long-form generation, and stylistic control. How creative specialization affects other tasks. Evaluation-led approach because creative quality is subjective.

### What It Is

Creative specialization is the least transparent category in 3C. Unlike code (measurable by test execution) or math (verifiable by proof correctness), creative quality is subjective. Training data composition for models marketed as "creative" is almost never disclosed in detail. [Evidence C/D for most models in this category]

What creative pre-training likely looks like (inferred from observed model behaviors and limited disclosures): heavy weighting on fiction, literature, screenplays, poetry, long-form journalism; longer training sequences (novels and long-form text require long-range coherence); style-diverse fine-tuning data (multiple voices, registers, genres); and possibly preference optimization against "flat," "repetitive," or "assistant-sounding" outputs. [Evidence Level: C – Inferred from output characteristics; no major lab fully discloses creative training data composition]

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

Human evaluation or arena-style comparisons (Chatbot Arena's creative writing leaderboard, with top frontier models clustering around ~1500 Elo) are more predictive than automated benchmarks for this category. No widely accepted automatic benchmark specifically for creative writing quality exists. Use your own evaluation suite – community claims are noise.

### Hard Failure Signals

When evaluating creative models, watch for these red flags that indicate the model is not genuinely creative-capable:

| Red Flag | What It Means |
|----------|--------------|
| **Repetitive "assistant voice"** despite explicit style instructions | The instruct training has overridden creative flexibility. The model defaults to "helpful assistant" register regardless of prompt. (→ 3B.1.1a alignment spectrum) |
| **Plot reset after N tokens** | The model loses narrative thread and effectively restarts the story or reverts to a default scenario. This indicates insufficient training on long-form narrative sequences. |
| **Character memory collapse** | In multi-turn creative sessions, the model "forgets" character traits, established facts, or ongoing plot threads. This is a combination of weak creative training and context attention degradation (→ 3C.2.6). |
| **Prose drift after ~5,000 tokens** | The model starts strong but gradually falls into repetitive sentence patterns, loses subtext, and flattens stylistic variety. Check not just plot coherence but sentence-level variation over long outputs. |

### Roleplay as a Local Use Case

Roleplay (RP) is the largest local use case for "creative" models. The RP community has shifted its preference toward the **DeepSeek R1 and Qwen3 families** for local hosting, with community fine-tunes (e.g., Magnum) optimized for character consistency, dialogue quality, and scenario coherence.

**RP-specific trap:** RP fine-tunes are often over-fitted to dialogue patterns. They may excel at in-character conversation but lose the ability to follow complex instructions that step outside the character frame (e.g., "Now summarize the conversation so far" or "Generate a JSON export of the character stats"). If your workflow requires both creative RP and structured output, test both capabilities explicitly.

### The Local vs. Cloud Gap (🗓 Snapshot 2026-03)

Frontier cloud models (Claude Opus 4.6, Gemini 3.1 Pro) still lead at the absolute top of creative writing quality – particularly in nuanced dialogue, emotional tone, and sustained literary voice. However, the gap between cloud and local has narrowed significantly since early 2025. Open-weight models like DeepSeek V3.2 and Qwen3 now produce strong fiction and long-form text, though they often require "style cards" or specific prompting to avoid over-formatting. **(2026 addition)** DeepSeek V3.2 and Qwen3 use their reasoning modes to plan story structure before drafting, resulting in tighter transitions and more logical organization in essays and long-form content.

For most local operators whose creative workload is character-driven RP, marketing copy, or structured long-form content, modern open-weight models are now sufficient. The frontier cloud advantage remains clearest in literary fiction, complex emotional scenes, and deep critical analysis of long texts.

### ❌ Fails When

- **You need frontier-level literary prose** and are restricted to local models – the absolute top of creative quality still lives in cloud frontier models
- **Your creative model also needs to produce structured output** (JSON, tables, technical formatting) – heavy creative fine-tunes often degrade instruction-following precision
- **You test creative quality with benchmarks** instead of reading the output yourself – no automated metric captures creative quality; if you're not evaluating manually, you're not evaluating
- **Common misdiagnosis:** "The model isn't creative" → it may be over-aligned. Heavy instruct training suppresses ambiguity, emotional complexity, and unconventional structure. Try a lighter-aligned variant or reduce system prompt constraints before concluding the model lacks creative capability. (→ 3B.1.1a)

---

## 3C.2.5 🟡 Multimodal (Vision-Language, Audio, Omni)
### "The Multi-Sense Model"

> **Scope:** Models trained to process multiple input modalities (image, audio, video). What multimodal training means for local deployment. Does NOT cover encoder architectures in detail (SigLIP vs. CLIP internals are irrelevant for model selection). Focus: what does it cost and what does it actually do?

> ⚠️ **This subsection ages fast.** Multimodal capabilities for local models are evolving rapidly. Model names, engine support, and practical viability may have changed since this was written. Always check: release date, current engine support, and actual runtime compatibility before committing to a multimodal model.

### What It Is

A multimodal model extends a language model to process non-text inputs – most commonly images, increasingly audio, and experimentally video. The technical approach typically involves a modality encoder (e.g., a vision model) trained or adapted separately, a projection layer mapping encoded features into the language model's embedding space, and continued training on modality-text pairs (image captions, visual Q&A, document understanding).

The result: a model that can "see" images and answer questions about them using its language capabilities.

### What You Gain

- Image understanding: describe images, answer questions about visual content, read charts and diagrams
- Document understanding: OCR, layout-aware reading, form extraction
- Visual reasoning: comparing images, identifying relationships, spatial reasoning
- **(2026 addition)** Audio understanding: transcription, translation, audio analysis – now practical with dedicated audio encoders
- **(2026 addition)** Video understanding: frame-sampled video reasoning – emerging on high-end hardware

### What You Lose (The Three Taxes)

**1. VRAM overhead:** The vision/audio encoder adds parameters (typically 300M–2B extra). This is a fixed cost whenever the multimodal model is loaded, even if you only send text. [Evidence B – reported across multiple model architectures]

**(2026 addition)** Gemma 3 partially mitigates this: its 5:1 interleaving of local and global attention layers significantly reduces KV-cache memory overhead, making the 27B multimodal model feasible on a single 24GB GPU with 4-bit quantization. [Evidence B – Google blog; specific "60%→15%" numbers are approximate]

**2. Visual token context burn:** A single image may consume hundreds to thousands of tokens in the model's context window. High-resolution images consume more. In a multi-turn conversation with multiple images, context fills rapidly. → Cross-reference: 3A.2 (KV Cache)

**3. Latency on image inputs:** Vision encoding adds processing time before the language model even begins generating. For text-only queries, there is no penalty. For image queries, expect measurable additional latency. **(Rule-of-thumb)**

### The Two Failure Modes

**1. Hallucinated visual details:** The model may describe objects, text, or features that are not present in the image. This is especially common with small visual details, handwritten text, and images with low contrast. Always verify critical visual claims.

**2. Weak OCR / layout reasoning:** Many vision-language models struggle with structured visual information – tables, forms, charts with precise values. They may correctly identify "this is a bar chart" but misread specific numbers or axis labels. Document understanding models (trained specifically on document layouts) perform better here but are more specialized.

### Local Multimodal Reality (🗓 Snapshot 2026-03)

| Modality | Local Viability | Representative Models | Notes |
|----------|----------------|----------------------|-------|
| Vision-Language (image input) | ✅ **Practical** | Qwen2.5-VL, Gemma 3, InternVL 3.5, Llama 4 | Standard in most open models; mature tooling |
| Audio input/output | ✅ **Practical** | Qwen2-Audio, Gemma 3n, Whisper-v3, CosyVoice2, Fish-Speech, Qwen3-TTS | Integrated encoders, real-time transcription and generation |
| Video (frame-sampled) | ⚠️ **Emerging** | Qwen3-VL (2B–32B), InternVL-U | Frame sampling + temporal encoding; resource-heavy, niche. Practical on DGX Spark, not on consumer GPUs |
| Omni (any-to-any) | ❌ **Frontier only** | GPT-5.x, Gemini 3 Pro | Not locally viable |

> 📌 **Audio status update:** Audio input/output is no longer "emerging" – it is now practical for most local operators. Qwen2-Audio achieves better word error rates than Whisper-large-v3 on several multilingual benchmarks. Multiple open TTS models (CosyVoice2, Fish-Speech, Qwen3-TTS) provide high-quality local speech generation with low latency.

> 📌 **Video clarification:** Current open models handle video as **sequences of sampled frames with temporal encoding** – effectively "many keyframes plus timing information," not arbitrary raw video at full frame rate. This is workable on high-end local GPUs (DGX Spark class) but still costly in VRAM and latency.

### Who Should Choose It

- You need image understanding capabilities (document reading, chart analysis, visual Q&A)
- You accept the VRAM and context trade-offs
- Your use case involves specific visual tasks you have tested, not hypothetical "it would be nice to have vision"

### How to Verify

- "Multimodal" on a model card requires checking the details: which modalities? Which direction (input only? output too?)? What resolution?
- Test with YOUR actual image types. A model that describes photographs well may struggle with technical diagrams or handwritten notes.
- Verify the VRAM overhead: load the model, check memory usage, compare to the text-only variant if one exists.

→ Cross-reference: 2.1 (VRAM – multimodal overhead), 3A.2 (KV Cache – visual tokens), 6.2 (Engine support for multimodal varies significantly; MoE multimodal models tend to favor vLLM, dense multimodal tends to run best on TensorRT-LLM on NVIDIA hardware)

### ❌ Fails When

- **You load a multimodal model but only send text** – the encoder sits in VRAM doing nothing; use the text-only variant instead
- **You process multiple high-resolution images in a conversation** – context fills rapidly from visual tokens; you may run out of context before running out of VRAM
- **You expect reliable OCR from a general vision model** – structured visual information (tables, forms, precise numbers) requires document-specialized models or dedicated OCR pipelines
- **Common misdiagnosis:** "The model is hallucinating" → it may actually be reading the image correctly but the image quality is too low, or the visual detail is too small for the encoder resolution. Test with a clean, high-resolution version before blaming the model.

---

## 3C.2.6 🟡 Long-Context Optimized
### "The Marathon Reader"

> **Scope:** Models specifically trained to USE long contexts effectively. Distinction from architectural context support (3A.2.1–3A.2.3) and from long-form generation (3C.2.4). Three different things get conflated under "long context" – this section separates them.

### What It Is

Three different capabilities are routinely conflated under "supports 128K context":

| Capability | What It Means | Where Covered |
|-----------|--------------|---------------|
| Architectural support | The model CAN process N tokens (positional encoding, RoPE base) | 3A.2.1, 3A.2.3 |
| **Long-context optimization** | **The model was TRAINED on long sequences and retrieves information accurately across the full window** | **3C.2.6 (here)** |
| Long-form generation | The model produces coherent OUTPUT over many tokens | 3C.2.4 (partial) |

Most "128K context" claims on model cards refer to #1 – the architecture supports it. Fewer models deliver on #2 – they actually retrieve information accurately at 128K. Almost none guarantee #3 – coherent generation at long output lengths.

The critical distinction: many models see only 4K–8K sequences during training and are then extended to 128K via RoPE scaling (→ 3A.2.3). That is architectural support (3A) without long-context optimization (3C). The model "can" process 128K tokens, but its attention quality degrades significantly beyond the training length.

### What You Gain (With Genuine Long-Context Optimization)

- Accurate information retrieval across the full context window, not just the beginning and end
- Reliable multi-document reasoning (comparing information from multiple sources in a single prompt)
- Effective long-conversation performance without information loss at earlier turns

### What You Lose (The Tax)

- **VRAM:** Long context = larger KV cache = more VRAM consumed per conversation (→ 3A.2). A model allocated for 128K context uses significantly more memory than the same model at 8K.
- **Retrieval quality still degrades:** Even in optimized models, retrieval quality typically decreases with distance. Information at position 1K is retrieved more reliably than information at position 100K. Optimization mitigates this, it does not eliminate it.
- **The "lost in the middle" problem:** Many models retrieve well from the beginning and end of the context but poorly from the middle. This is a training data issue – if training sequences don't require mid-document retrieval, the model doesn't learn it. Specific training on mid-document retrieval mitigates but does not fully solve this. [Evidence B – documented in "Lost in the Middle," Liu et al. 2023, confirmed by follow-up studies through 2026]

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
> Allocating large context because the model "supports it" is often wasted VRAM and sometimes worse results. More context means more KV cache, more memory pressure, and potentially slower inference. If your actual usage rarely exceeds 8K tokens, configuring for 128K is actively harmful. Operational evidence from 2026 suggests that while 10M-token windows are available, **the 128K to 256K range is the practical sweet spot** where latency, cost, and retrieval quality are most balanced for the large majority of real-world workloads. Allocate context based on measured usage, not on the model card's maximum.

> **Operator Reality Check**
>
> When your model "forgets" information from earlier in a long conversation, the cause is almost never "context window too small." It is almost always: (a) the model was not trained to attend well at that distance, (b) the KV cache quantization degraded retrieval precision, or (c) the relevant information was there but drowned in a sea of irrelevant context that diluted attention scores.

### Real Models (🗓 Snapshot 2026-03)

| Model | Context Claim | Training Evidence | Notes |
|-------|-------------|-------------------|-------|
| Llama 4 Scout | 10M | B – Meta blog | Near-perfect needle-in-haystack retrieval; weaker on synthesis across the full window |
| Qwen3-Next-80B-A3B | 256K native, 1M via YaRN | B – Qwen docs | 91.8% on RULER at 1M tokens; hybrid attention reduces quadratic cost |
| Mistral Large 3 | 256K | B – Mistral docs | Optimized for NVIDIA hardware including DGX Spark |
| Llama 3.1 70B | 128K | A – Trained up to 128K sequences (Meta report) | Good retrieval across full window |
| Qwen 2.5 72B | 128K | B – Claimed, partial training details | Variable – strong at shorter contexts, degrades at extremes |

→ Cross-reference: 3A.2.1 (Context Window Design), 3A.2.2 (KV Cache), 3A.2.3 (Long-Context Extensions), 7A.2 (Context Length Configuration)

### ❌ Fails When

- **You allocate 128K context "just in case"** but your workload rarely exceeds 8K – you are wasting VRAM that could support a larger model or more concurrent requests
- **You rely on the context window for RAG instead of a retrieval pipeline** – long context is the pipe, retrieval discipline is the behavior (→ 3C.2.1)
- **You assume long-context models synthesize well across the full window** – even Llama 4 Scout (10M tokens) performs better on direct retrieval than on synthesis of scattered information
- **Context dilution:** the needle is found, but the answer is "watered down" because the model mixes in irrelevant information from the surrounding context. If retrieval accuracy is high but answer quality is low, the problem is not finding the information – it is isolating it from noise.
- **Common misdiagnosis:** "The context window is too small" → it almost never is. The real causes are: (a) the model was not trained to attend well at that distance, (b) KV cache quantization degraded precision, or (c) relevant information is drowned in irrelevant context that dilutes attention scores.

---

## 3C.2.7 ⚪ Domain-Specific (Medical, Legal, Financial, Scientific)
### "The Specialist's Specialist"

> **Scope:** Models trained for professional domains. When they matter, when they don't, and how to evaluate domain claims.

### The Domain Specialization Paradox

As general models get larger and better, the bar for domain-specific models rises. A fine-tuned 7B medical model from 2023 may be outperformed by a general Qwen3-235B on medical Q&A simply due to scale advantage. The specialist must not only know the domain – it must know it well enough to overcome the generalist's scale advantage.

This paradox has **intensified** in 2026. Large GP models (Qwen3-235B, Mistral Large 3, Llama 4 Maverick) frequently match or outperform older domain-specific models on many domain benchmarks, especially when combined with RAG over specialized document collections.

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

In regulated domains (medical, legal, financial), many domain-specific models gain less "knowledge" than they gain "format and refusal patterns." The specialization often arrives as a package: domain fine-tuning + policy scaffolding + compliance-oriented refusal behavior (→ 3B.3.1).

The practical consequence: a domain model may sound more professional (correct terminology, structured output format) without actually knowing more than a same-size general model. The "professionalism" is surface formatting and cautious refusal behavior, not deeper domain understanding. Always test domain KNOWLEDGE (can it reason about the domain?) separately from domain FORMAT (does it produce correctly structured output?).

### Sovereignty-Driven Specialization (2026 Addition)

Domain specialization in 2026 is increasingly less about capability and more about **compliance and sovereignty**. Governments and institutions build national or regional models (→ 3C.2.3 for examples like SEA-LION v3) to ensure specific linguistic, cultural, and regulatory norms are embedded in the model. The value of these models is not that they are smarter than GP models – it is that they meet regulatory or data residency requirements that global models cannot.

### For the LIFM Reader

Domain-specific models are relevant when you have a well-defined, narrow use case AND have validated that a general model at your available size is insufficient for that specific task. For most local operators, a strong general or code model combined with RAG over domain documents covers the large majority of needs. Domain specialization is a later optimization, not a starting point.

→ Cross-reference: Part III (Decision Matrix – when to consider domain specialists)

### ❌ Fails When

- **You pick a domain model without testing the GP alternative** – at 70B+ scale, the GP model may already cover your domain well enough, especially with RAG
- **You confuse domain formatting with domain knowledge** – the model may produce professional-looking output without actually reasoning about the domain
- **You use a domain fine-tune on a small base model** – the general capability loss may make the model worse overall, even in its own domain
- **Common misdiagnosis:** "I need a medical/legal/financial model" → you probably need a strong GP model with RAG over your domain documents. The dedicated domain model adds value only if the GP+RAG combination fails on your specific tasks AND you've tested this.

---

## The Specialization Decision Framework

> **Governing principle: Choose specialization based on your dominant failure mode, not on headline benchmark strengths.**
>
> If your system fails because it hallucinates on proprietary documents → prioritize RAG-optimized retrieval discipline, even if the model's chat benchmarks are modest.
> If your system fails because multi-step workflows break at step 3 → prioritize agent-optimized planning, not raw coding or MMLU scores.
> If your system fails because it can't handle German legal text → prioritize multilingual data diet, even if overall reasoning scores are slightly lower.
> If your system fails because latency kills the user experience → the specialization choice is secondary; fix the runtime architecture first (→ Section 2, 7A).

Choosing a specialization is a three-step process:

### Step 1: Define Your Primary Workload

What task type accounts for more than 50% of your queries? This determines your specialization target:

| If your primary workload is... | Your starting point is... |
|-------------------------------|--------------------------|
| Varied / mixed / uncertain | 3C.1.1 – General Purpose |
| Code generation, review, debugging | 3C.1.2 – Code-Specialized |
| Multi-step automated workflows | 3C.1.3 – Agent-Optimized |
| Document-grounded Q&A, RAG pipelines | 3C.2.1 – RAG/Retrieval-Optimized |
| Mathematical problem-solving | 3C.2.2 – Math-Specialized |
| Non-English language output | 3C.2.3 – Multilingual |
| Content creation, storytelling | 3C.2.4 – Creative Writing |
| Long document processing | 3C.2.6 – Long-Context |

### Step 2: Check If a General Model Covers It

At your available parameter budget, test a general-purpose model on your primary task. At 70B+, general models often cover coding, math, and multilingual tasks well enough that specialization is unnecessary. The larger the model, the higher the bar for specialization to justify its tax.

**But check the runtime cost.** If the GP model that "covers everything" is too slow for your iteration cycles or exceeds your VRAM budget, a smaller specialist may deliver better results per second of wall-clock time. → Section 2, 7A

### Step 3: Pick the Specialist, but Test the Tax

If the general model is insufficient for your primary task, select the appropriate specialist. But before committing: run your SECONDARY tasks on the specialist model. If the degradation on secondary tasks is unacceptable, you have three options:

1. **Accept the tax** – if secondary tasks are rare enough
2. **Choose a less extreme specialist** – a code-enhanced general model instead of a pure code model
3. **Use multi-model routing** – run different models for different task types (→ 8.5, 11A)

> **If you need >3 capabilities simultaneously, you are no longer choosing a model – you are designing a system.** Code + Agent + RAG + Multilingual in a single model means everything is mediocre. Orchestrate multiple specialized models instead. → Section 11A (Orchestration)

### ⛔ Anti-Patterns – Stop Doing This

These are the mistakes that consistently destroy local AI systems. Not edge cases. Not theoretical risks. These are the failures we see repeatedly.

1. **Do not combine RAG + Agent + long-context in one model.** Context explodes. Each agent step burns tokens. RAG chunks burn tokens. Long-context burns KV-cache memory. The system dies slowly, then all at once. Split the workload or orchestrate.

2. **Do not use large models for iterative workflows.** If your workflow requires 50 model calls per task (code review loops, agent steps, search-refine cycles), a 70B model at 2 seconds per call = 100 seconds of wall-clock time. A 14B model at 300ms per call = 15 seconds. Speed beats intelligence when iteration is the bottleneck.

3. **Do not assume bigger = better.** A 70B GP model that doesn't fit in your VRAM forces CPU offloading → 10× slower. A 14B specialist that runs entirely in VRAM → fast and focused. The best model is the one that fits your hardware AND your latency budget.

4. **Do not evaluate on benchmarks and deploy on production tasks.** Benchmarks test what the benchmark designers thought was important. Your workload tests what YOU need. Run your actual tasks. If you're not testing with your real data, you're guessing.

5. **Do not ignore runtime physics.** Context budget, token generation speed, VRAM headroom, batch size – these constraints eliminate most model choices before capability even matters. Check Section 2 and 7A FIRST, then pick a model that fits.

6. **Do not optimize for capability when your bottleneck is architecture.** If your system fails because the context is too small, adding a smarter model doesn't help. If your system fails because the RAG retrieval is bad, a better language model doesn't help. Diagnose the failure layer before changing the model.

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

1. **Start general** unless you have a clear, dominant workload that demands specialization (3C.1.1)
2. **Code is the most impactful specialization** for most technical operators (3C.1.2)
3. **Agent capability is the hardest to verify** and the most overpromised (3C.1.3)
4. **RAG optimization is often assumed but rarely trained** – don't confuse long context with retrieval discipline (3C.2.1)
5. **Multilingual capability is invisible until you need it** – and then it is critical (3C.2.3)
6. **Domain specialization is a later optimization**, not a starting point (3C.2.7)
7. **Always test the tax** on your secondary tasks before committing to a specialist
8. **(2026 addition) Choose by failure mode, not by headline strength** – identify what breaks your system, then pick the specialization that fixes that specific failure

### The Orchestration Threshold

Once you need multiple specializations simultaneously, you have crossed a threshold. You are no longer selecting a model. You are designing an architecture.

This is not a failure of model selection – it is the natural consequence of building real systems. A chatbot that also does code review, searches documents, and handles German legal queries cannot live in one model without everything becoming mediocre. The answer is not a bigger model. The answer is orchestration: multiple specialized models, each doing what it does best, coordinated by a routing layer that sends each query to the right specialist.

This is where Section 3C ends and Section 11A (Orchestration) begins.

**Next section:** 3D (Numeric Precision) – at what fidelity the model runs. The final axis of the 4D model space.

---

*Section Status: v1.0 – Full Retrofit (incl. ChatGPT/Gemini review integration)*
*File: LIFM_Part_I_Section_3C2_Extended_Specializations.md*
