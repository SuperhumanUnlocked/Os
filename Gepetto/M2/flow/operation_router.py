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
#   covers write/append/delete, edit and the two-endpoint move. Result DTOs + vocabulary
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

Contract: the Hub receives action='edit' verbatim; the WriteExecutor
maps it to a write of the materialized content_after.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Optional, Protocol, cast

from Gepetto.EC.contracts.domains import fileops as _fileops
from Gepetto.EC.contracts.tool_failure_contract import (
    failure_class_for_denied_reason,
)
from Gepetto.EC.file_service import bounds
from Gepetto.EC.file_service.access_service import AccessService
from Gepetto.EC.file_service.file_ops import (
    EditReasonError,
    EditValidationError,
    FileOperations,
    PathValidationError,
    effective_byte_cap,
    truncate_to_bytes_safe,
)
from Gepetto.EC.file_service.path_resolver import (
    PathResolutionError,
    ResolvedPath,
)
from Gepetto.EC.file_service.path_resolver import (
    resolve as resolve_path,
)
from Gepetto.EC.file_service.write_executor import WriteExecutor
from Gepetto.M2.flow.action_registry import REGISTRY, ActionCategory
from Gepetto.M2.flow.confirmation_hub import ConfirmationHub
from Gepetto.M2.flow.operation_params import (
    EditDryRunParams,
    EditParams,
    EditRangeParams,
    FindParams,
    ListParams,
    MoveParams,
    ReadFileParams,
    ReadParams,
    ReadPreviewParams,
    ReadRangeParams,
    ReadTailParams,
    SearchContentParams,
    StatParams,
    TreeParams,
    WriteContentParams,
    WriteParams,
)
from Gepetto.M2.flow.routed_results import (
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
    RoutedPollResult,
    RoutedReadResult,
    RoutedWriteResult,
    _diagnostics_from_decision,
    _normalize_read_result,
)

# Router validates structurally (REGISTRY: action-whitelist + param-type),
# check_access validates policy. Unknown / miscategorized action -> denied
# without consulting check_access.


# --- canonical edit-result shaping (BL-084 AP-2) ----------------------------
#
# ONE shaper for every materialized-edit answer: edit and edit_range, AUTO,
# PENDING and dry-run alike. Before AP-2 each surface decided for itself what an
# edit result looked like -- the MCP dry-run passed file_ops' dict through
# whole (leaking content_after), HTTP hand-rebuilt a different subset, and the
# write paths used a third shape. Three shapes meant three places to forget a
# field and one place, the MCP dry-run, that shipped the entire post-edit file
# to a caller that had asked for a preview.
#
# The shaper is the seam because the Router is the only layer that sees all
# three dispositions. file_ops stays the canonical DIFF generator and is
# deliberately left unbounded: `diff_bytes` is the honest full length, and a
# generator that truncated itself could not report it.

# The operator preview ceiling. A pending approval screen is a judgement aid,
# not a file viewer: 4 KiB shows what an edit does, and bounds what one request
# can cost a browser rendering a list of them. The per-client byte cap applies
# on top -- min(), never max() -- so a tighter client budget still wins.
PREVIEW_MAX_BYTES = 4096


def _diff_cap(limits: Any) -> int:
    """Byte cap for a shaped diff.

    `effective_byte_cap` resolves a client's declared max_bytes, substituting
    bounds.DEFAULT_BYTE_CEILING (32 MiB) for the historical `0 = unlimited`.
    That ceiling is a SAFETY net, not a budget: it exists so no single diff can
    be unbounded, not to suggest 32 MiB is a reasonable answer. `limits is
    None` (unknown/unoccupied slot) takes the same ceiling rather than no cap.
    """
    return (
        effective_byte_cap(limits) if limits is not None
        else bounds.DEFAULT_BYTE_CEILING
    )


def project_preview(text: Optional[str], cap: int) -> tuple[Optional[str], bool]:
    """Project preview text to min(cap, PREVIEW_MAX_BYTES) -> (preview, truncated).

    Shares `truncate_to_bytes_safe` with the diff cap deliberately: one cut, one
    UTF-8 rule. The pre-AP-2 preview sliced `content[:200]` by CHARACTERS, which
    bounds nothing on a byte budget (200 emoji are 800 bytes) and could split a
    multibyte sequence; the shared primitive cuts on bytes and drops a partial
    sequence rather than emitting one.

    None text (a delete carries no payload) projects to (None, False).
    """
    if text is None:
        return None, False
    return truncate_to_bytes_safe(text, min(cap, PREVIEW_MAX_BYTES))


