"""route_read over the BL-165 four-step: ``gate.precheck`` -> ``prepare`` ->
``gate.authorize`` -> ``execute``.

The gate is a stub that returns the typed decisions (Precheck / Permit /
GatePending / GateDenial) a test needs -- the gate's own semantics are pinned
in os_organism/M2/policy/tests/test_capability_gate.py. Containment is the REAL
FileActionExecutor.prepare over a temp workspace; FileOperations is a
spec-mocked stand-in so each test drives the execution outcome.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, Mock

import pytest

from os_organism.EC.contracts.containment import (
    ContainmentEvidence,
    ContainmentReason,
    EndpointEvidence,
    EndpointRole,
    TargetKind,
)
from os_organism.EC.contracts.domains.fileops import FailureReason
from os_organism.EC.contracts.execution import (
    Confinement,
    ExecutionResult,
    PreparationRefusal,
    PreparedExecution,
)
from os_organism.EC.contracts.executor_registry import ExecutorRegistry
from os_organism.EC.contracts.tool_failure_contract import issue_code_and_class
from os_organism.EC.file_service.file_action_executor import build_file_access_registry
from os_organism.EC.file_service.file_ops import (
    ClientLimits,
    EditOperation,
    EditValidationError,
    FileOperations,
    PathValidationError,
)

# `opr` below is operation_params (param dataclasses; canonical home).
# OperationRouter comes from operation_router via op_router.
from os_organism.M2.flow import operation_params as opr
from os_organism.M2.flow import operation_router as op_router
from os_organism.M2.flow.routed_results import RoutedCapabilityResult
from os_organism.M2.flow.wire_renderers import read_to_wire
from os_organism.M2.policy.capability_gate import (
    GateDenial,
    GatePending,
    GateReason,
    Permit,
    Precheck,
)

pytestmark = [
    pytest.mark.os_organism_proof("s1.workspace_path_containment.wiring.m2"),
    pytest.mark.os_organism_proof("m2.action_vocabulary.wiring"),
    pytest.mark.os_organism_proof("m2.result_wire_contracts.wiring"),
    pytest.mark.os_organism_proof("m2.routing.oracle"),
]

# A file and a directory inside the temp workspace: file-target actions
# (read*, edit_dry_run) need an existing file, directory-target actions
# (list/tree/search_content) an existing directory (prepare's facts).
FILE = "f.txt"
DIR = "d"


class _StubGate:
    """precheck -> Precheck (or a configured denial / exception); authorize ->
    a Permit under the configured limits (or a configured decision)."""

    def __init__(self, root: str) -> None:
        self.root = root
        self.precheck_result: Any = None
        self.precheck_raises: Exception | None = None
        self.decision: Any = None
        self.authorize_raises: Exception | None = None
        self.limits = ClientLimits(max_lines=0, max_bytes=0)
        self.precheck_calls: list[tuple[Any, ...]] = []
        self.authorize_calls: list[Any] = []

    def precheck(self, client_id: str, action: str, *, channel: str) -> Any:
        self.precheck_calls.append((client_id, action, channel))
        if self.precheck_raises is not None:
            raise self.precheck_raises
        if self.precheck_result is not None:
            return self.precheck_result
        return Precheck(
            client_id=client_id, client_type="external", action=action,
            capability_id="access_" + action, cluster="file_access", kind="read",
            mode="auto", workspace_root=self.root, channel=channel,
        )

    def authorize(self, target: Any) -> Any:
        self.authorize_calls.append(target)
        if self.authorize_raises is not None:
            raise self.authorize_raises
        if self.decision is not None:
            return self.decision
        return Permit(
            client_id=target.client_id, client_type=target.client_type,
            action=target.action, cluster=target.cluster, kind=target.kind,
            mode=target.mode, workspace_root=target.workspace_root,
            max_lines=self.limits.max_lines, max_bytes=self.limits.max_bytes,
            approval_mode="auto",
        )


def _pending(status: str, reason: GateReason, meta: Any = None) -> GatePending:
    kw: dict[str, Any] = {} if meta is None else {"meta": meta}
    return GatePending(
        status=status, reason=reason, client_id="c1", client_type="external",
        action="read_preview", workspace_root="unused", max_lines=0, max_bytes=0, **kw,
    )


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    root = tmp_path / "ws"
    root.mkdir()
    (root / FILE).write_text("hello\n", encoding="utf-8")
    (root / DIR).mkdir()
    return root


@pytest.fixture
def make_router(workspace: Path):
    def _make(
        *,
        file_ops_return: Any = None,
        file_ops_raises: Exception | None = None,
    ) -> tuple[op_router.OperationRouter, _StubGate, MagicMock]:
        """Returns (router, gate, file_ops_mock) for call-count/arg asserts."""
        # spec=FileOperations enforces signature compatibility on every
        # dispatched call (a bare MagicMock() would silently accept swapped
        # positional args).
        file_ops = MagicMock(spec=FileOperations)
        read_methods = (
            "list_directory", "read_file", "read_preview", "read_tail", "read_range",
            "search_content", "directory_tree",
        )
        for method_name in read_methods:
            method = getattr(file_ops, method_name)
            if file_ops_raises is not None:
                method.side_effect = file_ops_raises
            else:
                method.return_value = (
                    file_ops_return if file_ops_return is not None else {"ok": True}
                )
        gate = _StubGate(str(workspace))
        router = op_router.OperationRouter(
            gate=gate,
            executor_registry=build_file_access_registry(file_ops, Mock()),
            confirmation_hub=Mock(),
            session_request_store=Mock(),
            channel="mcp",
        )
        return router, gate, file_ops

    return _make


# Test fixtures for the 7 productive read actions: (action, params, file_ops method name).
PRODUCTIVE_READ_ACTIONS = [
    ("list", opr.ListParams(path=DIR), "list_directory"),
    ("read", opr.ReadFileParams(path=FILE), "read_file"),
    ("read_preview", opr.ReadPreviewParams(path=FILE, lines=10), "read_preview"),
    ("read_tail", opr.ReadTailParams(path=FILE, lines=10), "read_tail"),
    ("read_range", opr.ReadRangeParams(path=FILE, start=1, end=5), "read_range"),
    (
        "search_content",
        opr.SearchContentParams(path=DIR, query="q"),
        "search_content",
    ),
    ("tree", opr.TreeParams(path=DIR), "directory_tree"),
]


@pytest.mark.parametrize("action,params,fileops_method", PRODUCTIVE_READ_ACTIONS)
def test_route_read_success_dispatch(make_router, action, params, fileops_method) -> None:
    """Each productive read action runs the four steps and dispatches to the
    correct file_ops method."""
    router, gate, file_ops = make_router(file_ops_return={"data": "payload"})
    result = router.route_read("c1", action, params)

    assert result.outcome == "success"
    # The router answers with the requested path (register R22).
    assert result.data == {"data": "payload", "path": params.path}
    assert gate.precheck_calls == [("c1", action, "mcp")]
    assert len(gate.authorize_calls) == 1
    getattr(file_ops, fileops_method).assert_called_once()


def test_route_read_limits_come_from_the_permit(make_router) -> None:
    """The limits file_ops executes under are the ones the gate's authorize
    just read (no second limits lookup)."""
    router, gate, file_ops = make_router()
    gate.limits = ClientLimits(max_lines=7, max_bytes=99)

    router.route_read("c1", "read", opr.ReadFileParams(path=FILE))

    limits = file_ops.read_file.call_args[0][1]
    assert (limits.max_lines, limits.max_bytes) == (7, 99)


def test_route_read_authorize_denied_propagates_reason(make_router) -> None:
    """authorize denied -> outcome=denied, reason+diagnostics propagated, no dispatch."""
    router, gate, file_ops = make_router()
    gate.decision = GateDenial(GateReason.CLUSTER_NOT_GRANTED, "c1")

    result = router.route_read("c1", "list", opr.ListParams(path=DIR))

    assert result.outcome == "denied"
    assert result.reason == "cluster_not_granted"
    assert result.diagnostics["resolved_path"] == str(Path(gate.root) / DIR)
    file_ops.list_directory.assert_not_called()


def test_route_read_session_required(make_router) -> None:
    """authorize session_required -> outcome=session_required, no dispatch.

    The decision's meta payload (request_created, requested_at) is
    propagated transparently into RoutedReadResult.meta so the adapter can
    surface request state to clients.
    """
    router, gate, file_ops = make_router()
    gate.decision = _pending(
        "session_required", GateReason.NO_ACTIVE_SESSION_PENDING_APPROVAL,
        meta={"request_created": True, "requested_at": "2026-05-26T12:00:00"},
    )

    result = router.route_read(
        "c1", "read_preview", opr.ReadPreviewParams(path=FILE)
    )

    assert result.outcome == "session_required"
    assert result.reason == "no_active_session_pending_approval"
    assert result.meta == {
        "request_created": True,
        "requested_at": "2026-05-26T12:00:00",
    }
    file_ops.read_preview.assert_not_called()


@pytest.mark.tier_b
def test_route_read_session_required_empty_meta_when_decision_meta_empty(make_router) -> None:
    """Decision without meta -> RoutedReadResult.meta is an empty dict, not None."""
    router, gate, _ = make_router()
    gate.decision = _pending(
        "session_required", GateReason.NO_ACTIVE_SESSION_PENDING_APPROVAL,
    )

    result = router.route_read(
        "c1", "read_preview", opr.ReadPreviewParams(path=FILE)
    )

    assert result.outcome == "session_required"
    assert result.meta == {}


@pytest.mark.tier_b
def test_route_read_session_required_meta_is_a_copy(make_router) -> None:
    """Mutating the routed meta must not leak back into the gate's decision."""
    router, gate, _ = make_router()
    decision = _pending(
        "session_required", GateReason.NO_ACTIVE_SESSION_PENDING_APPROVAL,
        meta={"request_created": True},
    )
    gate.decision = decision

    result = router.route_read(
        "c1", "read_preview", opr.ReadPreviewParams(path=FILE)
    )
    result.meta["request_created"] = False
    result.meta["injected"] = "value"

    assert dict(decision.meta) == {"request_created": True}


