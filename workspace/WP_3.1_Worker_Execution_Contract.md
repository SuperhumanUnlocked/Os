# WP 3.1 — Worker Execution Contract: Concept

**Version:** v0.6 (revision)  
**Date:** 2026-03-18  
**Author:** Claude  
**Reviews:** ChatGPT (Approve w/ corrections v0.1, v0.4, v0.6-input), Gemini (Approved v0.1, v0.4, v0.6), Mirko (corrections v0.3, v0.6-input)  
**Implementation:** Claude + Mirko  
**Testing:** Mirko (Spark + Windows)

---

## Revision History (v0.5 → v0.6)

| Change | Source | Impact |
|--------|--------|--------|
| **AD-3.2: Unified Execution Entry Point** — M² as thin structural execution router via `/execute`. Strategically justified by multi-device roadmap (Mirko). UI delegates all execution, no routing logic in frontend. | ChatGPT + Claude convergence, Multi-device roadmap (Mirko) | New §3.0a, revised §3.3, revised §3.5 |
| **AD-3.3: Tool Result Processing Pipeline** — `processing_stage` and audit metadata in tool result envelope. Truncation = Phase 1 of a pipeline, not final design. | Claude proposal, ChatGPT refinement | Revised §3.2 |
| **AD-3.4: Context Budget Contract** — `context_limit` MUST be ≤ runtime `--max-model-len`. Preflight verifies. | Claude proposal, Gemini validation | New constraint in §3.4, new error in §3.8 |
| **`capabilities` field** in Governance Profile — deterministic Worker-eligibility for M² routing. | Gemini proposal | Revised §3.4 |
| **Worker Discovery** — M² exposes unified model/capability/status endpoint. | Gap analysis (Claude + ChatGPT) | New §3.9 |
| **Multi-device awareness** — Architecture must support Spark + ASUS P16 (Phase 3.x) and cross-device hybrid (Phase 4+). | Mirko roadmap input | §3.0a, §3.9, §6 |
| **Unified Conversation Flow** — No UI mode switch. Single chat, S5 as execution depth. | ChatGPT thesis, Mirko requirement ("identical to Claude") | §3.0, §3.0a |

---

## 1. Context

Phase 3.0b (Spike Gate) APPROVED. vLLM + Qwen3 proven. Qwen3-8B-FP4 recommended Worker (5/5 tests, ~35 t/s, ~10 GB). Direction: **A-lite** (Orchestrator first, knowledge second). Spike showed FC works — remaining problems are orchestration, parser normalization, context control, failure recovery.

**In Scope:** Formal Worker Execution Contract for S5 Worker Bees — tool schema, worker loop, model execution profiles, governance integration, context management, error handling, bootstrap injection points. M² integration **requirements** are in scope (including execution routing); M² **implementation** is not.

**Not in Scope:** Implementation (WP 3.3), Worker Pack content (WP 3.2), Epoptis (WP 3.4), S2/M² implementation, UI implementation changes.

---

## 2. Current State (IST Analysis)

### 2.1 Spike-Proven Patterns

Detailed findings in `D:\Lab\Spike\SPIKE_REPORT.md` (v1.1). Reusable patterns:

| Spike File | Reusable Pattern |
|------------|-----------------|
| `tool_schema.py` | Two-layer schema (canonical semantics + OpenAI formatter), tool-subset per task |
| `spike_runner.py` | Multi-turn loop (messages array, tool_choice=auto, truncation at 12K chars) |
| `config.py` | Runtime registry (endpoint, model_id, parser, flags per runtime) |
| `preflight.py` | Health check + FC verification before execution |

### 2.2 Existing UI Infrastructure (v0.6 — new)

The Workbench UI already provides:

| Component | Capability | Relevant for S5 |
|-----------|-----------|-----------------|
| **RuntimeLaunch Panel** | Profile selection, Start/Stop, health polling, override controls, effective-launch preview | Profile lifecycle + capabilities display |
| **ChatHeavyView** | Spark Runtimes chat, status polling, input gating on READY state, system messages | Conversation surface — S5 results flow back here |
| **HeavyClient** | `/api/heavy/profiles`, `/api/heavy/status`, `/api/heavy/chat`, `/api/heavy/load`, `/api/heavy/stop` | Existing API pattern for S5 integration |

### 2.3 What's Missing

| Gap | Contract Need |
|-----|---------------|
| No formal Worker module | S5 under `EC/S5workerbee/` |
| No parser registry | Execution Profile as formal config |
| No loop/stagnation detection | Stagnation detection in S5 (GPT-OSS looped 20x in Spike) |
| No context management strategy | Open problem — see RQ-9 |
| No M² Worker integration | Tool permissions, safety limits, execution routing via M² |
| No bootstrap context slots | Defined injection points for WP 3.2 |
| No error taxonomy | Structured categories with recovery actions |
| No unified execution entry point | M² `/execute` endpoint for structural routing (AD-3.2) |
| No Worker discovery | Unified capability/status endpoint (§3.9) |
| No result processing pipeline | Tool results as pipeline, not final format (AD-3.3) |
| No context budget verification | Governance ↔ runtime alignment (AD-3.4) |
| No capabilities in profiles | `capabilities` field for deterministic routing |

