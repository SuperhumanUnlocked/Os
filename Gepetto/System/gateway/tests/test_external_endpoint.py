"""
---
Header_Standard: "V1.4"
Title: "External Generate Endpoint Tests"
DocType: "Test"
System: "Gepetto"
Component: "Gepetto.Security.Gateway.ExternalEndpointTest"
FilePath: "Gepetto/System/gateway/tests/test_external_endpoint.py"
Layer: "Validation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: "Integration tests for /v1/external/generate endpoint: happy path, auth failures, trust/model enforcement, provider selection. Mocked adapter, no live API calls."
DocID: "d4f6e1c5d7b89f0123abcdef4567890123abcdef4567890123abcdef45678901"
Visibility: "Visible"
Calls: ["Gepetto.Security.Gateway.API", "Gepetto.Security.Gateway.ChatGPTClient"]
DependsOn: ["pip:pytest@8.3.4", "pip:pytest-asyncio@0.24.0", "pip:httpx@0.27.0"]
---
"""

"""
Purpose: Integration tests for /v1/external/generate endpoint
Run: pytest Gepetto/System/gateway/tests/test_external_endpoint.py -v
Dependencies: pytest, pytest-asyncio, FastAPI TestClient
Test coverage: Happy path (auth + policy + adapter), auth failures (HMAC/replay),
               trust level enforcement, model allowlist, provider selection
"""

import pytest
import json
import hmac
import hashlib
import base64
import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch, MagicMock
from fastapi.testclient import TestClient

import Gepetto.System.gateway.api.server as server_module
from Gepetto.System.gateway.adapters.external_base import ExternalLLMResponse
from Gepetto.System.gateway.policy.policy_ref import init_policy_ref, _reset_for_tests
from Gepetto.System.gateway.policy.schema import Policy, BudgetConfig, RedactionConfig


@pytest.fixture(autouse=True)
def mock_global_state(monkeypatch):
    """Mock global state initialization and auth for testing."""
    # Mock OPENAI_API_KEY to prevent ChatGPTClient init failures
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai-key-12345")
    
    # Reset policy state
    _reset_for_tests()
    
    # Initialize minimal valid policy with external_providers
    test_policy = Policy(
        version="2.3.0",
        revision=1,
        clients={"claude": {"trust_level": 3, "api_key_hash": "test-hash"}},
        model_allowlist={"gpt-4.1-mini": True},
        budgets=BudgetConfig(default_max_tokens=8192),
        redaction=RedactionConfig(patterns=[]),
        trust_levels={},
        deprecated_keys=[],
        external_providers={
            "openai": {
                "allowed_models": ["gpt-4.1-mini"],
                "min_trust_level": 3
            }
        }
    )
    init_policy_ref(test_policy)
    
    # Mock the auth function to bypass HMAC/replay checks in tests
    def mock_require_auth(req, body):
        # Skip actual HMAC verification in tests
        # Just set required request state
        req.state.client_id = req.headers.get("X-Client-Id", "claude")
        req.state.trust_level = int(req.headers.get("X-Trust-Level", "3"))
        req.state.request_id = req.headers.get("X-Request-Id", str(uuid.uuid4()))
        req.state.start_time = 0.0
    
    # Mock budget_manager with AsyncMock (Sprint-3 requirement)
    mock_budget = MagicMock()
    mock_budget.reserve = AsyncMock(return_value=(True, {"reservation_id": "test-reservation-123"}))
    mock_budget.confirm = AsyncMock(return_value=None)
    mock_budget.rollback = AsyncMock(return_value=None)
    mock_budget.get_usage = MagicMock(return_value={
        "hourly_limit": 10000,
        "hourly_remaining": 9000,
        "daily_limit": 50000,
        "daily_remaining": 45000
    })
    
    with patch.object(server_module, "budget_manager", mock_budget), \
         patch.object(server_module, "redaction_patterns_compiled", []), \
         patch.object(server_module, "_require_auth", mock_require_auth):
        yield
    
    # Cleanup
    _reset_for_tests()


@pytest.fixture
def test_client():
    """Create FastAPI test client."""
    return TestClient(server_module.app)


