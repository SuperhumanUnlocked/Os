# Router vNext - Fact Sheet

**Component:** Gepetto.EC.Router  
**Fact Sheet Version:** v2.2.0
**Describes Code Version:** BL-143 AP-1 WO-1
**Last Updated:** 2026-09-04
**Maintainer:** Mirko Kubin
**Status:** Stable

---

## Interface

### Legacy Endpoints (`/api/*` — router.yaml engines)

| Endpoint | Method | Purpose | Response |
|----------|--------|---------|----------|
| `/api/models` | GET | List configured engines | `{"engines": [{"id", "display_name", "available", ...}]}` |
| `/api/health` | GET | Service + backend health (cached) | `{"status": "starting|healthy|degraded|unhealthy|stopped", "backends": {...}}` |

### Heavy Slot Endpoints (`/api/heavy/*`)

| Endpoint | Method | Purpose | Response |
|----------|--------|---------|----------|
| `/api/heavy/profiles` | GET | List Heavy profiles (live from Registry) | `{"profiles": [{"id", "runtime", "display", "model_name", "max_seq_len", "capabilities"}]}` |
| `/api/heavy/status` | GET | Current slot state | `{"state", "active_profile_id", "since", "activity", "warnings"}` |
| `/api/heavy/load` | POST | Start profile (async, 202) | `{"ok": true, "message": "..."}` |
| `/api/heavy/stop` | POST | Stop profile (idempotent) | `{"ok": true, "was_running", "was_cancelled"}` |
| `/api/heavy/resolve-preview` | POST | Preview parameter resolution | `HeavyResolvePreviewResponse` (ok/agent_down/agent_error via `status`, all 200; `effective_launch`/`ui_schema` opaque pass-through) |
| `/api/heavy/chat` | POST | Chat with Heavy runtime | `{"content", "model", "tokens", "context_trimmed", "messages_dropped"}` |

### RuntimeLaunch projection endpoints

| Endpoint | Method | Purpose | Response |
|----------|--------|---------|----------|
| `/api/profiles` | GET | Read-only productive profile/status projection | `RuntimeProfileDTO[]` |
| `/api/clients/{slot_id}/status` | GET | Per-slot active profile/status projection | `ClientRuntimeStatusDTO` |

There is no `/api/profiles/{profile_id}` write route. `RuntimeProfileDTO`
contains identity, display, `worker_capable`, lifecycle status, and the
Assessment-owned read-only `kv_cache_budget_ui_max` operator ceiling. It does
not project writable `*_ui_value` fields or other launch/UI-value columns.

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

### router.yaml (Router-owned: backends, engines, health)

| Key | Purpose |
|-----|---------|
| `backends[]` | Backend definitions (id, base_url, health_endpoint, required, lifecycle, runtime_id) |
| `engines[]` | Engine definitions (id, backend, model) |
| `runtime.cors_origins[]` | Additive Router-owned CORS origins; Access origin is derived first |
| `runtime.log_level` | Router logging level |
| `health.*` | cache_ttl_s, http_timeout_s, retry_backoff_s |

### Registry DB (Heavy + Ollama — primary source)

Heavy profiles and Ollama models come from S0 Registry DB
(`EC/registry/data/registry.db`). RuntimeManager reads per-request via a fresh
`RegistryStore`. Registry owns Heavy `max_seq_len`, all four known capability
flags, and warmup values. Router validates those facts and projects them
directly: missing/invalid sequence length or capability data raises sanitized
`RegistryProfileProjectionError`; malformed capability JSON first fails the
Registry semantic boundary. Router supplies no `8192`, capability, or warmup
fallback. Status write-back remains fire-and-forget.

| ENV Variable | Overrides | Purpose |
|---|---|---|
| `GEPETTO_SPARK_ENDPOINT` | Transitional runtime-target supplier | Full Agent URL and MainHost-routable address |

Router bind host and port are projected exclusively from typed
`services.router.*`; the Access origin is derived from typed
`services.access.*`. `router.yaml` cannot declare bind host/port and carries
only Router-owned backend, engine, health, logging, and additive CORS facts.
Any legacy `ROUTER_*` variable causes a sanitized `RouterConfigError`; the
retired namespace is never interpreted or silently ignored. Runtime
connectivity is projected through the typed neutral contract. Agent, Ollama,
and Registry Heavy consumers carry semantic capability plus `mainhost` network
context; Registry Heavy port/path/health facts remain unchanged.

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
- **ProfileConfig:** strict projection model; Registry-owned `max_seq_len`,
  `WarmupConfig`, and all known `CapabilitiesConfig` flags are required