def test_route_read_precheck_exception_fail_closed(make_router) -> None:
    """precheck raising any exception -> outcome=error/s1_unavailable, no dispatch."""
    router, gate, file_ops = make_router()
    gate.precheck_raises = RuntimeError("db lock")

    result = router.route_read("c1", "list", opr.ListParams(path=DIR))

    assert result.outcome == "error"
    assert result.failure_class == "s1_unavailable"
    file_ops.list_directory.assert_not_called()


def test_route_read_authorize_exception_fail_closed(make_router) -> None:
    """authorize raising (e.g. the fresh limits/grant read failing) ->
    outcome=error/s1_unavailable, no dispatch."""
    router, gate, file_ops = make_router()
    gate.authorize_raises = RuntimeError("limits store down")

    result = router.route_read("c1", "list", opr.ListParams(path=DIR))

    assert result.outcome == "error"
    assert result.failure_class == "s1_unavailable"
    file_ops.list_directory.assert_not_called()


def test_route_read_unknown_action_denied_without_gate(make_router) -> None:
    """Unknown action -> outcome=denied/unknown_action, the gate is never entered."""
    router, gate, file_ops = make_router()

    # ListParams is a valid ReadParams, but the action string is unknown.
    result = router.route_read("c1", "frobnicate", opr.ListParams(path=DIR))

    assert result.outcome == "denied"
    assert result.reason == "unknown_action"
    assert result.failure_class is None
    assert gate.precheck_calls == []
    file_ops.list_directory.assert_not_called()