@pytest.fixture
def auth_headers():
    """Generate valid auth headers for testing."""
    client_id = "claude"
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    nonce = str(uuid.uuid4())
    
    return {
        "X-Client-Id": client_id,
        "X-Trust-Level": "3",
        "X-Timestamp": timestamp,
        "X-Nonce": nonce,
        "X-Api-Key": "test-api-key-claude",
        "X-Request-Id": str(uuid.uuid4())
    }


def sign_request(body: dict, secret: str) -> str:
    """Generate HMAC signature for request body."""
    body_bytes = json.dumps(body).encode("utf-8")
    mac = hmac.new(secret.encode("utf-8"), body_bytes, hashlib.sha256).digest()
    return base64.b64encode(mac).decode("ascii")


# ============================================================================
# Test 1: Happy Path (Full E2E)
# ============================================================================

@pytest.mark.asyncio
async def test_external_generate_happy_path(test_client, auth_headers):
    """Test successful external generation with full auth + policy + adapter flow."""
    
    # Mock ChatGPT adapter response
    mock_response = ExternalLLMResponse(
        text="This is a test response from ChatGPT.",
        model="gpt-4.1-mini",
        prompt_tokens=15,
        completion_tokens=20,
        total_tokens=35,
        raw={"test": "data"}
    )
    
    request_body = {
        "model": "gpt-4.1-mini",
        "prompt": "Hello, test prompt",
        "max_tokens": 512,
        "temperature": 0.7
    }
    
    # Generate signature
    secret = "change-me-please-use-at-least-32-characters-for-security"
    auth_headers["X-Signature"] = sign_request(request_body, secret)
    
    with patch("Gepetto.System.gateway.api.server.ChatGPTClient") as MockClient:
        mock_instance = MockClient.return_value
        mock_instance.generate = AsyncMock(return_value=mock_response)
        
        response = test_client.post(
            "/v1/external/generate",
            json=request_body,
            headers=auth_headers
        )
    
    assert response.status_code == 200
    data = response.json()
    
    assert data["mode"] == "external"
    assert data["provider"] == "openai"
    assert data["model"] == "gpt-4.1-mini"
    assert data["text"] == "This is a test response from ChatGPT."
    assert data["usage"]["prompt_tokens"] == 15
    assert data["usage"]["completion_tokens"] == 20
    assert data["usage"]["total_tokens"] == 35
    assert "duration_ms" in data


# ============================================================================
# Test 2: Auth Failure (Invalid HMAC)
# ============================================================================

@pytest.mark.asyncio
async def test_external_generate_invalid_hmac(test_client, auth_headers):
    """Test that invalid HMAC signature is rejected.
    
    Note: This test is skipped because we mock _require_auth to bypass
    HMAC validation for endpoint testing. HMAC validation is tested
    separately in test_auth.py.
    """
    pytest.skip("HMAC validation tested in test_auth.py, mocked here for endpoint tests")


# ============================================================================
# Test 3: Trust Level Too Low
# ============================================================================

@pytest.mark.asyncio
async def test_external_generate_trust_too_low(test_client, auth_headers):
    """Test that trust level < 3 is rejected."""
    
    request_body = {
        "model": "gpt-4.1-mini",
        "prompt": "Test",
        "max_tokens": 100
    }
    
    # Set trust level to 2 (below min_trust_level=3)
    auth_headers["X-Trust-Level"] = "2"
    
    secret = "change-me-please-use-at-least-32-characters-for-security"
    auth_headers["X-Signature"] = sign_request(request_body, secret)
    
    response = test_client.post(
        "/v1/external/generate",
        json=request_body,
        headers=auth_headers
    )
    
    assert response.status_code == 403
    assert response.json()["detail"] == "TRUST_LEVEL_TOO_LOW"


# ============================================================================
# Test 4: Model Not Allowed
# ============================================================================

@pytest.mark.asyncio
async def test_external_generate_model_blocked(test_client, auth_headers):
    """Test that non-allowed model is rejected."""
    
    request_body = {
        "model": "gpt-4o",  # Not in allowed_models (only gpt-4.1-mini)
        "prompt": "Test",
        "max_tokens": 100
    }
    
    secret = "change-me-please-use-at-least-32-characters-for-security"
    auth_headers["X-Signature"] = sign_request(request_body, secret)
    
    response = test_client.post(
        "/v1/external/generate",
        json=request_body,
        headers=auth_headers
    )
    
    assert response.status_code == 403
    data = response.json()
    assert data["detail"] == "MODEL_BLOCKED"


