# BL-064 — M² /execute Response Contract — Development Concept

**Version:** v0.2.1 (Triangle round-1 integrated; UI-survey gate resolved → Option A)
**Date:** 2026-06-23
**Branch:** `feature/bl-064` (AP-0 done; AP-1 merged)
**Test baseline:** 1995 green (post BL-076 close; unchanged after AP-1)
**Status:** CLOSED (2026-06-23) — alle APs nach master gemerged, Suite 2019 grün.

> **Closure-Note (BL-064 AP-last, 2026-06-23).** Konzept als Design-Record archiviert. Der Body unten ist der As-Designed-Stand; zwei As-Built-Deltas, die der IST während der Umsetzung erzwungen hat:
>
> - **§4 / AP-3:** `execution_router.py` wurde **nicht** umgebaut — es bekam nur additiv ein `error_category`-Feld (timeout/unreachable/upstream_error) pro Fehlerzweig und bleibt reiner Transport. Das HTTP-Status-Mapping (`error_category`→504/502) und `ExecuteErrorDTO` liegen in `M2/dtos/ui/execute.py`. Die Transport-Fehler-Fläche war real **9 Varianten** über drei Forward-Familien (`s5_*`/`s2_*`/`s2_ollama_*`), nicht die 4 des Konzepts.
> - **§2.2 / AP-4:** das resolve-preview-Skelett `{validated, errors, warnings, effective_launch}` war unvollständig — das Agent-ok-Payload trägt zusätzlich `ui_schema` (UI-konsumiert, treibt die Override-Dropdowns). `HeavyResolvePreviewResponse` führt daher `effective_launch` **und** `ui_schema` als opake `dict | None` Dritt-Payload-Durchreichung (UI greift hinein); keine strenge Modellierung des Spark-Agent-Schemas. Name nach S2-Konvention `Heavy*Response` (kein `DTO`-Suffix).
> - **Andock:** der degraded-`errors[].message`-UI-Rendering-Gap (UI zeigt nur das `agent_down`-Badge) ist an **BL-026** angedockt.

---

## 0. Context

`/execute` (M², port 8200) is the unified execution entry point (AD-3.2). It routes a request to one of three targets — S5 worker, S2 heavy-chat, or S2/Ollama pass-through — and returns the result to the UI. Unlike M²'s other UI-facing endpoints (`/api/profiles`, `/api/worker/models`), `/execute` has **no UI-stable DTO**: it returns untyped dicts whose shape is co-determined by S2 and S5 without M² owning the contract.

This is the "second boundary" in the envelope line: BL-075 typed the S1→S5→LLM tool-result axis; BL-064 types the M²→S2/S5 execution axis. Goal is a UI-stable response contract that maps the success shapes as a discriminated union, unifies the error shape, stops leaking S2/S5 internals, and types `correlation_id` consistently.

**Justification Gate (Step 2b): PASS.** Multiple evidenced YES:
- Fixes Coding-Invariant failure mode #1 (UI consumed an internal Pydantic shape; a backend rename silently broke the chat panel). `/execute` is exactly that class of exposure.
- Violates Invariant #1 (Interface First) and #8 (Deterministic Contracts) today, plus Governance R1.3.5 (UI consumption without a UI-stable DTO).
- Unblocks BL-026 (System-Kommunikation consumes this taxonomy).

---

## 1. IST Analysis (corrected against the card)

The BL-064 card's IST claims date from 2026-05-08. BL-075, Addendum C and BL-076 have since touched the envelope/failure taxonomy. A fresh live read corrects three card premises.

### 1.1 What `/execute` actually returns today

`Gepetto/M2/service.py` `execute()` (≈L375–516), helpers in `Gepetto/M2/flow/execution_router.py`:

