# BL-046 Slice 1 — A-7: UI-IST-Scan Addendum

**Scope:** `Gepetto/EC/ui/` (JavaScript + config layer)
**Purpose:** Inventory of all hardcoded client-ID literals and header mechanics that C-5 must migrate when the 7-slot governance.db becomes authoritative.
**Concept reference:** BL-046_Slice_1_Concept.md §3.14 (UI Migration)
**Date:** 2026-04-24
**Author:** Claude (for Mirko), AP A-7
**Status:** Draft — ready for C-5 planning

---

## 1. Executive Summary

The UI holds **six** hardcoded references to legacy client IDs plus one architectural assumption in the Concept that turned out to be wrong. The primary operational migration target is a **single line in `config.js`**; the remaining five sites are defense-in-depth fallbacks or UI-local logic.

The Concept's §3.14 description of the UI migration surface (header `X-Access-Client-Id` in `access-client.js`) is **technically incorrect on two counts** — corrected below. The actual migration is slightly larger in scope than §3.14 implies, but still minimal.

---

## 2. Scan Methodology

Target directory: `Gepetto/EC/ui/`
Search terms:
- `X-Access-Client-Id` (per Concept §3.14)
- `gepetto_ui`, `claude_desktop`, `chatgpt_desktop`, `spark_llm` (legacy IDs)
- `GEPETTO_CONFIG` (UI-wide config carrier)
- `clientId`, `X-Client-Id` (follow-up terms after the first pass)

Files scanned: 16 JS files, 1 HTML file, 1 CSS/config directory.

---

## 3. Findings

### 3.1 Primary Operational Migration Point

| File | Line | Current | Target (after Slice 1) |
|---|---|---|---|
| `Gepetto/EC/ui/config.js` | 8 | `clientId: "gepetto_ui",` | `clientId: "internal_0",` |

This is the **single authoritative clientId source** at UI runtime. `window.GEPETTO_CONFIG.clientId` is read by every service client in the app (see §3.3). Change this one line, and the migration is effectively done for the happy-path runtime.

### 3.2 Header Mechanism — Concept §3.14 correction

| Concept §3.14 claim | Reality |
|---|---|
| Header is named `X-Access-Client-Id` | Header is named **`X-Client-Id`** |
| Header is set in `access-client.js` | Header is set in **`api-client.js`** (base class, line 23) |
| `X-Access-Client-Id` grep finds 0 matches — terminology-only issue, not a missing file | Confirmed: `grep -rn "X-Access-Client-Id" Gepetto/EC/ui/` → 0 hits |

The relevant code in `api-client.js`:

```javascript
// api-client.js, line 23
const headers = {
  'Content-Type': 'application/json',
  'X-Client-Id': this.clientId,          // ← the actual header
  'X-Correlation-Id': correlationId,
  ...options.headers
};
```

`this.clientId` is set via the `GepettoApiClient` constructor, which every service client (`AccessClient`, `HeavyClient`, `M2Client`, `RouterClient`) extends with its own clientId resolution.

**Implication for C-5:** No source-code change is needed in `api-client.js`. The header value is derived from `this.clientId`, which comes from `GEPETTO_CONFIG.clientId` via the subclass constructors. Fix `config.js` and the header flows through correctly.

### 3.3 Service-Client clientId Resolution (4 files)

All four service clients resolve their `clientId` from `window.GEPETTO_CONFIG` with one of two patterns:

| File | Line | Pattern | Fallback Literal |
|---|---|---|---|
| `services/access-client.js` | 8 | `window.GEPETTO_CONFIG.clientId` (no fallback) | — |
| `services/heavy-client.js` | 9–10 | `cfg.clientId \|\| "gepetto_ui"` | `"gepetto_ui"` |
| `services/m2-client.js` | 39–40 | `cfg.clientId \|\| "gepetto_ui"` | `"gepetto_ui"` |
| `services/router-client.js` | 8–9 | `cfg.clientId \|\| "gepetto_ui"` | `"gepetto_ui"` |

**AccessClient** reads `GEPETTO_CONFIG.clientId` directly — if `config.js` sets the slot ID, AccessClient picks it up with no further change needed. The other three have an additional defensive fallback to `"gepetto_ui"`, which is only reached if `GEPETTO_CONFIG` is missing a `clientId` field entirely (not expected in live operation).

**C-5 migration for these three fallback literals:**
```javascript
// Before:
const clientId = cfg.clientId || "gepetto_ui";
// After:
const clientId = cfg.clientId || "internal_0";
```

This keeps defense-in-depth semantics while removing the last legacy-ID reference from the UI runtime.

### 3.4 UI-Local Client-Type Mapping

| File | Lines | Purpose |
|---|---|---|
| `panels/governance-panel.js` | 607–614 | `getClientType(clientId)` helper — hardcoded mapping legacy-ID → display category |

Current code:
```javascript
getClientType(clientId) {
  const types = {
    'claude_desktop': 'external',
    'chatgpt_desktop': 'external',
    'spark_llm': 'local',
    'gepetto_ui': 'admin'
  };
  return types[clientId] || 'unknown';
}
```

