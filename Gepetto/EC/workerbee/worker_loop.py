# ---
# Header_Standard: "V1.4"
# Title: "S5 Worker Loop"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.WorkerLoop"
# FilePath: "Gepetto/EC/workerbee/worker_loop.py"
# Layer: "Execution"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Core multi-turn agentic loop. Receives task + governance bundle,
#   runs preflight, calls LLM in a loop, executes tools via S1 HTTP,
#   processes results through AD-3.3 pipeline, checks stagnation,
#   returns WorkerResult. S5 speaks outbound to S1 (tools) and vLLM
#   (LLM calls). Does NOT call back to M2 during execution.
# DocID: "wb-workerloop-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.ToolSchema"
#   - "Gepetto.EC.WorkerBee.ResultEnvelope"
#   - "Gepetto.EC.WorkerBee.TurnDegeneration"
#   - "Gepetto.EC.WorkerBee.LoopControl"
#   - "Gepetto.EC.WorkerBee.ToolDecode"
#   - "Gepetto.EC.WorkerBee.Preflight"
#   - "Gepetto.EC.WorkerBee.ExecutionProfiles"
#   - "Gepetto.EC.FileService.HttpAdapter"
# DependsOn:
#   - "pip:httpx@0.27.0"
# ---

"""
Worker Loop

Core multi-turn agentic cycle:
  RECEIVE → Preflight → LOOP (LLM → Tools → Stagnation) → TERMINATE

Messages grow per turn (~4 chars/token heuristic); tool results run the AD-3.3
pipeline (Phase 1 = truncation); governance fields (client_id) are injected at
tool execution, never in the LLM; think blocks are tracked (metadata always,
content debug-only); every termination path produces a WorkerResult.
"""

from __future__ import annotations

import json
import logging
import re
import time
import uuid
from typing import Any, Callable

import httpx

from .execution_profiles import ExecutionProfile
from .preflight import check_bootstrap_budget, run_preflight
from Gepetto.EC.contracts.tool_failure_contract import FailureClass
from .approval_polling import (
    ApprovalAction,
    poll_read_session,
    poll_write_approval,
)
from .result_envelope import (
    GovernanceBundle,
    Termination,
    ToolErrorType,
    WorkerResult,
    WorkerTaskRequest,
    make_error_envelope,
    make_worker_result,
)
from .turn_degeneration import TurnDegenerationTracker
from .loop_control import LoopControlState
from .tool_decode import (
    decode_tool_failure,
    maybe_emit_pre_epoptis_audit,
)
from .tool_result_projection import (
    envelope_to_result,
    llm_tool_content,
    success_envelope_from_200,
    typed_error_result,
)
from .tool_schema import (
    ALL_TOOL_NAMES,
    CANONICAL_TOOLS,
    WRITE_TOOL_NAMES,
    format_openai_tools,
    get_http_endpoint,
)

logger = logging.getLogger(__name__)

# Injectable transport seams. Production callers use the httpx/time defaults;
# tests pass fakes as arguments instead of monkey-patching the module globals,
# so a function move can never silently unbind a patch target.
PostFn = Callable[..., httpx.Response]
GetFn = Callable[..., httpx.Response]
SleepFn = Callable[[float], None]

# Timeouts
LLM_REQUEST_TIMEOUT = 600  # seconds — large models (32B+) with high max_tokens need time
TOOL_REQUEST_TIMEOUT = 15  # seconds — S1 calls are fast
ACCESS_CLIENT_ID = "internal_2"


# ============================================================================
# Think Block Extraction
# ============================================================================


def extract_think_block(content: str | None) -> tuple[str | None, str | None]:
    """Separate <think>...</think> from remaining content, as
    (think_content, remaining_content)."""
    if not content:
        return None, content
    match = re.search(r"<think>(.*?)</think>", content, re.DOTALL)
    if match:
        think = match.group(1).strip()
        remaining = content[:match.start()] + content[match.end():]
        remaining = remaining.strip() or None
        return think, remaining
    return None, content


# ============================================================================
# Context Estimation
# ============================================================================