---

## 3. Design

### 3.0 Plain-English Overview

A Worker gets a task ("Read the M2 code and explain the architecture"):

1. **Request.** User sends message in UI. UI sends it to M² `/execute` — always the same endpoint, regardless of whether the active model is Worker-capable or Chat-only.
2. **Routing.** M² checks the active profile: has `worker` capability? Runtime online? If yes → forward to S5. If no → forward to S2 (plain chat). No semantic analysis — purely structural routing.
3. **Preparation.** S5 fetches governance bundle from M² (which tools, what limits — one call, not per-turn). Loads execution profile locally (how to talk to this LLM).
4. **Health Check.** Verify LLM running + FC works. If not, stop.
5. **Work Loop.** Give LLM the task. LLM calls tools (read directory, read file, search...). Worker executes tools, returns results (processed through result pipeline). Repeat until LLM says "Done, here is my answer."
6. **Safety Nets.** Stagnation (same call 3x) → abort. Too many errors → abort. Context full → abort. These are **resource-control limits** (VRAM, GPU time, system stability), not monetary billing limits.
7. **Response.** WorkerResult flows back through M² to the UI. Same conversation, same chat window, same context.
8. **Audit.** Every tool call logged.

**Critical design principle (v0.6):** Worker execution is an internal execution depth of the existing conversation flow, not a separate UI mode. The user never switches modes. The system determines the execution path transparently.

**Project sequence:** WP 3.1 (Concept) → WP 3.2 (Bootstrap Knowledge) → WP 3.3 (Implementation) → WP 3.4 (Epoptis Observability)

### 3.0a Architectural Decisions (v0.6 — new section)

Three architectural decisions emerged from the Phase 3 revision review (Triangle Review: Claude, ChatGPT, Gemini):

#### AD-3.2: Unified Execution Entry Point (M²)

All conversation execution requests flow through M² via a unified `/execute` endpoint. M² determines the execution path based on governance policy (`capabilities` field), runtime availability, and device topology.

**Phase 3:** Routes to S5 (Worker) or S2 (Chat) on Spark.  
**Phase 3.x:** Extends to multi-device routing (Spark + ASUS P16).  
**Phase 4+:** Enables cross-device worker delegation (Worker↔Worker hybrid).

M² performs **structural routing only** — no semantic analysis of request content. The routing decision is based on: active profile capabilities, runtime online status, and device availability.

S5 remains the **execution owner** (loop, tools, state). M² remains the **flow owner** (routing, governance, coordination). This separation is maintained across all phases.

**Rationale:** The multi-device roadmap (Spark + ASUS + cross-device hybrid) is the strategic justification for selecting M² as the routing authority now rather than deferring. However, **multi-device is not in scope for WP 3.1 or WP 3.3** — Phase 3 implements single-device (Spark) only. The architecture is selected now to avoid a costly refactor when the second device arrives, not because multi-device is an immediate requirement. See Appendix B for forward-compatibility notes.

**Constraint — M² Thin Router Boundary (explicit, non-negotiable):**

M² `/execute` is a structural router. The following responsibilities are **explicitly excluded** from M²:

| M² MUST NOT | Belongs to |
|-------------|-----------|
| Semantic analysis of request content | Nobody (not needed for routing) |
| Per-turn task complexity interpretation | Nobody |
| Loop ownership or multi-turn state | S5 |
| Tool orchestration or tool call execution | S5 |
| Session-state execution logic | S5 |
| Stagnation detection or recovery | S5 |
| Result processing (truncation, compression) | S5 |
| Preflight details (FC verify, health checks) | S5 + Spark Agent |

M² routing decision = three lookups + one forward:
1. Active profile → `capabilities` field
2. Runtime status → online/offline
3. Device topology → which S5 instance (Phase 3.x)
→ Forward to S5 or S2. Done.

Target Architecture warns: "M² is at its upper complexity boundary. Future growth requires extraction of subsystems, not addition."

#### AD-3.3: Tool Result Processing Pipeline

Tool results are processed through a contractually defined pipeline. Phase 1 uses truncation; later phases add compression and semantic memory. The pipeline is designed for forward-compatible evolution:

| Stage | Phase | Mechanism | Context Effect |
|-------|-------|-----------|---------------|
| `raw_truncated` | Phase 3 (now) | Hard cut at `max_single_tool_result_chars` | Brute force, functional |
| `compressed` | Phase 3.x | Second LLM call summarizes tool result before context insertion | 80-90% reduction, core info preserved |
| `memory_retrieved` | Phase 4+ | Persistent semantic memory, worker accesses prior knowledge | Quasi-unlimited working context |

Audit metadata is **mandatory from Phase 1** — not retroactively added. Every tool result carries `processing_stage`, `original_chars`, `delivered_chars`, and `trace_ref` from day one.

#### AD-3.4: Context Budget Contract

Governance `context_limit` MUST be less than or equal to the effective runtime context budget (`--max-model-len`). This is a verifiable contract between three parties:

