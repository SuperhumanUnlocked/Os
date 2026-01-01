# WP-D V2 — UI Upgrade Implementation Guide

**Version:** v2.0.0  
**Date:** 2025-12-29  
**Status:** Active (WP-A/B/C ✅ Done, WP-D 🟡 In Progress)  
**Previous Version:** Phase2.6_WP-D.md (v1.2.0 - Strategy & Original Phases)  
**Authors:** Claude (Technical), ChatGPT (Strategic), Mirko (Product Owner)

---

## Purpose of V2

This document is the **implementation guide** for WP-D with complete, copy-paste-ready instructions for Claude in case of chat interruptions. 

**V1 (Phase2.6_WP-D.md)** contains:
- Original strategic planning
- Detailed phase descriptions (0-6)
- Architecture rationale
- Historical context

**V2 (this document)** contains:
- Completed work summary (WP-A/B/C)
- Current state (files, endpoints)
- ChatGPT's final prompts (verbatim)
- All corrections/precisions
- File lists, smoke tests, commit messages

**Use this document** when continuing WP-D implementation after chat interruptions.

---

# Part 1: Context & History

---

## 1.1 Executive Summary

WP-D transforms the Gepetto UI from a chat-centric monolith into a **service-oriented command center** with approval workflow capabilities.

**Core Goals:**
1. Chat Panel as Plugin (not special case)
2. **Pending Panel with complete approval workflow**
3. Remove presets, use space for ops workflows
4. Global pending badge
5. Foundation for WP-E/F (MCP validation, integration)

**Approach: HYBRID** (not minimal, not full infrastructure)
- ServiceHub (80-120 lines) for panel management
- Service Registry (30-60 lines) for config/URLs
- **NO Badge Manager** (badge updates in PendingPanel directly)

**Timeline:**
- Paket 1: Foundation (45min)
- Paket 2: Chat Refactor (90min)
- Paket 3: Pending Panel (120min)
- Paket 4: Badge + Cleanup (60min)

**Total: ~5 hours implementation + testing**

---

## 1.2 Completed Work Packages

### WP-A: UI Migration (✅ 2025-12-15)

**What was done:**
- Migrated UI: `spark/ui/` → `Gepetto/system/ui/`
- IST Analysis: Documented 617-line single-file app
- Reality Check Gate: Found hardcoded `API_BASE = 'http://spark-509a.local:8000'`

**Files created:**
- `Gepetto/system/ui/index.html` (617 lines, inline CSS/JS)
- `Gepetto/system/ui/Gepetto.ico` (285,596 bytes)
- `Gepetto/system/ui/docs/IST-Analysis.md` (complete analysis)
- `Gepetto/system/ui/docs/Layout-Approval-Contract.md` (v1.2.0)

**Key findings:**
- Single-page application (no build system)
- No external dependencies
- 3 API endpoints: `/api/models`, `/api/health`, `/api/chat`
- 5 preset buttons (to be removed in WP-D)
- No localStorage usage
- CORS-ready (no absolute paths)

**Stop Flag:** Hardcoded API_BASE → requires config externalization (WP-B)

**Commits:**
- `docs(ui): add IST analysis and layout contract`

---

### WP-B: Config Externalization + Router Client (✅ 2025-12-29)

**What was done:**
- Created `config.js` with runtime configuration
- Created `GepettoApiClient` base class with correlation ID support
- Created `RouterClient` using config for baseUrl
- Replaced all direct `fetch()` calls with `RouterClient` methods
- Updated `index.html` script load order

**Files created:**
- `Gepetto/system/ui/config.js`
  ```javascript
  window.GEPETTO_CONFIG = {
    clientId: "gepetto_ui",
    services: {
      router: { baseUrl: "http://spark-509a.local:8000" }
    }
  };
  ```

- `Gepetto/system/ui/js/services/api-client.js` (base class)
  - `request(method, path, body, options)` with correlation ID
  - `_generateCorrelationId()` (UUID v4)

- `Gepetto/system/ui/js/services/router-client.js`
  - `listModels()` → GET /api/models
  - `health()` → GET /api/health
  - `chat(engine, message, stream, correlationId)` → POST /api/chat

- `Gepetto/system/ui/js/main.js` (minimal bootstrap stub)

**Files modified:**
- `index.html`
  - Removed hardcoded `API_BASE`
  - Added script load order: config.js → api-client.js → router-client.js → main.js
  - All `fetch()` calls removed

**Key results:**
- No hardcoded URLs in UI
- Correlation ID tracking for all requests
- Clean separation: Config → Base Client → Service Client
- Ready for multiple services (Access Service next)

**Commits:**
- `feat(ui): config externalization with runtime baseUrl`
- `feat(ui): router client with correlation ID support`

---

### WP-C: Access Service Ops Endpoints (✅ 2025-12-29)

**What was done:**
- **Backend only** (no UI changes in WP-C)
- Access Service HTTP adapter extended with Ops endpoints
- Security gates: visibility filtering, authorization checks, actor≠actor enforcement
- Server-side filtering by `ops.visible_client_ids`
- Comprehensive audit logging (all outcomes: 404, 403, success, error)

