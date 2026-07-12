# BL-103 — Reload-Survivable Chat Execution

**Version:** v1.0 (APPROVED — Triangle r1+r2 integrated; 4b Coding-Invariants + 4c Governance-Process checks applied 2026-07-09) | **Branch:** `feature/bl-103-reload-survivable-execution`

---

## 1. Premises

AI-for-AI, token-efficient. Cold-start contract: a zero-memory chat implements from this doc alone — IST frozen here, decisions closed here. Scope renegotiable. No Risks/Fallback sections; concrete safeguards live in the relevant AP.

## 2. Context

A hard UI reload mid-generation loses the LLM answer irrecoverably. The server **always finishes the work** (worker rail is uncancellable sync), so the answer exists server-side but has no home — BL-103 is a **capture + rehydrate** problem, not a cancellation problem. Genesis: BL-073 AP-3 smoke findings F-5/F-6. Justification Gate: strong YES on Q4 (demonstrated problem, traced to line level).

**BL-104 is a hard prerequisite** (Triangle r1, both reviewers): with M2's event loop blocked up to 900s per worker run, the rehydrate GET dies in browser/Caddy 504 territory (30–60s) long before completion — smoke case (a) is unpassable without it. BL-104 rides this branch as AP-0.5; no separate concept (mechanical fix, Triangle-covered here; ceiling: a broader sync-call landscape spins off as own BL).

## 3. IST (frozen, 2026-07-09 — code wins if drifted)

### 3.1 Delivery today
- Only channel: awaited `M2Client.execute()` fetch (`ui/js/services/api-client.js:31`, `m2-client.js:74`). No SSE/WS/poll.
- User turn → localStorage on send (`chat-view.js:423`); assistant turn only AFTER arrival (`chat-view.js:487`). Key: `gepetto.chat.unified`, global, NOT slot-scoped (`chat-panel.js:36`), shape `{messages:[{role,content}], timestamp}` (`chat-panel.js:164-193`).
- Server has no result store; worker explicitly non-persistent (`workerbee/loop_control.py:162`). No disconnect detection anywhere (grep `is_disconnected|CancelledError` → 0 matches).

### 3.2 Execute path completion points
- M2 receipt: `M2/service.py:347 execute()`. Worker result-as-value `:466`; chat `:490`; ollama `:378`. Write-backs `:485/:504/:393`; error JSONResponses `:481/:499/:389/:508`.
- Worker rail is **fully synchronous**: blocking `httpx.post` (`M2/flow/execution_router.py:213`) without await (`service.py:466`) — blocks M2's event loop up to 900s (= **BL-104**, fixed here as AP-0.5). Chat rail has an await point (`execution_router.py:306`).
- Chat normalize funnel (heavy + ollama): `execution_router.py:245 normalize_s2_response()`.
- Terminal outcomes: worker success + 9 failure classes all funnel through `make_worker_result` (`result_envelope.py:422`) and return HTTP 200 discriminated by `termination`; timeouts 504 (`execution_router.py:226/:318/:375`); unhandled 500/502.

### 3.3 Correlation id (blocking prereq)
- UI generates UUIDv4, sends **header-only** (`api-client.js:16,39-49`); `M2Client.execute()` never puts it in the body (`m2-client.js:66-72`). M2 reads **body-only** `req.correlation_id` (`service.py:248,361`) → UI id silently dropped; M2 mints `corr-<12hex>` (`service.py:361`). **No shared key UI↔server exists today.**
- Downstream propagation works: M2→S5 in `/run` body (`execution_router.py:196-201`), echoed in `WorkerResult.correlation_id` (`result_envelope.py:407`); M2→S2 in-process, stamped by normalize (`execution_router.py:263-269`). Returned in every execute DTO (`execute.py:86,134,184`). Never persisted; request-scoped.
- Fork set (BL-063 territory, NOT ours): `correlation_id` (2 formats), `request_id`, `trace_ref`, `task_id`.

### 3.4 Store landscape
- M2 owns no DB. governance.db = MK (misfit); registry.db = EC/S0 (misfit).
- Proven precedent: **confirmation-hub pending store** — M2-flow-owned code, table in **access.db**, TTL via `expires_at` + `expire_overdue()` with RETURNING (`M2/flow/stores/sqlite_pending_store.py:24-43`). Migrations: `python -m Gepetto.persistence`, linear `NNN_<desc>.sql`, no down-migrations, `connect_read/connect_write`.

