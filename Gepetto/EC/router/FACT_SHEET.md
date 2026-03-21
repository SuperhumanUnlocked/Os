# Router vNext - Fact Sheet

**Component:** Gepetto.Services.Router  
**Fact Sheet Version:** v1.0.0  
**Describes Code Version:** v1.2.0  
**Last Updated:** 2026-02-07  
**Maintainer:** Mirko Kubin  
**Status:** Production-Ready (42→37 tests after obsolete test removal)

---

## Architecture

| Layer | Files | Purpose |
|-------|-------|---------|
| Presentation | `service.py`, `api/routes.py`, `api/heavy.py`, `api/ollama.py`, `api/models.py` | FastAPI endpoints |
| Core | `core/runtime_manager.py`, `core/engine.py`, `core/health.py` | State machine, engine selection, health probing |
| Infrastructure | `core/ssh_runner.py` | SSH command execution on Spark |
| Config | `config/router.yaml`, `config/runtimes.yaml`, `config/runtimes_schema.py` | YAML config + Pydantic schemas |
| Adapters | `adapters/ollama.py` | Ollama API adapter |

---

## Interface

### Legacy Endpoints (router.yaml engines)

| Endpoint | Method | Purpose | Response |
|----------|--------|---------|----------|
| `/api/models` | GET | List configured engines | `{"engines": [{"id", "display_name", "available", ...}]}` |
| `/api/health` | GET | Service + backend health (cached, non-blocking) | `{"status": "starting\|healthy\|degraded\|unhealthy", "backends": {"id": true\|false\|null}}` |
| `/api/chat` | POST | Chat completion (non-streaming only) | `{"content", "model", "engine", "tokens"}` |

### Heavy Slot Endpoints (exclusive runtime)

| Endpoint | Method | Purpose | Response |
|----------|--------|---------|----------|
| `/api/heavy/profiles` | GET | List Heavy profiles | `{"profiles": [{"id", "runtime", "display", "model_name", "max_seq_len", "capabilities"}]}` |
| `/api/heavy/status` | GET | Current slot state | `{"state", "active_profile_id", "since", "activity", "warnings"}` |
| `/api/heavy/load` | POST | Start profile (async, 202) | `{"ok": true, "message": "..."}` |
| `/api/heavy/stop` | POST | Stop profile (idempotent) | `{"ok": true, "was_running", "was_cancelled"}` |
| `/api/heavy/resolve-preview` | POST | Preview parameter resolution (no side effects) | Agent resolve payload or degraded response |
| `/api/heavy/chat` | POST | Chat with Heavy runtime | `{"content", "model", "tokens", "context_trimmed", "messages_dropped"}` |

### Ollama Endpoints

| Endpoint | Method | Purpose | Response |
|----------|--------|---------|----------|
| `/api/ollama/models` | GET | Curated Ollama model list | `{"models": [{"id", "display"}]}` |
| `/api/ollama/chat` | POST | Chat via Ollama | `{"content", "model", "tokens"}` |

### Quick Examples

```bash
# Health
curl http://127.0.0.1:8000/api/health

# Heavy: Load profile with overrides
curl -X POST http://127.0.0.1:8000/api/heavy/load \
  -H "Content-Type: application/json" \
  -d '{"profile_id": "vllm-qwen8b-fp4", "overrides": {"gpu_memory_utilization": 0.85}}'

# Heavy: Poll status
curl http://127.0.0.1:8000/api/heavy/status

# Heavy: Chat
curl -X POST http://127.0.0.1:8000/api/heavy/chat \
  -H "Content-Type: application/json" \
  -d '{"messages": [{"role": "user", "content": "Hello"}], "temperature": 0.7, "max_tokens": 2048}'

# Ollama: Chat
curl -X POST http://127.0.0.1:8000/api/ollama/chat \
  -H "Content-Type: application/json" \
  -d '{"model": "qwen2.5:32b", "messages": [{"role": "user", "content": "Hello"}]}'
```

---

## State

**No persistent state.** All state is in-memory, reset on restart.

| State | Location | Details |
|-------|----------|---------|
| Heavy Slot | `RuntimeManager` instance | State machine: STOPPED → STARTING → CHECKING → WARMING → READY → STOPPING → STOPPED, ERROR from any |
| Health Cache | `HealthProber._cache` | TTL-based, exponential backoff on failures (30s → 600s cap) |
| Config | `router.yaml` + `runtimes.yaml` | Loaded once at startup, immutable |

### Heavy State Machine

```
STOPPED → STARTING → CHECKING → WARMING → READY
                                              ↓
STOPPED ← STOPPING ←──────────────────────────┘
    ↑
  ERROR ← (any failure)
```

**Exclusivity:** Only one Heavy profile active at a time. `try_begin_load()` gates concurrency.

---

## Config

### router.yaml (Legacy)

| Key | Purpose |
|-----|---------|
| `backends[]` | Backend definitions (id, base_url, health_endpoint, required) |
| `engines[]` | Engine definitions (id, backend, model, fallback_engine) |
| `runtime.default_engine` | Fallback when no engine specified |
| `runtime.cors_origins` | CORS whitelist |
| `health.*` | cache_ttl_s, http_timeout_s, retry_backoff_s |

