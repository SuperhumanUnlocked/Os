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
#   - "Gepetto.EC.WorkerBee.Preflight"
#   - "Gepetto.EC.WorkerBee.ExecutionProfiles"
#   - "Gepetto.EC.WorkerBee.LlmClient"
#   - "Gepetto.EC.WorkerBee.ToolExecutor"
#   - "Gepetto.EC.WorkerBee.ToolResult"
#   - "Gepetto.EC.WorkerBee.LoopControl"
#   - "Gepetto.EC.WorkerBee.TurnDegeneration"
#   - "Gepetto.EC.WorkerBee.ResultEnvelope"
#   - "Gepetto.EC.WorkerBee.ToolSchema"
#   - "Gepetto.EC.Contracts.ToolFailureContract"
# DependsOn: []
# ---

"""
Worker Loop

Core multi-turn agentic cycle:
  RECEIVE → Preflight → LOOP (LLM → Tools → Stagnation) → TERMINATE

Input size is anchored on the server's own usage.prompt_tokens and only the
messages appended since that call are estimated (~4 chars/token heuristic), so
one figure — never two — is published per run and every turn leaves an
anchor/prediction/residual record. Tool results run the AD-3.3 pipeline
(Phase 1 = truncation); governance fields (client_id) are injected at tool
execution, never in the LLM; think blocks are tracked (metadata always, content
debug-only); every termination path produces a WorkerResult.
"""

from __future__ import annotations

import json
import logging
import re
import time
import uuid
from typing import Any

from Gepetto.EC.contracts.tool_failure_contract import FailureClass

from .execution_profiles import ExecutionProfile
from .llm_client import call_llm
from .loop_control import LoopControlState
from .preflight import check_bootstrap_budget, run_preflight
from .result_envelope import (
    BudgetBranch,
    CallBudgetDecision,
    ContextBudgetBreach,
    ContextBudgetError,
    ContextBudgetParams,
    Termination,
    ToolErrorType,
    WorkerErrorType,
    WorkerResult,
    WorkerTaskRequest,
    classify_context_breach,
    classify_partial_tail,
    decide_call_budget,
    make_worker_result,
    resolve_context_budget,
)
from .tool_executor import execute_tool_call
from .tool_result_projection import (
    llm_tool_content,
    typed_error_result,
)
from .tool_schema import (
    WRITE_TOOL_NAMES,
    format_openai_tools,
)
from .turn_degeneration import TurnDegenerationTracker

logger = logging.getLogger(__name__)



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
# Assistant History Message (BL-077 AP-5)
#
# One shape for an assistant turn in the history array, built by one function,
# used by every site that appends one. Before AP-5 the tool-call branch pushed
# the raw provider dict while the empty-turn branch rebuilt a different one, so
# the two paths disagreed about what an assistant turn even is.
# ============================================================================


def has_substance(content: str) -> bool:
    """Whether an assistant turn carries anything worth putting in the history.

    Non-whitespace content only. The previous `if content:` admitted a lone
    "\\n": a message that costs per-message framing tokens, enlarges the anchor
    delta and occupies a turn in the degeneration record while contributing no
    text either a reader or the model can use.

    A think block IS content and survives this untouched -- a turn whose whole
    payload is reasoning is substantive and is carried verbatim. This predicate
    normalises whitespace; it does not filter reasoning.

    Content is the only thing weighed, and that is complete rather than partial
    (D16). The admitted field set for an assistant turn is
    {role, content, tool_calls}: `role` is constant, and the sole caller is
    Case 4, which by construction never carries tool calls -- they are refused
    there, not appended. So content is the only field left that can differ, and
    a predicate consulting more would be answering a question no caller asks.
    """
    return bool(content.strip())


