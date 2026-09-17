# ---
# Header_Standard: "V1.4"
# Title: "S5 Tool-Failure Decode Layer"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.ToolDecode"
# FilePath: "Gepetto/EC/workerbee/tool_decode.py"
# Layer: "Execution"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Beta"
# Status: "Active"
# Summary: >
#   Anti-corruption decode layer: maps an S1 tool-failure wire response to a
#   typed DecodedFailure (failure_class, outcome, terminal_scope, remediation).
#   Pure decode; the pre-Epoptis audit side-effect is a separate call. The
#   reason_map is the code-level base for the known S1 denied reasons; governed
#   override/extension arrives via worker_policy.yaml (loop-policy transport).
# DocID: "wb-tooldecode-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.Contracts.ToolFailureContract"
# DependsOn: []
# ---

"""
Tool-Failure Decode Layer (Anti-Corruption)

A single testable unit that turns the informal S1 wire response into a typed
domain failure. Two wire shapes are handled, in priority order:

  1. The error branch already carries an explicit ``failure_class`` token in
     the body (S1 `_routed_error_to_http`) -> taken verbatim if it is a known
     FailureClass, else UNKNOWN (a known field with an unknown value is a
     compatibility alarm, not a silent pass).
  2. The denied branch (HTTP 403): mapped reasons now also carry an explicit
     ``failure_class``, consumed via path 1. When absent
     (unmapped or identity reasons), the ``reason`` prefix -- sometimes
     ``"<class>: <detail>"`` -- is mapped through the shared denied-reason base
     map. An unmapped reason -> UNKNOWN.

``outcome`` and ``terminal_scope`` are then derived from the failure_class via
the static projections (canonical_outcome / canonical_terminal_scope) — no
free fields. The decode function is pure; emitting a pre-Epoptis audit event is
a separate side-effect (``maybe_emit_pre_epoptis_audit``) so the decode stays
trivially testable.

reason_map scope: only the *denied* branch needs it (the error branch already
ships failure_class). The base table is the shared file_service denied-reason
contract (one source with the M2 producer); governed override/extension (ops
mapping new reasons without redeploy) lands via worker_policy.yaml.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from Gepetto.EC.contracts.domains import fileops as _fileops
from Gepetto.EC.contracts.tool_failure_contract import (
    BASE_DENIED_REASON_FAILURE_CLASS_MAP as _REASON_MAP,
)
from Gepetto.EC.contracts.tool_failure_contract import (
    WORKER_PROJECTION,
    FailureClass,
    Outcome,
    TerminalScope,
    canonical_outcome,
    canonical_terminal_scope,
    has_canonical_remediation,
    reason_key,
    remediation_for,
)

logger = logging.getLogger(__name__)


# The denied-branch reason base map (_REASON_MAP) is imported above from the
# file_service contract -- one source shared with the M2 OperationRouter
# producer; the taxonomy is being relocated to a neutral home.

# Error-branch failure_class tokens that S1/M2 emit verbatim but the closed
# taxonomy has no exact member for. edit_invalid / edit_validation_failed are
# edit-argument validation failures (call-scope, recoverable by fixing the
# args) -> mapped to the error-family PATH_VALIDATION_ERROR; the exact
# edit-content nuance has no home (approximation, candidate for a later
# enum refinement). Tokens that already match a FailureClass (s1_unavailable,
# unsupported_action, hub/limits/hash_unavailable, ...) are used verbatim and
# need no entry here.
_FAILURE_CLASS_MAP: dict[str, str] = {
    "edit_invalid": FailureClass.PATH_VALIDATION_ERROR.value,
    "edit_validation_failed": FailureClass.PATH_VALIDATION_ERROR.value,
    # Write-domain: the Hub coarse bucket (pending poll) and the router/executor
    # operation_failed grab-bag (sync error wire) both home to write_failed;
    # target-drift integrity is its own member. ownership_violation and
    # s1_unavailable already match FailureClass members and pass verbatim.
    "domain": FailureClass.WRITE_FAILED.value,
    "operation_failed": FailureClass.WRITE_FAILED.value,
    "integrity": FailureClass.WRITE_INTEGRITY_ERROR.value,
    # BL-084 AP-3. The stale-safe edit and governed Move surfaces answer with
    # typed reason tokens that the Router puts on the wire AS the
    # failure_class. They are not enum members by design, so each needs the
    # same treatment edit_invalid gets: the closed-taxonomy member whose budget
    # and remediation already say the right thing. Entered when the worker was
    # granted both verbs (PL R7) -- before that the tokens could not reach this
    # channel, and an unmapped one lands on the `unknown` sentinel, which stops
    # the task after a single refusal a caller could have corrected.
    #
    # Drift: the file is not what the operation was computed against. Exactly
    # write_integrity_error -- "rebuild the call against the current content".
    _fileops.STALE_BASE.name: FailureClass.WRITE_INTEGRITY_ERROR.value,
    _fileops.SOURCE_CHANGED.name: FailureClass.WRITE_INTEGRITY_ERROR.value,
    _fileops.DESTINATION_CHANGED.name: FailureClass.WRITE_INTEGRITY_ERROR.value,
    _fileops.DESTINATION_APPEARED.name: FailureClass.WRITE_INTEGRITY_ERROR.value,
    # Correctable by changing an argument.
    _fileops.INVALID_RANGE.name: FailureClass.PATH_VALIDATION_ERROR.value,
    _fileops.CROSS_DEVICE.name: FailureClass.PATH_VALIDATION_ERROR.value,
    _fileops.SYMLINK_ENDPOINT.name: FailureClass.PATH_VALIDATION_ERROR.value,
    _fileops.DESTINATION_EXISTS.name: FailureClass.PATH_VALIDATION_ERROR.value,
    _fileops.SOURCE_IS_DESTINATION.name: FailureClass.PATH_VALIDATION_ERROR.value,
    _fileops.DESTINATION_PARENT_MISSING.name: FailureClass.PATH_NOT_FOUND.value,
    # The call is right and something outside it is in the way: the file must
    # change first, or a handle must close, or the rights must. write_failed
    # is the no-auto-retry write class, which is the honest budget for all
    # three.
    _fileops.MIXED_NEWLINES.name: FailureClass.WRITE_FAILED.value,
    _fileops.ENDPOINT_SHARING_VIOLATION.name: FailureClass.WRITE_FAILED.value,
    _fileops.ENDPOINT_PERMISSION_DENIED.name: FailureClass.WRITE_FAILED.value,
    # unsupported_platform is DELIBERATELY absent. No member fits a host that
    # cannot perform the operation at all, and the `unknown` sentinel it falls
    # to is the correct answer for once: one occurrence, then stop. Mapping it
    # to a retryable class would have the worker try again on a host that will
    # never succeed.
}

_VALID_FAILURE_CLASSES: frozenset[str] = frozenset(fc.value for fc in FailureClass)


@dataclass(frozen=True)
class DecodedFailure:
    """Typed result of decoding an S1 tool-failure response. outcome and
    terminal_scope are the static projections of failure_class;
    remediation is the canonical model-facing projection. detail is an
    optional path-contextual event description (e.g. the 422 failing fields)
    that the renderer surfaces in the envelope message -- never the action.

    Structural separation of two fields that used to be one:
      - failure_class: the raw, budget-keying field. Unchanged. Loop
        budgets key strictly on this; a varied surface form cannot escape a
        class-keyed cap.
      - classification: the display/LLM-facing label. Fallback chain, most-
        precise first: the (consumer-gated) dot-namespaced issue.code on the
        wire, else failure_class, else reason, else UNKNOWN. Never a budget key
        -- so a future issue.code enriches display without moving the cap."""
    failure_class: str
    outcome: str
    terminal_scope: str
    remediation: str | None
    classification: str
    detail: str | None = None


def _failure_class_from_reason(
    reason: str | None,
    reason_map_override: dict[str, str] | None = None,
) -> str:
    """Map a denied-branch reason token to a FailureClass via the prefix
    (text before the first ":"). The governed reason_map_override (from
    worker_policy.yaml) is consulted first and wins on conflict; the shared
    _REASON_MAP base fills the rest. An override that points at a value outside
    the closed FailureClass taxonomy is itself a compatibility alarm -> UNKNOWN
    (a governed typo must not silently widen the taxonomy). Unmapped or missing
    -> UNKNOWN."""
    if not reason:
        return FailureClass.UNKNOWN.value
    prefix = reason.split(":", 1)[0].strip()
    if reason_map_override:
        mapped = reason_map_override.get(prefix)
        if mapped is not None:
            return mapped if mapped in _VALID_FAILURE_CLASSES else FailureClass.UNKNOWN.value
    return _REASON_MAP.get(prefix, FailureClass.UNKNOWN.value)


def _message_from_422_detail(body: object) -> str:
    """Project a FastAPI 422 validation body into a compact, sanitized event
    message: per error, the final ``loc`` segment (the field) and ``msg``,
    capped to keep the worker context lean. Only loc+msg are surfaced -- never
    the raw detail blob. Names what failed; the corrective action is the
    canonical INVALID_TOOL_ARGS remediation, not repeated here."""
    detail = body.get("detail") if isinstance(body, dict) else None
    fields: list[str] = []
    if isinstance(detail, list):
        for item in detail:
            if not isinstance(item, dict):
                continue
            loc = item.get("loc") or []
            field = str(loc[-1]) if isinstance(loc, list) and loc else "?"
            msg = str(item.get("msg", "invalid"))
            fields.append(f"{field}: {msg}")
    if fields:
        return "Tool arguments failed validation: " + "; ".join(fields[:6]) + "."
    return "Tool arguments failed validation."


def _classification_for_wire(body: object, failure_class: str) -> str:
    """Display/LLM-facing classification. Fallback chain, most-precise
    first: the (consumer-gated) structured issue.code on the wire, else the
    resolved failure_class, else the raw reason, else UNKNOWN. Deliberately
    separate from `.failure_class` (the budget-keying field): today it equals
    failure_class (issue.code is not yet surfaced on the flattened wire), and it
    will diverge to the dot-namespaced issue.code once that surfacing is enabled
    -- never moving the budget key."""
    if isinstance(body, dict):
        issue = body.get("issue")
        if isinstance(issue, dict) and issue.get("code"):
            return str(issue["code"])
    if failure_class:
        return failure_class
    if isinstance(body, dict) and body.get("reason"):
        return str(body["reason"])
    return FailureClass.UNKNOWN.value


def _declared_token(body: object) -> str | None:
    """The declared fileops refusal token this wire body names, or None.

    The Router puts these tokens on the wire AS `failure_class`; a denied-branch
    body names one in `reason`, bare or prefixed with detail. Same normalisation
    the MCP adapter's `_declared_reason_token` applies, so both channels read
    one token out of one wire shape.
    """
    if not isinstance(body, dict):
        return None
    for field in ("failure_class", "reason"):
        raw = body.get(field)
        if not raw:
            continue
        token = reason_key(str(raw))
        if token in _fileops.FAILURE_REASON_BY_NAME:
            return token
    return None


def _remediation_for_wire(body: object, failure_class: str) -> str | None:
    """Remediation for a wire failure: the TOKEN's own text when it has one,
    else the resolved class's.

    BL-084 AP-X-2. The typed refusals are tokens, not FailureClass members, so
    `_FAILURE_CLASS_MAP` folds each onto the closed-taxonomy member whose BUDGET
    fits -- stale_base -> write_integrity_error. Keying remediation off that
    resolved class handed the model the generic integrity line ("Rebuild the
    call against the file's current content"), which names no argument. The
    token's own text names the one that must change ("Read the file again and
    retry with the sha it reports"), and the MCP channel has always emitted it
    (`mcp_adapter._apply_failure_policy` passes the token). This is the same
    lookup on this channel.

    `failure_class` is NOT touched: it is the budget-keying field, and the loop
    policy that governs the retry stays keyed on the taxonomy member.
    """
    token = _declared_token(body)
    if token is not None and has_canonical_remediation(token):
        return remediation_for(WORKER_PROJECTION, token)
    return remediation_for(WORKER_PROJECTION, failure_class)


def decode_tool_failure(
    status_code: int,
    body: dict,
    reason_map_override: dict[str, str] | None = None,
) -> DecodedFailure:
    """Decode an S1 tool-failure wire response into a typed DecodedFailure.

    Pure: no logging, no side effects. An explicit body ``failure_class`` is
    authoritative regardless of status; absent one, a bare HTTP 422 (request-
    model validation, cause in ``detail``) -> invalid_tool_args; otherwise the
    denied-branch ``reason`` is mapped. ``reason_map_override`` is the governed
    denied-branch override/extension from worker_policy.yaml, layered
    over the shared _REASON_MAP base.
    """
    wire_class = body.get("failure_class") if isinstance(body, dict) else None
    if wire_class:
        if wire_class in _VALID_FAILURE_CLASSES:
            failure_class = wire_class
        elif wire_class in _FAILURE_CLASS_MAP:
            failure_class = _FAILURE_CLASS_MAP[wire_class]
        else:
            failure_class = FailureClass.UNKNOWN.value
    elif status_code == 422:
        # HTTP 422 with no typed body signal -- a FastAPI request-model
        # validation error. The cause lives in ``detail`` (not failure_class/
        # reason), so it never matched the typed paths and fell to the fail-
        # closed UNKNOWN sentinel. Project a compact, machine-facing
        # remediation from the detail so the model can self-correct. An explicit
        # body failure_class on a 422 (e.g. edit_invalid) is honored above --
        # status alone never overrides a typed signal.
        fc = FailureClass.INVALID_TOOL_ARGS.value
        return DecodedFailure(
            failure_class=fc,
            outcome=canonical_outcome(fc),
            terminal_scope=canonical_terminal_scope(fc),
            remediation=remediation_for(WORKER_PROJECTION, fc),
            classification=_classification_for_wire(body, fc),
            detail=_message_from_422_detail(body),
        )
    else:
        reason = body.get("reason") if isinstance(body, dict) else None
        failure_class = _failure_class_from_reason(reason, reason_map_override)

    return DecodedFailure(
        failure_class=failure_class,
        outcome=canonical_outcome(failure_class),
        terminal_scope=canonical_terminal_scope(failure_class),
        remediation=_remediation_for_wire(body, failure_class),
        classification=_classification_for_wire(body, failure_class),
    )


def decoded_from_class(failure_class: str) -> DecodedFailure:
    """Build a DecodedFailure for a code-side failure that has no wire body to
    decode -- a local timeout, an unknown tool, an invalid-JSON arg, or a
    poll-state anomaly. The caller names the failure_class constant directly;
    outcome / terminal_scope / remediation come from the same SSOT projections
    as decode_tool_failure, so a body-less path and a wire path yield identical
    typed results for the same class. An unrecognized class collapses to UNKNOWN
    (fail-closed), never a silent pass."""
    fc = failure_class if failure_class in _VALID_FAILURE_CLASSES else FailureClass.UNKNOWN.value
    return DecodedFailure(
        failure_class=fc,
        outcome=canonical_outcome(fc),
        terminal_scope=canonical_terminal_scope(fc),
        remediation=remediation_for(WORKER_PROJECTION, fc),
        # Body-less path: no wire issue.code/reason, so classification == the
        # named failure_class.
        classification=_classification_for_wire(None, fc),
    )


def decode_poll_failure(
    *,
    status_code: int,
    body: dict | None,
    poll_outcome: str | None,
    reason_map_override: dict | None = None,
) -> DecodedFailure:
    """Type a TERMINAL approval-poll response into a DecodedFailure.

    The read/write approval pollers call this only once they have already
    decided a response is terminal. It owns the meaning (which FailureClass),
    never the mechanics (sleep, retry, pending/continue, the consecutive-error
    counter, the poll window) -- those stay in the poller. Precedence, most-
    specific evidence first:

      1. poll_outcome == "expired" -> APPROVAL_TIMEOUT. Both pollers route their
         expired path here so read and write agree on one class (the write path
         previously mis-typed this as UNKNOWN, mis-firing the loop budget).
      2. HTTP 403 -> OWNERSHIP_VIOLATION. Body detail is deliberately ignored --
         a foreign anchor's details must not leak.
      3. HTTP 409 carrying a decodable body failure_class -> decode_tool_failure
         (a race-lost response that shipped a typed class).
      4. HTTP 409 with no usable evidence -> UNKNOWN (fail-closed; the taxonomy
         has no dedicated race-lost member).
      5. HTTP 422 -> decode_tool_failure (request-model validation, which the
         funnel projects to invalid_tool_args).
      6. 5xx -> S1_UNAVAILABLE (the poller has already ruled this terminal, e.g.
         its consecutive-error freeze tripped).
      7. any other terminal status -> UNKNOWN.
    """
    if poll_outcome == "expired":
        return decoded_from_class(FailureClass.APPROVAL_TIMEOUT.value)
    if status_code == 403:
        return decoded_from_class(FailureClass.OWNERSHIP_VIOLATION.value)
    if status_code == 409:
        wire_class = body.get("failure_class") if isinstance(body, dict) else None
        if wire_class:
            return decode_tool_failure(status_code, body, reason_map_override)
        return decoded_from_class(FailureClass.UNKNOWN.value)
    if status_code == 422:
        return decode_tool_failure(status_code, body or {}, reason_map_override)
    if status_code >= 500:
        return decoded_from_class(FailureClass.S1_UNAVAILABLE.value)
    return decoded_from_class(FailureClass.UNKNOWN.value)


def maybe_emit_pre_epoptis_audit(
    decoded: DecodedFailure,
    *,
    trace_ref: str,
    tool_name: str,
    reason: str | None = None,
) -> None:
    """Emit a structured pre-Epoptis audit event for governance-relevant
    terminal failures: boundary/governance denials and task-terminal outcomes.
    Pre-Epoptis = structured log today; Epoptis owns the future sink/event
    contract (it observes, it does not decide). Kept separate from the pure
    decode so the decode stays trivially testable."""
    is_denial = decoded.outcome == Outcome.DENIED.value
    is_task_terminal = decoded.terminal_scope == TerminalScope.TASK.value
    if not (is_denial or is_task_terminal):
        return
    logger.warning(
        "pre_epoptis_audit: tool=%s trace=%s failure_class=%s outcome=%s "
        "terminal_scope=%s reason=%s",
        tool_name, trace_ref, decoded.failure_class, decoded.outcome,
        decoded.terminal_scope, reason,
    )
