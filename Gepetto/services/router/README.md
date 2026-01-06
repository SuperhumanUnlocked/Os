# Gepetto Router Service

**Version:** 1.0.0-dev  
**Phase:** 2.8  
**Status:** Sprint 0 - Foundation Complete

---

## Overview

Platform-independent LLM routing service for Gepetto OS. Routes chat requests to local Ollama engines or external LLM providers (OpenAI, Anthropic) with health monitoring, failover, and config-driven operation.

### Key Features

- **Config-Driven:** No hardcoded endpoints, all routing via `router.yaml`
- **Platform-Independent:** Works on Windows (dev) and Linux (Spark deployment)
- **Health Monitoring:** Automatic backend health probing with failover
- **Environment Overrides:** Env vars override YAML (Env > YAML > Default)
- **UI Compatible:** Drop-in replacement for existing Spark router

### V1 Constraints

- **Non-Streaming Only:** `stream=false` (v2 will add SSE support)
- **Runtime-Only:** No filesystem access (Access Service handles files)
- **Ollama Focus:** v1 implements Ollama adapter only

---

## Quick Start

### 1. Install Dependencies

```bash
cd D:\ai\Gepetto\services\router
pip install -r requirements.txt
```

### 2. Configure

Edit `config/router.yaml`:

```yaml
backends:
  - id: spark-ollama
    type: ollama
    base_url: "http://192.168.50.197:11434"

engines:
  - id: local_worker_small
    display_name: "Worker 7B"
    backend: spark-ollama
    model: "qwen2.5-coder:7b"

runtime:
  host: "127.0.0.1"
  port: 8000
  default_engine: "local_worker_small"
  cors_origins: ["http://127.0.0.1:8100"]
```

### 3. Run Service

```bash
# Development (auto-reload)
python -m uvicorn Gepetto.services.router.service:app --reload

# Production
python -m uvicorn Gepetto.services.router.service:app --host 127.0.0.1 --port 8000
```

### 4. Test Endpoints

```bash
# Health check
curl http://127.0.0.1:8000/api/health

# Available engines
curl http://127.0.0.1:8000/api/models

# Chat completion
curl -X POST http://127.0.0.1:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{"prompt": "Hello", "engine": "local_worker_small"}'
```

---

## Configuration

### Precedence: Env > YAML > Default

Environment variables override YAML values:

```bash
# Override runtime port
export ROUTER_RUNTIME_PORT=9999

# Override CORS origins (JSON parsing for whitelisted keys)
export ROUTER_RUNTIME_CORS_ORIGINS='["http://example.com"]'
```

### Config Structure

```yaml
backends:           # Backend instances (Ollama, OpenAI, Anthropic)
  - id: <unique>
    type: ollama
    base_url: "http://..."
    health_endpoint: "/api/tags"
    health_interval_sec: 30
    timeout_sec: 300

engines:            # Logical LLM endpoints
  - id: <unique>
    display_name: "Human Name"
    backend: <backend_id>
    model: "model:tag"
    fallback_engine: <engine_id>  # Optional failover
    tags: ["worker", "coding"]
    role: "worker"

runtime:
  host: "127.0.0.1"
  port: 8000
  default_engine: <engine_id>
  cors_origins: ["http://..."]
  log_level: info
```

---

## API Endpoints

### GET /api/models

Returns list of available engines for UI dropdown.

**Response:**
```json
{
  "engines": [
    {
      "id": "local_worker_small",
      "display_name": "Worker 7B",
      "available": true,
      "backend": "spark-ollama",
      "model": "qwen2.5-coder:7b",
      "role": "worker",
      "tags": ["coding", "fast"]
    }
  ]
}
```

### GET /api/health

Service and backend health status (UI polls every 30s).

**Response:**
```json
{
  "status": "healthy",
  "backends": {
    "spark-ollama": true,
    "windows-ollama": false
  }
}
```

### POST /api/chat

Chat completion (non-streaming in v1).

**Request:**
```json
{
  "prompt": "Explain recursion",
  "engine": "local_worker_small",  // Optional, uses default if omitted
  "stream": false,                // Must be false in v1
  "temperature": 0.7,             // Optional
  "max_tokens": 1000              // Optional
}
```

**Response:**
```json
{
  "response": "Recursion is...",
  "model": "qwen2.5-coder:7b",
  "engine": "local_worker_small",
  "tokens": {
    "prompt": 10,
    "completion": 50,
    "total": 60
  }
}
```

