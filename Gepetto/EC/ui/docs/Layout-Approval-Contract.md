# Layout-Approval-Contract (WP-D)

**Version:** v1.2.0 (ChatGPT-Supervised)  
**Status:** Binding  
**Date:** 2025-12-29

---

## Global Layout

- Top Bar: Logo + Pending Badge (global, always visible)
- Tabs: **Chat / Pending / Settings** (ONLY these 3 in WP-D! Workspace/Audit later)
- Pending Badge: Top Bar + Pending Tab Title + Chat Header Shortcut
- UI Base URL: Config-driven, currently `http://192.168.50.5:8100/ui/`

## Config Wiring (Two Services!)

- **Chat Panel:** Uses `services.router.baseUrl` via RouterClient
- **Pending Panel:** Uses `services.access.baseUrl` via AccessClient
- **UI Serving:** From Access Service at `services.access.baseUrl + '/ui'` (Same-Origin)

## Chat Panel Header

- Model Selector (dropdown, loads from Router via RouterClient)
- [New Chat] Button (reset local history, no server call)
- [Pending] Shortcut with Badge (switches to Pending Panel)
- **NO Presets** (completely removed)

## Pending Panel Layout

- **Side-by-Side:** List (left) + Detail (right)
- **List:** request_id, action, path, client_id, timestamp
- **Detail:** All metadata + Action Buttons
- **Action Buttons:**
  - [📄 Open target file] (attempts preview, see strategy below)
  - [📋 Copy path] (always available, fallback if preview fails)
  - [✅ Approve] + [❌ Reject] (disabled during submit)

## Error Handling (HTTP Status FIRST!)

**UI checks HTTP Status Codes FIRST, not JSON body:**
- **404** → "Request no longer available"
- **403** → "Not authorized to access this request"
- **500-599** → "Access Service error: [message]"
- **Network Error** → "Access Service unavailable"

**AccessClient Response Normalization:**
```javascript
// Success (HTTP 2xx)
{ ok: true, data: {...} }

// Client Error (HTTP 4xx)
{ ok: false, httpStatus: 404, message: "...", body: {...} }

// Server Error (HTTP 5xx)
{ ok: false, httpStatus: 500, message: "...", body: {...} }

// Network Error (fetch exception)
{ ok: false, httpStatus: 0, message: "Access Service unavailable", body: null }
```

**Rules:**
- `message` field: ALWAYS exists (fallback: `response.statusText` or stringified body)
- `body` field: Can be `null` on network errors

## File Preview Strategy

**Endpoint:** `POST /fs/read_preview`

**Request:**
```javascript
{
  client_id: "gepetto_ui",
  path: "workspace/test.md",
  lines: 50
}
```

**Response (Success):**
```javascript
{
  status: "success",
  path: "workspace/test.md",
  content: "...",
  lines_returned: 50
}
```

**Behavior:**
- UI requests 50 lines via existing `/fs/read_preview` endpoint
- If HTTP 200: Show content in modal
- If HTTP 403/404: Show only "Copy path" button (no preview)
- Preview is **nice-to-have**, Approve/Reject is **core** (must work even if preview unavailable)

**Fallback:** "Copy path" button always present, works even when preview fails

## Badge Refresh Strategy

**NO continuous polling** (no `setInterval`)

**Refresh Triggers:**
1. App start (force)
2. Tab switch to Pending Panel (if badge >10s old)
3. After approve/reject (force)

**Staleness Implementation:**
- Global state: `lastPendingFetchAt` (timestamp)
- Stale check: `(Date.now() - lastPendingFetchAt) > 10_000`
- Badge count: Always from server response (source of truth)

## UI State Protection

**Prevent Double-Submission:**
- Approve/Reject buttons: Disable during request (`isSubmitting` flag)
- Double-click protection via `isSubmitting` guard
- Always refresh pending list after approve/reject (force)

**Pattern:**
```javascript
async approveRequest() {
  if (this.isSubmitting) return;
  this.isSubmitting = true;
  
  try {
    // ... approve logic ...
  } finally {
    this.isSubmitting = false;
  }
}
```

---

**This contract is binding. No deviations without explicit approval by Maintainer.**