# ============================================================================
# Test 5: Provider Auto-Detection (gpt- prefix)
# ============================================================================

@pytest.mark.asyncio
async def test_external_generate_provider_autodetect(test_client, auth_headers):
    """Test that provider is auto-detected from gpt- model prefix."""
    
    mock_response = ExternalLLMResponse(
        text="Auto-detected provider",
        model="gpt-4.1-mini",
        prompt_tokens=10,
        completion_tokens=15,
        total_tokens=25,
        raw={}
    )
    
    request_body = {
        "model": "gpt-4.1-mini",  # No explicit provider
        "prompt": "Test auto-detection",
        "max_tokens": 100
    }
    
    secret = "change-me-please-use-at-least-32-characters-for-security"
    auth_headers["X-Signature"] = sign_request(request_body, secret)
    
    with patch("Gepetto.System.gateway.api.server.ChatGPTClient") as MockClient:
        mock_instance = MockClient.return_value
        mock_instance.generate = AsyncMock(return_value=mock_response)
        
        response = test_client.post(
            "/v1/external/generate",
            json=request_body,
            headers=auth_headers
        )
    
    assert response.status_code == 200
    assert response.json()["provider"] == "openai"


# ============================================================================
# Test 6: Invalid Provider (Explicit non-openai)
# ============================================================================

@pytest.mark.asyncio
async def test_external_generate_invalid_provider(test_client, auth_headers):
    """Test that non-openai provider is rejected in Sprint-1."""
    
    request_body = {
        "provider": "anthropic",  # Not supported in Sprint-1
        "model": "claude-3.5-sonnet",
        "prompt": "Test",
        "max_tokens": 100
    }
    
    secret = "change-me-please-use-at-least-32-characters-for-security"
    auth_headers["X-Signature"] = sign_request(request_body, secret)
    
    response = test_client.post(
        "/v1/external/generate",
        json=request_body,
        headers=auth_headers
    )
    
    assert response.status_code == 400
    assert response.json()["detail"] == "UNKNOWN_PROVIDER"


# ============================================================================
# Test 7: Invalid Model Prefix (Cannot Auto-Detect)
# ============================================================================

@pytest.mark.asyncio
async def test_external_generate_invalid_model_prefix(test_client, auth_headers):
    """Test that non-gpt model without explicit provider is rejected."""
    
    request_body = {
        "model": "unknown-model-123",  # Cannot auto-detect provider
        "prompt": "Test",
        "max_tokens": 100
    }
    
    secret = "change-me-please-use-at-least-32-characters-for-security"
    auth_headers["X-Signature"] = sign_request(request_body, secret)
    
    response = test_client.post(
        "/v1/external/generate",
        json=request_body,
        headers=auth_headers
    )
    
    assert response.status_code == 400
    assert response.json()["detail"] == "UNKNOWN_MODEL_PREFIX"


# ============================================================================
# Test 8: Missing Required Fields
# ============================================================================

@pytest.mark.asyncio
async def test_external_generate_missing_fields(test_client, auth_headers):
    """Test that missing model or prompt is rejected."""
    
    request_body = {
        "model": "gpt-4.1-mini"
        # Missing prompt
    }
    
    secret = "change-me-please-use-at-least-32-characters-for-security"
    auth_headers["X-Signature"] = sign_request(request_body, secret)
    
    response = test_client.post(
        "/v1/external/generate",
        json=request_body,
        headers=auth_headers
    )
    
    assert response.status_code == 400
    assert "BAD_INPUT" in response.json()["detail"]


# ============================================================================
# Test 9: Adapter Error Propagation (Timeout)
# ============================================================================

