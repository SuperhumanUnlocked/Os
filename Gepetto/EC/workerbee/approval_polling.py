# ---
# Header_Standard: "V1.4"
# Title: "S5 Approval Polling"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.ApprovalPolling"
# FilePath: "Gepetto/EC/workerbee/approval_polling.py"
# Layer: "Execution"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Beta"
# Status: "Active"
# Summary: >
#   Blocking approval pollers for the two S1 governance waits behind an HTTP
#   202: write approval (GET /ops/pending/{id}) and read-session approval
#   (GET /ops/sessions/self/poll). Each returns an ApprovalDecision -- either a
#   ready result dict, or REISSUE_ORIGINAL_CALL telling the caller to repeat the
#   original tool call once (an approved read session is an entitlement token,
#   not a cached operation). The poller never re-issues itself: no call back
#   into the tool executor, so no cross-module recursion.
# DocID: "wb-approvalpolling-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.ResultEnvelope"
#   - "Gepetto.EC.WorkerBee.ToolDecode"
#   - "Gepetto.EC.WorkerBee.ToolResult"
#   - "Gepetto.EC.Contracts.ToolFailureContract"
#   - "Gepetto.EC.FileService.HttpAdapter"
# DependsOn:
#   - "pip:httpx@0.27.0"
# ---