def shape_edit_result(edit_result: dict[str, Any], limits: Any) -> dict[str, Any]:
    """The one public shape of a materialized edit.

    Fields:
      path            the canonical relative path file_ops resolved.
      diff            the unified diff, cut to the client's byte cap.
      diff_truncated  True iff the cut dropped bytes. A truncated diff is NOT
                      guaranteed to be a parseable patch -- it is evidence for
                      a reader, and `diff_bytes` is how a consumer learns it is
                      looking at part of one.
      diff_bytes      UTF-8 byte length of the COMPLETE, untruncated diff, so
                      the number does not change when the cap does.
      source_sha256   the snapshot the edit was computed from.
      edits_applied / lines_replaced -- whichever verb produced this result.

    `content_after` is deliberately absent. It is execution material: the Hub
    stages it and the WriteExecutor writes it, and no caller of any channel
    needs the whole post-edit file to be told what an edit did. The diff is the
    answer; shipping the file alongside it was the AP-2 defect.
    """
    full_diff = edit_result["diff"]
    cap = _diff_cap(limits)
    diff, truncated = truncate_to_bytes_safe(full_diff, cap)

    data: dict[str, Any] = {
        "path": edit_result["path"],
        "diff": diff,
        "diff_truncated": truncated,
        "diff_bytes": len(full_diff.encode("utf-8")),
        "source_sha256": edit_result["source_sha256"],
    }
    if "edits_applied" in edit_result:
        data["edits_applied"] = edit_result["edits_applied"]
    if "lines_replaced" in edit_result:
        data["lines_replaced"] = edit_result["lines_replaced"]
    return data


# The stale-base token, bound by identity to the contract declaration so the
# router, file_ops and the WriteExecutor all answer target drift with the same
# word (BL-084 AP-1 M6).
_STALE_BASE = _fileops.STALE_BASE.name
_MIXED_NEWLINES = _fileops.MIXED_NEWLINES.name


def _fingerprint_tuple(fingerprint: Any) -> Optional[tuple[str, str, int, int]]:
    """An EC MoveFingerprint as the plain scalars the M2 stores carry.

    The conversion lives at the Router because the Router is the one layer
    allowed to see both sides: the Hub and the pending store are M2-only by
    rule, and a persisted row must not depend on the filesystem type that
    produced it.
    """
    if fingerprint is None:
        return None
    return (
        fingerprint.dev,
        fingerprint.ino,
        fingerprint.size,
        fingerprint.mtime_ns,
    )


