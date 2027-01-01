# Router — Fact Sheet

**Component:** `os_organism.EC.router` (S2; FastAPI app `service.py`; version = `persistence.state_root.release_label()`: exact release tag, `development` or `unknown`)
**Purpose:** Runtime control and observation for the Workbench (through Caddy `/router/*`) and M²'s chat forwards: legacy engines from `router.yaml`, the exclusive Heavy slot and Ollama through the device Agent (Agent2), and the Registry-backed RuntimeLaunch projection. It keeps no persistent state of its own.
**Fact Sheet Version:** v2.1.1
**Describes Code Version:** WO-167-7B4R on Lane 2 base `e27ef461695b4b7ea0dc1ecf925d0844809af534`
**Last Updated:** 2026-12-20
**Maintainer:** PM2 (BL-205 review stream)
**Status:** Stable

---

## Interface

### Legacy and identity (`api/routes.py`)

| Endpoint | Method | Response |
|---|---|---|
| `/api/models` | GET | `{"engines": [{"id", "display_name", "available", ...}]}` (router.yaml engines) |
| `/api/health` | GET | `{"status": "starting\|healthy\|degraded\|unhealthy\|stopped", "backends": {...}}` from the health cache |
| `/api/release` | GET | `OsReleaseResponse`: exactly `{kind: "release"\|"development"\|"unknown", tag: str\|null, rehearsal: bool\|null}`, HTTP 200, `Cache-Control: no-store` |

`/api/release` projects `persistence.state_root.own_release()`, read per request, onto `OsReleaseResponse`: the responding Router's own code (import-bound code root; no BundleRoot, env, `current`, config, state, Registry, device or network read; no cache). A validated own `release_identity()` gives `release` with exact tag/rehearsal; a missing manifest gives `development` only when `dev_checkout_refusal()` proves a checkout, else `unknown`. Manifest errors, expected `OSError`s, and blank, >128-character or control/format-character tags give `unknown` (null tag and rehearsal) without details; unexpected defects propagate. It is not production admission. The same classification's label is the OpenAPI `info.version` and the root `/` `version` string, fixed when `create_app()` runs (`tests/test_api_release.py`).

### Heavy slot (`api/heavy.py`, `/api/heavy/*`)

