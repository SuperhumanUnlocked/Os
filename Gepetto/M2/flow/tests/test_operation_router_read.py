# ---
# Header_Standard: "V1.4"
# Title: "Operation Router route_read Tests"
# DocType: "Code"
# CodeType: "Tests"
# System: "Gepetto"
# Component: "Gepetto.M2.Flow.OperationRouter.Tests.Read"
# FilePath: "Gepetto/M2/flow/tests/test_operation_router_read.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Behavioral tests for OperationRouter.route_read.
#   Covers 6 read actions via parametrized success dispatch + branch
#   coverage (denied, session_required, exceptions, edge cases).
# DocID: "bl058-op-router-read-tests-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Flow.OperationRouter"
# DependsOn:
#   - "pip:pytest"
# ---

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, Mock

import pytest

from Gepetto.EC.contracts.governance_vocab import (
    ApprovalMode,
    ApprovalOutcome,
    RequestedPathKind,
)

# `opr` below is operation_params (param dataclasses; canonical home).
# OperationRouter comes from operation_router via op_router.
from Gepetto.EC.contracts.tool_failure_contract import issue_code_and_class
from Gepetto.EC.file_service.access_service import AccessDecision
from Gepetto.EC.file_service.file_ops import (
    ClientLimits,
    EditOperation,
    EditValidationError,
    FileOperations,
    PathValidationError,
)
from Gepetto.EC.file_service.path_resolver import ResolvedPath
from Gepetto.M2.flow import operation_params as opr
from Gepetto.M2.flow import operation_router as op_router
from Gepetto.M2.flow.wire_renderers import read_to_wire


def _make_decision(status: str, **overrides: Any) -> AccessDecision:
    defaults: dict[str, Any] = {
        "status": status,
        "client_id": "c1",
        "client_type": "external",
        "action": "list",
        "path": "/x",
        "reason": None,
        "request_id": None,
        "expires_at": None,
        "meta": None,
        "resolved_path": "/abs/x",
        "client_workspace_root": "/abs",
        "requested_path_kind": RequestedPathKind.RELATIVE,
        "approval_mode": ApprovalMode.AUTO,
        "approval_outcome": ApprovalOutcome.APPROVED,
    }
    defaults.update(overrides)
    return AccessDecision(**defaults)


@pytest.fixture(autouse=True)
def _patch_path_resolver(monkeypatch):
    """route_read resolves the boundary via the module-level
    PathResolver before dispatch. Replace it with a mock the harness drives;
    real resolution against the synthetic '/abs' root is not the unit under
    test here (covered by test_path_resolver.py)."""
    monkeypatch.setattr(op_router, "resolve_path", MagicMock(name="resolve_path"))


def _make_router(
    *,
    decision: AccessDecision | None = None,
    check_access_raises: Exception | None = None,
    limits_raises: Exception | None = None,
    file_ops_return: Any = None,
    file_ops_raises: Exception | None = None,
) -> tuple[op_router.OperationRouter, MagicMock, MagicMock]:
    """Returns (router, access_service_mock, file_ops_mock) for call-count/arg asserts."""
    access_service = MagicMock()
    # spec=FileOperations enforces signature compatibility on every
    # dispatched call. Catches positional/keyword mismatches that a
    # bare MagicMock() would silently accept (e.g.
    # search_content / directory_tree args were swapped and only
    # surfaced when the adapter switched to the real FileOperations).
    file_ops = MagicMock(spec=FileOperations)

    if check_access_raises is not None:
        access_service.check_access.side_effect = check_access_raises
    else:
        access_service.check_access.return_value = (
            decision if decision is not None else _make_decision("allow")
        )

    if limits_raises is not None:
        access_service.get_client_limits.side_effect = limits_raises
    else:
        # Real ClientLimits since BL-084 AP-2: edit_dry_run is now shaped, and
        # the shaper resolves a byte cap from these. A Mock attribute compares
        # unorderably against an int. max_bytes=0 is the governance default and
        # resolves to bounds.DEFAULT_BYTE_CEILING. The other read methods are
        # mocked, so passing a real value changes nothing for them.
        access_service.get_client_limits.return_value = ClientLimits(
            max_lines=0, max_bytes=0
        )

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

    # route_read resolves the boundary via the patched
    # PathResolver before dispatch; stateless file_ops consumes the
    # ResolvedPath. Reads never touch .exists()/.is_dir() in the router, so a
    # plain stand-in absolute path suffices here.
    op_router.resolve_path.return_value = ResolvedPath(
        absolute=Path("/abs/x"), relative="x", client_root=Path("/abs"),
    )

    router = op_router.OperationRouter(
        access_service=access_service,
        file_ops=file_ops,
        confirmation_hub=Mock(),
        write_executor=Mock(),
    )
    return router, access_service, file_ops


