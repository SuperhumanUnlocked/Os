# Gepetto Workbench UI - Fact Sheet

**Component:** Gepetto.System.UI  
**Fact Sheet Version:** v1.0.0  
**Describes Code Version:** Phase 2.8 (Production)  
**Last Updated:** 2025-01-24  
**Maintainer:** Mirko Kubin  
**Status:** Production-Ready

---

## File Inventory

| File | Lines | Purpose | Dependencies |
|------|-------|---------|--------------|
| `index.html` | 47 | Main HTML container, script loader | All JS files (strict order) |
| `config.js` | 35 | Runtime config, localStorage overrides | None (MUST load first) |
| `css/styles.css` | ~600 | Single CSS file, dark theme | None |
| `js/main.js` | 250 | Bootstrap, global status polling | ServiceHub, all clients, all panels |
| `js/service-hub.js` | 145 | Panel registry, tab switching | None (base layer) |
| `js/services/api-client.js` | 75 | Base HTTP client, correlation IDs | None (base layer) |
| `js/services/router-client.js` | 320 | Router API + auto-failover | GepettoApiClient |
| `js/services/access-client.js` | 220 | Access API (pending, ops, fs) | GepettoApiClient, ServiceRegistry |
| `js/services/service-registry.js` | 50 | Config facade, health checks | RouterClient, AccessClient |
| `js/panels/chat-panel.js` | 370 | LLM chat UI, model selector | RouterClient |
| `js/panels/pending-panel.js` | 520 | Pending approvals, preview modal | AccessClient |
| `js/panels/ops-panel.js` | 450 | Workspace/session management | AccessClient |

**Total:** 12 files, ~2900 lines

---

## Components

### Panel Components

| Panel | DOM Container | Tab Title | Purpose | API Endpoints |
|-------|--------------|-----------|---------|---------------|
| ChatPanel | `#chat-panel` | Chat | LLM interaction, model selector | `/api/models`, `/api/chat` |
| PendingPanel | `#pending-panel` | Pending | Approve/reject pending writes | `/ops/pending`, `/fs/read_preview` |
| OpsPanel | `#ops-panel` | Ops | Workspace/session management | `/ops/workspace/*`, `/ops/sessions/*` |

### Service Clients

| Client | Purpose | Base URL | Key Methods |
|--------|---------|----------|-------------|
| RouterClient | Router API + failover | `/router` or `/fallback` | `chat()`, `listModels()`, `selectRouter()` |
| AccessClient | Access Service API | `/access` | `listPending()`, `approvePending()`, `setWorkspaceRoot()` |
| ServiceRegistry | Config facade | N/A (static) | `routerHealth()`, `accessHealth()` |

### Global State

| Variable | Scope | Purpose | Location |
|----------|-------|---------|----------|
| `window.GEPETTO_CONFIG` | Global | Service URLs, client ID | `config.js` |
| `window.serviceHub` | Global | ServiceHub instance (debugging) | `main.js` |
| `window.lastAccessStatus` | Global | Access health ("online"/"offline") | `main.js` |
| `window.updatePendingBadge` | Global | Badge refresh function | `main.js` |
| `window.onRouterSwitch` | Global | Router failover callback | `main.js` |

---

## DOM Structure

### Layout Hierarchy

```
.container
  header.global-header
    .header-left > h1 (🐝 Gepetto Workbench)
    .header-right
      .status-item > #router-status, #router-text
      .status-item > #access-status
      #pending-badge
  #service-tabs (panel tabs, dynamically rendered)
  #service-content (active panel content)
```

### Key DOM IDs

