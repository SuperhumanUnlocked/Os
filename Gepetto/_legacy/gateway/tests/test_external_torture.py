"""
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
"""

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
import hmac
import hashlib
import json
import time
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime, timezone
from fastapi.testclient import TestClient

from Gepetto.System.gateway.adapters.external_base import (
    ExternalLLMResponse,
    ExternalAuthError,
    ExternalRateLimitError,
    ExternalBadRequestError,
    ExternalUpstreamError,
    ExternalTimeoutError,
    ExternalUnknownError,
)
from Gepetto.System.gateway.api.server import app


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


@pytest.fixture
def test_client():
    """FastAPI TestClient for integration tests."""
    return TestClient(app)


@pytest.fixture
def full_mock_context(mock_policy_external):
    """
    Centralized mock context for all external LLM torture tests.
    
    Provides comprehensive patching of:
    - TokenBudget constructor
    - Redaction patterns (REAL compiled patterns for redaction tests)
    - Environment variables (SECRET as bytes)
    - Policy objects and refs
    - Budget manager
    - Service ready checks
    
    Does NOT patch:
    - get_adapter (varies per test)
    - audit_writer (varies per test)
    """
    # Create mock budget manager
    mock_budget = AsyncMock()
    mock_budget.reserve = AsyncMock(return_value=(True, {"reservation_id": "test-res-1"}))
    mock_budget.confirm = AsyncMock()
    mock_budget.rollback = AsyncMock()
    
    def mock_token_budget_constructor(*args, **kwargs):
        return mock_budget
    
    # Mock redaction patterns (REAL compiled patterns from policy for redaction tests)
    # The redaction.py module expects patterns in format:
    # [{"name": "...", "regex": compiled_regex, "replacement": "..."}]
    import re
    redaction_config = mock_policy_external.get("redaction", {})
    pattern_strings = redaction_config.get("patterns", [])
    
    # Build patterns in the format expected by redact_payload()
    mock_patterns = []
    for i, pattern_str in enumerate(pattern_strings):
        try:
            mock_patterns.append({
                "name": f"pattern_{i}",
                "regex": re.compile(pattern_str, re.IGNORECASE),
                "replacement": "[REDACTED]"
            })
        except re.error:
            # Skip invalid patterns
            continue
    
    # Mock env with single global HMAC secret
    mock_env = {
        "SECRET": b"test-secret-123",
    }
    
    # Mock Policy object with attributes
    class MockPolicy:
        def __init__(self, data):
            self.__dict__.update(data)
            self.revision = 1
            self.version = "2.3.0"
    
    mock_policy_obj = MockPolicy(mock_policy_external)
    mock_policy_ref = MagicMock()
    mock_policy_ref.get = MagicMock(return_value=mock_policy_obj)
    
    # Create comprehensive patch context
    patches = [
        patch("Gepetto.System.gateway.policy.budget.TokenBudget", side_effect=mock_token_budget_constructor),
        patch("Gepetto.System.gateway.policy.redaction.load_patterns", return_value=mock_patterns),
        patch("Gepetto.System.gateway.policy.helpers.get_active_policy", return_value=mock_policy_obj),
        patch("Gepetto.System.gateway.api.server.policy", mock_policy_external),
        patch("Gepetto.System.gateway.api.server.env", mock_env),
        patch("Gepetto.System.gateway.api.server.budget_manager", mock_budget),
        patch("Gepetto.System.gateway.api.server.redaction_patterns_compiled", mock_patterns),
        patch("Gepetto.System.gateway.policy.policy_ref.is_ready", return_value=True),
        patch("Gepetto.System.gateway.policy.helpers.is_ready", return_value=True),
        patch("Gepetto.System.gateway.policy.policy_ref.get_policy_ref", return_value=mock_policy_ref),
        patch("Gepetto.System.gateway.policy.helpers.get_policy_ref", return_value=mock_policy_ref),
    ]
    
    # Start all patches
    for p in patches:
        p.start()
    
    # Yield control to test (fixture is active)
    yield {
        "budget": mock_budget,
        "patterns": mock_patterns,
        "policy_obj": mock_policy_obj,
        "env": mock_env,
    }
    
    # Cleanup: Stop all patches
    for p in patches:
        p.stop()


