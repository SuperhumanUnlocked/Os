# S5 Worker Bee — Fact Sheet

**Component:** `os_organism.EC.workerbee` (`os_organism/EC/workerbee/`)
**Purpose:** Executes one worker task per request: a multi-turn LLM loop whose tools are S1 (Access Service) calls, governed by the bundle M² sends inline. It owns the model-facing projection of tool results (budgets, guidance, failure decoding) and every loop termination.
**Fact Sheet Version:** v2.0.0
**Describes Code Version:** Lane 1 `5788da1a34b46b3348c999976146178c34628912`
**Last Updated:** 2026-12-14
**Maintainer:** PM2 (BL-205 review stream)
**Status:** Production-Ready

---

## Interface

HTTP on `services.workerbee.host`:`services.workerbee.port` (default `127.0.0.1:8300`; Lane 1 18300, Lane 2 28300 from the lane instance config). **Not Caddy-exposed:** M² is the sole entry point (AD-3.2) and sends the governance bundle inline (AD-3.6).

| Endpoint | Method | Purpose | Response |
|---|---|---|---|
| `/run` | POST | execute a worker task (M² only) | `WorkerResult` (dataclass as JSON); 422 `{"error": "missing_context_limit" \| "invalid_request", "detail"}`; 500 `{"error": "internal_error", "detail"}` |
| `/health` | GET | liveness | `{"status": "healthy"}` |

