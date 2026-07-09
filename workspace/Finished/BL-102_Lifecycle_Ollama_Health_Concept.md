# BL-102 — Lifecycle-aware Ollama Health + Legacy Chat-Path Retirement
**Concept v1.0 (APPROVED — Triangle: ChatGPT approved v0.2 w/ wire-shape clarification, integrated; Gemini approved round 1 [round-2 relay was stale v0.1 text, no delta objection possible — D1 only tightened]. 4b/4c adjustments folded in.)**
**EXECUTED 2026-07-08 — AP-1..4 committed, live smoke PASSED (5/5 incl. restart persistence), merged v1.99.0. Final baseline 2786 collected (2783 passed + 3 skipped). Execution deltas: §3/§8 addenda.**
Date: 2026-07-08 · Author: Claude (Architect) · Baseline: 2795 tests green · master @ v1.98.0

---

## 1. Premises
- **AI-for-AI:** token-efficient, precise; no prose for human auditors.
- **Cold-start contract:** a zero-memory reviewer/implementer works from this doc alone. IST is frozen here; decisions marked OPEN are the review targets.
- **Scope renegotiable.** No Risks/Fallback boilerplate; concrete safeguards live in the relevant AP.

## 2. Context
Gepetto OS: distributed AI system. S2 = Router (FastAPI, port 8000), M² = governance/execution service (8200), S0 = service registry (SQLite `registry.db` via persistence framework), UI = Workbench (S3, via Caddy 8080). Ollama runs on a DGX Spark node (11434), start/stoppable from the UI via a Spark-side Agent2.

**Problem (operator-flagged):** the S2 health prober predates UI start/stop of Ollama. A deliberately stopped Ollama is probed anyway → `ERROR "Health probe failed after retry"` on every poll cycle + aggregate `unhealthy`. A stopped runtime is treated as a failure, not a benign state. Interim stop-gap applied (`spark-ollama required: false` → degraded+WARNING at aggregation), but the probe-level ERROR persists, and the flip is itself lifecycle-blind: a crashed should-be-up Ollama now also reads only degraded.

## 3. IST (frozen ground truth, read-only verified 2026-07-08)

**Two status paths:**
- **Legacy prober (the erroring path):** `GET /api/health` (`EC/router/api/routes.py:130`) → `HealthProber` cache; refresh fire-and-forget when stale (`routes.py:133-147`, `asyncio.create_task`). **No background loop exists** — cadence is driven by the UI's 30s poll; no poll → no probe. `refresh_backend_health(..., required)` already receives the per-backend flag (`health.py:121`, passed at `routes.py:139`), used only for log level; `_do_probe` (`health.py:205`) does not receive it. Backoff 30→60→120→300→600s (`health.py:112-114`). `router.yaml:112 cache_ttl_s=30` governs staleness; per-backend `health_interval_sec` is dead config.
- **Lifecycle-aware path (correct, separate):** `GET /api/ollama/status` (`EC/router/api/ollama.py`) → Agent2 `{active}` — actual state, feeds the ChatView chat lamp. Not the problem.

**Prober consumers (exhaustive):** (a) `/api/health` aggregation (`routes.py:130`); (b) `EngineSelector` (`core/engine.py:44`, sole production instantiation `routes.py:227`) reachable only via legacy `POST /api/chat` (`routes.py:186`). **That path is dead:** no service calls it; UI's `RouterClient.chat()` (`router-client.js:69`) has zero call sites; `capability_manifest.py` projects no tool to it; the only external caller, `Spark/tools/benchmark_engines.py:200`, sends a stale schema and has logged 400s since 2025-12 (recorded in `benchmark_results_2025-12-08.json`) — broken and unnoticed for months.

