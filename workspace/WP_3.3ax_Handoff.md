# WP 3.3ax → WP 3.3a Handoff

**Date:** 2026-03-20  
**From:** Claude (WP 3.3ax Breakout Chat)  
**To:** Claude (WP 3.3a Implementation Chat)  
**Branch:** `feature/wp-3.3a-ui-workers`

---

## 1. What Happened

WP 3.3a AP-2 (Discovery & Badges) was blocked because the UI had no way to match S2 runtime profiles with M² worker capabilities — different identifier systems, no shared key. Mirko opened a breakout session (WP 3.3ax) to fix this architecturally before continuing UI work.

**Result:** The backend now has a unified profiles API. The UI no longer needs to query S2 and M² separately and merge. Everything comes from one endpoint.

---

## 2. What Was Built (7 commits on branch)

| Commit | Scope |
|--------|-------|
| `feat(router): expose model_name and max_seq_len in heavy profiles API` | S2 API surface extension — 2 new fields |
| `feat(m2): add S2 profiles client` | `M2/clients/s2_profiles_client.py` — HTTP client for S2 |
| `feat(m2): unified profiles API endpoint` | `M2/service.py` — new `GET /api/profiles` |
| `test(m2): profiles API unit tests` | 24 tests for merge logic |
| `feat(m2): execute accepts model_id with internal resolution` | `/execute` now takes `model_id` |
| `test(m2): model_id routing and resolution tests` | 11 tests for model_id routing |

**Test count after 3.3ax:** 168 passed (was 133 before).

---

## 3. New API: GET /m2/api/profiles

**This replaces the need to query S2 + M² separately.** Single source for UI.

```
GET /m2/api/profiles → [
  {
    "model_id": "nvidia/Qwen3-8B-FP4",           // Canonical ID — USE THIS
    "display_name": "Qwen3-8B-FP4 (NVFP4) — Worker Default",
    "runtime": "vllm",
    "device": "spark",
    "runtime_profile_id": "vllm-qwen8b-fp4",     // For start/stop ONLY
    "runtime_status": "running",                   // running|idle|loading|not_deployed|...
    "max_seq_len": 32768,
    "capabilities": ["chat", "worker"],            // Worker badge: "worker" in list
    "governance_status": "recommended",            // recommended|supported|experimental|paused|null
    "context_limit": 32768,
    "max_tokens": 2048,
    "worker_ready": true                           // Badge: worker capable AND S5 online
  },
  ...
]
```

**Key fields for UI:**

| UI Need | Field | Notes |
|---------|-------|-------|
| Worker badge (🐝) | `worker_ready` | `true` = show badge |
| Profile display | `display_name` | MK-curated when available |
| Start/stop buttons | `runtime_profile_id` | Send to S2 `/api/heavy/load` |
| Execution | `model_id` | Send to M² `/execute` |
| Status indicator | `runtime_status` | running / idle / not_deployed |
| Greyed/disabled | `runtime_profile_id === null` | MK-only, not deployed |

---

## 4. Changed API: POST /m2/execute

**Before (WP 3.3):**
```json
{ "message": "...", "model_profile": "qwen3_8b_fp4" }
```

**After (WP 3.3ax):**
```json
{ "message": "...", "model_id": "nvidia/Qwen3-8B-FP4" }
```

- `model_id` is the canonical field — use the value from `/api/profiles` response
- `model_profile` still works (deprecated, logs warning) but will be removed in 3.3ax-4
- If `model_id` is not in MK governance → routes to S2 for chat (deterministic, not fallback)

---

## 5. What Changes for WP 3.3a UI Work

The WP 3.3a concept (v0.3) is still valid but these specifics change:

### 5.1 M2Client (AP-1 — already committed)

Add one new method + revise execute:

```javascript
// NEW — replaces both HeavyClient.getProfiles() and M2Client.getWorkerModels()
async getProfiles() {
  const response = await this.request('GET', '/api/profiles');
  // returns array of unified profile objects
}

// CHANGED — use model_id instead of model_profile
async execute(message, modelId, correlationId) {
  return await this.request('POST', '/execute', {
    message,
    model_id: modelId,      // was: model_profile
    correlation_id: correlationId
  });
}
```

