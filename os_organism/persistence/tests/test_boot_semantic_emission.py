from __future__ import annotations

import dataclasses
import shutil
from argparse import Namespace
from pathlib import Path

import pytest

from os_organism.MK.governance.testing import make_test_governance_db
from os_organism.persistence import cli as pcli
from os_organism.persistence.cli import _preflight_one, _startup_semantic, cmd_preflight
from os_organism.persistence.db_registry import DEFAULT_DB_REGISTRY, expected_version
from os_organism.persistence.identity import stamp_identity
from os_organism.persistence.recovery import (
    RecoveryAction,
    RecoveryCapability,
    execute_recovery_plan,
    plan_recovery,
)
from os_organism.persistence.resilience_policy import (
    BootDecision,
    load_resilience_policy,
)
from os_organism.persistence.seed_validation import ExportGateFault, GateFault
from os_organism.persistence.startup_integrity import (
    IntegrityCategory,
    StartupIntegrityResult,
    _rule,
    _run_semantic,
    classify,
)

_SEMANTIC_CLASSES = (
    "cross_db_fk_inconsistency", "data_drift", "semantic_validation_unavailable")


class _FakeCheck:
    def __init__(self, faults):
        self._faults = faults

    def check(self, ctx):
        return self._faults


class _RaisingCheck:
    def check(self, ctx):
        raise RuntimeError("boom")


def _fault(code):
    return GateFault(code, "x")


@pytest.fixture
def policy():
    return load_resilience_policy().policy


@pytest.fixture(scope="module")
def governance_template(tmp_path_factory) -> Path:
    """One governance DB per module through the real MK migration + seed chain;
    tests take a byte copy. Safe because the build leaves a single file: the last
    WAL connection folded and removed its sidecars (asserted)."""
    db = make_test_governance_db(tmp_path_factory.mktemp("governance-template"))
    assert not db.with_name(db.name + "-wal").exists() and not db.with_name(db.name + "-shm").exists()
    return db


