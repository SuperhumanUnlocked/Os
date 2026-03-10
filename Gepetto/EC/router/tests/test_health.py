"""
---
Header_Standard: "V1.4"
Title: "Router Health Probe Tests"
DocType: "Code"
CodeType: "Tests"
System: "Gepetto"
Component: "Gepetto.Services.Router.Tests"
FilePath: "Gepetto/services/router/tests/test_health.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Draft"
Summary: >
  Unit tests for health probe system. Tests HTTP probing, timeout/retry logic,
  cache TTL, and error handling. All tests are async (pytest.mark.asyncio).
DocID: "d4e5f67890abcdef1234567890a1b3c4"
Visibility: "Visible"
Calls: []
DependsOn:
  - "Gepetto.Services.Router.Core.Health"
  - "pip:pytest@8.0.0"
  - "pip:pytest-asyncio@0.23.0"
  - "pip:httpx@0.27.0"
---
"""

import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from datetime import datetime, timedelta, UTC
import httpx

from Gepetto.services.router.core.health import HealthProber, HealthProbe


@pytest.mark.asyncio
async def test_probe_returns_healthy_on_http_200():
    """Backend returns 200 → healthy=True, latency measured."""
    prober = HealthProber(cache_ttl_s=30, http_timeout_s=5, retry_backoff_s=2)
    
    with patch('httpx.AsyncClient') as mock_client_class:
        # Mock AsyncClient context manager
        mock_client = AsyncMock()
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_client.get = AsyncMock(return_value=mock_response)
        mock_client_class.return_value.__aenter__.return_value = mock_client
        
        result = await prober.probe_backend("test-backend", "http://localhost:11434", "/api/tags")
        
        assert result.healthy is True
        assert result.latency_ms is not None
        assert result.latency_ms >= 0  # Mock can be 0ms (no real network latency)
        assert result.error is None
        assert result.checked_via == "health_endpoint"
        assert mock_client.get.call_count == 1  # No retry on success


@pytest.mark.asyncio
async def test_probe_returns_unhealthy_on_timeout_with_retry():
    """Backend timeout → healthy=False, error set, 1 retry."""
    prober = HealthProber(cache_ttl_s=30, http_timeout_s=5, retry_backoff_s=2)
    
    with patch('httpx.AsyncClient') as mock_client_class:
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(side_effect=httpx.TimeoutException("Timeout"))
        mock_client_class.return_value.__aenter__.return_value = mock_client
        
        result = await prober.probe_backend("test-backend", "http://localhost:11434", "/api/tags")
        
        assert result.healthy is False
        assert result.latency_ms is None
        assert "timeout" in result.error.lower()
        assert result.checked_via == "health_endpoint"
        assert mock_client.get.call_count == 2  # Initial + 1 retry


@pytest.mark.asyncio
async def test_probe_returns_unhealthy_on_connection_error_with_retry():
    """Connection refused → healthy=False, 1 retry."""
    prober = HealthProber(cache_ttl_s=30, http_timeout_s=5, retry_backoff_s=2)
    
    with patch('httpx.AsyncClient') as mock_client_class:
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(side_effect=httpx.ConnectError("Connection refused"))
        mock_client_class.return_value.__aenter__.return_value = mock_client
        
        result = await prober.probe_backend("test-backend", "http://localhost:11434", "/api/tags")
        
        assert result.healthy is False
        assert result.latency_ms is None
        assert "connection" in result.error.lower() or "refused" in result.error.lower()
        assert result.checked_via == "health_endpoint"
        assert mock_client.get.call_count == 2  # Initial + 1 retry