### 5.2 RuntimeLaunch Panel (AP-2 — was blocked, now unblocked)

**Before:** Polls `HeavyClient.getProfiles()` for S2 profiles, separately polls M² for worker models, must merge.

**After:** Polls `M2Client.getProfiles()` only. Single source. Each profile already carries `capabilities`, `worker_ready`, `runtime_status`.

**Rendering rules (§3.11 of concept):**

| Profile State | Badge | Start/Stop | Execute | Visual |
|---|---|---|---|---|
| Full stack (S2+MK+S5) | 🐝 Worker | ✅ via `runtime_profile_id` | ✅ | Normal |
| S2 only (no MK) | — | ✅ via `runtime_profile_id` | ✅ Chat only | Normal |
| MK only (not deployed) | 🐝 grey | ❌ | ❌ | Greyed |

**Detection logic:**
```javascript
const isWorkerReady = profile.worker_ready === true;
const hasLifecycle = profile.runtime_profile_id !== null;
const isDeployed = profile.runtime_status !== 'not_deployed';
```

### 5.3 ChatHeavyView (AP-4)

`handleSend()` changes:

```javascript
// Before: sent S2 profile ID to S2 chat
HeavyClient.chat(s2ProfileId, messages)

// After: send model_id to M² execute
M2Client.execute(message, activeProfile.model_id)
```

### 5.4 Start/Stop (unchanged path)

Start/stop still goes through S2 directly using `runtime_profile_id`:

```javascript
// Start: same as before, just get profile_id from new source
HeavyClient.loadProfile(activeProfile.runtime_profile_id)

// Stop: unchanged
HeavyClient.stop()
```

---

## 6. Files Modified by 3.3ax (don't be surprised by changes)

| File | What changed |
|------|-------------|
| `EC/router/config/runtimes_schema.py` | `HeavyProfileResponse` has 2 new fields |
| `EC/router/api/heavy.py` | `get_profiles()` passes `model_name` + `max_seq_len` |
| `EC/router/FACT_SHEET.md` | Updated response schema |
| `M2/clients/__init__.py` | **NEW** package |
| `M2/clients/s2_profiles_client.py` | **NEW** S2 HTTP client |
| `M2/service.py` | New `/api/profiles`, revised `/execute` with `model_id` |
| `M2/flow/execution_router.py` | New `resolve_model_id_to_profile_key()` |
| `M2/tests/test_profiles_api.py` | **NEW** 24 tests |
| `M2/tests/test_execution_router.py` | Updated + 11 new tests |

---

## 7. Hard Constraints (from reviewed concept)

These are non-negotiable and were Triangle-reviewed:

1. **`model_id` is the canonical public ID.** UI sends `model_id` to M² `/execute`. Never MK internal keys.
2. **`runtime_profile_id` is lifecycle-only.** Used for S2 start/stop. Never as a join key.
3. **UI must NOT merge profile sources.** `GET /api/profiles` is the sole source.
4. **No Worker badge if `worker_ready === false`.** Even if capabilities includes "worker" — S5 might be down.
5. **AD-3.7 still applies:** Worker-authorized model + S5 down = hard error. M² returns error, UI shows it. No silent fallback.

---

## 8. Remaining 3.3ax Work (merged into 3.3a)

| WP 3.3ax item | Merged into | Notes |
|---|---|---|
| 3.3ax-3 (UI Integration) | 3.3a AP-2 + AP-4 | Same files, same work |
| 3.3ax-4 (Cleanup) | 3.3a AP-8 or separate | Remove `model_profile` after validation |

---

## 9. Reference Documents

| Document | Path | Version |
|----------|------|---------|
| WP 3.3ax Concept | `Workspace/WP_3.3ax_Profile_ID_Harmonization.md` | v0.2 |
| WP 3.3a Concept | `Workspace/WP_3.3a_UI_Integration_Workers.md` | v0.3 |
| Master | `Workspace/master.md` | v1.25.0 |

---

## 10. Quick Verification

Start all services and test:

```powershell
# After starting Gepetto Workbench:
curl http://127.0.0.1:8080/m2/api/profiles | python -m json.tool
```

Should return merged profiles with `model_id`, `runtime_profile_id`, `capabilities`, `worker_ready`, etc.
