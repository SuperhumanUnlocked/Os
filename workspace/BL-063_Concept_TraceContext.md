# BL-063 — Trace Context & Caller-Identity Discipline — Concept

**Version:** v0.5 · **Date:** 2026-07-12
**Status:** CLOSED 2026-07-12 — AP-0..8 complete, live smoke S1-S7 PASS, legacy retired (closure proofs green), merged `--no-ff` + tag `bl-063-trace-context`
**Reviewers:** ChatGPT + Gemini · **Executor:** Claude Code

## Premises (read first)

- **AI-for-AI.** Token-efficient, extremely precise. No prose for human auditors.
- **Delegation model.** Chat = PM/architect/reviewer; implementation APs delegated to Claude Code via Work Orders (§10). Chat reviews diffs, Mirko commits.
- **Artifact lifecycle.** Editable chat artifact until final approval + all open questions closed; only then persisted to `workspace/`. WOs never enter the repo.
- **Cold-start contract.** A zero-memory chat implements from this document alone. Frozen IST in §2; closed decisions in §4. AP-local live verification before edits remains mandatory.
- **Operating constraints.** No liveness constraint on the feature branch: an AP may temporarily break a UI rail; a later AP repairs it. Golden-Path suite green per AP stays the commit gate.
- **Scope is renegotiable.** §8 deferrals reopen on new evidence only.
- **Primary framing.** BL-063 = Trace Context Foundation. Not Epoptis, not conversation memory, not packetization, not cancellation, not the future native-UI identity model.
- **Critical distinction.** `correlation_id` identifies one technical execution request. Never a conversation, turn, message, packet, agent-run, HTTP-request, or tool-call identity.
- **Scope classification (explicit).** The caller half is a deliberate **scope reduction** against the original BacklogMaster goal ("server-resolved caller slot"): BL-063 delivers rail authentication + roster-validated slot routing; **caller-to-slot binding remains unresolved** and its ownership transferred to **BL-107 "UI Caller Principals"** (created in BacklogMaster 2026-07-12, pre-approval; dependency: native Gepetto UI). Title/goal/handoff nowhere claim the caller-identity deviation is closed — it is narrowed and re-documented.
- **Provenance:** v0.4 = v0.3 + ChatGPT corrections (scope classification, header semantics, AP-2 σ-Pivot, legacy closure, baseline, schema comment, device-agent reframe, OTel wording, vocabulary softening) + Gemini polish (TTL trap, breach-capture criterion, client-log echo). Operator verdicts 2026-07-12: UUIDv4, hard reject, rail gate + roster (no browser tokens).

**Glossary:** S1 = file/access service (EC). M² = flow/governance router. MK = governance DB/policy. Rail gate = fail-closed server-side authentication of M²'s UI execution/result endpoints (S1 discipline). Roster = governed client-slot set in MK state. Reserved roles = §3.6 future-provenance semantics, implemented nowhere in this BL.

---

## 1. Context

BL-063 owns two halves. **Correlation:** one prompt today flows UI → M² → S5/S2 with three independent ID generators, two formats (UUIDv4 body + `corr-<12hex>` mints), and an unreconciled second carrier (independent per-request UI header). Goal: exactly one canonical ID per execution, one generation point, checked propagation, broken contracts loudly visible. **Caller identity (reduced scope, see Premises):** M²'s UI rails have zero server-side caller resolution — `client_slot` is taken verbatim (deviation BL-103 §4.5). BL-063 authenticates the rail fail-closed and validates the asserted slot against the roster; the slot stays a client-selected routing key. Caller-to-slot binding → BL "UI Caller Principals" (native-UI dependency; interim browser Workbench is a replaceable experiment surface, per-slot principal identity is designed against the native app's process-anchor capabilities).

Strategic backdrop (requirement, not scope): future reconstructable prompt provenance (conversation → turn → message → packet → agent-run → assembly). BL-063 lays the bottom layer and keeps `correlation_id` free of those roles (§3.6); it builds none of them. First productive correlation consumer exists since BL-103 (Result Store key).

**In scope:** canonical UUIDv4 format + single generation point; one authoritative request carrier per hop + mismatch hard-fail; removal of all fallback mints and of the UI's auto-generated correlation header (system-wide); M² rail gate + slot roster validation; Result Store contract preservation; response echo + terminal logs; in-BL legacy retirement; reserved provenance roles (docs only).

---

## 2. IST — frozen ground truth (Codex read-only report 2026-07-11 + BL-029/BL-097 deltas; do not re-scan)