### 3.5 Result payload at UI boundary
- Worker: `ExecuteWorkerResultDTO` (`M2/dtos/ui/execute.py:71-118`, built `service.py:485`) — `kind:"worker"`, `final_answer`, `termination` (UI discriminator), `model_id`, `correlation_id`, `error`, `diagnostics` (tool_call_log, think_blocks = raw CoT, counters).
- Chat: `ExecuteChatResultDTO` (`execute.py:121-149`, built `service.py:393/504`) — `kind:"chat"`, `content`, `model`, `runtime`, `tokens`, `correlation_id`, `context_trimmed`, `messages_dropped`. Text-only.
- Sensitivity: `tool_call_log[].arguments` may carry file paths + content (`worker_loop.py:1204`); `think_blocks` = raw CoT. No secrets/API keys flow through (tokens = counts only).

### 3.6 UI rehydrate surface
- Hook: `ChatView.activate()` (`chat-view.js:108`), reached via `ServiceHub.switchToPanel → panel.activate()` (`service-hub.js:123`, `chat-panel.js:112`). Exactly the BL-073 RuntimeStatusStore pattern (activate-time one-shot, paired deactivate).
- Indicator (F-6 local half, shipped): `showWorkerLoading()` (`chat-view-worker.js:160-187`), cleared by `removeLoadingMessage()` (`chat-view-renderer.js:370`). Keys purely on local send state.
- Concurrency: no server-side execute guard; `isLoading` gate is per-tab (`chat-view.js:368`); one ChatPanel registered (slot `internal_2`), class slot-parameterized.

## 4. Design

### 4.1 Shape
Server-side **execution result store**, identity `(client_slot, correlation_id)` composite, row lifecycle `pending → completed`, TTL-expired. **Physical substrate: access.db** (existing persistence precedent). **Semantic owner: M2 Flow** — transient execution-capture state; TTL-bound, not audit, not Epoptis, not governance state. UI persists a per-slot pending id at send and rehydrates via one GET on `activate()`.

### 4.2 Flow

