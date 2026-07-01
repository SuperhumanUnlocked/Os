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
#   covers write/append/delete and edit. Result DTOs + vocabulary
#   live in routed_results.
# DocID: "bl058-op-router-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.FileService.Core"
#   - "Gepetto.EC.FileService.FileOps"
#   - "Gepetto.M2.Flow.ConfirmationHub"
# DependsOn:
#   - "Gepetto.M2.Flow.RoutedResults"
# ---

"""Operation Router.

route_read routes 6 read actions plus edit_dry_run end-to-end. route_write
routes write/append/delete via dispatch helpers and edit via a dedicated
helper that materializes content_after before branching on auto-approve
vs pending. The Hub receives action='edit' verbatim; the WriteExecutor
maps it to a write of the materialized content_after.
"""

from __future__ import annotations

from typing import Any, Optional, Protocol, cast

from Gepetto.EC.file_service import bounds
from Gepetto.EC.file_service.access_service import AccessService
from Gepetto.EC.file_service.file_ops import (
    EditValidationError,
    FileOperations,
    PathValidationError,
    effective_byte_cap,
)
from Gepetto.EC.file_service.path_resolver import (
    PathResolutionError,
    ResolvedPath,
    resolve as resolve_path,
)
from Gepetto.EC.file_service.write_executor import WriteExecutor
from Gepetto.EC.contracts.tool_failure_contract import (
    failure_class_for_denied_reason,
)
from Gepetto.M2.flow.action_registry import ActionCategory, REGISTRY
from Gepetto.M2.flow.confirmation_hub import ConfirmationHub
from Gepetto.M2.flow.operation_params import (
    EditDryRunParams,
    EditParams,
    ListParams,
    ReadFileParams,
    ReadParams,
    ReadPreviewParams,
    FindParams,
    ReadRangeParams,
    ReadTailParams,
    SearchContentParams,
    StatParams,
    TreeParams,
    WriteContentParams,
    WriteParams,
)
from Gepetto.M2.flow.routed_results import (
    RoutedPollResult,
    RoutedReadResult,
    RoutedWriteResult,
    _diagnostics_from_decision,
    _normalize_read_result,
    _FC_ACCESS_DECISION_ERROR,
    _FC_ACTION_PARAM_MISMATCH,
    _FC_EDIT_INVALID,
    _FC_EDIT_VALIDATION_FAILED,
    _FC_HASH_UNAVAILABLE,
    _FC_HUB_UNAVAILABLE,
    _FC_LIMITS_UNAVAILABLE,
    _FC_OPERATION_FAILED,
    _FC_OPERATOR_REJECTED,
    _FC_OWNERSHIP_VIOLATION,
    _FC_S1_UNAVAILABLE,
    _FC_UNEXPECTED_PENDING_ON_READ,
    _FC_UNEXPECTED_SESSION_REQUIRED_ON_WRITE,
    _FC_UNSUPPORTED_ACTION,
    _R_FILE_NOT_FOUND,
    _R_IS_DIRECTORY,
    _R_NOT_A_DIRECTORY,
    _R_PATH_VALIDATION_ERROR,
    _R_READ_MULTI_DEFERRED,
    _R_SESSION_REQUEST_DENIED,
    _R_UNKNOWN_ACTION,
)


# Router validates structurally (REGISTRY: action-whitelist + param-type),
# check_access validates policy. Unknown / miscategorized action -> denied
# without consulting check_access.


