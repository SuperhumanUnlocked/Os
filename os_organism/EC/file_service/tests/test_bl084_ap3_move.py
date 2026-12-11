"""Governed Move on the S1/EC side.

Every filesystem claim here is made against a real NTFS path rather than a
mock. Move's whole difficulty is behaviour the filesystem decides -- that a
case-only rename's destination reports `exists()`, that a hardlink is
`samefile` without being a rename, that Windows answers a cross-volume rename
with EXDEV and a sharing violation with winerror 32 -- and a mocked filesystem
would simply agree with whatever the implementation assumed.
"""

from __future__ import annotations

import ast
import os
import string
import tempfile
from pathlib import Path

import pytest

from os_organism.EC.contracts import tool_catalog
from os_organism.EC.contracts.domains import fileops as domain
from os_organism.EC.contracts.execution import PreparationRefusal, PreparedExecution
from os_organism.EC.contracts.tool_failure_contract import (
    _ISSUE_TAXONOMY,
    FailureClass,
    canonical_remediation,
    issue_code_and_class,
)
from os_organism.EC.file_service.access_service import AccessService
from os_organism.EC.file_service.file_action_executor import make_scope
from os_organism.EC.file_service.file_ops import (
    MOVE_DISTINCT,
    MOVE_SAME_OBJECT,
    FileOperations,
    MoveFingerprint,
    MoveReasonError,
    blocked_move_endpoint,
    classify_move_pair,
    move_file,
    plan_move,
)
from os_organism.EC.file_service.path_resolver import (
    PathResolutionError,
    ResolvedPath,
)
from os_organism.EC.file_service.path_resolver import (
    resolve_move_endpoint as resolve_endpoint,
)
from os_organism.EC.file_service.test_support import apply_access_migrations
from os_organism.EC.file_service.write_executor import WriteExecutor
from os_organism.M2.flow.action_registry import REGISTRY, ActionCategory
from os_organism.M2.flow.operation_params import MoveParams, WriteParams
from os_organism.M2.flow.operation_router import OperationRouter
from os_organism.M2.policy.capability_gate import (
    TWO_PATH_ACTIONS,
    GateDenial,
    GatePending,
    GateReason,
    Permit,
)
from os_organism.MK.governance.testing import (
    SlotActivation,
    provision_test_governance_db,
)

pytestmark = [
    pytest.mark.os_organism_proof("s1.pending_write_integrity.oracle"),
    pytest.mark.os_organism_proof("s1.workspace_path_containment.oracle"),
]

WINDOWS_ONLY = pytest.mark.skipif(
    os.name != "nt", reason="Move is implemented on the native Windows primitives"
)


# ============================================================================
# Fixtures
# ============================================================================


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    return root


@pytest.fixture
def executor():
    return WriteExecutor(file_ops=FileOperations())


def _rp(workspace: Path, rel: str) -> ResolvedPath:
    """Resolve a Move endpoint through the real resolver, as production does."""
    result = resolve_endpoint(str(workspace), rel)
    assert isinstance(result, ResolvedPath), f"unexpected resolution: {result}"
    return result


def _plan(workspace: Path, source: str, destination: str, overwrite: bool = False):
    return plan_move(
        _rp(workspace, source),
        _rp(workspace, destination),
        Path(destination).name,
        overwrite,
    )


def _move(executor, workspace: Path, source: str, destination: str, **kw) -> dict:
    """Authorize-then-execute, the sequence the Router performs."""
    dry_run = kw.pop("dry_run", False)
    plan = _plan(workspace, source, destination, kw.pop("overwrite", False))
    assert not kw, f"unexpected kwargs {kw}"
    return executor.execute_move(
        source, destination, str(workspace), plan, dry_run=dry_run
    )


def _make_junction(link: Path, target: Path) -> bool:
    """A real NTFS junction, or False when the host will not make one."""
    target.mkdir(parents=True, exist_ok=True)
    rc = os.system('cmd /c mklink /J "%s" "%s" >nul 2>&1' % (link, target))
    return rc == 0 and link.is_junction()


def _second_volume_dir(beside: Path) -> Path | None:
    """A temp directory on a volume other than `beside`'s, or None.

    Cross-volume behaviour cannot be simulated: EXDEV comes from the kernel
    refusing to rename across devices, so without a second volume there is
    nothing to observe and the test skips rather than assert a fake. The
    reference volume is the workspace's, not the process temp dir's -- under
    the lane basetemp those are frequently the same drive.
    """
    here = beside.resolve().drive.lower()
    for letter in string.ascii_uppercase:
        root = Path(f"{letter}:\\")
        if root.drive.lower() == here or not root.exists():
            continue
        candidate = root / "Temp"
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            return Path(tempfile.mkdtemp(prefix="bl084-xvol-", dir=str(candidate)))
        except OSError:
            continue
    return None


# ============================================================================
# Endpoint resolution: the link-leaf rule (M3)
# ============================================================================


