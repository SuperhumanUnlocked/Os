# Gepetto Workbench UI — Fact Sheet

**Component:** Gepetto.EC.UI  
**Fact Sheet Version:** v3.2.1
**Describes Code Version:** BL-139 AP-6 WO-2
**Last Updated:** 2026-08-31
**Maintainer:** Mirko Kubin
**Status:** Active

---

## Architecture

### Panels

| Panel | ID | Views/Mixins | API Client |
|-------|----|--------------|------------|
| ChatPanel | `chat` | ChatView (+ Renderer mixin, Worker mixin) | M2Client, HeavyClient |
| GovernancePanel | `governance` | self-contained | AccessClient |
| RuntimeLaunchPanel | `runtime-launch` | Renderer mixin, Overrides mixin | RouterClient, HeavyClient, AccessClient, RuntimeClient |

### ChatView — Unified

```
ChatPanel (lifecycle owner, storage)
  └── ChatView (single view for all runtimes)
        ├── ChatViewRenderer (mixin — DOM rendering, status bar, bubbles)
        └── ChatViewWorker (mixin — WorkerResult display, tool call logs)
```

- **All execution via M2Client.execute()** (AD-3.2) — UI does no routing
- M2 routes: tools:true → S5, tools:false → S2
- History-Sanitization: only `{role, content}` stored — no telemetry
- UI-Truncation: 50 msgs / 100k chars (ChatView), 200 msg cap (ChatPanel storage)
- Unified storage key: `gepetto.chat.unified`

### RuntimeLaunch — Mixin Architecture

```
RuntimeLaunchPanel (orchestrator, owns state)
  ├── RuntimeLaunchRenderer (mixin — HTML generators)
  └── RuntimeLaunchOverrides (mixin — override state + resolve preview)
```

- Profile selection is the launch identity.
- `kv_cache_budget` is the only editable Heavy parameter and is rendered as
  a discrete selector. The first numeric option is the selected profile's
  read-only Registry `kv_cache_budget_ui_max`; subsequent options descend by
  0.1 without exceeding that ceiling.
- The browser-local selection is an optional `gepetto.rtl.*` preference and
  PROCESS_START override. “Device Spec default” carries no override. Registry
  owns only the operator ceiling, never the selected/writable preference.
- Device Agent `/resolve` supplies the profile minimum and remains the final
  validator. The UI carries no launch defaults or static execution template.
- Legacy stored override bundles are rewritten to `kv_cache_budget` only (or
  deleted). `lastSuccess` retains profile history only.
- Start stays disabled when the Device Agent preview is unavailable or invalid;
  there is no safe-default/Agent-down start path.
- `UNKNOWN_RUNNING_PROFILE` requires Heavy evidence of an active runtime plus
  failed typed-profile attribution. `ERROR` with no active identifiers stays
  non-running; STARTING remains bound to its requested profile.
- Effective-launch data may traverse the internal resolve response, but no
  RuntimeLaunch tab, accordion, rendering or operator state exposes it.

#### Deploy axis (BL-152 AP-4)

Two axes per card, separately sourced and neither derivable from the other.
The **control axis** (`renderControlAxis`) is scope-global — what this Router
knows it controls. The **deploy axis** (`renderDeployAxis`, under the profile
dropdown because it describes THAT profile) is per profile: is the device
holding the Spec the Registry describes.

| Element | Content |
|---|---|
| `.deploy-state` | `NOT_GENERATABLE` · `UNVERIFIED` · `NOT_DEPLOYED` · `STALE` · `DEPLOYED` |
| `.deploy-reason` | the `DeployReason` code, verbatim; its sentence is the `title` |
| `.deploy-field` | the Registry column a `NOT_GENERATABLE` refusal names |
| `.deploy-action` | THE next operator action |

**The action is keyed on the REASON CODE, never on the state.** The state says
how much is known; the reason says what to do, and two reasons under one state
can need opposite actions — `UNVERIFIED / AGENT_UNREACHABLE` is a device that
may be back in a minute, `UNVERIFIED / AGENT_TOO_OLD` is an agent that will
never answer until somebody deploys a new one. `DEPLOY_REASON_ACTIONS` in
`runtime-launch-renderer.js` is a **closed** map of exactly the ten
`DeployReason` members in `router/core/deploy_state.py`; a contract test fails
if the two differ. An unrecognised code renders the **raw code** — never
nothing, because the state nobody has seen before is the one that must not be
hidden.

