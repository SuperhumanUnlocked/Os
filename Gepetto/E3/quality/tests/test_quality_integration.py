# ---
# Header_Standard: "V1.4"
# Title: "Candidate-Bound Integration Evidence Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.QualityIntegration.Tests"
# FilePath: "Gepetto/E3/quality/tests/test_quality_integration.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Adversarial T3 candidate identity, policy, execution receipt, and exact bundle validation proofs."
# DocID: "bl118-quality-integration-tests-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.QualityIntegration"]
# DependsOn: ["pip:pytest"]
# ---

"""Candidate-bound integration planning and evidence acceptance proofs."""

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
    GateLevel,
    IntegrationBundle,
    IntegrationPolicy,
    MemberDerivation,
    MemberRole,
    OwnerBoundary,
    PlanLifecycle,
    PrivilegeLevel,
    ProviderContext,
    ProviderOutcome,
    SnapshotArea,
    SnapshotEntry,
    digest_content,
    execute_integration_batch,
    integration_identity,
    plan_development,
    plan_integration,
    validate_integration_bundle,
    validate_integration_plan,
)
from Gepetto.E3.quality.catalog import FULL_PYTEST_PROVIDER, PYTEST_PROVIDER
from Gepetto.E3.quality.catalog_shared import POWERSHELL_SMOKE_PROVIDER
from Gepetto.E3.quality.execution import execute_plan_batch


CANDIDATE = "a" * 64
FOREIGN_CANDIDATE = "b" * 64


def context():
    return ExecutionContext(
        lane_id="integration",
        worktree_identity=r"D:\integration",
        privilege=PrivilegeLevel.STANDARD,
        interpreter_identity=r"D:\python.exe|3.14",
        execution_owner="PL/Operator",
        serialized=True,
    )


def family(
    family_id,
    trigger,
    member_id,
    *,
    provider=PYTEST_PROVIDER,
    role=MemberRole.ORACLE,
    required=True,
):
    return EvidenceFamily(
        1,
        family_id,
        f"property:{family_id}",
        "E3",
        "integration_test",
        (trigger,),
        EdgeQuality.EXPLICIT,
        "GLOBAL",
        role is not MemberRole.DIAGNOSTIC,
        False,
        (EvidenceMember(
            member_id, provider, role, MemberDerivation.INDEPENDENT, required,
        ),),
    )


@pytest.fixture
def catalog():
    standard = context()
    families = (
        family(
            "bounded.pytest",
            "bounded.py",
            "pytest:Gepetto/E3/quality/tests/test_quality_contracts.py",
        ),
        family(
            "bounded.powershell",
            "powershell.py",
            "powershell:Gepetto/smoke_test.ps1",
            provider=POWERSHELL_SMOKE_PROVIDER,
        ),
        family(
            "optional.diagnostic",
            "diagnostic.py",
            "powershell:Gepetto/smoke_test.ps1",
            provider=POWERSHELL_SMOKE_PROVIDER,
            role=MemberRole.DIAGNOSTIC,
            required=False,
        ),
    )
    return EvidenceCatalog(
        1,
        families,
        (
            ProviderContext(PYTEST_PROVIDER, standard),
            ProviderContext(FULL_PYTEST_PROVIDER, standard),
            ProviderContext(POWERSHELL_SMOKE_PROVIDER, standard),
        ),
        (OwnerBoundary(
            "E3",
            ("owned/",),
            ("bounded.powershell", "bounded.pytest"),
            (),
            False,
        ),),
    )


def changeset(catalog, path="bounded.py"):
    return ChangeSet.create(
        base_identity="base:integration",
        head_identity="head:integration",
        entries=(SnapshotEntry(
            path,
            SnapshotArea.INDEX,
            ChangeKind.MODIFIED,
            digest_content(path.encode()),
            "100644",
        ),),
        catalog_digest=catalog.digest,
    )


def t3(catalog, path="bounded.py", policy=IntegrationPolicy.OFF):
    return plan_integration(
        changeset(catalog, path), catalog, CANDIDATE, policy=policy
    )


def receipt(plan, catalog, batch, *, policy=IntegrationPolicy.OFF, code=0, probe=None):
    return execute_integration_batch(
        plan=plan,
        catalog=catalog,
        candidate_fingerprint=CANDIDATE,
        policy=policy,
        batch_id=batch.id,
        actual_context=batch.required_context,
        lane_root=Path(r"D:\integration"),
        canonical_python=Path(r"D:\python.exe"),
        powershell_path=Path("pwsh.exe"),
        candidate_probe=probe or (lambda: CANDIDATE),
        runner=lambda argv, cwd: SimpleNamespace(
            returncode=code, stdout="ok", stderr=""
        ),
    )