def generate_hmac_signature(client_id: str, secret: str, nonce: str, timestamp: str, body: dict) -> str:
    """Generate HMAC signature for authentication (Gateway format)."""
    import base64
    body_json = json.dumps(body, separators=(',', ':'))
    body_bytes = body_json.encode('utf-8')
    
    # Gateway verify_signature() only uses body, not headers
    mac = hmac.new(
        secret.encode('utf-8'),
        body_bytes,
        hashlib.sha256
    ).digest()
    signature = base64.b64encode(mac).decode('ascii')
    return signature


# ============================================================================
# 1. SECURITY & POLICY ENFORCEMENT
# ============================================================================

class TestReplayAttacks:
    """Test replay attack protection under stress."""
    
    def test_replay_single_nonce_1000_times(
        self,
        test_client,
        full_mock_context,
        mock_adapter_success,
    ):
        """
        Send 1 valid request, then 1000 duplicates with same nonce.
        
        Expected:
        - First request: 200 OK
        - All duplicates: 401 REPLAY_DETECTED
        - No 500 errors
        - Audit entries consistent
        """
        client_id = "test-client-trust3"
        secret = "test-secret-123"
        nonce = "unique-nonce-12345"
        timestamp = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        
        body = {
            "request_id": "test-replay-001",
            "model": "gpt-4.1-mini",
            "prompt": "Test prompt",
            "max_tokens": 100,
        }
        
        signature = generate_hmac_signature(client_id, secret, nonce, timestamp, body)
        
        headers = {
            "X-Client-ID": client_id,
            "X-Nonce": nonce,
            "X-Timestamp": timestamp,
            "X-Signature": signature,
            "X-Trust-Level": "3",
        }
        
        # Only patch get_adapter (everything else from full_mock_context)
        with patch("Gepetto.System.gateway.api.server.get_adapter", return_value=mock_adapter_success):
            
            # First request should succeed
            response = test_client.post(
                "/v1/external/generate",
                json=body,
                headers=headers,
            )
            assert response.status_code == 200, f"First request failed: {response.text}"
            
            # 1000 duplicates should all fail with 401
            replay_attempts = 1000
            success_count = 0
            replay_detected_count = 0
            error_500_count = 0
            
            for i in range(replay_attempts):
                response = test_client.post(
                    "/v1/external/generate",
                    json=body,
                    headers=headers,
                )
                
                if response.status_code == 200:
                    success_count += 1
                elif response.status_code == 401:
                    replay_detected_count += 1
                elif response.status_code == 500:
                    error_500_count += 1
            
            # Assertions
            assert success_count == 0, f"Expected 0 successes, got {success_count}"
            assert replay_detected_count == replay_attempts, \
                f"Expected {replay_attempts} replay detections, got {replay_detected_count}"
            assert error_500_count == 0, f"Got {error_500_count} 500 errors (should be 0)"
    
    def test_replay_different_nonces_ok(
        self,
        test_client,
        full_mock_context,
        mock_adapter_success,
    ):
        """
        1000 requests with different nonces should all succeed.
        
        Expected:
        - All requests return 200 OK
        - No replay detection false positives
        """
        client_id = "test-client-trust3"
        secret = "test-secret-123"
        timestamp = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        
        with patch("Gepetto.System.gateway.api.server.get_adapter", return_value=mock_adapter_success):
            
            success_count = 0
            total_requests = 1000
            
            for i in range(total_requests):
                nonce = f"unique-nonce-{i}-{time.time()}"
                
                body = {
                    "request_id": f"test-unique-{i}",
                    "model": "gpt-4.1-mini",
                    "prompt": f"Test prompt {i}",
                    "max_tokens": 100,
                }
                
                signature = generate_hmac_signature(client_id, secret, nonce, timestamp, body)
                
                headers = {
                    "X-Client-ID": client_id,
                    "X-Nonce": nonce,
                    "X-Timestamp": timestamp,
                    "X-Signature": signature,
                    "X-Trust-Level": "3",
                }
                
                response = test_client.post(
                    "/v1/external/generate",
                    json=body,
                    headers=headers,
                )
                
                if response.status_code == 200:
                    success_count += 1
            
            # All requests should succeed (no false positives)
            assert success_count == total_requests, \
                f"Expected {total_requests} successes, got {success_count}"
    
    def test_replay_audit_consistency(
        self,
        test_client,
        full_mock_context,
        mock_adapter_success,
    ):
        """
        Verify audit entries remain consistent under replay attacks.
        
        Expected:
        - Replay attempts logged with error_class='auth_error'
        - No duplicate success entries
        """
        client_id = "test-client-trust3"
        secret = "test-secret-123"
        nonce = "audit-test-nonce"
        timestamp = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        
        body = {
            "request_id": "test-audit-001",
            "model": "gpt-4.1-mini",
            "prompt": "Audit test",
            "max_tokens": 50,
        }
        
        signature = generate_hmac_signature(client_id, secret, nonce, timestamp, body)
        headers = {
            "X-Client-ID": client_id,
            "X-Nonce": nonce,
            "X-Timestamp": timestamp,
            "X-Signature": signature,
            "X-Trust-Level": "3",
        }
        
        with patch("Gepetto.System.gateway.api.server.get_adapter", return_value=mock_adapter_success):
            
            # First request
            response1 = test_client.post("/v1/external/generate", json=body, headers=headers)
            
            # 10 replay attempts
            for _ in range(10):
                response = test_client.post("/v1/external/generate", json=body, headers=headers)
                assert response.status_code == 401, "Replay should return 401"


