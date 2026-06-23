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


def canonical_terminal_scope(failure_class: str) -> str:
    """Single-source failure_class -> terminal_scope projection (section 3.5,
    static). A structural property of the failure (does it end the call, the
    task, or nothing), NOT a governed knob -- governance owns only retry +
    strike-budget, never the scope itself. Reject classes end the task;
    transient classes end nothing; every other class ends the single call."""
    if failure_class in _REJECTED_CLASSES:
        return TerminalScope.TASK.value
    if failure_class in _TRANSIENT_CLASSES:
        return TerminalScope.NONE.value
    return TerminalScope.CALL.value
