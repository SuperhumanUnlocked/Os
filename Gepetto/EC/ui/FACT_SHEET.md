# Gepetto Workbench UI — Fact Sheet

**Component:** Gepetto.EC.UI
**Fact Sheet Version:** v4.0.0
**Describes Code Version:** BL-194 WO-SP-1 (uiBuild `2026-12-01.9`)
**Last Updated:** 2026-12-01
**Maintainer:** Mirko Kubin
**Status:** Active

Every statement cites `file:line`. Paths are relative to `Gepetto/EC/ui/`
unless they start with `Gepetto/`. The classic page (`main.js`,
`service-hub.js`, the `js/panels/*-panel.js` / renderer / mixin files) is
gone: `main.js` and `service-hub.js` at BL-185 AP-4c-2, the eight classic
panel files at AP-9a (`251d37ed`). A comment that still names one of them
carries a `(retired AP-4c-2)` or `(retired AP-9a)` prefix and is history,
not loaded code (for example `js/views/runtime/runtime-view.js:34-36`).

---

## 1. Served entry

| Step | What | Source |
|---|---|---|
| 1 | `config.js`, a **classic** script, defines `window.GEPETTO_CONFIG` (client id, `uiBuild`, service base URLs) | `index.html:110-112`, `config.js:3-50` |
| 2 | `js/app/entry.js`, the **one ES module** entry; its imports are the dependency order | `index.html:114-116` |
| 3 | The module boots itself when a real `window.document` exists; a test that imports it does not | `js/app/entry.js:275-278` |

- `entry.js` is the **only** module that touches the host. It reads
  `host.GEPETTO_CONFIG` once and passes it down (`js/app/entry.js:1-6`,
  `:134`), and it owns the shell, the boot-failure line and the build-marker
  check (`:151-184`, `:36-51`, `:61-83`).
- The shell is one tab button and one `.panel-wrapper` per view inside
  `#service-tabs` / `#service-content`. Only the active wrapper shows
  (`js/app/entry.js:151-184`, `index.html:35-36`).
- The view ids are `chat`, `governance`, `runtime-launch` and `guards`, in
  tab order (`js/app/factories.js` `VIEW_IDS`); Home is registered by
  `entry.js` and comes first in the rail.

### Architectural rail captions (BL-202 AP-2a)

`entry.js::RAIL_TITLES`, `RAIL_CAPTIONS` and `_labelTab` render a structured
two-line label within each existing native navigation button: Home / The Organism,
Chat / Ergon Cheir, Governance / Melissokómos, Runtime Launcher / Ergon Cheir,
Observer Guards / Epóptis. Primary text alone supplies aria-label and tooltip;
the visible text wrapper is aria-hidden to avoid caption/count name duplication.
These are presentation captions, not another domain capability model or lookup.

`css/shell.css` uses Variant 14's 14px semibold primary, 12px restrained caption,
2px line gap and 64px minimum row, through existing D5a tokens/components.
The label flex item can shrink/wrap separately from the nonshrinking pending
badge; badge semantics and collapsed icon-corner placement remain unchanged.
Both explicit collapse and the existing 900px narrow-window rule hide the
whole text wrapper; icons, primary accessible names and tooltips remain.
224/64px rail widths, stored preference/toggle, view IDs/order, active state
and the existing single navigation port are unchanged. No status/name reads.
Actual spacing, text/badge containment and visual acceptance require browser review.

### Organic Continuity shared foundation (BL-202 AP-7A1)

`css/tokens.css:153-185` owns task, group, decision, workspace and Focus
materials, task geometry/type and the strengthened field boundary. The original
root palette/type/geometry/motion and Home material values remain unchanged.
`css/components.css:1135-1182` binds these through the existing component tokens:
non-Home wrappers receive moderate radial task planes, soft depth, 18px cards
and 15px/1.55 body text with 24px view titles; nested groups lose repeated
illumination/drop shadows. Chat and decision surfaces are quiet/opaque. Input
boundaries retain their original Home value and become stronger in task and
decision contexts (`css/components.css` `.os-input, .os-select`). Existing state,
focus, disabled/busy, semantic glyph and native scroll rules remain authoritative.
No theme picker, new controller or mock logic is shipped.

`css/shell.css:58`, `:222-225`, `:346-354` apply the restrained header wash,
radial rail selection and workspace/Chat canvas materials. The existing active
rail class is read by CSS `:has()`; Entry remains the sole active-view owner.
Home receives neither the wrapper context nor the new workspace canvas. Its
detail card and function chooser are explicitly excluded from overlay contexts;
the shared component rules retain the original Home values. Home renderer/CSS,
shell bounds, rail widths/collapse, original header glyph masks and PNGs are
unchanged. CSS relational-selector rendering, actual contrast and geometry need
running-browser qualification; Node/source checks do not measure them.

`config.js:33` carries uiBuild `2026-12-01.9` (since BL-194 WO-SP-1; `2026-11-30.6` at AP-7A1); the fourteen existing index asset
queries match it. Existing UI behavior/D5a/token/asset oracles remain applicable;
no permanent cosmetic-only test is introduced. Governance Master-Detail is described
below; Runtime slot selection remains separate from this shared foundation.

### Explicit return to Organism (BL-202 AP-2b)

`index.html` supplies the native `back-to-organism` header button, initially
hidden/nonfocusable, with Back to Organism name/tooltip and decorative left arrow.
`entry.js::paintShell` derives visibility from the existing active view: visible
in Chat, Governance, Runtime Launcher and Observer Guards, hidden with tabindex -1
on Home/no active function. Only when the disappearing action itself owns focus
does painting Home focus the stable `home-logo`, with preventScroll.

`shell.js::mount` binds both header buttons to the same local goHome handler and
existing navigate(HOME_TARGET) port. Hidden return clicks are ignored; disposal
removes both bindings. Existing Home deactivation clears selection/details/chooser,
so returning always shows the complete unselected map, independent of entry origin.
No navigation contract/history/context/storage/read/poll or task owner is added.

`css/shell.css` places the shared secondary button within the existing actions
group, alongside the independent release identity in the brand. At 1100px and below the action shows only its
arrow; the accessible name/tooltip remain. Shared focus tokens apply. Rail,
System/Actions/approval, running tasks and view content are unchanged.
The adapted real Entry/header integration oracle covers all four functions from
both Home and rail, single Home navigation, closed selection/chooser, hidden-state
guard, focus ownership and disposal. Actual header geometry requires browser review.

## 2. Composition

```
entry.js  bootWorkbench (js/app/entry.js:123)
  ├─ createHostPlatform (js/app/factories.js:77)       timers, clock, confirm, clipboard, visibility, accessStatus
  ├─ createOsApp (js/app/bootstrap.js:46)                composition root, each factory called once
  │    ├─ services: m2/router/heavy/runtime/access clients (js/app/factories.js:40-48, bootstrap.js:66-70)
  │    ├─ ONE RuntimeStatusStore over those clients      (js/app/factories.js:56-68, bootstrap.js:72)
  │    ├─ ONE ChatSession (slot internal_2)              (js/app/bootstrap.js:74-77, factories.js:25)
  │    └─ navigation + the three views                   (js/app/bootstrap.js:79-87, factories.js:137-180)
  ├─ startRuntimeStore: hydrate, then poll               (js/app/entry.js:215, factories.js:191-208)
  ├─ createStatusSummary: dots + badge into the header   (js/app/entry.js:220-233)
  └─ build-marker check                                  (js/app/entry.js:236-256)
```

| Owner | Module | Ports it receives |
|---|---|---|
| Chat view | `js/views/chat/chat-view.js:157` | chatSession, runtimeStore, completionContract, navigate, config, platform (`js/app/factories.js:139-150`) |
| Governance view | `js/views/governance/governance-view.js:196` | accessClient, routerClient, runtimeStore, pendingReconcile, navigate, config, platform (`js/app/factories.js:151-163`) |
| Epoptis Observer view (BL-192 AP-7) | `js/views/guards/guards-view.js` `createGuardsView` | observerClient (built by `entry.js` over `host.location` and `host.fetch`), accessClient (the two governed actions, WO-7-D/7-G), platform (`js/app/factories.js` `createViewFactories`) |
| Runtime view | `js/views/runtime/runtime-view.js:631` | runtimeStore, heavyClient, accessClient, runtimeClient, controlGating, loadSpecs, navigate, config, platform (`js/app/factories.js:164-178`) |
| Chat session | `js/views/chat/chat-session.js:67` | m2Client, storage, slotId, makeCid, canSend (`js/app/bootstrap.js:74-77`, `js/app/entry.js:195-197`) |
| Status summary | `js/app/status-summary.js:161` | runtimeStore, accessClient, platform, config, onOpenPending (`js/app/entry.js:220-232`) |
| Navigation | `js/app/navigation.js:47` | storage, initialId (`js/app/bootstrap.js:79-82`) |

The three pure helpers are ES modules passed in as ports:
- `RuntimeControlGating` (`js/panels/runtime-control-gating.js:35`, passed at `js/app/factories.js:172`);
- `buildCompletionContractView` (`js/panels/completion-contract-view.js:100`, `js/app/factories.js:145`);
- the `reconcile-pending.js` named exports (`js/panels/reconcile-pending.js:10-104`, `js/app/factories.js:19`, `:158`).

## 3. Ports, no globals

- The composition root reaches for no `window.*`. Every consumer gets the
  same instances through explicit ports (`js/app/bootstrap.js:1-9`), and
  nothing in the factories is put on `window` (`js/app/factories.js:1-8`).
- The service clients take `options.config` in place of the former
  `window.GEPETTO_CONFIG` read (`js/services/router-client.js:2`,
  `js/services/heavy-client.js:1`, `js/services/runtime-client.js:11`,
  `js/services/access-client.js:1`, `js/services/m2-client.js:15`).
- The store takes `config`, `storage`, `isVisible` and `timers` as
  constructor options (`js/services/runtime-status-store.js:16-19`).
- Governance reads the Access status through `platform.accessStatus`. The
  app wires it to the status summary's live value
  (`js/app/entry.js:146-149`, `js/app/factories.js:96`,
  `js/app/status-summary.js:348`).
- **Known residue (F185-35):** the Governance view's *default* platform,
  used only when no platform is passed, still reads `host.lastAccessStatus`
  (`js/views/governance/governance-view.js:66-79`). Nothing sets it since
  the old `main.js` was retired.

## 4. Storage keys and owners

| Key | Shape / rule | Owner |
|---|---|---|
| `gepetto.chat.unified` | `{messages, timestamp}`. Each message is `{role, content, correlation_id?, kind?}`. The last 200 are kept on save; a `QuotaExceededError` keeps the last 50; a corrupt entry is removed | `js/views/chat/chat-session.js:24`, `:26-27`, `:84-123` |
| `gepetto.chat.pending` | `{[slot]: {correlation_id, ts}}`; other slots are kept | `js/views/chat/chat-session.js:25`, `:12-14`, `:125-135` |
| `gepetto.ui.activePanel` | the active view id, restored at boot | `js/app/navigation.js:15`, `:72`, `:118` |
| `gepetto.rtl.*` | the Runtime preference bundle. The store is its sole owner; the Runtime view owns no key | `js/services/runtime-status-store.js:9-12`, `:71`; `js/views/runtime/runtime-view.js:30-32` |