def complete_bundle(plan, catalog, policy=IntegrationPolicy.OFF):
    receipts = tuple(
        receipt(plan, catalog, batch, policy=policy) for batch in plan.batches
    )
    return IntegrationBundle.create(plan=plan, policy=policy, receipts=receipts)


class TestIntegrationPlanning:
    def test_prepared_candidate_gets_fresh_integration_t3_plan(self, catalog):
        plan = t3(catalog)
        assert plan.lifecycle is PlanLifecycle.INTEGRATION
        assert plan.requested_gate is GateLevel.T3
        assert plan.source_identity == integration_identity(CANDIDATE, catalog.digest)

    def test_bounded_t3_has_no_intrinsic_full_pytest(self, catalog):
        plan = t3(catalog)
        assert plan.family_ids == ("bounded.pytest",)
        assert {batch.provider for batch in plan.batches} == {PYTEST_PROVIDER}
        validate_integration_plan(
            plan, catalog, CANDIDATE, policy=IntegrationPolicy.OFF
        )

    def test_policy_on_requires_candidate_bound_full_pytest(self, catalog):
        bounded = t3(catalog)
        with pytest.raises(ContractError, match="requires Full pytest"):
            validate_integration_plan(
                bounded, catalog, CANDIDATE,
                policy=IntegrationPolicy.REQUIRE_FULL_PYTEST,
            )
        policy_plan = t3(
            catalog, policy=IntegrationPolicy.REQUIRE_FULL_PYTEST
        )
        assert {batch.provider for batch in policy_plan.batches} == {
            FULL_PYTEST_PROVIDER
        }
        validate_integration_plan(
            policy_plan, catalog, CANDIDATE,
            policy=IntegrationPolicy.REQUIRE_FULL_PYTEST,
        )

    def test_policy_off_does_not_redefine_t3(self, catalog):
        bounded = t3(catalog)
        validate_integration_plan(
            bounded, catalog, CANDIDATE, policy=IntegrationPolicy.OFF
        )

    def test_t3_pytest_provider_keeps_explicit_xdist(self, catalog):
        plan = t3(catalog)
        calls = []
        execute_integration_batch(
            plan=plan,
            catalog=catalog,
            candidate_fingerprint=CANDIDATE,
            policy=IntegrationPolicy.OFF,
            batch_id=plan.batches[0].id,
            actual_context=plan.batches[0].required_context,
            lane_root=Path(r"D:\integration"),
            canonical_python=Path(r"D:\python.exe"),
            powershell_path=Path("pwsh.exe"),
            candidate_probe=lambda: CANDIDATE,
            runner=lambda argv, cwd: calls.append(argv) or SimpleNamespace(
                returncode=0, stdout="ok", stderr=""
            ),
        )
        assert calls[0][-3:] == ("-q", "-n", "auto")

    def test_diagnostic_only_family_has_no_batch_and_does_not_block(self, catalog):
        plan = t3(catalog, "diagnostic.py")
        assert plan.family_ids == ("optional.diagnostic",)
        assert plan.batches == ()
        bundle = IntegrationBundle.create(
            plan=plan, policy=IntegrationPolicy.OFF, receipts=()
        )
        assert validate_integration_bundle(
            plan=plan,
            catalog=catalog,
            candidate_fingerprint=CANDIDATE,
            policy=IntegrationPolicy.OFF,
            bundle=bundle,
        ) == ()

    def test_identical_corrected_inputs_have_stable_plan_identity(self, catalog):
        assert t3(catalog).plan_digest == t3(catalog).plan_digest


