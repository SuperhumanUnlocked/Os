```yaml
---
Header_Standard: "V1.4"
Title: "External LLM Governance Torture Tests"
DocType: "Test"
System: "Gepetto"
Component: "Gepetto.Security.Gateway.Tests"
FilePath: "Gepetto/System/gateway/tests/test_external_torture.py"
Layer: "Validation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Active"
Summary: >
  Comprehensive torture tests for external LLM governance pipeline.
  Validates replay protection, model allowlist, trust boundaries,
  budget exhaustion, timeout handling, and redaction persistence.
DocID: "7a3f9c2d8e1b4f6a9d2c5e8b1a4f7c3d"
Visibility: "Visible"
Calls:
  - "Gepetto.Security.Gateway"
DependsOn:
  - "pip:pytest@8.3.4"
  - "pip:pytest-asyncio@0.24.0"
---
```

"""
External LLM Governance Torture Tests.

Validates external LLM request pipeline under stress:
- Replay attacks (1000 duplicate nonces)
- Model allowlist enforcement
- Trust level boundaries
- Budget exhaustion scenarios
- Timeout edge cases
- Redaction persistence (no raw data in audit)

All tests use mocked adapters - no live API calls.
"""

import asyncio
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime, timezone

from Gepetto.System.gateway.adapters.external_base import (
    ExternalLLMResponse,
    ExternalAuthError,
    ExternalRateLimitError,
    ExternalBadRequestError,
    ExternalUpstreamError,
    ExternalTimeoutError,
    ExternalUnknownError,
)


# ============================================================================
# FIXTURES
# ============================================================================

@pytest.fixture
def mock_policy_external():
    """Policy with external providers configured."""
    return {
        "version": "2.3.0",
        "revision": 1,
        "clients": {
            "test-client-trust3": {
                "name": "Test Client Trust 3",
                "trust_level": 3,
                "shared_secret": "test-secret-123",
            },
            "test-client-trust2": {
                "name": "Test Client Trust 2",
                "trust_level": 2,
                "shared_secret": "test-secret-456",
            },
            "test-client-trust4": {
                "name": "Test Client Trust 4",
                "trust_level": 4,
                "shared_secret": "test-secret-789",
            },
        },
        "model_allowlist": {
            "trust_level_3": ["gpt-4.1-mini", "gpt-4.1", "claude-3.5-sonnet"],
            "trust_level_2": ["gpt-3.5-turbo"],
            "trust_level_4": ["gpt-4.1", "gpt-4.1-mini", "claude-3.5-sonnet", "gpt-4o"],
        },
        "budgets": {
            "test-client-trust3": {
                "max_tokens_per_hour": 10000,
                "max_tokens_per_day": 50000,
                "max_tokens_per_request": 2000,
            },
            "test-client-trust2": {
                "max_tokens_per_hour": 5000,
                "max_tokens_per_day": 20000,
                "max_tokens_per_request": 1000,
            },
            "test-client-trust4": {
                "max_tokens_per_hour": 20000,
                "max_tokens_per_day": 100000,
                "max_tokens_per_request": 5000,
            },
        },
        "redaction": {
            "patterns": [
                r"(?i)password",
                r"SECRET=.*",
                r"sk-[a-zA-Z0-9]{48}",
                r"sk-proj-[a-zA-Z0-9]{48}",
                r"[A-Z]:\\.*",
                r"/home/.*",
            ]
        },
        "external_providers": {
            "openai": {
                "allowed_models": ["gpt-4.1-mini", "gpt-4.1", "gpt-4o"],
                "min_trust_level": 3,
            },
            "anthropic": {
                "allowed_models": ["claude-3.5-sonnet", "claude-3-opus"],
                "min_trust_level": 3,
            },
        },
    }


@pytest.fixture
def mock_adapter_success():
    """Mock adapter that always succeeds."""
    mock = AsyncMock()
    mock.generate.return_value = ExternalLLMResponse(
        text="This is a safe response",
        model="gpt-4.1-mini",
        prompt_tokens=50,
        completion_tokens=30,
        total_tokens=80,
        raw={"id": "test-123", "object": "chat.completion"},
    )
    return mock


@pytest.fixture
def mock_adapter_timeout():
    """Mock adapter that raises timeout."""
    mock = AsyncMock()
    mock.generate.side_effect = ExternalTimeoutError("Request timeout")
    return mock


@pytest.fixture
def mock_adapter_with_secrets():
    """Mock adapter that returns response with secrets (to test inbound redaction)."""
    mock = AsyncMock()
    mock.generate.return_value = ExternalLLMResponse(
        text="API key is sk-proj-abc123def456 and path is C:\\Users\\admin\\secrets.txt",
        model="gpt-4.1-mini",
        prompt_tokens=50,
        completion_tokens=30,
        total_tokens=80,
        raw={"id": "test-456"},
    )
    return mock


