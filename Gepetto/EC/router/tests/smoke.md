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

## Sprint 1 Live Smoke Test (Health Probe System)

**Purpose:** Validate health probe system with real Ollama backend over network

**Date:** 2026-01-06  
**Setup:** Router on Windows, Ollama on Spark (192.168.50.197:11434)  
**Status:** ✅ PASSED - Platform Independence Proven!

### Test Scenarios

#### Scenario 1: Backend Health Detection

```powershell
curl http://127.0.0.1:8000/api/health
```

**Result:**
```json
{
  "status": "degraded",
  "backends": {
    "spark-ollama": true,
    "windows-ollama": false
  }
}
```

**Validation:** ✅
- spark-ollama correctly detected as healthy over network (HTTP to 192.168.50.197:11434)
- windows-ollama correctly detected as down (not running)
- Status aggregation correct: 1 healthy + 1 unhealthy = "degraded"

#### Scenario 2: Cache Behavior (30s TTL)

```powershell
# Request 1 (cache miss)
curl http://127.0.0.1:8000/api/health

# Request 2 immediately after (cache hit)
curl http://127.0.0.1:8000/api/health
```

**Result:** Both requests returned identical backend status (cached)

**Validation:** ✅
- First request made real HTTP probe to Spark
- Second request used cached result (no additional network call)
- Cache TTL working as designed

#### Scenario 3: Direct Backend Verification

```powershell
curl http://192.168.50.197:11434/api/tags
```

**Result:** JSON model list returned (Ollama reachable over LAN)

**Validation:** ✅
- Ollama configured correctly on Spark (OLLAMA_HOST=0.0.0.0:11434)
- Network connectivity verified
- Health probe can reach backend

### Sprint 1 Achievements

- ✅ **Platform Independence:** Router on Windows controlling Ollama on Spark
- ✅ **Real Network Communication:** Health probes over LAN (not localhost)
- ✅ **Async Probes:** Non-blocking HTTP calls (FastAPI event loop not blocked)
- ✅ **Parallel Probing:** Multiple backends probed concurrently via asyncio.gather
- ✅ **Timeout + Retry:** 5s timeout, 1 retry on connection errors
- ✅ **Cache TTL:** 30s cache working correctly
- ✅ **Status Aggregation:** healthy/degraded/unhealthy logic correct

### Test Coverage

**Unit Tests:** 20/20 passed (100%)
- Config Loader: 7/7 ✅
- API Contracts: 5/5 ✅
- Health Probes: 8/8 ✅

**Live Tests:** All scenarios passed ✅

### Sprint 1 DoD Complete

- [x] ✅ Real HTTP probes to backends
- [x] ✅ Timeout + retry logic functional
- [x] ✅ Cache with TTL working
- [x] ✅ `/api/health` uses real probes (not mocks)
- [x] ✅ All tests green (20/20)
- [x] ✅ Smoke tests validated with live Ollama
- [x] ✅ Platform Independence proven

---

**Next Steps (Sprint 2):**
1. Engine Selection Logic (core/engine.py)
2. Ollama Adapter for chat requests (adapters/ollama.py)
3. Integration with `/api/chat` endpoint