def estimate_tokens(messages: list[dict]) -> int:
    """Rough token estimate: ~4 chars per token (Phase 1 heuristic)."""
    total_chars = sum(len(json.dumps(m, ensure_ascii=False)) for m in messages)
    return total_chars // 4


# ============================================================================
# Tool Execution
# ============================================================================


def execute_tool_call(
    tool_name: str,
    arguments: dict,
    s1_base_url: str,
    trace_ref: str,
    max_result_chars: int,
    reason_map_override: dict[str, str] | None = None,
    allow_session_poll: bool = True,
    *,
    post_fn: PostFn = httpx.post,
    get_fn: GetFn = httpx.get,
    sleep_fn: SleepFn = time.sleep,
) -> dict[str, Any]:
    """Execute a tool call against S1 Access Service, returning a result dict.

    allow_session_poll gates the read-session poll-and-repeat.
    The default True drives the normal path; the post-approval re-issue calls
    back with False so a second session_required cannot re-enter a poll window
    (single-shot bound).
    """
    endpoint, method = get_http_endpoint(tool_name)

    if endpoint is None:
        return typed_error_result(
            trace_ref=trace_ref,
            error_type=ToolErrorType.UNKNOWN_TOOL.value,
            message=f"Tool '{tool_name}' not found. Available: {ALL_TOOL_NAMES}",
            failure_class=FailureClass.UNKNOWN_TOOL.value,
        )

    url = f"{s1_base_url}{endpoint}"
    headers = {"X-Access-Client-Id": ACCESS_CLIENT_ID}

    # Inject governance client_id into request body
    body = {**arguments, "client_id": ACCESS_CLIENT_ID}

    try:
        resp = post_fn(url, json=body, headers=headers, timeout=TOOL_REQUEST_TIMEOUT)
        if resp.status_code == 200:
            envelope = success_envelope_from_200(
                resp.text, tool_name, trace_ref, max_result_chars,
            )
            return envelope_to_result(envelope)
        elif resp.status_code == 202:
            # A 202 carries one of two governance waits, discriminated on the
            # body `status`:
            #   session_required     -> read-session poll-and-repeat (new path)
            #   pending_confirmation -> write-approval poll (unchanged AD-3.17)
            try:
                body202 = resp.json()
            except Exception:
                body202 = {}
            if not isinstance(body202, dict):
                body202 = {}
            status202 = body202.get("status")
            request_id = body202.get("request_id")

            if status202 == "session_required":
                if not allow_session_poll:
                    # Single-shot bound: the re-issued read after approval hit
                    # session_required again (store race / instant re-expiry).
                    # Never re-enter a fresh poll window -- surface the honest
                    # approval timeout instead of recursing.
                    return typed_error_result(
                        trace_ref=trace_ref,
                        error_type=ToolErrorType.READ_SESSION_APPROVAL_TIMEOUT.value,
                        message="Read session re-required after approval; not re-polling",
                        failure_class=FailureClass.APPROVAL_TIMEOUT.value,
                    )
                logger.info("Tool %s returned 202 (session_required), polling read session",
                            tool_name)
                decision = poll_read_session(
                    tool_name, arguments, s1_base_url, trace_ref, max_result_chars,
                    reason_map_override,
                    get_fn=get_fn, sleep_fn=sleep_fn,
                )
                if decision.action == ApprovalAction.REISSUE_ORIGINAL_CALL:
                    # Approved session -> repeat the ORIGINAL tool call exactly
                    # once, bounded (allow_session_poll=False so a second
                    # session_required cannot re-enter a poll window). The poller
                    # never touches the executor; the single re-issue lives here.
                    return execute_tool_call(
                        tool_name=tool_name,
                        arguments=arguments,
                        s1_base_url=s1_base_url,
                        trace_ref=trace_ref,
                        max_result_chars=max_result_chars,
                        reason_map_override=reason_map_override,
                        allow_session_poll=False,
                        post_fn=post_fn, get_fn=get_fn, sleep_fn=sleep_fn,
                    )
                return decision.result

            if not request_id:
                return typed_error_result(
                    trace_ref=trace_ref,
                    error_type=ToolErrorType.TOOL_HTTP_ERROR.value,
                    message="HTTP 202 but no request_id in response",
                    failure_class=FailureClass.UNKNOWN.value,
                )
            logger.info("Tool %s returned 202 (pending), polling request %s",
                        tool_name, request_id)
            return poll_write_approval(
                request_id, s1_base_url, trace_ref, max_result_chars,
                reason_map_override,
                tool_name=tool_name,
                get_fn=get_fn, sleep_fn=sleep_fn,
            ).result
        else:
            try:
                body = resp.json()
            except (json.JSONDecodeError, ValueError):
                body = {}
            decoded = decode_tool_failure(resp.status_code, body, reason_map_override)
            maybe_emit_pre_epoptis_audit(
                decoded,
                trace_ref=trace_ref,
                tool_name=tool_name,
                reason=body.get("reason") if isinstance(body, dict) else None,
            )
            envelope = make_error_envelope(
                trace_ref=trace_ref,
                error_type=ToolErrorType.TOOL_HTTP_ERROR.value,
                message=decoded.detail or f"HTTP {resp.status_code}: {resp.text[:500]}",
                failure_class=decoded.failure_class,
                outcome=decoded.outcome,
                terminal_scope=decoded.terminal_scope,
                remediation=decoded.remediation,
            )
            return envelope_to_result(envelope)
    except httpx.TimeoutException:
        return typed_error_result(
            trace_ref=trace_ref,
            error_type=ToolErrorType.TOOL_TIMEOUT.value,
            message=f"Tool call timed out after {TOOL_REQUEST_TIMEOUT}s",
            failure_class=FailureClass.TOOL_TIMEOUT.value,
        )
    except Exception as e:
        return typed_error_result(
            trace_ref=trace_ref,
            error_type=ToolErrorType.TOOL_HTTP_ERROR.value,
            message=str(e)[:500],
            failure_class=FailureClass.S1_UNAVAILABLE.value,
        )


