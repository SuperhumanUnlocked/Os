# Energo Eudaimonia Engine (E³)

**Operative Self-Improvement Layer of the Gepetto / CORDIS Ecosystem**

---

**Version:** 0.1 – Foundational Concept  
**Status:** Design Phase  
**Created:** 2025-10-13  
**Language:** English

---

## 1. Name & Meaning

**Energo** — from Greek *energeia*: the active force, the internal drive that brings potential into form.

**Eudaimonia** — from Aristotelian ethics: human flourishing; the state of a system living in alignment with its purpose.

**Engine** — the technical manifestation of motion; a structure that executes and refines.

Together, **E³** expresses *directed vitality*: a system that does not merely function but *functions rightly*—efficient, self-aware, and ethically aligned with its telos.

### Naming Conventions

**Official (Documentation, Vision, Papers):**
- "Energo Eudaimonia Engine (E³)"

**Code (Implementation):**
- `e3` (lowercase, Python package)
- Example: `from e3.optimizer import WorkflowOptimizer`

**Casual (Chat, Logs, UI):**
- "E3", "Energo", "Engine"

---

## 2. Concept Overview

The **Energo Eudaimonia Engine (E³)** is the **operative self-improvement layer** inside the Gepetto meta-architecture.

Where **CORDIS** manages *truth, coherence, and knowledge evolution*,  
**E³** governs *execution, refinement, and process evolution*.

**Key Distinction:**
- CORDIS asks: "What is true?"
- E³ asks: "What works?"

E³ observes how the ecosystem works, measures effectiveness, and iteratively improves tools, code, and workflows. It turns reflection into optimization; CORDIS turns data into understanding.

The two are connected by the **Adaptive Membrane** – a controlled bridge for knowledge flow and contextual feedback, maintaining domain purity while enabling co-evolution.

---

## 3. Architectural Placement

```
┌────────────────────────────┐
│          GEPETTO           │
│  Meta Operating System     │
│  (Third Intelligence)      │
└────────────┬───────────────┘
             │
 ┌───────────▼────────────┐
 │         CORDIS         │
 │  Epistemic Center      │
 │  (Truth / Coherence)   │
 └───────┬────────────────┘
         │
   Adaptive Membrane
 (Shared Context & Promotion)
         │
 ┌───────▼────────────────┐
 │  Energo Eudaimonia Engine │
 │  Operative Layer         │
 │  (Action / Optimization) │
 └──────────────────────────┘
         │
 ┌───────▼────────────────┐
 │    Infrastructure      │
 │  (Gateway / Ollama)    │
 └────────────────────────┘
```

---

## 4. Core Principles

1. **Self-Observation** – Every process tracks its impact and learning curve
2. **Measured Improvement** – No change is accepted without quantifiable gain
3. **Collaborative Correction** – CORDIS defines the "why"; E³ perfects the "how"
4. **Ethical Teleology** – Efficiency serves purpose, not vanity
5. **Traceability** – All patches and iterations remain contextualized and reversible
6. **Fail-Closed** – When policies are not met, withhold output and record why

---

## 5. CORDIS vs. E³ (Domain Separation)

### Why Two Separate Systems?

**Fundamental difference in validation criteria:**

| Aspect | CORDIS (Epistemic) | E³ (Operative) |
|--------|-------------------|---------------|
| **Focus** | What is true? | What works? |
| **Validates** | Logical consistency, Source quality, Temporal stability | Syntax correctness, Test coverage, Performance |
| **Nodes** | `type: epistemic` | `type: operative` |
| **Score** | RKI (Resonance/Coherence/Integrity) | QMI (Quality/Maintainability/Impact) |
| **Storage** | `cordis/nodes/` | `e3/nodes/` |
| **Tools** | Evidence Gate, AI Roundtable | Code Patterns, Failure Memory |
| **Goal** | Truth & Coherence | Efficiency & Stability |

### Exclusion Zones

**CORDIS does NOT write:**
- E³ Operative Nodes
- Code Patterns
- QMI Scores

**E³ does NOT write:**
- CORDIS Epistemic Nodes
- Evidence Gate Rules
- RKI Scores

**Cross-read allowed, cross-write forbidden.**

---

## 6. Shared Infrastructure (Today)

E³ and CORDIS share (already operational):

### 1. Security Gateway
- Trust Levels (L1-L5)
- Operation whitelist
- Audit logging
- One Door Policy

### 2. Worker Bees / Queens Architecture
- **Local LLMs** (Ollama: Qwen, Llama) - Worker Bees
- **Cloud AIs** (Claude, ChatGPT) - Queens
- Same orchestration layer

### 3. Knowledge Node Protocol (Planned)
- Common schema: `node_id, type, content, score, sources, metadata`
- Type field determines owner: `epistemic` (CORDIS) vs `operative` (E³)

### 4. Git Infrastructure
- Same repository (`D:\ai`)
- Branch naming: `agent/claude/<task>`, `agent/chatgpt/<task>`
- Same commit conventions

---

## 7. Adaptive Membrane (MVP)

The **Adaptive Membrane** is the controlled interface between CORDIS and E³.

