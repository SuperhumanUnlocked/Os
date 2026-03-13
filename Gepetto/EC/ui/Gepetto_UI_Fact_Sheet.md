# Gepetto Workbench UI — Fact Sheet

**Component:** Gepetto.System.UI  
**Fact Sheet Version:** v2.0.0  
**Describes Code Version:** Phase 2.9.6.1 (Post-Refactoring)  
**Last Updated:** 2026-02-07  
**Maintainer:** Mirko Kubin  
**Status:** Production-Ready

---

## File Inventory

### JavaScript

| File | Size | ~Lines | Purpose |
|------|------|--------|---------|
| `config.js` | 0.5 KB | ~20 | Runtime config (`GEPETTO_CONFIG`). MUST load first |
| `js/services/api-client.js` | ~3 KB | ~75 | Base HTTP client, correlation IDs |
| `js/services/router-client.js` | ~13 KB | ~320 | Router API (health, models, chat, runtime ops) |
| `js/services/access-client.js` | ~9 KB | ~220 | Access API (pending, sessions, workspace, fs) |
| `js/services/heavy-client.js` | ~5 KB | ~120 | Spark heavy-inference API (chat, status) |
| `js/services/service-registry.js` | ~2 KB | ~50 | Config facade, health checks |
| `js/service-hub.js` | ~6 KB | ~145 | Panel registry, tab switching, lifecycle |
| `js/panels/chat-ollama-view.js` | 16.6 KB | ~400 | Ollama segment: model select, chat, telemetry |
| `js/panels/chat-heavy-view.js` | 20.1 KB | ~480 | Spark segment: status polling, input gating, chat |
| `js/panels/chat-panel.js` | 15.3 KB | ~350 | Chat orchestrator: segment switch, storage |
| `js/panels/governance-panel.js` | 19.2 KB | ~450 | Unified governance: pending, sessions, workspace |
| `js/panels/runtime-launch-renderer.js` | 12.4 KB | ~300 | Pure HTML generators for RuntimeLaunch cards |
| `js/panels/runtime-launch-overrides.js` | 9.4 KB | ~250 | Override state, resolve preview, UI handlers |
| `js/panels/runtime-launch-panel.js` | 18.0 KB | ~400 | RuntimeLaunch orchestrator: lifecycle, polling, state |
| `js/main.js` | ~5 KB | ~130 | Bootstrap, global health + badge polling |

### CSS (split from single `styles.css` in 2.9.6.1)

| File | Size | ~Lines | Scope |
|------|------|--------|-------|
| `css/base.css` | 4.8 KB | ~150 | Globals, reset, header, tabs, typography, shared utilities |
| `css/chat.css` | 7.0 KB | ~250 | Chat panel: messages, input, segments, think-blocks, telemetry |
| `css/runtime-launch.css` | 8.7 KB | ~250 | Runtime cards, lamps, params, overrides, effective launch |
| `css/governance.css` | 9.5 KB | ~280 | Pending cards, preview modal, sessions table, workspace |

### Other

| File | Purpose |
|------|---------|
| `index.html` | Main HTML, `<link>` + `<script>` loader (strict order) |
| `config/runtime_specs.v0.json` | UI-side runtime specs (groups, params, templates) |
| `Gepetto.ico` | Favicon |

**Total:** 20 files, ~4200 lines

---

## Script Load Order (CRITICAL)

```html
<!-- 1. Config (MUST be first) -->
<script src="config.js"></script>

<!-- 2. Base Services -->
<script src="js/services/api-client.js"></script>
<script src="js/services/router-client.js"></script>
<script src="js/services/heavy-client.js"></script>
<script src="js/services/access-client.js"></script>
<script src="js/services/service-registry.js"></script>

<!-- 3. Service Hub -->
<script src="js/service-hub.js"></script>

<!-- 4. Views (before Panels that use them) -->
<script src="js/panels/chat-ollama-view.js"></script>
<script src="js/panels/chat-heavy-view.js"></script>

<!-- 5. Panels (renderer → overrides → panel) -->
<script src="js/panels/chat-panel.js"></script>
<script src="js/panels/governance-panel.js"></script>
<script src="js/panels/runtime-launch-renderer.js"></script>
<script src="js/panels/runtime-launch-overrides.js"></script>
<script src="js/panels/runtime-launch-panel.js"></script>

<!-- 6. Bootstrap (MUST be last) -->
<script src="js/main.js"></script>
```

**No ES Modules.** All files use `<script>` tags and global scope. RuntimeLaunch uses prototype mixin pattern (renderer + overrides mixed into panel).

---

## Architecture

### Panel Components

| Panel | ID | Tab Title | Views/Mixins | API Clients |
|-------|----|-----------|--------------|-------------|
| ChatPanel | `chat` | Chat | ChatOllamaView, ChatHeavyView | RouterClient, HeavyClient |
| GovernancePanel | `governance` | Governance | — (self-contained) | AccessClient |
| RuntimeLaunchPanel | `runtime-launch` | RuntimeLaunch | RuntimeLaunchRenderer (mixin), RuntimeLaunchOverrides (mixin) | RouterClient |

