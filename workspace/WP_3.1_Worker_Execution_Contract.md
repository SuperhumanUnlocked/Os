# WP 3.1 — Worker Execution Contract: Concept

**Version:** v0.5 (final)  
**Date:** 2026-03-18  
**Author:** Claude  
**Reviews:** ChatGPT (Approve w/ corrections v0.1, v0.4), Gemini (Approved v0.1, v0.4), Mirko (corrections v0.3)  
**Implementation:** Claude + Mirko  
**Testing:** Mirko (Spark + Windows)

---

## 1. Context

Phase 3.0b (Spike Gate) APPROVED. vLLM + Qwen3 proven. Qwen3-8B-FP4 recommended Worker (5/5 tests, ~35 t/s, ~10 GB). Direction: **A-lite** (Orchestrator first, knowledge second). Spike showed FC works — remaining problems are orchestration, parser normalization, context control, failure recovery.

**In Scope:** Formal Worker Execution Contract for S5 Worker Bees — tool schema, worker loop, model execution profiles, governance integration, context management, error handling, bootstrap injection points. M² integration **requirements** are in scope; M² **implementation** is not.

**Not in Scope:** Implementation (WP 3.3), Worker Pack content (WP 3.2), Epoptis (WP 3.4), S2/M² implementation.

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

### 2.2 What's Missing

| Gap | Contract Need |
|-----|---------------|
| No formal Worker module | S5 under `EC/S5workerbee/` |
| No parser registry | Execution Profile as formal config |
| No loop/stagnation detection | Stagnation detection in S5 (GPT-OSS looped 20x in Spike) |
| No context management strategy | Open problem — see RQ-9 |
| No M² Worker integration | Tool permissions, safety limits via M² |
| No bootstrap context slots | Defined injection points for WP 3.2 |
| No error taxonomy | Structured categories with recovery actions |

---

## 3. Design

### 3.0 Plain-English Overview

A Worker gets a task ("Read the M2 code and explain the architecture"):

1. **Preparation.** Fetch a governance bundle from M² at task init (which brain, which tools, what limits — one call, not per-turn). Load execution profile locally (how to talk to this brain).
2. **Health Check.** Verify LLM running + FC works. If not, stop.
3. **Work Loop.** Give LLM the task. LLM calls tools (read directory, read file, search...). Worker executes tools, returns results. Repeat until LLM says "Done, here is my answer."
4. **Safety Nets.** Stagnation (same call 3x) → abort. Too many errors → abort. Context full → abort. These are **resource-control limits** (VRAM, GPU time, system stability), not monetary billing limits.
5. **Audit.** Every tool call logged.

**Project sequence:** WP 3.1 (Concept) → WP 3.2 (Bootstrap Knowledge) → WP 3.3 (Implementation) → WP 3.4 (Epoptis Observability)

### 3.1 Approach

Four sub-contracts:

1. **Tool Schema Contract** — tools, descriptions, runtime formatting
2. **Worker Loop Contract** — multi-turn cycle, state, termination
3. **Model Execution Profile** — Governance Profile (MK/M²) + Execution Profile (S5)
4. **Governance Contract** — M² integration for permissions, safety limits, audit

Design follows Spike patterns. Avoids anti-patterns from `Legacy_Patterns.md` (no linear pipeline, no probabilistic scoring). Worker implements **cyclic agentic loop** with **deterministic tool validation**. Each execution is **single-task scoped**.

**Responsibility split:**

| Concern | Owner | Rationale |
|---------|-------|-----------|
| Stagnation Detection | S5 | FC-semantic (requires tool call history) |
| Error Recovery (retry/abort) | S5 | Loop-semantic (S5 drives multi-turn) |
| Runtime Health | Spark Agent | Operational (container lifecycle, GPU) |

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

**Tool-Result Envelope** (proposed contract shape):

All tool results use a uniform structure. Truncation is **not an error** — it is expected bounded delivery:

| Field | Present | Purpose |
|-------|---------|---------|
| `status` | Always | `"success"` or `"error"` |
| `data` | On success | Tool result payload |
| `truncated` | On success | `true` if result was cut to max chars, with notice appended |
| `error_type` | On error | `unknown_tool`, `invalid_json`, `tool_http_error`, `tool_timeout` |
| `message` | On error or truncated | Human-readable description |
| `retryable` | On error | Guides loop: retry once or pass error to LLM |

Truncation at 12,000 chars with notice. Unknown tool → error listing available tools.

### 3.3 Sub-Contract 2: Worker Loop

