"""
---
Header_Standard: "V1.4"
Title: "Claude Client Unit Tests"
DocType: "Test"
System: "Gepetto"
Component: "Gepetto.Security.Gateway.ClaudeClientTest"
FilePath: "Gepetto/System/gateway/tests/test_external_claude.py"
Layer: "Validation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Draft"
Summary: "Unit tests for Claude adapter: success case, error mapping (401/429/400/500/timeout/network), retry logic. All mocked, no live API calls."
DocID: ""
Visibility: "Visible"
Calls: ["Gepetto.Security.Gateway.ClaudeClient"]
DependsOn: ["pip:pytest@8.3.4", "pip:pytest-asyncio@0.24.0", "pip:httpx@0.27.0"]
---
"""

"""
Purpose: Unit tests for Claude/Anthropic client adapter
Run: pytest Gepetto/System/gateway/tests/test_external_claude.py -v
Dependencies: pytest, pytest-asyncio, httpx (for mocking)
Test coverage: Success, auth errors (401/403), rate limit (429), bad request (400/404/413/422),
               upstream errors (500+), timeout, network errors
"""

import pytest
from unittest.mock import AsyncMock, patch, MagicMock
import httpx

from Gepetto.System.gateway.adapters.claude_client import ClaudeClient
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
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-12345")
    monkeypatch.setenv("UPSTREAM_TIMEOUT_S", "30")
    monkeypatch.setenv("EXTERNAL_RETRY_DELAYS_MS", "100,200,300")


@pytest.fixture
def client(mock_env):
    """Create Claude client with mocked ENV."""
    return ClaudeClient()


# ============================================================================
# Test 1: Successful Generation with Token Mapping
# ============================================================================