### `/run` request (`http_adapter.RunRequest`)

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
      "temperature": 0.7,
      "runtime_profile_id": null,
      "runtime_context_ceiling": null,
      "runtime_running": null
    },
    "permissions": {"allowed_tools": ["access_list", "access_read_preview"]},
    "limits": {"max_turns": 15, "max_single_tool_result_chars": 12000},
    "loop_policy": {"reason_map": {}, "failure_class_actions": {},
                    "turn_degeneration": {"max_identical_signature": 3, "max_empty_turns": 2}}
  },
  "bootstrap": {"system_prompt": "You are a Gepetto Worker Bee.", "pre_task_context": null},
  "llm_endpoint": "http://<model-host>:8001/v1",
  "debug_think_blocks": false
}
```

| Field | Rule |
|---|---|
| `profile.context_limit` | no default: absent → 422 `missing_context_limit`; wrong type → `invalid_request` |
| `limits` | defaults `max_turns` 15, `max_single_tool_result_chars` 12000, `max_write_ops_per_task` 10. M² never sends the write cap, so it is the Worker-local default (`http_adapter.LimitsModel`, `result_envelope.Limits`), enforced by the loop |
| `loop_policy` | defaults as shown; M² sends it from `MK/policies/worker_policy.yaml` (`M2/service.py` loads, `M2/policy/governance_bundle.py` assembles; it also sets `runtime_context_ceiling` only while the row is RUNNING, and `runtime_running`) |
| `bootstrap` | slots from `MK/policies/worker_instructions.yaml` (M² maps `system_prompt`); default system prompt `"You are a Gepetto Worker Bee."` is frozen and model-visible |
| `llm_endpoint` | M² (from the Registry); overrides the startup default per request |
| `debug_think_blocks` | operator diagnosis switch returning think-block content; M² never sets it |
| `client_id` | **not** a request field: S5 injects it at S1 tool calls, never exposed to the LLM |
| `permissions.allowed_tools` | **allowlist-only** tool surface (no deny axis); M² fills it per task from the Worker client's MK grant projection. S1's gate still decides every call |

### Context budget

`result_envelope.resolve_context_budget()` is the sole Worker ceiling resolver: it consumes the governed `context_limit` and M²'s RUNNING-only `runtime_context_ceiling`. There is no Worker-local execution-profile file and no launch-time `--max-model-len` copy. Message growth is estimated at ~4 chars/token.

### Failure decode

`tool_decode.decode_tool_failure` / `decode_poll_failure` → `FailureClass`. An S1 error body's `failure_class` decides the class whatever the HTTP status; the status appears only as the model-visible message prefix (`HTTP 409: …`). Exception: a bare HTTP 422 without `failure_class` (request-model validation) decodes as `invalid_tool_args` with the projected validation detail as message, no `HTTP <code>:` prefix.

---

## Execution

```
RECEIVE → Preflight → LOOP (LLM → Tools → Stagnation) → TERMINATE → WorkerResult
```

| Module | Purpose |
|---|---|
| `http_adapter.py` | FastAPI service, Pydantic → domain conversion, `LocalHostGuard` |
| `worker_loop.py` | orchestration: turn loop, turn state, terminations, think tracking |
| `llm_client.py` | one OpenAI-compatible `/v1/chat/completions` request (`call_llm`, injectable `post_fn`) |
| `tool_executor.py` | tool HTTP execution: endpoint resolve, 200/202 dispatch, one-time read reissue |
| `approval_polling.py` | write / read-session approval polling → typed `ApprovalDecision`; poll constants, `ACCESS_CLIENT_ID` |
| `tool_result_projection.py` | pure projection of S1 200 bodies (*Tool-result projection*) |
| `tool_decode.py` | failure decode funnel |
| `loop_control.py` | per-failure-class budgets (`same_failure_class`, `same_call_signature`, `transient`) from the governed `failure_class_actions` (`LoopControlState` + decision DTO) |
| `preflight.py` | `s1_health`, `vllm_health` (runtime up + model loaded), bootstrap budget (AD-3.10) |
| `tool_schema.py` | worker tool defs projected from `EC/contracts/tool_catalog.worker_canonical` + OpenAI function-calling formatter; write-tool set from `capability_manifest.write_tool_names` |
| `turn_degeneration.py` | stuck-loop detection: the same call **succeeding** N times in a row and N empty turns (`loop_policy.turn_degeneration`); repeated errors belong to `loop_control` |
| `result_envelope.py` | `ToolResultEnvelope` (AD-3.3), `WorkerResult`, `GovernanceBundle`, error taxonomy, `resolve_context_budget` |

- S5 → LLM via `/v1/chat/completions`; S5 → S1 via HTTP. S5 never calls back to M² during execution.
- Governance fields (`client_id`, `session_id`) are injected at tool execution, never in LLM messages.
- Think blocks are extracted and tracked (metadata always, content only with `debug_think_blocks`).
- AD-3.3 pipeline: `tool_executor` hands every S1 200 body to `success_envelope_from_200`; `worker_loop` puts `llm_tool_content(envelope_to_result(...))` into the messages array.
- S1 decides and executes every call; S5 only reports its answer. HTTP 200 is a completed result (an `auto`-granted write included). HTTP 202 is a governance wait, told apart by body `status`: `pending_confirmation` → blocking poll on `/ops/pending/{request_id}` (AD-3.17); `session_required` → read-session poll (`/ops/sessions/self/poll`), then the original call is reissued exactly once.

**Termination** (`result_envelope.Termination`; every path ends in a `WorkerResult`, never raises): `final_answer`, `max_turns`, `context_limit`, `context_budget_mismatch`, `finish_length`, `llm_error`, `preflight_failed`, `stagnation` (3 identical successful calls or 2 empty turns, governed defaults), `write_limit_exceeded` (`max_write_ops_per_task`), `terminal_denial_loop` (failure-class budget exhausted), `task_terminal_denial` (`terminal_scope=task`, turn-1 stop).

---

## Tool-result projection

`tool_result_projection.py` turns one S1 200 body into the envelope (full, for the log) and the lean model view. Pure: no HTTP, no loop import.

### Registry

- `_PROJECTIONS`, 9 entries: `access_read`, `access_read_preview`, `access_read_tail`, `access_read_range`, `access_read_multi`, `access_list`, `access_search_content`, `access_tree`, `access_find`. Membership = its key set (`PROJECTED_TOOLS`); no second tool list.
- A tool outside the registry (or a non-JSON body) is passed through with the S1 governance wrapper stripped, budgeted, no guidance.
- The producer's `reduction` is read, validated against `ReductionEvent`, consumed — **never forwarded to the model**. A malformed chain is not read in part: no guidance. `read_multi` consumes each entry's `reduction` and states the batch once.
- The wire is truth; guidance (`continuation_hint`) is Worker assistance derived from the event chain, the tool's domain counts, the Tool Catalog bounds and what is actually visible. Output only, never parsed.

### Budget

- Per-result budget = `limits.max_single_tool_result_chars` (default 12,000), counting tool data only; `reduction`, guidance and the notice sit outside it. It is not the bootstrap budget (12,000 chars `system_prompt` + `pre_task_context`, `preflight.BOOTSTRAP_MAX_CHARS`).
- Reads: content over budget is cut to the budget; a `worker_char_budget` event (unit chars, limit, delivered, available) is appended after the tool's events.
- Collections: the body minus `reduction` and governance wrapper is the data. Over budget, every top-level list loses the same fraction from the end (a kept list keeps ≥ 1 element) until it fits; scalars always survive. `worker_structural_budget` is appended only when items were removed; a body whose scalars alone exceed the budget is handed over whole, no event.
- Nested lists are not shrunk: a tree keeps or drops each top-level node with its whole subtree.
- A Worker event is appended only after an actual removal, always after the tool's events; the tool's events are never rewritten.

### Guidance

Without a Worker cut:

| Tool | Wording (from the events) |
|---|---|
| read_preview | "Showing the first N of M lines." + "Continue with access_read_range from line N+1." |
| read_tail | "Showing the last N of M lines." + "Lines 1-(M-N) precede them; read them with access_read_range." |
| read_range | "The line limit returned N of the M existing lines in the requested range." + "Request the remaining lines with another access_read_range call." |
| byte cut (any read) | "Content was cut at the byte limit (X of Y bytes kept)." — no line offset; `access_read` points at access_read_range / access_read_preview |
| list | "Showing N of M entries; the listing was capped. List a subdirectory to see the rest." |
| search | "Showing N matches; the result cap was reached and more exist." + raise `max_results` or narrow — at the `MAX_RESULTS` ceiling (100, `EC/contracts/domains/fileops.py`) narrowing only |
| tree | entry cut: "Tree truncated at N entries (entry limit L)."; depth cut: "Directories at depth limit D have contents that were not listed."; both → subtree only; depth only → raise `max_depth` below 10, else "already at its maximum"; entry only → lower `max_depth` above 0, else subtree |
| find | result cut: "Find stopped at N matches (result limit)." + raise / narrow (ceiling-aware); scan cut: narrow path; depth: "…that depth limit is fixed. Run access_find on a subdirectory…" |
| read_multi | "Partly read: path (cuts); … and K more files. Read the rest of each with access_read_range or access_read_preview." — at most 5 paths named |

After a Worker cut the returned count is **never presented as visible**:

- **Reads:** one sentence — "Returned the first/last N of M lines" (range: "The line limit returned …"; no line window: "Returned N of M lines"), then any byte cut, then "only V of N chars are shown (through line L)". `L` = last fully visible line, stated only when exact: first content line is 1 for read/preview and `total_lines − lines_returned + 1` for tail; `access_read_range` does not echo its start, so `L` is omitted. Continuation starts at `L+1` (tail also names lines `1-(F−1)`); without `L`: "Read a smaller line range…" (read: the bounded-section sentence).
- **Collections:** "Returned …" / "… returned …" instead of "Showing", then "Only V of the N returned <items> fit the result limit and are shown." Tree counts every visible node against `entry_count` and names top-level directories dropped whole (≤ 5, then "and K more") as the next `access_tree` target. read_multi marks a named entry whose result was dropped "returned but not shown".
- **Limits:** guidance never names a parameter the tool does not expose (`max_entries`, Find depth), a value outside the Catalog bounds, or an offset the body does not prove.

### Model view

`llm_tool_content` carries `status`, `data` (governance wrapper stripped), for reads `lines_returned`, `total_lines`, `line_truncated`, `content_char_truncated`, `file_sha256` (only when non-null), `continuation_hint` for every registry tool that has one, and — when the Worker cut — `raw_truncated`, `original_chars`, `delivered_chars` and the notice "Result incomplete: D of O chars delivered. Narrow the scope and fetch again." Never `reduction`. Errors carry `error_type`, compact `message`, typed failure fields and `retryable`.

### Evidence boundary

- Prove Worker behaviour only through `envelope_to_result → llm_tool_content`: an assertion on the envelope alone can pass while the model never sees the field.
- The full chain (tool events, then the Worker's) lives on `ToolResultEnvelope.reduction_events`, outside `envelope_to_result`, so it is in neither `tool_call_log` nor the Worker log; `tool_call_log` carries `processing_stage`, `original_chars`, `delivered_chars`. The chain is not observable end to end.

---

## State and configuration

Stateless per request.

| Source | Purpose |
|---|---|
| typed `os_organism.config` (`load_config`) | S1 URL (`services.access`), Worker bind (`services.workerbee`), and the Heavy-inference projection (`runtime_target`) as startup-only LLM fallback (`http://127.0.0.1:8001/v1` when unprojected). Invalid static config fails rather than becoming local defaults; fingerprint check: `os_organism/config/FACT_SHEET.md` |
| governance bundle (M², per request) | profile, permissions, limits, loop policy |

