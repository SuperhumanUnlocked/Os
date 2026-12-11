"""route_write over the BL-165 four-step: ``gate.precheck`` -> ``prepare`` ->
``gate.authorize`` -> ``execute`` (Permit) or Hub staging (pending).

The gate is a stub that returns the typed decisions a test needs (the gate's
own semantics: os_organism/M2/policy/tests/test_capability_gate.py). Containment is
the REAL FileActionExecutor.prepare over a temp workspace; FileOperations, the
WriteExecutor and the ConfirmationHub are mocks so each test drives the
outcome. A post-containment race (target vanished / replaced) is simulated in
the stub gate's authorize hook -- between prepare and the staging re-checks.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, Callable
from unittest.mock import MagicMock, Mock

import pytest

from os_organism.EC.file_service.file_action_executor import build_file_access_registry
from os_organism.EC.file_service.file_ops import (
    ClientLimits,
    EditOperation,
    EditValidationError,
    FileOperations,
)

# `opr` below is operation_params (param dataclasses; canonical home).
# OperationRouter comes from operation_router via op_router.
from os_organism.M2.flow import operation_params as opr
from os_organism.M2.flow import operation_router as op_router
from os_organism.M2.policy.capability_gate import (
    GateDenial,
    GatePending,
    GateReason,
    Permit,
    Precheck,
)

pytestmark = [
    pytest.mark.os_organism_proof("s1.workspace_path_containment.wiring.m2"),
    pytest.mark.os_organism_proof("m2.confirmation_lifecycle.wiring"),
    pytest.mark.os_organism_proof("m2.routing.oracle"),
]

# An existing file inside the temp workspace (append/delete/edit need one).
FILE = "x.txt"


class _StubGate:
    """precheck -> Precheck (or a configured denial / exception); authorize ->
    a Permit (or the configured decision). ``on_authorize`` runs first --
    the window between containment and the staging re-checks."""

    def __init__(self, root: str) -> None:
        self.root = root
        self.precheck_result: Any = None
        self.precheck_raises: Exception | None = None
        self.decision: Any = None
        self.authorize_raises: Exception | None = None
        self.on_authorize: Callable[[], None] | None = None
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
            capability_id="access_" + action, cluster="file_access", kind="write",
            mode="auto", workspace_root=self.root, channel=channel,
        )

    def authorize(self, target: Any) -> Any:
        self.authorize_calls.append(target)
        if self.on_authorize is not None:
            self.on_authorize()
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


def _confirmation(root: str) -> GatePending:
    # The gate's pending decision carries the client's (freshly read) root.
    return GatePending(
        status="pending_confirmation", reason=GateReason.WRITES_REQUIRE_CONFIRMATION,
        client_id="c1", client_type="external", action="write",
        workspace_root=root, max_lines=0, max_bytes=0,
    )


def _session_required(root: str) -> GatePending:
    return GatePending(
        status="session_required", reason=GateReason.NO_ACTIVE_SESSION_PENDING_APPROVAL,
        client_id="c1", client_type="external", action="write",
        workspace_root=root, max_lines=0, max_bytes=0,
    )


class _Harness:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.gate = _StubGate(str(root))
        self.file_ops = MagicMock(spec=FileOperations)
        self.hub = MagicMock()
        self.hub.create_request.return_value = "req_abc123"
        # Success default carries both bytes_written and bytes_deleted so
        # write/append and delete reshape without per-test setup. Tests
        # override return_value to drive the reason_code error-mapping branches.
        self.write_executor = MagicMock()
        self.write_executor.execute_from_content.return_value = {
            "status": "success",
            "path": "x",
            "bytes_written": 10,
            "bytes_deleted": 7,
        }
        self.router = op_router.OperationRouter(
            gate=self.gate,
            executor_registry=build_file_access_registry(self.file_ops, self.write_executor),
            confirmation_hub=self.hub,
            session_request_store=Mock(),
            channel="mcp",
        )

    def pending(self) -> "_Harness":
        self.gate.decision = _confirmation(str(self.root))
        return self

    def write(self, action: str, params: Any) -> Any:
        return self.router.route_write(client_id="c1", action=action, params=params)


@pytest.fixture
def h(tmp_path: Path) -> _Harness:
    root = tmp_path / "ws"
    root.mkdir()
    (root / FILE).write_text("old\n", encoding="utf-8")
    return _Harness(root)


@pytest.fixture
def fixed_hash(monkeypatch):
    """Pin the staging pre-hash (the router hashes the contained target)."""
    def _set(value: str | None = None, raises: Exception | None = None) -> None:
        def fake(_path):
            if raises is not None:
                raise raises
            return value
        monkeypatch.setattr(op_router.FileOperations, "calculate_file_hash", staticmethod(fake))
    return _set


# ----------------------------------------------------------------------
# Step 1 validation tests
# ----------------------------------------------------------------------

def test_route_write_unknown_action_denied(h) -> None:
    """Unknown action denied without entering the gate."""
    result = h.write("bogus", opr.WriteContentParams(path=FILE, content="y"))
    assert result.outcome == "denied"
    assert result.reason == "unknown_action"
    assert h.gate.precheck_calls == []


def test_route_write_action_param_mismatch(h) -> None:
    """Action/params type mismatch returns error/action_param_mismatch."""
    result = h.write("write", opr.DeleteParams(path=FILE))  # wrong type for write
    assert result.outcome == "error"
    assert result.failure_class == "action_param_mismatch"
    assert h.gate.precheck_calls == []


@pytest.mark.tier_b
def test_route_write_edit_dispatches_to_edit_helper(h) -> None:
    """Edit action is routed through the shared materialized-edit dispatcher."""
    h.file_ops.edit_file.return_value = _edit_result()
    result = h.write("edit", opr.EditParams(path=FILE, edits=(EditOperation("a", "b"),)))
    # No more unsupported_action for edit.
    assert result.outcome == "success"
    assert result.failure_class is None


# ----------------------------------------------------------------------
# Gate exceptions + decision branching
# ----------------------------------------------------------------------

def test_route_write_precheck_exception_fail_closed(h) -> None:
    """precheck exception maps to error/s1_unavailable."""
    h.gate.precheck_raises = RuntimeError("db down")
    result = h.write("write", opr.WriteContentParams(path=FILE, content="y"))
    assert result.outcome == "error"
    assert result.failure_class == "s1_unavailable"


def test_route_write_authorize_exception_fail_closed(h) -> None:
    """authorize exception maps to error/s1_unavailable, nothing executes."""
    h.gate.authorize_raises = RuntimeError("db down")
    result = h.write("write", opr.WriteContentParams(path=FILE, content="y"))
    assert result.outcome == "error"
    assert result.failure_class == "s1_unavailable"
    h.write_executor.execute_from_content.assert_not_called()


def test_route_write_identity_denial_has_no_failure_class(h) -> None:
    """precheck denied -> denied/<token>; write denials carry no failure_class."""
    h.gate.precheck_result = GateDenial(GateReason.UNOCCUPIED_SLOT, "c1")
    result = h.write("write", opr.WriteContentParams(path=FILE, content="y"))
    assert result.outcome == "denied"
    assert result.reason == "unoccupied_slot"
    assert result.failure_class is None
    assert h.gate.authorize_calls == []


def test_route_write_denied_propagates_reason(h) -> None:
    """authorize denied propagates reason + diagnostics."""
    h.gate.decision = GateDenial(GateReason.CLUSTER_NOT_GRANTED, "c1")
    result = h.write("write", opr.WriteContentParams(path=FILE, content="y"))
    assert result.outcome == "denied"
    assert result.reason == "cluster_not_granted"
    assert result.failure_class is None
    assert result.diagnostics  # populated from the decision + containment
    h.write_executor.execute_from_content.assert_not_called()


def test_route_write_containment_refusal_never_reaches_authorize(h) -> None:
    """A path outside the client root is refused by prepare (D0 legacy text)
    before any approval state exists (P9): no authorize, no Hub."""
    h.pending()
    result = h.write("write", opr.WriteContentParams(path="../etc", content="y"))
    assert result.outcome == "denied"
    assert result.reason.startswith("workspace_boundary_violation: ")
    assert h.gate.authorize_calls == []
    assert not h.hub.create_request.called


def test_route_write_unexpected_session_required(h) -> None:
    """session_required on write maps to error/unexpected_session_required_on_write."""
    h.gate.decision = _session_required(str(h.root))
    result = h.write("write", opr.WriteContentParams(path=FILE, content="y"))
    assert result.outcome == "error"
    assert result.failure_class == "unexpected_session_required_on_write"


# ----------------------------------------------------------------------
# Auto-approve success paths
# ----------------------------------------------------------------------

PRODUCTIVE_WRITE_ACTIONS = [
    ("write", opr.WriteContentParams(path=FILE, content="y"), "write_file"),
    ("append", opr.WriteContentParams(path=FILE, content="y"), "append_file"),
    ("delete", opr.DeleteParams(path=FILE), "delete_file"),
]


@pytest.mark.parametrize("action,params,fileops_method", PRODUCTIVE_WRITE_ACTIONS)
def test_route_write_auto_mode_success(h, action, params, fileops_method) -> None:
    """Auto-approve dispatches through the WriteExecutor; the core success is
    reshaped to the historical file_ops data shape (wire byte-identical)."""
    result = h.write(action, params)

    assert result.outcome == "success"
    assert h.write_executor.execute_from_content.called
    # Router never mutates via file_ops directly on the auto path.
    assert not getattr(h.file_ops, fileops_method).called
    assert not h.hub.create_request.called  # auto-approve must not call hub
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


def test_route_write_auto_executes_under_the_permit_root(h) -> None:
    """The executor receives the root the gate just authorized."""
    h.write("write", opr.WriteContentParams(path=FILE, content="y"))
    kwargs = h.write_executor.execute_from_content.call_args.kwargs
    assert kwargs["current_client_root"] == str(h.root)


# ----------------------------------------------------------------------
# Auto-approve error paths
# ----------------------------------------------------------------------

# Core-error -> RoutedWriteResult mapping. The three "race" reason_codes
# collapse to denied/<reason>/race_after_access_check; operation_failed to
# error/operation_failed. This tests the router's mapping (L3); the reason_code
# *production* is the executor's job (test_write_executor.py, L-EC).
_CORE_ERROR_ROWS = [
    ("path_validation", "denied", "path_validation_error",
     "write", opr.WriteContentParams(path=FILE, content="y")),
    ("file_not_found", "denied", "file_not_found",
     "delete", opr.DeleteParams(path=FILE)),
    ("is_directory", "denied", "is_directory",
     "edit", opr.EditParams(path=FILE, edits=(EditOperation("old", "new"),))),
    ("operation_failed", "error", None,
     "write", opr.WriteContentParams(path=FILE, content="y")),
]


@pytest.mark.tier_b
@pytest.mark.parametrize("reason_code,outcome,reason,action,params", _CORE_ERROR_ROWS)
def test_route_write_core_error_mapping(
    h, action, params, reason_code, outcome, reason,
) -> None:
    """Router maps the executor's typed reason_code to the wire shape (3.4).
    Shared by plain auto-write and edit-auto; reason_code *production* lives
    in the executor suite (L-EC). This is L3."""
    # edit-auto materializes content_after first, then calls the executor.
    h.file_ops.edit_file.return_value = _edit_result()
    h.write_executor.execute_from_content.return_value = {
        "status": "error",
        "failure_class": "domain",
        "reason_code": reason_code,
        "error": "boom",
    }
    result = h.write(action, params)
    assert result.outcome == outcome
    if outcome == "denied":
        assert result.reason == reason
        assert result.diagnostics.get("race_after_access_check") is True
    else:
        assert result.failure_class == "operation_failed"


@pytest.mark.tier_b
def test_route_write_append_mixed_newlines_stays_typed(h) -> None:
    """Auto append keeps mixed_newlines; it is not operation_failed."""
    h.write_executor.execute_from_content.return_value = {
        "status": "error",
        "failure_class": "mixed_newlines",
        "reason_code": "mixed_newlines",
        "reason": "Cannot append to file with mixed line endings: x",
        "error": "Cannot append to file with mixed line endings: x",
    }
    result = h.write("append", opr.WriteContentParams(path=FILE, content="y\n"))
    assert result.outcome == "error"
    assert result.failure_class == "mixed_newlines"
    assert result.failure_class != "operation_failed"
    assert result.reason == "Cannot append to file with mixed line endings: x"
    assert result.diagnostics.get("race_after_access_check") is not True


# ----------------------------------------------------------------------
# Pending workflow
# ----------------------------------------------------------------------

@pytest.mark.parametrize("action,params,fileops_method", PRODUCTIVE_WRITE_ACTIONS)
def test_route_write_pending_creates_hub_request(h, action, params, fileops_method) -> None:
    """Pending decision routes through hub.create_request and returns request_id."""
    result = h.pending().write(action, params)

    assert result.outcome == "pending_confirmation"
    assert result.request_id == "req_abc123"
    assert h.hub.create_request.called
    # Hub must receive the literal action (no edit-style rewriting in 3.2).
    call_kwargs = h.hub.create_request.call_args.kwargs
    assert call_kwargs["action"] == action
    # Block-3 carrier: the per-client root snapshot (the precheck's root).
    assert call_kwargs["client_root_at_request"] == str(h.root)
    # No file_ops mutation and no execution in the pending path.
    assert not getattr(h.file_ops, fileops_method).called
    h.write_executor.execute_from_content.assert_not_called()


@pytest.mark.parametrize("action,params", [
    ("write", opr.WriteContentParams(path=FILE, content="y")),
    ("append", opr.WriteContentParams(path=FILE, content="y")),
    ("delete", opr.DeleteParams(path=FILE)),
])
def test_route_write_pending_no_filesystem_mutation(h, action, params) -> None:
    """Pending path must not touch write_file/append_file/delete_file."""
    h.pending().write(action, params)
    assert not h.file_ops.write_file.called
    assert not h.file_ops.append_file.called
    assert not h.file_ops.delete_file.called
    assert (h.root / FILE).read_text(encoding="utf-8") == "old\n"


def test_route_write_pending_hub_exception_fail_closed(h) -> None:
    """hub.create_request exception -> error/hub_unavailable."""
    h.hub.create_request.side_effect = RuntimeError("hub down")
    result = h.pending().write("write", opr.WriteContentParams(path=FILE, content="y"))
    assert result.outcome == "error"
    assert result.failure_class == "hub_unavailable"


def test_route_write_pending_hash_exception_fail_closed(h, fixed_hash) -> None:
    """calculate_file_hash exception (when needed) -> error/hash_unavailable."""
    fixed_hash(raises=OSError("io error"))
    # append always needs pre-hash (existing target)
    result = h.pending().write("append", opr.WriteContentParams(path=FILE, content="y"))
    assert result.outcome == "error"
    assert result.failure_class == "hash_unavailable"


def test_route_write_pending_append_target_gone_denied(h) -> None:
    """Pending append whose target vanished after containment ->
    denied/file_not_found/race (defense in depth)."""
    h.gate.on_authorize = lambda: (h.root / FILE).unlink()
    result = h.pending().write("append", opr.WriteContentParams(path=FILE, content="y"))
    assert result.outcome == "denied"
    assert result.reason == "file_not_found"
    assert result.diagnostics.get("race_after_access_check") is True


def test_route_write_pending_delete_target_gone_denied(h) -> None:
    """Pending delete whose target vanished -> denied/file_not_found/race."""
    h.gate.on_authorize = lambda: (h.root / FILE).unlink()
    result = h.pending().write("delete", opr.DeleteParams(path=FILE))
    assert result.outcome == "denied"
    assert result.reason == "file_not_found"


def test_route_write_pending_delete_replaced_by_directory_denied(h) -> None:
    """Pending delete whose target became a directory -> denied/is_directory/race."""
    def swap() -> None:
        (h.root / FILE).unlink()
        (h.root / FILE).mkdir()
    h.gate.on_authorize = swap
    result = h.pending().write("delete", opr.DeleteParams(path=FILE))
    assert result.outcome == "denied"
    assert result.reason == "is_directory"
    shutil.rmtree(h.root / FILE)


def test_route_write_pending_delete_missing_is_a_containment_refusal(h) -> None:
    """Delete on a target missing at containment time is prepare's refusal
    (not a race): no authorize, no Hub."""
    result = h.pending().write("delete", opr.DeleteParams(path="missing.txt"))
    assert result.outcome == "denied"
    assert result.reason.startswith("file_not_found")
    assert h.gate.authorize_calls == []
    assert not h.hub.create_request.called


@pytest.mark.tier_b
def test_route_write_pending_write_no_pre_hash_if_not_exists(h) -> None:
    """Pending write into non-existent target passes pre_hash=None."""
    result = h.pending().write("write", opr.WriteContentParams(path="new.txt", content="y"))
    assert result.outcome == "pending_confirmation"
    call_kwargs = h.hub.create_request.call_args.kwargs
    assert call_kwargs["target_pre_hash"] is None


def test_route_write_pending_write_existing_target_has_pre_hash(h, fixed_hash) -> None:
    """Pending write onto existing target sends a pre_hash."""
    fixed_hash("sha256:cafe")
    h.pending().write("write", opr.WriteContentParams(path=FILE, content="y"))
    call_kwargs = h.hub.create_request.call_args.kwargs
    assert call_kwargs["target_pre_hash"] == "sha256:cafe"


@pytest.mark.tier_b
def test_route_write_diagnostics_propagated(h) -> None:
    """Diagnostics: the containment facts plus the gate's approval axis."""
    result = h.write("write", opr.WriteContentParams(path="foo", content="y"))
    assert result.diagnostics.get("resolved_path") == str(h.root / "foo")
    assert result.diagnostics.get("client_workspace_root") == str(h.root)
    assert result.diagnostics.get("approval_mode") == "auto"
    assert result.diagnostics.get("approval_outcome") == "approved"


