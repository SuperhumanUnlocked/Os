# Os Workbench UI — Fact Sheet

**Component:** `os_organism.EC.ui`
**Purpose:** Serve the operator Workbench as static HTML, CSS and vanilla JavaScript through Caddy. Compose service clients and views without a framework or build step.
**Fact Sheet Version:** v6.0.0
**Describes Code Version:** Lane 1 `d8370d1339c13f239d7630a6d1d6443cd42f502a`
**Last Updated:** 2026-12-14
**Maintainer:** PM2 (BL-205 review stream)
**Status:** Production-Ready

Paths relative to `os_organism/EC/ui/` except repository paths starting with `os_organism/`, `tools/` or `bin/`. Served changes require the same-commit marker update in §8. Markdown alone needs none.

## 1. Served entry and shell

| Step | What | Where |
|---|---|---|
| 1 | `config.js`, a **classic** script, defines `window.OS_ORGANISM_CONFIG` (`clientId` `internal_0`, `uiBuild`, service base URLs `/router`, `/access`, `/m2`) | `index.html`, `config.js` |
| 2 | `js/app/entry.js`, the **one ES module** entry; its imports are the dependency order | `index.html` (exactly two `<script>` tags, pinned by the Router contract test) |
| 3 | The module boots itself only when a real `window.document` exists; a test that imports it does not | `entry.js` (last lines) |

- `js/app/entry.js` owns browser wiring. Read host config once, inject dependencies (§2), report boot failures (§9) and check freshness (§8).
- `bootWorkbench` / `paintShell` pair one rail button in `#service-tabs` with one `.panel-wrapper` in `#service-content`. Only the active wrapper shows. `SHELL_VIEW_IDS` orders Home then `factories.js` `VIEW_IDS` (chat, governance, runtime-launch, guards).
- `_labelTab` uses the primary title for accessible name and tooltip. Caption is decorative. Explicit collapse and the 900 px rule retain icons and accessible names (`css/shell.css`).
- `sessionStartTarget` opens Home for a new tab. Reload or unusable session storage restores the last view (§3).
- `#back-to-organism` and the logo share `navigate('home')`. On Home hide the back control, remove its tab stop and transfer its focus to `#home-logo`.

**Release identity.** Project the Router’s own-code release (`os_organism/EC/router/api/routes.py` `get_os_release` → `persistence.state_root.own_release()`) into `#os-release-identity`. Never derive it from `uiBuild`, profile runtime or another instance.

`js/app/shell.js` (`_readRelease`, `releaseLabel`) reads once on mount without blocking. `RouterClient.getOsRelease` requires base `/router`, GET `/api/release`, no-store, redirect error. Abort at 4000 ms or disposal. Require exactly `kind`, `tag`, `rehearsal`. No persistence or polling. Reload to reread.

| Answer | Display |
|---|---|
| Release with nonblank tag ≤128 code points, no Cc/Cf, boolean `rehearsal` | Tag unchanged, append ` · Rehearsal` when flagged |
| Development with null tag and rehearsal | `DEV` |
| Invalid, failed or timed out | `Unknown` |

## 2. Composition and ports

`js/app/bootstrap.js` `createOsApp` invokes each factory once. Share one client set, one RuntimeStatusStore and one ChatSession across activations. `entry.js` invokes `createHostPlatform` (timers, clock, visibility, confirmation, clipboard, Access status), starts the store, registers Home and wires shell, summary, approval card and freshness check.

| Owner | Module | Ports it receives |
|---|---|---|
| Chat view | `js/views/chat/chat-view.js` `createChatView` | chatSession, runtimeStore, completionContract, navigate, config, platform |
| Governance view | `js/views/governance/governance-view.js` `createGovernanceView` | accessClient, routerClient, runtimeStore, pendingReconcile, navigate, config, platform |
| Runtime view | `js/views/runtime/runtime-view.js` `createRuntimeView` | runtimeStore, heavyClient, accessClient, runtimeClient, controlGating, loadSpecs, navigate, config, platform |
| Epoptis Observer view | `js/views/guards/guards-view.js` `createGuardsView` | observerClient (built by `entry.js` over `host.location` / `host.fetch`), accessClient, platform |
| Home view | `js/views/home/home-view.js` `createHomeView` | navigate, config |
| Chat session | `js/views/chat/chat-session.js` | m2Client, heavyClient, currentTrial, storage, slotId, makeCid, canSend |
| Status summary | `js/app/status-summary.js` `createStatusSummary` | runtimeStore, accessClient, platform, config |
| Navigation | `js/app/navigation.js` | storage, initialId |

Pure helpers passed in as ports: `RuntimeControlGating` (`js/panels/runtime-control-gating.js`),
`buildCompletionContractView` (`js/panels/completion-contract-view.js`), the `reconcile-pending.js`
named exports.

**No globals.** The composition root reads no `window.*` and puts nothing on `window`. Service clients
take `options.config`; the store takes `config`, `storage`, `isVisible`, `timers`. Governance reads the
Access status through `platform.accessStatus`, wired to the status summary's live value; its default
platform (no platform passed) answers `null` ("not known").

## 3. Storage keys

