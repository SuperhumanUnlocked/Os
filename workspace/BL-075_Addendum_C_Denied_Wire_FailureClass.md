# Concept: BL-075 Addendum C — Denied-Wire `failure_class` Typing

**Handle:** BL-075 Addendum C (no own backlog card; executed as BL-075 residual)
**Version:** v0.4 — persist-ready. Triangle closed (ChatGPT + Gemini converge); successor consolidation BL identified.
**Type:** `REF`/debt-closure | **Scope:** `CROSS` (Triangle-Pflicht) | **Size:** M
**Author:** Claude | **Date:** 2026-06-22

---

## 1. Context

BL-075 typed the tool-result envelope on the **error** wire (S1→S5→LLM). The **denied** branch of the read wire was left untyped, deferred in AP-7, mis-routed onto BL-064. IST overturned that: the denied-read wire is the S1/`operation_router` axis with the **worker** as consumer — disjoint from `/execute`. C returns to BL-075 as residual debt.

**Goal:** make the denied read-wire self-describing by carrying a typed `failure_class`, so consumers read a token instead of parsing the `reason`-prefix string.

**Honest value framing:** not a live bug — the worker already decodes the prefix correctly today. Value = BL-075 debt-closure + complexity-elimination. **Not** a hard prerequisite for BL-026.

**Successor (new in v0.4):** a separate **consolidation BL** will relocate the `FailureClass` taxonomy from `EC/workerbee` into a neutral home (see §5.4). C is independent of it and ships on its own; the successor later removes C's string-literal interim (§3). Implementation sequencing of C vs. successor is an operator decision; C is correct either way.

---

## 2. IST

`[v]` verified this session, `[a]` inherited from AP-7 andock (confirm at AP-1).

- `[v]` `RoutedReadResult` (`M2/flow/routed_results.py`) is frozen with `failure_class: Optional[str]`; `as_dict()` omits `None`. **Denied** branch sets `reason` only; **error** branch sets `failure_class` (mirror pattern exists).
- `[v]` `routed_results.py` uses module-private string constants (`_FC_*`, `_R_*`) and does **not** import `FailureClass` — the established M2/flow convention.
- `[v]` Base `reason→failure_class` map lives inline in `EC/workerbee/tool_decode.py` (`_REASON_MAP`), 8 path/workspace reasons → canonical `FailureClass` values; non-trivial (e.g. `outside_client_root`→`WORKSPACE_BOUNDARY_VIOLATION`).
- `[v]` Identity/Gate-0a reasons (`unknown_client`, `unoccupied_slot`, `no_workspace_assigned`) are unmapped → fall to `FailureClass.UNKNOWN` today.
- `[v]` Governed override `worker_policy.yaml → reason_map` is **`{}` — empty**; pure future hook. Base == effective today.
- `[v]` `FailureClass` is defined in `EC/workerbee/result_envelope.py`, 60+ usages across `result_envelope`, `tool_decode`, `loop_control`, an `EC/file_service` DTO, and tests. The `file_service/dtos/ui/sessions.py → workerbee` import is a present cross-domain edge (the trigger for the successor BL, §5.4).
- `[v]` `operation_router.py` has ~19 `RoutedReadResult(...)` sites; the denied subset is C's set; exact enumeration = AP-1.
- `[a]` Render/consumer sites: `http_common.routed_read_to_http` denied branch; `mcp_adapter._build_denied_response`; worker `tool_decode`. `_routed_error_to_http` already emits `failure_class`. Forwards 1-line each.

---

## 3. Design

**Single shared contract module — SSoT for the map.** A new small module under `EC/file_service/contracts/` (where the reasons are born, via AccessService) holds:

- `BASE_DENIED_REASON_FAILURE_CLASS_MAP: dict[str, str]` — the 8 reason-prefix → canonical failure-class **string** pairs.
- `reason_key(reason: str | None) -> str` — the single normalization (`split(":", 1)[0].strip()`).
- `failure_class_for_denied_reason(reason: str | None) -> str | None` — `MAP.get(reason_key(reason))`; `None` for unmapped.