### runtimes.yaml (Heavy + Ollama)

| Key | Purpose |
|-----|---------|
| `spark.host` | Spark hostname/IP |
| `spark.ssh.*` | SSH credentials (user, key_path, port, timeout) |
| `spark.scripts_dir` | Remote script directory (`/opt/gepetto/profiles`) |
| `runtimes.ollama.models[]` | Curated Ollama models (id, display) |
| `runtimes.heavy.health_defaults` | Backoff schedule + hard timeout (600s) |
| `runtimes.heavy.profiles[]` | Profile definitions (see below) |

### Heavy Profile Fields

| Field | Purpose |
|-------|---------|
| `id` | Unique profile identifier |
| `runtime` | `vllm` or `tensorrt` |
| `container_name` | Docker container name on Spark |
| `start_script` / `stop_script` | Script names in `scripts_dir` |
| `endpoint` | Runtime HTTP endpoint (vLLM: 8001, TRT: 8002) |
| `health_url` | Health check URL |
| `max_seq_len` | Context window size (tokens) |
| `warmup.*` | Warmup prompt, max_tokens, timeout |
| `capabilities.*` | openai_chat, openai_models, tools, json_mode |

---

## Dependencies

**Requires:**
- Spark Agent (`spark:8000/resolve`, `/report-failure`) — parameter resolution, failure reporting
- Ollama (`spark:11434`) — always-on LLM inference
- SSH access to Spark — script execution, container inspection
- Caddy (`localhost:8080`) — reverse proxy, serves UI

**Used By:**
- Gepetto Workbench UI (via Caddy at `/router/*`)

**Python:**
- FastAPI, uvicorn, pydantic, httpx, pyyaml

---

## Key Concepts

- **Heavy Slot:** Exclusive GPU slot — only one vLLM/TRT container runs at a time
- **Profile:** Config bundle for a specific model+runtime combination (script, endpoint, limits)
- **Alive-Guard:** SSH-based container liveness check during health polling; aborts early if container exited
- **Context Truncation:** Drops oldest messages (keeping system + last) to fit within `max_seq_len`
- **Agent Resolve:** Spark-Agent validates/clamps overrides before launch; fallback to safe defaults if agent down
- **Health Backoff:** Exponential backoff on consecutive failures (30s, 60s, 120s, 300s, cap 600s)

---

## Gotchas

- **Ollama VRAM:** Ollama models stay in VRAM after use → Heavy Slot start can OOM. Unload Ollama models before starting large vLLM/TRT profiles.
- **Agent Down + Overrides:** If Spark-Agent is unreachable AND overrides are specified, load is ABORTED (overrides can't be validated). Without overrides → legacy start with safe defaults.
- **SSH Key:** Must exist at `%USERPROFILE%/.ssh/id_ed25519_gepetto` on Windows. SSHRunner validates on init.
- **Container Names:** `container_name` in runtimes.yaml MUST match what the start script creates. Mismatch breaks Alive-Guard.
- **Health Cold Start:** `/api/health` returns `"starting"` until first probe completes. UI must handle this state.
- **`vllm_stop.sh` shared:** All vLLM profiles use the same stop script with `container_name` as argument. Same for `trt_stop.sh`.

---

## Services & Ports

| Service | Port | Via Caddy |
|---------|------|-----------|
| Router vNext | 8000 | `/router/*` → `localhost:8000` |
| vLLM Runtime | 8001 (Spark) | — |
| TensorRT Runtime | 8002 (Spark) | — |
| Ollama | 11434 (Spark) | — |

---

## Start

```powershell
# Via Workbench (recommended — start.ps1 handles PYTHONPATH automatically, see WP 2.10.5)
cd <RepoRoot>\Gepetto
.\Gepetto_Start.ps1

# Standalone (development)
cd <RepoRoot>\Gepetto
$env:PYTHONPATH = "<RepoRoot>"
.\venv\Scripts\python.exe -m uvicorn Gepetto.services.router.service:app --host 127.0.0.1 --port 8000
```

> **Note:** Spark backends are optional. Without Spark connectivity, Router runs in degraded mode
> (backends show unhealthy). Remote Spark is activated via ENV overrides or `runtime.local.json`.

---

## Test

```powershell
cd <RepoRoot>\Gepetto
$env:PYTHONPATH = "<RepoRoot>"
.\venv\Scripts\python.exe -m pytest services\router\tests\ -v
```

| Test File | Tests | Covers |
|-----------|-------|--------|
| `test_engine.py` | 8 | Engine selection, fallback chains, circular detection |
| `test_health.py` | 8 | Health probing, cache TTL, retry logic |
| `test_ollama.py` | 8 | Ollama adapter, prompt conversion, error handling |
| `test_chat_integration.py` | 6 | E2E chat, engine resolution, streaming rejection |
| `test_config_loader.py` | 7 | YAML loading, env overrides, validation |
| **Total** | **37** | |

**Not covered:** RuntimeManager (state machine, SSH, Heavy lifecycle) — tested manually via Workbench.
