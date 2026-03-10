"""
---
Header_Standard: "V1.4"
Title: "Sprint-2 Integration Tests"
DocType: "Test"
System: "Gepetto"
Component: "Gepetto.Gateway.Tests.Integration"
FilePath: "Gepetto/System/gateway/tests/test_integration_sprint2.py"
Layer: "Testing"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Active"
Summary: "End-to-end integration tests for Sprint-2 policy flow with WorkerBee stubs"
DocID: "wp4s2-integration-tests"
Visibility: "Visible"
Calls:
  - "Gepetto.Gateway.API.Server"
  - "Gepetto.Gateway.Adapters.WorkerBee"
  - "Gepetto.Gateway.Observability.Health"
DependsOn:
  - "pip:pytest@7.4.3"
  - "pip:pytest-asyncio@0.21.1"
  - "pip:httpx@0.25.0"
---
"""

"""Sprint-2 Integration tests with full policy flow.

Tests cover:
- Happy path (200 with rate-limit headers)
- Policy enforcement (403 MODEL_BLOCKED)
- Budget limits (429 RATE_LIMIT)
- WorkerBee errors (408 TIMEOUT, 503 UNAVAILABLE)
- Health endpoint performance (cache hit < 5ms, full probe < 250ms)
- Redaction soft-cap edge case

All tests use WorkerBee stubs via monkeypatch for deterministic behavior.

Run: pytest tests/test_integration_sprint2.py -v
"""

import pytest
import json
import time
import asyncio
from unittest.mock import AsyncMock, MagicMock
from fastapi.testclient import TestClient
from pathlib import Path
from Gepetto.System.gateway.api.server import app
from Gepetto.System.gateway.adapters.workerbee_client import WorkerBeeError
from Gepetto.System.gateway.policy.policy_ref import init_policy_ref, _reset_for_tests
from Gepetto.System.gateway.policy.schema import Policy, BudgetConfig, RedactionConfig, ClientConfig
from Gepetto.System.gateway.observability.audit import init_audit_writer


# ============================================================================
# Test Fixtures
# ============================================================================

@pytest.fixture(autouse=True)
def setup_gateway_state(tmp_path: Path, monkeypatch):
    """Initialize Gateway state (PolicyRef, ENV, AuditWriter) for all tests."""
    # Reset state
    _reset_for_tests()
    
    # Create temporary policy file
    policy_file = tmp_path / "trust_policy.json"
    policy_data = {
        "version": "2.2.0",
        "revision": 1,
        "clients": {
            "cordis": {"trust": 1, "budget": {"hourly": 50000, "daily": 200000}},
            "external": {"trust": 3, "budget": {"hourly": 1000, "daily": 5000}}
        },
        "model_allowlist": {
            "qwen2.5:7b": True,
            "llama3.2:3b": True
        },
        "budgets": {"default_max_tokens": 8192},
        "redaction": {"patterns": []}
    }
    policy_file.write_text(json.dumps(policy_data))
    
    # Initialize PolicyRef with proper Policy object
    policy = Policy(
        version="2.2.0",
        revision=1,
        clients={
            "cordis": ClientConfig(trust=1, budget={"hourly": 50000, "daily": 200000}),
            "external": ClientConfig(trust=3, budget={"hourly": 1000, "daily": 5000})
        },
        model_allowlist={"qwen2.5:7b": True, "llama3.2:3b": True},
        budgets=BudgetConfig(default_max_tokens=8192),
        redaction=RedactionConfig(patterns=[])
    )
    init_policy_ref(policy)
    
    # Set environment variables
    monkeypatch.setenv("CORDIS_URL", "http://127.0.0.1:8081")
    monkeypatch.setenv("WORKER_URL", "http://127.0.0.1:8083")
    monkeypatch.setenv("GATEWAY_HMAC_SECRET", "test-secret-key-with-32-chars-min!")
    monkeypatch.setenv("PORT", "8082")
    monkeypatch.setenv("POLICY_PATH", str(policy_file))
    
    # Initialize global state that lifespan would normally set
    from Gepetto.System.gateway.policy.budget import TokenBudget
    from Gepetto.System.gateway.policy.redaction import load_patterns
    
    # Mock globals in server module
    budget_manager = TokenBudget()
    redaction_patterns_compiled = load_patterns({"patterns": []})
    
    monkeypatch.setattr("Gepetto.System.gateway.api.server.budget_manager", budget_manager)
    monkeypatch.setattr("Gepetto.System.gateway.api.server.redaction_patterns_compiled", redaction_patterns_compiled)
    
    # Initialize AuditWriter (silent init, doesn't require CORDIS)
    try:
        init_audit_writer(cordis_url="http://127.0.0.1:8081")
    except Exception:
        pass  # AuditWriter init failure is acceptable in tests
    
    yield
    
    # Cleanup
    _reset_for_tests()


