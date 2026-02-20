# LIFM Part I – Section 1: Conceptual Primitives
## "The Language"

> **Last verified:** 2026-02-09
> **Verification scope:** Architecture concepts, model examples, vocabulary sizes, training data volumes, training paradigm overview
> **Version:** v0.2 – Post-Review
> **File:** `LIFM_Part_I_Section_1_Conceptual_Primitives.md`
>
> **Changelog:**
> - v0.1 – Initial draft (Claude). Research base: HuggingFace model configs (Llama 4, Qwen3, Ministral), Meta Model Cards, Qwen3 Technical Report (arXiv 2505.09388), HuggingFace Transformers source. DeepSeek V4 excluded (⚠️ Unconfirmed as of 2026-02-09).
> - v0.2 – Post-review fixes incorporating ChatGPT and Gemini feedback: Over-training table reworked (dual Active/Total ratio per ChatGPT+Gemini). Token/word ratio nuanced. Static vs. Dynamic memory note added (Gemini). Probability distribution concept added to 1.1 (Gemini). Qwen3 vocab config-vs-tokenizer footnote (ChatGPT, HF issue #25). Causal claims softened ("consistent with" not "driven by") per ChatGPT. Qwen3-30B-A3B neutralized + Snapshot-tagged. Context-vs-Cutoff distinction added to 1.5 (ChatGPT). Inference-engine-≠-model bridging sentence (ChatGPT). MoE/Spark phrasing neutralized. Prompt-contract sentence in 1.5 (ChatGPT). MHA/MQA compressed in 1.3, GQA as standard (ChatGPT). Numeric claim tags completed throughout.

---

## What This Section Covers

This is the minimum vocabulary without which the rest of the manual is unreadable. Every section that follows – hardware constraints, architecture choices, training paradigms, quantization tradeoffs – assumes you understand the concepts introduced here.

This section teaches *what* these things are and *why* they matter for model selection and operation. It does not teach the math behind them or the engineering details of implementing them. Those belong in later sections.

**The five building blocks, in causal order:**

| # | Concept | What It Answers | Why You Need It First |
|---|---------|----------------|----------------------|
| 1.1 | What Is an LLM? | What kind of machine am I running? | Without this, every later section describes parts of an unknown whole |
| 1.2 | Parameters & Weights | What is physically stored in the model file? | Without this, VRAM calculations and quantization are meaningless numbers |
| 1.3 | The Transformer Block | What happens inside the model every time it produces a token? | Without this, attention variants, KV cache, and context limits are black boxes |
| 1.4 | Tokens, Embeddings & Vocabulary | How does text become math and back? | Without this, context lengths, tokenizer choices, and multilingual tradeoffs are invisible |
| 1.5 | Training at a Glance | How was this model shaped before I downloaded it? | Without this, the difference between a base model and an instruct model is a mystery |

> 📌 **Companion document:** `LIFM_Glossary.md` – term definitions with back-references to the section where the mechanism is explained. The Glossary is a lookup tool; this section teaches the connections.

---

## 1.1 🔴 What Is an LLM?
### "The Kind of Machine You Are Running"

A Large Language Model is a neural network that has been trained to predict the next token in a sequence. That is the entire foundation. Every capability you observe – code generation, reasoning, conversation, translation – emerges from a single training objective: given everything that came before, predict what comes next.

### The Transformer: Why One Architecture Dominates

Almost every LLM you will encounter is built on the **Transformer** architecture, introduced in 2017. The Transformer's dominance is not accidental. It solved a specific engineering problem that previous architectures could not: processing all parts of an input simultaneously rather than sequentially.

Before Transformers, the dominant approach was recurrent – models read input token by token, carrying forward a compressed summary of what they had seen. This created two problems. First, the compressed summary was lossy: information from early tokens degraded as the sequence grew longer. Second, sequential processing made training on large datasets impractically slow, because the model could not leverage parallel hardware effectively.

The Transformer replaced recurrence with **attention** – a mechanism that lets every token in a sequence directly examine every other token at each processing step. This solved both problems: no lossy compression (every token is directly accessible), and full parallelism during training (all tokens processed simultaneously). The cost is that attention grows quadratically with sequence length, which is why context window limits exist and why long-context solutions are an active engineering challenge (→ Section 3A.3, 3A.5).

### Autoregressive Generation: One Token at a Time

During inference – when the model is actually generating output for you – it works **autoregressively**: it produces one token, appends it to the sequence, then uses the updated sequence to predict the next token. This repeats until a stop condition is met.

Critically, the model does not output a single predetermined token at each step. It outputs a **probability distribution** over the entire vocabulary – a ranked list of how likely each token is to come next. The actual token is then *sampled* from this distribution, which is why the same prompt can produce different outputs on repeated runs. How this sampling is controlled (Temperature, Top-P, Top-K) is a configuration choice with significant impact on output quality (→ Section 7B.1).

This process has a critical operational consequence: **generation speed is fundamentally sequential.** No matter how powerful the hardware, each token depends on all previous tokens. The model cannot produce token 50 until token 49 exists. This is why "tokens per second" is the core speed metric, and why memory bandwidth – how fast data moves through the system – matters more than raw compute for generation speed (→ Section 2.2).

### Model vs. Engine

The model itself is a static file of weights – it does not "run" on its own. The software that loads it, manages memory, and serves requests is the **inference engine** – a separate system with its own configuration, constraints, and performance characteristics (→ Section 6). When something is slow or crashes, the cause may be in the model, the engine, or the interaction between them. Knowing which is which saves hours of misdiagnosis.

### The Scale Spectrum

"Large" in LLM is relative and has shifted dramatically. Models range from sub-billion parameter systems designed for edge devices to multi-hundred-billion parameter systems requiring datacenter hardware:

| Scale | Parameter Range | Examples (🗓 Snapshot 2026-02) | Typical Use |
|-------|----------------|-------------------------------|-------------|
| Small Language Models (SLMs) | 0.5B – 4B | Qwen3-0.6B, Qwen3-1.7B, Phi-4-Mini (3.8B), Llama 3.2-3B | On-device, embedded, low-latency tasks |
| Mid-range | 7B – 14B | Qwen3-8B, Llama 3.1-8B, Mistral Nemo 12B, Qwen3-14B | General-purpose local deployment |
| Large | 27B – 70B | Gemma 3-27B, Qwen3-32B, Llama 3.3-70B | High-quality local deployment |
| Very Large | 100B+ | Llama 3.1-405B, Qwen3-Coder-480B-A35B | Dual-Spark or datacenter |

> **(🗓 Snapshot 2026-02)** This landscape shifts every few months. The parameter ranges are stable; the specific model names are not.

### Dense vs. Mixture of Experts: The Two Model Architectures

Every LLM falls into one of two architectural families. This distinction affects VRAM consumption, inference speed, and quality characteristics – it is the first fork in every model selection decision.

**Dense models** activate every parameter for every token. A 70B Dense model uses all 70 billion parameters to process each token. Simple, predictable, and well-understood. The tradeoff: VRAM consumption equals total parameter count, and compute scales linearly with model size.

**Mixture of Experts (MoE) models** contain more total parameters but activate only a subset for each token. A router network selects which "experts" (specialized sub-networks) handle each token. This means a model with 235B total parameters might activate only 22B per token (e.g., Qwen3-235B-A22B) – delivering the quality of a much larger model at a fraction of the per-token compute cost.

| Property | Dense | MoE |
|----------|-------|-----|
| Parameters active per token | All | Subset (typically 10–15% of total) **(Rule-of-thumb)** |
| VRAM for weights | = Total params × precision | = Total params × precision (all experts must be loaded) |
| Compute per token | Proportional to total params | Proportional to active params |
| Speed (tok/s) | Predictable | Faster per token (less compute), but weight VRAM comparable to dense of equal total size |
| Runtime memory | Weights + KV cache + overhead | Weights + KV cache + routing overhead |
| Quality profile | Consistent across tasks | Can vary – router quality and expert balance matter |

**The critical MoE insight for operators:** MoE models require VRAM for *all* parameters (every expert must be in memory), but compute only with the *active* parameters. A 235B MoE model needs the same VRAM as a 235B Dense model for weights alone, but generates tokens at roughly the speed of a 22B Dense model. This architecture naturally suits systems with generous memory but limited bandwidth – the tradeoff that the Spark's unified 128 GB / 273 GB/s architecture presents.

The Llama 4 family (Scout, Maverick) marked Meta's shift from exclusively Dense (Llama 3.x) to MoE architecture – a signal that even the largest labs now consider MoE the better efficiency tradeoff for frontier models. **(From source: Meta Llama 4 Model Card, 2025)**

> → Full mechanism treatment: Section 3A.1 (Dense vs. MoE – The Fundamental Split)

### ⚠️ Common Traps

**"Parameters = Intelligence."** Not reliably. A well-trained 8B model can outperform a poorly trained 30B model on specific tasks. Training quality, data composition, and specialization matter as much as raw parameter count. MoE models complicate this further: Qwen3-30B-A3B (30B total, 3B active) is reported to match Dense models several times its active parameter count on multiple benchmarks. **(🗓 Snapshot 2025-04, from source: Qwen3 Technical Report, arXiv 2505.09388)**

**"MoE = free quality."** MoE models need the same VRAM for weights as Dense models of equal total size. You save compute per token, not memory. If a 235B model doesn't fit in your VRAM at your chosen precision, it doesn't matter that only 22B parameters are active.

**"Transformer = the only option."** For practical local deployment today, yes. But hybrid architectures that combine Transformer attention with State Space Model layers (e.g., Jamba 2 from AI21) are deployed and available. They aim to reduce the quadratic cost of attention while retaining its quality. These are not yet mainstream for local use, but they are real products, not research prototypes. **(⏳ Verify)**

---

## 1.2 🔴 Parameters & Weights
### "What Is Physically Stored in the Model File"

When you download a model file, you are downloading a structured collection of numbers. Every aspect of what the model "knows" – its language understanding, its reasoning patterns, its coding ability – is encoded in these numbers. Nothing else.

### What "70B" Means

"70B" means the model contains approximately 70 billion **parameters**. Each parameter is a number – typically a floating-point value like `0.0037` or `-1.284` – that was adjusted during training to minimize prediction error. These parameters are organized in **tensors**: multi-dimensional arrays that form the building blocks of the neural network.

The relationship between parameter count and file size is direct:

> **File Size ≈ Parameters × Bytes per Parameter** **(Rule-of-thumb)**

A 70B model at BF16 precision (2 bytes per parameter) occupies approximately 140 GB **(Calculated: 70 × 10⁹ × 2 bytes)**. The same model quantized to 4-bit precision (≈0.5 bytes per parameter) shrinks to approximately 35 GB **(Calculated: 70 × 10⁹ × 0.5 bytes)**. The numbers are the same; they are just represented with less precision. This tradeoff – smaller file vs. less precise numbers – is the core subject of Section 3D.

**Static vs. Dynamic Memory:** The file size determines the *static* memory footprint – the weight tensors written into memory when the model loads. At runtime, *dynamic* memory is added: the KV cache (which grows with every token of context, → 1.3) and engine overhead (buffers, activation tensors, scheduling state). A 70B model at FP8 needs approximately 70 GB for weights, but consumes 85–100 GB during active inference at moderate context lengths. **(Rule-of-thumb)** → Section 2.1 for the full calculation.

### What a Tensor Is

A tensor is a multi-dimensional array of numbers. In the context of LLMs:

A **vector** is a 1D tensor – a list of numbers (e.g., a token embedding with 4,096 values).
A **matrix** is a 2D tensor – a grid of numbers (e.g., a weight matrix with 4,096 × 4,096 values).
Higher-dimensional tensors store attention heads, expert parameters, and other structured components.

The model file is essentially a dictionary of named tensors. When inference engines "load a model," they read these tensors into GPU memory and use them for matrix multiplication at every generation step.

### What Gets Stored

A model file contains several categories of parameters, each serving a different function:

| Component | What It Does | Typical Share of Total Parameters |
|-----------|-------------|----------------------------------|
| **Embedding matrices** | Convert token IDs into vectors and back (→ 1.4 for size calculation) | 2–5% (grows with vocabulary size) **(Rule-of-thumb)** |
| **Attention weights** | Control how tokens attend to each other (→ 1.3) | 30–40% **(Rule-of-thumb)** |
| **Feed-forward weights** | Transform representations between attention steps (→ 1.3) | 50–60% **(Rule-of-thumb, architecture-dependent — varies with hidden/intermediate ratio and gating)** |
| **Layer norms / biases** | Stabilize values between layers | <1% |
| **Router weights** (MoE only) | Select which experts process each token | <1% |

The feed-forward network (FFN) is the largest single component in most models. This is why MoE architectures place their expert routing in the FFN: it is where the most parameters are concentrated and where sparsity yields the greatest savings.

### The Over-Training Trend

A model's parameter count determines its *capacity* – how much it can theoretically encode. But capacity alone does not determine quality. The volume and quality of training data matter equally.

The current generation of models is trained on far more data than older scaling laws predicted:

| Model | Total Params | Active Params | Training Tokens | Tokens / Total | Tokens / Active |
|-------|-------------|---------------|----------------|----------------|-----------------|
| Llama 2 (2023) | 70B | 70B (Dense) | ~2T | ~29× | ~29× |
| Llama 3.1 (2024) | 70B | 70B (Dense) | ~15T | ~214× | ~214× |
| Qwen3 (2025) | various | various | ~36T | varies | varies |
| Llama 4 Scout (2025) | 109B | 17B (MoE, 16 experts) | ~40T | ~367× | ~2,353× |

**(From source: Meta Llama 4 Model Card, 2025; Qwen3 Technical Report, arXiv 2505.09388)**

> **Reading this table:** For Dense models, Total and Active are the same – every parameter participates in every token. For MoE models, the two ratios tell different stories: **Tokens/Total** measures how much data shaped the model's full knowledge capacity. **Tokens/Active** measures how much training data each token's compute path has been exposed to relative to inference cost. Both are meaningful; neither alone captures the full picture.

This "over-training" trend – training on vastly more tokens than the parameter count – has a practical consequence: **smaller models are getting dramatically better.** A 2025-vintage 8B model trained on 15+ trillion tokens can outperform a 2023-vintage 70B model on many tasks, because the training data did the heavy lifting that the architecture could not.

For operators, this means parameter count alone is an increasingly unreliable proxy for model quality. The training date and data volume matter. A newer small model may be a better choice than an older large one – and will run much faster on your hardware.

### ⚠️ Common Traps

**"Bigger file = better model."** File size reflects parameter count and precision, not training quality. A 35 GB Q4 quantized 70B model from 2023 may produce worse results than a 16 GB BF16 8B model from 2025.

**"The model knows what it was trained on."** Models do not store training data. They store statistical patterns extracted from training data. A model trained on code does not contain code files – it contains weight values shaped by code patterns. This is why models can generalize beyond their training data and also why they can confidently generate plausible-sounding nonsense.

**"MoE models need less VRAM because fewer parameters are active."** All expert weights must reside in memory, even those not used for the current token. A 235B MoE model needs 235B parameters' worth of VRAM for weights – full stop. The "active" parameter count affects compute speed and per-token cost, not storage.

**"The model file is all the VRAM I need."** The weight file is the static floor, not the ceiling. Runtime memory includes KV cache (grows with context length), activation buffers, and engine overhead. A model that "fits" by file size can still OOM under load. Always budget 1.1–1.4× the weight size as a starting estimate. **(Rule-of-thumb)**

---

## 1.3 🔴 The Transformer Block
### "What Happens Inside the Model Every Time It Produces a Token"

A Transformer-based LLM is a stack of identical processing blocks. A 7B model might have 32 blocks; a 70B model might have 80. Each block performs two operations in sequence: **attention** (gather relevant context) followed by **feed-forward transformation** (process and transform the gathered information). Every token passes through every block, from bottom to top.

Every token flowing through the model is represented as a vector of fixed length – the **hidden dimension** (sometimes called the "model dimension" or `d_model` in configurations). This is the internal working width of the model: a 7B model might use a hidden dimension of 4,096; a 70B model might use 8,192. Every layer – attention and FFN alike – reads a vector of this size and outputs a vector of this size. The hidden dimension determines both the model's representational capacity per layer and the size of the embedding matrix (→ 1.4).

Understanding these two operations – at the level of what they *do*, not how to implement them – is essential for understanding context limits, KV cache, attention variants, and every architectural decision in Section 3A.

### Attention: "What Should I Pay Attention To?"

The attention mechanism answers a single question for every token at every layer: **given everything in the current sequence, which parts are most relevant right now?**

Mechanically, each token generates three vectors from its current representation:
- A **Query** ("What am I looking for?")
- A **Key** ("What do I contain that others might look for?")
- A **Value** ("What information do I carry if selected?")

The model compares each token's Query against every other token's Key to compute attention scores – a measure of relevance. These scores are used to create a weighted combination of all tokens' Values. The result is a new representation for each token that incorporates context from the entire sequence.

**Why this matters operationally:**

The Query-Key comparison means every token must "see" every other token. For a sequence of *n* tokens, this requires *n²* comparisons per attention layer. This quadratic scaling is the fundamental reason context windows have limits and why long-context solutions are an active area of engineering (→ Section 3A.3, 3A.5).

The Keys and Values from all tokens must be stored so they can be reused for subsequent tokens. This stored data is the **KV cache** – one of the largest runtime memory consumers and a critical factor in how many tokens of context you can actually use (→ Section 3A.4).

### Multi-Head Attention: Parallel Perspectives

Rather than running a single attention computation, Transformers use **multi-head attention**: multiple independent attention operations running in parallel, each with its own learned Query/Key/Value transformations. Each "head" can learn to attend to different types of relationships – one head might track syntactic structure, another semantic similarity, another positional proximity.

The number of attention heads and their Key/Value configuration is a key architectural choice with direct memory implications. The original Transformer used **Multi-Head Attention (MHA)**, where every head maintains its own Keys and Values – full quality, but full KV cache cost. **Multi-Query Attention (MQA)** went to the other extreme: all heads share a single set of Keys and Values – minimal KV cache, but measurable quality loss on some tasks.

The dominant approach since 2024 is the middle ground: **Grouped Query Attention (GQA)**, where heads are organized into groups that share Keys and Values. This captures most of MHA's quality at a fraction of the KV cache cost. Nearly all major 2024+ model families use GQA, including Llama 3.x, Llama 4, Qwen3, and Gemma.

| Variant | KV Heads | KV Cache Cost | Status (🗓 2025) |
|---------|----------|---------------|-----------------|
| **MHA** | 1 per query head | Full | Legacy – older models, some quality-focused niche architectures |
| **GQA** | 1 per group | Reduced (typically 4–8× vs. MHA) | **De facto standard** for all major 2024+ families |
| **MQA** | 1 shared | Minimal | Rare – Falcon and some efficiency-focused designs |

> → Full mechanism treatment: Section 3A.2 (Attention Variants)

### Feed-Forward Network (FFN): "Process What Attention Gathered"

After attention gathers context, the **feed-forward network** transforms each token's representation independently. Unlike attention, the FFN does not look at other tokens – it processes each token in isolation through two dense matrix multiplications with a nonlinear activation function between them.

The FFN is where the majority of the model's "knowledge" is stored **(Rule-of-thumb: 50–60% of total parameters, architecture-dependent)**. The attention mechanism decides *what to look at*; the FFN decides *what to do with it*. This is why MoE architectures place their expert routing here: making the FFN sparse yields the greatest parameter savings.

Modern Transformers typically use **SwiGLU** (or a similar gated activation) in the FFN, which adds a gating mechanism that lets the network selectively activate different pathways. This is an implementation detail, but it explains why model configurations show an "intermediate size" that is larger than the hidden size – the gating mechanism requires additional parameters.

### How Blocks Chain: The Residual Stream

Each Transformer block does not replace the input with its output. Instead, it *adds* its computation to the input via a **residual connection**. This means the original token representation flows through the entire model, with each block adding its contribution.

This design has two consequences that matter for operators:

**Stability:** Each block makes a small adjustment rather than a complete transformation. This prevents the "vanishing gradient" problem that plagued deeper pre-Transformer networks and allows models to be stacked to 80+ layers deep.

**Error propagation in quantization:** When weights are quantized to lower precision, each block introduces a small error. Because blocks chain via addition, these errors accumulate through the full stack. A small per-block error in a 32-layer model produces measurably more drift than the same per-block error in a model with fewer layers. This is one reason why larger, deeper models are more sensitive to aggressive quantization (→ Section 3D.1).

### ⚠️ Common Traps

**"Attention is the whole model."** Attention gets the headlines, but the FFN contains most of the parameters and most of the "knowledge." Attention decides what to look at; the FFN decides what it means. Ignoring the FFN means misunderstanding where information is stored and where quantization hits hardest.

**"More layers = more intelligence."** More layers allow more processing steps, but each layer adds parameters, VRAM cost, and latency. Two models with the same parameter count but different depth-vs-width tradeoffs behave differently. Width (hidden dimension) stores more per layer; depth (more layers) refines more across layers.

**"Context window = how much the model remembers."** The context window is the maximum sequence length the attention mechanism can process. It defines how much the model can *see*, not how well it uses what it sees. A model with a 128K context window can still fail to use information at position 2,000 if its attention patterns were not trained for that distance (→ Section 4.4).

---

## 1.4 🔴 Tokens, Embeddings & Vocabulary
### "How Text Becomes Math and Back"

Models do not process text. They process numbers. The conversion pipeline – text to numbers for input, numbers to text for output – is not a minor implementation detail. It determines how much text fits in a context window, how efficiently different languages are processed, and how much VRAM the model's input/output layer consumes.

### Tokenization: Breaking Text Into Pieces

Before any neural network processing begins, raw text is split into **tokens** using a **tokenizer**. Tokens are not words – they are subword units determined by a statistical algorithm (typically Byte Pair Encoding, BPE) that was trained on a text corpus to find frequently occurring character sequences.

Common English words often become a single token (`"hello"` → `[hello]`). Less common words are split into subwords (`"tokenization"` → `[token][ization]`). Rare words, technical terms, or non-Latin scripts may be split into many tokens, each representing just a few characters.

**Why this matters operationally:**

The context window is measured in tokens, not words or characters. For English prose, the rough conversion is approximately **1 token ≈ 0.75 words** **(Rule-of-thumb, conservative — modern tokenizers with larger vocabularies can be more efficient, closer to 0.8–0.9 words/token for English)**. This ratio varies significantly by language, domain, and tokenizer. Code-heavy text tends to produce more tokens per line than natural prose. Non-English languages, especially those with non-Latin scripts, often consume substantially more tokens per word – meaning the effective context window *in those languages* is shorter than in English. When precision matters, measure with the model's actual tokenizer rather than relying on approximations.

### Embeddings: From Token ID to Vector

Each token in the vocabulary is assigned a unique integer ID. Before processing, this ID is converted to a high-dimensional **embedding vector** – a dense array of floating-point numbers (typically 2,048 to 8,192 values, depending on model size) that represents the token's meaning in a mathematical space.

These embedding vectors are not hand-crafted. They are learned during training, and they encode semantic relationships: tokens with similar meanings end up with similar vectors. This learned representation is the bridge between human language and the matrix mathematics inside the model.

The **embedding matrix** maps every token ID to its vector. Its size is:

> **Embedding Matrix Size = Vocabulary Size × Hidden Dimension × Bytes per Parameter** **(Calculated)**

For a model with vocabulary size 152,000 and hidden dimension 4,096 at BF16 precision: 152,000 × 4,096 × 2 bytes ≈ 1.2 GB **(Calculated)**. For a model with vocabulary size 202,048 and hidden dimension 5,120: ≈ 2.0 GB **(Calculated)**. This is not negligible and grows with vocabulary size.

Some models **tie** input and output embeddings – using the same matrix for both converting tokens to vectors (input) and converting vectors back to tokens (output). Others use separate (**untied**) matrices, doubling the embedding parameter count but allowing the output layer to specialize independently. Whether embeddings are tied or untied affects both VRAM consumption and the model's ability to produce nuanced output.

### Vocabulary Size: Why It Varies and Why It Matters

The vocabulary – the complete set of tokens the model can recognize and produce – is fixed at training time and cannot be changed afterward. Vocabulary sizes vary significantly across model families:

| Model Family | Vocabulary Size (config) | Context | Notes |
|-------------|--------------------------|---------|-------|
| Llama 3.x | 128,256 | 8K–128K | Expanded from Llama 2's 32K vocab for better multilingual support |
| **Llama 4** | **202,048** | up to 10M (Scout) | Massive jump – native multimodal, 200 languages **(From source: Meta Llama 4 Model Card, 2025)** |
| Qwen3 (Dense) | 151,936 | 32K–128K | Consistent across all dense variants |
| Qwen3-235B-A22B | 152,064 | 128K–256K | 128 additional tokens (likely special/reserved tokens) |
| Mistral / Ministral | ~131,072 | varies | — |
| Gemma 2 | 256,000 | 8K | Largest vocab among common families |

**(From source: HuggingFace Transformers Llama4Config, Qwen3Config; Meta Llama 4 Model Card, 2025; Qwen3 Technical Report, arXiv 2505.09388)**

> ⚠️ **Config vocab_size can differ from actual tokenizer size** due to reserved or unused token slots. For example, Qwen3 models report 151,936 in `config.json` while the tokenizer file contains 151,669 entries. **(From source: HuggingFace Qwen3-8B discussion #25)** This discrepancy does not affect inference but can cause shape-mismatch errors during fine-tuning or vocabulary resizing. If doing training work, always verify via the tokenizer files, not just the config.

**The Llama 4 vocabulary jump** from 128K to 202K tokens illustrates how vocabulary design responds to model scope. Llama 4 is a natively multimodal model using **early fusion** – it integrates vision information directly into the same token stream as text, rather than processing images in a separate module. The vocabulary expansion is consistent with this multimodal design and the substantially broadened multilingual coverage (200 languages vs. Llama 3's more limited set). More input modalities and more languages both demand a larger token inventory. **(From source: Meta Llama 4 Model Card, 2025)**

### The Vocabulary Size Tradeoff

Vocabulary size is an engineering tradeoff, not a "bigger is better" equation:

| Larger Vocabulary | Smaller Vocabulary |
|---|---|
| Fewer tokens per text → more text fits in context window | More tokens per text → context window fills faster |
| Better coverage of rare words and non-English languages | Rare words split into many subtokens → less efficient |
| Larger embedding matrix → more VRAM for input/output layers | Smaller embedding matrix → less VRAM overhead |
| More precise single-token representations | Meaning composed from subtoken combinations |

For operators on fixed hardware, the practical impact is: models with larger vocabularies represent the same text in fewer tokens, leaving more of the context window available for actual content. But the embedding matrix itself consumes more VRAM. On the Spark's 128 GB, the VRAM difference between a 128K and 202K vocabulary embedding matrix is approximately 0.8 GB at BF16 **(Calculated: (202,048 − 128,256) × 4,096 × 2 bytes ≈ 0.6 GB, varies with hidden dimension)** – the context efficiency benefit generally outweighs the memory cost.

### ⚠️ Common Traps

**"1 token = 1 word."** The actual ratio depends on language, domain, and tokenizer. For English prose, ~1.3 tokens/word is a reasonable conservative estimate **(Rule-of-thumb)**. For code, Japanese, or German compound words, it can be much higher. Always check with the model's tokenizer when precision matters.

**"Context window = usable context."** A 128K token context window at ~1.3 tokens/word is roughly 98K words of English text. But the same 128K tokens in Chinese might represent significantly fewer characters, because the tokenizer was trained on an English-heavy corpus and encodes Chinese less efficiently. The "effective" context window varies by language.

**"Vocabulary is just a lookup table."** The embedding matrix is one of the most parameter-dense components of the model. Changing the vocabulary requires retraining the model from scratch – you cannot add tokens to a trained model without destroying the learned embedding relationships.

---

## 1.5 🟡 Training at a Glance
### "How the Model Was Shaped Before You Downloaded It"

Every model you download is the end product of a multi-stage training pipeline. You cannot change what was done in training, but understanding the stages tells you *why* a model behaves the way it does – and whether its behavior matches your task.

This subsection is a map of the pipeline. The full mechanism treatment of each stage lives in Section 3B.

### Stage 1: Pre-Training – "Learn Language"

The model is exposed to a massive text corpus (trillions of tokens) and trained on a single objective: predict the next token. No instructions, no preferences, no safety constraints. The model learns grammar, facts, reasoning patterns, coding conventions, and multilingual structures entirely from statistical patterns in the data.

**What you get:** A "base model" – capable of impressive text continuation but nearly useless for instruction following. It completes text, it does not answer questions. Ask it "What is the capital of France?" and it may continue with "What is the capital of Germany? What is the capital of Spain?" because that pattern is statistically likely in its training data.

**Scale of this stage:** Modern pre-training runs on trillions of tokens. Llama 4 Scout was pre-trained on approximately 40 trillion tokens; Qwen3 on approximately 36 trillion tokens. Pre-training consumes the vast majority of total training compute – everything that follows is comparatively cheap. **(From source: Meta Llama 4 Model Card, 2025; Qwen3 Technical Report, arXiv 2505.09388)**

### Stage 2: Fine-Tuning – "Learn to Follow Instructions"

The base model is further trained on curated datasets of instruction-response pairs: "When a user asks X, a good response looks like Y." This stage is called **Supervised Fine-Tuning (SFT)** and transforms the base model into an "instruct" model – one that treats user input as a question to be answered rather than text to be continued.

**What you get:** An "instruct model" that follows instructions, answers questions, and maintains conversational structure. The quality depends heavily on the volume, diversity, and quality of the SFT dataset.

The instruct model also expects a specific **prompt format** – a structured template with system messages and user/assistant turn markers. Deviating from the expected template degrades output quality, sometimes catastrophically. This is not a cosmetic preference; it is a behavioral contract established during fine-tuning. → Section 7B.2 for prompt templates.

### Stage 3: Alignment – "Learn What Humans Prefer"

The instruct model is further refined to align its behavior with human preferences. The dominant methods:

**RLHF (Reinforcement Learning from Human Feedback):** Human evaluators rank model outputs. A reward model learns from these rankings and guides the LLM toward preferred behaviors. Effective but expensive and complex.

**DPO (Direct Preference Optimization):** A simpler alternative that achieves similar alignment without training a separate reward model. The model learns directly from preference pairs (preferred response vs. rejected response). Widely adopted since 2024 due to lower complexity.

**What you get:** A model that produces outputs humans prefer – more helpful, less harmful, more structured. But also more "opinionated" and potentially over-cautious (refusing harmless requests, adding unnecessary caveats).

### The Emerging Fourth Stage: Reinforcement Learning with Verifiable Rewards (RLVR)

A newer paradigm gaining traction specifically for math and code: rather than relying on human preference judgments, the model is rewarded based on **objectively verifiable outcomes** – does the code run correctly? Does the math proof check out? This removes the subjectivity of human evaluation for domains where correctness is mechanically verifiable.

> → Full mechanism treatment: Section 3B.2.1 (Reasoning-Tuned) → 3B.2 file

### Context vs. Cutoff: Two Different "Memory" Limits

A distinction that prevents constant confusion in later sections:

**Knowledge cutoff** is the date when the model's training data ends. The model has no awareness of events, releases, or facts that emerged after this date. This is baked into the weights and cannot be changed. **(Example: Llama 4's cutoff is August 2024 — from source: Meta Llama 4 Model Card, 2025.)**

**Context window** is the amount of text the model can process *right now*, in a single conversation or prompt. You can supply information newer than the cutoff via the context window – the model can reason about it, but it has no pre-existing "knowledge" of it.

When a model fails to answer a question about a recent event, the cause is the cutoff (it never saw the data), not the context (it can process the information if you provide it).

### Why the Training Pipeline Matters for Operators

| You Observe... | The Cause Is Likely... | Training Stage Responsible |
|------|------|------|
| Model generates coherent text but ignores instructions | Base model behavior – no SFT | Missing Stage 2 |
| Model follows instructions but outputs are bland or evasive | Over-alignment – excessive safety tuning | Stage 3 too aggressive |
| Model attempts tool calls but formats them incorrectly | SFT data included tool-use examples but not enough | Stage 2 data quality |
| Model reasons well on math but fails on open-ended writing | RLVR-trained for verifiable domains, not creative tasks | Stage 4 specialization |
| Model refuses harmless requests with safety disclaimers | Alignment stage overweighted safety over helpfulness | Stage 3 miscalibration |
| Model behaves erratically when you change the prompt format | Prompt template doesn't match the one used during SFT | Stage 2 contract violation |

Understanding this pipeline is the prerequisite for Section 3B, where each stage is examined in full mechanical detail.

---

## 🔭 Future Horizon

> **The Transformer paradigm this entire manual builds on is being actively challenged.** None of the following are practical alternatives for mainstream local deployment today, but each represents a credible research direction with published work and, in some cases, working implementations.

| Development | What It Is | Why It Could Matter | Re-check |
|---|---|---|---|
| **Mamba-3** (State Space Models) | ICLR 2026 submission. MIMO formulation with trapezoidal discretization, complex-valued states. Next generation of SSMs after Mamba-1/2. | Could eliminate quadratic attention cost entirely, enabling unbounded context without KV cache growth. | After ICLR 2026 proceedings |
| **Jamba-style Hybrids** | Production models (AI21 Jamba 2) combining Transformer attention layers with Mamba SSM layers. | Practical middle ground – deployed today, not theoretical. Reduces attention cost while keeping attention's quality for critical layers. | **(⏳ Verify)** — adoption and engine support evolving |
| **LLaDA** (Large Language Diffusion with Attention) | Masked diffusion model for language generation. Generates all tokens simultaneously rather than autoregressively. | Would break the sequential generation bottleneck entirely – parallel token generation instead of one-at-a-time. | After deployment in any inference engine |
| **RLM** (Recursive Language Model) | Recursive LM with external tool context management (e.g., RLM-Qwen3-8B with Python REPL). | Could change how agent workflows and tool use are architected at the model level rather than the orchestration level. | After broader adoption beyond research |

> **⚠️ Unconfirmed:** DeepSeek V4 – widely speculated for mid-February 2026 release, with novel Engram and mHC techniques. No first-party confirmation as of 2026-02-09. If released, will require assessment across multiple sections. Re-check after 2026-02-20.

---

*Section 1 provides the conceptual vocabulary. Section 2 (Hardware Layer) establishes the physical constraints. Starting with Section 3, every architectural, training, and precision decision is described in terms of these primitives, against the boundary that Section 2 defines.*

---

*Document: LIFM Part I – Section 1: Conceptual Primitives v0.2*
*Next: Gepetto full read-through (Step 11), then final adjustments (Step 12)*
