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
#   route_read implemented for 6 read actions + edit_dry_run
#   (AP-2, AP-3.3); route_write implemented for write/append/
#   delete (AP-3.2) and edit (AP-3.3).
# DocID: "bl058-op-router-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.FileService.Core"
#   - "Gepetto.EC.FileService.FileOps"
#   - "Gepetto.M2.Flow.ConfirmationHub"
# DependsOn: []
# ---

"""Operation Router (BL-058 AP-3.3).

route_read routes 6 read actions plus edit_dry_run end-to-end. route_write
routes write/append/delete via dispatch helpers and edit via a dedicated
helper that materializes content_after before branching on auto-approve
vs pending. The Hub receives action='edit' verbatim; the WriteExecutor
maps it to a write of the materialized content_after.

See workspace/BL-058_MCP_Adapter_Routing_Konsolidation.md (concept v2.0)
and the AP-3 concept artifact.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Optional

from Gepetto.EC.file_service.access_service import AccessDecision, AccessService
from Gepetto.EC.file_service.file_ops import (
    EditOperation,
    EditValidationError,
    FileOperations,
    PathValidationError,
)
from Gepetto.M2.flow.confirmation_hub import ConfirmationHub


# Outcome literals (router-public; provisional, may converge in BL-05Z).
# Distinct from OperationResult.outcome (Hub state) and
# AccessDecision.status (policy decision).

ReadOutcome = Literal["success", "denied", "session_required", "error"]
"""Router-public read outcome. No `pending_confirmation` -- confirmation
is write-only; route_read maps it to error/unexpected_pending_on_read."""

WriteOutcome = Literal["success", "denied", "pending_confirmation", "error"]
"""Router-public write outcome. `pending_confirmation` carries
Hub-issued request_id for adapter polling."""


# Failure-class vocabulary (module-private).
# Inline-Strings stayed in route_read's match arms during early drafts,
# but pinning them as constants protects against typo-drift across the
# growing test surface. BL-05Z may consolidate across modules.
_FC_ACTION_PARAM_MISMATCH = "action_param_mismatch"
_FC_UNSUPPORTED_ACTION = "unsupported_action"
_FC_S1_UNAVAILABLE = "s1_unavailable"
"""External failure class for any AccessService decision-path failure,
including in-process exceptions. Name reflects external-facing semantics
(per BL-058 concept Section 3), not transport state."""
_FC_UNEXPECTED_PENDING_ON_READ = "unexpected_pending_on_read"
_FC_UNEXPECTED_SESSION_REQUIRED_ON_WRITE = "unexpected_session_required_on_write"
_FC_ACCESS_DECISION_ERROR = "access_decision_error"
_FC_LIMITS_UNAVAILABLE = "limits_unavailable"
_FC_HASH_UNAVAILABLE = "hash_unavailable"
_FC_HUB_UNAVAILABLE = "hub_unavailable"
_FC_EDIT_VALIDATION_FAILED = "edit_validation_failed"
_FC_EDIT_INVALID = "edit_invalid"
_FC_OPERATION_FAILED = "operation_failed"


# Reason vocabulary (module-private; stable strings, not raw str(exc)).
_R_UNKNOWN_ACTION = "unknown_action"
_R_READ_MULTI_DEFERRED = "read_multi_deferred"
_R_PATH_VALIDATION_ERROR = "path_validation_error"
_R_FILE_NOT_FOUND = "file_not_found"
_R_NOT_A_DIRECTORY = "not_a_directory"
_R_IS_DIRECTORY = "is_directory"


# Param hierarchy (discriminated union).
# All params are frozen+slots; collection defaults use tuple, not list.


@dataclass(frozen=True, slots=True)
class OperationParams:
    """Discriminated-union base marker."""


@dataclass(frozen=True, slots=True)
class ReadParams(OperationParams):
    """Read-side marker."""


@dataclass(frozen=True, slots=True)
class WriteParams(OperationParams):
    """Write-side marker."""


@dataclass(frozen=True, slots=True)
class ListParams(ReadParams):
    path: str


@dataclass(frozen=True, slots=True)
class ReadPreviewParams(ReadParams):
    path: str
    lines: int = 80


@dataclass(frozen=True, slots=True)
class ReadTailParams(ReadParams):
    path: str
    lines: int = 80


@dataclass(frozen=True, slots=True)
class ReadRangeParams(ReadParams):
    path: str
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class SearchContentParams(ReadParams):
    path: str
    query: str
    file_pattern: str = "*"
    max_results: int = 20
    context_lines: int = 2


@dataclass(frozen=True, slots=True)
class ReadMultiParams(ReadParams):
    paths: tuple[str, ...]
    lines: int = 80


@dataclass(frozen=True, slots=True)
class TreeParams(ReadParams):
    path: str
    max_depth: int = 5
    # None => use file_ops default exclude list (__pycache__, .git, ...).
    # Empty tuple => explicit "no excludes". Distinct semantics; the
    # adapter is responsible for choosing between them based on whether
    # the caller passed exclude_patterns.
    exclude_patterns: Optional[tuple[str, ...]] = None


@dataclass(frozen=True, slots=True)
class WriteContentParams(WriteParams):
    """Params for `write` and `append`. Action string carries the mode."""
    path: str
    content: str


@dataclass(frozen=True, slots=True)
class EditDryRunParams(ReadParams):
    """Edit dry-run: computes content_after + diff without disk write.

    Routed via route_read because the operation is state-less from the
    target file's perspective (in-memory replace, no disk mutation).
    """
    path: str
    edits: tuple[EditOperation, ...]


@dataclass(frozen=True, slots=True)
class EditParams(WriteParams):
    path: str
    edits: tuple[EditOperation, ...]


@dataclass(frozen=True, slots=True)
class DeleteParams(WriteParams):
    path: str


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
    class for the data/diagnostics/meta contract. As of AP-5.1, `meta`
    carries pending-confirmation companion fields: `expires_in_minutes`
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


# Read-action -> expected ReadParams subclass.
# Doubles as router-known-action whitelist: actions not in this dict
# return RoutedReadResult(outcome="denied", reason="unknown_action")
# without consulting check_access (clean separation: router validates
# structurally, check_access validates policy).
# read_multi is intentionally listed (known to router) but caught as
# deferred in route_read step 2.
_READ_PARAM_TYPES: dict[str, type[ReadParams]] = {
    "list": ListParams,
    "read_preview": ReadPreviewParams,
    "read_tail": ReadTailParams,
    "read_range": ReadRangeParams,
    "search_content": SearchContentParams,
    "read_multi": ReadMultiParams,
    "tree": TreeParams,
    "edit_dry_run": EditDryRunParams,
}


# Write-action -> expected WriteParams subclass.
# Doubles as router-known-action whitelist: actions not in this dict
# return RoutedWriteResult(outcome="denied", reason="unknown_action")
# without consulting check_access (symmetric with _READ_PARAM_TYPES).
# `write` and `append` share WriteContentParams; the action string
# dispatches to the matching file_ops method.
_WRITE_PARAM_TYPES: dict[str, type[WriteParams]] = {
    "write": WriteContentParams,
    "append": WriteContentParams,
    "edit": EditParams,
    "delete": DeleteParams,
}


def _diagnostics_from_decision(decision: AccessDecision) -> dict[str, Any]:
    """Build adapter-consumable diagnostics dict from an AccessDecision.

    AccessDecision has no diagnostics_dict() helper (verified against
    access_service.py). This router-local builder is the fallback per
    AP-2 concept Section 3.4 -- AccessDecision itself stays untouched.

    Field set kept symmetric with http_common.diagnostics_dict so the
    router code-path and the HTTP success-path produce identical
    diagnostic surfaces. client_id is emitted only when present
    (not None), matching diagnostics_dict's is-not-None guard.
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

    Public API (Z1): only route_read + route_write. All future methods
    must be `_`-prefixed.

    AP-2: route_read fully implemented for 6 read actions. read_multi
    deferred via structured error result. AP-3: route_write.
    """

    def __init__(
        self,
        access_service: AccessService,
        file_ops: FileOperations,
        confirmation_hub: ConfirmationHub,
    ) -> None:
        self._access_service = access_service
        self._file_ops = file_ops
        self._confirmation_hub = confirmation_hub

    def route_read(
        self,
        client_id: str,
        action: str,
        params: ReadParams,
    ) -> RoutedReadResult:
        # Step 1: validate action + params type (router-side structural check).
        expected_type = _READ_PARAM_TYPES.get(action)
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

        # Step 7: dispatch + map known file_ops exceptions.
        try:
            raw = self._dispatch_read(action, params, limits)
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
        limits: Any,
    ) -> Any:
        """Call the FileOperations method matching the action.

        Action/params compatibility is guaranteed by route_read step 1.
        read_multi is filtered out in step 2 and never reaches here.
        """
        if action == "list":
            return self._file_ops.list_directory(params.path, limits)  # type: ignore[attr-defined]
        if action == "read_preview":
            return self._file_ops.read_preview(
                params.path, params.lines, limits  # type: ignore[attr-defined]
            )
        if action == "read_tail":
            return self._file_ops.read_tail(
                params.path, params.lines, limits  # type: ignore[attr-defined]
            )
        if action == "read_range":
            return self._file_ops.read_range(
                params.path, params.start, params.end, limits  # type: ignore[attr-defined]
            )
        if action == "search_content":
            # file_ops.search_content signature:
            # (query, path, file_pattern, max_results, context_lines,
            #  max_file_size_bytes). ClientLimits carries max_lines/
            # max_bytes/allow_full_file -- nothing tunable for the
            # search byte ceiling, so the file_ops default (1MB) stands.
            return self._file_ops.search_content(
                params.query,  # type: ignore[attr-defined]
                params.path,  # type: ignore[attr-defined]
                params.file_pattern,  # type: ignore[attr-defined]
                params.max_results,  # type: ignore[attr-defined]
                params.context_lines,  # type: ignore[attr-defined]
            )
        if action == "tree":
            # file_ops.directory_tree signature:
            # (path, max_depth, max_entries, exclude_patterns). Use
            # exclude_patterns= kwarg to guard against future positional
            # reorders. max_entries left at its file_ops default (1000).
            # exclude_patterns is passed through verbatim: None lets
            # file_ops apply its default exclude list, () means "no
            # excludes" (explicit override).
            return self._file_ops.directory_tree(
                params.path,  # type: ignore[attr-defined]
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
                params.path,  # type: ignore[attr-defined]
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
        expected_type = _WRITE_PARAM_TYPES.get(action)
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
        """Execute auto-approved write/append/delete via file_ops.

        Edit is filtered out in route_write; this helper handles the three
        AP-3.2 actions. Each branch maps known file_ops exceptions to
        stable router vocabulary; the path-validation/file-not-found/
        is-directory exceptions arrive as denied/<reason>/race because
        check_access's pre-checks already cleared the target. A miss here
        means the world changed between check_access and dispatch.
        """
        path = params.path  # type: ignore[attr-defined]
        race_diag = {**diagnostics, "race_after_access_check": True}

        try:
            if action == "write":
                raw = self._file_ops.write_file(
                    path, params.content,  # type: ignore[attr-defined]
                )
            elif action == "append":
                raw = self._file_ops.append_file(
                    path, params.content,  # type: ignore[attr-defined]
                )
            elif action == "delete":
                raw = self._file_ops.delete_file(path)
            else:
                # Unreachable: validated in route_write step 1 + edit-filter.
                return RoutedWriteResult(
                    outcome="error",
                    failure_class=_FC_OPERATION_FAILED,
                    diagnostics=diagnostics,
                )
        except PathValidationError:
            return RoutedWriteResult(
                outcome="denied",
                reason=_R_PATH_VALIDATION_ERROR,
                diagnostics=race_diag,
            )
        except FileNotFoundError:
            return RoutedWriteResult(
                outcome="denied",
                reason=_R_FILE_NOT_FOUND,
                diagnostics=race_diag,
            )
        except IsADirectoryError:
            return RoutedWriteResult(
                outcome="denied",
                reason=_R_IS_DIRECTORY,
                diagnostics=race_diag,
            )
        except Exception:
            return RoutedWriteResult(
                outcome="error",
                failure_class=_FC_OPERATION_FAILED,
                diagnostics=diagnostics,
            )

        return RoutedWriteResult(
            outcome="success",
            data=dict(raw) if isinstance(raw, dict) else None,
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

        # P1: re-resolve path (boundary check at this moment).
        try:
            target_abs = self._file_ops.validate_and_resolve_path(path)
        except PathValidationError:
            return RoutedWriteResult(
                outcome="denied",
                reason=_R_PATH_VALIDATION_ERROR,
                diagnostics=race_diag,
            )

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
            )
        except Exception:
            return RoutedWriteResult(
                outcome="error",
                failure_class=_FC_HUB_UNAVAILABLE,
                diagnostics=diagnostics,
            )

        # AP-5.1: pending companion fields in meta. expires_in_minutes
        # always; target_pre_hash only for delete (write/append do not
        # expose it on the wire historically).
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

        Structure:
        1. check_access (fail-closed on exception)
        2. branch on decision.status:
           - denied/session_required/other -> short-circuit
           - allow/pending -> continue
        3. file_ops.edit_file(...) -> result['content_after'] + diff
           known exceptions surface as denied/race or error/edit_*
        4. Allow: file_ops.write_file(path, content_after) -> success
           Pending: hub.create_request(action='edit', content=content_after,
                    target_pre_hash=...) -> pending_confirmation

        Edit-action semantics (BL-058 AP-3.3 / OQ-5): the Hub sees
        action='edit' verbatim. WriteExecutor maps 'edit' to a write of
        the materialized content_after.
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

        # 3. Materialize content_after (pure: no disk write).
        try:
            edit_result = self._file_ops.edit_file(path, list(params.edits))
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

        # 4a. Allow: write content_after directly.
        if decision.status == "allow":
            try:
                self._file_ops.write_file(path, content_after)
            except PathValidationError:
                return RoutedWriteResult(
                    outcome="denied",
                    reason=_R_PATH_VALIDATION_ERROR,
                    diagnostics=race_diag_base,
                )
            except Exception:
                return RoutedWriteResult(
                    outcome="error",
                    failure_class=_FC_OPERATION_FAILED,
                    diagnostics=diagnostics,
                )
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
        try:
            target_abs = self._file_ops.validate_and_resolve_path(path)
        except PathValidationError:
            return RoutedWriteResult(
                outcome="denied",
                reason=_R_PATH_VALIDATION_ERROR,
                diagnostics=race_diag_base,
            )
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

