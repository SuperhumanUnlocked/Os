# S5 Worker Bee - Fact Sheet

**Component:** os_organism.EC.workerbee  
**Fact Sheet Version:** v2.2.0
**Status:** Production-Ready

---

## Interface

### HTTP Endpoints (`services.workerbee.port`: production 8300, Lane 1 18300, Lane 2 28300; NOT Caddy-exposed)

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
      "max_single_tool_result_chars": 12000
    }
  },
  "bootstrap": {
    "system_prompt": "You are a Gepetto Worker Bee.",
    "pre_task_context": null
  },
  "llm_endpoint": "http://<model-host>:8001/v1"
}
```

Further optional request fields: `governance_bundle.loop_policy` (`reason_map`, `failure_class_actions`, `turn_degeneration.{max_identical_signature, max_empty_turns}`, defaults 3 / 2; M² sends it from `MK/policies/worker_policy.yaml`, loaded by `M2/service.py`) and `debug_think_blocks` (default `false`; M² never sets it — an operator diagnosis switch that returns think-block content). `context_limit` has no default: a bundle without it is rejected at the boundary (`http_adapter.ProfileInfoModel`).

The `bootstrap` slots come from `MK/policies/worker_instructions.yaml` (M² maps its `system_prompt` into `bootstrap.system_prompt`; the example above is shortened). `llm_endpoint` from M² overrides default `vllm_base_url` (dynamic from Registry). `client_id` is NOT a request field — it is injected by S5 at S1 tool calls (governance, never exposed to LLM). Tool exposure is allowlist-only — `permissions.allowed_tools` fully determines the worker's tool surface (no deny axis); M² fills it per task with the Worker client's capability projection from MK grants, and S1's gate still decides every call.

`limits.max_write_ops_per_task` is accepted by the request model but M² does not send it: the per-task write cap is a Worker-local default of 10 (`http_adapter.LimitsModel`, `result_envelope.Limits`), enforced by the loop. An S1 error body's `failure_class` decides the decoded class whatever the HTTP status; the status only appears in the message prefix (`HTTP 409: …`). The one exception is a bare HTTP 422 without a `failure_class` (a request-model validation error): it decodes as `invalid_tool_args` and its message is the projected validation detail, not the `HTTP <code>:` prefix (`tool_decode.decode_tool_failure`).

---

## Architecture

### Worker Loop (multi-turn agentic cycle)

```
RECEIVE → Preflight → LOOP (LLM → Tools → Stagnation) → TERMINATE → WorkerResult
```

| Component | Purpose |
|-----------|---------|
| `worker_loop.py` | Orchestration only: turn loop, mutable turn state, terminations, think tracking |
| `llm_client.py` | One OpenAI-compatible LLM HTTP request (`call_llm`, injectable `post_fn`) |
| `tool_executor.py` | Tool HTTP execution: endpoint resolve, 200/202 dispatch, one-time read reissue |
| `approval_polling.py` | Write/read approval polling → typed `ApprovalDecision`; owns poll constants + `ACCESS_CLIENT_ID` |
| `tool_result_projection.py` | Pure projection: one tool-name registry (9 read tools) consuming S1 `reduction.events`, event-chain guidance, tool-data budget, governance stripping, lean LLM content (see [Tool-result projection](#tool-result-projection)) |
| `tool_decode.py` | Failure decode funnel (`decode_tool_failure`, `decode_poll_failure` → FailureClass) |
| `loop_control.py` | Loop budgets / strike logic (`LoopControlState` + decision DTO): per-failure-class budgets (`same_failure_class`, `same_call_signature`, `transient`) from the governed `failure_class_actions` |
| `preflight.py` | S1 health, runtime health + model loaded, bootstrap budget (AD-3.10) |
| `tool_schema.py` | Two-layer schema: canonical tool defs + OpenAI Function Calling formatter (16 worker tools from the Tool Catalog, write-tool set) |
| `turn_degeneration.py` | Detects stuck loops: the same tool call **succeeding** N times in a row (default 3) and N empty turns (default 2); thresholds come from the bundle's `loop_policy.turn_degeneration`. Repeated errors are not counted here — they belong to the `loop_control` budgets |
| `result_envelope.py` | Domain contracts: ToolResultEnvelope (AD-3.3 pipeline), WorkerResult, GovernanceBundle, error taxonomy |
| `http_adapter.py` | FastAPI service (`services.workerbee.port`: prod 8300 / L1 18300 / L2 28300), Pydantic→domain conversion |

### Execution Flow

- S5 calls **LLM** (vLLM/TRT on Spark) via OpenAI-compatible `/v1/chat/completions`
- S5 calls **S1** (Access Service) via HTTP for tool execution (read/write files)
- S5 does **NOT** call back to M² during execution
- Governance fields (`client_id`) injected at tool execution, never in LLM messages
- Think blocks extracted and tracked (metadata always, content debug-only)
- Tool results processed through the AD-3.3 pipeline: `tool_executor` hands every S1 200 body to `success_envelope_from_200`; `worker_loop` puts `llm_tool_content(envelope_to_result(...))` into the messages array (see [Tool-result projection](#tool-result-projection))
- Write operations: HTTP 202 → blocking poll on `/ops/pending/{request_id}` (AD-3.17)

---

## Tool-result projection

`tool_result_projection.py` turns one S1 200 body into the envelope (full, for the log) and the lean model view. It is pure: no HTTP, no loop import.

### Registry

- One tool-name registry, `_PROJECTIONS`, with 9 entries: `access_read`, `access_read_preview`, `access_read_tail`, `access_read_range`, `access_read_multi`, `access_list`, `access_search_content`, `access_tree`, `access_find`. Membership is the key set (`PROJECTED_TOOLS`); there is no second tool list.
- A tool outside the registry (or a non-JSON body) is passed through with the S1 governance wrapper stripped, budgeted, and given no guidance.
- The producer's `reduction` is read, validated against `ReductionEvent`, and consumed: it is never forwarded to the model. A malformed chain is not read in part — the result gets no guidance. `read_multi` consumes each entry's `reduction` and states the batch once.
- The wire is truth; guidance (`continuation_hint`) is Worker assistance derived from the event chain, the tool's domain counts, the Tool Catalog bounds and what is actually visible. It is output only and never parsed.

### Budget

- The per-result budget is the bundle's `limits.max_single_tool_result_chars` (default 12,000). It counts tool data only; `reduction`, guidance and the notice sit outside it.
- Reads: the file content is the data. Content over budget is cut to the budget and a `worker_char_budget` event (unit chars, limit, delivered, available) is appended after the tool's events.
- Collections: the body minus `reduction` and the governance wrapper is the data. Over budget, every top-level list loses the same fraction from the end (a list kept at all keeps at least one element) until the serialized body fits; scalars always survive. A `worker_structural_budget` event is appended only when items were actually removed — a body whose scalars alone exceed the budget is handed over whole, with no event.
- Nested lists are not shrunk: a tree keeps or drops each top-level node with its whole subtree.

### Guidance

Without a Worker cut:

| Tool | Wording (from the events) |
|------|---------------------------|
| read_preview | "Showing the first N of M lines." + "Continue with access_read_range from line N+1." |
| read_tail | "Showing the last N of M lines." + "Lines 1-(M-N) precede them; read them with access_read_range." |
| read_range | "The line limit returned N of the M existing lines in the requested range." + "Request the remaining lines with another access_read_range call." |
| byte cut (any read) | "Content was cut at the byte limit (X of Y bytes kept)." — no line offset; `access_read` points at access_read_range / access_read_preview |
| list | "Showing N of M entries; the listing was capped. List a subdirectory to see the rest." |
| search | "Showing N matches; the result cap was reached and more exist." + raise `max_results` or narrow — at `MAX_RESULTS[1]` (100) narrowing only |
| tree | entry cut: "Tree truncated at N entries (entry limit L)."; depth cut: "Directories at depth limit D have contents that were not listed."; both → subtree only; depth only → raise `max_depth` below 10, else "already at its maximum"; entry only → lower `max_depth` above 0, else subtree |
| find | result cut: "Find stopped at N matches (result limit)." + raise / narrow (ceiling-aware); scan cut: narrow path; depth: "…that depth limit is fixed. Run access_find on a subdirectory…" |
| read_multi | "Partly read: path (cuts); … and K more files. Read the rest of each with access_read_range or access_read_preview." — at most 5 paths named |

After a Worker cut the returned count is never presented as visible:

- **Reads:** one sentence — "Returned the first/last N of M lines" (range: "The line limit returned …"; no line window: "Returned N of M lines"), then any byte cut, then "only V of N chars are shown (through line L)". `L` is the last fully visible line, stated only when exact: the first content line is 1 for read/preview and `total_lines − lines_returned + 1` for tail; `access_read_range` does not echo its start, so `L` is omitted. The continuation starts at `L+1` (tail also names lines `1-(F−1)`); without `L` it is "Read a smaller line range…" (read: the bounded-section sentence).
- **Collections:** the tool sentence says "Returned …" / "… returned …" instead of "Showing", followed by "Only V of the N returned <items> fit the result limit and are shown." Tree counts every visible node against `entry_count` and names top-level directories dropped whole (at most 5, then "and K more") as the next `access_tree` target. read_multi marks a named entry whose result was dropped "returned but not shown".
- Guidance never names a parameter the tool does not expose (`max_entries`, Find depth), a value outside the Catalog bounds, or an offset the body does not prove.

### Model view

`llm_tool_content` carries `status`, `data` (governance wrapper stripped), for reads `lines_returned`, `total_lines`, `line_truncated`, `content_char_truncated`, `file_sha256` (only when non-null), `continuation_hint` for every registry tool that has one, and — when the Worker cut — `raw_truncated`, `original_chars`, `delivered_chars` and the notice "Result incomplete: D of O chars delivered. Narrow the scope and fetch again." It never carries `reduction`. Errors carry `error_type`, compact `message`, typed failure fields and `retryable`.

### Evidence and observability

- Worker behaviour is proven only through `envelope_to_result → llm_tool_content`: assertions on the envelope alone can pass while the model never sees the field.
- The full chain (tool events, then the Worker's) lives on `ToolResultEnvelope.reduction_events` and stays out of `envelope_to_result`, so it is not in `tool_call_log` or the Worker log; `tool_call_log` carries `processing_stage`, `original_chars` and `delivered_chars`. End-to-end observation of the chain is open work (BL-127).

---

## Config

| Source | Purpose |
|--------|---------|
| Typed `os_organism.config` projection | S1 URL, Worker bind, and neutral Heavy capability projection for the startup-only fallback; invalid static config fails rather than becoming local defaults |
| Governance bundle (from M²) | Profile, permissions, limits (per-request, inline AD-3.6) |

`llm_endpoint` from M² remains the explicit per-request vLLM transport and
wins over the startup projection. Static hydration verifies the Bootstrap
campaign fingerprint when supplied.

`result_envelope.resolve_context_budget()` is the sole Worker ceiling resolver.
It consumes the governed `context_limit` and M²'s RUNNING-only
`runtime_context_ceiling`; there is no Worker-local execution-profile file and
no launch-time `--max-model-len` copy.

---

## Dependencies

| Dependency | Purpose | Failure Mode |
|------------|---------|--------------|
| LLM endpoint (Spark, dynamic) | `/v1/chat/completions` | Task fails (preflight: vllm_health) |
| S1 Access (localhost `services.access.port`: prod 8100 / L1 18100 / L2 28100) | Tool execution (HTTP) | Task fails (preflight: s1_health) |

**Used By:** `/run` — M² only (`M2/service.py`, address from `services.workerbee`). `/health` — also read by the bootstrap campaign as the service's startup evidence (`EC/bootstrap/facts.py`, `URL /health`).

---

## Invariants

- S5 MUST NOT be Caddy-exposed — M² is sole entry point
- S5 MUST NOT call back to M² during execution
- Messages array MUST NOT include governance/client data in LLM calls
- Tool results MUST pass through AD-3.3 pipeline
- `continuation_hint` is Worker assistance, not wire truth: generated from the reduction chain, output only, never parsed; it names only parameters the tool exposes, in range, and invents no line offset
- `reduction` is consumed, never forwarded to the model; the full chain (tool events, then the Worker's) is kept on `ToolResultEnvelope.reduction_events` and stays out of `envelope_to_result`
- A Worker event is appended only after an actual removal, and always after the tool's events; the tool's events are never rewritten
- After a Worker cut, guidance never presents the tool's returned count as what is visible
- All termination paths MUST produce a WorkerResult (never raise)
- `client_id` MUST be injected at S1 tool calls, not in LLM messages
- Write operations MUST poll for approval (AD-3.17), never auto-execute
- HTTP MUST answer only the local host names: `os_organism.EC.contracts.local_host.LocalHostGuard` (BL-194 B0-2), the outermost layer: a request whose `Host` host part is not exactly `127.0.0.1`, `localhost` or `[::1]` (case-insensitive, any port) gets 421 `host_not_allowed` (400 `host_invalid` for a missing, repeated or malformed `Host`) before any route runs; no test host is admitted (`EC/bootstrap/tests/test_facts.py` binds this). In-process tests address the app as `http://127.0.0.1`
- A non-loopback bind (`services.workerbee.host`, e.g. `0.0.0.0` or a LAN address) is accepted by the configuration but serves nothing: a request sent to that address carries it as `Host` and gets 421 `host_not_allowed` from the Host guard. Keep `services.workerbee.host` on loopback (`127.0.0.1`, the default); a client on another machine reaches it through a forwarded local port (for example an SSH tunnel to `127.0.0.1`), so its requests arrive with a local `Host`.

