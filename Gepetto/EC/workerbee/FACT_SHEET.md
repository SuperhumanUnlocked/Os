# S5 Worker Bee - Fact Sheet

**Component:** Gepetto.EC.WorkerBee  
**Fact Sheet Version:** v1.0.2
**Describes Code Version:** `c5764141`  
**Last Updated:** 2026-09-19
**Maintainer:** Mirko Kubin  
**Status:** Production-Ready

---

## Interface

### HTTP Endpoints (Port 8300, NOT Caddy-exposed)

| Endpoint | Method | Purpose | Response |
|----------|--------|---------|----------|
| `/run` | POST | Execute worker task (from M² only) | WorkerResult |
| `/health` | GET | Health check | `{"status": "healthy"}` |

**Not Caddy-exposed** — M² is sole entry point (AD-3.2). S5 receives governance bundle inline from M² (AD-3.6).

### `/run` Request

```json
{
  "task": "string",
  "model_id": "string",
  "correlation_id": "string",
  "governance_bundle": {
    "profile": {
      "model_display_name": "string",
      "runtime": "vllm",
      "model_id": "string",
      "capabilities": ["chat", "tool_use"],
      "context_limit": 32768,
      "max_tokens": 4096,
      "temperature": 0.7
    },
    "permissions": {
      "allowed_tools": ["access_list", "access_read_preview"]
    },
    "limits": {
      "max_turns": 15,
      "max_single_tool_result_chars": 12000,
      "max_write_ops_per_task": 10
    }
  },
  "bootstrap": {
    "system_prompt": "You are a Gepetto Worker Bee.",
    "pre_task_context": null
  },
  "llm_endpoint": "http://192.168.50.151:8001/v1"
}
```

`llm_endpoint` from M² overrides default `vllm_base_url` (dynamic from Registry). `client_id` is NOT a request field — it is injected by S5 at S1 tool calls (governance, never exposed to LLM). Tool exposure is allowlist-only — `permissions.allowed_tools` fully determines the worker's tool surface (no deny axis).

---

## Architecture

### Worker Loop (multi-turn agentic cycle)

```
RECEIVE → Preflight → LOOP (LLM → Tools → Stagnation) → TERMINATE → WorkerResult
```

| Component | Purpose |
|-----------|---------|
| `worker_loop.py` | Orchestration only: turn loop, mutable turn state, terminations, think tracking (transport extracted 2026-07-10, BL-097 slice) |
| `llm_client.py` | One OpenAI-compatible LLM HTTP request (`call_llm`, injectable `post_fn`) |
| `tool_executor.py` | Tool HTTP execution: endpoint resolve, 200/202 dispatch, one-time read reissue |
| `approval_polling.py` | Write/read approval polling → typed `ApprovalDecision`; owns poll constants + `ACCESS_CLIENT_ID` |
| `tool_result_projection.py` | Pure projection: one tool-name registry (9 read tools) consuming S1 `reduction.events`, event-chain guidance, tool-data budget, governance stripping, lean LLM content |
| `tool_decode.py` | Failure decode funnel (`decode_tool_failure`, `decode_poll_failure` → FailureClass) |
| `loop_control.py` | Loop budgets / strike logic (`LoopControlState` + decision DTO) |
| `preflight.py` | S1 health, runtime health + model loaded, bootstrap budget (AD-3.10) |
| `tool_schema.py` | Two-layer schema: canonical tool defs + OpenAI Function Calling formatter (11 tools, write-tool set) |
| `turn_degeneration.py` | Detects stuck loops: identical calls (3x), consecutive errors (3x), empty turns (2x) |
| `result_envelope.py` | Domain contracts: ToolResultEnvelope (AD-3.3 pipeline), WorkerResult, GovernanceBundle, error taxonomy |
| `http_adapter.py` | FastAPI service (port 8300), Pydantic→domain conversion |

### Execution Flow

