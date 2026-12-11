# Router vNext - Fact Sheet

**Component:** os_organism.EC.router  
**Fact Sheet Version:** v2.8.0
**Status:** Stable

---

## Interface

### Legacy Endpoints (`/api/*` — router.yaml engines)

| Endpoint | Method | Purpose | Response |
|----------|--------|---------|----------|
| `/api/models` | GET | List configured engines | `{"engines": [{"id", "display_name", "available", ...}]}` |
| `/api/health` | GET | Service + backend health (cached) | `{"status": "starting|healthy|degraded|unhealthy|stopped", "backends": {...}}` |

### Own release identity (BL-202 AP-3)

Synchronous `api/routes.py::get_os_release`, GET `/api/release`, uses the existing
`/api` router and route-local `api/models.py::OsReleaseResponse` (strict types,
extra fields forbidden). HTTP 200, `Cache-Control: no-store`, exact payload:
`{kind: "release" | "development" | "unknown", tag: string | null, rehearsal: boolean | null}`.
Validated own `release_identity()` gives exact tag/rehearsal. Missing manifest
gives development only when `dev_checkout_refusal()` positively proves checkout;
otherwise unknown. Development/unknown have null tag/rehearsal. Manifest errors
and expected OSError failures give unknown without exception details; unexpected
programming defects propagate. Blank, >128-character, Unicode control/format
tags give unknown; safe tags are preserved verbatim with no semver inference.

Helpers receive no root argument and retain their import-bound own-code root.
No BundleRoot/env/current-junction substitution, production admission, manager,
config/state/Registry/database/device/network read. The route has no cache or
periodic behavior; it reads own manifest on each request independently of health
and heavy/status. Existing routes, DTOs, CORS/Access/proxy policy are unchanged.
No paths, commits, digests or error details are exposed. This classifies the
responding Router's code, not productive admission or every service's identity.
`tests/test_api_release.py` uses TestClient with the actual router and isolated
roots through persistence's existing `_code_root` seam, real manifest validation,
foreign BundleRoot, refusal sentinels and closed-payload/no-store assertions.

### Heavy Slot Endpoints (`/api/heavy/*`)

| Endpoint | Method | Purpose | Response |
|----------|--------|---------|----------|
| `/api/heavy/profiles` | GET | List Heavy profiles (live from Registry) | `{"profiles": [{"id", "runtime", "display", "model_name", "max_seq_len", "worker_capable"}]}` — no capability flags; worker eligibility is `worker_capable` alone |
| `/api/heavy/status` | GET | Lifecycle + control snapshot | `RuntimeStatusUiDTO` — 15 required fields, see Reconciliation |
| `/api/heavy/load` | POST | Start profile (async, 202) | `HeavyLoadResponse`; 400 unknown profile, 409 refused. A **deploy** refusal's 409 `detail` is an object (see Deploy gate); the three other refusals keep their plain-string details |
| `/api/heavy/stop` | POST | Stop the canonical target | `HeavyStopResponse{ok, was_running, was_cancelled, reason}`; 409 when no target resolves |
| `/api/heavy/refresh` | POST | Operator re-reconciliation | `HeavyRefreshResponse{control_state, readiness, attached_profile_id, instance_id, diagnostics}`; 409 when busy |
| `/api/heavy/resolve-preview` | POST | Preview parameter resolution | `HeavyResolvePreviewResponse` (ok/agent_down/agent_error via `status`, all 200; `effective_launch`/`ui_schema` opaque pass-through). Degraded `errors[0].code`: `AGENT_DOWN` (unreachable), `AGENT_SPEC_NOT_FOUND` (status `agent_error`; the Agent's own 404 `Profile not found` answer — the device holds no Spec for the profile, a deploy-state fact), `AGENT_ERROR` (every other Agent HTTP error, incl. a 404 without that answer). A start (`_resolve_phase`) maps the same answer to `last_error` `AGENT_RESOLVE_SPEC_NOT_FOUND: …` instead of `AGENT_RESOLVE_FAILED` |
| `/api/heavy/chat` | POST | Chat with Heavy runtime | `{"content", "model", "tokens", "context_trimmed", "messages_dropped"}`. Temperature sent upstream (`HeavyChatRequest.effective_temperature`): an explicitly sent `temperature` wins, including `0.0` (detected via `model_fields_set`); omitted → the active profile's `default_temperature`; `0.7` (`HEAVY_CHAT_FALLBACK_TEMPERATURE`) only when the profile states none. `max_tokens` follows the same rule (`HeavyChatRequest.effective_max_tokens`): sent value wins (`model_fields_set`) → the active profile's `default_max_tokens` (`ProfileConfig.default_max_tokens`) → `2048` (`HEAVY_CHAT_FALLBACK_MAX_TOKENS`) only when the profile states none. The resolved value is computed once and used both for the context-fit truncation budget (`max_seq_len − max_tokens − 256`) and in the runtime call |

### RuntimeLaunch projection endpoints

| Endpoint | Method | Purpose | Response |
|----------|--------|---------|----------|
| `/api/profiles` | GET | Read-only productive profile/status projection **+ derived deploy state** | `RuntimeProfileDTO[]`; 503 no store or no manager. `container_image`/`runtime_version` verbatim; also `runtime_release: str`, derived by EC (`RuntimeInstance.runtime_release`) from the stored image reference only: `repo:tag` or `repo:tag@sha256:…` → `<family> <tag>` (`vLLM 26.07-py3`, `TRT-LLM 1.3.0rc25.dev2026081200`, other repos named as themselves), a bare digest → `release unknown (<repo>@sha256:<12 hex>)`, none → `release unknown` |
| `/api/profiles/token` | GET | Opaque change token for that listing — **one Registry read, no device call** | `ProfilesTokenResponse`; 503 no store (a manager is neither used nor required) |
| `/api/clients/{slot_id}/status` | GET | Per-slot active profile/status projection | `ClientRuntimeStatusDTO` |
| `/api/profiles/deploy` | POST | Redeploy ONE client's **whole** profile bundle | `ClientDeployResponse`; 409 operation in progress, 503 no store/manager or unreadable binding file |

There is no `/api/profiles/{profile_id}` write route, and `/api/profiles/deploy`
is not one: its unit is the CLIENT, never a profile (see Client bundle
redeploy). `RuntimeProfileDTO`
contains identity, display, the runtime build (`container_image`,
`runtime_version` — raw Registry values, never parsed or derived),
`worker_capable`, lifecycle status, and the Assessment-owned read-only
`kv_cache_budget_ui_max` operator ceiling. It does not project writable
`*_ui_value` fields or other launch/UI-value columns.

`kv_cache_budget_ui_max` is **nullable** and is never coalesced. The column is
nullable in the DB and `add-instance` cannot set it; a required `float` would
make ONE staged row raise inside `dtos/ui/factory.runtime_instance_to_profile_dto`
and take the WHOLE listing down with a 500. `0.0` is a real ceiling meaning
"no KV budget permitted", so substituting it would put an Assessment ruling
nobody made on the wire. `container_image` and `runtime_version` are nullable
for the same reason: a staged row carries neither.

#### `GET /api/profiles/token`

The cheapest honest answer to *has the listing changed*. `sha256` over
`runtime_profile_id` + `last_updated` of every row, sorted by id — the
Registry read and nothing else. Response
`ProfilesTokenResponse{token, profile_count}` in **`api/models.py`**, beside
`HealthResponse`, not in `dtos/ui`: it is a route-local cache validator with
one consumer, not a published UI contract.

**The absence of a device read is the contract**, not an optimisation:
`/api/profiles` costs one bounded agent read per device per request, so a UI
polling it for change detection would put the 3.0 s inventory budget on a
timer. This route therefore needs no `RuntimeManager` and asks for
none; `tests/test_api_profiles.py::TestProfilesToken` drives it against a
manager stand-in that raises on **any** attribute access.

The token is **opaque**: compare for equality, never parse, never order two of
them. It moves on add, delete and every sanctioned update (`update_instance`
stamps `last_updated` on every write it performs) and on a row swapped at
constant count; it does not move on row order. `profile_count` is beside it for
diagnosis, never as a second signal — a swap leaves it identical.

#### Deploy axis on `RuntimeProfileDTO`

Two axes, separately sourced and neither derivable from the other.
`runtime_status` is the per-profile LIFECYCLE axis, read from the Registry row.
`deploy_state` + `deploy_reason` are the DEPLOY axis, **derived per request and
never stored**: a deploy state is a statement about a device at an instant.

| Field | Closed values |
|---|---|
| `deploy_state` | `NOT_GENERATABLE` · `UNVERIFIED` · `NOT_DEPLOYED` · `STALE` · `DEPLOYED` (`core/deploy_state.DeployState`), or `null` |
| `deploy_reason` | `{code, source_code, field}` (`DeployReasonDTO`, `extra="forbid"`), or `null` |
| `deploy_reason.code` | `REGISTRY_ROW_NOT_GENERATABLE` · `PROFILE_NOT_PROJECTABLE` · `CLIENT_UNBOUND` · `AGENT_UNREACHABLE` · `AGENT_TOO_OLD` · `REVISION_NOT_REPORTED` · `AGENT_INVENTORY_INCOMPLETE` · `PROFILE_ABSENT_ON_DEVICE` · `REVISION_MISMATCH` · `REVISION_MATCHES` (`core/deploy_state.DeployReason`) |

Both are the enums themselves, not a restatement of their spellings, and both
are **required of the producer with no default** — the same discipline the
control axis on `RuntimeStatusUiDTO` follows. `source_code` / `field` are the
producing layer's own code and the column it names (`REQUIRED_FIELD_NULL` /
`dtype`, `REGISTRY_PROFILE_PROJECTION_ERROR` / `context_ui_max`); they are `null`
where the reason alone is the whole answer, unlike the internal `DeployVerdict`
which spells that `""`.

