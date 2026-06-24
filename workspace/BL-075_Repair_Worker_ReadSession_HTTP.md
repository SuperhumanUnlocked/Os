# Repair Concept — Worker Read-Session Approval over HTTP (BL-075 Repair)

**Status:** v0.3 — Triangle-APPROVED (ChatGPT + Gemini + Codex converged). Persisted as the
working reference for the APs.
**Scope class:** Complete (Stufe 2). Lands **on `feature/bl-064`** (no new branch — that branch
already carries the AP-3 502-routing fix and must reach a clean, mergeable state; we do not merge
known-broken branches). Still identified as a BL-075 repair by content (commit scope `bl-075`).
**Test baseline:** 2021 green (`feature/bl-064`, after the Error-2 502-routing fix). Live-Worker-Smoke
is the merge gate for this class — Suite-green did not catch it.

---

## 1. Symptom

A local-model worker read that requires a session approval aborts immediately with
`same_failure_class budget exhausted for unknown (1/1)`. An already-approved read succeeds;
Claude (MCP path) is unaffected. S1 creates the approval workflow — the worker never waits.

---

## 2. IST — verified against live code (`feature/bl-064`)

| # | Finding | Anchor |
|---|---------|--------|
| 2.1 | `route_poll` is called in production **only** in `mcp_adapter.py`; no HTTP endpoint dispatches through it. The worker's sole poll path is `_poll_for_write_approval` → `GET /ops/pending/{id}` (Hub-only). | `mcp_adapter.py`, `http_endpoints_ops_pending.py` |
| 2.2 | **Wire asymmetry (root trigger):** `routed_write_to_http` 202 carries top-level `request_id`; `routed_read_to_http` 202 (`session_required`) does **not** — anchor lives only in `meta`. | `http_common.py:164/201` |
| 2.3 | Worker 202 branch reads `resp.json().get("request_id")` → None on a read-202 → typed error `failure_class=UNKNOWN` ("HTTP 202 but no request_id"). No `status` discrimination; no read-session handling anywhere in `EC/workerbee/`. | `worker_loop.py` 202 branch |
| 2.4 | `unknown → {budget: same_failure_class, n: 1}`; the first `unknown` trips `1/1` → `TERMINAL_DENIAL_LOOP`. Immediate abort, no retry loop. | `loop_control.py`, `worker_policy.yaml:80` |
| 2.5 | BL-075 (`5a8af6e` AP-5 + `6d7522a` AP-4) retired the `max_consecutive_errors` runway that previously *tolerated* a read-202 long enough for out-of-band approval. BL-075 **surfaced** a never-implemented path; it did not create it. | git log |
| 2.6 | The session request row is created (`session_request_store.upsert`, PK=client_id) **before** the 202 returns → a poll finds it immediately (no create-then-poll race). | `access_service.py:795` |
| 2.7 | Anchor is synthetic `session:<client_id>`; the worker already holds `ACCESS_CLIENT_ID`. `route_poll._route_poll_session` already enforces Anti-IDOR (`embedded_cid != client_id → ownership_violation`). | `operation_router.py:825` |
| 2.8 | **Sibling bug:** the **write**-approval timeout returns `failure_class=UNKNOWN` → same `n=1` abort if approval exceeds `WRITE_POLL_MAX=45s`. Same disease. | `worker_loop.py:574` |
| 2.9 | `app.state.operation_router` is built in both S1 app paths → the new endpoint needs no new router wiring. | `http_adapter.py:80/234` |

---

## 3. Root cause (one sentence)

> The worker has no read-session poll-and-repeat path, so a `session_required` 202 is
> mis-handled as a malformed write-202 → `unknown` failure → `n=1` budget → instant abort
> before approval is possible. The write-approval timeout shares the same `unknown`-typing
> flaw.

---

## 4. Decided design (Triangle-converged)