class TestEndpointResolution:
    @pytest.mark.parametrize(
        "rel, present",
        [
            ("a.txt", True),
            # Existence is the operation's question, not the resolver's: a Move
            # destination is normally absent and must resolve all the same.
            ("new.txt", False),
        ],
        ids=["plain_endpoint_resolves", "absent_endpoint_still_resolves"],
    )
    def test_plain_endpoint_resolves(self, workspace, rel, present):
        if present:
            (workspace / rel).write_text("x")
        assert _rp(workspace, rel).relative == rel

    @WINDOWS_ONLY
    @pytest.mark.parametrize(
        "kind", ["junction", "symlink"],
        ids=["junction_leaf_is_refused", "symlink_leaf_is_refused"],
    )
    def test_junction_leaf_is_refused(self, workspace, kind):
        if kind == "junction":
            if not _make_junction(workspace / "link", workspace / "target"):
                pytest.skip("host would not create a junction")
            leaf = "link"
        else:
            (workspace / "real.txt").write_text("x")
            try:
                os.symlink(workspace / "real.txt", workspace / "link.txt")
            except OSError:
                pytest.skip("host does not grant the symlink-creation privilege")
            leaf = "link.txt"
        result = resolve_endpoint(str(workspace), leaf)
        assert isinstance(result, PathResolutionError)
        assert result.code == domain.SYMLINK_ENDPOINT.name

    @WINDOWS_ONLY
    def test_a_junction_on_the_way_is_allowed(self, workspace):
        """Only the LEAF is refused. Where a linked parent leads is a
        containment question, and follow-then-jail already answers it."""
        if not _make_junction(workspace / "link", workspace / "target"):
            pytest.skip("host would not create a junction")
        (workspace / "target" / "inner.txt").write_text("x")
        assert _rp(workspace, "link/inner.txt").relative == "target/inner.txt"

    def test_escape_is_still_a_boundary_violation(self, workspace):
        result = resolve_endpoint(str(workspace), "../outside.txt")
        assert isinstance(result, PathResolutionError)
        assert result.code == "outside_client_root"


# ============================================================================
# Endpoint preparation: fingerprints and classification (M3, M4)
# ============================================================================


class TestEndpointPreparation:
    def test_fingerprint_identity_fields_are_strings(self, workspace):
        """A Windows volume serial / file index routinely exceeds int64, so the
        two identity fields persist as text or they persist wrong."""
        (workspace / "a.txt").write_text("hello")
        fp = MoveFingerprint.of(workspace / "a.txt")
        assert isinstance(fp.dev, str) and isinstance(fp.ino, str)
        assert isinstance(fp.size, int) and isinstance(fp.mtime_ns, int)
        assert fp.size == 5

    def test_fingerprint_is_not_a_content_hash(self, workspace):
        """Same bytes at two paths are two different objects to Move."""
        (workspace / "a.txt").write_text("same")
        (workspace / "b.txt").write_text("same")
        assert MoveFingerprint.of(workspace / "a.txt") != MoveFingerprint.of(
            workspace / "b.txt"
        )

    def test_source_is_always_fingerprinted(self, workspace):
        (workspace / "a.txt").write_text("x")
        plan = _plan(workspace, "a.txt", "b.txt")
        assert plan.source_fingerprint is not None

    def test_absent_destination_records_absence_not_a_value(self, workspace):
        (workspace / "a.txt").write_text("x")
        plan = _plan(workspace, "a.txt", "b.txt")
        assert plan.destination_was_present is False
        assert plan.destination_fingerprint is None

    def test_approved_replacement_fingerprints_the_destination(self, workspace):
        (workspace / "a.txt").write_text("x")
        (workspace / "b.txt").write_text("yy")
        plan = _plan(workspace, "a.txt", "b.txt", overwrite=True)
        assert plan.destination_was_present is True
        assert plan.destination_fingerprint.size == 2

    def test_occupied_destination_without_overwrite_is_refused(self, workspace):
        (workspace / "a.txt").write_text("x")
        (workspace / "b.txt").write_text("y")
        with pytest.raises(MoveReasonError) as err:
            _plan(workspace, "a.txt", "b.txt")
        assert err.value.reason == domain.DESTINATION_EXISTS.name

    def test_missing_destination_parent_is_refused(self, workspace):
        (workspace / "a.txt").write_text("x")
        with pytest.raises(MoveReasonError) as err:
            _plan(workspace, "a.txt", "nodir/b.txt")
        assert err.value.reason == domain.DESTINATION_PARENT_MISSING.name

    @WINDOWS_ONLY
    def test_case_only_is_classified_and_is_not_an_occupied_destination(
        self, workspace
    ):
        """The load-bearing case. On a case-insensitive filesystem the
        destination of a case-only rename reports exists() -- it IS the source
        -- so an occupancy check that ran first would refuse the one
        same-object move that is legal."""
        (workspace / "notes.md").write_text("x")
        plan = _plan(workspace, "notes.md", "Notes.MD")
        assert plan.case_only is True
        assert plan.destination_was_present is False
        assert plan.destination.name == "Notes.MD"

    @WINDOWS_ONLY
    @pytest.mark.parametrize(
        "destination, hardlink",
        [("b.txt", True), ("a.txt", False)],
        ids=[
            "hardlink_is_the_same_object_not_a_rename",
            "identical_spelling_is_the_same_object",
        ],
    )
    def test_hardlink_is_the_same_object_not_a_rename(
        self, workspace, destination, hardlink
    ):
        (workspace / "a.txt").write_text("x")
        if hardlink:
            os.link(workspace / "a.txt", workspace / destination)
        with pytest.raises(MoveReasonError) as err:
            _plan(workspace, "a.txt", destination, overwrite=True)
        assert err.value.reason == domain.SOURCE_IS_DESTINATION.name

    @WINDOWS_ONLY
    def test_same_name_in_another_directory_is_not_case_only(self, workspace):
        (workspace / "sub").mkdir()
        (workspace / "a.txt").write_text("x")
        plan = _plan(workspace, "a.txt", "sub/a.txt")
        assert plan.case_only is False

    @WINDOWS_ONLY
    def test_case_differing_hardlink_in_another_directory_is_not_case_only(
        self, workspace
    ):
        """The same object under a case-differing leaf is a rename only within
        one parent; across directories there is nothing to rename."""
        (workspace / "sub").mkdir()
        (workspace / "a.txt").write_text("x")
        os.link(workspace / "a.txt", workspace / "sub" / "A.TXT")
        assert (
            classify_move_pair(workspace / "a.txt", workspace / "sub" / "A.TXT")
            == MOVE_SAME_OBJECT
        )

    def test_classification_of_a_missing_destination_is_distinct(self, workspace):
        (workspace / "a.txt").write_text("x")
        assert (
            classify_move_pair(workspace / "a.txt", workspace / "gone.txt")
            == MOVE_DISTINCT
        )


