# 3B.6 Table Redesign — Dual-Table Schema Proposal

**Version:** v0.2 — Post-Review (ChatGPT + Gemini feedback integrated)
**Status:** Schema finalized, ready for build

## Design Rationale

The current single table mixes paradigm illustration with deployment candidates. Per ChatGPT review and editorial agreement: **split into two tables with distinct column schemas** that serve different readers.

- **Table A** teaches *training methodology* — every row illustrates a structurally different paradigm
- **Table B** serves *operator decisions* — every row is deployable on DGX Spark 128GB

The **cross-reference column** in Table B links back to Table A paradigms, creating a bridge without mixing concerns.

**Reviewer consensus (ChatGPT + Gemini):**
- Dual-table split: Correct
- Cross-reference bridge: Excellent
- Evidence hygiene: Strong — maintain A–D scale, no ad-hoc labels
- Add Gemma 3-27B to Table B for ecosystem balance
- Add Spark Validation column
- Add Reasoning Mode column (ChatGPT)
- Scout: Use "D", not "Low"
- GSPO correction rejected — Qwen3 TR §4 confirms GRPO (already fixed in v1.0.1)

---

## Table A — "Paradigm Reference Models (2026 Landscape)"

### Purpose Statement
> Each row illustrates a structurally distinct training methodology. These are not deployment recommendations. Models are selected because they cleanly exemplify a paradigm, regardless of whether they fit on the DGX Spark.

### Column Schema

| Column | Content | Notes |
|--------|---------|-------|
| **Model** | Name + param count | e.g., "DeepSeek-R1 (671B)" |
| **Arch Type** | Dense / MoE / MoE+MLA | Context from 3A, one word |
| **Training Stack** | Ordered pipeline stages | e.g., "Pre → SFT(synthetic CoT) → RL(GRPO) → RLVR" |
| **Key Paradigm** | What this row teaches | One phrase: the unique training innovation |
| **Evidence** | A–D for training claims | Overall disclosure level |
| **Source** | Primary reference | arXiv ID or model card |

### Rows

| Model | Arch Type | Training Stack | Key Paradigm | Evidence | Source |
|-------|-----------|---------------|--------------|----------|--------|
| **Llama 4 Maverick** (17B/400B+) | MoE | Pre → SFT(multimodal synthetic) → co-distill from Behemoth → lightweight DPO | **Co-distillation** — frontier teacher compresses into smaller MoE | A | arXiv 2601.11659 |
| **Qwen3-30B-A3B** (3B/30B) | MoE | Pre → SFT(long-CoT cold start) → GRPO(token-level) → thinking-budget training | **4-stage thinking pipeline** — GRPO + budget-controlled reasoning in tiny MoE | A | arXiv 2505.09388 |
| **DeepSeek-R1** (37B/671B) | MoE+MLA | Pre → R1-Zero(pure RL) → SFT(synthetic CoT) → RL(mixed rewards) | **RLVR-first reasoning** — R1-Zero demonstrated emergent CoT from pure RL | A | arXiv 2501.12948 |
| **DeepSeek-V3.2** (37B/671B) | MoE+MLA+DSA | Pre → specialist distill → unified RL(GRPO) with verifiable + agent rewards | **Unified RL** — reasoning, agency, and alignment merged in single RL stage | B | arXiv 2512.02556 |
| **Phi-4-Reasoning** (14B) | Dense | Pre → SFT(1.4M o3-mini traces) → rollout DPO → GRPO(math verifiable) | **High-ratio distillation** — frontier reasoning compressed into 14B dense | A | Microsoft Research |
| **Gemma 3-27B** (27B) | Dense | Pre → distillation + curriculum SFT → DPO → model merging | **Distillation + model merging** — balanced recipe without dedicated RL stage | A/B | arXiv 2503.19786 |

### What changed from current table
- **Removed:** All Spark-specific context (quant formats, memory, engine compat)
- **Removed:** Tool-use and Safety rows (capability layers, not paradigms)
- **Added:** "Key Paradigm" column — the *reason* this model is in the table
- **Simplified:** Training stack to single-line pipeline notation
- **Kept:** All 6 current models — each genuinely illustrates a distinct paradigm

---

## Table B — "Spark-Deployable Training Profiles (128GB Unified Memory)"

### Purpose Statement
> Every row is a real deployment candidate for the DGX Spark. Training profiles are summarized for operational awareness, not paradigm illustration. If you need to understand *why* a training method matters, follow the paradigm cross-reference to Table A.
>
> Table B may contain deployment variants of paradigms illustrated in Table A (e.g., Dense vs. MoE variants within the same training family). Architecture choice is orthogonal to training paradigm — this reinforces the 3A × 3B separation.

### Column Schema