**Interim note (string values).** The map uses **string literals** rather than `FailureClass` enum members, so the module imports nothing from `workerbee` and nothing from M2. This string-literal form plus its validation test (§11) is an explicit **interim**: it exists only because `FailureClass` currently lives in a consumer module (`workerbee`). The **successor consolidation BL** (§5.4) replaces the string values with a direct taxonomy reference and removes the validation/bridge test once the neutral home exists. If the successor lands before C is implemented, C references the relocated taxonomy directly from the start.

Both sides call the **same function** (map + normalization together):
- `operation_router` (M2/flow, producer) → import is M2→EC/file_service, the established direction.
- `tool_decode` (EC/workerbee, consumer) → import is intra-EC; its inline `_REASON_MAP` is replaced by the shared base.

No dependency inversion; `FailureClass` stays where it is (for now).

**Producer rule (sharp):** `fc = failure_class_for_denied_reason(reason); if fc is not None: set failure_class = fc`. Unmapped/identity reasons leave `failure_class = None` → field omitted → **wire byte-identical to today**. The producer **never** sets `unknown` source-side.

**Wire-contract invariant (hardened):**
> The wire `failure_class` is the **producer-side base classification**. The worker-side governed `reason_map` override affects **only S5 loop behaviour**; it does **not** rewrite the wire.

**Worker consume:** prefer wire `failure_class` when present; when absent, apply governed override (if any) then `failure_class_for_denied_reason()` as base, then `UNKNOWN`. The wire carries no new field for unmapped reasons.

---

## 4. Scope boundary (FIXED)

- **IN:** the 8 path/workspace resolver-denial reasons, read wire only.
- **OUT — identity/Gate-0a:** stay `None` (field omitted), owned by **BL-062**. Terse code comment at the denied site.
- **OUT — write/poll denied:** read-only for C; write-domain is BL-069's line.
- **OUT — `FailureClass` relocation:** owned by the successor consolidation BL (§5.4), not C.
- **No semantic change:** denied/error semantics, HTTP `403`, anti-enumeration (`file_not_found` non-disclosure), identity disclosure all unchanged. Only `failure_class` is added, additively, for mapped reasons.

---

## 4b. Coding-Invariants pre-check (Step 4b)

| Invariant | Assessment |
|---|---|
| #1 Interface First | Met — denied wire gains a structured field via a shared contract. |
| #4 No Cross-Domain Shortcuts | **Green for C** — shared module holds string values only; no `workerbee` import, no inversion. (The pre-existing `sessions→workerbee` edge is the successor BL's target, not C's.) |
| #6 Thin Orchestration | Met — M² classifies its own produced wire; worker policy override stays S5-side. |
| #8 Deterministic Contracts | Main gain — structured field replaces prefix parsing on the common path; one normalization function. |

---

## 5. Triangle resolution (closed)

