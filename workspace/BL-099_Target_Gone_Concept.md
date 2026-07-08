# BL-099 — Edit-on-Absent Create Semantics (delete-intent bypass) — Development Concept v0.3

**Status:** APPROVED — Triangle closed 2026-07-08 in two rounds: v0.2 (decision C) + v0.3 delta (Phase-1 verification refuted two sub-decisions; scope-corrected per unanimous ruling A). v0.3 is an honest scope correction, not a cosmetic relaxation.
**Type:** BUG | **Module:** EC+M2 | **Component:** S1 | **Size:** S

**Justification Gate: PASS** — fixes a demonstrated governance-semantic bug (Phase A, file:line-evidenced); eliminates the edit→create intent bypass.

---

## 1. Premises

AI-for-AI, token-efficient. Cold-start contract. §3 IST is frozen (Phase A audit + AP-1 Phase-1 verification, Claude Code, 2026-07-08, read-only) — do not redo broad IST. Code wins over this doc only on direct contradiction — then STOP and report.

## 2. Context

A governed edit whose target is deleted during the approval window silently recreates the file with stale content. Governance shows the operator an *edit* with a diff; execution performs a *create*. No create-consent is surfaced. The protection target of this BL is exactly: **no silent recreate of stale content after delete** — NOT "every target_gone case ends terminally without worker retry" (that was over-closed design aesthetics, refuted by IST and retracted in v0.3).

## 3. IST (frozen — Phase A + Phase-1 verification)

| # | Fact | Ref |
|---|------|-----|
| 1 | Pre-hash guard runs only inside `if abs_target.exists():`, **no else** — absent target skips guard | `EC/file_service/write_executor.py:155-170` (P1 in `_execute_core` :123-258) |
| 2 | Fall-through mutate: `action=="edit"` → `write_file` → unconditional create | `write_executor.py:213-216` → `file_ops.py:465-471` |
| 3 | `target_pre_hash` optional; MCP adapter sends it only when target exists; write-new + entire auto path stage `None` | `dtos/ui/sessions.py:155`; `write_executor.py:110-121`; `operation_router.py:780` |
| 4 | Existing integrity failure path (hash mismatch) with full logging/audit/pending-state handling | `write_executor.py:159-170` |
| 5 | Executor has an internal `reason_code` channel: {path_validation, file_not_found, is_directory, operation_failed} | `write_executor.py` (Phase A Q4) |
| 6 | `failure_class="integrity"` → `write_integrity_error` → `terminal_scope="call"` → bounded worker retry n=3 | `tool_decode.py:95`; `loop_control.py:214`; worker_policy; `test_loop_control.py:263` |
| 7 | `reason_code` is router-only, stripped before the worker decodes the failure — it cannot carry retry semantics | `worker_loop.py:641` |
| 8 | Pending-failure projection carries `failure_class` + free-text `reason` + `details` only; `reason_code` is NOT projected; `FailureClass` is a strict 2-member Literal | `confirmation_hub.py:239-245,264`; `operation_result.py:94-97`; `sessions.py:160` |
| 9 | **Retry cannot recreate:** retry re-enters request materialization via `edit_file`, whose existence check fails `file_not_found` when the target remains absent — no write occurs | `operation_router.py:755-760`; `file_ops.py:871` |
| 10 | Hub pending-exec is single-shot (no hub-level retry) | `confirmation_hub.py:389-390` |
| 11 | Tests: `test_write_executor.py:117-140` (append, pre_hash+absent → success) FLIPS; `:274-295` (no pre_hash+absent → success) STAYS; projection surface tests in `tests/test_dtos_ui_sessions_pending_responses.py`, `tests/test_mcp_governance.py` | Phase A Q5 + Phase-1 §5.3 |
| 12 | Reachability is architectural, not configurational: `write_auto_approve` is per-client governance data — the worker-poll path to a pending failure exists and must be designed as reachable | operator ruling 2026-07-08 |

## 4. Decision (CLOSED — Triangle 2026-07-08, both rounds unanimous)

**Option C — pre-hash-differentiated fail — with v0.3 surface/retry correction.**

**Design rule (op-agnostic, normative for the write family; BL-084 anchor):**
> Any write-family execution carrying `target_pre_hash` MUST fail if the target is absent at execution time. `pre_hash` present ⇒ caller asserted prior state; absence is state drift, not a create opportunity. `pre_hash` absent ⇒ create allowed (upsert preserved).

