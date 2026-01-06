# Gepetto UI - Router Configuration

## Overview

The Gepetto UI supports two router targets for maximum flexibility during development and production deployment.

---

## Dual Router Support

### vNext Router (Windows - Default)

- **Endpoint:** `http://127.0.0.1:8000`
- **Contract:** OpenAI-style `messages[]`
- **Status:** Development/Testing (Phase 2.8)
- **Platform:** Platform-independent (runs on Windows/Linux)
- **Features:** 
  - Engine selection with health-based failover
  - Async Ollama adapter
  - Full error taxonomy (400/503/504)
  - Token counting (prompt + completion)

### Legacy Router (Spark - Fallback)

- **Endpoint:** `http://spark-509a.local:8000` (or `http://192.168.50.197:8000`)
- **Contract:** Simple `message` string
- **Status:** Stable production fallback
- **Platform:** Spark ARM64 only
- **Features:**
  - Proven stable implementation
  - Original backend orchestration
  - CORS permissive (`allow_origins=["*"]`)

---

## Switching Between Routers

Use browser DevTools console to switch routers without file editing:

### Switch to vNext (Windows)

```javascript
localStorage.setItem("gepetto.router.baseUrl", "http://127.0.0.1:8000");
localStorage.setItem("gepetto.router.contract", "vnext");
location.reload();
```

### Switch to Legacy (Spark)

```javascript
localStorage.setItem("gepetto.router.baseUrl", "http://spark-509a.local:8000");
localStorage.setItem("gepetto.router.contract", "legacy");
location.reload();
```

**Alternative (IPv4):**
```javascript
localStorage.setItem("gepetto.router.baseUrl", "http://192.168.50.197:8000");
localStorage.setItem("gepetto.router.contract", "legacy");
location.reload();
```

### Reset to Defaults

```javascript
localStorage.removeItem("gepetto.router.baseUrl");
localStorage.removeItem("gepetto.router.contract");
location.reload();
```

---

## Contract Differences

The two routers use different request formats. The UI automatically sends the correct format based on the `contract` setting.

### vNext Request Format (OpenAI-style)

```json
{
  "messages": [
    {"role": "user", "content": "Hello world"}
  ],
  "engine": "local_worker_small",
  "stream": false
}
```

**Response:**
```json
{
  "content": "Response text...",
  "model": "deepseek-coder-v2:16b",
  "engine": "local_worker_small",
  "tokens": {
    "prompt": 10,
    "completion": 50,
    "total": 60
  }
}
```

### Legacy Request Format (Simple string)

```json
{
  "message": "Hello world",
  "engine": "local_worker_small",
  "stream": false
}
```

**Response:**
```json
{
  "response": "Response text...",
  "model": "deepseek-coder-v2:16b",
  "tokens": {
    "prompt_tokens": 10,
    "completion_tokens": 50,
    "total_tokens": 60
  }
}
```

---

## IMPORTANT

⚠️ **Contract mode must match router type.** Mismatched contract causes HTTP 400/422 errors:

- `vnext` contract → vNext router ✅
- `legacy` contract → Legacy router ✅
- `vnext` contract → Legacy router ❌ (Error: unexpected `messages` field)
- `legacy` contract → vNext router ❌ (Error: missing `messages` field)

---

## Troubleshooting

### Chat returns HTTP 400/422

**Cause:** Contract mismatch between config and actual router.

**Solution:** Verify both settings match:
```javascript
console.log(window.GEPETTO_CONFIG.services.router.baseUrl);
console.log(window.GEPETTO_CONFIG.services.router.contract);
```

### CORS Error

**Cause:** Router doesn't allow requests from `http://127.0.0.1:8100`.

**Solution:** 
- vNext: Check `router.yaml` → `cors_origins` includes `http://127.0.0.1:8100` ✅
- Legacy: Should have `allow_origins=["*"]` ✅

### Router unreachable

**Cause:** Router service not running or wrong URL.

**Solution:**
1. Check router is running:
   ```powershell
   # vNext (Windows)
   python -m uvicorn Gepetto.services.router.service:app --reload
   
   # Legacy (Spark)
   ssh gepetto@spark-509a
   sudo systemctl status gepetto-router
   ```

2. Verify URL with health check:
   ```javascript
   fetch("http://127.0.0.1:8000/api/health").then(r => r.json()).then(console.log)
   ```

---

## Development Workflow

**Typical development setup:**

1. Start Router vNext on Windows (localhost:8000)
2. Start Access Service (localhost:8100) - hosts UI
3. UI defaults to vNext automatically
4. Test new features with vNext
5. Switch to Legacy for stability comparison
6. Report bugs/differences

**Production fallback:**

1. If vNext has issues, switch to Legacy via DevTools
2. Continue working with stable router
3. Report issue to development team
4. Switch back to vNext after fix

---

**Last Updated:** 2026-01-06  
**Phase:** 2.8 Sprint 3  
**Maintainer:** Mirko Kubin
