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
#   - "Gepetto.EC.WorkerBee.ResultEnvelope"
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
  2. The denied branch (HTTP 403) carries only a ``reason`` token, sometimes
     prefixed ``"<class>: <detail>"`` -> the prefix is mapped through the
     code-level ``_REASON_MAP``. An unmapped reason -> UNKNOWN.

``outcome`` and ``terminal_scope`` are then derived from the failure_class via
the static §3.5 projections (canonical_outcome / canonical_terminal_scope) — no
free fields. The decode function is pure; emitting a pre-Epoptis audit event is
a separate side-effect (``maybe_emit_pre_epoptis_audit``) so the decode stays
trivially testable.

reason_map scope: only the *denied* branch needs it (the error branch already
ships failure_class). The base table covers the S1 reasons confirmed in code;
governed override/extension (ops mapping new reasons without redeploy) lands via
worker_policy.yaml.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from Gepetto.EC.workerbee.result_envelope import (
    FailureClass,
    Outcome,
    TerminalScope,
    canonical_outcome,
    canonical_terminal_scope,
)

logger = logging.getLogger(__name__)


# ============================================================================
# Code-level base maps (governed override/extension via worker_policy.yaml)
# ============================================================================

# Denied-branch reason prefix -> canonical FailureClass. The S1 access service
# collapses resolver codes into these reason strings before the wire, so the
# prefix token (before the first ":") is the stable key.
#   - workspace_boundary_violation  : the BL-060 boundary refusal
#   - file_not_found                : in-root not-found (denied, anti-enum)
#   - invalid_path                  : malformed path
#   - workspace_root_invalid        : root_missing / root_not_directory at
#                                     resolve time. No exact closed-enum home;
#                                     mapped to CLIENT_ROOT_UNVERIFIABLE for its
#                                     task-terminal scope (a broken root cannot
#                                     be fixed by retrying). The "rejected"
#                                     outcome label is a conscious stretch — a
#                                     candidate for a dedicated class in a
#                                     later enum refinement.
#   - outside_client_root           : defensive; on the read wire this already
#                                     surfaces as the workspace_boundary_violation
#                                     prefix, but other adapters may emit it raw.
_REASON_MAP: dict[str, str] = {
    "workspace_boundary_violation": FailureClass.WORKSPACE_BOUNDARY_VIOLATION.value,
    "outside_client_root": FailureClass.WORKSPACE_BOUNDARY_VIOLATION.value,
    "file_not_found": FailureClass.FILE_NOT_FOUND.value,
    "invalid_path": FailureClass.INVALID_PATH.value,
    "workspace_root_invalid": FailureClass.CLIENT_ROOT_UNVERIFIABLE.value,
    # Write-side denied wire tokens (sync auto-write races; reason-only body).
    "path_validation_error": FailureClass.PATH_VALIDATION_ERROR.value,
    "is_directory": FailureClass.IS_DIRECTORY.value,
    "not_a_directory": FailureClass.NOT_A_DIRECTORY.value,
}

# Error-branch failure_class tokens that S1/M2 emit verbatim but the closed
# taxonomy has no exact member for. edit_invalid / edit_validation_failed are
# edit-argument validation failures (call-scope, recoverable by fixing the
# args) -> mapped to the error-family PATH_VALIDATION_ERROR; the exact
# edit-content nuance has no §3.5 home (approximation, candidate for a later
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
}

# Operator/model-facing guidance per class: state the real cause and the
# corrective action so the model does not confabulate a path explanation.
_REMEDIATION: dict[str, str] = {
    FailureClass.WORKSPACE_BOUNDARY_VIOLATION.value:
        "Path is outside the workspace root. Use a path inside the workspace; "
        "do not retry paths that escape it.",
    FailureClass.FILE_NOT_FOUND.value:
        "No file exists at that path. Check the path or list the directory "
        "before reading.",
    FailureClass.WRITE_FAILED.value:
        "The write operation failed and the resulting file state is uncertain. "
        "Verify the target before retrying; do not blindly re-submit.",
    FailureClass.WRITE_INTEGRITY_ERROR.value:
        "The target changed since the request was made. Re-read the file, then "
        "retry with a fresh request.",
    FailureClass.OWNERSHIP_VIOLATION.value:
        "This request belongs to a different session and cannot be acted on. "
        "Stop and report; do not retry.",
    FailureClass.INVALID_PATH.value:
        "The path is malformed. Provide a valid relative path inside the "
        "workspace.",
    FailureClass.CLIENT_ROOT_UNVERIFIABLE.value:
        "The workspace root is misconfigured or unverifiable. Stop and report "
        "— this cannot be fixed by retrying.",
    FailureClass.UNKNOWN.value:
        "Unexpected failure class. Do not repeat the same call — adjust the "
        "arguments or stop.",
}

_VALID_FAILURE_CLASSES: frozenset[str] = frozenset(fc.value for fc in FailureClass)


# ============================================================================
# Decoded result
# ============================================================================


@dataclass(frozen=True)
class DecodedFailure:
    """Typed result of decoding an S1 tool-failure response. outcome and
    terminal_scope are the static §3.5 projections of failure_class."""
    failure_class: str
    outcome: str
    terminal_scope: str
    remediation: str | None


# ============================================================================
# Pure decode
# ============================================================================


def _failure_class_from_reason(
    reason: str | None,
    reason_map_override: dict[str, str] | None = None,
) -> str:
    """Map a denied-branch reason token to a FailureClass via the prefix
    (text before the first ":"). The governed reason_map_override (from
    worker_policy.yaml) is consulted first and wins on conflict; the code-level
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


def decode_tool_failure(
    status_code: int,
    body: dict,
    reason_map_override: dict[str, str] | None = None,
) -> DecodedFailure:
    """Decode an S1 tool-failure wire response into a typed DecodedFailure.

    Pure: no logging, no side effects. ``status_code`` is accepted for future
    discrimination but the body is the authoritative signal today (error branch
    carries failure_class, denied branch carries reason). ``reason_map_override``
    is the governed denied-branch override/extension from worker_policy.yaml
    (§3.4), layered over the code-level _REASON_MAP base.
    """
    wire_class = body.get("failure_class") if isinstance(body, dict) else None
    if wire_class:
        if wire_class in _VALID_FAILURE_CLASSES:
            failure_class = wire_class
        elif wire_class in _FAILURE_CLASS_MAP:
            failure_class = _FAILURE_CLASS_MAP[wire_class]
        else:
            failure_class = FailureClass.UNKNOWN.value
    else:
        reason = body.get("reason") if isinstance(body, dict) else None
        failure_class = _failure_class_from_reason(reason, reason_map_override)

    return DecodedFailure(
        failure_class=failure_class,
        outcome=canonical_outcome(failure_class),
        terminal_scope=canonical_terminal_scope(failure_class),
        remediation=_REMEDIATION.get(failure_class),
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
        remediation=_REMEDIATION.get(fc),
    )


# ============================================================================
# Pre-Epoptis audit (separate side-effect)
# ============================================================================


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