**Error Response:**
```json
{
  "status": "error",
  "error": "Engine 'invalid' not found",
  "code": "ENGINE_NOT_FOUND",
  "details": {}
}
```

**Error Codes:**
- `ENGINE_NOT_FOUND`: Requested engine doesn't exist → HTTP 400
- `BACKEND_UNHEALTHY`: Backend down with no fallback → HTTP 503
- `TIMEOUT`: Request exceeded timeout → HTTP 504
- `INVALID_REQUEST`: Malformed request → HTTP 400

---

## V1 Behavioral Rules

### Engine Selection

1. Request field `engine` contains engine ID (e.g., `local_worker_small`)
2. If `engine` missing → use `runtime.default_engine`
3. If `engine` unknown → HTTP 400 with `ENGINE_NOT_FOUND`
4. If backend unhealthy → failover via `fallback_engine`, else HTTP 503

### Health Probes

- **Probe timeout:** 5s
- **Probe retry:** 1 retry after 2s delay
- **Cache TTL:** `backend.health_interval_sec` (default: 30s)
- **Chat timeout:** 300s (5 minutes)

### Config Parsing

- **Environment precedence:** Env > YAML > Default
- **JSON parsing:** ONLY for whitelisted keys (`cors_origins`)
- **All other keys:** Literal string, no auto-parsing

---

## Development

### Project Structure

```
Gepetto/services/router/
├── __init__.py              # Service package
├── service.py               # FastAPI app (entry point)
├── config/
│   ├── schema.py           # Pydantic models
│   ├── loader.py           # Config loading logic
│   └── router.yaml         # Default config
├── core/
│   ├── engine.py           # Engine selection
│   └── health.py           # Health probing
├── adapters/
│   └── ollama.py           # Ollama backend adapter
├── api/
│   ├── routes.py           # FastAPI routes
│   └── models.py           # Request/Response models
└── tests/
    ├── test_config_loader.py
    └── fixtures/
        └── test_router.yaml
```

### Run Tests

```bash
cd D:\ai
pytest Gepetto/services/router/tests/ -v
```

### Implementation Status (Sprint 0)

✅ **Phase 1 - Foundation Complete**
- Directory structure created
- V1.4 headers applied to all files
- Config schema defined (Pydantic)
- Test structure established
- Default `router.yaml` created

⏳ **Phase 2 - Config Loading (Next)**
- Implement YAML loading
- Implement env override logic
- Implement JSON parsing for whitelist
- Write and pass config loader tests

⏳ **Phase 3 - Core Logic**
- Implement engine selection
- Implement health probes
- Implement Ollama adapter

⏳ **Phase 4 - API Layer**
- Implement FastAPI routes
- Implement error handling
- UI compatibility testing

---

## Migration from Spark Router

### What Changed

| Aspect | Old (Spark) | New (RouterNext) |
|--------|-------------|------------------|
| **Location** | `~/gepetto-spark/router` | `Gepetto/services/router` |
| **Config** | Hardcoded `127.0.0.1` in backends.yaml | Config-driven, no hardcoding |
| **Platform** | Linux ARM64 only | Windows + Linux |
| **Endpoints** | Same | Same (backward compatible) |

### UI Changes Required

**Old `config.js`:**
```javascript
const ROUTER_URL = "http://spark-509a.local:8000";
```

**New `config.js`:**
```javascript
const ROUTER_URL = process.env.ROUTER_URL || "http://127.0.0.1:8000";
```

No other UI changes required - API is backward compatible.

---

## Troubleshooting

### Router won't start

1. Check config file exists: `ls config/router.yaml`
2. Validate YAML syntax: `python -c "import yaml; yaml.safe_load(open('config/router.yaml'))"`
3. Check port not in use: `netstat -ano | findstr :8000` (Windows)

### Backend always unhealthy

1. Check Ollama is running: `curl http://127.0.0.1:11434/api/tags`
2. Check `base_url` in config matches Ollama host
3. Check firewall allows connection

### Engine not found

1. Check `engine` ID matches `engines[].id` in config
2. Check `default_engine` exists if engine not specified in request

---

## Future Roadmap (v2+)

- **Streaming:** SSE support for real-time token streaming
- **External LLMs:** OpenAI/Anthropic adapters
- **Direct Connect:** Client connects directly to backend after handshake
- **Advanced Discovery:** Automatic backend detection via agents

---

**Maintainer:** Mirko Kubin  
**Branch:** `feature/phase-2.8-router-vnext`  
**Last Updated:** 2026-01-06