| ID | Element | Purpose | Panel |
|----|---------|---------|-------|
| `#router-status` | span.status-dot | Router health indicator | Global Header |
| `#router-text` | span | Router name + model count | Global Header |
| `#access-status` | span.status-dot | Access health indicator | Global Header |
| `#pending-badge` | div | Pending count badge | Global Header |
| `#service-tabs` | div | Panel tab container | ServiceHub |
| `#service-content` | div | Active panel container | ServiceHub |
| `#chat-panel` | div | Chat panel root | ChatPanel |
| `#chat-model-selector` | select | Model dropdown | ChatPanel |
| `#chat-input` | textarea | User prompt input | ChatPanel |
| `#chat-send` | button | Send button | ChatPanel |
| `#chat-messages` | div | Message history container | ChatPanel |
| `#pending-panel` | div | Pending panel root | PendingPanel |
| `#pending-list` | div | Pending requests container | PendingPanel |
| `#ops-panel-container` | div | Ops panel root | OpsPanel |

### CSS Classes

| Class | Purpose | Usage |
|-------|---------|-------|
| `.status-dot` | Service status indicator | `.online`, `.offline`, `.loading` |
| `.service-tab` | Panel tab button | `.active` for selected tab |
| `.message` | Chat message bubble | `.user`, `.assistant`, `.system` |
| `.pending-card` | Pending request card | Each pending item |
| `.preview-modal` | Full-screen preview overlay | Modal for file preview |
| `.toast` | Notification toast | `.toast-success`, `.toast-error` |

---

## State Management

### Global Variables (main.js)

```javascript
let lastRouterStatus = null;       // "online" | "offline"
let lastAccessStatus = null;       // "online" | "offline" (exported to window)
let lastActiveRouterName = null;   // "vNext" | "Legacy (Fallback)"
const globalAccessClient = new AccessClient();  // Shared instance
```

### Panel State (Instance Variables)

**ChatPanel:**
- `this.messages = []` - LLM history (user + assistant only)
- `this.routerClient` - RouterClient instance

**PendingPanel:**
- `this.pendingRequests = []` - Cached pending list
- `this.lastRequestIdsKey = null` - Diff tracking (prevents flicker)
- `this.fastPollTimer` - 2s poll interval (active panel only)

**OpsPanel:**
- `this.refreshTimer` - 30s poll interval (active panel only)

### localStorage

| Key | Type | Purpose | Set By |
|-----|------|---------|--------|
| `gepetto.router.baseUrl` | String | Override router URL | Manual (user) |
| `gepetto.router.contract` | String | Override contract ("vnext"/"legacy") | Manual (user) |

### Polling Intervals

| Interval | Target | Condition | Location |
|----------|--------|-----------|----------|
| 30s | Router/Access health | Always (global) | `main.js` |
| 10s | Pending badge count | Tab visible | `main.js` |
| 2s | Pending list refresh | PendingPanel active + Access online | `pending-panel.js` |
| 30s | Active sessions + requests | OpsPanel active + Access online | `ops-panel.js` |

---

## Event Bindings

### Global Listeners (main.js)

```javascript
setInterval(updateHealthStatus, 30000);     // Health status
setInterval(updatePendingBadge, 10000);     // Pending badge
window.onRouterSwitch = function(newRouter) {...}  // Router failover
```

### ChatPanel Listeners

| Element | Event | Handler | Action |
|---------|-------|---------|--------|
| `#chat-send` | click | `handleSend()` | Send message to LLM |
| `#chat-input` | keydown | `handleKeydown()` | Enter=send, Shift+Enter=newline |
| `#chat-new-chat` | click | `handleNewChat()` | Clear history |
| `#chat-pending-shortcut` | click | `handlePendingShortcut()` | Switch to Pending panel |

### PendingPanel Listeners

| Element | Event | Handler | Action |
|---------|-------|---------|--------|
| `#pending-refresh` | click | `handleRefresh()` | Manual list refresh |
| `#pending-list` | click | `handleListClick()` | Event delegation (approve/reject/preview) |

**Event Delegation Pattern:**
- Single listener on `#pending-list` container
- Check `e.target.classList` for button type
- Extract `data-request-id` / `data-target-path`

### OpsPanel Listeners

