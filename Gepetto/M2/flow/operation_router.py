# ---
# Header_Standard: "V1.4"
# Title: "Operation Router - Filesystem Operation Routing"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.M2.Flow.OperationRouter"
# FilePath: "Gepetto/M2/flow/operation_router.py"
# Layer: "Orchestration"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Routing node for filesystem operations from wire adapters
#   (MCP, HTTP). Consumes AccessService.check_access as policy
#   contract, dispatches to FileOperations, orchestrates
#   ConfirmationHub for write approvals. Transport-neutral.
#   route_read covers 6 read actions + edit_dry_run; route_write
#   covers write/append/delete and edit.
# DocID: "bl058-op-router-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.FileService.Core"
#   - "Gepetto.EC.FileService.FileOps"
#   - "Gepetto.M2.Flow.ConfirmationHub"
# DependsOn: []
# ---

"""Operation Router.

route_read routes 6 read actions plus edit_dry_run end-to-end. route_write
routes write/append/delete via dispatch helpers and edit via a dedicated
helper that materializes content_after before branching on auto-approve
vs pending. The Hub receives action='edit' verbatim; the WriteExecutor
maps it to a write of the materialized content_after.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Optional

from Gepetto.EC.file_service.access_service import AccessDecision, AccessService
from Gepetto.EC.file_service.file_ops import (
    EditValidationError,
    FileOperations,
    PathValidationError,
)
from Gepetto.EC.file_service.path_resolver import (
    PathResolutionError,
    ResolvedPath,
    resolve as resolve_path,
)
from Gepetto.EC.file_service.write_executor import WriteExecutor
from Gepetto.M2.flow.action_registry import ActionCategory, REGISTRY
from Gepetto.M2.flow.confirmation_hub import ConfirmationHub
from Gepetto.M2.flow.operation_params import (
    EditParams,
    ReadParams,
    WriteParams,
)


# Outcome literals (router-public; provisional).
# Distinct from OperationResult.outcome (Hub state) and
# AccessDecision.status (policy decision).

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
_FC_S1_UNAVAILABLE = "s1_unavailable"
"""External failure class for any AccessService decision-path failure,
including in-process exceptions. Name reflects external-facing semantics,
not transport state."""
_FC_UNEXPECTED_PENDING_ON_READ = "unexpected_pending_on_read"
_FC_UNEXPECTED_SESSION_REQUIRED_ON_WRITE = "unexpected_session_required_on_write"
_FC_ACCESS_DECISION_ERROR = "access_decision_error"
_FC_LIMITS_UNAVAILABLE = "limits_unavailable"
_FC_HASH_UNAVAILABLE = "hash_unavailable"
_FC_HUB_UNAVAILABLE = "hub_unavailable"
_FC_EDIT_VALIDATION_FAILED = "edit_validation_failed"
_FC_EDIT_INVALID = "edit_invalid"
_FC_OPERATION_FAILED = "operation_failed"
_FC_OWNERSHIP_VIOLATION = "ownership_violation"
"""Emitted by route_poll for both foreign-owner and unknown-request_id
cases. Anti-IDOR: not-found and foreign-owner must be indistinguishable
from outside."""


# Reason vocabulary (module-private; stable strings, not raw str(exc)).
_R_UNKNOWN_ACTION = "unknown_action"
_R_READ_MULTI_DEFERRED = "read_multi_deferred"
_R_PATH_VALIDATION_ERROR = "path_validation_error"
_R_FILE_NOT_FOUND = "file_not_found"
_R_NOT_A_DIRECTORY = "not_a_directory"
_R_IS_DIRECTORY = "is_directory"


# Param hierarchy lives in operation_params; imported above for the
# route_* signatures.


# Result classes (transport-neutral).


@dataclass(frozen=True, slots=True)
class RoutedReadResult:
    """Read result. `data` is plain dict -- EC's FileOpResult must not
    leak across the M2/EC boundary.

    Three-field separation:
      - data:        operation result (file content, listing, diff, ...)
      - diagnostics: governance/boundary explanation (resolved_path,
                     approval_mode, approval_outcome, ...)
      - meta:        flow control fields for adapter steering (e.g.
                     session_required propagates the AccessDecision.meta
                     payload here so the adapter can surface request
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
      - approved              : read-session active. `meta.repeat_original_call=True`.
                                Consumer is expected to repeat the original
                                read call (e.g. access_read_preview) with
                                the same parameters. `data` stays None
                                (sessions are entitlement tokens, not
                                operation caches).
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
                                vocabulary; details (if any) stay internal
                                for logging.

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


# Router-known-action whitelist + param-type validation come from
# REGISTRY: actions absent from REGISTRY (or in the wrong
# category for the route) return outcome="denied", reason="unknown_action"
# without consulting check_access (router validates structurally,
# check_access validates policy).


def _diagnostics_from_decision(decision: AccessDecision) -> dict[str, Any]:
    """Build adapter-consumable diagnostics dict from an AccessDecision.

    AccessDecision has no diagnostics_dict() helper (verified against
    access_service.py). This router-local builder is the fallback --
    AccessDecision itself stays untouched.

    This builder is the sole producer of the diagnostic surface: the HTTP
    renderers (http_common.routed_*_to_http) flatten routed.diagnostics
    verbatim, so the router code-path and the HTTP path expose identical
    diagnostic fields. client_id is emitted only when present (not None).
    """
    out: dict[str, Any] = {
        "resolved_path": decision.resolved_path,
        "client_workspace_root": decision.client_workspace_root,
        "requested_path_kind": decision.requested_path_kind,
        "approval_mode": decision.approval_mode,
        "approval_outcome": decision.approval_outcome,
    }
    client_id = getattr(decision, "client_id", None)
    if client_id is not None:
        out["client_id"] = client_id
    return out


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


class OperationRouter:
    """Routing node for filesystem operations.

    Public API: only route_read + route_write (+ route_poll). All other
    methods are `_`-prefixed. read_multi is deferred via a structured
    error result.
    """

    def __init__(
        self,
        access_service: AccessService,
        file_ops: FileOperations,
        confirmation_hub: ConfirmationHub,
        write_executor: WriteExecutor,
    ) -> None:
        self._access_service = access_service
        self._file_ops = file_ops
        self._confirmation_hub = confirmation_hub
        self._write_executor = write_executor

    def route_read(
        self,
        client_id: str,
        action: str,
        params: ReadParams,
    ) -> RoutedReadResult:
        # Step 1: validate action + params type (router-side structural check).
        spec = REGISTRY.get(action)
        expected_type = (
            spec.params_type
            if spec is not None and spec.category is ActionCategory.READ
            else None
        )
        if expected_type is None:
            return RoutedReadResult(
                outcome="denied",
                reason=_R_UNKNOWN_ACTION,
            )
        if not isinstance(params, expected_type):
            return RoutedReadResult(
                outcome="error",
                failure_class=_FC_ACTION_PARAM_MISMATCH,
            )

        # Step 2: deferred actions (structured result, not exception).
        if action == "read_multi":
            return RoutedReadResult(
                outcome="error",
                failure_class=_FC_UNSUPPORTED_ACTION,
                reason=_R_READ_MULTI_DEFERRED,
            )

        # Step 3: extract path (all remaining actions have params.path).
        path = params.path  # type: ignore[attr-defined]

        # Step 4: access decision (fail-closed on any exception).
        try:
            decision = self._access_service.check_access(client_id, action, path)
        except Exception:
            return RoutedReadResult(
                outcome="error",
                failure_class=_FC_S1_UNAVAILABLE,
            )

        diagnostics = _diagnostics_from_decision(decision)

        # Step 5: branch on decision.status.
        if decision.status == "denied":
            return RoutedReadResult(
                outcome="denied",
                reason=decision.reason,
                diagnostics=diagnostics,
            )
        if decision.status == "session_required":
            # Propagate AccessDecision.meta transparently so the adapter
            # can surface request state (request_created, requested_at)
            # to the client. Field stays empty if the decision did not
            # carry meta payload.
            return RoutedReadResult(
                outcome="session_required",
                reason=decision.reason,
                diagnostics=diagnostics,
                meta=dict(decision.meta or {}),
            )
        if decision.status == "pending_confirmation":
            return RoutedReadResult(
                outcome="error",
                failure_class=_FC_UNEXPECTED_PENDING_ON_READ,
                diagnostics=diagnostics,
            )
        if decision.status != "allow":
            return RoutedReadResult(
                outcome="error",
                failure_class=_FC_ACCESS_DECISION_ERROR,
                diagnostics=diagnostics,
            )

        # Step 6: limits (fail-closed).
        try:
            limits = self._access_service.get_client_limits(client_id)
        except Exception:
            return RoutedReadResult(
                outcome="error",
                failure_class=_FC_LIMITS_UNAVAILABLE,
                diagnostics=diagnostics,
            )

        # Step 6b: resolve the boundary once at dispatch entry.
        # PathResolver replaces file_ops' internal validation; a
        # resolution failure here is a race (the per-client root moved
        # between check_access and dispatch) -> denied/race, the same shape
        # the old PathValidationError arm produced.
        resolved = resolve_path(decision.client_workspace_root, path)
        if isinstance(resolved, PathResolutionError):
            return RoutedReadResult(
                outcome="denied",
                reason=_R_PATH_VALIDATION_ERROR,
                diagnostics={**diagnostics, "race_after_access_check": True},
            )

        # Step 7: dispatch + map known file_ops exceptions.
        try:
            raw = self._dispatch_read(action, params, resolved, limits)
        except PathValidationError:
            return RoutedReadResult(
                outcome="denied",
                reason=_R_PATH_VALIDATION_ERROR,
                diagnostics={**diagnostics, "race_after_access_check": True},
            )
        except FileNotFoundError:
            return RoutedReadResult(
                outcome="denied",
                reason=_R_FILE_NOT_FOUND,
                diagnostics={**diagnostics, "race_after_access_check": True},
            )
        except NotADirectoryError:
            return RoutedReadResult(
                outcome="denied",
                reason=_R_NOT_A_DIRECTORY,
                diagnostics={**diagnostics, "race_after_access_check": True},
            )
        except IsADirectoryError:
            return RoutedReadResult(
                outcome="denied",
                reason=_R_IS_DIRECTORY,
                diagnostics={**diagnostics, "race_after_access_check": True},
            )
        except EditValidationError as e:
            # edit_dry_run only: validation feedback (not_found, multiple
            # matches per edit). Surfaced with structured details so the
            # caller can show per-edit errors without parsing strings.
            return RoutedReadResult(
                outcome="error",
                failure_class=_FC_EDIT_VALIDATION_FAILED,
                reason=str(e),
                diagnostics={**diagnostics, "edit_details": list(e.details)},
            )
        except ValueError as e:
            # edit_dry_run only: file too large / binary / not regular file.
            return RoutedReadResult(
                outcome="error",
                failure_class=_FC_EDIT_INVALID,
                reason=str(e),
                diagnostics=diagnostics,
            )
        except Exception:
            return RoutedReadResult(
                outcome="error",
                failure_class=_FC_OPERATION_FAILED,
                diagnostics=diagnostics,
            )

        # Step 8: normalize and return success.
        try:
            data = _normalize_read_result(raw)
        except TypeError:
            return RoutedReadResult(
                outcome="error",
                failure_class=_FC_OPERATION_FAILED,
                diagnostics=diagnostics,
            )

        return RoutedReadResult(
            outcome="success",
            data=data,
            diagnostics=diagnostics,
        )

    def _dispatch_read(
        self,
        action: str,
        params: ReadParams,
        resolved: ResolvedPath,
        limits: Any,
    ) -> Any:
        """Call the FileOperations method matching the action.

        Action/params compatibility is guaranteed by route_read step 1.
        read_multi is filtered out in step 2 and never reaches here.
        `resolved` is the boundary-resolved target built in route_read step
        6b; stateless file_ops consumes it instead of the raw path.
        """
        if action == "list":
            return self._file_ops.list_directory(resolved, limits)
        if action == "read":
            return self._file_ops.read_file(resolved, limits)
        if action == "read_preview":
            return self._file_ops.read_preview(
                resolved, params.lines, limits  # type: ignore[attr-defined]
            )
        if action == "read_tail":
            return self._file_ops.read_tail(
                resolved, params.lines, limits  # type: ignore[attr-defined]
            )
        if action == "read_range":
            return self._file_ops.read_range(
                resolved, params.start, params.end, limits  # type: ignore[attr-defined]
            )
        if action == "search_content":
            # file_ops.search_content signature:
            # (resolved, query, file_pattern, max_results, context_lines,
            #  max_file_size_bytes). ClientLimits carries max_lines/
            # max_bytes/allow_full_file -- nothing tunable for the
            # search byte ceiling, so the file_ops default (1MB) stands.
            return self._file_ops.search_content(
                resolved,
                params.query,  # type: ignore[attr-defined]
                params.file_pattern,  # type: ignore[attr-defined]
                params.max_results,  # type: ignore[attr-defined]
                params.context_lines,  # type: ignore[attr-defined]
            )
        if action == "tree":
            # file_ops.directory_tree signature:
            # (resolved, max_depth, max_entries, exclude_patterns). Use
            # exclude_patterns= kwarg to guard against future positional
            # reorders. max_entries left at its file_ops default (1000).
            # exclude_patterns is passed through verbatim: None lets
            # file_ops apply its default exclude list, () means "no
            # excludes" (explicit override).
            return self._file_ops.directory_tree(
                resolved,
                params.max_depth,  # type: ignore[attr-defined]
                exclude_patterns=(
                    list(params.exclude_patterns)  # type: ignore[attr-defined]
                    if params.exclude_patterns is not None  # type: ignore[attr-defined]
                    else None
                ),
            )
        if action == "edit_dry_run":
            # edit_file is pure: in-memory replace, no disk write.
            # limits unused (no read-byte/line limits for diff materialization).
            return self._file_ops.edit_file(
                resolved,
                list(params.edits),  # type: ignore[attr-defined]
            )
        # Should be unreachable -- step 1 + 2 in route_read filter all
        # other cases. Defense-in-depth.
        raise ValueError(f"unroutable read action: {action}")

    def route_write(
        self,
        client_id: str,
        action: str,
        params: WriteParams,
    ) -> RoutedWriteResult:
        # Step 1: validate action + params type (router-side structural check).
        spec = REGISTRY.get(action)
        expected_type = (
            spec.params_type
            if spec is not None and spec.category is ActionCategory.WRITE
            else None
        )
        if expected_type is None:
            return RoutedWriteResult(
                outcome="denied",
                reason=_R_UNKNOWN_ACTION,
            )
        if not isinstance(params, expected_type):
            return RoutedWriteResult(
                outcome="error",
                failure_class=_FC_ACTION_PARAM_MISMATCH,
            )

        # Edit is structurally a write action but with content_after
        # materialization. The dry_run variant routes via route_read as
        # edit_dry_run; the non-dry path goes through this handler.
        if action == "edit":
            return self._dispatch_edit(client_id, params)  # type: ignore[arg-type]

        # Step 2: extract path (all remaining actions have params.path).
        path = params.path  # type: ignore[attr-defined]

        # Step 3: access decision (fail-closed on any exception).
        try:
            decision = self._access_service.check_access(client_id, action, path)
        except Exception:
            return RoutedWriteResult(
                outcome="error",
                failure_class=_FC_S1_UNAVAILABLE,
            )

        diagnostics = _diagnostics_from_decision(decision)

        # Step 4: branch on decision.status.
        if decision.status == "denied":
            return RoutedWriteResult(
                outcome="denied",
                reason=decision.reason,
                diagnostics=diagnostics,
            )
        if decision.status == "session_required":
            # Defense in depth: writes never legitimately enter the session
            # gate (check_access write-path is binary: allow/pending).
            return RoutedWriteResult(
                outcome="error",
                failure_class=_FC_UNEXPECTED_SESSION_REQUIRED_ON_WRITE,
                diagnostics=diagnostics,
            )
        if decision.status == "allow":
            return self._dispatch_auto_approve_write(
                action, params, diagnostics,
            )
        if decision.status == "pending_confirmation":
            return self._dispatch_pending_write(
                client_id, action, params, diagnostics,
            )
        return RoutedWriteResult(
            outcome="error",
            failure_class=_FC_ACCESS_DECISION_ERROR,
            diagnostics=diagnostics,
        )

    def _dispatch_auto_approve_write(
        self,
        action: str,
        params: WriteParams,
        diagnostics: dict[str, Any],
    ) -> RoutedWriteResult:
        """Execute auto-approved write/append/delete via the shared WriteExecutor.

        Edit is filtered out in route_write; this helper handles the three
        non-edit actions. The executor owns resolve + mutate (P0+P2) and
        returns a typed reason_code; _core_error_to_routed_write maps it to
        the router vocabulary. A path_validation / file_not_found /
        is_directory here is a post-access race (check_access's pre-checks
        already cleared the target) -> denied/<reason>/race.

        Invariant -- target_pre_hash=None: auto-approved writes execute
        synchronously right after the access decision, so there is no
        approval/queue window and thus no target-drift to guard. If this path
        ever becomes async/queued/retried, the caller MUST supply a pre-hash
        (execute_from_content would then need a target_pre_hash argument).
        """
        # content-in-memory for write/append; delete carries none.
        content = (
            None if action == "delete"
            else params.content  # type: ignore[attr-defined]
        )
        core = self._write_executor.execute_from_content(
            action=action,
            path=params.path,  # type: ignore[attr-defined]
            current_client_root=diagnostics["client_workspace_root"],
            content=content,
        )
        if core.get("status") != "success":
            return self._core_error_to_routed_write(core, diagnostics)

        # Reshape the core success to the historical file_ops data shape so the
        # wire body stays byte-identical (BL-071 changes no response
        # vocabulary): write/append -> {status, path, bytes_written};
        # delete -> {path, bytes_deleted} (the core's status/action are dropped
        # for the wire). path is the canonical resolved.relative carried by the
        # core, never params.path.
        if action == "delete":
            data: dict[str, Any] = {
                "path": core["path"],
                "bytes_deleted": core["bytes_deleted"],
            }
        else:
            data = {
                "status": "success",
                "path": core["path"],
                "bytes_written": core["bytes_written"],
            }
        return RoutedWriteResult(
            outcome="success",
            data=data,
            diagnostics=diagnostics,
        )

    def _core_error_to_routed_write(
        self,
        core: dict[str, Any],
        diagnostics: dict[str, Any],
    ) -> RoutedWriteResult:
        """Map a WriteExecutor error result to RoutedWriteResult (concept 3.4).

        Shared by the plain auto-write and the edit auto-branch -- both consume
        the executor's typed reason_code (never substrings). path_validation /
        file_not_found / is_directory are post-access races ->
        denied/<reason>/race. operation_failed (and a defensive integrity
        failure_class, unreachable on the auto path since target_pre_hash=None)
        -> error/operation_failed.
        """
        reason_code = core.get("reason_code")
        race_diag = {**diagnostics, "race_after_access_check": True}
        if reason_code == "path_validation":
            return RoutedWriteResult(
                outcome="denied",
                reason=_R_PATH_VALIDATION_ERROR,
                diagnostics=race_diag,
            )
        if reason_code == "file_not_found":
            return RoutedWriteResult(
                outcome="denied",
                reason=_R_FILE_NOT_FOUND,
                diagnostics=race_diag,
            )
        if reason_code == "is_directory":
            return RoutedWriteResult(
                outcome="denied",
                reason=_R_IS_DIRECTORY,
                diagnostics=race_diag,
            )
        return RoutedWriteResult(
            outcome="error",
            failure_class=_FC_OPERATION_FAILED,
            diagnostics=diagnostics,
        )

    def _dispatch_pending_write(
        self,
        client_id: str,
        action: str,
        params: WriteParams,
        diagnostics: dict[str, Any],
    ) -> RoutedWriteResult:
        """Stage a pending write/append/delete request via ConfirmationHub.

        check_access already validated existence for append/delete and
        boundary for all three; the re-checks below are defense in depth
        against races between check_access and request creation. Polling
        is the adapter's concern; this method returns immediately after
        the Hub call.
        """
        path = params.path  # type: ignore[attr-defined]
        race_diag = {**diagnostics, "race_after_access_check": True}

        # P1: resolve path (boundary check at this moment).
        resolved = resolve_path(diagnostics["client_workspace_root"], path)
        if isinstance(resolved, PathResolutionError):
            return RoutedWriteResult(
                outcome="denied",
                reason=_R_PATH_VALIDATION_ERROR,
                diagnostics=race_diag,
            )
        target_abs = resolved.absolute

        target_exists = target_abs.exists()

        # P2: existence/type checks (defense in depth).
        if action in ("append", "delete") and not target_exists:
            return RoutedWriteResult(
                outcome="denied",
                reason=_R_FILE_NOT_FOUND,
                diagnostics=race_diag,
            )
        if action == "delete" and target_abs.is_dir():
            return RoutedWriteResult(
                outcome="denied",
                reason=_R_IS_DIRECTORY,
                diagnostics=race_diag,
            )

        # P3: target_pre_hash. write into a non-existent file legitimately
        # has no pre-hash; for append/delete (and write into an existing
        # file) we hash to let the hub detect target drift before exec.
        if action == "write" and not target_exists:
            pre_hash: Optional[str] = None
        else:
            try:
                pre_hash = self._file_ops.calculate_file_hash(target_abs)
            except Exception:
                return RoutedWriteResult(
                    outcome="error",
                    failure_class=_FC_HASH_UNAVAILABLE,
                    diagnostics=diagnostics,
                )

        # P4: stage the pending request with the hub.
        content = (
            params.content  # type: ignore[attr-defined]
            if action in ("write", "append")
            else None
        )
        try:
            request_id = self._confirmation_hub.create_request(
                client_id=client_id,
                action=action,
                path=path,
                content=content,
                target_pre_hash=pre_hash,
                # Request-time per-client root snapshot for the Hub
                # drift-gate. Authoritative value from check_access
                # (decision.client_workspace_root), carried via diagnostics.
                client_root_at_request=diagnostics["client_workspace_root"],
            )
        except Exception:
            return RoutedWriteResult(
                outcome="error",
                failure_class=_FC_HUB_UNAVAILABLE,
                diagnostics=diagnostics,
            )

        # Pending companion fields in meta: expires_in_minutes always;
        # target_pre_hash only for delete (write/append do not expose it
        # on the wire).
        meta: dict[str, Any] = {
            "expires_in_minutes": self._confirmation_hub.timeout_minutes,
        }
        if action == "delete":
            meta["target_pre_hash"] = pre_hash

        return RoutedWriteResult(
            outcome="pending_confirmation",
            request_id=request_id,
            diagnostics=diagnostics,
            meta=meta,
        )

    def _dispatch_edit(
        self,
        client_id: str,
        params: "EditParams",
    ) -> RoutedWriteResult:
        """Route an edit: materialize content_after, then auto-approve or pending.

        check_access → edit_file materializes content_after + diff (pure, no
        write) → allow writes content_after directly; pending stages a hub
        request. Edit-action semantics: the Hub sees action='edit' verbatim,
        and WriteExecutor maps 'edit' to a write of the materialized
        content_after.
        """
        path = params.path
        race_diag_base: dict[str, Any] = {}

        # 1. Access decision.
        try:
            decision = self._access_service.check_access(client_id, "edit", path)
        except Exception:
            return RoutedWriteResult(
                outcome="error",
                failure_class=_FC_S1_UNAVAILABLE,
            )

        diagnostics = _diagnostics_from_decision(decision)
        race_diag_base = {**diagnostics, "race_after_access_check": True}

        # 2. Status branching.
        if decision.status == "denied":
            return RoutedWriteResult(
                outcome="denied",
                reason=decision.reason,
                diagnostics=diagnostics,
            )
        if decision.status == "session_required":
            return RoutedWriteResult(
                outcome="error",
                failure_class=_FC_UNEXPECTED_SESSION_REQUIRED_ON_WRITE,
                diagnostics=diagnostics,
            )
        if decision.status not in ("allow", "pending_confirmation"):
            return RoutedWriteResult(
                outcome="error",
                failure_class=_FC_ACCESS_DECISION_ERROR,
                diagnostics=diagnostics,
            )

        # Resolve the boundary once; stateless file_ops below (edit_file /
        # write_file) and the pre-hash all consume it.
        resolved = resolve_path(diagnostics["client_workspace_root"], path)
        if isinstance(resolved, PathResolutionError):
            return RoutedWriteResult(
                outcome="denied",
                reason=_R_PATH_VALIDATION_ERROR,
                diagnostics=race_diag_base,
            )

        # 3. Materialize content_after (pure: no disk write).
        try:
            edit_result = self._file_ops.edit_file(resolved, list(params.edits))
        except EditValidationError as e:
            return RoutedWriteResult(
                outcome="error",
                failure_class=_FC_EDIT_VALIDATION_FAILED,
                reason=str(e),
                diagnostics={**diagnostics, "edit_details": list(e.details)},
            )
        except PathValidationError:
            return RoutedWriteResult(
                outcome="denied",
                reason=_R_PATH_VALIDATION_ERROR,
                diagnostics=race_diag_base,
            )
        except FileNotFoundError:
            return RoutedWriteResult(
                outcome="denied",
                reason=_R_FILE_NOT_FOUND,
                diagnostics=race_diag_base,
            )
        except ValueError as e:
            return RoutedWriteResult(
                outcome="error",
                failure_class=_FC_EDIT_INVALID,
                reason=str(e),
                diagnostics=diagnostics,
            )
        except Exception:
            return RoutedWriteResult(
                outcome="error",
                failure_class=_FC_OPERATION_FAILED,
                diagnostics=diagnostics,
            )

        content_after = edit_result["content_after"]

        # 4a. Allow: write content_after via the shared WriteExecutor.
        #     action="edit" is preserved as the requested action (the core
        #     maps edit->write internally); the success data keeps the edit
        #     shape (path/diff/edits_applied) from edit_result, not the core's
        #     bytes_written -- BL-071 changes no edit-auto wire. The core runs
        #     with target_pre_hash=None (synchronous post-access write, no
        #     drift window; see _dispatch_auto_approve_write).
        if decision.status == "allow":
            core = self._write_executor.execute_from_content(
                action="edit",
                path=path,
                current_client_root=diagnostics["client_workspace_root"],
                content=content_after,
            )
            if core.get("status") != "success":
                return self._core_error_to_routed_write(core, diagnostics)
            return RoutedWriteResult(
                outcome="success",
                data={
                    "path": edit_result["path"],
                    "diff": edit_result["diff"],
                    "edits_applied": edit_result["edits_applied"],
                },
                diagnostics=diagnostics,
            )

        # 4b. Pending: pre-hash + hub.create_request(action='edit').
        target_abs = resolved.absolute
        try:
            pre_hash = self._file_ops.calculate_file_hash(target_abs)
        except Exception:
            return RoutedWriteResult(
                outcome="error",
                failure_class=_FC_HASH_UNAVAILABLE,
                diagnostics=diagnostics,
            )
        try:
            request_id = self._confirmation_hub.create_request(
                client_id=client_id,
                action="edit",
                path=path,
                content=content_after,
                target_pre_hash=pre_hash,
                # Request-time per-client root snapshot (see
                # _dispatch_pending_write); authoritative via diagnostics.
                client_root_at_request=diagnostics["client_workspace_root"],
            )
        except Exception:
            return RoutedWriteResult(
                outcome="error",
                failure_class=_FC_HUB_UNAVAILABLE,
                diagnostics=diagnostics,
            )
        return RoutedWriteResult(
            outcome="pending_confirmation",
            request_id=request_id,
            data={
                "diff": edit_result["diff"],
                "edits_applied": edit_result["edits_applied"],
            },
            diagnostics=diagnostics,
            meta={
                "expires_in_minutes": self._confirmation_hub.timeout_minutes,
            },
        )


    # ====================================================================
    # Poll dispatch
    # ====================================================================
    #
    # route_poll is non-blocking and zero-state: it consults the existing
    # backing stores (session_request_store via AccessService, hub.get_request)
    # and maps their state to a RoutedPollResult. The 5s fast-path used by
    # the MCP-Adapter is implemented adapter-side (transport UX decision);
    # the router never sleeps. The HTTP adapter makes its own UX decision
    # and may not poll at all.

    _SESSION_ANCHOR_PREFIX = "session:"

    def route_poll(
        self,
        client_id: str,
        request_id: str,
    ) -> RoutedPollResult:
        """Poll the current status of a pending operation by request_id.

        Two anchor kinds dispatched by request_id prefix:

        * ``"session:<cid>"`` — read-session pending stored in
          ``session_request_store`` (PK=client_id; the synthetic prefix
          carries the cid since the store has no separate request_id
          column).
        * raw UUID — write-pending stored in ``ConfirmationHub``.

        Anti-IDOR contract: foreign-owner and unknown-request_id collapse
        to the same ``error/ownership_violation`` response, indistinguishable
        from outside. Owner-check runs first in both branches; only after
        ownership is confirmed is state revealed.

        ``access_poll`` (MCP wire) and the HTTP poll endpoint both flow
        into this method. Returns RoutedPollResult; the as_dict()
        serialization is the adapter's concern.
        """
        # Anchor dispatch.
        if request_id.startswith(self._SESSION_ANCHOR_PREFIX):
            return self._route_poll_session(client_id, request_id)
        return self._route_poll_hub(client_id, request_id)

    def _route_poll_session(
        self,
        client_id: str,
        request_id: str,
    ) -> RoutedPollResult:
        """Poll a read-session pending anchored by ``session:<cid>``.

        Owner-check is the cid embedded in the anchor versus the caller's
        client_id. AccessService.check_session_request_status() returns a
        plain dict with a ``status`` key (one of pending / approved /
        denied / rejected / expired) or ``None`` if no row was ever
        created for the client.

        Anti-IDOR: unknown-cid (no row) and foreign-cid (anchor cid !=
        caller) both collapse to ownership_violation. Owner-check first,
        then store lookup.
        """
        embedded_cid = request_id[len(self._SESSION_ANCHOR_PREFIX):]

        # Owner-check first (foreign anchor → indistinguishable from
        # unknown anchor).
        if embedded_cid != client_id:
            return RoutedPollResult(
                outcome="error",
                failure_class=_FC_OWNERSHIP_VIOLATION,
            )

        # AccessService boundary: thin wrapper over
        # session_request_store.check_request_status. Returns None when no
        # row exists for the client; treated as ownership_violation
        # (Anti-IDOR collapsing).
        try:
            status_info = self._access_service.check_session_request_status(
                client_id,
            )
        except Exception:
            return RoutedPollResult(
                outcome="error",
                failure_class=_FC_S1_UNAVAILABLE,
            )

        if status_info is None:
            return RoutedPollResult(
                outcome="error",
                failure_class=_FC_OWNERSHIP_VIOLATION,
            )

        # Map status_info to PollOutcome.
        status = status_info.get("status")
        if status == "pending":
            # Propagate requested_at/reason verbatim into meta so the
            # consumer can surface them. No defensive copy here — dict
            # is freshly constructed by the store.
            meta: dict[str, Any] = {}
            if "requested_at" in status_info:
                meta["requested_at"] = status_info["requested_at"]
            if "reason" in status_info:
                meta["reason"] = status_info["reason"]
            return RoutedPollResult(
                outcome="session_required",
                meta=meta,
            )
        if status == "approved":
            # Read-session is active. Consumer is expected to repeat the
            # original tool call (e.g. access_read_preview) — sessions
            # store no original params (entitlement token, not operation
            # cache). repeat_original_call=True is the explicit hint.
            meta = {"repeat_original_call": True}
            if "executed_at" in status_info:
                meta["approved_at"] = status_info["executed_at"]
            return RoutedPollResult(
                outcome="approved",
                meta=meta,
            )
        if status == "denied":
            return RoutedPollResult(
                outcome="denied",
            )
        if status == "rejected":
            return RoutedPollResult(
                outcome="rejected",
            )
        if status == "expired":
            return RoutedPollResult(
                outcome="expired",
            )

        # Unknown status — defensive (the store contract is closed but
        # tolerate drift). Reported as error/failure_class for triage.
        return RoutedPollResult(
            outcome="error",
            failure_class=_FC_OPERATION_FAILED,
        )

    def _route_poll_hub(
        self,
        client_id: str,
        request_id: str,
    ) -> RoutedPollResult:
        """Poll a write-pending anchored by Hub-UUID.

        Hub.get_request() returns an OperationResult. outcome="not_found"
        signals unknown id; otherwise current_status carries the DB truth
        (pending / approved / executed / rejected / expired / failed).

        Owner-check uses details["client_id"] (Hub returns it in details;
        see ConfirmationHub.get_request body). Anti-IDOR: unknown id and
        foreign owner collapse to ownership_violation.
        """
        try:
            op_result = self._confirmation_hub.get_request(request_id)
        except Exception:
            return RoutedPollResult(
                outcome="error",
                failure_class=_FC_HUB_UNAVAILABLE,
            )

        # Unknown id → ownership_violation (Anti-IDOR).
        if op_result.outcome == "not_found":
            return RoutedPollResult(
                outcome="error",
                failure_class=_FC_OWNERSHIP_VIOLATION,
            )

        # Owner-check via details. Hub puts client_id into details on
        # get_request (verified in confirmation_hub.py). Foreign owner
        # collapses to ownership_violation, same wire response as
        # unknown-id.
        owner = op_result.details.get("client_id") if op_result.details else None
        if owner != client_id:
            return RoutedPollResult(
                outcome="error",
                failure_class=_FC_OWNERSHIP_VIOLATION,
            )

        # Map current_status. Non-terminal (pending/approved) → consumer
        # should keep polling. Terminal → final outcome with payload.
        current = op_result.current_status
        if current in ("pending", "approved"):
            return RoutedPollResult(
                outcome="pending_confirmation",
            )
        if current == "executed":
            # Success path: surface the OperationResult as the data
            # payload so the consumer has the same shape it would have
            # gotten from the original route_write success path.
            return RoutedPollResult(
                outcome="success",
                data=op_result.as_dict(),
            )
        if current == "rejected":
            return RoutedPollResult(
                outcome="rejected",
                reason=op_result.reason,
            )
        if current == "expired":
            return RoutedPollResult(
                outcome="expired",
            )
        if current == "failed":
            return RoutedPollResult(
                outcome="error",
                failure_class=op_result.failure_class or _FC_OPERATION_FAILED,
                reason=op_result.reason,
            )

        # Unknown current_status — defensive fall-through.
        return RoutedPollResult(
            outcome="error",
            failure_class=_FC_OPERATION_FAILED,
        )
