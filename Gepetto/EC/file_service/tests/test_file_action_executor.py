"""FileActionExecutor (BL-165 WO-3-C): prepare = containment facts with the D0
tokens, execute = the router's FileOperations / WriteExecutor calls, and the
composition-root registry. Temp workspaces only; no governance DB at all."""

from __future__ import annotations

import ast
import hashlib
import os
import sqlite3
from pathlib import Path

import pytest

from Gepetto.EC.contracts.containment import (
    ContainmentReason,
    EndpointRole,
    TargetKind,
)
from Gepetto.EC.contracts.domains import fileops
from Gepetto.EC.contracts.domains import fileops as _fileops
from Gepetto.EC.contracts.execution import (
    ExecutionScope,
    Executor,
    PreparationRefusal,
    PreparedExecution,
)
from Gepetto.EC.contracts.executor_registry import ExecutorRegistrationError
from Gepetto.EC.file_service import access_service, path_resolver
from Gepetto.EC.file_service import file_action_executor as fae
from Gepetto.EC.file_service.file_action_executor import (
    CLUSTER_ACTIONS,
    FILE_ACTIONS,
    ApprovedWrite,
    FileActionExecutor,
    FileActionFault,
    build_file_access_registry,
    legacy_reason_text,
)
from Gepetto.EC.file_service.file_ops import EditOperation, FileOperations, MovePlan
from Gepetto.EC.file_service.write_executor import WriteExecutor
from Gepetto.M2.flow import operation_params as op

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def ex() -> FileActionExecutor:
    file_ops = FileOperations()
    return FileActionExecutor(file_ops, WriteExecutor(file_ops=file_ops))


@pytest.fixture
def ws(tmp_path) -> Path:
    """<tmp>/ws is the client root; <tmp>/outside sits beside it."""
    root = tmp_path / "ws"
    (root / "sub").mkdir(parents=True)
    (root / "a.txt").write_bytes(b"alpha\nbeta\ngamma\n")
    (root / "b.txt").write_bytes(b"bravo\n")
    (root / "sub" / "c.txt").write_bytes(b"charlie needle\n")
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "secret.txt").write_bytes(b"outside\n")
    return root


def _scope(root, **kw) -> ExecutionScope:
    base = dict(client_id="internal_2", workspace_root=str(root), max_lines=0,
                max_bytes=0, channel="http")
    base.update(kw)
    return ExecutionScope(**base)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# Shape + registry
# ---------------------------------------------------------------------------


def test_actions_are_the_cluster_minus_read_multi():
    assert "read_multi" in CLUSTER_ACTIONS
    assert FILE_ACTIONS == CLUSTER_ACTIONS - {"read_multi"}
    assert len(FILE_ACTIONS) == 16


def test_executor_shape(ex):
    assert isinstance(ex, Executor)
    assert ex.cluster == "file_access"
    assert (ex.confinement.workspace_bound, ex.confinement.timeout_s,
            ex.confinement.kills_tree) == (True, None, False)


def test_registry_binds_every_action_to_the_one_executor():
    file_ops = FileOperations()
    reg = build_file_access_registry(file_ops, WriteExecutor(file_ops=file_ops))
    assert reg.actions() == FILE_ACTIONS
    (executor,) = reg.executors()
    assert all(reg.get(a) is executor for a in FILE_ACTIONS)
    with pytest.raises(ExecutorRegistrationError, match="already served"):
        reg.register(FileActionExecutor(file_ops, WriteExecutor(file_ops=file_ops)))
    assert reg.executors() == (executor,)


def test_registry_plus_specials_is_the_routable_vocabulary():
    """The composition invariant AccessService enforces at start: every M2
    routable action is bound, except the declared specials (read_multi)."""
    from Gepetto.M2.flow.action_registry import REGISTRY

    file_ops = FileOperations()
    reg = build_file_access_registry(file_ops, WriteExecutor(file_ops=file_ops))
    assert fae.SPECIAL_ACTIONS == frozenset({"read_multi"})
    assert reg.actions() | fae.SPECIAL_ACTIONS == set(REGISTRY)
    assert not reg.actions() & fae.SPECIAL_ACTIONS


