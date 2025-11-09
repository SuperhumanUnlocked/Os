# ---
# Header_Standard: "V1.4"
# Title: "Worker Bee Adapters Mini-Test"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.WorkerBee.Adapters.Test"
# FilePath: "Gepetto/tests/WorkerBee/test_adapters.py"
# Layer: "Data"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created: "2025-11-09"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Mini smoke tests for CORDIS and Ollama adapters using httpx.MockTransport (no real network calls)."
# Version: "1.0.0"
# DocID: "workerbeeadapterstest00000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.WorkerBee.Adapters.Cordis"
#   - "Gepetto.WorkerBee.Adapters.Ollama"
# DependsOn:
#   - "pip:pytest@7.0+"
#   - "pip:httpx@0.27+"
# ---
"""
Worker Bee Adapters - Mini Smoke Tests

Tests CORDIS and Ollama adapters with mocked HTTP responses.
No real network calls - uses httpx.MockTransport.

Test Coverage:
1. CordisClient.search() - valid + invalid snippets
2. CordisClient.search() - timeout → fail-open (returns [])
3. OllamaClient.generate() - fallback chain (primary fails, fallback succeeds)
"""

import pytest
import httpx
from Gepetto.WorkerBee.adapters.cordis_client import CordisClient, CordisUnavailable
from Gepetto.WorkerBee.adapters.ollama_client import OllamaClient, AllModelsUnavailable
from Gepetto.WorkerBee.types import OllamaConfig


# ============================================================================
# Mock Transport Helpers
# ============================================================================

def mock_cordis_success_with_invalid(request: httpx.Request) -> httpx.Response:
    """Mock CORDIS response with 1 valid + 1 invalid snippet."""
    return httpx.Response(
        status_code=200,
        json={
            "results": [
                # Valid snippet
                {
                    "file_path": "test/file1.py",
                    "line_start": 10,
                    "line_end": 20,
                    "excerpt": "valid snippet",
                    "score": 8.5,
                    "mtime_utc": "2025-11-09T14:20:31Z"
                },
                # Invalid snippet (missing required field 'excerpt')
                {
                    "file_path": "test/file2.py",
                    "score": 7.0,
                    "mtime_utc": "2025-11-09T14:20:31Z"
                    # Missing 'excerpt' - should trigger warning
                }
            ]
        }
    )


def mock_cordis_timeout(request: httpx.Request) -> httpx.Response:
    """Mock CORDIS timeout."""
    raise httpx.TimeoutException("Mocked timeout")


def mock_ollama_primary_fail_fallback_ok(request: httpx.Request) -> httpx.Response:
    """Mock Ollama: primary returns 500, fallback succeeds."""
    import json
    data = request.read().decode()
    payload = json.loads(data)
    model = payload.get("model", "")
    
    # Check which model is requested
    if model == "qwen2.5:32b-instruct-q4_K_M":
        # Primary model fails
        return httpx.Response(status_code=500, json={"error": "model unavailable"})
    elif model == "llama3.1:8b-instruct-q5_K_M":
        # Fallback succeeds
        return httpx.Response(
            status_code=200,
            json={"response": "Fallback model response"}
        )
    else:
        # Unknown model
        return httpx.Response(status_code=404, json={"error": "model not found"})


# ============================================================================
# CORDIS Tests
# ============================================================================

def test_cordis_search_valid_and_invalid_snippets():
    """
    Test CordisClient.search() with 1 valid + 1 invalid snippet.
    Should parse valid snippet and log warning for invalid one.
    """
    # Create mock transport
    transport = httpx.MockTransport(mock_cordis_success_with_invalid)
    
    # Create client with mock
    client = CordisClient(base_url="http://mock-cordis:8081")
    client._client = httpx.Client(transport=transport)
    
    # Execute search
    snippets = client.search(query="test", top_k=3)
    
    # Assertions
    assert len(snippets) == 1, "Should parse 1 valid snippet, skip 1 invalid"
    assert snippets[0].file_path == "test/file1.py"
    assert snippets[0].excerpt == "valid snippet"
    assert snippets[0].fts_score == 8.5
    
    client.close()