@pytest.mark.tier_b
def test_route_read_read_multi_returns_deferred_error(make_router) -> None:
    """read_multi -> structured error result with unsupported_action / read_multi_deferred."""
    router, gate, _ = make_router()

    result = router.route_read(
        "c1", "read_multi", opr.ReadMultiParams(paths=("a", "b"))
    )

    assert result.outcome == "error"
    assert result.failure_class == "unsupported_action"
    assert result.reason == "read_multi_deferred"
    assert gate.precheck_calls == []


def test_route_read_action_param_mismatch(make_router) -> None:
    """action=list with ReadPreviewParams -> outcome=error/action_param_mismatch."""
    router, gate, file_ops = make_router()

    result = router.route_read("c1", "list", opr.ReadPreviewParams(path=DIR))

    assert result.outcome == "error"
    assert result.failure_class == "action_param_mismatch"
    assert gate.precheck_calls == []
    file_ops.list_directory.assert_not_called()


def test_route_read_unexpected_pending_mapped_to_error(make_router) -> None:
    """authorize pending_confirmation on read -> outcome=error/unexpected_pending_on_read."""
    router, gate, file_ops = make_router()
    gate.decision = _pending("pending_confirmation", GateReason.WRITES_REQUIRE_CONFIRMATION)

    result = router.route_read("c1", "list", opr.ListParams(path=DIR))

    assert result.outcome == "error"
    assert result.failure_class == "unexpected_pending_on_read"
    file_ops.list_directory.assert_not_called()


