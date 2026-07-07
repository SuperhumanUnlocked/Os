# BL-095 — Governance Approval Concurrency

**Subtitle:** parallel pending-request integrity + defined in-flight disposition
**Concept version:** v0.3 (persisted) · **Date:** 2026-07-07 · **Type:** BUG · **Module:** EC+M²+MK · **Scope:** CROSS · **Triangle-Pflicht:** YES

> **v0.3 changelog** (4b Coding-Invariants + 4c Governance-Process checks, folded per lifecycle — no gate table, the concept reflects the result): added cross-cutting **idempotency & retry semantics** (#8; explicit *no exactly-once*, deterministic-terminal strategy); AP-3 **DTO-first mandate** + typed reconcile key (4c R1.3); AP-1 migration/config/ownership notes (#2/#6/#9, R1.1/R2.4); AP-2 surgical-scope note (#7); AP-4 MK-owned-policy classification (R1.1.2); **AP-numbering lock** (guard against collapsing APs).
> v0.2 changelog (Triangle-1: ChatGPT + Gemini): title reframed off "atomic mode-switch"; IST file anchors; **D4 upgraded benign→backstop**; DD-1 removal rule softened; DD-2 transient state, no txn over I/O, lazy recovery; DD-3 OA + operator feedback; smoke split; AP-1 pure-JS reconcile test; APs reordered producer-before-consumer.

---

## 0. Premises

- AI-for-AI doc: token-efficient, precise; tables > prose. No risk/fallback sections — safeguards live in the relevant AP.
- Cold-start contract: a zero-memory chat implements from this doc alone. IST frozen below (Claude Code audits Phase A + A-2). **File+symbol anchors are in §2/§4; line-level anchoring is IST-first per WO** (lines drift pre-implementation; each WO re-pins them in Plan Mode).
- Scope renegotiable. Baseline: 2762 tests (2759 passed + 3 env-skipped).

## 1. Context

At BL-087 S1-5 concurrency smoke, two governed requests held pending simultaneously (external_1 doc-edit + external_2 delete) cascade-failed. Sequential path correct; only concurrent path fails. Two read-only IST audits relocated the fault away from the storage/transport core.

**In scope (DD-A: same-disease siblings repaired together):** Symptom A (UI drops an already-shown pending card), 3a (worker poll mis-buckets governance responses → freeze), D6 (executor exception strands a row at `approved`).
**In scope, separate disease (DD-B, operator-pulled):** Class-2 (auto-approve flip while pendings exist is inert).
**Out of scope (operator ruling):** 3b — external Desktop-client freeze is an OpenAI-tunnel ↔ Anthropic-stdio conflict, **not Gepetto code** → Deferred §7; external clients stay documented sequential-only.

## 2. IST — frozen ground truth

**Concurrency-safe (verified, no change):** store → hub → operator-render (initial list) → approve/reject → execute. Pending requests are persisted `pending_writes` rows in **`access.db`** (SQLite, WAL, 5 s busy-timeout; provisioned by Persistence migration `002_pending_writes.sql`), unique `request_id`, INSERT-only (PK collision raises), transitions under `BEGIN IMMEDIATE` + per-request CAS. List-fetch returns all clients' rows unfiltered. **Class-1 "slot displacement" does not exist — it dissolves.**

| Fault | IST finding | Anchor (file + symbol) | Fix |
|---|---|---|---|
| Symptom A | Panel keeps no own card state. Every 2 s poll **full-replaces** the whole card container (innerHTML rebuild) from the latest array — no merge, no `request_id` reconciliation, no hold, no TTL. Persistent loss = **overlapping `refreshPending` without single-flight** (interval vs. post-action vs. button): a narrower out-of-order snapshot commits last and stores its narrower diff-key, suppressing the next repaint. | `EC/ui/js/panels/governance-panel.js` — `refreshPending`, pending-list render (container innerHTML rebuild), `lastPendingKey` diff-key | AP-3 |
| 3a | Worker HTTP poll enumerates only 200/404; any other status — valid governance **403** (anti-IDOR), **409** (race-lost), **422** (validation) — falls to a catch-all counted as server error; **3 consecutive** ⇒ hard "service-unavailable" freeze. 403/409 reachable only under ≥2-request concurrency. | `EC/workerbee/worker_loop.py` — poll consumer (status branch ~L549) + consecutive-error/service-unavailable escalation | AP-2 |
| D6 | Executor raises mid-approve after the row already moved to `approved`; no terminal transition on the exception path ⇒ row stranded at `approved` until consumer timeout. Hangs **any** consumer. | `M2/flow/confirmation_hub.py` (approve→`write_executor` path) + `M2/flow/stores/sqlite_pending_store.py` (`approve` CAS, status values) | AP-1 |
| **D4 (re-exposed)** | Multi-step approve (fetch → actor-check → owner-root re-resolve → execute) is TOCTOU; only the final transition is CAS-protected. **Was masked**: UI drops and worker freezes throttled real concurrency before it reached this path. A+3a fixes remove that accidental throttle. New live risk: external_1 (edit) + external_2 (delete) on the **same target** — delete commits first ⇒ edit hits a vanished target ⇒ unhandled exception ⇒ back to D6. | same as D6 (execute-time drift/pre-hash gate) | AP-1 backstop |
| Class-2 | Auto-approve flag is a **birth-gate only**, read live at the gatekeeper, never stored on the row, never re-read at approval. Mid-flight flip re-evaluates nothing (steers future requests only). Precedent: a workspace-root change **does** sweep-and-reject a client's pendings. | `EC/file_service/access_service.py` (gatekeeper flag read) + MK `set-approval` mutator path | AP-4 |

**No application-level lock / single-flight / per-client mutex on any edge.** Only DB primitives (WAL busy-timeout serializes single statements; per-request CAS protects one transition).

## 3. Design + Decisions

DD identity is by decision (as Triangle-reviewed); AP number is execution order. **AP-numbering lock (guard):** each AP fixes exactly ONE disease — **AP-1 = DD-2 (D6+D4) only, never UI**; **AP-2 = 3a**; **AP-3 = DD-1 (UI) only**; **AP-4 = DD-3 (Class-2)**. Do not merge diseases across APs.

### DD-1 (→ AP-3) — Panel holds all cards until answered/expired

**Decision: O3** — reconcile-by-`request_id` with retained per-card state **+** single-flight guard on `refreshPending`. Reconciliation is the load-bearing fix; single-flight closes the out-of-order trigger and makes absence-based removal trustworthy; diff-key derived from retained state, not from a possibly-narrow fetch.

**Removal rule (client clock is not governance truth):** a card leaves **only** on (a) approve/reject success of *this* UI action, (b) its row absent from a **successful authoritative single-flight full fetch**, or (c) server-reported terminal/expired status. `expires_at` client-side is **display/stale-badge/refresh-trigger only — never a hard-removal trigger**. UI is presentation + intent surface; MK/M² own the pending lifecycle.

**DTO-first mandate (4c R1.3 — hardened):** AP-3 works **only** against the stable S1↔UI pending DTO (`Gepetto/EC/file_service/dtos/ui/`). Missing fields ⇒ **extend the DTO**; the UI never introspects store/hub/Pydantic internals (R1.3.5). Required fields: `request_id`, `status`, `expires_at`, `client_id`, `action`, `path`, `preview`. **Typed reconcile key:** if the pending array is built from two sources (write-pendings + read-session-requests with distinct ID spaces / lifecycles), the reconcile key is composite — `kind + request_id` (or a stable `request_type` in the DTO) — and the card types are **not** conflated in one keyspace.

### DD-2 (→ AP-1) — D6 stuck-`approved` recovery + D4 backstop

**Decision: transient execution state, terminal-on-exception, no lock over I/O.**
State flow: (1) short CAS `pending → executing` (execution-intent, with `approved_at`/`started_at`); (2) **close the DB transaction**; (3) run the executor **outside** any DB txn; (4) in `except/finally`, short terminal CAS `executing → failed`; (5) on success, terminal `executed`. **Never hold a DB transaction across file I/O.** If a distinct `executing` state is too invasive, `approved` may stay as execution-intent — the "no txn over I/O" rule is mandatory either way.

**Terminal semantics (file ops not always rollbackable):** a post-approval executor exception lands `failed` with `failure_class=EXECUTOR_EXCEPTION_AFTER_APPROVAL` + an `effect_unknown` marker — it does **not** claim "no effect."

**D4 backstop (IST: collapses into D6):** Phase A confirmed the executor already returns clean error dicts for the common races (delete-loser → `file_not_found`; pre-hash mismatch → integrity), which the hub maps to `mark_failed` → clean terminal. Edit-on-absent = existing upsert (recreates the file), preserved (§7 finding). The **sole residual throw** is `OSError`/`PermissionError` on the pre-hash read of an existing target — the **same net as D6**, covered by the same try/except/finally. No separate D4 code body. **Must not regress R2.4** (workspace-root change → pending-write reject stays intact). **Acceptance framing:** every approved operation resolves deterministically to a terminal outcome without crash/hang/stranded `approved`; existing write/upsert semantics are preserved (the earlier "loser clean-terminal" framing is IST-refuted — delete-then-edit has no clean-terminal loser, the edit wins by recreation).

**Reaper — calibrated (IST-corrected, AP-1 Phase B):** Oi (terminal-on-exception) **mandatory** — delivered in item 1 (`confirmation_hub.approve_request` try/except → `mark_failed`). Lazy stale-approved recovery **already exists** as an EC module (`EC/file_service/pending_maintenance.py::reconcile_stale_approved`, Stable): transitions stale `approved`→`failed` past a grace + payload cleanup, wired default-off via `run_startup_maintenance` (single-owner: only the HTTP adapter opts in; MCP/tests do not double-run; guarded by `test_startup_maintenance_default_is_off`). This **corrects the concept's earlier "recovery lives in M²/flow" claim** — IST wins: physical reaping (stale rows + orphan payloads over `access.db`/`payload_dir`) is legitimate EC maintenance; #6 argues *against* M² owning a maintenance loop. Clean split: **transition semantics = store/`mark_failed` (M²); maintenance trigger + payload cleanup = EC reaper; read-path filter = M² `get_request`**. The reaper calls the M²-owned transition (does not reimplement it) — no foreign logic. **AP-1b (deferred half, same disease)** extends this: (1) the hardcoded 300 s grace → exactly ONE canonical config grace-key (IST-first pins the owner; the 300 s value survives only as a default/test value, never as scattered logic — no second default, no shadow value); (2) a **minimal read-path filter** so a stale `approved` no longer appears as live pending state on poll — **prefer a no-write projection**; a synchronous `mark_failed` in the read path only if IST shows it is already safe and cheap there. No background thread/daemon, no consumer-distributed timeout logic. Full always-on daemon **deferred** (§7).

**Ownership (R1.1) + no-migration (IST-confirmed):** the pending-lifecycle state is **operational**, single owner M², single location `access.db`. Phase A confirmed: `status` is CHECK-constrained (6 values, no `executing`) and adding one needs a full SQLite table-rebuild; `resolved_at` already serves as the approve-time seam; `mark_failed` already does `approved → failed`. Therefore **no migration, no `executing` state, no new column** — `approved` stays as execution-intent; `effect_unknown`/`failure_class` ride in existing `result_json` (a new `failure_class` value is the only store-side addition).

### DD-3 (→ AP-4) — Class-2 flip disposition (*defined in-flight disposition*)

A pending row implies auto-approve was **off** at birth; the meaningful case is flip-**ON** with pendings queued.

**Decision: OA (birth-gate-only) + explicit operator feedback.** The flip does **not** touch in-flight pendings (a policy toggle must not silently bulk-execute N queued writes/deletes). Close the "feels inert" gap: on a **write-ON flip only**, surface `N pending requests remain manual`. **Feedback split (IST-corrected — ownership boundary):** the **UI/HTTP path** carries a LIVE count — the endpoint owns `access_service`, so `confirmation_hub.get_pending_requests(client_id=slot)` gives N in-domain (`pending_remaining_manual: N` added to the update-response DTO, gated on write=True; DTO-first, no introspection). The **CLI** does NOT show a live N — MK governance tooling has no `ConfirmationHub`/`access.db` visibility, and reaching across would violate No-Cross-Domain-Shortcuts (#4) + Semantic-Ownership (#2). Instead the CLI prints a **static semantic hint** ("Auto-approve applies to new requests only; existing pendings remain manual — check the Governance panel for counts"). (The concept's earlier "surfaces N (CLI + UI)" was wrong; IST wins.) A future **drain** is a **separate explicit command** (`approve-pending --client X --all --confirm`), never folded into the flag setter — **deferred** (§7). **Ownership:** the auto-approve flag is **MK-owned (Policy)** (R1.1.2), written only by `GovernanceTooling.set_approval` (the sole writer, invoked by both CLI and HTTP); the EC gatekeeper only reads it via `mk_store.get_client`.

### Cross-cutting — idempotency & retry semantics (#8, folded from 4b)

**Gepetto guarantees a structured *terminal outcome per request*, NOT exactly-once operation semantics.** `request_id` is transaction identity, **not** an operation-level dedup key. Operation-level dedup (path+action+time-window) is a **deliberate non-goal** — do not add it; a repeated operation is a new request with its own row, resolving to its own deterministic terminal.

| Area | Accepted semantics |
|---|---|
| Request creation | No dedup; each creation → new `request_id` (transaction identity). |
| Approve / Reject | CAS-idempotent; already-terminal / race-lost answered structurally, never as a server error. |
| Execution | Terminal outcome even if the file is already gone (D4 clean-terminal). |
| Delete retry | Second delete → `not_found` / `already_absent` terminal, **never** a consumer freeze. |
| Worker poll | 403/409/422/404 as structured terminal governance/execution outcomes, not 5xx/transport. |

This is the strategy #8 requires for the UI↔S1 and worker↔S1 retry paths; it is a conscious waiver of operation-level dedup, recorded so "idempotent" is never later misread as "duplicates impossible."

## 4. Affected files

| AP | File (symbol; line-level = IST-first per WO) | Change |
|---|---|---|
| AP-1 | `M2/flow/confirmation_hub.py` (approve→execute), `M2/flow/stores/sqlite_pending_store.py` (`approve` CAS, status vocab) | transient `executing` / execution-intent; no txn over I/O; terminal-on-exception `failed`+`effect_unknown`; D4 clean-terminal verify (preserve R2.4); lazy stale-`executing` recovery (config TTL, in M²); declared migration |
| AP-2 | `EC/workerbee/worker_loop.py` (poll status branch ~L549, error-counter/escalation) | poll-contract table below; only 5xx/transport feeds the escalation counter. **Surgical — does not grow worker_loop's responsibility (refactor stays BL-097).** |
| AP-3 | `EC/ui/js/panels/governance-panel.js` (`refreshPending`, list render, `lastPendingKey`) + S1↔UI pending DTO (`EC/file_service/dtos/ui/`) | retained card state + reconcile-by-`request_id` (typed key); single-flight guard; softened removal rule; DTO-first (extend DTO if fields missing) |
| AP-4 | `EC/file_service/access_service.py` (gatekeeper flag read), MK `set-approval` mutator | OA + `N pending remain manual` feedback; flag stays MK-owned |

**AP-2 worker poll contract:**

| Status | Worker behavior | Extra |
|---|---|---|
| 200 | data / resolved (as today) | — |
| 404 | **operation-dependent**: delete → success-terminal (target absent = goal reached, incl. retry/race-loser); edit/read → error-terminal | a retried delete's 404 must not fail the workflow |
| 403 | terminal governance failure, **no** freeze | one structured ownership/security log line (no foreign details leaked); `failure_class` set. *One log line, not an anomaly subsystem.* |
| 409 | terminal race-lost (or defined retry), not server-error | exact semantics pinned in the poll contract |
| 422 | terminal validation failure | structured `failure_class` |
| 5xx | counts toward consecutive-error escalation (the `S1_UNAVAILABLE` freeze at 3) | freeze/escalation reachable ONLY here |
| transport (timeout/conn) | **does NOT escalate** — logs + keeps looping (honest poll-timeout, IST-confirmed pre-existing behavior; not 3a, deliberately left as-is) | — |

## 5. Work Packages

Reordered producer-before-consumer: AP-1 produces correct terminal states that AP-2 (poll) and AP-3 (UI removal) consume, and closes the state-integrity hole that makes the D4 re-exposure dangerous.

| AP | Content | Commit message | Gate |
|---|---|---|---|
| AP-0 | Branch `feature/bl-095-approval-concurrency` | — | — |
| AP-1 | D6 terminal-on-exception + transient state + D4 backstop + lazy recovery (DD-2) | `fix(m2): land pending row terminal on executor failure, no txn over I/O` | Full-suite (unit incl. D4 + lazy-recovery) |
| AP-2 | Worker poll outcome vocabulary (3a) | `fix(access): worker poll treats governance 403/409/422 as terminal` | Full-suite (unit) |
| AP-3 | UI hold-all: reconcile + single-flight (DD-1) | `fix(ui): reconcile pending cards by request-id with single-flight` | Full-suite + **pure-JS reconcile unit test** + manual UI smoke |
| AP-4 | Class-2 OA + operator feedback (DD-3) | `fix(access): auto-approve flip keeps pendings manual, surfaces count` | Full-suite (unit) |
| AP-5 | Findings collector (small fixes here, large → BL) | `chore(bl-095): findings collector` | Full-suite |
| AP-6 | Docs (master.md §6 + Golden-Path note) + `--no-ff` merge + tag | `docs: BL-095 close` | Live smoke → merge |

Each AP = exactly one disease, one commit (Conventional Commits above), full Golden-Path green before commit. Lean WOs per AP (≤5 KiB, two-phase HARD-STOP) issued from chat in order AP-1→AP-6; Mirko commits.

## 6. Testing

**Per-AP unit intent.**
- **AP-1:** executor raising mid-approve ⇒ row terminal `failed` (never stuck `approved`), `failure_class=EXECUTOR_EXCEPTION_AFTER_APPROVAL`, `effect_unknown` set, consumer sees a terminal result (no hang); **explicit throw-path test** — `OSError`/`PermissionError` on the pre-hash read lands `failed`, not `approved`; **no DB transaction spans the executor call**; lazy stale check terminalizes an over-TTL row keyed on `resolved_at + stale_execution_timeout_minutes`, and a read path returns it filtered without writing; concurrent edit-vs-delete on one target ⇒ deterministic terminal outcomes, no crash/hang, upsert semantics preserved; R2.4 root-reject unregressed.
- **AP-2:** governance 403/409/422 surface as terminal outcomes and do **not** increment the consecutive-server-error counter; **three consecutive 403 do not trip the freeze** yet remain visible as a governance/security outcome; delete-404 ⇒ success-terminal (incl. retried delete), edit/read-404 ⇒ error-terminal; only 5xx escalates to `S1_UNAVAILABLE` (transport keeps looping as an honest timeout).
- **AP-3 (closes the S3 zero-test blindspot):** the reconcile function is isolated as a **pure JS unit** — fed out-of-order / partial / duplicate arrays, it retains a still-pending card, drops only on the three authoritative triggers, never on client `expires_at` alone, and keeps write-pendings vs read-session cards in separate keyspaces.
- **AP-4:** pending row + flip `--write on` ⇒ row stays `pending` (untouched), a *new* request auto-approves; the **HTTP update-response carries `pending_remaining_manual: N`** (= count of that client's `status=='pending'` rows) on a write-ON flip only, and the UI toast reads it; write-OFF / read-only changes emit no count; the **CLI prints the static semantic hint** (no live N). No MK→access.db read.

**Full-suite gate every AP. Live smoke = real merge gate (machinery-touching), split (decouples the gate from the out-of-scope 3b conflict):**

| Smoke | Mandatory | Purpose |
|---|---|---|
| Core concurrency via **two controlled HTTP/CLI/test clients** | **Yes** | prove Gepetto governance under real parallelism, no Desktop-app conflict |
| UI smoke with two pending rows | **Yes** | both cards visible + independently approvable; one answered leaves the other; card persists ≥2 poll intervals |
| external_1 + external_2 Desktop hot simultaneously | No (best-effort) | stays documented sequential-only (3b) |

## 7. Deferred

- **3b** external Desktop-client freeze (OpenAI-tunnel ↔ Anthropic-stdio) — not Gepetto; sequential-only restriction documented.
- **Full always-on reaper daemon** — only if the lazy stale-approved net proves insufficient.
- **Explicit queue-drain command** (`approve-pending --client X --all --confirm`) — if the operator later wants drain-on-trust; never folded into the flag setter.
- **App-level per-client mutex on the multi-step approve (D4)** — if the clean-terminal backstop proves insufficient under load.
- **Edit-on-absent upsert semantics** — an edit whose target was concurrently deleted currently recreates the file (existing write/upsert behavior, unchanged by BL-095, which fixes crash/hang/stuck only). **Now owned by BL-099** (delete-intent-bypass, semantic decision A/B/C, Triangle-Pflicht) — not an AP-1 add-on.

## 8. Handoff (cold-start contract)

- **Decided (don't reopen):** Class-1 dissolves. 3b out. DD-A siblings (A/3a/D6) + DD-B (Class-2) all in, separate APs. DD-1=O3 (softened removal + DTO-first + typed key), DD-2=terminal-on-exception (`approved`-as-execution-intent, **no migration/no `executing`**) + lazy-recovery on `resolved_at` (5-min `stale_execution_timeout_minutes`, read filters in-memory), D4 collapses into D6, DD-3=OA+feedback. Idempotency = deterministic-terminal, **no exactly-once**, no operation-level dedup. AP order AP-1→AP-4 = execution order (producer-first); one disease per AP.
- **Frozen (don't re-scan):** IST §2 incl. anchors; D4 re-exposed as an AP-1 backstop; `pending_writes` in `access.db`.
- **4b/4c done:** both PASS, adjustments folded (idempotency §3, DTO/typed-key AP-3, migration/config/ownership AP-1, MK-owned flag AP-4). No blocking FAIL.
- **Next:** persist (this file) + branch → WOs AP-1…AP-6 in order.
- **Baseline:** 2762 tests. **Reference:** this concept; BL-095 card; BL-087 (genesis + sequential constraint).
