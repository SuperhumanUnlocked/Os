# WP 3.4 Test Guide - Router Automatic Fallback

**Phase:** 2.8 Sprint 3  
**Work Package:** WP 3.4 - Automatic Router Fallback  
**Status:** Implementation Complete - Testing Required  
**Date:** 2026-01-06

---

## Implementation Summary

**Files Modified:**
1. `D:/ai/Gepetto/System/ui/js/services/router-client.js` - Core fallback logic
2. `D:/ai/Gepetto/System/ui/js/main.js` - UI indicator updates

**Key Features:**
- ✅ Explicit primary/fallback router definitions (no URL inference)
- ✅ Health probe on startup with 2s timeout (AbortController)
- ✅ Per-request failover with max 1 retry
- ✅ Contract-based payload building (vnext vs legacy)
- ✅ UI status indicator shows active router
- ✅ LocalStorage override pins selection (no auto-switch)

---

## Test Scenarios

### Test 1: Both Routers Running (Primary Selection)

**Setup:**
```powershell
# Start Router vNext (Windows)
python -m uvicorn Gepetto.services.router.service:app --reload --host 127.0.0.1 --port 8000

# Verify Legacy Router running on Spark
# Should already be active at http://spark-509a.local:8000
```

**Test Steps:**
1. Open UI: http://localhost:8100
2. Check Router status indicator in header

**Expected Results:**
- ✅ Status shows: "vNext 🟢 (6)" (6 = available model count)
- ✅ Console log: `[RouterClient] Primary router selected (vNext)`
- ✅ Models load successfully
- ✅ Chat works with vnext contract (messages[] format)

**Validation:**
- Open browser DevTools console
- Verify no error messages
- Send test chat: "Hi, short test"
- Response should appear within ~2-5 seconds

---

### Test 2: Primary Down, Fallback Active (Automatic Failover)

**Setup:**
```powershell
# Stop Router vNext
Ctrl+C (in vNext terminal)

# Verify Legacy Router still running on Spark
```

**Test Steps:**
1. Reload UI (F5)
2. Wait 2-3 seconds for health probes
3. Check Router status indicator

**Expected Results:**
- ✅ Status shows: "Legacy 🟡 (6)" (fallback active)
- ✅ Console logs:
  - `[RouterClient] Primary router unavailable, trying fallback...`
  - `[RouterClient] Fallback router selected (Legacy)`
- ✅ Models load from Legacy router
- ✅ Chat works with legacy contract (message string format)

**Validation:**
- Verify model list appears (may take 2-4s for probe timeout + fallback probe)
- Send test chat: "Test on fallback"
- Response should work normally

---

### Test 3: Primary Restored (Return to Primary)

**Setup:**
```powershell
# Restart Router vNext
python -m uvicorn Gepetto.services.router.service:app --reload --host 127.0.0.1 --port 8000
```

**Test Steps:**
1. Reload UI (F5)
2. Check Router status indicator

**Expected Results:**
- ✅ Status shows: "vNext 🟢 (6)" (back to primary)
- ✅ Console log: `[RouterClient] Primary router selected (vNext)`
- ✅ Chat works again with vnext contract

---

### Test 4: Per-Request Failover (Primary Fails During Chat)

**Setup:**
```powershell
# Start with both routers running
# UI should show "vNext 🟢"
```

