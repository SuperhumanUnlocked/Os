"""FileActionExecutor: the ``file_access`` cluster behind the EC execution seam.

Two phases (BL-165 D4):

``prepare(scope, params, action=...)`` establishes FACTS only -- per-client
root resolution, boundary, symlink leaf (move), target existence/type and the
move plan -- in exactly the order and with exactly the reason tokens of
``AccessService.check_access`` / ``check_move_access`` today (D0). It never
reads MK, never looks at sessions or write modes, and never touches approval
state; a refusal here is final and nothing may be recorded for it (P9).

``execute(prepared)`` performs the action through ``FileOperations`` (reads,
edit materialization) and ``WriteExecutor`` (every mutation, so the drift guard
stays one guard) with the arguments ``OperationRouter`` uses today. Approved
pending writes run through the same call with ``ApprovedWrite`` params.

Outcomes:
  success                    ExecutionResult(success, payload)
  typed domain refusal       ExecutionResult(refused, failure=FailureReason)
                             (stale_base, invalid_range, mixed_newlines, move
                             reasons); ``execute_detailed`` adds the producer's
                             message and raw core dict.
  anything else              FileActionFault(token) -- the router's own token
                             (path_validation_error, file_not_found,
                             not_a_directory, is_directory, target_gone,
                             edit_validation_failed, edit_invalid,
                             operation_failed); ``race`` marks a fault that
                             contradicts a fact ``prepare`` established.

``read_multi`` is not an action of this executor (PL ruling WO-3-C): it has no
FileOperations counterpart and no N-endpoint containment shape; the adapters
compose it from gated ``read`` / ``read_preview`` calls.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from os_organism.EC.contracts.capability_manifest import MANIFEST
from os_organism.EC.contracts.containment import (
    ContainmentEvidence,
    ContainmentReason,
    EndpointEvidence,
    EndpointRole,
    TargetKind,
)
from os_organism.EC.contracts.domains import fileops as _fileops
from os_organism.EC.contracts.execution import (
    Confinement,
    ExecutionResult,
    ExecutionScope,
    PreparationRefusal,
    PreparationResult,
    PreparedExecution,
)
from os_organism.EC.contracts.executor_registry import ExecutorRegistry

from . import path_resolver
from .file_ops import (
    ClientLimits,
    EditReasonError,
    EditValidationError,
    FileOperations,
    MoveReasonError,
    PathValidationError,
    plan_move,
)
from .write_executor import WriteExecutor

CLUSTER = "file_access"

#: Catalog actions of the cluster that this executor does not serve (ruling
#: WO-3-C): adapter-composed fan-outs with no single-call counterpart.
SPECIAL_ACTIONS: frozenset[str] = frozenset({"read_multi"})

#: Every action the catalog declares for ``file_access`` (EC truth).
CLUSTER_ACTIONS: frozenset[str] = frozenset(
    action
    for cap in MANIFEST.values()
    if cap.cluster == CLUSTER
    for action in cap.actions
)

FILE_ACTIONS: frozenset[str] = CLUSTER_ACTIONS - SPECIAL_ACTIONS

FILE_CONFINEMENT = Confinement(workspace_bound=True, timeout_s=None, kills_tree=False)

# check_access step 0.5, verbatim: which actions need an existing file /
# directory target, and which token each miss is reported with.
_FILE_TARGET_ACTIONS = frozenset({
    "read", "read_preview", "read_tail", "read_range", "edit_dry_run",
    "edit", "append", "delete",
})
_DIR_TARGET_ACTIONS = frozenset({"list", "tree", "search_content"})

_WRITE_ACTIONS = frozenset({"write", "append", "edit", "edit_range", "delete", "move"})
_MATERIALIZED = frozenset({"edit", "edit_range"})

# access_service._resolution_error_reason, as typed reasons. A missing or
# non-directory root is reported as workspace_root_invalid at access time (D0;
# ruling WO-3-C) -- workspace_root_not_found / _not_directory belong to the
# root-change validation, never to prepare.
_RESOLUTION_REASONS: dict[str, ContainmentReason] = {
    "outside_client_root": ContainmentReason.WORKSPACE_BOUNDARY_VIOLATION,
    "root_missing": ContainmentReason.WORKSPACE_ROOT_INVALID,
    "root_not_directory": ContainmentReason.WORKSPACE_ROOT_INVALID,
    "symlink_endpoint": ContainmentReason.SYMLINK_ENDPOINT,
    "invalid_path": ContainmentReason.INVALID_PATH,
}

# The leaf-name refusal check_move_access raises before resolving anything.
DESTINATION_NAMES_NO_FILE = "destination_path names no file"


class FileActionFault(Exception):
    """A non-success that is not a typed ``FailureReason``.

    ``token`` is the router's own word for it today; ``race`` is True when the
    fault contradicts a fact ``prepare`` established (the router's
    ``race_after_access_check`` marker); ``details`` are structured extras
    (e.g. ``edit_details``); ``core`` is the WriteExecutor dict when one exists.
    """

    def __init__(
        self,
        token: str,
        message: Optional[str] = None,
        *,
        race: bool = False,
        details: Optional[Mapping[str, Any]] = None,
        core: Optional[Mapping[str, Any]] = None,
        evidence: Optional[ContainmentEvidence] = None,
    ) -> None:
        super().__init__(message or token)
        self.token = token
        self.message = message
        self.race = race
        self.details = dict(details or {})
        self.core = dict(core) if core is not None else None
        # The containment facts established before the fault (a move whose
        # plan step failed after both endpoints were contained).
        self.evidence = evidence


@dataclass(frozen=True)
class ExecutionDetail:
    """``execute``'s result plus what the wire surfaces need beyond it: the
    producer's free-text message and the raw WriteExecutor dict (if any)."""

    result: ExecutionResult
    message: Optional[str] = None
    core: Optional[Mapping[str, Any]] = None


