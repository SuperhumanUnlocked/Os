"""
---
Header_Standard: "V1.4"
Title: "ChatGPT Client Unit Tests"
DocType: "Test"
System: "Gepetto"
Component: "Gepetto.Security.Gateway.ChatGPTClientTest"
FilePath: "Gepetto/System/gateway/tests/test_external_chatgpt.py"
Layer: "Validation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: "Unit tests for ChatGPT adapter: success case, error mapping (401/429/400/500/timeout/network), retry logic. All mocked, no live API calls."
DocID: "c3f5e0c4d6b78f9012abcdef3456789012abcdef3456789012abcdef34567890"
Visibility: "Visible"
Calls: ["Gepetto.Security.Gateway.ChatGPTClient"]
DependsOn: ["pip:pytest@8.3.4", "pip:pytest-asyncio@0.24.0", "pip:httpx@0.27.0"]
---
"""

"""
Purpose: Unit tests for ChatGPT client adapter
Run: pytest Gepetto/System/gateway/tests/test_external_chatgpt.py -v
Dependencies: pytest, pytest-asyncio, httpx (for mocking)
Test coverage: Success, auth errors (401/403), rate limit (429), bad request (400/404/413),
               upstream errors (500+), timeout, network errors
"""

import pytest
from unittest.mock import AsyncMock, patch, MagicMock
import httpx

from Gepetto.System.gateway.adapters.chatgpt_client import ChatGPTClient
from Gepetto.System.gateway.adapters.external_base import (
    ExternalAuthError,
    ExternalRateLimitError,
    ExternalBadRequestError,
    ExternalUpstreamError,
    ExternalTimeoutError,
    ExternalUnknownError,
)


@pytest.fixture
def mock_env(monkeypatch):
    """Mock environment variables for testing."""
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-12345")
    monkeypatch.setenv("UPSTREAM_TIMEOUT_S", "30")
    monkeypatch.setenv("EXTERNAL_RETRY_DELAYS_MS", "100,200,300")


@pytest.fixture
def client(mock_env):
    """Create ChatGPT client with mocked ENV."""
    return ChatGPTClient()


# ============================================================================
# Test 1: Successful Generation
# ============================================================================

@pytest.mark.asyncio
async def test_chatgpt_success(client):
    """Test successful ChatGPT generation with token extraction."""
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": "Hello, how can I help you today?"
                }
            }
        ],
        "usage": {
            "prompt_tokens": 10,
            "completion_tokens": 15,
            "total_tokens": 25
        },
        "model": "gpt-4.1-mini"
    }
    
    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = mock_response
        
        response = await client.generate(
            prompt="Hello",
            model="gpt-4.1-mini",
            max_tokens=512,
            temperature=0.7,
            timeout_s=30.0
        )
        
        assert response.text == "Hello, how can I help you today?"
        assert response.model == "gpt-4.1-mini"
        assert response.prompt_tokens == 10
        assert response.completion_tokens == 15
        assert response.total_tokens == 25
        assert response.raw is not None


# ============================================================================
# Test 2: Authentication Error (401)
# ============================================================================

@pytest.mark.asyncio
async def test_chatgpt_auth_error_401(client):
    """Test that 401 status maps to ExternalAuthError."""
    mock_response = MagicMock()
    mock_response.status_code = 401
    
    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.side_effect = httpx.HTTPStatusError(
            "Unauthorized",
            request=MagicMock(),
            response=mock_response
        )
        
        with pytest.raises(ExternalAuthError) as exc_info:
            await client.generate(
                prompt="Test",
                model="gpt-4.1-mini",
                max_tokens=100,
                temperature=0.7,
                timeout_s=30.0
            )
        
        assert "401" in str(exc_info.value)


# ============================================================================
# Test 3: Authentication Error (403)
# ============================================================================

@pytest.mark.asyncio
async def test_chatgpt_auth_error_403(client):
    """Test that 403 status maps to ExternalAuthError."""
    mock_response = MagicMock()
    mock_response.status_code = 403
    
    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.side_effect = httpx.HTTPStatusError(
            "Forbidden",
            request=MagicMock(),
            response=mock_response
        )
        
        with pytest.raises(ExternalAuthError) as exc_info:
            await client.generate(
                prompt="Test",
                model="gpt-4.1-mini",
                max_tokens=100,
                temperature=0.7,
                timeout_s=30.0
            )
        
        assert "403" in str(exc_info.value)


# ============================================================================
# Test 4: Rate Limit Error (429)
# ============================================================================

@pytest.mark.asyncio
async def test_chatgpt_rate_limit(client):
    """Test that 429 status maps to ExternalRateLimitError."""
    mock_response = MagicMock()
    mock_response.status_code = 429
    
    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.side_effect = httpx.HTTPStatusError(
            "Rate limit exceeded",
            request=MagicMock(),
            response=mock_response
        )
        
        with pytest.raises(ExternalRateLimitError) as exc_info:
            await client.generate(
                prompt="Test",
                model="gpt-4.1-mini",
                max_tokens=100,
                temperature=0.7,
                timeout_s=30.0
            )
        
        assert "429" in str(exc_info.value)