**Backend files modified:**
- `Gepetto/services/access/adapters/http_adapter.py`
  - **GET /ops/pending** (list with server-side filtering)
    - Query params: `limit` (default 50)
    - Returns: `{status, requests: [{request_id, action, path, client_id, created_at, correlation_id}]}`
    - Filters by `ops.visible_client_ids` from config
  
  - **GET /ops/pending/{request_id}** (detail)
    - Returns: Full request metadata including `normalized_path`, `client_ip`, `payload_hash`, `target_pre_hash`, `expires_at`
    - 404 if not found or not visible
  
  - **POST /ops/pending/{request_id}/approve**
    - Security: Only clients in `ops.approve_client_ids` allowed
    - Returns: `{status: "executed", request_id, correlation_id, executed_at}`
    - Audit: ALL outcomes logged
  
  - **POST /ops/pending/{request_id}/reject**
    - Security: Same as approve
    - Returns: `{status: "rejected", request_id, correlation_id, rejected_at}`
    - Audit: ALL outcomes logged

- `Gepetto/services/access/config/service.yaml`
  ```yaml
  http:
    ops:
      enabled: true
      visible_client_ids:
        - "gepetto_ui"
        - "claude_desktop"
        - "chatgpt_desktop"
      approve_client_ids:
        - "gepetto_ui"  # Only UI can approve in Tranche A
  ```

**Tests:**
- Phase 1: 5 new tests (read endpoints) → 16 total passing
- Phase 2: 12 new tests (action endpoints) → 28 total passing
- Coverage: Visibility, authorization, actor≠actor, audit outcomes

**Backend endpoints available:**
- ✅ GET /ops/pending
- ✅ GET /ops/pending/{id}
- ✅ POST /ops/pending/{id}/approve
- ✅ POST /ops/pending/{id}/reject
- ✅ POST /fs/read_preview (from earlier WP-C Phase 1)

**UI changes:** NONE (WP-C was backend-only, UI integration is WP-D Paket 3)

**Commits:**
- `test(access): add ops endpoint fixtures`
- `feat(access): ops read endpoints with server-side filtering`
- `feat(access): ops action endpoints with security gates`

---

## 1.3 Current State (Before WP-D Implementation)

### UI Files (exist, created by WP-A/B):

```
Gepetto/system/ui/
├── config.js                    # clientId, router baseUrl (WP-B)
├── index.html                   # 617 lines monolith (WP-A, modified in WP-B)
├── Gepetto.ico                  # 285KB favicon (WP-A)
├── js/
│   ├── main.js                  # Bootstrap stub (WP-B)
│   └── services/
│       ├── api-client.js        # Base class with correlation ID (WP-B)
│       └── router-client.js     # 3 methods: listModels, health, chat (WP-B)
└── docs/
    ├── IST-Analysis.md          # Complete IST documentation (WP-A)
    └── Layout-Approval-Contract.md  # v1.2.0 (WP-A)
```

**Import order in index.html (WP-B established):**
1. `config.js`
2. `js/services/api-client.js`
3. `js/services/router-client.js`
4. `js/main.js`

### Backend Endpoints (ready for UI integration):

**Access Service (192.168.50.5:8100):**
- ✅ GET /ops/pending (list, server-filtered)
- ✅ GET /ops/pending/{id} (detail)
- ✅ POST /ops/pending/{id}/approve
- ✅ POST /ops/pending/{id}/reject
- ✅ POST /fs/read_preview (Body: {client_id, path, lines})
- ✅ GET /health
- ✅ Static UI serving at `/ui/` (same-origin)

**Router Service (spark-509a.local:8000):**
- ✅ GET /api/models
- ✅ GET /api/health
- ✅ POST /api/chat

### What's Missing (WP-D builds):

**UI-side:**
- ❌ `config.js`: Access Service baseUrl (Paket 1)
- ❌ `js/services/service-registry.js` (Paket 1)
- ❌ `js/services/access-client.js` (Paket 1)
- ❌ `js/ui/service-hub.js` (Paket 1)
- ❌ Panel architecture (Paket 1-4)
- ❌ Chat as plugin (Paket 2)
- ❌ Pending Panel (Paket 3)
- ❌ Badge integration (Paket 4)
- ❌ Folder structure: `js/panels/`, `css/panels/` (Paket 1)

**No backend work in WP-D** (all endpoints ready from WP-C)

---

## 1.4 Architecture Decisions (Key Points)

**From Layout-Approval-Contract v1.2.0:**

1. **Same-Origin Deployment**
   - UI served by Access Service at `/ui/` → No CORS complexity
   - Base URL: `http://192.168.50.5:8100/ui/`

2. **HYBRID Approach** (not minimal, not full infrastructure)
   - ServiceHub (80-120 lines): Panel management, tab switching
   - Service Registry (30-60 lines): Config wrapper for baseUrls
   - **NO Badge Manager**: Badge updates directly in PendingPanel (single source of truth)

3. **Two Services, Two Clients**
   - **Chat Panel**: Uses `RouterClient` → `services.router.baseUrl`
   - **Pending Panel**: Uses `AccessClient` → `services.access.baseUrl`