@dataclass(frozen=True, slots=True)
class ApprovedWrite:
    """Params of an approved pending write (write/append/edit/edit_range/
    delete): the content the operator approved and the drift token it was
    computed against. Executed exactly like ``WriteExecutor.execute_from_event``
    minus the payload file (the hub reads it)."""

    path: str
    content: Optional[str]
    expected_sha256: Optional[str] = None


def _target_kind(path: Path) -> TargetKind:
    if path.is_file():
        return TargetKind.FILE
    if path.is_dir():
        return TargetKind.DIRECTORY
    if not path.exists() and not path.is_symlink():
        return TargetKind.ABSENT
    return TargetKind.OTHER


def _contained(role: EndpointRole, requested: str, resolved: path_resolver.ResolvedPath) -> EndpointEvidence:
    return EndpointEvidence(
        role=role, requested_path=requested,
        resolved_path=str(resolved.absolute), relative_path=resolved.relative,
        target_kind=_target_kind(resolved.absolute),
    )


def _uncontained(
    role: EndpointRole,
    requested: str,
    reason: ContainmentReason,
    resolved: Optional[Path] = None,
    *,
    inside_root: bool = False,
) -> EndpointEvidence:
    """An uncontained endpoint. ``target_kind`` is observed only for a path
    already proven inside the root (a type refusal); a resolver refusal never
    stats where the path escaped to."""
    return EndpointEvidence(
        role=role, requested_path=requested,
        resolved_path=str(resolved) if resolved is not None else None,
        target_kind=(
            _target_kind(resolved) if inside_root and resolved is not None else None
        ),
        reason=reason,
    )


def legacy_reason_text(refusal: PreparationRefusal) -> str:
    """The exact reason string ``AccessService`` emits today for this refusal:
    ``<token>: <detail>`` for a containment refusal with resolver detail, the
    bare token otherwise (a move plan refusal's message travels separately)."""
    if refusal.reason is None:
        return refusal.failure.name  # type: ignore[union-attr]
    token = refusal.reason.value
    return f"{token}: {refusal.detail}" if refusal.detail else token


