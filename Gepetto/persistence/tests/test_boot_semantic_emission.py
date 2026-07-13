# ---
# Header_Standard: "V1.4"
# Title: "Boot-Gate Semantic Emission Tests (Slice-2)"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Persistence.Tests"
# FilePath: "Gepetto/persistence/tests/test_boot_semantic_emission.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Draft"
# Status: "Active"
# Summary: >
#   BL-079 AP-8 tests: subcode->startup-class mapping; classify emits the semantic
#   class only on an otherwise-OK DB; all three classes have policy rules and plan
#   CONDITIONAL/no-restore; unavailable != data_drift; preflight exit lets a
#   CONDITIONAL finding boot; healthy is clean; run once, governance leg only.
# DocID: "bca6510a230000000000000000000000"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pytest@8.3.3"
# ---

from __future__ import annotations

import dataclasses
from argparse import Namespace
from pathlib import Path

import pytest

from Gepetto.MK.governance.testing import make_test_governance_db
from Gepetto.persistence import cli as pcli
from Gepetto.persistence.cli import _preflight_one, _startup_semantic, cmd_preflight
from Gepetto.persistence.db_registry import DEFAULT_DB_REGISTRY, expected_version
from Gepetto.persistence.identity import stamp_identity
from Gepetto.persistence.recovery import (
    RecoveryAction,
    RecoveryCapability,
    execute_recovery_plan,
    plan_recovery,
)
from Gepetto.persistence.resilience_policy import BootDecision, load_resilience_policy
from Gepetto.persistence.startup_integrity import (
    IntegrityCategory,
    StartupIntegrityResult,
    _run_semantic,
    _rule,
    classify,
)
from Gepetto.persistence.seed_validation import ExportGateFault, GateFault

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


@pytest.fixture
def gov_db(tmp_path):
    db = make_test_governance_db(tmp_path)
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

class TestMapping:
    def test_orphan_maps_to_cross_db_fk(self):
        cls, _ = _run_semantic([_FakeCheck([_fault(ExportGateFault.CROSS_DB_ORPHAN_REFERENCE)])], None)
        assert cls == "cross_db_fk_inconsistency"

    @pytest.mark.parametrize("code", [
        ExportGateFault.REQUIRED_ROW_MISSING,
        ExportGateFault.REQUIRED_FIELD_MISMATCH,
        ExportGateFault.ROSTER_MEMBER_UNEXPECTED,
        ExportGateFault.ROSTER_MEMBER_MISSING,
        ExportGateFault.FIELD_DRIFT,
    ])
    def test_governance_findings_map_to_data_drift(self, code):
        cls, _ = _run_semantic([_FakeCheck([_fault(code)])], None)
        assert cls == "data_drift"

    def test_unavailable_is_not_data_drift(self):
        cls, _ = _run_semantic([_FakeCheck([_fault(ExportGateFault.SEMANTIC_VALIDATION_UNAVAILABLE)])], None)
        assert cls == "semantic_validation_unavailable"

    def test_raising_check_is_unavailable(self):
        cls, _ = _run_semantic([_RaisingCheck()], None)
        assert cls == "semantic_validation_unavailable"

    def test_precedence_unavailable_over_findings(self):
        cls, _ = _run_semantic([
            _FakeCheck([_fault(ExportGateFault.FIELD_DRIFT)]), _RaisingCheck()], None)
        assert cls == "semantic_validation_unavailable"

    def test_clean_returns_none(self):
        assert _run_semantic([_FakeCheck([])], None) is None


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

    def test_orphan_emits_cross_db_fk(self, gov_db, policy):
        result = _classify(gov_db, policy, semantic_checks=[
            _FakeCheck([_fault(ExportGateFault.CROSS_DB_ORPHAN_REFERENCE)])])
        assert result.failure_class == "cross_db_fk_inconsistency"

    def test_raising_check_emits_unavailable(self, gov_db, policy):
        result = _classify(gov_db, policy, semantic_checks=[_RaisingCheck()])
        assert result.failure_class == "semantic_validation_unavailable"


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
        from Gepetto.persistence.recovery import RecoveryContext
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
                "CrossDbReferenceCheck", "RequiredRowCheck", "ReconstructionDriftCheck"}
            assert ctx.operation.value == "startup"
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