4. **Error Handling: HTTP Status FIRST**
   - Check `response.status` before reading body
   - Normalized response pattern:
     ```javascript
     // Success: { ok: true, data: {...} }
     // Error: { ok: false, httpStatus: 404, message: "...", body: {...} }
     ```

5. **Badge = View on Server Truth**
   - Badge count comes ONLY from `GET /ops/pending` response
   - Updates: Panel activate, after approve/reject
   - "Fresh enough" strategy: Refresh if >10s old, no continuous polling

6. **Security Gates (Backend)**
   - Visibility: Only requests from `ops.visible_client_ids` shown
   - Authorization: Only `ops.approve_client_ids` can approve/reject
   - Actor≠Actor: Requesting client ≠ Approving client (enforced by client_id)

---

## 1.5 Status Tracker

| WP | Scope | Status | Date |
|----|-------|--------|------|
| **WP-A** | UI Migration + IST-Analyse | ✅ **COMPLETE** | 2025-12-15 |
| **WP-B** | Config Externalization + Router Client | ✅ **COMPLETE** | 2025-12-29 |
| **WP-C** | Access Service Ops Endpoints (Backend) | ✅ **COMPLETE** | 2025-12-29 |
| **WP-D** | Chat + Pending Panels (UI) | 🟡 **IN PROGRESS** | 2025-12-29 |

**WP-D Breakdown:**
- [ ] **Paket 1: Foundation** (45min) → **NEXT**
- [ ] **Paket 2: Chat Refactor** (90min)
- [ ] **Paket 3: Pending Panel** (120min)
- [ ] **Paket 4: Badge + Cleanup** (60min)

---

## 1.6 Scope

### In WP-D (This Implementation):

**Must Have:**
- ✅ Chat Panel as plugin (not monolith)
- ✅ Pending Panel with full approval workflow (list, detail, approve, reject)
- ✅ File preview in Pending (with fallback to "copy path")
- ✅ Error handling (404, 403, 5xx, network)
- ✅ Badge "fresh enough" strategy
- ✅ Remove presets from Chat
- ✅ Panel architecture (ServiceHub, Panel Interface)

### NOT in WP-D:

**Deferred to later phases:**
- ❌ Workspace Panel (file browser)
- ❌ Audit Panel (log viewer)
- ❌ Session Read Approvals UI (CLI/MCP only for now)
- ❌ Git Service integration (Phase 2.5, after WP-D)
- ❌ Batch approve
- ❌ Diff view inline
- ❌ Automatic approvals
- ❌ Command palette

---

# Part 2: Implementation Details

---

## 2.1 Paket 1: Foundation (45min)

**Status:** [ ] Not Started → **NEXT**

### ChatGPT's Prompt (Verbatim):

```
Goal: Build the minimal infrastructure we need for WP-D without overengineering. 
Hard limits apply.

Non-negotiable constraints:

1. ServiceHub must stay tiny (target 80–120 lines).
   Allowed responsibilities:
   - registerPanel(panel)
   - switchTo(panelId)
   - render active panel into a single content container
   - call panel.init() once, panel.activate()/deactivate() on tab switch
   
   Not allowed:
   - routing, nested layouts, global stores, event bus, plugin loaders

2. ServiceRegistry is only a config wrapper (target 30–60 lines).
   Allowed:
   - return baseUrls from config.js
   Optional:
   - health checks thin wrapper
   
   Not allowed:
   - caching, retries, complex DI, state

3. No BadgeManager in this package. Badge updates will live in PendingPanel 
   later (server response is the truth).

4. No UI feature work yet (no chat refactor, no pending panel UI). 
   Only the foundation files + wiring + smoke.

Deliverables (exact):

A) config.js update
   Extend config.js to include Access Service baseUrl.
   Example shape (adapt to current config style):
   
   window.GEPETTO_CONFIG = {
     services: {
       router: { baseUrl: "http://..." },
       access: { baseUrl: "http://..." }
     }
   };

B) Create js/services/service-registry.js
   Purpose: single place to read baseUrls. Nothing else.
   Must export something like:
   - ServiceRegistry.getRouterBaseUrl()
   - ServiceRegistry.getAccessBaseUrl()
   Optional:
   - ServiceRegistry.healthRouter() calls RouterClient.health()
   - ServiceRegistry.healthAccess() calls AccessClient.health() (if exists; 
     otherwise skip)
   Keep it tiny.

C) Create js/services/access-client.js
   Extend existing api-client.js pattern.
   Implement only the methods we need for PendingPanel later:
   - listPending(limit=50) -> GET /ops/pending?limit=...
   - getPending(requestId) -> GET /ops/pending/{id}
   - approvePending(requestId) -> POST /ops/pending/{id}/approve
   - rejectPending(requestId) -> POST /ops/pending/{id}/reject
   - readPreview(path, lines=50) -> POST /fs/read_preview (Body: {client_id, path, lines})
   
   Rules:
   - use ServiceRegistry.getAccessBaseUrl()
   - no caching
   - return normalized response: { ok: true/false, data/httpStatus/message/body }

D) Create minimal UI skeleton for panels
   Create folder structure (if not already):
   - js/ui/
   - js/panels/
   - css/panels/
   
   Create two stub panels (no functionality yet):
   - js/panels/chat-panel.js (render "Chat panel stub")
   - js/panels/pending-panel.js (render "Pending panel stub")
   
   Each panel must implement:
   - id, title
   - init(), activate(), deactivate(), render()

E) Create js/ui/service-hub.js
   Minimal ServiceHub:
   - Keeps panelsById
   - Renders tabs into an existing tabs container
   - Renders active panel into an existing content container
   - Calls lifecycle hooks properly
   - MUST have: getPanel(panelId) method (returns panel or null)
   
   Assume index.html provides:
   - <div id="service-tabs"></div>
   - <div id="service-content"></div>

F) index.html wiring (minimal)
   Update HTML to include:
   - tabs container + content container if missing
   - script include order (strict):
     1. config.js
     2. api-client.js
     3. router-client.js
     4. access-client.js
     5. service-registry.js
     6. service-hub.js
     7. chat-panel.js
     8. pending-panel.js
     9. main.js (bootstrap)

G) main.js bootstrap
   In js/main.js:
   - instantiate ServiceHub
   - register ChatPanel + PendingPanel
   - default switch to Chat
   
   Expose window.serviceHub for debugging.

Smoke test (must pass):
- no console errors
- tabs render: Chat, Pending
- switching works
- content area shows stub panel text
- ServiceRegistry.getAccessBaseUrl() returns expected value

Output required from you (Claude):
1. List of files created/edited with paths
2. Short note if any existing file names differ from my assumptions 
   (then adapt without redesign)
3. Confirm approximate line counts:
   - ServiceHub: <=120
   - ServiceRegistry: <=60

Reminder: Don't "improve" architecture. Implement exactly this foundation. 
No extra abstractions.
```