---

## Gotchas

- **Synchronous execution** — blocking poll on writes (AD-3.17), 45 s timeout, 5 s interval; a read-session approval waits up to 180 s, 5 s interval; 3 consecutive poll 5xx fail fast instead of waiting out the window (`approval_polling.py`)
- **Messages array grows per turn** — ~4 chars/token heuristic for context budget
- **Stagnation detection** — ends the loop on 3 identical successful calls or 2 empty turns (defaults, governed); repeated errors end it through the failure-class budgets instead
- **`llm_endpoint` per-request** — M² passes dynamic endpoint from Registry; overrides startup default
- **Bootstrap budget** — 12000 chars combined (system_prompt + pre_task_context), AD-3.10
- **Tool-result budget ≠ bootstrap budget** — the 12,000-char tool budget comes from the bundle per request and counts tool data only

---

## Directory Structure

```
os_organism/EC/workerbee/
├── http_adapter.py           # FastAPI (services.workerbee.port)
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

Production: `<ProdRoot>\os.cmd start` starts it with the stack (pane
`PROD S5 Worker Bee :8300`, `<ProdRoot>\current\.venv\Scripts\python.exe -m os_organism.EC.workerbee.http_adapter`,
config `<ProdRoot>\instance`, state `<StateRoot>`). A dev lane starts it with
`<LaneRoot>\bin\os.cmd start`, or standalone for debugging (lane ports):

```powershell
cd <LaneRoot>
$env:PYTHONPATH = "<LaneRoot>"
.\.venv\Scripts\python.exe -m os_organism.EC.workerbee.http_adapter
```

## Test/Smoke

```powershell
cd <LaneRoot>
$env:PYTHONPATH = "<LaneRoot>"
.\.venv\Scripts\python.exe -m pytest os_organism\EC\workerbee\tests -q

curl http://127.0.0.1:8300/health    # production; Lane 1 :18300, Lane 2 :28300
```

Tests marked `tier_b` (shape or format only, no consequential fault) run only in the T3
full run; T1/T2 plans deselect them. A manual run like the one above includes them.
