# ---
# Header_Standard: "V1.4"
# Title: "Pytest Member Coverage Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.QualityMemberCoverage.Tests"
# FilePath: "Gepetto/E3/quality/tests/test_member_coverage.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Bound-member coverage: exact reported node ids, xdist completeness, SKIP/XFAIL identity, missing/malformed traces, Development and T3 paths."
# DocID: "bl136-quality-member-coverage-tests-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.QualityMemberCoverage", "Gepetto.E3.QualityExecution", "Gepetto.E3.QualityIntegration"]
# DependsOn: ["pip:pytest"]
# ---

"""Proofs for pytest-family member coverage against reported node ids."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from Gepetto.E3.quality import (
    ChangeKind,
    ChangeSet,
    ContractError,
    EdgeQuality,
    EvidenceCatalog,
    EvidenceFamily,
    EvidenceMember,
    ExecutionContext,
    IntegrationPolicy,
    MemberDerivation,
    MemberRole,
    OwnerBoundary,
    PrivilegeLevel,
    ProviderContext,
    SnapshotArea,
    SnapshotEntry,
    digest_content,
    execute_integration_batch,
    execute_plan_batch,
    plan_development,
    plan_integration,
)
from Gepetto.E3.quality.catalog import FULL_PYTEST_PROVIDER, PYTEST_PROVIDER
from Gepetto.E3.quality.contracts import member_is_bound
from Gepetto.E3.quality.member_coverage import (
    PLUGIN_MODULE,
    TRACE_OPTION,
    load_reported_nodeids,
    node_trace_path,
    provider_environment,
    selector_matches_nodeid,
    write_covering_trace_from_argv,
)

CANDIDATE = "c" * 64
_PRESENT = "def test_present() -> None:\n    assert True\n"
_GHOST = "# no tests\n"
_IDENTITY = """\
import pytest

def test_pass() -> None:
    assert True

@pytest.mark.skip(reason="coverage identity")
def test_skip() -> None:
    assert False

@pytest.mark.xfail(reason="coverage identity", strict=False)
def test_xfail() -> None:
    assert False