| Key | Store | Shape / rule | Owner |
|---|---|---|---|
| `gepetto.chat.unified` | local | `{messages, timestamp}`; message `{role, content, correlation_id?, kind?}`; last 200 kept; on `QuotaExceededError` last 50; a corrupt entry is removed | `chat-session.js` |
| `gepetto.chat.pending` | local | `{[slot]: {correlation_id, ts}}`; other slots kept | `chat-session.js` |
| `gepetto.ui.activePanel` | local | active view id, restored on reload | `navigation.js` `ACTIVE_VIEW_STORAGE_KEY` |
| `gepetto.ui.session` | session | `'1'` once this tab started (new start → Home) | `entry.js` `SESSION_FLAG_KEY` |
| `gepetto.rtl.*` | local | Runtime preference bundle; the store is its sole owner, the Runtime view owns no key | `runtime-status-store.js` |

Keep the `gepetto.*` keys unchanged to restore existing data.
Host storage reads degrade to `null` when `localStorage` is missing or throws; writes throw through so the
quota fallback sees them (`entry.js` `hostStorage`).

## 4. Timers and polls

| Cadence | What | Condition | Source |
|---|---|---|---|
| 2 s | store poll: heavy/status + ollama/status + `GET /api/profiles/token` | document visible, any view | `factories.js` `STORE_POLL_MS`; `runtime-status-store.js` |
| 4 s | store hydrate timeout at boot (the poll starts with whatever hydrate answered) | once | `STORE_HYDRATE_TIMEOUT_MS` |
| 30 s | Access `/health` → Access dot, and the system-policy read (§6) | tab visible; becoming visible reads at once | `status-summary.js` `ACCESS_HEALTH_POLL_MS` |
| 10 s | pending: write list at `PENDING_WRITE_LIMIT` (100) + session requests | tab visible, as above | `PENDING_BADGE_POLL_MS` |
| 2 s | Governance pending list | Governance online activation, tab visible | `GOVERNANCE_PENDING_POLL_MS` |
| 30 s | Governance sessions | Governance online activation | `GOVERNANCE_SESSIONS_POLL_MS` |
| 5 s / 2 s | Observer read loop (§11) | Observer view active, tab visible | `guards-poller.js` `HEALTH_IDLE_MS` / `HEALTH_BUSY_MS` |
| 2 s | Chat recovery read (`resumePending`) | Chat active, a send pending and not in flight; older than 5 min → stop local recovery | `CHAT_RESUME_POLL_MS`, `CHAT_PENDING_MAX_AGE_MS` |

`GET /api/profiles` has no listing timer. Hydrate, lazy `ensureProfiles`, explicit reloads (§7) and observed token changes own refresh. First token establishes baseline. Equal or failed reads do nothing. Advance a changed token only after successful replacement so failure retries next cycle (`_applyProfilesToken`). Visibility return with Runtime current triggers an immediate store poll.

## 5. Service clients

All clients but the Observer client use same-origin paths that Caddy proxies (`config.js` `services`).

| Client | Base | Purpose |
|---|---|---|
| `M2Client` (`m2-client.js`) | `/m2` | the sole execution path: `execute` (`POST /execute`), `getExecuteResult` |
| `HeavyClient` | `/router` | Heavy load / stop / refresh / resolve-preview, Ollama lane; an object `detail` of a refusal is kept as `.refusal` |
| `RuntimeClient` | `/router` | profiles, profile token, heavy status, client status, `deployClientBundle` (404/405 → `.unsupported`); no profile write transport |
| `RouterClient` | `/router` | models, health, own-release read (§1) |
| `AccessClient` | `/access` | pending, sessions, client settings (`GET /ops/clients`), grants, workspace root preview/apply, `/health`; Observer actions `observerRequestScan` / `observerConfigureSchedule` (`POST /ops/observer/request-scan`, `/ops/observer/configure-schedule`) answer `{httpStatus, body}` on 200, 403, 409, 503, 500 and reject on any other status or no answer |
| `ObserverClient` (`observer-client.js`) | `http://127.0.0.1:<page port + 820>` | the paired Observer: `/health`, `/current`, `/batch`, `/schedule`, `/databases`; GET only |

**Observer pairing.** Canonical contracts in `os_organism/Epoptis/observer/FACT_SHEET.md` (*Read listener*, *Control*, *Relay of database observations*). Only Guards reads the paired Observer. Peers arrive through its relay. Failure stays local to that view.

| `js/services/observer-client.js` | Contract |
|---|---|
| `observerBase` | Require page hostname `127.0.0.1` and positive integer port with sum ≤65535. Add `OBSERVER_PORT_OFFSET = 820`, pinned to `os_organism/Epoptis/observer/src/port_contract.rs` `OS_PORT_OFFSET`. Other hosts including localhost or invalid ports → no request (`localhost` / `no_port`). |
| Transport | Own loopback GET only, credentials omitted, no-store, cache buster `_`, 4 s timeout (`OBSERVER_TIMEOUT_MS`). Only health adds `X-Epoptis-Nonce`, fresh each time. |
| `classifyHealth` | Require echoed nonce and exact page `location.origin`. Mismatch, 403 or 421 → `wrong_pairing`. Transport failure → `no_answer`. Invalid status/body/readiness → `bad_answer`. |
| Liveness | `UNKNOWN` before first verdict, then `READY`, `PAUSED`, `NOT_LOADED` or `UNAVAILABLE` with cause. Keep check time. Discard prior process data on loss of pairing or process change (§11). |