- **2.1 Three generators, two formats.** UI generates UUIDv4 into `/execute` body (`EC/ui/js/services/m2-client.js:68-77`, `crypto.randomUUID()`). M² mints `corr-<12hex>` when body absent (`M2/service.py:447-448`); no format validation. S5 `WorkerTaskRequest` independently defaults to `corr-<12hex>` (`EC/workerbee/result_envelope.py:381-388`).
- **2.2 Unreconciled second carrier (CORRECTED at AP-2 Phase 1, 2026-07-12).** UI base client sends an independently generated `X-Correlation-Id` header on **every** request (`EC/ui/js/services/api-client.js:11-17`); on `/execute` header ≠ body by construction. M² reads only the body (`M2/service.py:423-434`). Original IST claimed no inbound consumer — **falsified by AP-2 grep**: two admin-rail consumers exist, both test-locked: **(a)** S2 `PUT /api/profiles/{id}` reads the inbound header, mints uuid4 fallback, echoes it, embeds it in 400 payloads (`EC/router/api/profiles.py:150,160,187,199,223,234,241`); UI `runtime-client.js:78` reads the echo into `err.correlationId`. **(b)** S1 `PUT /{slot_id}/workspace_root` reads it into the audit event (`EC/file_service/adapters/http_endpoints_ops_clients.py:205,259`). Tests: `test_api_profiles.py:555-605`, `test_workspace_root_per_client.py:701,715`. Resolution per D7 escape hatch (architect decision 2026-07-12): both rails migrate to **server-minted** `X-Request-ID` semantics (no client-supplied value — the auto-header was a fresh random per request, informationless); UI reads the renamed echo; audit keeps receiving a server-minted value. Executed in AP-2.
- **2.3 Existing propagation.** S2 propagates via `raw.setdefault("correlation_id", ...)` (`M2/flow/execution_router.py:245-268`) — a silent repair, not just transport. S5 result envelope already carries the request correlation back (`result_envelope.py:406-439`) alongside per-tool-call `trace_ref` (`toolcall-0001`, BL-075, closed).
- **2.4 Result Store (BL-103, load-bearing).** `access.db.execution_results`, composite PK `(client_slot, correlation_id)`, TEXT, pending→completed, **TTL 1h from completion — a row stuck in `pending` never completes and never expires** (`EC/file_service/migrations/005_execution_results.sql:20-28`; `M2/service.py:242-245`). Lookup composite-only (`M2/flow/stores/sqlite_result_store.py:212-225`). UI reload-rehydrate is **slot-keyed** (per-panel pending map + activate-poll). Anti-IDOR: absent and foreign rows return byte-identical `unknown` (tested `M2/tests/test_bl103_ap3_capture_hooks.py:235-242`). Re-arm of an existing pending key is supported (`test_sqlite_result_store.py:52-140`). Capture hooks exist on all route terminals incl. 5xx + exception wrapper (BL-103 AP-3).
- **2.5 Caller identity.** `/execute`: `ExecuteRequest.client_slot` client-asserted from frontend state, default `internal_2` (`M2/service.py:334-335,449`; `EC/ui/js/panels/chat-view.js:593-606`). Result-GET trusts query `client_slot` verbatim (`M2/service.py:633-652`). Strongest existing pattern: S1 gate — claimed client-id validated against governance.db bindings (internal: IP allowlist; external: process anchor), fail-closed typed 403 on every non-RESOLVED outcome (`EC/file_service/adapters/http_common.py:78-105`; `identity_resolver.py:106-112`). M²'s affected endpoints have no `Request` parameter; S1 pattern needs `request.state.client_ip` + MK-store handle (`http_common.py:87-95`).
- **2.6 Deployment facts (identity-relevant).** All Workbench panels share one browser, one host, one Caddy path (`/m2/*` on 8080). External clients are fenced at S1/MCP and never reach M² UI rails. **Consequence (3× independently confirmed): IP-based resolution can authenticate the rail but physically cannot distinguish panels/slots.** Unverified: whether M² sees the originating client IP behind Caddy (X-Forwarded-For) — AP-5 Phase A.
- **2.7 Existing IDs, scopes fixed.** `correlation_id` (execution), `client_slot` (panel routing), `session_id sess_<16hex>` (M² session manager, persisted, keyed by client_id — `M2/identity/session_manager.py:90-105`; not wired to UI caller resolution), approval `request_id req_<12hex>`, S1 `X-Request-ID http_<8hex>` (per HTTP request), S5 `task_id task-<12hex>`, `trace_ref` (tool call). `conversation_id`/`turn_id`/`message_id`/`run_id`: **zero occurrences.**
- **2.8 Test coverage relied on.** Body-UUID accept/echo + `corr-` mint fallback (`test_bl103_ap1_correlation_body.py:38-67` — mint test WILL be inverted by D6), capture hooks + poll statuses + anti-IDOR (`test_bl103_ap3_capture_hooks.py:120-242`), store key + TTL (`test_sqlite_result_store.py:52-193`), execute-contract correlation projection (`test_bl064_execute_contract.py:39-63,175-197`), S1 resolver + mismatch (`test_identity_resolver.py:87-176`, `test_http_adapter.py:377-403`), S5 correlation default (`test_result_envelope.py:399-410` — inverted by D6).
- **2.9 Staleness watch.** IST predates BL-097 decomposition + BL-029 absorption. AP-local re-verify before touching: `EC/workerbee/approval_polling.py` (owns `ACCESS_CLIENT_ID = "internal_2"`), `tool_executor.py`, `result_envelope.py`. Device agent lives at `EC/device_agents/` (own deploy/smoke via push channel) and is **not in the inference path** — chat traffic runs M² → S2 → runtime; agent calls are lifecycle operations (Target Architecture).
- **2.10 Concurrency shape.** The store PK supports N concurrent executions per slot (distinct correlation_ids); nothing in this design assumes or enforces a 1:1 mapping per panel. UI chat flow is effectively serial per panel today (loading state, single-flight poll), but that is behavior, not contract.