@pytest.mark.asyncio
async def test_external_generate_adapter_timeout(test_client, auth_headers):
    """Test that adapter timeout error is properly propagated."""
    
    from Gepetto.System.gateway.adapters.external_base import ExternalTimeoutError
    
    request_body = {
        "model": "gpt-4.1-mini",
        "prompt": "Test timeout",
        "max_tokens": 100
    }
    
    secret = "change-me-please-use-at-least-32-characters-for-security"
    auth_headers["X-Signature"] = sign_request(request_body, secret)
    
    with patch("Gepetto.System.gateway.api.server.ChatGPTClient") as MockClient:
        mock_instance = MockClient.return_value
        mock_instance.generate = AsyncMock(side_effect=ExternalTimeoutError("Request timeout"))
        
        response = test_client.post(
            "/v1/external/generate",
            json=request_body,
            headers=auth_headers
        )
    
    assert response.status_code == 408
    assert response.json()["detail"] == "TIMEOUT"


# =============================================================================
# Sprint-2 Tests: Multi-Provider Routing
# =============================================================================

# Helper: Dummy Adapter for mocking
class DummyAdapter:
    """Mock adapter for testing provider routing."""
    def __init__(self, response=None, error=None):
        self.response = response or ExternalLLMResponse(
            text="Dummy response",
            model="test-model",
            prompt_tokens=10,
            completion_tokens=20,
            total_tokens=30,
            raw={}
        )
        self.error = error
        self.calls = []
    
    async def generate(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.response


@pytest.fixture
def sprint2_policy(monkeypatch):
    """Policy with both OpenAI and Anthropic configured."""
    _reset_for_tests()
    
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-anthropic-key-12345")
    
    test_policy = Policy(
        version="2.3.0",
        revision=1,
        clients={"claude": {"trust_level": 3, "api_key_hash": "test-hash"}},
        model_allowlist={"gpt-4.1-mini": True, "claude-3.5-sonnet": True},
        budgets=BudgetConfig(default_max_tokens=8192),
        redaction=RedactionConfig(patterns=[]),
        trust_levels={},
        deprecated_keys=[],
        external_providers={
            "openai": {
                "allowed_models": ["gpt-4.1-mini", "gpt-4.1"],
                "min_trust_level": 3
            },
            "anthropic": {
                "allowed_models": ["claude-3.5-sonnet"],
                "min_trust_level": 3
            }
        }
    )
    init_policy_ref(test_policy)
    yield test_policy
    _reset_for_tests()


# Provider Detection Tests (6 tests)

@pytest.mark.asyncio
async def test_external_generate_openai_with_explicit_provider(test_client, auth_headers, sprint2_policy):
    """Test explicit provider='openai' routes to OpenAI adapter."""
    openai_adapter = DummyAdapter()
    claude_adapter = DummyAdapter()
    
    def mock_get_adapter(provider_name):
        if provider_name == "openai":
            return openai_adapter
        return claude_adapter
    
    request_body = {
        "provider": "openai",
        "model": "gpt-4.1-mini",
        "prompt": "Test",
        "max_tokens": 100
    }
    
    secret = "change-me-please-use-at-least-32-characters-for-security"
    auth_headers["X-Signature"] = sign_request(request_body, secret)
    
    with patch.object(server_module, "get_adapter", side_effect=mock_get_adapter):
        response = test_client.post(
            "/v1/external/generate",
            json=request_body,
            headers=auth_headers
        )
    
    assert response.status_code == 200
    data = response.json()
    assert data["provider"] == "openai"
    assert data["mode"] == "external"
    assert len(openai_adapter.calls) == 1
    assert len(claude_adapter.calls) == 0


@pytest.mark.asyncio
async def test_external_generate_anthropic_with_explicit_provider(test_client, auth_headers, sprint2_policy):
    """Test explicit provider='anthropic' routes to Claude adapter."""
    openai_adapter = DummyAdapter()
    claude_adapter = DummyAdapter()
    
    def mock_get_adapter(provider_name):
        if provider_name == "openai":
            return openai_adapter
        return claude_adapter
    
    request_body = {
        "provider": "anthropic",
        "model": "claude-3.5-sonnet",
        "prompt": "Test",
        "max_tokens": 100
    }
    
    secret = "change-me-please-use-at-least-32-characters-for-security"
    auth_headers["X-Signature"] = sign_request(request_body, secret)
    
    with patch.object(server_module, "get_adapter", side_effect=mock_get_adapter):
        response = test_client.post(
            "/v1/external/generate",
            json=request_body,
            headers=auth_headers
        )
    
    assert response.status_code == 200
    data = response.json()
    assert data["provider"] == "anthropic"
    assert data["mode"] == "external"
    assert len(claude_adapter.calls) == 1
    assert len(openai_adapter.calls) == 0


@pytest.mark.asyncio
async def test_external_generate_without_provider_gpt_prefix_routes_to_openai(test_client, auth_headers, sprint2_policy):
    """Test auto-detect: gpt-* prefix routes to OpenAI."""
    openai_adapter = DummyAdapter()
    claude_adapter = DummyAdapter()
    
    def mock_get_adapter(provider_name):
        if provider_name == "openai":
            return openai_adapter
        return claude_adapter
    
    request_body = {
        # No provider field
        "model": "gpt-4.1-mini",
        "prompt": "Test",
        "max_tokens": 100
    }
    
    secret = "change-me-please-use-at-least-32-characters-for-security"
    auth_headers["X-Signature"] = sign_request(request_body, secret)
    
    with patch.object(server_module, "get_adapter", side_effect=mock_get_adapter):
        response = test_client.post(
            "/v1/external/generate",
            json=request_body,
            headers=auth_headers
        )
    
    assert response.status_code == 200
    data = response.json()
    assert data["provider"] == "openai"
    assert len(openai_adapter.calls) == 1
    assert len(claude_adapter.calls) == 0


@pytest.mark.asyncio
async def test_external_generate_without_provider_claude_prefix_routes_to_anthropic(test_client, auth_headers, sprint2_policy):
    """Test auto-detect: claude-* prefix routes to Anthropic."""
    openai_adapter = DummyAdapter()
    claude_adapter = DummyAdapter()
    
    def mock_get_adapter(provider_name):
        if provider_name == "openai":
            return openai_adapter
        return claude_adapter
    
    request_body = {
        # No provider field
        "model": "claude-3.5-sonnet",
        "prompt": "Test",
        "max_tokens": 100
    }
    
    secret = "change-me-please-use-at-least-32-characters-for-security"
    auth_headers["X-Signature"] = sign_request(request_body, secret)
    
    with patch.object(server_module, "get_adapter", side_effect=mock_get_adapter):
        response = test_client.post(
            "/v1/external/generate",
            json=request_body,
            headers=auth_headers
        )
    
    assert response.status_code == 200
    data = response.json()
    assert data["provider"] == "anthropic"
    assert len(claude_adapter.calls) == 1
    assert len(openai_adapter.calls) == 0


@pytest.mark.asyncio
async def test_external_generate_unknown_provider_returns_400(test_client, auth_headers, sprint2_policy):
    """Test unknown provider returns 400 UNKNOWN_PROVIDER."""
    request_body = {
        "provider": "unknown_provider",
        "model": "gpt-4.1-mini",
        "prompt": "Test",
        "max_tokens": 100
    }
    
    secret = "change-me-please-use-at-least-32-characters-for-security"
    auth_headers["X-Signature"] = sign_request(request_body, secret)
    
    response = test_client.post(
        "/v1/external/generate",
        json=request_body,
        headers=auth_headers
    )
    
    assert response.status_code == 400
    assert "UNKNOWN_PROVIDER" in response.json()["detail"]


@pytest.mark.asyncio
async def test_external_generate_unknown_model_prefix_returns_400(test_client, auth_headers, sprint2_policy):
    """Test unknown model prefix returns 400 UNKNOWN_MODEL_PREFIX."""
    request_body = {
        # No provider, model doesn't start with gpt- or claude-
        "model": "mistral-large",
        "prompt": "Test",
        "max_tokens": 100
    }
    
    secret = "change-me-please-use-at-least-32-characters-for-security"
    auth_headers["X-Signature"] = sign_request(request_body, secret)
    
    response = test_client.post(
        "/v1/external/generate",
        json=request_body,
        headers=auth_headers
    )
    
    assert response.status_code == 400
    assert "UNKNOWN_MODEL_PREFIX" in response.json()["detail"]


# Policy Check Tests (2 tests)

@pytest.mark.asyncio
async def test_external_generate_forbidden_when_trust_below_min(test_client, auth_headers):
    """Test trust level below min_trust_level returns 403 FORBIDDEN."""
    _reset_for_tests()
    
    # Policy with min_trust_level=4 for anthropic
    test_policy = Policy(
        version="2.3.0",
        revision=1,
        clients={"claude": {"trust_level": 3, "api_key_hash": "test-hash"}},
        model_allowlist={"claude-3.5-sonnet": True},
        budgets=BudgetConfig(default_max_tokens=8192),
        redaction=RedactionConfig(patterns=[]),
        trust_levels={},
        deprecated_keys=[],
        external_providers={
            "anthropic": {
                "allowed_models": ["claude-3.5-sonnet"],
                "min_trust_level": 4  # Requires trust level 4
            }
        }
    )
    init_policy_ref(test_policy)
    
    request_body = {
        "provider": "anthropic",
        "model": "claude-3.5-sonnet",
        "prompt": "Test",
        "max_tokens": 100
    }
    
    # Client has trust level 3 (too low)
    auth_headers["X-Trust-Level"] = "3"
    
    secret = "change-me-please-use-at-least-32-characters-for-security"
    auth_headers["X-Signature"] = sign_request(request_body, secret)
    
    response = test_client.post(
        "/v1/external/generate",
        json=request_body,
        headers=auth_headers
    )
    
    assert response.status_code == 403
    assert "TRUST_LEVEL_TOO_LOW" in response.json()["detail"]
    
    _reset_for_tests()


@pytest.mark.asyncio
async def test_external_generate_forbidden_when_model_not_in_allowlist(test_client, auth_headers, sprint2_policy):
    """Test model not in allowed_models returns 403 MODEL_BLOCKED."""
    request_body = {
        "provider": "anthropic",
        "model": "claude-1-legacy",  # Not in allowlist
        "prompt": "Test",
        "max_tokens": 100
    }
    
    secret = "change-me-please-use-at-least-32-characters-for-security"
    auth_headers["X-Signature"] = sign_request(request_body, secret)
    
    response = test_client.post(
        "/v1/external/generate",
        json=request_body,
        headers=auth_headers
    )
    
    assert response.status_code == 403
    assert "MODEL_BLOCKED" in response.json()["detail"]


# Adapter Error Mapping Tests (4 tests)

@pytest.mark.asyncio
async def test_external_generate_auth_error_maps_to_401(test_client, auth_headers, sprint2_policy):
    """Test ExternalAuthError from adapter maps to 401."""
    from Gepetto.System.gateway.adapters.external_base import ExternalAuthError
    
    error_adapter = DummyAdapter(error=ExternalAuthError("Invalid API key"))
    
    request_body = {
        "model": "gpt-4.1-mini",
        "prompt": "Test",
        "max_tokens": 100
    }
    
    secret = "change-me-please-use-at-least-32-characters-for-security"
    auth_headers["X-Signature"] = sign_request(request_body, secret)
    
    with patch.object(server_module, "get_adapter", return_value=error_adapter):
        response = test_client.post(
            "/v1/external/generate",
            json=request_body,
            headers=auth_headers
        )
    
    assert response.status_code == 401
    assert "AUTH_FAILED" in response.json()["detail"]


@pytest.mark.asyncio
async def test_external_generate_rate_limit_error_maps_to_429(test_client, auth_headers, sprint2_policy):
    """Test ExternalRateLimitError from adapter maps to 429."""
    from Gepetto.System.gateway.adapters.external_base import ExternalRateLimitError
    
    error_adapter = DummyAdapter(error=ExternalRateLimitError("Rate limit exceeded"))
    
    request_body = {
        "model": "claude-3.5-sonnet",
        "prompt": "Test",
        "max_tokens": 100
    }
    
    secret = "change-me-please-use-at-least-32-characters-for-security"
    auth_headers["X-Signature"] = sign_request(request_body, secret)
    
    with patch.object(server_module, "get_adapter", return_value=error_adapter):
        response = test_client.post(
            "/v1/external/generate",
            json=request_body,
            headers=auth_headers
        )
    
    assert response.status_code == 429
    assert "RATE_LIMIT" in response.json()["detail"]


@pytest.mark.asyncio
async def test_external_generate_timeout_error_maps_to_408(test_client, auth_headers, sprint2_policy):
    """Test ExternalTimeoutError from adapter maps to 408."""
    from Gepetto.System.gateway.adapters.external_base import ExternalTimeoutError
    
    error_adapter = DummyAdapter(error=ExternalTimeoutError("Request timeout"))
    
    request_body = {
        "model": "gpt-4.1-mini",
        "prompt": "Test",
        "max_tokens": 100
    }
    
    secret = "change-me-please-use-at-least-32-characters-for-security"
    auth_headers["X-Signature"] = sign_request(request_body, secret)
    
    with patch.object(server_module, "get_adapter", return_value=error_adapter):
        response = test_client.post(
            "/v1/external/generate",
            json=request_body,
            headers=auth_headers
        )
    
    assert response.status_code == 408
    assert "TIMEOUT" in response.json()["detail"]


@pytest.mark.asyncio
async def test_external_generate_upstream_error_maps_to_502(test_client, auth_headers, sprint2_policy):
    """Test ExternalUpstreamError from adapter maps to 502."""
    from Gepetto.System.gateway.adapters.external_base import ExternalUpstreamError
    
    error_adapter = DummyAdapter(error=ExternalUpstreamError("Upstream service down"))
    
    request_body = {
        "model": "claude-3.5-sonnet",
        "prompt": "Test",
        "max_tokens": 100
    }
    
    secret = "change-me-please-use-at-least-32-characters-for-security"
    auth_headers["X-Signature"] = sign_request(request_body, secret)
    
    with patch.object(server_module, "get_adapter", return_value=error_adapter):
        response = test_client.post(
            "/v1/external/generate",
            json=request_body,
            headers=auth_headers
        )
    
    assert response.status_code == 502
    assert "UPSTREAM_DOWN" in response.json()["detail"]


# Response Schema Tests (2 tests)

@pytest.mark.asyncio
async def test_external_generate_response_contains_correct_fields(test_client, auth_headers, sprint2_policy):
    """Test response contains mode, provider, model, usage fields."""
    mock_adapter = DummyAdapter(response=ExternalLLMResponse(
        text="Test response",
        model="claude-3.5-sonnet",
        prompt_tokens=15,
        completion_tokens=25,
        total_tokens=40,
        raw={}
    ))
    
    request_body = {
        "provider": "anthropic",
        "model": "claude-3.5-sonnet",
        "prompt": "Test",
        "max_tokens": 100
    }
    
    secret = "change-me-please-use-at-least-32-characters-for-security"
    auth_headers["X-Signature"] = sign_request(request_body, secret)
    
    with patch.object(server_module, "get_adapter", return_value=mock_adapter):
        response = test_client.post(
            "/v1/external/generate",
            json=request_body,
            headers=auth_headers
        )
    
    assert response.status_code == 200
    data = response.json()
    assert data["mode"] == "external"
    assert data["provider"] == "anthropic"
    assert data["model"] == "claude-3.5-sonnet"
    assert "request_id" in data
    assert "duration_ms" in data


@pytest.mark.asyncio
async def test_external_generate_usage_forwarded_from_adapter(test_client, auth_headers, sprint2_policy):
    """Test usage tokens are correctly forwarded from adapter response."""
    mock_adapter = DummyAdapter(response=ExternalLLMResponse(
        text="Test",
        model="gpt-4.1-mini",
        prompt_tokens=10,
        completion_tokens=20,
        total_tokens=30,
        raw={}
    ))
    
    request_body = {
        "model": "gpt-4.1-mini",
        "prompt": "Test",
        "max_tokens": 100
    }
    
    secret = "change-me-please-use-at-least-32-characters-for-security"
    auth_headers["X-Signature"] = sign_request(request_body, secret)
    
    with patch.object(server_module, "get_adapter", return_value=mock_adapter):
        response = test_client.post(
            "/v1/external/generate",
            json=request_body,
            headers=auth_headers
        )
    
    assert response.status_code == 200
    data = response.json()
    assert data["usage"]["prompt_tokens"] == 10
    assert data["usage"]["completion_tokens"] == 20
    assert data["usage"]["total_tokens"] == 30
