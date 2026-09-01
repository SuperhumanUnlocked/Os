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
| RuntimeLaunchPanel | `runtime-launch` | Renderer mixin, Overrides mixin | RouterClient, HeavyClient |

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

### ServiceHub — DOM Caching

Hides/shows panel wrappers instead of destroying DOM. ChatView skips `renderMessages()` on re-activation. State survives tab switches.

### Service Clients

| Client | Base URL | Purpose |
|--------|----------|---------|
| M2Client | `/m2` | Sole execution path (AD-3.2), unified profiles |
| HeavyClient | `/router` | Heavy status polling, legacy |
| RuntimeClient | `/router` | Read-only profile/status DTOs |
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
| 2s | RuntimeLaunch state | Panel active + tab visible | `runtime-launch-panel.js` |
| 2s | Chat status (Heavy) | View active | `chat-view.js` |
| 2s | Governance pending | Panel active + tab visible | `governance-panel.js` |
| 30s | Governance sessions | Panel active | `governance-panel.js` |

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
- **RuntimeClient** is the typed DTO surface (`/router/api/profiles`, `/api/heavy/status`, per-client status)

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