---

## 3. Design

### 3.1 Core statement

```text
G1 (Correlation): exactly one canonical correlation_id per logical
    execution — UUIDv4 (lowercase, 36-char hyphenated), generated once
    by the initiating UI operation, never regenerated or repaired
    downstream. Broken contract = visible failure, never silent mint.

G2 (Caller): M²'s UI execution/result rails are server-authenticated
    fail-closed (rail gate, S1 discipline); client_slot remains a
    client-selected, roster-validated routing key. Caller-to-slot
    binding remains unresolved and is owned by "UI Caller Principals".
```

No TraceContext object, no context fields without consumers. Implementation surface = `correlation_contract.py` + `caller_gate.py` (two files, two responsibilities, matching the separately mergeable halves).

**Lifecycle declarations (R1.4.4):** `correlation_contract.py` and `caller_gate.py` → Productive from their consumer AP (AP-3 / AP-5). Legacy result-GET read branch → **Deprecated-with-replacement at birth** (built AP-3, retirement trigger = AP-7 drain, guaranteed in-BL). Retired same-commit as replaced (DoD): M²/S5 mints, S2 `setdefault` repair, UI auto-header generator.

### 3.2 Canonical format & generation

UUIDv4 rationale over `corr-<12hex>`: shipped BL-103 contract (UI already generates it; tests + store rows exist) and 122 vs 48 bits of entropy (birthday bound ~16M IDs — relevant under the packet/agent-run vision). Prefix self-description stays with *local* IDs (`sess_`, `req_`, `task-`); logs name the field.

- Generated **once** by the initiating UI operation. Retry/poll/rehydrate of the same logical execution reuses the same UUID (store re-arm semantics, IST 2.4); a deliberate rerun is a new execution = new UUID.
- All fallback mints and silent repairs removed: M² `or corr-<12hex>`, S5 default, S2 `setdefault`.
- Legacy `corr-<12hex>`: read-boundary tolerance **within the branch lifetime only** — a **deliberately built branch at M²'s result-GET boundary (AP-3)**: legacy exact-read + warn-log (`legacy correlation format matched`); today's arbitrary TEXT lookup is NOT that branch. Retired unconditionally in AP-7 via the drain procedure (§6 detail block). Pending legacy rows do NOT self-clear (TTL runs from completion, IST 2.4) — the drain handles them explicitly.

### 3.3 Carrier rule & reconciliation

**One authoritative request carrier per hop.** Response headers and DTO fields may mirror the same ID — mirrors are not competing authority sources. Where a second inbound source could name the correlation: exact equality or hard reject — no winner, no normalization, no replacement.