- The history sent with `/execute` is `{role, content}` only, at most the
  last 50 messages, then reduced toward 100k characters while more than one
  message remains (`js/views/chat/chat-session.js:32-33`, `:196-206`).
- The session is the one truncation owner; the Chat view renders what it
  holds (F185-13; `js/panels/ui-behavior.test.js:1973`).
- Host storage reads degrade to `null` when `localStorage` is missing or
  throws. Writes throw through, so the quota fallback sees them
  (`js/app/entry.js:101-113`).

## 5. Timers and polls

| Cadence | What | Condition | Source |
|---|---|---|---|
| 2 s | store poll: heavy/status + ollama/status + `GET /api/profiles/token` | document visible, independent of the active view | `js/app/factories.js:28`, `:191-208`; `js/services/runtime-status-store.js:618-625`, `:656` |
| 4 s | store hydrate timeout at boot (the poll starts whatever hydrate answered) | once | `js/app/factories.js:27`, `:197-200` |
| 30 s | Access health → Access dot | tab visible (a hidden tick skips the read; becoming visible reads at once) | `js/app/status-summary.js:29`, `:255-256`, `:311`, `:315` |
| 10 s | pending badge: write list at `PENDING_WRITE_LIMIT` + session requests | tab visible, as above | `js/app/status-summary.js:30`, `:271-272`, `:312` |
| 2 s | Governance pending list | Governance active, Access not offline, tab visible | `js/views/governance/governance-view.js` `GOVERNANCE_PENDING_POLL_MS`, `_goOnline` |
| 30 s | Governance sessions | Governance active, Access not offline | `js/views/governance/governance-view.js` `GOVERNANCE_SESSIONS_POLL_MS`, `_goOnline` |
| 5 s / 2 s | Epoptis Observer view (both levels, one loop): Observer `/health` handshake + `/batch`; 2 s while a batch is active, queued or waiting; `/current` and `/schedule` when the generation or the Observer process changed, `/schedule` also every 60 s; `/databases` on every accepted tick after them (BL-194 B1-7; not asked again after a 404 until another Observer process answers) | The view active, tab visible (a hidden tick asks nothing and ends the chain; becoming visible ticks at once); released in `deactivate`. After a QUEUED or RECOVERED action the next tick moves to 2 s at once (`hurry`); after SCHEDULED a tick reads `/schedule` at once (`refreshSchedule`) | `js/views/guards/guards-poller.js` `HEALTH_IDLE_MS`, `HEALTH_BUSY_MS`, `SCHEDULE_REFRESH_MS` |
| 2 s | Chat recovery read (`resumePending`) | Chat active, a send pending and not in flight; a pending entry older than 5 min resolves as expired | `js/views/chat/chat-view.js:22`, `:778-780`; `js/views/chat/chat-session.js:30` |

- `GET /api/profiles` is on **no** timer. It is fetched at hydrate,
  lazily through `ensureProfiles`, on Refresh / Redeploy through
  `reloadProfiles`, and once per observed token change
  (`js/services/runtime-status-store.js:537`, `:768`, `:799`, `:722-748`).
