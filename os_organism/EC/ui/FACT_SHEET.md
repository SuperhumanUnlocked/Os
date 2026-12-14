# Os Workbench UI — Fact Sheet

**Component:** os_organism.EC.ui
**Fact Sheet Version:** v5.0.0
**Status:** Active

The operator's browser workbench: static files (no build step, no framework) served by Caddy from the
code root. Paths are relative to `os_organism/EC/ui/` unless they start with `os_organism/` or
`tools/`. Code is cited by file and symbol; line numbers drift. A code comment prefixed
`(retired AP-…)` names a removed classic-page file (`main.js`, `service-hub.js`, `*-panel.js`) and is
history, not loaded code.

**Change rule.** Every change to a served file under `EC/ui/**` bumps `uiBuild` in `config.js` and every
`?v=` literal in `index.html` to the same value, in the same commit (§8). A change confined to `*.md`
needs none.

---

## 1. Served entry and shell

| Step | What | Where |
|---|---|---|
| 1 | `config.js`, a **classic** script, defines `window.OS_ORGANISM_CONFIG` (`clientId` `internal_0`, `uiBuild`, service base URLs `/router`, `/access`, `/m2`) | `index.html`, `config.js` |
| 2 | `js/app/entry.js`, the **one ES module** entry; its imports are the dependency order | `index.html` (exactly two `<script>` tags, pinned by the Router contract test) |
| 3 | The module boots itself only when a real `window.document` exists; a test that imports it does not | `entry.js` (last lines) |

- `entry.js` is the **only** module that touches the host: it reads `host.OS_ORGANISM_CONFIG` once and
  passes it down, and owns the shell, the boot-failure line (§9) and the build-marker check (§8).
- **Shell.** One rail button and one `.panel-wrapper` per view inside `#service-tabs` /
  `#service-content`; only the active wrapper shows (`bootWorkbench`, `paintShell`).
  `SHELL_VIEW_IDS` = `home` + `VIEW_IDS` (`js/app/factories.js`: `chat`, `governance`,
  `runtime-launch`, `guards`), in rail order.
- **Rail labels** (`RAIL_TITLES` / `RAIL_CAPTIONS`, `_labelTab`): Home / The Organism, Chat / Ergon
  Cheir, Governance / Melissokómos, Runtime Launcher / Ergon Cheir, Observer Guards / Epóptis. The
  primary title alone is the button's aria-label and tooltip; the visible two-line label is
  `aria-hidden`. Captions are presentation only. Collapse (explicit, or the 900 px narrow rule) hides the
  text; icons, names and tooltips stay (`css/shell.css`).
- **Start view** (`sessionStartTarget`, sessionStorage `gepetto.ui.session`): a new tab opens Home; a
  reload restores the last view (`gepetto.ui.activePanel`). Without a usable sessionStorage the last
  view is restored.
- **Back to Organism** (`#back-to-organism`, `paintShell`, `js/app/shell.js`): visible with tabindex 0 in
  the four function views, hidden with tabindex -1 on Home; when it disappears while focused, focus
  moves to `#home-logo`. It and the logo use the same `navigate('home')` port.
- **Release identity** (`#os-release-identity`, `js/app/shell.js`): one nonblocking
  `RouterClient.getOsRelease` read on first mount (4000 ms deadline, aborted on dispose), only when the
  base is exactly `/router` (`GET /api/release`, `cache: 'no-store'`, `redirect: 'error'`). A release
  tag (nonblank, ≤128 code points, no Cc/Cf) is shown as is, plus ` · Rehearsal` when flagged;
  `development` → `DEV`; anything else, a failure or timeout → `Unknown`. No poll, no persistence;
  reload reads again.

## 2. Composition and ports

```
entry.js bootWorkbench
  ├─ createHostPlatform (factories.js)   timers, clock, confirm, clipboard, visibility, accessStatus
  ├─ createOsApp (js/app/bootstrap.js)    composition root; each factory called exactly once
  │    ├─ services: m2 / router / heavy / runtime / access clients (createClientFactories)
  │    ├─ ONE RuntimeStatusStore over those clients
  │    ├─ ONE ChatSession (slot CHAT_SLOT_ID = internal_2)
  │    └─ navigation + the four views (createViewFactories)
  ├─ startRuntimeStore: hydrate (4 s timeout), then poll every 2 s
  ├─ createStatusSummary → header status (§6)
  ├─ Home view (registered by entry.js: navigate + config only)
  ├─ createShell (rail, System / Actions popovers, release identity)
  ├─ createApprovalCard (§6)
  └─ build-marker check (§8)
```