**Success — two structural families, not three:**
- **S2 heavy-chat + Ollama** both run through `normalize_s2_response()` → a clean shared shape: `{content, model, runtime, tokens, correlation_id}` (+ optional `context_trimmed`, `messages_dropped`).
- **S5 worker** returns the **raw** S5 `WorkerResult` via `JSONResponse(content=result)` — **no normalization**. This is the real internals leak (goal c), not a schema nicety.

**Error — uniform at the handler, non-uniform at the helper seam:**
- The four *handler* errors are already uniform `{error, reason, correlation_id}`: `missing_model_id` (400, two sites), `registry_unavailable` (503), `model_not_found` (404), `execution_routing_failed` (503/400). → The card's "four error codes with non-uniform field set" is **incorrect**.
- The real non-uniformity is the *helper transport* errors: `s5_timeout` / `s5_unreachable` / `s2_error` / `s2_timeout` use `{error, detail}` — different vocabulary (`detail` vs `reason`), S5 variant omits `correlation_id` — **and are delivered with HTTP 200**, because the S5 and S2-error branches set no status code. An S5 timeout today is a 200 with an error body.

**`correlation_id`:** already present locally — input field on `ExecuteRequest`, present in every handler error, every normalized success, and (via `setdefault`) S2 errors. Even the raw S5 `WorkerResult` carries it. Only gap: the S5 *helper-error* shapes. → BL-064 **preserves and types the already-present local field**; it does not introduce it.

### 1.2 The S5 `WorkerResult` leak, concretely

`Gepetto/EC/workerbee/result_envelope.py` `WorkerResult` (frozen dataclass) is passed through raw and currently exposes to the UI:

`task_id, correlation_id, model_id, termination, total_turns, total_tool_calls, total_wall_clock_ms, messages_array_tokens_final, tool_call_log (list of dicts), think_block_count, think_block_chars_total, final_answer, error, think_blocks`

Worker-loop internals (`tool_call_log`, `think_blocks`, `think_block_*`, `messages_array_tokens_final`, `total_wall_clock_ms`, turn counts) are diagnostic telemetry. The §2.5 survey showed the UI actively renders them (think panel, tool-calls panel, telemetry bar), so they are **not dropped** but exposed under an explicit diagnostics block (Option A). `task_id` is the only internal with no UI consumer and is dropped. Core UI-contract fields: `final_answer`, `termination`, `model_id`, `correlation_id`, `error`.

### 1.3 Three card premises the IST overturns

1. **Helpers are M²-owned**, in `M2/flow/execution_router.py` — not "in cross-service modules" as the card states.
2. **`routed_results.py` is the file-ops contract** (`RoutedRead/Write/Poll`), consumed by S1. It has nothing to do with `/execute` LLM-routing. BL-064 reuses the BL-075 *vocabulary* (field names), but builds its own DTO family — it does **not** extend `routed_results`.
3. **The two duplicate `FailureClass` literals** (`operation_result.py` / `validation_outcome.py`, andock from BL-076) live on the **file-ops axis**, which the `/execute` contract does not touch. They are package-adjacent (`M2/flow`) but disease-separate.

### 1.4 resolve-preview (S2)

`Gepetto/EC/router/api/heavy.py` `/resolve-preview` returns three shapes sharing one skeleton `{validated, errors, warnings, effective_launch}`: the two degraded variants differ only by an `agent_down` flag + error code (`AGENT_DOWN` / `AGENT_ERROR`); the ok-case is a raw Spark-Agent payload pass-through. Owner = S2 (DTO belongs at `EC/router/dtos/ui/runtime.py`, Governance R1.3.3). Low complexity.

### 1.5 FailureClass dedup (size)

`ValidationFailureClass` has exactly one consumer — its own annotation in `validation_outcome.py:93`. Nothing else in the codebase imports the symbol; its docstring already states it mirrors `OperationResult.FailureClass`. `FailureClass` (canonical) is consumed by `operation_result.py:150` and `confirmation_hub.py` (import + one return annotation). Dedup = delete the duplicate literal, import `FailureClass` from `operation_result`, repoint the single annotation. ~5–10 LOC, one file, no external repoints; tests parametrize string values only and are unaffected. One precaution: verify `operation_result` does not import `validation_outcome` (no cycle).

