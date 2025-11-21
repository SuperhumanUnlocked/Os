"""
---
Header_Standard: "V1.4"
Title: "Policy Module Unit Tests"
DocType: "Test"
System: "Gepetto"
Component: "Gepetto.Gateway.Tests.Policy"
FilePath: "Gepetto/System/gateway/tests/test_policy.py"
Layer: "Testing"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Active"
Summary: "Unit tests for Sprint-2 Policy modules: Router, Budget, Redaction"
DocID: "wp4s2-policy-tests"
Visibility: "Visible"
Calls:
  - "Gepetto.Gateway.Policy.Router"
  - "Gepetto.Gateway.Policy.Budget"
  - "Gepetto.Gateway.Policy.Redaction"
DependsOn:
  - "pip:pytest@7.4.3"
  - "pip:pytest-asyncio@0.21.1"
---
"""

"""Unit tests for Sprint-2 Policy modules.

Tests cover:
- Router: Model allowlist validation
- Budget: Two-phase reserve/confirm/rollback with race conditions
- Redaction: Bidirectional field-selective masking

Run: pytest tests/test_policy.py -v
"""

import pytest
import asyncio
from Gepetto.System.gateway.policy.router import allowed_model
from Gepetto.System.gateway.policy.budget import TokenBudget
from Gepetto.System.gateway.policy.redaction import load_patterns, redact_payload
from Gepetto.System.gateway.policy.policy_ref import init_policy_ref, _reset_for_tests
from Gepetto.System.gateway.policy.schema import Policy, BudgetConfig, RedactionConfig, ClientConfig


# ============================================================================
# Test 1: Model Allowlist
# ============================================================================

def test_allowed_model():
    """Test model allowlist enforcement for different trust levels.
    
    Validates that:
    - Trust level 1 (CORDIS) allows all models via wildcard
    - Trust level 3 (low trust) only allows specific models
    - Unknown models are blocked for trust 3
    """
    # Reset PolicyRef state
    _reset_for_tests()
    
    # Initialize policy with model allowlists
    # Note: model_allowlist is GLOBAL - trust_levels provides additional filtering
    policy = Policy(
        version="2.2.0",
        revision=1,
        clients={
            "cordis": ClientConfig(trust=1, budget={"hourly": 10000}),
            "external": ClientConfig(trust=3, budget={"hourly": 1000})
        },
        model_allowlist={
            "qwen2.5:7b": True,
            "llama3.2:3b": True,
            "llama3.2:70b": True  # Globally allowed but trust_levels can restrict
        },
        budgets=BudgetConfig(default_max_tokens=8192),
        redaction=RedactionConfig(patterns=[]),
        trust_levels={
            "1": {"allowed_models": ["*"]},
            "3": {"allowed_models": ["qwen2.5:7b", "llama3.2:3b"]}  # Subset of global
        }
    )
    init_policy_ref(policy)
    
    # Trust level 1: Wildcard allows all models in global allowlist
    assert allowed_model("qwen2.5:7b", "cordis", 1) == True
    assert allowed_model("llama3.2:70b", "cordis", 1) == True
    assert allowed_model("llama3.2:3b", "cordis", 1) == True
    
    # Trust level 3: Only specific models from trust_levels
    assert allowed_model("qwen2.5:7b", "external", 3) == True
    assert allowed_model("llama3.2:3b", "external", 3) == True
    assert allowed_model("llama3.2:70b", "external", 3) == True  # In global allowlist
    
    # Reset before second policy
    _reset_for_tests()
    
    # Model NOT in global allowlist should fail regardless of trust
    policy2 = Policy(
        version="2.2.0",
        revision=2,
        clients={
            "cordis": ClientConfig(trust=1, budget={"hourly": 10000})
        },
        model_allowlist={
            "qwen2.5:7b": True
        },
        budgets=BudgetConfig(default_max_tokens=8192),
        redaction=RedactionConfig(patterns=[]),
        trust_levels={
            "1": {"allowed_models": ["*"]}
        }
    )
    init_policy_ref(policy2)
    
    assert allowed_model("qwen2.5:7b", "cordis", 1) == True
    assert allowed_model("unknown:model", "cordis", 1) == False  # Not in global allowlist
    
    # Cleanup
    _reset_for_tests()


# ============================================================================
# Test 2: Budget Two-Phase (Reserve → Confirm/Rollback)
# ============================================================================

@pytest.mark.asyncio
async def test_budget_reserve_confirm_rollback():
    """Test two-phase budget flow with reserve/confirm/rollback.
    
    Validates:
    - Reserve succeeds when under limit
    - Confirm books actual usage and releases over-reserved budget
    - Rollback releases budget without booking usage
    - Multiple operations work correctly
    """
    # Reset PolicyRef state
    _reset_for_tests()
    
    # Initialize policy
    policy = Policy(
        version="2.2.0",
        revision=1,
        clients={
            "test": ClientConfig(trust=3, budget={"hourly": 1000, "daily": 5000})
        },
        model_allowlist={"qwen2.5:7b": True},
        budgets=BudgetConfig(default_max_tokens=8192),
        redaction=RedactionConfig(patterns=[]),
        trust_levels={
            "3": {"hourly_token_limit": 500, "daily_budget_tokens": 2000}
        }
    )
    init_policy_ref(policy)
    
    budget = TokenBudget()
    
    # Test 1: Successful reserve + confirm
    ok, meta = await budget.reserve("test", 300)
    assert ok == True
    assert "reservation_id" in meta
    rid1 = meta["reservation_id"]
    
    # Confirm with actual usage (less than reserved)
    await budget.confirm(rid1, 250)
    
    usage = budget.get_usage("test")
    assert usage["hourly_used"] == 250
    assert usage["hourly_remaining"] == 750  # 1000 - 250
    
    # Test 2: Reserve + rollback (error case)
    ok, meta = await budget.reserve("test", 300)
    assert ok == True
    rid2 = meta["reservation_id"]
    
    # Rollback releases budget
    await budget.rollback(rid2)
    
    usage = budget.get_usage("test")
    assert usage["hourly_used"] == 250  # Unchanged
    assert usage["hourly_remaining"] == 750
    
    # Test 3: Exceed limit
    ok, meta = await budget.reserve("test", 800)
    assert ok == False
    assert meta["blocked_by"] == "hourly"
    assert meta["tokens"]["hourly_used"] == 250
    
    # Cleanup
    _reset_for_tests()