| Party | Responsibility |
|-------|---------------|
| **MK** (Governance Profile) | Defines `context_limit` per model |
| **Spark Runtime** (Profile Script) | Configures `--max-model-len` |
| **S5** (Preflight) | Verifies `context_limit ≤ max-model-len` at task init |

Mismatch → `context_budget_mismatch` → `preflight_failed`. No silent degradation.

### 3.1 Approach

Four sub-contracts:

1. **Tool Schema Contract** — tools, descriptions, runtime formatting
2. **Worker Loop Contract** — multi-turn cycle, state, termination
3. **Model Execution Profile** — Governance Profile (MK/M²) + Execution Profile (S5)
4. **Governance Contract** — M² integration for permissions, safety limits, execution routing, audit

Design follows Spike patterns. Avoids anti-patterns from `Legacy_Patterns.md` (no linear pipeline, no probabilistic scoring). Worker implements **cyclic agentic loop** with **deterministic tool validation**. Each execution is **single-task scoped**.

**Responsibility split:**

| Concern | Owner | Rationale |
|---------|-------|-----------|
| Execution Path Routing | M² | Flow Control (AD-3.2) |
| Stagnation Detection | S5 | FC-semantic (requires tool call history) |
| Error Recovery (retry/abort) | S5 | Loop-semantic (S5 drives multi-turn) |
| Runtime Health | Spark Agent | Operational (container lifecycle, GPU) |
| Result Processing Pipeline | S5 | Owns tool execution → owns result processing |
| Context Budget Verification | S5 (Preflight) | Verifies governance ↔ runtime alignment |

### 3.2 Sub-Contract 1: Tool Schema

**Three-level authority:**

| Level | Authority | Responsibility |
|-------|-----------|----------------|
| A. Tool Semantics | S1 | Defines what tools do. S1 remains the semantic authority always — S5 holds a static normalized copy, alignment verified through tests. |
| B. Contract Normalization | S5 | Transforms to OpenAI tools format |
| C. Request-time Exposure | S5 under M² | Selects tool subset per task |

**Rules:**
- Canonical definitions static in S5 (spike-proven) — see RQ-1. Format follows `Spike/tool_schema.py` pattern.
- **Governance fields (`client_id`, `session_id`) never exposed to LLM.** Injected by Worker at execution time.
- Minimal descriptions — Spike proved Qwen3 understands tools from name + params alone.
- Single formatter: OpenAI tools + JSON Schema Draft-07. Works for vLLM and Ollama.

**Tool-Result Envelope (v0.6 revised — Processing Pipeline):**

All tool results use a uniform structure with pipeline metadata. Truncation is **not an error** — it is expected bounded delivery. Truncation is **not the final design** — it is Phase 1 of a processing pipeline (AD-3.3):

| Field | Present | Purpose |
|-------|---------|---------|
| `status` | Always | `"success"` or `"error"` |
| `data` | On success | Tool result payload (post-processing) |
| `processing_stage` | Always on success | `"raw"`, `"raw_truncated"`, `"compressed"`, `"memory_retrieved"` |
| `original_chars` | Always on success | Character count before processing |
| `delivered_chars` | Always on success | Character count after processing |
| `trace_ref` | Always | Tool call reference ID (e.g., `"toolcall-0042"`) |
| `source_stage` | Reserved (Phase 3.x) | Input stage for compression (e.g., `"raw"`). **Schema-present, value=null in Phase 1.** |
| `compression_method` | Reserved (Phase 3.x) | Method used (e.g., `"llm_summary_v1"`). **Schema-present, value=null in Phase 1.** |
| `compression_model` | Reserved (Phase 3.x) | Model used for compression. **Schema-present, value=null in Phase 1.** |
| `error_type` | On error | `unknown_tool`, `invalid_json`, `tool_http_error`, `tool_timeout` |
| `message` | On error or truncated | Human-readable description |
| `retryable` | On error | Guides loop: retry once or pass error to LLM |

**Reserved field rule:** Reserved fields are present in the serialized schema from Phase 1 with value `null`. They are not omitted — they are explicitly null. This ensures consumers never encounter unexpected new fields when compression activates.

**Phase 1 example:**
```json
{
  "status": "success",
  "data": "...(truncated content)...\n[NOTICE: Result truncated from 15000 to 12000 chars]",
  "processing_stage": "raw_truncated",
  "original_chars": 15000,
  "delivered_chars": 12000,
  "trace_ref": "toolcall-0042",
  "source_stage": null,
  "compression_method": null,
  "compression_model": null
}
```

**Phase 3.x example (reserved, not implemented):**
```json
{
  "status": "success",
  "data": "...(compressed summary)...",
  "processing_stage": "compressed",
  "source_stage": "raw",
  "original_chars": 15000,
  "delivered_chars": 800,
  "compression_method": "llm_summary_v1",
  "compression_model": "qwen3-8b-fp4",
  "trace_ref": "toolcall-0042"
}
```

Truncation at `max_single_tool_result_chars` (default: 12,000) with notice. Unknown tool → error listing available tools.

### 3.3 Sub-Contract 2: Worker Loop

**Request Flow (v0.6 revised — M² Execution Routing):**