class FileActionExecutor:
    """``Executor`` for the ``file_access`` cluster (structural, see contracts)."""

    cluster = CLUSTER
    actions = FILE_ACTIONS
    confinement = FILE_CONFINEMENT

    def __init__(self, file_ops: FileOperations, write_executor: WriteExecutor) -> None:
        self._file_ops = file_ops
        self._write_executor = write_executor

    def __repr__(self) -> str:
        return f"FileActionExecutor({len(self.actions)} actions)"

    # ------------------------------------------------------------------
    # prepare: facts only
    # ------------------------------------------------------------------

    def prepare(
        self, scope: ExecutionScope, params: object, *, action: str
    ) -> PreparationResult:
        if action not in self.actions:
            raise ValueError(f"FileActionExecutor does not serve action {action!r}")
        if not isinstance(scope, ExecutionScope):
            raise ValueError("prepare needs an ExecutionScope")
        if action == "move":
            return self._prepare_move(scope, params)
        return self._prepare_single(scope, params, action)

    def _refuse_resolution(
        self,
        root: str,
        role: EndpointRole,
        requested: str,
        err: path_resolver.PathResolutionError,
        other: tuple[EndpointEvidence, ...] = (),
    ) -> PreparationRefusal:
        reason = _RESOLUTION_REASONS[err.code]
        if reason is ContainmentReason.WORKSPACE_ROOT_INVALID:
            return PreparationRefusal(
                evidence=ContainmentEvidence(client_root=root, endpoints=(), root_reason=reason),
                reason=reason, role=role, detail=err.detail,
            )
        endpoint = _uncontained(role, requested, reason, err.resolved)
        endpoints = (endpoint,) if role is EndpointRole.TARGET else self._pair(role, endpoint, other)
        return PreparationRefusal(
            evidence=ContainmentEvidence(client_root=root, endpoints=endpoints),
            reason=reason, role=role, detail=err.detail,
        )

    @staticmethod
    def _pair(
        role: EndpointRole, endpoint: EndpointEvidence, other: tuple[EndpointEvidence, ...]
    ) -> tuple[EndpointEvidence, ...]:
        (partner,) = other
        return (endpoint, partner) if role is EndpointRole.SOURCE else (partner, endpoint)

    def _prepare_single(
        self, scope: ExecutionScope, params: object, action: str
    ) -> PreparationResult:
        root = scope.workspace_root
        requested = getattr(params, "path")
        resolution = path_resolver.resolve(root, requested)
        if isinstance(resolution, path_resolver.PathResolutionError):
            return self._refuse_resolution(root, EndpointRole.TARGET, requested, resolution)

        absolute = resolution.absolute
        reason: Optional[ContainmentReason] = None
        if action in _FILE_TARGET_ACTIONS:
            if not absolute.exists():
                reason = ContainmentReason.FILE_NOT_FOUND
            elif not absolute.is_file():
                reason = ContainmentReason.NOT_A_FILE
        elif action in _DIR_TARGET_ACTIONS:
            if not absolute.exists():
                reason = ContainmentReason.PATH_NOT_FOUND
            elif not absolute.is_dir():
                reason = ContainmentReason.NOT_A_DIRECTORY
        if reason is not None:
            endpoint = _uncontained(
                EndpointRole.TARGET, requested, reason, absolute, inside_root=True)
            return PreparationRefusal(
                evidence=ContainmentEvidence(client_root=root, endpoints=(endpoint,)),
                reason=reason, role=EndpointRole.TARGET,
            )
        return PreparedExecution(
            client_id=scope.client_id, action=action, cluster=self.cluster,
            params=params,
            containment=ContainmentEvidence(
                client_root=root,
                endpoints=(_contained(EndpointRole.TARGET, requested, resolution),),
            ),
            scope=scope,
        )

    def _prepare_move(self, scope: ExecutionScope, params: object) -> PreparationResult:
        """check_move_access's fact order: leaf name, source resolve, destination
        resolve, source exists / is file, destination not a directory, plan."""
        root = scope.workspace_root
        source = getattr(params, "source_path")
        destination = getattr(params, "destination_path")
        overwrite = bool(getattr(params, "overwrite"))
        src_role, dst_role = EndpointRole.SOURCE, EndpointRole.DESTINATION

        src_res = path_resolver.resolve_move_endpoint(root, source)
        dst_res = path_resolver.resolve_move_endpoint(root, destination)

        def record(role, requested, res) -> EndpointEvidence:
            if isinstance(res, path_resolver.PathResolutionError):
                reason = _RESOLUTION_REASONS[res.code]
                if reason is ContainmentReason.WORKSPACE_ROOT_INVALID:
                    # Only reached for the PARTNER record of a refusal decided
                    # by the other endpoint (leaf-name refusal before any
                    # resolution, D0 order): a root fault has no endpoint
                    # reason, so the unresolved partner is recorded as
                    # invalid_path. The refusal's reason/role stay authoritative.
                    reason = ContainmentReason.INVALID_PATH
                return _uncontained(role, requested, reason, res.resolved)
            return _contained(role, requested, res)

        requested_leaf = Path(destination).name
        if not requested_leaf:
            leaf = _uncontained(dst_role, destination, ContainmentReason.INVALID_PATH)
            return PreparationRefusal(
                evidence=ContainmentEvidence(
                    client_root=root, endpoints=(record(src_role, source, src_res), leaf)),
                reason=ContainmentReason.INVALID_PATH, role=dst_role,
                detail=DESTINATION_NAMES_NO_FILE,
            )
        if isinstance(src_res, path_resolver.PathResolutionError):
            return self._refuse_resolution(
                root, src_role, source, src_res, (record(dst_role, destination, dst_res),))
        if isinstance(dst_res, path_resolver.PathResolutionError):
            return self._refuse_resolution(
                root, dst_role, destination, dst_res, (_contained(src_role, source, src_res),))

        src_ok = _contained(src_role, source, src_res)
        dst_ok = _contained(dst_role, destination, dst_res)
        src_abs, dst_abs = src_res.absolute, dst_res.absolute
        type_reason: Optional[tuple[EndpointRole, ContainmentReason]] = None
        if not src_abs.exists():
            type_reason = (src_role, ContainmentReason.FILE_NOT_FOUND)
        elif not src_abs.is_file():
            type_reason = (src_role, ContainmentReason.NOT_A_FILE)
        elif dst_abs.is_dir():
            type_reason = (dst_role, ContainmentReason.NOT_A_FILE)
        if type_reason is not None:
            role, reason = type_reason
            endpoints = (
                (_uncontained(src_role, source, reason, src_abs, inside_root=True), dst_ok)
                if role is src_role
                else (src_ok, _uncontained(
                    dst_role, destination, reason, dst_abs, inside_root=True))
            )
            return PreparationRefusal(
                evidence=ContainmentEvidence(client_root=root, endpoints=endpoints),
                reason=reason, role=role,
            )

        evidence = ContainmentEvidence(client_root=root, endpoints=(src_ok, dst_ok))
        try:
            plan = plan_move(src_res, dst_res, requested_leaf, overwrite)
        except MoveReasonError as refusal:
            return PreparationRefusal(
                evidence=evidence, failure=_fileops.failure_reason(refusal.reason),
                payload=dict(refusal.details), detail=str(refusal),
            )
        except OSError as e:
            # check_move_access answers a post-resolution stat failure with
            # the untyped `operation_failed` refusal; not a containment fact.
            raise FileActionFault(
                "operation_failed", str(e), details={"error": str(e)}, evidence=evidence,
            ) from e
        return PreparedExecution(
            client_id=scope.client_id, action="move", cluster=self.cluster,
            params=params, containment=evidence, scope=scope, artifact=plan,
        )

    # ------------------------------------------------------------------
    # execute
    # ------------------------------------------------------------------

    def execute(self, prepared: PreparedExecution) -> ExecutionResult:
        return self.execute_detailed(prepared).result

    def execute_detailed(self, prepared: PreparedExecution) -> ExecutionDetail:
        action = prepared.action
        if prepared.cluster != self.cluster or action not in self.actions:
            raise ValueError(f"FileActionExecutor cannot execute {prepared.cluster}/{action}")
        scope = prepared.scope
        if scope is None:
            raise ValueError("FileActionExecutor.execute needs the prepared scope")
        params = prepared.params
        root = scope.workspace_root
        if isinstance(params, ApprovedWrite):
            if action not in _WRITE_ACTIONS - {"move"}:
                raise ValueError(f"ApprovedWrite cannot execute {action!r}")
            return self._from_core(self._write_executor.execute_from_content(
                action=action, path=params.path, current_client_root=root,
                content=params.content, expected_sha256=params.expected_sha256,
            ))
        if action == "move":
            return self._execute_move(prepared, params, root)
        if action in _MATERIALIZED:
            return self._execute_materialized(prepared, params, root, scope)
        if action in ("write", "append", "delete"):
            content = getattr(params, "content", None) if action != "delete" else None
            return self._from_core(self._write_executor.execute_from_content(
                action=action, path=getattr(params, "path"),
                current_client_root=root, content=content,
            ))
        return self._execute_read(action, params, root, scope)

    @staticmethod
    def limits(scope: ExecutionScope) -> ClientLimits:
        return ClientLimits(max_lines=scope.max_lines, max_bytes=scope.max_bytes)

    def _resolve_or_fault(self, root: str, path: str) -> path_resolver.ResolvedPath:
        resolved = path_resolver.resolve(root, path)
        if isinstance(resolved, path_resolver.PathResolutionError):
            raise FileActionFault("path_validation_error", resolved.detail, race=True)
        return resolved

    def _execute_read(
        self, action: str, params: Any, root: str, scope: ExecutionScope
    ) -> ExecutionDetail:
        resolved = self._resolve_or_fault(root, params.path)
        limits = self.limits(scope)
        ops = self._file_ops
        try:
            if action == "list":
                raw = ops.list_directory(resolved, limits)
            elif action == "read":
                raw = ops.read_file(resolved, limits)
            elif action == "stat":
                raw = ops.stat(resolved)
            elif action == "find":
                raw = ops.find(resolved, params.pattern, params.type, params.max_results)
            elif action == "read_preview":
                raw = ops.read_preview(resolved, params.lines, limits)
            elif action == "read_tail":
                raw = ops.read_tail(resolved, params.lines, limits)
            elif action == "read_range":
                raw = ops.read_range(resolved, params.start, params.end, limits)
            elif action == "search_content":
                raw = ops.search_content(
                    resolved, params.query, params.file_pattern,
                    params.max_results, params.context_lines,
                )
            elif action == "tree":
                raw = ops.directory_tree(
                    resolved, params.max_depth,
                    exclude_patterns=(
                        list(params.exclude_patterns)
                        if params.exclude_patterns is not None else None
                    ),
                )
            elif action == "edit_dry_run":
                raw = _without_content(ops.edit_file(resolved, list(params.edits)))
            else:  # pragma: no cover - guarded by self.actions
                raise ValueError(f"unroutable read action {action!r}")
        except PathValidationError as e:
            raise FileActionFault("path_validation_error", str(e), race=True) from e
        except FileNotFoundError as e:
            raise FileActionFault("file_not_found", str(e), race=True) from e
        except NotADirectoryError as e:
            raise FileActionFault("not_a_directory", str(e), race=True) from e
        except IsADirectoryError as e:
            raise FileActionFault("is_directory", str(e), race=True) from e
        except EditValidationError as e:
            raise FileActionFault(
                "edit_validation_failed", str(e), details={"edit_details": list(e.details)}
            ) from e
        except ValueError as e:
            raise FileActionFault("edit_invalid", str(e)) from e
        except Exception as e:
            raise FileActionFault("operation_failed", str(e)) from e
        return ExecutionDetail(ExecutionResult(outcome="success", payload=_normalize(raw)))

    def materialize_edit(self, prepared: PreparedExecution) -> dict[str, Any]:
        """Compute an edit / edit_range without writing: the full file_ops
        result incl. ``content_after`` and ``source_sha256`` (what a pending
        request stages). Typed refusals raise ``EditReasonError``; the
        existence/type re-checks raise ``FileActionFault`` (race)."""
        params = prepared.params
        resolved = self._resolve_or_fault(prepared.scope.workspace_root, params.path)  # type: ignore[union-attr]
        target = resolved.absolute
        if not target.exists():
            raise FileActionFault("file_not_found", race=True)
        if target.is_dir():
            raise FileActionFault("is_directory", race=True)
        if prepared.action == "edit_range":
            return self._file_ops.edit_range(
                resolved, params.start, params.end, params.replacement,
                base_sha256=params.base_sha256,
            )
        return self._file_ops.edit_file(resolved, list(params.edits))

    def _execute_materialized(
        self, prepared: PreparedExecution, params: Any, root: str, scope: ExecutionScope
    ) -> ExecutionDetail:
        try:
            edit_result = self.materialize_edit(prepared)
        except EditReasonError as e:
            return _refused(e.reason, dict(e.details), str(e))
        except EditValidationError as e:
            raise FileActionFault(
                "edit_validation_failed", str(e), details={"edit_details": list(e.details)}
            ) from e
        except PathValidationError as e:
            raise FileActionFault("path_validation_error", str(e), race=True) from e
        except FileNotFoundError as e:
            raise FileActionFault("file_not_found", str(e), race=True) from e
        except FileActionFault:
            raise
        except ValueError as e:
            raise FileActionFault("edit_invalid", str(e)) from e
        except Exception as e:
            raise FileActionFault("operation_failed", str(e)) from e

        shaped = _without_content(edit_result)
        if getattr(params, "dry_run", False):
            return ExecutionDetail(ExecutionResult(
                outcome="success", payload={"dry_run": True, **shaped}))
        detail = self._from_core(self._write_executor.execute_from_content(
            action=prepared.action, path=params.path, current_client_root=root,
            content=edit_result["content_after"],
            expected_sha256=edit_result["source_sha256"],
        ))
        if not detail.result.ok:
            return detail
        return ExecutionDetail(
            ExecutionResult(outcome="success", payload=shaped), core=detail.core)

    def _execute_move(self, prepared: PreparedExecution, params: Any, root: str) -> ExecutionDetail:
        plan = prepared.artifact
        if plan is None:
            raise ValueError("a prepared move carries its plan (or approved state) as artifact")
        core = self._write_executor.execute_move(
            source_path=params.source_path,
            destination_path=params.destination_path,
            current_client_root=root,
            plan=plan,
            dry_run=bool(getattr(params, "dry_run", False)),
        )
        if core.get("status") == "success":
            return ExecutionDetail(
                ExecutionResult(outcome="success", payload=_success_payload(core)), core=core)
        token = core.get("reason_code")
        if token == "path_validation":
            raise FileActionFault(
                "path_validation_error", core.get("error"), race=True,
                details=core.get("details") or {}, core=core)
        if token in _fileops.FAILURE_REASON_NAMES:
            return _refused(token, _data_fields(token, core), core.get("error"), core)
        raise FileActionFault(
            token or "operation_failed", core.get("error"),
            details=core.get("details") or {}, core=core)

    def _from_core(self, core: Mapping[str, Any]) -> ExecutionDetail:
        """Map a single-path WriteExecutor dict (router's
        ``_core_error_to_routed_write`` vocabulary)."""
        if core.get("status") == "success":
            return ExecutionDetail(
                ExecutionResult(outcome="success", payload=_success_payload(core)), core=core)
        token = core.get("reason_code")
        message = core.get("reason") or core.get("error")
        if token in (_fileops.STALE_BASE.name, _fileops.MIXED_NEWLINES.name):
            return _refused(token, {}, message, core)
        race = token in ("target_gone", "path_validation", "file_not_found", "is_directory")
        fault_token = "path_validation_error" if token == "path_validation" else token
        raise FileActionFault(
            fault_token or "operation_failed", message, race=race,
            details=core.get("details") or {}, core=core)