## 6. Header status (status summary) and Governance

`js/app/status-summary.js` owns the reads; `js/app/shell.js` paints the System and Actions popovers from
`statusSummary.getSnapshot()` at mount and on every `subscribe` change. Router/Runtime come from the
RuntimeStatusStore.

| Item | Rule | Source |
|---|---|---|
| Router dot | from the store's `statusQuality`: `INIT` → loading, `UNKNOWN_STATUS_STALE` → offline, else online | `status-summary.js` |
| Runtime state | `data-runtime-state` / `data-runtime-reason` on the header root; painted into the System list's Runtime row (`#system-runtime`, `shell.js` `runtimeRow`) | `status-summary.js`, `shell.js` |
| Access dot | online **only** on the Access body `status: 'healthy'` and `service: 'Os Access Service'`; any other 200 or an error is offline with a reason | `status-summary.js` `ACCESS_SERVICE_NAME`; `os_organism/EC/file_service/adapters/http_adapter.py` (health handler) |
| Pending count | shared wording `formatPendingBadge` (`N` / `N+` / `?`), hidden only when both sources are complete and the total is 0 (`isPendingBadgeHidden`); `#pending-badge` sits inside the bell `#actions-trigger` | `js/shared/pending-contract.js` |

**Actions bell.** `#actions-trigger` opens the non-modal popover, with a separate link to Governance. `js/shared/pending-contract.js` owns shared counts. Unknown write list → `?`. At the write limit or with unavailable sessions show a lower bound `N+`. Only complete reads give `N`. Hide the bell count at complete zero, keep Governance’s zero visible.

**System policy.** `status-summary.js` `readPolicy` calls `AccessClient.getClientSettings` beside Access health at mount, on visibility return and every 30 s while visible. Independent promise, single flight, no separate timer or timeout. Failure affects only `systemPolicy`. Keep Governance, Runtime and store settings reads independent.

| `systemPolicyFromSettings` input under `system_policy` | State | `nextSystemPolicy` effect |
|---|---|---|
| `available: true`, `reason: null` | available | Clear warning and reason |
| `available: false`, nonblank string reason | unavailable | Raise warning with served reason. Running gate refuses all capabilities. |
| Missing, malformed or failed read | unknown | Start without warning. Preserve any existing warning and its last reason. |

Only confirmed availability from the running Access service clears the warning. `shell.js` `systemWarningRow` leads the list with one non-actionable warning. `#actions-warning-marker` and accessible bell name follow the warning latch. Never count it as a request.

**Approval card.** `js/app/approval-card.js` uses summary requests only. First readable list per kind is a baseline. Open at most one non-modal card. Incomplete identity/type/target → Details only. Decide once via Access, close immediately and report the typed outcome. Remove absent requests only after a complete read of their kind. Memory is presentation-only. Governance owns the workflow.

| Operation | Target and success contract in `js/views/governance/action-outcomes.js` and `access-client.js` |
|---|---|
| Write/move | `approvePending` / `rejectPending` by request ID. `classifyWriteAction` requires `executed` / `rejected` respectively. `approved` is intermediate. Preserve `PendingOperationError` detail including 409/422. |
| Session request | `approveSessionRequest` / `denySessionRequest` with `target_client_id`. `classifySessionAction` requires `status: "ok"` plus `approved: true` / `denied: true`. HTTP 200 alone cannot settle either workflow. |
| Active session | `getSessionsList`, `revokeSession({client_id})` on the original client. Unavailable list → `?`, never complete zero. |

**Governance view.** `js/views/governance/governance-view.js`

- Activating offline waits for Access online without starting timers. `_goOnline` starts both timers before awaiting reads (§4). `openActivity` reuses existing nodes without extra reads, traps and restores focus. Group pending and sessions by originating client independently of settings selection.

- `renderClientSettings` selects bound, visible clients. Preserve selection by ID through reorder or fall back to first eligible. Bootstrap admin is hidden by served visibility.

- `handleGrantChange`, `handleRevokeSession`, `showWorkspaceRootChangeModal` latch the original client. Fence late replies with activation tokens, read sequences and `settingsRevision`. Input changes invalidate root preview. Require the current matching preview before Apply. Check affected sessions, requests and pending writes.

- Deactivation closes owned dialogs without cancelling operations. Dispose releases timers, overlays and listeners.

**System clusters.** Only the bell interprets policy availability. `renderGrantGroups` uses `grant_vocabulary` alone, with Not granted plus vocabulary modes. Unreadable policy empties the vocabulary. Never offer `observer_control`, even if present in raw stored grants (`os_organism/M2/policy/capability_gate.py`, `grantable_clusters`). See `js/panels/reconcile-pending.test.js`.

## 7. Runtime view rules

Startup activity comes from the existing Heavy and pending Trial status reads. The Launcher shows dispatch or verification, the cold budget and observed milestones with worker-local counts. A failed read marks progress stale. Pending Trial reads continue on the existing timer without retaining cancellation authority from stale data. Chat and action predicates still require their own verified state.

`js/views/runtime/runtime-view.js` owns selection and presentation. `js/panels/runtime-control-gating.js` applies backend flags and local refusals. RuntimeStatusStore owns profile listing and preferences (§§3–4).