def normalise_tool_calls(
    tool_calls: list[dict[str, Any]],
    *,
    turn: int,
    call_offset: int,
) -> list[dict[str, Any]]:
    """Normalise provider tool calls to the one shape the history carries.

    Every entry ends up with ``id``, ``function.name`` and ``function.arguments``
    whether or not the provider sent them, so no consumer has to re-derive a
    missing field.

    The substitute id is formed HERE -- before the assistant message is built --
    and is the same value the executor loop derives for the same call
    (``tc_{turn}_{call_offset+index}``). That ordering is the point: previously
    the id was invented *after* the assistant message had already been appended,
    so an id-less provider tool call left an assistant message with no id while
    the tool message answering it referenced a key that appeared nowhere else in
    the conversation. Both messages now carry the same key by construction.

    ``index`` is used only to number substitute ids. It never pairs a call with
    a result: the caller iterates these dicts and reads ``id`` off each one.
    """
    normalised: list[dict[str, Any]] = []
    for index, tc in enumerate(tool_calls):
        fn = tc.get("function") or {}
        normalised.append({
            # `or` not `get(default)`: a provider that sends an explicit null id
            # must also get a substitute, otherwise "always carries id" is false.
            "id": tc.get("id") or f"tc_{turn}_{call_offset + index}",
            # Constant, not passed through: every entry here is a function call
            # by construction, and the request-side contract is ours to state.
            #
            # This is a PROVIDER-CONTRACT ASSUMPTION, recorded as such. Today
            # every runtime we speak to emits only "function" tool calls, so
            # asserting the constant costs nothing and keeps the history shape
            # single. If a provider ever sends another tool type, this line
            # relabels it silently -- the call would be carried into the history
            # as a function call it is not. That is the failure mode to look for
            # here first; the fix is a guard, not a passthrough, since an
            # unknown type has no defined answer shape.
            "type": "function",
            "function": {
                "name": fn.get("name", "unknown"),
                "arguments": fn.get("arguments", "{}"),
            },
        })
    return normalised