```
UI → Caddy → M² /execute
                │
                ├── Profile has capabilities:[worker] + runtime online?
                │   → Forward to S5 WorkerBee
                │
                └── Chat-only profile or worker unavailable?
                    → Forward to S2 Router (plain chat)
```

**S5 Internal Flow:**

```
RECEIVE (from M²) → Fetch governance bundle (M², one call) → Load execution profile (S5-local)
     → Inject bootstrap + task → Select tools → Preflight (incl. context budget check)
  ↓
LOOP → Context check → Call LLM → Parse response
  ├── tool_calls → Execute → Process result (pipeline) → Stagnation check → Continue
  ├── stop → FINAL ANSWER
  ├── length → ABORT
  └── other → ERROR
  ↓
TERMINATE → Audit log → Return result envelope (via M² to UI)
```

**Session state:** S5 owns growing messages array (default assumption, may revisit for multi-phase tasks). Context estimated at ~4 chars/token (**interim Phase 1 heuristic**, not canonical — may be replaced by tokenizer-based accounting).

**M² interaction model:** S5 fetches a **worker-governance bundle at task init** — governance profile, tool permissions, safety limits in one call. S5 does not query M² per loop turn unless explicitly required in a future phase.

**Termination conditions and abort behavior:**

| Condition | Type | Result |
|-----------|------|--------|
| `finish_reason=stop` | Normal | `final_answer` = LLM's response |
| Max turns reached | Safety limit | `final_answer` = last assistant content if available, else `null` |
| Context window approaching limit | Safety limit | Strategy per RQ-9. `final_answer` = last assistant content if available, else `null` |
| Stagnation detected | Safety | `final_answer = null`, `error` = diagnostic detail |
| `finish_reason=length` | Error | `final_answer = null` (max_tokens too small or think-block overflow) |
| LLM error (HTTP 5xx, timeout) | Error | Retry once, then `final_answer = null` |
| Preflight failed | Safety | Never starts. `final_answer = null` |
| Context budget mismatch | Safety | Never starts. `final_answer = null` (AD-3.4) |

**Phase 1 abort rule:** Safety aborts return `final_answer = null` plus structured diagnostic in the `error` field. If the last assistant message contains useful partial content, it is preserved in `tool_call_log` but not promoted to `final_answer` — a non-null `final_answer` means the LLM explicitly terminated with `finish_reason=stop`.

**Stagnation detection (S5-owned):**

| Check | Threshold | Action |
|-------|-----------|--------|
| Identical tool call (same name + args) | 3 consecutive | Abort |
| Consecutive tool errors | 3 consecutive | Abort |
| Empty turns (no tool calls, no answer) | 2 consecutive | Abort |

### 3.4 Sub-Contract 3: Model Execution Profile (Two-Layer Split)

| Layer | Content | Owner |
|-------|---------|-------|
| **Governance Profile** | Allowed models, runtime, status, capabilities, context_limit, max_tokens, temperature | MK defines → M² serves API → S5 reads |
| **Execution Profile** | Parser, reasoning_parser, chat_template, vLLM flags, quantization, quirks | S5 owns |

Linked by **profile key**. If governance key has no matching execution profile → `profile_not_found` at preflight.

**Governance Profile** (MK-owned) — v0.6 revised with `capabilities` field:

```yaml
# MK/policies/worker_models.yaml
worker_models:
  qwen3_8b_fp4:
    display_name: "Qwen3-8B-FP4 (NVFP4) — Worker Default"
    runtime: vllm
    model_id: "nvidia/Qwen3-8B-FP4"
    status: recommended         # recommended | supported | experimental | paused
    capabilities: [chat, worker] # M² uses this for execution path routing (AD-3.2)
    context_limit: 32768        # MUST be ≤ runtime --max-model-len (AD-3.4)
    max_tokens: 2048
    temperature: 0

  qwen2_5_32b_ollama:
    display_name: "Qwen2.5-32B (Ollama)"
    runtime: ollama
    model_id: "qwen2.5:32b"
    status: supported
    capabilities: [chat]        # No worker — FC quality insufficient (2/5 in Spike)
    context_limit: 32768
    max_tokens: 2048
    temperature: 0.7
```

**Execution Profile** (S5-owned) — one example:

```yaml
# EC/S5workerbee/ (local)
execution_profiles:
  qwen3_8b_fp4:
    parser: hermes
    reasoning_parser: null
    chat_template: null
    fc_capability: native
    quantization: modelopt
    dtype: bfloat16
    kv_cache_dtype: fp8
    vllm_flags: ["--enable-auto-tool-choice", "--tool-call-parser hermes", "--gpu-memory-utilization 0.80", "--max-model-len 32768"]
    quirks: ["think_block_active: consumes tokens from max_tokens budget"]
```

**Rules:**
- MK approval needed to add/change model governance. No MK approval for execution tuning (parser/flags).
- M² serves governance via API and **gates access** — not blind YAML serving, but evaluating whether the requesting client may use the requested model.
- S5 never reads MK filesystem directly (Target Architecture §11).
- **`capabilities` field is mandatory** and used by M² for deterministic execution path routing (AD-3.2).
- **`context_limit` MUST be ≤ effective `--max-model-len`** of the runtime instance. Preflight MUST verify this. Mismatch = `context_budget_mismatch` → `preflight_failed` (AD-3.4).