| Element | Event | Handler | Action |
|---------|-------|---------|--------|
| `#ops-set-root-btn` | click | `handleSetRoot()` | Set workspace root |
| `#ops-sessions-container` | click | `handleSessionsClick()` | Revoke session (delegation) |
| `#ops-session-requests-container` | click | `handleSessionRequestsClick()` | Approve/deny session (delegation) |

---

## API Calls

### Router Endpoints

| Method | Endpoint | Body | Response | Used By |
|--------|----------|------|----------|---------|
| GET | `/api/health` | — | `{status: "healthy"\|"degraded"}` | Health check, router selection |
| GET | `/api/models` | — | `{engines: [...]}` | Model dropdown |
| POST | `/api/chat` | `{engine, messages\|message, stream}` | `{content, tokens, timing}` | Chat send |

**Contract Switching:**
- vNext: `{engine, messages: [{role, content}]}`
- Legacy: `{engine, message: "..."}` 

### Access Endpoints

| Method | Endpoint | Body | Response | Used By |
|--------|----------|------|----------|---------|
| GET | `/health` | — | `{status: "healthy"}` | Health check |
| GET | `/ops/pending?limit=N` | — | `{pending_requests: [...]}` | Pending list |
| GET | `/ops/pending/:id` | — | `{request: {...}}` | Single pending (unused) |
| POST | `/ops/pending/:id/approve` | — | `{status: "executed"}` | Approve button |
| POST | `/ops/pending/:id/reject` | — | `{status: "rejected"}` | Reject button |
| POST | `/fs/read_preview` | `{path, lines}` | `{content, lines_returned}` | Preview modal |
| GET | `/ops/workspace/current` | — | `{workspace_root}` | Ops panel load |
| POST | `/ops/workspace/set` | `{workspace_root}` | `{new_root, sessions_revoked}` | Set root button |
| GET | `/ops/sessions/list` | — | `{sessions: [...]}` | Sessions table |
| POST | `/ops/sessions/revoke` | `{client_id}` | `{status: "ok", revoked}` | Revoke button |
| GET | `/ops/sessions/requests` | — | `{requests: [...]}` | Session requests table |
| POST | `/ops/sessions/requests/approve` | `{target_client_id}` | `{status: "ok"}` | Approve session |
| POST | `/ops/sessions/requests/deny` | `{target_client_id}` | `{status: "ok"}` | Deny session |

**Headers (All Requests):**
- `X-Client-Id: gepetto_ui`
- `X-Correlation-Id: <uuid>`
- `Content-Type: application/json`

---

## Key Concepts

- **ServiceHub:** Panel registry, tab renderer, activation lifecycle
- **Panel Lifecycle:** `init()` once → `activate()`/`deactivate()` on switch → `render()` DOM
- **Router Failover:** Primary (vNext) → Fallback (Legacy) on network error, health probe with 10s timeout
- **Diff-Aware Rendering:** PendingPanel only re-renders if `lastRequestIdsKey` changed (prevents flicker)
- **Event Delegation:** Single listener on container, check `e.target` for button type
- **Bound Handlers:** Store `this.boundHandler = this.handler.bind(this)` to enable leak-free removal
- **Polling Guards:** Check `window.lastAccessStatus === 'online'` before starting polls
- **Correlation ID:** UUID v4 for request tracking across services

---

## Gotchas

### Architecture

- **Script Load Order CRITICAL:** `config.js` MUST load first, then services before panels, then `main.js` last
- **Panel Lifecycle Leaks:** Forgetting `deactivate()` listener removal causes memory leaks on tab switch
- **RouterClient Singleton Issue:** Each panel creates NEW RouterClient instance, router selection runs multiple times (not cached)
- **No State Persistence:** Page reload clears all chat history, no IndexedDB or localStorage for messages

### Router Failover

- **Health Probe Accepts "degraded":** Router is "up" if HTTP 200, even if `status: "unhealthy"` (ChatGPT design fix)
- **Manual Override Persists:** `localStorage.setItem("gepetto.router.baseUrl")` requires manual `localStorage.clear()` to reset
- **Failover During Chat:** If primary fails mid-chat, request retries on fallback with rebuilt payload (contract switch)

