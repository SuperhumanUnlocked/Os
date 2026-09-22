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
#   Behavioral tests for OperationRouter.route_write.
#   Covers write/append/delete + edit via auto-approve + pending
#   workflow.
# DocID: "bl058-op-router-write-tests-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Flow.OperationRouter"
# DependsOn:
#   - "pip:pytest"
# ---

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from Gepetto.EC.contracts.governance_vocab import (
    ApprovalMode,
    ApprovalOutcome,
    RequestedPathKind,
)
from Gepetto.EC.file_service.access_service import AccessDecision
from Gepetto.EC.file_service.file_ops import (
    ClientLimits,
    EditOperation,
    EditValidationError,
)
from Gepetto.EC.file_service.path_resolver import (
    PathResolutionError,
    ResolvedPath,
)

# `opr` below is operation_params (param dataclasses; canonical home).
# OperationRouter comes from operation_router via op_router.
from Gepetto.M2.flow import operation_params as opr
from Gepetto.M2.flow import operation_router as op_router


def _make_decision(status: str, **overrides: Any) -> AccessDecision:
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
        "requested_path_kind": RequestedPathKind.RELATIVE,
        "approval_mode": ApprovalMode.AUTO,
        "approval_outcome": ApprovalOutcome.APPROVED,
    }
    defaults.update(overrides)
    return AccessDecision(**defaults)