1. **Map home / dependency direction — shared contract module `EC/file_service/contracts/`** (string values + `reason_key` + `failure_class_for_denied_reason`), validation test against `FailureClass` (test-only). SSoT for the map; no duplication; no inversion; no enum move in C. Both partners converge.
2. **Worker reason-decode — keep as fallback.** Precedence: wire present → trust wire; absent → governed override → base function → `UNKNOWN`.
3. **Read-only vs. write/poll — read-only.** Write/poll coarsening is BL-069.
4. **`FailureClass` taxonomy home — OWNED by a successor consolidation BL (reverses v0.3's "non-decision").** Rationale: relocating the shared failure vocabulary from a consumer module (`workerbee`) into a neutral home is a real architectural simplification — it removes the present `file_service→workerbee` cross-domain edge and caps future ones (each new consumer, e.g. BL-064/BL-026, would otherwise add another). That is a genuine simplification with an open decision (where the neutral home lives) and a 60+-site blast-radius → it earns its own BL: `ARCH`/`REF`, `CROSS`, Triangle-Pflicht. C does **not** depend on it; the successor absorbs C's string-literal interim. (This is the precursor/consolidation concept to be drafted next.)

---

## 6. Affected files (preliminary)

- NEW: `EC/file_service/contracts/<module>.py` — `BASE_DENIED_REASON_FAILURE_CLASS_MAP` (string values) + `reason_key()` + `failure_class_for_denied_reason()`. (Name = AP-2 detail.)
- EDIT: `M2/flow/operation_router.py` — denied constructions source-set via the contract fn (mapped only); terse identity-boundary comment.
- EDIT: `EC/file_service/adapters/http_common.py` — denied render forwards `failure_class` (1 line).
- EDIT: `EC/file_service/adapters/mcp_adapter.py` — `_build_denied_response` forwards `failure_class` (1 line).
- EDIT: `EC/workerbee/tool_decode.py` — replace inline `_REASON_MAP` with the shared base; prefer wire value, fallback decode (AP-3).
- Tests: NEW validation test (every map value ∈ `FailureClass` **and** projectable via `canonical_outcome`/`canonical_terminal_scope`, exact surface pinned at AP-1); denied-shape test updates; worker `reason_map` tests simplify.

---

## 7. Dependencies

- **Requires:** BL-075 merged. No dependency on BL-062 (boundary fixed).
- **Successor:** consolidation BL (`FailureClass` neutral home) — **not** a blocker for C. C ships independently with the string-literal interim; the successor later replaces it with a direct taxonomy reference and removes the validation test.
- Not a hard prerequisite for BL-026. Before BL-064 as debt-closure only.

---

## 8. Risks

- **Test-shape pin:** existing denied-shape test pins the no-`failure_class` shape → updates (expected, additive).
- **Projectability:** a mapped value valid as `FailureClass` but not fully projectable → caught by the strict validation test.
- **Interim carry:** the string-literal form is a known transient; the successor BL must include "absorb Addendum C's interim map" in its scope. No silent second source — C consolidates the map into one place; the successor only upgrades its value form.
- **Boundary discipline:** no opportunistic identity classification; enforced by the producer `None` rule.

---

## 9. Fallback

None required — the shared-contract approach is the low-risk, single-source path. The string-literal value form is itself the conservative interim until the successor consolidation lands.

---

## 10. AP breakdown

- **AP-0** — Branch `feature/bl-075r` (own, `--no-ff`, merged before BL-064). Name cosmetic.
- **AP-1** — Mini-IST (read-only): enumerate the denied `RoutedReadResult` subset; confirm render sites + worker consumer; pin the exact projection functions for the validation test. Hard Stop.
- **AP-2 — producer self-describing (worker unchanged):** create the contract module (map + normalization fn) + validation test; `operation_router` source-set; `http_common`/`mcp_adapter` forward; wire-shape tests. Worker still fallback-parses → system stays correct. Full-suite gate.
- **AP-3 — consumer simplify:** `tool_decode` imports the shared base, prefers wire value, fallback decode; simplify `reason_map` tests. Full-suite gate.
- **AP-4** — Docs/close: master.md "Last Completed" entry, `--no-ff` merge.

---

## 11. Testing checklist

- Validation: every map value ∈ `{fc.value for fc in FailureClass}` **and** projectable (`canonical_outcome`/`canonical_terminal_scope` non-None).
- Denied **mapped** reason → `failure_class` present + canonical on the wire.
- Denied **unmapped/identity** reason → `failure_class` absent; `403`/`reason` byte-identical to today.
- Single normalization: producer and worker resolve identical classes for the same reason.
- Render sites forward the field; existing denied consumers unaffected.
- Full suite green every AP (baseline 1984).

---

## 12. Handoff (if interrupted)

State: concept v0.4 (BL-075 Addendum C), Triangle closed. Map home = shared contract in `EC/file_service/contracts/` (string-value interim + `reason_key`/`failure_class_for_denied_reason` + validation test); the successor consolidation BL (FailureClass neutral home, §5.4) later removes the interim. Scope fixed: identity→BL-062 (producer sets `None`, never `unknown`), read-only, no semantic/status change. Next: persist concept → AP-0 `feature/bl-075r` → AP-1 mini-IST. Then: draft the successor consolidation concept (fresh IST). Baseline 1984.