@pytest.mark.tier_b
def test_route_read_path_validation_error_denied(make_router) -> None:
    """PathValidationError from file_ops -> denied/path_validation_error + race marker."""
    router, _, _ = make_router(file_ops_raises=PathValidationError("escape"))

    result = router.route_read("c1", "list", opr.ListParams(path=DIR))

    assert result.outcome == "denied"
    assert result.reason == "path_validation_error"
    assert result.failure_class == "path_validation_error"
    assert result.diagnostics.get("race_after_access_check") is True


@pytest.mark.tier_b
def test_route_read_file_not_found_denied(make_router) -> None:
    """FileNotFoundError from file_ops -> denied/file_not_found + race marker."""
    router, _, _ = make_router(file_ops_raises=FileNotFoundError("gone"))

    result = router.route_read("c1", "list", opr.ListParams(path=DIR))

    assert result.outcome == "denied"
    assert result.reason == "file_not_found"
    assert result.failure_class == "file_not_found"
    assert result.diagnostics.get("race_after_access_check") is True


def test_route_read_generic_exception_error(make_router) -> None:
    """Generic exception from file_ops -> error/operation_failed."""
    router, _, _ = make_router(file_ops_raises=RuntimeError("boom"))

    result = router.route_read("c1", "list", opr.ListParams(path=DIR))

    assert result.outcome == "error"
    assert result.failure_class == "operation_failed"


@pytest.mark.tier_b
def test_route_read_fileopresult_normalized_to_dict(make_router) -> None:
    """Object with to_dict() -> data is the dict result of to_dict()."""
    class FakeFileOpResult:
        def to_dict(self) -> dict:
            return {"content": "abc", "lines_returned": 1}

    router, _, _ = make_router(file_ops_return=FakeFileOpResult())

    result = router.route_read(
        "c1", "read_preview", opr.ReadPreviewParams(path=FILE)
    )

    assert result.outcome == "success"
    assert result.data == {"content": "abc", "lines_returned": 1, "path": FILE}


@pytest.mark.tier_b
def test_route_read_diagnostics_propagated(make_router) -> None:
    """Containment facts (resolved path, the precheck's client root, the
    requested path kind) flow into diagnostics."""
    router, gate, _ = make_router(file_ops_return={"ok": True})

    result = router.route_read("c1", "list", opr.ListParams(path=DIR))

    assert result.outcome == "success"
    assert result.diagnostics["resolved_path"] == str(Path(gate.root) / DIR)
    assert result.diagnostics["client_workspace_root"] == gate.root
    assert result.diagnostics["requested_path_kind"] == "relative"


def test_route_read_unsupported_return_type_caught(make_router) -> None:
    """file_ops returning non-dict / non-to_dict object -> error/operation_failed."""
    # Plain string -- no to_dict, not a dict.
    router, _, _ = make_router(file_ops_return="just a string")

    result = router.route_read("c1", "list", opr.ListParams(path=DIR))

    assert result.outcome == "error"
    assert result.failure_class == "operation_failed"


# ----------------------------------------------------------------------
# edit_dry_run: routes via route_read, calls file_ops.edit_file and returns
# the SHAPED diff payload (BL-084 AP-2 -- limits now cap that diff).
# ----------------------------------------------------------------------