# ============================================================================
# LLM Call
# ============================================================================


def call_llm(
    messages: list[dict],
    tools: list[dict],
    vllm_base_url: str,
    model_id: str,
    temperature: float,
    max_tokens: int,
    *,
    post_fn: PostFn = httpx.post,
) -> dict[str, Any]:
    """Call the LLM via OpenAI-compatible chat/completions. Returns the raw API
    response dict, or an error dict with 'error': True."""
    url = f"{vllm_base_url}/chat/completions"
    payload = {
        "model": model_id,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "messages": messages,
        "tools": tools,
        "tool_choice": "auto",
    }

    start = time.time()
    try:
        resp = post_fn(url, json=payload, timeout=LLM_REQUEST_TIMEOUT)
        elapsed_ms = int((time.time() - start) * 1000)
        if resp.status_code != 200:
            return {
                "error": True,
                "message": f"HTTP {resp.status_code}: {resp.text[:500]}",
                "wall_clock_ms": elapsed_ms,
            }
        data = resp.json()
        data["_wall_clock_ms"] = elapsed_ms
        return data
    except httpx.TimeoutException:
        return {
            "error": True,
            "message": f"LLM timeout after {LLM_REQUEST_TIMEOUT}s",
            "wall_clock_ms": int((time.time() - start) * 1000),
        }
    except Exception as e:
        return {
            "error": True,
            "message": str(e)[:500],
            "wall_clock_ms": int((time.time() - start) * 1000),
        }


# ============================================================================
# Core Worker Loop
# ============================================================================