---

## 2. Design

### 2.1 The `/execute` response contract

New module `Gepetto/M2/dtos/ui/execute.py`.

**Success vs. error are not one union.** Errors never return on 200, so they do not belong in the `response_model` union:
- **200** → `response_model = Annotated[Union[ExecuteWorkerResultDTO, ExecuteChatResultDTO], Field(discriminator="kind")]`.
- **4xx/5xx** → unified error DTO, documented via `responses={...}`.
- **Client switch order:** HTTP status gate first (2xx vs not), then the `kind` discriminator within 200.

**Success union members (200):**

| Member | `kind` | Source | Fields (UI contract) |
|---|---|---|---|
| Worker | `"worker"` | S5 worker | core: `final_answer: str \| None`, `termination: str`, `model_id`, `correlation_id`, `error: str \| None`; plus `diagnostics: WorkerDiagnosticsDTO \| None` |
| Chat | `"chat"` | S2 heavy + Ollama | `content`, `model`, `runtime`, `tokens`, `correlation_id`, `context_trimmed?`, `messages_dropped?` |

- The chat member is `normalize_s2_response`'s **existing** output, typed as-is. `tokens` is **not renamed** — it is the shape the UI already consumes; renaming it would itself be a wire change on the behavior-preserving chat path.
- **Worker `diagnostics` block (Option A, survey-resolved §2.5).** The §2.5 survey found the UI renders the full worker telemetry, so it is **not dropped** — it is exposed under an explicit `diagnostics: WorkerDiagnosticsDTO | None`, never raw pass-through. `WorkerDiagnosticsDTO` carries: `tool_call_log`, `think_blocks`, `think_block_count`, `think_block_chars_total`, `total_turns`, `total_tool_calls`, `total_wall_clock_ms`, `messages_array_tokens_final`. No worker `tokens` field at top level (would collide with the chat member's usage tokens). The UI repoints these reads to `result.diagnostics.*` (AP-2).
- The worker member keeps `error` (free-form worker diagnostic; the UI's worker-could-not-complete path reads `result.error`). Same field name as the error DTO's `error` but a different member and different semantics (worker diagnostic string vs. machine error code); the `kind` discriminator disambiguates. Kept rather than renamed to avoid UI churn.
- **`termination` is typed as an opaque `str`**, not an M²-side literal mirroring S5's `Termination` enum. M² does not own that vocabulary; mirroring it would rebuild exactly the "two literals kept in sync by comment" coupling BL-076 just removed.

**Worker-ran-but-no-answer is a success, not an error.** A `WorkerResult` can return with `termination != "stop"` and `final_answer = None` (e.g. max turns hit). The request **was served** — this is a 200 worker member with `final_answer: None`, a populated `termination`, and the worker `error` diagnostic (which the UI already renders for this case). The error DTO is reserved strictly for "M² could not obtain a result" (routing / registry / transport failures). This contract boundary is explicit so neither implementation nor UI has to guess.

**Error DTO (4xx/5xx):** `{kind: "error", error, reason, correlation_id}`, delivered with the correct HTTP status. Unifies the handler errors (already this shape) and the helper transport errors (mapping `detail`→`reason`, adding `correlation_id`, correcting status: timeout→504, unreachable/upstream-non-200→502 — consistent with the existing S2 `/chat` behavior). Wired via `responses={...}` (FastAPI cannot AST-check this path — known limitation, noted in BL-05Y).

**S5 projection — no S5 type import (mandatory, Gemini round-1).** M² **must not** import `WorkerResult` from `EC.workerbee.result_envelope`. The projection consumes the upstream payload as a dict-like `Mapping[str, Any]` (which is what `forward_to_s5` already returns via `resp.json()`), maps the UI-relevant subset defensively, and tolerates missing/unknown fields with explicit handling. S5's internal dataclass stays non-imported. "No raw UI leak" must not become "M² is now coupled to S5's internal Python type."

### 2.2 resolve-preview contract (S2)

New `HeavyResolvePreviewResponseDTO` in `Gepetto/EC/router/dtos/ui/runtime.py`. **Single DTO, no union** — the three shapes share one skeleton and differ only by a boolean and an error code, which is not a discriminator. A boolean-derived discriminator was a v0.1 mistake.

```
HeavyResolvePreviewResponseDTO:
  validated: bool
  agent_down: bool = False
  errors: list[...]
  warnings: list[...]
  effective_launch: dict | None      # Spark-Agent payload, permissive / not fully modeled (third party)
  status: Literal["ok", "agent_down", "agent_error"]   # explicit, optional convenience for the UI switch
```

### 2.3 FailureClass dedup

`validation_outcome.py` imports `FailureClass` from `operation_result` and drops its own `ValidationFailureClass` literal; the single annotation repointed. No re-export shim (project convention). Pure intra-M² DRY; no behavior change. **Separate commit, not mixed with `/execute`** (both partners insisted).

### 2.4 correlation_id

Typed as present across all members. **`/execute` preserves and types the already-present local field; BL-063 owns the global format and cross-service propagation discipline.** No end-to-end claim is made here — that is precisely why BL-063 exists.

### 2.5 UI-consumption survey (gate before AP-2)

Before any success-path wiring, grep the UI for consumption of the `/execute` worker fields: `tool_call_log, think_blocks, think_block_count, think_block_chars_total, total_turns, total_tool_calls, total_wall_clock_ms, messages_array_tokens_final, task_id, error`. Decision rule:
- no consumer → drop internals (default).
- real consumer → expose explicitly via an `Optional[DiagnosticsDTO]` block, never raw pass-through.

This is an investigation gate with **no commit and no behavior change**; its output fixes the worker-member shape before AP-2 is written (so AP-2 stays atomic — see Q5).

**Survey result (2026-06-23, gate ran):** real consumer found. `Gepetto/EC/ui/js/panels/chat-view-worker.js` is the dedicated worker renderer and reads `final_answer`, `termination`, `model_id`, `error`, plus the full telemetry surface (`think_block_count`/`think_blocks`/`think_block_chars_total` → think panel; `tool_call_log` → tool-calls panel; `total_wall_clock_ms`/`total_tool_calls`/`total_turns`/`messages_array_tokens_final` → telemetry bar). `task_id` has no consumer. → **Option A chosen:** core fields top-level + an explicit `diagnostics` block (§2.1); no drop. AP-2 therefore includes a UI repoint to `result.diagnostics.*`.

---

## 3. Triangle Review — Round 1 Resolution

Both partners returned GO. Q1–Q4 convergent; Q5 split, resolved below. Accepted corrections and deliberate divergences:

**Accepted into v0.2:**
- M² must not import `WorkerResult`; projection on dict-like payload, defensive (Gemini). — §2.1
- Explicit `Field(discriminator="kind")`, Pydantic v2 (ChatGPT). — §2.1
- resolve-preview as single DTO, not boolean discriminator (Gemini). — §2.2
- correlation_id wording softened; BL-063 stays owner (Gemini). — §2.4
- UI-consumption survey promoted to a gate before success wiring (Gemini). — §2.5
- UI 5xx error-body parsing tested explicitly (both). — §9

**Deliberate divergences (with reasoning):**
- **Token semantics.** Gemini proposed a shared `usage` block. Rejected: the chat `tokens` field is the UI's existing shape (renaming = wire change on the behavior-preserving path), and the worker token value is itself an internal on the drop list. Resolution: chat keeps `tokens`; worker carries none by default, diagnostics-only if the survey shows need. This also resolves Gemini's internal tension (wanting a worker token field while dropping it as an internal).
- **Union/status separation.** Neither partner split the error member out of the success union. Errors never return 200 → success union (`response_model`) excludes the error DTO; errors go via `responses={...}`. — §2.1
- **`termination` type.** Typed as opaque `str`, not an M² literal mirroring S5's enum — avoids rebuilding the BL-076 coupling. — §2.1
- **Worker-ran-but-no-answer.** Both partners missed this: `termination != stop` + `final_answer None` is a served request → 200 worker member, not an error. Contract boundary made explicit. — §2.1

**Q-resolutions:** Q1 keep simple (both agree). Q2 `kind` literal (both agree). Q3 default drop, diagnostics only on real consumer (both agree) — **survey (§2.5) found a real consumer → Option A diagnostics block, no drop**. Q4 bundle as AP-4 with exit-criterion: if it grows beyond DTO + handler + tests, split out (Gemini's guardrail accepted). **Q5 combine (atomic AP-2)** — against Gemini's split: an AP-2a that lands a DTO + projection helper no route consumes is infrastructure without an active consumer in the same commit (σ-pivot violation) and dead code in the commit. The locked principle outranks granularity. Gemini's real concern (AP-2 breaking on the drop) is handled by the §2.5 survey gate, not by a dead-code commit.

---

## 4. Affected Files (preliminary)

- **NEW** `Gepetto/M2/dtos/ui/execute.py` — success union (`worker`/`chat`) + error DTO; `Field(discriminator="kind")`.
- **EDIT** `Gepetto/M2/service.py` — `/execute` handler: `response_model`, dict-based S5 projection (no raw pass-through, no `WorkerResult` import), error responses via DTO + corrected status codes, `responses={...}`.
- **EDIT** `Gepetto/M2/flow/execution_router.py` — helper transport-error shape aligned to error DTO vocabulary; `normalize_s2_response` output typed.
- **EDIT** `Gepetto/M2/flow/validation_outcome.py` — drop `ValidationFailureClass`, import `FailureClass` (AP-1, done).
- **EDIT** `Gepetto/EC/ui/js/panels/chat-view-worker.js` — repoint worker telemetry/think/tool reads to `result.diagnostics.*` (AP-2, survey-resolved).
- **NEW** `HeavyResolvePreviewResponseDTO` in `Gepetto/EC/router/dtos/ui/runtime.py`; **EDIT** `Gepetto/EC/router/api/heavy.py` `/resolve-preview` (AP-4).
- **NEW/EDIT** tests for every success and error path (both services).
- **EDIT (AP-last)** FACT_SHEETs (M², S2 router), `master.md` §6 + Last Completed, BL-064 card close.

---

## 5. Dependencies

- **BL-051** merged, **BL-061** closed — DTO pattern established in M² (done).
- **BL-075 / BL-076** done — `EC/contracts/tool_failure_contract.py` available as vocabulary reference (not imported here).
- **BL-063** (correlation_id format) — *not blocking*. Field typed-as-present; format/propagation deferred to BL-063 (owner).

---

## 6. Risks

- **R1 — UI dependency on worker internals (CLOSED).** Survey (§2.5) found the UI renders the full telemetry → Option A diagnostics block, no drop. Residual: AP-2 must repoint `chat-view-worker.js` to `result.diagnostics.*` in the same commit (covered).
- **R2 — Wire-visible behavior change.** S5 success shape shrinks; transport errors move 200→5xx. The UI's request wrapper must parse JSON error bodies on non-2xx and surface `reason`, or the backend gets clean errors while the frontend shows only "request failed". Explicit smoke in AP-3.
- **R3 — resolve-preview ok-payload is third-party.** `effective_launch` typed permissively to avoid coupling to the Spark-Agent contract.
- **R4 — `response_model` vs multi-status responses.** Success union as `response_model`; error path via `responses={...}` not AST-checkable (known, accepted).
- **R5 — Accidental S5 coupling.** The tempting "just import WorkerResult and call it typed" is explicitly forbidden (§2.1). Projection works on dict-like payload only.

---

## 7. Fallback

If the discriminated union proves too heavy for the UI switch, fall back to a single unified success DTO with a `kind`/status field and optional members — same field set, flatter validation. The error DTO and the dedup are unaffected.

---

## 8. Implementation Order (APs)

Full-suite path is the commit gate for **every** AP (master.md §2). Each AP independently green.

- **AP-0 — Branch.** Open `feature/bl-064` with upstream tracking.
  ```
  cd D:\Lab
  git checkout -b feature/bl-064
  git push -u origin feature/bl-064
  ```
- **AP-1 — FailureClass dedup.** `validation_outcome.py` imports `FailureClass`; drop `ValidationFailureClass`; repoint the one annotation; cycle-check. No behavior change. Independent of the rest. Separate commit. Full suite green.
- **Gate — UI consumption survey (§2.5).** Investigation only, no commit, no behavior change. Output fixes the worker-member shape (drop vs. diagnostics) before AP-2.
- **AP-2 — Execute DTO + success wiring + UI repoint (atomic).** Create `dtos/ui/execute.py` (worker + chat members, `Field(discriminator="kind")`, `WorkerDiagnosticsDTO`); wire `/execute` 200 path: dict-based S5 projection into core + diagnostics (leak closed, no `WorkerResult` import), S2/Ollama typed; `response_model`. Repoint `chat-view-worker.js` telemetry/think/tool reads to `result.diagnostics.*` (same commit — the DTO and its sole consumer change together). Smoke: worker (incl. no-answer/termination case), chat, ollama; worker bubble still renders think/tool/telemetry from the diagnostics block.
- **AP-3 — Error unification + status codes.** Helper transport errors mapped to the error DTO; HTTP status corrected (504 timeout, 502 unreachable/upstream); handler errors confirmed on the DTO; `responses={...}`. Smoke: simulate S5/S2 down → correct 5xx; UI error-body parsing surfaces `reason`.
- **AP-4 — resolve-preview DTO (S2).** Single `HeavyResolvePreviewResponseDTO` in `EC/router/dtos/ui/runtime.py`; `/resolve-preview` typed (three shapes). Exit-criterion: if it grows beyond DTO + handler + tests, split out. Second smoke surface (S2).
- **AP-last — Docs + merge.** FACT_SHEETs, `master.md` §6 + Last Completed, close BL-064 card; `--no-ff` merge; tag; handoff.

---

## 9. Testing Checklist

- Full suite green per AP (commit gate).
- New tests — success: worker (projected: core fields + populated `diagnostics` block), worker no-answer (`termination != stop`, `final_answer None` → 200 with `termination` + `error`, not a transport error), chat (S2 heavy), ollama. Error: `missing_model_id` (both sites), `registry_unavailable`, `model_not_found`, `execution_routing_failed`, `s5_timeout`, `s5_unreachable`, `s2_error`, `s2_timeout` → each asserts shape **and** HTTP status.
- Projection robustness: missing/unknown upstream fields handled defensively (no crash, no leak).
- resolve-preview: ok / agent_down / agent_error shapes.
- UI-consumption survey result documented (R1).
- Smoke: live `/execute` worker + chat + ollama; transport-error path returns 5xx not 200; UI request wrapper parses 5xx JSON body and surfaces `reason`.

---

## 10. Handoff Info

- Branch `feature/bl-064`, baseline 1995.
- Triangle round-1 integrated; deliberate divergences in §3.
- AP-0 done; AP-1 merged (suite 1995, unchanged). Survey gate ran → Option A (§2.5).
- Next: AP-2 (execute DTO + success wiring + UI repoint, atomic), then AP-3, AP-4, AP-last.