**Test Steps:**
1. Start typing a chat message (don't send yet)
2. Stop vNext router: Ctrl+C
3. Send the chat message immediately

**Expected Results:**
- ✅ Request fails on primary
- ✅ Console log: `[RouterClient] Request failed on primary, trying fallback...`
- ✅ UI switches to "Legacy 🟡"
- ✅ Chat completes successfully via fallback
- ✅ Console log: `[GlobalStatus] Router switched to: Legacy`

**Validation:**
- Check that subsequent chats continue using Legacy (no ping-pong)
- Status indicator should remain "Legacy 🟡" until page reload

---

### Test 5: Manual Override - Pin to Legacy

**Setup:**
```powershell
# Ensure both routers running
```

**Test Steps:**
1. Open Browser DevTools Console (F12)
2. Execute:
```javascript
localStorage.setItem("gepetto.router.baseUrl", "http://spark-509a.local:8000");
localStorage.setItem("gepetto.router.contract", "legacy");
location.reload();
```
3. Check Router status indicator

**Expected Results:**
- ✅ Status shows: "Legacy (Pinned)" (no emoji, pinned text)
- ✅ Console log: `[RouterClient] Manual override active: Legacy (Pinned)`
- ✅ Models load from Legacy
- ✅ Chat works via Legacy

**Validation - No Auto-Switch:**
1. Stop Legacy router on Spark
2. Try to send a chat
3. Expected: Chat FAILS (no automatic fallback while pinned)
4. Status remains "Legacy (Pinned)" even though offline

**Cleanup:**
```javascript
localStorage.removeItem("gepetto.router.baseUrl");
localStorage.removeItem("gepetto.router.contract");
location.reload();
```

---

### Test 6: Manual Override - Pin to vNext

**Test Steps:**
1. Open Browser DevTools Console
2. Execute:
```javascript
localStorage.setItem("gepetto.router.baseUrl", "http://127.0.0.1:8000");
localStorage.setItem("gepetto.router.contract", "vnext");
location.reload();
```

**Expected Results:**
- ✅ Status shows: "vNext (Pinned)"
- ✅ Console log: `[RouterClient] Manual override active: vNext (Pinned)`
- ✅ No automatic fallback if vNext fails

**Cleanup:**
```javascript
localStorage.removeItem("gepetto.router.baseUrl");
localStorage.removeItem("gepetto.router.contract");
location.reload();
```

---

### Test 7: Both Routers Down (Error Handling)

**Setup:**
```powershell
# Stop both routers
# vNext: Ctrl+C
# Legacy: SSH to Spark and stop systemd service (DON'T DO THIS IN PRODUCTION!)
```

**Test Steps:**
1. Reload UI
2. Check Router status indicator
3. Check console logs

**Expected Results:**
- ⚠️ Status shows: "Router" (offline, red dot)
- ⚠️ Console error: `[RouterClient] Both routers unavailable`
- ⚠️ Error: `No router available - both Primary and Fallback are offline`
- ⚠️ Model list empty
- ⚠️ Chat fails with error message

**Recovery:**
```powershell
# Restart at least one router
# Reload UI → should recover to whichever router is available
```

---

## Validation Checklist

### Router Selection Logic
- [ ] Primary selected when both up
- [ ] Fallback selected when primary down
- [ ] Returns to primary on page reload after recovery
- [ ] Manual override bypasses selection
- [ ] Both down shows proper error

### Per-Request Failover
- [ ] Network error triggers fallback retry
- [ ] Max 1 retry (no infinite loops)
- [ ] UI indicator updates on switch
- [ ] Subsequent requests use fallback

### Contract Handling
- [ ] vNext contract: `{messages: [{role, content}], engine, stream}`
- [ ] Legacy contract: `{message, engine, stream}`
- [ ] Contract switches correctly with router
- [ ] No contract guessing or inference

### UI Indicator
- [ ] Shows "vNext 🟢" for primary
- [ ] Shows "Legacy 🟡" for fallback
- [ ] Shows "(Pinned)" suffix for manual override
- [ ] Shows model count: "(6)"
- [ ] Updates in real-time on router switch

### LocalStorage Override
- [ ] Pinned selection prevents auto-switch
- [ ] Override survives page reload
- [ ] Clear override returns to auto-selection
- [ ] Both baseUrl and contract must be set together

---

## Known Issues / Edge Cases

**Issue 1: Health Probe Timeout vs Network Latency**
- Timeout set to 2s (may be tight for slow networks)
- If false negatives occur, increase timeout in RouterClient.selectRouter()
- Trade-off: Longer timeout = slower UI startup when primary down

**Issue 2: Zombie Connection After Router Switch**
- If mid-request switch occurs, original request may timeout
- User sees error, but next request works
- This is expected behavior (no request cancellation)

**Issue 3: Status Indicator Refresh**
- Indicator only updates on:
  - Page load (selectRouter)
  - Per-request failover (onRouterSwitch callback)
  - 30s health poll (updateHealthStatus)
- Manual router restart won't show in UI until next poll
- User can force refresh via F5

---

## Debugging Commands

**Check Active Router:**
```javascript
// In Browser Console
const rc = new RouterClient();
await rc.selectRouter();
console.log(rc.getActiveRouter());
```

**Check LocalStorage Override:**
```javascript
console.log({
  baseUrl: localStorage.getItem("gepetto.router.baseUrl"),
  contract: localStorage.getItem("gepetto.router.contract")
});
```

**Force Router Selection:**
```javascript
window.location.reload();  // Fresh selection on page load
```

**Monitor Health Probes:**
```javascript
// Watch console for:
// "[RouterClient] Primary router selected (vNext)"
// "[RouterClient] Fallback router selected (Legacy)"
// "[GlobalStatus] Router switched to: ..."
```

---

## Success Criteria (DoD)

- [x] ✅ RouterClient implements automatic fallback logic
- [x] ✅ Health probe on startup with AbortController timeout
- [x] ✅ Per-request retry on network error (max 1 retry)
- [x] ✅ Contract mapping based on activeRouter.contract
- [x] ✅ UI indicator shows active router (vNext/Legacy)
- [x] ✅ LocalStorage override pins selection (no auto-switch)
- [ ] ⏳ **Test:** Stop vNext → UI continues via Legacy (models + chat work)
- [ ] ⏳ **Test:** Start vNext → selection returns to primary on reload

**Implementation Status:** ✅ COMPLETE - Ready for Testing

---

## Next Steps

1. **Mirko**: Execute Test Scenarios 1-7 above
2. **Verify**: All DoD criteria pass
3. **Document**: Any issues or edge cases discovered
4. **ChatGPT**: Final go/no-go decision after testing
5. **Git**: Commit + tag if tests pass

---

**Author:** Claude (Implementation)  
**Reviewer:** Mirko (Testing) → ChatGPT (Go/No-Go)  
**Version:** 1.0  
**Date:** 2026-01-06