@pytest.fixture(autouse=True)
def _patch_path_resolver(monkeypatch):
    """route_write resolves the boundary via the module-level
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
    """Returns (router, access_service, file_ops, confirmation_hub).

    file_ops_returns/raises: per-method dict keyed by method name; default
    returns status=success, no raises.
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

    # Real ClientLimits, not a MagicMock: since BL-084 AP-2 the write path
    # reads the client's byte budget to cap the shaped diff, and a Mock
    # attribute compares unorderably against an int. max_bytes=0 is the
    # governance default and resolves to bounds.DEFAULT_BYTE_CEILING, so the
    # fake router caps exactly as an unconfigured real client does.
    access_service.get_client_limits.return_value = ClientLimits(
        max_lines=0, max_bytes=0
    )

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

    # Router consumes op_router.resolve_path -> ResolvedPath (.absolute carries
    # the exists/is_dir knobs), or a PathResolutionError (boundary race) when
    # resolve_error is set.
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

    if hub_raises is not None:
        confirmation_hub.create_request.side_effect = hub_raises
    else:
        confirmation_hub.create_request.return_value = hub_request_id

    # Success default carries both bytes_written and bytes_deleted so
    # write/append and delete reshape without per-test setup. Tests override
    # return_value to drive the reason_code error-mapping branches.
    write_executor = MagicMock()
    write_executor.execute_from_content.return_value = {
        "status": "success",
        "path": "x",
        "bytes_written": 10,
        "bytes_deleted": 7,
    }

    router = op_router.OperationRouter(
        access_service=access_service,
        file_ops=file_ops,
        confirmation_hub=confirmation_hub,
        write_executor=write_executor,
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
    """Edit action is routed through the shared materialized-edit dispatcher."""
    router, _, file_ops, _ = _make_router(decision=_make_decision("allow"))
    file_ops.edit_file.return_value = {
        "path": "x",
        "content_after": "new",
        "diff": "-a\n+b",
        "edits_applied": 1,
        "source_sha256": "a1" * 32,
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
    """Auto-approve dispatches through the WriteExecutor; the core success is
    reshaped to the historical file_ops data shape (wire byte-identical)."""
    router, _, file_ops, hub = _make_router(decision=_make_decision("allow"))
    result = router.route_write(client_id="c1", action=action, params=params)

    assert result.outcome == "success"
    assert router._write_executor.execute_from_content.called
    # Router no longer mutates via file_ops directly on the auto path.
    assert not getattr(file_ops, fileops_method).called
    assert not hub.create_request.called  # auto-approve must not call hub
    # Wire-shape preserved: path always present; byte field per action;
    # the core's delete status/action are dropped for the wire.
    assert result.data["path"] == "x"
    if action == "delete":
        assert result.data["bytes_deleted"] == 7
        assert "action" not in result.data
        assert "status" not in result.data
    else:
        assert result.data["status"] == "success"
        assert result.data["bytes_written"] == 10


# ----------------------------------------------------------------------
# Auto-approve error paths
# ----------------------------------------------------------------------

# Core-error -> RoutedWriteResult mapping. The three "race" reason_codes
# collapse to denied/<reason>/race_after_access_check; operation_failed to
# error/operation_failed. This tests the router's mapping (L3); the reason_code
# *production* is the executor's job (test_write_executor.py, L-EC).
_CORE_ERROR_ROWS = [
    ("path_validation", "denied", "path_validation_error"),
    ("file_not_found", "denied", "file_not_found"),
    ("is_directory", "denied", "is_directory"),
    ("operation_failed", "error", None),
]


@pytest.mark.parametrize("reason_code,outcome,reason", _CORE_ERROR_ROWS)
@pytest.mark.parametrize("action,params", [
    ("write", opr.WriteContentParams(path="/x", content="y")),
    ("delete", opr.DeleteParams(path="/x")),
    ("edit", opr.EditParams(path="/x", edits=(EditOperation("old", "new"),))),
])
def test_route_write_core_error_mapping(
    action, params, reason_code, outcome, reason,
) -> None:
    """Router maps the executor's typed reason_code to the wire shape (3.4).
    Shared by plain auto-write and edit-auto via _core_error_to_routed_write;
    reason_code *production* lives in the executor suite (L-EC). This is L3."""
    router, _, file_ops, _ = _make_router(decision=_make_decision("allow"))
    # edit-auto materializes content_after first, then calls the executor.
    file_ops.edit_file.return_value = _edit_result()
    router._write_executor.execute_from_content.return_value = {
        "status": "error",
        "failure_class": "domain",
        "reason_code": reason_code,
        "error": "boom",
    }
    result = router.route_write(client_id="c1", action=action, params=params)
    assert result.outcome == outcome
    if outcome == "denied":
        assert result.reason == reason
        assert result.diagnostics.get("race_after_access_check") is True
    else:
        assert result.failure_class == "operation_failed"


def test_route_write_append_mixed_newlines_stays_typed() -> None:
    """Auto append keeps mixed_newlines; it is not operation_failed."""
    router, _, _, _ = _make_router(decision=_make_decision("allow"))
    router._write_executor.execute_from_content.return_value = {
        "status": "error",
        "failure_class": "mixed_newlines",
        "reason_code": "mixed_newlines",
        "reason": "Cannot append to file with mixed line endings: x",
        "error": "Cannot append to file with mixed line endings: x",
    }
    result = router.route_write(
        client_id="c1",
        action="append",
        params=opr.WriteContentParams(path="/x", content="y\n"),
    )
    assert result.outcome == "error"
    assert result.failure_class == "mixed_newlines"
    assert result.failure_class != "operation_failed"
    assert result.reason == "Cannot append to file with mixed line endings: x"
    assert result.diagnostics.get("race_after_access_check") is not True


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

    The module-level PathResolver returns a typed PathResolutionError on a
    boundary violation; the router maps that to the denied/race shape.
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
        approval_mode=ApprovalMode.AUTO,
        approval_outcome=ApprovalOutcome.APPROVED,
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
# Pending-confirmation companion fields in meta.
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
# Edit dispatch: materialize content_after, then
# auto-approve via the WriteExecutor or pending with action='edit'.
# ----------------------------------------------------------------------


_SOURCE_SHA = "a1" * 32


def _edit_result(content_after="new content", diff="-old\n+new"):
    """The shape file_ops.edit_file returns. source_sha256 is not optional: it
    is the token the router hands to the executor (auto) or the Hub (pending)
    as the drift guard, so a fake without it would be a fake of a
    materialization that could not be guarded at all."""
    return {
        "path": "x",
        "content_after": content_after,
        "diff": diff,
        "edits_applied": 1,
        "source_sha256": _SOURCE_SHA,
    }


def test_route_write_edit_auto_approve_success() -> None:
    """Edit auto-approve: edit_file materializes content_after, the executor
    writes it under action='edit'; data keeps the edit shape from edit_result."""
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
    assert result.data["source_sha256"] == _SOURCE_SHA
    # Executor receives the materialized content_after under action='edit',
    # guarded by the sha of the snapshot it was materialized FROM (BL-084 M2).
    router._write_executor.execute_from_content.assert_called_once()
    call_kwargs = router._write_executor.execute_from_content.call_args.kwargs
    assert call_kwargs["action"] == "edit"
    assert call_kwargs["content"] == "new content"
    assert call_kwargs["expected_sha256"] == _SOURCE_SHA
    # Router no longer writes content_after directly via file_ops on the auto path.
    assert not file_ops.write_file.called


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
    assert call_kwargs["action"] == "edit"   # edit verbatim
    assert call_kwargs["content"] == "new c"
    # The SAME token the auto path guards on -- one materialization, one base,
    # so approval cannot apply an edit to bytes the edit was not computed from.
    assert call_kwargs["target_pre_hash"] == _SOURCE_SHA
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
    """edit-pending puts diff/edits_applied in data (not diagnostics),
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
    assert result.data == {
        "path": "x",
        "diff": "-a\n+b",
        "diff_truncated": False,
        "diff_bytes": len("-a\n+b".encode("utf-8")),
        "edits_applied": 1,
        "source_sha256": _SOURCE_SHA,
        # A fact about the OPERATOR's view, carried on the requester's answer:
        # the preview cut is independent of the diff cut.
        "preview_truncated": False,
    }
    assert "content_after" not in result.data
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