### 3.5 Sub-Contract 4: Governance Contract

**Existing governance (already works):** `spark_llm` in `clients.yaml` has `requires_session: false`, `confirmation.read: auto`, `confirmation.write: require`. Workers get automatic read access, writes need Mirko's approval (same flow as Claude/ChatGPT).

**New: Worker-specific policy** (proposed contract shape):

```yaml
# MK/policies/worker_policy.yaml
worker_policy:
  safety_limits:                   # Resource-control limits, not monetary billing
    max_turns: 15                  # >15 turns = probably wrong task or model
    max_single_tool_result_chars: 12000

  stagnation_detection:            # S5 executes, MK owns thresholds
    max_identical_calls: 3
    max_consecutive_errors: 3
    max_empty_turns: 2

  tool_permissions:
    spark_llm:
      allowed_tools: [access_list, access_read_preview, access_read_multi, access_tree, access_search_content]
      denied_tools: [access_write, access_append, access_delete]  # Read-only Phase 1
```

**M² integration points (v0.6 revised):**

| Integration Point | Description |
|-------------------|-------------|
| **Execution Path Routing** (AD-3.2) | M² `/execute` endpoint. Routes to S5 or S2 based on capabilities + runtime status. |
| **Governance Bundle at Task Init** | Profile + permissions + limits in one call. S5 pulls from M². |
| **Tool Permission Gating** | M² evaluates allowed/denied tools per client. |
| **Context Budget Verification** | S5 preflight verifies `context_limit ≤ max-model-len` (AD-3.4). |
| **Audit Logging** | Every tool call, every worker result logged. |
| **Worker Discovery** (§3.9) | M² exposes unified model/capability/status endpoint for UI. |

### 3.6 Bootstrap-Context Injection Points

Three slots for WP 3.2 content:

| Slot | Where | Content Type |
|------|-------|-------------|
| System Prompt | First message (`role: system`) | Static: architecture, conventions, rules |
| Tool Descriptions | Enriched `description` in tool defs | Semi-static: context-aware descriptions |
| Pre-Task Context | Prepended to user message | Dynamic: per-task context |

### 3.7 Worker Result Envelope (proposed contract shape)

```python
@dataclass(frozen=True)
class WorkerResult:
    task_id: str
    correlation_id: str
    model_profile: str
    termination: str          # final_answer | max_turns | context_limit |
                              # stagnation | llm_error | preflight_failed |
                              # context_budget_mismatch
    final_answer: str | None  # Non-null ONLY on finish_reason=stop
    total_turns: int
    total_tool_calls: int
    total_wall_clock_ms: int
    messages_array_tokens_final: int
    error: str | None         # Diagnostic detail on non-normal termination
    tool_call_log: list[dict] # Each entry includes processing_stage metadata
    think_block_count: int          # Always present
    think_block_chars_total: int    # Always present
    think_blocks: list[str] | None  # Debug mode only
```

**`termination` vs `error` relationship:**

`termination` = what happened (enum). `error` = why (diagnostic detail, free-form). They are complementary, not redundant:

| termination | error | final_answer | Meaning |
|-------------|-------|-------------|---------|
| `final_answer` | `null` | `"The M2 architecture..."` | Normal: LLM finished |
| `max_turns` | `"15/15 turns exhausted"` | `null` | Safety limit hit |
| `stagnation` | `"3x identical: access_list('M2/')"` | `null` | Loop detected |
| `preflight_failed` | `"context_budget_mismatch: governance=32768, runtime=16384"` | `null` | Config mismatch (AD-3.4) |
| `llm_error` | `"HTTP 503 after 1 retry"` | `null` | Runtime failure |

### 3.8 Error Taxonomy (v0.6 revised)

| Category | Recovery | Audit |
|----------|----------|-------|
| `preflight_failed` | Never start | Log + alert |
| `context_budget_mismatch` | Never start (AD-3.4) | Log + alert |
| `llm_error` | Retry once, then abort | Log |
| `parser_mismatch` | Abort, flag for review | Log + alert |
| `invalid_json` | Error envelope to LLM (retryable=false) | Log |
| `unknown_tool` | Error envelope with available tools | Log |
| `tool_http_error` | Error envelope (retryable=true if 5xx) | Log |
| `tool_timeout` | Error envelope (retryable=true) | Log |
| `context_limit` | Strategy per RQ-9 | Log |
| `max_turns` | Abort, `final_answer=null` | Log |
| `stagnation` | Abort, `final_answer=null`, diagnostic | Log + alert |
| `finish_length` | Abort | Log |
| `profile_not_found` | Abort at preflight | Log + alert |

### 3.9 Worker Discovery API (v0.6 — new section)

**Problem:** The UI needs to know which models are Worker-capable, which are online, and which are ready for execution — across devices.

**Owner:** M² exposes the discovery endpoint. M² is the routing authority (AD-3.2), therefore M² answers "what can be routed?"

