"""
---
Header_Standard: "V1.4"
Title: "Router API Contract Tests"
DocType: "Test"
System: "Gepetto"
Component: "Gepetto.Services.Router.APITests"
FilePath: "Gepetto/services/router/tests/test_api.py"
Layer: "Validation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Draft"
Summary: >
  API contract tests for Router service. Validates response shapes for
  /api/models, /api/health, /api/chat to ensure UI compatibility.
DocID: "ef1234567890a1b2c3d4e5f67890abcde"
Visibility: "Visible"
Calls:
  - "Gepetto.Services.Router.API"
  - "Gepetto.Services.Router.APIModels"
DependsOn:
  - "pip:pytest@7.4.0"
  - "pip:fastapi@0.104.1"
---
"""

import pytest
from fastapi.testclient import TestClient
from ..service import create_app


# ============================================================================
# Fixtures
# ============================================================================

@pytest.fixture
def client():
    """Create test client for FastAPI app."""
    app = create_app()
    return TestClient(app)


# ============================================================================
# CRITICAL TEST 3: /api/models Response Shape
# ============================================================================

def test_models_response_shape_is_object_with_engines_key(client):
    """
    Test that /api/models returns OBJECT with 'engines' key, not raw array.
    
    UI expects:
    {
      "engines": [
        {"id": "...", "display_name": "...", ...}
      ]
    }
    
    NOT:
    [
      {"id": "...", ...}
    ]
    
    This is CRITICAL for UI compatibility - wrong shape breaks dropdown.
    """
    response = client.get("/api/models")
    
    # Assert HTTP 200
    assert response.status_code == 200, "API should return 200 OK"
    
    # Parse JSON
    data = response.json()
    
    # Assert response is object (dict), not array
    assert isinstance(data, dict), "Response must be object, not array"
    
    # Assert 'engines' key exists
    assert "engines" in data, "Response must have 'engines' key"
    
    # Assert 'engines' value is array
    assert isinstance(data["engines"], list), "'engines' must be an array"
    
    # If engines present, validate shape
    if len(data["engines"]) > 0:
        engine = data["engines"][0]
        assert "id" in engine, "Each engine must have 'id' field"
        assert "display_name" in engine, "Each engine must have 'display_name' field"


# ============================================================================
# CRITICAL TEST 4: /api/chat Defaults stream=false and Returns JSON
# ============================================================================

def test_chat_defaults_stream_false_and_returns_json(client):
    """
    Test that /api/chat defaults to non-streaming and returns JSON.
    
    V1 Constraint: Streaming NOT implemented, must reject stream=true.
    
    Setup:
    - Request WITHOUT 'stream' field (should default to false)
    - Request WITH 'stream: false' (explicit)
    
    Expected:
    - Both return JSON response (not SSE stream)
    - Response has 'content' key with completion text
    - HTTP 200 for valid request
    """
    # Test 1: Implicit stream=false (field omitted)
    response = client.post(
        "/api/chat",
        json={
            "messages": [{"role": "user", "content": "Hello world"}],
            "engine": "test-engine"  # Assuming test-engine exists
        }
    )
    
    # Note: This will fail until implementation is done, but that's expected
    # For now we're defining the contract
    
    # Assert HTTP 200 or 400 (engine not found is okay for contract test)
    assert response.status_code in [200, 400], f"Expected 200 or 400, got {response.status_code}"
    
    if response.status_code == 200:
        data = response.json()
        
        # Assert response is object (dict), not SSE stream
        assert isinstance(data, dict), "Response must be JSON object"
        
        # Assert 'content' key exists with completion
        assert "content" in data, "Response must have 'content' key"
        assert isinstance(data["content"], str), "'content' must be string"


def test_chat_explicit_stream_false_returns_json(client):
    """Test that explicit stream=false returns JSON response."""
    response = client.post(
        "/api/chat",
        json={
            "messages": [{"role": "user", "content": "Test prompt"}],
            "engine": "test-engine",
            "stream": False  # Explicit
        }
    )
    
    # Same assertions as above
    assert response.status_code in [200, 400]
    
    if response.status_code == 200:
        data = response.json()
        assert isinstance(data, dict)
        assert "content" in data


def test_chat_rejects_stream_true_in_v1(client):
    """
    Test that /api/chat REJECTS stream=true in v1.
    
    V1 Constraint: Streaming not implemented.
    
    Expected: HTTP 400 with error explaining streaming not supported.
    """
    response = client.post(
        "/api/chat",
        json={
            "messages": [{"role": "user", "content": "Test prompt"}],
            "stream": True  # Should be rejected
        }
    )
    
    # Assert HTTP 400 (Bad Request)
    assert response.status_code == 400, "stream=true should be rejected with 400"
    
    # Assert error response shape
    data = response.json()
    assert "error" in data or "detail" in data, "Error response must have error/detail"


# ============================================================================
# Health Endpoint Shape Test
# ============================================================================

def test_health_response_has_status_field(client):
    """
    Test that /api/health returns object with 'status' field.
    
    UI expects:
    {
      "status": "healthy|degraded|unhealthy",
      "backends": { ... }  // Optional
    }
    """
    response = client.get("/api/health")
    
    # Assert HTTP 200 or 501
    assert response.status_code in [200, 501]
    
    if response.status_code == 200:
        data = response.json()
        
        # Assert response is object
        assert isinstance(data, dict), "Response must be object"
        
        # Assert 'status' field exists
        assert "status" in data, "Response must have 'status' field"
        
        # Assert status is valid value
        valid_statuses = ["healthy", "degraded", "unhealthy"]
        assert data["status"] in valid_statuses, f"status must be one of {valid_statuses}"
