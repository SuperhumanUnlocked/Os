# ---
# Header_Standard: "V1.4"
# Title: "Operation Router route_write Tests"
# DocType: "Code"
# CodeType: "Tests"
# System: "Gepetto"
# Component: "Gepetto.M2.Flow.OperationRouter.Tests.Write"
# FilePath: "Gepetto/M2/flow/tests/test_operation_router_write.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Behavioral tests for OperationRouter.route_write (BL-058 AP-3.2).
#   Covers write/append/delete via auto-approve + pending workflow.
#   Edit is deferred to AP-3.3.
# DocID: "bl058-op-router-write-tests-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Flow.OperationRouter"
# DependsOn:
#   - "pip:pytest"
# ---

"""Behavioral tests for route_write (BL-058 AP-3.2)."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, Mock

import pytest

from Gepetto.EC.file_service.access_service import AccessDecision
from Gepetto.EC.file_service.file_ops import PathValidationError
from Gepetto.EC.file_service.path_resolver import (
    PathResolutionError,
    ResolvedPath,
)
# `opr` below is operation_params (param dataclasses; canonical home,
# BL-070 AP-C). OperationRouter comes from operation_router via op_router.
from Gepetto.M2.flow import operation_params as opr
from Gepetto.M2.flow import operation_router as op_router


def _make_decision(status: str, **overrides: Any) -> AccessDecision:
    """Build an AccessDecision with sane defaults plus overrides."""
    defaults: dict[str, Any] = {
        "status": status,
        "client_id": "c1",
        "client_type": "external",
        "action": "write",
        "path": "/x",
        "reason": None,
        "request_id": None,
        "expires_at": None,
        "meta": None,
        "resolved_path": "/abs/x",
        "client_workspace_root": "/abs",
        "requested_path_kind": "relative",
        "approval_mode": "auto",
        "approval_outcome": "approved",
    }
    defaults.update(overrides)
    return AccessDecision(**defaults)


@pytest.fixture(autouse=True)
def _patch_path_resolver(monkeypatch):
    """BL-060 AP-4b: route_write resolves the boundary via the module-level
    PathResolver before dispatch. Replace it with a mock the harness drives;
    real resolution against the synthetic '/abs' root is not the unit under
    test here (covered by test_path_resolver.py)."""
    monkeypatch.setattr(op_router, "resolve_path", MagicMock(name="resolve_path"))


def _make_router(
    *,
    decision: AccessDecision | None = None,
    check_access_raises: Exception | None = None,
    file_ops_returns: dict[str, Any] | None = None,
    file_ops_raises: dict[str, Exception] | None = None,
    hub_request_id: str = "req_abc123",
    hub_raises: Exception | None = None,
    target_exists: bool = True,
    target_is_dir: bool = False,
    hash_raises: Exception | None = None,
    hash_value: str = "sha256:deadbeef",
    resolve_error: PathResolutionError | None = None,
) -> tuple[op_router.OperationRouter, MagicMock, MagicMock, MagicMock]:
    """Build a router with mocked dependencies.

    Returns (router, access_service, file_ops, confirmation_hub).

    file_ops_returns/file_ops_raises: per-method dict keyed by method name
    (write_file/append_file/delete_file). Default returns: dicts with
    status=success. Default raises: none.
    """
    access_service = MagicMock()
    file_ops = MagicMock()
    confirmation_hub = MagicMock()

    if check_access_raises is not None:
        access_service.check_access.side_effect = check_access_raises
    else:
        access_service.check_access.return_value = (
            decision if decision is not None else _make_decision("allow")
        )

    # Configure write/append/delete defaults.
    defaults = {
        "write_file": {"status": "success", "path": "x", "bytes_written": 10},
        "append_file": {"status": "success", "path": "x", "bytes_written": 5},
        "delete_file": {"path": "x", "bytes_deleted": 7},
    }
    for method_name, default_return in defaults.items():
        method = getattr(file_ops, method_name)
        if file_ops_raises and method_name in file_ops_raises:
            method.side_effect = file_ops_raises[method_name]
        elif file_ops_returns and method_name in file_ops_returns:
            method.return_value = file_ops_returns[method_name]
        else:
            method.return_value = default_return

    # Configure the (patched) PathResolver + calculate_file_hash for pending.
    # The router calls op_router.resolve_path(root, path) at dispatch entry and
    # consumes the result: a ResolvedPath whose .absolute carries the
    # exists/is_dir knobs, or a PathResolutionError (boundary race) when
    # resolve_error is set. file_ops is stateless (BL-060 AP-4b) and no longer
    # owns path validation.
    target_mock = MagicMock()
    target_mock.exists.return_value = target_exists
    target_mock.is_dir.return_value = target_is_dir
    if resolve_error is not None:
        op_router.resolve_path.return_value = resolve_error
    else:
        op_router.resolve_path.return_value = ResolvedPath(
            absolute=target_mock, relative="x", client_root=Path("/abs"),
        )

    if hash_raises is not None:
        file_ops.calculate_file_hash.side_effect = hash_raises
    else:
        file_ops.calculate_file_hash.return_value = hash_value

    # Configure hub.
    if hub_raises is not None:
        confirmation_hub.create_request.side_effect = hub_raises
    else:
        confirmation_hub.create_request.return_value = hub_request_id

    router = op_router.OperationRouter(
        access_service=access_service,
        file_ops=file_ops,
        confirmation_hub=confirmation_hub,
    )
    return router, access_service, file_ops, confirmation_hub


# ----------------------------------------------------------------------
# Step 1 validation tests
# ----------------------------------------------------------------------

def test_route_write_unknown_action_denied() -> None:
    """Unknown action denied without consulting check_access."""
    router, access_service, _, _ = _make_router()
    result = router.route_write(
        client_id="c1",
        action="bogus",
        params=opr.WriteContentParams(path="/x", content="y"),
    )
    assert result.outcome == "denied"
    assert result.reason == "unknown_action"
    assert not access_service.check_access.called


def test_route_write_action_param_mismatch() -> None:
    """Action/params type mismatch returns error/action_param_mismatch."""
    router, _, _, _ = _make_router()
    result = router.route_write(
        client_id="c1",
        action="write",
        params=opr.DeleteParams(path="/x"),  # wrong type for write
    )
    assert result.outcome == "error"
    assert result.failure_class == "action_param_mismatch"


def test_route_write_edit_dispatches_to_edit_helper() -> None:
    """Edit action is routed through _dispatch_edit (smoke test)."""
    router, _, file_ops, _ = _make_router(decision=_make_decision("allow"))
    file_ops.edit_file.return_value = {
        "path": "x",
        "content_after": "new",
        "diff": "-a\n+b",
        "edits_applied": 1,
    }
    from Gepetto.EC.file_service.file_ops import EditOperation

    result = router.route_write(
        client_id="c1",
        action="edit",
        params=opr.EditParams(
            path="/x",
            edits=(EditOperation("a", "b"),),
        ),
    )
    # No more unsupported_action for edit.
    assert result.outcome == "success"
    assert result.failure_class is None


# ----------------------------------------------------------------------
# check_access exception + status branching
# ----------------------------------------------------------------------

def test_route_write_check_access_exception_fail_closed() -> None:
    """check_access exception maps to error/s1_unavailable."""
    router, _, _, _ = _make_router(check_access_raises=RuntimeError("db down"))
    result = router.route_write(
        client_id="c1",
        action="write",
        params=opr.WriteContentParams(path="/x", content="y"),
    )
    assert result.outcome == "error"
    assert result.failure_class == "s1_unavailable"


def test_route_write_denied_propagates_reason() -> None:
    """denied decision propagates reason + diagnostics."""
    decision = _make_decision("denied", reason="boundary_violation")
    router, _, _, _ = _make_router(decision=decision)
    result = router.route_write(
        client_id="c1",
        action="write",
        params=opr.WriteContentParams(path="/x", content="y"),
    )
    assert result.outcome == "denied"
    assert result.reason == "boundary_violation"
    assert result.diagnostics  # populated from decision


def test_route_write_unexpected_session_required() -> None:
    """session_required on write maps to error/unexpected_session_required_on_write."""
    decision = _make_decision("session_required")
    router, _, _, _ = _make_router(decision=decision)
    result = router.route_write(
        client_id="c1",
        action="write",
        params=opr.WriteContentParams(path="/x", content="y"),
    )
    assert result.outcome == "error"
    assert result.failure_class == "unexpected_session_required_on_write"


def test_route_write_unknown_status_access_decision_error() -> None:
    """Unknown decision.status maps to error/access_decision_error."""
    decision = _make_decision("weird_status")
    router, _, _, _ = _make_router(decision=decision)
    result = router.route_write(
        client_id="c1",
        action="write",
        params=opr.WriteContentParams(path="/x", content="y"),
    )
    assert result.outcome == "error"
    assert result.failure_class == "access_decision_error"


# ----------------------------------------------------------------------
# Auto-approve success paths
# ----------------------------------------------------------------------

PRODUCTIVE_WRITE_ACTIONS = [
    ("write", opr.WriteContentParams(path="/x", content="y"), "write_file"),
    ("append", opr.WriteContentParams(path="/x", content="y"), "append_file"),
    ("delete", opr.DeleteParams(path="/x"), "delete_file"),
]


@pytest.mark.parametrize("action,params,fileops_method", PRODUCTIVE_WRITE_ACTIONS)
def test_route_write_auto_approve_success(action, params, fileops_method) -> None:
    """Each auto-approved write action dispatches to the correct file_ops method."""
    router, _, file_ops, hub = _make_router(decision=_make_decision("allow"))
    result = router.route_write(client_id="c1", action=action, params=params)

    assert result.outcome == "success"
    assert result.data is not None
    assert isinstance(result.data, dict)
    assert getattr(file_ops, fileops_method).called
    assert not hub.create_request.called  # auto-approve must not call hub


# ----------------------------------------------------------------------
# Auto-approve error paths
# ----------------------------------------------------------------------

@pytest.mark.parametrize("action,params,fileops_method", PRODUCTIVE_WRITE_ACTIONS)
def test_route_write_auto_approve_path_validation_error(
    action, params, fileops_method,
) -> None:
    """PathValidationError from file_ops -> denied/path_validation_error/race."""
    router, _, _, _ = _make_router(
        decision=_make_decision("allow"),
        file_ops_raises={fileops_method: PathValidationError("escape")},
    )
    result = router.route_write(client_id="c1", action=action, params=params)
    assert result.outcome == "denied"
    assert result.reason == "path_validation_error"
    assert result.diagnostics.get("race_after_access_check") is True


def test_route_write_auto_approve_append_file_not_found() -> None:
    """FileNotFoundError on append -> denied/file_not_found/race."""
    router, _, _, _ = _make_router(
        decision=_make_decision("allow"),
        file_ops_raises={"append_file": FileNotFoundError("gone")},
    )
    result = router.route_write(
        client_id="c1",
        action="append",
        params=opr.WriteContentParams(path="/x", content="y"),
    )
    assert result.outcome == "denied"
    assert result.reason == "file_not_found"
    assert result.diagnostics.get("race_after_access_check") is True


def test_route_write_auto_approve_delete_file_not_found() -> None:
    """FileNotFoundError on delete -> denied/file_not_found/race."""
    router, _, _, _ = _make_router(
        decision=_make_decision("allow"),
        file_ops_raises={"delete_file": FileNotFoundError("gone")},
    )
    result = router.route_write(
        client_id="c1",
        action="delete",
        params=opr.DeleteParams(path="/x"),
    )
    assert result.outcome == "denied"
    assert result.reason == "file_not_found"


def test_route_write_auto_approve_delete_is_directory() -> None:
    """IsADirectoryError on delete -> denied/is_directory/race."""
    router, _, _, _ = _make_router(
        decision=_make_decision("allow"),
        file_ops_raises={"delete_file": IsADirectoryError("is dir")},
    )
    result = router.route_write(
        client_id="c1",
        action="delete",
        params=opr.DeleteParams(path="/x"),
    )
    assert result.outcome == "denied"
    assert result.reason == "is_directory"
    assert result.diagnostics.get("race_after_access_check") is True


def test_route_write_auto_approve_generic_exception() -> None:
    """Generic Exception from file_ops -> error/operation_failed."""
    router, _, _, _ = _make_router(
        decision=_make_decision("allow"),
        file_ops_raises={"write_file": RuntimeError("disk full")},
    )
    result = router.route_write(
        client_id="c1",
        action="write",
        params=opr.WriteContentParams(path="/x", content="y"),
    )
    assert result.outcome == "error"
    assert result.failure_class == "operation_failed"


# ----------------------------------------------------------------------
# Pending workflow
# ----------------------------------------------------------------------

@pytest.mark.parametrize("action,params,fileops_method", PRODUCTIVE_WRITE_ACTIONS)
def test_route_write_pending_creates_hub_request(
    action, params, fileops_method,
) -> None:
    """Pending decision routes through hub.create_request and returns request_id."""
    router, _, file_ops, hub = _make_router(
        decision=_make_decision("pending_confirmation"),
        target_exists=True,
        target_is_dir=False,
    )
    result = router.route_write(client_id="c1", action=action, params=params)

    assert result.outcome == "pending_confirmation"
    assert result.request_id == "req_abc123"
    assert hub.create_request.called
    # Hub must receive the literal action (no edit-style rewriting in 3.2).
    call_kwargs = hub.create_request.call_args.kwargs
    assert call_kwargs["action"] == action
    # Block-3 carrier: router forwards the per-client root snapshot verbatim.
    assert call_kwargs["client_root_at_request"] == "/abs"
    # No file_ops mutation in pending path.
    assert not getattr(file_ops, fileops_method).called


@pytest.mark.parametrize("action,params", [
    ("write", opr.WriteContentParams(path="/x", content="y")),
    ("append", opr.WriteContentParams(path="/x", content="y")),
    ("delete", opr.DeleteParams(path="/x")),
])
def test_route_write_pending_no_filesystem_mutation(action, params) -> None:
    """Pending path must not touch write_file/append_file/delete_file."""
    router, _, file_ops, _ = _make_router(
        decision=_make_decision("pending_confirmation"),
    )
    router.route_write(client_id="c1", action=action, params=params)
    assert not file_ops.write_file.called
    assert not file_ops.append_file.called
    assert not file_ops.delete_file.called


def test_route_write_pending_hub_exception_fail_closed() -> None:
    """hub.create_request exception -> error/hub_unavailable."""
    router, _, _, _ = _make_router(
        decision=_make_decision("pending_confirmation"),
        hub_raises=RuntimeError("hub down"),
    )
    result = router.route_write(
        client_id="c1",
        action="write",
        params=opr.WriteContentParams(path="/x", content="y"),
    )
    assert result.outcome == "error"
    assert result.failure_class == "hub_unavailable"


def test_route_write_pending_hash_exception_fail_closed() -> None:
    """calculate_file_hash exception (when needed) -> error/hash_unavailable."""
    router, _, _, _ = _make_router(
        decision=_make_decision("pending_confirmation"),
        target_exists=True,
        hash_raises=OSError("io error"),
    )
    # append always needs pre-hash (existing target)
    result = router.route_write(
        client_id="c1",
        action="append",
        params=opr.WriteContentParams(path="/x", content="y"),
    )
    assert result.outcome == "error"
    assert result.failure_class == "hash_unavailable"


def test_route_write_pending_append_target_missing_denied() -> None:
    """Pending append on missing target -> denied/file_not_found/race (defense in depth)."""
    router, _, _, _ = _make_router(
        decision=_make_decision("pending_confirmation"),
        target_exists=False,
    )
    result = router.route_write(
        client_id="c1",
        action="append",
        params=opr.WriteContentParams(path="/x", content="y"),
    )
    assert result.outcome == "denied"
    assert result.reason == "file_not_found"
    assert result.diagnostics.get("race_after_access_check") is True


def test_route_write_pending_delete_target_missing_denied() -> None:
    """Pending delete on missing target -> denied/file_not_found/race."""
    router, _, _, _ = _make_router(
        decision=_make_decision("pending_confirmation"),
        target_exists=False,
    )
    result = router.route_write(
        client_id="c1",
        action="delete",
        params=opr.DeleteParams(path="/x"),
    )
    assert result.outcome == "denied"
    assert result.reason == "file_not_found"


def test_route_write_pending_delete_directory_denied() -> None:
    """Pending delete on directory target -> denied/is_directory/race."""
    router, _, _, _ = _make_router(
        decision=_make_decision("pending_confirmation"),
        target_exists=True,
        target_is_dir=True,
    )
    result = router.route_write(
        client_id="c1",
        action="delete",
        params=opr.DeleteParams(path="/x"),
    )
    assert result.outcome == "denied"
    assert result.reason == "is_directory"


def test_route_write_pending_write_no_pre_hash_if_not_exists() -> None:
    """Pending write into non-existent target passes pre_hash=None."""
    router, _, _, hub = _make_router(
        decision=_make_decision("pending_confirmation"),
        target_exists=False,
    )
    result = router.route_write(
        client_id="c1",
        action="write",
        params=opr.WriteContentParams(path="/new.txt", content="y"),
    )
    assert result.outcome == "pending_confirmation"
    call_kwargs = hub.create_request.call_args.kwargs
    assert call_kwargs["target_pre_hash"] is None


def test_route_write_pending_write_existing_target_has_pre_hash() -> None:
    """Pending write onto existing target sends a pre_hash."""
    router, _, _, hub = _make_router(
        decision=_make_decision("pending_confirmation"),
        target_exists=True,
        hash_value="sha256:cafe",
    )
    router.route_write(
        client_id="c1",
        action="write",
        params=opr.WriteContentParams(path="/x", content="y"),
    )
    call_kwargs = hub.create_request.call_args.kwargs
    assert call_kwargs["target_pre_hash"] == "sha256:cafe"


def test_route_write_pending_resolve_error_denied() -> None:
    """PathResolver returning a boundary error -> denied/path_validation_error/race.

    BL-060 AP-4b: the boundary check moved from file_ops.validate_and_resolve_path
    (which raised) to the module-level PathResolver (which returns a typed
    PathResolutionError). The router maps that to the same denied/race shape.
    """
    router, _, _, _ = _make_router(
        decision=_make_decision("pending_confirmation"),
        resolve_error=PathResolutionError(
            "outside_client_root", "../etc", "/abs", "resolved path escapes client_root",
        ),
    )
    result = router.route_write(
        client_id="c1",
        action="write",
        params=opr.WriteContentParams(path="../etc", content="y"),
    )
    assert result.outcome == "denied"
    assert result.reason == "path_validation_error"
    assert result.diagnostics.get("race_after_access_check") is True


def test_route_write_diagnostics_propagated() -> None:
    """Diagnostics dict from AccessDecision is propagated to result."""
    decision = _make_decision(
        "allow",
        resolved_path="/abs/foo",
        client_workspace_root="/abs",
        approval_mode="auto",
        approval_outcome="approved",
    )
    router, _, _, _ = _make_router(decision=decision)
    result = router.route_write(
        client_id="c1",
        action="write",
        params=opr.WriteContentParams(path="foo", content="y"),
    )
    assert result.diagnostics.get("resolved_path") == "/abs/foo"
    assert result.diagnostics.get("approval_mode") == "auto"


def test_route_write_pending_hub_receives_delete_action_with_none_content() -> None:
    """Pending delete: hub gets action=delete and content=None."""
    router, _, _, hub = _make_router(
        decision=_make_decision("pending_confirmation"),
        target_exists=True,
    )
    router.route_write(
        client_id="c1",
        action="delete",
        params=opr.DeleteParams(path="/x"),
    )
    call_kwargs = hub.create_request.call_args.kwargs
    assert call_kwargs["action"] == "delete"
    assert call_kwargs["content"] is None


# ----------------------------------------------------------------------
# AP-5.1: pending-confirmation companion fields in meta.
# ----------------------------------------------------------------------

@pytest.mark.parametrize("action,params", [
    ("write", opr.WriteContentParams(path="/x", content="y")),
    ("append", opr.WriteContentParams(path="/x", content="y")),
    ("delete", opr.DeleteParams(path="/x")),
])
def test_route_write_pending_meta_carries_expires_in_minutes(action, params) -> None:
    """Pending write/append/delete: meta.expires_in_minutes sourced from hub."""
    router, _, _, hub = _make_router(
        decision=_make_decision("pending_confirmation"),
        target_exists=True,
    )
    hub.timeout_minutes = 45
    result = router.route_write(client_id="c1", action=action, params=params)
    assert result.outcome == "pending_confirmation"
    assert result.meta["expires_in_minutes"] == 45


def test_route_write_pending_delete_meta_carries_target_pre_hash() -> None:
    """Pending delete: meta.target_pre_hash propagated from file_ops."""
    router, _, _, hub = _make_router(
        decision=_make_decision("pending_confirmation"),
        target_exists=True,
        hash_value="sha256:cafe",
    )
    hub.timeout_minutes = 60
    result = router.route_write(
        client_id="c1",
        action="delete",
        params=opr.DeleteParams(path="/x"),
    )
    assert result.outcome == "pending_confirmation"
    assert result.meta["target_pre_hash"] == "sha256:cafe"


@pytest.mark.parametrize("action,params", [
    ("write", opr.WriteContentParams(path="/x", content="y")),
    ("append", opr.WriteContentParams(path="/x", content="y")),
])
def test_route_write_pending_write_append_meta_no_target_pre_hash(action, params) -> None:
    """Pending write/append do not expose target_pre_hash on the wire (alpha symmetry)."""
    router, _, _, hub = _make_router(
        decision=_make_decision("pending_confirmation"),
        target_exists=True,
    )
    hub.timeout_minutes = 60
    result = router.route_write(client_id="c1", action=action, params=params)
    assert result.outcome == "pending_confirmation"
    assert "target_pre_hash" not in result.meta


# ----------------------------------------------------------------------
# Edit dispatch (BL-058 AP-3.3): materialize content_after, then
# auto-approve via write_file or pending with action='edit'.
# ----------------------------------------------------------------------

from Gepetto.EC.file_service.file_ops import EditOperation, EditValidationError


def _edit_result(content_after="new content", diff="-old\n+new"):
    return {
        "path": "x",
        "content_after": content_after,
        "diff": diff,
        "edits_applied": 1,
    }


def test_route_write_edit_auto_approve_success() -> None:
    """Edit auto-approve: edit_file -> write_file(content_after) -> success."""
    router, _, file_ops, _ = _make_router(decision=_make_decision("allow"))
    file_ops.edit_file.return_value = _edit_result()

    result = router.route_write(
        client_id="c1",
        action="edit",
        params=opr.EditParams(
            path="/x",
            edits=(EditOperation("old", "new"),),
        ),
    )
    assert result.outcome == "success"
    assert result.data["diff"] == "-old\n+new"
    assert result.data["edits_applied"] == 1
    # write_file called with content_after.
    file_ops.write_file.assert_called_once()
    call_args = file_ops.write_file.call_args
    assert call_args[0][1] == "new content"


def test_route_write_edit_pending_creates_hub_request_with_edit_action() -> None:
    """Pending edit: hub.create_request gets action='edit' and content_after."""
    router, _, file_ops, hub = _make_router(
        decision=_make_decision("pending_confirmation"),
        target_exists=True,
    )
    file_ops.edit_file.return_value = _edit_result(content_after="new c")

    result = router.route_write(
        client_id="c1",
        action="edit",
        params=opr.EditParams(
            path="/x",
            edits=(EditOperation("old", "new"),),
        ),
    )
    assert result.outcome == "pending_confirmation"
    assert result.request_id == "req_abc123"
    call_kwargs = hub.create_request.call_args.kwargs
    assert call_kwargs["action"] == "edit"   # AP-3.3 / OQ-5: edit verbatim
    assert call_kwargs["content"] == "new c"
    assert call_kwargs["target_pre_hash"] is not None
    # write_file NOT called in pending path.
    assert not file_ops.write_file.called


def test_route_write_edit_pending_no_filesystem_mutation() -> None:
    """Edit pending must not call write_file / append_file / delete_file."""
    router, _, file_ops, _ = _make_router(
        decision=_make_decision("pending_confirmation"),
        target_exists=True,
    )
    file_ops.edit_file.return_value = _edit_result()
    router.route_write(
        client_id="c1",
        action="edit",
        params=opr.EditParams(
            path="/x",
            edits=(EditOperation("old", "new"),),
        ),
    )
    assert not file_ops.write_file.called
    assert not file_ops.append_file.called
    assert not file_ops.delete_file.called


def test_route_write_edit_pending_data_carries_diff_and_meta_carries_expires() -> None:
    """AP-5.1: edit-pending puts diff/edits_applied in data (not diagnostics),
    and expires_in_minutes in meta."""
    router, _, file_ops, hub = _make_router(
        decision=_make_decision("pending_confirmation"),
        target_exists=True,
    )
    hub.timeout_minutes = 30
    file_ops.edit_file.return_value = _edit_result(
        content_after="new c", diff="-a\n+b",
    )
    result = router.route_write(
        client_id="c1",
        action="edit",
        params=opr.EditParams(
            path="/x",
            edits=(EditOperation("old", "new"),),
        ),
    )
    assert result.outcome == "pending_confirmation"
    assert result.data == {"diff": "-a\n+b", "edits_applied": 1}
    assert "diff" not in result.diagnostics
    assert "edits_applied" not in result.diagnostics
    assert result.meta == {"expires_in_minutes": 30}


def test_route_write_edit_validation_error_before_hub() -> None:
    """EditValidationError surfaces before hub is consulted."""
    router, _, file_ops, hub = _make_router(
        decision=_make_decision("pending_confirmation"),
    )
    details = [{"index": 0, "error": "not_found"}]
    file_ops.edit_file.side_effect = EditValidationError(
        "validation failed", details=details,
    )
    result = router.route_write(
        client_id="c1",
        action="edit",
        params=opr.EditParams(
            path="/x",
            edits=(EditOperation("old", "new"),),
        ),
    )
    assert result.outcome == "error"
    assert result.failure_class == "edit_validation_failed"
    assert result.diagnostics.get("edit_details") == details
    assert not hub.create_request.called


def test_route_write_edit_file_not_found_denied() -> None:
    """FileNotFoundError on edit_file -> denied/file_not_found/race."""
    router, _, file_ops, _ = _make_router(decision=_make_decision("allow"))
    file_ops.edit_file.side_effect = FileNotFoundError("gone")
    result = router.route_write(
        client_id="c1",
        action="edit",
        params=opr.EditParams(
            path="/x",
            edits=(EditOperation("old", "new"),),
        ),
    )
    assert result.outcome == "denied"
    assert result.reason == "file_not_found"
    assert result.diagnostics.get("race_after_access_check") is True


def test_route_write_edit_value_error_invalid() -> None:
    """ValueError (binary/too large) -> error/edit_invalid."""
    router, _, file_ops, _ = _make_router(decision=_make_decision("allow"))
    file_ops.edit_file.side_effect = ValueError("binary file")
    result = router.route_write(
        client_id="c1",
        action="edit",
        params=opr.EditParams(
            path="/x",
            edits=(EditOperation("old", "new"),),
        ),
    )
    assert result.outcome == "error"
    assert result.failure_class == "edit_invalid"


def test_route_write_edit_denied_short_circuits() -> None:
    """Edit with denied decision returns denied without calling edit_file."""
    router, _, file_ops, _ = _make_router(
        decision=_make_decision("denied", reason="boundary_violation"),
    )
    result = router.route_write(
        client_id="c1",
        action="edit",
        params=opr.EditParams(
            path="/x",
            edits=(EditOperation("old", "new"),),
        ),
    )
    assert result.outcome == "denied"
    assert result.reason == "boundary_violation"
    assert not file_ops.edit_file.called


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