| Endpoint | Method | Purpose | Response |
|---|---|---|---|
| `/api/heavy/profiles` | GET | Heavy profiles (live from Registry). Composed vLLM uses the served name, otherwise the local locator or upstream model. Router rejects overrides and rechecks the served name before dispatch. | `{"profiles": [{"id", "runtime", "display", "model_name", "max_seq_len", "worker_capable"}]}`; worker eligibility is `worker_capable` alone, no capability flags |
| `/api/heavy/status` | GET | lifecycle + control snapshot | `RuntimeStatusUiDTO` (*Contracts and test locators*) |
| `/api/heavy/load` | POST | start a profile (async) | 202 `HeavyLoadResponse`; 400 unknown/unprojectable profile; 409 refusal (a deploy refusal's `detail` is an object, *The deploy gate on the start path*; the others are plain strings) |
| `/api/heavy/stop` | POST | stop the canonical target | `HeavyStopResponse{ok, was_running, was_cancelled, reason}`; 409 when no target resolves |
| `/api/heavy/refresh` | POST | operator re-reconciliation | `HeavyRefreshResponse{control_state, readiness, attached_profile_id, instance_id, diagnostics}`; 409 busy |
| `/api/heavy/resolve-preview` | POST | preview parameter resolution | `HeavyResolvePreviewResponse`, always 200 with `status` ok/agent_down/agent_error. Degraded `errors[0].code`: `AGENT_DOWN` (unreachable), `AGENT_SPEC_NOT_FOUND` (Agent's own 404 `Profile not found`: the device holds no Spec — a deploy-state fact), `AGENT_ERROR` (any other Agent HTTP error). On a start (`_resolve_phase`) the same 404 gives `last_error` `AGENT_RESOLVE_SPEC_NOT_FOUND: …` instead of `AGENT_RESOLVE_FAILED` |
| `/api/heavy/chat` | POST | Chat with Heavy runtime | `{"content", "model", "tokens", "context_trimmed", "messages_dropped"}`. Temperature sent upstream (`HeavyChatRequest.effective_temperature`): an explicitly sent `temperature` wins, including `0.0` (detected via `model_fields_set`); omitted → the active profile's `default_temperature`; `0.7` (`HEAVY_CHAT_FALLBACK_TEMPERATURE`) only when the profile states none. `max_tokens` follows the same rule (`HeavyChatRequest.effective_max_tokens`): sent value wins (`model_fields_set`) → the active profile's `default_max_tokens` (`ProfileConfig.default_max_tokens`) → `2048` (`HEAVY_CHAT_FALLBACK_MAX_TOKENS`) only when the profile states none. The resolved value is computed once and used both for the context-fit truncation budget (`max_seq_len − max_tokens − 256`) and in the runtime call |

Context truncation drops the oldest messages (keeps system + last) to fit that budget.

### RuntimeLaunch projection (`api/profiles.py`, `api/clients.py`)

| Endpoint | Method | Response |
|---|---|---|
| `/api/profiles` | GET | `RuntimeProfileDTO[]` + derived deploy state; 503 no store or no manager |
| `/api/profiles/token` | GET | `ProfilesTokenResponse{token, profile_count}` — one Registry read, no device call; 503 no store |
| `/api/clients/{slot_id}/status` | GET | `ClientRuntimeStatusDTO` |
| `/api/profiles/deploy` | POST | redeploy ONE client's whole profile bundle: `ClientDeployResponse`; 409 operation in progress; 503 no store/manager or unreadable binding file (*Client bundle redeploy*) |

There is no per-profile write route. `RuntimeProfileDTO` carries identity, display, the raw Registry `container_image`/`runtime_version` (nullable, never parsed), `runtime_release` (derived from the image reference only: `repo:tag[@sha256:…]` → `<family> <tag>`, e.g. `vLLM 26.07-py3`; bare digest → `release unknown (<repo>@sha256:<12 hex>)`; none → `release unknown`), `worker_capable`, lifecycle status, the read-only `kv_cache_budget_ui_max` and the deploy axis. It projects no writable `*_ui_value` or other launch/UI-value columns. `kv_cache_budget_ui_max` is nullable and never coalesced: `0.0` is a real ceiling ("no KV budget"), and a required float would 500 the whole listing on one staged row.

**`/api/profiles/token`** = `sha256` over `runtime_profile_id` + `last_updated` of every row sorted by id. Opaque: compare for equality only. It moves on add, delete, every sanctioned update and a swap at constant count; not on row order. It needs no `RuntimeManager` (`tests/test_api_profiles.py::TestProfilesToken`). It watches Registry rows, not devices.

**Deploy axis.** `runtime_status` (lifecycle, from the Registry row) and `deploy_state` + `deploy_reason` (derived per request, never stored; `core/deploy_state.DeployState`, values *Profile deploy state*) are separate axes. `deploy_reason` = `{code, source_code, field}` (`DeployReasonDTO`, `extra="forbid"`). Both are required of the producer with no default. `null` on both = the derivation covered no such row (always-on runtime, or a row that vanished between reads), never "unknown" (`UNVERIFIED` says that). `RuntimeManager.get_profile_deploy_states()` issues exactly one agent read per agent URL per request, bounded by `DEFAULT_INVENTORY_TIMEOUT = 3.0` s (`core/_inventory.py`); a device that does not answer yields `UNVERIFIED / AGENT_UNREACHABLE` and the listing still returns 200. The listing reads raw Registry rows, so an ungeneratable or unprojectable row stays listed as `NOT_GENERATABLE` with its field. `can_start` never reads a deploy state (structural test).

**LIMIT — the deploy axis is checked on demand only** (a listing, the UI's Refresh, and the start gate). There is no periodic agent poll or background device check anywhere in the Router: a value on screen is as old as the last listing, drift is found at the next listing, and the token does not close that gap.

Launcher-only `GET /api/profiles/assessment` reads the current instance's v1 display file on demand (256 KiB, 64 rows). Invalid or unavailable returns JSON null. This projection supplies no binding, occupancy or dispatch authority. A failed refresh may leave an indistinguishable older generation.

### Ollama (`api/ollama.py`, `/api/ollama/*`, all via Agent2)

| Endpoint | Method | Response |
|---|---|---|
| `/api/ollama/models` | GET | `{"models": [{"id", "display"}]}` (Agent2 `/runtime/ollama/models`) |
| `/api/ollama/chat` | POST | `{"content", "model", "tokens"}` |
| `/api/ollama/start` | POST | `{"status": "started"}` |
| `/api/ollama/stop` | POST | `{"status": "stopped"}` |
| `/api/ollama/status` | GET | `{"active": true\|false}` |

Start/stop confirm the action, not just the status code: Agent2 answers a failed `systemctl` with 200 and `success: false`, so `_require_agent_success` reads the body — not a JSON object → 502 `{"code": "AGENT_MALFORMED_RESPONSE"}`; `success` not `true` → 502 `{"code": "AGENT_ACTION_FAILED", "message": …}`. Agent HTTP error 502, unreachable 503, timeout 504.

Heavy, Ollama, refresh and governed deploy share one operation slot. Productive Heavy and Ollama starts require fresh `FREE`, a complete physical survey, an empty Trial slot and inactive or absent Ollama. An idle active unit still blocks. Ollama uses `POST /runtime/v2/ollama/start`. Its status and stop retain their original paths. Neither depends on Heavy vacancy. Stop verifies identity and service stop support independently.

**Assigned Trials.** RuntimeManager shares its operation slot with `GET /api/heavy/trial` observation and the Trial command family. Observation is read-only and can expose exact stop during projection or assignment loss. Start requires a fresh instance-bound Assessment row, deployment binding, Agent capabilities, matching installed assignment and free Device. POST the selected reference to `/api/heavy/trial/start`. Poll the read for completion. Cancel with POST to `/api/heavy/trial/cancel/{operation}`. Cancellation after dispatch waits for a proven receipt. Lost receipts require explicit refresh and never authorize a later stop.

While a start is pending the private status carries the selected assignment and operation ID. After the exact launch receipt, Trial (including Development) and productive Heavy each use one monotonic deadline from `runtimes.heavy.health_defaults.timeout_sec` (default 1,200 seconds, including local overrides on load) across Agent reads, model checks, backoff and one warmup. Cold verification retries transient Agent and model reads, including chained transport faults. A transient warmup setup failure can retry only before handing the POST to the sending thread. Repeat the model read against the same instance and verified description. Both paths share the original deadline and backoff sequence, repeating its final delay (minimum one second, five seconds for an empty sequence). Never replay a possibly dispatched warmup, launch or Chat request. A binding or model mismatch fails immediately. Refresh uses a single health attempt and warmup within 30 seconds. Deadline, exhausted probe and warmup failures remain distinguishable. Cancellation wakes verification and preserves exact-stop handling. Host exit abandons local verification without stopping the Device.

READY requires the assigned model and successful warmup on the same evidence. Before sending on each already-connected socket and again after use, the manager verifies the full ID and assignment. Standard Chat posts `instance`, `model`, `messages` and optional `max_tokens` to private `/api/heavy/trial/chat`. The final user turn is already present. Accept 1–50 user/assistant turns up to 100,000 characters total, a nonblank final turn up to 32,768 characters and 1–16,384 output tokens (Trial default 512). Return the verified instance, model and content. No Worker or productive routing. POST the exact live reference to `/api/heavy/trial/stop`. OFF covers that ID alone. Refresh re-observes execution and rechecks readiness without launching. Trial control writes no productive lifecycle or eligibility.

**Service identity.** The Router uses `runtime_target.agent.endpoint` for both service actions. The manager and request must agree with that configured endpoint. Its host must match exactly one deployment binding by case-insensitive name or literal IP address. The Router does no DNS or SSH alias resolution. Use the same host spelling in configuration and deployment. The selected binding supplies the expected client and provisioned Device IDs. Both must match `/info` before dispatch.

Registry migration 008 deletes Ollama rows from `runtime_instances`. Migration 009 stores daemon intent separately in `runtime_desired_state`. Neither table selects the service target. Start requires `ollama.start.exclusive` and `ollama.stop`. Stop requires only `ollama.stop` and remains available for an active service. Missing, ambiguous or mismatched authority and unsupported actions return 409 without changing intent.

**Persistence order:** after read-only admission, start persists desired `running` before the Agent start request (persist failure → 500 `desired_state_persist_failed`, no start request); stop persists desired `stopped` only **after** the success check (a refused stop leaves desired state untouched; a persist failure after a confirmed stop is 200 with `desired_state_warning`). These endpoints write only the Ollama desired state (`OllamaDesiredStateStore`), never Heavy runtime status.

---

## State and Heavy control

No persistent Router state: memory is reconstructed at startup from Registry rows plus a fresh device observation.

| State | Location | Details |
|---|---|---|
| Heavy slot | `RuntimeManager` | STOPPED → STARTING → CHECKING → WARMING → READY → STOPPING → STOPPED; ERROR from any; RUNNING = re-acquired at startup |
| Control axis | `RuntimeManager` | `ControlState` + `ReadinessState` + `instance_id`, never persisted |
| Health cache | `HealthProber` (`core/health.py`) | TTL `cache_ttl_s × 2^consecutive_failures`, capped at 600 s |
| Profiles | Registry DB | fresh read per request, no startup cache |

**Exclusivity:** at most one Heavy profile active; `try_begin_load()` gates concurrency; the Registry enforces the exclusive slot.

### Startup reconciliation (`service.py` lifespan)

Startup and explicit refresh send BL-143 observations through `core/_reconciler.reconcile_heavy_scope`. Before `reconcile_control` can commit a live attachment, `RuntimeManager.reconnect` requires matching productive namespace, profile, container name and full ID from v2 state. Trial attachment uses separate physical evidence and never publishes a productive profile. Readiness follows attachment and rechecks the same ID after warmup. No background state poll.

**Cold progress (G5).** During dispatch the Launcher shows elapsed time. After exact STARTED one Router task per vLLM attempt pulls private Agent snapshots through warmup, two seconds between reads. Both status paths serve cached activity. Deadlines and guard checks stay independent. A fresh exit or fatal indication triggers a separate physical check. Only confirmed exit or replacement interrupts readiness on this path. Stale, missing and reordered observations have no control authority. Development attributes the progress GET separately alongside the guard and model sockets.

**Development Trial.** With the normal Router parked, PL can invoke service.run_window(attempt, slot, instance=..., recover=...) on the published lane. The same application serves the Launcher at 127.0.0.1 port 28000. The Registry binding stays physical. The private Agent and model forwards use ports 18001 and 18199 of one verified SSH process. Reconnect repeats evidence and readiness. Productive reconcile and independent backend probes stay parked. Scope and handback remain PL operations.

**Long chat.** The Router admits protected vLLM context of at least 262144 tokens and checks the rendered tokenizer count plus output before inference. The 4 MiB ceiling counts UTF-8 JSON bytes. A complete result requires a visible answer, stop finish and matching usage. Trial stop must match the verified Device, client, profile, session, bundle and full instance ID before interruption. During the five-second handoff the Router reserves the operation slot. It allows up to four seconds to drain an outstanding Development chat survey under its original locks. The serialized stop rechecks live ownership and requires verified vacancy after the exact receipt. Failed transfer or uncertain effects leave control unresolved for explicit recovery. Logs retain bounded metadata and a digest. Neither the digest nor a timeout establishes delivery. Never resend a lost request.

| Step | Contract |
|---|---|
| `bootstrap.select_heavy_rows` | `runtime not in ALWAYS_ON_RUNTIMES`; no status filter; never raises |
| `reconcile_heavy_scope` | observe concurrently (bound 8, `DEFAULT_MAX_CONCURRENT_OBSERVATIONS`), write serially; one `RowReconcileResult` per row in input order; writes only `ABSENT → OFF` |
| `reconcile_control` | scope-global verdict; Registry commit precedes memory publish |
| `evaluate_readiness` | short health and model discovery, exact ownership before and after warmup, independent D10 evidence through READY for protected profiles |

`ReconcileAction` = `WROTE_OFF` · `NOOP_OFF` · `NO_WRITE_ALIVE` · `NO_WRITE_INDETERMINATE` · `NO_WORKLOAD` · `WRITE_FAILED`.

| Rows | Verdict |
|---|---|
| 1 × `NO_WRITE_ALIVE` with productive proof, rest conclusively absent | attach → `RUNNING` + `CONTROLLED` |
| 0 live, all conclusive | `STOPPED` + `CONTROLLED` |
| any inconclusive · unknown action · >1 live | `UNRESOLVED`, no attach |
| `NO_WORKLOAD` | does not vote (`RuntimeManager._NON_VOTING_ACTIONS`) |

`NO_WORKLOAD` (`_reconciler.names_no_workload`) = blank `container_name` **and** persisted `runtime_status == "OFF"`. Generatability is not the test (a row can fail to generate yet name a container that once ran). A scope of only such rows is `CONTROLLED`, so one staged `add-instance` row cannot refuse every Start.

**Axes.** `HeavyState` and `ControlState` (`RECONCILING · CONTROLLED · UNRESOLVED`) in `config/runtimes_schema.py`; `ReadinessState` (`READY · NOT_READY · INDETERMINATE`) in `core/_observation.py`; `HealthVerdict` (`core/_health.py`, a `Literal` of strings: `READY · TIMEOUT · CANCELLED · CONTAINER_EXITED`).

| HeavyState | ControlState | Readiness | Meaning |
|---|---|---|---|
| `RUNNING` | `CONTROLLED` | `INDETERMINATE` | re-acquired, readiness pending |
| `RUNNING` | `CONTROLLED` | `NOT_READY` | alive, controllable, not serving |
| `READY` | `CONTROLLED` | `READY` | serving |
| `STOPPED` | `CONTROLLED` | `INDETERMINATE` | idle, nothing attached (quiet boot) |
| any | `UNRESOLVED` | any | control truth insufficient |

Heavy status without active runtime/profile identifiers is never shown as an unknown running profile.

### Commands (`api/heavy.py` → `core/runtime_manager.py`)

| | Sequence | Refusal |
|---|---|---|
| START `/load` | synchronous control, deploy and Device preflight → reserve load → recheck deploy → resolve → named absence → fresh vacancy → bound start → health → warmup → same-ID observation → READY | 400 unknown profile · 409 busy or refusal · asynchronous refusals appear in status |
| STOP `/stop` | freeze attached ID → check support and replacement → exact stop → verify OFF echo → independently observe absence → reconcile | 409 busy, no target, replacement or unsupported command · unverified outcome carries reason and writes no OFF |
| REFRESH `/refresh` | claims `_active_task` → `RECONCILING` → observe → verdict → readiness | 409 busy · no background loop |

| Predicate | True when |
|---|---|
| `can_start` | `CONTROLLED` ∧ nothing attached ∧ idle |
| `can_stop` | active uncancelled load, or idle with a full attached ID |
| `can_refresh` | not `RECONCILING` ∧ idle |

The load task owns cancellation. Before dispatch it abandons launch. After dispatch it waits for a validated STARTED reply, then attempts at most one exact stop. A caller waiting for cancellation cannot cancel the task by timing out. A lost launch reply grants no stop. Refresh can independently attach a survivor and requires a new explicit stop. Host exit only abandons local work.

**Agent resolve:** Agent2 must return a complete validated launch; only `kv_cache_budget` may be overridden. Unavailability, incomplete data, or Registry↔Spec disagreement aborts before execution with a named sanitized error. Agent down → every Heavy load aborts; there is no fallback.

**Agent v2 control.** `core/_runtime_v2.py` checks `/info` against the intended client and the Device ID in its deployment binding. Heavy uses the Registry profile client. Ollama uses the configured Agent host as described above. Missing bindings fail closed in every lane. `GET /runtime/v2/state` supplies operation support separately from occupancy. State 404 means unsupported. Malformed or inconsistent readings and transport failures mean unknown. Neither a release string nor a cached status authorizes mutation. See `EC/device_agents/FACT_SHEET.md` for the wire contract.

- `POST /runtime/v2/heavy/start` binds the installed bundle shared by inventory and info, the Registry-matched profile revision, original overrides and complete effective preview. The Agent owns execution. The Router retains resolved argv only for the existing failure reports. STARTED binds the full ID before any readiness probe.
- `POST /runtime/v2/heavy/stop` uses only the productive namespace, profile and frozen expected ID. Neither a persisted row nor a later observation supplies a substitute. A replacement invalidates the attachment. Exact stop does not require vacancy, a profile listing, complete live enumeration or a healthy Trial assignment. Only the reconciler writes OFF on verified absence.
- Both commands have a 150 s HTTP timeout. An error or invalid reply cannot establish physical absence or readiness.

### Observation and alive-guard

- **Physical runtime observation:** `core/_observation.observe_runtime(agent_url, workload_name)` → `RuntimeObservation` from Agent `GET /runtime/workload/{name}/observation`; fields, presence rules and agent version floors: `EC/device_agents/FACT_SHEET.md` (*Physical runtime observation*); the two models change in lockstep. Router side: TOTAL — every client failure is `INDETERMINATE` with a diagnostic, never `ABSENT`, never an exception; an `artifact_id` never sent (agent < 1.0.9) leaves presence untouched, a blank one demotes to `INDETERMINATE`; no `host_facts` (agent < 1.0.12) → unavailable. A failure to observe is never reported as absence; readiness is never derived from presence.
- **Cold READY** probes immediately and checks the served name (including an explicit alias) on `/v1/models` before warmup. Bind observations to the full STARTED ID before and after the POST. Reject a conflicting reply model. The profile warmup timeout also applies to productive requests. Only a proven failure before sending allows retry. During protected verification a separate task checks fresh D10 progress even through blocked model calls. Match the installed Trial classification and session/bundle or the Registry composition and productive image/revision with current namespace evidence. Lost evidence blocks READY. Stop remains bound to the original ID.
- **Startup and Refresh** use the short health schedule and the profile warmup budget. Productive readiness checks the served name, including any alias. Both cold and reacquired READY require the Agent 1.0.43 private `X-Os-Live-Revision` signal before and after warmup. Match the running label against the current Registry revision with the same Device, client, productive namespace, profile, container and full ID. An absent or conflicting signal leaves physical stop independent and cannot establish a plain exemption. Composed work requires independent fresh supervision bound to the observed local image and Registry revision. Guard loss blocks READY even when the model still responds. Trial reconnect pins the installed description and watches protected work within the original 30 seconds. Neither path replays a start or a warmup.
- **Attach and refresh alive-guard:** `_health.is_container_running` (one caller, `health_poll`) aborts a health poll only on proven `ABSENT` (`CONTAINER_EXITED`); anything else keeps polling. It drops incarnation identity, so it is not a reconciliation observer. No Router code uses the Agent's boolean `/runtime/container/{name}/running` (it answers `false` when its own inspect fails). The Registry `container_name` must match the start script's container, or the alive-guard breaks.

### Contracts and test locators

`RuntimeStatusUiDTO` (`dtos/ui/runtime.py`; 15 fields, all required): `state` `active_profile_id` `active_runtime` `since` `last_error` `activity` `health_checks` `warnings` `control_state` `readiness` `instance_id` `can_start` `can_stop` `can_refresh` `control_diagnostic` (set only while `UNRESOLVED`).

| Test file (`tests/`) | Pins |
|---|---|
| `test_runtime_observation_client.py` | passthrough; every client failure → `INDETERMINATE`; alive-guard confinement |
| `test_runtime_reconciler.py` · `test_bootstrap.py` | status × presence matrix; only `ABSENT` writes; write-failure isolation; scope selection |
| `test_control_reconciliation.py` · `test_readiness_evaluation.py` | verdict matrix; commit-before-publish; readiness bound |
| `test_start_gate.py` · `test_stop_resolution.py` | migrated Registry service dispatch without Ollama rows, mixed Agent support, identity and occupancy refusals, bound launch, cancellation races and verified OFF |
| `test_refresh_and_availability.py` | refresh both directions; 200/409; `can_*` truth table |
| `test_restart_matrix.py` | real Agent routes on loopback, restart, Trial exclusion, replacement, writer failure and outage |
| `test_dtos_ui.py` · `test_api_heavy_status.py` · `test_runtime_launch_contract.py` | DTO field sets; UI launch spec, RUNNING lock, Heavy staleness, preview renewal |

---

## Config

### router.yaml (`config/router.yaml`; Router-owned: backends, engines, health)

| Key | Purpose |
|---|---|
| `backends[]` | `id`, `type`, `base_url`, `health_endpoint`, `health_interval_sec`, `timeout_sec`, `required`, `lifecycle`, `runtime_id` (`config/schema.py`) |
| `engines[]` | `id`, `display_name`, `backend`, `model`, `primary`, `enabled`, `max_context`, … |
| `runtime.cors_origins[]` | additive CORS origins; the Access origin is derived and placed first |
| `runtime.log_level` | Router logging level |
| `health.*` | `cache_ttl_s` (30), `http_timeout_s` (5), `retry_backoff_s` (2) |

Parsed strictly (`config.yaml_strict`): a duplicated key is refused as invalid YAML naming the file. `router.yaml` cannot declare bind host/port (`runtime.host`/`runtime.port` → `RouterConfigError`): the bind is projected from typed `services.router.*` and the Access origin from `services.access.*` (`config/loader.py`). The `spark-ollama` backend's address is projected from the typed runtime target. Any `ROUTER_*` environment variable raises a sanitized `RouterConfigError`; that namespace is retired.

| ENV variable | Overrides | Purpose |
|---|---|---|
| `OS_ORGANISM_SPARK_ENDPOINT` | `spark.endpoint` (`config/env_registry.py`) | full Agent URL / MainHost-routable device address (transitional runtime-target supplier) |

### Registry DB (Heavy profiles and Ollama desired state)

The Registry is `persistence.state_root.registry_db_path()` (generation-aware; per-instance locations: `EC/registry/FACT_SHEET.md` *State*). Startup opens one `RegistryStore` and injects it into the `RuntimeManager`, which reads per request; a manager without an injected store opens a fresh store per read. The Registry owns the Heavy context ceiling (`context_ui_max` → `ProfileConfig.max_seq_len`), `worker_capable`, `default_temperature`, `default_max_tokens` (`ge=1`) and warmup values (`WarmupConfig`); the Router validates and projects them strictly (`ProfileConfig`) and supplies no `8192` or warmup fallback (missing/invalid → `RegistryProfileProjectionError`). There is no `capabilities` column. Ordinary status write-back is fire-and-forget; reconciliation writes are committed and checked before memory is published. RuntimeLaunch profile metadata is read-only; UI launch preferences are never persisted to rows.

**One unprojectable row is contained.** `runtimes_loader.project_heavy_profiles()` is the single Heavy projection pass (boot `load_from_registry` and live `_get_live_profiles`). It catches `RegistryProfileProjectionError` per row, logs it at WARNING and records a `ProfileProjectionIssue` (`runtime_profile_id`, `error_code`, `field`); boot continues, zero Heavy profiles is legal. `RuntimeManager.get_profile_projection_issues()` answers from a fresh pass. `_project_row` (single-row attach) is not contained: loading one named profile fails with that row's error.

**An unreadable Registry is FATAL at startup** (never created empty, no YAML fallback). `service.py` turns any Registry load failure into `RuntimeError`; `RegistryStore()` refuses before any SQLite open (`RegistryOpenRefused`, `EC/registry/store.py`), and both the `FATAL: Registry load failed: …` line and the error lead with the code:

| Code | Means |
|---|---|
| `REGISTRY_MISSING` | the DB is absent; it is never created empty |
| `NOT_PRODUCTION_ROOT` | a marked productive state root opened by code that is not the active production release |

A manager without an injected store (tests) logs the same codes per read and keeps its control flow: the live profile read answers no profiles; stop-target resolution answers "no target".

### Profile deploy state (`core/deploy_state.py`, derived, never stored)

`derive_deploy_state(row, refusals, projection_issue, read)` is pure. `refusals` = `check_generatable(row)` from the `registry.generator` package (one import; the Router never names a runtime family). `read` = the `InventoryRead` for the row's device. First match wins:

| State | Reason | Means |
|---|---|---|
| `NOT_GENERATABLE` | `REGISTRY_ROW_NOT_GENERATABLE` | the row refuses to generate (generator `code` + `field`) |
| | `PROFILE_NOT_PROJECTABLE` | the Router refuses to project it (issue `error_code` + `field`) |
| `UNVERIFIED` | `CLIENT_UNBOUND` | the row names no client |
| | `AGENT_UNREACHABLE` | the device did not answer usably |
| | `AGENT_TOO_OLD` | agent < 1.0.10 (no inventory endpoint) |
| | `REVISION_NOT_REPORTED` | listed, version unknown |
| | `AGENT_INVENTORY_INCOMPLETE` | absent from an incomplete inventory |
| `NOT_DEPLOYED` | `PROFILE_ABSENT_ON_DEVICE` | absent from a complete inventory |
| `STALE` | `REVISION_MISMATCH` | held at a different revision |
| `DEPLOYED` | `REVISION_MATCHES` | held at exactly the Registry's revision |

`UNVERIFIED` is never read as absence. `core/_inventory.read_profile_inventory(agent_url)` does one `GET /profiles`, schema-validated against the agent 1.0.10 contract, and never raises: timeout, transport fault, non-JSON, schema violation or any non-404 error → `AGENT_UNREACHABLE`; 404 alone → `AGENT_TOO_OLD`. One read per agent URL per call (the Router binds one `agent_url` per process).

### The deploy gate on the start path

A Heavy start proceeds only for `DEPLOYED`; every other state refuses. Two checks, both needed:

| Where | When | Answer |
|---|---|---|
| `POST /api/heavy/load` pre-flight | with the other refusals, before `try_begin_load` | 409, object `detail` |
| `RuntimeManager.load_profile` | first inside the operation, before resolve and cleanup | `{"ok": false, "reason": …, "deploy": {…}}` |

The in-task re-check covers a deploy landing between request and task. It cannot fold into `/resolve`: for `STALE` the Agent resolves the old Spec successfully. Refusal shape (same four typed fields in the 409 `detail` and the task's `deploy` key; `message` = the task's `reason`):

```json
{"error": "deploy_state_refused", "profile_id": "…",
 "message": "Refusing to start …",
 "deploy_state": "UNVERIFIED", "deploy_reason": "AGENT_TOO_OLD",
 "source_code": "", "field": ""}
```

Other control and compatibility refusals keep plain-string `detail`. An unknown or unprojectable profile stays 400.

**Operational consequence:** against an agent older than **1.0.10** every Heavy start is refused `UNVERIFIED / AGENT_TOO_OLD` — the gate working, not a fault. A newer agent reaches a device only through the operator's `python -m os_organism.EC.device_agents.deploy build --kind full` + `deploy` (`EC/device_agents/FACT_SHEET.md`, *Deploy channel (production operator shell)*).

**Test seam:** `RuntimeManager(read_inventory=…)`; every suite reaching an inventory read supplies one, and `test_deploy_gate.TestTheDeviceReadingPathsCannotReachTheNetwork` fails otherwise. `get_last_deploy_refusal()` holds the last refusing verdict (no DTO carries it).

### Client bundle redeploy — `POST /api/profiles/deploy`

Re-runs reconcile for ONE client's whole profile bundle (`scope: "client_profile_bundle"`; a profile deleted from the Registry leaves the device this way). One call, `EC.profiles.reconcile_client_bundle(db_path=…, client_id=…, deploy=…)`, owns the production check, binding load, store open and `reconcile_all`; the route only maps `ClientBundleOutcome`: `BundleRefusal.BINDING_FILE_UNREADABLE` → 503 `{"error": "binding_error", …}`, else 200 from `outcome.sync`. The route imports exactly the `os_organism.EC.profiles` package and nothing from `EC.device_agents` (structural tests); the ssh runs inside `EC/device_agents`, never in Router code (Agent2 is the Router's sole runtime execution adapter).

- **Off the active production release nothing is read or deployed:** 200 with the client leg `NOT_PRODUCTION_ROOT`, aggregate `DEGRADED` (`EC/profiles/FACT_SHEET.md`).
- **409 before 503:** the operation slot is asked first, so a busy slot answers 409 `operation_in_progress` without opening the binding file; the same request with a free slot and a malformed `deployment_targets.yaml` answers 503 `binding_error` (`test_client_deploy.py::TestExclusionWithHeavyOperations::test_the_slot_is_asked_before_the_binding_file_is_read`).
- **One slot:** `RuntimeManager.run_exclusive()` claims `_active_task` (as refresh does) for the whole reconcile and releases it in a `finally`; load/stop refuse during a deploy and vice versa.
- **Off the event loop** via `asyncio.to_thread` (ssh inside `EC/device_agents`, `RemoteBudget` 60 s transfer + 180 s activate per client); the worker opens its OWN `RegistryStore` (SQLite connections are thread-bound). Synchronous by design: the answer is the point.
- **Typed 200 answers:** unknown client, absent binding, non-authoritative Registry, non-production root (`no clients in the universe`, `UNBOUND`, `NOT_STATE_ROOT_REGISTRY`, `NOT_PRODUCTION_ROOT`). Status vocabularies are closed `Literal`s in `config/runtimes_schema.py`, welded to the enums by `test_client_deploy.py::TestTheDeployStatusVocabularyIsClosed` (importing the enums in production code would be a cross-capability edge). `ClientDeployRequest`/`ClientDeployResponse` are not under `dtos/ui` and not in `UI_STABLE_ENDPOINTS` (`os_organism/tests/test_dto_discipline.py`); the Workbench runtime panel calls the route (`runtime-client.js`).

**⚠ PRECONDITION — loopback-only control surface (enforced).** This route is an **unauthenticated** control action that reaches a device over ssh with the Router process's ambient ssh identity; there is no authn/authz anywhere in the Router. It is safe only because the control surface is loopback-bound: `services.router.host` and `services.caddy.host` must be exactly `127.0.0.1` — the typed model (`os_organism/config/models.py`, `RouterEndpoint`/`CaddyEndpoint`, `CONTROL_SURFACE_HOST`) rejects any other effective value (also `localhost`, `::1`) after `runtime.json → runtime.local.json → OS_ORGANISM_ROUTER_HOST/OS_ORGANISM_CADDY_HOST` with a `ConfigValidationError` naming the key, so neither the managed lifecycle nor the standalone entry can bind wider. No tunnel or external ingress reaches `/api/*`; M2 forwards only `/api/heavy/chat` and `/api/ollama/chat` (`M2/flow/execution_router.py`). The outermost layer of every route is `os_organism.EC.contracts.local_host.LocalHostGuard`, added after `CORSMiddleware` so it runs before CORS or any route (answers: `EC/contracts/FACT_SHEET.md`). It stops DNS rebinding only; it is not authentication. Authenticated non-local control does not exist.

### Runtime control on the shared Spark is not production-gated

Only the client-bundle redeploy is gated (through `EC/profiles`). Heavy `/load`, `/stop`, `/refresh`, `/resolve-preview` and Ollama `/start`/`/stop` reach the configured Agent from any Router instance — production, dev lane or rehearsal — with no production check. A lane Router pointed at the same Spark Agent can start or stop the workload production is serving. Lane ports separate MainHost services, never the device (`EC/device_agents/FACT_SHEET.md`).

---

## Dependencies

| Dependency | Purpose | Failure mode |
|---|---|---|
| Registry DB (local SQLite) | profiles, status write-back, Ollama desired state | missing (`REGISTRY_MISSING`), refused (`NOT_PRODUCTION_ROOT`) or unreadable: FATAL at startup; one unprojectable row: that row only |
| Agent2 (`spark.endpoint`, `<model-host>:8000`) | `/info`, `/resolve`, `/runtime/*`, `/profiles`, `/report-failure`, Ollama lifecycle | Heavy load aborts (no fallback); Ollama endpoints 502/503/504 |
| Ollama (`<model-host>:11434`) | always-on inference (legacy engines) | legacy engines degraded |
| Caddy (`services.caddy.port`) | reverse proxy for the Workbench | UI cannot reach the Router |

**Used by:** Workbench UI (via Caddy `/router/*`); M2 (forwards `/api/heavy/chat`, `/api/ollama/chat`).

---

## Gotchas

- Stop Ollama before Heavy Start. Even an idle active service blocks admission.
- **Health cold start:** `/api/health` returns `"starting"` until the first probe.
- **Shared Spark:** a lane Router controls the same device runtime as production (*Runtime control on the shared Spark is not production-gated*).

---

## Directory Structure

```
os_organism/EC/router/
├── service.py            # FastAPI app, lifespan, Registry open, observer injection
├── bootstrap.py          # startup reconciliation entry
├── api/                  # routes.py (/api/models, /api/health, /api/release), heavy.py (7),
│                         # ollama.py (5), profiles.py (3), clients.py, models.py
├── core/                 # runtime_manager.py, _agent_helpers.py, _health.py, _observation.py,
│                         # _reconciler.py, _runtime_v2.py, _inventory.py, deploy_state.py, health.py (HealthProber)
├── config/               # router.yaml, loader.py, schema.py, runtimes_loader.py, runtimes_schema.py
├── dtos/ui/              # published UI contract (runtime.py, factory.py)
└── tests/
```

---

## Test/Smoke

```powershell
cd <LaneRoot>
.\.venv\Scripts\python.exe -m pytest os_organism\EC\router\tests\ -v

# Router port = services.router.port of the instance: 8000 by default
# (os_organism/config/runtime.json); a dev lane overrides it in its runtime.local.json
# (per-instance table: os_organism/config/FACT_SHEET.md, runtime.json Keys).
curl http://127.0.0.1:8000/api/health
curl http://127.0.0.1:8000/api/heavy/status
curl http://127.0.0.1:8000/api/ollama/status
```

Tests marked `tier_b` (shape or format only) run only in the T3 full run; T1/T2 plans deselect them. A manual run like the one above includes them.

---

## Start

| Instance | Entry | Code · config · state | Router port |
|---|---|---|---|
| Production | `<ProdRoot>\os.cmd start` (forwarder → `current\bin\os.cmd`) | release `<ProdRoot>\current` · `<ProdRoot>\instance\runtime.local.json` · `<state root>` | 8000 |
| Dev lane | `<LaneRoot>\bin\os.cmd start` | the worktree · `<LaneRoot>\os_organism\config\runtime.local.json` · `<LaneRoot>\os_organism\var\data` | the lane's `services.router.port` |

Stop/status/restart: `os stop|status|restart` through the same entry (`EC/mainhost_lifecycle/FACT_SHEET.md`). Production is never started from a worktree. Audit triad of a production start: code origin = the release (pane title `PROD [core] Router Service :8000`; the pane runs `<ProdRoot>\current\.venv\Scripts\python.exe -m uvicorn os_organism.EC.router.service:app …`, script `<logs_dir>\bootstrap\panes\pane-router.ps1`) · mutation destination = `<state root>` · binding verified = every service health check of the start passes (`EC/bootstrap/FACT_SHEET.md` §2) and `release-identity` reports `production=True` (`tools/release/README.md`, *Golden Path entries*).

Standalone (a dev lane only, for debugging; binds the lane's `services.router.host/port`, uvicorn `reload=True`):

```powershell
cd <LaneRoot>\os_organism
$env:PYTHONPATH = "<LaneRoot>"
<LaneRoot>\.venv\Scripts\python.exe -m os_organism.EC.router.service
```