`null` on **both** fields means the derivation covered no such row — an
always-on runtime, or a row that left the Registry between the listing read and
the derivation read. It never means "unknown": `UNVERIFIED` says that.

**Read budget on the listing.** `RuntimeManager.get_profile_deploy_states()`
issues **exactly ONE agent read per agent URL per request** — not one per
profile — bounded by `DEFAULT_INVENTORY_TIMEOUT = 3.0 s`
(`core/_inventory.py`). Nothing is cached: each request reads again. The budget
is a ceiling on the ANSWER, not a condition for one — a device that does not
reply in time yields `UNVERIFIED / AGENT_UNREACHABLE` for its profiles and the
listing still returns **200**.

**LIMIT — the deploy axis is checked ON DEMAND, never on a schedule.** A
`deploy_state` is derived only when something asks: a `GET /api/profiles`
listing, the operator pressing **Refresh** (which is that same listing), and
the start gate for the one profile being started. **There is no periodic agent
poll and no background device health check anywhere in the Router.** Three
consequences an operator has to know:

* a value on screen is as old as the last listing, not as old as the last
  second. A device that went down since is still shown as `DEPLOYED` until
  something re-reads it;
* nothing detects a device drifting while nobody is looking. Divergence is
  discovered at the next listing, not when it happens;
* `GET /api/profiles/token` does **not** close this gap and is not meant to.
  It watches the REGISTRY rows, at one Registry read and no device call, so it
  fires when the desired state moves and stays silent when the DEVICE moves.

This is a deliberate ceiling, not a missing feature: the listing costs one
bounded agent read per device per request, so putting it on a timer would make
the workbench poll every device forever for an answer nobody asked for.

**The two profile lists stay separate.** This route lists RAW Registry rows and
looks the verdict up beside them; it is never a filter over the manager's
projection. That keeps every row visible: a row that cannot be generated or
cannot be projected **stays listed**, carrying `NOT_GENERATABLE` and the field
that names the problem, where a projection-backed listing would have dropped
the rows the operator most needs to see.

`can_start` stays the scope-global heavy-slot predicate; a structural test
fails if a deploy state ever enters it.

### Ollama Endpoints (`/api/ollama/*`)

| Endpoint | Method | Purpose | Response |
|----------|--------|---------|----------|
| `/api/ollama/models` | GET | Installed Ollama models (via Agent2) | `{"models": [{"id", "display"}]}` |
| `/api/ollama/chat` | POST | Chat via Ollama | `{"content", "model", "tokens"}` |
| `/api/ollama/start` | POST | Start Ollama daemon via Agent2 | `{"status": "started"}` |
| `/api/ollama/stop` | POST | Stop Ollama daemon via Agent2 | `{"status": "stopped"}` |
| `/api/ollama/status` | GET | Ollama daemon status via Agent2 | `{"active": true|false}` |

**Start/stop confirm the action, not just the status code.** Agent2 answers a
failed `systemctl` action with HTTP 200 and `success: false`, so after
`raise_for_status` the Router reads the body (`api/ollama._require_agent_success`):
not a JSON object → 502 `{"code": "AGENT_MALFORMED_RESPONSE"}`; `success` not
`true` → 502 `{"code": "AGENT_ACTION_FAILED", "message": <the Agent's message>}`.
An Agent HTTP error is 502, unreachable 503, timeout 504. Start persists
desired `running` before calling Agent2 (a persist failure is 500
`desired_state_persist_failed`, Agent2 not called). Stop persists desired
`stopped` only after the success check, so a refused stop leaves the desired
state untouched; a persist failure after a confirmed stop is 200 with
`desired_state_warning`.

