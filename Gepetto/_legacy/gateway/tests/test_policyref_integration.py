"""
Test PolicyRef integration with helpers module.

Validates that get_active_policy() works correctly with PolicyRef.
"""

import pytest
from Gepetto.System.gateway.policy.policy_ref import init_policy_ref, _reset_for_tests
from Gepetto.System.gateway.policy.helpers import get_active_policy, PolicyNotReadyError
from Gepetto.System.gateway.policy.schema import Policy, BudgetConfig, RedactionConfig


@pytest.fixture(autouse=True)
def clean():
    """Reset PolicyRef state before and after each test."""
    _reset_for_tests()
    yield
    _reset_for_tests()


def _make_policy(rev=1):
    """Helper to create minimal valid policy."""
    return Policy(
        version="2.2.0",
        revision=rev,
        clients={},
        model_allowlist={"gpt-4o": True},
        budgets=BudgetConfig(default_max_tokens=8192),
        redaction=RedactionConfig(patterns=[]),
        trust_levels={},
        deprecated_keys=[]
    )


def test_get_active_policy_raises_before_init():
    """get_active_policy() should raise PolicyNotReadyError before init."""
    with pytest.raises(PolicyNotReadyError):
        get_active_policy()


def test_get_active_policy_after_init_ok():
    """get_active_policy() should return policy after init."""
    init_policy_ref(_make_policy(rev=1))
    policy = get_active_policy()
    assert policy.revision == 1
    assert policy.version == "2.2.0"


def test_get_active_policy_reflects_updates():
    """get_active_policy() should reflect PolicyRef updates."""
    from Gepetto.System.gateway.policy.policy_ref import get_policy_ref
    
    init_policy_ref(_make_policy(rev=1))
    assert get_active_policy().revision == 1
    
    # Update to revision 2 using set() directly
    get_policy_ref().set(_make_policy(rev=2))
    assert get_active_policy().revision == 2