def test_read_multi_and_foreign_actions_are_refused(ex, ws):
    with pytest.raises(ValueError, match="read_multi"):
        ex.prepare(_scope(ws), op.ReadMultiParams(paths=("a.txt",)), action="read_multi")
    with pytest.raises(ValueError, match="ExecutionScope"):
        ex.prepare({"client_id": "x"}, op.ReadFileParams(path="a.txt"), action="read")


def test_access_service_holds_facts_only():
    """BL-165 AC1: the decision moved to the M2 capability gate; the access
    service composes and reports facts -- no client lookup, no grant or
    approval-mode evaluation, no decision entry point left."""
    source = Path(access_service.__file__).read_text(encoding="utf-8")
    for needle in ("get_client", ".grants", "approval_mode", "check_access",
                   "check_move_access", "AccessDecision"):
        assert needle not in source, needle


def test_composition_roots_hold_the_registry(tmp_path):
    """AccessService builds the populated registry once (with the coverage
    invariant); both adapter roots compose their router over it (BL-165 AP-3)."""
    from Gepetto.EC.file_service.adapters import http_adapter, mcp_adapter

    service_source = Path(access_service.__file__).read_text(encoding="utf-8")
    assert "build_file_access_registry(" in service_source
    for module in (http_adapter, mcp_adapter):
        source = Path(module.__file__).read_text(encoding="utf-8")
        assert "OperationRouter.compose(" in source
        assert "build_file_access_registry(" not in source


def _d0_resolution_reason(err: path_resolver.PathResolutionError) -> str:
    """The reason text the pre-AP-3 access gate rendered for a resolver
    refusal (frozen oracle; the gate itself is retired)."""
    if err.code == "outside_client_root":
        return f"workspace_boundary_violation: {err.detail}"
    if err.code in ("root_missing", "root_not_directory"):
        return f"workspace_root_invalid: {err.detail}"
    if err.code == "symlink_endpoint":
        return f"{_fileops.SYMLINK_ENDPOINT.name}: {err.detail}"
    return f"invalid_path: {err.detail}"


# ---------------------------------------------------------------------------
# prepare: one refusal per reachable ContainmentReason, D0 tokens
# ---------------------------------------------------------------------------


def _make_junction(link: Path, target: Path) -> bool:
    target.mkdir(parents=True, exist_ok=True)
    rc = os.system('cmd /c mklink /J "%s" "%s" >nul 2>&1' % (link, target))
    return rc == 0 and link.is_junction()


def _refusal_cases(ws: Path):
    """reason -> (scope, params, action). Every reason prepare can produce."""
    file_root = ws / "a.txt"
    return {
        ContainmentReason.WORKSPACE_ROOT_INVALID: (
            _scope(ws / "no_such_root"), op.ReadFileParams(path="a.txt"), "read"),
        ContainmentReason.WORKSPACE_BOUNDARY_VIOLATION: (
            _scope(ws), op.ReadFileParams(path="../outside/secret.txt"), "read"),
        ContainmentReason.INVALID_PATH: (
            _scope(ws), op.ReadFileParams(path="a\x00.txt"), "read"),
        ContainmentReason.PATH_NOT_FOUND: (
            _scope(ws), op.ListParams(path="no_dir"), "list"),
        ContainmentReason.FILE_NOT_FOUND: (
            _scope(ws), op.ReadFileParams(path="nope.txt"), "read"),
        ContainmentReason.NOT_A_DIRECTORY: (
            _scope(ws), op.ListParams(path="a.txt"), "list"),
        ContainmentReason.NOT_A_FILE: (
            _scope(ws), op.ReadFileParams(path="sub"), "read"),
        "root_not_directory": (
            _scope(file_root), op.ReadFileParams(path="x"), "read"),
    }