| Decision | Contract |
|---|---|
| Client slots | `_loadClientSlots` requires bound, visible, `internal_` IDs. Distinguish unavailable from empty. `_stabilizeSlotSelection` preserves slot ID. `_refreshClients` fences activation and sequence, adds no timer. |
| Selection | Repaint cached detail only. Never write preferences or trigger commands by switching clients. Maintain profiles, overrides, deploy and readiness for every eligible slot. `_updateProfileDropdowns` guards rebuilds by signature. Empty listing stays disabled through button repaint. |
| Client heading | Plain heading. Only advanced settings fold. The former client closure preference is ignored and preserved. |
| Assessment | On activation and explicit listing refresh, group projected candidates by Device under each Heavy runtime. Selection is transient and revision-bound. Missing or changed rows never fall back to a productive namesake. Refresh clients, select the currently assigned row and press Start. The Trial panel shows physical identity separately from assignment. Cancel acts on the pending operation. Pending verification shows the selected assignment. At READY open standard Chat, refresh or stop the displayed instance. Recheck the assignment before a restart and reselect after a session change. No Trial preferences, productive preview, assignment, deployment or adoption. |
| Ollama | Refresh requests the service status. Confirmed active enables its own Stop. Start requires confirmed inactive and Heavy admission. Unknown service state refuses Start while preserving Heavy Stop. |
| Heavy controls | Require explicit `can_start`, `can_stop`, `can_refresh` for respective controls. Stale/busy gates can only restrict. `_isDeployRefused` additionally blocks Start only for a present, non-null state other than `DEPLOYED`. No deploy veto for Ollama or older DTOs without state. |
| Deploy evidence | `DEPLOY_REASON_ACTIONS` keys next action and bundle class on reason code. `CONTROL_READINESS_TEXT` keys on control/readiness pair. Show unknown codes raw. Keep status text selectable including the separator. `activeProfileLabel` / `activeProfileTitle` omit absent name or runtime release. |
| Bundle | `classifyBundleSignal` ranks blocked, needed, unknown, neutral. Blocked and neutral refuse. Unknown retains the remedy, subject to stale/busy gates. Confirm the entire client bundle before `deployClientBundle`. Map `ClientSyncStatus` via `redeployOutcome`, failures via `redeployErrorOutcome`. |

**Parameter authority.** Only `kv_cache_budget` is editable for Heavy. `buildKvCacheBudgetChoices` steps down by 0.10 from the profile’s `kv_cache_budget_ui_max` toward the minimum Agent option in `config/runtime_specs.v0.json`. Missing valid ceiling or options → no choices. Start and resolve preview share `getApiOverrides` (canonical non-null values only). Ignore preview replies after reactivation, profile change or a newer request.

**Refresh authority.** `handleRefresh` renews previews and reloads once for a refreshed outcome. `handleRedeploy` reloads once after any completed deployment attempt, including failure. `withListingReload` reports a failed reload alongside the outcome without reducing severity.

**Feedback.** Keep results on the originating slot through switches and re-entry (`feedbackState`, `_paintCachedFeedback`). Ordinary feedback lasts 8 s. Group profile changes per client and clear sticky notices only after 8 s and balance (`_profileImbalance`, `_updateStickyNotices`).

## 8. Build marker and cache policy