```
INIT → Fetch governance bundle (M², one call) → Load execution profile (S5-local)
     → Inject bootstrap + task → Select tools → Preflight
  ↓
LOOP → Context check → Call LLM → Parse response
  ├── tool_calls → Execute → Stagnation check → Continue
  ├── stop → FINAL ANSWER
  ├── length → ABORT
  └── other → ERROR
  ↓
TERMINATE → Audit log → Return result envelope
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
| **Governance Profile** | Allowed models, runtime, status, context_limit, max_tokens, temperature | MK defines → M² serves API → S5 reads |
| **Execution Profile** | Parser, reasoning_parser, chat_template, vLLM flags, quantization, quirks | S5 owns |

Linked by **profile key**. If governance key has no matching execution profile → `profile_not_found` at preflight.

**Governance Profile** (MK-owned) — one example, further profiles follow same pattern:

```yaml
# MK/policies/worker_models.yaml
worker_models:
  qwen3_8b_fp4:
    display_name: "Qwen3-8B-FP4 (NVFP4) — Worker Default"
    runtime: vllm
    model_id: "nvidia/Qwen3-8B-FP4"
    status: recommended    # recommended | supported | experimental | paused
    context_limit: 16384
    max_tokens: 2048
    temperature: 0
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
    vllm_flags: ["--enable-auto-tool-choice", "--tool-call-parser hermes", "--gpu-memory-utilization 0.80"]
    quirks: ["think_block_active: consumes tokens from max_tokens budget"]
```

**Rules:** MK approval needed to add/change model governance. No MK approval for execution tuning (parser/flags). M² serves governance via API and **gates access** — not blind YAML serving, but evaluating whether the requesting client may use the requested model. S5 never reads MK filesystem directly (Target Architecture §11).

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

**M² integration points:** Governance bundle at task init (profile + permissions + limits in one call), tool permission gating, audit logging, preflight validation.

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
                              # stagnation | llm_error | preflight_failed
    final_answer: str | None  # Non-null ONLY on finish_reason=stop
    total_turns: int
    total_tool_calls: int
    total_wall_clock_ms: int
    messages_array_tokens_final: int
    error: str | None         # Diagnostic detail on non-normal termination
    tool_call_log: list[dict]
    think_block_count: int          # Always present
    think_block_chars_total: int    # Always present
    think_blocks: list[str] | None  # Debug mode only
```

### 3.8 Error Taxonomy

| Category | Recovery | Audit |
|----------|----------|-------|
| `preflight_failed` | Never start | Log + alert |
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
| RQ-8 | Preflight | **Runtime health (Spark Agent) + FC verify + profiles loaded** | Parser-mismatch was #1 Spike failure. |
| RQ-9 | Context Management | **Open — see §4.1** | Hardest unsolved problem. |

### 4.1 RQ-9: Context Management

**Problem:** Messages array grows each turn (~1,500–8,000 tokens after 2–6 calls in Spike). Qwen3-8B has 16K context. Simple tasks: fine. Complex tasks (10+ calls, large files): window fills up. Cutting old messages risks losing information the LLM needs.

**Candidate strategies:**

| Strategy | Pro | Contra |
|----------|-----|--------|
| A. Hard abort | Simple, safe | Task fails |
| B. Tool-result trimming (replace old results with summaries) | Preserves call history | May lose critical detail |
| C. Sliding window (drop oldest turns) | Bounded | Loses early context |
| D. LLM-generated summary | Best retention | Extra LLM call, uncertain quality |
| E. Hybrid (trim → window → abort) | Graceful degradation | Most complex |

**Phase 1:** Strategy A (hard abort) + per-result truncation (12K, spike-proven). Sufficient for initial tasks. **Revisit after WP 3.3 telemetry.**

---

## 5. Affected Files