**Start = `can_start` AND `deploy_state === 'DEPLOYED'`.** `can_start` keeps
its meaning exactly (concept P1): it is the scope-global heavy-slot predicate
and it stays one. The deploy refusal is passed INTO
`RuntimeControlGating.decide` as `opts.deployRefused`, the same way `stale` and
`busy` are, so both paint paths apply it and neither can turn a `false` backend
flag into an enabled button. It refuses **Start only** — an unverified profile
is exactly the one an operator most needs to be able to Stop and Refresh.

**Backward tolerant, and it matters today.** A DTO with **no `deploy_state`
key** is a Router older than AP-4a: no badge is rendered and `can_start` alone
decides, exactly as before this AP. That is not hypothetical — the live
workbench is served from this worktree while the running Router still predates
AP-4a (`GEPETTO_UI_ROOT`, §Gotchas). A present `null` is different: the backend
saying this row carries no deploy axis, which renders nothing and refuses
nothing either.

**A refused start says the codes.** `heavy-client.js::_errorFromResponse` keeps
an object `detail` on `error.refusal` (`.detail` stays the string, taking the
dict's own `message`), so `_commandFailureText` prints
`Start refused [NOT_DEPLOYED/PROFILE_ABSENT_ON_DEVICE]: …` — the closed values
the operator matches against the badge. It used to test
`typeof raw === 'string'` and drop everything else, so the one refusal carrying
machine-readable reasons was the one reduced to "Load failed".

**Refresh reloads the profile lane** (`store.reloadProfiles()`) in addition to
`POST /api/heavy/refresh` and the preview renewal, so "Refresh is never stale"
(concept D3) covers the deploy axis too. It adds **no timer** — see §Polling.

#### Redeploy client bundle (BL-152 AP-4 WO-4c, D6)

**One control per client**, `btn-redeploy-${slot}`, in the accordion's existing
button row. Its id is **client-scoped** unlike its three neighbours, and that
is the contract rather than an inconsistency: the reconciler generates the
client's complete desired release and ships it as one immutable bundle — which
is how a profile deleted from the Registry actually leaves the device — so a
per-profile deploy does not exist and an id promising one would be a lie. It
is never rendered beside or inside a single profile entry.

**⚠ F152-05 — safe only on a loopback-bound control surface.** Pressing this
makes the Router ship a bundle to a real device over ssh **with its own ambient
identity and no authentication**. It is safe only because
`services.router.host` and `services.caddy.host` are both `127.0.0.1`
(`Gepetto/config/runtime.json`). If either ever leaves loopback without
authentication in front of the control routes, this button becomes reachable by
anything that can open a socket to the host. The finding is open; this control
does not change it, it inherits it.

**Explicit confirmation**, following the UI's one precedent for a consequential
operator action — the bare `confirm(...)` in `governance-panel.js`
`handleRevokeSession`. It names the client and says the WHOLE bundle is shipped,
replacing what the device holds. Declining sends nothing at all.

**Enablement** is decided in `RuntimeControlGating.decide(...).redeploy`, so
there is still one place that answers "is this control offerable" — but on
different inputs, deliberately:

- there is **no `can_redeploy`** flag and this borrows none. The `can_*` trio
  describes the Heavy SLOT; a bundle redeploy is client-scoped work against a
  device, and reading `can_start` for it would refuse a redeploy exactly when a
  runtime is attached, which is when an operator most likely needs one. `can_*`
  keep their meaning;
- **any** control in flight refuses it, not just a redeploy — all four share
  the Router's single operation slot, so a request sent during any of them is a
  409 waiting to happen;
- a **stale** snapshot refuses it, like everything else;
- the authority on concurrency is still the route, which answers 409. The
  refusal only stops the operator being offered a button whose answer is known.

**Outcome rendering is from CLOSED values, never by parsing `message`.**
`DEPLOY_OUTCOMES` in `runtime-launch-renderer.js` maps exactly the fourteen
`ClientSyncStatus` members from `Gepetto/EC/profiles/contracts.py`; a contract
test fails if the two differ. The operator reads the **leg**, not the
aggregate: the aggregate says whether the run converged, the leg says what this
device did. Both closed values are quoted verbatim so they can be carried to
whoever owns the device, and `message` / `detail` / `refusals` are appended as
the reconciler's own words. An unrecognised status renders its **raw value**.

`ACTIVATION_UNVERIFIED` is deliberately not counted as converged: it says a
mutation may have happened and could not be confirmed, which is the one state
that must never be reported as either success or failure.

Transport failures are told apart by status: **409** busy, **503** binding
error (naming `deployment_targets.yaml`), and **404/405** → *"This Router does
not offer redeploy yet"*, rendered at `info` rather than `error` because that
is the ordinary state of affairs until the Router is restarted (see §Gotchas).

**Every completed outcome reloads the listing exactly once**, refusals
included — the operator is about to read the deploy badges and they must be
current. No timer.

The transport is `RuntimeClient.deployClientBundle`, not `HeavyClient`, for one
concrete reason: `heavy-client.js::_errorFromResponse` is pinned to exactly
three call sites by a backend contract test, and a fourth would have meant
editing it. The error shape is identical (`.status`, `.detail`, `.refusal`,
plus `.unsupported`), so the panel reads both the same way.

##### When the control signals (WO-4d)

`classifyBundleSignal(slot)` reads **every profile of that client** — the
bundle is all of them — and answers one of three states. It is derived
entirely from `DEPLOY_REASON_ACTIONS[...].bundle`: the classification is a
property of the reason code, so it lives **in the same map** as the next
action. A separate list of "codes that mean redeploy" would be a second answer
to a question that map already answers, and the two would drift the first time
a reason moved. A test fails on any code without a classification, and on a
`needed`/`blocked` code whose next action disagrees with it.

| `bundle` | Codes | The control |
|---|---|---|
| `needed` | `PROFILE_ABSENT_ON_DEVICE` · `REVISION_MISMATCH` · `REVISION_NOT_REPORTED` | `.btn-redeploy-needed` + a hint naming the count and the profiles |
| `blocked` | `REGISTRY_ROW_NOT_GENERATABLE` · `PROFILE_NOT_PROJECTABLE` | **no** attention style; the hint names the row, its `field`, and that a redeploy will be REFUSED until it is completed |
| `unhelped` | `AGENT_UNREACHABLE` · `AGENT_TOO_OLD` · `CLIENT_UNBOUND` · `AGENT_INVENTORY_INCOMPLETE` | never signalled — the remedy is elsewhere, and an attention badge here would send the operator to press a button that changes nothing |
| `settled` | `REVISION_MATCHES` | nothing to say |

**`blocked` takes precedence over `needed`, always.** The reconciler ships
all-or-nothing: if any row of the client is refused by the generator there is
no remote call and the device keeps exactly what it has
(`EC/profiles/reconcile.py`). So a redeploy is guaranteed to refuse, and
dressing the control in attention colours would be advice that cannot work.
The hint says so — including that **what the device already runs is
unaffected**, so the operator does not read a blocked bundle as an outage.
Existing deployed profiles stay startable; only changes are held up.

**The signal is carried by the CONTROL, never by status text.** The button row
is a sibling of `<details>`, so it stays visible with the accordion collapsed —
which is what lets the need be seen at a glance without the readout the layout
fences forbid. The attention style is the amber the control already carries,
filled rather than outlined: the same idle/active relationship `.btn-start`
already uses in that row, and no new colour system.

**Neutral is still usable.** A redeploy is idempotent and the operator may
always ask; they are simply not being told to. An unrecognised reason code is
never signalled on either — this control claims to know the remedy, and for a
code the UI has never seen it does not. The deploy axis still shows that code
verbatim.

**Older Router:** no `deploy_state` key anywhere → neutral, no hint, the
control exactly as WO-4c left it.

The signal recomputes in `updateButtonStates`, so it follows the profile lane
through every path that replaces it — Refresh, a completed redeploy outcome, a
profile change. **No timer.**

### ServiceHub — DOM Caching

Hides/shows panel wrappers instead of destroying DOM. ChatView skips `renderMessages()` on re-activation. State survives tab switches.

### Service Clients

| Client | Base URL | Purpose |
|--------|----------|---------|
| M2Client | `/m2` | Sole execution path (AD-3.2), unified profiles |
| HeavyClient | `/router` | Heavy status polling, legacy |
| RuntimeClient | `/router` | Profile/status DTOs (read-only) + the one client-scoped control action, `POST /api/profiles/deploy` |
| RouterClient | `/router` | Health, legacy models |
| AccessClient | `/access` | Pending, sessions, workspace, client settings |

**No ES Modules.** Global scope via `<script>` tags. Mixin pattern: `Object.assign(Prototype, Mixin)`.

---

## Script Load Order (CRITICAL)

```html
<!-- 1. Config -->        config.js
<!-- 2. Services -->      api-client → router-client → heavy-client → m2-client → access-client → service-registry
<!-- 3. Hub -->           service-hub
<!-- 4. Views -->         chat-view-renderer → chat-view-worker → chat-view
<!-- 5. Panels -->        chat-panel → governance-panel → runtime-launch-renderer → runtime-launch-overrides → runtime-launch-panel
<!-- 6. Bootstrap -->     main.js
```

---

## Polling Intervals

| Interval | Target | Condition | File |
|----------|--------|-----------|------|
| 30s | Router + Access health | Always | `main.js` |
| 10s | Pending badge count | Always | `main.js` |
| 2s | Heavy + Ollama status | Document visible (NOT panel-scoped) | `runtime-status-store.js` `startPolling`, begun in `main.js` |
| 2s | Chat status (Heavy) | View active | `chat-view.js` |
| 2s | Governance pending | Panel active + tab visible | `governance-panel.js` |
| 30s | Governance sessions | Panel active | `governance-panel.js` |

**`/api/profiles` is on NO timer, deliberately.** The row above used to read
"RuntimeLaunch state / panel active / `runtime-launch-panel.js`", which was
wrong on all three counts: the loop is store-owned, starts at bootstrap and
runs whenever `document.visibilityState === 'visible'`, regardless of the
active panel. It carries heavy + ollama status and nothing else.

The profile lane is fetched on **bootstrap** (`hydrate`), **lazily** when a
consumer finds it empty (`ensureProfiles`), on two **one-shot error edges**,
and on **Refresh** (`reloadProfiles`). Since BL-152 AP-4 each entry carries a
deploy state derived from a bounded agent read per device per request
(F152-08), so putting that listing on a clock would turn it into device
polling nobody asked for. Adding a timer for it is a decision, not a tweak.

---

## Global State

| Variable | Purpose | Set By |
|----------|---------|--------|
| `window.GEPETTO_CONFIG` | Service URLs, client ID | `config.js` |
| `window.serviceHub` | Panel management | `main.js` |
| `window.lastAccessStatus` | `"online"` / `"offline"` | `main.js` |
| `window.updatePendingBadge` | Badge refresh callback | `main.js` |

---

## Invariants

- Script load order MUST follow `index.html` sequence
- Panel MUST implement: `id`, `title`, `init()`, `activate()`, `deactivate()`, `render()`
- Polling MUST stop in `deactivate()` (`clearInterval` + null)
- All execution MUST go through M2Client.execute() (AD-3.2)
- Chat storage: only `{role, content}` — no telemetry (History-Sanitization)
- Heavy chat input MUST be gated by `state === 'READY'`
- `escapeHtml()` MUST be called on all user/API data before innerHTML
- RuntimeLaunch mixins MUST NOT cross-reference — only panel owns state
- RuntimeLaunch start transport MUST contain profile ID plus optional
  `kv_cache_budget` only
- RuntimeLaunch `kv_cache_budget` MUST be a ceiling-derived discrete selector;
  arbitrary numeric input is forbidden
- Effective launch, fixed CLI flags, container, environment, and volume truth
  MUST NOT be reconstructed or presented by RuntimeLaunch

---

## Gotchas

- **No ES Modules:** Global scope, `<script>` tags
- **No CSS Variables:** Colors hardcoded
- **No Responsive Design:** Fixed `max-width`
- **DOM Caching:** ServiceHub hides panels, doesn't destroy — memory trade-off for state preservation
- **M2Client is sole execution path:** UI never calls S2 or S5 directly for chat
- **HeavyClient still used** for status polling (not via M2)
- **RuntimeClient** is the typed DTO surface (`/router/api/profiles`, `/api/heavy/status`,
  per-client status) plus `POST /api/profiles/deploy` — read-only except for that one
  client-scoped control action. There is still no per-profile write transport, and a
  contract test keeps it that way
- **⚠ THIS DIRECTORY IS THE LIVE UI.** Caddy serves `root * "{$GEPETTO_UI_ROOT}"`
  (`EC/caddy/Caddyfile`), and the running stack sets
  `GEPETTO_UI_ROOT = D:\Gepetto_Os\Gepetto\EC\ui` — this worktree
  (`Gepetto/var/log/bootstrap/panes/pane-caddy.ps1`, derived by
  `EC/bootstrap/facts.py::_CADDY_ENV`). With `Cache-Control: no-cache` on the
  handler, **a saved JS file is live at the operator's next browser reload** —
  no build, no deploy, no restart. The Router beside it is a long-running
  process and does **not** pick up backend edits the same way, so a UI saved
  here always has to tolerate the backend that is actually running, not the one
  in the tree. That asymmetry is why every DTO field this panel reads is
  treated as optional until the Router that serves it has been restarted.

---

## Directory Structure

```
Gepetto/EC/ui/
├── index.html                              # Script loader (strict order)
├── config.js                               # GEPETTO_CONFIG
├── css/
│   ├── base.css                            # Globals, header, tabs
│   ├── chat.css                            # Chat panel styles
│   ├── runtime-launch.css                  # Runtime cards, lamps, overrides
│   └── governance.css                      # Pending, sessions, workspace
├── js/
│   ├── main.js                             # Bootstrap, health polling
│   ├── service-hub.js                      # Panel registry, DOM caching
│   ├── services/
│   │   ├── api-client.js                   # Base HTTP client
│   │   ├── router-client.js                # Router API (health, models)
│   │   ├── heavy-client.js                 # Heavy lifecycle (load/stop), Ollama daemon, resolve-preview
│   │   ├── runtime-client.js               # Typed DTO surface (profiles, heavy status, client status)
│   │   ├── m2-client.js                    # M2 execute (AD-3.2)
│   │   ├── access-client.js                # Access ops
│   │   └── service-registry.js             # Config facade
│   └── panels/
│       ├── chat-panel.js                   # Chat orchestrator + storage
│       ├── chat-view.js                    # Unified chat view
│       ├── chat-view-renderer.js           # Rendering mixin
│       ├── chat-view-worker.js             # Worker result mixin
│       ├── governance-panel.js             # Pending, sessions, workspace, client settings
│       ├── runtime-launch-panel.js         # Runtime lifecycle orchestrator
│       ├── runtime-launch-renderer.js      # HTML generator mixin
│       └── runtime-launch-overrides.js     # Override state mixin
├── config/
│   └── runtime_specs.v0.json              # Layout for the sole kv_cache_budget control
└── Gepetto.ico
```

**Total:** ~21 files, ~5000 lines

---

## Smoke Test

```powershell
cd D:\Gepetto_Os
Gepetto\bin\gepetto.cmd start
```

| # | Test | Expected |
|---|------|----------|
| 1 | Open Workbench | All panels load, zero console errors |
| 2 | Chat | Send message via M2, response with telemetry |
| 3 | Tab switch | State preserved (DOM caching) |
| 4 | RuntimeLaunch | Runtime cards render, profile select works |
| 5 | Start/Stop lifecycle | Lamp transitions, exclusive enforcement |
| 6 | Governance | Pending requests, sessions, client settings |
| 7 | Pending badge | Shows count, click opens Governance |
