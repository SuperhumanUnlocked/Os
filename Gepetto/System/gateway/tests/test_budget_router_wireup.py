"""
Test Budget and Router wiring with PolicyRef.

Validates that TokenBudget and router functions read from PolicyRef.
"""

import pytest
from Gepetto.System.gateway.policy.policy_ref import init_policy_ref, get_policy_ref, _reset_for_tests
from Gepetto.System.gateway.policy.schema import Policy, BudgetConfig, RedactionConfig
from Gepetto.System.gateway.policy.budget import TokenBudget
from Gepetto.System.gateway.policy.router import allowed_model


@pytest.fixture(autouse=True)
def clean():
    """Reset PolicyRef state before and after each test."""
    _reset_for_tests()
    yield
    _reset_for_tests()


def _make_policy(models=None):
    """Helper to create minimal valid policy."""
    if models is None:
        models = {"gpt-4o": True}
    
    return Policy(
        version="2.2.0",
        revision=1,
        clients={},
        model_allowlist=models,
        budgets=BudgetConfig(default_max_tokens=8192),
        redaction=RedactionConfig(patterns=[]),
        trust_levels={},
        deprecated_keys=[]
    )


def test_budget_reads_from_policyref():
    """TokenBudget() should initialize with policy from PolicyRef."""
    init_policy_ref(_make_policy())
    
    # Constructor should not crash
    budget = TokenBudget()
    assert budget is not None


def test_budget_fails_before_policy_ready():
    """TokenBudget() should raise if policy not ready."""
    from Gepetto.System.gateway.policy.helpers import PolicyNotReadyError
    
    # No init_policy_ref() called
    with pytest.raises(PolicyNotReadyError):
        TokenBudget()


def test_router_uses_latest_policy():
    """allowed_model() should read from PolicyRef."""
    # Policy blocks gpt-4o
    init_policy_ref(_make_policy(models={"gpt-4o": False}))
    assert allowed_model("gpt-4o", "test-client", 3) is False
    
    # Update policy to allow gpt-4o
    get_policy_ref().set(_make_policy(models={"gpt-4o": True}))
    assert allowed_model("gpt-4o", "test-client", 3) is True


def test_router_wildcard_support():
    """allowed_model() should respect wildcard in allowlist."""
    init_policy_ref(_make_policy(models={"*": True}))
    assert allowed_model("any-model", "test-client", 3) is True