def _governance_copy(template: Path, directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    return Path(shutil.copyfile(template, directory / template.name))


@pytest.fixture
def gov_db(tmp_path, governance_template):
    db = _governance_copy(governance_template, tmp_path)
    stamp_identity(db, db_role="governance", schema_owner="MK")
    return db


def _classify(gov_db, policy, **kw):
    return classify(
        gov_db, expected_version=expected_version(DEFAULT_DB_REGISTRY["governance"]),
        db_role="governance", schema_owner="MK", policy=policy, db_name="governance",
        **kw)


# --------------------------------------------------------------------------
# Emission mapping (§3 table)
# --------------------------------------------------------------------------

# Finding -> emitted class. Every semantic class boots CONDITIONAL and never
# restores (TestPolicyAndPlan), so a row here decides the label, not the boot.
_EMISSIONS = [
    pytest.param(lambda: [_FakeCheck([_fault(ExportGateFault.CROSS_DB_ORPHAN_REFERENCE)])],
                 "cross_db_fk_inconsistency", id="orphan"),
    *(pytest.param(lambda code=code: [_FakeCheck([_fault(code)])], "data_drift", id=f"governance-{code.value}")
      for code in (ExportGateFault.REQUIRED_ROW_MISSING, ExportGateFault.REQUIRED_FIELD_MISMATCH,
                   ExportGateFault.ROSTER_MEMBER_UNEXPECTED, ExportGateFault.ROSTER_MEMBER_MISSING,
                   ExportGateFault.FIELD_DRIFT)),
    pytest.param(lambda: [_FakeCheck([_fault(ExportGateFault.SEMANTIC_VALIDATION_UNAVAILABLE)])],
                 "semantic_validation_unavailable", id="unavailable-is-not-data-drift"),
    pytest.param(lambda: [_RaisingCheck()], "semantic_validation_unavailable", id="raising-check"),
    pytest.param(lambda: [_FakeCheck([_fault(ExportGateFault.FIELD_DRIFT)]), _RaisingCheck()],
                 "semantic_validation_unavailable", id="unavailable-takes-precedence"),
    pytest.param(lambda: [_FakeCheck([])], None, id="clean"),
]


class TestMapping:
    @pytest.mark.tier_b
    @pytest.mark.parametrize(("checks", "emitted"), _EMISSIONS)
    def test_a_finding_maps_to_its_class(self, checks, emitted):
        result = _run_semantic(checks(), None)
        if emitted is None:
            assert result is None
        else:
            assert result[0] == emitted


# --------------------------------------------------------------------------
# classify emission (only on an otherwise-OK DB)
# --------------------------------------------------------------------------

class TestClassifyEmission:
    def test_healthy_no_checks_is_ok(self, gov_db, policy):
        assert _classify(gov_db, policy).category is IntegrityCategory.OK

    def test_healthy_clean_checks_is_ok(self, gov_db, policy):
        result = _classify(gov_db, policy, semantic_checks=[_FakeCheck([])])
        assert result.category is IntegrityCategory.OK
        assert result.failure_class == "ok"

    def test_field_drift_emits_data_drift(self, gov_db, policy):
        result = _classify(gov_db, policy,
                           semantic_checks=[_FakeCheck([_fault(ExportGateFault.FIELD_DRIFT)])])
        assert result.category is IntegrityCategory.INTEGRITY_FAULT
        assert result.failure_class == "data_drift"



# --------------------------------------------------------------------------
# Policy totality + plan/execute (report-only, never a restore)
# --------------------------------------------------------------------------

def _deferred(fc, policy):
    return StartupIntegrityResult(
        category=IntegrityCategory.INTEGRITY_FAULT, failure_class=fc,
        rule=policy.severity_gradient[fc], setup_state=None, raw_state=fc,
        recovery_command="cmd", detail="", current_version=1, expected_version=1,
        db_name="governance", db_path=Path("g.db"))


class TestPolicyAndPlan:
    @pytest.mark.tier_b
    def test_all_three_classes_have_policy_rules(self, policy):
        for cls in _SEMANTIC_CLASSES:
            assert _rule(policy, cls).boot is BootDecision.CONDITIONAL

    @pytest.mark.parametrize("fc", _SEMANTIC_CLASSES)
    def test_plan_is_conditional_none_boots(self, fc, policy):
        plan = plan_recovery(_deferred(fc, policy), RecoveryCapability("g", True, True))
        assert plan.action is RecoveryAction.NONE
        assert plan.boots is True

    @pytest.mark.parametrize("fc", _SEMANTIC_CLASSES)
    def test_execute_never_restores(self, fc, policy, tmp_path):
        from os_organism.persistence.recovery import RecoveryContext
        plan = plan_recovery(_deferred(fc, policy), RecoveryCapability("g", True, True))
        ctx = RecoveryContext(
            db_path=tmp_path / "g.db", db_name="g", db_role="governance",
            schema_owner="MK", expected_version=1, snapshot_dir=tmp_path,
            migrations_dir=tmp_path, capability=RecoveryCapability("g", True, True))
        result = execute_recovery_plan(plan, ctx, policy)
        assert result.success is True
        assert result.action_taken is RecoveryAction.NONE


# --------------------------------------------------------------------------
# Preflight exit semantics + once-per-boot binding
# --------------------------------------------------------------------------

@pytest.mark.os_organism_proof("ec_registry.instance_lifecycle_authority.wiring.persistence")
class TestPreflightBoot:
    def _gov_spec(self, gov_db):
        return dataclasses.replace(DEFAULT_DB_REGISTRY["governance"], db_path=gov_db)

    def test_conditional_finding_exit_zero(self, gov_db, policy):
        # A CONDITIONAL semantic finding must let services start (dry-run exit 0).
        rc = _preflight_one(
            self._gov_spec(gov_db), policy, dry_run=True,
            semantic_checks=[_FakeCheck([_fault(ExportGateFault.FIELD_DRIFT)])])
        assert rc == 0

    def test_unavailable_finding_exit_zero(self, gov_db, policy):
        rc = _preflight_one(self._gov_spec(gov_db), policy, dry_run=True,
                            semantic_checks=[_RaisingCheck()])
        assert rc == 0

    def test_healthy_exit_zero(self, gov_db, policy):
        rc = _preflight_one(self._gov_spec(gov_db), policy, dry_run=True,
                            semantic_checks=[_FakeCheck([])])
        assert rc == 0

    def test_binding_is_c1_c2_c3(self, gov_db):
        checks, ctx, cleanup = _startup_semantic(
            self._gov_spec(gov_db), DEFAULT_DB_REGISTRY)
        try:
            assert {type(c).__name__ for c in checks} == {
                "CrossDbReferenceCheck", "RequiredRowCheck", "ReconstructionDriftCheck",
                "GrantsShapeCheck"}
            assert ctx.operation.value == "startup"
            # C4 reads the live governance DB through the counterpart map.
            assert ctx.counterparts["governance"] == gov_db
        finally:
            cleanup()

    def test_runs_once_governance_leg_only(self, gov_db, monkeypatch):
        seen = []

        def spy(spec, reg):
            seen.append(spec.db_role)
            return (), None, (lambda: None)

        monkeypatch.setattr(pcli, "_startup_semantic", spy)
        registry = {"governance": self._gov_spec(gov_db)}
        cmd_preflight(Namespace(dry_run=True), registry)
        assert seen == ["governance"]
