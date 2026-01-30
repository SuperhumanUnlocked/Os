# WP 3.4 Implementation Summary

**Work Package:** Automatic Router Fallback  
**Status:** ✅ Implementation COMPLETE - Testing Required  
**Date:** 2026-01-06  
**Implementor:** Claude

---

## Problem Statement

**Critical Gap:** UI hatte KEINEN automatischen Fallback auf Legacy Router wenn vNext offline ist.

**Impact:** 
- User musste manuell via LocalStorage zu Legacy switchen
- "Legacy als stabiler Fallback" war nur Marketing, kein echtes Feature
- Platform Strategy (Windows vNext + Spark Legacy) funktionierte nicht automatisch

**Decision:** Implement now (Sprint 3), not Sprint 4. This is a usability integrity fix.

---

## Implementation Overview

### Files Modified

**1. `D:/ai/Gepetto/System/ui/js/services/router-client.js`**
- Added explicit router definitions (Primary: vNext, Fallback: Legacy)
- Implemented health probe with AbortController timeout (2s)
- Added automatic router selection on startup
- Per-request failover with max 1 retry on network errors
- Contract-based payload building (vnext vs legacy)
- LocalStorage override support (pins selection, no auto-switch)

**2. `D:/ai/Gepetto/System/ui/js/main.js`**
- Added `updateRouterStatusIndicator()` function
- UI shows active router name with emoji:
  - "vNext 🟢" = Primary active
  - "Legacy 🟡" = Fallback active
  - "(Pinned)" suffix for manual override
- Registered `window.onRouterSwitch` callback for real-time updates

**3. `D:/ai/workspace/WP-3.4-Test-Guide.md` (NEW)**
- Comprehensive test guide with 7 test scenarios
- Expected results for each scenario
- Debugging commands
- Success criteria checklist

---

## Key Design Decisions

**1. Explicit Router Configuration (Non-Negotiable)**
- Two routers explicitly defined in code
- NO contract inference from URL strings (brittle pattern rejected)
- Primary: `{name: 'vNext', baseUrl: 'http://127.0.0.1:8000', contract: 'vnext'}`
- Fallback: `{name: 'Legacy', baseUrl: 'http://spark-509a.local:8000', contract: 'legacy'}`

**2. Startup Router Selection**
- Health probe with short timeout (2s) using AbortController
- Selection logic: `if primary healthy → use primary, else if fallback healthy → use fallback, else → error`
- Selection happens ONCE per page load (no constant re-probing)

**3. Per-Request Failover**
- If active router throws network error → switch to fallback and retry ONCE
- No infinite retries (prevents hanging UI)
- UI indicator updates in real-time via `window.onRouterSwitch` callback

**4. Contract Mapping**
- Payload depends ONLY on `activeRouter.contract`:
  - `vnext`: `{messages: [{role: "user", content: message}], engine, stream}`
  - `legacy`: `{message, engine, stream}`
- No guessing, no try/catch spaghetti

**5. LocalStorage Override Behavior**
- If override set → selection is PINNED, no auto-switching
- Manual override takes precedence over automatic selection
- Use case: Testing/debugging specific router

---

## Testing Instructions

### Quick Smoke Test (Both Routers Up)

**Setup:**
```powershell
# Terminal 1: Start vNext Router
cd D:\ai
python -m uvicorn Gepetto.services.router.service:app --reload --host 127.0.0.1 --port 8000

# Legacy Router already running on Spark (no action needed)
```

**Test:**
1. Open UI: http://localhost:8100
2. Expected: Status shows "vNext 🟢 (6)"
3. Send chat: "Hi, test"
4. Expected: Chat works, uses vNext

---

### Critical Test (Primary Down → Fallback)

**Setup:**
```powershell
# Stop vNext Router (Ctrl+C in Terminal 1)
```

**Test:**
1. Reload UI (F5)
2. Wait 2-3 seconds for health probes
3. Expected: Status shows "Legacy 🟡 (6)"
4. Expected Console: 
   - `[RouterClient] Primary router unavailable, trying fallback...`
   - `[RouterClient] Fallback router selected (Legacy)`
5. Send chat: "Test on fallback"
6. Expected: Chat works via Legacy

---

### Recovery Test (Primary Restored)

**Setup:**
```powershell
# Restart vNext Router
python -m uvicorn Gepetto.services.router.service:app --reload --host 127.0.0.1 --port 8000
```