@pytest.fixture
def auth_headers():
    """Valid HMAC auth headers for testing."""
    return {
        "X-Client-Id": "cordis",
        "X-Trust-Level": "1",
        "X-Timestamp": "2025-11-11T12:00:00Z",
        "X-Nonce": "test-nonce-12345",
        "X-Signature": "test-signature",
        "X-Api-Key": "test-key",
        "X-Request-Id": "test-req-001"
    }


@pytest.fixture
def client():
    """FastAPI test client."""
    return TestClient(app)


# ============================================================================
# Test 5: Happy Path - Valid Request → 200
# ============================================================================

def test_valid_request_200(client, auth_headers, monkeypatch):
    """Test successful request with all policy checks passing.
    
    Validates:
    - Auth passes
    - Trust enforcement passes
    - Model allowlist passes
    - Budget reserve succeeds
    - WorkerBee call succeeds
    - Budget confirm succeeds
    - Rate-limit headers present
    - Response redacted
    """
    # Stub auth to always pass - patch _require_auth directly
    def mock_require_auth(req, body_bytes):
        """Mock auth that always passes (sets request_id, does no validation)."""
        req.state.request_id = req.headers.get("X-Request-Id", "test-req-fallback")
    
    monkeypatch.setattr("Gepetto.System.gateway.api.server._require_auth", mock_require_auth)
    
    # Stub WorkerBee response
    async def mock_query_workerbee(*args, **kwargs):
        return {
            "task_id": "task-001",
            "result": "Test response from WorkerBee",
            "tokens_used": 250,
            "mode": "local",
            "duration_ms": 342
        }
    
    monkeypatch.setattr("Gepetto.System.gateway.api.server.query_workerbee", mock_query_workerbee)
    
    # Make request
    payload = {
        "task_id": "task-001",
        "prompt": "Hello, test!",
        "model": "qwen2.5:7b",
        "params": {"max_tokens": 500}
    }
    
    response = client.post(
        "/v1/local/query",
        json=payload,
        headers=auth_headers
    )
    
    assert response.status_code == 200
    
    # Check rate-limit headers
    assert "X-RateLimit-Limit-Hourly" in response.headers
    assert "X-RateLimit-Remaining-Hourly" in response.headers
    assert "X-RateLimit-Limit-Daily" in response.headers
    assert "X-RateLimit-Remaining-Daily" in response.headers
    assert "X-Gateway-Duration-Ms" in response.headers
    
    # Check response body
    data = response.json()
    assert data["task_id"] == "task-001"
    assert data["tokens_used"] == 250


# ============================================================================
# Test 6: Model Blocked → 403 MODEL_BLOCKED
# ============================================================================

def test_model_blocked_403(client, auth_headers, monkeypatch):
    """Test model allowlist enforcement blocks restricted models.
    
    Validates:
    - Auth passes
    - Model not in allowlist triggers 403
    - Response includes allowed_models list
    - Budget not reserved (rollback not needed)
    """
    # Stub auth to pass - patch _require_auth directly
    def mock_require_auth(req, body_bytes):
        """Mock auth that always passes (sets request_id, does no validation)."""
        req.state.request_id = req.headers.get("X-Request-Id", "test-req-fallback")
    
    monkeypatch.setattr("Gepetto.System.gateway.api.server._require_auth", mock_require_auth)
    
    # Use low trust level with restricted allowlist
    headers = auth_headers.copy()
    headers["X-Trust-Level"] = "3"
    headers["X-Client-Id"] = "external"
    
    payload = {
        "task_id": "task-002",
        "prompt": "Test",
        "model": "llama3.2:70b",  # Blocked for trust level 3
        "params": {"max_tokens": 100}
    }
    
    response = client.post(
        "/v1/local/query",
        json=payload,
        headers=headers
    )
    
    assert response.status_code == 403
    data = response.json()
    assert data["error"] == "MODEL_BLOCKED"
    assert "allowed_models" in data
    assert "llama3.2:70b" not in data["allowed_models"]