@pytest.mark.parametrize("key", [
    ContainmentReason.WORKSPACE_ROOT_INVALID,
    ContainmentReason.WORKSPACE_BOUNDARY_VIOLATION,
    ContainmentReason.INVALID_PATH,
    ContainmentReason.PATH_NOT_FOUND,
    ContainmentReason.FILE_NOT_FOUND,
    ContainmentReason.NOT_A_DIRECTORY,
    ContainmentReason.NOT_A_FILE,
    "root_not_directory",
], ids=lambda k: getattr(k, "value", k))
def test_prepare_refusal_tokens_match_the_access_gate(ex, ws, key):
    scope, params, action = _refusal_cases(ws)[key]
    refusal = ex.prepare(scope, params, action=action)
    assert isinstance(refusal, PreparationRefusal)
    expected = (ContainmentReason.WORKSPACE_ROOT_INVALID
                if key == "root_not_directory" else key)
    assert refusal.reason is expected
    assert not refusal.evidence.contained
    # The exact reason string AccessService emits today.
    resolution = path_resolver.resolve(scope.workspace_root, params.path)
    if isinstance(resolution, path_resolver.PathResolutionError):
        legacy = _d0_resolution_reason(resolution)
    else:
        legacy = expected.value
    assert legacy_reason_text(refusal) == legacy


def test_symlink_endpoint_refusal(ex, ws, tmp_path):
    link = ws / "link_dir"
    if not _make_junction(link, tmp_path / "junction_target"):
        pytest.skip("host cannot create an NTFS junction")
    refusal = ex.prepare(
        _scope(ws), op.MoveParams(source_path="link_dir", destination_path="moved"),
        action="move")
    assert refusal.reason is ContainmentReason.SYMLINK_ENDPOINT
    assert refusal.role is EndpointRole.SOURCE
    err = path_resolver.resolve_move_endpoint(str(ws), "link_dir")
    assert legacy_reason_text(refusal) == _d0_resolution_reason(err)


def test_root_change_tokens_are_never_produced(ex, ws):
    """workspace_root_not_found / _not_directory belong to the root-change
    validation; at access time D0 says workspace_root_invalid (ruling WO-3-C)."""
    produced = set()
    for scope, params, action in _refusal_cases(ws).values():
        produced.add(ex.prepare(scope, params, action=action).reason)
    assert ContainmentReason.WORKSPACE_ROOT_NOT_FOUND not in produced
    assert ContainmentReason.WORKSPACE_ROOT_NOT_DIRECTORY not in produced
    covered = produced | {ContainmentReason.SYMLINK_ENDPOINT}
    assert covered == set(ContainmentReason) - {
        ContainmentReason.WORKSPACE_ROOT_NOT_FOUND,
        ContainmentReason.WORKSPACE_ROOT_NOT_DIRECTORY,
    }


def test_resolver_refusal_never_stats_outside_the_root(ex, ws):
    refusal = ex.prepare(_scope(ws), op.ReadFileParams(path="../outside/secret.txt"),
                         action="read")
    (endpoint,) = refusal.evidence.endpoints
    assert endpoint.resolved_path.endswith("secret.txt")
    assert endpoint.target_kind is None


@pytest.mark.parametrize("action,params", [
    ("write", op.WriteContentParams(path="new/deep.txt", content="x")),
    ("stat", op.StatParams(path="missing.txt")),
    ("find", op.FindParams(path="no_dir", pattern="*.txt")),
    ("edit_range", op.EditRangeParams(path="nope.txt", start=1, end=1,
                                      replacement="x", base_sha256="0" * 64)),
])
def test_actions_without_a_type_check_prepare_on_missing_targets(ex, ws, action, params):
    """check_access applies no existence check to these (D0 order)."""
    prepared = ex.prepare(_scope(ws), params, action=action)
    assert isinstance(prepared, PreparedExecution)
    assert prepared.containment.endpoints[0].target_kind is TargetKind.ABSENT


