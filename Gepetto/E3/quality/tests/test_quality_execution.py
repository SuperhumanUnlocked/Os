# ---
# Header_Standard: "V1.4"
# Title: "Plan-Bound Development Evidence Execution Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.QualityExecution.Tests"
# FilePath: "Gepetto/E3/quality/tests/test_quality_execution.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Adversarial AP-3 provider authorization, context, source mutation, catalog, receipt, and satisfaction proofs."
# DocID: "bl118-quality-execution-tests-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.QualityExecution"]
# DependsOn: []
# ---

"""Adversarial proofs for plan-bound DEVELOPMENT evidence execution."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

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
    ExecutionReceipt,
    GateLevel,
    MemberDerivation,
    MemberRole,
    OwnerBoundary,
    PrivilegeLevel,
    ProviderContext,
    ProviderOutcome,
    SnapshotArea,
    SnapshotEntry,
    build_provider_invocation,
    digest_content,
    execute_plan_batch,
    parse_raw_diff,
    plan_development,
    serialize,
    validate_development_plan,
    validate_plan_satisfaction,
)
from Gepetto.E3.quality.catalog import FULL_PYTEST_PROVIDER, PYTEST_PROVIDER
from Gepetto.E3.quality.catalog_devinfra import ELEVATED_PYTEST_PROVIDER
from Gepetto.E3.quality.catalog_shared import POWERSHELL_SMOKE_PROVIDER


def context(*, privilege=PrivilegeLevel.STANDARD):
    return ExecutionContext(
        lane_id="2",
        worktree_identity=r"D:\Gepetto_Os_Worktrees\lane-2",
        privilege=privilege,
        interpreter_identity=r"D:\Gepetto_Os\.venv\Scripts\python.exe|3.14",
        execution_owner="EX2/Codex",
        serialized=False,
    )


def family(family_id, trigger, member_id, provider=PYTEST_PROVIDER, *, semantic=True):
    role = MemberRole.ORACLE if semantic else MemberRole.DIAGNOSTIC
    return EvidenceFamily(
        schema_version=1,
        id=family_id,
        property=f"property:{family_id}",
        owner="E3",
        category="execution_test",
        triggers=(trigger,),
        edge_quality=EdgeQuality.EXPLICIT,
        fallback="GLOBAL",
        semantic_proof_required=semantic,
        non_vacuity_required=False,
        members=(EvidenceMember(
            member_id, provider, role, MemberDerivation.INDEPENDENT,
            required=semantic,
        ),),
    )


@pytest.fixture
def catalog():
    standard = context()
    return EvidenceCatalog(
        1,
        (
            family(
                "test.pytest", "bounded.py",
                "pytest:Gepetto/E3/quality/tests/test_quality_contracts.py",
            ),
            family(
                "test.elevated", "elevated.py",
                "pytest-elevated:Gepetto/E3/devtools/tests/test_lane_exec.py::TestBasetempOwnership",
                ELEVATED_PYTEST_PROVIDER,
            ),
            family(
                "test.smoke", "smoke.py",
                "powershell:Gepetto/smoke_test.ps1",
                POWERSHELL_SMOKE_PROVIDER,
                semantic=False,
            ),
            family(
                "test.powershell", "powershell.py",
                "powershell:Gepetto/smoke_test.ps1",
                POWERSHELL_SMOKE_PROVIDER,
            ),
        ),
        (
            ProviderContext(PYTEST_PROVIDER, standard),
            ProviderContext(FULL_PYTEST_PROVIDER, standard),
            ProviderContext(ELEVATED_PYTEST_PROVIDER, context(privilege=PrivilegeLevel.ELEVATED)),
            ProviderContext(POWERSHELL_SMOKE_PROVIDER, standard),
        ),
        (OwnerBoundary("E3", ("owned/",), (
            "test.elevated", "test.powershell", "test.pytest",
        ), (), False),),
    )


def changeset(catalog, path):
    entry = SnapshotEntry(
        path, SnapshotArea.WORKTREE, ChangeKind.MODIFIED,
        digest_content(path.encode()), "100644",
    )
    return ChangeSet.create(
        base_identity="base:test",
        head_identity="head:test",
        entries=(entry,),
        catalog_digest=catalog.digest,
    )


def plan_for(catalog, path="bounded.py"):
    return plan_development(changeset(catalog, path), catalog)


def passing(returncode=0, stdout="ok", stderr=""):
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


def execute(plan, catalog, batch=None, *, actual=None, probe=None, runner=None, gate=None):
    selected = batch or plan.batches[0]
    return execute_plan_batch(
        plan=plan,
        catalog=catalog,
        invocation_gate=gate or plan.requested_gate,
        batch_id=selected.id,
        actual_context=actual or selected.required_context,
        lane_root=Path(r"D:\Gepetto_Os_Worktrees\lane-2"),
        canonical_python=Path(r"D:\Gepetto_Os\.venv\Scripts\python.exe"),
        powershell_path=Path("pwsh.exe"),
        source_probe=probe or (lambda: plan.source_identity),
        runner=runner or (lambda argv, cwd: passing()),
    )


class TestAuthorizationAndProviders:
    def test_t1_executes_only_authorized_batch_and_derives_selector(self, catalog):
        plan = plan_for(catalog)
        calls = []
        receipt = execute(
            plan, catalog,
            runner=lambda argv, cwd: calls.append((argv, cwd)) or passing(),
        )
        assert len(calls) == 1
        assert calls[0][0][1:3] == ("-m", "pytest")
        assert "Gepetto/E3/quality/tests/test_quality_contracts.py" in calls[0][0]
        assert receipt.provider_result.outcome is ProviderOutcome.PASS
        assert {(item.family_id, item.member_id) for item in receipt.attestations} == {
            ("test.pytest", "pytest:Gepetto/E3/quality/tests/test_quality_contracts.py")
        }

    def test_wrong_gate_batch_and_context_fail_closed(self, catalog):
        plan = plan_for(catalog)
        with pytest.raises(ContractError, match="gate"):
            execute(plan, catalog, gate=GateLevel.T2)
        with pytest.raises(ContractError, match="not authorized"):
            execute_plan_batch(
                plan=plan, catalog=catalog, invocation_gate="T1", batch_id="batch:foreign",
                actual_context=context(), lane_root=Path("."), canonical_python=Path("python"),
                powershell_path=Path("pwsh"), source_probe=lambda: plan.source_identity,
            )
        with pytest.raises(ContractError, match="actual execution context"):
            execute(plan, catalog, actual=replace(context(), execution_owner="fabricated"))

    def test_global_t2_keeps_distinct_contexts_and_nonpytest_batch(self, catalog):
        plan = plan_for(catalog, "unmapped.py")
        assert plan.requested_gate is GateLevel.T2
        by_provider = {batch.provider: batch for batch in plan.batches}
        assert set(by_provider) == {
            FULL_PYTEST_PROVIDER, ELEVATED_PYTEST_PROVIDER, POWERSHELL_SMOKE_PROVIDER,
        }
        assert (
            by_provider[ELEVATED_PYTEST_PROVIDER].required_context.privilege
            is PrivilegeLevel.ELEVATED
        )
        assert by_provider[POWERSHELL_SMOKE_PROVIDER].members[0].member_id.startswith(
            "powershell:"
        )
        assert {
            member.family_id for member in by_provider[POWERSHELL_SMOKE_PROVIDER].members
        } == {"test.powershell"}

    def test_full_pytest_is_real_superset_and_preserves_original_refs(self, catalog):
        plan = plan_for(catalog, "unmapped.py")
        batch = next(item for item in plan.batches if item.provider == FULL_PYTEST_PROVIDER)
        invocation = build_provider_invocation(
            plan=plan, batch=batch, actual_context=batch.required_context,
            lane_root=Path("."), canonical_python=Path("python"), powershell_path=Path("pwsh"),
        )
        assert "Gepetto/E3" in invocation.argv
        assert batch.members[0].member_id == (
            "pytest:Gepetto/E3/quality/tests/test_quality_contracts.py"
        )
        assert POWERSHELL_SMOKE_PROVIDER not in invocation.argv

    def test_development_invocation_defers_xdist_to_lane_wrapper(self, catalog):
        plan = plan_for(catalog)
        batch = plan.batches[0]
        invocation = build_provider_invocation(
            plan=plan, batch=batch, actual_context=batch.required_context,
            lane_root=Path("."), canonical_python=Path("python"),
            powershell_path=Path("pwsh"),
        )
        assert "-n" not in invocation.argv
        assert "--numprocesses" not in invocation.argv

    def test_invocation_identity_is_deterministic(self, catalog):
        plan = plan_for(catalog)
        batch = plan.batches[0]
        arguments = dict(
            plan=plan, batch=batch, actual_context=batch.required_context,
            lane_root=Path("."), canonical_python=Path("python"), powershell_path=Path("pwsh"),
        )
        assert build_provider_invocation(**arguments).identity == (
            build_provider_invocation(**arguments).identity
        )


class TestSourceAndCatalogBinding:
    def test_stale_source_blocks_before_provider(self, catalog):
        plan = plan_for(catalog)
        called = False

        def runner(argv, cwd):
            nonlocal called
            called = True
            return passing()

        with pytest.raises(ContractError, match="stale before"):
            execute(plan, catalog, probe=lambda: "sha256:" + "0" * 64, runner=runner)
        assert not called

    def test_post_execution_mutation_becomes_execution_error(self, catalog):
        plan = plan_for(catalog)
        states = iter((plan.source_identity, "sha256:" + "1" * 64))
        receipt = execute(plan, catalog, probe=lambda: next(states))
        assert receipt.provider_result.outcome is ProviderOutcome.EXECUTION_ERROR
        assert all(item.outcome is ProviderOutcome.EXECUTION_ERROR for item in receipt.attestations)
        with pytest.raises(ContractError, match="did not PASS"):
            validate_plan_satisfaction(
                plan=plan, catalog=catalog, receipts=(receipt,),
                fresh_source_identity=plan.source_identity,
            )

    def test_catalog_mutation_invalidates_plan(self, catalog):
        plan = plan_for(catalog)
        mutated_family = replace(catalog.families[0], property="mutated property")
        mutated = EvidenceCatalog(
            1, (mutated_family, *catalog.families[1:]),
            catalog.provider_contexts, catalog.owner_boundaries,
        )
        with pytest.raises(ContractError, match="catalog digest"):
            validate_development_plan(plan, mutated)

    def test_raw_snapshot_parser_represents_add_delete_and_rename(self):
        raw = (
            b":000000 100644 " + b"0" * 40 + b" " + b"1" * 40 + b" A\0added.py\0"
            b":100644 000000 " + b"1" * 40 + b" " + b"0" * 40 + b" D\0deleted.py\0"
            b":100644 100644 " + b"1" * 40 + b" " + b"1" * 40
            + b" R100\0old.py\0new.py\0"
        )
        assert parse_raw_diff(raw) == (
            ("A", "100644", "added.py", None),
            ("D", "000000", "deleted.py", None),
            ("R100", "100644", "new.py", "old.py"),
        )


class TestOutcomeAndSatisfaction:
    @pytest.mark.parametrize(
        "runner,outcome",
        [
            (lambda argv, cwd: passing(3), ProviderOutcome.FAIL),
            (lambda argv, cwd: (_ for _ in ()).throw(OSError("missing")), ProviderOutcome.EXECUTION_ERROR),
            (lambda argv, cwd: SimpleNamespace(stdout="", stderr=""), ProviderOutcome.EXECUTION_ERROR),
        ],
    )
    def test_fail_error_and_malformed_results_never_pass(self, catalog, runner, outcome):
        plan = plan_for(catalog)
        receipt = execute(plan, catalog, runner=runner)
        assert receipt.provider_result.outcome is outcome
        with pytest.raises(ContractError, match="did not PASS"):
            validate_plan_satisfaction(
                plan=plan, catalog=catalog, receipts=(receipt,),
                fresh_source_identity=plan.source_identity,
            )

    def test_attestation_roundtrip_binds_exact_plan_source_context_member(self, catalog):
        plan = plan_for(catalog)
        receipt = execute(plan, catalog)
        roundtrip = ExecutionReceipt.from_dict(receipt.to_dict())
        assert roundtrip == receipt
        attestation = roundtrip.attestations[0]
        assert (
            attestation.plan_digest,
            attestation.source_identity,
            attestation.execution_context,
            attestation.family_id,
            attestation.member_id,
        ) == (
            plan.plan_digest,
            plan.source_identity,
            plan.batches[0].required_context,
            plan.batches[0].members[0].family_id,
            plan.batches[0].members[0].member_id,
        )

    def test_missing_batch_receipt_blocks_whole_plan(self, catalog):
        plan = plan_for(catalog, "unmapped.py")
        batch = next(item for item in plan.batches if item.provider == FULL_PYTEST_PROVIDER)
        receipt = execute(plan, catalog, batch=batch)
        with pytest.raises(ContractError, match="missing provider batch"):
            validate_plan_satisfaction(
                plan=plan, catalog=catalog, receipts=(receipt,),
                fresh_source_identity=plan.source_identity,
            )

    def test_all_context_receipts_satisfy_exact_plan(self, catalog):
        plan = plan_for(catalog, "unmapped.py")
        assert "test.smoke" in plan.family_ids
        receipts = tuple(execute(plan, catalog, batch=batch) for batch in plan.batches)
        attestations = validate_plan_satisfaction(
            plan=plan, catalog=catalog, receipts=receipts,
            fresh_source_identity=plan.source_identity,
        )
        assert len(attestations) == sum(len(batch.members) for batch in plan.batches)
        assert not any(item.family_id == "test.smoke" for item in attestations)

    def test_unsupported_receipt_schema_fails_closed(self, catalog):
        receipt = execute(plan_for(catalog), catalog).to_dict()
        receipt["schema_version"] = 2
        with pytest.raises(ContractError, match="unsupported"):
            ExecutionReceipt.from_dict(receipt)


def test_public_serialization_remains_deterministic(catalog):
    plan = plan_for(catalog)
    assert serialize(plan) == serialize(plan)
