# BL-083 — Reject/Denial Reason Completeness — Concept v0.8 (CLOSED)

**Type:** `FEAT` | **Module:** `EC+M2` | **Component:** `S1` | **Scope:** `CROSS` | **Size:** `M`
**Date:** 2026-07-01 | **Triangle:** ChatGPT + Gemini + Architect — APPROVED (2 Triangle rounds + AP-0/AP-0b IST)
**Ref:** `workspace/BacklogMaster.md` BL-083 card. Supersedes v0.1–v0.7. Closed 2026-07-01, merged to `master`.

## 0. Scope

- Fill missing `reason`/`failure_class` at source; project via existing BL-069 `WireResult` contract.
- **Out of scope (handoff, not oversight):** `unknown_client`, `unoccupied_slot`, `no_workspace_assigned` → BL-062 (Gate-0a identity, `access_service.py:575–613`, `approval_mode="none"`).

## 1. IST Facts (verified against `master`, AP-0 2026-07-01 + AP-0b 2026-07-01)

| # | Location | Fact |
|---|---|---|
| 1 | `M2/flow/operation_router.py`, `route_poll` dispatcher | Single entry point, dispatches by `request_id` prefix: `session:` → `_route_poll_session` (read-session domain), raw UUID → `_route_poll_hub` (write-confirmation / `ConfirmationHub` domain). Both converge on the same `wire_renderers._issue_for`. |
| 2 | `_route_poll_session` (session domain), `SQLiteSessionRequestStore` | Store only ever produces `pending`/`approved`/`denied`. The `rejected` (L995) and `expired` (L999) branches in `_route_poll_session` are **unreachable — dead code**. `denied` is the only real groundless branch (L991–994, no `reason`/`failure_class`). Stale docstring at L926–928 claims 5 states. |
| 3 | `_route_poll_hub` (Hub domain), `migrations/002_pending_writes.sql:23–25` + `operation_result.py:87–124` | Real vocabulary: 6 statuses (`pending`/`approved`/`rejected`/`expired`/`executed`/`failed`), 4 terminal. `rejected` **always** carries `reason` (guaranteed fallback `"operator_rejected"`, `confirmation_hub.py:448`). `failed` **always** carries `reason`+`failure_class` (`confirmation_hub.py:414–421`). `expired` carries no reason — timeout terminus, not a reject/denial, consistent with the concept's existing `expired` treatment (§2). |
| 4 | `wire_renderers._issue_for` L65–88 | Two gates, not one: L66–67 `outcome not in {"error","denied"} → return None` (short-circuits `rejected`/`expired` regardless of `reason`); L69–70 `outcome=="denied" and failure_class is None → return None`. Confirmed identical behavior across both poll domains. Reasons for gated-out outcomes still reach the wire via `_meta_for` fallback (`meta["reason"]`) — not structured, but not lost. |
| 5 | `operation_result.py:102–105` | Hub's `failure_class` on `failed` is a separate 2-value domain/integrity literal, distinct from `EC/contracts/tool_failure_contract.FailureClass`. **Architect decision: intentionally kept separate, not reconciled** — see §7. |
| 6 | `M2/flow/wire_result.py:81`, `wire_renderers.py:59`, `surface_projection.py:78–79,97–98` | Signals axis exists as DTO field, rendered by both MCP and HTTP projection paths, currently zero producers. Safe for AP-4 to become first producer. |
| 7 | `EC/workerbee/loop_control.py:158–166` + `MK/policies/worker_policy.yaml` | Every non-task `FailureClass` member requires a governed budget entry in `worker_policy.yaml` (completeness guard, `test_real_worker_policy_is_complete_and_valid`); a parallel closed-set pin test (`test_failure_class_closed_set`) requires the literal enum values too. Discovered during AP-2 execution. **Same blast-radius class as BL-082's tool-catalog-vs-worker-policy-whitelist lesson: a new enum/catalog entry alone does not reach governance — a second grant surface is required in the same commit.** |

**All AP-0/AP-0b open items resolved.** No unverified scope boundary remains. AP-2 scope expanded same-commit per fact #7 (see §4).

## 2. Decisions

**HTTP status:** Option (a) only — body-only fix, 403 stays for all `denied`. Debt-note, not built unless a raw-HTTP consumer demonstrates need.