# ---------------------------------------------------------------------------
# prepare + execute: every action on a temp workspace
# ---------------------------------------------------------------------------


def _ok(ex, ws, action, params, **scope_kw):
    prepared = ex.prepare(_scope(ws, **scope_kw), params, action=action)
    assert isinstance(prepared, PreparedExecution), prepared
    assert prepared.containment.contained
    result = ex.execute(prepared)
    assert result.ok, result
    return prepared, dict(result.payload or {})


def test_list(ex, ws):
    _, payload = _ok(ex, ws, "list", op.ListParams(path="."))
    assert {"a.txt", "b.txt"} <= {f["name"] for f in payload["files"]}


def test_read(ex, ws):
    _, payload = _ok(ex, ws, "read", op.ReadFileParams(path="a.txt"))
    assert payload["content"] == "alpha\nbeta\ngamma\n"


def test_list_respects_the_scope_limits(ex, ws):
    _, payload = _ok(ex, ws, "list", op.ListParams(path="."), max_lines=1)
    assert payload["returned_items"] == 1 < payload["total_items"]


def test_stat(ex, ws):
    _, payload = _ok(ex, ws, "stat", op.StatParams(path="a.txt"))
    assert payload["type"] == "file"


def test_find(ex, ws):
    _, payload = _ok(ex, ws, "find", op.FindParams(path=".", pattern="c.txt"))
    assert any("c.txt" in str(m) for m in payload.get("matches", payload.values()))


def test_read_preview(ex, ws):
    _, payload = _ok(ex, ws, "read_preview", op.ReadPreviewParams(path="a.txt", lines=1))
    assert payload["content"].startswith("alpha")


def test_read_tail(ex, ws):
    _, payload = _ok(ex, ws, "read_tail", op.ReadTailParams(path="a.txt", lines=1))
    assert "gamma" in payload["content"]


def test_read_range(ex, ws):
    _, payload = _ok(ex, ws, "read_range", op.ReadRangeParams(path="a.txt", start=2, end=2))
    assert "beta" in payload["content"]


def test_search_content(ex, ws):
    _, payload = _ok(ex, ws, "search_content",
                     op.SearchContentParams(path=".", query="needle"))
    assert "c.txt" in repr(payload)


def test_tree(ex, ws):
    _, payload = _ok(ex, ws, "tree", op.TreeParams(path="."))
    assert "sub" in repr(payload)


def test_edit_dry_run_never_writes_and_hides_content_after(ex, ws):
    before = (ws / "a.txt").read_bytes()
    _, payload = _ok(ex, ws, "edit_dry_run", op.EditDryRunParams(
        path="a.txt", edits=(EditOperation("beta", "BETA"),)))
    assert "content_after" not in payload and "+BETA" in payload["diff"]
    assert (ws / "a.txt").read_bytes() == before


def test_write(ex, ws):
    _, payload = _ok(ex, ws, "write", op.WriteContentParams(path="new.txt", content="n\n"))
    assert (ws / "new.txt").read_bytes() == b"n\n"
    assert payload["path"] == "new.txt"


def test_append(ex, ws):
    _ok(ex, ws, "append", op.WriteContentParams(path="b.txt", content="more\n"))
    assert (ws / "b.txt").read_bytes() == b"bravo\nmore\n"


def test_edit(ex, ws):
    _, payload = _ok(ex, ws, "edit", op.EditParams(
        path="a.txt", edits=(EditOperation("beta", "BETA"),)))
    assert (ws / "a.txt").read_bytes() == b"alpha\nBETA\ngamma\n"
    assert "content_after" not in payload


def test_edit_range(ex, ws):
    _ok(ex, ws, "edit_range", op.EditRangeParams(
        path="a.txt", start=2, end=2, replacement="BETA\n",
        base_sha256=_sha(ws / "a.txt")))
    assert (ws / "a.txt").read_bytes() == b"alpha\nBETA\ngamma\n"