def assistant_history_message(
    content: str,
    tool_calls: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build the assistant message the history array carries.

    Symmetry, not preservation: both append sites admit exactly this field set.
    Provider keys beyond it -- reasoning residue and anything else a runtime
    volunteers -- are deliberately not carried, because nothing validates that
    they are legal on the *request* side, and the history is a request payload.
    They remain observable in the raw-response key inventory at the call site.

    `tool_calls` is omitted entirely when empty rather than sent as [], so a
    turn that produced no calls does not claim an empty list it never made.
    """
    message: dict[str, Any] = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return message


# ============================================================================
# Context Estimation
# ============================================================================


def estimate_tokens(messages: list[dict]) -> int:
    """Rough token estimate: ~4 chars per token (Phase 1 heuristic)."""
    total_chars = sum(len(json.dumps(m, ensure_ascii=False)) for m in messages)
    return total_chars // 4


# Chat-template wrapper per message (role tags, turn delimiters) that
# estimate_tokens structurally cannot see: it counts the JSON we hold, not the
# prompt the server renders from it.
FRAMING_TOKENS_PER_MESSAGE = 4


def predict_input_tokens(
    anchor: int | None,
    delta_tokens: int,
    delta_message_count: int,
    tools_tokens: int,
) -> int:
    """Predict the next call's prompt_tokens, anchored on the server's own count.

    ``anchor`` is ``usage.prompt_tokens`` of the previous response: the server's
    measurement of everything sent then -- messages AND the tools array, rendered
    its way (tool calls as XML, tool_call_id kept, prior reasoning re-tokenised).
    A whole-history local count measures a different payload than that, so only
    what has been appended *since* is estimated here: the estimator error is
    bounded by the delta instead of compounding over the whole array. Tool
    results are the one content type estimate_tokens over-counts, so a delta
    errs high.

    ``anchor is None`` is the first turn -- nothing to anchor to, so the delta is
    the whole array and ``tools_tokens`` must be added separately. That turn's
    residual is the cold-estimate error and is expected to be large.
    """
    framed = delta_tokens + FRAMING_TOKENS_PER_MESSAGE * delta_message_count
    return framed + tools_tokens if anchor is None else anchor + framed


def make_budget_event(
    turn: int,
    anchor: int | None,
    delta_tokens: int,
    predicted_input: int,
    usage: dict[str, Any] | None,
    budget: ContextBudgetParams,
    decision: CallBudgetDecision,
    breach: ContextBudgetBreach | None = None,
) -> dict[str, Any]:
    """One context-budget observation for ``turn``.

    Diagnostic only, and the single record type for this data -- the AP-4b
    guard decision extends this entry rather than opening a competing one.
    ``budget`` and ``decision`` are passed as objects, not unpacked scalars, so
    a caller cannot hand in a ceiling that disagrees with the decision made
    against it. Instance identity stays out: the record describes a budget, not
    a machine.

    ``actual_input``, ``residual`` and ``completion_tokens`` are None when no
    usage was returned -- either because the response carried none, or because
    the INFEASIBLE branch made no call at all. The caller then holds the anchor
    at its last *measured* value rather than advancing it on a guess.

    A breach turn is the exception: the refusal states the true input count, so
    ``actual_input`` and ``residual`` are populated from ``breach.reported_input``
    (AP-4c D). It is the same quantity ``usage.prompt_tokens`` supplies, measured
    by the same runtime, and a turn the calibration series cannot afford to lose
    -- it is precisely a turn where the prediction may have been wrong.
    ``completion_tokens`` stays None: nothing was generated.
    """
    usage = usage if isinstance(usage, dict) else {}
    actual = usage.get("prompt_tokens")
    completion = usage.get("completion_tokens")
    actual = actual if isinstance(actual, int) else None
    completion = completion if isinstance(completion, int) else None
    if actual is None and breach is not None:
        actual = breach.reported_input
    return {
        "turn": turn,
        "anchor": anchor,
        "delta_tokens": delta_tokens,
        "predicted_input": predicted_input,
        "actual_input": actual,
        "residual": None if actual is None else actual - predicted_input,
        "completion_tokens": completion,
        "ceiling": budget.ceiling,
        "ceiling_provenance": budget.ceiling_provenance,
        # --- AP-4b guard decision ---
        "branch": decision.branch,
        "margin": decision.margin,
        "available": decision.available,
        # Both figures, never just the survivor: on the REDUCED branch the
        # effective value alone cannot say how much output budget was taken
        # away, and the size of the cut is the whole point of recording it.
        "requested_max_tokens": decision.requested_max_tokens,
        "effective_max_tokens": decision.effective_max_tokens,
        # --- AP-4c attribution --- None on every turn that was not refused.
        # Nested rather than flattened: the reported numbers only exist
        # together, and four permanently-null columns on every ordinary turn
        # would bury the series this record exists to carry.
        "breach": breach.as_record() if breach is not None else None,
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

    # --- Context budget resolution (BL-077 AP-4a) ---
    # Resolved once, here, and consumed as a value object. Nothing in this AP
    # branches on it: the guard that does is AP-4b.
    profile = bundle.profile
    try:
        budget = resolve_context_budget(
            profile.context_limit, profile.runtime_context_ceiling
        )
    except ContextBudgetError as e:
        # D3 trust-only: an unusable budget is refused, never defaulted. This
        # cannot fire on a bundle that passed AP-3's Pydantic boundary with a
        # positive context_limit -- which is every bundle today.
        logger.error("Context budget unusable: %s", e)
        return make_worker_result(
            request=request, task_id=task_id,
            termination=Termination.CONTEXT_BUDGET_MISMATCH,
            total_turns=0, total_tool_calls=0, start_time=start_time,
            messages_tokens=0, tool_call_log=[],
            error=f"context budget unusable: {e}",
        )

    if budget.clamped:
        # Mandatory alarm, named distinctly so it is not read as ordinary
        # telemetry: the governed budget was cut down to the runtime's ceiling.
        # Both values are named, so the disagreement is legible without a second
        # lookup. Capacity is costed; the request still runs.
        logger.warning(
            "CONTEXT_CEILING_CLAMP: governed context_limit=%d exceeds "
            "runtime_context_ceiling=%d (profile=%s) — resolved ceiling=%d",
            budget.clamped_from, budget.ceiling,
            profile.runtime_profile_id, budget.ceiling,
        )

    if profile.runtime_running is not True:
        # Does not change resolution (see the AP-4a report): a recorded ceiling
        # stays recorded whether or not the row is up, and provenance derives
        # from field presence alone. It is worth saying out loud once, because
        # the numbers may describe a configuration that is not serving.
        logger.warning(
            "Context budget resolved from a row that is not running "
            "(profile=%s, runtime_running=%s) — ceiling=%d may describe a "
            "configuration that is not up",
            profile.runtime_profile_id, profile.runtime_running, budget.ceiling,
        )

    logger.info(
        "Context budget: ceiling=%d provenance=%s rung=%d "
        "(min_output=%d margin=%d/%d)",
        budget.ceiling, budget.ceiling_provenance, budget.corridor_rung,
        budget.min_output, budget.margin_anchored, budget.margin_anchorless,
    )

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

    # --- Context-budget anchoring (BL-077 AP-1) ---
    # anchor = usage.prompt_tokens of the last response we could measure;
    # anchor_index = len(messages) as sent on that call, so messages[anchor_index:]
    # is exactly what has been appended since. A response without usage leaves
    # both untouched: the chain then spans two calls, which is still correct
    # arithmetic (anchor + everything appended since the anchored call).
    tools_tokens = estimate_tokens(tools)
    context_budget_events: list[dict[str, Any]] = []
    anchor: int | None = None
    anchor_index = 0

    def published_input_tokens() -> int:
        """The single published input-token quantity: the anchored prediction of
        what the next call would cost. Same arithmetic as the event series, so no
        consumer can be handed two contradictory input counts."""
        delta = messages[anchor_index:]
        return predict_input_tokens(
            anchor, estimate_tokens(delta), len(delta), tools_tokens,
        )

    for turn in range(1, max_turns + 1):
        delta_messages = messages[anchor_index:]
        delta_tokens = estimate_tokens(delta_messages)
        predicted_input = predict_input_tokens(
            anchor, delta_tokens, len(delta_messages), tools_tokens,
        )
        sent_message_count = len(messages)

        # --- Pre-call context budget cascade (BL-077 AP-4b) ---
        # The one feasibility test in this loop. The runtime binds input and
        # output together (input + max_tokens <= context_length), so output is
        # the free variable: it is spent down before the call is refused.
        # Anchor-less applies to a turn with no anchor at all -- normally only
        # the first. A response without usage does not void an anchor already
        # held; the delta window merely grows.
        decision = decide_call_budget(
            budget,
            predicted_input,
            bundle.profile.max_tokens,
            anchored=anchor is not None,
        )

        if not decision.feasible:
            # Fail-closed within MARGIN of the ceiling. No recovery arm and no
            # retry: the message array only grows, so a turn that does not fit
            # cannot be made to fit by trying again.
            logger.warning(
                "CONTEXT_LIMIT: turn %d cannot be served — ceiling=%d "
                "predicted_input=%d margin=%d leaves %d, below min_output=%d",
                turn, budget.ceiling, predicted_input, decision.margin,
                decision.available, budget.min_output,
            )
            context_budget_events.append(make_budget_event(
                turn=turn, anchor=anchor, delta_tokens=delta_tokens,
                predicted_input=predicted_input, usage=None,
                budget=budget, decision=decision,
            ))
            return make_worker_result(
                request=request, task_id=task_id,
                termination=Termination.CONTEXT_LIMIT,
                total_turns=turn, total_tool_calls=total_tool_calls,
                start_time=start_time, messages_tokens=predicted_input,
                tool_call_log=tool_call_log,
                think_block_count=think_block_count,
                think_block_chars_total=think_block_chars_total,
                error=(
                    f"{WorkerErrorType.CONTEXT_LIMIT.value}: "
                    f"predicted input {predicted_input} + margin "
                    f"{decision.margin} leaves {decision.available} of ceiling "
                    f"{budget.ceiling}, below the {budget.min_output}-token "
                    f"output floor"
                ),
                think_blocks=think_blocks_debug if debug_think_blocks else None,
                context_budget_events=context_budget_events,
            )

        if decision.branch == BudgetBranch.REDUCED.value:
            logger.warning(
                "CONTEXT_BUDGET_REDUCED: turn %d output budget cut %d -> %d "
                "(ceiling=%d predicted_input=%d margin=%d)",
                turn, decision.requested_max_tokens,
                decision.effective_max_tokens, budget.ceiling,
                predicted_input, decision.margin,
            )

        logger.info(
            "Turn %d (anchor=%s + %d new msgs = ≈%d input tokens, "
            "budget=%s max_tokens=%d) — calling LLM",
            turn, anchor, len(delta_messages), predicted_input,
            decision.branch, decision.effective_max_tokens,
        )

        llm_response = call_llm(
            messages=messages,
            tools=tools,
            vllm_base_url=vllm_base_url,
            model_id=bundle.profile.model_id,
            temperature=bundle.profile.temperature,
            # The cascade's value, never bundle.profile.max_tokens: on the
            # REDUCED branch the unreduced figure is exactly what would overrun
            # the runtime's combined input+output limit.
            max_tokens=decision.effective_max_tokens,
        )

        if llm_response.get("error"):
            overflow = llm_response.get("context_overflow")
            if overflow is not None:
                # --- Context-budget breach (BL-077 AP-4c) ---
                # The guard authorised this call and the runtime refused it, so
                # at least one of the three things the guard asserted was wrong.
                # Classify against all three: blaming the ceiling by default
                # would send BL-052 after a configuration defect when the margin
                # may simply be too small.
                #
                # WHY NO RETRY HERE, AND ESPECIALLY NOT WITH THE EXTRACTED
                # LIMIT: the request does not fit, and nothing between the two
                # attempts would change that -- the message array only grows.
                # Re-issuing against `reported_context_length` would be worse
                # than useless: it would silently reconcile our budget against a
                # number the runtime volunteered mid-failure, which is exactly
                # the compensation layer this BL exists to remove. A breach must
                # cost a visible termination and reach its owner, not be papered
                # over by a second call that happens to succeed. The generic
                # transport retry below is deliberately not reached.
                #
                # D13. The absence of retry machinery here is a DECISION, and it
                # is enforced structurally so it cannot be softened by accident:
                # test_bl077_ap4c_breach.py::TestNoRetryStructural::
                # test_the_breach_branch_contains_no_retry_machinery walks this
                # branch's AST and fails on a continue, a loop, or a second
                # call_llm. Read the emptiness as intent, not as an unfinished
                # error path.
                breach = classify_context_breach(overflow, decision)
                logger.error(
                    "CONTEXT_BUDGET_BREACH %s: runtime reported input=%s "
                    "output=%s context_length=%s against asserted ceiling=%d "
                    "predicted_input=%d margin=%d effective_max_tokens=%s",
                    "+".join(breach.classification),
                    breach.reported_input, breach.reported_output,
                    breach.reported_context_length, decision.ceiling,
                    predicted_input, decision.margin,
                    decision.effective_max_tokens,
                )
                context_budget_events.append(make_budget_event(
                    turn=turn, anchor=anchor, delta_tokens=delta_tokens,
                    predicted_input=predicted_input, usage=None,
                    budget=budget, decision=decision, breach=breach,
                ))
                return make_worker_result(
                    request=request, task_id=task_id,
                    termination=Termination.CONTEXT_LIMIT,
                    total_turns=turn, total_tool_calls=total_tool_calls,
                    start_time=start_time, messages_tokens=predicted_input,
                    tool_call_log=tool_call_log,
                    think_block_count=think_block_count,
                    think_block_chars_total=think_block_chars_total,
                    error=(
                        f"context_budget_breach "
                        f"({'+'.join(breach.classification)}): "
                        f"{llm_response.get('message', 'context overflow')}"
                    ),
                    think_blocks=think_blocks_debug if debug_think_blocks else None,
                    context_budget_events=context_budget_events,
                )

            # Genuine transport faults and non-budget 400s keep the single
            # retry: those can succeed on a second attempt, a breach cannot.
            if llm_retry_count < 1:
                llm_retry_count += 1
                logger.warning("LLM error (retry %d): %s", llm_retry_count, llm_response.get("message"))
                continue
            return make_worker_result(
                request=request, task_id=task_id, termination=Termination.LLM_ERROR,
                total_turns=turn, total_tool_calls=total_tool_calls,
                start_time=start_time, messages_tokens=predicted_input,
                tool_call_log=tool_call_log,
                think_block_count=think_block_count,
                think_block_chars_total=think_block_chars_total,
                error=llm_response.get("message", "unknown LLM error"),
                think_blocks=think_blocks_debug if debug_think_blocks else None,
                context_budget_events=context_budget_events,
            )

        # --- Context-budget event (B) ---
        # Recorded only for calls that actually returned: a transport error
        # carries no usage, so an all-null entry would pad the residual series
        # with nothing measurable. A gap in `turn` numbering is the honest
        # record of an errored call.
        budget_event = make_budget_event(
            turn=turn,
            anchor=anchor,
            delta_tokens=delta_tokens,
            predicted_input=predicted_input,
            usage=llm_response.get("usage"),
            budget=budget,
            decision=decision,
        )
        context_budget_events.append(budget_event)
        logger.info("Context budget: %s", budget_event)
        if budget_event["actual_input"] is not None:
            anchor = budget_event["actual_input"]
            anchor_index = sent_message_count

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
            # (AP-1 E) Key inventory — observation of the RAW provider dict,
            # with per-key JSON-serialised char length, to locate the residue
            # that sits beyond `content`. Nothing is dropped or kept on the
            # strength of what this finds; it is the record of what arrived,
            # which is now distinct from what is appended (see AP-5 below).
            logger.info(
                "Turn %d assistant-message keys: %s",
                turn,
                {
                    k: len(json.dumps(v, ensure_ascii=False, default=str))
                    for k, v in message.items()
                },
            )

            # Ids are formed BEFORE the assistant message is built, and the
            # executor iterates the normalised list, so the assistant message
            # and every tool message answering it carry the same keys by
            # construction rather than by two sites agreeing to guess alike.
            normalised_calls = normalise_tool_calls(
                tool_calls, turn=turn, call_offset=total_tool_calls,
            )
            messages.append(assistant_history_message(content, normalised_calls))

            for tc in normalised_calls:
                fn = tc["function"]
                tc_id = tc["id"]
                tool_name = fn["name"]
                args_raw = fn["arguments"]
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
                        messages_tokens=published_input_tokens(),
                        tool_call_log=tool_call_log,
                        think_block_count=think_block_count,
                        think_block_chars_total=think_block_chars_total,
                        error=abort_error,
                        think_blocks=think_blocks_debug if debug_think_blocks else None,
                        context_budget_events=context_budget_events,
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
                            messages_tokens=published_input_tokens(),
                            tool_call_log=tool_call_log,
                            think_block_count=think_block_count,
                            think_block_chars_total=think_block_chars_total,
                            error=f"Write limit exceeded: {write_ops_count}/{max_write_ops} (last: {tool_name})",
                            think_blocks=think_blocks_debug if debug_think_blocks else None,
                            context_budget_events=context_budget_events,
                        )

            stag = degeneration.check()
            if stag is not None:
                logger.warning("Turn degeneration: %s", stag.detail)
                return make_worker_result(
                    request=request, task_id=task_id,
                    termination=Termination.STAGNATION,
                    total_turns=turn, total_tool_calls=total_tool_calls,
                    start_time=start_time,
                    messages_tokens=published_input_tokens(),
                    tool_call_log=tool_call_log,
                    think_block_count=think_block_count,
                    think_block_chars_total=think_block_chars_total,
                    error=stag.detail,
                    think_blocks=think_blocks_debug if debug_think_blocks else None,
                    context_budget_events=context_budget_events,
                )

        # --- Case 2: Final answer (stop) ---
        # `not tool_calls` is load-bearing: a "stop" carrying undispatched calls
        # is not a final answer. Reporting FINAL_ANSWER there would announce a
        # completed task while silently discarding the work the model asked for.
        # The contradictory shape falls through to Case 4, which already refuses
        # to append undispatched calls and says so out loud.
        elif finish_reason == "stop" and not tool_calls:
            final_answer = remaining_content or content
            return make_worker_result(
                request=request, task_id=task_id,
                termination=Termination.FINAL_ANSWER,
                total_turns=turn, total_tool_calls=total_tool_calls,
                start_time=start_time,
                messages_tokens=published_input_tokens(),
                tool_call_log=tool_call_log,
                think_block_count=think_block_count,
                think_block_chars_total=think_block_chars_total,
                final_answer=final_answer,
                think_blocks=think_blocks_debug if debug_think_blocks else None,
                context_budget_events=context_budget_events,
            )

        # --- Case 3: Length (max_tokens exhausted) ---
        elif finish_reason == "length":
            # Report the fragment, do not promote it. `content` is the RAW turn
            # text, not remaining_content: the classifier needs the markup to
            # tell an unterminated reasoning block from prose, and the model
            # never said it was done, so final_answer stays None either way.
            partial_content, partial_tail_kind = classify_partial_tail(content)
            return make_worker_result(
                request=request, task_id=task_id,
                termination=Termination.FINISH_LENGTH,
                total_turns=turn, total_tool_calls=total_tool_calls,
                start_time=start_time,
                messages_tokens=published_input_tokens(),
                tool_call_log=tool_call_log,
                think_block_count=think_block_count,
                think_block_chars_total=think_block_chars_total,
                error="finish_reason=length (max_tokens exhausted or think-block overflow)",
                think_blocks=think_blocks_debug if debug_think_blocks else None,
                context_budget_events=context_budget_events,
                partial_content=partial_content,
                partial_tail_kind=partial_tail_kind,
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
                    messages_tokens=published_input_tokens(),
                    tool_call_log=tool_call_log,
                    think_block_count=think_block_count,
                    think_block_chars_total=think_block_chars_total,
                    error=stag.detail,
                    think_blocks=think_blocks_debug if debug_think_blocks else None,
                    context_budget_events=context_budget_events,
                )
            # Tool calls can reach Case 4 when finish_reason is outside the
            # three handled values. Nothing dispatched them, so they are not
            # appended: an unanswered call in the history would tell the next
            # turn that work was started and abandoned, and would leave a
            # tool_call_id no tool message will ever reference. Their arrival is
            # still worth knowing about, so it is said out loud.
            if tool_calls:
                logger.warning(
                    "Turn %d: %d unexecuted tool call(s) not appended to history "
                    "(finish_reason=%r) — Case 4 does not dispatch",
                    turn, len(tool_calls), finish_reason,
                )
            # Append whatever the LLM said and continue
            if has_substance(content):
                messages.append(assistant_history_message(content))

    # --- Max turns exhausted ---
    return make_worker_result(
        request=request, task_id=task_id, termination=Termination.MAX_TURNS,
        total_turns=max_turns, total_tool_calls=total_tool_calls,
        start_time=start_time, messages_tokens=published_input_tokens(),
        tool_call_log=tool_call_log,
        think_block_count=think_block_count,
        think_block_chars_total=think_block_chars_total,
        error=f"{max_turns}/{max_turns} turns exhausted",
        think_blocks=think_blocks_debug if debug_think_blocks else None,
        context_budget_events=context_budget_events,
    )