@pytest.mark.tier_b
def test_route_read_edit_dry_run_success(make_router) -> None:
    """edit_dry_run dispatches to file_ops.edit_file and returns the SHAPED result.

    This asserted `result.data == dry_run_result` until BL-084 AP-2 -- the
    file_ops dict passed through whole, content_after and all. That
    pass-through WAS the leak: route_read's data goes straight onto the MCP
    body, so a caller asking for a preview was handed the entire post-edit
    file. The dry run now takes the same shaper as the write paths.
    """
    dry_run_result = {
        "path": "x",
        "content_after": "new",
        "diff": "-old\n+new",
        "edits_applied": 1,
        "source_sha256": "a1" * 32,
    }
    router, _, file_ops = make_router()
    file_ops.edit_file.return_value = dry_run_result

    params = opr.EditDryRunParams(
        path=FILE,
        edits=(EditOperation("old", "new"),),
    )
    result = router.route_read("c1", "edit_dry_run", params)

    assert result.outcome == "success"
    assert result.data == {
        "path": "x",
        "diff": "-old\n+new",
        "diff_truncated": False,
        "diff_bytes": len("-old\n+new".encode("utf-8")),
        "edits_applied": 1,
        "source_sha256": "a1" * 32,
    }
    assert "content_after" not in result.data
    file_ops.edit_file.assert_called_once()
    call_args = file_ops.edit_file.call_args
    assert call_args[0][0].relative == FILE
    assert call_args[0][1] == [EditOperation("old", "new")]


@pytest.mark.tier_b
def test_route_read_edit_dry_run_validation_error(make_router) -> None:
    """EditValidationError surfaces as error/edit_validation_failed with details."""
    router, _, file_ops = make_router()
    details = [{"index": 0, "error": "not_found"}]
    file_ops.edit_file.side_effect = EditValidationError(
        "validation failed", details=details,
    )

    params = opr.EditDryRunParams(
        path=FILE,
        edits=(EditOperation("old", "new"),),
    )
    result = router.route_read("c1", "edit_dry_run", params)

    assert result.outcome == "error"
    assert result.failure_class == "edit_validation_failed"
    assert result.diagnostics.get("edit_details") == details


@pytest.mark.tier_b
def test_route_read_edit_dry_run_file_not_found_denied(make_router) -> None:
    """FileNotFoundError -> denied/file_not_found/race (defense in depth)."""
    router, _, file_ops = make_router()
    file_ops.edit_file.side_effect = FileNotFoundError("gone")

    params = opr.EditDryRunParams(
        path=FILE,
        edits=(EditOperation("old", "new"),),
    )
    result = router.route_read("c1", "edit_dry_run", params)

    assert result.outcome == "denied"
    assert result.reason == "file_not_found"
    assert result.failure_class == "file_not_found"
    assert result.diagnostics.get("race_after_access_check") is True


@pytest.mark.tier_b
def test_route_read_edit_dry_run_value_error_invalid(make_router) -> None:
    """ValueError (binary/too large/empty) -> error/edit_invalid."""
    router, _, file_ops = make_router()
    file_ops.edit_file.side_effect = ValueError("binary file")

    params = opr.EditDryRunParams(
        path=FILE,
        edits=(EditOperation("old", "new"),),
    )
    result = router.route_read("c1", "edit_dry_run", params)

    assert result.outcome == "error"
    assert result.failure_class == "edit_invalid"


def test_route_read_containment_refusal_sets_failure_class(make_router) -> None:
    """A path outside the client root is refused by prepare with the canonical
    resolver reason -> failure_class set; the gate's authorize is never
    reached (P9)."""
    router, gate, file_ops = make_router()

    result = router.route_read("c1", "list", opr.ListParams(path="../outside"))

    assert result.outcome == "denied"
    # D0 legacy text: "<token>: <resolver detail>".
    assert result.reason.startswith("workspace_boundary_violation: ")
    assert result.failure_class == "workspace_boundary_violation"
    assert gate.authorize_calls == []
    file_ops.list_directory.assert_not_called()


def test_route_read_identity_denial_failure_class_none(make_router) -> None:
    """precheck denied with an identity reason -> failure_class None.

    Identity/Gate-0a reasons are owned by BL-062; the producer never
    classifies them here (the field is omitted from the wire).
    """
    router, gate, _ = make_router()
    gate.precheck_result = GateDenial(GateReason.UNKNOWN_CLIENT, "c1")

    result = router.route_read("c1", "list", opr.ListParams(path=DIR))

    assert result.outcome == "denied"
    assert result.reason == "unknown_client"
    assert result.failure_class is None


