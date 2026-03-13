# IST-Analysis: Gepetto Local Console UI

**Date:** 2025-12-15  
**Scope:** WP-2.6.1-A (UI Migration + IST-Analyse)  
**Analyst:** Claude (under Pin-Reminder discipline)  
**Status:** Complete

---

## 1. Scope

This analysis documents the **current state** of the Gepetto Local Console UI as copied from `spark/ui/` to `Gepetto/system/ui/`. No modifications were made during this analysis.

**Purpose:** Understand reality before changing it (WP-A mandate).

---

## 2. Folder & File Inventory

```
Gepetto/system/ui/
├── Gepetto.ico (285,596 bytes)
└── index.html (17,758 bytes)
```

**Total:** 2 files  
**Architecture:** Single-Page Application (SPA)

---

## 3. Entry Points & Load Order

### 3.1 Entry Point
- **File:** `index.html`
- **Purpose:** Complete UI in single file

### 3.2 Asset Loading
- **Stylesheets:** Inline `<style>` (lines 7-286)
- **Scripts:** Inline `<script>` (lines 441-617)
- **Icon:** `Gepetto.ico` (referenced in browser tab, not in HTML)

### 3.3 External Dependencies
**None.** No external CSS, JS, or CDN dependencies.

---

## 4. Runtime Assumptions

### 4.1 Hardcoded URLs and Ports

| Location | Value | Purpose |
|----------|-------|---------|
| **Line 443** | `const API_BASE = 'http://spark-509a.local:8000';` | Router API endpoint |

**🔴 CRITICAL:** This is a Spark-only assumption. UI will not work against Access Service without modification.

### 4.2 API Endpoints Called

| Endpoint | Method | Purpose | Line |
|----------|--------|---------|------|
| `/api/models` | GET | Load available models/engines | 457 |
| `/api/health` | GET | Health check (30s interval) | 500 |
| `/api/chat` | POST | Send message to LLM | 597 |

**Request Body (`/api/chat`):**
```json
{
  "engine": "string",      // Model ID or preset name
  "message": "string",     // User prompt
  "stream": false          // Hardcoded to false
}
```

**Response Format:**
```json
{
  "content": "string",          // LLM response
  "engine_used": "string",      // Actual engine (if fallback occurred)
  "timing": {
    "latency_ms": number,
    "first_token_ms": number
  },
  "tokens": {
    "total_tokens": number
  }
}
```

### 4.3 Hardcoded Paths
**None found.** No filesystem paths referenced.

### 4.4 Global State / Config

| Variable | Type | Location | Purpose |
|----------|------|----------|---------|
| `API_BASE` | const | Line 443 | Router URL |
| `isLoading` | let | Line 446 | Request in-flight flag |
| `currentPreset` | let | Line 447 | Active preset button |

**DOM State:**
- `#engineSelect` - Selected model
- `#promptInput` - User message
- `#chatContainer` - Message history (innerHTML)

**LocalStorage:** Not used.

---

## 5. Views / Panels (IST)

### 5.1 UI Structure

```
┌─────────────────────────────────────────────┐
│ Header: Logo + Status Indicator             │
├─────────────────────────────────────────────┤
│ Controls:                                   │
│ - Engine Dropdown (Primary/Other/Unavail)  │
│ - Preset Buttons (5x)                       │
├─────────────────────────────────────────────┤
│ Chat Container:                             │
│ - Message history (user/assistant)          │
│ - Telemetry (time, tokens, engine)         │
│ - Copy button (per assistant message)      │
│ - Clear button (top-right)                 │
├─────────────────────────────────────────────┤
│ Input Area:                                 │
│ - Textarea (multi-line)                     │
│ - Send button                               │
└─────────────────────────────────────────────┘
```

### 5.2 Features

| Feature | Implementation | Lines |
|---------|----------------|-------|
| **Model Selection** | Dropdown with `<optgroup>` (Primary/Other/Unavailable) | 464-490 |
| **Quick Presets** | 5 buttons (quick_question, code_review, architecture, refactor, debug) | 506-513 |
| **Chat Display** | Message bubbles with role-based styling | 531-566 |
| **Copy Button** | Clipboard API (`navigator.clipboard.writeText`) | 568-580 |
| **Token/Time Display** | Telemetry formatting from API response | 582-596 |
| **Keyboard Shortcuts** | Enter=Send, Shift+Enter=Newline | 515-522 |
| **Loading Indicator** | Spinner animation during request | 601-609 |
| **Status Indicator** | Dot (online/offline) + text | 496-504 |
| **Clear Chat** | Button to reset message history | 524-526 |

### 5.3 User Flows (IST)

**Flow 1: Send Message**
1. User selects engine from dropdown
2. User types message in textarea
3. User presses Enter (or clicks Send)
4. UI adds user message to chat
5. UI shows loading spinner
6. API call to `/api/chat`
7. UI removes spinner, adds assistant message with telemetry
8. Input focus returns to textarea

