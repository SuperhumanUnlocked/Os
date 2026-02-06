# {Phase} — {Title}: Concept

**Version:** v0.1 (initial draft)  
**Date:** {YYYY-MM-DD}  
**Author:** {who wrote the concept}  
**Review 1:** {Reviewer} — {status: pending / ✅ reviewed}  
**Review 2:** {Reviewer} — {status: pending / ✅ reviewed}  
**Implementation:** {who implements}  
**Testing:** {who tests + where}

---

## 1. Context

{Brief summary: What happened before this phase? What triggered this work? Reference predecessor phase if applicable.}

**In Scope:** {What this concept covers}

**Not in Scope:** {Explicit exclusions to prevent scope creep}

---

## 2. Current State (IST Analysis)

### 2.1 What Works

{Describe working functionality relevant to this change. Be specific — file names, code paths, behaviors.}

### 2.2 What's Missing / Broken

{The gap between current state and desired state. This is the "why" for the implementation.}

### 2.3 Already Completed (Prerequisites)

{List what was done in previous phases that this concept builds on. Checkmarks for clarity.}

- ✅ {prerequisite 1}
- ✅ {prerequisite 2}

---

## 3. Design

### 3.1 Approach

{High-level description of the solution. Why this approach over alternatives?}

### 3.2 Key Decisions

{Document important design choices. For each: what was decided, why, what was the alternative.}

### 3.3 Algorithm / Logic (optional)

{Only if the concept involves non-trivial logic: pseudocode, flowcharts, parameter mappings, state machines. Skip this section for simple config changes or one-liner updates.}

---

## 4. Review Questions

{Open questions for the 6-Eyes review chain. Number them for easy reference in review feedback.}

| # | Topic | Question | Author Recommendation |
|---|-------|----------|-----------------------|
| 1 | {area} | {question} | **{recommended option}** — {rationale} |
| 2 | {area} | {question} | **{recommended option}** — {rationale} |

---

## 5. Affected Files (Inventory)

{Group by topic/package if the concept covers multiple themes.}

### 5.1 {Topic/Package A}

| File | Repo | Change | Est. Lines |
|------|------|--------|------------|
| `{path/to/file}` | {Gepetto/spark} | {what changes} | ~{n} |

### 5.2 {Topic/Package B}

| File | Repo | Change | Est. Lines |
|------|------|--------|------------|
| `{path/to/file}` | {Gepetto/spark} | {what changes} | ~{n} |

---

## 6. Dependencies

{Which topics/packages depend on each other? Which are independent? Use a tree or list.}

```
Topic A
   └── independent of B
   └── requires: {prerequisite}

Topic B
   └── independent of A
   └── requires: {prerequisite}
```

---

## 7. Risks & Mitigations

{Max 5 entries. Only concept-specific risks — no generic items like "regression possible". Anything that always applies belongs in system knowledge, not here.}

| Risk | Impact | Mitigation |
|------|--------|------------|
| {what could go wrong} | {consequence} | {how we handle it} |

---

## 8. Fallback Scenarios

{What if the implementation fails or testing reveals problems? Define rollback paths.}

| Scenario | Action |
|----------|--------|
| {failure mode A} | {rollback/alternative} |
| {failure mode B} | {rollback/alternative} |

---

## 9. Implementation Order

{Concrete step-by-step. Each step = one commit. Commit messages follow Conventional Commits.}

| Step | What | Commit Message |
|------|------|----------------|
| 1 | {change} | `{type}({scope}): {description}` |
| 2 | {change} | `{type}({scope}): {description}` |
| n | Smoke Tests | — |
| n+1 | Tag `v{x.y.z}` | {repos to tag} |

---

## 10. Testing Checklist

### Manual Testing (Spark)

{Use `--rm -it` for interactive testing, `-d` without `--rm` for production scripts (agent post-mortem).}

| # | Test | Expected Result | Actual | Status |
|---|------|-----------------|--------|--------|
| 1 | {what to test} | {expected} | | ⬜ |
| 2 | {what to test} | {expected} | | ⬜ |

### Verification Commands

```bash
# {describe what this checks}
{command}
```

---

## 11. Handoff Information

**General orientation:** See `workspace/Master.md` (Repos, Git Workflow, Golden Paths)

### Key Files for This Concept

{List the specific files relevant to THIS concept — not everything, just what matters.}

**Topic A:**
- `{path}` — {why relevant}

**Topic B:**
- `{path}` — {why relevant}

**Context:**
- This Concept: `D:\ai\workspace/{concept filename}.md`