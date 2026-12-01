"""Operation Router (BL-165 AP-3: the four-step capability route).

Every routed action: ``gate.precheck`` -> ``executor.prepare`` ->
``gate.authorize`` -> ``executor.execute`` (or the Hub stages a pending
record, approved through the gate again). The router decides nothing itself:
it renders the capability gate's and the executor's typed results into the
routed result shapes and tokens the adapters project.

``route_capability`` is the one entry the generated adapter callables use
(BL-165 AP-5). An action of the file vocabulary (``action_registry``) takes
its specialised file route; any other registered action takes the generic,
module-neutral route over the ``Executor`` protocol.

Contract: the Hub receives action='edit' verbatim; the WriteExecutor
maps it to a write of the materialized content_after.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Optional, Protocol, Union, cast

from Gepetto.EC.contracts.capability_manifest import MANIFEST
from Gepetto.EC.contracts.domains import fileops as _fileops
from Gepetto.EC.contracts.tool_failure_contract import (
    failure_class_for_denied_reason,
)
from Gepetto.EC.file_service import bounds
from Gepetto.EC.file_service.file_action_executor import (
    DESTINATION_NAMES_NO_FILE,
    ApprovedWrite,
    FileActionFault,
    PreparationRefusal,
    legacy_reason_text,
    make_scope,
)
from Gepetto.EC.file_service.file_ops import (
    ClientLimits,
    EditReasonError,
    EditValidationError,
    FileOperations,
    PathValidationError,
    effective_byte_cap,
    truncate_to_bytes_safe,
)
from Gepetto.M2.flow.action_registry import REGISTRY, ActionCategory
from Gepetto.M2.flow.confirmation_hub import ConfirmationHub
from Gepetto.M2.flow.operation_params import (
    EditParams,
    EditRangeParams,
    MoveParams,
    ReadParams,
    StatParams,
    WriteContentParams,
    WriteParams,
)
from Gepetto.M2.flow.routed_results import (
    _FC_ACTION_PARAM_MISMATCH,
    _FC_EDIT_INVALID,
    _FC_EDIT_VALIDATION_FAILED,
    _FC_HASH_UNAVAILABLE,
    _FC_HUB_UNAVAILABLE,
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
    RoutedCapabilityResult,
    RoutedPollResult,
    RoutedReadResult,
    RoutedWriteResult,
    governance_diagnostics,
)
from Gepetto.M2.policy.capability_gate import (
    MODE_AUTO,
    SESSION_ANCHOR_PREFIX,
    CapabilityDescriptor,
    CapabilityGate,
    GateDenial,
    GatePending,
    GateReason,
    Permit,
    PollRef,
    Precheck,
    SessionGrantRef,
    compose_capability_gate,
    descriptors_from_manifest,
    registry_action_kinds,
)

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


def _path_kind(path: str) -> str:
    """``requested_path_kind`` exactly as the access gate derived it."""
    try:
        return "absolute" if Path(path).is_absolute() else "relative"
    except Exception:
        return "relative"


def _endpoint(evidence: Any, role: str) -> Any:
    return next((e for e in evidence.endpoints if e.role.value == role), None)


# Containment reasons that are TARGET facts (existence / type), as opposed to
# resolver refusals. The two kinds render differently on the move surface.
_TYPE_REASONS = frozenset({"file_not_found", "not_a_file", "path_not_found", "not_a_directory"})

# FileActionFault tokens that report a post-containment race.
_RACE_DENIALS = frozenset({
    _R_PATH_VALIDATION_ERROR, _R_FILE_NOT_FOUND, _R_NOT_A_DIRECTORY, _R_IS_DIRECTORY,
})


def catalog_descriptors(
    manifest: Optional[Mapping[str, Any]] = None,
) -> dict[str, CapabilityDescriptor]:
    """M2's descriptor view of the EC catalog -- the same input `compose`
    hands the gate -- for a projection composed outside an AccessService:
    the M2 service's per-task Worker projection. ``manifest``
    defaults to the production one."""
    return descriptors_from_manifest(MANIFEST if manifest is None else manifest)


# Grant modes the generic route executes under: an approval wait
# (session / confirmation) has shape-specific state -- a read-session request,
# a staged Hub record -- that only the file routes know how to hold.
_GENERIC_MODES = frozenset({MODE_AUTO})

RoutedResult = Union[RoutedReadResult, RoutedWriteResult, RoutedCapabilityResult]


@dataclass(frozen=True)
class _Steps:
    """Steps 1-3 of the four-step route, unrendered.

    Terminal fields, at most one set: ``fault`` (a gate or containment call
    raised -> s1_unavailable), ``denial`` (step 1 refused), ``refusal`` (step 2
    refused; no approval state exists, P9). Otherwise ``prepared`` holds the
    contained execution and, once ``_decide`` ran, ``decision`` step 3's
    Permit / GatePending / GateDenial.
    """

    fault: bool = False
    pre: Optional[Precheck] = None
    denial: Optional[GateDenial] = None
    refusal: Any = None
    prepared: Any = None
    decision: Any = None


def _file_params(params_type: type, params: Any) -> Any:
    """Typed file params from an adapter's argument mapping (lists become the
    tuples the frozen params carry). Typed params pass through; a mapping the
    type does not accept is returned as is, so the file route answers it with
    its own ``action_param_mismatch``."""
    if not isinstance(params, Mapping):
        return params
    try:
        return params_type(**{
            name: tuple(value) if isinstance(value, list) else value
            for name, value in params.items()
        })
    except TypeError:
        return params


class OperationRouter:
    """Routing node for filesystem operations (BL-165 four-step).

    Every routed action runs the same four steps, in this order (P9 -- no
    approval state exists for a technically invalid call):

      1. ``gate.precheck``      identity + grant (M2 decides)
      2. ``executor.prepare``   containment facts (EC states facts)
      3. ``gate.authorize``     final authorization, revalidated (M2 decides)
      4. ``executor.execute``   the operation (EC acts) -- or the Hub stages a
                                pending record that is approved through
                                ``gate.authorize`` again before it executes.

    There is no other decision path: the router renders the gate's and the
    executor's typed results into today's routed result shapes and tokens.
    Steps 1-3 are one primitive (``_contain`` / ``_decide``) shared by the
    file routes and the generic route; Move and the read_multi batch keep
    their own sequence (two-path precheck, one decision per batch).

    Public API: ``route_capability`` (the generated adapters' entry) /
    ``route_read`` / ``route_write`` / ``route_poll`` / ``route_read_multi``
    / ``preflight_whole_read_multi`` plus ``serves`` and the gate re-entries
    the adapters need (``identity``, ``authorize_session_grant``,
    ``authorize_poll``).
    """

    def __init__(
        self,
        *,
        gate: CapabilityGate,
        executor_registry: Any,
        confirmation_hub: ConfirmationHub,
        session_request_store: Any,
        channel: str,
    ) -> None:
        if executor_registry is None:
            raise ValueError("OperationRouter needs the populated executor registry")
        self._gate = gate
        self._registry = executor_registry
        self._confirmation_hub = confirmation_hub
        self._session_requests = session_request_store
        self._channel = channel
        # The route each action takes through route_capability: the file
        # vocabulary keeps its specialised routes; any other action falls to
        # the generic one.
        self._forms: dict[str, Callable[[str, str, Any], RoutedResult]] = {
            action: self._route_file for action in REGISTRY
        }

    @classmethod
    def compose(
        cls,
        access_service: Any,
        *,
        channel: str,
        manifest: Optional[Mapping[str, Any]] = None,
        action_kinds: Optional[Mapping[str, Mapping[str, str]]] = None,
        extra_action_kinds: Optional[Mapping[str, Mapping[str, str]]] = None,
    ) -> "OperationRouter":
        """The composition root's one call: build the capability gate over the
        AccessService's MK store and approval stores (one AC7 diagnostic),
        bind it to the Hub (approvals re-enter it), and hold the AccessService's
        populated executor registry. ``manifest`` / ``action_kinds`` default
        to the production catalog and its derived kind map.
        ``extra_action_kinds`` adds the kind maps of clusters whose actions
        route outside the file vocabulary (a composition that also registers
        their executor, e.g. ``observer_control`` in the HTTP composition);
        the other clusters keep their derived kinds."""
        if extra_action_kinds:
            base = (
                registry_action_kinds(
                    descriptors_from_manifest(MANIFEST if manifest is None else manifest)
                )
                if action_kinds is None
                else action_kinds
            )
            action_kinds = {**base, **extra_action_kinds}
        gate = compose_capability_gate(
            store=access_service.mk_store,
            session_store=access_service.session_store,
            session_request_store=access_service.session_request_store,
            pending_store=access_service.confirmation_hub.store,
            manifest=MANIFEST if manifest is None else manifest,
            session_manager=access_service.session_manager,
            action_kinds=action_kinds,
        )
        access_service.confirmation_hub.bind_gate(gate)
        return cls(
            gate=gate,
            executor_registry=access_service.executor_registry,
            confirmation_hub=access_service.confirmation_hub,
            session_request_store=access_service.session_request_store,
            channel=channel,
        )

    @property
    def gate(self) -> CapabilityGate:
        return self._gate

    # -- gate re-entries for the adapters ----------------------------------

    def identity(self, client_id: str) -> Any:
        """The client snapshot of an existing, occupied slot, or a GateDenial."""
        return self._gate.identity(client_id)

    def authorize_session_grant(self, client_id: str) -> Any:
        """Operator approval of a read-session request re-enters the gate."""
        return self._gate.authorize(SessionGrantRef(client_id))

    def grant_vocabulary(self) -> dict[str, Any]:
        """The declared clusters/kinds and grant modes (ops grant surface)."""
        return self._gate.grant_vocabulary()

    def system_policy(self) -> dict[str, Any]:
        """The gate's system policy, read only (BL-194 B0-3; ops grant
        surface): ``available`` (the MK declaration was readable),
        ``reason`` (the failed check when it was not, the text the gate logs
        at composition; ``None`` otherwise) and ``permissions``, one entry
        per system-managed cluster in cluster order: ``cluster``,
        ``holder``, ``channel`` and ``kinds`` (``{kind: mode}`` in kind
        order), exactly as the gate holds them. Fail closed: with the
        declaration unreadable no permission is listed as effective. Reads
        the gate's state only -- no store read, no decision."""
        grants = self._gate.projection.system_grants
        if grants is None:
            return {"available": False, "reason": self._gate.system_policy_reason,
                    "permissions": []}
        return {
            "available": True,
            "reason": None,
            "permissions": [
                {
                    "cluster": cluster,
                    "holder": grant.holder,
                    "channel": grant.channel,
                    "kinds": {kind: grant.kinds[kind] for kind in sorted(grant.kinds)},
                }
                for cluster, grant in sorted(grants.items())
            ],
        }

    def authorize_poll(self, client_id: str, request_id: str) -> Any:
        """A poll of a pending request re-enters the gate (ownership + the
        originating action's current grant)."""
        return self._gate.authorize(PollRef(client_id, request_id))

    # -- shared steps -----------------------------------------------------

    def serves(self, action: str) -> bool:
        """Whether an executor is registered for ``action``."""
        return action in self._registry.actions()

    def _executor(self, action: str) -> Any:
        return self._registry.get(action)

    @staticmethod
    def _denial_diag(denial: GateDenial) -> dict[str, Any]:
        """Diagnostics of a refusal decided before any path was resolved."""
        return governance_diagnostics(
            client_id=denial.client_id,
            approval_mode=denial.approval_mode,
            approval_outcome=denial.approval_outcome,
        )

    @staticmethod
    def _diag(
        pre: Precheck,
        decision: Any,
        *,
        resolved: Optional[str],
        path: str,
    ) -> dict[str, Any]:
        """Diagnostics once the target resolved: the gate's approval axis plus
        the containment facts (the client root as MK holds it)."""
        return governance_diagnostics(
            client_id=pre.client_id,
            approval_mode=decision.approval_mode,
            approval_outcome=decision.approval_outcome,
            resolved_path=resolved,
            client_workspace_root=pre.workspace_root,
            requested_path_kind=_path_kind(path),
        )

    def _prepare(
        self, pre: Precheck, action: str, params: Any, channel: Optional[str] = None
    ) -> Any:
        scope = make_scope(pre.client_id, pre.workspace_root, channel=channel or self._channel)
        return self._executor(action).prepare(scope, params, action=action)

    @staticmethod
    def _refusal_diag(pre: Precheck, refusal: Any, path: str) -> dict[str, Any]:
        endpoint = _endpoint(refusal.evidence, "target")
        return governance_diagnostics(
            client_id=pre.client_id,
            approval_mode="none",
            approval_outcome="denied",
            resolved_path=endpoint.resolved_path if endpoint is not None else None,
            client_workspace_root=pre.workspace_root,
            requested_path_kind=_path_kind(path),
        )

    def _with_limits(self, prepared: Any, decision: Any, channel: Optional[str] = None) -> Any:
        """The prepared execution under the limits the gate just read."""
        return replace(prepared, scope=make_scope(
            prepared.client_id, decision.workspace_root,
            max_lines=decision.max_lines, max_bytes=decision.max_bytes,
            channel=channel or self._channel,
        ))

    @staticmethod
    def _limits(decision: Any) -> ClientLimits:
        return ClientLimits(max_lines=decision.max_lines, max_bytes=decision.max_bytes)

    def _contain(
        self, client_id: str, action: str, params: Any, channel: Optional[str] = None
    ) -> _Steps:
        """Steps 1-2: precheck, then (only if allowed) containment. ``channel``
        defaults to the router's composed one."""
        channel = channel or self._channel
        try:
            pre = self._gate.precheck(client_id, action, channel=channel)
            if isinstance(pre, GateDenial):
                return _Steps(denial=pre)
            prepared = self._prepare(pre, action, params, channel)
        except Exception:
            return _Steps(fault=True)
        if isinstance(prepared, PreparationRefusal):
            return _Steps(pre=pre, refusal=prepared)
        return _Steps(pre=pre, prepared=prepared)

    def _decide(self, steps: _Steps) -> _Steps:
        """Step 3: the final authorization of a contained call."""
        try:
            decision = self._gate.authorize(steps.pre)
        except Exception:
            return _Steps(fault=True)
        return replace(steps, decision=decision)

    def _steps(self, client_id: str, action: str, params: Any) -> _Steps:
        """Steps 1-3; step 3 runs only for a contained call."""
        steps = self._contain(client_id, action, params)
        return self._decide(steps) if steps.prepared is not None else steps

    # -- the generated adapters' entry ------------------------------------

    def route_capability(
        self, client_id: str, action: str, params: Any, channel: str
    ) -> RoutedResult:
        """Route one capability call (BL-165 D4/E4).

        ``params`` is the adapter's validated argument mapping (or typed
        params); ``channel`` the caller's surface. A file action answers in
        its file route's shape, under the router's composed channel exactly
        as ``route_read`` / ``route_write`` do; any other action takes the
        generic route -- precheck and scope stamped with ``channel`` -- and
        answers a ``RoutedCapabilityResult``.
        """
        form = self._forms.get(action)
        if form is not None:
            return form(client_id, action, params)
        return self._route_generic(client_id, action, params, channel)

    def _route_file(self, client_id: str, action: str, params: Any) -> RoutedResult:
        spec = REGISTRY[action]
        typed = _file_params(spec.params_type, params)
        if spec.category is ActionCategory.READ:
            return self.route_read(client_id, action, typed)
        return self.route_write(client_id, action, typed)

    @staticmethod
    def _generic_diag(pre: Precheck, approval_mode: str, approval_outcome: str) -> dict[str, Any]:
        return governance_diagnostics(
            client_id=pre.client_id,
            approval_mode=approval_mode,
            approval_outcome=approval_outcome,
            client_workspace_root=pre.workspace_root,
        )

    def _route_generic(
        self, client_id: str, action: str, params: Any, channel: str
    ) -> RoutedCapabilityResult:
        """The module-neutral four steps over the ``Executor`` protocol:
        precheck -> prepare -> authorize -> execute, the ``ExecutionResult``
        carried verbatim. Only an ``auto`` grant executes here (F165-06): any
        other mode is refused before ``authorize`` could open an approval
        wait this route has no state for."""
        steps = self._contain(client_id, action, params, channel)
        if steps.fault:
            return RoutedCapabilityResult(outcome="error", failure_class=_FC_S1_UNAVAILABLE)
        if steps.denial is not None:
            return RoutedCapabilityResult(
                outcome="denied", reason=steps.denial.reason.value,
                diagnostics=self._denial_diag(steps.denial),
            )
        pre = cast(Precheck, steps.pre)
        refused = self._generic_diag(pre, "none", "denied")
        if steps.refusal is not None:
            return RoutedCapabilityResult(
                outcome="denied", reason=legacy_reason_text(steps.refusal), diagnostics=refused)
        if pre.mode not in _GENERIC_MODES:
            return RoutedCapabilityResult(
                outcome="error", failure_class=_FC_UNSUPPORTED_ACTION, diagnostics=refused)
        steps = self._decide(steps)
        if steps.fault:
            return RoutedCapabilityResult(outcome="error", failure_class=_FC_S1_UNAVAILABLE)
        decision = steps.decision
        diagnostics = self._generic_diag(pre, decision.approval_mode, decision.approval_outcome)
        if isinstance(decision, GateDenial):
            return RoutedCapabilityResult(
                outcome="denied", reason=decision.reason.value, diagnostics=diagnostics)
        if not isinstance(decision, Permit):
            # The grant left `auto` between precheck and authorize.
            return RoutedCapabilityResult(
                outcome="error", failure_class=_FC_UNSUPPORTED_ACTION, diagnostics=diagnostics)
        try:
            result = self._executor(action).execute(
                self._with_limits(steps.prepared, decision, channel))
        except Exception:
            return RoutedCapabilityResult(
                outcome="error", failure_class=_FC_OPERATION_FAILED, diagnostics=diagnostics)
        if result.ok:
            return RoutedCapabilityResult(outcome="success", result=result, diagnostics=diagnostics)
        return RoutedCapabilityResult(
            outcome="error", result=result, failure_class=result.failure.name,
            diagnostics=diagnostics,
        )

    # -- reads ------------------------------------------------------------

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
            return RoutedReadResult(outcome="denied", reason=_R_UNKNOWN_ACTION)
        if not isinstance(params, expected_type):
            return RoutedReadResult(outcome="error", failure_class=_FC_ACTION_PARAM_MISMATCH)

        # read_multi has its own batch route (route_read_multi).
        if action == "read_multi":
            return RoutedReadResult(
                outcome="error",
                failure_class=_FC_UNSUPPORTED_ACTION,
                reason=_R_READ_MULTI_DEFERRED,
            )

        # Steps 1-3, fail-closed on any exception.
        steps = self._steps(client_id, action, params)
        if steps.fault:
            return RoutedReadResult(outcome="error", failure_class=_FC_S1_UNAVAILABLE)
        if steps.denial is not None:
            return self._read_denied(steps.denial.reason.value, self._denial_diag(steps.denial))
        pre = cast(Precheck, steps.pre)
        if steps.refusal is not None:
            return self._read_denied(
                legacy_reason_text(steps.refusal),
                self._refusal_diag(pre, steps.refusal, params.path))
        return self._read_decided(pre, steps.prepared, steps.decision, action)

    @staticmethod
    def _read_denied(reason: str, diagnostics: dict[str, Any]) -> RoutedReadResult:
        # Identity/Gate-0a reasons are unmapped -> failure_class stays None.
        return RoutedReadResult(
            outcome="denied",
            failure_class=failure_class_for_denied_reason(reason),
            reason=reason,
            diagnostics=diagnostics,
        )

    def _read_decided(
        self, pre: Precheck, prepared: Any, decision: Any, action: str
    ) -> RoutedReadResult:
        path = prepared.params.path
        target = _endpoint(prepared.containment, "target")
        diagnostics = self._diag(pre, decision, resolved=target.resolved_path, path=path)
        if isinstance(decision, GateDenial):
            return self._read_denied(decision.reason.value, diagnostics)
        if isinstance(decision, GatePending):
            if decision.status == "session_required":
                return RoutedReadResult(
                    outcome="session_required",
                    reason=decision.reason.value,
                    diagnostics=diagnostics,
                    meta=dict(decision.meta),
                )
            return RoutedReadResult(
                outcome="error",
                failure_class=_FC_UNEXPECTED_PENDING_ON_READ,
                diagnostics=diagnostics,
            )
        return self._execute_read(self._with_limits(prepared, decision), action, diagnostics)

    def _execute_read(self, prepared: Any, action: str, diagnostics: dict[str, Any]) -> RoutedReadResult:
        race = {**diagnostics, "race_after_access_check": True}
        try:
            detail = self._executor(action).execute_detailed(prepared)
        except FileActionFault as fault:
            if fault.token in _RACE_DENIALS:
                return RoutedReadResult(
                    outcome="denied",
                    failure_class=failure_class_for_denied_reason(fault.token),
                    reason=fault.token,
                    diagnostics=race,
                )
            if fault.token == _FC_EDIT_VALIDATION_FAILED:
                return RoutedReadResult(
                    outcome="error",
                    failure_class=_FC_EDIT_VALIDATION_FAILED,
                    reason=fault.message,
                    diagnostics={**diagnostics, **fault.details},
                )
            if fault.token == _FC_EDIT_INVALID:
                return RoutedReadResult(
                    outcome="error", failure_class=_FC_EDIT_INVALID,
                    reason=fault.message, diagnostics=diagnostics,
                )
            return RoutedReadResult(
                outcome="error", failure_class=_FC_OPERATION_FAILED, diagnostics=diagnostics,
            )
        except Exception:
            return RoutedReadResult(
                outcome="error", failure_class=_FC_OPERATION_FAILED, diagnostics=diagnostics,
            )
        data = dict(detail.result.payload or {})
        if action == "edit_dry_run":
            # Shaped HERE so the dry-run answer is the same object the write
            # paths produce (BL-084 AP-2).
            data = shape_edit_result(data, ClientLimits(
                max_lines=prepared.scope.max_lines, max_bytes=prepared.scope.max_bytes))
        # Every single-path read answers with the path it was asked for. The
        # file reads (access_read / _preview / _tail / _range) omit it from
        # their payload; it is set here, once, for every channel (register R22).
        data.setdefault("path", prepared.params.path)
        return RoutedReadResult(outcome="success", data=data, diagnostics=diagnostics)

    def route_read_multi(
        self,
        client_id: str,
        action: str,
        params_list: list[ReadParams],
    ) -> list[RoutedReadResult]:
        """``access_read_multi``: ONE precheck (kind read) and ONE authorize
        for the batch, per-path containment and execution. A path that fails
        containment is refused on its own and never reaches the approval step;
        the batch reaches it only if at least one path is contained (P9)."""
        try:
            pre = self._gate.precheck(client_id, "read_multi", channel=self._channel)
        except Exception:
            return [RoutedReadResult(outcome="error", failure_class=_FC_S1_UNAVAILABLE)
                    for _ in params_list]
        if isinstance(pre, GateDenial):
            return [self._read_denied(pre.reason.value, self._denial_diag(pre))
                    for _ in params_list]
        results: list[Optional[RoutedReadResult]] = []
        contained: list[tuple[int, Any]] = []
        for index, params in enumerate(params_list):
            try:
                prepared = self._prepare(pre, action, params)
            except Exception:
                results.append(RoutedReadResult(outcome="error", failure_class=_FC_S1_UNAVAILABLE))
                continue
            if isinstance(prepared, PreparationRefusal):
                results.append(self._read_denied(
                    legacy_reason_text(prepared), self._refusal_diag(pre, prepared, params.path)))
                continue
            results.append(None)
            contained.append((index, prepared))
        if contained:
            try:
                decision = self._gate.authorize(pre)
            except Exception:
                decision = None
            for index, prepared in contained:
                results[index] = (
                    RoutedReadResult(outcome="error", failure_class=_FC_S1_UNAVAILABLE)
                    if decision is None
                    else self._read_decided(pre, prepared, decision, action)
                )
        return [r for r in results if r is not None]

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
            client = self._gate.identity(client_id)
            limits = (
                None if isinstance(client, GateDenial)
                else ClientLimits(
                    max_lines=client.max_lines if client.max_lines is not None else 0,
                    max_bytes=client.max_bytes if client.max_bytes is not None else 0,
                )
            )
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

    # -- single-path writes -------------------------------------------------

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
            return RoutedWriteResult(outcome="denied", reason=_R_UNKNOWN_ACTION)
        if not isinstance(params, expected_type):
            return RoutedWriteResult(outcome="error", failure_class=_FC_ACTION_PARAM_MISMATCH)

        # The materialized-edit family (edit, edit_range) materializes
        # content_after first; access_edit dry_run routes via route_read as
        # edit_dry_run; edit_range carries its dry_run in-band.
        if isinstance(params, (EditParams, EditRangeParams)):
            return self._route_materialized_edit(client_id, action, params)
        # Move is the one write shape with no `path` at all (BL-084/D3).
        if isinstance(params, MoveParams):
            return self._route_move(client_id, params)

        path = cast(_HasPath, params).path
        steps = self._write_steps(client_id, action, params, path)
        if isinstance(steps, RoutedWriteResult):
            return steps
        pre, prepared, decision, diagnostics = steps
        if isinstance(decision, GatePending):
            return self._stage_pending_write(client_id, action, params, prepared, decision, diagnostics)
        return self._auto_write(action, params, self._with_limits(prepared, decision), diagnostics)

    def _write_steps(self, client_id: str, action: str, params: Any, path: str) -> Any:
        """Steps 1-3 for a single-path write. Returns a final RoutedWriteResult
        (denial / error) or ``(pre, prepared, decision, diagnostics)`` for a
        Permit or a pending confirmation. Write denials carry no failure_class
        (today's write surface)."""
        steps = self._steps(client_id, action, params)
        if steps.fault:
            return RoutedWriteResult(outcome="error", failure_class=_FC_S1_UNAVAILABLE)
        if steps.denial is not None:
            return RoutedWriteResult(
                outcome="denied", reason=steps.denial.reason.value,
                diagnostics=self._denial_diag(steps.denial),
            )
        pre = cast(Precheck, steps.pre)
        if steps.refusal is not None:
            return RoutedWriteResult(
                outcome="denied", reason=legacy_reason_text(steps.refusal),
                diagnostics=self._refusal_diag(pre, steps.refusal, path),
            )
        prepared, decision = steps.prepared, steps.decision
        target = _endpoint(prepared.containment, "target")
        diagnostics = self._diag(pre, decision, resolved=target.resolved_path, path=path)
        if isinstance(decision, GateDenial):
            return RoutedWriteResult(
                outcome="denied", reason=decision.reason.value, diagnostics=diagnostics)
        if isinstance(decision, GatePending) and decision.status == "session_required":
            # Defense in depth: today's write grants are auto|confirmation.
            return RoutedWriteResult(
                outcome="error",
                failure_class=_FC_UNEXPECTED_SESSION_REQUIRED_ON_WRITE,
                diagnostics=diagnostics,
            )
        return pre, prepared, decision, diagnostics

    @staticmethod
    def _write_failure(detail_or_fault: Any, diagnostics: dict[str, Any]) -> RoutedWriteResult:
        """Render a single-path write that did not succeed, token intact
        (BL-084 AP-1 M2): stale_base / mixed_newlines keep their own class,
        a target that vanished or a broken boundary is a post-access race
        (denied/<reason> + race marker), anything else is operation_failed."""
        race = {**diagnostics, "race_after_access_check": True}
        if isinstance(detail_or_fault, FileActionFault):
            token = detail_or_fault.token
            if token == "target_gone":
                return RoutedWriteResult(outcome="denied", reason=_R_FILE_NOT_FOUND, diagnostics=race)
            if token in _RACE_DENIALS:
                return RoutedWriteResult(outcome="denied", reason=token, diagnostics=race)
            return RoutedWriteResult(
                outcome="error", failure_class=_FC_OPERATION_FAILED, diagnostics=diagnostics)
        core = detail_or_fault.core or {}
        failure = detail_or_fault.result.failure
        if failure is not None and failure.name == _STALE_BASE:
            return RoutedWriteResult(
                outcome="error", failure_class=_STALE_BASE,
                reason=core.get("error"), diagnostics=race,
            )
        if failure is not None and failure.name == _MIXED_NEWLINES:
            return RoutedWriteResult(
                outcome="error", failure_class=_MIXED_NEWLINES,
                reason=core.get("reason") or core.get("error"), diagnostics=diagnostics,
            )
        return RoutedWriteResult(
            outcome="error", failure_class=_FC_OPERATION_FAILED, diagnostics=diagnostics)

    def _run_write(self, action: str, prepared: Any) -> Any:
        """execute_detailed, with a FileActionFault returned rather than raised."""
        try:
            return self._executor(action).execute_detailed(prepared)
        except FileActionFault as fault:
            return fault

    def _auto_write(
        self, action: str, params: Any, prepared: Any, diagnostics: dict[str, Any]
    ) -> RoutedWriteResult:
        """Permit: execute write/append/delete now. Invariant
        target_pre_hash=None: an auto write runs right after the decision, no
        approval window to guard."""
        outcome = self._run_write(action, prepared)
        if isinstance(outcome, FileActionFault) or not outcome.result.ok:
            return self._write_failure(outcome, diagnostics)
        core = outcome.result.payload or {}
        # The historical file_ops wire shape: write/append -> {status, path,
        # bytes_written}; delete -> {path, bytes_deleted}; path is the
        # canonical resolved relative.
        if action == "delete":
            data: dict[str, Any] = {"path": core["path"], "bytes_deleted": core["bytes_deleted"]}
        else:
            data = {"status": "success", "path": core["path"], "bytes_written": core["bytes_written"]}
        return RoutedWriteResult(outcome="success", data=data, diagnostics=diagnostics)

    def _stage_pending_write(
        self,
        client_id: str,
        action: str,
        params: Any,
        prepared: Any,
        decision: Any,
        diagnostics: dict[str, Any],
    ) -> RoutedWriteResult:
        """Stage a pending write/append/delete request via ConfirmationHub,
        record shape unchanged. The target is the contained endpoint; the
        existence re-checks guard the race since containment."""
        path = cast(_HasPath, params).path
        race_diag = {**diagnostics, "race_after_access_check": True}
        target_abs = Path(_endpoint(prepared.containment, "target").resolved_path)
        target_exists = target_abs.exists()

        if action in ("append", "delete") and not target_exists:
            return RoutedWriteResult(outcome="denied", reason=_R_FILE_NOT_FOUND, diagnostics=race_diag)
        if action == "delete" and target_abs.is_dir():
            return RoutedWriteResult(outcome="denied", reason=_R_IS_DIRECTORY, diagnostics=race_diag)

        # write into a non-existent file has no pre-hash; append/delete (and
        # write into an existing file) hash so the hub can detect drift.
        if action == "write" and not target_exists:
            pre_hash: Optional[str] = None
        else:
            try:
                pre_hash = FileOperations.calculate_file_hash(target_abs)
            except Exception:
                return RoutedWriteResult(
                    outcome="error", failure_class=_FC_HASH_UNAVAILABLE, diagnostics=diagnostics)

        content = params.content if isinstance(params, WriteContentParams) else None
        # write/append have no diff: the operator preview is a projection of
        # the content through the same primitive and ceiling the edit preview
        # uses; delete projects to None (BL-084 AP-2 F6.2).
        preview, preview_truncated = project_preview(content, _diff_cap(self._limits(decision)))
        try:
            request_id = self._confirmation_hub.create_request(
                client_id=client_id,
                action=action,
                path=path,
                content=content,
                target_pre_hash=pre_hash,
                preview=preview,
                preview_truncated=preview_truncated,
                # Request-time per-client root snapshot for the Hub drift-gate.
                client_root_at_request=diagnostics["client_workspace_root"],
            )
        except Exception:
            return RoutedWriteResult(
                outcome="error", failure_class=_FC_HUB_UNAVAILABLE, diagnostics=diagnostics)

        # expires_in_minutes always; target_pre_hash only for delete.
        meta: dict[str, Any] = {"expires_in_minutes": self._confirmation_hub.timeout_minutes}
        if action == "delete":
            meta["target_pre_hash"] = pre_hash
        return RoutedWriteResult(
            outcome="pending_confirmation", request_id=request_id,
            diagnostics=diagnostics, meta=meta,
        )

    # -- materialized edit (edit, edit_range) -------------------------------

    def _route_materialized_edit(
        self, client_id: str, action: str, params: Any
    ) -> RoutedWriteResult:
        """edit / edit_range: materialize once, then dry-run, auto or pending.
        source_sha256 identifies the exact bytes the edit was computed
        against; AUTO and PENDING hand the same token to the same drift check
        (M0/M3)."""
        path = params.path
        steps = self._write_steps(client_id, action, params, path)
        if isinstance(steps, RoutedWriteResult):
            return steps
        pre, prepared, decision, diagnostics = steps
        prepared = self._with_limits(prepared, decision)
        limits = self._limits(decision)
        race = {**diagnostics, "race_after_access_check": True}

        try:
            edit_result = self._executor(action).materialize_edit(prepared)
        except FileActionFault as fault:
            if fault.token in _RACE_DENIALS:
                return RoutedWriteResult(outcome="denied", reason=fault.token, diagnostics=race)
            return RoutedWriteResult(
                outcome="error", failure_class=_FC_OPERATION_FAILED, diagnostics=diagnostics)
        except EditReasonError as e:
            # Typed refusals keep their own token; `details` ride the
            # functional half of diagnostics (invalid_range's line_count).
            return RoutedWriteResult(
                outcome="error", failure_class=e.reason, reason=str(e),
                diagnostics={**diagnostics, **e.details},
            )
        except EditValidationError as e:
            return RoutedWriteResult(
                outcome="error", failure_class=_FC_EDIT_VALIDATION_FAILED, reason=str(e),
                diagnostics={**diagnostics, "edit_details": list(e.details)},
            )
        except PathValidationError:
            return RoutedWriteResult(outcome="denied", reason=_R_PATH_VALIDATION_ERROR, diagnostics=race)
        except FileNotFoundError:
            return RoutedWriteResult(outcome="denied", reason=_R_FILE_NOT_FOUND, diagnostics=race)
        except ValueError as e:
            return RoutedWriteResult(
                outcome="error", failure_class=_FC_EDIT_INVALID, reason=str(e), diagnostics=diagnostics)
        except Exception:
            return RoutedWriteResult(
                outcome="error", failure_class=_FC_OPERATION_FAILED, diagnostics=diagnostics)

        content_after = edit_result["content_after"]
        source_sha256 = edit_result["source_sha256"]

        # Dry run: the materialization IS the answer, after the decision and
        # the base check.
        if getattr(params, "dry_run", False):
            return RoutedWriteResult(
                outcome="success",
                data={"dry_run": True, **shape_edit_result(edit_result, limits)},
                diagnostics=diagnostics,
            )

        if isinstance(decision, Permit):
            approved = replace(prepared, params=ApprovedWrite(
                path=path, content=content_after, expected_sha256=source_sha256))
            outcome = self._run_write(action, approved)
            if isinstance(outcome, FileActionFault) or not outcome.result.ok:
                return self._write_failure(outcome, diagnostics)
            return RoutedWriteResult(
                outcome="success", data=shape_edit_result(edit_result, limits),
                diagnostics=diagnostics,
            )

        # Pending: the Hub holds content_after and the base token together;
        # the operator's preview projects the SAME canonical diff.
        shaped = shape_edit_result(edit_result, limits)
        preview, preview_truncated = project_preview(edit_result["diff"], _diff_cap(limits))
        try:
            request_id = self._confirmation_hub.create_request(
                client_id=client_id,
                action=action,
                path=path,
                content=content_after,
                target_pre_hash=source_sha256,
                preview=preview,
                preview_truncated=preview_truncated,
                client_root_at_request=diagnostics["client_workspace_root"],
            )
        except Exception:
            return RoutedWriteResult(
                outcome="error", failure_class=_FC_HUB_UNAVAILABLE, diagnostics=diagnostics)
        return RoutedWriteResult(
            outcome="pending_confirmation",
            request_id=request_id,
            data={**shaped, "preview_truncated": preview_truncated},
            diagnostics=diagnostics,
            meta={"expires_in_minutes": self._confirmation_hub.timeout_minutes},
        )

    # -- governed Move --------------------------------------------------------

    @staticmethod
    def _move_diag(
        client_id: str,
        approval_mode: str,
        approval_outcome: str,
        *,
        resolved_source: Optional[str] = None,
        root: Optional[str] = None,
        kind_path: Optional[str] = None,
    ) -> dict[str, Any]:
        """The governance wrapper for a two-path decision: the SOURCE in the
        one `resolved_path` slot; the destination reaches callers only
        workspace-relative, in the success body."""
        return governance_diagnostics(
            client_id=client_id,
            approval_mode=approval_mode,
            approval_outcome=approval_outcome,
            resolved_path=resolved_source,
            client_workspace_root=root,
            requested_path_kind=_path_kind(kind_path) if kind_path is not None else None,
        )

    @staticmethod
    def _move_core_failure(core: dict[str, Any], diagnostics: dict[str, Any]) -> RoutedWriteResult:
        """A Move executor failure, token intact: path_validation is a race
        (denied/<reason> + marker); every declared Move reason travels as the
        failure_class verbatim (BL-084 AP-3)."""
        details = core.get("details") or {}
        if core.get("reason_code") == "path_validation":
            return RoutedWriteResult(
                outcome="denied", reason=_R_PATH_VALIDATION_ERROR,
                diagnostics={**diagnostics, "race_after_access_check": True, **details},
            )
        return RoutedWriteResult(
            outcome="error",
            failure_class=core.get("reason_code") or _FC_OPERATION_FAILED,
            reason=core.get("error"),
            diagnostics={**diagnostics, **details},
        )

    def _route_move(self, client_id: str, params: MoveParams) -> RoutedWriteResult:
        """A governed Move: one two-path decision over both endpoints, then
        dry-run, auto or pending (BL-084/D3)."""
        # The destination leaf AS THE CALLER SPELLED IT; a destination naming
        # no file is refused before anything else (structural, as today).
        if not Path(params.destination_path).name:
            return RoutedWriteResult(
                outcome="denied",
                reason=f"invalid_path: {DESTINATION_NAMES_NO_FILE}",
                diagnostics=self._move_diag(client_id, "none", "denied"),
            )
        try:
            pre = self._gate.precheck(client_id, "move", channel=self._channel, endpoints=2)
            if isinstance(pre, GateDenial):
                return RoutedWriteResult(
                    outcome="denied", reason=pre.reason.value,
                    diagnostics=self._move_diag(
                        client_id, pre.approval_mode, pre.approval_outcome),
                )
            try:
                prepared = self._prepare(pre, "move", params)
            except FileActionFault as fault:
                # A stat that failed after both endpoints resolved: today's
                # untyped operation_failed refusal.
                src = (_endpoint(fault.evidence, "source").resolved_path
                       if fault.evidence is not None else None)
                return RoutedWriteResult(
                    outcome="denied", reason=fault.token,
                    diagnostics={**self._move_diag(
                        client_id, "none", "denied", resolved_source=src,
                        root=pre.workspace_root, kind_path=params.source_path),
                        **fault.details},
                )
        except Exception:
            return RoutedWriteResult(outcome="error", failure_class=_FC_S1_UNAVAILABLE)

        if isinstance(prepared, PreparationRefusal):
            return self._move_refused(pre, prepared, params)

        try:
            decision = self._gate.authorize(pre)
        except Exception:
            return RoutedWriteResult(outcome="error", failure_class=_FC_S1_UNAVAILABLE)
        src_abs = _endpoint(prepared.containment, "source").resolved_path
        diagnostics = self._move_diag(
            client_id, decision.approval_mode, decision.approval_outcome,
            resolved_source=src_abs, root=pre.workspace_root, kind_path=params.source_path,
        )
        if isinstance(decision, GateDenial):
            return RoutedWriteResult(outcome="denied", reason=decision.reason.value, diagnostics=diagnostics)
        if isinstance(decision, GatePending) and decision.status == "session_required":
            return RoutedWriteResult(
                outcome="error", failure_class=_FC_UNEXPECTED_SESSION_REQUIRED_ON_WRITE,
                diagnostics=diagnostics,
            )

        prepared = self._with_limits(prepared, decision)
        plan = prepared.artifact

        # Dry run answers from the executor's own checks (a drift since the
        # decision is reported), stopping before the primitive.
        if params.dry_run or isinstance(decision, Permit):
            outcome = self._run_write("move", prepared)
            if isinstance(outcome, FileActionFault):
                return self._move_core_failure(outcome.core or {"reason_code": outcome.token, "error": outcome.message}, diagnostics)
            if not outcome.result.ok:
                return self._move_core_failure(dict(outcome.core or {}), diagnostics)
            return RoutedWriteResult(
                outcome="success",
                data=_move_success_data(dict(outcome.result.payload or {}), dry_run=params.dry_run),
                diagnostics=diagnostics,
            )

        # Pending: one row, both endpoints, both fingerprints (flattened here;
        # the Hub stays M2-only).
        try:
            request_id = self._confirmation_hub.create_move_request(
                client_id,
                source_path=params.source_path,
                destination_path=params.destination_path,
                overwrite=plan.overwrite,
                destination_was_present=plan.destination_was_present,
                source_fingerprint=_fingerprint_tuple(plan.source_fingerprint),
                destination_fingerprint=_fingerprint_tuple(plan.destination_fingerprint),
                client_root_at_request=pre.workspace_root,
            )
        except Exception:
            return RoutedWriteResult(outcome="error", failure_class=_FC_HUB_UNAVAILABLE, diagnostics=diagnostics)
        return RoutedWriteResult(
            outcome="pending_confirmation",
            request_id=request_id,
            # What the operator is asked to approve, in the requester's terms;
            # `replaced` is intent here, not outcome.
            data={
                "source": params.source_path,
                "destination": params.destination_path,
                "replaced": plan.destination_was_present,
                "case_only": plan.case_only,
            },
            diagnostics=diagnostics,
            meta={"expires_in_minutes": self._confirmation_hub.timeout_minutes},
        )

    def _move_refused(self, pre: Precheck, refusal: Any, params: MoveParams) -> RoutedWriteResult:
        """Render a move refusal exactly as the two-path gate did: resolver
        refusals carry no resolved source, the failing endpoint's path kind
        and the endpoint name; target-type and plan refusals carry the
        resolved source and the source's path kind."""
        client_id = pre.client_id
        src = _endpoint(refusal.evidence, "source")
        resolved_source = src.resolved_path if src is not None and src.reason is None else None
        if refusal.reason is None:
            # Plan refusal (destination_exists, source_is_destination, ...).
            return RoutedWriteResult(
                outcome="denied",
                reason=legacy_reason_text(refusal),
                diagnostics={
                    **self._move_diag(
                        client_id, "none", "denied", resolved_source=resolved_source,
                        root=pre.workspace_root, kind_path=params.source_path),
                    **dict(refusal.payload or {}),
                },
            )
        role = refusal.role.value
        if refusal.reason.value in _TYPE_REASONS:
            resolved_source = src.resolved_path if src is not None else None
            diagnostics = self._move_diag(
                client_id, "none", "denied", resolved_source=resolved_source,
                root=pre.workspace_root, kind_path=params.source_path)
        else:
            kind_path = params.destination_path if role == "destination" else params.source_path
            diagnostics = self._move_diag(
                client_id, "none", "denied", root=pre.workspace_root, kind_path=kind_path)
        return RoutedWriteResult(
            outcome="denied",
            reason=legacy_reason_text(refusal),
            diagnostics={**diagnostics, "endpoint": role},
        )

    # -- poll -------------------------------------------------------------------

    # route_poll is non-blocking + zero-state: the gate authorizes the poll
    # (ownership + the originating action's current grant), then the backing
    # store reports state. The 5s fast-path is adapter-side.

    _SESSION_ANCHOR_PREFIX = SESSION_ANCHOR_PREFIX

    def route_poll(
        self,
        client_id: str,
        request_id: str,
    ) -> RoutedPollResult:
        """Poll a pending operation by request_id.

        ``session:<cid>`` anchors a read-session request (PK=client_id); a raw
        UUID a Hub write/move. Anti-IDOR: foreign owner and unknown id collapse
        to the same ``error/ownership_violation``; ownership is decided before
        any state is revealed, by the gate.
        """
        is_session = request_id.startswith(self._SESSION_ANCHOR_PREFIX)
        try:
            decision = self.authorize_poll(client_id, request_id)
        except Exception:
            return RoutedPollResult(
                outcome="error",
                failure_class=_FC_S1_UNAVAILABLE if is_session else _FC_HUB_UNAVAILABLE,
            )
        if isinstance(decision, GateDenial):
            if decision.reason is GateReason.OWNERSHIP_VIOLATION:
                return RoutedPollResult(outcome="error", failure_class=_FC_OWNERSHIP_VIOLATION)
            # The requester no longer holds the originating grant (or slot).
            return RoutedPollResult(
                outcome="denied",
                reason=decision.reason.value,
                failure_class=failure_class_for_denied_reason(decision.reason.value),
            )
        if is_session:
            return self._route_poll_session(client_id)
        return self._route_poll_hub(request_id)

    def _route_poll_session(self, client_id: str) -> RoutedPollResult:
        """State of an owned read-session request: pending / approved /
        denied, or None when no row exists (anti-IDOR collapse)."""
        try:
            status_info = self._session_requests.check_request_status(client_id)
        except Exception:
            return RoutedPollResult(outcome="error", failure_class=_FC_S1_UNAVAILABLE)

        if status_info is None:
            return RoutedPollResult(outcome="error", failure_class=_FC_OWNERSHIP_VIOLATION)

        status = status_info.get("status")
        if status == "pending":
            meta: dict[str, Any] = {}
            if "requested_at" in status_info:
                meta["requested_at"] = status_info["requested_at"]
            if "reason" in status_info:
                meta["reason"] = status_info["reason"]
            return RoutedPollResult(outcome="session_required", meta=meta)
        if status == "approved":
            # The session is active; the consumer repeats the original call
            # (sessions store no params). repeat_original_call is the hint.
            meta = {"repeat_original_call": True}
            if "executed_at" in status_info:
                meta["approved_at"] = status_info["executed_at"]
            return RoutedPollResult(outcome="approved", meta=meta)
        if status == "denied":
            # A final human decision; the reason token is static.
            return RoutedPollResult(
                outcome="denied",
                reason=_R_SESSION_REQUEST_DENIED,
                failure_class=_FC_OPERATOR_REJECTED,
            )
        return RoutedPollResult(outcome="error", failure_class=_FC_OPERATION_FAILED)

    def _route_poll_hub(self, request_id: str) -> RoutedPollResult:
        """State of an owned Hub request (ownership already decided)."""
        try:
            op_result = self._confirmation_hub.get_request(request_id)
        except Exception:
            return RoutedPollResult(outcome="error", failure_class=_FC_HUB_UNAVAILABLE)

        if op_result.outcome == "not_found":
            return RoutedPollResult(outcome="error", failure_class=_FC_OWNERSHIP_VIOLATION)

        current = op_result.current_status
        if current in ("pending", "approved"):
            return RoutedPollResult(outcome="pending_confirmation")
        if current == "executed":
            return RoutedPollResult(outcome="success", data=op_result.as_dict())
        if current == "rejected":
            return RoutedPollResult(outcome="rejected", reason=op_result.reason)
        if current == "expired":
            return RoutedPollResult(outcome="expired")
        if current == "failed":
            # A specific FileOps token persisted as the reason is what the
            # poll wire must show.
            failure_class = op_result.failure_class or _FC_OPERATION_FAILED
            if op_result.reason == _MIXED_NEWLINES:
                failure_class = _MIXED_NEWLINES
            return RoutedPollResult(outcome="error", failure_class=failure_class, reason=op_result.reason)
        return RoutedPollResult(outcome="error", failure_class=_FC_OPERATION_FAILED)