- S5 calls **LLM** (vLLM/TRT on Spark) via OpenAI-compatible `/v1/chat/completions`
- S5 calls **S1** (Access Service) via HTTP for tool execution (read/write files)
- S5 does **NOT** call back to M² during execution
- Governance fields (`client_id`) injected at tool execution, never in LLM messages
- Think blocks extracted and tracked (metadata always, content debug-only)
- Tool results processed through AD-3.3 pipeline: one projection registry reads the S1 `reduction.events`, budgets tool data only (12,000 chars; `reduction` and guidance are outside it), appends its own `worker_char_budget` / `worker_structural_budget` event only after an actual removal, and derives `continuation_hint` from the whole event chain within the Tool Catalog bounds (BL-128)
- Write operations: HTTP 202 → blocking poll on `/ops/pending/{request_id}` (AD-3.17)

---

## Config

| Source | Purpose |
|--------|---------|
| Typed `Gepetto.config` projection | S1 URL, Worker bind, and neutral Heavy capability projection for the startup-only fallback; invalid static config fails rather than becoming local defaults |
| Governance bundle (from M²) | Profile, permissions, limits (per-request, inline AD-3.6) |

`llm_endpoint` from M² remains the explicit per-request vLLM transport and
wins over the startup projection. Static hydration verifies the Bootstrap
campaign fingerprint when supplied.

The former `execution_profiles.yaml`, loader/model, startup load, and static
`--max-model-len` preflight are retired. `result_envelope.resolve_context_budget()`
is the sole Worker ceiling resolver. It consumes the governed `context_limit`
and M²'s RUNNING-only `runtime_context_ceiling`; no Worker launch copy remains.

---

## Dependencies

| Dependency | Purpose | Failure Mode |
|------------|---------|--------------|
| LLM endpoint (Spark, dynamic) | `/v1/chat/completions` | Task fails (preflight: vllm_health) |
| S1 Access (localhost:8100) | Tool execution (HTTP) | Task fails (preflight: s1_health) |

**Used By:** M² only (via HTTP `/run`). Verified — no other consumer references `:8300` outside of tests and config.

---

## Invariants

- S5 MUST NOT be Caddy-exposed — M² is sole entry point
- S5 MUST NOT call back to M² during execution
- Messages array MUST NOT include governance/client data in LLM calls
- Tool results MUST pass through AD-3.3 pipeline
- `continuation_hint` is Worker assistance, not wire truth: generated from the reduction chain, output only, never parsed; it names only parameters the tool exposes, in range, and invents no line offset
- `reduction` is consumed, never forwarded to the model; the full chain (tool events, then the Worker's) is kept on `ToolResultEnvelope.reduction_events` and stays out of `envelope_to_result`
- All termination paths MUST produce a WorkerResult (never raise)
- `client_id` MUST be injected at S1 tool calls, not in LLM messages
- Write operations MUST poll for approval (AD-3.17), never auto-execute

---

## Gotchas

- **Synchronous execution** — blocking poll on writes (AD-3.17), 45s timeout, 5s interval
- **Messages array grows per turn** — ~4 chars/token heuristic for context budget
- **Stagnation detection** — kills loop on 3x identical / 3x errors / 2x empty
- **`llm_endpoint` per-request** — M² passes dynamic endpoint from Registry; overrides startup default
- **Bootstrap budget** — 12000 chars combined (system_prompt + pre_task_context), AD-3.10

---

## Directory Structure

```
Gepetto/EC/workerbee/
├── http_adapter.py           # FastAPI (port 8300)
├── worker_loop.py            # Orchestration (turn loop + state)
├── llm_client.py             # LLM HTTP call
├── tool_executor.py          # Tool HTTP execution + reissue
├── approval_polling.py       # Approval polling → ApprovalDecision
├── tool_result_projection.py # Result/LLM projection (pure)
├── tool_decode.py            # Failure decode funnel
├── loop_control.py           # Loop budgets / strikes
├── preflight.py              # S1/runtime health + bootstrap checks
├── tool_schema.py            # Canonical defs + OpenAI formatter
├── turn_degeneration.py      # Stuck loop detection
├── result_envelope.py        # WorkerResult, envelopes, error taxonomy
└── tests/
    └── integration/
```

---

## Start

```powershell
cd D:\Gepetto_Os\Gepetto
$env:PYTHONPATH = "D:\Gepetto_Os"
uv run --locked python -m Gepetto.EC.workerbee.http_adapter
```

## Test/Smoke

```powershell
cd D:\Gepetto_Os
uv run --locked python -m pytest Gepetto\EC\workerbee\tests\ -v

curl http://127.0.0.1:8300/health
```