`llm_endpoint` from M² wins over the startup projection.

---

## Dependencies

| Dependency | Purpose | Failure mode |
|---|---|---|
| LLM endpoint (Spark, dynamic) | `/v1/chat/completions` | task fails (preflight `vllm_health`) |
| S1 Access (`services.access`: prod 8100 / L1 18100 / L2 28100, loopback) | tool execution | task fails (preflight `s1_health`) |
| `EC/contracts` | tool catalog, `write_tool_names`, `ReductionEvent`, `LocalHostGuard` | — |

**Used by:** `/run` — M² only (`M2/service.py`, address from `services.workerbee`). `/health` — also the bootstrap campaign's startup evidence (`EC/bootstrap/facts.py`, `URL /health`; Worker Bee is not `bootstrap_required`).

---

## Invariants

- S5 MUST NOT be Caddy-exposed and MUST NOT call back to M² during execution.
- The messages array MUST NOT carry governance/client data; `client_id` is injected at S1 tool calls only.
- Tool results MUST pass through the AD-3.3 pipeline; `reduction` MUST NOT reach the model.
- `continuation_hint` MUST NOT be parsed, and MUST NOT name an unexposed parameter, an out-of-range value or an unproven line offset.
- Every termination path MUST produce a `WorkerResult`.
- A `pending_confirmation` answer MUST be polled to its outcome (AD-3.17); S5 MUST NOT execute, retry around or otherwise bypass S1's authorization.