**Flow 2: Copy Assistant Message**
1. User clicks Copy button on assistant message
2. Clipboard API writes message content
3. Button text changes to "Copied!" (1.5s)

**Flow 3: Clear Chat**
1. User clicks Clear button
2. Chat container innerHTML replaced with empty state

**Flow 4: Model Loading**
1. On page load: `loadModels()` calls `/api/models`
2. Response grouped into Primary/Other/Unavailable
3. Dropdown populated with `<optgroup>` structure
4. Status indicator updated

---

## 6. API Call Map (IST)

### 6.1 Fetch Calls

| Call | Method | Path | Body Keys | Response Type | Lines |
|------|--------|------|-----------|---------------|-------|
| `loadModels()` | GET | `/api/models` | - | JSON | 456-492 |
| `checkHealth()` | GET | `/api/health` | - | JSON | 496-504 |
| `sendMessage()` | POST | `/api/chat` | engine, message, stream | JSON | 587-609 |

### 6.2 Response Handling

**Models Response:**
```javascript
{
  engines: [
    { id: "string", display_name: "string", primary: bool, available: bool }
  ]
}
```

**Health Response:**
```javascript
{ status: "healthy" | "unhealthy" }
```

**Chat Response:** (See 4.2)

### 6.3 Stream Support
- Code checks for `stream: false` (Line 604)
- **No actual streaming implemented** (would require `EventSource` or `fetch` stream handling)

---

## 7. Events & State Patterns

### 7.1 Event Handling

| Event | Target | Handler | Lines |
|-------|--------|---------|-------|
| `click` | `.preset-btn` | Activate preset, deactivate others | 506-513 |
| `keydown` | `#promptInput` | Enter=Send, Shift+Enter=Newline | 515-522 |
| `click` | `.clear-btn` | Clear chat history | 524-526 |
| `click` | `.send-btn` | Send message | Line 441 (inline onclick) |
| `click` | `.copy-btn` | Copy to clipboard | 568-580 (inline onclick) |

### 7.2 State Management

**Pattern:** DOM as State
- Message history: innerHTML of `#chatContainer`
- Loading state: `isLoading` flag + DOM mutation (add/remove spinner)
- Selected model: `#engineSelect.value`
- Active preset: `currentPreset` variable + `.active` class

**No Framework:** Vanilla JavaScript, no React/Vue/etc.

---

## 8. Migration Risks / Stop Flags

### 8.1 Spark-Only Dependencies

| Risk | Fundstelle | Impact |
|------|-----------|--------|
| **🔴 Hardcoded API Base** | Line 443: `http://spark-509a.local:8000` | UI cannot reach Access Service without config change |

**Resolution:** Deferred to WP-B (Config Externalization via `config.js`)

### 8.2 Same-Origin Compatibility

**Asset Loading:**
- ✅ No absolute paths (`/ui/...`)
- ✅ No external CDN dependencies
- ✅ Inline CSS/JS will work under any mount point

**CORS:**
- ✅ No pre-flight requests (simple GET/POST)
- ✅ Same-Origin eliminates CORS issues when served from Access Service

### 8.3 Other Risks

**None found.**

- ✅ No filesystem access
- ✅ No localStorage (state is in-memory)
- ✅ No WebSocket (only fetch)
- ✅ No Service Worker
- ✅ No build step required

---

## 9. Open Questions

**None.** All analysis complete.

---

## 10. Reality-Check Gate Result

**Status:** 🔴 **STOP FLAG**

**Blocking Issue:**
- Hardcoded API Base URL in UI (`index.html:443`)
- Value: `http://spark-509a.local:8000`
- Impact: UI will fail to connect when served from Access Service

**Resolution Path:**
- WP-B: Create `config.js` with runtime config
- WP-B: Update `index.html` to load config before API calls
- WP-C: Test UI served from Access Service

**Why Stop, Not Partial Pass:**
- Gate Question: "Can UI run without Spark-specific assumptions?"
- Answer: **No** (requires config change)

**Architecture Note:**
- This is the *only* blocking issue found
- No hidden filesystem dependencies
- No CORS workarounds needed
- Single-file architecture is migration-friendly

---

## 11. Appendix: Code Statistics

| Metric | Value |
|--------|-------|
| Total Lines | 617 |
| CSS Lines | ~280 (inline `<style>`) |
| JS Lines | ~180 (inline `<script>`) |
| HTML Lines | ~160 (structure + content) |
| Functions | 10 (loadModels, checkHealth, sendMessage, etc.) |
| Event Listeners | 5 (preset buttons, keyboard, clear, send, copy) |
| API Endpoints | 3 (/models, /health, /chat) |
| External Dependencies | 0 |

---

**Analyst:** Claude  
**Discipline:** Pin-Reminder (10-Line Rule)  
**Date:** 2025-12-15  
**Version:** 1.0