| Decision | Resolution | One-line rationale |
|---|---|---|
| **(a) Poll surface** | **Option A** — new `GET /ops/sessions/self/poll`, dispatching the server-derived `session:<cid>` through `route_poll`. Write path untouched. | Smallest blast radius; domain-honest; surgical repair leaves the working write path alone. |
| **(a′) Option C** | Andock a tech-debt BL: unify MCP+HTTP poll onto one `route_poll`-over-HTTP surface. | The "single source of truth" end-state, but a separate refactor WP — not this repair. |
| **(b) Timeout typing** | New `FailureClass.APPROVAL_TIMEOUT`, `terminal_scope=task`, accurate remediation. | Only the `failure_class` drives the abort; mapping a timeout through rejected/denied would mislabel it `operator_rejected` (task-scope). Generic name serves both axes. |
| **(c) Write sibling** | **Fold in** — write-timeout repointed `UNKNOWN → APPROVAL_TIMEOUT`. | Same disease; one typed outcome hardens both poll paths. |
| **(d) Auth / Anti-IDOR** | Build `session:<authenticated_client_id>` **server-side**; never accept a client-supplied client_id/anchor. Gate: header → IP → `worker_authorized` (the *pattern* of `extract_and_validate_worker_self_read`, not the function — it is Hub-owner-bound). | Closes a privilege-escalation class by construction. |
| **(e) Poll-state HTTP** | All non-error poll outcomes → 200 with `outcome` in body; worker discriminates on `outcome`. | Keeps the poll endpoint's transport semantics clean. |

---

## 5. Worker-side behaviour (`EC/workerbee/`)

202 branch discriminates on body `status`:

* `pending_confirmation` → existing `_poll_for_write_approval(request_id, ...)` (unchanged path,
  but its timeout `failure_class` is repointed UNKNOWN → APPROVAL_TIMEOUT — §4c).
