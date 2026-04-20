# ---
# Header_Standard: "V1.4"
# Title: "M2 Worker Policy Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Policy.Tests.WorkerPolicy"
# FilePath: "Gepetto/M2/policy/tests/test_worker_policy.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: >
#   Unit tests for worker_policy evaluation helpers. evaluate_permissions
#   and evaluate_limits are covered co-located with their consumer in
#   test_governance_bundle.py. This file covers evaluate_defaults, added
#   in BL-032 AP-c1a as the new home for the temperature default
#   (migrated from the dissolved worker_governance.yaml).
# DocID: "m2-test-workerpolicy-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Policy.WorkerPolicy"
# DependsOn:
#   - "pip:pytest@8.0.0"
# ---

"""
Tests for Worker Policy evaluation (BL-032 AP-c1a).

Scope: evaluate_defaults + WorkerDefaults dataclass.

Note: evaluate_permissions / evaluate_limits are tested in
test_governance_bundle.py where their consumer lives. When that file is
migrated in AP-c1a Step 1 (governance_bundle rewrite), those tests remain
co-located with the consumer; only the new defaults evaluator lives here.
"""

from Gepetto.M2.policy.worker_policy import WorkerDefaults, evaluate_defaults


class TestEvaluateDefaults:
    """evaluate_defaults reads MK worker_policy.defaults into WorkerDefaults."""

    def test_normal_defaults(self):
        """Populated defaults section → values propagate verbatim."""
        policy = {"defaults": {"temperature": 0}}
        d = evaluate_defaults(policy)
        assert isinstance(d, WorkerDefaults)
        assert d.temperature == 0

    def test_nonzero_temperature(self):
        """Non-default temperature value is honored."""
        policy = {"defaults": {"temperature": 0.7}}
        d = evaluate_defaults(policy)
        assert d.temperature == 0.7

    def test_missing_defaults_section_falls_back(self):
        """Empty policy → safe default (temperature=0.0)."""
        d = evaluate_defaults({})
        assert isinstance(d, WorkerDefaults)
        assert d.temperature == 0.0

    def test_empty_defaults_section_falls_back(self):
        """Policy with empty defaults section → safe default."""
        d = evaluate_defaults({"defaults": {}})
        assert d.temperature == 0.0

    def test_defaults_is_frozen_dataclass(self):
        """WorkerDefaults must be immutable (frozen)."""
        import dataclasses
        d = evaluate_defaults({"defaults": {"temperature": 0.5}})
        assert dataclasses.is_dataclass(d)
        try:
            d.temperature = 0.9  # type: ignore[misc]
        except dataclasses.FrozenInstanceError:
            pass
        else:
            raise AssertionError("WorkerDefaults must be frozen")