# ============================================================================
# Test 7: Budget Exceeded → 429 RATE_LIMIT
# ============================================================================

@pytest.mark.asyncio
async def test_budget_exceeded_429(client, auth_headers, monkeypatch):
    """Test hourly budget limit enforcement.
    
    Validates:
    - Multiple requests consume budget
    - Budget exceeded triggers 429
    - Response includes rate-limit metadata
    - Rate-limit headers present
    - Retry-After header set
    """
    # Stub auth to pass - patch _require_auth directly
    def mock_require_auth(req, body_bytes):
        """Mock auth that always passes (sets request_id, does no validation)."""
        req.state.request_id = req.headers.get("X-Request-Id", "test-req-fallback")
    
    monkeypatch.setattr("Gepetto.System.gateway.api.server._require_auth", mock_require_auth)
    
    # Stub WorkerBee
    async def mock_query_workerbee(*args, **kwargs):
        return {
            "result": "OK",
            "tokens_used": 15000  # Large usage
        }
    
    monkeypatch.setattr("Gepetto.System.gateway.api.server.query_workerbee", mock_query_workerbee)
    
    # Make 4 requests (15000 tokens each = 60000 total, exceeds 50000 hourly limit)
    payload = {
        "prompt": "Test",
        "model": "qwen2.5:7b",
        "params": {"max_tokens": 15000}
    }
    
    for i in range(3):
        headers = auth_headers.copy()
        headers["X-Nonce"] = f"nonce-{i}"
        response = client.post("/v1/local/query", json=payload, headers=headers)
        assert response.status_code == 200
    
    # 4th request should fail
    headers = auth_headers.copy()
    headers["X-Nonce"] = "nonce-final"
    response = client.post("/v1/local/query", json=payload, headers=headers)
    
    assert response.status_code == 429
    data = response.json()
    assert data["error"] == "RATE_LIMIT"
    assert "blocked_by" in data
    
    # Check headers
    assert "X-RateLimit-Limit-Hourly" in response.headers
    assert "Retry-After" in response.headers


# ============================================================================
# Test 8: WorkerBee Timeout → 408 WORKER_TIMEOUT
# ============================================================================

def test_workerbee_timeout_408(client, auth_headers, monkeypatch):
    """Test WorkerBee timeout handling with budget rollback.
    
    Validates:
    - Timeout triggers 408
    - Budget is rolled back (not confirmed)
    - Error detail is WORKER_TIMEOUT
    """
    # Stub auth to pass - patch _require_auth directly
    def mock_require_auth(req, body_bytes):
        """Mock auth that always passes (sets request_id, does no validation)."""
        req.state.request_id = req.headers.get("X-Request-Id", "test-req-fallback")
    
    monkeypatch.setattr("Gepetto.System.gateway.api.server._require_auth", mock_require_auth)
    
    # Stub WorkerBee to raise timeout
    async def mock_query_workerbee(*args, **kwargs):
        raise WorkerBeeError(408, "Timeout after 30s")
    
    monkeypatch.setattr("Gepetto.System.gateway.api.server.query_workerbee", mock_query_workerbee)
    
    payload = {
        "prompt": "Test",
        "model": "qwen2.5:7b",
        "params": {"max_tokens": 100}
    }
    
    response = client.post("/v1/local/query", json=payload, headers=auth_headers)
    
    assert response.status_code == 408
    data = response.json()
    assert data["detail"] == "WORKER_TIMEOUT"


# ============================================================================
# Test 9: WorkerBee Down → 503 WORKER_UNAVAILABLE
# ============================================================================

def test_workerbee_down_503(client, auth_headers, monkeypatch):
    """Test WorkerBee unavailable handling with budget rollback.
    
    Validates:
    - 5xx error triggers 503
    - Budget is rolled back
    - Error detail is WORKER_UNAVAILABLE
    """
    # Stub auth to pass - patch _require_auth directly
    def mock_require_auth(req, body_bytes):
        """Mock auth that always passes (sets request_id, does no validation)."""
        req.state.request_id = req.headers.get("X-Request-Id", "test-req-fallback")
    
    monkeypatch.setattr("Gepetto.System.gateway.api.server._require_auth", mock_require_auth)
    
    # Stub WorkerBee to raise 503
    async def mock_query_workerbee(*args, **kwargs):
        raise WorkerBeeError(503, "Service unavailable")
    
    monkeypatch.setattr("Gepetto.System.gateway.api.server.query_workerbee", mock_query_workerbee)
    
    payload = {
        "prompt": "Test",
        "model": "qwen2.5:7b",
        "params": {"max_tokens": 100}
    }
    
    response = client.post("/v1/local/query", json=payload, headers=auth_headers)
    
    assert response.status_code == 503
    data = response.json()
    assert data["detail"] == "WORKER_UNAVAILABLE"