"""
_MANY = "\n".join(f"def test_item_{index}() -> None:\n    assert True\n" for index in range(8))


def context():
    return ExecutionContext(
        lane_id="1",
        worktree_identity=r"D:\Gepetto_Os",
        privilege=PrivilegeLevel.STANDARD,
        interpreter_identity=f"{sys.executable}|{sys.version_info.major}.{sys.version_info.minor}",
        execution_owner="EX3/Grok",
        serialized=False,
    )


def two_member_catalog():
    family = EvidenceFamily(
        1,
        "bounded.pair",
        "pair coverage",
        "E3",
        "member_coverage",
        ("pair.py",),
        EdgeQuality.EXPLICIT,
        "GLOBAL",
        True,
        False,
        (
            EvidenceMember(
                "pytest:present.py", PYTEST_PROVIDER,
                MemberRole.ORACLE, MemberDerivation.INDEPENDENT,
            ),
            EvidenceMember(
                "pytest:ghost.py", PYTEST_PROVIDER,
                MemberRole.ORACLE, MemberDerivation.INDEPENDENT,
            ),
        ),
    )
    standard = context()
    return EvidenceCatalog(
        1,
        (family,),
        (
            ProviderContext(PYTEST_PROVIDER, standard),
            ProviderContext(FULL_PYTEST_PROVIDER, standard),
        ),
        (OwnerBoundary("E3", ("owned/",), ("bounded.pair",), (), False),),
    )


def pair_plan(catalog):
    return plan_development(
        ChangeSet.create(
            base_identity="base:coverage",
            head_identity="head:coverage",
            entries=(SnapshotEntry(
                "pair.py", SnapshotArea.WORKTREE, ChangeKind.MODIFIED,
                digest_content(b"pair"), "100644",
            ),),
            catalog_digest=catalog.digest,
        ),
        catalog,
    )


def write_pair(root: Path) -> None:
    (root / "present.py").write_text(_PRESENT, encoding="utf-8")
    (root / "ghost.py").write_text(_GHOST, encoding="utf-8")


def _repo_pythonpath_runner(argv, cwd):
    return subprocess.run(
        argv,
        cwd=cwd,
        capture_output=True,
        text=True,
        env=provider_environment(Path(cwd), inherit_addopts=False),
        check=False,
    )


def _run_plugin(tmp_path: Path, source: str, extra: tuple[str, ...] = ()) -> tuple[int, Path, str]:
    tests = tmp_path / "suite.py"
    tests.write_text(source, encoding="utf-8")
    trace = tmp_path / "reported.nodeids"
    env = provider_environment(tmp_path, inherit_addopts=False)
    completed = subprocess.run(
        [
            sys.executable, "-m", "pytest",
            "-p", PLUGIN_MODULE,
            f"{TRACE_OPTION}={trace}",
            str(tests),
            "-q",
            f"--basetemp={tmp_path / 'inner-basetemp'}",
            *extra,
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    return completed.returncode, trace, completed.stdout + completed.stderr


class TestSelectorMatching:
    def test_four_shapes_and_no_prefix_swallow(self):
        assert selector_matches_nodeid("a.py", "a.py::test_ok")
        assert selector_matches_nodeid("a.py::TestA", "a.py::TestA::test_ok")
        assert selector_matches_nodeid("a.py::test_ok", "a.py::test_ok[1]")
        assert selector_matches_nodeid("dir", "dir/a.py::test_ok")
        assert not selector_matches_nodeid("TestX", "a.py::TestXY::test_ok")
        assert not selector_matches_nodeid("Gepetto/E3/tests", "Gepetto/E3/testsuite/a.py")


class TestZeroReportedMember:
    def test_sibling_pass_with_unreported_bound_selector_blocks_development(self, tmp_path):
        catalog = two_member_catalog()
        plan = pair_plan(catalog)
        batch = plan.batches[0]
        write_pair(tmp_path)
        with pytest.raises(ContractError, match="reported no pytest node"):
            execute_plan_batch(
                plan=plan,
                catalog=catalog,
                invocation_gate=plan.requested_gate,
                batch_id=batch.id,
                actual_context=batch.required_context,
                lane_root=tmp_path,
                canonical_python=Path(sys.executable),
                powershell_path=Path("pwsh"),
                source_probe=lambda: plan.source_identity,
                pytest_basetemp=tmp_path / "basetemp",
                runner=_repo_pythonpath_runner,
            )

    def test_sibling_pass_with_unreported_bound_selector_blocks_t3(self, tmp_path):
        catalog = two_member_catalog()
        development = pair_plan(catalog)
        plan = plan_integration(
            ChangeSet.create(
                base_identity="base:coverage",
                head_identity="head:coverage",
                entries=(SnapshotEntry(
                    "pair.py", SnapshotArea.INDEX, ChangeKind.MODIFIED,
                    digest_content(b"pair"), "100644",
                ),),
                catalog_digest=catalog.digest,
            ),
            catalog,
            CANDIDATE,
            policy=IntegrationPolicy.OFF,
        )
        batch = next(item for item in plan.batches if item.provider == PYTEST_PROVIDER)
        write_pair(tmp_path)
        with pytest.raises(ContractError, match="reported no pytest node"):
            execute_integration_batch(
                plan=plan,
                catalog=catalog,
                candidate_fingerprint=CANDIDATE,
                policy=IntegrationPolicy.OFF,
                batch_id=batch.id,
                actual_context=batch.required_context,
                lane_root=tmp_path,
                canonical_python=Path(sys.executable),
                powershell_path=Path("pwsh"),
                candidate_probe=lambda: CANDIDATE,
                runner=_repo_pythonpath_runner,
            )
        assert development.requested_gate is not None


class TestTraceFailureClosed:
    def test_missing_trace_blocks_pass(self, tmp_path):
        catalog = two_member_catalog()
        plan = pair_plan(catalog)
        batch = plan.batches[0]
        with pytest.raises(ContractError, match="node trace is missing"):
            execute_plan_batch(
                plan=plan,
                catalog=catalog,
                invocation_gate=plan.requested_gate,
                batch_id=batch.id,
                actual_context=batch.required_context,
                lane_root=tmp_path,
                canonical_python=Path(sys.executable),
                powershell_path=Path("pwsh"),
                source_probe=lambda: plan.source_identity,
                pytest_basetemp=tmp_path / "basetemp",
                runner=lambda argv, cwd: type(
                    "Result", (), {"returncode": 0, "stdout": "ok", "stderr": ""}
                )(),
            )

    def test_malformed_trace_blocks_pass(self, tmp_path):
        catalog = two_member_catalog()
        plan = pair_plan(catalog)
        batch = plan.batches[0]

        def runner(argv, cwd):
            path = node_trace_path(plan, batch)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("{not-json", encoding="utf-8")
            return type("Result", (), {"returncode": 0, "stdout": "ok", "stderr": ""})()

        with pytest.raises(ContractError, match="unreadable|malformed"):
            execute_plan_batch(
                plan=plan,
                catalog=catalog,
                invocation_gate=plan.requested_gate,
                batch_id=batch.id,
                actual_context=batch.required_context,
                lane_root=tmp_path,
                canonical_python=Path(sys.executable),
                powershell_path=Path("pwsh"),
                source_probe=lambda: plan.source_identity,
                pytest_basetemp=tmp_path / "basetemp",
                runner=runner,
            )

    def test_wrong_schema_is_malformed(self, tmp_path):
        path = tmp_path / "trace.nodeids"
        path.write_text(json.dumps({"schema": "other", "nodeids": ["a.py::test"]}), encoding="utf-8")
        with pytest.raises(ContractError, match="malformed"):
            load_reported_nodeids(path)


class TestReportedIdentity:
    def test_skip_and_xfail_establish_execution_identity(self, tmp_path):
        code, trace, output = _run_plugin(tmp_path, _IDENTITY)
        assert code == 0, output
        nodeids = load_reported_nodeids(trace)
        names = {item.rpartition("::")[2] for item in nodeids}
        assert names == {"test_pass", "test_skip", "test_xfail"}

    def test_xdist_trace_is_one_complete_set(self, tmp_path):
        code, trace, output = _run_plugin(tmp_path, _MANY, extra=("-n", "auto"))
        assert code == 0, output
        nodeids = load_reported_nodeids(trace)
        names = {item.rpartition("::")[2] for item in nodeids}
        assert names == {f"test_item_{index}" for index in range(8)}
        assert not list(trace.parent.glob(trace.name + ".shard.*"))

    def test_deselected_test_is_not_reported(self, tmp_path):
        source = (
            "import pytest\n"
            "def test_keep() -> None:\n    assert True\n"
            "@pytest.mark.skipme\n"
            "def test_drop() -> None:\n    assert True\n"
        )
        code, trace, output = _run_plugin(
            tmp_path, source, extra=("-m", "not skipme"),
        )
        assert code == 0, output
        names = {item.rpartition("::")[2] for item in load_reported_nodeids(trace)}
        assert names == {"test_keep"}


class TestCoveringMockStillPass:
    def test_development_pass_when_every_bound_member_is_reported(self, tmp_path):
        catalog = two_member_catalog()
        plan = pair_plan(catalog)
        batch = plan.batches[0]
        receipt = execute_plan_batch(
            plan=plan,
            catalog=catalog,
            invocation_gate=plan.requested_gate,
            batch_id=batch.id,
            actual_context=batch.required_context,
            lane_root=tmp_path,
            canonical_python=Path(sys.executable),
            powershell_path=Path("pwsh"),
            source_probe=lambda: plan.source_identity,
            pytest_basetemp=tmp_path / "basetemp",
            runner=lambda argv, cwd: (
                write_covering_trace_from_argv(argv, batch)
                or type("Result", (), {"returncode": 0, "stdout": "ok", "stderr": ""})()
            ),
        )
        assert receipt.provider_result.passed


class TestD26Preservation:
    def test_coverage_does_not_reimplement_binding(self):
        coverage = Path(__file__).resolve().parents[1] / "member_coverage.py"
        plugin = Path(__file__).resolve().parents[1] / "gepetto_node_trace.py"
        assert "def member_is_bound" not in coverage.read_text(encoding="utf-8")
        plugin_text = plugin.read_text(encoding="utf-8")
        assert "from Gepetto" not in plugin_text
        assert "from ." not in plugin_text
        assert member_is_bound is not None

    def test_pytest_family_invocation_loads_plugin_explicitly(self):
        catalog = two_member_catalog()
        plan = pair_plan(catalog)
        from Gepetto.E3.quality.execution import build_provider_invocation
        batch = plan.batches[0]
        invocation = build_provider_invocation(
            plan=plan, batch=batch, actual_context=batch.required_context,
            lane_root=Path("."), canonical_python=Path("python"),
            powershell_path=Path("pwsh"),
        )
        argv = list(invocation.argv)
        assert argv[1:5] == ["-m", "pytest", "-p", PLUGIN_MODULE]
        assert any(item.startswith(TRACE_OPTION + "=") for item in argv)