---

## State

**No persistent Router state.** Memory is not carried across a restart; it is
RECONSTRUCTED from Registry rows plus a fresh device observation (below).

| State | Location | Details |
|-------|----------|---------|
| Heavy Slot | `RuntimeManager` | STOPPED → STARTING → CHECKING → WARMING → READY → STOPPING → STOPPED; ERROR from any; RUNNING from re-acquisition |
| Control axis | `RuntimeManager` | `ControlState` + `ReadinessState` + `instance_id` — transient, never persisted |
| Health Cache | `HealthProber._cache` | TTL-based, exponential backoff (30s → 600s cap) |
| Profiles | S0 Registry DB | Per-request fresh read (WAL-safe, no startup cache) |

**Exclusivity:** Max 1 Heavy profile active. `try_begin_load()` gates concurrency. S0 enforces exclusive slot atomically.

---

## Runtime State Reconciliation

Control is not persisted; it is reconstructed at startup from Registry rows + a fresh device observation. Chain (`service.py` lifespan):
`bootstrap.reconcile_runtime_state_at_startup` → `core/_reconciler.reconcile_heavy_scope` → `RuntimeManager.reconcile_control` → `.evaluate_readiness`

| Step | Contract |
|---|---|
| `bootstrap.select_heavy_rows` | subset = `runtime not in ALWAYS_ON_RUNTIMES`; no status filter; never raises |
| `_reconciler.reconcile_heavy_scope` | observe concurrently (bound 8, `DEFAULT_MAX_CONCURRENT_OBSERVATIONS`), write serially; one `RowReconcileResult` per row, input order; writes only `ABSENT → OFF`; imports no config/Registry |
| `.reconcile_control` | scope-global verdict; Registry commit precedes memory publish |
| `.evaluate_readiness` | pure `_health.health_poll`/`warmup`; never gates or rolls back the attach |

`ReconcileAction` = `WROTE_OFF` · `NOOP_OFF` · `NO_WRITE_ALIVE` · `NO_WRITE_INDETERMINATE` · `NO_WORKLOAD` · `WRITE_FAILED`

| Rows | Verdict |
|---|---|
| 1 × `NO_WRITE_ALIVE`, rest conclusively absent | attach → `RUNNING` + `CONTROLLED` |
| 0 live, all conclusive | `STOPPED` + `CONTROLLED` |
| any inconclusive · unknown action · >1 live | `UNRESOLVED`, no attach |
| `NO_WORKLOAD` | **does not vote** — dropped before the verdict, and from its diagnostic |

**`NO_WORKLOAD`.** `_reconciler.names_no_workload(row)`
= blank `container_name` **AND** persisted `runtime_status == "OFF"`. Both
clauses: the first says no container can exist under a name the row does not
have (a launch projects from a row the emitter accepted, and the emitter
requires the column); the second closes a row whose name was CLEARED after
something ran — no CLI path does that, `store.update_instance` can. It is the
only non-voting action, held in an EXPLICIT set
(`RuntimeManager._NON_VOTING_ACTIONS`) because `reconcile_control` reads any
action it does not recognise as inconclusive. Generatability is **not** the
test: a row can fail to generate on `dtype` or `SCRIPT_NAME_MISMATCH` while
naming a container that once ran, and excluding that one would claim an
absence nobody observed. A scope of only such rows is `CONTROLLED`, for the
reason an empty scope is — so one staged `add-instance` row cannot refuse the
Start of every profile.

**Axes.** `HeavyState` (`config/runtimes_schema.py`) STOPPED·STARTING·CHECKING·WARMING·READY·**RUNNING**·STOPPING·ERROR · `ControlState` (same file) RECONCILING·CONTROLLED·UNRESOLVED, transient, never persisted · `ReadinessState` (`core/_observation.py`) READY·NOT_READY·INDETERMINATE · `HealthVerdict` (`core/_health.py`) READY·TIMEOUT·CANCELLED·CONTAINER_EXITED

`HealthVerdict` is the complete verdict domain of `health_poll`, declared once
by the producing module and carried by every hop that relays it
(`_health_poll`, `_readiness_health`). It is a `Literal` of `str` values, not an
`Enum`: the verdicts stay ordinary strings, so a `== "READY"` comparison
anywhere in the chain keeps comparing plain strings.

| HeavyState | ControlState | Readiness | Meaning |
|---|---|---|---|
| `RUNNING` | `CONTROLLED` | `INDETERMINATE` | re-acquired, readiness pending |
| `RUNNING` | `CONTROLLED` | `NOT_READY` | alive, controllable, not serving |
| `READY` | `CONTROLLED` | `READY` | fully serving |
| `STOPPED` | `CONTROLLED` | `INDETERMINATE` | idle and fully settled — the quiet-boot state. Nothing is attached, so there is no workload for readiness to describe; `NOT_READY` means *attached* and not serving, and `evaluate_readiness` is not even called with nothing attached (`reconcile_control`, `_refresh_locked`) |
| any | `UNRESOLVED` | any | control truth insufficient |

**Commands** (`api/heavy.py` → `core/runtime_manager.py`)

| | Sequence | Refusal |
|---|---|---|
| START `/load` | request: `start_refusal` → `can_start()` → deploy pre-flight (`deploy_refusal`) → `try_begin_load`; task (`load_profile`): `_deploy_gate` → `_resolve_phase` → `_pre_start_cleanup` → `_start_observation_gate` (proceeds only on verified `ABSENT`) → `_start_phase` → `_health_phase` → `_warmup_phase` → `_capture_started_incarnation` | 400 unknown profile · 409 refusal, busy, `can_start` false, deploy refusal · gate refusal changes no state |
| STOP `/stop` | `resolve_stop_target` (persisted facts only) → `_verify_attached_incarnation` → stop script (exit code = hint, not verdict) → `_observe_target` → `ABSENT` only → reconciler writes OFF | 409 no target, replaced incarnation · non-`ABSENT` → `UNRESOLVED`, no write · no unconditional OFF write |
| REFRESH `/refresh` | claims `_active_task` → `RECONCILING` → observe → verdict → readiness | 409 busy · terminal state never `RECONCILING` · no background loop |

| Predicate | True when |
|---|---|
| `can_start` | `CONTROLLED` ∧ nothing attached ∧ idle |
| `can_stop` | busy → `_state ∈ {STARTING, CHECKING, WARMING}` (stop = cancel); else `resolve_stop_target() is not None`, any `ControlState` |
| `can_refresh` | not `RECONCILING` ∧ idle |