- **`uiBuild`** (`config.js`): one opaque marker for the whole `EC/ui` tree. Bump it in the **same
  commit** as any served change (`*.md`-only needs none); compared for equality only; it must change,
  not merely grow (a rollback is also a stale tab). The `?v=` literals in `index.html` (favicon, every
  stylesheet, the wordmark `src`/`srcset`) must equal it — `ui-behavior.test.js` ("every sheet and
  wordmark URL … carries ?v=<config.js uiBuild>") fails otherwise. The Chat avatar (`osSymbolSources`)
  and Home wordmark (`homeWordmarkSrc`) derive `?v=` from the config at runtime.
- **Stale-tab check** (`createBuildMarkerCheck`, `entry.js`): re-fetches `config.js?_=<now>` with
  `cache: 'no-store'` and reads the marker from the **text** (never re-executes it). Runs when the tab
  becomes visible and on each new profile-change sequence; silent on every failure (a missing marker or
  unfetchable file says nothing); latched once stale; shows the non-dismissable `.rtl-build-notice`
  (`BUILD_STALE_TEXT`). Reload the page to replace the running graph.
- **Cache policy.** Caddy sets `Cache-Control: no-cache` on the UI handler only, before `file_server`;
  this rule excludes the `/access`, `/router`, `/m2` proxies (`os_organism/EC/caddy/Caddyfile`, final `handle`).
  Browsers revalidate every use; ETag / Last-Modified make an unchanged file a 304. This covers
  `config.js`, `entry.js` and module imports without URL versioning. Pinned by
  `runtime-launch-contract.test.js` (Caddyfile read as text). Versioned URLs (`?v=`) make a release
  unmissable for stylesheets and images. Scripts stay unversioned: the Router contract test pins both
  script tags literally and nothing rewrites module imports.

## 9. Boot-failure path

`entry.js` `bootWorkbench` logs `[Os UI] boot failed:` and calls `renderBootError`. Prepend a visible `.boot-error` with `role="alert"` to `#service-content` or fall back to `document.body`. Reload, then check `config.js` and console if the failure persists.

| Cause | Result |
|---|---|
| `OS_ORGANISM_CONFIG` missing (`config.js not loaded`) | `bootWorkbench` returns `null` |
| `#service-tabs` or `#service-content` missing | returns `null` |
| a factory refusal in `createOsApp` (`onBootError`) | returns `null` |
| the first mount / first navigation rejects | the app exists; the line stays up |

## 10. Chat view

**Ownership.** App-scoped `js/views/chat/chat-session.js` owns history, pending state and reconciliation for `CHAT_SLOT_ID = internal_2`. Navigation, New Chat and disposal never cancel execution. New Chat clears history but leaves an in-flight recovery key. Re-entry reads state without replay.

**Trial delivery.** The store resolves a controlled, profile-free RUNNING instance with READY readiness through the private Trial read. It retains the verified target only for that attachment. The usual header and Response length control share the same ChatSession and bounded conversation across runtime changes. A Trial send binds the model, Device, client, profile, session, bundle and full instance through the reply. Only the in-memory send stays pending. Trial never writes a productive recovery key or calls M². A reload preserves ordinary stored text but cannot recover a Trial reply. Long chat takes a complete snapshot before persistence, keeps its conversation in memory and refuses excess history. Reload loses that conversation. Profile default retains the Trial cap of 512. The launcher owns no conversation.

**Productive delivery.** M² retains only the safe error code for recovery. Chat renders a local label once per failed send, including recovered timeouts, without upstream bodies. Failed user turns stay in context until New Chat or ordinary truncation.

| Phase | Contract |
|---|---|
| Admission | `beginSend` requires nonblank text, no stored pending send, `isChatReady` and a model. For productive Chat a present Heavy state outside STOPPED/OFF/UNKNOWN must be READY. Otherwise require active Ollama (`factories.js`). |
| Correlation | `entry.js` injects `makeCid` → `M2Client._generateCorrelationId` (canonical lowercase UUIDv4). Reject absent or already executed IDs. Save the slot key before POST (§3, best effort). Pass the same body `correlation_id` and `client_slot`. Only M² chooses the route. |
| Send | One execute per ID in the session. Failed request retains pending state because M² may still capture a result. Never retry POST for recovery. |
| Resume | `chat-view.js` resumes on activation and every 2 s while active, pending and outside sending. `resumePending` shares one GET `/ui/execute/result/{correlation_id}?client_slot=…` via `getExecuteResult`. Pending → wait. First failed read → retry GET. Second consecutive failure → unknown. |
| Expiry | At exactly 5 min GET remains eligible. Beyond it clear local pending without GET or replay, report status unknown. Only server expiry warrants the 1h message. M² renews its independent 3600 s TTL on completion (`os_organism/M2/flow/stores/sqlite_result_store.py`). Expired/unknown ends recovery and clears pending. |
| Completion | `reconcileResult` deduplicates live/recovered results by correlation. Clear only matching slot/ID. Full arrivals are acknowledged in memory, reload restores stored text. |

- **Response length** select (`MAX_TOKEN_OPTIONS`, label "Response length"): **"Profile default" sends
  no `max_tokens`** (the model profile's qualified length applies); 2k / 4k / 8k / 16k send
  `max_tokens` 2048 / 4096 / 8192 / 16384 (`M2Client.execute`: `max_tokens` only when set).
- **History sent with `/execute` or private Trial Chat**: `{role, content}` only, at most the last 50 messages, then reduced
  toward 100 000 characters while more than one message remains. The session is the one truncation
  owner; the view renders what it holds.

- Assistant messages render a telemetry footer (`formatTelemetry`) and the completion contract
  (`buildCompletionContractView`: requested vs effective `max_tokens`).

## 11. Epoptis Observer view

`guards` opens from the rail or Home’s Epóptis details. One `js/views/guards/guards-view.js` activation starts at `entry`. Dependency and Database are internal levels. Polls never navigate. `database-view.js` uses the same helpers, no independent reads.

**One read loop** (`guards-poller.js`). Tick while active and visible, immediately on visibility return. Release on deactivation. Ignore late results from obsolete ticks.

| Read | Authority and cadence |
|---|---|
| `/health` | Handshake (§5) every 5 s, 2 s for active, queued or waiting collector. Reset on changed `start_id` or lost process. |
| `/batch` | Every accepted tick. |
| `/current` | New generation or process. Advance seen generation only on successful read. |
| `/schedule` | Generation or process change, explicit refresh or 60 s since last successful read. |
| `/databases` | Last on every accepted tick. Suppress after 404 for that Observer process. |

**Dependency Guard.** `guards-model.js` owns `environmentLines`, `listRows`, `countRows`, `isIssue`, `STATUS` and `LIVENESS_WORDS`. Use configured `/health.roots` in Production, Lane 1, Lane 2 order. Separate Observer readiness, collection time, conformity and upstream currency.

| Evidence | Interpretation |
|---|---|
| DRIFT or violated check | Deviation. UNKNOWN or unknown check → not verifiable. Both are issues. |
| Historical or freshness other than FRESH | Stale issue even if previously conforming. Never show as current/healthy. |
| NOT_APPLICABLE | Keep one informational row, excluded from counts. Rowless subjects without checks otherwise use subject facts and conformity. |
| NOT_DECLARED, OBSERVED, deployed, no data or missing latest | No deviation from these values alone. `comparison_upstream=behind` counts updates separately per environment. Shared host rows appear once per selection. |
| Production `uv-world-device-agents` only | PACKAGE without installed value and unknown environment/interpreter conformity checks mean deployed on Spark, outside local measurement. |
| `DATABASE_GUARD` | Exclude database subjects, schedules and batches from dependency rows, counts, freshness, scan activity and mixed-cadence decisions. |

Default filter Issues. Deviation/unverifiable shortcuts select Issues with all latest values. Updates select newer with all statuses. Clear area/search on shortcut. See `guards-view.js` for drill-down, `AREA_NAMES` and `SUBJECT_NAMES` in the model for fallback labels. Use latest successful collection and earliest next due. Mixed schedules have no selectable Mixed cadence.

**Governed actions.** Only Access POSTs (§5). `observer_control` comes from `os_organism/MK/governance/system_permissions.py` (holder `internal_0`, HTTP, `request_scan` and `configure_schedule` auto). No Governance grant can enable it. Require AccessClient and READY or PAUSED. Single flight across both guards, disable controls while busy, never retry.

| `guards-actions.js` | Request |
|---|---|
| `scanBody` | Normal mode, scope environment or `all` for Dependency. Database scan uses own environment with `guard: 'database'`. No peer controls. |
| `recoverBody` | While PAUSED disable normal scans and offer Recover. Both pages send `{scope: 'all', mode: 'recovery'}` without guard. Clear pause and collect all environments once. |
| `scheduleBody` | Environment scope, cadence `No` (Off), `Daily`, `Weekly` or `Monthly`. Database uses own environment with `guard: 'database'`. |

`actionOutcome` interprets the body before HTTP fallback. Show the outcome and Observer-reported targets, including next due when supplied.

| Result | Effect |
|---|---|
| Success QUEUED / RECOVERED | `hurry()` to busy cadence |
| Success SCHEDULED | `refreshSchedule()` on immediate tick |
| `observer_busy` / `observer_refused` | Nothing queued / show reason and detail |
| `observer_unavailable` / `observer_wrong_instance` | Unavailable with detail, even on HTTP 200 |
| Denial or 403 | `cluster_not_granted` → system policy refusal (§6). Otherwise show operator denial. |
| Other refusal / error | Preserve refusal detail or report not executed with failure class/status, including unsupported action. |

**Database Guard.** `database-environments.js` owns relay selection and counted rows. `database-model.js` owns evidence interpretation. `database-view.js` owns filters, detail and own-line actions.

- A successful `/databases` document remains authoritative even when `/current` fails. Otherwise `environmentEntries` uses independent own `database@<own>` evidence from a successful `/current` read once. Own identity comes from subject physical ID or database schedule environment. No own target → no own scan.
- `guards-poller.js` retains same-process bodies beside read errors. Keep last-known Database evidence attributed under All without current conformity, figures or Issues. Local read failure never changes served freshness or peer state. Retry transient failures, latch 404 compatibility until process reset. Suppress Dependency figures while `/current` is unreadable.
- Preserve source, instance, generation, schema and committed/received/checked times. `ENVIRONMENT_STATES` mirrors `os_organism/Epoptis/observer/src/relay.rs` `EnvironmentState`. Only locally available OBSERVED evidence contributes counts and Issues. NOT_CURRENT and PAUSED can retain prior observations under All only, marked stale.
- Distinguish UNREACHABLE, NOT_SUPPORTED, NOT_OBSERVED_YET, OBSERVATION_FAILED, NOT_VERIFIABLE and NOT_CONFIGURED from zero deviations. Unknown state stays unknown. `SERVED` follows `os_organism/Epoptis/observer/src/state/model.rs` SCREAMING_SNAKE_CASE. Preserve unrecognised values. Unknown verdict → not verifiable, unknown freshness → not current.
- Only own line has schedule, next due and scan. UNLOADABLE → operator `repair-database-schedule` (Observer sheet CLI). Surface never-due findings separately from absent schedule.
- Backup uses `DATABASE_SNAPSHOT` count, newest and age. Distinguish absent, unreadable, foreign and optional evidence (NOT_DECLARED). Backup evidence and nonbinding reference differences never determine conformity.
- Detail key is environment plus role. Keep selection, filters, scroll and return focus across refresh/back. Hide obsolete evidence when a database disappears. Flag rounded u64 beyond 2^53. Served fixtures in `js/panels/fixtures/databases/` include Observer multi-instance cases (`os_organism/Epoptis/observer/tests/cli.rs`).

**Hidden stays hidden.** Every element the view toggles with `hidden` carries one `HIDE_HOOKS` class; a
layout rule setting `display` on such an element is written `:not([hidden])` so
`.guards-view [hidden] { display: none; }` wins. The "cascade guard" test parses `components.css` and
`guards.css` and fails on any `display` rule that could outrank it.

## 12. Home Organism Map

- `js/views/home/home-view.js` owns identity (wordmark 144 × 108 px, never upscaled), map, details, footer
  and navigation lifecycle. **Home has no status consumer**: no status parameter, snapshot read,
  subscription or status markup; status stays with the shell.
- `js/views/home/domain-map.js` owns `DOMAINS` (seven canonical identities: CORDIS, MK, Kalliopē, Epóptis,
  M², E³, EC) and `RELATIONSHIPS` (sixteen directed relations with payload and boundary). Registered
  destinations: MK → `governance`; EC → `chat`, `runtime-launch`; Epóptis → `guards`. Other domains are
  informational, never described as absent or unhealthy.
- `createDomainMap` draws native DOM/SVG in one 1200 × 620 plane. Selecting a name/icon toggles
  relationship visibility (`paintSelection`: `data-visible` hides, `data-muted` dims) and opens a
  non-modal information panel (identity, responsibility, incoming / outgoing relations; Close / Escape
  restore focus). Function strips: zero destinations informational, one navigates directly, several open
  one anchored chooser (EC: Chat, Runtime Launcher) with arrow / Home / End / Tab / Escape keyboard
  support.
- Layout (`css/home.css`): map and panel side by side from 81rem (64rem map floor + 16rem panel + 1rem
  gap), panel up to 22% / 22rem; below that, details replace the map (map stays mounted). Pure CSS
  queries, no ResizeObserver. Deactivate clears transient state; navigation uses the injected port once
  per invocation and never executes or replays work.

**Visual qualification.** Node tests check DOM, source and CSS rules (including synthetic-rectangle
arithmetic), not rendered geometry, contrast or fit; those need running-browser review.

## 13. Tests

| Suite | Runner | Covers |
|---|---|---|
| `js/panels/ui-behavior.test.js` | node (`ec_ui.behavior.oracle`) | navigation, bootstrap, factories, entry (boot failure, build marker, session start), status summary + Actions bell + system policy, shell, approval card, Chat session/view, Runtime view, Home view/map, pending contract, services; `index.html` / CSS read as text (D5a tokens-only, `?v=` parity) |
| `js/panels/completion-contract-view.test.js` | node (`ec_ui.completion.oracle`) | `completion-contract-view.js` |
| `js/panels/reconcile-pending.test.js` | node (`ec_ui.pending.oracle`) | `reconcile-pending.js`, pending contract, Governance view and action outcomes, navigation |
| `js/panels/runtime-launch-contract.test.js` | node (`ec_ui.runtime.oracle`) | Runtime view, gating, store, heavy/router/runtime clients; `config.js` and the Caddyfile as text |
| `js/panels/guards-view.test.js` | node (untagged → residual) | Observer client handshake and port contract (reads `port_contract.rs`), guards model/actions/poller/view, Database Guard (reads `state/model.rs`, `relay.rs`), fixtures, cascade guard |
| `tests/test_ui_external_consumer_ledger.py` | pytest (`ec_ui.ledger.wiring`) | `git grep`s the tree for UI-byte readers outside this folder; each must be ledgered with disposition and reason (two-way) |
| `os_organism/EC/router/tests/test_runtime_launch_contract.py` | pytest, `tier_b` | reads served UI files as text (runtime specs, Runtime view, status store) |

PowerShell from Lane 1

```powershell
Set-Location D:\Os\Dev_Lane1\os_organism\EC\ui\js\panels
node --test ui-behavior.test.js
node --test completion-contract-view.test.js reconcile-pending.test.js runtime-launch-contract.test.js guards-view.test.js
Set-Location D:\Os\Dev_Lane1
.\.venv\Scripts\python.exe -m pytest os_organism/EC/router/tests/test_runtime_launch_contract.py os_organism/EC/ui/tests/test_ui_external_consumer_ledger.py
```

`tier_b` is deselected by T1/T2. Direct pytest includes it, as does full T3. `tests/test_ui_external_consumer_ledger.py` owns `UI_REFERENCE` and `CONSUMERS`. Reconcile external Product byte readers both ways with disposition and reason. Markdown is excluded. A ledger entry does not itself add a trigger.

## 14. DevInfra ownership

Use the activated export under the Product Git common directory (`gepetto-devinfra/<gepetto.devinfraRevision>/os_devinfra/quality/`). See `proof_slots.py` (`C1`, `C1_SLOTS`), `catalog.py` and `planner.py` documentation classification. Only DevInfra owns catalog changes.

- Functional changes under `os_organism/EC/ui/` select C1 owner `EC.UI` Families `ec_ui.behavior`, `ec_ui.completion`, `ec_ui.pending`, `ec_ui.runtime` plus `ec_ui.residual_tests`. Caddyfile also triggers runtime. The prefix operates after documentation filtering. This sheet alone selects no UI Family.
- §13 maps Node ORACLE headers (`// @os-organism-proof`) to Families. `ec_ui.ledger.wiring` spans all four. Router `ec_ui.router_launch.wiring` covers behavior and runtime. Keep untagged tests such as `guards-view.test.js` in residual coverage.

## 15. Invariants and gotchas

- **A lane's `EC/ui` is its live UI; production serves the sealed release.** Caddy serves
  `root * "{$OS_ORGANISM_UI_ROOT}"` (the stack passes it, `os_organism/EC/bootstrap/facts.py`). On a dev
  lane a saved file is live at the next reload; in production the UI changes only with a release
  (`<ProdRoot>\current\os_organism\EC\ui`). The Router is long-running, so a lane UI must tolerate an
  older backend: deploy fields are optional (`runtime-client.js`), and the build marker (§8) catches
  stale tabs.
- **Host guard.** Keep Caddy bound to the configured loopback host separately from header validation. Caddy answers 421 to any Host other than `127.0.0.1`, `localhost`, `[::1]`. Only
  `127.0.0.1` also reaches the Observer (§5).
- **Colours are tokens (D5a).** Every colour, gradient and shadow is a custom property in
  `css/tokens.css`; every other sheet uses `var(--os-…)` (or `color-mix()` over them) with no hex,
  colour function or gradient of its own. Pinned for every sheet by the D5a tests in
  `ui-behavior.test.js`.
- **Navigation never cancels work.** Mount once. `navigation.js` fences activation by view ID, generation and disposal. A view switch neither cancels nor replays an in-flight command
  (`navigation.js` header); an execute is never cancelled by navigation, New Chat or dispose
  (`chat-session.js` header). Work begun in `activate()` checks `ctx.isCurrent()` after each await.
  Governance and Runtime selection likewise never cancel, repeat or redirect operations (§6, §7).

## 16. Directory map

| Path | Holds |
|---|---|
| `index.html`, `config.js` | the page and the classic config script (`uiBuild`) |
| `config/runtime_specs.v0.json` | Runtime parameter specs (fetched as data) |
| `assets/` | `os.ico`, `os-symbol@{1,2,3}x.png`, `os-wordmark@{1,2,3}x.png` |
| `css/` | `tokens.css` (all colours) + `base`, `components`, `shell`, `chat`, `runtime-launch`, `governance`, `home`, `guards` |
| `js/app/` | entry, bootstrap, factories, navigation, shell, status-summary, approval-card |
| `js/services/` | api, m2, router, heavy, runtime, access, observer clients; runtime-status-store; service-registry |
| `js/shared/` | pending-contract, outcome-wording, markdown |
| `js/views/{chat,governance,runtime,guards,home}/` | the five views |
| `js/panels/` | pure helpers (gating, completion-contract-view, reconcile-pending), the node test suites, `fixtures/databases/` |
| `tests/` | the pytest consumer ledger |

## 17. Windows shortcut (operator instruction)

Operator only. Substitute `<ProdRoot>` = `D:\Os\Prod` and `<LaneRoot>` = `D:\Os\Dev_Lane1` for Lane 1. Create the shortcut manually, never via an agent.

| Field | Production | A dev lane |
|---|---|---|
| Target | `"<ProdRoot>\os.cmd" start` | `"<LaneRoot>\bin\os.cmd" start` |
| Start in | `<ProdRoot>` | `<LaneRoot>` |
| Icon | `<ProdRoot>\current\os_organism\EC\ui\assets\os.ico` | `<LaneRoot>\os_organism\EC\ui\assets\os.ico` |

1. Right-click the desktop: New → Shortcut. As the location enter the Target above, then name it `Os`.
2. Open the shortcut's Properties. Set Start in. Then Change Icon… → Browse → the Icon path above → OK.
3. Double-click it: a console window runs `os.cmd start`. `status`, `stop` and `restart` stay
   command-line actions.

- **Production only after a release that carries `assets/os.ico`.** The icon path goes through the
  `current` junction, so it follows every activation and switch-back without being edited.
- **Taskbar pin.** Windows does not pin a `.cmd` target. To pin, use
  `%SystemRoot%\System32\cmd.exe /c ""<ProdRoot>\os.cmd" start"` as the Target, with the same icon.
- **No other Target.** `<ProdRoot>\os.cmd` refuses (exit 2) when `current\bin\os.cmd` is missing; the
  release flow serves only releases listing `bin/os.cmd`, and no other forwarder is installed
  (`tools/release/README.md`, "Layout" and forwarder rows).

## 18. Smoke test (dev lane)

```powershell
Set-Location D:\Os\Dev_Lane1
.\bin\os.cmd start
```

A successful start opens `http://{services.caddy.host}:{services.caddy.port}/` in the default browser
unless config `ui.open_browser` is false (`os_organism/EC/bootstrap/__main__.py`
`open_workbench_ui`). Use `http://127.0.0.1:18080/` on Lane 1 for step 8 (`os_organism/config/FACT_SHEET.md`).

| # | Test | Expected |
|---|------|----------|
| 1 | Open the workbench in a new tab | Home shows; five rail entries (Home, Chat, Governance, Runtime Launcher, Observer Guards); no boot-error line; no console errors |
| 2 | Chat: send a message | executes through M2; the answer renders with its telemetry footer |
| 3 | Switch views while a send is pending, then return | view state kept; the send completed or is still running, never cancelled or re-sent |
| 4 | Runtime Launcher | client selector and selected detail render; client/profile selection works |
| 5 | Start / Stop | lamp transitions; Start is refused for an undeployed profile |
| 6 | Governance | Pending Requests and Active Sessions summaries (dialogs open); client settings list and detail |
| 7 | Actions bell | count `N` / `N+` / `?` (hidden at a complete 0); click opens the Actions popover; "Open Governance" navigates to Governance |
| 8 | Observer Guards | with the lane's Observer running (`.\bin\os.cmd start` starts it as the optional sixth service when the lane has its Observer instance entry and binary; otherwise it is skipped): `Observer Ready` (or Paused / Not loaded) and two tiles; without it: `Unavailable` with its cause and no effect elsewhere (the browser console may then log failed requests to the Observer port) |

Stop afterwards with `.\bin\os.cmd stop`.