### Panel Lifecycle

```
ServiceHub.registerPanel(panel)
  → panel.init()              // once, no DOM access
  
ServiceHub.switchToPanel(id)
  → currentPanel.deactivate() // remove listeners, stop polling
  → panel.render()            // return HTML string
  → DOM insert
  → panel.activate()          // bind listeners, start polling, load data
```

### Chat Panel — Segment Architecture

```
ChatPanel (orchestrator, owns storage)
  ├── ChatOllamaView  → Ollama models via Router API
  └── ChatHeavyView   → Spark runtimes via Heavy API
```

Segments switch via tab buttons. Each view has own `activate()`/`deactivate()`. Storage separated: `gepetto.chat.ollama.*` vs `gepetto.chat.heavy.*`.

### RuntimeLaunch — Mixin Architecture

```
RuntimeLaunchPanel (orchestrator, owns state)
  ├── RuntimeLaunchRenderer (prototype mixin — pure HTML generators)
  └── RuntimeLaunchOverrides (prototype mixin — override state + resolve)
```

Renderer and Overrides are plain objects mixed into the panel prototype at construction. No cross-dependencies between mixins — only the panel owns state.

### Service Clients

| Client | Base URL | Key Methods |
|--------|----------|-------------|
| RouterClient | `/router` | `health()`, `getOllamaModels()`, `ollamaChat()`, `getRuntimeSpecs()`, `getProfiles()`, `getRuntimeStatus()`, `startRuntime()`, `stopRuntime()`, `resolvePreview()` |
| HeavyClient | `/router` | `getStatus()`, `chat()` |
| AccessClient | `/access` | `listPending()`, `approvePending()`, `rejectPending()`, `getSessionsList()`, `revokeSession()`, `getSessionRequests()`, `approveSessionRequest()`, `denySessionRequest()`, `getWorkspaceCurrent()`, `setWorkspaceRoot()`, `readPreview()` |

---

## Global State

| Variable | Type | Purpose | Set By |
|----------|------|---------|--------|
| `window.GEPETTO_CONFIG` | Object | Service URLs, client ID | `config.js` |
| `window.serviceHub` | ServiceHub | Panel management (debug access) | `main.js` |
| `window.lastAccessStatus` | Getter | `"online"` / `"offline"` | `main.js` (defineProperty) |
| `window.updatePendingBadge` | Function | Badge refresh (called by GovernancePanel) | `main.js` |

---

## Polling Intervals

| Interval | Target | Condition | Location |
|----------|--------|-----------|----------|
| 30s | Router + Access health | Always | `main.js` |
| 10s | Pending badge count | Tab visible + Access online | `main.js` |
| 3s | RuntimeLaunch state | Panel active | `runtime-launch-panel.js` |
| 2s | Governance pending | Panel active + Access online + tab visible | `governance-panel.js` |
| 30s | Governance sessions | Panel active | `governance-panel.js` |
| 2s | Heavy chat status | View active | `chat-heavy-view.js` |

---

## DOM Structure

```
.container
  header.global-header
    .header-left > h1 (🐝 Gepetto Workbench)
    .header-right
      .status-item > #router-status, #router-text
      .status-item > #access-status
      #pending-badge
  #service-tabs (panel tabs)
  #service-content (active panel)
```

### Key DOM IDs

| ID | Panel | Purpose |
|----|-------|---------|
| `#router-status` | Global | Router health dot |
| `#access-status` | Global | Access health dot |
| `#pending-badge` | Global | Pending count (clickable → Governance) |
| `#ollama-model-selector` | Chat/Ollama | Model dropdown |
| `#ollama-input`, `#ollama-send` | Chat/Ollama | Chat input + send |
| `#heavy-status-bar`, `#heavy-status-text` | Chat/Heavy | Status indicator (clickable → RuntimeLaunch) |
| `#heavy-input`, `#heavy-send` | Chat/Heavy | Chat input + send (gated by READY state) |
| `#governance-pending-list` | Governance | Pending request cards |
| `#governance-sessions-container` | Governance | Sessions table |
| `#governance-new-root` | Governance | Workspace root input |
| `#runtime-launch-container` | RuntimeLaunch | Runtime cards container |
| `#profile-select-{runtimeId}` | RuntimeLaunch | Profile dropdown per runtime |
| `#btn-start-{runtimeId}` | RuntimeLaunch | Start button per runtime |
| `#btn-stop-{runtimeId}` | RuntimeLaunch | Stop button per runtime |

---

## API Endpoints

### Router Endpoints (via `/router`)