`_settle_cancelled_stop` re-reads `ok:false` → `ok:true` + `reason` iff: this call cancelled a load ∧ no target remains ∧ `CONTROLLED` ∧ nothing attached ∧ `STOPPED`.

**Script calls.** Start and stop scripts go through Agent
`POST /runtime/exec-script` with `AGENT_SCRIPT_TIMEOUT_SEC = 150` s
(`core/runtime_manager.py`), longer than the Agent's own 120 s script
timeout, so the Agent's verdict arrives before the Router stops waiting. A
killed script comes back as HTTP 200 `{returncode: -1, timed_out: true}`; its
Docker effect may already have happened, so a timeout is never read as a
failure:

| Script | `timed_out: true` | non-zero `returncode` |
|---|---|---|
| start (`_start_phase`) | warning, no failure report, on to the health poll and its alive-guard | `ERROR`, Registry `ERROR`, `/report-failure` `SCRIPT_FAILED`, abort |
| stop (`_run_stop_script`) | warning, then the typed observation as for any stop: OFF only on verified `ABSENT`, otherwise `UNRESOLVED` with a reason | same — the exit code is a hint, the observation is the verdict |

**Logging.** `service.py` sets the `httpx` and `httpx2` loggers to WARNING,
so per-request client lines stay out of the Router log. The status read behind
`can_stop` resolves the stop target with `log_absence=False`; only a stop
command logs `No canonical stop target: …`.

**Contracts** (`dtos/ui/runtime.py`)

| Response | Fields |
|---|---|
| `RuntimeStatusUiDTO` (15, all required) | `state` `active_profile_id` `active_runtime` `since` `last_error` `activity` `health_checks` `warnings` `control_state` `readiness` `instance_id` `can_start` `can_stop` `can_refresh` `control_diagnostic` (set only while `UNRESOLVED`) |
| `HeavyStopResponse` | `ok` `was_running` `was_cancelled` `reason` |
| `HeavyRefreshResponse` | `control_state` `readiness` `attached_profile_id` `instance_id` `diagnostics` |

**Test evidence**

| File | Pins |
|---|---|
| `test_runtime_observation_client.py` | passthrough; every client failure → `INDETERMINATE`; alive-guard confinement |
| `test_runtime_reconciler.py` · `test_bootstrap.py` | status × presence matrix; only `ABSENT` writes; write-failure isolation; N rows = 1 timeout; scope selection; migrated-Registry walk |
| `test_control_reconciliation.py` · `test_readiness_evaluation.py` | verdict matrix; commit-before-publish; attach from every status; readiness bound; process loss via reconciler |
| `test_start_gate.py` · `test_stop_resolution.py` | refusals before any Agent call; gate over all three presences; incarnation capture + mismatch; OFF only after `ABSENT` |
| `test_refresh_and_availability.py` | refresh both directions; 200/409; `can_*` truth table |
| `test_restart_matrix.py` | real Agent on loopback, zero routes shadowed; 11-cell matrix, multi-live, writer failure, loss mid-readiness, Agent-down, mismatch, `since` |
| `test_dtos_ui.py` · `test_api_heavy_status.py` · `test_runtime_launch_contract.py` | DTO field sets; UI gating |

---

## Config

### router.yaml (Router-owned: backends, engines, health)

| Key | Purpose |
|-----|---------|
| `backends[]` | Backend definitions (id, base_url, health_endpoint, required, lifecycle, runtime_id) |
| `engines[]` | Engine definitions (id, backend, model) |
| `runtime.cors_origins[]` | Additive Router-owned CORS origins; Access origin is derived first |
| `runtime.log_level` | Router logging level |
| `health.*` | cache_ttl_s, http_timeout_s, retry_backoff_s |

`router.yaml` is parsed strictly: a mapping that declares one key twice is
refused as invalid YAML syntax, naming the file, rather than resolved
last-wins. A duplicated `backends` or `health` block would otherwise silently
discard the first declaration and the service would start on a configuration
nobody wrote.

### Registry DB (Heavy + Ollama — primary source)

