# BL-099 — Edit-on-Absent Create Semantics (delete-intent bypass) — Development Concept v0.2

**Status:** APPROVED — Triangle closed 2026-07-08 (ChatGPT: approvable with text fixes → applied in v0.2; Gemini: full go + DTO-enum radar → added to AP-1)
**Type:** BUG | **Module:** EC+M2 | **Component:** S1 | **Size:** S (down from M — Phase A confirmed single behavioral touch point)

**Justification Gate: PASS** — fixes a demonstrated governance-semantic bug (Phase A, file:line-evidenced); eliminates the edit→create intent bypass; resolves a deterministic-contract mismatch (Coding_Invariants #8: structured, enumerable errors).

---

## 1. Premises

AI-for-AI, token-efficient. Cold-start contract: a zero-memory session implements from this doc alone. §3 IST is frozen (Phase A audit, Claude Code, 2026-07-08, read-only, master @ v1.97.0) — **do not redo broad/conceptual IST.** AP-local verification remains REQUIRED before coding: the edited function, the retry-budget mapping, the projection path, and DTO-level reason_code validation (see §5). Code wins over this doc only on direct contradiction — then STOP and report before acting.

## 2. Context

A governed edit whose target is deleted during the approval window silently recreates the file with stale content. Governance shows the operator an *edit* with a diff; execution performs a *create*. No create-consent is surfaced. Governance-semantic bug (intent bypass), not a malfunction — the recreate path returns success today.

## 3. IST (frozen)

| # | Fact | Ref |
|---|------|-----|
| 1 | Pre-hash guard runs only inside `if abs_target.exists():`, **no else** — absent target skips guard | `EC/file_service/write_executor.py:155-170` (P1 in `_execute_core` :123-258) |
| 2 | Fall-through mutate: `action=="edit"` → `write_file` → `parent.mkdir` + `write_text`, unconditional create | `write_executor.py:213-216` → `file_ops.py:465-471` |
| 3 | `target_pre_hash` optional on wire; MCP adapter sends it for write/edit/delete **only when target exists**; write-new + entire auto path stage `None` | `dtos/ui/sessions.py:155`; `migrations/002_pending_writes.sql:22`; `write_executor.py:110-121`; `operation_router.py:780` |
| 4 | Pending edit recorded `action="edit"`, pre-hash from still-present original; preview shows diff | `operation_router.py:801-833` |
| 5 | Existing integrity failure path (present + hash mismatch) with full logging/audit/pending-state handling | `write_executor.py:159-170` |
| 6 | Executor failure_class ∈ {domain, integrity}; no `target_gone` anywhere; router adds `_FC_*` set | `write_executor.py`; `operation_router.py` |
| 7 | delete hard-checks existence (`file_not_found`); `edit_file` requires existence at request time — only exec-time edit/append tolerates absence | `write_executor.py:178-184`; `file_ops.py:871` |
| 8 | Blast radius: consumers = `confirmation_hub.py:390` (pending), `operation_router.py:524,783` (auto). No consumer relies on edit-recreate; legitimate create-new always `pre_hash=None` | Phase A Q7 |
| 9 | Tests pinning today: `test_write_executor.py:117-140` (append, pre_hash + absent → success; FLIPS); `:274-295` (edit, no pre_hash + absent → success; STAYS under C); `:300+` (mismatch → integrity; unaffected) | Phase A Q5 |
| 10 | move/rename does not exist in code (BL-084 = FEAT, IDEA) | Phase A Q6 |

## 4. Decision (CLOSED — Triangle 2026-07-08, unanimous: Claude + ChatGPT + Gemini)

**Option C — pre-hash-differentiated fail.**

**Design rule (op-agnostic, normative for the write family):**
> Any write-family execution carrying `target_pre_hash` MUST fail if the target is absent at execution time. `pre_hash` present ⇒ caller asserted prior state; absence is state drift, not a create opportunity. `pre_hash` absent ⇒ create allowed (upsert preserved for write-new and the auto path).

**Sub-decisions (all closed):**
- **Scope:** ALL pre-hash carriers (edit, append, write-with-prehash) — not edit-only.
- **Taxonomy:** reuse `failure_class="integrity"`, new `reason_code="target_gone"`. Diagnostic: "Target existed at approval/materialization time but was absent at execution time." **Retryable = false** — no worker-retry semantics may derive from it (acceptance form in §6.4b).
- **Approval-time warning:** deferred (see §9).

## 5. Design

**Single behavioral touch point in execution:** add the missing `else` to `if abs_target.exists():` in `_execute_core` P1 (`write_executor.py:155-170`). When `target_pre_hash` present and target absent → return typed integrity failure with `reason_code="target_gone"`, before any mutate. New branch returns via the SAME path as the existing hash-mismatch failure (IST #5) — inherits logging, audit, pending-state handling. No new error channel; a missing case in an existing one. Est. ~7-12 LOC + 1 constant. **Projection code may need a minimal mapping-only adjustment** (`operation_router.py` `_FC_*`/`_R_*`, ~3 LOC) if tests prove `reason_code` does not survive to the governed surface.

**AP-1 in-flight verification (BEFORE coding; STOP + report to Architect on any surprise):**
1. **Retry budget:** confirm the retry machinery treats `failure_class="integrity"` as terminal — check `loop_control.py` (worker loop) AND which retry semantics (if any) apply to the confirmation-hub execution path (`confirmation_hub.py:390`). Note: per IST #3, `pre_hash` present occurs only on the pending/governed path — verify whether the worker retry loop can reach `target_gone` at all.
2. **DTO enum (Gemini radar):** check whether `reason_code` is validated against a strict enum/whitelist at DTO level (`dtos/ui/sessions.py` or adjacent). If yes, `target_gone` must be whitelisted — otherwise serialization throws a generic 500 before the operator ever sees the typed error.
3. **Projection path:** locate the actual response projection through M²/MCP/HTTP for pending-write failures (test file location is open, see §10).

## 6. Acceptance (governance-surface, not just executor)

1. Executor returns `failure_class="integrity"`, `reason_code="target_gone"`; **no stale content is written** (target stays absent).
2. `reason_code` survives response projection through the governed write surface (M²/MCP/HTTP) — operator-visible status is NOT a generic write failure. Includes DTO-level whitelist if a strict enum exists (§5.2).
3. Pending record ends terminal-failed with `reason_code` preserved — no hanging/generic pending state in the approval hub.
4. No retry loop, no per-cycle ERROR spam from the failure (single failure event).
   4b. **Retryable=false, concrete form:** if no explicit `retryable` field exists, acceptance is: no retry path treats `integrity`/`target_gone` as retryable; a test or documented code inspection pins the terminal mapping.
5. Legitimate create-new (`pre_hash=None`) behavior unchanged — auto path and write-new untouched.
6. Test flip: `test_write_executor.py:117` updated to expect `target_gone`; new tests per carrier (edit/append/write-with-prehash, pre_hash present + absent target); `:274` still green unchanged.
7. Full suite green on the Golden Path §3 command (`pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests Gepetto\MK Gepetto\tests --basetemp=C:\Temp\pytest-gepetto`, admin PowerShell) — commit gate per AP, not scoped runs. Baseline 2791 + new tests.

## 7. Affected Files & Fences

| File | Change |
|------|--------|
| `Gepetto/EC/file_service/write_executor.py` | else-branch + constant (~7-12 LOC) |
| `Gepetto/M2/flow/operation_router.py` | **mapping-only** `_FC_`/`_R_` entry, ONLY if projection test proves gap (~3 LOC) |
| `Gepetto/EC/file_service/tests/test_write_executor.py` | 1 flip + new carrier tests |
| DTO enum file (if strict validation exists, §5.2) | whitelist `target_gone` |
| projection/governance test file (locate in AP-1) | reason_code-preservation assertions |

**Fence:** NO `operation_router.py` refactor (file is a BL-097 candidate). Mapping-only changes permitted. Any structural urge → report, don't act.

## 8. Work Packages

| AP | Content | Commit |
|----|---------|--------|
| AP-0 | Branch `feature/bl-099-target-gone` | — |
| AP-1 | §5 verification block (STOP on surprise) → guard + typed error + all tests incl. projection assertions + DTO whitelist if needed. Full suite green. | `fix(file_service): edit-on-absent with pre-hash fails target_gone instead of recreate` |
| AP-2 | Findings disposition (see below) + docs: master.md §Current Status, BacklogMaster **remove BL-099 detail card + cluster row per backlog rule** (not "DONE"), add BL-084 coherence anchor line to BL-084 card. Merge `--no-ff`, tag. | `docs(master): BL-099 close` |

**Findings disposition (process-compatible, no standalone collector commit):** AP-2 records: no findings / andocked to existing BL / new BL created. A same-file same-disease find in AP-1 is handled inline; anything larger becomes a new BL. This replaces, not skips, the Findings-Collector step at S-size.

## 9. Deferred

- **Approval-time live revalidation / UX warning ("target already gone" at approval):** non-authoritative; execution guard remains the sole safety boundary. TOCTOU window persists regardless. Own BL if ever pulled — must never be sold as a safety mechanism.
- **BL-084 coherence (normative anchor, no work here):** the §4 design rule is the family principle BL-084's move-overwrite policy MUST adopt (existence-precondition axis). Pre-decides one of BL-084's four open concept questions; two-endpoint governance, atomicity, copy-vs-move remain BL-084 concept work. AP-2 adds this anchor as a line in the BL-084 detail card.

## 10. Handoff (cold-start contract)

- **Decided (don't reopen):** Option C; all pre-hash carriers; `integrity`+`target_gone`; retryable=false; approval warning deferred.
- **Frozen (don't re-scan broadly):** §3 IST table. AP-local verification per §5 remains mandatory.
- **Open:** retry-budget value for `integrity` incl. confirmation-hub path (§5.1); DTO enum existence (§5.2); projection test file location (§5.3).
- **Next:** AP-0 branch → AP-1 Work Order to Claude Code (two-phase: §5 verification → GO → implement).
- **Baseline:** 2791 (2788+3 env-skips), master @ v1.97.0.
- **References:** Phase A report (chat, 2026-07-08); `BacklogMaster.md` BL-099 + BL-084 cards; `Coding_Invariants.md` #8.