@pytest.mark.tier_b
def test_route_write_pending_hub_receives_delete_action_with_none_content(h) -> None:
    """Pending delete: hub gets action=delete and content=None."""
    h.pending().write("delete", opr.DeleteParams(path=FILE))
    call_kwargs = h.hub.create_request.call_args.kwargs
    assert call_kwargs["action"] == "delete"
    assert call_kwargs["content"] is None


# ----------------------------------------------------------------------
# Pending-confirmation companion fields in meta.
# ----------------------------------------------------------------------

@pytest.mark.tier_b
def test_route_write_pending_meta_carries_expires_in_minutes(h) -> None:
    """Pending write: meta.expires_in_minutes sourced from hub."""
    h.hub.timeout_minutes = 45
    result = h.pending().write("write", opr.WriteContentParams(path=FILE, content="y"))
    assert result.outcome == "pending_confirmation"
    assert result.meta["expires_in_minutes"] == 45


def test_route_write_pending_delete_meta_carries_target_pre_hash(h, fixed_hash) -> None:
    """Pending delete: meta.target_pre_hash propagated from the staging hash."""
    fixed_hash("sha256:cafe")
    h.hub.timeout_minutes = 60
    result = h.pending().write("delete", opr.DeleteParams(path=FILE))
    assert result.outcome == "pending_confirmation"
    assert result.meta["target_pre_hash"] == "sha256:cafe"