**Live chat lane (bypasses prober entirely):** UI → `M2Client.execute()` → M² `/execute` (`runtime="ollama"`) → `forward_to_s2_ollama` (`M2/flow/execution_router.py:337,364`) → S2 `POST /api/ollama/chat` (`ollama.py:110`) → direct POST to `config.runtimes.ollama.endpoint` (`ollama.py:122`), `stream: False` hardcoded, no engine catalog, no health consultation, no fallback; transport errors → 502/504. Heavy lane analog via `/api/heavy/chat` (`execution_router.py:307`). **Selection intelligence lives in M²; S2 endpoints are thin per-lane transport adapters.** `/api/chat` is the leftover old decider with no audience.

**No desired-state exists:** `POST /api/ollama/start|stop` (`ollama.py:189/216`) are pure Agent2 proxies — no memory/DB/file write (docstrings assert "Thin proxy, no S0 status change", `ollama.py:193,220`). Clean write hook: after `resp.raise_for_status()` (`ollama.py:199/226`). Ollama was deliberately removed from `runtime_instances` (migration 008); `chat-view.js:235-236` documents this.

**S2 persistence convention:** S2 persists nothing to local disk; all S2 persistent state lives in S0's `registry.db` via persistence framework (`RegistryStore`/`RuntimeLifecycleStore`/`MKStore`, `service.py:139-192`). A local state file would be a first.

**Status model:** `HealthResponse.status` is `Literal["starting","healthy","degraded","unhealthy"]` (`models.py:36`). No consumer branches on the string: UI branches only on HTTP success/exception (`main.js:75-86`); no test asserts aggregation strings. Only exhaustive-match site = the Literal itself (Pydantic would 500 on out-of-set).

**windows-ollama backend (`router.yaml:15`):** no engine maps to it → never selectable; probed every stale cycle → WARNING noise + degraded downgrade; consumers besides aggregation: test mocks only (`test_engine.py:132,143,166`, `test_config_loader.py:162,216,222`). Observes nothing routable.

**Retirement blast radius (verified):** tests: `test_chat_integration.py` (6) + `test_engine.py` (8) = 14 → 2795−14=2781 before additions. Orphaned on retire: `ChatRequest`/`ChatResponse`/`Message` (`models.py:50,64,44`, no other consumer); `probe_backend` (`health.py:182`, already DEPRECATED, sole prod caller `engine.py:128`); config keys `fallback_engine` (`schema.py:54`) and `default_engine` (`schema.py:70`; cosmetic echo `service.py:272`). Still needed by prober/`/api/models`: backend `base_url`/`health_endpoint`/`required`, `health:` block, `engines[]` minus `fallback_engine`. Doc surfaces: `EC/router/FACT_SHEET.md:20,152`, `EC/caddy/README.md:65`, `api/__init__.py:17`, header/docstrings `models.py:17,51,65`, `routes.py:17`. Caddyfile: generic `/router/*` strip only, no chat rule.

**Execution addendum (blast radius undercounted — house pattern confirmed):** +8 legacy `test_health.py` tests were coupled to `probe_backend` (5 deleted, 3 rewritten against `refresh_backend_health` to preserve unique `_do_probe` timeout/4xx/5xx coverage); +2 `test_config_loader.py` asserts died with `default_engine`; AP-4 cascade removed the then-orphaned `adapters/` package (`OllamaAdapter`), `force_unhealthy` (sole callers/pins died with it), and its 8 tests. Net arithmetic: 2795 → +8 (AP-1) → +10 (AP-2) → −19 (AP-3) → −8 (AP-4) = **2786 collected**. The dead `RouterClient.chat()` (`router-client.js`) was deleted inline in AP-3 (Toter Code sofort), not allowlisted.

**`test_ollama_lifecycle.py`:** pins start/stop as pure proxies (module docstring `:30`) — those assertions flip when the desired-state write lands. No probe-related test in that file.

**Stop-gap state:** `router.yaml:12 spark-ollama required: false` (BL-102 stop-gap comment in place). BacklogMaster card text claiming `required: true` is stale — code wins.