Heavy profiles and Ollama models come from S0 Registry DB
(`state_root.registry_db_path()` = `<data_dir>\registry\registry.db`; productive
`<StateRoot>\registry\`). Startup opens one `RegistryStore` and injects it
into the `RuntimeManager`, which reads it per request (no startup cache); a
manager built without an injected store opens a fresh `RegistryStore` per read.
Registry owns the Heavy context ceiling (`context_ui_max`, projected as
`ProfileConfig.max_seq_len`), worker eligibility (`worker_capable`, the one
source), the qualified `default_temperature` and `default_max_tokens`, and
warmup values. Router validates those facts and projects them directly: a
missing/invalid sequence length or warmup raises sanitized
`RegistryProfileProjectionError`. The Registry carries no `capabilities`
column (dropped by migration `013_bl157_drop_capabilities.sql`) and the Router
projects no capability flags. Router supplies no `8192` or warmup fallback.
Ordinary status write-back stays fire-and-forget; reconciliation writes do NOT
— an attach commits and is checked before memory is published.

#### One unprojectable row is contained

`runtimes_loader.project_heavy_profiles()` is the single Heavy projection
pass. Boot (`load_from_registry`) and the live read
(`RuntimeManager._get_live_profiles`) both go through it and hold no row loop
of their own, so the two cannot answer differently about the same database.

A `RegistryProfileProjectionError` is a statement about ONE row, so the pass
catches that type alone, at the row, and continues. The refused row is left
out of this pass, logged at WARNING with its profile id and field, and
recorded as a `ProfileProjectionIssue` (`runtime_profile_id`, `error_code`
from the closed `ProfileProjectionErrorCode` set, `field`). Boot succeeds;
Router starts with whatever projected. Zero Heavy profiles is a legal
outcome — the Router may start against an empty Registry — and the issue set
is what distinguishes an empty Registry from a refused one. No profile is
skipped silently.

Every other exception still propagates. An unreadable or structurally
unavailable Registry is not a row fact and remains **FATAL at startup**:
`service.py` turns any failure of the Registry load into a `RuntimeError` and
catches `RegistryProfileProjectionError` nowhere. The open itself refuses
before any SQLite connection (`RegistryOpenRefused`, `EC/registry/store.py`),
and both the `FATAL: Registry load failed: …` line and the `RuntimeError` name
the code, which leads the message:

| Code | Means |
|---|---|
| `REGISTRY_MISSING` | the DB is absent; it is never created empty |
| `NOT_PRODUCTION_ROOT` | a marked productive state root was opened by code that is not the active production release |

A `RuntimeManager` without an injected store (tests) logs the same code on its
per-read opens and keeps its control flow: the live profile read logs
`Registry DB unavailable for profile read: <code>: …` and answers no profiles,
and stop-target resolution logs `Stop target resolution could not read the
Registry (<type>: <code>: …)` and answers "no target". `_project_row` — the
single-row attach path — is deliberately NOT contained: a request to load one
named profile fails with that row's named error rather than resolving to
nothing.

`RuntimeManager.get_profile_projection_issues()` returns the issues of the
CURRENT pass and runs one to answer, so the snapshot is never stale and never
history: a repaired row loses its issue on the next read, and a fail-closed
read (Registry unavailable) reports zero profiles and zero issues, because no
row was looked at. The record is internal state for deploy-state readers; it
changes no DTO, endpoint, or UI surface.

#### Profile deploy state — derived, never stored

`core/deploy_state.py` answers, per Heavy profile, **is this on its device and
at which revision**. Every answer is recomputed from what was just read; no
field anywhere remembers one, because a stored deploy state is a claim that
outlives the fact it describes.

**Four inputs, one pure function.** `derive_deploy_state(row, refusals,
projection_issue, read)` has no I/O, no clock and no manager state:

| Input | Source |
|---|---|
| `row` | the raw Registry row (`RuntimeInstance`) |
| `refusals` | `check_generatable(row)`, imported from the `registry.generator` **package** — pure, but emitter-dependent, so the caller runs it. ONE import, and deliberately nothing narrower: the package registers its own emitters, so the Router never names a runtime family and a third emitter needs no edit here |
| `projection_issue` | the row's `ProfileProjectionIssue` from the projection pass, or `None` |
| `read` | the `InventoryRead` for that row's device |

**Five states, each with a closed reason set.** First match wins; the order is
the design, not a preference.

| State | Reason | Means |
|---|---|---|
| `NOT_GENERATABLE` | `REGISTRY_ROW_NOT_GENERATABLE` | the row refuses to generate; carries the generator's own `code` + `field` |
| | `PROFILE_NOT_PROJECTABLE` | the Router refuses to project it; carries the projection issue's `error_code` + `field` |
| `UNVERIFIED` | `CLIENT_UNBOUND` | the row names no client, so no device answers for it |
| | `AGENT_UNREACHABLE` | the device did not answer usably |
| | `AGENT_TOO_OLD` | the agent predates 1.0.10 and serves no inventory |
| | `REVISION_NOT_REPORTED` | listed, but the agent cannot say which version |
| | `AGENT_INVENTORY_INCOMPLETE` | absent from an inventory that was not complete |
| `NOT_DEPLOYED` | `PROFILE_ABSENT_ON_DEVICE` | absent from a **complete** inventory |
| `STALE` | `REVISION_MISMATCH` | held at a different revision than the row describes |
| `DEPLOYED` | `REVISION_MATCHES` | held at exactly that revision |

`UNVERIFIED` is **never** read as absence. `NOT_DEPLOYED` is the only state
entitled to claim it, and only because the agent said `inventory_complete`.
Generatability is asked first for a second reason: `check_generatable` runs the
emitter, which computes `profile_revision(row)` while building the Spec, so a
row with no refusals has provably already had its revision computed.

**The read.** `core/_inventory.read_profile_inventory(agent_url)` performs ONE
`GET /profiles`, schema-validated against a mirror of the agent 1.0.10
contract, and is TOTAL in the sense `observe_runtime` is — no exception
escapes. Timeout, transport fault, non-JSON body, schema violation and any
status error other than 404 become `AGENT_UNREACHABLE`; **404 alone** becomes
`AGENT_TOO_OLD`, because an agent without the endpoint is an undone deploy and
not a broken machine.

**Read budget: 3.0 s** (`DEFAULT_INVENTORY_TIMEOUT`), deliberately tighter than
the 10 s `observe_runtime` default. An observation interrogates Docker about a
live container; an inventory is a sorted listing of a handful of YAML files in
one local directory. A reply that has not arrived in three seconds is an agent
not answering, and this read sits behind a per-profile listing where ten
seconds spent to learn "unverified" is the worse trade. Being impatient is
cheap here because every failure lands in `UNVERIFIED` — an honest "cannot
say", never a claim of absence.

**One read per device, not per row.** `RuntimeManager.get_profile_deploy_states()`
returns `{runtime_profile_id: DeployVerdict}` for all Heavy rows and memoises
the inventory read by agent URL for the duration of the call. The Router
addresses one agent (`service.py` binds one `agent_url` per process), so every
client resolves to that URL; the memo is keyed on the URL rather than the
client precisely so two clients on one agent share a read and a future
per-client agent does not.

**The two profile lists stay separate.** `/api/profiles` keeps reading raw
Registry rows through `dtos/ui/factory.py`.

#### The deploy gate on the start path

**A Heavy start proceeds only for a profile the device currently confirms at
the exact revision the Registry describes.** Only `DEPLOYED` passes; every
other state — including every flavour of "cannot tell" — refuses.

**Two checks, and both are needed.**

| Where | When | Answer |
|---|---|---|
| `POST /api/heavy/load` pre-flight | with the other refusals, **before `try_begin_load`** | **409**, object `detail` |
| `RuntimeManager.load_profile` | **first inside the operation**, after ownership is held and before `resolve` and `cleanup` | `{"ok": false, "reason": …, "deploy": {…}}` |

Neither replaces the other. Without the pre-flight, `/load` would answer 202
and the task would decline in a log line nobody reads. Without the in-task
gate, the state could change in the moment between the request and the task:
the device is shared and a deploy can land mid-request. The task therefore
re-asks rather than trusting an answer one round trip old, which costs one
extra inventory read and buys the only guarantee that matters at the moment the
start actually happens.

**Why it cannot be folded into `/resolve`.** For a `STALE` profile `/resolve`
**succeeds**: the agent validates the Spec it is holding, which is the old one.
The Router would resolve cleanly, run `cleanup`, and start the profile the
device happens to have rather than the one that was asked for. The gate is
placed ahead of both because both have side-effect potential, and a refusal
must land while nothing has happened yet.

**Refusal shape.** Every deploy refusal carries the state and reason as closed
values, so a caller never parses text:

```json
{"error": "deploy_state_refused", "profile_id": "…",
 "message": "Refusing to start …",
 "deploy_state": "UNVERIFIED", "deploy_reason": "AGENT_TOO_OLD",
 "source_code": "", "field": ""}
```

The 409 `detail` object and the task result's `deploy` key carry the **same**
four typed fields from the same builder, and `message` is the same sentence as
the task result's `reason` — a client written against one works against the
other. `source_code` and `field` are always present and empty where the reason
alone is the whole answer. **The three other refusals keep a plain-string
`detail`**: `start_refusal` (scope not `CONTROLLED`, another operation in
progress), `can_start` false, and a busy `try_begin_load`. `start_refusal`
stays a pure, cheap pre-flight with no I/O, and a structural test fails if any
is added.

An unknown or unprojectable profile stays **400** — `start_refusal` raises
before the deploy check is consulted. `can_start`, stop, cleanup, the start
observation gate and health are independent of the deploy gate.

**Operational consequence.** An agent older than **1.0.10** answers 404 on
`/profiles`, so against such a device **every Heavy start is refused**
`UNVERIFIED / AGENT_TOO_OLD`. That is the gate working as specified, not a
fault: the Router will not start a runtime whose Spec on the device it cannot
confirm. An agent version reaches a device only through the operator-invoked
`deploy build --kind full` + `deploy deploy` (`EC/device_agents` FACT_SHEET).

**Test seam.** `RuntimeManager(read_inventory=…)` injects the reader, beside
the `observe=` seam it mirrors. Every router test suite that reaches an
inventory read supplies one — via `load_profile`, `deploy_verdict`,
`deploy_refusal`, `get_profile_deploy_states`, or the `/api/profiles` listing —
and `test_deploy_gate.TestTheDeviceReadingPathsCannotReachTheNetwork` fails if
a manager in such a suite omits it. Without the seam a unit test would open a
socket to whatever `agent_url` names.

`get_last_deploy_refusal()` holds the typed verdict that last refused a start.
No DTO carries it: the deploy axis is on the LISTING instead, where every
profile answers for itself rather than only the one that was refused last.

#### Client bundle redeploy — `POST /api/profiles/deploy`

Re-runs reconcile for one client so an operator can converge a device from the
Router instead of a shell.

**Scope is the CLIENT's whole profile bundle.** There is no single-profile
deploy and this is not one: the reconciler generates the client's COMPLETE
desired release and ships it as one immutable bundle — which is how a profile
deleted from the Registry actually leaves the device. The response states it in
`scope: "client_profile_bundle"`.

**Enters through `EC.profiles.reconcile_client_bundle(db_path=…,
client_id=…, deploy=…)` — ONE call, and nothing below it.** The production
check, loading the bindings, classifying what the loader raises, opening the
store and reaching `reconcile_all` (never `reconcile_client`, which does not
pass the Registry authority gate) are that package's composition; the
per-device single-flight applies underneath. What is left on this side is what
an API layer is for: turn the typed `ClientBundleOutcome` into a status code
and a body — `BundleRefusal.BINDING_FILE_UNREADABLE` → **503**
`{"error": "binding_error", …}`, otherwise the 200 response built from
`outcome.sync`.

Binding resolution and a deploy transport's vocabulary do not belong in an HTTP
layer. Structural tests pin both halves — the route calls the entry and nothing
lower, imports nothing from `os_organism.EC.device_agents`, and imports exactly
`os_organism.EC.profiles` (the package, never a module inside it); the entry still
enters through `reconcile_all`.

**Off the active production release nothing is read or deployed.**
`reconcile_client_bundle` asks `persistence.state_root.is_production_root()`
first, before any binding read or Registry open (`EC/profiles` FACT_SHEET).
Off production (a dev lane, a rehearsal, an inactive release) the route answers
**200** with the client's leg `NOT_PRODUCTION_ROOT` and the aggregate
`DEGRADED` — a typed answer, not a fault. The slot is still asked first, so a
busy slot answers 409 before that question is reached.

**Concurrency authority precedes request-specific validation.** The binding
load runs inside the worker, so the slot is asked first: with a malformed
`deployment_targets.yaml`, a **busy** slot answers **409**
`operation_in_progress` and the file is never opened, while the **same**
request with a free slot answers **503** `binding_error`. This route asks for
an exclusive operation, so "you cannot have the slot" is a true and complete
answer that costs nothing to give; "your binding file is malformed" is a
verdict about work this caller was never going to be allowed to start, and
reporting it while another operation holds the slot would send an operator to
fix a file that was not the reason they were refused. Pinned from one
malformed file, both halves, by
`test_client_deploy.py::TestExclusionWithHeavyOperations::`
`test_the_slot_is_asked_before_the_binding_file_is_read`.

**Exclusive with Heavy start and stop through the ONE existing operation
slot**, not a second lock: `RuntimeManager.run_exclusive()` claims
`_active_task` the way `refresh` does, holds it for the entire reconcile
sequence, and releases it in a `finally` — on success, on exception and on
cancellation of the awaiting request. While a deploy runs, `/api/heavy/load`
and `/stop` refuse as for any operation in progress; during a load or stop, a
deploy is refused **409**. Two locks would be two answers to one question, and
the one the UI renders would be the stale one.

**Never on the event loop.** The reconcile is synchronous and talks to a device
over ssh (inside `EC/device_agents`) under a multi-minute `RemoteBudget`
(60 s transfer + 180 s activate per client); `run_exclusive` hands it to
`asyncio.to_thread`. A test proves it: another request is served and the loop
turns >10 times while a deploy is in flight.

**A `sqlite3` connection belongs to its creating thread**, so the work opens
its OWN `RegistryStore` on the same db path inside the worker thread. Passing
the Router's injected connection across the boundary raises *"SQLite objects
created in a thread can only be used in that same thread"* — in production
exactly as in a test.

**Synchronous, deliberately.** The caller is an operator who asked whether the
device now has what the Registry says, and the answer is the point. A 202 would
need a polling surface to carry the outcome — a new DTO and a UI decision — and
without one the outcome would live in a log line nobody reads. The work is
bounded and runs off-loop, so holding the request open costs the caller its
wait and costs the Router nothing.

**Typed outcomes, no 500 for an answer.** The response carries the
reconciler's `ProfileSyncStatus` values as `status` and its `ClientSyncStatus`
values per leg. Both are **closed** — `ProfileSyncStatusLiteral` /
`ClientSyncStatusLiteral` in `config/runtimes_schema.py` — so an invalid status
cannot reach a client.

They are `Literal`s rather than the imported enums **on purpose**: importing
`EC.profiles.contracts` here would make a Router config module a foreign
consumer of the `os_organism/EC/profiles/` capability root, which is a
cross-capability production edge needing a reviewed disposition in DevInfra's
consumer-containment check (a gate property, so it has no product proof id). `test_client_deploy.py::`
`TestTheDeployStatusVocabularyIsClosed` welds each `Literal` to its enum — a
member added, removed or renamed fails there — and imports the enums from the
test side, which the containment graph does not count.

An unknown client, an absent binding, a non-authoritative Registry and a
non-production code root are all **200** with a typed body (`no clients in the
universe`, `UNBOUND`, `NOT_STATE_ROOT_REGISTRY`, `NOT_PRODUCTION_ROOT`) — they
are answers, not faults. Only a malformed `deployment_targets.yaml` is a 503.

**No UI DTO.** `ClientDeployRequest` / `ClientDeployResponse` live in
`config/runtimes_schema.py` with the other non-UI operator models, not under
`dtos/ui`. The Workbench runtime panel calls the route (its client-bundle
redeploy control, `runtime-client.js`), but the route is not in the
`UI_STABLE_ENDPOINTS` allowlist (`os_organism/tests/test_dto_discipline.py`) and is
not a Class-A UI endpoint: moving the models under `dtos/ui` to register them
would make every future edit to them a `cross.ui_dto_discipline` trigger.

**⚠ PRECONDITION — loopback-only control surface (enforced).** This is an
**unauthenticated** control action that reaches a device over ssh, using the
Router process's own ambient ssh identity. It is safe only because the
Router's control surface is loopback-bound: `services.router.host` and
`services.caddy.host` must be exactly `127.0.0.1` — the typed MainHost model
(`os_organism/config/models.py`, `RouterEndpoint`/`CaddyEndpoint`) rejects any
other effective value (also `localhost`, `::1`) after
`runtime.json → runtime.local.json → OS_ORGANISM_ROUTER_HOST/OS_ORGANISM_CADDY_HOST`
precedence with a `ConfigValidationError` whose `ConfigIssue` names
`services.router.host` / `services.caddy.host`, so neither the managed
lifecycle nor the direct `python -m os_organism.EC.router.service` entry can bind
wider. No tunnel or external ingress reaches `/api/*`, and M2 forwards only two
fixed chat paths (`/api/heavy/chat`, `/api/ollama/chat`,
`M2/flow/execution_router.py`). This is the current exposure-safety contract,
not a permanent network rule: authenticated non-local control is BL-107 (open).
Nothing in the Router stands in front of this route — there is no authn or
authz anywhere in it. The one layer in front of every Router route is the
local Host guard `os_organism.EC.contracts.local_host.LocalHostGuard` (BL-194 B0-2), the outermost layer: a request whose `Host` host part is not exactly `127.0.0.1`, `localhost` or `[::1]` (case-insensitive, any port) gets 421 `host_not_allowed` (400 `host_invalid` for a missing, repeated or malformed `Host`) before any route runs; no test host is admitted; `create_app()` adds it after `CORSMiddleware`, so a
foreign Host is refused before CORS answers (`EC/bootstrap/tests/test_facts.py`
binds this). It stops DNS rebinding only; it is not authentication.

#### Runtime control on the shared Spark is not production-gated

Only the client-bundle redeploy is gated (through `EC/profiles`). Heavy
`/load`, `/stop`, `/refresh`, `/resolve-preview` and the Ollama
`/start`/`/stop` reach the configured Agent from any Router instance —
production, a dev lane or a rehearsal — with no production check anywhere in
the Router. A lane Router pointed at the same Spark Agent can therefore start
or stop the workload production is serving. Lane ports separate MainHost
services, never the device (`EC/device_agents` FACT_SHEET, shared device).

| ENV Variable | Overrides | Purpose |
|---|---|---|
| `OS_ORGANISM_SPARK_ENDPOINT` (`spark.endpoint`, `config/env_registry.py`) | Transitional runtime-target supplier | Full Agent URL and MainHost-routable address |

Router bind host and port are projected exclusively from typed
`services.router.*`; the Access origin is derived from typed
`services.access.*`. `router.yaml` cannot declare bind host/port and carries
only Router-owned backend, engine, health, logging, and additive CORS facts.
Any legacy `ROUTER_*` variable causes a sanitized `RouterConfigError`; the
retired namespace is never interpreted or silently ignored. Runtime
connectivity is projected through the typed neutral contract. Agent, Ollama,
and Registry Heavy consumers carry semantic capability plus `mainhost` network
context; Registry Heavy port/path/health facts remain unchanged.

---

## Dependencies

| Dependency | Purpose | Failure Mode |
|------------|---------|--------------|
| S0 Registry DB (local SQLite) | Profile data, status write-back | Unreadable, missing (`REGISTRY_MISSING`) or refused (`NOT_PRODUCTION_ROOT`) DB: FATAL at startup. One unprojectable row: that row only, recorded as a `ProfileProjectionIssue` |
| Agent2 (`<model-host>:8000`) | `/resolve`, `/runtime/*`, `/profiles`, `/report-failure` | Heavy load aborted, Ollama lifecycle 503 |
| Ollama (`<model-host>:11434`) | Always-on LLM inference | Legacy engines degraded |
| Caddy (localhost: production 8080, Lane 1 18080, Lane 2 28080) | Reverse proxy | UI cannot reach Router |

**Used By:** Workbench UI (via Caddy `/router/*`), M² (messages passthrough for tools:false profiles)

---

## Key Concepts

- **Heavy Slot:** Exclusive GPU slot — only one vLLM/TRT container at a time
- **ProfileConfig:** strict projection model; the Registry-owned context
  ceiling (`context_ui_max` -> `ProfileConfig.max_seq_len`),
  `WarmupConfig` and `worker_capable` are required; `default_temperature`
  and `default_max_tokens` (`ge=1`) are optional
- **Alive-Guard:** `_health.is_container_running` reads Agent `GET /runtime/workload/{name}/observation` through `_observation.observe_runtime` and aborts a health poll early only on proven absence: presence `ALIVE` → alive (keep waiting), `ABSENT` → exited (`CONTAINER_EXITED`), anything else — `INDETERMINATE`, HTTP error, timeout, malformed reply — → unknown (keep polling). NOT a reconciliation observer: it drops the incarnation identity, so a workload recreated between two polls reads as one uninterrupted run. Structurally confined — one caller inside `_health.py` (`health_poll`) — and no Router module addresses the Agent's boolean `/runtime/container/{name}/running` endpoint in code, because it answers `running: false` when its own inspect fails
- **Physical Runtime Observation:** `core/_observation.observe_runtime(agent_url, workload_name)` → `RuntimeObservation` from Agent `GET /runtime/workload/{name}/observation`. Typed, device-neutral: `presence` · `instance_id` (present **iff** `ALIVE`, exact-comparison, differs after a recreate) · `artifact_id` (content-addressed identity of what the incarnation was created from, present **iff** `ALIVE`; survives a recreate, changes on a rebuild; **`None` from an agent older than 1.0.9**, and that omission leaves presence untouched — an older agent is not a broken one, whereas an `artifact_id` sent blank still demotes to `INDETERMINATE`) · `readiness` · `physical_evidence` · `host_facts` (`HostFacts{driver_version, kernel}`, each a `HostFact{value, source, unavailable_reason}`; an agent older than 1.0.12 sends none and both parse as unavailable) · `observed_at`. TOTAL — every failure (transport, timeout, HTTP, non-JSON, schema, wrong workload) yields `INDETERMINATE` with a diagnostic, never `ABSENT`, and no exception escapes. MIRRORED from the Device Agent (separate deployables); the two change in lockstep
- **Context Truncation:** Drops oldest messages (keeps system + last) to fit `max_seq_len`
- **Agent Resolve:** Agent2 must return a complete validated launch; only
  `kv_cache_budget` may be overridden. Agent unavailability, invalid/incomplete
  resolve data, or Registry↔Spec profile/runtime/container/script/context
  disagreement aborts before execution with a named sanitized error.
- **Live Registry Reads:** Profiles read from the Registry per request (no stale cache)

---

## Invariants

- Registry DB MUST exist at startup (fail-fast, no YAML fallback, never created empty)
- Max 1 Heavy profile active at a time (exclusive slot, S0-enforced)
- Profile list MUST reflect current Registry state (no stale cache)
- Registry-owned profile facts MUST fail projection when missing or invalid;
  Router MUST NOT substitute the context ceiling or warmup values
- Agent2 MUST be the sole runtime execution adapter (no SSH in Router code,
  AD-3.18); the client-bundle redeploy's ssh runs inside `EC/device_agents`,
  reached through `EC/profiles`
- Ollama lifecycle endpoints MUST NOT update S0 status (thin proxy only)
- Status write-back to S0 MUST be fire-and-forget (reconciliation writes excepted, see above)
- RuntimeLaunch profile metadata is read-only; Router MUST NOT persist UI launch
  preferences into Registry profile rows
- Heavy status with no active runtime/profile identifiers MUST NOT be presented
  as an unknown running profile; STARTING remains attributable to its requested
  typed profile
- A failure to observe MUST NOT be reported as absence: only a successful
  observation may yield `ABSENT`
- `ALIVE` MUST carry an incarnation identity; a name or a port is never an
  identity (both survive a recreate). `ALIVE` without one is `INDETERMINATE`
- Readiness MUST NOT be derived from presence
- ONE sanctioned Heavy reconciliation writer (`core/_reconciler.py`); only a
  verified `ABSENT` may demote a row to OFF, and the Registry write MUST commit
  before reconstructed memory is published

---

## Gotchas

- **Ollama VRAM:** Ollama models stay in VRAM → Heavy start can OOM. Unload first.
- **Agent Down:** every Heavy load aborts; there is no no-override/empty-argv fallback.
- **Container Names:** Registry container_name MUST match start script output. Mismatch breaks alive-guard.
- **Health Cold Start:** `/api/health` returns `"starting"` until first probe. UI must handle.
- **Shared Spark:** a lane Router controls the same device runtime as production (see "Runtime control on the shared Spark is not production-gated").

---

## Directory Structure

```
os_organism/EC/router/
├── service.py                          # FastAPI app, lifespan, Registry open, observer injection
├── bootstrap.py                        # startup reconciliation entry
├── api/
│   ├── routes.py                       # /api/models, /api/health
│   ├── heavy.py                        # /api/heavy/* (7 endpoints incl. refresh)
│   ├── ollama.py                       # /api/ollama/* (5 endpoints)
│   ├── profiles.py                     # /api/profiles, /api/profiles/token, /api/profiles/deploy
│   ├── clients.py                      # /api/clients/{slot_id}/status
│   └── models.py                       # Shared Pydantic models
├── core/
│   ├── runtime_manager.py              # Heavy Slot orchestrator
│   ├── _agent_helpers.py               # Agent2 HTTP (resolve, start, stop, failure)
│   ├── _health.py                      # Health polling, warmup, alive-guard
│   ├── _observation.py                 # typed runtime observation client
│   ├── _reconciler.py                  # sole Heavy reconciliation writer
│   ├── _inventory.py                   # GET /profiles inventory read
│   ├── deploy_state.py                 # derived deploy state (pure)
│   └── health.py                       # HealthProber (legacy backends)
├── config/
│   ├── router.yaml                     # Legacy engine config
│   ├── loader.py, schema.py            # router.yaml loader + schema
│   └── runtimes_loader.py, runtimes_schema.py  # Registry mapping + Pydantic
├── dtos/ui/                            # Published UI contract (runtime.py, factory.py)
└── tests/
```

---

## Test/Smoke

```powershell
cd <LaneRoot>
.\.venv\Scripts\python.exe -m pytest os_organism\EC\router\tests\ -v

# port = services.router.port of the instance: production 8000, Lane 1 18000, Lane 2 28000
curl http://127.0.0.1:8000/api/health
curl http://127.0.0.1:8000/api/heavy/status
curl http://127.0.0.1:8000/api/ollama/status
```

Tests marked `tier_b` (shape or format only, no consequential fault) run only in the T3
full run; T1/T2 plans deselect them. A manual run like the one above includes them.

---

## Start

| Instance | Entry | Code · config · state | Router port |
|---|---|---|---|
| **Production** | `<ProdRoot>\os.cmd start` (forwarder → `current\bin\os.cmd`; a release without `bin\os.cmd`: `<ProdRoot>\gepetto.cmd`) | release `<ProdRoot>\current` · `<ProdRoot>\instance\runtime.local.json` · `<StateRoot>` | 8000 |
| **Dev lane** | `<LaneRoot>\bin\os.cmd start` | the worktree · `<LaneRoot>\os_organism\config\runtime.local.json` · `<LaneRoot>\os_organism\var\data` | Lane 1 18000, Lane 2 28000 |

Production is never started from a worktree: a lane's wrapper starts that lane's stack on its
own ports and stores. Audit triad (production start): code origin = the release (pane title
`PROD Router Service :8000`; the pane runs `<ProdRoot>\current\.venv\Scripts\python.exe -m uvicorn
os_organism.EC.router.service:app`, `<data_dir>\log\bootstrap\panes\pane-router.ps1`) · mutation
destination = `<StateRoot>` · binding verified = every service health check of the start passes
(`EC/bootstrap` FACT_SHEET) and `release-identity` ends `production=True` (`tools/release/README.md`,
Golden Path entries).

Standalone (a dev lane only, for debugging; same port rules):

```powershell
cd <LaneRoot>\os_organism
$env:PYTHONPATH = "<LaneRoot>"
<LaneRoot>\.venv\Scripts\python.exe -m os_organism.EC.router.service
```