**Data sources:**

| Information | Source |
|-------------|--------|
| Allowed models + capabilities | Governance Profiles (`worker_models.yaml` via M²) |
| Runtime online status | Spark Agent health / Ollama tags |
| Execution profile exists | S5 Execution Profiles |

**Endpoint (proposed):**

```
GET /api/worker/models
```

**Response:**
```json
[
  {
    "profile_key": "qwen3_8b_fp4",
    "display_name": "Qwen3-8B-FP4 (NVFP4)",
    "runtime": "vllm",
    "device": "spark",
    "capabilities": ["chat", "worker"],
    "status": "recommended",
    "runtime_status": "online",
    "worker_ready": true
  },
  {
    "profile_key": "qwen2_5_32b_ollama",
    "display_name": "Qwen2.5-32B (Ollama)",
    "runtime": "ollama",
    "device": "spark",
    "capabilities": ["chat"],
    "status": "supported",
    "runtime_status": "online",
    "worker_ready": false
  }
]
```

**`worker_ready`** is a derived state: `capabilities.includes("worker") AND runtime_status === "online" AND execution_profile_exists`. Not stored — computed per request.

**Multi-device (Phase 3.x):** `device` field enables the UI to show workers per device. M² aggregates status from all known devices.

---

## 4. Review Questions

| # | Topic | Recommendation | Rationale |
|---|-------|----------------|-----------|
| RQ-1 | Schema Source | **Static in S5** | Spike-proven, simple. S1 remains semantic authority; S5 holds normalized copy; tests verify alignment. |
| RQ-2 | Session State | **S5 owns (default)** | Spike-proven. Revisit for multi-phase tasks. |
| RQ-3 | Profile Split | **Governance (MK/M²) + Execution (S5)** | Prevents MK config landfill. |
| RQ-4 | S2 Role | **Transport-only (default).** Revisit if 3+ runtimes require duplicated normalization in S5. | Keeps S2 clean. Trigger-based. |
| RQ-5 | Tool Permissions | **Existing M² patterns.** Read=auto, write=require. New: tool allow/deny list. | Reuses proven governance. |
| RQ-6 | Write Access | **No (Phase 1). Read-only.** | Start safe. ConfirmationHub ready when enabled. |
| RQ-7 | Think-Blocks | **Active. Metadata always, full content debug-only.** | No FC interference, valuable observability. |
| RQ-8 | Preflight | **Runtime health (Spark Agent) + FC verify + profiles loaded + context budget check (AD-3.4)** | Parser-mismatch was #1 Spike failure. Budget mismatch is preventable. |
| RQ-9 | Context Management | **Open — see §4.1. Pipeline reserved (AD-3.3).** | Hardest unsolved problem. Pipeline provides future path. |
| RQ-10 | Execution Routing | **M² structural routing (AD-3.2)** | Multi-device roadmap requires central routing authority. |

### 4.1 RQ-9: Context Management

**Problem:** Messages array grows each turn (~1,500–8,000 tokens after 2–6 calls in Spike). Qwen3-8B at 32K context (target, pending KV-cache profile update). Simple tasks: fine. Complex tasks (10+ calls, large files): window fills up. Cutting old messages risks losing information the LLM needs.

**Candidate strategies:**

| Strategy | Pro | Contra |
|----------|-----|--------|
| A. Hard abort | Simple, safe | Task fails |
| B. Tool-result trimming (replace old results with summaries) | Preserves call history | May lose critical detail |
| C. Sliding window (drop oldest turns) | Bounded | Loses early context |
| D. LLM-generated summary (= AD-3.3 compression) | Best retention | Extra LLM call, uncertain quality |
| E. Hybrid (trim → window → abort) | Graceful degradation | Most complex |

**Phase 1:** Strategy A (hard abort) + per-result truncation (12K, spike-proven). Sufficient for initial tasks.

**Phase 3.x:** Strategy D via AD-3.3 Result Processing Pipeline. Compression hook is contractually reserved from Phase 1 (audit fields present). Implementation follows WP 3.3 telemetry data.

---

## 5. Affected Files

