"""Routed result contract.

The OperationRouter returns one of three transport-neutral DTOs
(RoutedReadResult / RoutedWriteResult / RoutedPollResult). This module
holds those DTOs, the outcome literals they are annotated with, the
module-private failure-class / reason vocabulary, and the two builders
(governance_diagnostics, _normalize_read_result) that shape upstream
output into the DTO surface. Split out of operation_router.py to separate
the result contract from the dispatch engine.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Optional

from os_organism.EC.contracts.governance_diagnostics import GovernanceWrapper
from os_organism.EC.contracts.governance_vocab import (
    ApprovalMode,
    ApprovalOutcome,
    RequestedPathKind,
)
from os_organism.EC.contracts.tool_failure_contract import FailureClass

# Outcome literals (router-public). Distinct from OperationResult.outcome
# (Hub state) and the capability gate's status (policy decision). Deliberately three
# separate literals, not one union: Read excludes pending_confirmation
# (confirmation is write-only), Write excludes session_required, and Poll is
# the terminal union of both. Merging would forfeit per-operation type-safety.

ReadOutcome = Literal["success", "denied", "session_required", "error"]
"""Router-public read outcome. No `pending_confirmation` -- confirmation
is write-only; route_read maps it to error/unexpected_pending_on_read."""

WriteOutcome = Literal["success", "denied", "pending_confirmation", "error"]
"""Router-public write outcome. `pending_confirmation` carries
Hub-issued request_id for adapter polling."""

PollOutcome = Literal[
    "approved",              # read-session active → consumer repeats original call
    "session_required",      # session still pending
    "pending_confirmation",  # hub request still pending
    "denied",                # session denied
    "rejected",              # hub request rejected
    "success",               # terminal hub success (executed write)
    "expired",               # hub request expired
    "error",                 # ownership_violation, etc.
]
"""Router-public poll outcome. Covers the union of
read-session and write-pending terminal states. `approved` is the
read-session-active signal: consumer is expected to repeat the original
read call (sessions store no original params; the store is an
entitlement token, not an operation cache)."""


# Failure-class vocabulary (module-private). Pinned as constants to protect
# against typo-drift across the test surface.
_FC_ACTION_PARAM_MISMATCH = "action_param_mismatch"
_FC_UNSUPPORTED_ACTION = "unsupported_action"
_FC_S1_UNAVAILABLE = FailureClass.S1_UNAVAILABLE.value
"""External failure class for any decision-path failure (gate or containment),
including in-process exceptions. The one definition is the FailureClass
member; this alias only names it for the router."""
_FC_UNEXPECTED_PENDING_ON_READ = "unexpected_pending_on_read"
_FC_UNEXPECTED_SESSION_REQUIRED_ON_WRITE = "unexpected_session_required_on_write"
_FC_HASH_UNAVAILABLE = "hash_unavailable"
_FC_HUB_UNAVAILABLE = "hub_unavailable"
_FC_EDIT_VALIDATION_FAILED = "edit_validation_failed"
_FC_EDIT_INVALID = "edit_invalid"
_FC_OPERATION_FAILED = "operation_failed"
_FC_OWNERSHIP_VIOLATION = "ownership_violation"
"""Emitted by route_poll for both foreign-owner and unknown-request_id
cases. Anti-IDOR: not-found and foreign-owner must be indistinguishable
from outside."""
_FC_OPERATOR_REJECTED = "operator_rejected"
"""Local alias for the existing FailureClass.OPERATOR_REJECTED (no new enum
member). Emitted by route_poll for a read-session the operator refused
(deny_session_request -> store.deny)."""


# Reason vocabulary (module-private; stable strings, not raw str(exc)).
_R_UNKNOWN_ACTION = "unknown_action"
_R_READ_MULTI_DEFERRED = "read_multi_deferred"
_R_PATH_VALIDATION_ERROR = "path_validation_error"
_R_FILE_NOT_FOUND = "file_not_found"
_R_NOT_A_DIRECTORY = "not_a_directory"
_R_IS_DIRECTORY = "is_directory"
_R_SESSION_REQUEST_DENIED = "session_request_denied"


@dataclass(frozen=True, slots=True)
class RoutedReadResult:
    """Read result. `data` is plain dict -- EC's FileOpResult must not
    leak across the M2/EC boundary.

    Three-field separation:
      - data:        operation result (file content, listing, diff, ...)
      - diagnostics: governance/boundary explanation (resolved_path,
                     approval_mode, approval_outcome, ...)
      - meta:        flow control fields for adapter steering (e.g.
                     session_required propagates the gate's session
                     request payload here so the adapter can surface request
                     state to clients)
    """
    outcome: ReadOutcome
    data: Optional[dict[str, Any]] = None
    failure_class: Optional[str] = None
    reason: Optional[str] = None
    diagnostics: dict[str, Any] = field(default_factory=dict)
    meta: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        """Serialize for adapter. Omits None fields and empty diagnostics/meta.
        Diagnostics and meta are defensively copied (frozen does not freeze
        nested containers)."""
        out: dict[str, Any] = {"outcome": self.outcome}
        if self.data is not None:
            out["data"] = self.data
        if self.failure_class is not None:
            out["failure_class"] = self.failure_class
        if self.reason is not None:
            out["reason"] = self.reason
        if self.diagnostics:
            out["diagnostics"] = dict(self.diagnostics)
        if self.meta:
            out["meta"] = dict(self.meta)
        return out


@dataclass(frozen=True, slots=True)
class RoutedWriteResult:
    """Write result. `request_id` populated when outcome ==
    'pending_confirmation'; `data` populated when outcome == 'success'
    (auto-approve path).

    Three-field separation identical to RoutedReadResult; see that
    class for the data/diagnostics/meta contract. `meta` carries
    pending-confirmation companion fields: `expires_in_minutes`
    (all pending actions) and `target_pre_hash` (delete pending only).
    Edit-pending also populates `data` with diff + edits_applied (the
    edit was validated and content_after was materialized; only
    application is gated on approval).
    """
    outcome: WriteOutcome
    request_id: Optional[str] = None
    data: Optional[dict[str, Any]] = None
    failure_class: Optional[str] = None
    reason: Optional[str] = None
    diagnostics: dict[str, Any] = field(default_factory=dict)
    meta: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        """Serialize for adapter. Defensive-copy discipline identical to
        RoutedReadResult."""
        out: dict[str, Any] = {"outcome": self.outcome}
        if self.request_id is not None:
            out["request_id"] = self.request_id
        if self.data is not None:
            out["data"] = self.data
        if self.failure_class is not None:
            out["failure_class"] = self.failure_class
        if self.reason is not None:
            out["reason"] = self.reason
        if self.diagnostics:
            out["diagnostics"] = dict(self.diagnostics)
        if self.meta:
            out["meta"] = dict(self.meta)
        return out


@dataclass(frozen=True, slots=True)
class RoutedPollResult:
    """Poll result.

    Union of read-session and write-pending terminal states. Emitted by
    OperationRouter.route_poll(client_id, request_id); consumed by the
    MCP-Adapter's fast-path helper and the access_poll wire tool.

    Outcome semantics:
      - approved              : read-session active (`meta.repeat_original_call=True`;
                                `data` stays None -- sessions are entitlement
                                tokens, not operation caches)
      - session_required      : read-session pending (no operator decision yet)
      - pending_confirmation  : hub-write request pending (no operator decision yet)
      - denied                : read-session denied
      - rejected              : hub-write request rejected
      - success               : hub-write terminal success (executed). `data`
                                carries the final OperationResult payload.
      - expired               : hub-write request expired before execution
      - error                 : ownership_violation (foreign owner *or*
                                unknown request_id -- indistinguishable per
                                anti-IDOR contract) or internal failure.
                                `failure_class` carries the structured
                                vocabulary; details stay internal.

    Three-field separation identical to RoutedReadResult / RoutedWriteResult.
    """
    outcome: PollOutcome
    data: Optional[dict[str, Any]] = None
    failure_class: Optional[str] = None
    reason: Optional[str] = None
    diagnostics: dict[str, Any] = field(default_factory=dict)
    meta: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        """Serialize for adapter. Defensive-copy discipline identical to
        RoutedReadResult."""
        out: dict[str, Any] = {"outcome": self.outcome}
        if self.data is not None:
            out["data"] = self.data
        if self.failure_class is not None:
            out["failure_class"] = self.failure_class
        if self.reason is not None:
            out["reason"] = self.reason
        if self.diagnostics:
            out["diagnostics"] = dict(self.diagnostics)
        if self.meta:
            out["meta"] = dict(self.meta)
        return out


CapabilityOutcome = Literal["success", "denied", "error"]
"""Outcome of the generic capability route (``route_capability``). No
pending state: that route admits ``auto`` grants only (F165-06); session and
confirmation stay with the shape-specific routes."""


@dataclass(frozen=True, slots=True)
class RoutedCapabilityResult:
    """Result of the generic, module-neutral capability route.

    ``result`` is the executor's ``ExecutionResult`` verbatim (success or a
    typed refusal) when the call executed, else None. A refused execution is
    ``outcome='error'`` with the refusal's name as ``failure_class``.
    ``diagnostics`` is the governance wrapper, as on the file routes.
    """
    outcome: CapabilityOutcome
    result: Any = None
    failure_class: Optional[str] = None
    reason: Optional[str] = None
    diagnostics: dict[str, Any] = field(default_factory=dict)

    @property
    def payload(self) -> dict[str, Any]:
        """The execution payload as a plain dict (empty when none)."""
        payload = getattr(self.result, "payload", None)
        return dict(payload) if payload else {}


def governance_diagnostics(
    *,
    client_id: Optional[str],
    approval_mode: Optional[str],
    approval_outcome: Optional[str],
    resolved_path: Optional[str] = None,
    client_workspace_root: Optional[str] = None,
    requested_path_kind: Optional[str] = None,
) -> dict[str, Any]:
    """The diagnostics dict from primitive values (the capability gate carries
    the governance_vocab string values; the containment step the paths). The
    wire literals are the enum values, so the projection is byte-identical."""
    return GovernanceWrapper(
        resolved_path=resolved_path,
        client_workspace_root=client_workspace_root,
        requested_path_kind=(
            RequestedPathKind(requested_path_kind)
            if requested_path_kind is not None else None
        ),
        approval_mode=ApprovalMode(approval_mode) if approval_mode is not None else None,
        approval_outcome=(
            ApprovalOutcome(approval_outcome) if approval_outcome is not None else None
        ),
        client_id=client_id,
    ).to_diagnostics()


def batch_preflight_body(pre: dict[str, Any]) -> Optional[dict[str, Any]]:
    """Atomic batch-rejection body for a whole-file access_read_multi.

    Consumes the verdict from OperationRouter.preflight_whole_read_multi and
    returns the whole-call rejection body, or None if the batch may proceed
    (the adapter then reads each file). Rejection shape:

    * aggregate over the system rail -> status='error',
      reason='batch_byte_ceiling_exceeded', body carries per-file sizes +
      requested_bytes_total + batch_byte_ceiling so the caller can re-request a
      subset. No byte was read.

    Whole-read gates on the byte ceiling ONLY. Shared by both adapters so the
    fail-fast decision has a single dialect.
    """
    if not pre["fits"]:
        return {
            "status": "error",
            "reason": "batch_byte_ceiling_exceeded",
            "requested_bytes_total": pre["requested_bytes_total"],
            "batch_byte_ceiling": pre["batch_byte_ceiling"],
            "files": pre["files"],
        }
    return None


def _normalize_read_result(raw: Any) -> dict[str, Any]:
    """Normalize a file_ops return value to a plain dict.

    Duck-typed: accepts dict directly or any object with a to_dict()
    method returning dict. Avoids importing EC's FileOpResult into the
    router boundary.
    """
    if isinstance(raw, dict):
        return raw
    to_dict = getattr(raw, "to_dict", None)
    if callable(to_dict):
        result = to_dict()
        if isinstance(result, dict):
            return result
    raise TypeError(
        f"FileOps return type not normalizable: {type(raw).__name__}"
    )