| Method | Endpoint | Purpose | Used By |
|--------|----------|---------|---------|
| GET | `/api/health` | Health check | main.js, RouterClient |
| GET | `/api/models` | Ollama model list | ChatOllamaView |
| POST | `/api/chat` | Ollama chat (messages array) | ChatOllamaView |
| GET | `/api/runtime-specs` | UI specs (groups, params, templates) | RuntimeLaunchPanel |
| GET | `/api/profiles` | Available profiles per runtime | RuntimeLaunchPanel |
| GET | `/api/runtime-status` | All runtime states | RuntimeLaunchPanel |
| POST | `/api/runtime/start` | Start runtime with profile + overrides | RuntimeLaunchPanel |
| POST | `/api/runtime/stop` | Stop runtime | RuntimeLaunchPanel |
| POST | `/api/runtime/resolve-preview` | Preview effective launch params | RuntimeLaunchOverrides |
| GET | `/api/heavy/status` | Spark runtime status | ChatHeavyView |
| POST | `/api/heavy/chat` | Heavy inference chat | ChatHeavyView |

### Access Endpoints (via `/access`)

| Method | Endpoint | Purpose | Used By |
|--------|----------|---------|---------|
| GET | `/health` | Health check | main.js |
| GET | `/ops/pending?limit=N` | Pending requests list | GovernancePanel, main.js (badge) |
| POST | `/ops/pending/:id/approve` | Approve write request | GovernancePanel |
| POST | `/ops/pending/:id/reject` | Reject write request | GovernancePanel |
| POST | `/fs/read_preview` | File preview (path + lines) | GovernancePanel |
| GET | `/ops/workspace/current` | Current workspace root | GovernancePanel |
| POST | `/ops/workspace/set` | Set workspace root | GovernancePanel |
| GET | `/ops/sessions/list` | Active sessions | GovernancePanel |
| POST | `/ops/sessions/revoke` | Revoke session | GovernancePanel |
| GET | `/ops/sessions/requests` | Pending session requests | GovernancePanel |
| POST | `/ops/sessions/requests/approve` | Approve session | GovernancePanel |
| POST | `/ops/sessions/requests/deny` | Deny session | GovernancePanel |

**Headers (All Requests):** `X-Client-Id: gepetto_ui`, `X-Correlation-Id: <uuid>`, `Content-Type: application/json`

---

## RuntimeLaunch State Machine

```
OFF → STARTING → CHECKING → WARMING → READY
                                        ↓
READY → STOPPING → STOPPED → OFF
                     ↓
              ERROR (any state)
```

| State | Lamp | Input Gated | Buttons |
|-------|------|-------------|---------|
| OFF / STOPPED | ⚪ Grey | Yes | Start enabled, Stop disabled |
| STARTING / CHECKING / WARMING | 🟡 Yellow pulse | Yes | Both disabled |
| READY | 🟢 Green | No | Start disabled, Stop enabled |
| STOPPING | 🟡 Yellow pulse | Yes | Both disabled |
| ERROR | 🔴 Red | Yes | Start enabled, Stop disabled |

---

## Invariants

- Script load order MUST follow the sequence in `index.html` — config → services → hub → views → panels → main
- Panel MUST implement: `id`, `title`, `init()`, `activate()`, `deactivate()`, `render()`
- Bound handlers MUST be stored in instance variables for leak-free removal in `deactivate()`
- Polling MUST stop in `deactivate()` (`clearInterval` + set to `null`)
- RuntimeLaunch mixins MUST NOT cross-reference each other — only the panel owns state
- Chat views MUST NOT access storage directly — ChatPanel owns persistence
- Heavy chat input MUST be gated by `state === 'READY'`
- Toast MUST only show on user actions, NOT on background poll errors
- `escapeHtml()` MUST be called on all user/API data before innerHTML insertion

---

## Smoke Test

```powershell
cd D:\ai\Gepetto
.\Start_Gepetto_Workbench.ps1
```

| # | Test | Expected |
|---|------|----------|
| 1 | Open Workbench | All panels load, zero console errors |
| 2 | Chat (Ollama) | Send message, receive response with telemetry |
| 3 | Chat (Spark) | Status display, input locked when not READY |
| 4 | RuntimeLaunch | 3 runtime cards render (Ollama, vLLM, TRT) |
| 5 | Profile select + Override | Preview resolves, EffectiveLaunch updates |
| 6 | Start/Stop vLLM | Full lifecycle, lamp transitions |
| 7 | Governance | Pending requests, sessions table |
| 8 | Tooltips | Hover ⓘ shows tooltip, hides on leave |
| 9 | CSS visual check | No layout breaks across all panels |
| 10 | Pending badge | Shows count, click opens Governance |

---

## Gotchas

- **No ES Modules:** Global scope, `<script>` tags. Mixin pattern for RuntimeLaunch split
- **No CSS Variables:** Colors hardcoded, no `:root` custom properties
- **No Responsive Design:** Fixed `max-width`, no `@media` queries
- **No State Persistence for Heavy:** Spark chat clears on reload (Ollama chat persisted via localStorage)
- **RouterClient Singleton Issue:** Each panel creates new instance (not cached)
- **Heavy Status Click:** Status text navigates to RuntimeLaunch panel (except when READY)
- **Context Trimming:** Heavy chat shows system message when context window trimmed by backend