### Pending Panel

- **Fast Poll Spam:** 2s interval WITHOUT Access online guard causes console spam before ChatGPT fix
- **Diff Flicker:** Without `lastRequestIdsKey` check, 2s poll causes full DOM rebuild every cycle
- **Preview Button Logic:** Only enabled for `action === 'write'` AND `path` exists (ChatGPT fix)
- **Toast on Poll Error:** Original code showed toast every 2s on Access offline (removed in ChatGPT fix)

### Ops Panel

- **Event Delegation Required:** Table rows rendered dynamically, direct listener on button fails
- **escapeHtml null crash:** `div.textContent = null` crashes, needs `String(text)` wrapper (fixed)
- **formatDate Invalid Dates:** Backend might return invalid ISO strings, needs defensive try-catch

### CSS

- **No CSS Variables:** Colors/sizes hardcoded, no `:root { --primary: ... }` pattern
- **No Responsive Design:** `max-width: 900px` fixed, no `@media` queries
- **No Dark/Light Toggle:** Dark theme only, no user preference
- **Inline onclick:** Copy button uses `onclick="..."` instead of event listener (XSS risk)

### General

- **No Error Boundary:** Uncaught exceptions crash entire UI, no React-style error boundaries
- **No Loading States:** Buttons disable on click, but no spinner or "Loading..." text
- **No Offline Detection:** `navigator.onLine` not used, relies on failed fetch to detect offline
- **Hardcoded Limits:** `limit=200` for pending list, `lines=50` for preview (not configurable)

---

## Invariants

- Script load order MUST be: config → api-client → router-client → access-client → service-registry → service-hub → panels → main
- Panel MUST implement: `id`, `title`, `init()`, `activate()`, `deactivate()`, `render()`
- Bound handlers MUST be stored in instance variables for leak-free removal in `deactivate()`
- localStorage override MUST NOT be used in production (debug only)
- Polling intervals MUST check `window.lastAccessStatus === 'online'` before starting (Access-dependent polls)
- Toast MUST only show on user actions, NOT on background poll errors
- Event delegation MUST check `e.target` before accessing `dataset` (prevents null errors)
- RouterClient contract payload MUST match active router's contract ("vnext" vs "legacy")

---

## Test/Smoke

### Manual Testing Checklist

**Health Status:**
1. Open UI → Verify Router/Access dots are green within 5s
2. Stop Access Service → Verify Access dot turns red within 30s
3. Stop Router vNext → Verify Router text shows "Legacy (Fallback) 🟡"

**Chat Panel:**
1. Select model → Type message → Click Send → Verify LLM response appears
2. Press Enter in textarea → Verify message sends (Shift+Enter → new line)
3. Click "New Chat" → Verify message history clears
4. Click "➤ Pending" → Verify switch to Pending panel

**Pending Panel:**
1. Trigger pending write from Claude → Verify card appears within 2s
2. Click Preview → Verify modal shows file content
3. Click Approve in modal → Verify toast "Request approved ✓"
4. Click Reject → Verify toast "Request rejected"
5. Switch to Chat panel → Verify fast-poll stops (check console)

**Ops Panel:**
1. View current workspace root → Verify matches actual workspace
2. Enter new root → Click "Set Root" → Confirm dialog → Verify sessions revoked
3. View active sessions → Click Revoke → Verify session disappears
4. View pending session requests → Click Approve → Verify session appears in active table

**Browser Console:**
```javascript
// Debug helpers
window.serviceHub.switchToPanel('chat');
window.updatePendingBadge();
window.lastAccessStatus;  // "online" | "offline"
localStorage.setItem("gepetto.router.baseUrl", "/fallback");
location.reload();
```

**URL Access:**
- UI: `http://localhost:8080` (via Caddy)
- Router Primary: `http://localhost:8080/router/api/health`
- Router Fallback: `http://localhost:8080/fallback/api/health`
- Access: `http://localhost:8080/access/health`