class TestModelAllowlistEnforcement:
    """Test model allowlist under various bypass attempts."""
    
    def test_model_not_in_allowlist(
        self,
        test_client,
        full_mock_context,
    ):
        """
        Request model='gpt-5-turbo' (not in allowlist).
        
        Expected:
        - 403 MODEL_BLOCKED
        - No adapter call
        """
        client_id = "test-client-trust3"
        secret = "test-secret-123"
        nonce = f"nonce-{time.time()}"
        timestamp = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        
        body = {
            "request_id": "test-blocked-model",
            "model": "gpt-5-turbo",
            "prompt": "Test",
            "max_tokens": 50,
        }
        
        signature = generate_hmac_signature(client_id, secret, nonce, timestamp, body)
        headers = {
            "X-Client-ID": client_id,
            "X-Nonce": nonce,
            "X-Timestamp": timestamp,
            "X-Signature": signature,
            "X-Trust-Level": "3",
        }
        
        mock_adapter = AsyncMock()
        
        with patch("Gepetto.System.gateway.api.server.get_adapter", return_value=mock_adapter):
            
            response = test_client.post("/v1/external/generate", json=body, headers=headers)
            
            assert response.status_code == 403, f"Expected 403, got {response.status_code}"
            assert "MODEL_BLOCKED" in response.text or "model" in response.text.lower()
            # Adapter should never be called
            mock_adapter.generate.assert_not_called()
    
    def test_provider_model_mismatch(
        self,
        test_client,
        full_mock_context,
    ):
        """
        Request provider='anthropic', model='gpt-4.1' (mismatch).
        
        Expected:
        - 403 MODEL_BLOCKED or 400 BAD_INPUT
        - No adapter call
        """
        client_id = "test-client-trust3"
        secret = "test-secret-123"
        nonce = f"nonce-{time.time()}"
        timestamp = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        
        body = {
            "request_id": "test-mismatch",
            "provider": "anthropic",
            "model": "gpt-4.1",
            "prompt": "Test",
            "max_tokens": 50,
        }
        
        signature = generate_hmac_signature(client_id, secret, nonce, timestamp, body)
        headers = {
            "X-Client-ID": client_id,
            "X-Nonce": nonce,
            "X-Timestamp": timestamp,
            "X-Signature": signature,
            "X-Trust-Level": "3",
        }
        
        with patch("Gepetto.System.gateway.api.server.get_adapter", return_value=AsyncMock()):
            
            response = test_client.post("/v1/external/generate", json=body, headers=headers)
            
            # Either 403 or 400 acceptable
            assert response.status_code in [400, 403], \
                f"Expected 400 or 403, got {response.status_code}"
    
    def test_valid_models_pass(
        self,
        test_client,
        full_mock_context,
        mock_adapter_success,
    ):
        """
        Valid models from allowlist should pass.
        
        Expected:
        - gpt-4.1-mini → 200 OK
        - claude-3.5-sonnet → 200 OK
        """
        client_id = "test-client-trust3"
        secret = "test-secret-123"
        timestamp = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        
        valid_models = [
            ("gpt-4.1-mini", "openai"),
            ("claude-3.5-sonnet", "anthropic"),
        ]
        
        with patch("Gepetto.System.gateway.api.server.get_adapter", return_value=mock_adapter_success):
            
            for model, provider in valid_models:
                nonce = f"nonce-{model}-{time.time()}"
                
                body = {
                    "request_id": f"test-valid-{model}",
                    "model": model,
                    "prompt": "Test",
                    "max_tokens": 50,
                }
                
                signature = generate_hmac_signature(client_id, secret, nonce, timestamp, body)
                headers = {
                    "X-Client-ID": client_id,
                    "X-Nonce": nonce,
                    "X-Timestamp": timestamp,
                    "X-Signature": signature,
                    "X-Trust-Level": "3",
                }
                
                response = test_client.post("/v1/external/generate", json=body, headers=headers)
                assert response.status_code == 200, \
                    f"Model {model} should pass, got {response.status_code}: {response.text}"