**Reason-token naming (AP-1 deliverable):** bare snake_case, consistent with existing style — not dot-namespaced (that's Block B/`issue.code` only).

**Reason/failure_class policy per branch:**

| Item | `reason` | `failure_class` | `FailureClass` member |
|---|---|---|---|
| session-poll `denied` | yes | yes | existing denial class |
| session-poll `rejected`/`expired` | — | — | **dead code, remove (AP-1)** |
| Hub-poll `rejected`/`failed`/`expired` | already correct | already correct (Hub's own taxonomy) | no change needed |
| `not_a_file` | yes | yes | new `NOT_A_FILE` |
| `path_not_found` | yes | yes | new `PATH_NOT_FOUND` |
| `session_request_recently_denied` | yes | yes | new `SESSION_RECENTLY_DENIED` |
| `no_active_session_pending_approval` | yes | no → Signals axis instead | — |

**Issue-code taxonomy (additive, Block B):**

| Field | Role |
|---|---|
| `issue.code` | precise reason, dot-namespaced (`file.not_found`, `path.not_directory`, `path.not_file`, `session.pending_approval`, `session.recently_denied`, `approval.rejected`, `approval.expired`, `system.operation_failed`) |
| `issue.class` | coarse category for control flow |
| `failure_class` | unchanged, legacy/compat |

**Totality rule (AP-4), scope clarified:** every `FailureClass` value in `EC/contracts/tool_failure_contract.py`'s domain gets an explicit `issue.code`/`issue.class` mapping or a documented fallback. **Excludes** Hub's separate domain/integrity literal (§1 fact #5, §7 debt-note) — two independently-correct taxonomies, not unified here.

**Worker `decode_tool_failure` (AP-5) — structural field separation:**
```
result = {
  classification: <fallback chain below>,   # display/LLM-facing field
  failure_class:  <raw, unchanged>,          # budget-keying field
}
```
Fallback chain (`.classification` only): `issue.code if present else failure_class else reason else UNKNOWN`. `loop_control.py`/BL-075 budgets key strictly on `.failure_class`, never on `.classification`/`issue.code`.

`no_active_session_pending_approval` → Signals axis: `{code: "session.pending_approval", message, continuation: <instructive string, not bool — DTO precedent, AP-4 correction>}`.

**AP-4 wire-shape addendum (for AP-5):** `WireResult` gained a raw-carrier `failure_class` field (default `None`, not in structured `to_wire()`) to preserve exact wire compatibility once `issue.class` became a coarse taxonomy value — `issue.category`/`issue.class` are no longer failure_class-equivalent. AP-5 must re-verify live which field `decode_tool_failure` actually receives; don't assume the pre-AP-4 shape.

## 3. Affected Files

No files added since v0.4 — AP-0b confirmed zero reason-production work needed in the Hub domain.

| File | AP |
|---|---|
| `M2/flow/operation_router.py` | AP-1 (session-domain `denied` fix + `rejected`/`expired` dead-code removal + docstring fix) |
| `EC/contracts/tool_failure_contract.py` | AP-2 |
| `MK/policies/worker_policy.yaml` (budget entries, §1 fact #7) | AP-2 |
| `test_failure_class_closed_set` (pin-list, wherever it lives — Executor to locate) | AP-2 |
| `M2/flow/wire_renderers.py` | AP-4 |
| taxonomy leaf, location TBD (Executor proposes, pattern: `bounds.py`/`governance_diagnostics.py`) | AP-4 |
| `EC/workerbee/` `decode_tool_failure` (site TBD, see `test_tool_decode.py`) | AP-5 |
| Tests: `test_operation_router_read.py`, `test_tool_failure_contract.py`, `test_wire_renderers.py`, `test_wire_result.py`, `test_tool_decode.py`, `test_result_envelope.py`, `test_loop_control.py` | AP-3/AP-5 |

## 4. Implementation Order

| AP | Content |
|---|---|
| ~~AP-0~~ | Done. Branch open, 3 live-verify items resolved. |
| ~~AP-0b~~ | Done. ConfirmationHub domain confirmed clean, no shared disease. |
| ~~AP-1~~ | Done. Session-poll: filled `reason`/`failure_class` on `denied` (`OPERATOR_REJECTED`). Removed dead `rejected`/`expired` branches (L995–999). Fixed stale docstring. |
| ~~AP-2~~ | Done. New `FailureClass` members: `NOT_A_FILE`, `PATH_NOT_FOUND`, `SESSION_RECENTLY_DENIED` + map entries. `worker_policy.yaml` budget entries (§1 fact #7) + `test_failure_class_closed_set` updated. |
| ~~AP-3~~ | Done. Dedicated test coverage for AP-1/AP-2, incl. end-to-end structured-Issue verification. |
| ~~AP-4~~ | Done (Part A + B + C, 2 Triangle-reviewed rulings rounds). Gate widened for Hub `rejected`. Full dot-namespaced `issue.code`/`issue.class` taxonomy (27 `FailureClass` members + fallback), totality rule satisfied. Signals axis live (`no_active_session_pending_approval`, string `continuation`, not bool — concept corrected). Open Topic 2 resolved (§8). |
| ~~AP-5~~ | Done. Worker `decode_tool_failure` returns `{classification, failure_class}`; `loop_control.py`/BL-075 budgets verified reading only `.failure_class`. |
| ~~AP-6 (emerged)~~ | Done. MCP `_handle_session_required` reachability check for AP-4 Part C's Signal — confirmed standard path, test added, no production change needed. |
| AP-last | Open Topics resolved (§8). Docs → `workspace/Finished/`. Full Golden-Path suite green. `--no-ff` merge. |

## 5. Dependencies

- BL-069: closed, satisfied.
- BL-062: none for in-scope items.

## 6. Acceptance Criteria

(a) Session-poll `denied` branch: non-empty `reason`+`failure_class`. `rejected`/`expired` branches removed (dead code), docstring corrected.
(b) `not_a_file`, `path_not_found`, `session_request_recently_denied` → new `FailureClass` + map entries, each governed by a `worker_policy.yaml` budget entry (§1 fact #7) — no ungoverned `FailureClass` members. `no_active_session_pending_approval` → Signals axis.
(c) `issue.code`/`issue.class` additive; `failure_class`/`reason` unchanged on the wire.
(d) `decode_tool_failure` returns `{classification, failure_class}`; `loop_control.py`/BL-075 budgets verified unmodified.
(e) `_issue_for`'s gate fixed to surface `reason`-bearing outcomes as structured issues, including Hub's `rejected`/`failed` (test coverage, no new Hub production code).
(f) Totality: every `tool_failure_contract.py`-domain `FailureClass` value mapped or documented fallback; Hub's separate taxonomy explicitly excluded (§7); test asserts this.
(g) Tests cover: session `denied` branch (previously uncovered), 3 new mapped reasons, Signals-axis path, Hub `rejected`/`failed` structured-issue rendering post-gate-fix.
(h) HTTP status unchanged (§2 Option (a)); debt-note recorded, not built.
(i) BL-069 parity/manifest test stays green.

**All satisfied.**

## 7. Not in Scope

- BL-069 transport/renderer/parity mechanism (content changes via §2 taxonomy are in scope).
- BL-082 (command completeness).
- BL-062 identity reasons (`unknown_client`/`unoccupied_slot`/`no_workspace_assigned`).
- HTTP status-code redesign (§2 Option (b)) — debt-note only.
- **Unifying ConfirmationHub's domain/integrity `failure_class` literal (`operation_result.py:102–105`) with `EC/contracts/tool_failure_contract.FailureClass`** — two independently-correct taxonomies, deliberately not reconciled. Debt-note: revisit only if a consumer needs cross-domain failure-class comparison.
- Any removal/breaking change to existing `failure_class`/`reason`/`loop_control.py` semantics.

## 8. Open Topics — Resolved at Close

| # | Topic | Resolution |
|---|---|---|
| 1 | HTTP status differentiation (§2 Option (b)) | **Closed at default.** No raw-HTTP consumer need surfaced across AP-1–AP-6. Stays debt-note per §7. |
| 2 | ConfirmationHub `failure_class` vs. `EC/contracts/tool_failure_contract.FailureClass` | **Closed (AP-4 Part D).** Disjoint value sets, independently-correct domains, kept separate per default. Hub's `domain`/`integrity` leak values (via `_route_poll_hub` `failed`) get explicit `issue.code` entries (`file.write_failed`/`file.write_integrity`, reusing EC's own codes) — pragmatic leak-handling, not taxonomy unification. |

## 9. Triangle Sign-off

**Round 1:** ChatGPT + Gemini approved core design (HTTP Option (a), dot-namespace, Signals axis, new `FailureClass` members, Size `M`).

**Round 2 (v0.3→v0.4):** ChatGPT — AP sequencing fix, reason-token naming, `SESSION_RECENTLY_DENIED` rename, totality rule. Gemini — `decode_tool_failure`/`loop_control.py` field-collapse risk, `_issue_for` None-guard scope risk. Both incorporated.

**AP-0/AP-0b (IST, no Triangle needed per pre-agreed condition):** session-poll `rejected`/`expired` confirmed dead code (Mirko flagged premature "unverified, out of scope" closure on ConfirmationHub — corrected via AP-0b). ConfirmationHub confirmed clean, no shared disease, zero new production-code blast radius. One Architect-level scope decision made (Hub taxonomy stays separate, §7 debt-note) — no external disagreement to resolve, condition for re-Triangle ("same disease found") did not fire.

**AP-4 rulings (2 rounds, Architect-decided, no Triangle needed):** `operator_rejected`→`approval.rejected` family; write-family explicit codes for `edit_invalid`/`edit_validation_failed`; Hub-leak explicit codes; Signals `continuation` stays `str` (concept corrected against live DTO precedent, not widened to bool).

**Status: CLOSED.** All APs complete (0, 0b, 1–6), both Open Topics resolved (§8), full Golden-Path suite green throughout (final: 2505 passed, 3 skipped on branch — 2508 confirmed by Mirko's elevated run). Merged to `master` via `--no-ff`.

**Delivery summary:** session-poll `denied` now carries reason+failure_class, dead `rejected`/`expired` branches removed (AP-1); 3 new `FailureClass` members + governed `worker_policy.yaml` budgets (AP-2, uncovered the catalog-vs-whitelist blast-radius pattern a second time); dedicated test coverage incl. end-to-end structured-Issue verification (AP-3); `_issue_for` gate widened for Hub `rejected`, full dot-namespaced `issue.code`/`issue.class` taxonomy with totality rule, Signals axis live with its first producer (AP-4, two Triangle-reviewed rulings rounds); worker `decode_tool_failure` additive `{classification, failure_class}` split, `loop_control.py`/BL-075 budgets verified untouched (AP-5); MCP Signal-reachability confirmed end-to-end (AP-6).