---

## Gotchas

- **Synchronous approval waits** (`approval_polling.py`): write poll 45 s, 5 s interval; read-session approval up to 180 s, 5 s interval; 3 consecutive poll 5xx fail fast instead of waiting out the window. S1 tool request timeout 15 s.
- **Host guard:** `os_organism.EC.contracts.local_host.LocalHostGuard` is outermost (semantics: `EC/contracts/FACT_SHEET.md`); no test host is admitted, so in-process tests address the app as `http://127.0.0.1`.
- **Bind loopback only:** keep `services.workerbee.host` = `127.0.0.1`. The config model does not pin it (a plain `ServiceEndpoint`, unlike Router and Caddy), and the Host guard is no network isolation: it checks the `Host` header, not the peer or the bind address. A wider bind exposes `/run` to any peer that sends an allowed Host name; a client addressing the LAN address directly gets 421. A remote client uses a forwarded local port (e.g. an SSH tunnel to `127.0.0.1`).

---

## Start

Production: `<ProdRoot>\os.cmd start` starts it with the stack (pane `PROD S5 Worker Bee :8300`; `<ProdRoot>\current\.venv\Scripts\python.exe -m os_organism.EC.workerbee.http_adapter`, instance `<ProdRoot>\instance`, state `<StateRoot>`; `tools/release/README.md` "Golden Path entries"). A dev lane: `<LaneRoot>\bin\os.cmd start`, or standalone for debugging (lane config → lane ports):

```powershell
cd <LaneRoot>
$env:PYTHONPATH = "<LaneRoot>"
.\.venv\Scripts\python.exe -P -m os_organism.EC.workerbee.http_adapter
```

---

## Test/Smoke

```powershell
cd <LaneRoot>
$env:PYTHONPATH = "<LaneRoot>"
.\.venv\Scripts\python.exe -m pytest os_organism\EC\workerbee\tests -q

curl http://127.0.0.1:8300/health    # production; Lane 1 :18300, Lane 2 :28300
```

`tier_b` tests (shape or format only) run only in the T3 full run; T1/T2 plans deselect them; a manual run includes them.
