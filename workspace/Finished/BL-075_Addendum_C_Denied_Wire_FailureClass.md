# Concept: BL-075 Addendum C — Denied-Wire `failure_class` Typing

**Handle:** BL-075 Addendum C (no own backlog card; executed as BL-075 residual)
**Version:** v0.5 — AP-1 mini-IST integrated (denied set enumerated, render sites + consumer confirmed, projection functions pinned). Triangle closed (ChatGPT + Gemini converge); successor consolidation BL = BL-076.
**Type:** `REF`/debt-closure | **Scope:** `CROSS` (Triangle-Pflicht) | **Size:** M (smaller after AP-1: consumer half already built by BL-075)
**Branch:** `feature/bl-075c` (open) | **Author:** Claude | **Date:** 2026-06-22

---

## 1. Context

BL-075 typed the tool-result envelope on the **error** wire (S1→S5→LLM). The **denied** branch of the read wire was left untyped, deferred in AP-7, mis-routed onto BL-064. IST overturned that: the denied-read wire is the S1/`operation_router` axis with the **worker** as consumer — disjoint from `/execute`. C returns to BL-075 as residual debt.

**Goal:** make the denied read-wire self-describing by carrying a typed `failure_class`, so consumers read a token instead of parsing the `reason`-prefix string.

**Honest value framing:** not a live bug — the worker already decodes the prefix correctly today. Value = BL-075 debt-closure + complexity-elimination. **Not** a hard prerequisite for BL-026.

**Successor:** **BL-076 — Failure Taxonomy Consolidation** (registered in BacklogMaster) relocates the `FailureClass` taxonomy from `EC/workerbee` into a neutral home (see §5.4). C is independent of it and ships on its own; BL-076 later removes C's string-literal interim (§3).

---

## 2. IST

`[v]` verified earlier this session, `[v AP-1]` verified in the AP-1 mini-IST.

- `[v]` `RoutedReadResult` (`M2/flow/routed_results.py`) is frozen with `failure_class: Optional[str]`; `as_dict()` omits `None`. **Denied** branch sets `reason` only; **error** branch sets `failure_class` (mirror pattern exists).
- `[v]` `routed_results.py` uses module-private string constants (`_FC_*`, `_R_*`) and does **not** import `FailureClass` — the established M2/flow convention.
- `[v]` Base `reason→failure_class` map lives inline in `EC/workerbee/tool_decode.py` (`_REASON_MAP`), 8 path/workspace reasons → canonical `FailureClass` values (`workspace_boundary_violation`+`outside_client_root`→`WORKSPACE_BOUNDARY_VIOLATION`, `file_not_found`→`FILE_NOT_FOUND`, `invalid_path`→`INVALID_PATH`, `workspace_root_invalid`→`CLIENT_ROOT_UNVERIFIABLE`, `path_validation_error`→`PATH_VALIDATION_ERROR`, `is_directory`→`IS_DIRECTORY`, `not_a_directory`→`NOT_A_DIRECTORY`).
- `[v]` Identity/Gate-0a reasons (`unknown_client`, `unoccupied_slot`, `no_workspace_assigned`) are unmapped → fall to `FailureClass.UNKNOWN` today.
- `[v]` Governed override `worker_policy.yaml → reason_map` is **`{}` — empty**; pure future hook. Base == effective today.
- `[v]` `FailureClass` defined in `EC/workerbee/result_envelope.py`, 60+ usages; `file_service/dtos/ui/sessions.py → workerbee` is a present cross-domain edge (the BL-076 trigger).

**AP-1 findings (the denied surface, fully mapped):**

- `[v AP-1]` **Producer set = 7 `RoutedReadResult` denied constructions** in `operation_router.py` (of 20 `outcome="denied"` total; 12 are `RoutedWriteResult`, 1 `RoutedPollResult` → out of scope):
  - **132** `_R_UNKNOWN_ACTION` (`unknown_action`) — **not in map** → stays `None` (field omitted). Not every denied site gets a class.
  - **166** `decision.reason` (dynamic, from AccessService) — **the identity boundary**: carries the mapped resolver reasons *or* the identity reasons (unmapped → `None`). The terse boundary comment goes here.
  - **212 / 222** `_R_PATH_VALIDATION_ERROR`, **228** `_R_FILE_NOT_FOUND`, **234** `_R_NOT_A_DIRECTORY`, **240** `_R_IS_DIRECTORY` — all mapped → canonical class.