| Area | Repo | Change |
|------|------|--------|
| `Gepetto/EC/S5workerbee/` | Gepetto | **New** — Worker module with contract + profiles sub-packages |
| `Gepetto/MK/policies/worker_policy.yaml` | Gepetto | **New** — Safety limits, stagnation thresholds, tool permissions |
| `Gepetto/MK/policies/worker_models.yaml` | Gepetto | **New** — Governance Profiles |
| `Gepetto/M2/policy/` | Gepetto | **Extend** — Worker policy eval + governance bundle API |
| `Gepetto/M2/audit_logger.py` | Gepetto | **Extend** — Worker audit events |
| `D:\Lab\workspace\` | Architecture | **New** — This concept + master.md update |

**Dependencies:** Tool Schema → S1 API (stable). Loop → Schema + Profiles + Stagnation + M² governance bundle. Profiles: Governance via MK/M², Execution S5-internal. Bootstrap slots: independent (WP 3.2).

---

## 6. Risks & Mitigations

| Risk | Impact | Mitigation |
|------|--------|------------|
| Parser-mismatch on new models | High | Mandatory preflight FC verification. Execution Profile makes parser explicit. |
| Context fills up on complex tasks | Medium | Phase 1: hard abort + truncation. Revisit after WP 3.3 telemetry. |
| Profile split too complex | Medium | Profile key as single link. Governance is 5 fields. Merge back if unnecessary. |
| vLLM lock-in | Medium | Governance Profile is runtime-agnostic. New runtime = new execution profile only. |
| Stagnation thresholds wrong | Low | MK-configurable. Tune with production data. |

---

## 7. Fallback Scenarios

| Scenario | Action |
|----------|--------|
| Contract too abstract | Spike scripts as executable reference |
| Session state too heavy | Summarization (RQ-9 Strategy D) before S2 escalation |
| Profile split friction | Merge back to single file |
| M² API not ready | **Temporary dev bootstrap (flagged debt).** Not valid production. M² required per Target Architecture §12. |
| New runtime arrives | New Execution + Governance Profile. Contract unchanged. |
| Bootstrap knowledge essential | WP 3.2 slots defined. Fill without contract change. |

---

## 8. Implementation Order

| # | What | Commit |
|---|------|--------|
| 1 | Scaffold `EC/S5workerbee/` | `feat(S5workerbee): scaffold module` |
| 2 | Tool schema contract (from Spike) | `feat(S5workerbee): add tool schema contract` |
| 3 | Result envelope + error types | `feat(S5workerbee): add result envelope and errors` |
| 4 | Stagnation detection | `feat(S5workerbee): add stagnation detection` |
| 5 | Preflight verification | `feat(S5workerbee): add preflight` |
| 6 | Worker loop (from Spike runner) | `feat(S5workerbee): add worker loop` |
| 7 | MK policies (worker_policy + worker_models) | `feat(mk): add worker policies` |
| 8 | M² extension (permissions + governance bundle API) | `feat(m2): add worker policy support` |
| 9 | M² audit extension | `feat(m2): add worker audit events` |
| 10 | Execution profiles + loader | `feat(S5workerbee): add execution profiles` |
| 11 | Unit tests | `test(S5workerbee): add contract tests` |
| 12 | Integration tests | `test(S5workerbee): add integration tests` |
| 13 | master.md update | `docs(workspace): update for WP 3.1` |
| 14 | Smoke test on Spark | — |
| 15 | Tag `v3.1.0` | Both repos |

---

## 9. Testing Checklist

### Unit Tests

| # | Test | Expected |
|---|------|----------|
| 1 | format_openai_tools → valid JSON Schema | type/function/parameters present |
| 2 | Subset filtering excludes denied tools | Only allowed tools |
| 3 | Governance fields not in LLM output | client_id absent |
| 4 | Error envelope uniform structure | status + error_type + message + retryable |
| 5 | Success envelope with truncation | status=success + truncated=true + message |
| 6 | 3x identical call → stagnation | Abort triggered |
| 7 | 3x consecutive errors → stagnation | Abort triggered |
| 8 | Normal sequence → no stagnation | All checks pass |
| 9 | WorkerResult frozen | Cannot mutate |
| 10 | think_blocks=None without debug | Metadata only |
| 11 | Truncation > 12K | Notice appended, status=success |
| 12 | Governance Profile via M² | Loads correctly |
| 13 | Execution Profile local | Loads correctly |
| 14 | Profile key match | Merged config complete |
| 15 | Missing execution profile → preflight error | profile_not_found |
| 16 | Safety abort → final_answer=null | Diagnostic in error field |

### Integration Tests

| # | Test | Expected |
|---|------|----------|
| 17 | Preflight: Access Service health | Healthy |
| 18 | Preflight: vLLM health via Spark Agent | Model info returned |
| 19 | Loop: Spike Test A (tree + list) | Final answer with structure |
| 20 | Loop: Spike Test D (CI/CD search) | Reports only file-supported evidence |
| 21 | Forced stagnation → detection | Abort, final_answer=null, diagnostic |
| 22 | M² tool permissions | Denied tools hidden from LLM |
| 23 | Audit event logged | JSONL with required fields |

---

## 10. Handoff Information

**Spike Reference:** `D:\Lab\Spike\` — `tool_schema.py`, `spike_runner.py`, `config.py`, `preflight.py`, `SPIKE_REPORT.md`

**Integration Points:** `Gepetto/EC/file_service/adapters/http_adapter.py` (S1 API), `Gepetto/M2/policy/policy_engine.py` (extend), `Gepetto/M2/audit_logger.py` (extend), `Gepetto/MK/policies/` (clients.yaml, zones.yaml)

**Architecture:** `workspace/Target_Architecture.md` (constitution), `workspace/Legacy_Patterns.md` (anti-patterns)

---

## Appendix A: Target Architecture Validation

Current design appears aligned with Target Architecture quality gates, subject to Triangle Review confirmation of open questions (RQ-2, RQ-3, RQ-4, RQ-9):

- **Domain boundaries (§10):** S5=EC, M²=enforcement, MK=policy, Epoptis=observe via audit. Execution mechanics stay in S5.
- **Five Prohibitions (§8):** M² doesn't define policy, Epoptis observe-only, EC doesn't self-govern.
- **Dependencies (§11):** Worker→M² PDP, config via M² API not filesystem.
- **Governance type (§6):** System governance (MK defines, M² enforces) for permissions and limits.
- **State ownership (§5):** Session=volatile Worker-local, audit→Epoptis, policies→MK, execution profiles→S5.
- **Anti-patterns:** Cyclic loop (not linear pipeline), deterministic validation (not probabilistic scoring).
- **M² complexity (§2a):** Gains policy reading + bundle API, not execution logic. Stagnation stays in S5.
