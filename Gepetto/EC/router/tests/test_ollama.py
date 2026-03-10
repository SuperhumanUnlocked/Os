"""
Ollama Adapter Tests

Tests the Ollama backend adapter for message-to-prompt conversion,
HTTP communication with Ollama /api/generate, and error handling.

Author: Claude (Gepetto Router vNext Sprint 2)
Created: 2026-01-06
Phase: 2.8
Sprint: 2
"""

import pytest
from unittest.mock import AsyncMock, patch, MagicMock
import httpx

from Gepetto.services.router.adapters.ollama import (
    OllamaAdapter,
    messages_to_prompt,
)


# ============================================================================
# Prompt Conversion Tests (Deterministic Logic)
# ============================================================================


def test_messages_to_prompt_simple():
    """Single user message → prompt (no system message)."""
    messages = [{"role": "user", "content": "Hello world"}]
    
    result = messages_to_prompt(messages)
    
    assert result == "Hello world"


def test_messages_to_prompt_with_system():
    """System message + user message → system\n\nuser format."""
    messages = [
        {"role": "system", "content": "You are a helpful assistant"},
        {"role": "user", "content": "What is 2+2?"}
    ]
    
    result = messages_to_prompt(messages)
    
    assert result == "You are a helpful assistant\n\nWhat is 2+2?"


def test_messages_to_prompt_multi_turn_takes_last_user():
    """Multi-turn conversation → takes LAST user message only (v1)."""
    messages = [
        {"role": "user", "content": "First question"},
        {"role": "assistant", "content": "First answer"},
        {"role": "user", "content": "Second question"}
    ]
    
    result = messages_to_prompt(messages)
    
    assert result == "Second question"
    assert "First question" not in result  # No concatenation


def test_messages_to_prompt_no_user_message_raises():
    """No user message in list → ValueError."""
    messages = [
        {"role": "system", "content": "System prompt"},
        {"role": "assistant", "content": "Assistant message"}
    ]
    
    with pytest.raises(ValueError, match="No user message found"):
        messages_to_prompt(messages)


# ============================================================================
# HTTP Communication Tests (Async Mocking)
# ============================================================================


@pytest.mark.asyncio
async def test_generate_success():
    """Successful /api/generate call → returns parsed response."""
    # Mock Ollama response
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "response": "Hello! How can I help?",
        "model": "qwen2.5-coder:7b",
        "prompt_eval_count": 15,
        "eval_count": 8,
        "total_duration": 1234567890
    }
    
    # Mock httpx.AsyncClient with context manager
    mock_client = AsyncMock()
    mock_client.post.return_value = mock_response
    mock_client.__aenter__.return_value = mock_client
    mock_client.__aexit__.return_value = None
    
    # Mock health prober (not called on success)
    mock_prober = MagicMock()
    
    with patch("httpx.AsyncClient", return_value=mock_client):
        adapter = OllamaAdapter(
            backend_id="test-ollama",
            base_url="http://localhost:11434",
            health_prober=mock_prober
        )
        
        result = await adapter.generate(
            messages=[{"role": "user", "content": "Hello"}],
            model="qwen2.5-coder:7b"
        )
    
    # Verify response parsing
    assert result["content"] == "Hello! How can I help?"
    assert result["model"] == "qwen2.5-coder:7b"
    assert result["tokens"]["prompt"] == 15
    assert result["tokens"]["completion"] == 8
    assert result["tokens"]["total"] == 23
    
    # Verify health prober NOT called (success path)
    mock_prober.force_unhealthy.assert_not_called()


@pytest.mark.asyncio
async def test_generate_timeout_forces_unhealthy():
    """Timeout during /api/generate → force_unhealthy + raise."""
    # Mock httpx.AsyncClient with context manager + raise on post
    mock_client = AsyncMock()
    mock_client.post.side_effect = httpx.TimeoutException("Request timeout")
    mock_client.__aenter__.return_value = mock_client
    mock_client.__aexit__.return_value = None
    
    # Mock health prober
    mock_prober = MagicMock()
    
    with patch("httpx.AsyncClient", return_value=mock_client):
        adapter = OllamaAdapter(
            backend_id="test-ollama",
            base_url="http://localhost:11434",
            health_prober=mock_prober
        )
        
        with pytest.raises(httpx.TimeoutException):
            await adapter.generate(
                messages=[{"role": "user", "content": "Hello"}],
                model="qwen2.5-coder:7b"
            )
    
    # Verify force_unhealthy was called
    mock_prober.force_unhealthy.assert_called_once_with(
        backend_id="test-ollama",
        reason="timeout",
        cooldown_s=30
    )


@pytest.mark.asyncio
async def test_generate_connection_error_forces_unhealthy():
    """Connection error during /api/generate → force_unhealthy + raise."""
    # Mock httpx.AsyncClient with context manager + raise on post
    mock_client = AsyncMock()
    mock_client.post.side_effect = httpx.ConnectError("Connection refused")
    mock_client.__aenter__.return_value = mock_client
    mock_client.__aexit__.return_value = None
    
    # Mock health prober
    mock_prober = MagicMock()
    
    with patch("httpx.AsyncClient", return_value=mock_client):
        adapter = OllamaAdapter(
            backend_id="test-ollama",
            base_url="http://localhost:11434",
            health_prober=mock_prober
        )
        
        with pytest.raises(httpx.ConnectError):
            await adapter.generate(
                messages=[{"role": "user", "content": "Hello"}],
                model="qwen2.5-coder:7b"
            )
    
    # Verify force_unhealthy was called
    mock_prober.force_unhealthy.assert_called_once_with(
        backend_id="test-ollama",
        reason="connection_error",
        cooldown_s=30
    )


@pytest.mark.asyncio
async def test_generate_model_not_found_returns_404():
    """Ollama 404 'model not found' → returns dict with error info (no exception)."""
    # Mock Ollama 404 response
    mock_response = MagicMock()
    mock_response.status_code = 404
    mock_response.json.return_value = {
        "error": "model 'invalid:7b' not found"
    }
    
    # Mock httpx.AsyncClient with context manager
    mock_client = AsyncMock()
    mock_client.post.return_value = mock_response
    mock_client.__aenter__.return_value = mock_client
    mock_client.__aexit__.return_value = None
    
    # Mock health prober (should NOT be called for 404)
    mock_prober = MagicMock()
    
    with patch("httpx.AsyncClient", return_value=mock_client):
        adapter = OllamaAdapter(
            backend_id="test-ollama",
            base_url="http://localhost:11434",
            health_prober=mock_prober
        )
        
        result = await adapter.generate(
            messages=[{"role": "user", "content": "Hello"}],
            model="invalid:7b"
        )
    
    # Verify error response (not exception!)
    assert result["status"] == "error"
    assert result["code"] == "MODEL_NOT_FOUND"
    assert "invalid:7b" in result["error"]
    
    # Verify health prober NOT called (404 is not a backend health issue)
    mock_prober.force_unhealthy.assert_not_called()
