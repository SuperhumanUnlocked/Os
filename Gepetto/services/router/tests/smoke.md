# Router Service Smoke Test

**Purpose:** Prove Router service is "arbeitsfähig" (functional baseline)

**Sprint 0 DoD Requirement:** Script that tests router start → health → models → chat

---

## Manual Smoke Test

### 1. Start Router Service

```powershell
cd D:\ai
python -m uvicorn Gepetto.services.router.service:app --host 127.0.0.1 --port 8000
```

**Expected:** Service starts without traceback, logs show:
```
INFO:     Started server process
INFO:     Waiting for application startup.
INFO:     Application startup complete.
INFO:     Uvicorn running on http://127.0.0.1:8000
```

### 2. Test `/api/health`

```powershell
curl http://127.0.0.1:8000/api/health
```

**Expected Response:**
```json
{
  "status": "healthy",
  "backends": {
    "test-backend": true
  }
}
```

### 3. Test `/api/models`

```powershell
curl http://127.0.0.1:8000/api/models
```

**Expected Response:**
```json
{
  "engines": [
    {
      "id": "test-engine",
      "display_name": "Test Engine (Placeholder)",
      "available": true,
      "backend": "test-backend",
      "model": "placeholder:7b",
      "role": "worker",
      "tags": ["test"]
    }
  ]
}
```

**Critical:** Response is OBJECT with `engines` key, NOT array!

### 4. Test `/api/chat` (Non-Streaming)

```powershell
curl -X POST http://127.0.0.1:8000/api/chat `
  -H "Content-Type: application/json" `
  -d '{"prompt": "Hello world", "stream": false}'
```

**Expected Response:**
```json
{
  "response": "Placeholder response from router",
  "model": "test-model:7b",
  "engine": "default",
  "tokens": {
    "prompt": 10,
    "completion": 5,
    "total": 15
  }
}
```

### 5. Test `/api/chat` Rejects Streaming

```powershell
curl -X POST http://127.0.0.1:8000/api/chat `
  -H "Content-Type: application/json" `
  -d '{"prompt": "Test", "stream": true}'
```

**Expected Response:** HTTP 400
```json
{
  "detail": {
    "status": "error",
    "error": "Streaming not supported in v1",
    "code": "INVALID_REQUEST",
    "details": {"stream": "must be false in v1"}
  }
}
```

---

## Automated Smoke Test

```powershell
cd D:\ai
pytest Gepetto/services/router/tests/test_api.py -v
```

**Expected:** All API contract tests pass:
- ✅ test_models_response_shape_is_object_with_engines_key
- ✅ test_chat_defaults_stream_false_and_returns_json
- ✅ test_chat_explicit_stream_false_returns_json
- ✅ test_chat_rejects_stream_true_in_v1
- ✅ test_health_response_has_status_field

---

## Sprint 0 DoD Checklist

- [ ] Service boots without traceback ✅
- [ ] `/api/health` returns `{"status": "healthy|degraded|unhealthy"}` ✅
- [ ] `/api/models` returns `{"engines": [...]}` (object, not array) ✅
- [ ] `/api/chat` returns JSON for `stream=false` ✅
- [ ] All API contract tests pass ✅

---

## Last Run Results

**Date:** 2026-01-06  
**Status:** ✅ PASSED  
**Tester:** Mirko Kubin  

**Results:**
- Service started without traceback ✅
- `/api/health` returned `{"status":"healthy","backends":{"test-backend":true}}` ✅
- `/api/models` returned `{"engines":[...]}` (OBJECT, not array!) ✅
- `/api/chat` returned JSON for `stream=false` ✅
- `/api/chat` rejected `stream=true` with HTTP 400 ✅

**Automated Tests:** 12/12 passed (7 config + 5 API)  
**Conclusion:** Router service is arbeitsfähig (functional baseline)

---

**Next Steps After Smoke Test:**
1. Run pytest to validate all tests pass
2. Document any failures
3. Fix issues
4. Re-run smoke test
5. Commit Sprint 0 Phase 2 when all green