* `session_required` → new read-session poll-and-repeat:
  1. Poll `GET /ops/sessions/self/poll` (worker sends only its authenticated id header; the
     **server** derives the anchor). Constants: `READ_SESSION_POLL_INTERVAL=5`,
     `READ_SESSION_POLL_MAX=180` (§8). Tolerate up to `READ_SESSION_POLL_MAX_SERVER_ERRORS=3`
     consecutive poll-endpoint 5xx before failing fast (mirrors the write poll) — a transient
     503 on the *poll endpoint* must not kill the task before the window elapses.
  2. On `approved` → **repeat the original tool call once, bounded** via a single-shot path
     (`allow_session_poll=False` / `_execute_tool_call_once()`):
     - The re-issue runs through normal error handling. A transient failure on the re-issued
       read (network glitch) returns a normal `s1_unavailable`/`tool_timeout` result to the
       loop, where the **transient budget (n=3) + retry** applies as usual — the flow does NOT
       crash and is NOT swallowed by the approval branch.
     - The single-shot bound disables only re-entry into a **new session-poll window**: if the
       bounded re-issue itself returns `session_required` again (store race / instant
       re-expiry), surface the §8 `APPROVAL_TIMEOUT` outcome — never recurse.
  3. `denied` / `rejected` / `expired` → existing reject/denied envelope semantics (these ARE
     governance decisions).
  4. Still `session_required` past `READ_SESSION_POLL_MAX` → `APPROVAL_TIMEOUT`
     (non-`unknown`, non-budget-1, task-terminal with an accurate "approval not granted within
     {N}s; re-run after approving" remediation).

---

## 6. S1-side behaviour (`EC/file_service/adapters/`)

**Endpoint:** `GET /ops/sessions/self/poll` on the `/ops/sessions/*` router, dispatching
`request.app.state.operation_router.route_poll(authenticated_cid, "session:"+authenticated_cid)`.

**Auth:** header → IP binding → `worker_authorized` capability; anchor is server-derived from
the authenticated id (no body params). This is a worker-self-read exception under a prefix that
is otherwise operator-management — **document it explicitly in tests + the S1 factsheet**.

**Wire mapper (new — none exists):** add `routed_poll_to_http()` (or endpoint-local) mapping
`RoutedPollResult` → (status, body):

| poll outcome | HTTP | body |
|---|---|---|
| `approved` | 200 | `outcome`, `meta.repeat_original_call`, `meta.approved_at` |
| `session_required` (pending) | 200 | `outcome`, `meta.requested_at`/`reason` |
| `denied` / `rejected` / `expired` | 200 | `outcome` (+ reason) — governance decision, not a transport error |
| `error` / `ownership_violation` | 403 | opaque (Anti-IDOR: foreign == unknown) |
| `error` / `s1_unavailable` | 503 | transient (worker applies its server-error tolerance) |

---

## 7. New failure class + policy + projections

* `FailureClass.APPROVAL_TIMEOUT = "approval_timeout"` in `contracts/tool_failure_contract.py`.
* Projections: `canonical_outcome("approval_timeout") → error`;
  `canonical_terminal_scope("approval_timeout") → task` (first cut — see §8 trade-off).
  *(Adding it as a task-scoped class means `loop_control._parse_and_validate` does NOT require a
  `failure_class_actions` entry — completeness only mandates non-task classes. Confirm during
  implementation whether a task-scoped class is intended, or whether a budgeted non-task class
  with a generous N is preferred; the projection choice drives the policy obligation.)*
* If non-task: a `worker_policy.yaml` action is mandatory (completeness guard fails loudly
  otherwise).

---

## 8. Poll constants (the Triangle's explicit question) + the task-scope trade-off

| Constant | Value | Rationale |
|---|---|---|
| `READ_SESSION_POLL_INTERVAL` | 5 s | Resume within ~5 s of approval; matches write responsiveness. |
| `READ_SESSION_POLL_MAX` | 180 s | Realistic human window (read notification → open UI → grasp context → click), generous vs the 45 s write window, while bounding the synchronous worker-thread block. 300 s is the upper option; it is one config knob. |
| `READ_SESSION_POLL_MAX_SERVER_ERRORS` | 3 | Consecutive poll-endpoint 5xx tolerated before fail-fast (Gemini's 503 point). |

**Task-scope trade-off (acknowledged):** with `terminal_scope=task`, a window-timeout ends the
whole task — so the window must be generous (hence 180 s, not 45 s). Accepted for the first cut
in a single-operator dev environment. The synchronous block (up to 180 s per pending approval,
one task per worker) is a known σ-pivot trade-off; if multi-task worker contention becomes real,
andock an async-poll redesign. A later `terminal_scope=none` variant (let a subsequent turn wait
again) is the fallback if approvals routinely outlast the window.

---

## 9. Affected files (option A)

* **S1:** `adapters/http_endpoints_ops_sessions.py` (new `self/poll` endpoint); `routed_poll_to_http()`
  in `adapters/http_common.py` (or endpoint-local); a response DTO in `dtos/ui/sessions.py`;
  factsheet note (worker-self exception).
* **Worker:** `worker_loop.py` (202 `status` discrimination; read-session poll-and-repeat;
  constants; server-error tolerance; bounded single-shot re-issue; **write-timeout failure_class
  swap**); `result_envelope.py` (typed timeout outcome / optional diagnostic `ToolErrorType`).
* **Taxonomy/policy:** `contracts/tool_failure_contract.py` (member + projections); if non-task,
  `MK/policies/worker_policy.yaml`.
* **Tests** both sides; factsheet update.

---

## 10. Test matrix (catches the Suite-blind class directly)

1. `202 session_required → poll pending → approved → original read repeated → 200 success`.
2. `poll stays pending past READ_SESSION_POLL_MAX → APPROVAL_TIMEOUT` (assert failure_class is
   `approval_timeout`, NOT `unknown`, NOT `operator_rejected`; not an `unknown` hard-abort).
3. `denied` / `expired` poll outcomes → correct terminal envelopes.
4. **Regression:** `pending_confirmation` (write) still takes the unchanged write path.
5. **Bounded re-issue:** a second `session_required` after `approved` does NOT recurse into a
   nested poll window → `APPROVAL_TIMEOUT`.
6. **Race-after-approval (Gemini):** `approved` → re-issue hits a transient (`s1_unavailable`) →
   result flows to the loop, transient budget/retry applies, NO crash, NO swallow.
7. **Auth / Anti-IDOR (ChatGPT):** a foreign/forged `client_id` or anchor in the request is
   ignored — the endpoint polls only `session:<authenticated_cid>`; non-`worker_authorized`
   caller → 403.
8. **Write fold-in:** write-approval timeout now yields `approval_timeout`, not `UNKNOWN`.
9. **Poll-endpoint 503 tolerance:** ≤3 consecutive poll 5xx are tolerated within the window;
   the 4th fails fast.

**Live smoke (merge gate):** the original failing read-approval now waits, gets approved
out-of-band, and proceeds to 200.

---

## 11. AP breakdown (proposed — each independently suite-green)

* **AP-0 (done)** — base hygiene on `feature/bl-064`: the Error-2 502-routing fix is committed +
  pushed (suite 2021). Premature BL-064 close-docs handled **Way B** — a minimal "in-repair, not
  merged" breadcrumb in master.md §6 now; the full truthful rewrite (BL-064 + this repair, real
  `--no-ff` merge) happens at AP-last, not as un-close/re-close churn.
* **AP-1** — `APPROVAL_TIMEOUT` taxonomy + projections (+ policy if non-task) **and** repoint the
  existing write-timeout `UNKNOWN → APPROVAL_TIMEOUT`. The write repoint is the class's first
  live consumer (σ-pivot satisfied in-AP); this AP independently fixes the write hard-abort.
* **AP-2** — S1 `GET /ops/sessions/self/poll` + `routed_poll_to_http` + DTO + worker-auth
  (server-derived anchor) + factsheet note. Tests incl. auth/Anti-IDOR (matrix #7).
* **AP-3** — worker 202 `status` discrimination + read-session poll-and-repeat (constants,
  server-error tolerance, bounded re-issue) + read-timeout via `APPROVAL_TIMEOUT`. Tests:
  full matrix #1–6, #9.
* **AP-last** — docs (master.md truthful close, factsheets), 4b/4c confirmation, `--no-ff` merge
  + tag, handoff. Also lands the deferred BL-064 close-doc correction (Way B).

---

## 12. Lifecycle 4b / 4c check (drafted; formal pass at persist time)

* **Coding Invariant #4 (No Cross-Domain Shortcuts):** the worker→S1 call is a service-boundary
  HTTP call; the S1 endpoint dispatching to M²'s `OperationRouter` reuses the **existing**
  pattern (the S1 http_adapter already routes read/write through `app.state.operation_router`).
  No new shortcut.
* **Governance Process:** touches approval/trust/workspace boundary — the design *reinforces* it:
  server-derived anchor (Anti-IDOR by construction), `worker_authorized` capability gate, reuse
  of `route_poll`'s existing owner-check. No UI-as-authority or DTO-boundary violation (the poll
  result is a typed wire body).
* **No dead code:** the write-timeout repoint removes the `UNKNOWN` use in the same AP that
  introduces the class.

---

## 13. Sequencing + out-of-scope

The read-session gap is a pre-existing BL-075 finding (already in `master`), but the repair is
delivered **on `feature/bl-064`**, not on a fresh branch off `master`. Rationale (operator
decision): `feature/bl-064` already carries its own breakage (the AP-3 502-routing regression,
now fixed) and prematurely-written close-docs. Rather than merge a known-broken branch and *then*
branch off `master`, the branch is brought to a clean, mergeable state — the BL-064 cleanup
**and** this BL-075 repair land together, so the eventual single `--no-ff` merge carries a branch
with no known defects. Commits stay scoped (`fix(...)`/`feat(...): ... (BL-075)` vs the BL-064
cleanup commits) so the history still tells which change belongs to which finding.

> Out of scope: the secondary vLLM 400 (`max_tokens` vs context window) from the failing chat —
> a separate config matter, only a precondition for the live smoke reaching the read.
