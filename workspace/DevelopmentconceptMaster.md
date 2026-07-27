# {BL-ID} — {Title} — Concept

**Version:** v0.1 · **Date:** {YYYY-MM-DD}

> Template for BL development concepts. Concepts are Lifecycle Step-3 chat artifacts (NOT committed to repo until close). Fill the placeholders; delete guidance in `{braces}`. Keep sections in this order — the next chat relies on it.

## Premises (read first)
- **AI-for-AI.** This concept + handoff are written by AI for AI (implementer = Claude Code). Token-efficient, but **extremely precise**: no prose for human auditors, no hedging, every claim actionable or verifiable.
- **Delegation model.** The Desktop chat is PM / architect / reviewer; it does **not** implement APs itself (except trivial edits — ≤30 LOC / one function / a clear pattern, per master.md §Roles). Every implementation AP is delegated to **Claude Code** (Executor — faster and more precise at code) via a **Work Order** (§10). The chat authors the WO, reviews the returned diff, and gates the commit.
- **Artifact lifecycle.** The concept lives as an **editable chat `.md` artifact** and is **persisted to `workspace/` only after final Triangle approval + all open questions closed** (its §9 Handoff section persists with it). **Work Orders and any standalone (session-to-session) handoff are chat `.md` artifacts only — never written to the repo** (they exist to be copied). The persisted concept's §9 is the sole exception; a free-standing handoff document is not persisted.
- **Cold-start contract.** A fresh chat with **zero memory** of prior analysis/reviews implements this BL from this document alone: do **not** redo broad/conceptual IST or re-litigate §2/§4. **AP-local verification remains required** before edits when it directly guards implementation correctness (e.g. a migration's live capture, a target-function shape) — implement against live code, never against concept text. Frozen ground truth in §2; closed decisions in §4; resumption state in §9.
- **Operating constraints.** {May the system be down for the duration of this BL? If yes: no bridge/dual-source/graceful-cutover code — an AP may break an operational path and a later AP repair it. The applicable T1/T2/T3 gate from `master.md` §2 still must be green (coherent change, not half a bridge). If no: state the liveness constraint.}
- **Scope is renegotiable.** Deferred items (§8) are not hard exclusions — reopen any of them if new information surfaces that the original decision didn't have. (Avoid a rigid "not in scope" list; it gets read too strictly.)
- {**Dependency direction** — only if an inversion/ordering applies: what is decided *here* vs. consumed elsewhere, and the resulting build order.}

**Glossary:** S1 = file service (EC). M² = flow/governance router. MK = governance DB/policy. SoT = source of truth. Reviewers = ChatGPT + Gemini. {+ BL-specific terms}

---

## 1. Context
{One paragraph: what triggered this BL, the gap between IST and desired state, what it unblocks. If multi-part, list the sub-goals.}

**In scope:** {what this concept covers.} (No rigid "not in scope" block — see the renegotiable-scope premise; genuinely deferred items live in §8.)

---

## 2. IST — frozen ground truth (live-verified {YYYY-MM-DD}; do not re-scan)
{The live facts the implementation depends on, each with `file:line` or resolved-path evidence. This is the cold-start fact block: complete enough that the next chat never re-runs the IST. Include exact current-state data the implementation must preserve (schema, live rows, config sources, resolved paths). Read-only IST work orders that produced this are named, but their findings are reproduced here — the next chat cannot read those transcripts.}

- **2.1 {area}** — {behavior + `file:line`}
- **2.2 {area}** — {gap / defect + evidence}
- **2.3 {live-state data}** — {schema/rows/config the migration or logic must carry without loss}

---

## 3. Design
{Approach + key decisions with rationale (what was decided, why, alternative rejected). Any structural backbone/invariants that prevent drift. Contracts/pseudocode only where non-trivial. Behavior/contract level, not identifier-by-identifier.}

---

## 4. Decisions
{One row per decision + one-line rationale. During review: mark open items `(needs review)` for the reviewers. Once ratified, they carry rationale = closed. The next chat treats this table as "do not reopen absent new info". Explicitly flag the 2-3 decisions most likely to be reopened in error, with why they are deliberate.}

| Decision | Rationale |
|---|---|
| {decision} | {why; alternative rejected} |

---

## 5. Affected Files
{Grouped by package. Path + change + repo + est. lines. Include any watch-thresholds that fire during this BL (e.g. surface-split limits) so they are not deferred.}

| File | Repo | Change | ~Lines |
|------|------|--------|--------|
| `{path}` | {Gepetto/spark} | {what} | ~{n} |

---

## 6. Work Packages
Each AP is self-contained; a chat can stop after any completed AP. **AP-0** = feature branch. **Penultimate AP = Findings Collector** — triage the sloppiness / architectural issues found during implementation. **Fix here only if** (a) directly caused by this BL, or (b) in a file this BL already touched and smaller than one AP. Anything needing new design, a new cross-domain contract, or more than one AP → backlog (existing item or new BL, scope-estimated). (Matches the master.md closeout ceiling: small orphans yes, new disease no.) **Last AP** = docs + merge. APs must be small enough for 1-2 AI responses (avoid output truncation). An AP is complete only when implemented, committed, and its checks pass. Commit messages: single-line Conventional Commits `type(scope): desc`.

**Definition of done (per AP → BL):** **no dead code** — code a change replaces is deleted in the *same* commit, never deferred to the collector; **comments AI-optimized** per master.md §Comment Rule — keep only what the code can't show (a *why*, a non-obvious consequence, a cross-module flow, a warning) or fast orientation; cut restatement, provenance/history, risk-theater; a comment must earn its token + drift cost. The BL ends with neither dead code nor decorative comments in the code it touched. (Codebase-wide comment sweeps are a separate project — `Comment_Cleanup.md` — not per-BL work.)

| AP | Title | Content | Commit |
|----|-------|---------|--------|
| **AP-0** | Branch | `feature/{bl-id}` from `master` | — |
| **AP-1** | {title} | {what} | `{type}({scope}): {desc}` |
| ... | | | |
| **AP-{n-2}** | Live-Smoke | {manual/simulated verification} | — |
| **AP-{n-1}** | Findings collector | triage findings; small fixes here; large → backlog | `chore({scope}): {bl-id} findings cleanup` |
| **AP-{n}** | Docs + Merge | master.md + BacklogMaster, `--no-ff` merge, tag | `docs: {bl-id} complete` |

{For any AP with a non-trivial procedure (e.g. a DB migration), add a fenced detail block below the table — the exact ordered steps, capture/rehearse/verify, and the one load-bearing acceptance criterion.}

---

## 7. Testing
**T0 Focused:** {changed/new tests used in the inner loop.}
**T1 Impact (per-AP commit gate):** {changed surfaces → direct/transitive tests + semantic sentinels; explain the selection.}
**T2 Domain:** {semantic-owner suite and exact AP-block/domain-contract checkpoints.}
**T3 Full:** {Golden Path command + exact `master.md` §2 trigger(s); always merge/tag; unclassified impact falls back here.}
**Automated / simulated tests:** {new tests + the failure enums / paths they assert.}
**Manual verification:** {what to run and from which host — e.g. drive Spark ops from ProArt (the control host); optional direct Spark calls to inspect router responses when an edge needs confirming.}

---

## 8. Deferred (renegotiable, not hard exclusions)
{Items intentionally outside the current cut + the concrete trigger that would reopen each.}

---

## 9. Handoff (cold-start contract — the next chat resumes from here)
- **Status:** {approved by whom / open review items}. Blockers for the next AP: {none / list}.
- **What is decided (do not reopen):** §4. Flag the 2-3 decisions most likely to be reopened in error + why each is deliberate.
- **What is frozen ground truth (do not re-scan):** §2. Name the read-only IST work orders already run.
- **What is open:** {blocking vs. non-blocking; the easy-to-forget acceptance criteria}.
- **What comes next:** {next AP + the one careful AP, if any}.
- **Sequencing:** {AP build order; per-AP T1 gate; planned T2/T3 checkpoints; Mirko runs git / pytest / smoke}.
- **Baseline:** tests {count} ({after which BL}); branch `{branch}` → cut `feature/{bl-id}`.
- **Reference files:** this concept; `workspace/master.md` §{x}; `workspace/BacklogMaster.md` {card}; downstream cards {list}.

### Breakout sessions
If an AP is blocked by a side question that needs its own cycle (IST → Concept → Review → Execute): open a breakout — naming = parent + `x` suffix (e.g. `{bl-id}x`); separate chat + own concept doc; results flow back via handoff; uses the parent feature branch (no separate branch); closed only when its result is integrated back into the parent and confirmed by handoff.

---

## 10. Work Orders (chat → Claude Code)
One WO per implementation AP (AP-0 branch and pure git/doc steps: the chat does them directly, no WO). The WO is authored by the chat, run by Claude Code, its diff reviewed by the chat. **A WO lives only as a chat `.md` artifact (to be copied) — never written to the repo.**

- **Hard limit: ≤ 5 KiB** (Claude Code terminal cap). Over budget → split the AP, don't shrink precision.
- **Reference, don't restate.** Point to the concept by §-anchor (§2 IST, §3 design, the AP row) — never re-explain concept semantics in the WO.
- **Contents (only this):** goal (1-2 lines) · IST pointer (`file:line` / §-anchor) · 2-3 load-bearing gotchas · scope fences (what NOT to touch) · acceptance (T0/T1 plus triggered T2/T3 checks) · ready-to-run git block (Mirko commits; WO never commits).
- **Two WO kinds:** *read-only IST* (analysis/verification, no writes, findings back to chat) and *implementation* (edits + tests). Mark which.
- **Fences are mandatory** — name the files/dirs in scope; forbid the rest. Executor is IST-first: it verifies live code before editing, even when the WO points at a concept line.
