"""
---
Header_Standard: "V1.4"
Title: "WP-4 Sprint-4 Phase-1 Smoke Tests"
DocType: "Test"
System: "Gepetto"
Component: "Gepetto.Gateway.Tests.SmokePhase1"
FilePath: "Gepetto/System/gateway/tests/test_smoke_phase1.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: "Smoke tests for policy schema, policy_ref, and metrics modules before Phase-1 commit."
DocID: "9a9b8a8f-9f2a-4f81-9f6f-3d5a1f0b2c7e"
Visibility: "Visible"
Calls: []
DependsOn: []
---

Smoke tests for WP-4 Sprint-4 Phase-1 modules.
Tests schema validation, policy reference container, and metrics export.

Run: python -m pytest tests/test_smoke_phase1.py -v
"""

import sys
from pathlib import Path

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

import pytest
from policy.schema import validate_policy, Policy, BudgetConfig, RedactionConfig, PolicyValidationError
from policy.policy_ref import init_policy_ref, get_policy_ref, get_required, is_ready, _reset_for_tests
from observability.metrics import (
    metrics, set_policy_revision, set_policy_version,
    inc_policy_reload, inc_policy_deprecation
)


class TestPolicySchema:
    """Test policy/schema.py validation and Policy dataclass."""
    
    def test_valid_policy_v2_2(self):
        """Test: Valid policy v2.2 with all required fields."""
        data = {
            "version": "2.2.0",
            "revision": 1,
            "clients": {
                "test": {"trust": 3, "budget": {"daily": 100000}}
            },
            "model_allowlist": {"gpt-4o": True},
            "budgets": {"default_max_tokens": 8192},
            "redaction": {"patterns": ["(?i)password"]}
        }
        
        policy = validate_policy(data)
        assert policy.version == "2.2.0"
        assert policy.revision == 1
        assert "test" in policy.clients
        assert policy.is_model_allowed("gpt-4o") == True
        print("✅ schema.py: Valid policy OK")
    
    def test_deprecated_key_tracking(self):
        """Test: Deprecated 'external_clients' key is tracked."""
        data = {
            "version": "2.2.0",
            "revision": 1,
            "external_clients": {  # Deprecated key
                "test": {"trust": 3, "budget": {"daily": 100000}}
            },
            "model_allowlist": {"gpt-4o": True},
            "budgets": {"default_max_tokens": 8192},
            "redaction": {"patterns": ["(?i)password"]}
        }
        
        policy = validate_policy(data)
        assert "external_clients" in policy.deprecated_keys
        assert "test" in policy.clients  # Should still work
        print("✅ schema.py: Deprecated key tracking OK")
    
    def test_validation_error_invalid_semver(self):
        """Test: Invalid SemVer version raises PolicyValidationError."""
        data = {
            "version": "not-semver",  # Invalid
            "revision": 1,
            "clients": {},
            "model_allowlist": {"test": True},
            "budgets": {},
            "redaction": {"patterns": []}
        }
        
        with pytest.raises(PolicyValidationError) as exc_info:
            validate_policy(data)
        assert "SemVer" in str(exc_info.value)
        print("✅ schema.py: Validation error (SemVer) OK")
    
    def test_validation_error_empty_model_allowlist(self):
        """Test: Empty model_allowlist raises PolicyValidationError."""
        data = {
            "version": "2.2.0",
            "revision": 1,
            "clients": {"test": {"trust": 3, "budget": {"daily": 1000}}},
            "model_allowlist": {"model1": False},  # No enabled models
            "budgets": {},
            "redaction": {"patterns": []}
        }
        
        with pytest.raises(PolicyValidationError) as exc_info:
            validate_policy(data)
        # Check for substring "enabled model" (actual error: "has no enabled models")
        assert "enabled model" in str(exc_info.value).lower()
        print("✅ schema.py: Validation error (no enabled models) OK")