# ============================================================================
# Test 5: Bad Request Errors (400, 404, 413)
# ============================================================================

@pytest.mark.asyncio
@pytest.mark.parametrize("status_code", [400, 404, 413])
async def test_chatgpt_bad_request(client, status_code):
    """Test that 400/404/413 statuses map to ExternalBadRequestError."""
    mock_response = MagicMock()
    mock_response.status_code = status_code
    
    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.side_effect = httpx.HTTPStatusError(
            f"Bad request {status_code}",
            request=MagicMock(),
            response=mock_response
        )
        
        with pytest.raises(ExternalBadRequestError) as exc_info:
            await client.generate(
                prompt="Test",
                model="gpt-4.1-mini",
                max_tokens=100,
                temperature=0.7,
                timeout_s=30.0
            )
        
        assert str(status_code) in str(exc_info.value)


# ============================================================================
# Test 6: Upstream Errors (500, 502, 503)
# ============================================================================

@pytest.mark.asyncio
@pytest.mark.parametrize("status_code", [500, 502, 503])
async def test_chatgpt_upstream_error(client, status_code):
    """Test that 500+ statuses map to ExternalUpstreamError."""
    mock_response = MagicMock()
    mock_response.status_code = status_code
    
    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.side_effect = httpx.HTTPStatusError(
            f"Server error {status_code}",
            request=MagicMock(),
            response=mock_response
        )
        
        with pytest.raises(ExternalUpstreamError) as exc_info:
            await client.generate(
                prompt="Test",
                model="gpt-4.1-mini",
                max_tokens=100,
                temperature=0.7,
                timeout_s=30.0
            )
        
        assert str(status_code) in str(exc_info.value)


# ============================================================================
# Test 7: Timeout Error
# ============================================================================

@pytest.mark.asyncio
async def test_chatgpt_timeout(client):
    """Test that timeout maps to ExternalTimeoutError."""
    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.side_effect = httpx.TimeoutException("Request timeout")
        
        with pytest.raises(ExternalTimeoutError) as exc_info:
            await client.generate(
                prompt="Test",
                model="gpt-4.1-mini",
                max_tokens=100,
                temperature=0.7,
                timeout_s=30.0
            )
        
        assert "timeout" in str(exc_info.value).lower()


# ============================================================================
# Test 8: Network Error
# ============================================================================

@pytest.mark.asyncio
async def test_chatgpt_network_error(client):
    """Test that network errors map to ExternalUpstreamError."""
    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.side_effect = httpx.NetworkError("Connection failed")
        
        with pytest.raises(ExternalUpstreamError) as exc_info:
            await client.generate(
                prompt="Test",
                model="gpt-4.1-mini",
                max_tokens=100,
                temperature=0.7,
                timeout_s=30.0
            )
        
        assert "network" in str(exc_info.value).lower()


# ============================================================================
# Test 9: Retry Logic (Upstream Error with Retry)
# ============================================================================

@pytest.mark.asyncio
async def test_chatgpt_retry_success_on_second_attempt(client):
    """Test that retry logic succeeds on second attempt after upstream error."""
    mock_response_fail = MagicMock()
    mock_response_fail.status_code = 503
    
    mock_response_success = MagicMock()
    mock_response_success.status_code = 200
    mock_response_success.json.return_value = {
        "choices": [{"message": {"content": "Success after retry"}}],
        "usage": {"prompt_tokens": 5, "completion_tokens": 10, "total_tokens": 15},
        "model": "gpt-4.1-mini"
    }
    
    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        # First call fails with 503, second succeeds
        mock_post.side_effect = [
            httpx.HTTPStatusError("Service unavailable", request=MagicMock(), response=mock_response_fail),
            mock_response_success
        ]
        
        response = await client.generate(
            prompt="Test retry",
            model="gpt-4.1-mini",
            max_tokens=100,
            temperature=0.7,
            timeout_s=30.0
        )
        
        assert response.text == "Success after retry"
        assert mock_post.call_count == 2  # Verify retry happened


# ============================================================================
# Test 10: Retry Exhaustion (All Retries Fail)
# ============================================================================

@pytest.mark.asyncio
async def test_chatgpt_retry_exhaustion(client):
    """Test that all retry attempts exhausted raises final error."""
    mock_response = MagicMock()
    mock_response.status_code = 503
    
    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        # All calls fail with 503
        mock_post.side_effect = httpx.HTTPStatusError(
            "Service unavailable",
            request=MagicMock(),
            response=mock_response
        )
        
        with pytest.raises(ExternalUpstreamError):
            await client.generate(
                prompt="Test",
                model="gpt-4.1-mini",
                max_tokens=100,
                temperature=0.7,
                timeout_s=30.0
            )
        
        # Client configured with 3 retry delays: [100, 200, 300]
        # So should attempt 3 times total
        assert mock_post.call_count == 3