@pytest.mark.tier_b
@pytest.mark.parametrize("action,params", [
    ("write", opr.WriteContentParams(path=FILE, content="y")),
    ("append", opr.WriteContentParams(path=FILE, content="y")),
])
def test_route_write_pending_write_append_meta_no_target_pre_hash(h, action, params) -> None:
    """Pending write/append do not expose target_pre_hash on the wire (alpha symmetry)."""
    h.hub.timeout_minutes = 60
    result = h.pending().write(action, params)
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


def _edit(h: _Harness) -> Any:
    return h.write("edit", opr.EditParams(path=FILE, edits=(EditOperation("old", "new"),)))


def test_route_write_edit_auto_approve_success(h) -> None:
    """Edit auto-approve: edit_file materializes content_after, the executor
    writes it under action='edit'; data keeps the edit shape from edit_result."""
    h.file_ops.edit_file.return_value = _edit_result()

    result = _edit(h)
    assert result.outcome == "success"
    assert result.data["diff"] == "-old\n+new"
    assert result.data["edits_applied"] == 1
    assert result.data["source_sha256"] == _SOURCE_SHA
    # Executor receives the materialized content_after under action='edit',
    # guarded by the sha of the snapshot it was materialized FROM (BL-084 M2).
    h.write_executor.execute_from_content.assert_called_once()
    call_kwargs = h.write_executor.execute_from_content.call_args.kwargs
    assert call_kwargs["action"] == "edit"
    assert call_kwargs["content"] == "new content"
    assert call_kwargs["expected_sha256"] == _SOURCE_SHA
    # Router never writes content_after directly via file_ops on the auto path.
    assert not h.file_ops.write_file.called