class _HasPath(Protocol):
    """Structural view for the universal `path` attribute.

    Routed read params (read_multi excluded in route_read step 2) and all
    write params carry `path`; the union base markers do not declare it.
    Used only to read path before the concrete type is known; variant
    attrs are narrowed by type instead.
    """

    path: str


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
        path = cast(_HasPath, params).path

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
            # decision.reason is either a mapped path/workspace resolver reason
            # or an identity/Gate-0a reason (unknown_client, ...); the latter is
            # unmapped -> failure_class stays None (BL-062 owns identity).
            return RoutedReadResult(
                outcome="denied",
                failure_class=failure_class_for_denied_reason(decision.reason),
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
                failure_class=failure_class_for_denied_reason(_R_PATH_VALIDATION_ERROR),
                reason=_R_PATH_VALIDATION_ERROR,
                diagnostics={**diagnostics, "race_after_access_check": True},
            )

        # Step 7: dispatch + map known file_ops exceptions.
        try:
            raw = self._dispatch_read(params, resolved, limits)
        except PathValidationError:
            return RoutedReadResult(
                outcome="denied",
                failure_class=failure_class_for_denied_reason(_R_PATH_VALIDATION_ERROR),
                reason=_R_PATH_VALIDATION_ERROR,
                diagnostics={**diagnostics, "race_after_access_check": True},
            )
        except FileNotFoundError:
            return RoutedReadResult(
                outcome="denied",
                failure_class=failure_class_for_denied_reason(_R_FILE_NOT_FOUND),
                reason=_R_FILE_NOT_FOUND,
                diagnostics={**diagnostics, "race_after_access_check": True},
            )
        except NotADirectoryError:
            return RoutedReadResult(
                outcome="denied",
                failure_class=failure_class_for_denied_reason(_R_NOT_A_DIRECTORY),
                reason=_R_NOT_A_DIRECTORY,
                diagnostics={**diagnostics, "race_after_access_check": True},
            )
        except IsADirectoryError:
            return RoutedReadResult(
                outcome="denied",
                failure_class=failure_class_for_denied_reason(_R_IS_DIRECTORY),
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

    def preflight_whole_read_multi(
        self,
        client_id: str,
        paths: list[str],
    ) -> dict[str, Any]:
        """Fail-fast pre-flight for a whole-file access_read_multi (BL-082 AP-4).

        Reads NO file content. Uses AP-2 stat (cheap O(1) metadata) to size each
        requested file, sums ``min(size, effective_per_file_cap)`` and compares
        to the system rail ``bounds.BATCH_BYTE_CEILING``. The adapter turns the
        verdict into an atomic whole-call rejection
        (routed_results.batch_preflight_body) when it does not fit, or proceeds
        to read each path whole.

        Verdict keys: fits (aggregate <= ceiling), files [{path, size_bytes,
        counted_bytes}], requested_bytes_total, batch_byte_ceiling. A
        missing/denied/non-file path contributes 0 bytes (it surfaces per-file
        in the read pass, not as a batch rejection).

        Gates on the byte ceiling ONLY -- matching single access_read, which
        never gated on ``allow_full_file`` (that flag is inert everywhere; the
        enforce-vs-retire decision is andocked to BL-062, AP-6).
        """
        ceiling = bounds.BATCH_BYTE_CEILING
        try:
            limits = self._access_service.get_client_limits(client_id)
        except Exception:
            limits = None

        # Unknown client -> per-file reads deny individually downstream; the
        # pre-flight just sizes against a default cap.
        cap = (
            effective_byte_cap(limits) if limits is not None
            else bounds.DEFAULT_BYTE_CEILING
        )
        files: list[dict[str, Any]] = []
        total = 0
        for p in paths:
            routed = self.route_read(client_id, "stat", StatParams(path=p))
            size = None
            if (
                routed.outcome == "success"
                and routed.data
                and routed.data.get("type") == "file"
            ):
                size = routed.data.get("size_bytes")
            counted = min(size, cap) if isinstance(size, int) else 0
            total += counted
            files.append(
                {"path": p, "size_bytes": size, "counted_bytes": counted}
            )

        return {
            "fits": total <= ceiling,
            "files": files,
            "requested_bytes_total": total,
            "batch_byte_ceiling": ceiling,
        }

    def _dispatch_read(
        self,
        params: ReadParams,
        resolved: ResolvedPath,
        limits: Any,
    ) -> Any:
        """Call the FileOperations method matching the params type.

        Type/params compatibility is guaranteed by route_read step 1
        (REGISTRY action->params_type + isinstance). read_multi is filtered
        out in step 2 and never reaches here. `resolved` is the
        boundary-resolved target built in route_read step 6b; stateless
        file_ops consumes it instead of the raw path. Dispatch keys on the
        concrete params type so attribute access is statically narrowed.
        """
        match params:
            case ListParams():
                return self._file_ops.list_directory(resolved, limits)
            case ReadFileParams():
                return self._file_ops.read_file(resolved, limits)
            case StatParams():
                # Metadata only: no content read, no volume budget -> no limits.
                # resolved is already realpath-canonicalized + jail-validated
                # (step 6b); stat touches only that canonical path.
                return self._file_ops.stat(resolved)
            case FindParams():
                # Name/glob walk: jailed by resolved + follow_symlinks=False;
                # scan/depth ceilings live in file_ops (bounds.py). No content
                # read -> no ClientLimits.
                return self._file_ops.find(
                    resolved, params.pattern, params.type, params.max_results
                )
            case ReadPreviewParams():
                return self._file_ops.read_preview(resolved, params.lines, limits)
            case ReadTailParams():
                return self._file_ops.read_tail(resolved, params.lines, limits)
            case ReadRangeParams():
                return self._file_ops.read_range(
                    resolved, params.start, params.end, limits
                )
            case SearchContentParams():
                # Search byte ceiling is not in ClientLimits -- file_ops
                # default (1MB) stands.
                return self._file_ops.search_content(
                    resolved,
                    params.query,
                    params.file_pattern,
                    params.max_results,
                    params.context_lines,
                )
            case TreeParams():
                # exclude_patterns kwarg: None = file_ops default excludes,
                # () = explicit "no excludes". max_entries at file_ops default.
                return self._file_ops.directory_tree(
                    resolved,
                    params.max_depth,
                    exclude_patterns=(
                        list(params.exclude_patterns)
                        if params.exclude_patterns is not None
                        else None
                    ),
                )
            case EditDryRunParams():
                # edit_file is pure: in-memory replace, no disk write.
                # limits unused (no read-byte/line limits for diff
                # materialization).
                return self._file_ops.edit_file(resolved, list(params.edits))
            case _:
                # Unreachable -- route_read step 1 + 2 filter all other
                # cases (incl. read_multi). Defense-in-depth.
                raise ValueError(
                    f"unroutable read params: {type(params).__name__}"
                )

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
        if isinstance(params, EditParams):
            return self._dispatch_edit(client_id, params)

        # Step 2: extract path (all remaining actions have params.path).
        path = cast(_HasPath, params).path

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
            params.content if isinstance(params, WriteContentParams) else None
        )
        core = self._write_executor.execute_from_content(
            action=action,
            path=cast(_HasPath, params).path,
            current_client_root=diagnostics["client_workspace_root"],
            content=content,
        )
        if core.get("status") != "success":
            return self._core_error_to_routed_write(core, diagnostics)

        # Reshape core success to the historical file_ops wire shape (kept
        # byte-identical): write/append -> {status, path, bytes_written};
        # delete -> {path, bytes_deleted}. path is the core's canonical
        # resolved.relative, never params.path.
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
        path = cast(_HasPath, params).path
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
            params.content if isinstance(params, WriteContentParams) else None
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
        #     action="edit" preserved (core maps edit->write internally); success
        #     data keeps the edit shape (path/diff/edits_applied), not the core's
        #     bytes_written. Core runs target_pre_hash=None (synchronous
        #     post-access write, no drift window; see _dispatch_auto_approve_write).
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


    # Poll dispatch. route_poll is non-blocking + zero-state: consults the
    # backing stores (session_request_store via AccessService, hub.get_request)
    # and maps to RoutedPollResult. The 5s fast-path is adapter-side
    # (transport UX); the router never sleeps.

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
        denied) or ``None`` if no row was ever created for the client.
        The session_requests store never writes rejected / expired for a
        read-session (SQLiteSessionRequestStore: deny -> denied, approve ->
        approved, upsert -> pending; expiry deletes the row -> None).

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
            # The operator refused the read-session request
            # (deny_session_request -> store.deny): a final human decision.
            # Carry reason + failure_class so the consumer learns WHY, not
            # just "denied" (the groundless-denied gap). The store keeps no
            # operator-supplied reason column (executed_requests logs only
            # result='denied'), so the reason token is static. outcome stays
            # "denied" (the store's own vocabulary); pairing it with the
            # reject-family failure_class mirrors _FC_OWNERSHIP_VIOLATION on
            # the error branch above (outcome and canonical class decoupled).
            return RoutedPollResult(
                outcome="denied",
                reason=_R_SESSION_REQUEST_DENIED,
                failure_class=_FC_OPERATOR_REJECTED,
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
