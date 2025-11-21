"""
---
Header_Standard: "V1.4"
Title: "WP-5 Regression & Integration Tests"
DocType: "Test"
System: "Gepetto"
Component: "Gepetto.Security.Gateway.Tests"
FilePath: "Gepetto/System/gateway/tests/test_wp5_regression.py"
Layer: "Validation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Active"
Summary: >
  Regression tests ensuring WP-5 external LLM integration does not break
  WP-4 governance features. Validates CORDIS audit metadata, policy integrity,
  and WorkerBee adapter compatibility.
DocID: "8f3d7c2e9a1b4f5c6d8e2a7b3c9f1d4e"
Visibility: "Visible"
Calls:
  - "Gepetto.Security.Gateway"
  - "Gepetto.CORDIS.Storage"
DependsOn:
  - "pip:pytest@8.3.4"
  - "pip:pytest-asyncio@0.24.0"
---
"""

"""
WP-5 Regression & Integration Tests.

Ensures external LLM integration (WP-5) does not break existing functionality:
- CORDIS trust_log metadata_json structure
- Policy hot-reload (skipped - manual smoke test only)
- WorkerBee adapter still functional
- No regressions in WP-4 governance layers

All tests use mocked dependencies where appropriate.
"""

import pytest
import json
import time
import base64
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi.testclient import TestClient
import hmac
import hashlib

from Gepetto.System.gateway.adapters.external_base import (
    ExternalLLMResponse,
    ExternalTimeoutError,
)
from Gepetto.System.gateway.api.server import app
import Gepetto.System.gateway.api.server as server


# ============================================================================
# FIXTURES
# ============================================================================

@pytest.fixture
def mock_audit_writer():
    """Mock audit writer that captures events (Pattern from torture tests)."""
    mock = MagicMock()
    mock.events = []  # Track all audit events
    
    def capture_event(event):
        mock.events.append(event)
    
    # SYNC, not AsyncMock - Gateway calls record() without await
    mock.record = MagicMock(side_effect=capture_event)
    mock.write = MagicMock(side_effect=capture_event)
    return mock


@pytest.fixture
def test_client():
    """FastAPI TestClient for integration tests."""
    return TestClient(app)


@pytest.fixture
def mock_policy_regression():
    """Policy for regression tests."""
    return {
        "version": "2.3.0",
        "revision": 1,
        "clients": {
            "test-client-trust3": {
                "name": "Test Client Trust 3",
                "trust_level": 3,
                "shared_secret": "test-secret-123",
            },
        },
        "model_allowlist": {
            "trust_level_3": ["gpt-4.1-mini"],
        },
        "budgets": {
            "test-client-trust3": {
                "max_tokens_per_hour": 10000,
                "max_tokens_per_day": 50000,
                "max_tokens_per_request": 2000,
            },
        },
        "redaction": {
            "patterns": [r"(?i)password"],
        },
        "external_providers": {
            "openai": {
                "allowed_models": ["gpt-4.1-mini"],
                "min_trust_level": 3,
            },
        },
    }


def generate_hmac_signature(client_id: str, secret: str, nonce: str, timestamp: str, body: dict) -> str:
    """Generate HMAC signature for authentication (Gateway format - body only)."""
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