| Owner | Module | Ports it receives |
|---|---|---|
| Chat view | `js/views/chat/chat-view.js` `createChatView` | chatSession, runtimeStore, completionContract, navigate, config, platform |
| Governance view | `js/views/governance/governance-view.js` `createGovernanceView` | accessClient, routerClient, runtimeStore, pendingReconcile, navigate, config, platform |
| Runtime view | `js/views/runtime/runtime-view.js` `createRuntimeView` | runtimeStore, heavyClient, accessClient, runtimeClient, controlGating, loadSpecs, navigate, config, platform |
| Epoptis Observer view | `js/views/guards/guards-view.js` `createGuardsView` | observerClient (built by `entry.js` over `host.location` / `host.fetch`), accessClient, platform |
| Home view | `js/views/home/home-view.js` `createHomeView` | navigate, config |
| Chat session | `js/views/chat/chat-session.js` | m2Client, storage, slotId, makeCid, canSend |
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

The `gepetto.*` key names are persisted identities (kept so stored values restore); do not rename.
Host storage reads degrade to `null` when `localStorage` is missing or throws; writes throw through so the
quota fallback sees them (`entry.js` `hostStorage`).

## 4. Timers and polls

| Cadence | What | Condition | Source |
|---|---|---|---|
| 2 s | store poll: heavy/status + ollama/status + `GET /api/profiles/token` | document visible, any view | `factories.js` `STORE_POLL_MS`; `runtime-status-store.js` |
| 4 s | store hydrate timeout at boot (the poll starts with whatever hydrate answered) | once | `STORE_HYDRATE_TIMEOUT_MS` |
| 30 s | Access `/health` → Access dot, and the system-policy read (§6) | tab visible; becoming visible reads at once | `status-summary.js` `ACCESS_HEALTH_POLL_MS` |
| 10 s | pending: write list at `PENDING_WRITE_LIMIT` (100) + session requests | tab visible, as above | `PENDING_BADGE_POLL_MS` |
| 2 s | Governance pending list | Governance active, Access not offline, tab visible | `GOVERNANCE_PENDING_POLL_MS` |
| 30 s | Governance sessions | Governance active, Access not offline | `GOVERNANCE_SESSIONS_POLL_MS` |
| 5 s / 2 s | Observer read loop (§11) | Observer view active, tab visible | `guards-poller.js` `HEALTH_IDLE_MS` / `HEALTH_BUSY_MS` |
| 2 s | Chat recovery read (`resumePending`) | Chat active, a send pending and not in flight; older than 5 min → expired | `CHAT_RESUME_POLL_MS`, `CHAT_PENDING_MAX_AGE_MS` |

