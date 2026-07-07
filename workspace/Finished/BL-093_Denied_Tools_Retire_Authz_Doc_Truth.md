# BL-093 — Retire `denied_tools` + Authz Doc-Truth

**Status:** APPROVED — Triangle 2026-07-07 (ChatGPT + Gemini, unanimous) + operator sign-off (Mirko, 2026-07-07)
**Branch:** `feature/bl-093-denied-tools`
**Baseline:** master @ v1.93.0, 2762 tests green

## Premises

AI-for-AI, token-efficient. Cold-start contract: implementable from this doc alone. Scope renegotiable.

## Context

Two instances of one disease — "documented control without effect":

1. `denied_tools`: authored in worker policy, transported MK→M²→S5 end-to-end, never enforced (S5 exposure builds from `allowed_tools` only).
2. `ollama_authorized`: flag deliberately retired in BL-062 Migration 006 ("0 enforcement reads; retired"); five doc sites still describe four authz flags incl. ollama.

## IST (frozen 2026-07-07, post-BL-096; line numbers are orientation only — relocate by content)

- `MK/policies/worker_policy.yaml`: `tool_permissions` has ONE stanza (`internal_2`), `denied_tools: []` (L120).
- Transport chain: `M2/policy/worker_policy.py` `WorkerPermissions` field (L36) + `evaluate_permissions` default-`[]` (L55) → `M2/policy/governance_bundle.py` serialization (L80) → `EC/workerbee/http_adapter.py` `PermissionsModel` (L119) + domain mapping (L178) → `EC/workerbee/result_envelope.py` `Permissions` (L312).
- `EC/workerbee/worker_loop.py`: ZERO `denied_tools` references. Exposure at L944 (`allowed = bundle.permissions.allowed_tools` → `format_openai_tools`). Dispatch checks catalog membership only (`UNKNOWN_TOOL`); no S5 allowlist check at call time — S1 governance is the second gate.
- Test footprint (~9 files): `EC/workerbee/tests/` (`test_http_adapter`, `test_preflight`, `test_result_envelope` incl. assert L389, `test_run_request_endpoint`, `test_worker_loop` ×4 fixtures, `integration/test_e2e`), `M2/tests/` (`test_execution_router`, `test_governance_bundle` incl. asserts L133/138/143/201).
- `EC/workerbee/FACT_SHEET.md` L42: bundle example carries `denied_tools`.
- ollama stale sites: `MK/governance/cli.py` module docstring L44f (names `ollama`), comment above `_AUTHZ_SHORT` L87 ("the four authz flags"), argparse `set-authz` description L622f ("the four authz flags"). `MK/governance/FACT_SHEET.md` L77 (lists `ollama_authorized` as clients column) + L125 (`set_authz_flag` accepts it). Live code already correct: `_AUTHZ_SHORT` = 3 keys, `tooling.py` `_AUTHZ_FLAGS` = 3, argparse `choices`/`help` = 3.

## Design

- **Retire `denied_tools`:** remove the axis everywhere it is authored, transported, or asserted. Exposure is allowlist-only; state this in the workerbee FACT_SHEET. **Internal wire-contract change** at the M²→S5 boundary (`PermissionsModel` loses a field) — both sides in the same commit; single repo, no external producer.
- **Authz doc-truth:** align the five stale sites to three flags. Approved argparse description: `"Set one authz flag. Short names are mapped to DB column names internally."` — count-free by design, cannot go stale again.

## Decisions (closed — do not reopen)

- **D1** Retire, not enforce (Triangle unanimous). Operator rationale: read/write auto-approve deactivation is the immediate kill mechanism; impact is controlled via which tools are granted at all; future tools get their own governance rules.
- **D2** ollama: doc-fix, no restore. Migration 006 already decided and executed the retirement.
- **D3** argparse description text approved as above (user-visible string change signed off by operator).
- **D4** Lifecycle classification (Governance_Process R1.4): `denied_tools` = *Stub-never-implemented*, drop trigger fired (Triangle decision). ollama doc debris = *Orphaned-after-retirement*, predecessor retirement (Migration 006) closed.
- **D5** `worker_loop.py` is not touched (refactor candidate under BL-097; retire removes an axis that never reached the file).

## Affected Files

- AP-1: `MK/policies/worker_policy.yaml`, `M2/policy/worker_policy.py`, `M2/policy/governance_bundle.py`, `EC/workerbee/http_adapter.py`, `EC/workerbee/result_envelope.py`, `EC/workerbee/FACT_SHEET.md`, 9 test files (see IST).
- AP-2: `MK/governance/cli.py`, `MK/governance/FACT_SHEET.md`.

## Work Packages

| AP | Content | Commit |
|----|---------|--------|
| AP-0 | Branch `feature/bl-093-denied-tools` (operator) | — |
| AP-1 | Retire `denied_tools`: code + tests + FACT_SHEET | `refactor(governance): retire denied_tools axis, exposure is allowlist-only` |
| AP-2 | Authz doc-truth (three flags) | `docs(mk): align authz docs to three flags` |
| AP-3 | Findings collector + docs (master.md §6, BacklogMaster) + `--no-ff` merge + tag | `docs(workspace): BL-093 close` |

## Testing

Full Golden-Path suite green per AP (commit gate). Expected count unchanged: **2762** (fixture/assert edits only, no test functions removed — any deviation must be reported and justified). AP-1 extra acceptance: repo-wide grep `denied_tools` under `Gepetto/` → 0 matches.

## Deferred

**Deny-axis reintroduction rule:** a deny axis is reintroduced only on concrete need of one of these classes — (a) shared tool-template with per-client subtraction, (b) global kill-switch across N workers, (c) session-scoped governance overrides. Design then follows the actual need class (a per-client YAML field is not automatically the answer). Introduction must ship enforcement (exposure subtract + dispatch guard), semantics definition, tests, and an active consumer in the same commit (σ-pivot).

## Handoff

Decided: D1–D5. Frozen: IST above. Open: none. Next after merge: BL-095. Baseline: 2762.