def _move_success_data(
    core: dict[str, Any],
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    """The canonical Move success body: {source, destination, replaced, case_only}.

    Built by naming the four keys rather than passing the executor's dict
    through, so the executor's internal fields can never become wire contract
    by accident -- the mistake AP-2 removed from the edit surface.
    """
    data = {
        "source": core["source"],
        "destination": core["destination"],
        "replaced": core["replaced"],
        "case_only": core["case_only"],
    }
    return {"dry_run": True, **data} if dry_run else data


class _HasPath(Protocol):
    """Structural view for the universal `path` attribute.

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

        # read_multi deferred -> structured result, not exception.
        if action == "read_multi":
            return RoutedReadResult(
                outcome="error",
                failure_class=_FC_UNSUPPORTED_ACTION,
                reason=_R_READ_MULTI_DEFERRED,
            )

        # All remaining actions carry params.path.
        path = cast(_HasPath, params).path

        # Access decision: fail-closed on any exception.
        try:
            decision = self._access_service.check_access(client_id, action, path)
        except Exception:
            return RoutedReadResult(
                outcome="error",
                failure_class=_FC_S1_UNAVAILABLE,
            )

        diagnostics = _diagnostics_from_decision(decision)

        if decision.status == "denied":
            # Identity/Gate-0a reasons (unknown_client, ...) are unmapped ->
            # failure_class stays None (identity domain owns them).
            return RoutedReadResult(
                outcome="denied",
                failure_class=failure_class_for_denied_reason(decision.reason),
                reason=decision.reason,
                diagnostics=diagnostics,
            )
        if decision.status == "session_required":
            # Propagate AccessDecision.meta so the adapter can surface
            # request state (request_created, requested_at).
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

        # Limits: fail-closed.
        try:
            limits = self._access_service.get_client_limits(client_id)
        except Exception:
            return RoutedReadResult(
                outcome="error",
                failure_class=_FC_LIMITS_UNAVAILABLE,
                diagnostics=diagnostics,
            )

        # Resolve the boundary once at dispatch entry. A resolution failure
        # here is a race (per-client root moved between check_access and
        # dispatch) -> denied/race.
        resolved = resolve_path(decision.client_workspace_root, path)
        if isinstance(resolved, PathResolutionError):
            return RoutedReadResult(
                outcome="denied",
                failure_class=failure_class_for_denied_reason(_R_PATH_VALIDATION_ERROR),
                reason=_R_PATH_VALIDATION_ERROR,
                diagnostics={**diagnostics, "race_after_access_check": True},
            )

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
            # edit_dry_run only: structured per-edit details, no string parsing.
            return RoutedReadResult(
                outcome="error",
                failure_class=_FC_EDIT_VALIDATION_FAILED,
                reason=str(e),
                diagnostics={**diagnostics, "edit_details": list(e.details)},
            )
        except ValueError as e:
            # edit_dry_run only: too large / binary / not regular file.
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
        """Fail-fast pre-flight for a whole-file access_read_multi.

        Reads NO file content. Uses stat (cheap O(1) metadata) to size each
        requested file, sums ``min(size, effective_per_file_cap)`` and compares
        to the system rail ``bounds.BATCH_BYTE_CEILING``.

        Verdict keys: fits (aggregate <= ceiling), files [{path, size_bytes,
        counted_bytes}], requested_bytes_total, batch_byte_ceiling. A
        missing/denied/non-file path contributes 0 bytes (it surfaces per-file
        in the read pass, not as a batch rejection). Gates on the byte ceiling
        ONLY -- matching single access_read.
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

        Type/params compatibility is guaranteed by route_read (REGISTRY
        action->params_type + isinstance); read_multi is filtered out and
        never reaches here. `resolved` is the boundary-resolved target;
        stateless file_ops consumes it instead of the raw path.
        """
        match params:
            case ListParams():
                return self._file_ops.list_directory(resolved, limits)
            case ReadFileParams():
                return self._file_ops.read_file(resolved, limits)
            case StatParams():
                # Metadata only: no content read, no volume budget -> no limits.
                # resolved is already realpath-canonicalized + jail-validated.
                return self._file_ops.stat(resolved)
            case FindParams():
                # Jailed by resolved + follow_symlinks=False; scan/depth
                # ceilings live in file_ops. No content read -> no ClientLimits.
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
                # edit_file is pure (in-memory replace, no disk write). limits
                # ARE used -- not to materialize, but to cap the diff the
                # shaper hands back. Shaped HERE so the dry-run answer is the
                # same object the write paths produce; passing file_ops' dict
                # through untouched is what leaked content_after to MCP.
                return shape_edit_result(
                    self._file_ops.edit_file(resolved, list(params.edits)),
                    limits,
                )
            case _:
                # Unreachable -- route_read filters all other cases (incl.
                # read_multi). Defense-in-depth.
                raise ValueError(
                    f"unroutable read params: {type(params).__name__}"
                )

    def route_write(
        self,
        client_id: str,
        action: str,
        params: WriteParams,
    ) -> RoutedWriteResult:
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

        # The materialized-edit family (edit, edit_range) is structurally a
        # write but goes through content_after materialization first, so it
        # takes the shared dispatcher rather than the plain write path.
        # access_edit dry_run still routes via route_read as edit_dry_run;
        # edit_range carries its dry_run in-band (see EditRangeParams).
        if isinstance(params, (EditParams, EditRangeParams)):
            return self._dispatch_materialized_edit(client_id, action, params)

        # Move is intercepted HERE, above the cast, because it is the one write
        # shape with no `path` at all (BL-084/D3). Reaching the cast would not
        # merely fail -- it would ask a two-endpoint operation which of its two
        # paths is "the" path, and any answer to that is wrong.
        if isinstance(params, MoveParams):
            return self._dispatch_move(client_id, params)

        # All remaining actions carry params.path.
        path = cast(_HasPath, params).path

        # Access decision: fail-closed on any exception.
        try:
            decision = self._access_service.check_access(client_id, action, path)
        except Exception:
            return RoutedWriteResult(
                outcome="error",
                failure_class=_FC_S1_UNAVAILABLE,
            )

        diagnostics = _diagnostics_from_decision(decision)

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

        Edit is filtered out in route_write. The executor owns resolve +
        mutate and returns a typed reason_code; _core_error_to_routed_write
        maps it. A path_validation / file_not_found / is_directory here is a
        post-access race -> denied/<reason>/race.

        Invariant -- target_pre_hash=None: auto-approved writes execute
        synchronously right after the access decision, so there is no
        approval/queue window and thus no target-drift to guard. If this path
        ever becomes async/queued/retried, the caller MUST supply a pre-hash
        (execute_from_content would then need a target_pre_hash argument).
        """
        # write/append carry content; delete carries none.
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
        """Map a WriteExecutor error result to RoutedWriteResult.

        Shared by the plain auto-write and the edit auto-branch -- both consume
        the executor's typed reason_code (never substrings). path_validation /
        file_not_found / is_directory are post-access races ->
        denied/<reason>/race; everything else -> error/operation_failed.

        The executor's two INTEGRITY reason_codes are mapped explicitly, so the
        AUTO path keeps the distinction the executor drew instead of flattening
        it into operation_failed (BL-084 AP-1 M2):

          stale_base   the target drifted between materialization and write.
                       Its own registered token -- the same one file_ops'
                       edit_range answers a stale base with, so one word means
                       one thing whether the drift was caught before the edit
                       was computed or after.
          target_gone  the target vanished in that same window. A post-access
                       race like the three above, and reported as one:
                       denied/file_not_found with the race marker. That is a
                       registered token with accurate remediation, which a
                       `system.target_gone` fallback would not have been.
          mixed_newlines
                       an append onto a mixed-convention target. The same
                       token the edit paths answer with, kept on the auto
                       path instead of collapsed into operation_failed.
        """
        reason_code = core.get("reason_code")
        race_diag = {**diagnostics, "race_after_access_check": True}
        if reason_code == _STALE_BASE:
            return RoutedWriteResult(
                outcome="error",
                failure_class=_STALE_BASE,
                reason=core.get("error"),
                diagnostics=race_diag,
            )
        if reason_code == _MIXED_NEWLINES:
            return RoutedWriteResult(
                outcome="error",
                failure_class=_MIXED_NEWLINES,
                reason=core.get("reason") or core.get("error"),
                diagnostics=diagnostics,
            )
        if reason_code == "target_gone":
            return RoutedWriteResult(
                outcome="denied",
                reason=_R_FILE_NOT_FOUND,
                diagnostics=race_diag,
            )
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

        check_access already validated existence (append/delete) and boundary
        (all three); the re-checks below are defense in depth against races
        between check_access and request creation.
        """
        path = cast(_HasPath, params).path
        race_diag = {**diagnostics, "race_after_access_check": True}

        # P1: resolve path (boundary check now).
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

        # P3: target_pre_hash. write into a non-existent file has no pre-hash;
        # append/delete (and write into an existing file) hash so the hub can
        # detect target drift before exec.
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

        content = (
            params.content if isinstance(params, WriteContentParams) else None
        )
        # write/append have no diff to project, so the operator preview is a
        # projection of the content itself -- through the SAME primitive and
        # the same ceiling the edit preview uses. delete has no payload and
        # projects to None. The Hub slices nothing (BL-084 AP-2 F6.2).
        try:
            limits = self._access_service.get_client_limits(client_id)
        except Exception:
            return RoutedWriteResult(
                outcome="error",
                failure_class=_FC_LIMITS_UNAVAILABLE,
                diagnostics=diagnostics,
            )
        preview, preview_truncated = project_preview(content, _diff_cap(limits))
        try:
            request_id = self._confirmation_hub.create_request(
                client_id=client_id,
                action=action,
                path=path,
                content=content,
                target_pre_hash=pre_hash,
                preview=preview,
                # Stored beside the preview it describes. AP-2 computed this
                # and told only the requester, so the operator -- the one
                # deciding on the preview -- could be shown a cut projection
                # with nothing saying so.
                preview_truncated=preview_truncated,
                # Request-time per-client root snapshot for the Hub drift-gate;
                # authoritative value from check_access, via diagnostics.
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

    # --- governed Move dispatch --------------------------------------------
    #
    # Move does not reuse _dispatch_auto_approve_write / _dispatch_pending_write
    # and that is not duplication: those two are built around ONE path, one
    # payload and one content hash, and Move has two paths, no payload and a
    # pair of endpoint fingerprints. What it does share is the part that must
    # be shared -- the governance verdict comes from AccessService, the
    # mutation from the WriteExecutor, and the pending record from the Hub.

    @staticmethod
    def _move_diagnostics(decision: Any) -> dict[str, Any]:
        """The governance wrapper for a two-path decision.

        The wrapper has one path slot and six fields fixed by contract, so the
        SOURCE goes in `resolved_path` -- the endpoint every other write
        surface would have put there. The destination is deliberately NOT added
        as a seventh key: it would ride the FUNCTIONAL half of diagnostics and
        reach the model as an absolute path, while its own counterpart
        `resolved_path` is stripped as audit. The destination reaches callers
        where it belongs -- workspace-relative, in the success body.

        Built through the single producer rather than hand-assembled, so the
        enum-to-wire projection stays in its one chokepoint.
        """
        return _diagnostics_from_decision(SimpleNamespace(
            resolved_path=decision.resolved_source,
            client_workspace_root=decision.client_workspace_root,
            requested_path_kind=decision.requested_path_kind,
            approval_mode=decision.approval_mode,
            approval_outcome=decision.approval_outcome,
            client_id=decision.client_id,
        ))

    def _move_core_to_routed_write(
        self,
        core: dict[str, Any],
        diagnostics: dict[str, Any],
    ) -> RoutedWriteResult:
        """Map a Move executor failure to RoutedWriteResult, token intact.

        Deliberately NOT routed through _core_error_to_routed_write: that
        function's vocabulary is the single-path write family, and every Move
        refusal it did not know would collapse into `operation_failed` -- the
        one word that tells a caller nothing. Each declared Move reason
        (source_changed, destination_appeared, cross_device, symlink_endpoint,
        ...) already carries its own remediation and issue code from the
        contract, so it travels as the failure_class verbatim.

        `path_validation` is the exception and keeps the existing treatment: a
        boundary that no longer holds after the access decision is a race, and
        races are reported as denied/<reason> with the race marker, not as a
        new refusal the caller could act on.
        """
        race_diag = {**diagnostics, "race_after_access_check": True}
        if core.get("reason_code") == "path_validation":
            return RoutedWriteResult(
                outcome="denied",
                reason=_R_PATH_VALIDATION_ERROR,
                diagnostics={**race_diag, **(core.get("details") or {})},
            )
        return RoutedWriteResult(
            outcome="error",
            failure_class=core.get("reason_code") or _FC_OPERATION_FAILED,
            reason=core.get("error"),
            diagnostics={**diagnostics, **(core.get("details") or {})},
        )

    def _dispatch_move(
        self,
        client_id: str,
        params: MoveParams,
    ) -> RoutedWriteResult:
        """Route a governed Move: authorize both endpoints, then dry-run, auto or pending.

        The whole operation hangs off ONE call to `check_move_access`, which
        authorizes source and destination together against one resolved client
        and hands back the MovePlan -- both endpoints resolved, both
        fingerprinted, the destination's state recorded and the case-only
        verdict taken. Nothing here re-derives any of that: a second opinion
        about what the endpoints are is exactly the second policy path D3
        forbids.
        """
        try:
            decision = self._access_service.check_move_access(
                client_id,
                params.source_path,
                params.destination_path,
                params.overwrite,
            )
        except Exception:
            return RoutedWriteResult(
                outcome="error",
                failure_class=_FC_S1_UNAVAILABLE,
            )

        if decision.status == "denied":
            # The refusal's `details` (which endpoint) ride the functional half
            # of diagnostics, the same carrier invalid_range's line_count uses,
            # so both channels surface it without either renderer changing.
            return RoutedWriteResult(
                outcome="denied",
                reason=decision.reason,
                diagnostics={
                    **self._move_diagnostics(decision),
                    **(decision.details or {}),
                },
            )

        diagnostics = self._move_diagnostics(decision)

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

        plan = decision.plan
        root = decision.client_workspace_root

        # Dry run answers from the executor's own checks rather than from the
        # plan, so a preview reports the verdict the real call would reach --
        # including a drift that happened since the decision. It stops before
        # the primitive; nothing on disk moves.
        if params.dry_run:
            core = self._write_executor.execute_move(
                source_path=params.source_path,
                destination_path=params.destination_path,
                current_client_root=root,
                plan=plan,
                dry_run=True,
            )
            if core.get("status") != "success":
                return self._move_core_to_routed_write(core, diagnostics)
            return RoutedWriteResult(
                outcome="success",
                data=_move_success_data(core, dry_run=True),
                diagnostics=diagnostics,
            )

        if decision.status == "allow":
            core = self._write_executor.execute_move(
                source_path=params.source_path,
                destination_path=params.destination_path,
                current_client_root=root,
                plan=plan,
            )
            if core.get("status") != "success":
                return self._move_core_to_routed_write(core, diagnostics)
            return RoutedWriteResult(
                outcome="success",
                data=_move_success_data(core),
                diagnostics=diagnostics,
            )

        # Pending: one row, both endpoints, both fingerprints. The Hub stays
        # M2-only, so the EC fingerprint type is flattened to plain scalars
        # HERE -- the Router is the one layer that legitimately sees both.
        try:
            request_id = self._confirmation_hub.create_move_request(
                client_id,
                source_path=params.source_path,
                destination_path=params.destination_path,
                overwrite=plan.overwrite,
                destination_was_present=plan.destination_was_present,
                source_fingerprint=_fingerprint_tuple(plan.source_fingerprint),
                destination_fingerprint=_fingerprint_tuple(
                    plan.destination_fingerprint
                ),
                client_root_at_request=root,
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
            # What the operator is being asked to approve, in the requester's
            # own terms. `replaced` is intent here, not outcome: nothing has
            # been replaced yet, and the operator may still refuse.
            data={
                "source": params.source_path,
                "destination": params.destination_path,
                "replaced": plan.destination_was_present,
                "case_only": plan.case_only,
            },
            diagnostics=diagnostics,
            meta={
                "expires_in_minutes": self._confirmation_hub.timeout_minutes,
            },
        )

    # --- shared materialized-edit dispatch ---------------------------------
    #
    # `edit` and `edit_range` differ in ONE step: which file_ops call
    # materializes content_after. Everything around that step -- the access
    # decision, boundary resolution, the post-access race checks, the typed
    # refusal mapping, the dry-run return, the auto/pending fork and the
    # drift-guard token handed to each -- is identical, and was identical
    # before edit_range existed. Forking it per verb would have produced two
    # copies of the governance path that must stay in step forever, which is
    # the defect class this AP exists to remove, not add to.

    def _materialize_edit(
        self,
        params: WriteParams,
        resolved: ResolvedPath,
    ) -> dict[str, Any]:
        """The one step that differs per verb. Pure: no disk write."""
        if isinstance(params, EditRangeParams):
            return self._file_ops.edit_range(
                resolved,
                params.start,
                params.end,
                params.replacement,
                base_sha256=params.base_sha256,
            )
        return self._file_ops.edit_file(resolved, list(cast(EditParams, params).edits))


    def _dispatch_materialized_edit(
        self,
        client_id: str,
        action: str,
        params: WriteParams,
    ) -> RoutedWriteResult:
        """Route edit / edit_range: materialize, then dry-run, auto or pending.

        The materializers are pure (in-memory replace, no disk write) and
        return content_after + diff + source_sha256. source_sha256 identifies
        the exact bytes the edit was computed against, and is what both
        downstream paths guard on:

          AUTO     execute_from_content(expected_sha256=source_sha256)
          PENDING  Hub.create_request(target_pre_hash=source_sha256)

        so an edit is applied only to the bytes it was actually computed from,
        whether that happens microseconds or hours after materialization. The
        two paths hand the same token to the same check (M0/M3).
        """
        path = params.path

        try:
            decision = self._access_service.check_access(client_id, action, path)
        except Exception:
            return RoutedWriteResult(
                outcome="error",
                failure_class=_FC_S1_UNAVAILABLE,
            )

        diagnostics = _diagnostics_from_decision(decision)
        race_diag_base = {**diagnostics, "race_after_access_check": True}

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

        # Limits: fail-closed, exactly as route_read does. The write path had
        # no use for them before AP-2 (F3: the write primitives are
        # limits-free); it has one now, because the shaped diff is capped per
        # client and an unavailable budget must not silently become no budget.
        try:
            limits = self._access_service.get_client_limits(client_id)
        except Exception:
            return RoutedWriteResult(
                outcome="error",
                failure_class=_FC_LIMITS_UNAVAILABLE,
                diagnostics=diagnostics,
            )

        # Resolve the boundary once; the stateless file_ops materializer and
        # the executor's own resolve both consume this root.
        resolved = resolve_path(diagnostics["client_workspace_root"], path)
        if isinstance(resolved, PathResolutionError):
            return RoutedWriteResult(
                outcome="denied",
                reason=_R_PATH_VALIDATION_ERROR,
                diagnostics=race_diag_base,
            )

        # Existence/type, before materializing. check_access runs this same
        # check for `edit` from its own verb tuple, so for that verb this is
        # defense in depth against a post-decision race. For `edit_range` it is
        # the ONLY such check, and it is load-bearing: without it a directory
        # target reaches file_ops, raises a bare ValueError("Not a file") and
        # lands on edit_invalid -> path_validation_error, which tells the model
        # "the arguments did not validate" for what is really a wrong-type
        # path. That exact mis-mapping is the observed BL-123 AP-3/R3c defect;
        # it is not being reintroduced here for a new verb.
        target_abs = resolved.absolute
        if not target_abs.exists():
            return RoutedWriteResult(
                outcome="denied",
                reason=_R_FILE_NOT_FOUND,
                diagnostics=race_diag_base,
            )
        if target_abs.is_dir():
            return RoutedWriteResult(
                outcome="denied",
                reason=_R_IS_DIRECTORY,
                diagnostics=race_diag_base,
            )

        # Materialize content_after (pure: no disk write).
        try:
            edit_result = self._materialize_edit(params, resolved)
        except EditReasonError as e:
            # The typed refusals reach every channel under their OWN token
            # (stale_base / invalid_range / mixed_newlines), not folded into
            # edit_invalid. `details` is merged into diagnostics -- the
            # functional half, which filter_diagnostics keeps on the default
            # body -- so invalid_range's line_count arrives as a top-level
            # field on both MCP and HTTP without either renderer changing.
            # Same mechanism edit_details already uses.
            return RoutedWriteResult(
                outcome="error",
                failure_class=e.reason,
                reason=str(e),
                diagnostics={**diagnostics, **e.details},
            )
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
        source_sha256 = edit_result["source_sha256"]

        # Dry run: the materialization IS the answer. Returned after the access
        # decision and after the base check, so a preview can never describe an
        # edit the caller would not be allowed -- or able -- to apply.
        if getattr(params, "dry_run", False):
            return RoutedWriteResult(
                outcome="success",
                data={"dry_run": True, **shape_edit_result(edit_result, limits)},
                diagnostics=diagnostics,
            )

        if decision.status == "allow":
            core = self._write_executor.execute_from_content(
                action=action,
                path=path,
                current_client_root=diagnostics["client_workspace_root"],
                content=content_after,
                expected_sha256=source_sha256,
            )
            if core.get("status") != "success":
                return self._core_error_to_routed_write(core, diagnostics)
            return RoutedWriteResult(
                outcome="success",
                data=shape_edit_result(edit_result, limits),
                diagnostics=diagnostics,
            )

        # Pending: the Hub holds content_after and the base token together.
        #
        # The operator's preview is a projection of the SAME canonical diff the
        # requester is shown, not a prefix of the file being written. Before
        # AP-2 it was `content[:200]` -- the first 200 characters of the
        # post-edit file, which for an edit near the end of a file showed the
        # operator text the edit had not touched and never showed the change
        # they were approving.
        shaped = shape_edit_result(edit_result, limits)
        preview, preview_truncated = project_preview(
            edit_result["diff"], _diff_cap(limits)
        )
        try:
            request_id = self._confirmation_hub.create_request(
                client_id=client_id,
                action=action,
                path=path,
                content=content_after,
                target_pre_hash=source_sha256,
                preview=preview,
                preview_truncated=preview_truncated,
                # Request-time per-client root snapshot; see
                # _dispatch_pending_write.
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
            # preview_truncated rides the requester's pending answer because it
            # is a fact about what the OPERATOR will see, and the two cuts are
            # independent: a diff can sit under the client byte cap and still
            # be cut by the 4 KiB preview ceiling, so one flag cannot stand in
            # for the other.
            data={**shaped, "preview_truncated": preview_truncated},
            diagnostics=diagnostics,
            meta={
                "expires_in_minutes": self._confirmation_hub.timeout_minutes,
            },
        )


    # route_poll is non-blocking + zero-state: consults the backing stores
    # (session_request_store via AccessService, hub.get_request) and maps to
    # RoutedPollResult. The 5s fast-path is adapter-side; the router never sleeps.

    _SESSION_ANCHOR_PREFIX = "session:"

    def route_poll(
        self,
        client_id: str,
        request_id: str,
    ) -> RoutedPollResult:
        """Poll the current status of a pending operation by request_id.

        Two anchor kinds dispatched by request_id prefix:

        * ``"session:<cid>"`` — read-session pending in
          ``session_request_store`` (PK=client_id; the synthetic prefix
          carries the cid, the store has no request_id column).
        * raw UUID — write-pending stored in ``ConfirmationHub``.

        Anti-IDOR contract: foreign-owner and unknown-request_id collapse
        to the same ``error/ownership_violation`` response, indistinguishable
        from outside. Owner-check runs first; only after ownership is confirmed
        is state revealed.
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

        Owner-check is the anchor's embedded cid vs the caller's client_id.
        check_session_request_status() returns a dict with a ``status`` key
        (pending / approved / denied) or ``None`` if no row exists (the store
        never writes rejected / expired for a read-session; expiry deletes
        the row -> None).

        Anti-IDOR: unknown-cid (no row) and foreign-cid both collapse to
        ownership_violation. Owner-check first, then store lookup.
        """
        embedded_cid = request_id[len(self._SESSION_ANCHOR_PREFIX):]

        # Owner-check first (foreign anchor → indistinguishable from
        # unknown anchor).
        if embedded_cid != client_id:
            return RoutedPollResult(
                outcome="error",
                failure_class=_FC_OWNERSHIP_VIOLATION,
            )

        # Returns None when no row exists -> ownership_violation (Anti-IDOR
        # collapsing).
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

        status = status_info.get("status")
        if status == "pending":
            # Propagate requested_at/reason verbatim; no defensive copy
            # (store hands back a freshly constructed dict).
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
            # Operator refused the read-session request: a final human
            # decision. Carry reason + failure_class so the consumer learns WHY
            # (the groundless-denied gap); the reason token is static (store
            # keeps no operator-reason column). outcome stays "denied" while
            # the reject-family failure_class is decoupled from it.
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
        (pending / approved / executed / rejected / expired / failed). Owner-
        check uses details["client_id"]. Anti-IDOR: unknown id and foreign
        owner collapse to ownership_violation.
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

        # Owner-check via details["client_id"]. Foreign owner collapses to
        # ownership_violation, same wire response as unknown-id.
        owner = op_result.details.get("client_id") if op_result.details else None
        if owner != client_id:
            return RoutedPollResult(
                outcome="error",
                failure_class=_FC_OWNERSHIP_VIOLATION,
            )

        # Non-terminal (pending/approved) -> keep polling; terminal -> final.
        current = op_result.current_status
        if current in ("pending", "approved"):
            return RoutedPollResult(
                outcome="pending_confirmation",
            )
        if current == "executed":
            # Surface the OperationResult as data so the consumer gets the
            # same shape as the original route_write success path.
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
            # Coarse class stays domain/integrity on the hub record. A
            # specific FileOps token persisted as the reason is what the
            # poll wire must show, or the refusal degrades to the coarse
            # class or to operation_failed.
            failure_class = op_result.failure_class or _FC_OPERATION_FAILED
            if op_result.reason == _MIXED_NEWLINES:
                failure_class = _MIXED_NEWLINES
            return RoutedPollResult(
                outcome="error",
                failure_class=failure_class,
                reason=op_result.reason,
            )

        # Unknown current_status — defensive fall-through.
        return RoutedPollResult(
            outcome="error",
            failure_class=_FC_OPERATION_FAILED,
        )