# Test fixtures for the 7 productive read actions: (action, params, file_ops method name).
PRODUCTIVE_READ_ACTIONS = [
    ("list", opr.ListParams(path="/x"), "list_directory"),
    ("read", opr.ReadFileParams(path="/x"), "read_file"),
    ("read_preview", opr.ReadPreviewParams(path="/x", lines=10), "read_preview"),
    ("read_tail", opr.ReadTailParams(path="/x", lines=10), "read_tail"),
    ("read_range", opr.ReadRangeParams(path="/x", start=1, end=5), "read_range"),
    (
        "search_content",
        opr.SearchContentParams(path="/x", query="q"),
        "search_content",
    ),
    ("tree", opr.TreeParams(path="/x"), "directory_tree"),
]


@pytest.mark.parametrize("action,params,fileops_method", PRODUCTIVE_READ_ACTIONS)
def test_route_read_success_dispatch(action, params, fileops_method) -> None:
    """Each productive read action dispatches to the correct file_ops method."""
    router, access_service, file_ops = _make_router(
        file_ops_return={"data": "payload"},
    )
    result = router.route_read("c1", action, params)

    assert result.outcome == "success"
    assert result.data == {"data": "payload"}
    access_service.check_access.assert_called_once_with("c1", action, "/x")
    getattr(file_ops, fileops_method).assert_called_once()


def test_route_read_denied_propagates_reason() -> None:
    """check_access denied -> outcome=denied, reason+diagnostics propagated, no dispatch."""
    decision = _make_decision("denied", reason="boundary_violation")
    router, _, file_ops = _make_router(decision=decision)

    result = router.route_read("c1", "list", opr.ListParams(path="/x"))

    assert result.outcome == "denied"
    assert result.reason == "boundary_violation"
    # "boundary_violation" is not a canonical reason key -> failure_class None.
    assert result.failure_class is None
    assert result.diagnostics["resolved_path"] == "/abs/x"
    file_ops.list_directory.assert_not_called()


def test_route_read_session_required() -> None:
    """check_access session_required -> outcome=session_required, no dispatch.

    Verifies that AccessDecision.meta payload (request_created,
    requested_at) is propagated transparently into RoutedReadResult.meta
    so the adapter can surface request state to clients.
    """
    decision = _make_decision(
        "session_required",
        reason="no_active_session_pending_approval",
        meta={"request_created": True, "requested_at": "2026-05-26T12:00:00"},
    )
    router, _, file_ops = _make_router(decision=decision)

    result = router.route_read(
        "c1", "read_preview", opr.ReadPreviewParams(path="/x")
    )

    assert result.outcome == "session_required"
    assert result.reason == "no_active_session_pending_approval"
    assert result.meta == {
        "request_created": True,
        "requested_at": "2026-05-26T12:00:00",
    }
    file_ops.read_preview.assert_not_called()


def test_route_read_session_required_empty_meta_when_decision_meta_none() -> None:
    """Decision.meta=None -> RoutedReadResult.meta is empty dict, not None."""
    decision = _make_decision(
        "session_required", reason="no_active_session_pending_approval",
        # meta defaults to None in _make_decision fixture
    )
    router, _, _ = _make_router(decision=decision)

    result = router.route_read(
        "c1", "read_preview", opr.ReadPreviewParams(path="/x")
    )

    assert result.outcome == "session_required"
    assert result.meta == {}


