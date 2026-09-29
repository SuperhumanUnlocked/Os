# ---
# Header_Standard: "V1.4"
# Title: "S5 Tool Executor"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.ToolExecutor"
# FilePath: "Gepetto/EC/workerbee/tool_executor.py"
# Layer: "Execution"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Beta"
# Status: "Active"
# Summary: >
#   Executes one tool call against the S1 Access Service over HTTP and projects
#   the response into a worker result dict. Injects the governance client_id,
#   discriminates the two HTTP 202 governance waits (read-session vs pending
#   write) to the approval pollers, and owns the single bounded re-issue after an
#   approved read session (allow_session_poll=False on the repeat). Non-2xx and
#   local faults are typed through the decode + projection layers. Pure of the
#   loop: does not import the worker-loop module.
# DocID: "wb-toolexecutor-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.ApprovalPolling"
#   - "Gepetto.EC.WorkerBee.ToolResult"
#   - "Gepetto.EC.WorkerBee.ToolDecode"
#   - "Gepetto.EC.WorkerBee.ResultEnvelope"
#   - "Gepetto.EC.WorkerBee.ToolSchema"
#   - "Gepetto.EC.Contracts.ToolFailureContract"
#   - "Gepetto.EC.FileService.HttpAdapter"
# DependsOn:
#   - "pip:httpx2"
# ---

"""
Tool Executor

A single tool call against S1: resolve the endpoint from the catalog, inject the
governance client_id, POST, and project the response.

  - 200            -> success envelope (single-file read affordance applied)
  - 202            -> a governance wait, discriminated on the body status:
                        session_required     -> read-session poll; on an approved
                                                session the executor re-issues the
                                                ORIGINAL call exactly once, bounded
                                                (allow_session_poll=False), so a
                                                second session_required cannot
                                                re-enter a poll window
                        pending_confirmation -> write-approval poll
  - other status   -> decoded + typed error envelope (one pre-Epoptis audit)
  - local fault    -> typed timeout / s1_unavailable

The post_fn/get_fn/sleep_fn seams let tests inject fakes instead of patching
module globals. This module imports the pollers and projection helpers but never
the worker loop, so it cannot re-acquire a cycle with the loop that calls it.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any, Callable

import httpx2

from Gepetto.EC.contracts.tool_failure_contract import FailureClass

from .approval_polling import (
    ACCESS_CLIENT_ID,
    TOOL_REQUEST_TIMEOUT,
    ApprovalAction,
    GetFn,
    SleepFn,
    poll_read_session,
    poll_write_approval,
)
from .result_envelope import ToolErrorType, make_error_envelope
from .tool_decode import decode_tool_failure, maybe_emit_pre_epoptis_audit
from .tool_result_projection import (
    envelope_to_result,
    success_envelope_from_200,
    typed_error_result,
)
from .tool_schema import ALL_TOOL_NAMES, get_http_endpoint

logger = logging.getLogger(__name__)

# GetFn/SleepFn are public in approval_polling and imported above; PostFn is
# local to the executor (the pollers take no post_fn).
PostFn = Callable[..., httpx2.Response]


def execute_tool_call(
    tool_name: str,
    arguments: dict,
    s1_base_url: str,
    trace_ref: str,
    max_result_chars: int,
    reason_map_override: dict[str, str] | None = None,
    allow_session_poll: bool = True,
    *,
    post_fn: PostFn = httpx2.post,
    get_fn: GetFn = httpx2.get,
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
                    tool_name, arguments, s1_base_url, trace_ref,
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
                # RETURN_RESULT always carries one (ApprovalDecision.__post_init__).
                assert decision.result is not None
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
            write_decision = poll_write_approval(
                request_id, s1_base_url, trace_ref,
                reason_map_override,
                tool_name=tool_name,
                get_fn=get_fn, sleep_fn=sleep_fn,
            )
            # The write poll never re-issues, so its decision is RETURN_RESULT.
            assert write_decision.result is not None
            return write_decision.result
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
    except httpx2.TimeoutException:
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