def run_worker_task(
    request: WorkerTaskRequest,
    s1_base_url: str,
    vllm_base_url: str,
    execution_profiles: dict[str, ExecutionProfile] | None = None,
    debug_think_blocks: bool = False,
) -> WorkerResult:
    """Execute a worker task end-to-end. Returns a WorkerResult always, even on
    error — never raises. debug_think_blocks includes think-block content in the
    result."""
    task_id = f"task-{uuid.uuid4().hex[:12]}"
    start_time = time.time()
    bundle = request.governance_bundle

    preflight_result = run_preflight(
        bundle=bundle,
        s1_base_url=s1_base_url,
        vllm_base_url=vllm_base_url,
        execution_profiles=execution_profiles,
        model_id=request.model_id,
    )
    if not preflight_result.passed:
        logger.warning("Preflight failed: %s", preflight_result.failure_summary)
        term = Termination.PREFLIGHT_FAILED
        for c in preflight_result.failed_checks:
            if "context_budget_mismatch" in c.detail:
                term = Termination.CONTEXT_BUDGET_MISMATCH
                break
        return make_worker_result(
            request=request, task_id=task_id, termination=term,
            total_turns=0, total_tool_calls=0, start_time=start_time,
            messages_tokens=0, tool_call_log=[],
            error=preflight_result.failure_summary,
        )

    # --- Bootstrap budget check (AD-3.10) ---
    bootstrap_check = check_bootstrap_budget(
        system_prompt=request.bootstrap.system_prompt,
        pre_task_context=request.bootstrap.pre_task_context,
    )
    if not bootstrap_check.passed:
        logger.warning("Bootstrap budget exceeded: %s", bootstrap_check.detail)
        return make_worker_result(
            request=request, task_id=task_id,
            termination=Termination.PREFLIGHT_FAILED,
            total_turns=0, total_tool_calls=0, start_time=start_time,
            messages_tokens=0, tool_call_log=[],
            error=bootstrap_check.detail,
        )
    logger.info("Bootstrap budget: %s", bootstrap_check.detail)

    allowed = bundle.permissions.allowed_tools
    tools = format_openai_tools(tool_names=allowed)
    max_result_chars = bundle.limits.max_single_tool_result_chars
    max_turns = bundle.limits.max_turns

    degeneration = TurnDegenerationTracker(
        max_identical_signature=bundle.loop_policy.turn_degeneration.max_identical_signature,
        max_empty_turns=bundle.loop_policy.turn_degeneration.max_empty_turns,
    )
    loop_control = LoopControlState.from_policy(bundle.loop_policy.failure_class_actions)

    messages: list[dict] = [
        {"role": "system", "content": request.bootstrap.system_prompt},
    ]

    workspace_root = preflight_result.workspace_root
    workspace_info = ""
    if workspace_root:
        workspace_info = f"The workspace root is: {workspace_root}\n\n"
        logger.info("Workspace root injected: %s", workspace_root)

    task_content = request.task
    prefix = workspace_info + (request.bootstrap.pre_task_context or "")
    if prefix:
        task_content = f"{prefix}\n\n{request.task}"
    messages.append({"role": "user", "content": task_content})

    tool_call_log: list[dict[str, Any]] = []
    total_tool_calls = 0
    think_block_count = 0
    think_block_chars_total = 0
    think_blocks_debug: list[str] = []
    llm_retry_count = 0
    write_ops_count = 0
    max_write_ops = bundle.limits.max_write_ops_per_task

    for turn in range(1, max_turns + 1):
        msgs_tokens = estimate_tokens(messages)
        logger.info("Turn %d (≈%d tokens) — calling LLM", turn, msgs_tokens)

        llm_response = call_llm(
            messages=messages,
            tools=tools,
            vllm_base_url=vllm_base_url,
            model_id=bundle.profile.model_id,
            temperature=bundle.profile.temperature,
            max_tokens=bundle.profile.max_tokens,
        )

        if llm_response.get("error"):
            if llm_retry_count < 1:
                llm_retry_count += 1
                logger.warning("LLM error (retry %d): %s", llm_retry_count, llm_response.get("message"))
                continue
            return make_worker_result(
                request=request, task_id=task_id, termination=Termination.LLM_ERROR,
                total_turns=turn, total_tool_calls=total_tool_calls,
                start_time=start_time, messages_tokens=msgs_tokens,
                tool_call_log=tool_call_log,
                think_block_count=think_block_count,
                think_block_chars_total=think_block_chars_total,
                error=llm_response.get("message", "unknown LLM error"),
                think_blocks=think_blocks_debug if debug_think_blocks else None,
            )

        choice = llm_response.get("choices", [{}])[0]
        message = choice.get("message", {})
        finish_reason = choice.get("finish_reason", "")
        tool_calls = message.get("tool_calls", [])
        content = message.get("content", "") or ""

        think_content, remaining_content = extract_think_block(content)
        if think_content:
            think_block_count += 1
            think_block_chars_total += len(think_content)
            if debug_think_blocks:
                think_blocks_debug.append(think_content)

        # Reset LLM retry counter on any successful response
        llm_retry_count = 0

        # --- Case 1: Tool calls ---
        if finish_reason == "tool_calls" and tool_calls:
            messages.append(message)

            for tc in tool_calls:
                fn = tc.get("function", {})
                tc_id = tc.get("id", f"tc_{turn}_{total_tool_calls}")
                tool_name = fn.get("name", "unknown")
                args_raw = fn.get("arguments", "{}")
                trace_ref = f"toolcall-{total_tool_calls:04d}"

                try:
                    args = json.loads(args_raw)
                except json.JSONDecodeError:
                    args = None

                if args is None:
                    result_dict = typed_error_result(
                        trace_ref=trace_ref,
                        error_type=ToolErrorType.INVALID_JSON.value,
                        message=f"Invalid JSON arguments: {args_raw[:200]}",
                        failure_class=FailureClass.INVALID_JSON.value,
                    )
                    was_error = True
                else:
                    result_dict = execute_tool_call(
                        tool_name=tool_name,
                        arguments=args,
                        s1_base_url=s1_base_url,
                        trace_ref=trace_ref,
                        max_result_chars=max_result_chars,
                        reason_map_override=bundle.loop_policy.reason_map,
                    )
                    was_error = result_dict.get("status") == "error"

                messages.append({
                    "role": "tool",
                    "tool_call_id": tc_id,
                    "content": json.dumps(llm_tool_content(result_dict), ensure_ascii=False),
                })

                total_tool_calls += 1

                tool_call_log.append({
                    "turn": turn,
                    "trace_ref": trace_ref,
                    "tool_name": tool_name,
                    "arguments": args,
                    "status": result_dict.get("status"),
                    "processing_stage": result_dict.get("processing_stage"),
                    "original_chars": result_dict.get("original_chars"),
                    "delivered_chars": result_dict.get("delivered_chars"),
                    "was_error": was_error,
                    # Operator-facing reason: same message+remediation the model
                    # gets via llm_tool_content; without this the UI shows bare status.
                    "message": result_dict.get("message"),
                    "remediation": result_dict.get("remediation"),
                })

                # Turn-degeneration tracking -- identical-signature is success-keyed;
                # error repetition is owned by the loop-control budgets below.
                degeneration.record_tool_call(
                    tool_name, args,
                    is_success=result_dict.get("status") == "success",
                )

                # Semantic loop control — runs BEFORE the
                # turn-degeneration check. Aborts on an exhausted failure-class budget
                # or a task-terminal denial; the server builds the final answer
                # from failure_class + remediation (no extra LLM turn).
                loop_decision = loop_control.record_tool_result(
                    failure_class=result_dict.get("failure_class"),
                    terminal_scope=result_dict.get("terminal_scope"),
                    call_signature=LoopControlState.call_signature(tool_name, args),
                    is_success=result_dict.get("status") == "success",
                )
                if loop_decision.should_abort:
                    abort_error = loop_decision.detail or "terminal tool denial"
                    remediation = result_dict.get("remediation")
                    if remediation:
                        abort_error = f"{abort_error}. {remediation}"
                    logger.warning("Loop control abort: %s", abort_error)
                    return make_worker_result(
                        request=request, task_id=task_id,
                        termination=Termination(loop_decision.termination),
                        total_turns=turn, total_tool_calls=total_tool_calls,
                        start_time=start_time,
                        messages_tokens=estimate_tokens(messages),
                        tool_call_log=tool_call_log,
                        think_block_count=think_block_count,
                        think_block_chars_total=think_block_chars_total,
                        error=abort_error,
                        think_blocks=think_blocks_debug if debug_think_blocks else None,
                    )

                # Write-ops counter (INV-2)
                if result_dict.get("status") == "success" and tool_name in WRITE_TOOL_NAMES:
                    write_ops_count += 1
                    if write_ops_count >= max_write_ops:
                        logger.warning(
                            "Write limit reached: %d/%d (last: %s)",
                            write_ops_count, max_write_ops, tool_name,
                        )
                        return make_worker_result(
                            request=request, task_id=task_id,
                            termination=Termination.WRITE_LIMIT_EXCEEDED,
                            total_turns=turn, total_tool_calls=total_tool_calls,
                            start_time=start_time,
                            messages_tokens=estimate_tokens(messages),
                            tool_call_log=tool_call_log,
                            think_block_count=think_block_count,
                            think_block_chars_total=think_block_chars_total,
                            error=f"Write limit exceeded: {write_ops_count}/{max_write_ops} (last: {tool_name})",
                            think_blocks=think_blocks_debug if debug_think_blocks else None,
                        )

            stag = degeneration.check()
            if stag is not None:
                logger.warning("Turn degeneration: %s", stag.detail)
                return make_worker_result(
                    request=request, task_id=task_id,
                    termination=Termination.STAGNATION,
                    total_turns=turn, total_tool_calls=total_tool_calls,
                    start_time=start_time,
                    messages_tokens=estimate_tokens(messages),
                    tool_call_log=tool_call_log,
                    think_block_count=think_block_count,
                    think_block_chars_total=think_block_chars_total,
                    error=stag.detail,
                    think_blocks=think_blocks_debug if debug_think_blocks else None,
                )

        # --- Case 2: Final answer (stop) ---
        elif finish_reason == "stop":
            final_answer = remaining_content or content
            return make_worker_result(
                request=request, task_id=task_id,
                termination=Termination.FINAL_ANSWER,
                total_turns=turn, total_tool_calls=total_tool_calls,
                start_time=start_time,
                messages_tokens=estimate_tokens(messages),
                tool_call_log=tool_call_log,
                think_block_count=think_block_count,
                think_block_chars_total=think_block_chars_total,
                final_answer=final_answer,
                think_blocks=think_blocks_debug if debug_think_blocks else None,
            )

        # --- Case 3: Length (max_tokens exhausted) ---
        elif finish_reason == "length":
            return make_worker_result(
                request=request, task_id=task_id,
                termination=Termination.FINISH_LENGTH,
                total_turns=turn, total_tool_calls=total_tool_calls,
                start_time=start_time,
                messages_tokens=estimate_tokens(messages),
                tool_call_log=tool_call_log,
                think_block_count=think_block_count,
                think_block_chars_total=think_block_chars_total,
                error="finish_reason=length (max_tokens exhausted or think-block overflow)",
                think_blocks=think_blocks_debug if debug_think_blocks else None,
            )

        # --- Case 4: Empty turn (no tool calls, no stop) ---
        else:
            degeneration.record_empty_turn()
            stag = degeneration.check()
            if stag is not None:
                return make_worker_result(
                    request=request, task_id=task_id,
                    termination=Termination.STAGNATION,
                    total_turns=turn, total_tool_calls=total_tool_calls,
                    start_time=start_time,
                    messages_tokens=estimate_tokens(messages),
                    tool_call_log=tool_call_log,
                    think_block_count=think_block_count,
                    think_block_chars_total=think_block_chars_total,
                    error=stag.detail,
                    think_blocks=think_blocks_debug if debug_think_blocks else None,
                )
            # Append whatever the LLM said and continue
            if content:
                messages.append({"role": "assistant", "content": content})

    # --- Max turns exhausted ---
    return make_worker_result(
        request=request, task_id=task_id, termination=Termination.MAX_TURNS,
        total_turns=max_turns, total_tool_calls=total_tool_calls,
        start_time=start_time, messages_tokens=estimate_tokens(messages),
        tool_call_log=tool_call_log,
        think_block_count=think_block_count,
        think_block_chars_total=think_block_chars_total,
        error=f"{max_turns}/{max_turns} turns exhausted",
        think_blocks=think_blocks_debug if debug_think_blocks else None,
    )
