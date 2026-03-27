# LIFM Research Brief Template
**Version:** 1.2
**Created:** 2026-02-09
**Updated:** 2026-03-26
**Purpose:** Standardized format for all LIFM section research (Step 3 of the Authoring Workflow)

---

## How to Use This Template

1. **Claude** fills this template out for each new or retrofit section (Step 3)
2. **Gepetto** takes the completed brief to Perplexity / Gemini / other research tools (Step 4)
3. **Together** we do the alignment check (Step 4a) against the brief's scope
4. **Claude** synthesizes research results, identifies contradictions and gaps. If unresolved items remain → formulates a **delta brief** (Step 5)
5. **Gepetto** takes the delta brief to Perplexity / Gemini for targeted follow-up (Step 5a)
6. **Together** final research alignment — all items resolved or explicitly marked unverifiable (Step 5b)

> **Why Claude doesn't do web research directly:** Claude's web search consumes significant context tokens better reserved for productive writing (Steps 7–12). External research tools (Perplexity, Gemini) are more efficient for fact-finding. Claude's strength is synthesis, contradiction detection, and brief formulation — not raw research.

---

## ── HEADER ──

```
# Research Brief – Section [X.Y]: [Title]
Version: v1
Date: YYYY-MM-DD
Section type: [ ] New section  [ ] Retrofit (verification)
For use with: Perplexity / Gemini / separate research chat
```

For **retrofit briefs**, add:
```
Current version: vX.Y (last verified: YYYY-MM-DD)
Core claims to verify: [list the 3–5 key assertions the existing section makes]
```
> **Deprecation rule:** If a core claim can no longer be verified, mark it as deprecated instead of silently rewriting around it. The reader must see that something changed.

---

## ── GOAL BLOCK ──

**One paragraph max.** State what this section needs to teach and at what depth.

### Guiding Filters (apply to every research question)

> **Inclusion test:** "What must the reader know to not misunderstand the sections that build on this?"
>
> **Change test:** "What changed since [last verified date] that would break old assumptions?"
>
> **Scope test:** "Does this belong in THIS section, or is it depth that lives elsewhere in the LIFM?"
>   → If elsewhere: note where, don't research it here.

---

## ── EVIDENCE REQUIREMENTS ──

These are non-negotiable for all research outputs:

| Requirement | Detail |
|---|---|
| **Sources per subsection** | Minimum 2–3 primary sources (paper, model card, official docs, reputable tech report) |
| **Every factual claim** | Source + date. No "it is generally accepted" |
| **Contradictions** | Mark explicitly, don't smooth over. Format: "⚡ Conflict: Source A says X, Source B says Y" |
| **Unsourced claims** | Flag as "⚠️ Unverified" – do not present as fact |
| **Currency** | All "current state" claims must reference artifacts from the last 6 months unless explicitly tagged (🗓 Snapshot) |
| **Scope discipline** | If a question leads into territory covered by another LIFM section, stop and note: "→ Depth in Section [X.Y]". Terminology clarification goes to Glossary, not to section prose. |
| **Thin evidence** | If a topic is clearly relevant but high-quality sources are sparse, note this explicitly ("⚠️ Relevant but poorly sourced") instead of forcing weak citations or silently omitting the topic |
| **Depth guard** | If a concept cannot be explained without equations or training-loss details, it is likely out of scope for this section. Flag it: "→ Too deep for [X.Y], consider [target section]" |

---

## ── RESEARCH QUESTIONS ──

### [X.1] – [Subsection Title]

- Question 1 (specific, operator-focused)
- Question 2
- ...

> **Scope boundary:** [What this subsection does NOT cover, and where that content lives]

### [X.2] – [Subsection Title]

- Question 1
- ...

> **Scope boundary:** ...

*(Repeat for each subsection)*

---

## ── 🔭 FUTURE HORIZON ──