def test_cordis_search_timeout_fail_open():
    """
    Test CordisClient.search() with timeout.
    With fail_open=True (default), should return [] instead of raising exception.
    """
    # Create mock transport that always times out
    transport = httpx.MockTransport(mock_cordis_timeout)
    
    # Create client with fail_open=True (default)
    client = CordisClient(base_url="http://mock-cordis:8081", fail_open=True)
    client._client = httpx.Client(transport=transport)
    
    # Execute search - should not raise exception
    snippets = client.search(query="test", top_k=3)
    
    # Assertions
    assert snippets == [], "Should return empty list on timeout (fail-open)"
    
    client.close()


def test_cordis_search_timeout_fail_closed():
    """
    Test CordisClient.search() with timeout and fail_open=False.
    Should raise CordisUnavailable exception.
    """
    # Create mock transport that always times out
    transport = httpx.MockTransport(mock_cordis_timeout)
    
    # Create client with fail_open=False
    client = CordisClient(base_url="http://mock-cordis:8081", fail_open=False)
    client._client = httpx.Client(transport=transport)
    
    # Execute search - should raise exception
    with pytest.raises(CordisUnavailable, match="CORDIS unavailable"):
        client.search(query="test", top_k=3)
    
    client.close()


# ============================================================================
# Ollama Tests
# ============================================================================

def test_ollama_fallback_chain():
    """
    Test OllamaClient.generate() with fallback chain.
    Primary model returns 500, fallback model succeeds.
    Should use fallback and set last_model_used correctly.
    """
    # Create mock transport
    transport = httpx.MockTransport(mock_ollama_primary_fail_fallback_ok)
    
    # Create config with primary + fallback
    config = OllamaConfig(
        primary="qwen2.5:32b-instruct-q4_K_M",
        fallback=["llama3.1:8b-instruct-q5_K_M"],
        timeout_ms=30000,
        temperature=0.7
    )
    
    # Create client with mock
    client = OllamaClient(config, base_url="http://mock-ollama:11434")
    client._client = httpx.Client(transport=transport, timeout=30.0)
    
    # Execute generate
    response = client.generate(prompt="test prompt", context=[])
    
    # Assertions
    assert response == "Fallback model response"
    assert client.last_model_used == "llama3.1:8b-instruct-q5_K_M", "Should use fallback model"
    
    client.close()


def test_ollama_all_models_fail():
    """
    Test OllamaClient.generate() when all models fail.
    Should raise AllModelsUnavailable exception.
    """
    def mock_all_fail(request: httpx.Request) -> httpx.Response:
        """All models return 500."""
        return httpx.Response(status_code=500, json={"error": "unavailable"})
    
    # Create mock transport
    transport = httpx.MockTransport(mock_all_fail)
    
    # Create config
    config = OllamaConfig(
        primary="model1",
        fallback=["model2"],
        timeout_ms=30000,
        temperature=0.7
    )
    
    # Create client with mock
    client = OllamaClient(config, base_url="http://mock-ollama:11434")
    client._client = httpx.Client(transport=transport, timeout=30.0)
    
    # Execute generate - should raise exception
    with pytest.raises(AllModelsUnavailable, match="No Ollama models available"):
        client.generate(prompt="test", context=[])
    
    assert client.last_model_used is None, "No model should have succeeded"
    
    client.close()


def test_ollama_empty_response():
    """
    Test OllamaClient.generate() when model returns empty response.
    Should try next model in chain.
    """
    def mock_empty_then_ok(request: httpx.Request) -> httpx.Response:
        """First model returns empty, second returns valid."""
        import json
        data = request.read().decode()
        payload = json.loads(data)
        model = payload.get("model", "")
        
        if model == "model1":
            return httpx.Response(status_code=200, json={"response": "   "})  # Whitespace-only (will be stripped)
        else:
            return httpx.Response(status_code=200, json={"response": "Valid response"})
    
    # Create mock transport
    transport = httpx.MockTransport(mock_empty_then_ok)
    
    # Create config
    config = OllamaConfig(
        primary="model1",
        fallback=["model2"],
        timeout_ms=30000,
        temperature=0.7
    )
    
    # Create client with mock
    client = OllamaClient(config, base_url="http://mock-ollama:11434")
    client._client = httpx.Client(transport=transport, timeout=30.0)
    
    # Execute generate
    response = client.generate(prompt="test", context=[])
    
    # Assertions
    assert response == "Valid response"
    assert client.last_model_used == "model2", "Should skip empty response and use model2"
    
    client.close()