class TestPolicyRef:
    """Test policy/policy_ref.py reference container."""
    
    def setup_method(self):
        """Reset policy_ref before each test."""
        _reset_for_tests()
    
    def test_init_and_late_init(self):
        """Test: Init with None, then late init with policy."""
        assert not is_ready()
        
        ref = init_policy_ref()  # Init with None
        assert not is_ready()
        
        # Late init with real Policy object
        policy = Policy(
            version="2.2.0",
            revision=1,
            clients={},
            model_allowlist={"test": True},
            budgets=BudgetConfig(default_max_tokens=8192),
            redaction=RedactionConfig(patterns=[]),
            trust_levels={},
            deprecated_keys=[],
            unknown_keys=[]
        )
        init_policy_ref(policy)
        
        assert is_ready()
        assert get_policy_ref().get() == policy
        print("✅ policy_ref.py: Init + late-init OK")
    
    def test_swap_callback(self):
        """Test: Swap callback is called on set()."""
        policy1 = Policy(
            version="2.2.0",
            revision=1,
            clients={},
            model_allowlist={"test": True},
            budgets=BudgetConfig(default_max_tokens=8192),
            redaction=RedactionConfig(patterns=[]),
            trust_levels={},
            deprecated_keys=[],
            unknown_keys=[]
        )
        policy2 = Policy(
            version="2.2.1",
            revision=2,
            clients={},
            model_allowlist={"test": True},
            budgets=BudgetConfig(default_max_tokens=8192),
            redaction=RedactionConfig(patterns=[]),
            trust_levels={},
            deprecated_keys=[],
            unknown_keys=[]
        )
        
        init_policy_ref(policy1)
        
        called = []
        def on_swap(old, new):
            called.append((old, new))
        
        get_policy_ref().set(policy2, on_swap=on_swap)
        
        assert len(called) == 1
        assert called[0] == (policy1, policy2)
        print("✅ policy_ref.py: Swap callback OK")
    
    def test_get_required_raises_when_not_ready(self):
        """Test: get_required() raises when policy not loaded."""
        assert not is_ready()
        
        # Module-level get_required() is not exposed - use ref.get_required()
        ref = init_policy_ref()  # Init with None
        
        with pytest.raises(RuntimeError) as exc_info:
            ref.get_required()
        assert "not loaded" in str(exc_info.value).lower()
        print("✅ policy_ref.py: get_required() raises OK")


class TestMetrics:
    """Test observability/metrics.py Prometheus export."""
    
    def test_policy_metrics_and_prometheus_export(self):
        """Test: Policy metrics and Prometheus text export format."""
        # Set metrics
        set_policy_revision(42)
        set_policy_version("2.2.0")
        inc_policy_reload("ok")
        inc_policy_reload("validation_error")
        inc_policy_deprecation("external_clients")
        inc_policy_deprecation("external_clients")  # Increment twice
        
        # Export Prometheus
        prom = metrics.export_prometheus()
        
        # Check gauge metrics
        assert "# TYPE policy_revision gauge" in prom
        assert "policy_revision 42" in prom
        
        # Check info metric (gauge with label)
        assert "# TYPE policy_version_info gauge" in prom
        assert 'policy_version_info{version="2.2.0"} 1.00' in prom
        
        # Check counters
        assert "# TYPE policy_reload_total counter" in prom
        assert 'policy_reload_total{result="ok"} 1' in prom
        assert 'policy_reload_total{result="validation_error"} 1' in prom
        
        assert "# TYPE policy_deprecations_total counter" in prom
        assert 'policy_deprecations_total{key="external_clients"} 2' in prom
        
        print("✅ metrics.py: Prometheus export OK")
    
    def test_json_export(self):
        """Test: JSON export format."""
        set_policy_revision(99)
        inc_policy_reload("ok")
        
        json_data = metrics.export_json()
        
        assert "counters" in json_data
        assert "gauges" in json_data
        assert "summaries" in json_data
        
        # Check specific metrics
        gauges = {tuple(sorted(g["labels"].items())): g["value"] for g in json_data["gauges"].get("policy_revision", [])}
        assert gauges.get((), 0) == 99
        
        assert "policy_reload_total" in json_data["counters"]
        
        print("✅ metrics.py: JSON export OK")


if __name__ == "__main__":
    # Run with pytest
    pytest.main([__file__, "-v", "--tb=short"])
