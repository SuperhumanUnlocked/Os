# S5 Worker Bee - Fact Sheet

**Component:** Gepetto.EC.WorkerBee  
**Fact Sheet Version:** v1.0.0  
**Describes Code Version:** v0.1.0  
**Last Updated:** 2026-04-12  
**Maintainer:** Mirko Kubin  
**Status:** Production-Ready (195 tests)

---

## Interface

### HTTP Endpoints (Port 8300, NOT Caddy-exposed)

| Endpoint | Method | Purpose | Response |
|----------|--------|---------|----------|
| `/run` | POST | Execute worker task (from M² only) | WorkerResult (WP 3.1 §3.7) |
| `/health` | GET | Health check | `{"status": "ok"}` |

**Not Caddy-exposed** — M² is sole entry point (AD-3.2). S5 receives governance bundle inline from M² (AD-3.6).

### `/run` Request

```json
{
  "task": "string",
  "model_id": "string",
  "governance": { "system_prompt": "...", "tools": [...], "constraints": {...} },
  "llm_endpoint": "http://...:8001",
  "client_id": "gepetto_ui"
}
```

`llm_endpoint` from M² overrides default `vllm_base_url` (AP-5, dynamic from Registry).

---

## Architecture

### Worker Loop (multi-turn agentic cycle)

```
RECEIVE → Preflight → LOOP (LLM → Tools → Stagnation) → TERMINATE → WorkerResult
```

| Component | Purpose |
|-----------|---------|
| `worker_loop.py` | Core multi-turn cycle: LLM calls, tool execution, stagnation check |
| `preflight.py` | Task validation, context budget check, tool availability |
| `tool_schema.py` | OpenAI-compatible tool definitions from S1 capabilities |
| `stagnation.py` | Detects stuck loops (repeated actions, no progress) |
| `result_envelope.py` | WorkerResult assembly: final_answer, tool_log, telemetry, termination reason |
| `execution_profiles.py` | Per-model execution config (max_turns, temperature, etc.) |
| `http_adapter.py` | FastAPI service (port 8300) |

### Execution Flow

- S5 calls **LLM** (vLLM/TRT on Spark) via OpenAI-compatible `/v1/chat/completions`
- S5 calls **S1** (Access Service) via HTTP for tool execution (read/write files)
- S5 does **NOT** call back to M² during execution
- Governance fields (`client_id`) injected at tool execution, never in LLM messages
- Think blocks extracted and tracked (metadata always, content debug-only)
- Tool results processed through AD-3.3 pipeline (Phase 1 = truncation)

---

## Config

| Source | Purpose |
|--------|---------|
| `profiles/execution_profiles.yaml` | Per-model execution config (max_turns, temperature, token limits) |
| `config/runtime.json` | `vllm_base_url`, `s1_base_url` defaults |
| Governance bundle (from M²) | System prompt, tool config, constraints (per-request) |

---

## Dependencies

| Dependency | Purpose | Failure Mode |
|------------|---------|--------------|
| LLM endpoint (Spark, dynamic) | `/v1/chat/completions` | Task fails |
| S1 Access (localhost:8100) | Tool execution (HTTP) | Write tools unavailable |

**Used By:** M² only (via HTTP `/run`)

---

## Invariants

- S5 MUST NOT be Caddy-exposed — M² is sole entry point
- S5 MUST NOT call back to M² during execution
- Messages array MUST NOT include governance/client data in LLM calls
- Tool results MUST pass through AD-3.3 pipeline
- All termination paths MUST produce a WorkerResult
- `client_id` MUST be injected at S1 tool calls, not in LLM messages

---

## Gotchas

- **Synchronous execution** — blocking poll (AD-3.17). Async deferred to Phase 3.x.
- **Messages array grows per turn** — ~4 chars/token heuristic for budget
- **Stagnation detection** — kills loop if repeated identical tool calls detected
- **`llm_endpoint` per-request** — M² passes dynamic endpoint from Registry; overrides startup default

---

## Directory Structure

```
Gepetto/EC/workerbee/
├── http_adapter.py           # FastAPI (port 8300)
├── worker_loop.py            # Core agentic loop
├── preflight.py              # Task validation, budget check
├── tool_schema.py            # OpenAI tool definitions
├── stagnation.py             # Stuck loop detection
├── result_envelope.py        # WorkerResult assembly
├── execution_profiles.py     # Per-model config loader
├── profiles/
│   └── execution_profiles.yaml
└── tests/                    # 195 tests
```

---

## Start

```powershell
cd D:\Lab\Gepetto
$env:PYTHONPATH = "D:\Lab"
.\venv\Scripts\python.exe -m Gepetto.EC.workerbee.http_adapter
```

## Test/Smoke

```powershell
cd D:\Lab
.\Gepetto\venv\Scripts\python.exe -m pytest Gepetto\EC\workerbee\tests\ -v

curl http://127.0.0.1:8300/health
```