## 4. Design

**D1 — Desired-state store (S2-owned; registry.db as substrate).** Ownership: **S2 owns runtime desired-state semantically; registry.db is only the persistence substrate via the persistence framework.** Governance classification (R1.1.2, fixed at introduction): **EC-owned (Operational)** per R1.1.7 — classified by effect (gates probe behavior), sole writer = S2. Expected lifecycle (R1.4.4): Productive; named consumer = D2 health gate. Does not reverse migration 008: `runtime_instances` modeled instance lifecycle / asset inventory; this row is operator intent, in its own table. New minimal table via persistence-framework migration: `runtime_desired_state(runtime_id TEXT PK, desired TEXT CHECK(desired IN ('running','stopped')), updated_at)`. Single row (`ollama`).
**Write semantics (asymmetric, masking-proof — Triangle-required):**
- **Start:** persist `desired=running` FIRST, then Agent2 start. Persist failure → abort with typed error before any Agent2 call (operator retries). Agent2 failure after persist → `desired=running` stands — correct: health goes fail-loud.
- **Stop:** Agent2 stop succeeds FIRST (`raise_for_status`, `ollama.py:226`), then persist `desired=stopped`. Stop failure → nothing persisted. Persist failure after successful stop → typed warning field in the response + ERROR log; `desired` stays `running` → probe noise returns (annoying, safe direction).
- **Wire shape (stable):** error/warning code = `desired_state_persist_failed`. Start persist failure → non-2xx typed error carrying that code, before any Agent2 call. Stop persist failure → 200 with `desired_state_warning: {code: "desired_state_persist_failed"}` (Agent2 stop already happened). The response-field addition is additive-optional; per R1.3, verify AP-locally whether start/stop responses flow through the UI-stable DTO layer (`EC/router/dtos/ui/`) and extend there if so.
**Invariant: every failure mode degrades to *noise*, never to *masking* — stale `stopped` can never hide a should-be-running runtime.**
Read: S2 at health-refresh via existing store plumbing (`service.py:139-192` pattern). **Gate skips only on a successful read of `stopped`; read failure or absent row ⇒ `running` ⇒ probe** (fail-loud). No new telemetry event for the persist-failure edge (σ-Pivot: no channel without consumer) — typed response field + ERROR log suffice. Desired-state gates only the *interpretation of down*: actual=up while desired=stopped (e.g. systemctl start on Spark) stays benign; no reconciliation.

**D2 — Probe gate.** New per-backend flag in `router.yaml backends[]`: `lifecycle: managed` (default absent = unmanaged, behavior unchanged). Gate at top of `refresh_backend_health` (flag threads exactly like `required` from `routes.py:139` — no `_do_probe` signature change): managed + desired=`stopped` → **skip probe entirely**, publish per-backend status `stopped` (benign), no log above DEBUG, reset backoff. Managed + desired=`running` → existing probe path unchanged (fail → unhealthy + ERROR). Aggregation: `stopped` backends count as benign (do not downgrade aggregate).

**D3 — Status model.** Add `"stopped"` to the Literal (`models.py:36`) and to the per-backend probe result model as needed. One-line blast radius per IST.

**D4 — Stop-gap revert.** `spark-ollama required: true` restored. With D1+D2, stopped is benign by desired-state, and a crashed should-be-up Ollama again reads unhealthy+ERROR (the honest signal the stop-gap muted).