def test_route_read_session_required_meta_defensive_copy() -> None:
    """Mutating decision.meta after route_read must not leak into result."""
    original_meta = {"request_created": True}
    decision = _make_decision(
        "session_required", reason="no_active_session_pending_approval",
        meta=original_meta,
    )
    router, _, _ = _make_router(decision=decision)

    result = router.route_read(
        "c1", "read_preview", opr.ReadPreviewParams(path="/x")
    )
    original_meta["request_created"] = False
    original_meta["injected"] = "value"

    assert result.meta == {"request_created": True}


def test_route_read_check_access_exception_fail_closed() -> None:
    """check_access raising any exception -> outcome=error/s1_unavailable, no dispatch."""
    router, _, file_ops = _make_router(
        check_access_raises=RuntimeError("db lock"),
    )

    result = router.route_read("c1", "list", opr.ListParams(path="/x"))

    assert result.outcome == "error"
    assert result.failure_class == "s1_unavailable"
    file_ops.list_directory.assert_not_called()


def test_route_read_unknown_action_denied_without_check_access() -> None:
    """Unknown action -> outcome=denied/unknown_action, check_access never called."""
    router, access_service, file_ops = _make_router()

    # ListParams is a valid ReadParams, but the action string is unknown.
    result = router.route_read("c1", "frobnicate", opr.ListParams(path="/x"))

    assert result.outcome == "denied"
    assert result.reason == "unknown_action"
    assert result.failure_class is None
    access_service.check_access.assert_not_called()
    file_ops.list_directory.assert_not_called()


def test_route_read_read_multi_returns_deferred_error() -> None:
    """read_multi -> structured error result with unsupported_action / read_multi_deferred."""
    router, access_service, _ = _make_router()

    result = router.route_read(
        "c1", "read_multi", opr.ReadMultiParams(paths=("a", "b"))
    )

    assert result.outcome == "error"
    assert result.failure_class == "unsupported_action"
    assert result.reason == "read_multi_deferred"
    access_service.check_access.assert_not_called()


def test_route_read_action_param_mismatch() -> None:
    """action=list with ReadPreviewParams -> outcome=error/action_param_mismatch."""
    router, access_service, file_ops = _make_router()

    result = router.route_read("c1", "list", opr.ReadPreviewParams(path="/x"))

    assert result.outcome == "error"
    assert result.failure_class == "action_param_mismatch"
    access_service.check_access.assert_not_called()
    file_ops.list_directory.assert_not_called()


def test_route_read_unexpected_pending_mapped_to_error() -> None:
    """check_access pending_confirmation on read -> outcome=error/unexpected_pending_on_read."""
    decision = _make_decision("pending_confirmation")
    router, _, file_ops = _make_router(decision=decision)

    result = router.route_read("c1", "list", opr.ListParams(path="/x"))

    assert result.outcome == "error"
    assert result.failure_class == "unexpected_pending_on_read"
    file_ops.list_directory.assert_not_called()


def test_route_read_path_validation_error_denied() -> None:
    """PathValidationError from file_ops -> denied/path_validation_error + race marker."""
    router, _, _ = _make_router(
        file_ops_raises=PathValidationError("escape"),
    )

    result = router.route_read("c1", "list", opr.ListParams(path="/x"))

    assert result.outcome == "denied"
    assert result.reason == "path_validation_error"
    assert result.failure_class == "path_validation_error"
    assert result.diagnostics.get("race_after_access_check") is True


def test_route_read_file_not_found_denied() -> None:
    """FileNotFoundError from file_ops -> denied/file_not_found + race marker."""
    router, _, _ = _make_router(file_ops_raises=FileNotFoundError("gone"))

    result = router.route_read("c1", "list", opr.ListParams(path="/x"))

    assert result.outcome == "denied"
    assert result.reason == "file_not_found"
    assert result.failure_class == "file_not_found"
    assert result.diagnostics.get("race_after_access_check") is True