| Hop | Authoritative carrier | Rule |
|---|---|---|
| UI → M² `/execute` | body `correlation_id` (typed contract, BL-103) | UI auto-header removed system-wide (below). A stray inbound `X-Correlation-Id`: exact match or `400 CORRELATION_MISMATCH` (cheap permanent invariant). |
| UI → M² result-GET | path `{correlation_id}` | No header requirement. Validation at the boundary (AP-3): canonical UUIDv4, or legacy `corr-<12hex>` → exact-read + warn-log (branch lifetime); any other malformed ID → `400 CORRELATION_INVALID`. Response echoes the ID. |
| M² → S5 / M² → S2 | existing body fields (typed contracts, IST 2.3) | Receiver validates **presence** (S5: presence-only — format enforcement stays at M²'s ingress boundary to avoid an EC→M2 contract-module import, AP-4 decision); M²-side hop (execution_router) validates canonical format via `correlation_contract`. Missing/invalid = internal contract breach (D6). |
| Responses (execute, result-GET) | — (mirrors) | `X-Correlation-Id` echo header + existing DTO field. UI logs the echoed header alongside fetch failures (manual-curl/log-join clarity). |
| Downstream responses to M² | envelope/DTO field | Value ≠ dispatched value = internal contract failure, logged under the **original** ID. |
| Future body-less hops (lifecycle ops, S5→S1 tool calls) | header | Deferred (§8); rule stated so follow-ups inherit it. |

**Header semantics unification (system-wide):** the UI base client stops auto-generating `X-Correlation-Id` **everywhere**, not just on the execute rail — otherwise the same header name keeps two meanings (execution root ID vs. per-HTTP-request marker), which a logger or later middleware cannot distinguish. AP-2 grep-verifies no consumer exists (IST 2.2), then deletes the mechanism. Should any endpoint genuinely need a per-request marker, it is named `X-Request-ID` (S1's existing convention). After BL-063, `X-Correlation-Id` has exactly one meaning wherever it appears: execution correlation.

### 3.4 Error posture — hard reject (operator verdict)

| Condition | Behavior |
|---|---|
| `/execute` correlation missing | `400 CORRELATION_REQUIRED` |
| Malformed / non-UUIDv4 new value | `400 CORRELATION_INVALID` |
| Stray header present ≠ body | `400 CORRELATION_MISMATCH` |
| Missing/invalid at internal boundary (M²→S5/S2) | receiver rejects; **M² intercepts the rejection and routes it through the existing capture hooks so the `execution_results` row goes completed/error — never eternal `pending`** (Gemini criterion, AP-4 acceptance) |
| Downstream answers with different ID | internal contract failure, original ID authoritative |
| Legacy row lookup (branch lifetime) | exact-read + warn-log, never converted |

Rationale: remint would repair nothing — the UI holds the ID as its pending-map/rehydrate key (IST 2.4); a silently reminted ID desynchronizes UI and store into undiagnosable eternal-pending, while a typed 400 surfaces the UI bug at its origin. Solo-operator deployment: UI and M² ship together, no public compatibility contract.

### 3.5 Caller identity — rail authentication + roster-validated routing (reduced scope)

```text
Claim contract (decided — Variante A): client_slot IS the claimed
governance client identifier. No independent rail principal exists
or is invented.

Layer 1 — Binding validation (fail-closed): the gate validates the
  claimed slot against the trusted request origin and that slot's
  active internal binding (S1 discipline: claim + transport evidence
  → RESOLVED | typed 403). Successful resolution authenticates the
  host-bound slot claim — not a panel principal, not a rail identity.
Layer 2 — Roster/status validation: claimed slot exists and is active
  in the governed roster (UI-permission flags where the roster
  distinguishes); unknown/inactive → 403 SLOT_UNKNOWN, before any
  store access.
```

**What this is and is not (ChatGPT formulation, adopted):** the rail is server-authenticated; `client_slot` remains a client-selected, roster-validated routing key. The flow is `client chooses slot → server verifies the slot exists/is active → server uses the chosen slot`. **Caller-to-slot binding remains unresolved** and is owned by "UI Caller Principals". The BL-103 §4.5 deviation is rewritten (narrowed), not closed: "authenticated rail + roster-validated routing key; caller-to-slot binding open, owner: UI Caller Principals."

**Anti-IDOR precision:** the byte-identical `unknown` collapse is preserved as a **store property** (absent ≡ foreign under the queried key). On this rail it is not a caller-isolation guarantee — a rail-authenticated caller can assert slot B; there is no server-bound caller against which B would be "foreign". Isolation at that level arrives with UI Caller Principals.

| Case | Result |
|---|---|
| Rail resolution fails (no binding / mismatch / IP untrusted) | typed 403, fail-closed |
| Governance store unreachable during gating | typed 403 + distinct marker `CALLER_GATE_STORE_UNAVAILABLE` |
| Rail OK, slot not in roster | `403 SLOT_UNKNOWN` before lookup |
| Rail OK, slot valid | proceed; lookup unchanged: absent ≡ foreign → byte-identical `unknown` |

Mechanics: narrow M²-local gate (`caller_gate.py`) — add `Request` to the two rails + resolver facade reading MK governance state. Mirror S1's discipline; no extraction, no second policy authority. Phase A of AP-5 verifies Caddy IP visibility (IST 2.6); forwarded headers accepted only from the trusted local Caddy peer.

**Why not per-slot tokens now (deliberate, 3-model-informed):** both blind designs chose session tokens and both conceded the same limits — the bootstrap slot claim stays client-asserted (once per session instead of per request) and same-origin panels share storage, so no inter-panel security boundary exists either way. Tokens buy contract hygiene, not security, at the price of lifecycle + a bootstrap-before-rehydrate handshake inside the sensitive BL-103 polling path — invested into the interim browser UI the operator will replace. The native app authenticates as a real process (process anchor); per-slot principal identity is designed against that, in **UI Caller Principals**.

**Result Store consequence (load-bearing):** key stays `(client_slot, correlation_id)` in shape **and semantics** (client-selected, roster-validated routing key). Collapsing the slot into rail identity would destroy BL-103 per-panel isolation + slot-keyed rehydrate. No migration, no rename, **no schema comment** (provenance in code violates the Comment Rule and is inert for existing DBs; the invariant lives in AP-1 characterization tests and this concept).

### 3.6 Reserved provenance roles (docs only, this section IS the reservation)

```text
conversation → turn → message
                └─ execution: correlation_id   ← BL-063 builds this layer
                     └─ trace_ref (tool call)  ← exists (BL-075)
                └─ packets → agent runs → assembly
```

Reserved as **semantic roles**, not field names: conversation, turn, message, packet, agent run, assembly, execution-tree parentage, entry classification. Fixed now: `correlation_id` never takes any of these roles. Everything else — exact field names, formats, stores, owners — is decided by each role's **first consumer** (σ-Pivot; pre-committing names would prejudice the future provenance architecture). No columns, no constants module, no DTO placeholders.

---

## 4. Decisions

Ratified. Flagged as most likely to be reopened in error: **D6** (hard reject — reversed *onto* this position via blind-design evidence; do not soften back), **D8** (reduced scope + no tokens — deliberate operator ruling tied to the native-UI plan; the reduction is classified, not hidden), **D9** (store semantics stay; "resolve the slot server-side" is the trap that kills panel isolation).

| # | Decision | Rationale |
|---|---|---|
| D1 | BL-063 = Trace Context Foundation; no tracing backend, no provenance stores. | Productive need only; Epoptis consumes later. |
| D2 | `correlation_id` = one technical execution request, immutable, generated once at the initiating UI operation. Same UUID on retry = same logical execution; rerun = new UUID. | Matches store re-arm semantics (IST 2.4). Rejected: per-service generation, M²-side generation. |
| D3 | Canonical format UUIDv4 (lowercase, hyphenated). | Shipped BL-103 contract; 122-bit vs 48-bit entropy under the packet vision. Rejected: `corr-<12hex>` canonical (migrates the working part to keep the fallback), new prefixed format. |
| D4 | All fallback mints and silent repairs removed (M², S5, S2 `setdefault`). | Fallback minting is the source of trace fragmentation; broken contracts must stay visible. |
| D5 | Legacy `corr-<12hex>` read-tolerated within the branch lifetime only; **AP-7 drain procedure retires rows + read branch + warn-log unconditionally in-BL.** Pending rows never self-clear (TTL from completion) — the drain owns them. | No ownerless post-merge residue; no conditional lifecycle state. |
| D6 | Hard reject error posture (§3.4); no remint anywhere. Downstream rejections traverse M² capture hooks → row completed/error, never eternal pending. | Remint desynchronizes UI pending-map from store key; 400 surfaces bugs at origin. Hook routing closes the pending-leak Gemini identified. |
| D7 | One authoritative request carrier per hop (§3.3); mirrors (response header, DTO) are not authorities. UI auto-header generator removed **system-wide**; `X-Correlation-Id` keeps exactly one meaning (execution correlation); per-request markers, where needed, are `X-Request-ID`. Stray inbound header on execute: equality-or-400. | Ends the dual semantics a trace foundation must not leave behind. Rejected: execute-rail-only removal (v0.3 — leaves one header name with two meanings), header-exclusive transport, `X-Gepetto-*`. |
| D8 | Caller half = rail gate (fail-closed) + roster validation; **deliberate scope reduction** — caller-to-slot binding unresolved, owner: **BL-107 "UI Caller Principals"** (created 2026-07-12 pre-approval; dependency native Gepetto UI). §4.5 deviation narrowed + rewritten, not closed. | IP cannot distinguish same-origin panels (IST 2.6, 3× confirmed); tokens add hygiene not security here and invest lifecycle into the interim UI. Native app brings process-anchor identity. |
| D9 | Result Store key `(client_slot, correlation_id)` unchanged in shape AND semantics. No migration, no rename, no schema comment — invariant lives in AP-1 tests + concept. | Collapsing to rail identity destroys BL-103 per-panel isolation + rehydrate. Comment Rule: no provenance in code; migration edits inert for existing DBs. |
| D10 | 403 ordering fixed: gate/roster failures loud (typed 403) before store access; within an authenticated rail, absent ≡ foreign stays byte-identical `unknown` — as a store property, not a caller-isolation claim. | Ordering is a decision, not AP freedom; claim precision per review. |
| D11 | Governance-store outage during gating → fail-closed 403 with distinct marker `CALLER_GATE_STORE_UNAVAILABLE`. | Tracing debugging must never chase DB timeouts. |
| D12 | S1 pattern mirrored M²-locally in `caller_gate.py`; correlation logic in `correlation_contract.py` — two files, two responsibilities. No extraction, no second policy authority. | Domain boundaries beat DRY; separately mergeable halves stay separate in code. |
| D13 | Reserved provenance **roles** docs-only; field names decided by first consumer. | σ-Pivot; avoids prejudicing future provenance architecture. |
| D14 | Deferred with andock notes: lifecycle-operation correlation (device agent is NOT in the inference path — lifecycle requests get own correlation_ids, not children of prompt correlation); S5 `ACCESS_CLIENT_ID` constant; OTel/`traceparent` mapping (tracing-backend BL — not used as rationale anywhere in this concept). | Correct path model per Target Architecture; foundation value is Windows-side. |
| D15 | Characterization lock before change (AP-1): store key, rehydrate contract, anti-IDOR byte-identity, envelope correlation, legacy exact-read frozen in tests. | Cheap insurance (SOL blind design). |
| D16 | Gate claim contract = Variante A: the asserted `client_slot` IS the claimed governance client identifier; the gate validates that claim against trusted origin + the slot's active internal binding. No independent rail principal is invented. | S1 is claim-first; a slot-independent "rail identity" has no defined server-side principal and would be fiction. Rejected: Variante B (independent Workbench-caller resolution — undefined mechanism). Executor gets a closed contract, not an architecture choice. |

---

## 5. Affected Files (preliminary; AP-local verification decides)

| File | Repo | Change | ~Lines |
|---|---|---|---:|
| `Gepetto/M2/service.py` | Main | `Request` on 2 rails; hard-reject validation; gate wiring; response echo; mint removal | ~110 |
| `Gepetto/M2/.../correlation_contract.py` (new) | Main | UUIDv4 validate, legacy detect+warn, typed errors | ~70 |
| `Gepetto/M2/.../caller_gate.py` (new) | Main | rail-gate facade reading MK governance state | ~70 |
| `Gepetto/M2/tests/` | Main | characterization locks; inverted mint tests; reject/gate/roster/ordering/echo/breach-capture tests | ~260 |
| `Gepetto/EC/ui/js/services/api-client.js` | Main | remove auto correlation header system-wide (post grep-verify) | ~25 |
| `Gepetto/EC/ui/js/services/m2-client.js` | Main | single-generation discipline; surface typed 400s; log echoed header on fetch failures | ~35 |
| `Gepetto/EC/workerbee/result_envelope.py` | Main | remove `corr-` default → presence validation (re-verify post-BL-097 first) | ~25 |
| `Gepetto/M2/flow/execution_router.py` | Main | `setdefault` repair → presence validation | ~15 |
| `workspace/Target_Architecture.md` | Main | §14 vocabulary alignment | ~20 |
| `workspace/BacklogMaster.md` + `workspace/master.md` | Main | pre-approval edits DONE 2026-07-12 (BL-107 card + BL-063 goal rewrite); at close: close card, §4.5 rewrite, andocks, baseline | ~60 |

---

## 6. Work Packages

Correlation series (AP-1–4) and identity AP-5 are separately mergeable. Per template: no dead code (replaced code deleted in the same commit), comments AI-optimized, Golden-Path green per AP.

| AP | Title | Content | Commit |
|----|-------|---------|--------|
| **AP-0** | Branch | `feature/bl-063-trace-context` from `master`; capture HEAD + baseline | — |
| **AP-1** | Characterization lock | Lock tests (no behavior change): composite store key isolation, slot-keyed rehydrate contract, anti-IDOR byte-identity, envelope correlation carry, legacy exact-read | `test(m2): lock bl-063 protected contracts` |
| **AP-2** | Header semantics cleanup + consumer migration | Phase-1 grep DONE (STOP fired, IST 2.2 corrected). **Migrate the two surfaced consumers to server-minted `X-Request-ID`** (S2 profiles rail: mint+echo+payload under request-marker semantics, UI echo-read renamed; S1 workspace_root rail: audit fed from server-minted request ID) **+ remove the UI auto-generator system-wide** — one disease, one commit. Update the two locking test files. After this AP: zero `X-Correlation-Id` occurrences until AP-3 reintroduces it with its single meaning | `refactor(ec,ui): single-meaning correlation header` |
| **AP-3** | Execute + result correlation contract | `correlation_contract.py` **+ both M² boundaries as first consumers in the same commit**: `/execute` requires+validates body UUIDv4, stray-header equality-or-400, mint removed; **result-GET** validates path ID (UUIDv4 | legacy `corr-<12hex>` → exact-read + warn-log | else `400 CORRELATION_INVALID`) — this BUILDS the legacy branch AP-7 later retires; response echo on both endpoints. **Typed error payloads via the M²↔UI DTO layer (`M2/dtos/ui/`), not ad-hoc dicts (R1.3).** UI: single-generation discipline — incl. **AP-2 residual: relocate `_generateCorrelationId()` out of `api-client.js` to its sole consumer (m2-client) and delete it there** — typed-400 surfacing, echo logged on fetch failures. Invert BL-103 mint tests. Atomic UI+M² | `feat(m2,ui): hard execute correlation contract` |
| **AP-4** | Downstream contract propagation | S5: remove `corr-` default → presence validation (post-BL-097 re-verify first). S2: `setdefault` → validation. **Acceptance: a downstream rejection traverses M² capture hooks → `execution_results` row completed/error, never eternal pending.** Downstream-response ID mismatch = logged internal contract failure under original ID. Terminal logs carry the ID | `feat(ec): enforce correlation contract on worker/router path` |
| **AP-5** | M² caller gate | **Phase A (read-only WO):** Caddy IP visibility (IST 2.6). **Phase B:** `caller_gate.py` — claim contract per D16, fail-closed binding validation (`CALLER_GATE_STORE_UNAVAILABLE`) + roster validation (`SLOT_UNKNOWN` before lookup) + D10 ordering. **Trusted-proxy peer for forwarded headers comes from the config/ENV layer (runtime.json pattern), never a code literal (Invariant #9).** Gate errors via the M²↔UI DTO layer | `feat(m2): fail-closed caller gate on ui rails` |
| **AP-6** | Live-Smoke | See detail block | — |
| **AP-7** | Findings collector + legacy retirement | Triage per closeout ceiling. **Mandatory legacy cutover (detail block below)** — retirement closes in-BL, unconditionally | `chore(m2): bl-063 findings + legacy retirement` |
| **AP-8** | Docs + Merge | Persist concept; TA §14; BacklogMaster (close card, §4.5 rewrite, andocks); master.md; `--no-ff` merge + tag | `docs: bl-063 complete` |

```text
AP-6 Live-Smoke (M² restart before smoke — standing WO rule):
1. Normal prompt: one UUIDv4 visible body → response echo → poll → S5 envelope → logs.
2. Reload during pending: per-panel slot-keyed rehydrate finds the row (same UUID).
3. curl /execute without correlation_id → 400 CORRELATION_REQUIRED.
4. curl malformed → 400 CORRELATION_INVALID; stray unequal header → 400 CORRELATION_MISMATCH.
5. Unknown slot → 403 SLOT_UNKNOWN; foreign result poll → unknown (byte-identical to absent).
6. Synthetic legacy row → readable + warn-log fires (pre-retirement check).
7. Gate negative: request failing rail resolution → typed 403.
Load-bearing acceptance: (2) — rehydrate intact proves D9 held.
```

```text
AP-7 Legacy retirement (ordered, unconditional):
1. Precondition: AP-2..4 merged in-branch — no producer can emit corr-<12hex>.
2. Query execution_results for noncanonical correlation_id, grouped by status.
   (Pending rows do NOT self-expire — TTL runs from completion, IST 2.4.)
3. Legitimate in-flight legacy executions: let complete or discard controlled.
4. Delete remaining noncanonical rows (transient store, no liveness constraint).
5. Delete the legacy exact-read branch + its warn-log in the SAME commit.
6. UI/store rehydrate coherence: verify (test or smoke) that a surviving UI
   pending-map entry for a deleted row terminates on `unknown` (no eternal
   poll loop — BL-103 poll cap is the backstop, clean termination is the
   target); if not proven, clear the affected browser pending maps as part
   of the drain. Store and UI form ONE rehydrate contract.
7. Prove closure: repo grep (no corr-<12hex> producer/reader) + store query
   (zero rows).
Load-bearing acceptance: (7) — both proofs green; no legacy artifact survives
the merge — AND (6) — no orphaned pending state.
```

---

## 7. Testing

**Golden-Path suite** (commit gate per AP): master.md §3 full-suite command; elevated PowerShell for WinError-5; basetemp `C:\Temp\pytest-gepetto`.
**Automated:** AP-1 characterization locks; typed rejects (`REQUIRED/INVALID/MISMATCH`) on `/execute` AND result-GET; legacy result-GET exact-read + warn path (built AP-3, until AP-7) then absence; response echo on both endpoints; S5/S2 presence validation; **breach-capture: downstream rejection → row completed/error**; gate failures (unresolved claim binding, store-outage marker, `SLOT_UNKNOWN` ordering); anti-IDOR byte-identity regression-locked; rehydrate contract unchanged; **pending-coherence: UI poll for a deleted/absent row terminates cleanly on `unknown`**.
**Manual:** AP-6 smoke from ProArt (control host); curl against 8200 direct + 8080 via Caddy (gate IP-path both ways).

---

## 8. Deferred (renegotiable, not hard exclusions)

| Item | Reopen trigger |
|---|---|
| **BL-107 "UI Caller Principals"** — caller-to-slot binding (per-slot principals; process-anchor or token mechanics decided there). **Created in BacklogMaster 2026-07-12 — owner of the residual deviation.** | Native Gepetto UI (Windows app) exists; slots become principals. Substrate notes on the BL-107 card. |
| Lifecycle-operation correlation (device agent — NOT in the inference path; lifecycle requests get own correlation_ids, not children of prompt correlation) | First lifecycle-automation slice needs correlated ops (Frame Concept). Header transport rule §3.3 inherited. |
| S5 `ACCESS_CLIENT_ID = "internal_2"` replacement | Caller-identity propagation reaches S5→S1 path. |
| Conversation/turn/message/packet/agent-run/assembly provenance layers (roles per §3.6; stores, names, owners with first consumer) | Respective provenance slices start. |
| Cancellation / flow registry | Operator needs to stop live flows. |
| OTel / `traceparent` / Jaeger/Tempo mapping | Tracing-backend BL under Epoptis. |
| Log aggregation / timeline UI / Epoptis event store | Epoptis build-out. |

---

## 9. Handoff (cold-start contract)

- **Status: CLOSED 2026-07-12.** All APs done. Deltas vs. plan, ratified during execution: AP-2 grep falsified IST 2.2 (two admin-rail consumers → migrated to server-minted `X-Request-ID`, see corrected §2.2); S5 validates presence-only (§3.3 M²→S5 row, AP-4); gate is endpoint-level with `test_transport` helper + `CALLER_GATE_NO_TRANSPORT` fail-closed on missing Request (AP-5); mislocated M² integration tests relocated to `M2/tests/test_m2_execution_integration.py` (AP-7 F-A). Legacy `corr-<12hex>` fully retired (drain + branch + LEGACY enum folded; proofs: repo grep zero, store zero). Final suite: 2969 collected (admin 2968 passed + 1 skipped).
- **Decided (do not reopen):** §4 incl. D16. Most likely erroneous reopens: **D6** (hard reject is the evidence-corrected position), **D8** (scope reduction is classified and owner-transferred to BL-107, not an oversight), **D9** ("resolve the slot server-side" destroys panel isolation).
- **Frozen ground truth:** §2. No broad re-scan. AP-local verify: S5 files post-BL-097 (2.9), Caddy IP (2.6, AP-5 Phase A), header-consumer grep (2.2, AP-2).
- **Open (non-blocking):** Caddy IP mechanics (AP-5 Phase A answers). Typed-error payload shape is closed: M²↔UI DTO layer (4c/R1.3).
- **Next:** AP-0 (branch cut, Mirko) → AP-1 WO (characterization lock). The one careful AP: **AP-3** (atomic UI+M² cutover on BOTH boundaries, inverted mint tests, helper + consumers in one commit; runs only after AP-2 removed the competing header).
- **Sequencing:** AP-0→8 in order; correlation series mergeable without AP-5 if needed. Per-AP Golden-Path gate; Mirko runs git/pytest/smoke.
- **Baseline:** **2938 tests** (2934 passed + 4 skipped standard env; post BL-029 close, master.md §6) — reconfirm at AP-0. Branch `master` → cut `feature/bl-063-trace-context`.
- **Reference files:** this concept; `workspace/master.md` §2/§3/§6; `workspace/BacklogMaster.md` BL-063 card + BL-107 card; `workspace/Target_Architecture.md` §14; `workspace/Coding_Invariants.md`. (ChatGPT v0.1 draft `workspace/BL-063_Trace_Context_and_Caller-Identity.md` — superseded, deleted at persist.)

### Breakout sessions
Side questions needing their own cycle → `bl-063x` breakout, parent feature branch, closed only when integrated back.

---

## 10. Work Orders (chat → Claude Code)

One WO per implementation AP; ≤5 KiB; reference §-anchors; fences mandatory; Executor IST-first; Mirko commits.

- **AP-5 Phase A** = separate *read-only IST* WO (Caddy IP visibility: direct 8200 vs via 8080; `request.client`, forwarded headers) — findings to chat before Phase B WO.
- **AP-2 WO gotcha:** grep for `X-Correlation-Id` consumers server-side BEFORE deletion (2.2); if a consumer surfaces, stop and report — do not improvise a rename.
- **AP-3 WO gotchas:** BL-103 mint tests invert (2.8); UI pending-map key = the generated UUID (D6 rationale); BOTH M² boundaries (execute + result-GET incl. legacy branch build) + UI in one commit; requires AP-2 merged first.
- **AP-4 WO gotchas:** re-verify S5 file locations post-BL-097 (2.9); breach-capture acceptance is load-bearing (D6).
- **AP-7 WO:** follows the legacy-retirement detail block verbatim; closure proofs (7) AND pending-coherence (6) required.