- **Alive-Guard:** Agent2 container liveness check (`/runtime/container/{name}/running`); aborts health poll early if container exited. Boolean compatibility probe — NOT a BL-143 reconciliation observer (no uncertainty, no incarnation identity)
- **Physical Runtime Observation (BL-143):** `core/_observation.observe_runtime(agent_url, workload_name)` → `RuntimeObservation` from Agent `GET /runtime/workload/{name}/observation`. Device-neutral and typed: `presence` (`ALIVE`/`ABSENT`/`INDETERMINATE`), `instance_id` (opaque incarnation identity, present **iff** `ALIVE`, exact-comparison, differs after a recreate), `readiness` (independent axis, never derived from presence), `physical_evidence` (`facts` + `diagnostic`), `observed_at`. TOTAL: transport error, timeout, HTTP error, non-JSON body, schema violation and a reply about the wrong workload all yield `INDETERMINATE` with a diagnostic — never `ABSENT`, and no exception escapes. The contract is MIRRORED from the Device Agent (separate deployables) and must change in lockstep
- **Context Truncation:** Drops oldest messages (keeps system + last) to fit `max_seq_len`
- **Agent Resolve:** Agent2 must return a complete validated launch; only
  `kv_cache_budget` may be overridden. Agent unavailability, invalid/incomplete
  resolve data, or Registry↔Spec profile/runtime/container/script/context
  disagreement aborts before execution with a named sanitized error.
- **Live Registry Reads:** Profiles from fresh RegistryStore per-request (no stale cache)

---

## Invariants

- Registry DB MUST exist at startup (fail-fast, no YAML fallback)
- Max 1 Heavy profile active at a time (exclusive slot, S0-enforced)
- Profile list MUST reflect current Registry state (no stale cache)
- Registry-owned profile facts MUST fail projection when missing or invalid;
  Router MUST NOT substitute `max_seq_len`, capabilities, or warmup values
- Agent2 MUST be sole execution adapter (no SSH, AD-3.18)
- Ollama lifecycle endpoints MUST NOT update S0 status (thin proxy only)
- Status write-back to S0 MUST be fire-and-forget
- RuntimeLaunch profile metadata is read-only; Router MUST NOT persist UI launch
  preferences into Registry profile rows
- Heavy status with no active runtime/profile identifiers MUST NOT be presented
  as an unknown running profile; STARTING remains attributable to its requested
  typed profile
- A failure to observe MUST NOT be reported as absence: only a successful
  observation may yield `ABSENT`
- `ALIVE` MUST carry an incarnation identity; a name or a port is never an
  identity (both survive a recreate). `ALIVE` without one is `INDETERMINATE`
- Readiness MUST NOT be derived from presence

---

## Gotchas

- **Ollama VRAM:** Ollama models stay in VRAM → Heavy start can OOM. Unload first.
- **Agent Down:** every Heavy load aborts; there is no no-override/empty-argv fallback.
- **Container Names:** Registry container_name MUST match start script output. Mismatch breaks alive-guard.
- **Health Cold Start:** `/api/health` returns `"starting"` until first probe. UI must handle.

---

## Directory Structure

```
Gepetto/EC/router/
├── service.py                          # FastAPI app, lifespan
├── api/
│   ├── routes.py                       # /api/models, /api/health
│   ├── heavy.py                        # /api/heavy/* (6 endpoints)
│   ├── ollama.py                       # /api/ollama/* (5 endpoints)
│   └── models.py                       # Shared Pydantic models
├── core/
│   ├── runtime_manager.py              # Heavy Slot orchestrator
│   ├── _agent_helpers.py               # Agent2 HTTP (resolve, start, stop, failure)
│   ├── _health.py                      # Health polling, warmup, alive-guard
│   ├── _observation.py                 # BL-143 typed runtime observation client
│   ├── engine.py                       # Legacy engine selection + fallback
│   └── health.py                       # HealthProber (legacy backends)
├── config/
│   ├── router.yaml                     # Legacy engine config
│   ├── loader.py, schema.py            # router.yaml loader + schema
│   └── runtimes_loader.py, runtimes_schema.py  # Registry mapping + Pydantic
└── tests/
```

---

## Test/Smoke

```powershell
cd D:\Gepetto_Os
uv run --locked python -m pytest Gepetto\EC\router\tests\ -v

curl http://127.0.0.1:8000/api/health
curl http://127.0.0.1:8000/api/heavy/status
curl http://127.0.0.1:8000/api/ollama/status
```

---

## Start

```powershell
# Via Workbench (recommended)
cd D:\Gepetto_Os
Gepetto\bin\gepetto.cmd start

# Standalone
cd D:\Gepetto_Os\Gepetto
$env:PYTHONPATH = "D:\Gepetto_Os"
uv run --locked python -m Gepetto.EC.router.service
```