@pytest.mark.parametrize("action,params,reason,expected_fc", [
    # prepare's facts: a directory is not a file; a missing directory.
    ("read", opr.ReadFileParams(path=DIR), "not_a_file", "not_a_file"),
    ("list", opr.ListParams(path="missing"), "path_not_found", "path_not_found"),
    # the gate's session decision.
    (
        "read_preview",
        opr.ReadPreviewParams(path=FILE),
        "session_request_recently_denied",
        "session_recently_denied",
    ),
])
def test_route_read_denied_ap2_reasons_produce_structured_issue(
    make_router, action, params, reason, expected_fc,
) -> None:
    """End-to-end: a denial carrying one of the three AP-2-mapped reasons
    projects (route_read -> read_to_wire, the adapter path) to a WireResult
    with a POPULATED structured Issue -- not merely a bare reason in meta.
    outcome='denied' passes _issue_for's outcome gate ({'error','denied'})
    directly, so this holds independent of AP-4's pending gate-widening for
    rejected/expired."""
    router, gate, _ = make_router()
    if reason == "session_request_recently_denied":
        gate.decision = GateDenial(GateReason.SESSION_REQUEST_RECENTLY_DENIED, "c1")

    routed = router.route_read("c1", action, params)
    assert routed.outcome == "denied"
    assert routed.reason == reason
    assert routed.failure_class == expected_fc

    wire = read_to_wire(routed)
    assert wire.issue is not None, (
        "denied + failure_class must yield a structured Issue, not a bare reason"
    )
    # issue.code is dot-namespaced, issue.class is coarse; the raw
    # failure_class is preserved on WireResult.failure_class (unchanged wire).
    expected_code, expected_class = issue_code_and_class(expected_fc)
    assert wire.issue.code == expected_code
    assert wire.issue.category == expected_class
    assert wire.failure_class == expected_fc
    assert wire.issue.message  # non-empty model-facing text
    # Proof it is carried structurally, NOT relegated to the meta.reason
    # fallback (_meta_for only falls back when issue is None).
    assert wire.meta.get("reason") is None


@pytest.mark.tier_b
def test_route_read_not_a_directory_denied(make_router) -> None:
    """NotADirectoryError from file_ops -> denied/not_a_directory + failure_class."""
    router, _, _ = make_router(file_ops_raises=NotADirectoryError("not a dir"))

    result = router.route_read("c1", "list", opr.ListParams(path=DIR))

    assert result.outcome == "denied"
    assert result.reason == "not_a_directory"
    assert result.failure_class == "not_a_directory"
    assert result.diagnostics.get("race_after_access_check") is True


@pytest.mark.tier_b
def test_route_read_is_directory_denied(make_router) -> None:
    """IsADirectoryError from file_ops -> denied/is_directory + failure_class."""
    router, _, _ = make_router(file_ops_raises=IsADirectoryError("is a dir"))

    result = router.route_read("c1", "list", opr.ListParams(path=DIR))

    assert result.outcome == "denied"
    assert result.reason == "is_directory"
    assert result.failure_class == "is_directory"
    assert result.diagnostics.get("race_after_access_check") is True


# ----------------------------------------------------------------------
# route_read_multi: ONE precheck + ONE authorize, per-path containment.
# ----------------------------------------------------------------------

def test_route_read_multi_one_precheck_per_path_containment(make_router) -> None:
    """The batch enters the gate once (kind read, action read_multi); a path
    failing containment is refused on its own, the contained ones execute."""
    router, gate, file_ops = make_router(file_ops_return={"ok": True})

    results = router.route_read_multi("c1", "read_preview", [
        opr.ReadPreviewParams(path=FILE, lines=5),
        opr.ReadPreviewParams(path="../outside", lines=5),
    ])

    assert gate.precheck_calls == [("c1", "read_multi", "mcp")]
    assert len(gate.authorize_calls) == 1
    assert [r.outcome for r in results] == ["success", "denied"]
    assert results[1].failure_class == "workspace_boundary_violation"
    file_ops.read_preview.assert_called_once()


def test_route_read_multi_precheck_denial_denies_every_path(make_router) -> None:
    router, gate, file_ops = make_router()
    gate.precheck_result = GateDenial(GateReason.CLUSTER_NOT_GRANTED, "c1")

    results = router.route_read_multi("c1", "read", [
        opr.ReadFileParams(path=FILE), opr.ReadFileParams(path=FILE),
    ])

    assert [(r.outcome, r.reason) for r in results] == [
        ("denied", "cluster_not_granted"), ("denied", "cluster_not_granted"),
    ]
    assert gate.authorize_calls == []
    file_ops.read_file.assert_not_called()