# ============================================================================
# Native execution (M5)
# ============================================================================


@WINDOWS_ONLY
class TestExecution:
    def test_rename_in_place(self, executor, workspace):
        (workspace / "a.txt").write_text("payload")
        result = _move(executor, workspace, "a.txt", "b.txt")
        assert result["status"] == "success"
        assert (result["source"], result["destination"]) == ("a.txt", "b.txt")
        assert result["replaced"] is False and result["case_only"] is False
        assert not (workspace / "a.txt").exists()
        assert (workspace / "b.txt").read_text() == "payload"

    def test_move_across_directories(self, executor, workspace):
        (workspace / "sub").mkdir()
        (workspace / "a.txt").write_text("payload")
        result = _move(executor, workspace, "a.txt", "sub/a.txt")
        assert result["status"] == "success"
        assert result["destination"] == "sub/a.txt"
        assert (workspace / "sub" / "a.txt").read_text() == "payload"

    def test_approved_overwrite_replaces(self, executor, workspace):
        (workspace / "a.txt").write_text("new")
        (workspace / "b.txt").write_text("old")
        result = _move(executor, workspace, "a.txt", "b.txt", overwrite=True)
        assert result["replaced"] is True
        assert (workspace / "b.txt").read_text() == "new"

    def test_case_only_rename_changes_the_spelling_on_disk(self, executor, workspace):
        (workspace / "notes.md").write_text("x")
        result = _move(executor, workspace, "notes.md", "Notes.MD")
        assert result["case_only"] is True and result["replaced"] is False
        assert result["destination"] == "Notes.MD"
        assert [p.name for p in workspace.iterdir()] == ["Notes.MD"]

    def test_dry_run_checks_everything_and_moves_nothing(self, executor, workspace):
        (workspace / "a.txt").write_text("x")
        result = _move(executor, workspace, "a.txt", "b.txt", dry_run=True)
        assert result["status"] == "success" and result["dry_run"] is True
        assert result["destination"] == "b.txt"
        assert (workspace / "a.txt").exists() and not (workspace / "b.txt").exists()

    def test_dry_run_reports_the_same_refusal_as_the_real_call(
        self, executor, workspace
    ):
        (workspace / "a.txt").write_text("x")
        plan = _plan(workspace, "a.txt", "b.txt")
        (workspace / "a.txt").write_text("drifted")
        preview = executor.execute_move(
            "a.txt", "b.txt", str(workspace), plan, dry_run=True
        )
        assert preview["reason_code"] == domain.SOURCE_CHANGED.name

    def test_non_windows_host_is_refused_before_any_filesystem_work(
        self, executor, workspace, monkeypatch
    ):
        (workspace / "a.txt").write_text("x")
        plan = _plan(workspace, "a.txt", "b.txt")
        monkeypatch.setattr("sys.platform", "linux")
        result = executor.execute_move("a.txt", "b.txt", str(workspace), plan)
        assert result["reason_code"] == domain.UNSUPPORTED_PLATFORM.name
        assert result["details"]["platform"] == "linux"
        assert (workspace / "a.txt").exists()

    def test_the_primitive_refuses_a_non_windows_host_too(
        self, workspace, monkeypatch
    ):
        """The executor guard is the reported one; the primitive keeps its own
        so no other caller can reach os.rename on a host without it."""
        (workspace / "a.txt").write_text("x")
        monkeypatch.setattr("sys.platform", "linux")
        with pytest.raises(MoveReasonError) as err:
            move_file(workspace / "a.txt", workspace / "b.txt", replace=False)
        assert err.value.reason == domain.UNSUPPORTED_PLATFORM.name