- `[v AP-1]` **Render sites — both 1-line additive forwards, both read-scoped:**
  - `http_common.routed_read_to_http` denied branch (→ 403): separate read renderer, read-scoped by construction. Docstring confirms the **anti-enumeration** rule (not-found family = 403, *not* 404) — C must not touch it.
  - `mcp_adapter._build_denied_response`: **shared** across read+write+poll, but the `is not None` guard keeps the forward read-scoped (only read results have `failure_class` set).
- `[v AP-1]` **Consumer already prefers the wire value.** `tool_decode.decode_tool_failure(status_code, body, …)` reads `body.get("failure_class")` first (trusts it if in `_VALID_FAILURE_CLASSES`/`_FAILURE_CLASS_MAP`) and only falls back to `reason`-prefix decode when absent. So once AP-2 puts `failure_class` on the denied wire, the worker consumes it **with zero logic change**. (BL-075 built this half.)
- `[v AP-1]` **Projection functions pinned:** `canonical_outcome` and `canonical_terminal_scope` in `result_envelope.py`. Both are **total** (always a default return) → a "`canonical_* is not None`" test is vacuous; the meaningful guard is **enum membership** (§11).
- `[v AP-1]` **Pre-existing outcome divergence (informational):** the 7 denied sites emit `outcome="denied"`, but canonically `file_not_found`/`path_validation_error`/`is_directory`/`not_a_directory` are `error` (only `workspace_boundary_violation` is `denied`). The worker re-derives outcome via `canonical_outcome(failure_class)` regardless of the wire's `denied`, so this divergence already exists; **C does not introduce or change it** (C touches `failure_class` only, never `outcome`).

---

## 3. Design

**Single shared contract module — SSoT for the map.** A new small module under `EC/file_service/contracts/` (where the reasons are born, via AccessService) holds:

- `BASE_DENIED_REASON_FAILURE_CLASS_MAP: dict[str, str]` — the 8 reason-prefix → canonical failure-class **string** pairs.
- `reason_key(reason: str | None) -> str` — the single normalization (`split(":", 1)[0].strip()`).
- `failure_class_for_denied_reason(reason: str | None) -> str | None` — `MAP.get(reason_key(reason))`; `None` for unmapped.

**Interim note (string values).** The map uses **string literals** rather than `FailureClass` enum members, so the module imports nothing from `workerbee` and nothing from M2. This string-literal form plus its validation test (§11) is an explicit **interim**: it exists only because `FailureClass` currently lives in a consumer module (`workerbee`). **BL-076** (§5.4) replaces the string values with a direct taxonomy reference and removes the validation/bridge test once the neutral home exists.

Both sides resolve via the **same function**:
- `operation_router` (M2/flow, producer) → import is M2→EC/file_service, the established direction.
- `tool_decode` (EC/workerbee, consumer fallback) → import is intra-EC; its inline `_REASON_MAP` is replaced by the shared base. **No change to the wire-preference logic — it already exists** (§2).

No dependency inversion; `FailureClass` stays where it is (for now).

**Producer rule (sharp):** `fc = failure_class_for_denied_reason(reason); if fc is not None: set failure_class = fc`. Unmapped/identity reasons leave `failure_class = None` → field omitted → **wire byte-identical to today**. The producer **never** sets `unknown` source-side.

**Wire-contract invariant (hardened):**
> The wire `failure_class` is the **producer-side base classification**. The worker-side governed `reason_map` override affects **only S5 loop behaviour**; it does **not** rewrite the wire.

**Worker consume (already built):** `decode_tool_failure` prefers wire `failure_class` when present; absent → governed override → `failure_class_for_denied_reason()` base → `UNKNOWN`. The wire carries no new field for unmapped reasons. C's only consumer-side change is swapping the inline base map for the shared import (AP-3).

---

## 4. Scope boundary (FIXED)