**Test:**
1. Reload UI (F5)
2. Expected: Status shows "vNext 🟢 (6)" (back to primary)
3. Send chat: Works via vNext

---

### Manual Override Test (Pin to Legacy)

**Test:**
1. Open Browser Console (F12)
2. Execute:
```javascript
localStorage.setItem("gepetto.router.baseUrl", "http://spark-509a.local:8000");
localStorage.setItem("gepetto.router.contract", "legacy");
location.reload();
```
3. Expected: Status shows "Legacy (Pinned)"
4. Expected: NO automatic fallback if Legacy fails

**Cleanup:**
```javascript
localStorage.removeItem("gepetto.router.baseUrl");
localStorage.removeItem("gepetto.router.contract");
location.reload();
```

---

## Full Test Suite

See `D:/ai/workspace/WP-3.4-Test-Guide.md` for complete test scenarios (7 tests).

---

## Definition of Done

**Implementation:**
- [x] ✅ RouterClient implements automatic fallback logic
- [x] ✅ Health probe on startup with AbortController timeout
- [x] ✅ Per-request retry on network error (max 1 retry)
- [x] ✅ Contract mapping based on activeRouter.contract
- [x] ✅ UI indicator shows active router (vNext/Legacy)
- [x] ✅ LocalStorage override pins selection (no auto-switch)

**Testing (YOUR TASK):**
- [ ] ⏳ **Test:** Stop vNext → UI continues via Legacy (models + chat work)
- [ ] ⏳ **Test:** Start vNext → selection returns to primary on reload
- [ ] ⏳ **Test:** Manual override prevents auto-switch
- [ ] ⏳ **Test:** Per-request failover works during active chat

---

## Known Issues / Edge Cases

**1. Health Probe Timeout (2s)**
- May be tight for slow networks
- If false negatives occur → increase timeout in `RouterClient.selectRouter()`
- Trade-off: Longer timeout = slower UI startup when primary down

**2. Zombie Connection After Switch**
- If mid-request switch occurs, original request may timeout
- User sees error, but next request works
- This is expected (no request cancellation implemented)

**3. Status Indicator Refresh Timing**
- Updates only on: page load, per-request failover, 30s health poll
- Manual router restart won't show until next poll
- User can force refresh via F5

---

## Next Steps

**1. Testing (Mirko):**
- Execute Quick Smoke Test
- Execute Critical Test (Primary Down)
- Execute Recovery Test
- Execute Manual Override Test
- Optional: Full test suite (7 scenarios in Test Guide)

**2. Validation:**
- Verify all DoD criteria pass
- Document any issues discovered
- Check for edge cases in production-like conditions

**3. Decision (ChatGPT):**
- Review test results
- Final go/no-go decision
- Approve for Git commit

**4. Git Workflow:**
- Commit: `feat(router): WP 3.4 automatic fallback - UI failover support`
- Branch: `feature/phase-2.8-router-vnext` (already on this branch)
- Tag: TBD (after ChatGPT approval)

---

## Technical Notes

**Architecture Pattern:**
- Client-side fallback logic (no server-side coordination needed)
- Health probes use fetch API with AbortController (native timeout support)
- No dependencies on external libraries
- Zero breaking changes to existing API contracts

**Contract Isolation:**
- vNext and Legacy contracts remain completely separate
- No shared payload structures or transformation logic
- Contract determined by router, not by heuristics

**Error Handling:**
- Network errors trigger fallback (connection refused, timeout)
- HTTP 4xx/5xx errors propagate to user (no retry)
- Both routers down shows clear error message

**Performance:**
- Single router selection per page load (no repeated probing)
- 2s timeout prevents long UI hangs
- Fallback retry is single-shot (no cascading failures)

---

## Questions for Mirko

1. **Timeout Duration:** Is 2s acceptable for health probes, or should we increase to 3s?
2. **Indicator Text:** Is "Legacy 🟡" clear enough, or prefer "Legacy (Fallback) 🟡"?
3. **Error Messages:** Should "Both routers unavailable" show in UI, or just console?
4. **Manual Override:** Is LocalStorage sufficient, or need UI toggle button?

---

**Status:** ✅ Ready for Testing  
**Blocker:** None  
**Risk:** Low (no breaking changes, fallback gracefully)

---

**Implementation:** Claude  
**Testing:** Mirko  
**Approval:** ChatGPT  
**Date:** 2026-01-06