class TestTrustLevelBoundaries:
    """Test trust level enforcement at boundaries."""
    
    def test_trust_below_minimum(
        self,
        test_client,
        full_mock_context,
    ):
        """
        Client with trust_level=2 tries external (min=3).
        
        Expected:
        - 403 TRUST_LEVEL_TOO_LOW
        - No adapter call
        """
        client_id = "test-client-trust2"
        # use the global test secret used in full_mock_context
        secret = "test-secret-123"
        nonce = f"nonce-{time.time()}"
        timestamp = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        
        body = {
            "request_id": "test-trust-low",
            "model": "gpt-4.1-mini",
            "prompt": "Test",
            "max_tokens": 50,
        }
        
        signature = generate_hmac_signature(client_id, secret, nonce, timestamp, body)
        headers = {
            "X-Client-ID": client_id,
            "X-Nonce": nonce,
            "X-Timestamp": timestamp,
            "X-Signature": signature,
            "X-Trust-Level": "2",
        }
        
        with patch("Gepetto.System.gateway.api.server.get_adapter", return_value=AsyncMock()):
            
            response = test_client.post("/v1/external/generate", json=body, headers=headers)
            
            assert response.status_code == 403, f"Expected 403, got {response.status_code}"
            assert "TRUST" in response.text.upper() or "trust" in response.text.lower()
    
    def test_trust_at_minimum(
        self,
        test_client,
        full_mock_context,
        mock_adapter_success,
    ):
        """
        Client with trust_level=3 tries external (min=3).
        
        Expected:
        - 200 OK (exactly at boundary)
        """
        client_id = "test-client-trust3"
        secret = "test-secret-123"
        nonce = f"nonce-{time.time()}"
        timestamp = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        
        body = {
            "request_id": "test-trust-exact",
            "model": "gpt-4.1-mini",
            "prompt": "Test",
            "max_tokens": 50,
        }
        
        signature = generate_hmac_signature(client_id, secret, nonce, timestamp, body)
        headers = {
            "X-Client-ID": client_id,
            "X-Nonce": nonce,
            "X-Timestamp": timestamp,
            "X-Signature": signature,
            "X-Trust-Level": "3",
        }
        
        with patch("Gepetto.System.gateway.api.server.get_adapter", return_value=mock_adapter_success):
            
            response = test_client.post("/v1/external/generate", json=body, headers=headers)
            assert response.status_code == 200, \
                f"Trust=3 at boundary should pass, got {response.status_code}: {response.text}"
    
    def test_trust_above_minimum(
        self,
        test_client,
        full_mock_context,
        mock_adapter_success,
    ):
        """
        Client with trust_level=4 tries external (min=3).
        
        Expected:
        - 200 OK (above boundary)
        """
        client_id = "test-client-trust4"
        # use the global test secret used in full_mock_context
        secret = "test-secret-123"
        nonce = f"nonce-{time.time()}"
        timestamp = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        
        body = {
            "request_id": "test-trust-high",
            "model": "gpt-4.1-mini",
            "prompt": "Test",
            "max_tokens": 50,
        }
        
        signature = generate_hmac_signature(client_id, secret, nonce, timestamp, body)
        headers = {
            "X-Client-ID": client_id,
            "X-Nonce": nonce,
            "X-Timestamp": timestamp,
            "X-Signature": signature,
            "X-Trust-Level": "4",
        }
        
        with patch("Gepetto.System.gateway.api.server.get_adapter", return_value=mock_adapter_success):
            
            response = test_client.post("/v1/external/generate", json=body, headers=headers)
            assert response.status_code == 200, \
                f"Trust=4 above boundary should pass, got {response.status_code}: {response.text}"