def test_route_read_multi_all_refused_never_authorizes(make_router) -> None:
    """No contained path -> the batch never reaches the approval step (P9)."""
    router, gate, _ = make_router()

    results = router.route_read_multi("c1", "read", [opr.ReadFileParams(path="missing")])

    assert results[0].outcome == "denied"
    assert results[0].reason == "file_not_found"
    assert gate.authorize_calls == []


# ---------------------------------------------------------------------------
# route_capability (BL-165 AP-5): the generated adapters' one entry
# ---------------------------------------------------------------------------


def test_route_capability_takes_the_file_route_for_a_file_action(make_router) -> None:
    """A file action answers in its file route's shape; the adapter's argument
    mapping is typed by the action's params type."""
    router, gate, _file_ops = make_router(file_ops_return={"data": "payload"})

    result = router.route_capability("c1", "read_preview", {"path": FILE, "lines": 10}, "mcp")

    assert result == router.route_read(
        "c1", "read_preview", opr.ReadPreviewParams(path=FILE, lines=10))
    assert gate.precheck_calls[0] == ("c1", "read_preview", "mcp")


@pytest.mark.tier_b
def test_route_capability_types_list_arguments_as_tuples(make_router) -> None:
    """The frozen file params carry tuples; an adapter mapping carries lists."""
    router, _gate, file_ops = make_router(file_ops_return={"tree": []})

    result = router.route_capability(
        "c1", "tree", {"path": DIR, "max_depth": 2, "exclude_patterns": ["x"]}, "mcp")

    assert result.outcome == "success"
    assert result == router.route_read(
        "c1", "tree", opr.TreeParams(path=DIR, max_depth=2, exclude_patterns=("x",)))
    assert file_ops.directory_tree.call_count == 2


def test_route_capability_mapping_the_type_rejects_is_a_param_mismatch(make_router) -> None:
    router, gate, _ = make_router()

    result = router.route_capability("c1", "read", {"path": FILE, "bogus": 1}, "mcp")

    assert (result.outcome, result.failure_class) == ("error", "action_param_mismatch")
    assert gate.precheck_calls == []


# -- the generic, module-neutral route --------------------------------------

_PROBE_REFUSAL = FailureReason(name="probe_refused", data_fields=("why",), summary="probe")


@dataclass(frozen=True)
class _ProbeParams:
    target: str


class _ProbeExecutor:
    """A non-file executor: cluster `probe`, action `run`."""

    cluster = "probe"
    actions = frozenset({"run"})
    confinement = Confinement(workspace_bound=True, timeout_s=None, kills_tree=False)

    def __init__(self, *, refuse: bool = False, fail: bool = False) -> None:
        self.refuse, self.fail = refuse, fail
        self.prepared: list = []
        self.executed: list = []

    def prepare(self, scope, params, *, action):
        self.prepared.append((scope, dict(params)))
        if self.refuse:
            endpoint = EndpointEvidence(
                role=EndpointRole.TARGET, requested_path=params["target"],
                reason=ContainmentReason.FILE_NOT_FOUND)
            evidence = ContainmentEvidence(client_root=scope.workspace_root, endpoints=(endpoint,))
            return PreparationRefusal(
                evidence=evidence, reason=ContainmentReason.FILE_NOT_FOUND,
                role=EndpointRole.TARGET)
        endpoint = EndpointEvidence(
            role=EndpointRole.TARGET, requested_path=params["target"],
            resolved_path=scope.workspace_root, relative_path=params["target"],
            target_kind=TargetKind.FILE)
        evidence = ContainmentEvidence(client_root=scope.workspace_root, endpoints=(endpoint,))
        return PreparedExecution(
            client_id=scope.client_id, action=action, cluster=self.cluster,
            params=_ProbeParams(params["target"]), containment=evidence, scope=scope)

    def execute(self, prepared):
        self.executed.append(prepared)
        if self.fail:
            return ExecutionResult(outcome="refused", payload={"why": "no"}, failure=_PROBE_REFUSAL)
        return ExecutionResult(outcome="success", payload={"ran": prepared.params.target})