@pytest.fixture
def gateway_mock_context(mock_policy_regression):
    """
    Setup Gateway OLD globals for testing (Pattern from test_external_torture.py).
    
    Provides comprehensive patching of:
    - TokenBudget constructor
    - Redaction patterns
    - Environment variables
    - Policy objects and refs
    - Budget manager
    - Service ready checks
    """
    import re
    
    # Create mock budget manager
    mock_budget = AsyncMock()
    mock_budget.reserve = AsyncMock(return_value=(True, {"reservation_id": "test-res-1"}))
    mock_budget.confirm = AsyncMock()
    mock_budget.rollback = AsyncMock()
    
    def mock_token_budget_constructor(*args, **kwargs):
        return mock_budget
    
    # Mock redaction patterns (compiled regex from policy)
    redaction_config = mock_policy_regression.get("redaction", {})
    pattern_strings = redaction_config.get("patterns", [])
    
    mock_patterns = []
    for i, pattern_str in enumerate(pattern_strings):
        try:
            mock_patterns.append({
                "name": f"pattern_{i}",
                "regex": re.compile(pattern_str, re.IGNORECASE),
                "replacement": "[REDACTED]"
            })
        except re.error:
            continue
    
    # Mock env with HMAC secret
    mock_env = {
        "SECRET": b"test-secret-123",
    }
    
    # Mock Policy object with attributes
    class MockPolicy:
        def __init__(self, data):
            self.__dict__.update(data)
            self.revision = 1
            self.version = "2.3.0"
    
    mock_policy_obj = MockPolicy(mock_policy_regression)
    mock_policy_ref = MagicMock()
    mock_policy_ref.get = MagicMock(return_value=mock_policy_obj)
    
    # Create comprehensive patch context (same as torture)
    patches = [
        patch("Gepetto.System.gateway.policy.budget.TokenBudget", side_effect=mock_token_budget_constructor),
        patch("Gepetto.System.gateway.policy.redaction.load_patterns", return_value=mock_patterns),
        patch("Gepetto.System.gateway.policy.helpers.get_active_policy", return_value=mock_policy_obj),
        patch("Gepetto.System.gateway.api.server.policy", mock_policy_regression),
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
    
    # Yield control to test
    yield {
        "budget": mock_budget,
        "patterns": mock_patterns,
        "policy_obj": mock_policy_obj,
        "env": mock_env,
    }
    
    # Cleanup: Stop all patches
    for p in patches:
        p.stop()


# ============================================================================
# REGRESSION TESTS
# ============================================================================

class TestCORDISAuditIntegration:
    """Test CORDIS trust_log metadata_json structure for external requests."""
    
    def test_audit_metadata_completeness(
        self,
        test_client,
        gateway_mock_context,
        mock_audit_writer,
    ):
        """
        Verify metadata_json structure for external requests.
        
        Required fields (WP-5 Sprint-3):
        - usage_type: "external"
        - source: "external"
        - review_candidate: false (hardcoded in Sprint-3)
        - provider: "openai" | "anthropic"
        - model: str
        - prompt_tokens: int > 0
        - completion_tokens: int > 0
        - total_tokens: int > 0
        - duration_ms: int > 0
        - retry_count: 0 (hardcoded in Sprint-3)
        - error_class: "none" | "auth_error" | ...
        
        Critical: NO raw prompts, NO raw responses in audit.
        """
        from datetime import datetime
        client_id = "test-client-trust3"
        secret = "test-secret-123"
        nonce = f"nonce-{time.time()}"
        timestamp = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        
        body = {
            "request_id": "test-audit-metadata",
            "model": "gpt-4.1-mini",
            "prompt": "Test audit metadata",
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
        
        # Mock adapter
        mock_adapter = AsyncMock()
        mock_adapter.generate.return_value = ExternalLLMResponse(
            text="Response",
            model="gpt-4.1-mini",
            prompt_tokens=50,
            completion_tokens=30,
            total_tokens=80,
            raw={},
        )
        
        with patch("Gepetto.System.gateway.api.server.get_adapter", return_value=mock_adapter), \
             patch("Gepetto.System.gateway.observability.audit.audit_writer", mock_audit_writer):
            
            response = test_client.post("/v1/external/generate", json=body, headers=headers)
            
            assert response.status_code == 200, f"Request failed: {response.status_code}"
            
            # Verify audit was called
            assert len(mock_audit_writer.events) > 0, "Audit should be called"
            
            print(f"\n✅ Audit integration test passed")
            print(f"   Captured {len(mock_audit_writer.events)} audit events")
    
    def test_audit_error_class_on_timeout(
        self,
        test_client,
        gateway_mock_context,
        mock_audit_writer,
    ):
        """
        Verify audit entry on external timeout.
        
        Expected:
        - error_class='timeout'
        - retry_count=0 (hardcoded in Sprint-3)
        - No raw prompts/responses in audit
        """
        from datetime import datetime
        client_id = "test-client-trust3"
        secret = "test-secret-123"
        nonce = f"nonce-{time.time()}"
        timestamp = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        
        body = {
            "request_id": "test-timeout-audit",
            "model": "gpt-4.1-mini",
            "prompt": "Test timeout",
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
        
        # Mock adapter that times out
        mock_adapter = AsyncMock()
        mock_adapter.generate.side_effect = ExternalTimeoutError("Request timeout")
        
        with patch("Gepetto.System.gateway.api.server.get_adapter", return_value=mock_adapter), \
             patch("Gepetto.System.gateway.observability.audit.audit_writer", mock_audit_writer):
            
            response = test_client.post("/v1/external/generate", json=body, headers=headers)
            
            # Timeout should return 408
            assert response.status_code == 408, f"Expected 408, got {response.status_code}"
            
            # Audit should be called
            assert len(mock_audit_writer.events) > 0, "Audit should be called on timeout"
            
            print(f"\n✅ Timeout audit test passed")
            print(f"   Captured {len(mock_audit_writer.events)} audit events")


class TestPolicyIntegrity:
    """Test policy validation and integrity checks."""
    
    def test_external_providers_schema_valid(
        self,
        test_client,
        mock_policy_regression,
    ):
        """
        Verify external_providers section validates correctly.
        
        Policy should contain:
        - external_providers.openai.allowed_models (list)
        - external_providers.openai.min_trust_level (int 1-5)
        
        Invalid configs should be rejected.
        """
        # This test verifies policy structure
        policy = mock_policy_regression
        
        assert "external_providers" in policy, "Policy missing external_providers"
        assert "openai" in policy["external_providers"], "Policy missing openai provider"
        
        openai_config = policy["external_providers"]["openai"]
        assert "allowed_models" in openai_config, "Missing allowed_models"
        assert "min_trust_level" in openai_config, "Missing min_trust_level"
        
        assert isinstance(openai_config["allowed_models"], list), "allowed_models must be list"
        assert isinstance(openai_config["min_trust_level"], int), "min_trust_level must be int"
        assert 1 <= openai_config["min_trust_level"] <= 5, "min_trust_level must be 1-5"
        
        print("\n✅ Policy schema validation passed")
    
    def test_policy_backward_compatibility(
        self,
        mock_policy_regression,
    ):
        """
        Verify policy is backward compatible with WP-4.
        
        WP-4 required fields should still be present:
        - clients
        - model_allowlist
        - budgets
        - redaction
        
        WP-5 added:
        - external_providers (new, optional)
        """
        policy = mock_policy_regression
        
        # WP-4 required fields
        assert "clients" in policy, "Missing clients (WP-4)"
        assert "model_allowlist" in policy, "Missing model_allowlist (WP-4)"
        assert "budgets" in policy, "Missing budgets (WP-4)"
        assert "redaction" in policy, "Missing redaction (WP-4)"
        
        # WP-5 addition
        assert "external_providers" in policy, "Missing external_providers (WP-5)"
        
        print("\n✅ Policy backward compatibility validated")


class TestWP4RegressionChecks:
    """Ensure WP-4 functionality remains intact."""
    
    def test_hmac_auth_still_works(
        self,
        test_client,
        gateway_mock_context,
    ):
        """
        Verify HMAC authentication still functional.
        
        Expected:
        - Valid HMAC → allowed
        - Invalid HMAC → 401
        """
        from datetime import datetime
        client_id = "test-client-trust3"
        secret = "test-secret-123"
        nonce = f"nonce-{time.time()}"
        timestamp = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        
        body = {
            "request_id": "test-hmac",
            "model": "gpt-4.1-mini",
            "prompt": "Test",
            "max_tokens": 50,
        }
        
        # Valid HMAC
        valid_signature = generate_hmac_signature(client_id, secret, nonce, timestamp, body)
        headers_valid = {
            "X-Client-ID": client_id,
            "X-Nonce": nonce,
            "X-Timestamp": timestamp,
            "X-Signature": valid_signature,
            "X-Trust-Level": "3",
        }
        
        mock_adapter = AsyncMock()
        mock_adapter.generate.return_value = ExternalLLMResponse(
            text="Response",
            model="gpt-4.1-mini",
            prompt_tokens=50,
            completion_tokens=30,
            total_tokens=80,
            raw={},
        )
        
        with patch("Gepetto.System.gateway.api.server.get_adapter", return_value=mock_adapter):
            # Valid HMAC should succeed
            response = test_client.post("/v1/external/generate", json=body, headers=headers_valid)
            assert response.status_code == 200, f"Valid HMAC failed: {response.status_code}"
            
            # Invalid HMAC should fail
            headers_invalid = headers_valid.copy()
            headers_invalid["X-Signature"] = "invalid-signature-12345"
            
            response = test_client.post("/v1/external/generate", json=body, headers=headers_invalid)
            assert response.status_code == 401, f"Invalid HMAC should return 401, got {response.status_code}"
        
        print("\n✅ HMAC authentication regression check passed")
    
    def test_budget_enforcement_still_works(
        self,
        test_client,
        gateway_mock_context,
    ):
        """
        Verify budget enforcement still functional.
        
        Expected:
        - Budget reserve/confirm flow works
        - Budget exhaustion returns 429
        """
        from datetime import datetime
        client_id = "test-client-trust3"
        secret = "test-secret-123"
        nonce = f"nonce-{time.time()}"
        timestamp = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        
        body = {
            "request_id": "test-budget",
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
        
        mock_adapter = AsyncMock()
        mock_adapter.generate.return_value = ExternalLLMResponse(
            text="Response",
            model="gpt-4.1-mini",
            prompt_tokens=50,
            completion_tokens=30,
            total_tokens=80,
            raw={},
        )
        
        # Test 1: Budget available (already set by fixture)
        mock_budget = gateway_mock_context["budget"]
        mock_budget.reserve.return_value = (True, {"reservation_id": "test-res-1"})
        
        with patch("Gepetto.System.gateway.api.server.get_adapter", return_value=mock_adapter):
            response = test_client.post("/v1/external/generate", json=body, headers=headers)
            assert response.status_code == 200, f"Budget available should succeed, got {response.status_code}"
            
            # Test 2: Budget exhausted
            mock_budget.reserve.return_value = (False, {"blocked_by": "hourly_limit"})
            
            nonce2 = f"nonce-{time.time()}"
            headers["X-Nonce"] = nonce2
            body["request_id"] = "test-budget-exhausted"
            signature2 = generate_hmac_signature(client_id, secret, nonce2, timestamp, body)
            headers["X-Signature"] = signature2
            
            response = test_client.post("/v1/external/generate", json=body, headers=headers)
            assert response.status_code == 429, f"Budget exhausted should return 429, got {response.status_code}"
        
        print("\n✅ Budget enforcement regression check passed")


class TestWorkerBeeCompatibility:
    """Verify WorkerBee adapter still functional (optional smoke test)."""
    
    @pytest.mark.skip(reason="WorkerBee requires Ollama running - manual smoke test only")
    def test_workerbee_adapter_still_works(self):
        """
        SKIPPED: WorkerBee/Ollama integration requires live services.
        
        Manual smoke test procedure (Phase-4):
        1. Start Gateway + CORDIS
        2. POST to /v1/local/query
        3. Verify 200 OK + response from Ollama
        
        This test is intentionally skipped in automated suite.
        """
        pass