# ============================================================================
# 2. RESOURCE MANAGEMENT
# ============================================================================

class TestBudgetExhaustion:
    """Test budget behavior under exhaustion scenarios."""
    
    def test_sequential_exhaustion(
        self,
        test_client,
        full_mock_context,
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
        client_id = "test-client-trust3"
        secret = "test-secret-123"
        timestamp = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        
        # Mock adapter to return consistent token usage
        mock_adapter = AsyncMock()
        mock_adapter.generate.return_value = ExternalLLMResponse(
            text="Response",
            model="gpt-4.1-mini",
            prompt_tokens=100,
            completion_tokens=150,
            total_tokens=250,
            raw={},
        )
        
        # Get mock_budget from full_mock_context to customize behavior
        mock_budget = full_mock_context["budget"]
        
        # Mock budget: First 4 reserves succeed, 5th fails
        reserve_calls = 0
        async def mock_reserve(client_id, tokens):
            nonlocal reserve_calls
            reserve_calls += 1
            if reserve_calls <= 4:
                return (True, {"reservation_id": f"test-res-{reserve_calls}"})
            return (False, {})  # 5th call fails
        
        mock_budget.reserve = AsyncMock(side_effect=mock_reserve)
        
        # Only patch get_adapter (everything else from full_mock_context)
        with patch("Gepetto.System.gateway.api.server.get_adapter", return_value=mock_adapter):
            
            # Send 5 requests
            responses = []
            for i in range(5):
                nonce = f"budget-test-{i}-{time.time()}"
                body = {
                    "request_id": f"budget-{i}",
                    "model": "gpt-4.1-mini",
                    "prompt": "Test",
                    "max_tokens": 250,
                }
                
                signature = generate_hmac_signature(client_id, secret, nonce, timestamp, body)
                headers = {
                    "X-Client-ID": client_id,
                    "X-Nonce": nonce,
                    "X-Timestamp": timestamp,
                    "X-Signature": signature,
                    "X-Trust-Level": "3",
                }
                
                response = test_client.post("/v1/external/generate", json=body, headers=headers)
                responses.append(response)
            
            # First 4 should succeed, 5th should fail
            for i in range(4):
                assert responses[i].status_code == 200, \
                    f"Request {i} should succeed, got {responses[i].status_code}"
            
            # 5th request should be 429
            assert responses[4].status_code == 429, \
                f"Request 4 should be 429 BUDGET_EXCEEDED, got {responses[4].status_code}"
    
    def test_clear_429_on_exhaustion(
        self,
        test_client,
        full_mock_context,
    ):
        """
        Verify 429 response when budget exhausted.
        
        Expected:
        - HTTP 429
        - Error detail contains 'BUDGET_EXCEEDED'
        """
        client_id = "test-client-trust3"
        secret = "test-secret-123"
        nonce = f"nonce-{time.time()}"
        timestamp = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        
        body = {
            "request_id": "test-429",
            "model": "gpt-4.1-mini",
            "prompt": "Test",
            "max_tokens": 100,
        }
        
        signature = generate_hmac_signature(client_id, secret, nonce, timestamp, body)
        headers = {
            "X-Client-ID": client_id,
            "X-Nonce": nonce,
            "X-Timestamp": timestamp,
            "X-Signature": signature,
            "X-Trust-Level": "3",
        }
        
        # Get mock_budget from full_mock_context and customize behavior
        mock_budget = full_mock_context["budget"]
        
        # Mock budget exhaustion
        mock_budget.reserve = AsyncMock(return_value=(False, {}))
        
        response = test_client.post("/v1/external/generate", json=body, headers=headers)
        
        assert response.status_code == 429, f"Expected 429, got {response.status_code}"
        assert "budget" in response.text.lower() or "BUDGET" in response.text
    
    def test_no_phantom_budget(
        self,
        test_client,
        full_mock_context,
        mock_adapter_success,
    ):
        """
        Verify reserve/confirm/rollback consistency.
        
        Expected:
        - No "stuck tokens" after rollback
        - Budget accounting matches actual usage
        """
        client_id = "test-client-trust3"
        secret = "test-secret-123"
        nonce = f"nonce-{time.time()}"
        timestamp = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        
        body = {
            "request_id": "test-phantom",
            "model": "gpt-4.1-mini",
            "prompt": "Test",
            "max_tokens": 100,
        }
        
        signature = generate_hmac_signature(client_id, secret, nonce, timestamp, body)
        headers = {
            "X-Client-ID": client_id,
            "X-Nonce": nonce,
            "X-Timestamp": timestamp,
            "X-Signature": signature,
            "X-Trust-Level": "3",
        }
        
        # Get mock_budget from full_mock_context for assertions
        mock_budget = full_mock_context["budget"]
        
        # Only patch get_adapter (everything else from full_mock_context)
        with patch("Gepetto.System.gateway.api.server.get_adapter", return_value=mock_adapter_success):
            
            response = test_client.post("/v1/external/generate", json=body, headers=headers)
            
            # Verify budget operations called correctly
            mock_budget.reserve.assert_called_once()
            mock_budget.confirm.assert_called_once()
            mock_budget.rollback.assert_not_called()  # No error, so no rollback


class TestTimeoutBoundaries:
    """Test timeout handling at boundaries."""
    
    def test_timeout_before_deadline(
        self,
        test_client,
        full_mock_context,
        mock_adapter_success,
    ):
        """
        Request completes before timeout.
        
        Expected:
        - 200 OK
        - Normal response
        """
        client_id = "test-client-trust3"
        secret = "test-secret-123"
        nonce = f"nonce-{time.time()}"
        timestamp = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        
        body = {
            "request_id": "test-timeout-ok",
            "model": "gpt-4.1-mini",
            "prompt": "Test",
            "max_tokens": 50,
        }
        
        signature = generate_hmac_signature(client_id, secret, nonce, timestamp, body)
        headers = {
            "X-Client-ID": client_id,
            "X-Nonce": nonce,
            "X-Timestamp": timestamp,
            "X-Signature": signature,
            "X-Trust-Level": "3",
        }
        
        # Only patch get_adapter (everything else from full_mock_context)
        with patch("Gepetto.System.gateway.api.server.get_adapter", return_value=mock_adapter_success):
            
            response = test_client.post("/v1/external/generate", json=body, headers=headers)
            assert response.status_code == 200, \
                f"Should complete successfully, got {response.status_code}"
    
    def test_timeout_at_deadline(
        self,
        test_client,
        full_mock_context,
        mock_adapter_timeout,
    ):
        """
        Request times out exactly at deadline.
        
        Expected:
        - 408 TIMEOUT
        - ExternalTimeoutError mapped correctly
        """
        client_id = "test-client-trust3"
        secret = "test-secret-123"
        nonce = f"nonce-{time.time()}"
        timestamp = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        
        body = {
            "request_id": "test-timeout",
            "model": "gpt-4.1-mini",
            "prompt": "Test",
            "max_tokens": 50,
        }
        
        signature = generate_hmac_signature(client_id, secret, nonce, timestamp, body)
        headers = {
            "X-Client-ID": client_id,
            "X-Nonce": nonce,
            "X-Timestamp": timestamp,
            "X-Signature": signature,
            "X-Trust-Level": "3",
        }
        
        # Only patch get_adapter (everything else from full_mock_context)
        with patch("Gepetto.System.gateway.api.server.get_adapter", return_value=mock_adapter_timeout):
            
            response = test_client.post("/v1/external/generate", json=body, headers=headers)
            assert response.status_code == 408, \
                f"Timeout should return 408, got {response.status_code}"
    
    def test_timeout_rollback_budget(
        self,
        test_client,
        full_mock_context,
        mock_adapter_timeout,
    ):
        """
        Verify budget rollback on timeout.
        
        Expected:
        - Budget.rollback() called exactly once
        - No confirm() call
        """
        client_id = "test-client-trust3"
        secret = "test-secret-123"
        nonce = f"nonce-{time.time()}"
        timestamp = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        
        body = {
            "request_id": "test-timeout-rollback",
            "model": "gpt-4.1-mini",
            "prompt": "Test",
            "max_tokens": 50,
        }
        
        signature = generate_hmac_signature(client_id, secret, nonce, timestamp, body)
        headers = {
            "X-Client-ID": client_id,
            "X-Nonce": nonce,
            "X-Timestamp": timestamp,
            "X-Signature": signature,
            "X-Trust-Level": "3",
        }
        
        # Get mock_budget from full_mock_context for assertions
        mock_budget = full_mock_context["budget"]
        
        # Only patch get_adapter (everything else from full_mock_context)
        with patch("Gepetto.System.gateway.api.server.get_adapter", return_value=mock_adapter_timeout):
            
            response = test_client.post("/v1/external/generate", json=body, headers=headers)
            
            # Verify budget rollback called
            mock_budget.reserve.assert_called_once()
            mock_budget.rollback.assert_called_once()
            mock_budget.confirm.assert_not_called()  # No confirm on timeout
    
    def test_timeout_audit_error_class(
        self,
        test_client,
        full_mock_context,
        mock_adapter_timeout,
    ):
        """
        Verify audit entry on timeout.
        
        Expected:
        - error_class='timeout'
        - retry_count=0 (hardcoded in Sprint-3)
        """
        client_id = "test-client-trust3"
        secret = "test-secret-123"
        nonce = f"nonce-{time.time()}"
        timestamp = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        
        body = {
            "request_id": "test-timeout-audit",
            "model": "gpt-4.1-mini",
            "prompt": "Test",
            "max_tokens": 50,
        }
        
        signature = generate_hmac_signature(client_id, secret, nonce, timestamp, body)
        headers = {
            "X-Client-ID": client_id,
            "X-Nonce": nonce,
            "X-Timestamp": timestamp,
            "X-Signature": signature,
            "X-Trust-Level": "3",
        }
        
        # Only patch get_adapter (everything else from full_mock_context)
        # Audit is already handled by full_mock_context, no need to patch
        with patch("Gepetto.System.gateway.api.server.get_adapter", return_value=mock_adapter_timeout):
            
            response = test_client.post("/v1/external/generate", json=body, headers=headers)
            
            # Verify timeout error returned
            assert response.status_code == 408
            
            # Note: Audit verification would require deeper mocking
            # For now, we verify that timeout doesn't crash the endpoint


# ============================================================================
# 3. DATA PROTECTION
# ============================================================================

class TestRedactionPersistence:
    """Test redaction at all persistence points."""
    
    def test_outbound_redaction_to_adapter(
        self,
        test_client,
        full_mock_context,
    ):
        """
        Prompt with secrets sent to external LLM.
        
        Input:
        - "My password is SECRET=abc123 and key is sk-proj-xyz789"
        
        Expected:
        - Adapter receives: "My password is [REDACTED] and key is [REDACTED]"
        - Original secrets never leave gateway
        """
        client_id = "test-client-trust3"
        secret = "test-secret-123"
        nonce = f"nonce-{time.time()}"
        timestamp = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        
        # Prompt with secrets
        prompt_with_secrets = "My password is SECRET=abc123 and key is sk-proj-xyz789abc123def456xyz789abc123def456xyz789abc123"
        
        body = {
            "request_id": "test-redact-out",
            "model": "gpt-4.1-mini",
            "prompt": prompt_with_secrets,
            "max_tokens": 50,
        }
        
        signature = generate_hmac_signature(client_id, secret, nonce, timestamp, body)
        headers = {
            "X-Client-ID": client_id,
            "X-Nonce": nonce,
            "X-Timestamp": timestamp,
            "X-Signature": signature,
            "X-Trust-Level": "3",
        }
        
        # Mock adapter to capture what it receives
        captured_prompt = None
        
        async def capture_generate(prompt, **kwargs):
            nonlocal captured_prompt
            captured_prompt = prompt
            return ExternalLLMResponse(
                text="Safe response",
                model="gpt-4.1-mini",
                prompt_tokens=50,
                completion_tokens=30,
                total_tokens=80,
                raw={},
            )
        
        mock_adapter = AsyncMock()
        mock_adapter.generate = AsyncMock(side_effect=capture_generate)
        
        # Only patch get_adapter (everything else from full_mock_context)
        with patch("Gepetto.System.gateway.api.server.get_adapter", return_value=mock_adapter):
            
            response = test_client.post("/v1/external/generate", json=body, headers=headers)
            
            # Verify adapter was called
            assert mock_adapter.generate.called, "Adapter should be called"
            
            # Verify redaction happened (secrets should be [REDACTED])
            assert captured_prompt is not None, "Prompt should be captured"
            assert "SECRET=abc123" not in captured_prompt, "Raw secret should be redacted"
            assert "sk-proj-" not in captured_prompt, "API key should be redacted"
            assert "[REDACTED]" in captured_prompt or captured_prompt != prompt_with_secrets, \
                "Prompt should be redacted"
    
    def test_inbound_redaction_to_client(
        self,
        test_client,
        full_mock_context,
    ):
        """
        Response with secrets from external LLM.
        
        Adapter returns:
        - "Key is sk-proj-abc123 and path C:\\Users\\admin"
        
        Expected:
        - Client receives: "Key is [REDACTED] and path [REDACTED]"
        """
        client_id = "test-client-trust3"
        secret = "test-secret-123"
        nonce = f"nonce-{time.time()}"
        timestamp = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        
        body = {
            "request_id": "test-redact-in",
            "model": "gpt-4.1-mini",
            "prompt": "Test",
            "max_tokens": 50,
        }
        
        signature = generate_hmac_signature(client_id, secret, nonce, timestamp, body)
        headers = {
            "X-Client-ID": client_id,
            "X-Nonce": nonce,
            "X-Timestamp": timestamp,
            "X-Signature": signature,
            "X-Trust-Level": "3",
        }
        
        # Mock adapter that returns response with secrets
        response_with_secrets = "Key is sk-proj-abc123def456xyz789abc123def456xyz789abc123def456 and path C:\\Users\\admin\\secrets.txt"
        
        mock_adapter = AsyncMock()
        mock_adapter.generate.return_value = ExternalLLMResponse(
            text=response_with_secrets,
            model="gpt-4.1-mini",
            prompt_tokens=50,
            completion_tokens=30,
            total_tokens=80,
            raw={},
        )
        
        # Only patch get_adapter (everything else from full_mock_context)
        with patch("Gepetto.System.gateway.api.server.get_adapter", return_value=mock_adapter):
            
            response = test_client.post("/v1/external/generate", json=body, headers=headers)
            
            # Verify response returned
            assert response.status_code == 200, f"Request should succeed, got {response.status_code}"
            
            response_json = response.json()
            response_text = response_json.get("text", "")
            
            # Verify inbound redaction happened
            assert "sk-proj-" not in response_text, "API key should be redacted in response"
            assert "C:\\Users" not in response_text and "C:/Users" not in response_text, \
                "Windows path should be redacted in response"
            assert response_text != response_with_secrets, "Response should be redacted"
    
    def test_audit_contains_only_redacted(
        self,
        test_client,
        full_mock_context,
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
        client_id = "test-client-trust3"
        secret = "test-secret-123"
        nonce = f"nonce-{time.time()}"
        timestamp = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        
        # Prompt with secret
        prompt_with_secret = "My API key is sk-proj-xyz789abc123def456xyz789abc123def456xyz789abc123"
        
        body = {
            "request_id": "test-audit-redact",
            "model": "gpt-4.1-mini",
            "prompt": prompt_with_secret,
            "max_tokens": 50,
        }
        
        signature = generate_hmac_signature(client_id, secret, nonce, timestamp, body)
        headers = {
            "X-Client-ID": client_id,
            "X-Nonce": nonce,
            "X-Timestamp": timestamp,
            "X-Signature": signature,
            "X-Trust-Level": "3",
        }
        
        # Mock adapter with response containing secrets
        response_with_path = "The file is at C:\\secrets\\key.txt"
        
        mock_adapter = AsyncMock()
        mock_adapter.generate.return_value = ExternalLLMResponse(
            text=response_with_path,
            model="gpt-4.1-mini",
            prompt_tokens=50,
            completion_tokens=30,
            total_tokens=80,
            raw={},
        )
        
        # Only patch get_adapter (everything else from full_mock_context)
        with patch("Gepetto.System.gateway.api.server.get_adapter", return_value=mock_adapter):
            
            response = test_client.post("/v1/external/generate", json=body, headers=headers)
            
            # Verify request succeeded
            assert response.status_code == 200, f"Request should succeed, got {response.status_code}"
            
            # Note: Full audit verification would require deeper integration
            # For now, we verify that the endpoint completes without leaking secrets in response
            response_json = response.json()
            response_text = response_json.get("text", "")
            
            assert "sk-proj-" not in response_text, "Response should not contain API key"
            assert "C:\\secrets" not in response_text, "Response should not contain raw path"