1. **Send:** UI puts its existing UUIDv4 into the execute **body** field `correlation_id` (fixes the header/body drop; M2's `or`-mint at `service.py:361` then accepts it unchanged — 0 LOC M2). UI writes `{slot: {correlation_id, ts}}` into localStorage key `gepetto.chat.pending`.
2. **Receipt (M2 `execute()`):** upsert row `status=pending` (client_slot, correlation_id, kind, created_at, expires_at). **Fail-open (D8):** insert failure logs ERROR, execute proceeds.
3. **Completion (M2-side, both rails):** worker — after `forward_to_s5` returns at `service.py:466`; chat — in/after `normalize_s2_response` (`execution_router.py:245`). Error terminals (504/502/500 JSONResponse paths) update → `completed` with error payload.
   **Hook ordering (binding for AP-3):** completion capture happens **before returning the HTTP response** where mechanically possible. Store update failures never prevent or delay the response — log ERROR, degrade reload recovery only (D8). Unhandled exceptions are wrapped at the `execute()` boundary and captured as `completed` error payload before re-raising/returning. Capture-before-response is exactly what makes the "response write dies at dead socket" case (the BL-103 crux) recoverable.
4. **Normal arrival:** UI renders as today, persists assistant message **with `correlation_id` field** (dedupe anchor, see step 5), clears its pending entry. **Backward compat (binding):** `correlation_id` on chat messages is optional; existing `{role, content}` messages remain valid; renderer and persistence ignore unknown/missing fields. Server row dies by TTL (no explicit DELETE — GET idempotent).
5. **Reload:** `ChatView.activate()` finds pending entry → `GET /ui/execute/result/{correlation_id}` (slot-scoped).
   - `pending` → re-show worker indicator (reuse F-6 machinery) + re-poll under the **poll contract**: interval 2s; UI-side max duration **5 min**, additionally validated against the pending entry's `ts` (`now - ts > 5 min` → treat as expired even if server says pending — covers M2-crash zombie rows). *Governance note: this is a deliberate, justified deviation from R1.2.6 (UI re-deriving state locally) — in the M2-crash case the server's `pending` row is precisely the untrustworthy source; the local `ts` cap is the only zombie guard available.* Abort on `deactivate()`; single-flight (no parallel rehydrate poll).
   - `completed` → **dedupe check first**: if a message with this `correlation_id` already exists in `gepetto.chat.unified`, render nothing, clear pending. Else render + persist (with `correlation_id`) + clear pending — **pending cleared only after successful persistence**.
   - `expired` → clear pending, system line **"Result expired (1h TTL)"**.
   - `unknown` → clear pending, system line **"Result unavailable or expired"** (softer wording — covers the rare D8 fail-open case where the pending insert failed but the run succeeded; a hard "expired" 10s after send would smell like a system fault).
   - GET read failure → clear pending after one retry, system line, never loop.
   **System-line semantics (binding, resolves the AP-4 audit tension):** BL-103 requires the expired/rehydrate-failed system line to be **visible in the current session only**. Persistence across later reloads is NOT required — unless the AP-4 audit shows existing chat history already persists system lines mechanically, in which case follow the existing mechanism. The audit stays an audit, not a hidden requirement.

### 4.3 Persisted payload = render subset ONLY
`kind`, `termination`, `final_answer`/`content`, `model_id`/`model`, `correlation_id`, `error`. **NOT persisted:** `diagnostics` (tool_call_log, think_blocks, counters), `tokens`. Rationale: nothing lands in the store that doesn't already land in localStorage → retention collapses to a short TTL (default **1h**), no MK policy surface, secret-audit of tool args becomes moot for this BL.

**Known Degradation (accepted, documented for AP-6 smoke):** a rehydrated turn renders `final_answer` only — no CoT/tool-call expansion. This is **consistent with existing behavior**: `gepetto.chat.unified` stores `{role, content}` only, so every reloaded turn already loses diagnostics rendering today. No new loss; not a smoke finding.

### 4.4 Store
New `M2/flow/stores/sqlite_result_store.py` mirroring `sqlite_pending_store.py` (expires_at, `expire_overdue()` RETURNING, connect_read/write; expire failures never request-blocking). One migration `NNN_execution_results.sql` in access.db chain:
`client_slot TEXT NOT NULL, correlation_id TEXT NOT NULL, kind TEXT, status TEXT, payload_json TEXT, created_at, expires_at, PRIMARY KEY (client_slot, correlation_id)` — composite identity (D9); `correlation_id` alone is never the storage identity.
- **Classification (R1.1.2/R1.1.7, by effect): Operational.** Sole writer: the M2-flow result-store class. NOT in curated baselines (transient, TTL-bound). UI pending map = advisory client-local cache; store row wins.
- **Idempotency (Invariant #8):** receipt write is an **upsert** on the composite key (`INSERT … ON CONFLICT(client_slot, correlation_id) DO UPDATE` → re-arm pending). Correlation id = dedup key; completion update idempotent (last-write-wins on same key); GET idempotent. Retried sends/executes never fail on PK conflict.
- **Timestamp discipline (binding for AP-2):** `created_at`/`expires_at` are **UTC, ISO-8601 string format**, written and compared with one consistent mechanism — match the confirmation-hub precedent exactly (`sqlite_pending_store.py`). No naive `datetime.now()` local-time writes; mixed timezone logic makes rows expire instantly or never.
- **Observability (Invariant #3):** capture degradation is observable via ERROR logs (insert/update/read failures, D8); the GET endpoint itself is the status surface. `NEEDS-EPOPTIS-CONTRACT` for structured events.
- **Lifecycle (R1.4.4):** store class + GET endpoint + UI rehydrate logic = **Productive** from AP-3/AP-4 (named consumer ships in the same WP — σ-pivot satisfied). Migration = **one-shot-completed** at apply.

### 4.5 GET endpoint
`GET /ui/execute/result/{correlation_id}` on M2. **Amendment (AP-3 Phase-1 finding, operator-ratified):** the assumed "existing client-resolution gate" does not exist on M2's UI rail — `execute()` receives no caller identity. Slot is therefore **client-asserted**: additive `ExecuteRequest.client_slot: str = ""` (capture key) + GET query param `?client_slot=` (read key); the UI sends its ChatPanel-bound slot (AP-4). Anti-IDOR consequently reduces to knowledge of BOTH slot AND correlation UUID — acceptable because the M2 UI rail is consumed only by the local Workbench via Caddy; external clients are fenced at the S1/MCP projection and never reach M2 REST. Server-side slot resolution on this rail = **owned by BL-063** (scope expanded to "Correlation & Caller-Identity Discipline", operator ruling 2026-07-09). **Deviation NARROWED by BL-063 (closed 2026-07-12, tag `bl-063-trace-context`):** both UI rails are now server-authenticated fail-closed (caller gate: origin/binding validation + slot roster validation, typed 403s) — the residual is that the roster-validated slot remains client-selected routing data; caller-to-slot BINDING stays open, owner **BL-107 "UI Caller Principals"** (dependency: native Gepetto UI). Composite identity (D9) unchanged. Anti-IDOR: asserted slot must match row's `client_slot`. Response: `{status: pending|completed|expired|unknown, result?: <render subset>}` — `expired` = row present but past `expires_at`. **`unknown` deliberately collapses absent, expired-deleted, and foreign-slot rows into one indistinguishable answer to prevent correlation-id probing (D9). Executors must NOT "improve" this into differentiated errors.**

## 5. Decisions (closed — do not reopen)

| # | Decision | Rationale |
|---|----------|-----------|
| D1 | Correlation prereq = UI sends id in body; **no format unification** | 5-LOC fix; format (UUIDv4 vs corr-hex) stays BL-063; andock note there: /execute now carries client-supplied UUIDs |
| D2 | Store: **physical substrate access.db** (persistence precedent), **semantic owner M2 Flow** (transient execution-capture, TTL-bound — not audit/Epoptis/governance); classified **Operational** (by effect, R1.1.7) | Copies proven pending-store constellation; no new DB; substrate≠owner wording prevents "S1 owns chat results" misreads (Triangle r1) |
| D3 | Capture hooks live in **M2**, not S5 | S5 writing an M2-flow store = new cross-domain write path. Cost: M2↔S5 transport-loss edge NOT captured — accepted, localhost-sync |
| D4 | Persist render subset only, TTL 1h | Kills retention-policy question + governance surface (§4.3); Known Degradation documented |
| D5 | Pending state = row at receipt (pending→completed), receipt write = upsert on composite key | Clean 4-state GET; write-on-completion-only can't distinguish in-flight from expired; upsert = retry-safe (Invariant #8) |
| D6 | UI pending = per-slot **map** `gepetto.chat.pending`; persisted assistant messages carry **optional** `correlation_id` (old `{role,content}` messages stay valid; unknown fields ignored) | Map: fixes future multi-slot collision. correlation_id: dedupe anchor, backward-compatible schema extension (Triangle r2). Cross-tab same-slot race accepted (solo operator), noted not mechanized |
| D7 | **BL-104 is prerequisite, runs as AP-0.5 on this branch** (async decoupling of the S5 hop via `asyncio.to_thread`) — before AP-3/AP-4; no separate BL-104 concept | Without it the rehydrate GET dies in browser/Caddy 504 (30–60s) during worker runs; smoke case (a) unpassable (Triangle r1, both). `to_thread` over AsyncClient: smaller blast radius, sync call untouched inside |
| D8 | **Store failure policy: fail-open for execute.** Capture insert/update/read failures never block/delay the primary execute response; ERROR log, degrade reload recovery only | The mechanism for not losing answers must never itself lose answers (Triangle r1) |
| D9 | **Result identity = composite `(client_slot, correlation_id)`** at PK level; GET's `unknown` deliberately indistinguishable across absent/expired-deleted/foreign-slot (anti-probing) | Data model carries the anti-IDOR scope, not only the handler (Triangle r1); probing resistance pinned so no executor "helpfully" differentiates it (Triangle r2) |

## 6. Affected files

| File | Change |
|------|--------|
| `M2/flow/execution_router.py` | **AP-0.5:** `asyncio.to_thread` around blocking S5 post; **thread-safety check:** how is the sync `httpx` client instantiated — if global/shared, either instantiate a fresh `httpx.Client()` inside the threaded function or verify thread-safe config (Triangle r2); micro-IST grep for further sync httpx in M2 async paths; chat-rail completion touchpoint (~10 LOC) |
| `EC/ui/js/services/m2-client.js` | body `correlation_id` (~5 LOC) |
| `EC/ui/js/panels/chat-panel.js` / `chat-view.js` / `chat-view-worker.js` | pending map, activate-rehydrate + poll contract, dedupe, indicator reuse, system lines per §4.2/5 (~80–140 LOC) |
| `M2/flow/stores/sqlite_result_store.py` | NEW (~120 LOC, upsert + UTC ISO-8601 per §4.4) |
| `Gepetto/persistence/migrations/access/NNN_execution_results.sql` | NEW |
| `M2/service.py` | pending upsert + completion updates + exception wrapper + GET route (~70 LOC) |
| `M2/dtos/ui/execute.py` | result-GET DTO, 4-status enum (~30 LOC) |

## 7. Work packages

| AP | Scope | Gate |
|----|-------|------|
| AP-0 | Branch | — |
| AP-0.5 | **BL-104:** S5 hop → `asyncio.to_thread` incl. httpx thread-safety check (§6); micro-IST grep M2 async paths for further sync httpx calls, fix in-scope ones. **Live smoke (sharpened, Triangle r2):** during an active worker run, (i) a parallel `/health` is answered AND (ii) a parallel `GET /ui/execute/result/{id}` returns `pending` — health alone proves M2 breathes, not that the rehydrate path breathes. *(ii) lands with AP-3; run (i) here, re-run both at AP-3 close* | full suite + live smoke |
| AP-1 | Correlation body fix + test asserting M2 receives the UI UUID unchanged (pin: Pydantic field accepts UUIDv4 strings, no 422) | full suite |
| AP-2 | Result store + migration + TTL tests (composite PK, upsert re-arm, expire_overdue non-blocking, **UTC ISO-8601 timestamp round-trip test**) | full suite |
| AP-3 | M2 hooks per §4.2/3 ordering (pending upsert, both completion rails, error terminals, exception wrapper, fail-open paths tested) + GET endpoint (anti-IDOR + 4-status tests) + AP-0.5 smoke (ii) | full suite |
| AP-4 | UI: pending map, activate-rehydrate + poll contract, dedupe, indicator, system lines (`expired` vs `unknown` wording §4.2/5, current-session visibility only). **Plus audit (read-only):** do system/error lines persist in `gepetto.chat.unified` or vanish on reload? **Fence:** audit is read-only; a fix only if ≤20 LOC AND directly affects BL-103-visible rehydrate messages — else AP-5 finding/backlog | full suite + manual smoke |
| AP-5 | Findings collector (grab-bag) | full suite |
| AP-6 | Live smoke (§8) → docs (master.md §6, BacklogMaster: close BL-103 + BL-104; ~~andock note to BL-063~~ **done early 2026-07-09**, incl. the §4.5 client-asserted-slot finding) → merge `--no-ff` + tag | all pass |

## 8. Testing

Unit/integration per AP (store TTL, 4-status GET, anti-IDOR, composite-PK, upsert re-arm, UTC timestamp round-trip, hook coverage incl. 504/502 terminals, fail-open on forced store errors). **Live smoke (merge gate):** (a) reload mid-worker-run → indicator restored → answer appears + persists (**requires AP-0.5**); (b) reload mid-chat-run → same; (c) reload after completion → answer rendered exactly once (dedupe); (d) TTL/ts expiry → correct system line, pending cleared; (e) second client GET on foreign correlation → `unknown`; (f) during worker run: parallel `/health` answered AND parallel rehydrate GET returns `pending` (BL-104, sharpened); (g) forced store failure (rename table) → execute still delivers, ERROR logged, later reload shows "Result unavailable or expired".

## 9. Deferred (deliberately, no BL unless noted)

- Starlette cancel-on-disconnect on S2 await path (runtime question; moot for capture design).
- Secret audit of per-tool `arguments` (moot under D4).
- Correlation format unification + trace_ref/task_id fork → **BL-063** (andock note placed 2026-07-09, incl. §4.5 client-asserted-slot finding).
- Cross-tab same-slot pending race (D6).
- CoT/tool-trace rendering on rehydrated turns (Known Degradation §4.3 — consistent with existing reload behavior; a future "persist diagnostics" BL would need the deferred secret audit first).

## 10. Handoff (cold-start contract)

**STATUS: CLOSED — merged 2026-07-09 (v2.1.0), together with BL-104 (AP-0.5 on this branch).** Smoke record: (a) reload mid-worker-run — PASS; (b) error-terminal rehydrate — PASS via runtime-stop path (llm_error captured + rendered; finish_length additionally live-proven server-side in AP-3 smoke); (d) dedupe after completion — PASS; (e) foreign-slot `unknown` — PASS; (f) parallel GET `pending` during live worker run — PASS; (c) TTL expiry + (g) forced store failure — test-covered, not operator-run (deliberate). Smoke finding **F-A** fixed on branch: `showWorkerLoading` made idempotent (duplicate indicator + orphaned interval on deactivate/activate during pending). Post-close deferrals: reload-fest `kind` color + real elapsed via `created_at` in GET = UI cosmetics, andock candidates for a future UI BL; identity/format → BL-063 (note placed).

Decided: D1–D9 (§5) + §4.5 amendment (client-asserted slot). **Triangle status: APPROVED** (r1 blockers → v0.2; r2 refinements → v0.3; 4b/4c adjustments → v1.0: upsert idempotency, Operational classification, R1.2.6 deviation note, observability + lifecycle declarations). Frozen: IST §3 (re-verify only line numbers, not substance). Open: none for design. Next: AP-0 (branch) → AP-0.5 (BL-104). Baseline: 2786. References: `Finished/BL-073_Concept_RuntimeStatusStore.md` (UI store pattern), `M2/flow/stores/sqlite_pending_store.py` (store template), BacklogMaster BL-103/BL-104/BL-063 cards.