**D5 — Retire the legacy chat surface (one cut, Toter Code sofort):** `POST /api/chat` route + handler, `EngineSelector`/`core/engine.py` (+ re-exports `core/__init__.py:26,31`), `probe_backend`, `ChatRequest`/`ChatResponse`/`Message`, `fallback_engine` + `default_engine` config keys (incl. `service.py:272` echo) and their `router.yaml` entries, **windows-ollama backend entry**, the 14 tests, doc surfaces (FACT_SHEET, caddy README, `__init__`/header docstrings). NOT touched: `Spark/tools/benchmark_engines.py` (sibling repo; already broken; noted in §9), historical `workspace/Finished/*.md` (immutable archive). Lifecycle classification (R1.4.5): route + `EngineSelector` + Chat DTOs + config keys + `windows-ollama` = zero active consumers, no documented retention reason → retire (R1.4.3: retention would be debt); `probe_backend` = Deprecated-with-replacement — last consumer (`EngineSelector`) retires in the same cut → trigger fired.

**Explicit non-change:** the live chat lane keeps no health/desired-state gate. Chatting against a stopped Ollama still yields an honest 502; the chat lamp (lifecycle-aware path) already warns. (Deferred, §9.)

## 5. Decisions

**T1 (CLOSED — Triangle approved 2026-07-08, round 1): S2 owns runtime desired-state; registry.db = persistence substrate via persistence framework.**
*Approved unanimously.* 008-intent reading confirmed by both partners (`runtime_instances` = instance-lifecycle/asset model; a single operator-intent row is neither; alternatives — S2-local file, in-memory — rejected on convention break / restart loss). Required adjustment integrated into D1: masking-proof write ordering + fail-loud persist semantics (ChatGPT, blocking).

**T2 (CLOSED — Triangle approved 2026-07-08, round 1): full retirement per D5.**
*Approved unanimously, no adjustments.* Evidence accepted (zero working production callers; external caller broken since 2025-12 unnoticed). Capability delta (engine catalog, `default_engine`, `fallback_engine` chain w/ circular detection, health-gated failover) not preserved without a current consumer — if failover is ever needed it belongs natively in the M² execution router, not a parallel legacy S2 decider. Precedent: BL-093 enforce-or-retire → retire.

**Closed (do not reopen):** gate location (`router.yaml backends[]`, the erroring path — not `runtimes.yaml`); probe-skip over log-demote (blanket ERROR→WARNING would silence a crashed required backend); absent-row default `running`; D1 write ordering (start: persist-first / stop: Agent2-first); no telemetry event for the persist-failure edge; desired-state NOT in curated baseline; no reconciliation of actual-vs-desired; live chat lane untouched.

## 6. Affected Files
| File | Change |
|---|---|
| `EC/registry/migrations/…` (new) | D1 table migration |
| persistence store layer (registry) | D1 accessor (read/write desired) |
| `EC/router/api/ollama.py` | D1 write hooks (start: persist-first pre-Agent2; stop: post-`raise_for_status` `:226`) + typed persist-warning response field; docstring "no S0 status change" drops |
| `EC/router/core/health.py` | D2 gate in `refresh_backend_health`; delete `probe_backend` (D5) |
| `EC/router/api/routes.py` | thread lifecycle flag + desired-state (D2); delete `/api/chat` (D5) |
| `EC/router/api/models.py` | D3 Literal + `stopped`; delete Chat DTOs (D5) |
| `EC/router/core/engine.py` (+`core/__init__.py`) | delete (D5) |
| `EC/router/config/schema.py` | `lifecycle` flag (D2); drop `fallback_engine`/`default_engine` (D5) |
| `EC/router/config/router.yaml` | `lifecycle: managed` on spark-ollama; `required: true` revert (D4); drop windows-ollama + dead keys (D5) |
| `EC/router/service.py` | drop `default_engine` echo (`:272`) |
| tests | flip 2 in `test_ollama_lifecycle.py`; delete 14; add gate/store/aggregation tests |
| `EC/router/FACT_SHEET.md`, `EC/caddy/README.md` | D5 doc updates |