| Area | Repo | Change |
|------|------|--------|
| `Gepetto/EC/S5workerbee/` | Gepetto | **New** — Worker module with contract + profiles sub-packages |
| `Gepetto/MK/policies/worker_policy.yaml` | Gepetto | **New** — Safety limits, stagnation thresholds, tool permissions |
| `Gepetto/MK/policies/worker_models.yaml` | Gepetto | **New** — Governance Profiles with `capabilities` field |
| `Gepetto/M2/policy/` | Gepetto | **Extend** — Worker policy eval + governance bundle API |
| `Gepetto/M2/flow/` | Gepetto | **New or Extend** — `/execute` endpoint, execution path routing (AD-3.2) |
| `Gepetto/M2/audit_logger.py` | Gepetto | **Extend** — Worker audit events |
| `D:\Lab\workspace\` | Architecture | **New** — This concept + master.md update + Strategic Plan update |

**Dependencies:** Tool Schema → S1 API (stable). Loop → Schema + Profiles + Stagnation + M² governance bundle. Profiles: Governance via MK/M², Execution S5-internal. Bootstrap slots: independent (WP 3.2). Execution routing: M² `/execute` → S5 or S2.

---

## 6. Risks & Mitigations

| Risk | Impact | Mitigation |
|------|--------|------------|
| Parser-mismatch on new models | High | Mandatory preflight FC verification. Execution Profile makes parser explicit. |
| Context fills up on complex tasks | Medium | Phase 1: hard abort + truncation. AD-3.3 pipeline reserved for compression. Revisit after WP 3.3 telemetry. |
| Profile split too complex | Medium | Profile key as single link. Governance is 6 fields. Merge back if unnecessary. |
| vLLM lock-in | Medium | Governance Profile is runtime-agnostic. New runtime = new execution profile only. |
| Stagnation thresholds wrong | Low | MK-configurable. Tune with production data. |
| M² routing adds latency | Low | Routing = 3 lookups + 1 forward. No request parsing. Monitor in WP 3.3. |
| M² as SPOF for Worker + Chat | Medium | Phase 3: acceptable (M² already on critical path for governance). Monitor. If problematic: M² health bypass for plain chat. |
| Context budget mismatch (governance ≠ runtime) | High | AD-3.4 preflight check. Fail fast, fail loud. |
| Multi-device complexity | Medium | Phase 3: single device only. `device` field reserved in Discovery API. Multi-device routing deferred to Phase 3.x. |

---

## 7. Fallback Scenarios

| Scenario | Action |
|----------|--------|
| Contract too abstract | Spike scripts as executable reference |
| Session state too heavy | Summarization (RQ-9 Strategy D / AD-3.3 compression) before S2 escalation |
| Profile split friction | Merge back to single file |
| M² API not ready | **Temporary dev bootstrap (flagged debt).** Not valid production. M² required per Target Architecture §12. |
| M² routing too slow | Direct S5 calls as temporary bypass. Refactor once M² is optimized. |
| New runtime arrives | New Execution + Governance Profile. Contract unchanged. |
| Bootstrap knowledge essential | WP 3.2 slots defined. Fill without contract change. |
| Second device (ASUS P16) | M² Discovery adds device field. S5 runs on each device independently. M² routes. |

---

## 8. Implementation Order

| # | What | Commit |
|---|------|--------|
| 1 | Scaffold `EC/S5workerbee/` | `feat(S5workerbee): scaffold module` |
| 2 | Tool schema contract (from Spike) | `feat(S5workerbee): add tool schema contract` |
| 3 | Result envelope + error types + processing pipeline fields | `feat(S5workerbee): add result envelope and errors` |
| 4 | Stagnation detection | `feat(S5workerbee): add stagnation detection` |
| 5 | Preflight verification (incl. context budget check) | `feat(S5workerbee): add preflight` |
| 6 | Worker loop (from Spike runner) | `feat(S5workerbee): add worker loop` |
| 7 | MK policies (worker_policy + worker_models with capabilities) | `feat(mk): add worker policies` |
| 8 | M² extension (permissions + governance bundle API) | `feat(m2): add worker policy support` |
| 9 | M² execution routing (`/execute` endpoint) | `feat(m2): add execution path routing` |
| 10 | M² Worker Discovery API | `feat(m2): add worker discovery endpoint` |
| 11 | M² audit extension | `feat(m2): add worker audit events` |
| 12 | Execution profiles + loader | `feat(S5workerbee): add execution profiles` |
| 13 | Unit tests | `test(S5workerbee): add contract tests` |
| 14 | Integration tests | `test(S5workerbee): add integration tests` |
| 15 | master.md + Strategic Plan update | `docs(workspace): update for WP 3.1 v0.6` |
| 16 | Smoke test on Spark | — |
| 17 | Tag `v3.1.0` | Both repos |

---

## 9. Testing Checklist

### Unit Tests

| # | Test | Expected |
|---|------|----------|
| 1 | format_openai_tools → valid JSON Schema | type/function/parameters present |
| 2 | Subset filtering excludes denied tools | Only allowed tools |
| 3 | Governance fields not in LLM output | client_id absent |
| 4 | Error envelope uniform structure | status + error_type + message + retryable |
| 5 | Success envelope with truncation + pipeline fields | status=success + processing_stage=raw_truncated + original_chars + delivered_chars + trace_ref |
| 6 | 3x identical call → stagnation | Abort triggered |
| 7 | 3x consecutive errors → stagnation | Abort triggered |
| 8 | Normal sequence → no stagnation | All checks pass |
| 9 | WorkerResult frozen | Cannot mutate |
| 10 | think_blocks=None without debug | Metadata only |
| 11 | Truncation > max_single_tool_result_chars | Notice appended, processing_stage=raw_truncated |
| 12 | Governance Profile via M² | Loads correctly, capabilities field present |
| 13 | Execution Profile local | Loads correctly |
| 14 | Profile key match | Merged config complete |
| 15 | Missing execution profile → preflight error | profile_not_found |
| 16 | Safety abort → final_answer=null | Diagnostic in error field |
| 17 | Context budget mismatch → preflight_failed | context_budget_mismatch (AD-3.4) |
| 18 | Governance Profile without capabilities → rejection | Capabilities field mandatory |
| 19 | Reserved pipeline fields present but null in Phase 1 | source_stage=null, compression_method=null, compression_model=null |

### Integration Tests

| # | Test | Expected |
|---|------|----------|
| 20 | Preflight: Access Service health | Healthy |
| 21 | Preflight: vLLM health via Spark Agent | Model info returned |
| 22 | Preflight: context_limit ≤ max-model-len | Passes |
| 23 | Loop: Spike Test A (tree + list) | Final answer with structure |
| 24 | Loop: Spike Test D (CI/CD search) | Reports only file-supported evidence |
| 25 | Forced stagnation → detection | Abort, final_answer=null, diagnostic |
| 26 | M² tool permissions | Denied tools hidden from LLM |
| 27 | M² execution routing: worker profile → S5 | Request reaches S5 |
| 28 | M² execution routing: chat-only profile → S2 | Request reaches S2 |
| 29 | Worker Discovery: returns capabilities + runtime_status | Correct aggregation |
| 30 | Audit event logged with processing_stage | JSONL with required fields |

---

## 10. Handoff Information

**Spike Reference:** `D:\Lab\Spike\` — `tool_schema.py`, `spike_runner.py`, `config.py`, `preflight.py`, `SPIKE_REPORT.md`

**Integration Points:** `Gepetto/EC/file_service/adapters/http_adapter.py` (S1 API), `Gepetto/M2/policy/policy_engine.py` (extend), `Gepetto/M2/audit_logger.py` (extend), `Gepetto/MK/policies/` (clients.yaml, zones.yaml)

**UI Reference:** `Gepetto/EC/ui/js/panels/runtime-launch-panel.js` (lifecycle), `Gepetto/EC/ui/js/panels/chat-heavy-view.js` (conversation surface), `Gepetto/EC/ui/js/services/heavy-client.js` (API pattern)

**Architecture:** `workspace/Target_Architecture.md` (constitution), `workspace/Legacy_Patterns.md` (anti-patterns)

**Multi-device roadmap:**
- Phase 3: Spark only (single device)
- Phase 3.x: ASUS P16 with RTX 5090, own vLLM, own S5 instance
- Phase 4+: Cross-device worker delegation via M²

---

## Appendix A: Target Architecture Validation

Current design aligned with Target Architecture quality gates:

- **Domain boundaries (§10):** S5=EC, M²=enforcement+routing, MK=policy, Epoptis=observe via audit. Execution mechanics stay in S5. Routing stays in M².
- **Five Prohibitions (§8):** M² doesn't define policy, Epoptis observe-only, EC doesn't self-govern.
- **Dependencies (§11):** Worker→M² PDP for governance, M²→S5 for execution routing, config via M² API not filesystem.
- **Governance type (§6):** System governance (MK defines, M² enforces) for permissions and limits.
- **State ownership (§5):** Session=volatile Worker-local, audit→Epoptis, policies→MK, execution profiles→S5.
- **Anti-patterns:** Cyclic loop (not linear pipeline), deterministic validation (not probabilistic scoring).
- **M² complexity (§2a):** Gains execution routing + governance bundle API. Routing is thin (3 lookups + forward). No execution logic. Monitor complexity growth.
- **M² as execution router:** Target Architecture §2a defines "Flow Control" as M² subsystem for "Request routing, approval queue orchestration." Structural execution path routing is a valid application of this responsibility. M² is selected for this role based on the multi-device roadmap (Appendix B), not as an inherent architectural obligation. The thin-router boundary (§3.0a AD-3.2) ensures M² does not exceed its defined scope.

---

## Appendix B: Multi-Device Architecture Notes (v0.6 — new)

This section documents the known multi-device roadmap to ensure the contract is forward-compatible. **No multi-device implementation is in scope for WP 3.1 or WP 3.3. Phase 3 = single device (Spark) only.**

The multi-device roadmap is the **strategic justification** for selecting M² as execution router (AD-3.2) in Phase 3 — not the current implementation scope. The architecture is designed now to avoid refactoring when the second device arrives.

### Known Roadmap

| Step | Scope | Architecture Impact |
|------|-------|-------------------|
| **Step 1** | Spark: Unified chat (Ollama start/stop-capable, one chat window) | RuntimeLaunch expansion, ChatPanel simplification |
| **Step 2** | ASUS P16 (RTX 5090): Own vLLM, own S5 instance, own Worker chat | M² device registry, Discovery API `device` field, S5 deployed on second device |
| **Step 3** | Hybrid: Cross-device Worker↔Worker information exchange | M² as cross-device mediator, Worker delegation protocol |

### Contract Compatibility

| Contract Element | Multi-device Impact |
|-----------------|-------------------|
| Governance Profile | Add `device` or `device_affinity` field (which device runs this profile) |
| Execution Profile | Device-local (each S5 instance has its own) |
| M² `/execute` | Adds device routing to existing capability routing |
| Worker Discovery | `device` field already reserved in §3.9 response |
| Worker Result | No change (device-agnostic) |
| Audit | Add `device` to correlation context |