@pytest.mark.asyncio
async def test_claude_generate_success(client):
    """Test successful Claude generation with Anthropic token field mapping."""
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "content": [
            {
                "type": "text",
                "text": "Hello! How can I assist you today?"
            }
        ],
        "model": "claude-3-5-sonnet-20240620",
        "usage": {
            "input_tokens": 10,
            "output_tokens": 20
        }
    }
    
    with patch.object(client._http_client, "post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = mock_response
        
        response = await client.generate(
            prompt="Hello",
            model="claude-3-5-sonnet-20240620",
            max_tokens=512,
            temperature=0.7
        )
        
        assert response.text == "Hello! How can I assist you today?"
        assert response.model == "claude-3-5-sonnet-20240620"
        assert response.prompt_tokens == 10
        assert response.completion_tokens == 20
        assert response.total_tokens == 30  # input + output
        assert response.raw is not None


# ============================================================================
# Test 2: Authentication Error (401)
# ============================================================================

@pytest.mark.asyncio
async def test_claude_auth_error_401(client):
    """Test that 401 status maps to ExternalAuthError."""
    mock_response = MagicMock()
    mock_response.status_code = 401
    mock_response.text = "Unauthorized"
    
    with patch.object(client._http_client, "post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = mock_response
        
        with pytest.raises(ExternalAuthError) as exc_info:
            await client.generate(
                prompt="Test",
                model="claude-3-5-sonnet-20240620",
                max_tokens=100,
                temperature=0.7
            )
        
        assert "401" in str(exc_info.value)


# ============================================================================
# Test 3: Authentication Error (403)
# ============================================================================

@pytest.mark.asyncio
async def test_claude_auth_error_403(client):
    """Test that 403 status maps to ExternalAuthError."""
    mock_response = MagicMock()
    mock_response.status_code = 403
    mock_response.text = "Forbidden"
    
    with patch.object(client._http_client, "post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = mock_response
        
        with pytest.raises(ExternalAuthError) as exc_info:
            await client.generate(
                prompt="Test",
                model="claude-3-5-sonnet-20240620",
                max_tokens=100,
                temperature=0.7
            )
        
        assert "403" in str(exc_info.value)


# ============================================================================
# Test 4: Rate Limit Error (429)
# ============================================================================

@pytest.mark.asyncio
async def test_claude_rate_limit(client):
    """Test that 429 status maps to ExternalRateLimitError."""
    mock_response = MagicMock()
    mock_response.status_code = 429
    mock_response.text = "Rate limit exceeded"
    
    with patch.object(client._http_client, "post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = mock_response
        
        with pytest.raises(ExternalRateLimitError) as exc_info:
            await client.generate(
                prompt="Test",
                model="claude-3-5-sonnet-20240620",
                max_tokens=100,
                temperature=0.7
            )
        
        assert "429" in str(exc_info.value)


# ============================================================================
# Test 5: Bad Request Errors (400, 404, 413, 422)
# ============================================================================

@pytest.mark.asyncio
async def test_claude_bad_request_400(client):
    """Test that 400 status maps to ExternalBadRequestError."""
    mock_response = MagicMock()
    mock_response.status_code = 400
    mock_response.text = "Bad request"
    
    with patch.object(client._http_client, "post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = mock_response
        
        with pytest.raises(ExternalBadRequestError) as exc_info:
            await client.generate(
                prompt="Test",
                model="claude-3-5-sonnet-20240620",
                max_tokens=100,
                temperature=0.7
            )
        
        assert "400" in str(exc_info.value)


@pytest.mark.asyncio
async def test_claude_bad_request_422(client):
    """Test that 422 status maps to ExternalBadRequestError."""
    mock_response = MagicMock()
    mock_response.status_code = 422
    mock_response.text = "Unprocessable entity"
    
    with patch.object(client._http_client, "post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = mock_response
        
        with pytest.raises(ExternalBadRequestError) as exc_info:
            await client.generate(
                prompt="Test",
                model="claude-3-5-sonnet-20240620",
                max_tokens=100,
                temperature=0.7
            )
        
        assert "422" in str(exc_info.value)


# ============================================================================
# Test 6: Upstream Errors (500, 502, 503)
# ============================================================================

@pytest.mark.asyncio
async def test_claude_upstream_error_500(client):
    """Test that 500 status maps to ExternalUpstreamError."""
    mock_response = MagicMock()
    mock_response.status_code = 500
    mock_response.text = "Internal server error"
    
    with patch.object(client._http_client, "post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = mock_response
        
        with pytest.raises(ExternalUpstreamError) as exc_info:
            await client.generate(
                prompt="Test",
                model="claude-3-5-sonnet-20240620",
                max_tokens=100,
                temperature=0.7
            )
        
        assert "500" in str(exc_info.value)


@pytest.mark.asyncio
async def test_claude_upstream_error_503(client):
    """Test that 503 status maps to ExternalUpstreamError."""
    mock_response = MagicMock()
    mock_response.status_code = 503
    mock_response.text = "Service unavailable"
    
    with patch.object(client._http_client, "post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = mock_response
        
        with pytest.raises(ExternalUpstreamError) as exc_info:
            await client.generate(
                prompt="Test",
                model="claude-3-5-sonnet-20240620",
                max_tokens=100,
                temperature=0.7
            )
        
        assert "503" in str(exc_info.value)


# ============================================================================
# Test 7: Timeout Error
# ============================================================================

@pytest.mark.asyncio
async def test_claude_timeout(client):
    """Test that httpx timeout maps to ExternalTimeoutError."""
    with patch.object(client._http_client, "post", new_callable=AsyncMock) as mock_post:
        mock_post.side_effect = httpx.TimeoutException("Request timeout")
        
        with pytest.raises(ExternalTimeoutError) as exc_info:
            await client.generate(
                prompt="Test",
                model="claude-3-5-sonnet-20240620",
                max_tokens=100,
                temperature=0.7
            )
        
        assert "timeout" in str(exc_info.value).lower()


# ============================================================================
# Test 8: Network Error
# ============================================================================

@pytest.mark.asyncio
async def test_claude_network_error(client):
    """Test that network errors (DNS, connection refused) map to ExternalUpstreamError."""
    with patch.object(client._http_client, "post", new_callable=AsyncMock) as mock_post:
        mock_post.side_effect = httpx.ConnectError("Connection refused")
        
        with pytest.raises(ExternalUpstreamError) as exc_info:
            await client.generate(
                prompt="Test",
                model="claude-3-5-sonnet-20240620",
                max_tokens=100,
                temperature=0.7
            )
        
        assert "network error" in str(exc_info.value).lower()


# ============================================================================
# Test 9: Empty Response Handling
# ============================================================================

@pytest.mark.asyncio
async def test_claude_empty_response(client):
    """Test that empty content array raises ExternalUpstreamError."""
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "content": [],  # Empty content
        "model": "claude-3-5-sonnet-20240620",
        "usage": {"input_tokens": 10, "output_tokens": 0}
    }
    
    with patch.object(client._http_client, "post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = mock_response
        
        with pytest.raises(ExternalUpstreamError) as exc_info:
            await client.generate(
                prompt="Test",
                model="claude-3-5-sonnet-20240620",
                max_tokens=100,
                temperature=0.7
            )
        
        assert "empty response" in str(exc_info.value).lower()


# ============================================================================
# Test 10: Token Mapping Edge Cases
# ============================================================================

@pytest.mark.asyncio
async def test_claude_missing_usage_fields(client):
    """Test graceful handling of missing usage fields."""
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "content": [{"type": "text", "text": "Response text"}],
        "model": "claude-3-5-sonnet-20240620",
        "usage": {}  # Missing input_tokens/output_tokens
    }
    
    with patch.object(client._http_client, "post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = mock_response
        
        response = await client.generate(
            prompt="Test",
            model="claude-3-5-sonnet-20240620",
            max_tokens=100,
            temperature=0.7
        )
        
        # Should default to 0 for missing fields
        assert response.prompt_tokens == 0
        assert response.completion_tokens == 0
        assert response.total_tokens == 0
        assert response.text == "Response text"