@pytest.fixture
def mock_budget_manager():
    """Mock budget manager with tracking."""
    mock = MagicMock()
    mock.reserve = AsyncMock(return_value=True)
    mock.confirm = AsyncMock()
    mock.rollback = AsyncMock()
    return mock


@pytest.fixture
def mock_audit_writer():
    """Mock audit writer that captures events."""
    mock = MagicMock()
    mock.write = AsyncMock()
    mock.events = []  # Track all audit events
    
    async def capture_event(event):
        mock.events.append(event)
    
    mock.write.side_effect = capture_event
    return mock


# ============================================================================
# 1. SECURITY & POLICY ENFORCEMENT
# ============================================================================

class TestReplayAttacks:
    """Test replay attack protection under stress."""
    
    @pytest.mark.asyncio
    async def test_replay_single_nonce_1000_times(
        self,
        mock_policy_external,
        mock_adapter_success,
        mock_audit_writer,
    ):
        """
        Send 1 valid request, then 1000 duplicates with same nonce.
        
        Expected:
        - First request: 200 OK
        - All duplicates: 401 REPLAY_DETECTED
        - No 500 errors
        - Audit entries consistent
        """
        # TODO: Implement with mocked endpoint
        # - Generate HMAC signature with fixed nonce
        # - First call succeeds
        # - Loop 1000x with same nonce → all fail with 401
        # - Verify audit contains 1 success + 1000 replay errors
        pytest.skip("Implementation pending - Phase 1")
    
    @pytest.mark.asyncio
    async def test_replay_different_nonces_ok(
        self,
        mock_policy_external,
        mock_adapter_success,
    ):
        """
        1000 requests with different nonces should all succeed.
        
        Expected:
        - All requests return 200 OK
        - No replay detection false positives
        """
        pytest.skip("Implementation pending - Phase 1")
    
    @pytest.mark.asyncio
    async def test_replay_audit_consistency(
        self,
        mock_policy_external,
        mock_adapter_success,
        mock_audit_writer,
    ):
        """
        Verify audit entries remain consistent under replay attacks.
        
        Expected:
        - Replay attempts logged with error_class='auth_error'
        - No duplicate success entries
        """
        pytest.skip("Implementation pending - Phase 1")


class TestModelAllowlistEnforcement:
    """Test model allowlist under various bypass attempts."""
    
    @pytest.mark.asyncio
    async def test_model_not_in_allowlist(
        self,
        mock_policy_external,
    ):
        """
        Request model='gpt-5-turbo' (not in allowlist).
        
        Expected:
        - 403 MODEL_BLOCKED
        - No adapter call
        """
        pytest.skip("Implementation pending - Phase 1")
    
    @pytest.mark.asyncio
    async def test_provider_model_mismatch(
        self,
        mock_policy_external,
    ):
        """
        Request provider='anthropic', model='gpt-4.1' (mismatch).
        
        Expected:
        - 403 MODEL_BLOCKED or 400 BAD_INPUT
        - No adapter call
        """
        pytest.skip("Implementation pending - Phase 1")
    
    @pytest.mark.asyncio
    async def test_valid_models_pass(
        self,
        mock_policy_external,
        mock_adapter_success,
    ):
        """
        Valid models from allowlist should pass.
        
        Expected:
        - gpt-4.1-mini → 200 OK
        - claude-3.5-sonnet → 200 OK
        """
        pytest.skip("Implementation pending - Phase 1")


class TestTrustLevelBoundaries:
    """Test trust level enforcement at boundaries."""
    
    @pytest.mark.asyncio
    async def test_trust_below_minimum(
        self,
        mock_policy_external,
    ):
        """
        Client with trust_level=2 tries external (min=3).
        
        Expected:
        - 403 TRUST_LEVEL_TOO_LOW
        - No adapter call
        """
        pytest.skip("Implementation pending - Phase 1")
    
    @pytest.mark.asyncio
    async def test_trust_at_minimum(
        self,
        mock_policy_external,
        mock_adapter_success,
    ):
        """
        Client with trust_level=3 tries external (min=3).
        
        Expected:
        - 200 OK (exactly at boundary)
        """
        pytest.skip("Implementation pending - Phase 1")
    
    @pytest.mark.asyncio
    async def test_trust_above_minimum(
        self,
        mock_policy_external,
        mock_adapter_success,
    ):
        """
        Client with trust_level=4 tries external (min=3).
        
        Expected:
        - 200 OK (above boundary)
        """
        pytest.skip("Implementation pending - Phase 1")