def test_route_write_edit_pending_creates_hub_request_with_edit_action(h) -> None:
    """Pending edit: hub.create_request gets action='edit' and content_after."""
    h.file_ops.edit_file.return_value = _edit_result(content_after="new c")

    result = _edit(h.pending())
    assert result.outcome == "pending_confirmation"
    assert result.request_id == "req_abc123"
    call_kwargs = h.hub.create_request.call_args.kwargs
    assert call_kwargs["action"] == "edit"   # edit verbatim
    assert call_kwargs["content"] == "new c"
    # The SAME token the auto path guards on -- one materialization, one base,
    # so approval cannot apply an edit to bytes the edit was not computed from.
    assert call_kwargs["target_pre_hash"] == _SOURCE_SHA
    # write_file NOT called in pending path.
    assert not h.file_ops.write_file.called


def test_route_write_edit_pending_no_filesystem_mutation(h) -> None:
    """Edit pending must not call write_file / append_file / delete_file."""
    h.file_ops.edit_file.return_value = _edit_result()
    _edit(h.pending())
    assert not h.file_ops.write_file.called
    assert not h.file_ops.append_file.called
    assert not h.file_ops.delete_file.called
    h.write_executor.execute_from_content.assert_not_called()


@pytest.mark.tier_b
def test_route_write_edit_pending_data_carries_diff_and_meta_carries_expires(h) -> None:
    """edit-pending puts diff/edits_applied in data (not diagnostics),
    and expires_in_minutes in meta."""
    h.hub.timeout_minutes = 30
    h.file_ops.edit_file.return_value = _edit_result(content_after="new c", diff="-a\n+b")
    result = _edit(h.pending())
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