**Not:** A simple API layer  
**But:** An intelligent mediator with its own logic

### Three Logical Zones

| Zone | Type | Content | Write Access |
|------|------|---------|--------------|
| **Epistemic Core (CORDIS)** | `epistemic` | Theories, validation rules, RKI scores | CORDIS only |
| **Shared Context (Membrane)** | `context` | Status snapshots, cross-refs, promotion candidates | Both |
| **Operative Core (E³)** | `operative` | Code patterns, metrics, QMI scores | E³ only |

### Communication Rules

**Rule 1: Cross-Read Allowed**
- CORDIS reads E³ nodes → operative evidence informs epistemic hypotheses
- E³ reads CORDIS nodes → epistemic rules become operative constraints

**Rule 2: Cross-Write Forbidden**
- Enforced by Security Gateway (type-based validation)
- Violations → `403 Forbidden`

**Rule 3: Promotion Only With Validation**
- Operative → Epistemic requires:
  - QMI > 0.9
  - ≥ 30 days operational stability
  - ≥ 3 independent validations
  - 0 rollbacks (14 days)
  - AI Roundtable approval (future)

**Rule 4: Epoch-Based Synchronization**
- Daily Sync (02:00): Promotion candidates, context snapshots
- Weekly Deep Sync (Sunday 03:00): Full consistency check
- On-Demand: Before major decisions

### Membrane Artifacts (Phase 2+)

**Context Nodes:**
```json
{
  "context_id": "ctx_001",
  "type": "context",
  "timestamp": "2025-10-13T10:00:00Z",
  "snapshot": {
    "tests_passing": true,
    "iteration_time_delta": "-12%"
  }
}
```

**Cross-References:**
```json
{
  "epistemic_node": "epistemic_042",
  "operative_node": "operative_089",
  "relation": "validates",
  "strength": 0.92
}
```

**Promotion Candidates:**
- Manual for Phase 0-2
- Automated suggestions in Phase 3+

---

## 8. Iterative Development Strategy

E³ and CORDIS evolve **in parallel, not sequentially:**

```
Phase Timeline:
├─ E³ Phase 0/1: Editor integration (NOW)
├─ CORDIS Phase 1-2: Evidence Gate + Knowledge Nodes (NEXT)
├─ E³ Phase 2: Adaptive Membrane MVP (THEN)
├─ CORDIS Phase 3: AI Roundtable (PARALLEL)
└─ E³ Phase 3: Light automation (AFTER)
```

### Why Parallel?

- **E³ Phase 0/1** handles complexity BEFORE CORDIS implementation
- **CORDIS Phase 1-2** provides knowledge structure FOR E³ Phase 2
- Both inform each other iteratively

### Long-Term Goal

Eventually, both systems self-improve under supervision.  
Then, human can step back.

---

## 9. Implementation Roadmap

### Phase 0 — Editor Wiring (NOW - 1 Week)

**Goal:** Connect ChatGPT, Claude, and Ollama in VS Code

**Stack:**
- **Continue** (multi-model router)
- **Cline** (diff executor with preview)
- **Git** (versioning, branches)

**Workflow:**
1. Model A (ChatGPT or Claude) proposes patch
2. Model B (Claude or ChatGPT) reviews patch
3. Cline shows diff preview
4. User confirms
5. Cline applies diff on branch `agent/<model>/<task>`
6. Quick tests run
7. Git commit

**Success Criteria:** See Section 10

---

### Phase 1 — Cross-Review Loop (2-3 Weeks)

**Goal:** Establish dual-validation between models

**Mechanism:**
- Continue orchestrates: Model A writes, Model B reviews
- Patches only (no direct file writes)
- Git branch per agent/task
- E³ tracks metrics (pass rate, time, rollbacks)

**Metrics (Start with 3 only):**
- First-try test pass rate
- Time per iteration
- Rollback rate

**Outcome:**
- 1 feature without copy-paste
- Documented review
- Green tests
- First operative node (manual)

---

### Phase 2 — Adaptive Membrane MVP (2-3 Weeks)

**Goal:** Implement Shared Context Cache

**Deliverables:**
- Context nodes (JSON storage)
- Cross-references (epistemic ↔ operative)
- **Manual promotions** (human-initiated)

**Storage:**
```
D:\ai\membrane\
├── context\
│   └── context_*.json
├── promotions\
│   └── promotion_*.json  (manual for now)
└── cross_refs\
    └── epistemic_*_operative_*.json
```

**Not Included Yet:**
- Automated promotion pipeline
- AI Roundtable roles
- Consensus scoring
- Time-decay policies

---

### Phase 3 — Light Automation (Future)

**Goal:** Add scripts for automation

**Features:**
- Auto-suggest promotion candidates
- Weekly context snapshots
- Basic metrics dashboard

**Only after Phase 0-2 are stable (3+ months).**

---

## 10. Phase 0 Success Criteria

E³ Phase 0 is complete when:

✅ **Continue + Cline** installed and configured  
✅ **Claude + ChatGPT + Ollama** accessible in same editor  
✅ **One complete workflow** executed:
- Model A proposes patch
- Model B reviews patch
- Cline applies diff (with confirmation)
- Tests pass
- Git commit successful