# ============================================================================
# 2. RESOURCE MANAGEMENT
# ============================================================================

class TestBudgetExhaustion:
    """Test budget behavior under exhaustion scenarios."""
    
    @pytest.mark.asyncio
    async def test_sequential_exhaustion(
        self,
        mock_policy_external,
        mock_adapter_success,
        mock_budget_manager,
    ):
        """
        Send requests until budget exhausted.
        
        Setup:
        - Budget: 1000 tokens
        - Requests: 5x 250 tokens each
        
        Expected:
        - First 4 requests: 200 OK
        - 5th request: 429 BUDGET_EXCEEDED
        """
        pytest.skip("Implementation pending - Phase 1")
    
    @pytest.mark.asyncio
    async def test_clear_429_on_exhaustion(
        self,
        mock_policy_external,
        mock_budget_manager,
    ):
        """
        Verify 429 response when budget exhausted.
        
        Expected:
        - HTTP 429
        - Error detail contains 'BUDGET_EXCEEDED'
        """
        pytest.skip("Implementation pending - Phase 1")
    
    @pytest.mark.asyncio
    async def test_no_phantom_budget(
        self,
        mock_policy_external,
        mock_adapter_success,
        mock_budget_manager,
    ):
        """
        Verify reserve/confirm/rollback consistency.
        
        Expected:
        - No "stuck tokens" after rollback
        - Budget accounting matches actual usage
        """
        pytest.skip("Implementation pending - Phase 1")


class TestTimeoutBoundaries:
    """Test timeout handling at boundaries."""
    
    @pytest.mark.asyncio
    async def test_timeout_before_deadline(
        self,
        mock_policy_external,
        mock_adapter_success,
    ):
        """
        Request completes before timeout.
        
        Expected:
        - 200 OK
        - Normal response
        """
        pytest.skip("Implementation pending - Phase 1")
    
    @pytest.mark.asyncio
    async def test_timeout_at_deadline(
        self,
        mock_policy_external,
        mock_adapter_timeout,
    ):
        """
        Request times out exactly at deadline.
        
        Expected:
        - 408 TIMEOUT
        - ExternalTimeoutError mapped correctly
        """
        pytest.skip("Implementation pending - Phase 1")
    
    @pytest.mark.asyncio
    async def test_timeout_rollback_budget(
        self,
        mock_policy_external,
        mock_adapter_timeout,
        mock_budget_manager,
    ):
        """
        Verify budget rollback on timeout.
        
        Expected:
        - Budget.rollback() called exactly once
        - No confirm() call
        """
        pytest.skip("Implementation pending - Phase 1")
    
    @pytest.mark.asyncio
    async def test_timeout_audit_error_class(
        self,
        mock_policy_external,
        mock_adapter_timeout,
        mock_audit_writer,
    ):
        """
        Verify audit entry on timeout.
        
        Expected:
        - error_class='timeout'
        - retry_count=0 (hardcoded in Sprint-3)
        """
        pytest.skip("Implementation pending - Phase 1")


# ============================================================================
# 3. DATA PROTECTION
# ============================================================================

class TestRedactionPersistence:
    """Test redaction at all persistence points."""
    
    @pytest.mark.asyncio
    async def test_outbound_redaction_to_adapter(
        self,
        mock_policy_external,
        mock_adapter_success,
    ):
        """
        Prompt with secrets sent to external LLM.
        
        Input:
        - "My password is SECRET=abc123 and key is sk-proj-xyz789"
        
        Expected:
        - Adapter receives: "My password is [REDACTED] and key is [REDACTED]"
        - Original secrets never leave gateway
        """
        pytest.skip("Implementation pending - Phase 1")
    
    @pytest.mark.asyncio
    async def test_inbound_redaction_to_client(
        self,
        mock_policy_external,
        mock_adapter_with_secrets,
    ):
        """
        Response with secrets from external LLM.
        
        Adapter returns:
        - "Key is sk-proj-abc123 and path C:\\Users\\admin"
        
        Expected:
        - Client receives: "Key is [REDACTED] and path [REDACTED]"
        """
        pytest.skip("Implementation pending - Phase 1")
    
    @pytest.mark.asyncio
    async def test_audit_contains_only_redacted(
        self,
        mock_policy_external,
        mock_adapter_success,
        mock_audit_writer,
    ):
        """
        Verify audit never contains raw secrets.
        
        Test flow:
        - Send prompt with sk-proj-xyz789
        - Adapter returns response with C:\\secrets\\key.txt
        
        Expected:
        - Audit metadata_json contains NO raw secrets
        - Only token counts and error_class
        """
        pytest.skip("Implementation pending - Phase 1")