def test_route_write_edit_validation_error_before_hub(h) -> None:
    """EditValidationError surfaces before hub is consulted."""
    details = [{"index": 0, "error": "not_found"}]
    h.file_ops.edit_file.side_effect = EditValidationError("validation failed", details=details)
    result = _edit(h.pending())
    assert result.outcome == "error"
    assert result.failure_class == "edit_validation_failed"
    assert result.diagnostics.get("edit_details") == details
    assert not h.hub.create_request.called


@pytest.mark.tier_b
def test_route_write_edit_file_not_found_denied(h) -> None:
    """FileNotFoundError on edit_file -> denied/file_not_found/race."""
    h.file_ops.edit_file.side_effect = FileNotFoundError("gone")
    result = _edit(h)
    assert result.outcome == "denied"
    assert result.reason == "file_not_found"
    assert result.diagnostics.get("race_after_access_check") is True


@pytest.mark.tier_b
def test_route_write_edit_value_error_invalid(h) -> None:
    """ValueError (binary/too large) -> error/edit_invalid."""
    h.file_ops.edit_file.side_effect = ValueError("binary file")
    result = _edit(h)
    assert result.outcome == "error"
    assert result.failure_class == "edit_invalid"


def test_route_write_edit_denied_short_circuits(h) -> None:
    """Edit with a denied decision returns denied without calling edit_file."""
    h.gate.decision = GateDenial(GateReason.CLUSTER_NOT_GRANTED, "c1")
    result = _edit(h)
    assert result.outcome == "denied"
    assert result.reason == "cluster_not_granted"
    assert not h.file_ops.edit_file.called


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