## 7. Work Packages
- **AP-0:** branch `feature/bl-102-lifecycle-health`.
- **AP-1 — Desired-state:** migration (**dry-run mandatory** — DB migration class) + store accessor + write hooks per D1 ordering + flip the two `test_ollama_lifecycle.py` pins + store/hook tests incl. **persist-failure test** (stop OK + write fails → typed warning, `desired` stays `running`; start persist fails → typed error, no Agent2 call). **Migration/recovery sanity:** table migrates via the standard `migrate up` chain; registry `recover`/baseline import must not choke on it; desired-state deliberately NOT in the curated baseline (transient operator intent — absent after reconstruction ⇒ default `running`, documented in the migration header **and pinned by a recovery-sanity test**: reconstructed/rowless DB ⇒ gate defaults to probe — not comment-only). Commit `feat(router)`.
- **AP-2 — Probe gate:** `lifecycle` flag (schema+yaml) + gate in `refresh_backend_health` + `stopped` Literal + aggregation benign-handling + stop-gap revert (`required: true`) + additive `test_health.py` cases (skip at stopped / ERROR at running+down / absent-row default / store-read failure ⇒ probe / unmanaged unchanged — **synthetic unmanaged fixture, NOT windows-ollama**, which AP-3 deletes). Commit `feat(router)`.
- **AP-3 — Retire:** D5 in one commit (route, engine, probe_backend, DTOs, config keys, windows-ollama, 14 tests, docs). Repo-wide import-drop grep (`engine.` with dot) as acceptance. Commit `refactor(router)`.
- **AP-4 — Findings Collector:** grab-bag (ceiling: one AP, no design work).
- **AP-5 — Docs + merge:** master.md §6 + baseline, FACT_SHEET final pass, **live smoke = merge gate**, `--no-ff` merge, tag.

Full suite (Golden Path §3, admin PowerShell) green = commit gate for every AP.

## 8. Testing
- Baseline arithmetic: 2795 → −14 (AP-3) +N additive (AP-1/2); final number recorded at AP-5.
- **Live smoke (merge gate) — PASSED 2026-07-08, 5/5:** (0) precondition: `migrate up --db registry` on the live machine first — preflight blocks boot on `schema_drift` otherwise (encountered + resolved; this step is part of the merge ritual for any BL carrying a registry migration); (1) stop Ollama via UI → `/api/health` aggregate `stopped` + `spark-ollama: "stopped"` (single-required-backend case; the v1.0 phrasing 'aggregate healthy' assumed ≥2 required backends — corrected), zero ERROR across ≥2 poll cycles; (2) crash-sim while desired=running (systemctl stop on Spark) → unhealthy + ERROR restored; (3) UI start → healthy again; (4) chat lamp unchanged (lifecycle-aware path locked chat correctly while daemon down); (5) restart smoke: Workbench restart with persisted `desired=stopped` → still `stopped`, zero ERROR.

## 9. Deferred (deliberate, no backlog entries unless pulled)
- Chat-lane fail-fast at desired=stopped (502 today is honest; lamp warns — revisit only on operator pain).
- `Spark/tools/benchmark_engines.py`: broken since 2025-12 (400s), will hit 404 after AP-3 — no functional regression. No backlog entry; **andock at the next Spark/tools housekeeping touch.**
- Generalizing desired-state to other runtimes (single-row table generalizes trivially if needed).
- Health staleness without an `/api/health` poller: no background loop exists (pre-existing IST, not BL-102); observed live — the cache freezes on the last value when the active UI view doesn't poll `/api/health`. Revisit only on operator pain.

## 10. Handoff (cold-start contract)
Decided (don't reopen): §5 Closed list + T1/T2 (Triangle unanimous; D1 adjustment + wire shape integrated; 4b/4c passed with adjustments folded in). Frozen (don't re-scan): §3 IST. Open: none. Next: persist this version → AP-0 (branch) → AP-1 work order. Baseline 2795. Reference: this doc; `workspace/BacklogMaster.md` BL-102 card (stale on `required` flag — this doc supersedes); cross-link BL-087/ClientLauncher (start/stop + health-poll UI live there).