# ============================================================================
# Re-validation before mutation (M5)
# ============================================================================


@WINDOWS_ONLY
class TestRevalidation:
    @pytest.mark.parametrize(
        "drift, full_checks",
        [
            ("content", True),
            ("replaced", False),
            ("vanished", False),
        ],
        ids=[
            "source_content_drift_refuses",
            "source_replaced_by_another_file_refuses",
            "vanished_source_refuses",
        ],
    )
    def test_source_content_drift_refuses(
        self, executor, workspace, drift, full_checks
    ):
        (workspace / "a.txt").write_text("x")
        plan = _plan(workspace, "a.txt", "b.txt")
        if drift == "content":
            (workspace / "a.txt").write_text("different length")
        else:
            (workspace / "a.txt").unlink()
            if drift == "replaced":
                (workspace / "a.txt").write_text("x")
        result = executor.execute_move("a.txt", "b.txt", str(workspace), plan)
        assert result["reason_code"] == domain.SOURCE_CHANGED.name
        if full_checks:
            assert result["failure_class"] == "integrity"
            assert (workspace / "a.txt").exists()

    def test_destination_appearing_refuses_and_destroys_nothing(
        self, executor, workspace
    ):
        (workspace / "a.txt").write_text("x")
        plan = _plan(workspace, "a.txt", "b.txt")
        (workspace / "b.txt").write_text("arrived later")
        result = executor.execute_move("a.txt", "b.txt", str(workspace), plan)
        assert result["reason_code"] == domain.DESTINATION_APPEARED.name
        assert result["failure_class"] == "integrity"
        assert (workspace / "b.txt").read_text() == "arrived later"
        assert (workspace / "a.txt").exists()

    @pytest.mark.parametrize(
        "after",
        [
            "something else entirely",
            # An approved replace whose target is gone would become an
            # unapproved create.
            None,
        ],
        ids=[
            "approved_destination_changing_refuses",
            "approved_destination_vanishing_refuses",
        ],
    )
    def test_approved_destination_changing_refuses(self, executor, workspace, after):
        (workspace / "a.txt").write_text("x")
        (workspace / "b.txt").write_text("approved")
        plan = _plan(workspace, "a.txt", "b.txt", overwrite=True)
        if after is None:
            (workspace / "b.txt").unlink()
        else:
            (workspace / "b.txt").write_text(after)
        result = executor.execute_move("a.txt", "b.txt", str(workspace), plan)
        assert result["reason_code"] == domain.DESTINATION_CHANGED.name
        if after is None:
            assert not (workspace / "b.txt").exists()
        else:
            assert (workspace / "b.txt").read_text() == after

    def test_destination_parent_removed_refuses(self, executor, workspace):
        (workspace / "sub").mkdir()
        (workspace / "a.txt").write_text("x")
        plan = _plan(workspace, "a.txt", "sub/a.txt")
        (workspace / "sub").rmdir()
        result = executor.execute_move("a.txt", "sub/a.txt", str(workspace), plan)
        assert result["reason_code"] == domain.DESTINATION_PARENT_MISSING.name

    def test_hardlink_created_after_authorization_refuses(self, executor, workspace):
        """Re-classification is not a formality: the pair can become the same
        object between authorization and execution."""
        (workspace / "a.txt").write_text("x")
        plan = _plan(workspace, "a.txt", "b.txt")
        os.link(workspace / "a.txt", workspace / "b.txt")
        result = executor.execute_move("a.txt", "b.txt", str(workspace), plan)
        assert result["reason_code"] == domain.SOURCE_IS_DESTINATION.name

    def test_endpoint_leaving_the_workspace_refuses(self, executor, workspace):
        (workspace / "a.txt").write_text("x")
        plan = _plan(workspace, "a.txt", "b.txt")
        result = executor.execute_move(
            "a.txt", "../escaped.txt", str(workspace), plan
        )
        assert result["reason_code"] == "path_validation"
        assert result["details"]["endpoint"] == domain.ENDPOINT_DESTINATION


# ============================================================================
# Typed native failures (M5, M6)
# ============================================================================