- **IN:** the 8 path/workspace resolver-denial reasons, read wire only.
- **OUT — identity/Gate-0a:** stay `None` (field omitted), owned by **BL-062**. Terse code comment at denied site **166** (the dynamic-reason site, where identity reasons surface).
- **OUT — write/poll denied:** read-only for C; write-domain is BL-069's line.
- **OUT — `FailureClass` relocation:** owned by **BL-076**, not C.
- **No semantic change:** denied/error semantics, HTTP `403`, anti-enumeration (`file_not_found` non-disclosure, confirmed in the render docstring), identity disclosure all unchanged. Only `failure_class` is added, additively, for mapped reasons.

---

## 4b. Coding-Invariants pre-check (Step 4b)

| Invariant | Assessment |
|---|---|
| #1 Interface First | Met — denied wire gains a structured field via a shared contract. |
| #4 No Cross-Domain Shortcuts | **Green for C** — shared module holds string values only; no `workerbee` import, no inversion. (The pre-existing `sessions→workerbee` edge is BL-076's target, not C's.) |
| #6 Thin Orchestration | Met — M² classifies its own produced wire; worker policy override stays S5-side. |
| #8 Deterministic Contracts | Main gain — structured field replaces prefix parsing on the common path; one normalization function. |

---

## 5. Triangle resolution (closed)