def _probe_router(workspace: Path, executor: _ProbeExecutor, *, mode: str = "auto"):
    gate = _StubGate(str(workspace))
    gate.precheck_result = Precheck(
        client_id="c1", client_type="external", action="run", capability_id="probe_run",
        cluster="probe", kind="run", mode=mode, workspace_root=str(workspace), channel="http",
    )
    registry = ExecutorRegistry()
    registry.register(executor)
    router = op_router.OperationRouter(
        gate=gate, executor_registry=registry, confirmation_hub=Mock(),
        session_request_store=Mock(), channel="http",
    )
    return router, gate


def test_generic_route_runs_the_four_steps_and_carries_the_result(workspace) -> None:
    executor = _ProbeExecutor()
    router, gate = _probe_router(workspace, executor)

    result = router.route_capability("c1", "run", {"target": "t"}, "http")

    assert isinstance(result, RoutedCapabilityResult)
    assert result.outcome == "success"
    assert result.result.payload == {"ran": "t"}
    assert result.payload == {"ran": "t"}
    assert gate.precheck_calls == [("c1", "run", "http")]
    assert len(gate.authorize_calls) == 1
    assert executor.prepared[0][0].channel == "http"
    assert executor.executed[0].scope.channel == "http"
    assert router.serves("run") and not router.serves("read")


def test_generic_route_precheck_denial_executes_nothing(workspace) -> None:
    executor = _ProbeExecutor()
    router, gate = _probe_router(workspace, executor)
    gate.precheck_result = GateDenial(GateReason.CLUSTER_NOT_GRANTED, "c1")

    result = router.route_capability("c1", "run", {"target": "t"}, "http")

    assert (result.outcome, result.reason) == ("denied", "cluster_not_granted")
    assert executor.prepared == [] and executor.executed == []
    assert gate.authorize_calls == []


def test_generic_route_containment_refusal_never_reaches_authorize(workspace) -> None:
    """P9: a refused preparation creates no approval state."""
    executor = _ProbeExecutor(refuse=True)
    router, gate = _probe_router(workspace, executor)

    result = router.route_capability("c1", "run", {"target": "t"}, "http")

    assert (result.outcome, result.reason) == ("denied", "file_not_found")
    assert gate.authorize_calls == [] and executor.executed == []


@pytest.mark.parametrize("mode", ["session", "confirmation"])
def test_generic_route_executes_auto_grants_only(workspace, mode) -> None:
    """F165-06: an approval wait is shape-specific; the generic route refuses
    it before authorize could open one."""
    executor = _ProbeExecutor()
    router, gate = _probe_router(workspace, executor, mode=mode)

    result = router.route_capability("c1", "run", {"target": "t"}, "http")

    assert (result.outcome, result.failure_class) == ("error", "unsupported_action")
    assert gate.authorize_calls == [] and executor.executed == []


def test_generic_route_authorize_denial_executes_nothing(workspace) -> None:
    executor = _ProbeExecutor()
    router, gate = _probe_router(workspace, executor)
    gate.decision = GateDenial(GateReason.CLUSTER_NOT_GRANTED, "c1")

    result = router.route_capability("c1", "run", {"target": "t"}, "http")

    assert (result.outcome, result.reason) == ("denied", "cluster_not_granted")
    assert executor.executed == []


def test_generic_route_typed_refusal_is_carried_verbatim(workspace) -> None:
    executor = _ProbeExecutor(fail=True)
    router, _gate = _probe_router(workspace, executor)

    result = router.route_capability("c1", "run", {"target": "t"}, "http")

    assert (result.outcome, result.failure_class) == ("error", "probe_refused")
    assert result.result.failure is _PROBE_REFUSAL
    assert result.payload == {"why": "no"}


def test_generic_route_gate_fault_fails_closed(workspace) -> None:
    executor = _ProbeExecutor()
    router, gate = _probe_router(workspace, executor)
    gate.authorize_raises = RuntimeError("store down")

    result = router.route_capability("c1", "run", {"target": "t"}, "http")

    assert (result.outcome, result.failure_class) == ("error", "s1_unavailable")
    assert executor.executed == []