@WINDOWS_ONLY
class TestNativeFailures:
    def test_cross_volume_is_refused_not_emulated(self, workspace):
        other = _second_volume_dir(workspace)
        if other is None:
            pytest.skip("no second volume on this host to observe EXDEV")
        try:
            source = workspace / "a.txt"
            source.write_text("x")
            with pytest.raises(MoveReasonError) as err:
                move_file(source, other / "a.txt", replace=False)
            assert err.value.reason == domain.CROSS_DEVICE.name
            assert source.exists(), "a refused cross-volume move copies nothing"
            assert not (other / "a.txt").exists()
        finally:
            for leftover in other.iterdir():
                leftover.unlink()
            other.rmdir()

    def test_no_clobber_survives_the_last_window(self, workspace):
        """os.rename's own refusal is the final guarantee behind the checks:
        a file that arrives after them is not overwritten."""
        (workspace / "a.txt").write_text("x")
        (workspace / "b.txt").write_text("keep me")
        with pytest.raises(MoveReasonError) as err:
            move_file(workspace / "a.txt", workspace / "b.txt", replace=False)
        assert err.value.reason == domain.DESTINATION_APPEARED.name
        assert (workspace / "b.txt").read_text() == "keep me"

    def test_open_source_is_a_sharing_violation_naming_the_source(self, workspace):
        source = workspace / "a.txt"
        source.write_text("x")
        with source.open("r+b"):
            with pytest.raises(MoveReasonError) as err:
                move_file(source, workspace / "b.txt", replace=False)
        assert err.value.reason == domain.ENDPOINT_SHARING_VIOLATION.name
        assert err.value.details["endpoint"] == domain.ENDPOINT_SOURCE
        assert source.exists()

    @pytest.mark.tier_b
    def test_open_destination_names_the_destination(self, workspace):
        (workspace / "a.txt").write_text("x")
        destination = workspace / "b.txt"
        destination.write_text("held")
        with destination.open("r+b"):
            with pytest.raises(MoveReasonError) as err:
                move_file(workspace / "a.txt", destination, replace=True)
        assert err.value.details["endpoint"] == domain.ENDPOINT_DESTINATION

    @pytest.mark.tier_b
    def test_endpoint_attribution_admits_when_it_cannot_tell(self, workspace):
        """`unknown` is a declared value, not a fallback nobody meant: probing
        two healthy endpoints must not blame one of them."""
        (workspace / "a.txt").write_text("x")
        (workspace / "b.txt").write_text("y")
        assert (
            blocked_move_endpoint(workspace / "a.txt", workspace / "b.txt")
            == domain.ENDPOINT_UNKNOWN
        )

    def test_no_copy_delete_or_link_fallback_exists(self):
        """Structural: a fallback is not something a behavioural test can prove
        absent, but the modules that would host one can be read.

        Parsed rather than grepped -- the modules discuss the fallbacks they
        refuse to have, and a substring search would fail on the comment
        explaining why they are absent.
        """
        for module in ("file_ops.py", "write_executor.py"):
            tree = ast.parse(
                (Path(__file__).parents[1] / module).read_text(encoding="utf-8")
            )
            imported = {
                alias.name.split(".")[0]
                for node in ast.walk(tree)
                if isinstance(node, ast.Import)
                for alias in node.names
            } | {
                node.module.split(".")[0]
                for node in ast.walk(tree)
                if isinstance(node, ast.ImportFrom) and node.module
            }
            assert "shutil" not in imported, f"{module} imports shutil"
            called = {
                ast.unparse(node.func)
                for node in ast.walk(tree)
                if isinstance(node, ast.Call)
            }
            assert "os.link" not in called, f"{module} creates a hardlink"


# ============================================================================
# The two-path gate (M1, M2)
# ============================================================================


@pytest.fixture
def governed(tmp_path):
    """AccessService over a real governance db: one auto-approve client, one
    confirming client, both rooted at the same workspace."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "data").mkdir()
    config_dir = workspace / "config"
    config_dir.mkdir()
    apply_access_migrations(workspace / "data" / "access.db")

    governance_db = provision_test_governance_db(
        tmp_path,
        default_workspace_root=workspace,
        activate=[
            SlotActivation(
                slot="internal_2",
                display_name="auto_client",
                grants={"file_access": {"read": "auto", "write": "auto"}},
            ),
            SlotActivation(
                slot="internal_3",
                display_name="confirm_client",
                grants={"file_access": {"read": "auto", "write": "confirmation"}},
            ),
        ],
    )
    service = AccessService(
        config_dir=str(config_dir), mk_db_path=governance_db,
        data_dir=workspace / "data",
    )
    return {"service": service, "workspace": workspace}


_CHANNEL = "mcp"


def _router(governed) -> OperationRouter:
    if "router" not in governed:
        governed["router"] = OperationRouter.compose(
            governed["service"], channel=_CHANNEL
        )
    return governed["router"]


def _prepare_move(governed, client_id, source, destination, overwrite=False):
    """gate.precheck (two endpoints) -> executor.prepare: the first two of the
    router's four steps, so the plan and the refusal are observable."""
    gate = _router(governed).gate
    pre = gate.precheck(client_id, "move", channel=_CHANNEL, endpoints=2)
    assert not isinstance(pre, GateDenial), pre
    scope = make_scope(client_id, pre.workspace_root, channel=_CHANNEL)
    params = MoveParams(
        source_path=source, destination_path=destination, overwrite=overwrite
    )
    prepared = governed["service"].executor_registry.get("move").prepare(
        scope, params, action="move"
    )
    return pre, prepared