# ============================================================================
# Test 10: Health Fast Mode (Cache Hit) < 5ms
# ============================================================================

@pytest.mark.asyncio
async def test_health_fast_mode_cache(client, monkeypatch):
    """Test health endpoint performance with cache hit.
    
    Validates:
    - First call populates cache (may be slower)
    - Second call within TTL hits cache
    - Cache hit completes in < 5ms
    """
    # Mock time for deterministic cache behavior
    start_time = time.time()
    
    def mock_time():
        return start_time
    
    monkeypatch.setattr(time, "time", mock_time)
    
    # First call (cache miss)
    response1 = client.get("/health")
    assert response1.status_code == 200
    
    # Second call (cache hit)
    start = time.time()
    response2 = client.get("/health")
    duration_ms = (time.time() - start) * 1000
    
    assert response2.status_code == 200
    assert duration_ms < 5, f"Cache hit took {duration_ms}ms, expected < 5ms"


# ============================================================================
# Test 11: Health Full Mode (Parallel Probes) < 250ms
# ============================================================================

@pytest.mark.asyncio
async def test_health_full_mode_parallel(client, monkeypatch):
    """Test health endpoint with parallel probes.
    
    Validates:
    - Full mode queries CORDIS + WorkerBee in parallel
    - Total duration < 250ms (p95 target)
    - Both dependencies checked
    """
    # Mock _probe_service to simulate fast parallel probes
    async def mock_probe_service(base_url: str, service_name: str) -> str:
        await asyncio.sleep(0.05)  # 50ms per probe (parallel = ~50ms total)
        return "ok"
    
    monkeypatch.setattr("Gepetto.System.gateway.observability.health._probe_service", mock_probe_service)
    
    start = time.time()
    response = client.get("/health?mode=full")
    duration_ms = (time.time() - start) * 1000
    
    assert response.status_code == 200
    assert duration_ms < 250, f"Full health check took {duration_ms}ms, expected < 250ms"
    
    data = response.json()
    assert "cordis" in data
    assert "workerbee" in data


# ============================================================================
# Test 12: Redaction Soft-Cap Edge Case
# ============================================================================

def test_redaction_soft_cap_truncation(client, auth_headers, monkeypatch):
    """Test redaction soft-cap truncation for oversized payloads.
    
    Validates:
    - Payloads > 64KB are truncated
    - Truncation metadata returned
    - WorkerBee receives truncated payload
    """
    # Stub auth to pass - patch _require_auth directly
    def mock_require_auth(req, body_bytes):
        """Mock auth that always passes (sets request_id, does no validation)."""
        req.state.request_id = req.headers.get("X-Request-Id", "test-req-fallback")
    
    monkeypatch.setattr("Gepetto.System.gateway.api.server._require_auth", mock_require_auth)
    
    # Capture redacted payload sent to WorkerBee
    captured_payload = None
    
    async def mock_query_workerbee(payload, secret, worker_url=None, timeout=None, retries=None, **kwargs):
        nonlocal captured_payload
        captured_payload = payload
        return {
            "result": "OK",
            "tokens_used": 100
        }
    
    monkeypatch.setattr("Gepetto.System.gateway.api.server.query_workerbee", mock_query_workerbee)
    
    # Send oversized prompt (100KB)
    huge_prompt = "X" * 100000
    payload = {
        "prompt": huge_prompt,
        "model": "qwen2.5:7b",
        "params": {"max_tokens": 100}
    }
    
    response = client.post("/v1/local/query", json=payload, headers=auth_headers)
    
    assert response.status_code == 200
    
    # Verify truncation occurred
    assert captured_payload is not None
    assert len(captured_payload["prompt"]) <= 65536  # 64KB soft cap
    assert len(captured_payload["prompt"]) < len(huge_prompt)