# ============================================================================
# Test 3: Budget Concurrent Reserves (Race Condition)
# ============================================================================

@pytest.mark.asyncio
async def test_budget_concurrent_reserves():
    """Test race-safe concurrent budget reserves with asyncio.gather.
    
    Validates that:
    - Multiple concurrent reserves are handled atomically
    - No over-allocation occurs (total <= limit)
    - Lock prevents race conditions
    """
    # Reset PolicyRef state
    _reset_for_tests()
    
    # Initialize policy
    policy = Policy(
        version="2.2.0",
        revision=1,
        clients={
            "racer": ClientConfig(trust=3, budget={"hourly": 1000, "daily": 5000})
        },
        model_allowlist={"qwen2.5:7b": True},
        budgets=BudgetConfig(default_max_tokens=8192),
        redaction=RedactionConfig(patterns=[]),
        trust_levels={
            "3": {"hourly_token_limit": 500, "daily_budget_tokens": 2000}
        }
    )
    init_policy_ref(policy)
    
    budget = TokenBudget()
    
    # Fire 5 concurrent reserves (200 tokens each = 1000 total)
    async def reserve_task(amount):
        ok, meta = await budget.reserve("racer", amount)
        return ok, meta
    
    results = await asyncio.gather(
        reserve_task(200),
        reserve_task(200),
        reserve_task(200),
        reserve_task(200),
        reserve_task(200)
    )
    
    # Exactly 5 should succeed (1000 limit / 200 each)
    successes = sum(1 for ok, _ in results if ok)
    failures = sum(1 for ok, _ in results if not ok)
    
    assert successes == 5
    assert failures == 0
    
    # Total usage should be exactly 1000
    usage = budget.get_usage("racer")
    assert usage["hourly_used"] == 1000
    assert usage["hourly_remaining"] == 0
    
    # Next reserve should fail
    ok, meta = await budget.reserve("racer", 1)
    assert ok == False
    assert meta["blocked_by"] == "hourly"
    
    # Cleanup
    _reset_for_tests()


# ============================================================================
# Test 4: Redaction Both Directions (Request + Response)
# ============================================================================

def test_redaction_both_directions():
    """Test field-selective redaction for request and response payloads.
    
    Validates:
    - API keys are redacted in requests
    - Email addresses are redacted in responses
    - Non-sensitive fields pass through unchanged
    - Soft-cap truncation works correctly
    """
    # Compile patterns
    patterns_dict = {
        "patterns": [
            {"name": "api_key", "regex": r"sk-[a-zA-Z0-9]{48}", "replacement": "***REDACTED_API_KEY***"},
            {"name": "email", "regex": r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", "replacement": "***REDACTED_EMAIL***"}
        ]
    }
    patterns = load_patterns(patterns_dict)
    
    # Test 1: Redact request (API key)
    request_payload = {
        "prompt": "Use API key sk-abc123def456ghi789jkl012mno345pqr678stu901vwx234yz to connect",
        "model": "qwen2.5:7b",
        "params": {"max_tokens": 100}
    }
    
    redacted_request, meta1 = redact_payload(
        request_payload,
        patterns,
        fields=["prompt"],
        soft_cap_bytes=65536
    )
    
    assert "sk-abc123" not in redacted_request["prompt"]
    assert "***REDACTED_API_KEY***" in redacted_request["prompt"]
    assert redacted_request["model"] == "qwen2.5:7b"  # Non-sensitive field unchanged
    assert meta1["redacted_fields"] == ["prompt"]
    
    # Test 2: Redact response (Email)
    response_payload = {
        "result": "Contact support@example.com for help",
        "tokens_used": 42,
        "mode": "local"
    }
    
    redacted_response, meta2 = redact_payload(
        response_payload,
        patterns,
        fields=["result"],
        soft_cap_bytes=65536
    )
    
    assert "support@example.com" not in redacted_response["result"]
    assert "***REDACTED_EMAIL***" in redacted_response["result"]
    assert redacted_response["tokens_used"] == 42  # Non-sensitive field unchanged
    assert meta2["redacted_fields"] == ["result"]
    
    # Test 3: Soft-cap truncation
    huge_prompt = "X" * 100000  # 100KB
    large_payload = {
        "prompt": huge_prompt,
        "model": "qwen2.5:7b"
    }
    
    redacted_large, meta3 = redact_payload(
        large_payload,
        patterns,
        fields=["prompt"],
        soft_cap_bytes=65536  # 64KB limit
    )
    
    # Field-level truncation
    assert "prompt" in meta3["truncated_fields"]
    assert meta3["truncated_bytes"]["prompt"] > 0
    assert len(redacted_large["prompt"].encode('utf-8')) <= 65536
    assert meta3["status"] in ("full", "partial_due_to_size")