### Corrections Applied:

1. **AccessClient readPreview endpoint:**
   - NOT `GET /read/preview?path=...&lines=...`
   - USE `POST /fs/read_preview` with Body: `{client_id, path, lines}`
   - Reason: Matches Access Service API contract from WP-C

2. **ServiceHub MUST have getPanel() method:**
   - `getPanel(panelId)` returns panel object or null
   - Used by ChatPanel for pending shortcut safety check
   - Prevents ServiceHub internals leak (don't access `panels` Map directly)

3. **Response normalization in AccessClient:**
   - All methods must return: `{ ok: true, data }` or `{ ok: false, httpStatus, message, body }`
   - Network errors: `{ ok: false, httpStatus: 0, message: "Access Service unavailable", body: null }`
   - Consistent with error handling contract (HTTP status first)

### Files Created:

- `Gepetto/system/ui/config.js` (EXTEND with access baseUrl)
- `Gepetto/system/ui/js/services/service-registry.js` (30-60 lines)
- `Gepetto/system/ui/js/services/access-client.js` (~150 lines, 5 methods)
- `Gepetto/system/ui/js/ui/service-hub.js` (80-120 lines, with getPanel())
- `Gepetto/system/ui/js/panels/chat-panel.js` (stub ~30 lines)
- `Gepetto/system/ui/js/panels/pending-panel.js` (stub ~30 lines)
- `Gepetto/system/ui/css/panels/` (folder, empty for now)

### Files Modified:

- `Gepetto/system/ui/index.html` (script load order, tabs/content containers)
- `Gepetto/system/ui/js/main.js` (bootstrap logic)

### Import Order (index.html - STRICT):

```html
<!-- Config MUST be first -->
<script src="config.js"></script>

<!-- Base services -->
<script src="js/services/api-client.js"></script>
<script src="js/services/router-client.js"></script>
<script src="js/services/access-client.js"></script>
<script src="js/services/service-registry.js"></script>

<!-- UI infrastructure -->
<script src="js/ui/service-hub.js"></script>

<!-- Panels -->
<script src="js/panels/chat-panel.js"></script>
<script src="js/panels/pending-panel.js"></script>

<!-- Bootstrap -->
<script src="js/main.js"></script>
```

### Smoke Test Checklist:

- [ ] No console errors on page load
- [ ] ServiceRegistry.getAccessBaseUrl() returns `"http://192.168.50.5:8100"`
- [ ] ServiceRegistry.getRouterBaseUrl() returns `"http://spark-509a.local:8000"`
- [ ] Tabs render: "Chat" and "Pending"
- [ ] Clicking tabs switches content area
- [ ] Content area shows stub text: "Chat panel stub" / "Pending panel stub"
- [ ] `window.serviceHub` accessible in console
- [ ] `window.serviceHub.getPanel('chat')` returns panel object
- [ ] `window.serviceHub.getPanel('nonexistent')` returns null

### Commit:

```bash
git add Gepetto/system/ui/
git commit -m "chore(ui): add access client + ui folder scaffolding

- Add access baseUrl to config.js
- Create AccessClient with 5 ops methods (normalized responses)
- Create ServiceRegistry (config wrapper, 30-60 lines)
- Create ServiceHub with panel lifecycle (80-120 lines, includes getPanel())
- Add stub panels for Chat and Pending
- Update index.html with script load order and containers
- Update main.js with bootstrap logic

Smoke tested: tabs render, switching works, no console errors"
```

---

## 2.2 Paket 2: Chat Panel Refactor (90min)

**Status:** [ ] Not Started

### ChatGPT's Prompt (Verbatim):

```
Goal: Chat läuft als Panel-Plugin: js/panels/chat-panel.js

Zielzustand (Definition, nicht Wunschdenken):
- Chat läuft als Panel-Plugin: js/panels/chat-panel.js
- Keine direkten fetch() mehr im Chat, nur noch RouterClient
- Presets sind komplett entfernt
- Inline-Chat-Code aus index.html ist weg oder totgelegt
- CSS ist ausgelagert: css/panels/chat.css
- Service Hub kann zwischen Panels wechseln, Chat hängt sich korrekt ein/aus 
  (keine Event-Leaks)

In Paket 2 NICHT anfassen:
- Pending Panel (kommt Paket 3)
- Badge Logik (kommt Paket 3)
- Audit/Workspace Panels (später)

In Paket 2 MUSS funktionieren:
- Model Dropdown lädt Models vom Router
- Send, Enter/Shift+Enter
- Message bubbles + Token/Time
- Copy pro Message
- Error handling (Router down)

Dateien und Orte (konkret):

Neue Datei:
- Gepetto/system/ui/js/panels/chat-panel.js

Neue CSS-Datei:
- Gepetto/system/ui/css/panels/chat.css

Änderungen:
- Gepetto/system/ui/index.html
  - Presets raus
  - Chat-HTML/Inline-Scripts raus (oder minimaler Bootstrap übrig)
- Gepetto/system/ui/js/ui/service-hub.js
  - ChatPanel registrieren (wenn nicht schon in Paket 1)
- Gepetto/system/ui/js/main.js
  - initiale Panel-Init + default panel = chat

ChatPanel Contract (muss Claude exakt einhalten):

Panel Interface:
ChatPanel braucht mindestens:
- id
- title
- init()
- activate()
- deactivate()
- render()

Rendering IDs (fix, nicht kreativ werden):
Im HTML von render() müssen diese IDs existieren:
- chat-model-selector
- chat-new-chat
- chat-pending-shortcut (click macht erstmal nur switchToPanel('pending'), 
  auch wenn Pending noch nicht existiert)
- chat-messages
- chat-input
- chat-send

RouterClient Nutzung (kein Backdoor):
Claude soll im ChatPanel nur das nutzen:
- this.routerClient.listModels()
- this.routerClient.chat(modelId, messages, { correlation_id })
- optional: this.routerClient.health()

Kein fetch im Panel. Punkt.

Presets entfernen (richtig entfernen, nicht verstecken):
- Preset Buttons aus dem DOM löschen (nicht nur display:none)
- Preset Logik in JS löschen (nicht kommentieren)
- Falls Presets bisher "schnelle Prompts" waren: weg. Ihr ersetzt das später 
  durch Command/Approval Workflows.

Event Handling (Leak-frei):
Claude soll:
- beim activate() Event Listener setzen
- beim deactivate() ALLE Listener entfernen

Wichtig: Bound Functions speichern, sonst bekommt er sie nie sauber entfernt.

Beispiel:
- this.boundSendHandler = this.handleSend.bind(this)
- und dann removeEventListener mit exakt derselben Referenz

Message History Verhalten (einfach, zuverlässig):
- this.messages = [] ist die lokale History
- New Chat Button:
  - this.messages = []
  - chat-messages leeren
  - kein Server Call
- Beim Send:
  - User message pushen
  - UI rendern
  - Loading Bubble rendern
  - RouterClient.chat() call
  - Loading entfernen
  - Assistant message pushen + rendern

Token/Time Anzeige (so wie vorher):
Claude soll:
- duration messen (ms)
- tokens aus response.usage?.total_tokens wenn vorhanden
- unter Assistant Message als Footer anzeigen:
  - X tokens • Ys • modelId
  
Wenn tokens nicht da: nur duration + model.

Error Handling (nicht peinlich):
Nicht alert() für alles, bitte.

Minimum:
- Fehler als System-Message in den Chat streamen (z.B. role=system)
- z.B. "Router unreachable" oder "Chat failed: ..."

Alert nur als fallback, wenn UI kaputt ist.

CSS Extraction (namespaced):
In chat.css alles unter:
- #chat-panel oder .chat-panel

Keine globalen #messages Regeln mehr.

Wenn Claude CSS nicht sauber migriert, gibt es später Chaos mit Pending Panel.

Manuelle Tests für Paket 2 (muss Claude am Ende liefern):
Claude soll nach Umsetzung eine kurze Checkliste abarbeiten:

1. UI lädt ohne Console Errors
2. Chat Tab sichtbar, aktiviert
3. Model Dropdown füllt sich
4. Enter sendet, Shift+Enter newline
5. Message bubbles rendern
6. Copy Button kopiert
7. Token/Time erscheint nach Response
8. Router offline: Fehler wird in Chat angezeigt (keine Silent Failure)
9. Panel Switch weg und zurück: keine doppelten Sends (Listener-Leak Test)

Commit-Grenze (Paket 2 = ein Commit):
Ein Commit nach erfolgreichem Browser-Test:

Dateien in Commit:
- index.html
- js/panels/chat-panel.js
- css/panels/chat.css
- ggf. js/ui/service-hub.js
- ggf. js/main.js

Commit Message Vorschlag:
feat(ui): refactor chat into panel plugin

- Move chat logic from index.html to js/panels/chat-panel.js
- Use RouterClient for all router calls (no direct fetch)
- Remove presets and legacy inline chat code
- Extract chat styles to css/panels/chat.css
- Ensure activate/deactivate attach/detach handlers cleanly

Eine Sache noch (damit Paket 3 nicht weh tut):
In Chat Header schon den Pending Shortcut Button rendern:
- Klick ruft window.serviceHub.switchToPanel('pending')
- Wenn Pending Panel noch nicht registriert ist: freundlich loggen oder 
  system message "Pending panel not available yet".

So bleibt der Layout-Contract stabil.
```

### Corrections Applied:

1. **Error Handling: System-Bubble WITHOUT LLM History**
   ```javascript
   // CORRECT: appendMessage('system', ...) 
   // but DO NOT push to this.messages[]
   appendMessage('system', errorText, { isError: true });
   
   // this.messages = only user + assistant for LLM context
   // System/Error bubbles = UI-only, not sent to model
   ```
   - CSS: `.message-system` and `.is-error` classes
   - Reason: System messages in LLM history cause weird model responses

2. **Pending Shortcut Safety: Use serviceHub.getPanel()**
   ```javascript
   handlePendingShortcut() {
     const pendingPanel = window.serviceHub.getPanel('pending');
     if (!pendingPanel) {
       console.log('[ChatPanel] Pending panel not yet available');
       return; // Silent for Paket 2, works in Paket 3
     }
     window.serviceHub.switchToPanel('pending');
   }
   ```
   - Reason: Don't leak ServiceHub internals, use public API

3. **Model-Dropdown Optgroups: Only if Backend Provides 'available' Field**
   ```javascript
   // IF listModels() response has 'available' and 'primary' fields:
   listModels() {
     const response = await this.routerClient.listModels();
     // Group by: primary=true+available=true, primary=false+available=true, 
     // available=false
     // Use <optgroup> labels: "Primary", "Other", "Unavailable"
   }
   
   // IF listModels() does NOT have those fields:
   // Simple list, no grouping
   ```
   - Reason: Don't invent status in UI that backend doesn't know

4. **Enter Handling: Use 'keydown' (not 'keypress')**
   ```javascript
   // CORRECT:
   chatInput.addEventListener('keydown', (event) => {
     if (event.key === 'Enter' && !event.shiftKey) {
       event.preventDefault();
       this.handleSend();
     }
   });
   
   // NOT 'keypress' (less reliable for Enter/Shift+Enter)
   ```
   - Reason: `keydown` is more reliable for textarea Enter detection

### Files Created:

- `Gepetto/system/ui/js/panels/chat-panel.js` (~350-400 lines)
- `Gepetto/system/ui/css/panels/chat.css` (~150-200 lines)

### Files Modified:

- `Gepetto/system/ui/index.html` (remove inline chat, presets, old CSS)
- `Gepetto/system/ui/js/main.js` (if registration needs adjustment)

### Smoke Test Checklist:

- [ ] No console errors on page load
- [ ] Chat tab visible and active by default
- [ ] Model dropdown populates from `/api/models`
- [ ] Optgroups (Primary/Other/Unavailable) render correctly (if backend provides fields)
- [ ] Enter key sends message, Shift+Enter creates newline
- [ ] Message bubbles render (user left, assistant right)
- [ ] Copy button copies assistant message
- [ ] Token/Time/Model display appears after response
- [ ] Router offline: System-Bubble shows "Router unreachable" (no silent failure)
- [ ] Switch to Pending tab and back: No duplicate sends (listener leak test)
- [ ] Pending Shortcut button renders (doesn't error if Pending not ready)
- [ ] New Chat button clears history and UI

### Commit:

```bash
git add Gepetto/system/ui/
git commit -m "feat(ui): refactor chat into panel plugin

- Move chat logic from index.html to js/panels/chat-panel.js
- Use RouterClient for all router calls (no direct fetch)
- Remove presets and legacy inline chat code
- Extract chat styles to css/panels/chat.css
- Ensure activate/deactivate attach/detach handlers cleanly
- System-Bubble for errors (not in LLM history)
- Pending shortcut with safety check via getPanel()
- Enter=send via keydown (not keypress)

Smoke tested: model dropdown, send, copy, error handling, no listener leaks"
```

---

## 2.3 Paket 3: Pending Panel (120min)

**Status:** [ ] Not Started

### ChatGPT's Prompt:

*[To be added when ChatGPT provides Paket 3 prompt, or continue with structure below]*

### Implementation Structure (Preliminary):

**Goal:** Complete approval workflow with list + detail + actions

**Files to Create:**
- `js/panels/pending-panel.js` (~500-600 lines)
- `css/panels/pending.css` (~200 lines)

**AccessClient Methods (already in Paket 1):**
- `listPending(limit)` → GET /ops/pending
- `getPending(requestId)` → GET /ops/pending/{id}
- `approvePending(requestId)` → POST /ops/pending/{id}/approve
- `rejectPending(requestId)` → POST /ops/pending/{id}/reject
- `readPreview(path, lines)` → POST /fs/read_preview

**Layout:**
- Side-by-side: List (left) + Detail (right)
- Detail shows: All metadata + Action buttons
- Action buttons: [📄 Open target file] [📋 Copy path] [✅ Approve] [❌ Reject]

**Badge Update Logic:**
```javascript
async refreshPendingList() {
  const response = await this.accessClient.listPending();
  this.pendingRequests = response.data.requests;
  
  // Badge update HERE (single source of truth)
  this.updateAllBadges(this.pendingRequests.length);
}

updateAllBadges(count) {
  // Global badge in top bar
  document.querySelector('.global-pending-badge').textContent = count;
  
  // Pending tab badge
  document.querySelector('.pending-tab-badge').textContent = 
    count > 0 ? `(${count})` : '';
  
  // Chat panel pending shortcut badge (if exists)
  document.querySelector('#chat-pending-shortcut .badge')?.
    setAttribute('textContent', count);
}
```

**Error Handling:**
- HTTP 404 → "Request no longer available"
- HTTP 403 → "Not authorized to access this request"
- HTTP 500+ → "Access Service error: [message]"
- Network → "Access Service unavailable"

**File Preview:**
- Try `readPreview(path, 50)` → Show in modal (50 lines truncated)
- If 403/404 → Fallback to "Copy path" only
- Preview is nice-to-have, approve/reject must work regardless

**Double-Click Protection:**
```javascript
async approveRequest(requestId) {
  if (this.isSubmitting) return; // Guard
  
  this.isSubmitting = true;
  // Disable buttons
  
  try {
    const response = await this.accessClient.approvePending(requestId);
    // Handle response
  } finally {
    this.isSubmitting = false;
    // Re-enable buttons
  }
}
```

### Smoke Test (Preliminary):

- [ ] Pending list loads from `/ops/pending`
- [ ] Click request → Detail view loads
- [ ] All metadata visible (request_id, action, path, client_id, hashes, etc.)
- [ ] "Open target file" → Modal with 50-line preview (or error + copy fallback)
- [ ] "Copy path" → Path copied to clipboard
- [ ] "Approve" → Request executed, list refreshes, badge updates
- [ ] "Reject" → Request rejected, list refreshes, badge updates
- [ ] 404 on detail → Error message, list refreshes
- [ ] 403 on approve → "Not authorized" message
- [ ] Double-click approve → Only one request sent

### Commit (Preliminary):

```bash
git commit -m "feat(ui): add pending panel with approve/reject workflow

- Create PendingPanel with list + detail layout
- Implement approve/reject with double-click protection
- File preview with 50-line truncation + fallback
- Badge updates in refreshPendingList (single source of truth)
- Error handling: 404/403/5xx/network
- All smoke tests passing"
```

---

## 2.4 Paket 4: Badge + Cleanup (60min)

**Status:** [ ] Not Started

### Implementation Structure (Preliminary):

**Goal:** Clean up legacy code, finalize badge strategy

**Tasks:**

1. **Badge Strategy Finalization**
   - Verify badge updates only from `PendingPanel.refreshPendingList()`
   - Implement "fresh enough" check (refresh if >10s old)
   - Optional: Auto-refresh when Pending panel activated

2. **CSS Cleanup**
   - Ensure all chat styles in `css/panels/chat.css`
   - Ensure all pending styles in `css/panels/pending.css`
   - No global style conflicts
   - Remove unused CSS from `index.html`

3. **index.html Cleanup**
   - Remove ALL inline chat code (if any remains)
   - Remove ALL old preset-related HTML
   - Remove unused inline styles
   - Verify script load order is correct
   - Add top bar with global pending badge

4. **Documentation**
   - Update `docs/IST-Analysis.md` with post-WP-D state
   - Optional: Create `docs/Panel-Interface.md` (guide for future panels)

### Files Modified:

- `index.html` (cleanup)
- `css/panels/chat.css` (finalize)
- `css/panels/pending.css` (finalize)
- `docs/IST-Analysis.md` (update)

### Smoke Test (Preliminary):

- [ ] No inline styles in HTML
- [ ] No inline scripts in HTML (except script tags for imports)
- [ ] CSS namespaced properly (no conflicts between panels)
- [ ] Badge updates correctly on all triggers
- [ ] "Fresh enough" strategy works (no over-polling)
- [ ] Documentation reflects new state

### Commit (Preliminary):

```bash
git commit -m "chore(ui): integrate pending badge + cleanup legacy code

- Remove all inline chat code from index.html
- Remove preset-related HTML and styles
- Finalize CSS extraction to css/panels/
- Badge 'fresh enough' strategy (no continuous polling)
- Update IST-Analysis.md with post-WP-D architecture

WP-D complete: Chat + Pending panels operational"
```

---

# Part 3: Reference & Validation

---

## 3.1 API Contracts (Quick Reference)

### Access Service (192.168.50.5:8100)

**List Pending:**
```
GET /ops/pending?limit=50
Response: {
  status: "success",
  requests: [{
    request_id, action, path, client_id, reason, 
    created_at, correlation_id
  }]
}
```

**Get Pending Detail:**
```
GET /ops/pending/{request_id}
Response: {
  status: "success",
  request: {
    request_id, action, path, normalized_path,
    client_id, client_ip, reason,
    created_at, expires_at,
    payload_hash, target_pre_hash,
    correlation_id
  }
}
```

**Approve:**
```
POST /ops/pending/{request_id}/approve
Response: {
  status: "executed",
  request_id,
  correlation_id,
  executed_at
}
```

**Reject:**
```
POST /ops/pending/{request_id}/reject
Response: {
  status: "rejected",
  request_id,
  correlation_id,
  rejected_at
}
```

**Read Preview:**
```
POST /fs/read_preview
Body: { client_id, path, lines }
Response: {
  status: "success",
  path,
  content,
  lines_returned
}
```

### Router Service (spark-509a.local:8000)

**List Models:**
```
GET /api/models
Response: {
  engines: [{
    id, display_name, primary, available
  }]
}
```

**Chat:**
```
POST /api/chat
Body: { engine, message, stream }
Response: {
  content,
  engine_used,
  timing: { latency_ms, first_token_ms },
  tokens: { total_tokens }
}
```

---

## 3.2 Error Handling Contract

**All UI error handling MUST follow this pattern:**

1. **Check HTTP status FIRST** (before reading body)
2. **Use normalized response pattern:**
   ```javascript
   // Success
   { ok: true, data: {...} }
   
   // Client Error (4xx)
   { ok: false, httpStatus: 404, message: "...", body: {...} }
   
   // Server Error (5xx)
   { ok: false, httpStatus: 500, message: "...", body: {...} }
   
   // Network Error
   { ok: false, httpStatus: 0, message: "unavailable", body: null }
   ```

3. **Map to user-friendly messages:**
   - 404 → "Request no longer available"
   - 403 → "Not authorized to access this request"
   - 5xx → "Access Service error: [message]"
   - 0 → "Access Service unavailable"

4. **No silent failures** - always show error to user (system bubble or banner)

---

## 3.3 Definition of Done (WP-D Complete)

**All 14 Acceptance Criteria must pass:**

| # | Criterion | Validation Method |
|---|-----------|-------------------|
| 1 | UI reachable via Access Service | `http://192.168.50.5:8100/ui/` loads |
| 2 | Service Hub shows all tabs | Visual: Chat, Pending, Settings visible |
| 3 | Health status for Router + Access | Green badges when services running |
| 4 | Chat functions | Send message to Qwen → get response |
| 5 | Workspace: List functions | *N/A for WP-D (Workspace not in scope)* |
| 6 | Workspace: Read functions | *N/A for WP-D* |
| 7 | Workspace: Write creates Pending | *N/A for WP-D* |
| 8 | Pending Center shows requests | List loads, request clickable |
| 9 | UI Approve functions | Request executed, audit entry, badge updates |
| 10 | UI Reject functions | Request rejected, audit entry, badge updates |
| 11 | Audit shows events | *Deferred to later (Audit Panel not in WP-D)* |
| 12 | MCP Claude Read works | Preview file via Claude Tool |
| 13 | MCP Claude Write creates Pending | Pending appears in UI |
| 14 | UI Approve affects MCP Pending | Executed + Audit Entry |

**WP-D Specific (replacing criteria 5-7, 11):**

| # | Criterion | Validation Method |
|---|-----------|-------------------|
| 5 | Chat: Model dropdown works | Dropdown populates from Router |
| 6 | Chat: Send/Copy/Token display | Full message flow works |
| 7 | Chat: Error handling | Router offline → System-Bubble |
| 11 | Badge updates correctly | After refresh, approve, reject |

---

## 3.4 Change History

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| v2.0.0 | 2025-12-29 | Claude | Refactored V1 into implementation guide with completed WP context |
| v1.2.0 | 2025-12-29 | Claude | Contract-aligned corrections (ChatGPT supervised) |
| v1.1.0 | 2025-12-29 | Claude | Corrected endpoints, error handling, badge strategy |
| v1.0.0 | 2025-12-29 | Claude + ChatGPT + Mirko | Initial complete spec |

---

## 3.5 Known Limitations (Tranche A)

| Limitation | Description | Planned Solution |
|------------|-------------|------------------|
| No dynamic config | UI can't query visible_client_ids at runtime | Tranche B: GET /ops/config |
| No payload preview | Pending shows metadata only, not content | Tranche C: Optional with redaction |
| Approve only by client_id | No dedicated operator role | Tranche C: operator client type |
| Single-origin only | UI must be served by Access Service | Future: CORS config for separate deploy |
| Config restart needed | service.yaml changes require restart | Tranche C: Hot-reload option |

---

**Maintainer:** Mirko Kubin  
**Last Updated:** 2025-12-29  
**Status:** Ready for Implementation (V2 Complete)

---

## Quick Start for Chat Interruptions

**If chat breaks during WP-D:**

1. Load this document: `D:\ai\workspace\Phase2.6_WP-D_V2.md`
2. Check Status Tracker (Section 1.5) for current Paket
3. Go to relevant Paket section (2.1-2.4)
4. Follow ChatGPT's Prompt + Corrections Applied
5. Use File Lists and Smoke Tests for validation
6. Commit with provided message

**Everything you need is in Part 2 (Implementation Details).**