**Sub-decisions (all closed):**
- **Scope:** ALL pre-hash carriers (edit, append, write-with-prehash).
- **Taxonomy:** `failure_class="integrity"` (reuse) + executor-internal `reason_code="target_gone"` (extends the existing internal channel, IST #5; asserted in executor tests — not decorative).
- **Retry semantics (corrected):** target_gone stays in `integrity` and therefore follows the existing bounded integrity retry (n=3, terminal_scope="call"). Accepted because retries cannot recreate the file and terminate through `file_not_found` after re-materialization (IST #9). The bounded retry is acceptable because it cannot mutate state — it is bounded, harmless, and disproportionate to eliminate here, not "semantically correct". If the worker later re-reads and deliberately creates with `pre_hash=None`, that is fresh intent and no longer the original bypass.
- **Surface distinction (corrected):** the BL-099 contract is a constant reason prefix — `TARGET_GONE_REASON_PREFIX = "target_gone:"` — at the start of the projected `reason`. Exact, tested, never localized or reworded (technical marker, not prose). First-class projected reason_code / enum distinction is deferred (§9).
- **Approval-time warning:** deferred (§9).

## 5. Design

Single behavioral touch point: else-branch to `if abs_target.exists():` in `_execute_core` P1 (`write_executor.py:155-170`). When `target_pre_hash` present and target absent → return typed failure via the SAME path as hash-mismatch (IST #4), BEFORE any mutate: `failure_class="integrity"`, `reason_code="target_gone"`, `reason` = `TARGET_GONE_REASON_PREFIX + " target existed at approval/materialization time, absent at execution"`. New module constant for the prefix. ~10-15 LOC. NO router/DTO/worker changes (IST #8: prefix travels through the existing free-text `reason` projection unchanged).

## 6. Acceptance

1. **No stale content is written — in initial execution AND in any retry path** (target stays absent throughout).
2. Executor returns `failure_class="integrity"`, `reason_code="target_gone"`, `reason` starting EXACTLY with `TARGET_GONE_REASON_PREFIX` — asserted at executor level.
3. Projected `reason` on the governed write-failure surface (pending/MCP) starts exactly with the prefix — asserted at projection level.
4. Bounded retry accepted only as proven harmless: test (or documented inspection per old §6.4b form) shows retry-after-target_gone re-materializes → `file_not_found`, no write, target still absent.
5. Pending record ends terminal-failed (single-shot hub, IST #10) — no hanging/generic pending state.
6. `pre_hash=None` paths (auto, write-new) bit-identical in behavior.
7. Test flip `test_write_executor.py:117` → target_gone; new tests per carrier; `:274` stays green unchanged.
8. Full suite green on Golden Path §3 command (admin PowerShell) — commit gate. Baseline 2791 + new tests.

## 7. Affected Files & Fences

| File | Change |
|------|--------|
| `Gepetto/EC/file_service/write_executor.py` | else-branch + prefix constant + reason_code (~10-15 LOC) |
| `Gepetto/EC/file_service/tests/test_write_executor.py` | 1 flip + carrier tests + prefix assertions |
| projection tests (`test_dtos_ui_sessions_pending_responses.py` / `test_mcp_governance.py`) | prefix-survival assertion |

**Fences:** NO `operation_router.py` changes (BL-097 candidate; v0.3 removed even the mapping option — prefix needs none). NO `FailureClass` extension, NO worker taxonomy/`_REASON_MAP`/policy changes, NO DTO changes. Any structural urge → report, don't act.

## 8. Work Packages

| AP | Content | Commit |
|----|---------|--------|
| AP-0 | Branch `feature/bl-099-target-gone` | done |
| AP-1 | Verify retry path cannot mutate state after target_gone (pin per §6.4); implement guard + prefix + reason_code; tests: direct executor, pending/governance projection, retry-after-target_gone no-write. Full suite green. | `fix(file_service): edit-on-absent with pre-hash fails target_gone instead of recreate` |
| AP-2 | Findings disposition (no findings / andocked / new BL) + docs: master.md §Current Status, BacklogMaster remove BL-099 card + cluster row per backlog rule, add BL-084 coherence anchor line. Merge `--no-ff`, tag. | `docs(master): BL-099 close` |

## 9. Deferred (concept-record only — deliberately NO BacklogMaster entries; operator ruling 2026-07-08: no parked watch-items without demonstrated pain; genesis is findable here in Finished/)

- **First-class write drift taxonomy:** machine-projected reason_code / target_gone FailureClass or equivalent terminal mapping through OperationResult, DTO projection, worker retry taxonomy, `_REASON_MAP`, and policy. Trigger: retry spam becomes operationally relevant, additional integrity subreasons need machine distinction, or UI/API consumers need enum-level handling instead of reason-prefix distinction.
- **Approval-time live revalidation / UX warning:** non-authoritative; execution guard remains the sole safety boundary. TOCTOU persists regardless. Must never be sold as a safety mechanism.
- **BL-084 coherence (normative anchor, no work here):** §4 design rule is the family principle BL-084's move-overwrite policy MUST adopt (existence-precondition axis). AP-2 adds the anchor line to the BL-084 card.

## 10. Handoff (cold-start contract)

- **Decided (don't reopen):** C; all pre-hash carriers; integrity + internal target_gone; bounded retry accepted (harmless, cannot recreate); prefix contract `target_gone:`; B + approval warning deferred without backlog entries.
- **Frozen:** §3 IST (12 rows, incl. Phase-1 verification).
- **Open:** none — Phase 2 GO issued.
- **Next:** AP-1 Phase 2 (self-contained WO) → review → Mirko commit → AP-2.
- **Baseline:** 2791 (2788+3), branch `feature/bl-099-target-gone` off master @ v1.97.0 + concept commits.
- **References:** Phase A report + AP-1 Phase-1 verification (chat, 2026-07-08); `Coding_Invariants.md` #8.