def test_route_read_generic_exception_error() -> None:
    """Generic exception from file_ops -> error/operation_failed."""
    router, _, _ = _make_router(file_ops_raises=RuntimeError("boom"))

    result = router.route_read("c1", "list", opr.ListParams(path="/x"))

    assert result.outcome == "error"
    assert result.failure_class == "operation_failed"


def test_route_read_limits_unavailable() -> None:
    """get_client_limits raising -> outcome=error/limits_unavailable, no dispatch."""
    router, _, file_ops = _make_router(
        limits_raises=RuntimeError("limits store down"),
    )

    result = router.route_read("c1", "list", opr.ListParams(path="/x"))

    assert result.outcome == "error"
    assert result.failure_class == "limits_unavailable"
    file_ops.list_directory.assert_not_called()


def test_route_read_fileopresult_normalized_to_dict() -> None:
    """Object with to_dict() -> data is the dict result of to_dict()."""
    class FakeFileOpResult:
        def to_dict(self) -> dict:
            return {"content": "abc", "lines_returned": 1}

    router, _, _ = _make_router(file_ops_return=FakeFileOpResult())

    result = router.route_read(
        "c1", "read_preview", opr.ReadPreviewParams(path="/x")
    )

    assert result.outcome == "success"
    assert result.data == {"content": "abc", "lines_returned": 1}


def test_route_read_diagnostics_propagated() -> None:
    """Resolver fields from AccessDecision flow into diagnostics."""
    decision = _make_decision(
        "allow",
        resolved_path="/abs/specific/x",
        client_workspace_root="/abs",
        requested_path_kind=RequestedPathKind.RELATIVE,
    )
    router, _, _ = _make_router(decision=decision, file_ops_return={"ok": True})

    result = router.route_read("c1", "list", opr.ListParams(path="x"))

    assert result.outcome == "success"
    assert result.diagnostics["resolved_path"] == "/abs/specific/x"
    assert result.diagnostics["client_workspace_root"] == "/abs"
    assert result.diagnostics["requested_path_kind"] == "relative"


def test_route_read_unsupported_return_type_caught() -> None:
    """file_ops returning non-dict / non-to_dict object -> error/operation_failed."""
    # Plain string -- no to_dict, not a dict.
    router, _, _ = _make_router(file_ops_return="just a string")

    result = router.route_read("c1", "list", opr.ListParams(path="/x"))

    assert result.outcome == "error"
    assert result.failure_class == "operation_failed"


# ----------------------------------------------------------------------
# edit_dry_run: routes via route_read, calls file_ops.edit_file and returns
# the SHAPED diff payload (BL-084 AP-2 -- limits now cap that diff).
# ----------------------------------------------------------------------