This is a pure UI-presentation helper — it maps the `client_id` received from the backend (post-Slice-1: a slot ID) to a display-category string for UI rendering.

**Two migration options for C-5:**

| Option | Approach | Pros / Cons |
|---|---|---|
| **A** (minimum change) | Replace old IDs with slot IDs: `'external_1' → 'external'`, `'external_2' → 'external'`, `'internal_2' → 'local'`, `'internal_0' → 'admin'`. | Simple, single commit, no new API calls. Duplicates the `client_type` field already present in `governance.db`. |
| **B** (proper cleanup) | Remove the helper; read `client_type` from the `GET /ops/clients` response DTO (which MKStore already provides per Concept §3.13). | Cleaner — single source of truth in `governance.db`. Requires the UI to include `client_type` in the rendered list row, which it may already do. |

**Recommendation:** Option B, in line with the Slice 1 design principle "real names/types live in DB, not code". But this is a C-5 implementation detail — flagged here for awareness, not locked in A-7.

### 3.5 JSDoc References (NOT migration-relevant)

The following are **documentation-only strings in JSDoc comments**, not runtime code:

| File | Lines | Context |
|---|---|---|
| `services/access-client.js` | 138, 166, 180 | `@param {object} body - { client_id: "claude_desktop" }` — example payloads in JSDoc |

No migration needed in Slice 1. These are examples; the actual runtime uses whatever client_id the caller passes. If C-5 wants to update the examples to slot IDs for consistency, that's a zero-impact readability polish, but not required by the grep-gate in D-1.

---

## 4. Summary Table for C-5

Ordered by operational impact; this is the canonical checklist C-5 must complete.

| # | File | Line(s) | Change |
|---|---|---|---|
| 1 | `Gepetto/EC/ui/config.js` | 8 | `"gepetto_ui"` → `"internal_0"` |
| 2 | `Gepetto/EC/ui/js/services/heavy-client.js` | 10 | Fallback literal: `"gepetto_ui"` → `"internal_0"` |
| 3 | `Gepetto/EC/ui/js/services/m2-client.js` | 40 | Fallback literal: `"gepetto_ui"` → `"internal_0"` |
| 4 | `Gepetto/EC/ui/js/services/router-client.js` | 9 | Fallback literal: `"gepetto_ui"` → `"internal_0"` |
| 5 | `Gepetto/EC/ui/js/panels/governance-panel.js` | 607–614 | Replace legacy-ID mapping with slot IDs (Option A) or remove helper and use DTO `client_type` (Option B — recommended) |

**Files verified free of legacy IDs (no change needed):**
- `Gepetto/EC/ui/js/services/api-client.js` — header set from `this.clientId` (resolved from config)
- `Gepetto/EC/ui/js/services/service-registry.js` — only reads service URLs
- `Gepetto/EC/ui/js/main.js` — no clientId references beyond the GEPETTO_CONFIG presence check
- All other panels, renderers, and workers — no hardcoded client IDs

---

## 5. Concept Deltas

These corrections belong in a future Concept revision (v0.5.3 or incorporated into the C-5 commit), whichever comes first.

| Concept location | Current text | Corrected |
|---|---|---|
| §2.2 row "EC/ui/js/services/access-client.js (header)" | "session-managed (likely `gepetto_ui`)" | Clarify: header is `X-Client-Id` (not `X-Access-Client-Id`), set in `api-client.js`, value sourced from `GEPETTO_CONFIG.clientId` in `config.js`. |
| §3.14 row "`access-client.js`" | "`X-Access-Client-Id` header value: whatever maps to `gepetto_ui` today → `internal_0`" | Primary migration point is `config.js` (`clientId: "gepetto_ui"` → `"internal_0"`). Header is named `X-Client-Id` and set in `api-client.js`, not `access-client.js`. |
| §3.15 "~18 sites" estimate | — | Revised UI count from A-7: **5 code sites** (plus 3 JSDoc examples, optional polish). Backend count (C-4) unchanged per Concept §2.2. |

---

## 6. Operational Notes

- **Grep gate (D-1):** `grep -rn '"gepetto_ui"\|"claude_desktop"\|"chatgpt_desktop"\|"spark_llm"' Gepetto/EC/ui/` must return zero matches **outside JSDoc comments** after C-5. If Option B is chosen for §3.4, one additional match disappears (the getClientType mapping is removed entirely).
- **Smoke test (D-2):** After C-5 the UI must load, every service client must still resolve a clientId, and `X-Client-Id: internal_0` must appear in HTTP requests from the UI. Observable via browser DevTools Network tab or S1/M2 access-log.
- **No new dependencies introduced.** The migration is string-replacement work plus (Option B) one tiny render-logic change in `governance-panel.js`.

---

## 7. Summary

A-7 confirms the UI migration surface is **small and well-contained** (5 production sites, all in known files), but the Concept's description needs two corrections about header naming and the canonical setz-point. With those in hand, C-5 becomes a mechanical 5-line diff (Option A) or a 5-line diff plus a small helper cleanup (Option B).

No blockers for Phase C identified.