def _route_move(governed, client_id, source, destination, **kw):
    return _router(governed).route_write(
        client_id,
        "move",
        MoveParams(source_path=source, destination_path=destination, **kw),
    )


class TestSinglePathGateRefusesMove:
    def test_move_is_a_declared_two_path_action(self):
        assert TWO_PATH_ACTIONS == {"move"}

    def test_a_single_path_precheck_refuses_move_explicitly(self, governed):
        (governed["workspace"] / "a.txt").write_text("x")
        decision = _router(governed).gate.precheck(
            "internal_2", "move", channel=_CHANNEL
        )
        assert decision.status == "denied"
        assert decision.reason.value == "move_requires_two_path_authorization"

    def test_the_refusal_is_not_the_unknown_action_fence(self, governed):
        """`move` IS a registered action -- it is refused for being two-path,
        not for being unknown. Conflating them would hide a real misrouting
        behind a vocabulary error."""
        decision = _router(governed).gate.precheck(
            "internal_2", "move", channel=_CHANNEL
        )
        assert decision.reason is not GateReason.UNKNOWN_ACTION
        assert "move" in REGISTRY


class TestTwoPathGate:
    def test_auto_approved_move_is_allowed_with_a_plan(self, governed):
        (governed["workspace"] / "a.txt").write_text("x")
        pre, prepared = _prepare_move(governed, "internal_2", "a.txt", "b.txt")
        decision = _router(governed).gate.authorize(pre)
        assert isinstance(decision, Permit)
        assert decision.action == "move"
        assert isinstance(prepared, PreparedExecution)
        assert prepared.artifact is not None
        assert prepared.artifact.destination_was_present is False

    def test_confirming_client_gets_one_pending_operation(self, governed):
        (governed["workspace"] / "a.txt").write_text("x")
        pre, prepared = _prepare_move(governed, "internal_3", "a.txt", "b.txt")
        decision = _router(governed).gate.authorize(pre)
        assert isinstance(decision, GatePending)
        assert decision.status == "pending_confirmation"
        assert decision.reason.value == "writes_require_confirmation"
        assert prepared.artifact is not None
        # Both endpoints travel with the pending operation: the operator
        # screen has to show what it is approving, and an approval that
        # reached the store carrying only one of them would not be one
        # operation.
        routed = _route_move(governed, "internal_3", "a.txt", "b.txt")
        assert routed.outcome == "pending_confirmation"
        pending = governed["service"].confirmation_hub.get_request(routed.request_id)
        assert pending.details["path"] and pending.details["destination_path"]

    def test_both_endpoints_are_authorized_against_one_client_lookup(
        self, governed, monkeypatch
    ):
        """One operation, one identity. Two lookups could, under a concurrent
        workspace-root change, authorize the two endpoints against two
        different workspaces."""
        (governed["workspace"] / "a.txt").write_text("x")
        router = _router(governed)
        store = governed["service"].mk_store
        calls = []
        original = store.get_client

        def counting(client_id):
            calls.append(client_id)
            return original(client_id)

        monkeypatch.setattr(store, "get_client", counting)
        pre, prepared = _prepare_move(governed, "internal_2", "a.txt", "b.txt")
        assert isinstance(prepared, PreparedExecution)
        assert calls == ["internal_2"]
        assert router.gate.authorize(pre).status == "allow"

    def test_the_operation_carries_no_single_path_field(self, governed):
        """A two-path operation must not offer a `path` a consumer could read
        as "the" target."""
        (governed["workspace"] / "a.txt").write_text("x")
        _, prepared = _prepare_move(governed, "internal_2", "a.txt", "b.txt")
        assert not hasattr(prepared.params, "path")
        assert prepared.params.source_path == "a.txt"
        assert prepared.params.destination_path == "b.txt"

    @pytest.mark.parametrize(
        "source, destination, make_source, endpoint",
        [
            ("../outside.txt", "b.txt", False, domain.ENDPOINT_SOURCE),
            ("a.txt", "../outside.txt", True, domain.ENDPOINT_DESTINATION),
        ],
        ids=[
            "source_escaping_the_workspace_is_denied",
            "destination_escaping_the_workspace_is_denied",
        ],
    )
    def test_source_escaping_the_workspace_is_denied(
        self, governed, source, destination, make_source, endpoint
    ):
        if make_source:
            (governed["workspace"] / source).write_text("x")
        routed = _route_move(governed, "internal_2", source, destination)
        assert routed.outcome == "denied"
        assert routed.reason.startswith("workspace_boundary_violation")
        assert routed.diagnostics["endpoint"] == endpoint

    @WINDOWS_ONLY
    def test_a_link_leaf_endpoint_is_denied_by_its_own_token(self, governed):
        workspace = governed["workspace"]
        if not _make_junction(workspace / "link", workspace / "target"):
            pytest.skip("host would not create a junction")
        routed = _route_move(governed, "internal_2", "link", "moved")
        assert routed.outcome == "denied"
        assert routed.reason.startswith(domain.SYMLINK_ENDPOINT.name)
        assert routed.diagnostics["endpoint"] == domain.ENDPOINT_SOURCE

    @pytest.mark.parametrize(
        "client_id, source, destination, setup, reason, prefix",
        [
            ("internal_2", "gone.txt", "b.txt", None, "file_not_found", False),
            ("internal_2", "sub", "b.txt", "dir", "not_a_file", False),
            ("internal_2", "a.txt", "", "file", "invalid_path", True),
            ("internal_9", "a.txt", "b.txt", None, "unknown_client", False),
        ],
        ids=[
            "missing_source_is_denied",
            "directory_source_is_denied",
            "an_empty_destination_leaf_is_denied",
            "an_unknown_client_is_denied_by_the_gate",
        ],
    )
    def test_missing_source_is_denied(
        self, governed, client_id, source, destination, setup, reason, prefix
    ):
        if setup == "dir":
            (governed["workspace"] / source).mkdir()
        elif setup == "file":
            (governed["workspace"] / source).write_text("x")
        routed = _route_move(governed, client_id, source, destination)
        assert routed.outcome == "denied"
        if prefix:
            assert routed.reason.startswith(reason)
        else:
            assert routed.reason == reason

    def test_directory_destination_is_denied_even_with_overwrite(self, governed):
        """Move never places a file INTO a directory implicitly, and no
        overwrite makes a directory the right kind of destination."""
        (governed["workspace"] / "a.txt").write_text("x")
        (governed["workspace"] / "sub").mkdir()
        routed = _route_move(governed, "internal_2", "a.txt", "sub", overwrite=True)
        assert routed.outcome == "denied"
        assert routed.reason == "not_a_file"
        assert routed.diagnostics["endpoint"] == domain.ENDPOINT_DESTINATION

    def test_occupied_destination_is_denied_by_its_declared_token(self, governed):
        (governed["workspace"] / "a.txt").write_text("x")
        (governed["workspace"] / "b.txt").write_text("y")
        routed = _route_move(governed, "internal_2", "a.txt", "b.txt")
        assert routed.outcome == "denied"
        assert routed.reason == domain.DESTINATION_EXISTS.name
        _, prepared = _prepare_move(governed, "internal_2", "a.txt", "b.txt")
        assert isinstance(prepared, PreparationRefusal)

    def test_overwrite_authorizes_the_replacement(self, governed):
        (governed["workspace"] / "a.txt").write_text("x")
        (governed["workspace"] / "b.txt").write_text("y")
        _, prepared = _prepare_move(
            governed, "internal_2", "a.txt", "b.txt", overwrite=True
        )
        assert isinstance(prepared, PreparedExecution)
        assert prepared.artifact.destination_was_present is True
        assert prepared.artifact.destination_fingerprint is not None

    @WINDOWS_ONLY
    def test_case_only_rename_is_authorized(self, governed):
        (governed["workspace"] / "notes.md").write_text("x")
        _, prepared = _prepare_move(governed, "internal_2", "notes.md", "Notes.MD")
        assert isinstance(prepared, PreparedExecution)
        assert prepared.artifact.case_only is True

    def test_gate_and_executor_agree_end_to_end(self, governed, executor):
        """The plan prepare produced is the plan the executor accepts."""
        workspace = governed["workspace"]
        (workspace / "a.txt").write_text("payload")
        pre, prepared = _prepare_move(governed, "internal_2", "a.txt", "b.txt")
        decision = _router(governed).gate.authorize(pre)
        assert isinstance(decision, Permit)
        result = executor.execute_move(
            prepared.params.source_path,
            prepared.params.destination_path,
            decision.workspace_root,
            prepared.artifact,
        )
        assert result["status"] == "success"
        assert (workspace / "b.txt").read_text() == "payload"

    def test_the_router_executes_an_auto_approved_move(self, governed):
        workspace = governed["workspace"]
        (workspace / "a.txt").write_text("payload")
        routed = _route_move(governed, "internal_2", "a.txt", "b.txt")
        assert routed.outcome == "success"
        assert (workspace / "b.txt").read_text() == "payload"


