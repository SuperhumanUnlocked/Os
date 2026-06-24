# ---
# Header_Standard: "V1.4"
# Title: "Tool-Failure Contract"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.Contracts.ToolFailureContract"
# FilePath: "Gepetto/EC/contracts/tool_failure_contract.py"
# Layer: "Contract"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   EC-neutral home for the shared tool-failure vocabulary (FailureClass,
#   Outcome, TerminalScope, RetryKind), the static section-3.5 projections,
#   and the denied-reason failure_class map. stdlib-only leaf (BL-076).
# DocID: "bl076-tool-failure-contract-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""Tool-failure contract -- the EC-neutral home for the shared failure
vocabulary and its pure projections.

stdlib-only leaf: imports nothing from workerbee, file_service, or M2, so it
can never re-acquire a cross-domain cycle. Consumers import top-down from here
(workerbee result/decode/loop; the M2 operation_router for the denied-reason
map absorbed in AP2).

Owns ONLY the failure vocabulary (enums), the static section-3.5 projections,
and -- from AP2 -- the denied-reason map. NOT envelope factories, loop-control
budgets, RetryPolicy, _REMEDIATION, or M2's domain/integrity recovery-hint
literal.
"""
from enum import Enum


class Outcome(str, Enum):
    """Coarse typed outcome of a tool call. Additive alongside the legacy
    3-valued `status`: set directly on the success path, derived from
    `failure_class` on failure paths."""
    SUCCESS = "success"
    DENIED = "denied"
    ERROR = "error"
    REJECTED = "rejected"


class TerminalScope(str, Enum):
    """How far a failure terminates execution: nothing, the single call,
    or the whole task."""
    NONE = "none"
    CALL = "call"
    TASK = "task"


class RetryKind(str, Enum):
    """Shape of a retry directive. after_operator_action is projection-only
    (model/user display); it never keeps the worker loop alive."""
    NONE = "none"
    IMMEDIATE = "immediate"
    BACKOFF = "backoff"
    AFTER_OPERATOR_ACTION = "after_operator_action"


class FailureClass(str, Enum):
    """Closed domain taxonomy of tool failures. Wire-level reason variants
    (e.g. outside_client_root) are mapped onto these by the decode layer --
    one canonical member per real-world refusal, so a varied surface form
    cannot escape a class-keyed budget."""
    # Reject family -- outcome=rejected, terminal_scope=task
    OPERATOR_REJECTED = "operator_rejected"
    CLIENT_ROOT_CHANGED = "client_root_changed"
    CLIENT_ROOT_UNVERIFIABLE = "client_root_unverifiable"
    REJECTED_WORKSPACE_CHANGE = "rejected_workspace_change"
    OWNERSHIP_VIOLATION = "ownership_violation"
    # Boundary -- outcome=denied, terminal_scope=call
    WORKSPACE_BOUNDARY_VIOLATION = "workspace_boundary_violation"
    # Not-found, in-root -- outcome=error
    FILE_NOT_FOUND = "file_not_found"
    # Error family -- outcome=error, terminal_scope=call
    PATH_VALIDATION_ERROR = "path_validation_error"
    INVALID_PATH = "invalid_path"
    NOT_A_DIRECTORY = "not_a_directory"
    IS_DIRECTORY = "is_directory"
    UNSUPPORTED_ACTION = "unsupported_action"
    UNKNOWN_TOOL = "unknown_tool"
    INVALID_JSON = "invalid_json"
    # Tool-argument validation failure (HTTP 422 from the endpoint's request
    # model). Recoverable by fixing the args; distinct from invalid_json (the
    # JSON parsed, the fields did not validate) and from unknown (fail-closed
    # sentinel) -- a known, correctable cause must not hit the n=1 sentinel.
    INVALID_TOOL_ARGS = "invalid_tool_args"
    # Write-domain -- outcome=error, terminal_scope=call. Homes both the
    # pending-poll Hub coarse bucket (domain) and the sync operation_failed
    # grab-bag under write_failed; integrity (target drift) is its own member.
    WRITE_FAILED = "write_failed"
    WRITE_INTEGRITY_ERROR = "write_integrity_error"
    # Transient -- outcome=error, terminal_scope=none
    S1_UNAVAILABLE = "s1_unavailable"
    HUB_UNAVAILABLE = "hub_unavailable"
    LIMITS_UNAVAILABLE = "limits_unavailable"
    HASH_UNAVAILABLE = "hash_unavailable"
    TOOL_TIMEOUT = "tool_timeout"
    # Approval-timeout -- outcome=error, terminal_scope=task. The operator did
    # not approve a pending read-session/write within the worker's poll window.
    # Task-terminal, but an ERROR (not a reject) and NOT the unknown sentinel:
    # routing an approval timeout through `unknown` would mis-fire the n=1
    # same_failure_class budget as a loop abort instead of an honest timeout.
    APPROVAL_TIMEOUT = "approval_timeout"
    # Sentinel -- compatibility alarm (single corrective attempt, then stop)
    UNKNOWN = "unknown"


_REJECTED_CLASSES: frozenset[str] = frozenset({
    FailureClass.OPERATOR_REJECTED.value,
    FailureClass.CLIENT_ROOT_CHANGED.value,
    FailureClass.CLIENT_ROOT_UNVERIFIABLE.value,
    FailureClass.REJECTED_WORKSPACE_CHANGE.value,
    FailureClass.OWNERSHIP_VIOLATION.value,
})


def canonical_outcome(failure_class: str) -> str:
    """Single-source failure_class -> outcome projection. `denied` is reserved
    for boundary/governance refusals and `rejected` for operator/workspace-
    change refusals; every other class resolves to `error`."""
    if failure_class in _REJECTED_CLASSES:
        return Outcome.REJECTED.value
    if failure_class == FailureClass.WORKSPACE_BOUNDARY_VIOLATION.value:
        return Outcome.DENIED.value
    return Outcome.ERROR.value


_TRANSIENT_CLASSES: frozenset[str] = frozenset({
    FailureClass.S1_UNAVAILABLE.value,
    FailureClass.HUB_UNAVAILABLE.value,
    FailureClass.LIMITS_UNAVAILABLE.value,
    FailureClass.HASH_UNAVAILABLE.value,
    FailureClass.TOOL_TIMEOUT.value,
})


# Task-terminal *errors* -- distinct from the reject family: the failure ends the
# whole task but is an `error` outcome, not an operator/workspace rejection. Kept
# separate from _REJECTED_CLASSES so canonical_outcome stays `error` here while
# canonical_terminal_scope still reports `task`.
_TASK_TERMINAL_ERROR_CLASSES: frozenset[str] = frozenset({
    FailureClass.APPROVAL_TIMEOUT.value,
})


def canonical_terminal_scope(failure_class: str) -> str:
    """Single-source failure_class -> terminal_scope projection (section 3.5,
    static). A structural property of the failure (does it end the call, the
    task, or nothing), NOT a governed knob -- governance owns only retry +
    strike-budget, never the scope itself. Reject classes and task-terminal
    errors (e.g. approval_timeout) end the task; transient classes end nothing;
    every other class ends the single call."""
    if failure_class in _REJECTED_CLASSES or failure_class in _TASK_TERMINAL_ERROR_CLASSES:
        return TerminalScope.TASK.value
    if failure_class in _TRANSIENT_CLASSES:
        return TerminalScope.NONE.value
    return TerminalScope.CALL.value


# ============================================================================
# Denied-Reason Failure-Class Map (BL-076: absorbed from file_service)
# ============================================================================

# Denied-branch reason token -> canonical FailureClass. The S1 AccessService
# collapses resolver codes into stable reason strings (sometimes prefixed
# "<token>: <detail>"). Single source for two consumers: the M2 OperationRouter
# (producer; sets failure_class on a denied RoutedReadResult) and the S5
# tool_decode reason-decode fallback. Keys are wire reason tokens, not enum
# members; values reference the canonical FailureClass directly (membership by
# construction -- no string-literal guard needed).
BASE_DENIED_REASON_FAILURE_CLASS_MAP: dict[str, str] = {
    "workspace_boundary_violation": FailureClass.WORKSPACE_BOUNDARY_VIOLATION.value,
    "outside_client_root": FailureClass.WORKSPACE_BOUNDARY_VIOLATION.value,
    "file_not_found": FailureClass.FILE_NOT_FOUND.value,
    "invalid_path": FailureClass.INVALID_PATH.value,
    "workspace_root_invalid": FailureClass.CLIENT_ROOT_UNVERIFIABLE.value,
    "path_validation_error": FailureClass.PATH_VALIDATION_ERROR.value,
    "is_directory": FailureClass.IS_DIRECTORY.value,
    "not_a_directory": FailureClass.NOT_A_DIRECTORY.value,
}


def reason_key(reason: str | None) -> str:
    """Normalize a denied reason to its mapping key: the token before the
    first ":", stripped. Empty string for a missing reason."""
    if not reason:
        return ""
    return reason.split(":", 1)[0].strip()


def failure_class_for_denied_reason(reason: str | None) -> str | None:
    """Map a denied-branch reason to its canonical failure_class string, or
    None when the reason is unmapped or missing. None tells the producer to
    omit the wire field -- identity/Gate-0a reasons stay unclassified here
    (BL-062 owns them). Deliberate contrast to the decode-layer fallback, which
    maps an unmapped reason to UNKNOWN because the worker must always resolve a
    class."""
    return BASE_DENIED_REASON_FAILURE_CLASS_MAP.get(reason_key(reason))