✅ **First context node** created (JSON, manual)  
✅ **No copy-paste** between chats required

**Target:** 1 week from now (2025-10-20)

---

## 11. Tomorrow's Action Checklist

**Immediate next steps:**

### VS Code Setup
1. Install **Continue** extension
2. Install **Cline** extension
3. Configure Continue:
   - Add Anthropic (Claude)
   - Add OpenAI-compatible (ChatGPT)
   - Add Ollama (`http://localhost:11434/v1`) with Qwen-Coder or Llama-Coder

### Cline Configuration
1. Enable diff previews
2. Restrict file scope to `D:\ai`
3. Require confirmation before writes
4. Test mode: dry-run first

### Test Workflow
1. Pick small refactor task (e.g., "add docstring to function X")
2. Have Claude propose patch
3. Have ChatGPT review patch
4. Apply via Cline on `agent/claude/add-docstring`
5. Run quick tests
6. Commit if green

### First Context Node
Create `D:\ai\membrane\context\ctx_001.json`:
```json
{
  "context_id": "ctx_001",
  "type": "context",
  "timestamp": "2025-10-13T10:00:00Z",
  "snapshot": {
    "task": "add docstring",
    "tests_passing": true,
    "time_taken": "5min",
    "models_used": ["claude", "chatgpt"],
    "commit_hash": "abc123"
  }
}
```

---

## 12. Risks & Mitigations

### Risk 1: E³ Optimizes Metrics, Not Reality (Goodhart's Law)
**Mitigation:**
- Manual review for first 50 promotions
- Rotate evaluation sets
- Human-in-loop for all Phase 0-2 promotions

### Risk 2: Premature Automation Complexity
**Mitigation:**
- Manual promotions Phase 0-2
- Automate only in Phase 3+ (after 3+ months data)
- Start with 3 metrics only

### Risk 3: CORDIS/E³ Domain Leakage
**Mitigation:**
- Security Gateway enforces type-based write restrictions
- Regular audits of cross-references
- Clear documentation of exclusion zones

### Risk 4: Token/Latency Overhead (Multi-Model Calls)
**Mitigation:**
- Use local Ollama for simple reviews
- Cloud models only for complex tasks
- Async execution where possible

### Risk 5: Over-Planning Paralysis
**Mitigation:**
- This document defines concept only
- Implementation details deferred to future phases
- Focus on Phase 0 completion first

---

## 13. Advantages Over Conventional Approaches

| Domain | Conventional AI Coding | Energo Eudaimonia Engine |
|--------|----------------------|-------------------------|
| **Memory** | Session-bound, forgetful | Persistent through CORDIS knowledge nodes |
| **Validation** | Syntax + tests only | Epistemic + operative validation |
| **Self-Correction** | Local, ad-hoc | Global via Membrane + Knowledge Nodes |
| **Coordination** | Single-model | Multi-agent cross-review (Claude ↔ ChatGPT ↔ Ollama) |
| **Learning Logic** | Data-driven | Knowledge-, ethics-, and process-driven |
| **Goal Orientation** | Raw efficiency | Purposeful coherence (Eudaimonia) |
| **Persistence** | None | Operative nodes + Failure Memory |
| **Scope** | Code completion | Development process itself |

---

## 14. Future: Detailed Specifications

For Phase 2+ implementation details, see:

- **[E3_CHARTER.md](E3_CHARTER.md)** - Full system specification (FUTURE)
- **[ADAPTIVE_MEMBRANE.md](ADAPTIVE_MEMBRANE.md)** - Interface specification (FUTURE)

These documents describe future implementation details including:
- Automated promotion pipeline
- QMI scoring formulas
- AI Roundtable roles
- Consensus scoring
- Conflict resolution
- Full sync protocols

**Note:** These are deferred to Phase 2+ (3+ months from now).

---

## 15. Summary for External Stakeholders

**Energo Eudaimonia Engine (E³)** is the **self-reflective operative core** of Project Gepetto – a development ecosystem that improves its own methods, tools, and workflows through structured feedback and ethical coherence.

Through the **Adaptive Membrane**, E³ communicates with **CORDIS** (the epistemic center), transforming mere efficiency into meaningful excellence.

**Current Status:** Phase 0 (Editor Integration)  
**Timeline:** 1 week to Phase 0 completion, then iterative development with CORDIS

---

## Document Status

**Version:** 0.1 – Foundational Concept  
**Status:** Design Phase  
**Last Updated:** 2025-10-13  
**Contributors:** Claude (Anthropic), ChatGPT (OpenAI), Mirko

**Related Documents:**
- `GEPETTO_MASTER.md` - Complete project overview
- `CORDIS/CORDIS_Philosophy.md` - Epistemic principles
- `E3_CHARTER.md` - Detailed specification (FUTURE)
- `ADAPTIVE_MEMBRANE.md` - Interface specification (FUTURE)

**Location:** `D:\ai\docs\E3_CONCEPT.md`

---

**END OF E³ CONCEPT v0.1**