# ============================================================================
# Contract registration (M1, M6)
# ============================================================================


class TestMoveContract:
    MOVE_TOKENS = tuple(r.name for r in domain.MOVE_FAILURE_REASONS)

    @pytest.mark.tier_b
    def test_the_concept_reasons_are_all_declared(self):
        required = {
            "source_is_destination",
            "destination_parent_missing",
            "destination_exists",
            "destination_appeared",
            "destination_changed",
            "source_changed",
            "cross_device",
            "symlink_endpoint",
            "unsupported_platform",
        }
        assert required <= set(domain.FAILURE_REASON_NAMES)

    @pytest.mark.tier_b
    def test_permission_and_sharing_reasons_are_endpoint_specific(self):
        for reason in (
            domain.ENDPOINT_PERMISSION_DENIED,
            domain.ENDPOINT_SHARING_VIOLATION,
            domain.SYMLINK_ENDPOINT,
        ):
            assert reason.data_fields == ("endpoint",)

    @pytest.mark.tier_b
    def test_the_drift_group_echoes_nothing_back(self):
        """Move's fingerprints are taken by the system, never supplied, so
        there is nothing a caller could re-assert instead of re-observing."""
        for reason in (
            domain.SOURCE_CHANGED,
            domain.DESTINATION_CHANGED,
            domain.DESTINATION_APPEARED,
        ):
            assert reason.data_fields == ()

    DOMAIN_TOKENS = MOVE_TOKENS + tuple(
        sorted({r.name for r in domain.FAILURE_REASONS} - set(MOVE_TOKENS))
    )

    @pytest.mark.tier_b
    @pytest.mark.parametrize("token", DOMAIN_TOKENS)
    def test_every_token_has_its_own_remediation(self, token):
        """Every domain reason, Move's and the rest of the file domain's: the
        decode says how often the worker may try again, the contract says what
        to change. On MCP the token's OWN text is projected; this pins that
        every token has one to project."""
        text = canonical_remediation(token)
        assert text != canonical_remediation(FailureClass.UNKNOWN.value)
        assert text.isascii()

    @pytest.mark.tier_b
    @pytest.mark.parametrize("token", MOVE_TOKENS)
    def test_every_token_is_explicitly_classified(self, token):
        """Declared, not merely resolvable: the fallback would file a refused
        move under 'system' and hide it from the families consumers branch
        on."""
        assert token in _ISSUE_TAXONOMY
        code, _klass = issue_code_and_class(token)
        assert code == _ISSUE_TAXONOMY[token][0]

    @pytest.mark.tier_b
    @pytest.mark.parametrize("token", MOVE_TOKENS)
    def test_no_token_entered_the_closed_failure_class_taxonomy(self, token):
        """A new FailureClass member would oblige MK's worker_policy loop
        table to cover it -- a governance change this contract cannot make."""
        assert token not in {fc.value for fc in FailureClass}

    def test_move_is_registered_as_a_write_action(self):
        spec = REGISTRY["move"]
        assert spec.category is ActionCategory.WRITE
        assert spec.params_type is MoveParams

    def test_move_params_are_a_write_shape_with_no_single_path(self):
        params = MoveParams(source_path="a", destination_path="b")
        assert isinstance(params, WriteParams)
        assert not hasattr(params, "path")
        assert (params.overwrite, params.dry_run) == (False, False)

    def test_move_param_defaults_come_from_the_catalog(self):
        assert MoveParams(source_path="a", destination_path="b").overwrite is (
            tool_catalog.param_default("access_move", "overwrite")
        )
        assert MoveParams(source_path="a", destination_path="b").dry_run is (
            tool_catalog.param_default("access_move", "dry_run")
        )


