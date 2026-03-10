"""
Chat Integration Tests

Tests the /api/chat endpoint integration with EngineSelector and OllamaAdapter.
Verifies end-to-end flow from API request to backend response.

Author: Claude (Gepetto Router vNext Sprint 2)
Created: 2026-01-06
Phase: 2.8
Sprint: 2
"""

import pytest
from fastapi.testclient import TestClient
from unittest.mock import AsyncMock, MagicMock, patch
import httpx

from Gepetto.services.router.service import app


client = TestClient(app)


# ============================================================================
# Integration Tests (API → EngineSelector → OllamaAdapter → Backend)
# ============================================================================


@pytest.mark.asyncio
async def test_chat_success_with_explicit_engine():
    """
    POST /api/chat with explicit engine → returns completion.
    
    Flow:
    1. API receives request with messages[] and engine ID
    2. EngineSelector resolves engine → backend
    3. OllamaAdapter calls /api/generate
    4. API returns formatted response
    """
    # Mock HealthProber to return healthy
    from Gepetto.services.router.core.health import HealthProbe
    from datetime import datetime, UTC
    
    healthy_probe = HealthProbe(
        healthy=True,
        latency_ms=10,
        error=None,
        last_check=datetime.now(UTC),
        checked_via="health_endpoint"
    )
    
    # Mock Ollama backend response
    with patch("Gepetto.services.router.service.get_health_prober") as mock_get_prober:
        mock_prober = AsyncMock()
        mock_prober.probe_backend.return_value = healthy_probe
        mock_get_prober.return_value = mock_prober
        
        with patch("httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.json.return_value = {
                "response": "Hello! How can I help you?",
                "model": "qwen2.5-coder:7b",
                "prompt_eval_count": 10,
                "eval_count": 20
            }
            mock_client.post.return_value = mock_response
            mock_client.__aenter__.return_value = mock_client
            mock_client.__aexit__.return_value = None
            mock_client_class.return_value = mock_client
            
            response = client.post(
                "/api/chat",
                json={
                    "messages": [{"role": "user", "content": "Hello"}],
                    "engine": "local_worker_small",
                    "stream": False
                }
            )
    
    assert response.status_code == 200
    data = response.json()
    
    # Verify response format (OpenAI-style with 'content' not 'response')
    assert "content" in data
    assert "model" in data
    assert "engine" in data
    assert "tokens" in data
    
    # Verify content
    assert data["content"] == "Hello! How can I help you?"
    assert data["model"] == "qwen2.5-coder:7b"
    assert data["engine"] == "local_worker_small"
    assert data["tokens"]["prompt"] == 10
    assert data["tokens"]["completion"] == 20
    assert data["tokens"]["total"] == 30


@pytest.mark.asyncio
async def test_chat_uses_default_engine_when_not_specified():
    """POST /api/chat without engine → uses default_engine from config."""
    # Mock HealthProber to return healthy
    from Gepetto.services.router.core.health import HealthProbe
    from datetime import datetime, UTC
    
    healthy_probe = HealthProbe(
        healthy=True,
        latency_ms=10,
        error=None,
        last_check=datetime.now(UTC),
        checked_via="health_endpoint"
    )
    
    with patch("Gepetto.services.router.service.get_health_prober") as mock_get_prober:
        mock_prober = AsyncMock()
        mock_prober.probe_backend.return_value = healthy_probe
        mock_get_prober.return_value = mock_prober
        
        with patch("httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.json.return_value = {
                "response": "Default engine response",
                "model": "qwen2.5-coder:7b",
                "prompt_eval_count": 5,
                "eval_count": 10
            }
            mock_client.post.return_value = mock_response
            mock_client.__aenter__.return_value = mock_client
            mock_client.__aexit__.return_value = None
            mock_client_class.return_value = mock_client
            
            response = client.post(
                "/api/chat",
                json={
                    "messages": [{"role": "user", "content": "Hello"}],
                    # No engine specified
                    "stream": False
                }
            )
    
    assert response.status_code == 200
    data = response.json()
    
    # Should use default engine (from config: local_worker_small)
    assert data["engine"] == "local_worker_small"