**Inclusion criteria** – only list items that meet **at least one** of:
- **(a)** Peer-reviewed publication with reproducible results
- **(b)** Open weights available and runnable (downloadable, inference-tested)
- **(c)** Active development by a major lab with published technical report
- **(d)** Repeated independent mentions by multiple credible practitioners – flag as "⚠️ Practitioner signal – not validated"

Items meeting **none** of the above: **max 1 line** → "Exists, not operational."

### Topics to check:
- [Topic 1]
- [Topic 2]
- ...

---

## ── FORMAT NOTES ──

- **Output format:** Bullet points with inline sources. No essays, no finished prose.
- **Priority:** Current numbers, current model names, and whether foundational assumptions have changed
- **Flag uncertainty:** If the answer is "actively debated / no consensus" → say so explicitly
- **Numbering:** Must match current Master Structure (verify before sending)

---

## ── QUALITY CHECKLIST (for Step 4a alignment) ──

Use this when research results come back:

### Per Source (Perplexity, Gemini, etc.)
- [ ] Are inline sources with URLs provided? (No URLs = treat as unverified)
- [ ] Did the source follow the brief format, or did it write a finished article?
- [ ] Are claimed model names/versions verifiable? (Flag anything not independently confirmed)
- [ ] Is the scope respected, or did it creep into other LIFM sections?

### Cross-Source Alignment
- [ ] Where do sources **agree**? → High-confidence facts
- [ ] Where do sources **contradict**? → Must resolve via delta brief (Step 5)
- [ ] Where does only **one source** cover a topic? → Add to delta brief for independent verification
- [ ] What's **missing** from all sources? → Add to delta brief

### Scope Decisions
- [ ] Any content that belongs in a different LIFM section? → Note where, exclude here
- [ ] Any Future Horizon items that don't meet inclusion criteria? → Demote or remove
- [ ] Is the depth appropriate for this section's role? → "Operator minimum" not "textbook"

---

## ── LESSONS LEARNED (update after each use) ──

| Date | Section | Lesson |
|---|---|---|
| 2026-02-09 | Section 1 | Gemini ignores brief format and writes finished articles – useful as idea source, not as primary evidence |
| 2026-02-09 | Section 1 | Gemini produces plausible-sounding model names that may not exist (Mamba-3, DeepSeek V4) – always verify |
| 2026-02-09 | Section 1 | ChatGPT review caught missing Tensor/Weights/Activations/KV-Cache disambiguation – always check for implicit prerequisites |
| 2026-02-09 | Section 1 | "Largest model" questions need tight definition (open weights? dense vs MoE? locally runnable?) or they become rabbit holes |
| 2026-02-09 | Section 1 | Evidence requirements must be stated upfront in the brief – without them, research outputs are unfalsifiable summaries |
| 2026-02-09 | Section 1 | Gemini is unsuitable for primary definitions but effective for aggressive breadth-research when followed by a hard verification filter. Use as raw material supplier, not as author. |
| 2026-02-09 | Section 1 | When external research resolves or classifies items, mark status explicitly (Confirmed / Confirmed-Out-of-Scope / Unconfirmed-Leak / Experimental-Future-Horizon). No silent resolution. |
| 2026-03-26 | Section 3C | Claude web search burns too many context tokens for raw fact-finding. Better pattern: Claude synthesizes + formulates delta brief → Gepetto researches with external tools. Reserves Claude's context budget for productive writing. |
| 2026-03-26 | Section 3C | Gemini's DeepSeek V4 "confirmed" claims from Feb 2026 match earlier Lessons Learned pattern — Gemini asserts detailed specs for models that may be pre-release or speculative. Always cross-verify Gemini-only model claims. |
| 2026-03-26 | Section 3C | ChatGPT structural review (pre-research) identified four blind spots the Research Brief missed entirely: capability surfaces vs categories, specialization tax operationalization, synthetic data shift, failure-mode selection lens. External review BEFORE research catches framing errors that research alone cannot fix. |