class TestCatalogDeclarationIsExposure:
    """WO-3-A asserted the opposite of this class, and was right to.

    Move could not be served before the additive PendingStore migration that
    carries its second endpoint, so the entry was staged outside `_CATALOG` and
    these tests pinned that nothing served it. The migration landed in WO-3-B
    and the registration seam learned to honour `channels` in WO-3-C, so the
    entry lives where every other tool's does and the assertions follow.
    """

    @pytest.mark.tier_b
    def test_it_documents_overwrite_and_dry_run(self):
        spec = tool_catalog._CATALOG["access_move"]
        assert set(spec["required"]) == {"source_path", "destination_path"}
        for optional in ("overwrite", "dry_run"):
            assert spec["parameters"][optional]["description"]
            assert spec["parameters"][optional]["default"] is False
        assert "overwrite" in spec["mcp_docstring"]

    @pytest.mark.parametrize("tool", ("access_edit_range", "access_move"))
    def test_every_channel_serves_it(self, tool):
        """The three surfaces, from the one declaration, for both BL-084
        verbs. Channel exposure and the Worker grant are WO-3-C's subject and
        are asserted in full in test_bl084_ap3_move_channels.py; this is the
        declaration half."""
        spec = tool_catalog._CATALOG[tool]
        assert spec["channels"] == (tool_catalog.WORKER, tool_catalog.MCP)
        assert spec["http_endpoint"] == f"/{tool}"
        assert spec["worker_description"]
        assert tool in tool_catalog.mcp_tool_names()
        assert tool in tool_catalog.worker_tool_names()