- `GET /api/profiles` is on **no** timer: fetched at hydrate, lazily (`ensureProfiles`), on Refresh /
  Redeploy (`reloadProfiles`) and once per observed token change. The first token is a baseline; the same
  token does nothing; a failure is silent; a failed reload keeps the old token so the next cycle retries.
  Pinned by `runtime-launch-contract.test.js` ("nothing in the UI puts the LISTING on a timer", "… arms
  no timer of its own").
- Becoming visible re-polls the store immediately while the Runtime view is current.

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

**Observer client rules** (shapes: Observer FACT_SHEET, "Serving"):

- **Port offset 820.** Base `http://127.0.0.1:${Number(location.port) + OBSERVER_PORT_OFFSET}`,
  `OBSERVER_PORT_OFFSET = 820`, the one JS copy of `OS_PORT_OFFSET` in
  `os_organism/Epoptis/observer/src/port_contract.rs`; `js/panels/guards-view.test.js` fails when they
  differ. Never `location.hostname`: a page opened under another host name (e.g. `localhost`) is
  UNAVAILABLE with cause `localhost` and asks nothing. Open the workbench as `http://127.0.0.1:<port>/`.
- **Requests.** GET only, to the own Observer only (it relays the other environments);
  `credentials: 'omit'`, `cache: 'no-store'`, cache buster `_`; the only header is `X-Epoptis-Nonce` on
  `/health`; each request gives up after 4 s (`OBSERVER_TIMEOUT_MS`).
- **Nonce/origin handshake.** Every `/health` carries a fresh nonce; the Observer is accepted only when
  the answer echoes it and its `origin` equals `location.origin`. Liveness: `UNKNOWN` before the first
  answer, then `READY` / `PAUSED` / `NOT_LOADED` from `readiness`, or `UNAVAILABLE` with a cause:
  `no_answer`, `wrong_pairing` (other origin, stale nonce, 403, 421), `localhost`, `no_port`,
  `bad_answer`.
- **UNAVAILABLE semantics.** Every verdict carries its check time; an unavailable Observer keeps no data
  of the last one, so nothing is shown as current from a cached READY.
- **Isolation.** Only the Epoptis Observer view reads the Observer; its absence changes nothing else.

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

Governance shows the same count wording, including a complete empty list (`0`) (`_summaryText`,
`getPendingSummary`).

**Actions bell** (`#actions-trigger`, `shell.js`). Clicking opens the non-modal Actions popover: the
pending-state line (`actionsSummaryText`), the system warning row (`systemWarningRow`), the request rows
(`actionsListRows`) and "Open Governance", which navigates to Governance. The bell has no
pending-specific click of its own.

- **System-policy source and cadence.** `readPolicy` reads `GET /ops/clients`
  (`AccessClient.getClientSettings`) beside `/health`: at mount, on the 30 s Access timer and on becoming
  visible; never while hidden or while its own previous read is in flight (`policyInFlight`); no timer of
  its own and no timeout of its own. It is a separate promise, so a failed, slow or malformed answer
  changes only `systemPolicy`. Without `getClientSettings` (a test double) the state stays unknown.
  Governance, Runtime and the store keep their own `/ops/clients` reads.
- **Three system-policy states** (`systemPolicyFromSettings`, `nextSystemPolicy`, `SYSTEM_POLICY_START`;
  snapshot `systemPolicy {state, reason, warning}`). Only `system_policy.available` and `.reason`
  decide (`available: true` with `reason: null`; `available: false` with a non-empty reason):
  `available`; `unavailable` (with the served reason); `unknown` for a failed read, a missing field or
  any other shape — unknown is never available. Start is `unknown` without warning.
- **Clearing rule.** `warning` is raised by a confirmed `available: false` and cleared only by a confirmed
  `available: true`; an unknown read keeps a shown warning (and its last reason) and raises none. It
  reflects the **running** capability gate: a repaired declaration clears it only once the running
  Access service has loaded it and reports the policy available.
- **Warning entry.** While `warning` is raised the Actions list starts with exactly one
  `li.os-actions-item.os-actions-warning[data-key="system:policy"][data-kind="system-warning"]`: text
  "System policy unavailable: <reason>. Every capability grant is refused until the running Access
  service reports the system policy available again." and badge
  `span.os-actions-state.os-badge[data-status="offline"]` "Warning". No action, dismissal or focus
  stop. It is not a pending request: count and pending line are unchanged.
- **Bell marker.** While a system warning entry exists, the closed bell shows
  `span#actions-warning-marker.os-bell-marker[aria-hidden="true"]` "!" with `data-status` = the entry's
  status (`offline`), toggled with `hidden` (never for unknown/available). CSS: `.os-header-icon >
  .os-bell-marker`, glyph upper left (count upper right), `--os-status-offline` text and 1 px inset
  ring, no fill, no motion, no `display` rule. Name while shown: aria-label
  `Actions, system warning[, N pending]. Show actions`, title `Actions, system warning`; otherwise
  `Actions[, N pending]. Show actions` / `Actions`.

**Approval card** (`js/app/approval-card.js`). Non-modal, at most one visible; reads only the summary's
`requests` (the 10 s pending read) and decides through the same AccessClient methods and typed outcomes
as Governance (`views/governance/action-outcomes.js`). The first readable read of each kind is a
baseline (never opens a card); a request without client/type/target offers Details → Governance only;
Approve/Reject call Access once, close the card at once and report the typed outcome as a toast; a
request leaves only when a complete read no longer lists it. Presentation memory only; Governance is the
authoritative workflow.

**Governance view** (`governance-view.js`).

- **Activity.** Compact Pending Requests and Active Sessions summaries; `openActivity` moves the existing
  detail nodes into a labelled dialog (Escape / backdrop / Close dismiss; focus trapped and restored).
  Opening adds no reads. `renderPendingList` groups by originating `client_id` keeping each card's
  node; `renderSessions` groups sessions by `client_id` with client-scoped revoke. Neither is filtered by
  the selected settings client. Pending N/N+/?, sessions N/?; an unavailable read never shows an empty
  complete count.
- **Client settings.** One scrollable client list plus one detail (`refreshClientSettings`,
  `renderClientSettings`). Eligible: `is_bound && visible_in_ui` (no id blacklist; `internal_0` is
  served `visible_in_ui: false`). Selection survives refresh/reorder while eligible, else falls back to
  the first eligible client.
- **Operations latch their target.** `handleGrantChange`, `handleRevokeSession`,
  `showWorkspaceRootChangeModal` act on the original client, never the current selection; selection never
  cancels, repeats or redirects work. Newer settings reads and operation revisions fence stale results.
  Root Apply requires the current matching preview.
- Deactivate closes view-owned dialogs without cancelling authorized operations; dispose releases timers,
  overlays and listeners. `css/governance.css` stacks at a 48rem container width.

**System clusters.** `GET /ops/clients` serves `system_policy {available, reason}` (read only by the
Actions bell, above); system clusters themselves are not served. Governance shows nothing about system
permissions in any case — no block, no notice, also when the policy is unavailable (then every grant is
refused and the grant editor is empty). Governance does not read `system_policy`: `renderGrantGroups`
draws groups from `grant_vocabulary` alone, which the gate serves without any system cluster
(`os_organism/M2/policy/capability_gate.py` `grantable_clusters`), and `grantModeOptions` offers
`Not granted` plus every vocabulary mode. So `observer_control` (system-managed) and any inert stored
grant of it are never rendered. Pinned by `js/panels/reconcile-pending.test.js` ("WO-UI-E …").

## 7. Runtime view rules

All in `js/views/runtime/runtime-view.js`; its pure exports carry the closed maps.

- **Deploy axis.** `DEPLOY_REASON_ACTIONS` is a closed map of the ten `DeployReason` codes, each with its
  next action and `bundle` class (`needed` / `blocked` / `unhelped` / `settled`). The action is keyed on
  the **reason code**, never the state; an unrecognised code renders raw. A DTO without `deploy_state`
  (an older Router) renders nothing and refuses nothing (`_fillDeployAxis`, `_isDeployRefused`).
- **Selectable text.** The deploy axis separator "·" is a text node so a copied selection keeps it:
  no `user-select: none` on the deploy axis or other status text. `user-select: none` is allowed only on
  click-to-toggle `<summary>` elements (`css/components.css` `.os-disclosure > summary`,
  `css/runtime-launch.css` `summary.runtime-header`).
- **Start = `can_start` AND deployed.** The deploy refusal is passed to the gating as
  `opts.deployRefused` (like `stale` and `busy`) and refuses Start only. No refusal can turn a `false`
  backend flag into an enabled button (`runtime-control-gating.js`).
- **Bundle redeploy.** One client-scoped control. `classifyBundleSignal` answers blocked / needed /
  unknown / neutral, worst first; only `neutral` and `blocked` refuse. An explicit `confirm` names the
  whole bundle. Outcomes come from the closed `DEPLOY_OUTCOMES` map over `ClientSyncStatus`
  (`redeployOutcome`); a request without outcome is classified by status (`redeployErrorOutcome`).
  Transport `RuntimeClient.deployClientBundle`.
- **Listing reload.** Every completed Refresh and Redeploy (`handleRefresh`, `handleRedeploy`) reloads
  the listing once; a failed reload is said in the same message and only escalates the level
  (`withListingReload`, `LISTING_RELOAD_FAILED_TEXT`).
- **Change announcement.** `profileChangeMessages` groups by client; the notice is sticky and cleared
  only after `RUNTIME_FEEDBACK_MS` (8 s) **and** once the client is balanced (`_profileImbalance`,
  `_updateStickyNotices`).
- **Profile dropdown.** Rebuilt from the current lane under a signature guard
  (`_updateProfileDropdowns`); an empty listing stays disabled after the button repaint
  (`_updateButtonStates`).
- **Readiness prose.** `CONTROL_READINESS_TEXT` is a closed map over `ControlState` × `ReadinessState`;
  an unrecognised pair renders raw (`controlReadinessText`).
- **Active profile line.** `activeProfileLabel` / `activeProfileTitle`: display name ·
  `runtime_release`; a missing segment is dropped, never printed as `null`.
- **KV budget.** The only editable Heavy parameter, a ceiling-derived discrete select
  (`buildKvCacheBudgetChoices`; `config/runtime_specs.v0.json`). Start and preview send exactly what
  `getApiOverrides` projects (pinned by `os_organism/EC/router/tests/test_runtime_launch_contract.py`).
- **Client selection.** One native client selector plus one selected detail; eligible = bound, visible
  internal slots; options show display name and slot id; selection is stable by slot id
  (`_stabilizeSlotSelection`); `_refreshClients` refreshes metadata without another poller. Profile,
  override, deploy and readiness processing run for all eligible slots regardless of selection.
  Selection only repaints cached state; it never starts/stops/redeploys or writes preferences. Outcomes
  are kept per originating slot across selection and re-entry (`feedbackState`, `_paintCachedFeedback`);
  non-sticky feedback lives 8 s.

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
  (`BUILD_STALE_TEXT`, "The workbench was updated on the server — this page is still running the
  previous version. Reload the page.").
- **Cache policy.** Caddy sets `Cache-Control: no-cache` on the UI handler only, before `file_server`;
  the `/access`, `/router`, `/m2` proxies carry none (`os_organism/EC/caddy/Caddyfile`, final `handle`).
  Browsers revalidate every use; ETag / Last-Modified make an unchanged file a 304. This covers
  `config.js`, `entry.js` and every module, which carry no version. Pinned by
  `runtime-launch-contract.test.js` (Caddyfile read as text). Versioned URLs (`?v=`) make a release
  unmissable for stylesheets and images. Scripts stay unversioned: the Router contract test pins both
  script tags literally and nothing rewrites module imports.

## 9. Boot-failure path

Each of these puts one visible `.boot-error` alert line (`role="alert"`, text
`The workbench could not start: <why>. Reload the page; if this persists, check config.js and the
browser console.`) at the top of `#service-content` and logs `[Os UI] boot failed:` to the console
(`entry.js` `renderBootError`, `bootWorkbench`):

| Cause | Result |
|---|---|
| `OS_ORGANISM_CONFIG` missing (`config.js not loaded`) | `bootWorkbench` returns `null` |
| `#service-tabs` or `#service-content` missing | returns `null` |
| a factory refusal in `createOsApp` (`onBootError`) | returns `null` |
| the first mount / first navigation rejects | the app exists; the line stays up |

## 10. Chat view

- One `ChatSession` for slot `internal_2` (`CHAT_SLOT_ID`), owned by the app, not the view: navigation,
  New Chat and dispose never cancel an execute; leaving and re-entering Chat re-reads state and never
  re-executes. Send is allowed only when `isChatReady(store snapshot)`.
- **Response length** select (`MAX_TOKEN_OPTIONS`, label "Response length"): **"Profile default" sends
  no `max_tokens`** (the model profile's qualified length applies); 2k / 4k / 8k / 16k send
  `max_tokens` 2048 / 4096 / 8192 / 16384 (`M2Client.execute`: `max_tokens` only when set).
- **History sent with `/execute`**: `{role, content}` only, at most the last 50 messages, then reduced
  toward 100 000 characters while more than one message remains. The session is the one truncation
  owner; the view renders what it holds.
- **Recovery** after reload goes through `getExecuteResult` only (correlation id from
  `gepetto.chat.pending`); a correlation id is executed at most once.
- Assistant messages render a telemetry footer (`formatTelemetry`) and the completion contract
  (`buildCompletionContractView`: requested vs effective `max_tokens`).

## 11. Epoptis Observer view

One registered view, `guards`, reached from the rail (Observer Guards) and from Home's Epóptis details.
It reads the paired Observer (GET only, §5) and offers two governed actions through Access (cluster
`observer_control`). Modules: `js/views/guards/` — `guards-model.js` (pure rows/counting/words),
`guards-actions.js` (bodies, outcomes), `guards-poller.js` (the one read loop), `guards-view.js`
(entry + Dependency Guard page), `database-model.js`, `database-environments.js` (pure, clock-free),
`database-view.js` (Database Guard page, built with the view's helpers; no request or poll of its own).

**Read loop** (`guards-poller.js`, one loop for every level): `/health` handshake + `/batch` every 5 s,
2 s while a batch is active, queued or waiting; `/current` and `/schedule` when the generation or the
Observer process changed, `/schedule` also every 60 s (`SCHEDULE_REFRESH_MS`); `/databases` on every
accepted tick after them — after a 404 not asked again until another Observer process answers. Runs only
while the view is active and the tab visible (a hidden tick asks nothing and ends the chain; becoming
visible ticks at once); released in `deactivate`. After QUEUED / RECOVERED `hurry()` moves to 2 s at
once; after SCHEDULED `refreshSchedule()` reads `/schedule` on an immediate tick.

**Levels** (states inside the one view, no navigation; `refresh` dispatches): `entry`, `dependency`,
`database`. Entering shows `entry`; a poll never changes the level.

- **Entry.** Title `Epoptis Observer` with the Observer badge (`Observer Ready` / `Paused` /
  `Not loaded` / `Checking`; unavailable = `offline`, cause once as a page callout, `CAUSE_TEXT`). One
  tile per `GUARDS` entry (Dependency Guard, Database Guard), each one
  `button.os-card.os-card-button` (`Open <Guard>`), nothing inside is a control. Per environment one
  block: name, then the deviations state (`No deviations` / `N deviations` / `No data yet`),
  `N updates available` when > 0, `Scanning`, `Updated <time>` / `Not updated yet`. Unavailable: the tile
  shows `Unavailable`, no lines. Tiles share one subgrid (`.guards-tiles`, `data-rows`) so an
  environment's block aligns across tiles.
- **Dependency Guard page** (`os-compact`, fixed height like Chat; at ≤900 px the page scrolls as a
  whole). Back path `Epoptis Observer`; title line `Dependency Guard`, Observer badge, last outcome badge,
  `Scan all` — replaced by `Recover` while PAUSED ("The Observer is paused. Recover clears the pause and
  collects every environment once."; line scans disabled).
  - **Upper box**: one line per environment (`environmentLines`; Production, Development Lane 1,
    Development Lane 2) with badges `No deviations` | `N deviations` | `No data yet`;
    `N updates available` (rows with `comparison_upstream` `behind`, a PC tool counted per environment);
    `N not verifiable`, `Not current`, `Scanning` when they apply; `Updated <time>` (that environment's
    latest `last_success_at`); `Next scan <earliest next_due>` / `No scan scheduled`; the schedule select
    `Off | Daily | Weekly | Monthly` (`Mixed` disabled when entries differ; `Not read yet` before
    `/schedule`) and `Scan`. The figures `N deviations`, `N updates available`, `N not verifiable` are
    `button.os-badge.os-badge-button` that set the list filters (deviations / not verifiable: Status
    `Issues`, Latest `All`; updates: Latest `Newer available`, Status `All`) and clear area and search.
  - **Lower box**: `div.os-scroll-body` (role region "Dependency rows", tabindex 0) holding
    `table.os-table.os-compact.os-table-sticky`: Environment | Area | Dependency | Installed | Declared |
    Latest | Status, with a filter row: Environment (`SHOW_LABELS`: All environments | Production |
    Development (both lanes) | Development Lane 1 | Development Lane 2, only what the roots hold), Area,
    Dependency search, Latest (`All | Newer available`), Status (`Issues | All`, default Issues). Host
    rows appear once per selection with their environments named; a missing latest on a package / crate /
    tool row is `?`, else `–`. Empty: "No rows match the filters." (+ "Choose All under Status to see every
    dependency." under Issues).
- **Rowless subjects**: a subject without rows and checks is one row from its own facts (Dependency
  `SUBJECT_NAMES`, else the area name; facts longer than 32 characters cut with `…`, full text in
  `title`; Status from `conformity`). NOT_APPLICABLE → one `Not applicable` row.
- **Areas** (`AREA_NAMES`): `uv-world-root` Os (Python), `uv-world-assessment` Assessment Center
  (Python), `uv-world-device-agents` Spark agent (Python), `cargo-world-observer` / `cargo-world-seed`
  Rust, `caddy` / `tunnel-client` / host Tools; unmapped ids as served.
- **Counting** (`countRows`, `isIssue`, one rule for lines, filters, badges): deviation = DRIFT row or
  violated check; not verifiable = UNKNOWN row or check; outdated = `historical` or not FRESH. Never
  counted, never an issue: NOT_APPLICABLE subjects, NOT_DECLARED, OBSERVED, Deployed, No data yet, a
  missing latest, `Newer available`.
- **Spark agent in production** (`SPARK_AGENT`, only `uv-world-device-agents` @ `production`): PACKAGE
  rows with `installed` null show Installed `deployed`, Declared `declared.value`, status `Deployed`;
  its `environment` / `interpreter_conformity` checks with verdict `unknown` are `Deployed`. None counts.
- **Database Guard exclusion.** The Dependency view skips the guard `database` (`DATABASE_GUARD`): its
  subject `database@<own>`, its `/schedule` and `/batch` entries change no Dependency row, figure,
  `Updated`, `Scanning` or cadence (worlds on one cadence beside a database entry read that cadence, not
  `Mixed`).

**Actions** (`guards-actions.js`): `Scan all` → `request-scan {scope: 'all', mode: 'normal'}`; a line's
`Scan` → `{scope: <env>, mode: 'normal'}`; `Recover` → `{scope: 'all', mode: 'recovery'}`; a line's
schedule → `configure-schedule {scope: <env>, cadence}` (Off = `No`). Database Guard bodies add
`guard: 'database'`. One request at a time, never retried; while in flight every action control is
disabled with `aria-busy="true"`; all are unavailable unless the Observer is READY or PAUSED and an
AccessClient is present. **Outcome** (`actionOutcome`; the body decides, not the HTTP code), shown as a
title-line badge and an `.os-toast` naming the Observer's targets (Observer FACT_SHEET, "Control"):

| Answer | Word | Text | Badge |
|---|---|---|---|
| `success` QUEUED / RECOVERED / SCHEDULED | Queued / Recovered / Scheduled | word + targets (`next due` after SCHEDULED) | `healthy` |
| refused `observer_busy` | Busy | nothing was queued | `pending` |
| refused `observer_refused` | Refused | the Observer's reason and detail | `degraded` |
| refused `observer_unavailable` / `observer_wrong_instance` | Unavailable | the detail | `offline` |
| denied `cluster_not_granted` | Refused by system policy | "Refused by system policy: the Observer controls are system-managed, not granted in Governance." | `offline` |
| other denials (incl. the operator check's two-key 403) | Denied | the reason | `offline` |
| anything else (incl. `unsupported_action` 409) | Not executed | the failure class, else `HTTP <status>` | `offline` |

`observer_control` is system-managed (MK `system_permissions`: holder `internal_0`, kinds `request_scan`
and `configure_schedule`, mode `auto`, channel `http`); the gate decides from that declaration alone, so
no text advises a Governance grant and Governance shows nothing of it (§6 "System clusters"). While the
system policy is unavailable the Actions bell lists one warning (§6 "Actions bell").

**Status badges** (`guards-model.js` `STATUS`, `LIVENESS_WORDS`; never green for unknown or outdated):

| Status | Word | `data-status` |
|---|---|---|
| DRIFT / check `violates` | Deviation (`N deviations` on a line) | `degraded` |
| CONFORMS / `conforms` | As declared (`No deviations` on a line) | `healthy` |
| UNKNOWN / `unknown` | Not verifiable | `unknown` |
| not current (historical or not FRESH; last collected facts shown) | Not current | `stale` |
| NOT_DECLARED, NOT_APPLICABLE, OBSERVED, Deployed, Scanning, No data yet | as written | `info` |
| Observer Ready / Paused / Unavailable / Not loaded, Checking | Observer … | `healthy` / `degraded` / `offline` / `unknown` |

Times use one helper (`shortTime`): locale date + hour:minute, no seconds.

**Database Guard** (`database-environments.js`, `database-model.js`, `database-view.js`):

- **Sources.** The own Observer's `GET /databases` (Observer FACT_SHEET, "Relay of database
  observations"): `{instance, published_at, environments[]}` with per environment `source`
  (`own`|`peer`), `instance`, `state`, `reason`, `conformity`, `schema_version`, `generation`,
  `committed_at`, `received_at`, `checked_at`, `subject` (OBSERVED, NOT_CURRENT, PAUSED only). With
  `/databases` served, every environment comes from it. Without it (404) the own environment comes from
  `/current` (subject `database@<own>`, `database_rows[]`; own environment = the subject's
  `physical_id`, else the `database` schedule entry's environment) with the `info` callout
  `NOT_REPORTED_TEXT`; before the first read, from `/current` without the callout.
- **Lines.** One per configured environment (`/health.roots`), Dependency order: name; OBSERVED shows the
  counted figures, any other state its word as one badge; `Updated <last_success_at>`. Only the own line
  has `Next scan`, the schedule select and `Scan`; another line is observation only ("Observed by the
  <instance> Observer" + the state sentence). `Recover` stays in the title line.
- **Environment states** (`ENVIRONMENT_STATES`, pinned against
  `os_organism/Epoptis/observer/src/relay.rs` `EnvironmentState`); `<who>` = "this Observer" or "the
  <instance> Observer":

  | State | Badge | Sentence |
  |---|---|---|
  | OBSERVED | the figures | none |
  | NOT_CURRENT | Not current (`stale`) | "Not current: <who> has not answered since <received>. Its last observation, committed <committed>, is shown and not counted." |
  | UNREACHABLE | No answer (`unknown`) | "No answer from <who> since this page's Observer started. It may not be running, or it did not answer in time." |
  | PAUSED | Paused (`degraded`) | "<Who> is paused (<reason>): what it last committed is frozen and not counted." |
  | NOT_SUPPORTED | Not supported (`info`) | "<Who> is an older version (state schema <n>) without the Database Guard." |
  | NOT_OBSERVED_YET | No data yet (`info`) | "No database observation of this environment yet." |
  | OBSERVATION_FAILED | Observation failed (`offline`) | "The database collection of this environment failed: <reason>." |
  | NOT_VERIFIABLE | Not verifiable (`unknown`) | "The answer for this environment could not be verified as <who>'s own observation: <reason>." |
  | NOT_CONFIGURED | Not configured (`info`) | "No Observer instance of this machine observes this environment." |
  | other | "<value> (unrecognised)" (`unknown`) | "State <value> is not known to this page." |

- **Counting.** Availability is not conformity: only rows of OBSERVED environments count. Rows of a
  NOT_CURRENT or PAUSED environment read `Not current` and show under Status `All` only.
- **Own-line controls.** `Scan` posts `{scope: <own> | 'all', mode: 'normal', guard: 'database'}`;
  the schedule `{scope: <own>, cadence, guard: 'database'}`. Schedule callout: UNLOADABLE (`degraded`):
  "… The operator repairs it with the Observer verb repair-database-schedule."; findings under "Schedule
  entries that are never due:"; ABSENT has none. Messages: no own environment ("… Nothing is shown and
  nothing can be scanned."), never collected, observation without rows.
- **Results table**: Environment | Area | Database | Observed | Declared | Backup | Status; filters
  Environment and Status (`Issues | All`). Area: registry / governance / access → `Os`; assessment →
  `Assessment Center`. Backup = the `DATABASE_SNAPSHOT` location: `count · newest · age`, `None`,
  `Unreadable` / `Foreign`, `Optional evidence` while policy `NOT_DECLARED`. Backup evidence and
  reference differences outside the binding subset never decide the status.
- **Served values** (`database-model.js` `SERVED`): every inner value in the Observer's serde
  `SCREAMING_SNAKE_CASE` spelling (`os_organism/Epoptis/observer/src/state/model.rs`); a node test pins
  each set to its Rust enum. A value outside the sets shows as "<value> (unrecognised)" and is never read
  as none, absent or conforming (unknown verdict → Not verifiable, unknown freshness → Not current).
- **Detail** (`#guards-db-detail`): beside the results, or alone at ≤60rem container width; heading takes
  focus; `Back to results` keeps selection, filters, scroll and returns focus. Sections: Provenance,
  Schema, Reference, Backup and recovery, Health. Selection key `<env>|<role>` survives refreshes; a
  database no longer reported shows only its name and "This database is no longer reported by the
  Observer. Its evidence is not shown." u64 values beyond 2^53 are marked as rounded.
- **Fixtures** `js/panels/fixtures/databases/*.json`: served `/databases` answers (one live Lane 1
  capture; the rest captured from the Observer's multi-instance tests `tests/cli.rs`).

**Hidden stays hidden.** Every element the view toggles with `hidden` carries one `HIDE_HOOKS` class; a
layout rule setting `display` on such an element is written `:not([hidden])` so
`.guards-view [hidden] { display: none; }` wins. The "cascade guard" test parses `components.css` and
`guards.css` and fails on any `display` rule that could outrank it.

**Look.** `css/guards.css` is layout only. Shared rules in `css/components.css` (tokens only):
`.os-scroll-body`, `.os-table.os-table-sticky > thead`, `.os-compact` (one spacing step lower,
28 px controls), `.os-badge.os-badge-button`, `.os-card.os-card-button`, `.os-card-band`,
`.os-card-divided`.

## 12. Home Organism Map

- `views/home/home-view.js` owns identity (wordmark 144 × 108 px, never upscaled), map, details, footer
  and navigation lifecycle. **Home has no status consumer**: no status parameter, snapshot read,
  subscription or status markup; status stays with the shell.
- `views/home/domain-map.js` owns `DOMAINS` (seven canonical identities: CORDIS, MK, Kalliopē, Epóptis,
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
| `os_organism/EC/router/tests/test_runtime_launch_contract.py` | pytest, `tier_b` | reads served UI files as text (script tags, specs, CSS, Runtime/Chat view, clients, gating) |

Run:

```powershell
cd <LaneRoot>\os_organism\EC\ui\js\panels
node --test ui-behavior.test.js
node --test completion-contract-view.test.js reconcile-pending.test.js runtime-launch-contract.test.js guards-view.test.js
cd <LaneRoot>
.\.venv\Scripts\python.exe -m pytest os_organism/EC/router/tests/test_runtime_launch_contract.py os_organism/EC/ui/tests/test_ui_external_consumer_ledger.py
```

`tier_b` tests are deselected by dev plans; prove them by a direct run.

## 14. DevInfra ownership

Source: the active DevInfra export (`<gepetto.devinfraRoot>/os_devinfra/quality/proof_slots.py` `C1`,
`C1_SLOTS`; `catalog.py`). Product lanes read it; catalog rows change only in the DevInfra repository.

- **Families** `ec_ui.behavior`, `ec_ui.completion`, `ec_ui.pending`, `ec_ui.runtime` (owner `EC.UI`,
  cohort C1). Any change under `os_organism/EC/ui/**` triggers all four; `ec_ui.runtime` is also
  triggered by `os_organism/EC/caddy/Caddyfile`. No per-file list.
- **Members**: one node ORACLE per Family (the `// @os-organism-proof ec_ui.<key>.oracle` header line);
  the ledger test is a WIRING member of all four; the Router test is a WIRING member of `behavior` and
  `runtime` only.
- **Residual**: every untagged test under the folder (e.g. `guards-view.test.js`) belongs to
  `ec_ui.residual_tests`, triggered by the same prefix.

## 15. Invariants and gotchas

- **A lane's `EC/ui` is its live UI; production serves the sealed release.** Caddy serves
  `root * "{$OS_ORGANISM_UI_ROOT}"` (the stack passes it, `os_organism/EC/bootstrap/facts.py`). On a dev
  lane a saved file is live at the next reload; in production the UI changes only with a release
  (`<ProdRoot>\current\os_organism\EC\ui`). The Router is long-running, so a lane UI must tolerate an
  older backend: deploy fields are optional (`runtime-client.js`), and the build marker (§8) catches
  stale tabs.
- **Host guard.** Caddy answers 421 to any Host other than `127.0.0.1`, `localhost`, `[::1]`. Only
  `127.0.0.1` also reaches the Observer (§5).
- **Colours are tokens (D5a).** Every colour, gradient and shadow is a custom property in
  `css/tokens.css`; every other sheet uses `var(--os-…)` (or `color-mix()` over them) with no hex,
  colour function or gradient of its own. Pinned for every sheet by the D5a tests in
  `ui-behavior.test.js`.
- **Navigation never cancels work.** A view switch neither cancels nor replays an in-flight command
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

A desktop shortcut that starts the stack with the Os icon. There is no installer; the operator makes it
once by hand. Agents do not create shortcuts.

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
cd <LaneRoot>
bin\os.cmd start
```

A successful start opens `http://{services.caddy.host}:{services.caddy.port}/` in the default browser
unless config `ui.open_browser` is false (`os_organism/EC/bootstrap/__main__.py`
`open_workbench_ui`). Use `http://127.0.0.1:<port>/` for step 8.

| # | Test | Expected |
|---|------|----------|
| 1 | Open the workbench in a new tab | Home shows; five rail entries (Home, Chat, Governance, Runtime Launcher, Observer Guards); no boot-error line; no console errors |
| 2 | Chat: send a message | executes through M2; the answer renders with its telemetry footer |
| 3 | Switch views while a send is pending, then return | view state kept; the send completed or is still running, never cancelled or re-sent |
| 4 | Runtime Launcher | client selector and selected detail render; client/profile selection works |
| 5 | Start / Stop | lamp transitions; Start is refused for an undeployed profile |
| 6 | Governance | Pending Requests and Active Sessions summaries (dialogs open); client settings list and detail |
| 7 | Actions bell | count `N` / `N+` / `?` (hidden at a complete 0); click opens the Actions popover; "Open Governance" navigates to Governance |
| 8 | Observer Guards | with the lane's Observer running (`os start` starts it as the optional sixth service when the lane has its Observer instance entry and binary; otherwise it is skipped): `Observer Ready` (or Paused / Not loaded) and two tiles; without it: `Unavailable` with its cause and no effect elsewhere (the browser console may then log failed requests to the Observer port) |

Stop afterwards with `bin\os.cmd stop`.