1. **Map home / dependency direction — shared contract module `EC/file_service/contracts/`** (string values + `reason_key` + `failure_class_for_denied_reason`), validation test against `FailureClass` (test-only). SSoT for the map; no duplication; no inversion; no enum move in C. Both partners converge.
2. **Worker reason-decode — keep as fallback.** Precedence: wire present → trust wire; absent → governed override → base function → `UNKNOWN`. (AP-1: this is already the behaviour of `decode_tool_failure`.)
3. **Read-only vs. write/poll — read-only.** Write/poll coarsening is BL-069.
4. **`FailureClass` taxonomy home — OWNED by BL-076 (reverses v0.3's "non-decision").** Relocating the shared failure vocabulary from a consumer module (`workerbee`) into a neutral home is a real architectural simplification — removes the present `file_service→workerbee` edge, caps future ones. Open decision (where the neutral home lives), 60+-site blast-radius → own BL (`ARCH`/`REF`, `CROSS`, Triangle-Pflicht). C does **not** depend on it; BL-076 absorbs C's string-literal interim.

---

## 6. Affected files (confirmed in AP-1)

- NEW: `EC/file_service/contracts/<module>.py` — `BASE_DENIED_REASON_FAILURE_CLASS_MAP` (string values) + `reason_key()` + `failure_class_for_denied_reason()`. (Module name = AP-2 detail.)
- EDIT: `M2/flow/operation_router.py` — set `failure_class` via the contract fn at the 7 denied read sites (132/166/212/222/228/234/240); mapped → value, unmapped → leave `None`; terse identity comment at 166.
- EDIT: `EC/file_service/adapters/http_common.py` — `routed_read_to_http` denied branch forwards `failure_class` (1 line).
- EDIT: `EC/file_service/adapters/mcp_adapter.py` — `_build_denied_response` forwards `failure_class` (1 line, `is not None`-guarded).
- EDIT (AP-3): `EC/workerbee/tool_decode.py` — replace inline `_REASON_MAP` with the shared base import; touch the now-stale "denied branch carries reason" docstring. **No wire-preference logic change** (already present).
- Tests: NEW validation test (enum membership, §11); denied-shape test updates (mapped → field present; unmapped → byte-identical); worker `reason_map` tests redirect to the shared map.

---

## 7. Dependencies

- **Requires:** BL-075 merged. No dependency on BL-062 (boundary fixed).
- **Successor:** **BL-076** (`FailureClass` neutral home) — **not** a blocker for C. C ships independently with the string-literal interim; BL-076 later replaces it with a direct taxonomy reference and removes the validation test.
- Not a hard prerequisite for BL-026. Before BL-064 as debt-closure only.

---

## 8. Risks & AP-2 confirm points

- **Test-shape pin:** existing denied-shape test pins the no-`failure_class` shape → updates (expected, additive).
- **Boundary discipline:** no opportunistic identity classification; enforced by the producer `None` rule + the comment at site 166.
- **Interim carry:** the string-literal form is a known transient; BL-076 absorbs it. No silent second source — after AP-3 there is one shared map; BL-076 only upgrades its value form.
- **AP-2 confirm (cheap, no blocker):**
  - `_R_*` constant string values == shared-map keys (the working decode today is strong evidence they match; verify when wiring the producer).
  - `RoutedWriteResult`/`RoutedPollResult` carry a `failure_class` attribute too (for the shared `mcp_adapter._build_denied_response` `routed.failure_class` access) — else use `getattr(routed, "failure_class", None)`.

---

## 9. Fallback

None required — the shared-contract approach is the low-risk, single-source path. The string-literal value form is itself the conservative interim until BL-076 lands.

---

## 10. AP breakdown

- **AP-0** — Branch `feature/bl-075c` (own, `--no-ff`, merged before BL-064). **Done — branch open, concept committed.**
- **AP-1** — Mini-IST (read-only). **Done** (§2 AP-1 findings).
- **AP-2 — producer self-describing (the only real work):** create the contract module (map + `reason_key` + `failure_class_for_denied_reason`) + enum-membership validation test; `operation_router` source-set at the 7 sites; `http_common` + `mcp_adapter` 1-line forwards; wire-shape tests (mapped present / unmapped byte-identical). Worker untouched → system stays correct via its existing fallback. Full-suite gate. **C delivers its value here** (wire self-describing + worker auto-consumes).
- **AP-3 — consumer SSoT tidy (light):** `tool_decode` imports the shared base map (drops inline `_REASON_MAP`); docstring touch; `reason_map` tests redirect. No logic change. Full-suite gate.
- **AP-4** — Docs/close: master.md "Last Completed" + test baseline, `--no-ff` merge.

---

## 11. Testing checklist

- **Validation (the guard):** every map value ∈ `{fc.value for fc in FailureClass}`. (Do **not** assert `canonical_outcome`/`canonical_terminal_scope` "not None" — both are total, so it's vacuous; membership is what catches a typo/drift that would silently fall to the projection default.)
- Denied **mapped** reason → `failure_class` present + canonical on the wire (403/reason unchanged).
- Denied **unmapped/identity** reason → `failure_class` absent; `403`/`reason` byte-identical to today.
- Single normalization: producer sets, worker consumes, identical class for the same reason (shared fn + the existing wire-preference path).
- Render sites forward the field; existing denied consumers unaffected.
- Full suite green every AP (baseline 1984).

---

## 12. Handoff (if interrupted)

**State:** concept v0.5 on `feature/bl-075c`. AP-0 + AP-1 **done**. Ready for **AP-2**.

**AP-1 results (everything AP-2 needs):**
- Producer set = 7 denied `RoutedReadResult` sites in `M2/flow/operation_router.py`: lines **132** (`unknown_action`, unmapped→None), **166** (`decision.reason`, dynamic — identity boundary, comment here), **212/222** (`path_validation_error`), **228** (`file_not_found`), **234** (`not_a_directory`), **240** (`is_directory`). Write/poll denied sites = out of scope.
- 8-entry base map (reason→canonical FailureClass string) per §2. New module under `EC/file_service/contracts/`, string values, + `reason_key` + `failure_class_for_denied_reason`.
- Render forwards: `http_common.routed_read_to_http` denied branch; `mcp_adapter._build_denied_response` (`is not None`-guarded). Both 1 line. Anti-enumeration (403, not 404) must stay.
- Consumer `tool_decode.decode_tool_failure` **already** prefers `body["failure_class"]` over reason-decode → no consumer logic change; AP-3 only swaps the inline `_REASON_MAP` for the shared import.
- Validation test guard = enum membership (canonical_* are total).
- AP-2 confirm: `_R_*` values == map keys; `RoutedWriteResult`/`RoutedPollResult` have `failure_class` attr (else `getattr`).

**Scope (fixed):** identity→BL-062 (producer sets `None`, never `unknown`), read-only, no semantic/status change. Override empty today.
**Successor:** BL-076 (Failure Taxonomy Consolidation) removes the string-literal interim.
**Baseline:** 1984 tests.
