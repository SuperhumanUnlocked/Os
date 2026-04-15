# LIFM – Process & Editorial Guidelines

> **Scope:** Internal authoring process, editorial standards, file organization, and project tracking for the Local Intelligence Field Manual.
> This document is not part of the published manual.

---

## Status

> **Status:** Process revision – transitioning to research-first workflow
> **Version:** Master Structure v1.0
> **Master Location:** `D:\ai\KnowledgeBase\LIFM\`

---

## Supporting Documents

- 📋 Research Brief Template (`LIFM_Research_Brief_Template.md`) – Standardized format for all LIFM section research (Step 3)
- 📋 Research Backlog (`LIFM_Research_Backlog.md`) – Verified research items from completed sections targeting future sections
- 📊 Benchmark Tracker – DGX Spark Section 2 – Work order, process, status, and all measured results (6 models × 2 engines)
- **Glossary** *(planned)* – Term definitions with back-references
- 🚀 Start Prompt for New Chats – Copy & paste into every new Claude chat

---

## Development Process

### Authoring Workflow (14 Steps)

| Phase | Step | Who | What |
|-------|------|-----|------|
| **Define** | 1 | Together | Define the knowledge field (scope, boundaries, relevance) |
| | 2 | Together | Structure the knowledge field → update Master Structure |
| **Research** | 3 | Claude | Formulate a targeted research brief for the section (using `LIFM_Research_Brief_Template.md`). First check `LIFM_Research_Backlog.md` for pre-verified items targeting this section. |
| | 4 | Gepetto | Research via Perplexity / Gemini / separate chat → first summary |
| | 4a | Together | Quick alignment: Is the information base sufficient, or are there gaps? |
| | 5 | Claude | Cross-source synthesis: align research results, identify contradictions, flag unverified claims. If gaps or contradictions remain → formulate a **follow-up research brief** (delta brief) targeting only the unresolved items. |
| | 5a | Gepetto | *(If delta brief exists)* Follow-up research via Perplexity / Gemini targeting only the gaps and contradictions from Step 5. |
| | 5b | Together | Final research alignment. All open items resolved or explicitly marked as unverifiable. |
| | 6 | Together | Update the section structure if needed |
| **Write** | 7 | Claude | Write a complete first draft as artifact |
| **Review** | 8 | Gepetto | Send draft to ChatGPT and Gemini with a **focused review brief** |
| | 9 | Together | Evaluate reviews, discuss, Claude integrates agreed changes |
| **Finalize** | 10 | Claude | Write final version as `.md` file |
| | 11 | Gepetto | Full read-through → discuss details, questions, findings |
| | 12 | Claude | Incorporate final adjustments |
| **Maintain** | 13 | Gepetto | Ongoing use → flag issues, new information, practical findings |
| | 14 | Together | Passages older than 3 months → verify & refresh (update date stamp even if unchanged) |

> **Rationale for Step 5 (revised 2026-03-26):** Claude's web search consumes significant context tokens that are better reserved for productive writing (Steps 7–12). External research tools (Perplexity, Gemini) are more efficient for fact-finding. Claude's strength is synthesis, contradiction detection, and brief formulation — not raw research. The delta brief pattern ensures targeted follow-up without wasting context budget.

### Retrofit Process for Existing Sections

Existing sections skip Steps 1–2 (structure exists) and enter at Step 3:
1. Claude formulates a **verification research brief** per section: "This section claims X, Y, Z – does this still hold as of [current date]?"
2. Gepetto researches (Step 4), Claude synthesizes and identifies gaps (Step 5)
3. If contradictions or gaps remain → Claude formulates a **delta brief** (Step 5), Gepetto researches again (Step 5a)
4. Update only what has changed; set a fresh date stamp
5. Full rewrite only if structural problems are found

### Collaboration Model

Content is developed across Claude (primary author, integration, structure, synthesis), ChatGPT (technical review, framework contributions), and Gemini (technical review, infrastructure expertise). Gepetto makes all final decisions. Research contributions via Perplexity where needed.

**Division of labor for research:**
- **Perplexity / Gemini:** Raw fact-finding, current model specs, benchmark data, evidence gathering
- **Claude:** Research brief formulation, cross-source synthesis, contradiction detection, delta brief creation, integration into content
- **ChatGPT:** Structural review, framework feedback, identifying blind spots

---

## Editorial Rules

### 1. Causality Rule
> *"If I change X, what happens to Y in my performance/intelligence?"*
> Every section must answer this. Facts without impact explanation → not done.

### 2. Relevance Markers
> - 🔴 Changes outcomes daily/weekly, OR must-know for model selection (incl. future-critical like Tool Use)
> - 🟡 Important for model comparison, debugging, or upcoming project phases
> - ⚪ Background knowledge – know it exists, refer back for edge cases
> - **Test:** Too high if removing it wouldn't change a near-term decision. Too low if ignorance causes a bad selection or runtime failure.

### 3. Numeric Claim Tags
> Every number must be tagged:
> - **(Rule-of-thumb)** – approximation
> - **(Measured)** – tested on our Spark or cited benchmark
> - **(From source: title/date)** – traceable origin
>
> No untagged numbers. Prevents "sounds-right" dogma.

### 4. Common Traps Requirement
> Every 🔴 subsection includes a **"⚠️ Common Traps"** box: frequent misconceptions and errors.

### 5. Future Horizon Boxes
> **"🔭 Future Horizon"** boxes mark developments that are too important to ignore but too early to build on. Not speculation – only include items with published research, working prototypes, or active development by major labs.
>
> **Future Horizon is the only allowed place for non-deployed items.** All other content must describe deployed, usable technology.
>
> Rules: No mechanism explanation (too early), no recommendations (nothing to recommend yet). Just: what it is, why it could matter, and when to re-check.
>
> These boxes are mandatory review targets during the 3-month refresh cycle (Step 14).

### 6. Mechanism Over Snapshot (12-Month Truth Test)
> Every claim must pass: *"Will this still be true in 12 months?"*
>
> **Yes →** Write it. Mechanisms, physics, structural relationships, conditional decision logic.
> **No →** Rewrite as the timeless mechanism. If the time-bound fact is needed, tag it:
> - **(⏳ Verify)** – likely to change; check current docs before relying on it
> - **(🗓 Snapshot YYYY-MM)** – describes a point in time, not a universal truth
>
> **Allowed Snapshot Zones** (tagged statements expected):
> Landscape summaries (🗓), Compatibility matrices (⏳), Performance numbers (⏳ or 🗓)
>
> Everything else: mechanism-first, no exceptions.
>
> **Decision logic ≠ prescriptive defaults.** ✗ "Always use NVFP4." ✓ "If latency-tolerant and hardware supports native FP4, NVFP4 offers the best throughput-per-VRAM tradeoff."

### 7. Freshness Rule
> AI-generated content (Claude, ChatGPT, Gemini) defaults to training data, not current facts. Every section requiring current state goes through the Research phase (Steps 3–5) before writing. No exceptions.

---

## Content Guidelines

### Per-Section Format
- **Section 2 (Hardware):** Master Decision Table (Model Size × Quantization × VRAM → Viable Config)
- **Section 3 (Model Layer):** 4D coordinate notation for real models, e.g. "Dense-GQA + Reasoning-Tuned + Code-Specialized + FP8"
- **Section 5 (Ecosystem):** Two sub-pages max. No community model cataloging – families, lineage, format compatibility only.
- **Part II (Evaluation):** Practical tests you actually run locally, not benchmark encyclopedia.
- **Part V (Field Manual):** Written LAST as distillation of Parts I–IV.

### Governance Scope Note (to be expanded)

> Section 9 currently covers governance for running models as services (API, users, logging, safety). After Section 11A/11B (Orchestration + Memory) is written, governance must extend to:
> - Tool execution permissions (autonomy boundaries, approvals, idempotency)
> - Memory write policy (what is stored, provenance tags, invalidation, drift control)
> - Escalation and auditability (why an agent acted, what it used, what it changed)

### Section File Header Standard
> Every section `.md` file must include this header block:
> ```
> Last verified: YYYY-MM-DD
> Verification scope: [what was checked]
> Version: vX.Y
> ```
> The 3-month refresh cycle (Step 14) updates `Last verified` even if content is unchanged.

---

## File Organization

### Naming & Structure
- `LIFM_Master_Structure.md` = public-facing navigation (Table of Contents)
- `LIFM_Process_and_Editorial.md` = this document (internal process & standards)
- `LIFM_Research_Brief_Template.md` = standardized template for all research briefs (Step 3)
- `LIFM_Research_Backlog.md` = verified research items from completed sections that target future sections. Consult at Step 3 of each new section. Items removed once integrated into a draft.
- `LIFM_Glossary.md` = separate term reference, maintained alongside content sections
- Content in separate `.md` files per section
- Large sections split along learning boundaries (e.g., 3A → 3A.1 Compute Architecture + 3A.2 Context & Memory, 3C → 3C.1 Core Specializations + 3C.2 Extended Specializations)
- File names use underscore convention (e.g., `LIFM_Part_I_Section_3A1_Compute_Architecture.md`), text references use dot notation (3A.1)

### Notion Mirror
> Local `.md` files are the master – Notion is synchronized once content is stable.
>
> Notion main page: https://www.notion.so/302826dce90a81bbaf42f687bf759b39
>
> **Known Notion API Limitations:**
> - **Tables:** Each `<tr>` must be on its own line. If multiple `<tr>` elements share a line, Notion appends cells as additional columns instead of new rows (result: double columns, half rows). Verified in Section 2 and 3B.
> - **Mermaid:** Notion does not render Mermaid diagrams natively. Include as code blocks or omit from Notion version; local `.md` remains the complete source.
> - **Filenames ending in `.md`:** Notion auto-links any text ending in `.md` (e.g., `Paradigm.md` becomes a hyperlink). Cosmetic only, no content loss.

---

## Section Completion Status

| Section | Version | Status |
|---------|---------|--------|
| 1 – Conceptual Primitives | v0.2 | Complete |
| 2 – Hardware Layer | v0.8 | Complete |
| 3A.1 – Compute Architecture | v0.9 | Complete → `LIFM_Part_I_Section_3A1_Compute_Architecture.md` |
| 3A.2 – Context & Runtime Memory | v0.9.1 | Complete → `LIFM_Part_I_Section_3A2_Context_and_Runtime_Memory.md` |
| 3B.1 – Training Methods | v1.1 | Retrofitted 2026-02-13 → `LIFM_Part_I_Section_3B1_Training_Methods.md` |
| 3B.2 – Behavioral Profiles | v1.1 | Retrofitted 2026-02-13 → `LIFM_Part_I_Section_3B2_Behavioral_Profiles.md` |
| 3B.3 – Safety & Anti-Alignment | v1.1 | Retrofitted 2026-02-13 → `LIFM_Part_I_Section_3B3_Safety_and_Anti_Alignment.md` |
| 3C.1 – Core Specializations | v1.0 | Retrofitted 2026-03-26 → `LIFM_Part_I_Section_3C1_Core_Specializations.md` |
| 3C.2 – Extended Specializations & Decision Framework | v1.0 | Retrofitted 2026-03-26 → `LIFM_Part_I_Section_3C2_Extended_Specializations.md` |
| 3D.1 – Precision Foundations | v1.0 | Retrofitted 2026-03-26 → `LIFM_Part_I_Section_3D1_Precision_Foundations.md` |
| 3D.2 – Precision in Practice | v1.0 | Retrofitted 2026-03-26 → `LIFM_Part_I_Section_3D2_Precision_in_Practice.md` |
| 5A – Context Budget & Lifecycle | v0.2 | New 2026-04-13 → `LIFM_Part_I_Section_5A_Context_Budget_and_Lifecycle.md` |
| 5B – External Memory & State Persistence | v0.2 | New 2026-04-14 → `LIFM_Part_I_Section_5B_External_Memory_and_State.md` |

---

## Open Questions

- [ ] Primary use cases for Gepetto → needed for Part III (Decision Matrix) weighting
- [ ] Part V: separate document or integrated?
- [ ] Agent workflow scope → confirms 🔴 for 3C.3

---

*Document: LIFM Process & Editorial Guidelines*