def test_edit_range_dry_run_never_writes(ex, ws):
    before = (ws / "a.txt").read_bytes()
    _, payload = _ok(ex, ws, "edit_range", op.EditRangeParams(
        path="a.txt", start=2, end=2, replacement="X\n",
        base_sha256=_sha(ws / "a.txt"), dry_run=True))
    assert payload["dry_run"] is True
    assert (ws / "a.txt").read_bytes() == before


def test_delete(ex, ws):
    _ok(ex, ws, "delete", op.DeleteParams(path="b.txt"))
    assert not (ws / "b.txt").exists()


@pytest.mark.skipif(os.name != "nt", reason="governed Move runs on the Windows primitives only")
def test_move_with_two_endpoints(ex, ws):
    prepared, payload = _ok(ex, ws, "move", op.MoveParams(
        source_path="a.txt", destination_path="moved.txt"))
    roles = [e.role for e in prepared.containment.endpoints]
    assert roles == [EndpointRole.SOURCE, EndpointRole.DESTINATION]
    assert isinstance(prepared.artifact, MovePlan)
    assert payload["destination"] == "moved.txt"
    assert (ws / "moved.txt").exists() and not (ws / "a.txt").exists()


# ---------------------------------------------------------------------------
# Move facts in check_move_access order
# ---------------------------------------------------------------------------


def test_move_refusals_follow_the_gate_order(ex, ws):
    s = _scope(ws)
    leaf = ex.prepare(s, op.MoveParams(source_path="a.txt", destination_path="."),
                      action="move")
    assert (leaf.reason, leaf.role) == (ContainmentReason.INVALID_PATH, EndpointRole.DESTINATION)
    assert legacy_reason_text(leaf) == "invalid_path: destination_path names no file"

    # Destination resolution is checked BEFORE source existence.
    out = ex.prepare(s, op.MoveParams(source_path="nope.txt",
                                      destination_path="../outside/x.txt"), action="move")
    assert (out.reason, out.role) == (
        ContainmentReason.WORKSPACE_BOUNDARY_VIOLATION, EndpointRole.DESTINATION)

    missing = ex.prepare(s, op.MoveParams(source_path="nope.txt", destination_path="x.txt"),
                         action="move")
    assert (missing.reason, missing.role) == (ContainmentReason.FILE_NOT_FOUND, EndpointRole.SOURCE)

    into_dir = ex.prepare(s, op.MoveParams(source_path="a.txt", destination_path="sub"),
                          action="move")
    assert (into_dir.reason, into_dir.role) == (ContainmentReason.NOT_A_FILE, EndpointRole.DESTINATION)


def test_move_plan_refusal_is_typed(ex, ws):
    refusal = ex.prepare(_scope(ws), op.MoveParams(source_path="a.txt", destination_path="b.txt"),
                         action="move")
    assert refusal.reason is None
    assert refusal.failure is fileops.DESTINATION_EXISTS
    assert refusal.evidence.contained
    assert legacy_reason_text(refusal) == "destination_exists"


# ---------------------------------------------------------------------------
# Typed refusals, faults, approved writes
# ---------------------------------------------------------------------------


def test_edit_range_stale_and_invalid_range_are_typed_refusals(ex, ws):
    s = _scope(ws)
    stale = ex.execute(ex.prepare(s, op.EditRangeParams(
        path="a.txt", start=1, end=1, replacement="x\n", base_sha256="0" * 64),
        action="edit_range"))
    assert (stale.outcome, stale.failure) == ("refused", fileops.STALE_BASE)
    assert stale.payload is None
    bad = ex.execute(ex.prepare(s, op.EditRangeParams(
        path="a.txt", start=9, end=9, replacement="x\n", base_sha256=_sha(ws / "a.txt")),
        action="edit_range"))
    assert bad.failure is fileops.INVALID_RANGE
    assert dict(bad.payload) == {"line_count": 3}