"""
Approval Polling

Two blocking pollers for the governance waits an S1 202 can carry:

  - poll_write_approval: GET /ops/pending/{id} until the pending write reaches a
    terminal outcome (executed/rejected/failed/expired) or the poll window
    exhausts. Always returns ApprovalDecision.return_result(...).
  - poll_read_session: GET /ops/sessions/self/poll until the session is
    approved/denied/expired. On approved it returns
    ApprovalDecision.reissue_original_call() -- it does NOT re-issue the tool
    call itself; the executor owns the single bounded re-issue. Every other
    terminal returns ApprovalDecision.return_result(...).

Moving the re-issue out of the poller removes the poller->executor->poller
recursion: this module imports the executor's helpers (envelope projection,
decode) but never the executor/loop itself, so it cannot form a cycle.

The get_fn/sleep_fn seams let tests inject fakes instead of patching module
globals. The 5xx consecutive-error freeze, sleep cadence, pending/continue,
and executed/rejected/delete-404 semantics are unchanged.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable

import httpx

from Gepetto.EC.contracts.tool_failure_contract import FailureClass
from .result_envelope import (
    ToolErrorType,
    make_error_envelope,
    make_rejected_envelope,
    make_success_envelope,
)
from .tool_decode import (
    decode_poll_failure,
    decode_tool_failure,
    maybe_emit_pre_epoptis_audit,
)
from .tool_result_projection import envelope_to_result, typed_error_result

logger = logging.getLogger(__name__)

# Transport seams (mirror the executor's aliases; this module must not import
# the loop module, so the type aliases are declared locally).
GetFn = Callable[..., httpx.Response]
SleepFn = Callable[[float], None]

# Transport constants owned here (single source): the tool executor imports both
# from this module. ACCESS_CLIENT_ID is known governance-identity debt tracked in
# the backlog -- do not change its value or usage.
ACCESS_CLIENT_ID = "internal_2"
TOOL_REQUEST_TIMEOUT = 15  # seconds — S1 calls are fast

# Write approval polling (AD-3.17)
WRITE_POLL_INTERVAL = 5   # seconds between polls
WRITE_POLL_MAX = 45        # max wait time
WRITE_POLL_MAX_SERVER_ERRORS = 3  # consecutive poll 5xx before failing fast (vs. masking as timeout)

# Read-session approval polling. A read that triggers a session
# approval gets a longer human window than a write: the operator must notice
# the request, open the UI, grasp context, and approve. 180s is generous vs.
# the 45s write window while still bounding the synchronous worker-thread block.
READ_SESSION_POLL_INTERVAL = 5          # seconds between polls
READ_SESSION_POLL_MAX = 180             # max wait (3-min human window)
READ_SESSION_POLL_MAX_SERVER_ERRORS = 3  # consecutive poll 5xx before failing fast


# ============================================================================
# Approval Decision
# ============================================================================


class ApprovalAction(str, Enum):
    """What the executor must do with a poll outcome. RETURN_RESULT: the poll
    produced a ready result dict. REISSUE_ORIGINAL_CALL: an approved read
    session -- repeat the original tool call exactly once (the session is an
    entitlement token, not a cached operation)."""
    RETURN_RESULT = "return_result"
    REISSUE_ORIGINAL_CALL = "reissue_original_call"


@dataclass(frozen=True)
class ApprovalDecision:
    """A poll outcome the executor acts on. Exactly one shape is valid per
    action, enforced in __post_init__ so an inconsistent decision cannot be
    constructed: RETURN_RESULT carries the result dict; REISSUE_ORIGINAL_CALL
    carries none."""
    action: ApprovalAction
    result: dict | None

    def __post_init__(self) -> None:
        if self.action == ApprovalAction.RETURN_RESULT and self.result is None:
            raise ValueError("RETURN_RESULT requires a non-None result")
        if self.action == ApprovalAction.REISSUE_ORIGINAL_CALL and self.result is not None:
            raise ValueError("REISSUE_ORIGINAL_CALL must not carry a result")

    @classmethod
    def return_result(cls, result: dict) -> "ApprovalDecision":
        return cls(action=ApprovalAction.RETURN_RESULT, result=result)

    @classmethod
    def reissue_original_call(cls) -> "ApprovalDecision":
        return cls(action=ApprovalAction.REISSUE_ORIGINAL_CALL, result=None)


# ============================================================================
# Write Approval Polling (AD-3.17)
# ============================================================================


def poll_write_approval(
    request_id: str,
    s1_base_url: str,
    trace_ref: str,
    max_result_chars: int,
    reason_map_override: dict[str, str] | None = None,
    *,
    tool_name: str | None = None,
    get_fn: GetFn = httpx.get,
    sleep_fn: SleepFn = time.sleep,
) -> ApprovalDecision:
    """
    Poll S1 for write approval after HTTP 202.

    Polls GET /ops/pending/{request_id} every WRITE_POLL_INTERVAL seconds.

    Wire contract: ``PendingRequestDetailDTO`` carries
    ``current_status`` (DB row state, always populated) and ``outcome``
    (terminal-only domain outcome: None for pending/approved, populated for
    executed/rejected/expired/failed). Terminal records additionally carry
    ``failure_class``, ``reason``, ``resolved_by`` and ``resolved_at`` — the
    Hub has already reconstructed these via ``_record_terminal_fields``; the
    Worker only reads what the Hub already classified.

    Always returns ApprovalDecision.return_result(...); a write approval never
    re-issues the original call.

    Polling outcomes:
      - ``current_status`` in {pending, approved} → continue polling
      - ``outcome == "executed"``                 → success envelope
      - ``outcome == "rejected"``                 → rejected envelope (not an error)
      - ``outcome == "failed"``                   → error envelope with
                                                    failure_class + reason
      - ``outcome == "expired"``                  → error envelope
      - HTTP 404 (op-dependent)                   → access_delete: success
                                                    (target absent = goal
                                                    reached, incl. retry /
                                                    race-loser); other write
                                                    ops: error envelope
                                                    (request genuinely absent;
                                                    the
                                                    "404 = executed" inference
                                                    stays removed for non-delete)
      - HTTP 403                                  → terminal governance failure
                                                    (ownership_violation), one
                                                    structured audit line; NOT
                                                    a server error, does not
                                                    feed the freeze counter
      - HTTP 409                                  → terminal race-lost
                                                    (body failure_class if
                                                    present, else fail-closed);
                                                    not counted
      - HTTP 422                                  → terminal validation failure
                                                    (invalid_tool_args); not
                                                    counted
      - HTTP 5xx                                   → the ONLY status that feeds
                                                    the consecutive-error
                                                    counter → S1_UNAVAILABLE
                                                    freeze after 3
      - any other unexpected status               → terminal error, not the
                                                    freeze
      - poll loop exhausted                       → WRITE_APPROVAL_TIMEOUT
    """
    elapsed = 0
    server_errors = 0
    while elapsed < WRITE_POLL_MAX:
        sleep_fn(WRITE_POLL_INTERVAL)
        elapsed += WRITE_POLL_INTERVAL

        try:
            resp = get_fn(
                f"{s1_base_url}/ops/pending/{request_id}",
                headers={"X-Access-Client-Id": ACCESS_CLIENT_ID},
                timeout=TOOL_REQUEST_TIMEOUT,
            )

            if resp.status_code == 404:
                # delete-404 = target-absent = goal reached (idempotent);
                # non-delete 404 stays error. Terminal either way, uncounted.
                if tool_name == "access_delete":
                    logger.info(
                        "Write poll: delete request %s absent (404) after %ds "
                        "— target-absent = goal reached",
                        request_id, elapsed,
                    )
                    data = "Delete target already absent (goal reached)."
                    envelope = make_success_envelope(
                        trace_ref=trace_ref,
                        data=data,
                        original_chars=len(data),
                        truncated=False,
                        max_chars=max_result_chars,
                    )
                    return ApprovalDecision.return_result(envelope_to_result(envelope))
                logger.warning("Write poll: request not found (404) after %ds", elapsed)
                return ApprovalDecision.return_result(typed_error_result(
                    trace_ref=trace_ref,
                    error_type=ToolErrorType.TOOL_HTTP_ERROR.value,
                    message=f"Write request {request_id} not found during poll",
                    failure_class=FailureClass.UNKNOWN.value,
                ))

            if resp.status_code == 200:
                body = resp.json()
                request_data = body.get("request", {})
                current_status = request_data.get("current_status", "")
                outcome = request_data.get("outcome")

                # Non-terminal states — keep polling. A healthy 200 response
                # clears the consecutive server-error counter.
                server_errors = 0
                if current_status in ("pending", "approved"):
                    continue

                # Terminal states — read Hub-reconstructed fields.
                reason = request_data.get("reason")
                failure_class = request_data.get("failure_class")

                if outcome == "executed":
                    logger.info("Write poll: executed after %ds", elapsed)
                    data = "Write operation approved and executed."
                    envelope = make_success_envelope(
                        trace_ref=trace_ref,
                        data=data,
                        original_chars=len(data),
                        truncated=False,
                        max_chars=max_result_chars,
                    )
                    return ApprovalDecision.return_result(envelope_to_result(envelope))

                if outcome == "rejected":
                    logger.info("Write poll: rejected after %ds: %s", elapsed, reason or "no reason")
                    envelope = make_rejected_envelope(
                        trace_ref=trace_ref,
                        message=f"Write rejected: {reason or 'governance refusal'}",
                        reason_token=reason,
                    )
                    return ApprovalDecision.return_result(envelope_to_result(envelope))

                if outcome == "failed":
                    detail = reason or "unknown failure"
                    class_clause = f" ({failure_class})" if failure_class else ""
                    logger.info("Write poll: failed%s after %ds: %s", class_clause, elapsed, detail)
                    # The Hub reconstructs a coarse failure_class on the pending
                    # record (domain/integrity/ownership_violation/s1_unavailable);
                    # the one decode funnel types it (domain + operation_failed ->
                    # write_failed, integrity -> write_integrity_error, the rest
                    # verbatim). reason_code is router-only and gone by here.
                    decoded = decode_tool_failure(
                        resp.status_code,
                        {"failure_class": failure_class, "reason": reason},
                        reason_map_override,
                    )
                    maybe_emit_pre_epoptis_audit(
                        decoded, trace_ref=trace_ref, tool_name="write", reason=reason,
                    )
                    envelope = make_error_envelope(
                        trace_ref=trace_ref,
                        error_type=ToolErrorType.TOOL_HTTP_ERROR.value,
                        message=f"Write failed{class_clause}: {detail}",
                        failure_class=decoded.failure_class,
                        outcome=decoded.outcome,
                        terminal_scope=decoded.terminal_scope,
                        remediation=decoded.remediation,
                    )
                    return ApprovalDecision.return_result(envelope_to_result(envelope))

                if outcome == "expired":
                    logger.info("Write poll: expired after %ds", elapsed)
                    decoded = decode_poll_failure(
                        status_code=resp.status_code,
                        body=None,
                        poll_outcome="expired",
                        reason_map_override=reason_map_override,
                    )
                    return ApprovalDecision.return_result(typed_error_result(
                        trace_ref=trace_ref,
                        error_type=ToolErrorType.TOOL_HTTP_ERROR.value,
                        message="Write request expired before approval",
                        failure_class=decoded.failure_class,
                    ))

                # Unknown terminal outcome — record current_status fallback.
                logger.warning(
                    "Write poll: unexpected terminal current_status=%s outcome=%s after %ds",
                    current_status, outcome, elapsed,
                )
                return ApprovalDecision.return_result(typed_error_result(
                    trace_ref=trace_ref,
                    error_type=ToolErrorType.TOOL_HTTP_ERROR.value,
                    message=f"Write request terminal status: {current_status}",
                    failure_class=FailureClass.UNKNOWN.value,
                ))

            elif resp.status_code == 403:
                # Anti-IDOR / ownership governance refusal on the poll GET.
                # Terminal governance failure -- NOT a server error, must not
                # feed the freeze counter. Force
                # ownership_violation (no foreign body details are read/leaked);
                # one structured audit line via the existing pre-Epoptis funnel
                # (ownership_violation is task-terminal → it emits exactly once).
                decoded = decode_poll_failure(
                    status_code=resp.status_code,
                    body=None,
                    poll_outcome=None,
                    reason_map_override=reason_map_override,
                )
                maybe_emit_pre_epoptis_audit(
                    decoded,
                    trace_ref=trace_ref,
                    tool_name=tool_name or "write",
                )
                logger.warning(
                    "Write poll: ownership violation (403) after %ds for request %s",
                    elapsed, request_id,
                )
                return ApprovalDecision.return_result(typed_error_result(
                    trace_ref=trace_ref,
                    error_type=ToolErrorType.TOOL_HTTP_ERROR.value,
                    message="Write poll denied: ownership violation (403)",
                    failure_class=decoded.failure_class,
                ))

            elif resp.status_code == 422:
                # Request-model validation failure. Terminal,
                # correctable by fixing args; not a server error. The decode
                # funnel maps a bare 422 → invalid_tool_args (an explicit body
                # failure_class is honored above status).
                try:
                    body = resp.json()
                except (json.JSONDecodeError, ValueError):
                    body = {}
                decoded = decode_poll_failure(
                    status_code=resp.status_code,
                    body=body,
                    poll_outcome=None,
                    reason_map_override=reason_map_override,
                )
                logger.info(
                    "Write poll: validation failure (422, %s) after %ds",
                    decoded.failure_class, elapsed,
                )
                return ApprovalDecision.return_result(envelope_to_result(make_error_envelope(
                    trace_ref=trace_ref,
                    error_type=ToolErrorType.TOOL_HTTP_ERROR.value,
                    message=decoded.detail or "Write poll: request validation failed (422)",
                    failure_class=decoded.failure_class,
                    outcome=decoded.outcome,
                    terminal_scope=decoded.terminal_scope,
                    remediation=decoded.remediation,
                )))

            elif resp.status_code == 409:
                # Race-lost / superseded. Terminal, not a server
                # error. Prefer a typed body failure_class if S1 supplied one;
                # otherwise fail-closed to UNKNOWN (terminal, uncounted) -- there
                # is no dedicated race-lost FailureClass member.
                try:
                    body = resp.json()
                except (json.JSONDecodeError, ValueError):
                    body = {}
                decoded = decode_poll_failure(
                    status_code=resp.status_code,
                    body=body,
                    poll_outcome=None,
                    reason_map_override=reason_map_override,
                )
                wire_class = body.get("failure_class") if isinstance(body, dict) else None
                if wire_class:
                    logger.info(
                        "Write poll: race-lost (409, body-classed %s) after %ds",
                        decoded.failure_class, elapsed,
                    )
                else:
                    logger.info(
                        "Write poll: race-lost (409, no body class -> fail-closed) "
                        "after %ds", elapsed,
                    )
                return ApprovalDecision.return_result(envelope_to_result(make_error_envelope(
                    trace_ref=trace_ref,
                    error_type=ToolErrorType.TOOL_HTTP_ERROR.value,
                    message="Write poll: request superseded / race lost (409)",
                    failure_class=decoded.failure_class,
                    outcome=decoded.outcome,
                    terminal_scope=decoded.terminal_scope,
                    remediation=decoded.remediation,
                )))

            elif resp.status_code >= 500:
                # Genuine server error. A single 5xx may be a transient blip,
                # but a persistent server error must not be masked as a timeout
                # (it was: a delete detail-GET 500'd every tick → 45s "timeout").
                # This is the ONLY status that feeds the freeze counter.
                # Fail fast after a few consecutive errors with a clear cause.
                server_errors += 1
                logger.warning(
                    "Write poll: server error HTTP %d after %ds (%d consecutive)",
                    resp.status_code, elapsed, server_errors,
                )
                if server_errors >= WRITE_POLL_MAX_SERVER_ERRORS:
                    decoded = decode_poll_failure(
                        status_code=resp.status_code,
                        body=None,
                        poll_outcome=None,
                        reason_map_override=reason_map_override,
                    )
                    return ApprovalDecision.return_result(typed_error_result(
                        trace_ref=trace_ref,
                        error_type=ToolErrorType.TOOL_HTTP_ERROR.value,
                        message=f"Poll endpoint returned HTTP {resp.status_code} repeatedly — server error, not a timeout",
                        failure_class=decoded.failure_class,
                    ))

            else:
                # Any other unexpected status (e.g. a stray 4xx) is TERMINAL,
                # never the freeze -- the S1_UNAVAILABLE escalation is reachable
                # only via 5xx. Not counted.
                logger.warning(
                    "Write poll: unexpected HTTP %d after %ds — terminal (not escalated)",
                    resp.status_code, elapsed,
                )
                decoded = decode_poll_failure(
                    status_code=resp.status_code,
                    body=None,
                    poll_outcome=None,
                    reason_map_override=reason_map_override,
                )
                return ApprovalDecision.return_result(typed_error_result(
                    trace_ref=trace_ref,
                    error_type=ToolErrorType.TOOL_HTTP_ERROR.value,
                    message=f"Write poll: unexpected HTTP {resp.status_code}",
                    failure_class=decoded.failure_class,
                ))

        except httpx.TimeoutException:
            logger.warning("Write poll: poll request timeout after %ds", elapsed)
        except Exception as e:
            logger.warning("Write poll: error after %ds: %s", elapsed, e)

    # Timeout — no approval received
    logger.warning("Write poll: timed out after %ds for request %s", elapsed, request_id)
    return ApprovalDecision.return_result(typed_error_result(
        trace_ref=trace_ref,
        error_type=ToolErrorType.WRITE_APPROVAL_TIMEOUT.value,
        message=f"Write approval timed out after {WRITE_POLL_MAX}s",
        failure_class=FailureClass.APPROVAL_TIMEOUT.value,
    ))


# ============================================================================
# Read-Session Approval Polling
# ============================================================================


def poll_read_session(
    tool_name: str,
    arguments: dict,
    s1_base_url: str,
    trace_ref: str,
    max_result_chars: int,
    reason_map_override: dict[str, str] | None = None,
    *,
    get_fn: GetFn = httpx.get,
    sleep_fn: SleepFn = time.sleep,
) -> ApprovalDecision:
    """
    Poll S1 for a read-session approval after an HTTP 202 `session_required`.

    Targets the worker-self read surface GET /ops/sessions/self/poll. The worker
    sends only its authenticated id header; S1 derives the anchor
    (session:<cid>) server-side (Anti-IDOR by
    construction). The original tool call carries no anchor -- sessions are an
    entitlement token, not a cached operation -- so an approved session is
    consumed by repeating the original call.

    Discriminates on `outcome` in the 200 body:
      - approved         -> ApprovalDecision.reissue_original_call(); the
                            executor repeats the ORIGINAL tool call exactly once,
                            bounded, and this poller never touches the executor
                            (no recursion)
      - session_required -> keep polling until READ_SESSION_POLL_MAX
      - denied / rejected -> operator_rejected (rejected envelope, task-terminal)
      - expired          -> APPROVAL_TIMEOUT (error, task-terminal)

    HTTP error outcomes (non-200, per routed_poll_to_http):
      - 403 (ownership_violation) -> terminal error; must not occur for a
                            server-derived self-anchor
      - 5xx (503 transient / 500 drift) -> tolerate up to
                            READ_SESSION_POLL_MAX_SERVER_ERRORS consecutive,
                            then s1_unavailable (transient)
      - poll window exhausted -> APPROVAL_TIMEOUT (mirrors the write timeout)
    """
    elapsed = 0
    server_errors = 0
    while elapsed < READ_SESSION_POLL_MAX:
        sleep_fn(READ_SESSION_POLL_INTERVAL)
        elapsed += READ_SESSION_POLL_INTERVAL

        try:
            resp = get_fn(
                f"{s1_base_url}/ops/sessions/self/poll",
                headers={"X-Access-Client-Id": ACCESS_CLIENT_ID},
                timeout=TOOL_REQUEST_TIMEOUT,
            )

            if resp.status_code == 200:
                # A healthy poll clears the consecutive server-error counter.
                server_errors = 0
                try:
                    body = resp.json()
                except (json.JSONDecodeError, ValueError):
                    body = {}
                outcome = body.get("outcome") if isinstance(body, dict) else None

                if outcome == "session_required":
                    continue

                if outcome == "approved":
                    logger.info("Read session: approved after %ds, re-issuing %s",
                                elapsed, tool_name)
                    # Approved -> hand the re-issue back to the executor. The
                    # poller does not call the tool executor (no recursion); the
                    # executor repeats the original call exactly once, bounded
                    # (a second session_required cannot re-enter a poll window).
                    return ApprovalDecision.reissue_original_call()

                if outcome in ("denied", "rejected"):
                    logger.info("Read session: %s after %ds", outcome, elapsed)
                    # Governance "no" -- same task-terminal reject envelope as a
                    # write rejection. No separate "denied" reject class exists;
                    # both governance refusals home to operator_rejected.
                    envelope = make_rejected_envelope(
                        trace_ref=trace_ref,
                        message="Read rejected by the operator",
                        reason_token=FailureClass.OPERATOR_REJECTED.value,
                    )
                    return ApprovalDecision.return_result(envelope_to_result(envelope))

                if outcome == "expired":
                    logger.info("Read session: expired after %ds", elapsed)
                    decoded = decode_poll_failure(
                        status_code=resp.status_code,
                        body=None,
                        poll_outcome="expired",
                        reason_map_override=reason_map_override,
                    )
                    return ApprovalDecision.return_result(typed_error_result(
                        trace_ref=trace_ref,
                        error_type=ToolErrorType.READ_SESSION_APPROVAL_TIMEOUT.value,
                        message="Read session expired before approval",
                        failure_class=decoded.failure_class,
                    ))

                # Unknown 200 outcome -- defensive (the poll contract is closed).
                logger.warning("Read session: unexpected outcome=%s after %ds",
                               outcome, elapsed)
                return ApprovalDecision.return_result(typed_error_result(
                    trace_ref=trace_ref,
                    error_type=ToolErrorType.TOOL_HTTP_ERROR.value,
                    message=f"Read session poll: unexpected outcome {outcome}",
                    failure_class=FailureClass.UNKNOWN.value,
                ))

            if resp.status_code == 403:
                # Anti-IDOR rejection. For a server-derived self-anchor this
                # must not happen; if it does the session is unpollable.
                logger.warning("Read session: poll 403 (ownership) after %ds", elapsed)
                decoded = decode_poll_failure(
                    status_code=resp.status_code,
                    body=None,
                    poll_outcome=None,
                    reason_map_override=reason_map_override,
                )
                return ApprovalDecision.return_result(typed_error_result(
                    trace_ref=trace_ref,
                    error_type=ToolErrorType.TOOL_HTTP_ERROR.value,
                    message="Read session poll rejected (ownership_violation)",
                    failure_class=decoded.failure_class,
                ))

            # Any other status is a poll-endpoint 5xx (503 transient / 500
            # drift). A single blip is tolerated; a persistent server error
            # fails fast as transient rather than burning the whole window.
            server_errors += 1
            logger.warning("Read session: poll HTTP %d after %ds (%d consecutive)",
                           resp.status_code, elapsed, server_errors)
            if server_errors >= READ_SESSION_POLL_MAX_SERVER_ERRORS:
                return ApprovalDecision.return_result(typed_error_result(
                    trace_ref=trace_ref,
                    error_type=ToolErrorType.TOOL_HTTP_ERROR.value,
                    message=f"Read session poll returned HTTP {resp.status_code} repeatedly — server error",
                    failure_class=FailureClass.S1_UNAVAILABLE.value,
                ))

        except httpx.TimeoutException:
            logger.warning("Read session: poll request timeout after %ds", elapsed)
        except Exception as e:
            logger.warning("Read session: poll error after %ds: %s", elapsed, e)

    # Poll window exhausted -- approval not granted in time.
    logger.warning("Read session: timed out after %ds for %s", elapsed, tool_name)
    return ApprovalDecision.return_result(typed_error_result(
        trace_ref=trace_ref,
        error_type=ToolErrorType.READ_SESSION_APPROVAL_TIMEOUT.value,
        message=f"Read session approval timed out after {READ_SESSION_POLL_MAX}s",
        failure_class=FailureClass.APPROVAL_TIMEOUT.value,
    ))