class TestBundleValidation:
    def test_exact_complete_bundle_passes(self, catalog):
        plan = t3(catalog)
        bundle = complete_bundle(plan, catalog)
        accepted = validate_integration_bundle(
            plan=plan,
            catalog=catalog,
            candidate_fingerprint=CANDIDATE,
            policy=IntegrationPolicy.OFF,
            bundle=bundle,
        )
        assert len(accepted) == 1
        assert accepted[0].outcome is ProviderOutcome.PASS

    def test_development_receipt_cannot_satisfy_t3(self, catalog):
        development = plan_development(changeset(catalog), catalog)
        dev_batch = development.batches[0]
        dev_receipt = execute_plan_batch(
            plan=development,
            catalog=catalog,
            invocation_gate=development.requested_gate,
            batch_id=dev_batch.id,
            actual_context=dev_batch.required_context,
            lane_root=Path(r"D:\integration"),
            canonical_python=Path(r"D:\python.exe"),
            powershell_path=Path("pwsh.exe"),
            source_probe=lambda: development.source_identity,
            runner=lambda argv, cwd: SimpleNamespace(
                returncode=0, stdout="ok", stderr=""
            ),
        )
        plan = t3(catalog)
        bundle = IntegrationBundle.create(
            plan=plan, policy=IntegrationPolicy.OFF, receipts=(dev_receipt,)
        )
        with pytest.raises(ContractError, match="foreign binding"):
            validate_integration_bundle(
                plan=plan, catalog=catalog, candidate_fingerprint=CANDIDATE,
                policy=IntegrationPolicy.OFF, bundle=bundle,
            )

    def test_foreign_or_mutated_candidate_fails(self, catalog):
        plan = t3(catalog)
        bundle = complete_bundle(plan, catalog)
        with pytest.raises(ContractError, match="stale or foreign"):
            validate_integration_bundle(
                plan=plan, catalog=catalog,
                candidate_fingerprint=FOREIGN_CANDIDATE,
                policy=IntegrationPolicy.OFF, bundle=bundle,
            )
        states = iter((CANDIDATE, FOREIGN_CANDIDATE))
        mutated = receipt(
            plan, catalog, plan.batches[0], probe=lambda: next(states)
        )
        assert mutated.provider_result.outcome is ProviderOutcome.EXECUTION_ERROR

    def test_catalog_mutation_invalidates_plan_and_bundle(self, catalog):
        plan = t3(catalog)
        bundle = complete_bundle(plan, catalog)
        changed = EvidenceCatalog(
            1,
            (replace(catalog.families[0], property="mutated"), *catalog.families[1:]),
            catalog.provider_contexts,
            catalog.owner_boundaries,
        )
        with pytest.raises(ContractError, match="catalog digest"):
            validate_integration_bundle(
                plan=plan, catalog=changed, candidate_fingerprint=CANDIDATE,
                policy=IntegrationPolicy.OFF, bundle=bundle,
            )

    @pytest.mark.parametrize("code", (1, 3))
    def test_fail_or_error_outcome_blocks(self, catalog, code):
        plan = t3(catalog)
        failed = receipt(plan, catalog, plan.batches[0], code=code)
        bundle = IntegrationBundle.create(
            plan=plan, policy=IntegrationPolicy.OFF, receipts=(failed,)
        )
        with pytest.raises(ContractError, match="did not PASS"):
            validate_integration_bundle(
                plan=plan, catalog=catalog, candidate_fingerprint=CANDIDATE,
                policy=IntegrationPolicy.OFF, bundle=bundle,
            )

    def test_missing_and_wrong_context_evidence_blocks(self, catalog):
        plan = t3(catalog)
        missing = IntegrationBundle.create(
            plan=plan, policy=IntegrationPolicy.OFF, receipts=()
        )
        with pytest.raises(ContractError, match="coverage mismatch"):
            validate_integration_bundle(
                plan=plan, catalog=catalog, candidate_fingerprint=CANDIDATE,
                policy=IntegrationPolicy.OFF, bundle=missing,
            )
        with pytest.raises(ContractError, match="actual execution context"):
            execute_integration_batch(
                plan=plan, catalog=catalog, candidate_fingerprint=CANDIDATE,
                policy=IntegrationPolicy.OFF, batch_id=plan.batches[0].id,
                actual_context=replace(context(), execution_owner="foreign"),
                lane_root=Path("."), canonical_python=Path("python"),
                powershell_path=Path("pwsh"), candidate_probe=lambda: CANDIDATE,
            )

    def test_required_nonpytest_stays_separate_from_full_policy(self, catalog):
        plan = t3(
            catalog, "unmapped.py",
            policy=IntegrationPolicy.REQUIRE_FULL_PYTEST,
        )
        assert {batch.provider for batch in plan.batches} == {
            FULL_PYTEST_PROVIDER, POWERSHELL_SMOKE_PROVIDER,
        }

    def test_unsupported_bundle_schema_fails_closed(self, catalog):
        plan = t3(catalog)
        raw = complete_bundle(plan, catalog).to_dict()
        raw["schema_version"] = 2
        with pytest.raises(ContractError, match="unsupported"):
            IntegrationBundle.from_dict(raw)