def test_post_prepare_disappearance_is_a_race_fault(ex, ws):
    prepared = ex.prepare(_scope(ws), op.ReadFileParams(path="b.txt"), action="read")
    (ws / "b.txt").unlink()
    with pytest.raises(FileActionFault) as fault:
        ex.execute(prepared)
    assert (fault.value.token, fault.value.race) == ("file_not_found", True)


def test_edit_range_on_missing_target_is_a_race_fault(ex, ws):
    prepared = ex.prepare(_scope(ws), op.EditRangeParams(
        path="nope.txt", start=1, end=1, replacement="x", base_sha256="0" * 64),
        action="edit_range")
    with pytest.raises(FileActionFault) as fault:
        ex.execute(prepared)
    assert (fault.value.token, fault.value.race) == ("file_not_found", True)


def _approved(ex, ws, action, path, content, sha=None):
    """An approved pending write re-enters through prepare + execute."""
    scope = _scope(ws)
    prepared = ex.prepare(scope, op.DeleteParams(path=path) if action == "delete"
                          else op.WriteContentParams(path=path, content=content or ""),
                          action=action if action != "edit" else "write")
    return ex.execute(PreparedExecution(
        client_id=scope.client_id, action=action, cluster="file_access",
        params=ApprovedWrite(path=path, content=content, expected_sha256=sha),
        containment=prepared.containment, scope=scope,
    ))


def test_approved_writes_run_through_execute(ex, ws):
    assert _approved(ex, ws, "write", "a.txt", "w\n", _sha(ws / "a.txt")).ok
    assert (ws / "a.txt").read_bytes() == b"w\n"
    drifted = _approved(ex, ws, "edit", "a.txt", "e\n", "f" * 64)
    assert drifted.failure is fileops.STALE_BASE
    assert (ws / "a.txt").read_bytes() == b"w\n"
    assert _approved(ex, ws, "delete", "b.txt", None, _sha(ws / "b.txt")).ok
    assert not (ws / "b.txt").exists()


def test_execute_detailed_keeps_the_producer_message(ex, ws):
    detail = ex.execute_detailed(ex.prepare(_scope(ws), op.EditRangeParams(
        path="a.txt", start=1, end=1, replacement="x\n", base_sha256="0" * 64),
        action="edit_range"))
    assert detail.result.failure is fileops.STALE_BASE
    assert detail.message


def test_execute_needs_the_prepared_scope(ex, ws):
    prepared = ex.prepare(_scope(ws), op.ReadFileParams(path="a.txt"), action="read")
    bare = PreparedExecution(client_id=prepared.client_id, action="read",
                             cluster="file_access", params=prepared.params,
                             containment=prepared.containment)
    with pytest.raises(ValueError, match="scope"):
        ex.execute(bare)


# ---------------------------------------------------------------------------
# prepare never touches MK
# ---------------------------------------------------------------------------


def test_prepare_never_touches_a_database(ex, ws, monkeypatch):
    from Gepetto.MK.governance import store as mk_store

    def boom(*a, **k):
        raise AssertionError("prepare touched a database / MK")

    monkeypatch.setattr(sqlite3, "connect", boom)
    monkeypatch.setattr(mk_store.MKStore, "__init__", boom)
    monkeypatch.setattr(mk_store.MKStore, "get_client", boom)
    s = _scope(ws)
    for action, params in [
        ("read", op.ReadFileParams(path="a.txt")),
        ("read", op.ReadFileParams(path="../outside/secret.txt")),
        ("list", op.ListParams(path="no_dir")),
        ("write", op.WriteContentParams(path="n.txt", content="x")),
        ("move", op.MoveParams(source_path="a.txt", destination_path="b.txt")),
        ("move", op.MoveParams(source_path="a.txt", destination_path="m.txt")),
    ]:
        ex.prepare(s, params, action=action)


def test_executor_module_imports_no_mk_or_m2():
    tree = ast.parse(Path(fae.__file__).read_text(encoding="utf-8"))
    names = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    names |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    prefixes = tuple(".".join(("Gepetto", p)) for p in ("MK", "M2"))
    assert not {n for n in names if n.startswith(prefixes)}