@pytest.mark.asyncio
async def test_probe_no_retry_on_http_4xx():
    """Backend returns 404 → unhealthy, NO retry."""
    prober = HealthProber(cache_ttl_s=30, http_timeout_s=5, retry_backoff_s=2)
    
    with patch('httpx.AsyncClient') as mock_client_class:
        mock_client = AsyncMock()
        mock_response = MagicMock()
        mock_response.status_code = 404
        mock_client.get = AsyncMock(return_value=mock_response)
        mock_client_class.return_value.__aenter__.return_value = mock_client
        
        result = await prober.probe_backend("test-backend", "http://localhost:11434", "/api/tags")
        
        assert result.healthy is False
        assert "404" in result.error
        assert result.checked_via == "health_endpoint"
        assert mock_client.get.call_count == 1  # No retry on HTTP error


@pytest.mark.asyncio
async def test_probe_no_retry_on_http_5xx():
    """Backend returns 500 → unhealthy, NO retry."""
    prober = HealthProber(cache_ttl_s=30, http_timeout_s=5, retry_backoff_s=2)
    
    with patch('httpx.AsyncClient') as mock_client_class:
        mock_client = AsyncMock()
        mock_response = MagicMock()
        mock_response.status_code = 500
        mock_client.get = AsyncMock(return_value=mock_response)
        mock_client_class.return_value.__aenter__.return_value = mock_client
        
        result = await prober.probe_backend("test-backend", "http://localhost:11434", "/api/tags")
        
        assert result.healthy is False
        assert "500" in result.error
        assert result.checked_via == "health_endpoint"
        assert mock_client.get.call_count == 1  # No retry on HTTP error


@pytest.mark.asyncio
async def test_probe_cache_ttl():
    """Second probe within TTL uses cached result."""
    prober = HealthProber(cache_ttl_s=30, http_timeout_s=5, retry_backoff_s=2)
    
    with patch('httpx.AsyncClient') as mock_client_class:
        mock_client = AsyncMock()
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_client.get = AsyncMock(return_value=mock_response)
        mock_client_class.return_value.__aenter__.return_value = mock_client
        
        # First probe
        result1 = await prober.probe_backend("test-backend", "http://localhost:11434", "/api/tags")
        assert result1.healthy is True
        assert mock_client.get.call_count == 1
        
        # Second probe immediately (within TTL) - should use cache
        result2 = await prober.probe_backend("test-backend", "http://localhost:11434", "/api/tags")
        assert result2.healthy is True
        assert mock_client.get.call_count == 1  # No additional HTTP call
        
        # Verify results are same (cached)
        assert result1.last_check == result2.last_check


@pytest.mark.asyncio
async def test_probe_cache_expires_after_ttl():
    """Probe after TTL makes new HTTP call."""
    prober = HealthProber(cache_ttl_s=1, http_timeout_s=5, retry_backoff_s=2)  # Short TTL for test
    
    with patch('httpx.AsyncClient') as mock_client_class:
        mock_client = AsyncMock()
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_client.get = AsyncMock(return_value=mock_response)
        mock_client_class.return_value.__aenter__.return_value = mock_client
        
        # First probe
        result1 = await prober.probe_backend("test-backend", "http://localhost:11434", "/api/tags")
        assert mock_client.get.call_count == 1
        
        # Manually expire cache by modifying timestamp
        prober._cache["test-backend"].last_check = datetime.now(UTC) - timedelta(seconds=2)
        
        # Second probe after TTL - should make new HTTP call
        result2 = await prober.probe_backend("test-backend", "http://localhost:11434", "/api/tags")
        assert mock_client.get.call_count == 2  # New HTTP call made


@pytest.mark.asyncio
async def test_checked_via_field():
    """Probe result includes checked_via='health_endpoint'."""
    prober = HealthProber(cache_ttl_s=30, http_timeout_s=5, retry_backoff_s=2)
    
    with patch('httpx.AsyncClient') as mock_client_class:
        mock_client = AsyncMock()
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_client.get = AsyncMock(return_value=mock_response)
        mock_client_class.return_value.__aenter__.return_value = mock_client
        
        result = await prober.probe_backend("test-backend", "http://localhost:11434", "/api/tags")
        
        assert result.checked_via == "health_endpoint"
