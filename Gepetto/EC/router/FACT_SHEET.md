# Router vNext - Fact Sheet

**Component:** Gepetto.EC.Router  
**Fact Sheet Version:** v2.0.0  
**Describes Code Version:** v1.2.0  
**Last Updated:** 2026-04-12  
**Maintainer:** Mirko Kubin  
**Status:** Stable (51+ tests)

---

## Interface

### Legacy Endpoints (`/api/*` — router.yaml engines)

| Endpoint | Method | Purpose | Response |
|----------|--------|---------|----------|
| `/api/models` | GET | List configured engines | `{"engines": [{"id", "display_name", "available", ...}]}` |
| `/api/health` | GET | Service + backend health (cached) | `{"status": "starting|healthy|degraded|unhealthy", "backends": {...}}` |
| `/api/chat` | POST | Chat completion (non-streaming) | `{"content", "model", "engine", "tokens"}` |

### Heavy Slot Endpoints (`/api/heavy/*`)

| Endpoint | Method | Purpose | Response |
|----------|--------|---------|----------|
| `/api/heavy/profiles` | GET | List Heavy profiles (live from Registry) | `{"profiles": [{"id", "runtime", "display", "model_name", "max_seq_len", "capabilities"}]}` |
| `/api/heavy/status` | GET | Current slot state | `{"state", "active_profile_id", "since", "activity", "warnings"}` |
| `/api/heavy/load` | POST | Start profile (async, 202) | `{"ok": true, "message": "..."}` |
| `/api/heavy/stop` | POST | Stop profile (idempotent) | `{"ok": true, "was_running", "was_cancelled"}` |
| `/api/heavy/resolve-preview` | POST | Preview parameter resolution | Agent resolve payload or degraded response |
| `/api/heavy/chat` | POST | Chat with Heavy runtime | `{"content", "model", "tokens", "context_trimmed", "messages_dropped"}` |

### Ollama Endpoints (`/api/ollama/*`)

| Endpoint | Method | Purpose | Response |
|----------|--------|---------|----------|
| `/api/ollama/models` | GET | Installed Ollama models (via Agent2) | `{"models": [{"id", "display"}]}` |
| `/api/ollama/chat` | POST | Chat via Ollama | `{"content", "model", "tokens"}` |
| `/api/ollama/start` | POST | Start Ollama daemon via Agent2 | `{"status": "started"}` |
| `/api/ollama/stop` | POST | Stop Ollama daemon via Agent2 | `{"status": "stopped"}` |
| `/api/ollama/status` | GET | Ollama daemon status via Agent2 | `{"active": true|false}` |

### Quick Examples

```bash
# Health
curl http://127.0.0.1:8000/api/health

# Heavy: Load profile
curl -X POST http://127.0.0.1:8000/api/heavy/load \
  -H "Content-Type: application/json" \
  -d '{"profile_id": "vllm-qwen32b-fp4"}'

# Heavy: Chat
curl -X POST http://127.0.0.1:8000/api/heavy/chat \
  -H "Content-Type: application/json" \
  -d '{"messages": [{"role": "user", "content": "Hello"}], "temperature": 0.7, "max_tokens": 2048}'

# Ollama: Lifecycle (via Agent2)
curl -X POST http://127.0.0.1:8000/api/ollama/start
curl http://127.0.0.1:8000/api/ollama/status
```

---

## State

**No persistent state.** All state is in-memory, reset on restart.

| State | Location | Details |
|-------|----------|---------|
| Heavy Slot | `RuntimeManager` | STOPPED → STARTING → CHECKING → WARMING → READY → STOPPING → STOPPED; ERROR from any |
| Health Cache | `HealthProber._cache` | TTL-based, exponential backoff (30s → 600s cap) |
| Profiles | S0 Registry DB | Per-request fresh `RegistryStore` (WAL-safe, no startup cache) |

**Exclusivity:** Max 1 Heavy profile active. `try_begin_load()` gates concurrency. S0 enforces exclusive slot atomically.

---

## Config

### router.yaml (Legacy — Ollama engines)

| Key | Purpose |
|-----|---------|
| `backends[]` | Backend definitions (id, base_url, health_endpoint, required) |
| `engines[]` | Engine definitions (id, backend, model, fallback_engine) |
| `runtime.default_engine` | Fallback when no engine specified |
| `health.*` | cache_ttl_s, http_timeout_s, retry_backoff_s |

### Registry DB (Heavy + Ollama — primary source)

Heavy profiles and Ollama models from S0 Registry DB (`EC/registry/data/registry.db`). RuntimeManager reads per-request via fresh `RegistryStore` (BL-002). Status write-back fire-and-forget.