| Column | Content | Notes |
|--------|---------|-------|
| **Model** | Name + total params | What you download |
| **Arch Type** | Dense / MoE | One word |
| **Quant Format** | What fits in 128GB | NVFP4, FP8, INT4(GGUF), etc. |
| **Training Profile** | One-line pipeline summary | e.g., "Pre→SFT→RL→Long-Ctx" |
| **Disclosure** | A–D | How much do we actually know? |
| **Reasoning Mode** | None / Toggle / RLVR-based / Hybrid | Does it produce ⟨think⟩ blocks? Budget control? |
| **Safety** | Standard / Light / Removed / Unknown | Deployment flag, not training axis¹ |
| **Spark Validation** | Benchmarked / Load-tested / Theoretical / Not tested | Has this been verified on the reference platform? |
| **Deployment Notes** | Engine compat, known issues, thermal | Operator-critical info |
| **Paradigm Ref** | → Table A row (if applicable) | Bridge column |

> ¹ Safety appears in Table B as an **operational flag** (what behavior to expect at deployment), not as a training paradigm. The mechanisms behind safety training are covered in 3B.5.

### Rows

| Model | Arch | Quant | Training Profile | Disclosure | Reasoning | Safety | Spark Val. | Deployment Notes | Paradigm Ref |
|-------|------|-------|-----------------|------------|-----------|--------|------------|-----------------|-------------|
| **Qwen3-32B** | Dense | FP8 / NVFP4 | Pre→SFT(long-CoT)→GRPO→budget training | A | Toggle (thinking mode + budget) | Standard (RLHF/RLAIF) | Not tested | Dense variant of Qwen3 family; both engines supported | → Qwen3 thinking pipeline (Table A) |
| **DeepSeek-R1-Distill-Llama-70B** | Dense | NVFP4 | Distilled from R1 671B: SFT on reasoning traces | A | RLVR-based (inherited) | Light | Not tested | Distilled, not full R1 pipeline; 70B requires NVFP4 | → RLVR-first reasoning (Table A) |
| **Llama 3.3-70B-Instruct** | Dense | NVFP4 | Pre→SFT→DPO; no documented RLVR | A/B | None | Standard (Meta safety) | Not tested | Mature, well-tested ecosystem; no reasoning mode | — |
| **Llama 4 Scout** (17B/109B) | MoE | FP8 / NVFP4 | D – Architecture disclosed; post-training undisclosed | D | Unknown | Standard (Meta safety) | Not tested | 16 experts; iRoPE long-context; training pipeline undisclosed | → Co-distillation (Table A) |
| **Gemma 3-27B-IT** | Dense | FP8 / NVFP4 | Pre→Distill→DPO→Merge | A/B | None | Standard (Google safety) | Not tested | Interleaved attention; unique KV cache profile (→3A) | → Distill+Merge (Table A) |
| **Dolphin 3.0 R1 Mistral 24B** | Dense | FP8 / NVFP4 | SFT on ~800K reasoning traces; no documented RL/DPO | B | None (CoT via prompting) | Removed (by design) | Not tested | Teacher: Not disclosed (D); dataset "Dolphin-R1"; uncensored | — |
| **DeepHermes-3 24B** | Dense | FP8 / INT4(GGUF) (⏳) | SFT distillation (R1-style); dual-mode training | B | Toggle (⟨think⟩ via system prompt) | Light (alignment-light) | Not tested | NVFP4 availability unverified; reasoning toggle via system prompt | — |

### Key design decisions
- **Quant formats:** DeepHermes-3 marked as `FP8 / INT4(GGUF) (⏳)` per Gemini's valid point — NVFP4 checkpoint not confirmed for community models
- **Scout training profile:** The D-level disclosure *is* the training profile entry. No inference, no speculation.
- **Reasoning Mode column:** Surfaces operationally critical information that was previously buried in training profile text. Directly affects latency, token cost, and prompt design.
- **Spark Validation:** All currently "Not tested" — column will be systematically populated through the planned benchmark initiative
- **Safety footnote:** Explicit separation from training paradigm to prevent epistemological drift

---

## Cross-Reference Design

The `Paradigm Ref` column in Table B uses arrow notation: `→ [paradigm name] (Table A)`

This means:
- Table B reader who wants to know *what co-distillation means* follows the pointer
- Table A reader who wants to know *what runs on Spark* looks at Table B
- Neither table needs to carry the other's information

Models in Table B with no Table A counterpart get `—` (they're operator-relevant but don't illustrate a unique paradigm).

---

## Resolved Review Items

| Item | Resolution | Source |
|------|-----------|--------|
| Qwen3-32B vs 30B-A3B | Keep both; clarifying sentence added above Table B | ChatGPT + Gemini |
| Spark Validation | Own column, 4 values (not badge in Deployment Notes) | ChatGPT proposal, preferred over Gemini badge |
| Gemma 3-27B in Table B | Added, with cross-ref to Table A | ChatGPT + Gemini |
| Scout disclosure | "D" with qualifying note in Training Profile cell | ChatGPT + Gemini |
| Reasoning Mode column | Added with 4 values | ChatGPT |
| Safety = deployment flag | Footnote added to prevent paradigm confusion | ChatGPT |
| GSPO→GRPO | Gemini correction rejected — Qwen3 TR §4 confirms GRPO (v1.0.1 changelog) | Prior verification |
| DeepHermes-3 NVFP4 | Marked (⏳) unverified; listed as FP8 / INT4(GGUF) | Gemini |