def _without_content(result: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in result.items() if k != "content_after"}


def _normalize(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    to_dict = getattr(raw, "to_dict", None)
    if callable(to_dict):
        result = to_dict()
        if isinstance(result, dict):
            return result
    raise FileActionFault("operation_failed", f"unnormalizable result {type(raw).__name__}")


def _success_payload(core: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in core.items() if k != "status"}


def _data_fields(token: str, core: Mapping[str, Any]) -> dict[str, Any]:
    fields = _fileops.failure_reason(token).data_fields
    details = core.get("details") or {}
    return {f: details.get(f, core.get(f)) for f in fields}


def _refused(
    token: str,
    payload: Mapping[str, Any],
    message: Optional[str],
    core: Optional[Mapping[str, Any]] = None,
) -> ExecutionDetail:
    failure = _fileops.failure_reason(token)
    return ExecutionDetail(
        ExecutionResult(outcome="refused", payload=dict(payload) or None, failure=failure),
        message=message, core=core,
    )


def make_scope(
    client_id: str,
    workspace_root: str,
    *,
    max_lines: int = 0,
    max_bytes: int = 0,
    channel: str,
) -> ExecutionScope:
    """The ``ExecutionScope`` a caller (the M2 router) prepares and executes
    under -- built here so the caller needs no contracts import of its own."""
    return ExecutionScope(
        client_id=client_id, workspace_root=workspace_root,
        max_lines=max_lines, max_bytes=max_bytes, channel=channel,
    )


__all__ = [
    "ApprovedWrite", "CLUSTER", "CLUSTER_ACTIONS", "ExecutionDetail",
    "FILE_ACTIONS", "FileActionExecutor", "FileActionFault",
    "DESTINATION_NAMES_NO_FILE", "PreparationRefusal", "PreparedExecution",
    "SPECIAL_ACTIONS",
    "build_file_access_registry", "legacy_reason_text", "make_scope",
]


def build_file_access_registry(
    file_ops: FileOperations, write_executor: WriteExecutor
) -> ExecutorRegistry:
    """The composition-root population of the execution seam: one registry
    holding the ``FileActionExecutor`` for every ``file_access`` action it
    serves. Built per adapter process beside its ``AccessService``."""
    registry = ExecutorRegistry()
    registry.register(FileActionExecutor(file_ops, write_executor))
    return registry