| ENV Variable | Overrides | Purpose |
|---|---|---|
| `GEPETTO_SPARK_HOST` | Registry spark.host | Spark IP portability |
| `GEPETTO_SPARK_ENDPOINT` | Agent URL | Full Agent2 URL |

**Legacy:** `runtimes.yaml` → `runtimes.yaml.legacy` (not loaded at runtime).

---

## Dependencies

| Dependency | Purpose | Failure Mode |
|------------|---------|--------------|
| S0 Registry DB (local SQLite) | Profile data, status write-back | FATAL at startup |
| Agent2 (spark:8000) | `/resolve`, `/runtime/*`, `/report-failure` | Heavy load aborted, Ollama lifecycle 503 |
| Ollama (spark:11434) | Always-on LLM inference | Legacy engines degraded |
| Caddy (localhost:8080) | Reverse proxy | UI cannot reach Router |

**Used By:** Gepetto Workbench UI (via Caddy `/router/*`), M² (messages passthrough for tools:false profiles)

---

## Key Concepts

- **Heavy Slot:** Exclusive GPU slot — only one vLLM/TRT container at a time
- **ProfileConfig:** Pydantic model with typed fields (WarmupConfig, CapabilitiesConfig, Literal runtime)
- **Alive-Guard:** Agent2 container liveness check (`/runtime/container/{name}/running`); aborts health poll early if container exited
- **Context Truncation:** Drops oldest messages (keeps system + last) to fit `max_seq_len`
- **Agent Resolve:** Agent2 validates/clamps overrides before launch; safe defaults if agent down
- **Live Registry Reads:** Profiles from fresh RegistryStore per-request (no stale cache)

---

## Invariants

- Registry DB MUST exist at startup (fail-fast, no YAML fallback)
- Max 1 Heavy profile active at a time (exclusive slot, S0-enforced)
- Profile list MUST reflect current Registry state (no stale cache)
- Agent2 MUST be sole execution adapter (no SSH, AD-3.18)
- Ollama lifecycle endpoints MUST NOT update S0 status (thin proxy only)
- Status write-back to S0 MUST be fire-and-forget

---

## Gotchas

- **Ollama VRAM:** Ollama models stay in VRAM → Heavy start can OOM. Unload first.
- **Agent Down + Overrides:** Agent2 unreachable + overrides specified → load ABORTED. Without overrides → safe defaults.
- **Container Names:** Registry container_name MUST match start script output. Mismatch breaks alive-guard.
- **Health Cold Start:** `/api/health` returns `"starting"` until first probe. UI must handle.
- **Module path:** `Gepetto.EC.router` (some file headers still reference old `Gepetto.services.router`)

---

## Directory Structure

```
Gepetto/EC/router/
├── service.py                          # FastAPI app, lifespan
├── api/
│   ├── routes.py                       # /api/models, /api/health, /api/chat
│   ├── heavy.py                        # /api/heavy/* (6 endpoints)
│   ├── ollama.py                       # /api/ollama/* (5 endpoints)
│   └── models.py                       # Shared Pydantic models
├── core/
│   ├── runtime_manager.py              # Heavy Slot orchestrator
│   ├── _agent_helpers.py               # Agent2 HTTP (resolve, start, stop, failure)
│   ├── _health.py                      # Health polling, warmup, alive-guard
│   ├── engine.py                       # Legacy engine selection + fallback
│   └── health.py                       # HealthProber (legacy backends)
├── config/
│   ├── router.yaml                     # Legacy engine config
│   ├── runtimes.yaml.legacy            # Archived (replaced by Registry)
│   ├── loader.py, schema.py            # router.yaml loader + schema
│   └── runtimes_loader.py, runtimes_schema.py  # Registry mapping + Pydantic
├── adapters/
│   └── ollama.py                       # Ollama API adapter
└── tests/                              # 51+ tests (7 files)
```

---

## Test/Smoke

```powershell
cd D:\Lab
.\Gepetto\venv\Scripts\python.exe -m pytest Gepetto\EC\router\tests\ -v

curl http://127.0.0.1:8000/api/health
curl http://127.0.0.1:8000/api/heavy/status
curl http://127.0.0.1:8000/api/ollama/status
```

---

## Start

```powershell
# Via Workbench (recommended)
cd D:\Lab\Gepetto
.\Start_Gepetto_Workbench.ps1

# Standalone
cd D:\Lab\Gepetto
$env:PYTHONPATH = "D:\Lab"
.\venv\Scripts\python.exe -m uvicorn Gepetto.EC.router.service:app --host 127.0.0.1 --port 8000
```