def test_route_read_edit_dry_run_success() -> None:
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
    router, _, file_ops = _make_router(file_ops_return=dry_run_result)
    # _make_router does not configure edit_file specifically; do it now.
    file_ops.edit_file.return_value = dry_run_result

    params = opr.EditDryRunParams(
        path="/x",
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
    assert call_args[0][0].relative == "x"
    assert call_args[0][1] == [EditOperation("old", "new")]


def test_route_read_edit_dry_run_validation_error() -> None:
    """EditValidationError surfaces as error/edit_validation_failed with details."""
    router, _, file_ops = _make_router()
    details = [{"index": 0, "error": "not_found"}]
    file_ops.edit_file.side_effect = EditValidationError(
        "validation failed", details=details,
    )

    params = opr.EditDryRunParams(
        path="/x",
        edits=(EditOperation("old", "new"),),
    )
    result = router.route_read("c1", "edit_dry_run", params)

    assert result.outcome == "error"
    assert result.failure_class == "edit_validation_failed"
    assert result.diagnostics.get("edit_details") == details


def test_route_read_edit_dry_run_file_not_found_denied() -> None:
    """FileNotFoundError -> denied/file_not_found/race (defense in depth)."""
    router, _, file_ops = _make_router()
    file_ops.edit_file.side_effect = FileNotFoundError("gone")

    params = opr.EditDryRunParams(
        path="/x",
        edits=(EditOperation("old", "new"),),
    )
    result = router.route_read("c1", "edit_dry_run", params)

    assert result.outcome == "denied"
    assert result.reason == "file_not_found"
    assert result.failure_class == "file_not_found"
    assert result.diagnostics.get("race_after_access_check") is True


def test_route_read_edit_dry_run_value_error_invalid() -> None:
    """ValueError (binary/too large/empty) -> error/edit_invalid."""
    router, _, file_ops = _make_router()
    file_ops.edit_file.side_effect = ValueError("binary file")

    params = opr.EditDryRunParams(
        path="/x",
        edits=(EditOperation("old", "new"),),
    )
    result = router.route_read("c1", "edit_dry_run", params)

    assert result.outcome == "error"
    assert result.failure_class == "edit_invalid"


def test_route_read_denied_decision_mapped_reason_sets_failure_class() -> None:
    """check_access denied with a canonical resolver reason -> failure_class set."""
    decision = _make_decision("denied", reason="workspace_boundary_violation")
    router, _, _ = _make_router(decision=decision)

    result = router.route_read("c1", "list", opr.ListParams(path="/x"))

    assert result.outcome == "denied"
    assert result.reason == "workspace_boundary_violation"
    assert result.failure_class == "workspace_boundary_violation"


def test_route_read_denied_decision_identity_reason_failure_class_none() -> None:
    """check_access denied with an identity reason -> failure_class None.

    Identity/Gate-0a reasons are owned by BL-062; the producer never
    classifies them here (the field is omitted from the wire).
    """
    decision = _make_decision("denied", reason="unknown_client")
    router, _, _ = _make_router(decision=decision)

    result = router.route_read("c1", "list", opr.ListParams(path="/x"))

    assert result.outcome == "denied"
    assert result.reason == "unknown_client"
    assert result.failure_class is None


@pytest.mark.parametrize("action,params,reason,expected_fc", [
    ("read", opr.ReadFileParams(path="/x"), "not_a_file", "not_a_file"),
    ("list", opr.ListParams(path="/x"), "path_not_found", "path_not_found"),
    (
        "read_preview",
        opr.ReadPreviewParams(path="/x"),
        "session_request_recently_denied",
        "session_recently_denied",
    ),
])
def test_route_read_denied_ap2_reasons_produce_structured_issue(
    action, params, reason, expected_fc,
) -> None:
    """End-to-end: a denied AccessDecision carrying one of the three
    newly-mapped reasons projects (route_read -> read_to_wire, the adapter
    path) to a WireResult with a POPULATED structured Issue -- not merely a
    bare reason in meta. outcome='denied' passes _issue_for's outcome gate
    ({'error','denied'}) directly, so this holds independent of AP-4's pending
    gate-widening for rejected/expired."""
    decision = _make_decision("denied", reason=reason, action=action)
    router, _, _ = _make_router(decision=decision)

    routed = router.route_read("c1", action, params)
    assert routed.outcome == "denied"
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


def test_route_read_not_a_directory_denied() -> None:
    """NotADirectoryError from file_ops -> denied/not_a_directory + failure_class."""
    router, _, _ = _make_router(file_ops_raises=NotADirectoryError("not a dir"))

    result = router.route_read("c1", "list", opr.ListParams(path="/x"))

    assert result.outcome == "denied"
    assert result.reason == "not_a_directory"
    assert result.failure_class == "not_a_directory"
    assert result.diagnostics.get("race_after_access_check") is True


def test_route_read_is_directory_denied() -> None:
    """IsADirectoryError from file_ops -> denied/is_directory + failure_class."""
    router, _, _ = _make_router(file_ops_raises=IsADirectoryError("is a dir"))

    result = router.route_read("c1", "list", opr.ListParams(path="/x"))

    assert result.outcome == "denied"
    assert result.reason == "is_directory"
    assert result.failure_class == "is_directory"
    assert result.diagnostics.get("race_after_access_check") is True