def test_chat_rejects_unknown_engine():
    """POST /api/chat with unknown engine → HTTP 400 ENGINE_NOT_FOUND."""
    response = client.post(
        "/api/chat",
        json={
            "messages": [{"role": "user", "content": "Hello"}],
            "engine": "nonexistent_engine",
            "stream": False
        }
    )
    
    assert response.status_code == 400
    data = response.json()
    
    # Verify error format
    assert data["detail"]["status"] == "error"
    assert data["detail"]["code"] == "ENGINE_NOT_FOUND"
    assert "nonexistent_engine" in data["detail"]["error"]


def test_chat_rejects_streaming():
    """POST /api/chat with stream=true → HTTP 400 (v1 doesn't support streaming)."""
    response = client.post(
        "/api/chat",
        json={
            "messages": [{"role": "user", "content": "Hello"}],
            "stream": True  # Not supported in v1
        }
    )
    
    assert response.status_code == 400
    data = response.json()
    
    # Verify error format
    assert data["detail"]["status"] == "error"
    assert data["detail"]["code"] == "INVALID_REQUEST"
    assert "stream" in data["detail"]["details"]


@pytest.mark.asyncio
async def test_chat_backend_unhealthy_returns_503():
    """
    POST /api/chat when all backends unhealthy → HTTP 503 BACKEND_UNHEALTHY.
    
    This test requires mocking HealthProber to return unhealthy for all backends.
    """
    # Mock health prober to return unhealthy
    with patch("Gepetto.services.router.service.get_health_prober") as mock_get_prober:
        mock_prober = AsyncMock()
        
        # Create unhealthy probe
        from Gepetto.services.router.core.health import HealthProbe
        from datetime import datetime, UTC
        
        unhealthy_probe = HealthProbe(
            healthy=False,
            latency_ms=None,
            error="Connection timeout",
            last_check=datetime.now(UTC),
            checked_via="health_endpoint"
        )
        
        mock_prober.probe_backend.return_value = unhealthy_probe
        mock_get_prober.return_value = mock_prober
        
        response = client.post(
            "/api/chat",
            json={
                "messages": [{"role": "user", "content": "Hello"}],
                "engine": "local_worker_small",
                "stream": False
            }
        )
    
    assert response.status_code == 503
    data = response.json()
    
    # Verify error format
    assert data["detail"]["status"] == "error"
    assert data["detail"]["code"] == "BACKEND_UNHEALTHY"


@pytest.mark.asyncio
async def test_chat_model_not_found_returns_400():
    """
    POST /api/chat when Ollama returns 404 model not found → HTTP 400 MODEL_NOT_FOUND.
    
    This is different from ENGINE_NOT_FOUND (config issue) vs MODEL_NOT_FOUND (Ollama issue).
    """
    # Mock HealthProber to return healthy (so we get to Ollama call)
    from Gepetto.services.router.core.health import HealthProbe
    from datetime import datetime, UTC
    
    healthy_probe = HealthProbe(
        healthy=True,
        latency_ms=10,
        error=None,
        last_check=datetime.now(UTC),
        checked_via="health_endpoint"
    )
    
    with patch("Gepetto.services.router.service.get_health_prober") as mock_get_prober:
        mock_prober = AsyncMock()
        mock_prober.probe_backend.return_value = healthy_probe
        mock_get_prober.return_value = mock_prober
        
        with patch("httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_response = MagicMock()
            mock_response.status_code = 404
            mock_response.json.return_value = {
                "error": "model 'nonexistent:7b' not found"
            }
            mock_client.post.return_value = mock_response
            mock_client.__aenter__.return_value = mock_client
            mock_client.__aexit__.return_value = None
            mock_client_class.return_value = mock_client
            
            response = client.post(
                "/api/chat",
                json={
                    "messages": [{"role": "user", "content": "Hello"}],
                    "engine": "local_worker_small",
                    "stream": False
                }
            )
    
    assert response.status_code == 400
    data = response.json()
    
    # Verify error format
    assert data["detail"]["status"] == "error"
    assert data["detail"]["code"] == "MODEL_NOT_FOUND"