- Pinned by `js/panels/runtime-launch-contract.test.js:624` ("nothing in
  the UI puts the LISTING on a timer") and `:2309` (the token "arms no
  timer of its own").
- The first token is a baseline; the same token does nothing; a failure is
  silent (`js/services/runtime-status-store.js:722-727`;
  `js/panels/runtime-launch-contract.test.js:2212`, `:2267`).
- A failed reload keeps the old token, so the next cycle retries
  (`js/panels/runtime-launch-contract.test.js:2284`).
- Becoming visible re-polls the store immediately while the Runtime view is
  current (`js/views/runtime/runtime-view.js:1986-1987`).

## 6. Header status (status summary)

| Item | Rule | Source |
|---|---|---|
| Router dot | from the store's `statusQuality`: `INIT` → loading, `UNKNOWN_STATUS_STALE` → offline, otherwise online | `js/app/status-summary.js:55-60` |
| Runtime state | published as `data-runtime-state` / `data-runtime-reason` on the header root (there is no dot in the markup) | `js/app/status-summary.js:69-79`; `index.html:21-30` |
| Access dot | online **only** on the Access body (`status: 'healthy'` and `service: 'Gepetto Access Service'`); any other 200, or an error, is offline with a reason | `js/app/status-summary.js:37-40`, `:91-102`; `Gepetto/EC/file_service/adapters/http_adapter.py:172-196` |
| Pending badge | the shared wording `formatPendingBadge` (`N` / `N+` / `?`); hidden only when both sources are complete and the total is 0 (`isPendingBadgeHidden`). A click opens Governance | `js/shared/pending-contract.js:67-103`; `js/app/status-summary.js:114-126`; `js/app/entry.js:225-231` |

Governance shows the same count wording, a complete empty list included
(`0`) (`js/views/governance/governance-view.js` `_summaryText`, `getPendingSummary`).

**Actions bell** (header `#actions-trigger`, `js/app/shell.js`). The shell owns its
entries and paints them from the status summary only: `_paint(statusSummary.getSnapshot())`
at mount and on every `statusSummary.subscribe` change (`shell.js:559-560`); the
entries are the pending-state line (`actionsSummaryText`), the system warning
(`systemWarningRow`), the bell's warning marker and the Actions list rows
(`actionsListRows`; `_paint`, `_paintMarker`, `_paintList`, `shell.js:383-453`). The summary reads Access `/health` and the system
policy every 30 s and the write list plus session requests every 10 s
(`status-summary.js:358-428`, timers `:447-448`, mount `:454-456`, becoming visible
`:451`) and takes Router/Runtime from the RuntimeStatusStore (`:444`).

- **Source and cadence** (BL-194 WO-UI-F). `readPolicy` (`status-summary.js:376`)
  reads GET `/ops/clients` (`AccessClient.getClientSettings`) with `/health`: at
  mount, on the existing 30 s Access timer and when the page becomes visible; never
  while hidden, never while its own previous read is in flight (`policyInFlight`),
  no timer of its own. It is its own promise beside `readAccess`, so a failed, slow
  or malformed answer changes only `systemPolicy` and delays no other read. The
  request has no timeout of its own (as `/health` and the pending reads): a hung
  read blocks only the next policy reads. Without `getClientSettings` (a test
  double) the state stays unknown. Governance, Runtime and the store keep their own
  `/ops/clients` reads.
- **Three states** (`systemPolicyFromSettings`, `nextSystemPolicy`,
  `SYSTEM_POLICY_START`; snapshot `systemPolicy {state, reason, warning}`): only
  `system_policy.available` and `.reason` decide, as the DTO pairs them
  (`available: true` with `reason: null`; `available: false` with a non-empty
  reason); nothing is read from clients, grants or the vocabulary. `available`,
  `unavailable` (with the served reason), and `unknown`: a failed read, a missing
  field or any other shape; unknown is never available. The start is `unknown`
  without warning; the first confirmed answer decides.
- **Clearing rule.** `warning` is raised by a confirmed `available: false` and
  cleared only by a confirmed `available: true`; an unknown read keeps a shown
  warning (and its last served reason) and raises none. The field describes the
  running capability gate, not the declaration file: a repaired declaration clears
  the warning only once the running Access service has loaded it and reports the
  policy available.
- **Entry.** While `warning` is raised the Actions list starts with exactly one
  `li.os-actions-item.os-actions-warning[data-key="system:policy"][data-kind="system-warning"]`
  (rebuilt with the list on every paint, so never twice): `span.os-actions-text`
  "System policy unavailable: <served reason>. Every capability grant is refused
  until the running Access service reports the system policy available again." and
  the shared badge `span.os-actions-state.os-badge[data-status="offline"]`
  "Warning" (components.css, D5a; WO-UI-G: `offline`, the most severe status, as
  the bell's marker; WO-UI-F had `degraded`). No action, no
  dismissal, no focus stop (the rows are none); it is read as a row of the list
  "Observed requests". The request rows follow unchanged, in their order. It is
  not a pending request: the pending count and the pending line stay as without
  it.
- **Attention** (BL-194 WO-UI-G, PL). While a system warning entry exists
  (`systemWarningRow` is not null: the one condition that also draws the entry;
  today only the system policy raises it) the closed bell carries
  `span#actions-warning-marker.os-bell-marker[aria-hidden="true"]`, the text "!",
  `data-status` the entry's status (`offline`), so the closed and the open bell
  agree. It is created by `mount` inside the bell after the pending count and
  toggled with `hidden`: never for an unknown or available policy, gone with the
  warning. Look (`css/shell.css`, beside the count's rule `.os-header-icon > .os-count`):
  `.os-header-icon > .os-bell-marker` at the glyph's upper left (the count sits at
  the upper right), 18 px, `--os-text-xs` semibold, round (`--os-r-full`), and with
  `[data-status="offline"]` `--os-status-offline` (= `--os-color-error`, the
  shared `.os-badge[data-status="offline"]` colour) as text colour and 1 px inset
  ring; no fill, no motion, no `display` rule (`hidden` wins), not a control, no
  focus stop. The marker means "a system warning is listed in Actions"; it does
  not mean a pending approval: the count (`#pending-badge.os-count`, amber, or the
  outlined muted `?`), the pending line and the Governance rail count are
  unchanged beside it. The bell's name carries the marker: aria-label
  `Actions, system warning[, N pending]. Show actions` and title
  `Actions, system warning` while it is shown; without it exactly
  `Actions[, N pending]. Show actions` and `Actions` as before.

### Governance activity and selected-client settings (BL-202 AP-7A2)

`js/views/governance/governance-view.js` `mount`, `openActivity`, `_modal` render
compact global Pending Requests and Active Sessions summaries. Existing detail nodes
move between a hidden parking region and an accessible, labelled dialog; opening or
closing adds no reads, polls or action handlers. Escape/backdrop/Close dismiss;
Tab stays within rendered controls; close restores focus, and deactivate closes all
view-owned dialogs without cancelling authorized operations. Dispose releases timers,
overlays and delegated listeners. Modal/scroll geometry still requires browser review.

`renderPendingList` groups by exact originating client_id while retaining each
request's existing cardKey and DOM node; typed outcomes/markers and authoritative-kind
reconciliation still decide removal. `renderSessions` groups full session information
by client_id and retains client-scoped revoke. Neither global activity source is
filtered by the independently selected settings client or settings eligibility.
Pending remains N/N+/? with incomplete-read explanations; sessions N/?; unavailable
reads never fabricate an empty complete count. Existing 2s/30s timers and owners remain.

`refreshClientSettings`, `renderClientSettings` maintain one bounded independently
scrollable list and one detail surface. Eligibility is is_bound && visible_in_ui,
with no ID blacklist; name and unique client_id are shown. Selection survives
refresh/reorder while eligible, falls back to the first eligible returned client,
and handles empty/unavailable reads. The complete vocabulary, auto-only constraints,
root preview/apply and explicit target IDs remain authoritative.

`handleGrantChange`, `handleRevokeSession` and `showWorkspaceRootChangeModal` latch
operations by their original client/pair, never by current selection. Selection
does not cancel, repeat or redirect work. Grant pending/outcome state survives
selection/re-entry; newer settings reads and operation revisions fence stale results.
Root Apply requires the current matching preview; edited, obsolete or closed previews
cannot enable another target.

**System clusters** (BL-194 B0-3; WO-UI-E; WO-SP-1). GET `/ops/clients` serves
`system_policy` `{available, reason}` (read only by the Actions bell, §6 "Actions
bell"); the system clusters themselves are not served.
Governance shows nothing about system permissions, in no case (PL, WO-UI-E: the
WO-UI-B block "System-managed permissions" is removed): no block, no notice, also
when the policy is unavailable (then every grant is refused and the grant editor is
empty); with an available policy, or a response without the field, Client Approval
Settings render as before WO-UI-B. Governance does not read `system_policy`:
`renderGrantGroups` draws groups from `grant_vocabulary` alone, which the gate
serves without any system cluster (`M2/policy/capability_gate.py`
`grantable_clusters`), and grants only for its pairs, so no system cluster and no
inert stored `observer_control` grant of a client is ever rendered; `internal_0` is
served `visible_in_ui: false` and is never a settings client. Pinned by
`js/panels/reconcile-pending.test.js` ("WO-UI-E …"). The view's code is again the one
before WO-UI-B (`systemClusters` removed, WO-SP-1). Late successful root/revoke operations re-read through
the current activation; disposed views perform no late DOM work. Feedback retains
its existing bounded lifetime. Shared pending/runtime owners and backend policy do
not change.

`css/governance.css` composes AP-7A1 shared materials/components; its 48rem container
query reads actual workspace width, stacking summaries/Master-Detail when needed.
The client list and dialog body scroll independently, including wide session tables.
`js/panels/reconcile-pending.test.js` extends existing functional fixtures for
identity eligibility, selection stability, grouped global truth, keyed node retention,
read/timer independence, focus/dismissal, late operations and matching-preview refusal.
The existing UI behavior/D5a and asset-parity oracle remains unchanged and applicable.

## 7. Runtime view rules

The deploy axis, bundle redeploy, the change token and the operator wording
all live in `js/views/runtime/runtime-view.js`. Its pure exports carry the
closed maps.

- **Deploy axis.**
  - `DEPLOY_REASON_ACTIONS` (`:67-121`) is a closed map of the ten
    `DeployReason` codes. Each entry carries its next action and its `bundle`
    class (`needed` / `blocked` / `unhelped` / `settled`, `:72-119`).
  - The action is keyed on the **reason code**, never the state; an
    unrecognised code renders raw.
  - A DTO with no `deploy_state` key (an older Router) renders nothing and
    refuses nothing (`_fillDeployAxis` `:1087-1091`; `_isDeployRefused`
    `:1122`).
- **Start = `can_start` AND deployed.**
  - The deploy refusal is passed into the gating as `opts.deployRefused`,
    like `stale` and `busy` (`:1061-1069`;
    `js/panels/runtime-control-gating.js:56`).
  - It refuses Start only.
  - No refusal can turn a `false` backend flag into an enabled button
    (`js/panels/runtime-control-gating.js:15-21`).
- **Bundle redeploy.**
  - There is one client-scoped control.
  - `classifyBundleSignal` (`:371`) answers blocked / needed / unknown /
    neutral, worst first. Only `neutral` and `blocked` refuse
    (`js/panels/runtime-control-gating.js:135`).
  - An explicit `confirm` names the whole bundle (`:50-53`, `:1807`).
  - Outcomes come from the closed `DEPLOY_OUTCOMES` map over `ClientSyncStatus`
    (`:124-159`, `redeployOutcome` `:535`).
  - A request that produced no outcome is told apart by status
    (`redeployErrorOutcome` `:560`). A 404/405 marks `.unsupported`
    (`js/services/runtime-client.js:134-146`).
  - The transport is `RuntimeClient.deployClientBundle`
    (`js/services/runtime-client.js:138`).
- **Listing reload.**
  - Every completed Refresh and Redeploy reloads the listing once
    (`handleRefresh` `:1763`, `handleRedeploy` `:1793`, reload at `:1819`).
  - A failed reload is said in the same message and escalates the level,
    never lowers it (`withListingReload` `:587`,
    `LISTING_RELOAD_FAILED_TEXT` `:55-56`).
- **Change announcement.**
  - `profileChangeMessages` (`:449`) groups by client.
  - The notice is sticky (`showFeedback(..., {sticky: true})` `:990-1011`,
    `:1043`).
  - It is cleared only after `RUNTIME_FEEDBACK_MS` (8 s, `:45`) **and** once
    the client is balanced (`_profileImbalance` `:1019`,
    `_updateStickyNotices` `:1024-1035`).
- **Dropdown.**
  - Rebuilt from the current lane under a signature guard
    (`_updateProfileDropdowns` `:1389-1424`).
  - An empty listing stays disabled after the button repaint (F185-31,
    `_updateButtonStates` `:1426-1452`).
- **Readiness prose.**
  - `CONTROL_READINESS_TEXT` (`:162-203`) is a closed map over the
    `ControlState` × `ReadinessState` pair. An unrecognised pair renders raw
    (`controlReadinessText` `:355`).
- **Active profile line.**
  - `activeProfileLabel` / `activeProfileTitle` (`:283`, `:298`) give display
    name · `runtime_release`.
  - A missing segment is dropped, never printed as `null`.
- **KV budget.**
  - The only editable Heavy parameter, a ceiling-derived discrete select
    (`buildKvCacheBudgetChoices` `:307`; `config/runtime_specs.v0.json`).
  - Start and preview send what `getApiOverrides` projects, and only that
    (`Gepetto/EC/router/tests/test_runtime_launch_contract.py:42-48`).

## 8. Build marker

- `config.js:6-33` carries `uiBuild` and its release discipline:
  - one marker for the whole tree;
  - bump it in the same commit as any served change (`*.md`-only needs none);
  - the value is opaque and compared for equality;
  - it must change, not merely grow.
- `createBuildMarkerCheck` (`js/app/entry.js:61-83`) re-fetches `config.js`
  uncached (`:238-243`) and reads the marker from the **text**; it never
  re-executes it.
  - It is silent on every failure and latched once stale.
  - It runs when the tab becomes visible and on each new profile-change
    sequence (`:246-256`).
  - It shows the non-dismissable `.rtl-build-notice` (`BUILD_STALE_TEXT`
    `:22-24`, `showBuildNotice` `:85-99`).
- Pinned by `js/panels/runtime-launch-contract.test.js:645`, `:657`.
- **Cache policy and the `?v=` convention (F185-73, F185-83).** The server
  makes every UI file revalidate; the URL version makes a release unmissable.
  - Caddy sets `Cache-Control: no-cache` on the UI handler only, before
    `file_server`; the `/access`, `/router` and `/m2` proxies carry none
    (`Gepetto/EC/caddy/Caddyfile:77-88`). The browser may keep a copy but
    must ask on every use. `file_server`'s ETag and Last-Modified make an
    unchanged file a 304. This covers `config.js`, `entry.js` and every module
    of the import graph, which carry no version. Pinned by
    `js/panels/runtime-launch-contract.test.js:196-210`.
  - Stylesheets and the wordmark carry `?v=<uiBuild>` in `index.html`; the
    avatar symbol gets it at runtime (`osSymbolSources`,
    `js/views/chat/chat-view.js:72`). A test holds the literal equal to
    `config.js` (`js/panels/ui-behavior.test.js:3439`, `:3464`). A bump changes
    those URLs, so no copy cached under an old URL is used again.
  - Scripts stay unversioned: the Router contract test pins both script tags
    literally and nothing rewrites module imports (no build step).

## 9. Boot-failure path

- Each of these puts one visible `.boot-error` alert line (`BOOT_FAILED_TEXT`)
  at the top of `#service-content` and logs to the console
  (`js/app/entry.js:36-51`, `:127-132`):
  - a missing `GEPETTO_CONFIG` (`:134-138`);
  - a missing shell element (`:139-142`);
  - a factory refusal in `createOsApp` (`:186-204`, `js/app/bootstrap.js:22-24`);
  - a failed first mount (`js/app/bootstrap.js:91-101`, `js/app/entry.js:258`).
- In each case `bootWorkbench` returns `null` before the app exists (the
  first three cases), or it keeps the line up after mount rejects
  (`js/app/entry.js:258`).

## 10. Service clients

All clients but one use same-origin paths that Caddy proxies
(`config.js:35-49`). The exception is the Observer client (BL-192 AP-7): the
Epoptis Observer is not behind Caddy, so the UI knows one port rule, the
offset below.

| Client | Base URL | Purpose | Source |
|---|---|---|---|
| M2Client | `/m2` | the sole execution path: `execute`, `getExecuteResult` | `js/services/m2-client.js:29`, `:51`, `:121` |
| HeavyClient | `/router` | Heavy load / stop / refresh / resolve-preview, Ollama lane; `_errorFromResponse` keeps an object `detail` as `.refusal` | `js/services/heavy-client.js:13`, `:44`, `:121`, `:141`, `:160` |
| RuntimeClient | `/router` | profiles, profile token, heavy status, client status, `deployClientBundle`; no profile write transport | `js/services/runtime-client.js:24`, `:61`, `:101`, `:138`, `:199`; `Gepetto/EC/router/tests/test_runtime_launch_contract.py:66-69` |
| RouterClient | `/router` | models, health and explicit own-release read | `js/services/router-client.js` |
| AccessClient | `/access` | pending, sessions, client settings, workspace, `/health`; the two Observer actions `observerRequestScan` / `observerConfigureSchedule` (`POST /ops/observer/request-scan`, `/configure-schedule`), which answer `{httpStatus, body}` on 200, 403, 409, 503 and 500 alike and reject only on another status or no answer | `js/services/access-client.js` |
| ObserverClient | `http://127.0.0.1:<page port + 820>` | the paired Observer's `/health` (handshake), `/current`, `/batch`, `/schedule`; GET only | `js/services/observer-client.js` |

**Router release read** (`RouterClient.getOsRelease({signal} = {})`): only effective
baseUrl exactly `/router` may request `GET /api/release`, through the existing
request wrapper with `cache: 'no-store'`, `redirect: 'error'` and the caller's
signal. Other bases return `{kind: 'unknown', tag: null, rehearsal: null}` without
fetching identity. Successful JSON is returned unchanged; HTTP, network, parsing
and abort failures reject. No automatic invocation, polling, retry, timer or
persistence. Shell integration and strict payload/display validation are separate
owners; health/models and their configured-base behavior remain unchanged.

**Persistent release label** (`js/app/shell.js`, `entry.js`, `index.html`,
`css/shell.css`): Entry passes its existing RouterClient and platform timers.
The shell starts one nonblocking read on first mount only when shell and label
markup exist, initially Unknown. A 4000 ms deadline aborts; settlement clears
the deadline; disposal aborts/clears and all late completions are ignored.
Closed own fields kind/tag/rehearsal are required. Release tags are nonblank,
at most 128 Unicode code points, without Cc/Cf characters, with a strict boolean
rehearsal flag. Exact tags are displayed unchanged, with ` · Rehearsal` when true.
Development and unknown require null tag/rehearsal and map to DEV/Unknown.
Invalid payloads, transport failures and timeout remain Unknown. Rendering uses
textContent; full identity stays in the accessible name/title and in a bounded,
keyboard-focusable horizontal scroll area beside the logo across views. No
status/poll/store/navigation coupling or persisted identity. Reload reads again;
the existing uiBuild stale notice remains independent. Browser fit is qualified
separately from DOM tests.

**Observer client rules** (`js/services/observer-client.js`; shapes: Observer FACT_SHEET, "Serving"):

- **Base.** `http://127.0.0.1:${Number(location.port) + OBSERVER_PORT_OFFSET}` with `OBSERVER_PORT_OFFSET = 820`, the one copy of `OS_PORT_OFFSET` in `Gepetto/Epoptis/observer/src/port_contract.rs`; `js/panels/guards-view.test.js` fails when the two differ. Never `location.hostname`: a page opened on another host name (`localhost`) is UNAVAILABLE with that cause and asks nothing.
- **Requests.** GET only (`/health`, `/current`, `/batch`, `/schedule`, `/databases`), to the own Observer only (the browser never asks another Observer: the own one relays the other environments); the one header is `X-Epoptis-Nonce` on `/health`; `credentials: 'omit'`, `cache: 'no-store'`; the cache buster is `_`; each request gives up after 4 s.
- **Handshake.** Every `/health` carries a fresh nonce. The Observer is accepted only when the answer echoes that nonce and its `origin` equals `location.origin`. Liveness is `UNKNOWN` before the first answer, then `READY`, `PAUSED` or `NOT_LOADED` from `readiness`, or `UNAVAILABLE` with a cause: `no_answer`, `wrong_pairing` (another origin, a stale nonce, a 403/421), `localhost`, `no_port`, `bad_answer`. Every verdict carries its check time; an unavailable Observer keeps no data of the last one, so nothing is shown as current from a cached READY.
- **Isolation.** The Observer being absent changes nothing else in Os: only the Epoptis Observer view reads it.

## 11. Tests and what each loads

| Suite | Loads | Source |
|---|---|---|
| `js/panels/ui-behavior.test.js` (node) | app/{navigation, bootstrap, factories, entry, status-summary}, views/chat/{chat-session, chat-result, chat-view}, views/runtime/runtime-view, views/home/{home-view,domain-map}, shared/pending-contract, the services (m2, access, api, service-registry, runtime-status-store); reads `index.html` and `views/chat/chat-view.js` as text | `:11`, `:14`, `:36`, `:237-238`, `:549`, `:719-721`, `:1198-1237`, `:1265-1266`, `:1340`, `:1504`, `:1519`, `:1536`, `:1833`, `:1903`, `:1998`; the system policy in the summary and the bell's system warning (WO-UI-F: states, clearing rule, cadence, no overlap, isolation, one entry, not counted, the boot path); the closed bell's system warning marker (WO-UI-G: shown and cleared with the entry, none for unknown or available, beside an unchanged count, `?` and rail count, name and title, the same status as the row badge, the CSS token) |
| `js/panels/completion-contract-view.test.js` (node) | `completion-contract-view.js` | `:15`, `:215` |
| `js/panels/reconcile-pending.test.js` (node) | `reconcile-pending.js`, shared/pending-contract, views/governance/{action-outcomes, governance-view}, app/navigation | `:12`, `:149-150`, `:276-277`, `:625` |
| `js/panels/guards-view.test.js` (node) | services/{observer-client, access-client}, views/guards/{guards-model, guards-actions, guards-poller, guards-view, database-model, database-environments, database-view} (on a minimal fake DOM), the served `/databases` answers in `js/panels/fixtures/databases/`, and `Gepetto/Epoptis/observer/src/{state/model.rs, relay.rs}` as text, views/governance/governance-view; reads `Gepetto/Epoptis/observer/src/port_contract.rs` as text | the handshake, five-area, counting (NOT_APPLICABLE, Spark agent, No data yet), row (`?`, host rows once), rowless-subject, environment-line (per-environment Updated, No deviations, N updates available per environment incl. a PC tool in several, zero hidden, never an issue), time (no seconds), filter (Issues/All, Newer available alone and combined, never an issue), request-body, outcome (the system-policy refusal), AccessClient, Governance-mode (no auto-only rule), database-guard exclusion (WO-UI-A), the tiles' shared structure and reused tokens (WO-UI-E), read-loop and port-contract tables; the Database Guard (WO-UI-C: model columns, status, line, schedule callout, detail sections, guard bodies; the page, its detail and Back to results, the selection across refreshes and a removed database, Scan/schedule/Recover bodies and outcomes, the pause, no own environment, the one read loop); the entry level (one tile with the page's line states, the level surviving a poll, back, re-entry, the unavailable tile), re-entry through the existing Observer Guards navigation lifecycle, the fixed compact Dependency Guard page entered through the tile (upper box without filters or counts, the header's filter row aligned to the columns, one keyboard-reachable scroll body holding the sticky-header table, first render All with data, the empty-result line), the figure buttons (aria-labels, the filters each click sets, No deviations not a button), the uniform time badges (`No scan scheduled`, `Not updated yet`), the cascade guard (every element toggled with `hidden` carries one `HIDE_HOOKS` class; no `display` rule of `components.css`/`guards.css` that can match it outranks the hidden rule), Scan all with three targets, the in-flight lock, Busy, a line's scan and schedule, the system-policy refusal, PAUSED -> Recover, the unavailable page |
| `js/panels/runtime-launch-contract.test.js` (node) | views/runtime/runtime-view (import and source text), app/{navigation, factories, entry (text)}, `runtime-control-gating.js`, the services (store, heavy, api, router, runtime); reads `config.js` and `Gepetto/EC/caddy/Caddyfile` as text | `:18`, `:34`, `:201`, `:282-283`, `:357-434`, `:610-662`, `:711-716`, `:1480-1595`, `:1696` |
| `tests/test_ui_external_consumer_ledger.py` (pytest) | `git grep`s `Gepetto/` and `tools/` for UI-byte readers outside this folder; each must be ledgered with a disposition and reason | `:23-24`, `:28-67`, `:70-85` |
| `Gepetto/EC/router/tests/test_runtime_launch_contract.py` (pytest, `tier_b`) | reads 11 served files as text: `index.html`, `config/runtime_specs.v0.json`, `css/{runtime-launch,chat}.css`, `js/app/factories.js`, `js/views/{runtime/runtime-view,chat/chat-view}.js`, `js/services/{runtime-status-store,runtime-client,heavy-client}.js`, `js/panels/runtime-control-gating.js` | `:12`, `:15-19`, `:26-27`, `:82-87`, `:228-230` |

Run a node suite with `node --test <file>` from `js/panels/`. Run the two
pytest files with `python -m pytest Gepetto/EC/router/tests/test_runtime_launch_contract.py Gepetto/EC/ui/tests/test_ui_external_consumer_ledger.py`.

## 12. DevInfra ownership

These facts are from the activated DevInfra revision `24e33c14`,
`gepetto_devinfra/quality/catalog.py`. **Since BL-182 AP-3 (export
`f5391bbe`, `catalog.py:510-515`) the exact path partition below
(`UI_PATHS`, `UI_SUITES`, `UI_PROOF`, `UI_CONSUMER`) is retired:** the
Families are cohort C1 (`proof_slots.py` `C1`), triggered by `Gepetto/EC/ui/**`,
and every untagged `*.test.js` under the root (e.g.
`js/panels/guards-view.test.js`) belongs to the owner residual. The list
below is kept as history.

- **Exact partition.**
  - `UI_PATHS` names every tracked file under `Gepetto/EC/ui/`: 37 = 1
    documentation + 1 static asset + 30 product source + 5 tests
    (`catalog.py:510-511`, `:532-570`).
  - Adding a product file requires a reviewed disposition (`:511`).
  - The BL-185 AP-9b-2 audit found `git ls-files Gepetto/EC/ui` equal to
    `UI_PATHS`, with no file missing on either side.
- **Families.**
  - `ec_ui.completion`, `ec_ui.pending`, `ec_ui.runtime` and
    `ec_ui.behavior` (owner `EC.UI`) each have one node ORACLE, the suite in
    `UI_SUITES` (`:523-528`, `:597-598`), and fall back to the owner
    (`fallback="OWNER:EC.UI"`, `:603`).
  - The ledger is a WIRING member of every Family (`:517`, `:599`). The
    Router test is a WIRING member of `runtime` and `behavior` only, as a
    `tier_b` selector (`:518-522`, `:600-601`).
  - The Caddyfile is an external trigger of `runtime` (`:571-576`).
- **Residual.** The folder's pytest files belong to `ec_ui.residual_tests`,
  the EC.UI owner sweep (`gepetto_devinfra/quality/repository_policy.py:14`,
  `:120`). The bounded T2 plan of WO-AP-9a-ACC ran it as member
  `pytest:Gepetto/EC/ui` (F185-32).
- **Who edits the catalog.** DevInfra is Lane 9's: catalog rows change in
  the DevInfra repository under a Lane-9 WO, never from a product lane
  (`D:\Gepetto_PM\master.md` §2.8, `:175-176`).

## 13. Gotchas

- **A lane's `EC/ui` is its live UI; production serves the sealed release.**
  - Caddy serves `root * "{$GEPETTO_UI_ROOT}"` with `Cache-Control "no-cache"`
    before `file_server` (`Gepetto/EC/caddy/Caddyfile:79`, `:86-87`).
  - The stack passes `GEPETTO_UI_ROOT` in the Caddy environment
    (`Gepetto/EC/bootstrap/facts.py:258-267`).
  - On a dev lane a saved file is live at the next reload. In production
    the UI changes only with a release.
  - The Router is a long-running process, so a lane UI must tolerate the
    backend actually running. That is why the deploy fields are optional
    (`js/services/runtime-client.js:50-55`).
  - It is also why the build marker exists (§8).
- **Colours are tokens (D5a).** Every colour, gradient and shadow is a custom
  property in `css/tokens.css`. Every other sheet reads them through
  `var(--os-…)` (or `color-mix()` over them) and carries no hex, no colour
  function and no gradient of its own. Pinned for every sheet by
  `js/panels/ui-behavior.test.js` ("AP-X-2b-1 D5a", "AP-X-2b-3 D5a",
  "AP-X-3a D5a").
- **Navigation never cancels work.** A view switch neither cancels nor
  replays an in-flight command (`js/app/navigation.js:4-10`). An execute is
  never cancelled by navigation, New Chat or dispose
  (`js/views/chat/chat-session.js:4-10`).

## 14. Directory structure (`git ls-files Gepetto/EC/ui`, 68 files)

Every tracked file, sorted; regenerated from `git ls-files` (X-3c), never edited by hand.

```
Gepetto/EC/ui/FACT_SHEET.md
Gepetto/EC/ui/assets/os-symbol@1x.png
Gepetto/EC/ui/assets/os-symbol@2x.png
Gepetto/EC/ui/assets/os-symbol@3x.png
Gepetto/EC/ui/assets/os-wordmark@1x.png
Gepetto/EC/ui/assets/os-wordmark@2x.png
Gepetto/EC/ui/assets/os-wordmark@3x.png
Gepetto/EC/ui/assets/os.ico
Gepetto/EC/ui/config.js
Gepetto/EC/ui/config/runtime_specs.v0.json
Gepetto/EC/ui/css/base.css
Gepetto/EC/ui/css/chat.css
Gepetto/EC/ui/css/components.css
Gepetto/EC/ui/css/governance.css
Gepetto/EC/ui/css/guards.css
Gepetto/EC/ui/css/home.css
Gepetto/EC/ui/css/runtime-launch.css
Gepetto/EC/ui/css/shell.css
Gepetto/EC/ui/css/tokens.css
Gepetto/EC/ui/index.html
Gepetto/EC/ui/js/app/approval-card.js
Gepetto/EC/ui/js/app/bootstrap.js
Gepetto/EC/ui/js/app/entry.js
Gepetto/EC/ui/js/app/factories.js
Gepetto/EC/ui/js/app/navigation.js
Gepetto/EC/ui/js/app/shell.js
Gepetto/EC/ui/js/app/status-summary.js
Gepetto/EC/ui/js/panels/completion-contract-view.js
Gepetto/EC/ui/js/panels/completion-contract-view.test.js
Gepetto/EC/ui/js/panels/fixtures/databases/lane1-live.json
Gepetto/EC/ui/js/panels/fixtures/databases/not-current.json
Gepetto/EC/ui/js/panels/fixtures/databases/not-observed-yet.json
Gepetto/EC/ui/js/panels/fixtures/databases/older-and-paused.json
Gepetto/EC/ui/js/panels/fixtures/databases/three-observed.json
Gepetto/EC/ui/js/panels/guards-view.test.js
Gepetto/EC/ui/js/panels/reconcile-pending.js
Gepetto/EC/ui/js/panels/reconcile-pending.test.js
Gepetto/EC/ui/js/panels/runtime-control-gating.js
Gepetto/EC/ui/js/panels/runtime-launch-contract.test.js
Gepetto/EC/ui/js/panels/ui-behavior.test.js
Gepetto/EC/ui/js/services/access-client.js
Gepetto/EC/ui/js/services/api-client.js
Gepetto/EC/ui/js/services/heavy-client.js
Gepetto/EC/ui/js/services/m2-client.js
Gepetto/EC/ui/js/services/observer-client.js
Gepetto/EC/ui/js/services/router-client.js
Gepetto/EC/ui/js/services/runtime-client.js
Gepetto/EC/ui/js/services/runtime-status-store.js
Gepetto/EC/ui/js/services/service-registry.js
Gepetto/EC/ui/js/shared/markdown.js
Gepetto/EC/ui/js/shared/outcome-wording.js
Gepetto/EC/ui/js/shared/pending-contract.js
Gepetto/EC/ui/js/views/chat/chat-result.js
Gepetto/EC/ui/js/views/chat/chat-session.js
Gepetto/EC/ui/js/views/chat/chat-view.js
Gepetto/EC/ui/js/views/governance/action-outcomes.js
Gepetto/EC/ui/js/views/governance/governance-view.js
Gepetto/EC/ui/js/views/guards/database-environments.js
Gepetto/EC/ui/js/views/guards/database-model.js
Gepetto/EC/ui/js/views/guards/database-view.js
Gepetto/EC/ui/js/views/guards/guards-actions.js
Gepetto/EC/ui/js/views/guards/guards-model.js
Gepetto/EC/ui/js/views/guards/guards-poller.js
Gepetto/EC/ui/js/views/guards/guards-view.js
Gepetto/EC/ui/js/views/home/domain-map.js
Gepetto/EC/ui/js/views/home/home-view.js
Gepetto/EC/ui/js/views/runtime/runtime-view.js
Gepetto/EC/ui/tests/test_ui_external_consumer_ledger.py
```

## 15. Windows shortcut (operator instruction)

A desktop shortcut that starts the stack with the Os icon. There is no
installer; the operator makes it once by hand. EX does not create shortcuts.

| Field | Production | A dev lane |
|---|---|---|
| Target | `"D:\Gepetto_Prod\gepetto.cmd" start` | `"<lane root>\Gepetto\bin\gepetto.cmd" start` |
| Start in | `D:\Gepetto_Prod` | `<lane root>` |
| Icon | `D:\Gepetto_Prod\current\Gepetto\EC\ui\assets\os.ico` | `<lane root>\Gepetto\EC\ui\assets\os.ico` |

1. Right-click the desktop: New → Shortcut. As the location enter the Target
   above, then name it `Os`.
2. Open the shortcut's Properties. Set Start in. Then Change Icon… → Browse →
   the Icon path above → OK.
3. Double-click it: a console window runs `gepetto.cmd start`. `status`, `stop`
   and `restart` stay command-line actions.

- **Production only after a release that carries `assets/os.ico`.** The icon
  path goes through the `current` junction, so it follows every activation and
  switch-back without being edited.
- **Taskbar pin.** Windows does not pin a `.cmd` target. To pin, use
  `%SystemRoot%\System32\cmd.exe /c ""D:\Gepetto_Prod\gepetto.cmd" start"` as
  the Target, with the same icon.

## 16. Epoptis Observer view (BL-192 AP-7)

One registered view, `guards`, reached from the rail line `Observer Guards`
(`entry.js` `RAIL_TITLES`/`RAIL_CAPTIONS`: Observer Guards / Epóptis) and from the Home Organism Map's
Epóptis details (`views/home/domain-map.js` `DOMAINS` destination `guards`).
The Guard view reads the paired Observer (GET only,
`ObserverClient`) and offers two governed actions through S1 (`AccessClient`,
cluster `observer_control`).

- **Levels** (PL ruling, WO-7-H; BL-194 B1-5 adds the Database Guard page),
  states inside the one view, no navigation: `entry`, `dependency`,
  `database` (`guards-view.js` `refresh` dispatches on the level). Entering the view shows the entry level; a poll never changes
  the level. Both levels show the same read of the one loop (no extra request
  for the tile).
  - **Entry level.** Title `Epoptis Observer` with the Observer badge
    (`Observer Ready`, `Paused`, `Not loaded`, `Checking`; unavailable is
    `offline`, its cause once as a page-level callout). Below it one tile per
    Guard from the descriptors `guards-model.js` `GUARDS` (`Dependency
    Guard`, `Database Guard`; no placeholder tile; the Database Guard tile
    shows the own environment's line, none without an own environment). A tile is one control
    (`button.os-card.os-card-button`, keyboard and focus ring) showing its
    title and one short line per environment in `roots`, plain badges (the
    tile is one control; WO-7-K): the deviations state (`No deviations`,
    `N deviations`, `No data yet`), `N updates available` when N > 0,
    `Scanning` while a batch is at it, and `Updated <time>` (that
    environment's most recent successful collection; `Not updated yet` when
    never collected). No actions, filters, not-verifiable counts or host
    text. Observer unavailable: the tile stays
    with `Unavailable`, no lines.

    **Tile structure** (WO-UI-E, one shared rule for both tiles). A tile is a
    title band (`span.os-card-title.os-card-band.guards-tile-title`), the
    Unavailable strip, then `span.os-card-divided.guards-tile-lines` with one
    block per environment: the configured `roots` in order, then any other
    line's environment, the same list for both tiles. A block is
    `span.guards-tile-line[data-env]` (`span.guards-tile-env`, the name as a
    sub-heading: semibold, `--os-color-text`; `span.os-strip.guards-tile-details`
    below it, `--os-text-sm`, `--os-color-text-secondary`: the figures or the
    state word, `Updated`), or, where the tile has no line of that
    environment (the Database Guard without `/databases`), an empty
    `span.guards-tile-gap[aria-hidden=true]`. The tile spans
    `1 + max(environments, 1)` rows (`data-rows`, `--guards-tile-rows`) of the
    shared `.guards-tiles` grid as a `subgrid` (`css/guards.css`), so an
    environment's block starts at the same height in both tiles of a grid row
    and grows with the other tile's block; stacked tiles (narrow) align
    nothing. Looks (`css/components.css`, tokens only): `.os-card-band` is the
    rail's selected item (`shell.css` `.os-rail .os-btn.active`:
    `--os-material-rail`, `--os-material-rail-shadow`, the `.os-btn` radius
    `--os-r-md`); `.os-card-divided > * + *` draws Home's divider line
    (`home.css` `.os-home-tagline::before`: `--os-home-caption-line`, 1 px)
    above every block but the first. The tile stays one `button` (focus ring,
    `Open <Guard>`), nothing inside it is a control; no motion is added.
  - **Dependency Guard page** (compact, `os-compact`; fixed, WO-7-I). The
    view takes the height the shell gives its view wrapper (F185-47, as
    Chat); the back path, the title line and the upper box never scroll; in
    the lower box the header stays and only the rows scroll. At <=900 px the
    page scrolls as a whole again. A back path `Epoptis Observer`
    (aria-label "Back to Epoptis Observer"), then:
    - **Title line** (one line): `Dependency Guard`, the Observer badge, the
      last outcome badge with its text, and at the right `Scan all`. While
      PAUSED, `Scan all` is replaced by `Recover` with the line "The Observer
      is paused. Recover clears the pause and collects every environment
      once.", and the lines' scans are disabled.
    - **Upper box** (`section.os-section.os-compact`), only the environment
      lines, one narrow line each (Production, Development Lane 1,
      Development Lane 2; `environmentLines`), one wrapping row of equal
      small badges (WO-7-K), in this order: `No deviations` (healthy) or
      `N deviations` (degraded) or `No data yet` (never collected);
      `N updates available` (info; rows of that environment whose
      `comparison_upstream` is `behind`, a PC tool counted for every
      environment it applies to; only when N > 0); `N not verifiable`
      (unknown), `Not current` (stale), `Scanning` (info), each only when it
      applies; `Updated <time>` (the most recent `last_success_at` of THAT
      environment; `Not updated yet` when never collected) and `Next scan
      <earliest served next_due>` (`No scan scheduled` when none), both the
      same badge, neutral (`info`); then, at the right and wrapping
      together, the schedule select `Off | Daily | Weekly | Monthly`
      (`Mixed`, disabled, when the entries differ; `Not read yet` before
      `/schedule`) and `Scan`. `N deviations`, `N updates available` and
      `N not verifiable` are buttons (`button.os-badge.os-badge-button`,
      keyboard, focus ring, aria-label naming the environment and the
      figure, e.g. "Show the 2 updates available in Development Lane 1"):
      a click sets the list filters to that environment and subject
      (deviations and not verifiable: Status `Issues`, Latest `All`; updates:
      Latest `Newer available`, Status `All`) and clears area and search;
      the layout stays. `No deviations` is no button. An update is never a
      deviation and never an issue. No filter, no counts line, no heading.
    - **Lower box**: the list in `div.os-scroll-body` (role `region`,
      "Dependency rows", tabindex 0: keyboard reachable, a stable visible
      scrollbar) holding `table.os-table.os-compact.os-table-sticky`. Its
      fixed header has two rows: the column names Environment | Area |
      Dependency | Installed | Declared | Latest | Status, and below them one
      filter per column, aligned: Environment select (`All | Production |
      Development | Development Lane 1 | Development Lane 2`, only what the
      roots hold; Development = both lanes; while no roots are known the
      choice stays), Area select (`All` + the areas present), Dependency
      search (name and detail), none for Installed and Declared, Latest
      select (`All | Newer available`: `comparison_upstream` `behind`), Status
      select (`Issues | All`, default Issues: deviation, not verifiable,
      outdated). The filters combine. `Newer available` is a filter only:
      never an issue, never counted, never a deviation. Entering the page
      shows Environment `All` with Status `Issues`. Each world check is a row (`Check` under its
      name). Host rows appear once per selection, their environments named
      in the first column, Declared the distinct per-root declarations,
      Status the combination of the covered roots (Deviation, else Not
      verifiable, else As declared, else the rest). A missing latest on a
      package, crate or tool row is `?`; otherwise `–`. An empty result is
      one line "No rows match the filters.", with "Choose All under Status to
      see every dependency." while Status is Issues.
- **Rowless subjects** (WO-7-H): an applicable subject without rows and
  without checks (e.g. `cargo-world-seed`: CONFORMS, the crate stock locked,
  not built) is one row from its own facts: Dependency `Crate stock (seed)`
  for `cargo-world-seed`, `Observer` for `cargo-world-observer`, else the
  area name (`SUBJECT_NAMES`); Installed, Declared and Latest from the
  subject's own facts, a text longer than 32 characters cut with `…` (the
  whole text in the cell's `title`); Status from its `conformity` (CONFORMS
  As declared, DRIFT Deviation, UNKNOWN Not verifiable, NOT_DECLARED Not declared).
  `No data yet` only when the subject was never collected. A NOT_APPLICABLE
  subject is one `Not applicable` row with the same name.
- **Areas** (`AREA_NAMES`, five): `uv-world-root` Os (Python),
  `uv-world-assessment` Assessment Center (Python), `uv-world-device-agents`
  Spark agent (Python), `cargo-world-observer` and `cargo-world-seed` Rust,
  `caddy`, `tunnel-client` and host rows Tools; an unmapped id as it is. No
  label of the page says "world" (the Reporter's own detail texts are shown
  as served).
- **Counting** (one rule for lines, filter and badges; `countRows`,
  `isIssue`): deviation = a DRIFT row or a violated check; not verifiable =
  an UNKNOWN row or check; outdated = `historical` or not FRESH. Never
  counted and never an issue: NOT_APPLICABLE subjects (keyed on
  `applicability`, whatever their conformity), NOT_DECLARED, OBSERVED,
  Deployed, No data yet, a missing latest.
- **The Database Guard is not part of the Dependency view** (WO-UI-A,
  `guards-model.js` `DATABASE_GUARD = 'database'`). Its subject
  `database@<own>` (`database_rows`), its `/schedule` entry `(database, <own>)`
  and its `/batch` entries are skipped by every Dependency reader: `listRows`
  (no row, no count), `environmentLines` (`own` subjects: state, `Updated`,
  never collected; schedule entries: cadence and `Next scan`) and
  `busyEnvironments` (`Scanning`). The page and its entry tile therefore depend
  on Dependency subjects, schedule entries and batch entries only: a database
  subject in any state, a database batch and a database schedule entry of any
  cadence change nothing, and worlds on one cadence beside a database entry on
  another read that one cadence, not `Mixed` (a mix among the worlds still
  reads `Mixed`). Pinned by `js/panels/guards-view.test.js` ("database guard:
  …" and "Dependency Guard page and tile: the database subject …"). The
  Database Guard has no view of its own yet.
- **Spark agent in production** (PL ruling, bound to the one subject
  `uv-world-device-agents` @ `production`, `SPARK_AGENT`): its PACKAGE rows
  with `installed` null show Installed `deployed`, Declared `declared.value`
  (the pyproject specifier the Observer serves), status `Deployed` (info);
  its `environment` and `interpreter_conformity` checks with verdict
  `unknown` are `Deployed` too. None of them counts. The same shape in any
  other subject keeps its own state.
- **Actions** (`js/views/guards/guards-actions.js`):
  - `Scan all` posts `request-scan {scope: 'all', mode: 'normal'}`; a line's
    `Scan` `{scope: <env>, mode: 'normal'}`; `Recover` (while PAUSED)
    `{scope: 'all', mode: 'recovery'}`; a line's schedule select
    `configure-schedule {scope: <env>, cadence}` on a change (Off = `No`).
  - One request at a time, never retried: while it is in flight every
    action control is disabled with `aria-busy="true"`; all are unavailable
    unless the Observer is READY or PAUSED and an AccessClient is present.
  - **Outcome** (`actionOutcome`, one mapping; the body decides, not the
    HTTP code), shown as a badge in the title line and an `.os-toast` that
    names the targets the Observer returned:

    | Answer | Word | Text | Badge |
    |---|---|---|---|
    | `success` QUEUED / RECOVERED / SCHEDULED | Queued / Recovered / Scheduled | the word and the targets (`next due` after SCHEDULED) | `healthy` |
    | refused `observer_busy` | Busy | nothing was queued | `pending` |
    | refused `observer_refused` | Refused | the Observer's reason and detail | `degraded` |
    | refused `observer_unavailable` / `observer_wrong_instance` | Unavailable | the detail | `offline` |
    | denied `cluster_not_granted` | Refused by system policy | "Refused by system policy: the Observer controls are system-managed, not granted in Governance." (WO-UI-E: "Governance shows the reason." removed) (`SYSTEM_POLICY_WORD`, `SYSTEM_POLICY_TEXT`) | `offline` |
    | other denials, the operator check's two-key 403 | Denied | the reason | `offline` |
    | anything else, `unsupported_action` (409) included | Not executed | the failure class (else `HTTP <status>`) | `offline` |

    `observer_control` is system-managed (MK `system_permissions`: holder
    `internal_0`, kinds `request_scan` and `configure_schedule`, mode `auto`,
    channel `http`); the gate decides it from that declaration alone, so no
    text advises a Governance grant (WO-UI-A). `unsupported_action` cannot
    arise for it (the declared mode is always `auto`) and has no text of its
    own. The system policy state and, when it is unavailable, its reason are
    served on GET `/ops/clients`; Governance shows nothing of them (WO-UI-E;
    §6 "System clusters"); while the policy is unavailable the Actions bell
    lists one system warning (WO-UI-F; §6 "Actions bell"); this view adds no
    explanation panel.

    After QUEUED or RECOVERED the read loop moves to its fast interval at
    once (`guards-poller.js` `hurry`); after SCHEDULED `/schedule` is read on
    a tick that comes at once (`refreshSchedule`).
- **Governance.** `observer_control` has no grant select: the gate's grant
  vocabulary omits every system-managed cluster, so the editor draws no group
  for it. The former auto-only rule (`AUTO_ONLY_CLUSTERS`) is removed
  (WO-UI-A); `grantModeOptions` (`js/views/governance/governance-view.js`)
  offers `Not granted` and every vocabulary mode for every cluster. The
  cluster appears nowhere in Governance (WO-UI-E; §6 "System clusters").
- **Status badges** (PL rulings, `guards-model.js` `STATUS`; word + shape +
  colour, never green for unknown or outdated):

  | Status | Word | `.os-badge` `data-status` |
  |---|---|---|
  | DRIFT / check `violates` | Deviation (`N deviations` on a line) | `degraded` |
  | CONFORMS / `conforms` | As declared (a line: `No deviations`) | `healthy` |
  | UNKNOWN / `unknown` | Not verifiable | `unknown` |
  | data not current (historical or not FRESH; the facts shown are the last collected ones) | Not current | `stale` |
  | NOT_DECLARED, NOT_APPLICABLE, OBSERVED, Deployed, Scanning, No data yet | as written | `info` |
  | Observer: Ready / Paused / Unavailable / Not loaded, Checking | Observer … | `healthy` / `degraded` / `offline` / `unknown` |

- **Time format** (WO-7-K): one helper, `guards-model.js` `shortTime`:
  date and hour:minute in the browser's locale, no seconds
  (`toLocaleString(undefined, {year, month, day: 'numeric', hour: 'numeric',
  minute: '2-digit'})`), for every time of the view (lines, tile, outcomes).
- **Hidden stays hidden** (WO-7-J): every element the view toggles with `hidden` carries one class of `guards-view.js` `HIDE_HOOKS`; a layout rule that sets `display` on such an element is written `:not([hidden])` so `.guards-view [hidden] { display: none; }` always wins, and a static node:test (`guards-view.test.js`, "cascade guard") parses `components.css` and `guards.css` and fails on any `display` rule that could outrank it.
- **Look and density.** `css/guards.css` is layout only; no general rule of
  its own. The fixed layout uses two general rules in `css/components.css`
  (WO-7-I): `.os-scroll-body` (`min-height: 0`, `overflow: auto`,
  `scrollbar-gutter: stable`, the focus ring on `:focus-visible`) and
  `.os-table.os-table-sticky > thead` (sticky at the top on
  `--os-color-surface`, every header row with it); `.os-table.os-compact th`
  takes the compact cell padding. `.os-badge.os-badge-button` (WO-7-K) is
  a badge that is a control: the badge's look, `border: 0`, a pointer, an
  `inset 0 0 0 1px currentColor` contour on hover and the shared focus ring.
  Density comes from two general rules in
  `css/components.css` (WO-7-H), derived from existing tokens only: `.os-compact` lowers buttons,
  selects and inputs inside it by one spacing step
  (`calc(var(--os-control-height) - var(--os-space-2))`, 28 px), a
  `.os-section.os-compact` uses `--os-space-2`/`--os-space-3` padding and
  `--os-space-2` row gap, and `.os-table.os-compact` cells use
  `--os-space-1` vertical padding. `.os-card.os-card-button` is the card as
  one control (the card's look; a button's hover and focus ring). The
  actions are `.os-btn-secondary`, the selects `.os-select`, the list
  `.os-table`, outcomes `.os-badge` and `.os-toast`; read errors are
  `.os-callout[data-status=offline]`, waiting is `.os-pending`, empty is
  `.os-empty`. At ≤900 px the page scrolls as a whole, an environment line's
  name takes its own row, the title line's actions wrap to the left and the list
  scrolls sideways.


- **Database Guard across environments** (BL-194 B1-7, WO-B1-7-A;
  `js/views/guards/database-environments.js`, pure and clock-free).
  - **Source.** The own Observer's `GET /databases` (Observer FACT_SHEET "Relay of
    database observations"): `{instance, published_at, environments[]}` with, per
    environment, `source` (`own` | `peer`), `instance`, `state`, `reason`,
    `conformity` (OBSERVED only), `schema_version`, `generation`, `committed_at`,
    `received_at`, `checked_at` and `subject` (OBSERVED, NOT_CURRENT and PAUSED
    only). It is read by the one read loop (`guards-poller.js`), one more GET per
    accepted tick after `/schedule`, from the own Observer only. An Observer that
    answers 404 serves no `/databases`: it is not asked again until another
    Observer process answers. The page then shows the own environment from
    `/current` (as WO-UI-C), with the `info` callout "Other environments are not
    reported by this Observer (it serves no /databases); only the own environment
    is shown." Before the first read it shows the own environment from `/current`
    without that callout. One source: with `/databases` served, the own
    environment and the others all come from it.
  - **Lines.** One line per configured environment (`/health.roots`), in the
    Dependency page's order. Each line has:
    - the environment's name;
    - its state: an OBSERVED environment shows the figures of its counted rows
      (`No deviations` | `N deviations` | `No data yet`, `N not verifiable`,
      `Not current`); any other state shows its word as one badge and no figure;
    - `Updated <subject.last_success_at>` (`Not updated yet` without one).

    The own line alone has `Next scan`, the schedule select and `Scan` (bodies
    unchanged); `Recover` stays in the title line for the own store's pause.
    Another line has no control (PL: other environments are observation only,
    and the Observer would refuse them as `FOREIGN_SCOPE`). In
    `span.guards-line-source` it reads "Observed by the <instance> Observer",
    then the state's sentence; a line without a source instance names none.
  - **States** (`ENVIRONMENT_STATES`, pinned against `relay.rs`
    `EnvironmentState`), each with its word, badge and sentence; "<who>" is "this
    Observer" for the own environment, else "the <instance> Observer":

    | State | Badge (`data-status`) | Sentence |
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
    | another value | "<value> (unrecognised)" (`unknown`) | "State <value> is not known to this page." |

  - **Counting.** Availability is not conformity. Only the rows of OBSERVED
    environments are counted (`row.counted`): line figures per environment,
    and Status `Issues` (counted issues in the Environment filter's
    environments). Rows of a NOT_CURRENT or PAUSED environment read
    `Not current` (`As declared` becomes `Not current`; any other verdict adds
    `Not current`) and show under `All` only. No other state has rows.
  - **Environment filter.** The Dependency page's: `showScopes` / `scopeEnvironments`
    / `SHOW_LABELS` (`All | Production | Development | Development Lane 1 |
    Development Lane 2`, only what the roots hold; Development = both lanes). A
    figure sets that environment and Issues.
  - **Detail.** The heading names database, area and environment (a record no
    longer served: "<role> · <environment>" with "This database is no longer
    reported by the Observer. Its evidence is not shown."). The first section is
    **Source**: Environment, Observed by ("this Observer (<instance>)" | "the
    <instance> Observer"), Environment state, Committed, and for another
    environment Received and Checked. A note gives the state's sentence when the
    environment is not OBSERVED. The selection (`<environment>|<role>`) survives
    refreshes and filters (the detail reads every row, not only the shown ones).
  - **Tile.** One line per environment, as the Dependency tile (figures or the
    state word, and Updated).
  - **Fixtures** (`js/panels/fixtures/databases/`), all served `/databases` answers:
    - `lane1-live.json`: Lane 1, live, WO-B1-6-A;
    - `three-observed.json`, `not-current.json`, `older-and-paused.json`,
      `not-observed-yet.json`: captured from the Observer's own multi-instance
      tests (`tests/cli.rs`) while they ran.

    OBSERVATION_FAILED, NOT_VERIFIABLE, PAUSED with a subject and an unknown
    state are derived from them in the tests.

- **Database Guard page** (BL-194 B1-5, WO-UI-C). `js/views/guards/database-model.js`
  is pure and clock-free (the backup age takes the view's time); `database-view.js`
  is built and refreshed with this view's own helpers, action path and read
  state, so it has no request or poll of its own.
  - **Source.** The subject `database@<own>` of `/current` and its
    `database_rows[]`; the own environment's `database` entry of `/schedule` and
    `database_schedule`; `/batch` database entries. The own environment is the
    subject's `physical_id`, else the `database` schedule entry's environment;
    neither served means no own environment.
  - **Title line.** `Database Guard`, the Observer badge, the last outcome;
    `Recover` with the pause line while PAUSED (the Dependency page's body
    `{scope: 'all', mode: 'recovery'}`). The Observer notice is the Dependency
    page's.
  - **Upper box.** One line per environment (above); the own environment's
    line: `No deviations` | `N deviations` | `No data yet`, `N not
    verifiable`, `Not current`, `Scanning` (a queued, waiting or running
    database collection), `Updated <time>`, `Next scan`. Then the schedule
    select (the database entry's cadence; `Not read yet` before `/schedule`)
    and `Scan`. `Scan` posts `{scope: <own> | 'all', mode: 'normal', guard:
    'database'}`, the schedule `{scope: <own>, cadence, guard: 'database'}`
    (`guards-actions.js` `scanBody` / `scheduleBody` with the optional guard;
    without it the bodies are unchanged).
    Below the line: "As declared means the binding checks passed at the last
    observation; it is not continuous coverage." Then the schedule callout:
    UNLOADABLE (`degraded`): "The database schedule file cannot be loaded, so
    database schedules are off. The operator repairs it with the Observer verb
    repair-database-schedule."; findings in any state, under "Schedule entries
    that are never due:" (`info` when the file is loadable). ABSENT (no file
    yet, the schedule is `No`) has no callout: the verb leaves an absent file as
    it is.
  - **Messages** (`os-empty`). No own environment: "This Observer has no own
    environment, so it observes no database. Nothing is shown and nothing can be
    scanned." (no line, no row). Never collected: "No database of this
    environment has been observed yet." (the line and `Scan` stay). An
    observation without rows: "The last observation names no database."
  - **Results.** `table.os-table.os-compact.os-table-sticky`, columns
    Environment | Area | Database | Observed | Declared | Backup | Status, two
    filters: Environment (the Dependency page's, above) and Status `Issues | All`,
    default Issues. An empty result: "No databases match the filters." (plus
    "Choose All under Status to see every database." under Issues). Mapping from
    `database_rows[]`:

    | Column | From |
    |---|---|
    | Area | `role`: registry, governance, access → `Os`; assessment → `Assessment Center`; else the role |
    | Database | `role`, as a button (the detail affordance; `aria-pressed` = selected; `aria-controls` the detail) |
    | Observed | `schema.observed_version`; presence `EXPECTED_MISSING` → `File missing`, `UNKNOWN` → `Not inspectable`; no version with `version` `UNVERSIONED` → `Unversioned` |
    | Declared | `schema.declared_version` |
    | Backup | the `DATABASE_SNAPSHOT` entry of `backup.locations`: `count · newest_time · age` (the age from the view's time); `None` when `ABSENT` or `EMPTY` or no snapshot location; `UNREADABLE` / `FOREIGN` → `Unreadable` / `Foreign`; `Optional evidence` while `backup.policy` is `NOT_DECLARED`; `–` without backup evidence |
    | Status | `conformity` with `freshness` and `historical` (below); a `Reference: optional evidence` tag for informational reference differences; the error or a bounded extraction as a meta line |

  - **Served values** (WO-UI-D). Every inner value is read in the spelling the
    Observer serves (`Gepetto/Epoptis/observer/src/state/model.rs`, serde
    `SCREAMING_SNAKE_CASE`). `database-model.js` `SERVED` is the one place that names
    them, each set with its Rust enum and the page's word:

    | Set | Enum | Served values → word |
    |---|---|---|
    | presence | `StorePresence` | `EXPECTED_PRESENT` Present, `EXPECTED_MISSING` Missing, `UNKNOWN` Not inspectable |
    | freshness | `Freshness` | `FRESH`, `STALE`, `UNKNOWN` |
    | conformity | `Conformity` | `CONFORMS`, `DRIFT`, `UNKNOWN`, `NOT_DECLARED` |
    | schemaConformity | `SchemaConformity` | `CONFORMING` Conforming, `NONCONFORMING` Nonconforming, `UNKNOWN` Not established |
    | version | `VersionRelation` | `EQUAL` Equal to the declaration, `BEHIND` Behind the declaration, `AHEAD` Ahead of the declaration, `UNVERSIONED` Unversioned |
    | stamp | `StampState` | `OK` Ok, `UNSTAMPED` Unstamped, `DIVERGENT` Divergent |
    | referenceStatus | `ReferenceStatus` | `CONFORMS` Conforms (binding subset equal), `DRIFT` Drift (binding subset differs), `NOT_DECLARED` Not declared (no owner requires equality), `UNKNOWN` Not established |
    | backupPolicy | `BackupPolicy` | `NOT_DECLARED` Not declared |
    | backupKind | `BackupKind` | `DATABASE_SNAPSHOT` Database snapshots, `PARTIAL_EXPORT` Partial exports |
    | locationState | `BackupLocationState` | `PRESENT`, `EMPTY`, `ABSENT`, `UNREADABLE`, `FOREIGN` (Present … Foreign) |

    A value outside these sets is shown as served with "(unrecognised)" (e.g.
    `ARCHIVED (unrecognised)`). It is never read as none, absent or conforming:
    an unknown verdict is Not verifiable, an unknown freshness Not current, and an
    unknown policy or reference status is no optional evidence. A node test reads
    `model.rs` as text and pins each set to its enum's variants, and every enum a
    database row carries to `SERVED`. `retained_generations` and `foreign` are
    counts (`u32`).
  - **Status** (the existing words and badges). DRIFT is `Deviation`; UNKNOWN
    is `Not verifiable`. Historical or not FRESH: CONFORMS becomes `Not current`
    only (never `As declared`); DRIFT and UNKNOWN keep their word and add `Not
    current`. Backup evidence never decides the status, and neither do reference
    differences outside the binding subset (`reference.status` `CONFORMS` or
    `NOT_DECLARED`): optional evidence, no issue.
  - **Detail.** `section.guards-db-detail` (`#guards-db-detail`) sits beside the
    results while both stay readable; at a container width of at most 60rem the
    results give way to the detail alone (`css/guards.css`). The heading names
    the database (`<role> · <area> · <environment>`) and takes the focus on
    open. `Back to results` closes the detail, keeps the selection, the filter
    and the scroll, and returns focus to the row's button. Opening or closing
    sends nothing. Sections (h4):
    - Provenance: path, file, observed; the six binding parts Environment |
      Content digest | State root | Active store root | Release | Generation
      (as served: paths lowercased by the Observer, `-` shown as `None`; any other
      binding text is shown whole); volume, file id, size (a u64 beyond the
      browser's exact integer range 2^53 is marked "(beyond the browser's exact
      integer range)": `JSON.parse` has rounded it), modified (`modified_ns` as the
      view's time).
    - Schema: conformity, why not established, declared, observed and compared
      versions, the version relation, the identity stamp, the differences with
      "N more not listed (bounded)".
    - Reference: status, why not established, binding differences, missing,
      extra and changed keys, "Optional evidence. Informational: no owner
      declaration requires these to be equal.", bounded keys.
    - Backup and recovery: policy, adjuncts not covered, retained generations,
      foreign; per location its state, count, newest and age; "No owner declares
      a backup duty (policy not declared): optional evidence. A missing backup is
      no deviation; count and age prove neither integrity nor a restore."
    - Health: reachable; readable, or `Not attempted`.

    Notes: historical (`stale`), not read with the error (`offline`), and "The
    extraction stopped at a bound: schema and reference are not established."
    (`degraded`). The selection is the key `<env>|<role>`. It survives a refresh
    and shows that database's current evidence. A database no longer reported
    shows only its name and "This database is no longer reported by the
    Observer. Its evidence is not shown."
  - **Pinned by** `js/panels/guards-view.test.js`: "database guard model: …",
    "database guard actions: …", "Database Guard page: …", and the extended
    cascade guard.

## 17. Home Organism Map (BL-202 AP-1a / AP-1b-1 / AP-1b-2 / AP-1b-3 / AP-1b-4)

`views/home/home-view.js` owns identity, map, details, footer and navigation
lifecycle. Home has no status parameter, snapshot read, subscription, formatter,
status markup or CSS. `entry.js` registers Home with navigate/config only; the
app-owned statusSummary, shell System/Access details, Actions/approval card and
Governance status port remain unchanged. `config.js` uiBuild and existing
index.html asset-query versions advance together.

`views/home/domain-map.js` owns `DOMAINS` and `RELATIONSHIPS`: seven unique
canonical identities, exact registered destinations (MK: governance; EC: chat,
runtime-launch; Epoptis: guards), all sixteen directed semantic relationships,
seven primary paths and explicit M² boundaries. Other domains are informational,
not described as absent, immature or unhealthy. Obsolete Home tile compatibility
code and tile-only test assumptions are retired; Guard entry/re-entry behavior
remains covered by its existing view oracle and actual Home navigation coverage.

`createDomainMap` builds native DOM/SVG in one 1200 × 620 coordinate plane:
six equal Tier-1 ovals, EC in the Tier-2 compartment, scoped SVG IDs and
semantic labels. Name/icon selection toggles relationships and a temporary
nonmodal right-side information panel: identity/original meaning, responsibility,
incoming relations and outgoing relations. Exact canonical payloads and boundaries,
including both CORDIS meanings, remain in DOMAINS/RELATIONSHIPS. The panel has a
fixed close control and independently scrolling body, with no destination buttons
or below-map detail row. Title focus prevents workspace scrolling; Close/Escape
restore the invoking name/icon. Each of the seven name buttons includes a
restrained circle-information SVG, decorative within the existing accessible
selection action (no additional keyboard stop). The map stays mounted.

Function strips are independent: zero destinations is informational; one navigates
directly; multiple opens one anchored chooser (EC: Chat and Runtime Launcher).
The chooser contains function buttons only, using the same blue-outline strip
language on the existing os-popover material. Grey remains informational.
Opening/closing/navigating functions leaves relationship selection unchanged
while Home stays active. Native buttons, ArrowUp/Down, Home/End, Tab, Escape,
outside pointer/focus dismissal and visible focus support keyboard use.

Both temporary surfaces are siblings of the scrolling viewport, so its clipping
cannot hide them. Layout-only rectangle reads intersect the Home stage with the
browser viewport and clipping ancestors. The chooser clamps/flips within those
bounds; the panel's height is bounded to the visible workspace, with body scrolling.
Viewport/ancestor scrolling or resize dismisses a stale chooser; scrolling inside
the chooser remains available. Deactivation clears both transient states without
taking focus; disposal removes element, document and resize listeners. Navigation
uses the existing injected port once per invocation, never executes/replays work.
No new status/network reads, poll, storage, dependency or ResizeObserver is used.

`css/home.css` and the scoped SVG paint servers in `createDomainMap` adapt
Variant 14's radial cell materials, bright/quiet three-stop rims, MK coral rim
and halo, radial Nervous System membrane/gradient rim/soft top light, Executive
Body linear material/22-unit technical grid and circuit lines. Shared material
and blur definitions are reused across cells. Flows retain their semantic data
and curved captions, with blue/coral/permission/secondary colors, matching
arrowheads and Gaussian-blurred halos. Home-specific palette/strip tokens are
added in `css/tokens.css`; existing shared token values are unchanged. Function
strips use the reference's gradient, thin rim and distinct informational tint
rather than generic shared button material. Native buttons/focus stay intact.

`paintSelection` sets separate `data-visible` and `data-muted` states on flow
groups. Only `[data-visible="false"]` hides a group; only `[data-muted="true"]`
dims it. Related secondary paths become visible at full emphasis; unrelated
secondary paths stay hidden and clearing/deactivating hides them again. This
removes the competing selected-secondary opacity rule from F202-02.

The Home-only outer grid has three rows: identity, content, reserved footer.
Its content grid allocates the map/hint stage without a below-map detail row.
Variant A uses the actual Home content width, including rail effects, to allocate
an unobstructed complete map beside a flexible information panel. The combined
minimum is derived from the retained 64rem map floor, 16rem prose/control panel
minimum and 1rem gap (81rem). The panel grows toward 22% of available Home width,
capped at 22rem and by the width remaining after map minimum and gap; the map
gets the rest and retains proportional width/height fitting. No text minimum or
coordinate geometry is reduced to fit the panel.

Below that combined minimum, opening information presents details alone:
the viewport is display:none, with the map DOM/selection still mounted, while
the information panel occupies the local stage. It never overlays a visible map.
The explicit Return to map action and Escape close details, restore the complete
map allocation and return invoking focus. The same CSS query responds to resize
and rail width changes without JavaScript presentation state or new observers.
The panel is in grid flow with independent body scrolling and a sticky header
surface; existing visible-bounds reads only cap its height, not overlay position.
Existing negative Home margins reclaim the workspace's
24px padding to a 1px inset; shared shell spacing/rail layout is unchanged.
The remaining map cell is the CSS size container, so header, rail, shell
margins/padding, hero and footer are already accounted for once; the panel
never adds vertical workspace height.

`css/home.css` derives map width as max(readable minimum,
min(actual container width, (actual container height - hint block) ×1200/620)).
The former independent 1800px cap and composition margins are removed. The
64rem readable width floor determines the minimum map-cell height via the
1200:620 ratio plus the hint's explicit line height/top margin. No independent
35rem height floor or duplicate hint reservation remains. Below that readable
minimum, map/workspace scrolling preserves content. No ResizeObserver is used.

Materials, path/cell coordinates, type sizes and the original 144 ×108 PNG
are preserved, including the short-window downscale and separate SVG wave/
creator footer. The right-aligned credit is vertically centered in the lower
40% band beneath the right-hand wave envelope, using the same proportional
alignment at the existing 56px normal / 32px compact footer reservations,
instead of separate fixed top padding. These are source-level layout decisions,
not measured browser
geometry. PL/PM2 running-browser comparison/qualification remains mandatory.
`js/panels/ui-behavior.test.js` adapts the former tile oracle to the real map:
independent domain selection/direct and chooser navigation, grouped semantic
authority boundaries, single-action information affordances, explicit map return,
menu keyboard/dismissal/focus return and clipped-bounds
arithmetic with synthetic rectangles (not a browser measurement),
inactive/disposed interactions, no Home status consumer, preserved shared status
and D5a. The existing
Home oracle also checks secondary-flow visibility state, and its CSS protection
detects competing group display/opacity rules. Existing
navigation/task-continuity protections remain in that suite.
## Smoke Test

```powershell
cd <lane root>
Gepetto\bin\gepetto.cmd start
```

| # | Test | Expected |
|---|------|----------|
| 1 | Open Workbench | five navigation entries, no boot-error line, zero console errors |
| 2 | Chat | send through M2, the response renders with telemetry |
| 3 | Tab switch | view state kept; a pending send keeps running |
| 4 | RuntimeLaunch | selected client workspace renders; client/profile selection works |
| 5 | Start/Stop | lamp transitions; Start refused for an undeployed profile |
| 6 | Governance | pending requests, sessions, client settings |
| 7 | Pending badge | count / `N+` / `?`; click opens Governance |

### Organic Continuity completion (BL-202 AP-7A3/A4)

Runtime Launcher renders one native client selector and one selected detail
surface. Eligibility remains bound, visible internal slots. Options and detail
headings show the display name and unique slot ID; selection is stable by slot
identity across refresh/reordering. Explicit metadata refresh supports removal,
empty, unavailable and recovered states without runtime commands.

`runtime-view.js` keeps profile, override, deployment and readiness processing
across all eligible slots, independently of the selected DOM refs.
`_stabilizeSlotSelection` owns local presentation selection; `_refreshClients`
refreshes metadata without another poller. Selection paints cached state and
never starts/stops/redeploys or writes runtime preferences.
`feedbackState`, `showFeedback` and `_paintCachedFeedback` retain origin-keyed
outcomes across selection and re-entry. A global status identifies the originating
slot and runtime, including late outcomes when its detail is absent. Nonsticky
feedback retains the existing eight-second lifetime; disposal clears timers and
subscriptions. Existing global transport latches, Heavy/resource admission,
store polling, typed outcomes and command targets remain authoritative.

Chat retains its renderer/session owner and reading column, using quieter shared
Focus surfaces, a rounded-card composer, a bounded 72px draft (44px in short
windows), and a wrapping budget/Send row. Guards retains its renderer/actions,
with container-responsive hierarchy and an opaque sticky table header; the
760px readable table can scroll. Governance refinements are CSS-only, retaining
AP-7A2 master-detail behavior. The shell header permits native horizontal
scrolling when necessary; icons, PNGs, navigation and status owners are unchanged.

Shared refinements reuse canonical tokens and add only Focus-field and reading
radius tokens. Pressed shared buttons retain their normal 1px displacement;
under prefers-reduced-motion: reduce, components.css suppresses that transform
while retaining nonmoving pressed, focus, disabled and busy feedback. Home source, geometry and material definitions are unchanged.
Source/Node checks do not establish measured browser geometry, contrast or visual
acceptance; outstanding final browser qualification remains required.
