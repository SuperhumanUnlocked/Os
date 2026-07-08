"""
---
Header_Standard: "V1.4"
Title: "Router Health Probe Tests"
DocType: "Code"
CodeType: "Tests"
System: "Gepetto"
Component: "Gepetto.EC.Router.Tests"
FilePath: "Gepetto/EC/router/tests/test_health.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Stable"
Status: "Active"
Summary: >
  Unit tests for health probe system. Tests HTTP probing, timeout/retry logic,
  cache TTL, and error handling. All tests are async (pytest.mark.asyncio).
DocID: "d4e5f67890abcdef1234567890a1b3c4"
Visibility: "Visible"
Calls: []
DependsOn:
  - "Gepetto.EC.Router.Core.Health"
  - "pip:pytest@8.0.0"
  - "pip:pytest-asyncio@0.23.0"
  - "pip:httpx@0.27.0"
---
"""

import asyncio
import logging
import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from datetime import datetime, timedelta, UTC
import httpx

from Gepetto.EC.router.core.health import HealthProber, HealthProbe
from Gepetto.EC.router.api.routes import get_health
from Gepetto.EC.router.config.schema import BackendConfig
from Gepetto.EC.registry.ollama_desired_state_store import OllamaDesiredStateStore
from Gepetto.EC.registry.store import RegistryStore
from Gepetto.EC.registry.test_support import apply_registry_migrations

_SERVICE = "Gepetto.EC.router.service"


@pytest.mark.asyncio
async def test_probe_returns_healthy_on_http_200():
    """Backend returns 200 → healthy=True, latency measured."""
    prober = HealthProber(cache_ttl_s=30, http_timeout_s=5, retry_backoff_s=2)
    
    with patch('httpx.AsyncClient') as mock_client_class:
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
        
        result1 = await prober.probe_backend("test-backend", "http://localhost:11434", "/api/tags")
        assert result1.healthy is True
        assert mock_client.get.call_count == 1

        # Second probe immediately (within TTL) - should use cache
        result2 = await prober.probe_backend("test-backend", "http://localhost:11434", "/api/tags")
        assert result2.healthy is True
        assert mock_client.get.call_count == 1  # No additional HTTP call
        
        # same last_check => cached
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


# =============================================================================
# BL-102 AP-2: lifecycle-aware probe gate (prober level, DB-free)
# =============================================================================


@pytest.mark.asyncio
async def test_gate_desired_stopped_skips_probe(caplog):
    """managed + desired='stopped' -> no probe, benign stopped state, DEBUG only."""
    prober = HealthProber(cache_ttl_s=30, http_timeout_s=5, retry_backoff_s=2)

    with caplog.at_level(logging.DEBUG, logger="Gepetto.EC.router.core.health"):
        with patch("httpx.AsyncClient") as mock_client_class:
            await prober.refresh_backend_health(
                "spark-ollama", "http://localhost:11434", "/api/tags",
                required=True, desired_state="stopped",
            )
            # Skip means NO probe client is ever constructed.
            mock_client_class.assert_not_called()

    probe = prober._cache["spark-ollama"]
    assert probe.stopped is True
    assert probe.healthy is None
    assert prober._consecutive_failures["spark-ollama"] == 0
    # Benign: nothing at WARNING or above.
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


@pytest.mark.asyncio
async def test_gate_desired_running_required_down_errors(caplog):
    """managed + desired='running' + backend down + required -> unhealthy + ERROR."""
    prober = HealthProber(cache_ttl_s=30, http_timeout_s=5, retry_backoff_s=2)

    with caplog.at_level(logging.DEBUG, logger="Gepetto.EC.router.core.health"):
        with patch("httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_client.get = AsyncMock(side_effect=httpx.ConnectError("refused"))
            mock_client_class.return_value.__aenter__.return_value = mock_client

            await prober.refresh_backend_health(
                "spark-ollama", "http://localhost:11434", "/api/tags",
                required=True, desired_state="running",
            )
            assert mock_client.get.call_count == 2  # probed (initial + retry)

    probe = prober._cache["spark-ollama"]
    assert probe.healthy is False
    assert probe.stopped is False
    assert prober._consecutive_failures["spark-ollama"] == 1
    assert [r for r in caplog.records if r.levelno == logging.ERROR]


@pytest.mark.asyncio
async def test_gate_unmanaged_none_probes():
    """desired_state=None (unmanaged) -> probes normally (byte-identical)."""
    prober = HealthProber(cache_ttl_s=30, http_timeout_s=5, retry_backoff_s=2)

    with patch("httpx.AsyncClient") as mock_client_class:
        mock_client = AsyncMock()
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_client.get = AsyncMock(return_value=mock_response)
        mock_client_class.return_value.__aenter__.return_value = mock_client

        await prober.refresh_backend_health(
            "unmanaged", "http://localhost:11434", "/api/tags",
            required=True, desired_state=None,
        )
        assert mock_client.get.call_count == 1

    assert prober._cache["unmanaged"].healthy is True
    assert prober._cache["unmanaged"].stopped is False


@pytest.mark.asyncio
async def test_gate_backoff_reset_on_stopped():
    """A backed-off backend that goes stopped resets to base TTL (re-probes
    promptly once desired flips back to running, not stuck at the 600s cap)."""
    prober = HealthProber(cache_ttl_s=30, http_timeout_s=5, retry_backoff_s=2)
    # Prime a deep backoff (5 failures -> would be capped 600s TTL).
    prober._consecutive_failures["spark-ollama"] = 5
    prober._cache["spark-ollama"] = HealthProbe(
        healthy=False, latency_ms=None, error="down",
        last_check=datetime.now(UTC) - timedelta(seconds=120),
        checked_via="health_endpoint",
    )

    await prober.refresh_backend_health(
        "spark-ollama", "http://localhost:11434", "/api/tags",
        required=True, desired_state="stopped",
    )

    assert prober._consecutive_failures["spark-ollama"] == 0
    # Age the stopped probe past base TTL but well under the old 600s backoff:
    # it must be stale again (would still be fresh under the primed backoff).
    prober._cache["spark-ollama"].last_check = datetime.now(UTC) - timedelta(seconds=31)
    assert prober.is_cache_stale("spark-ollama") is True


# =============================================================================
# BL-102 AP-2: /api/health aggregation + desired-state threading (routes level)
# =============================================================================


def _backend(bid, *, required=True, lifecycle=None, runtime_id=None):
    return BackendConfig(
        id=bid, type="ollama", base_url="http://localhost:11434",
        health_endpoint="/api/tags", required=required,
        lifecycle=lifecycle, runtime_id=runtime_id,
    )


def _fresh_probe(**kw):
    base = dict(
        healthy=None, latency_ms=None, error=None,
        last_check=datetime.now(UTC), checked_via="health_endpoint",
    )
    base.update(kw)
    return HealthProbe(**base)


@pytest.mark.asyncio
async def test_health_aggregate_stopped_when_all_required_stopped():
    """All required backends stopped -> aggregate 'stopped', backend value 'stopped'."""
    prober = HealthProber(cache_ttl_s=30, http_timeout_s=5, retry_backoff_s=2)
    prober._cache["spark-ollama"] = _fresh_probe(stopped=True)  # fresh => no refresh

    config = MagicMock()
    config.backends = [_backend("spark-ollama", required=True,
                                lifecycle="managed", runtime_id="ollama")]
    store = MagicMock()
    store.read_desired_state.return_value = "stopped"

    with patch(f"{_SERVICE}.get_config", return_value=config), \
         patch(f"{_SERVICE}.get_health_prober", return_value=prober), \
         patch(f"{_SERVICE}.get_ollama_desired_state_store", return_value=store):
        result = await get_health()

    assert result.status == "stopped"
    assert result.backends["spark-ollama"] == "stopped"


@pytest.mark.asyncio
async def test_health_stopped_is_downgrade_neutral_with_healthy_peer():
    """One required stopped + one required healthy -> aggregate 'healthy'."""
    prober = HealthProber(cache_ttl_s=30, http_timeout_s=5, retry_backoff_s=2)
    prober._cache["spark-ollama"] = _fresh_probe(stopped=True)
    prober._cache["other"] = _fresh_probe(healthy=True)

    config = MagicMock()
    config.backends = [
        _backend("spark-ollama", required=True, lifecycle="managed", runtime_id="ollama"),
        _backend("other", required=True),
    ]
    store = MagicMock()
    store.read_desired_state.return_value = "stopped"

    with patch(f"{_SERVICE}.get_config", return_value=config), \
         patch(f"{_SERVICE}.get_health_prober", return_value=prober), \
         patch(f"{_SERVICE}.get_ollama_desired_state_store", return_value=store):
        result = await get_health()

    assert result.status == "healthy"
    assert result.backends["spark-ollama"] == "stopped"
    assert result.backends["other"] is True


@pytest.mark.asyncio
async def test_health_threads_desired_running_into_probe():
    """Managed + desired='running' -> refresh scheduled with desired_state='running'."""
    prober = MagicMock()
    prober.get_cached_health.return_value = _fresh_probe(last_check=None, error="np")
    prober.is_cache_stale.return_value = True
    prober.refresh_backend_health = AsyncMock()

    config = MagicMock()
    config.backends = [_backend("spark-ollama", required=True,
                                lifecycle="managed", runtime_id="ollama")]
    store = MagicMock()
    store.read_desired_state.return_value = "running"

    with patch(f"{_SERVICE}.get_config", return_value=config), \
         patch(f"{_SERVICE}.get_health_prober", return_value=prober), \
         patch(f"{_SERVICE}.get_ollama_desired_state_store", return_value=store):
        await get_health()
        await asyncio.sleep(0)  # let the fire-and-forget task settle

    store.read_desired_state.assert_called_once_with("ollama")
    assert prober.refresh_backend_health.call_args.kwargs["desired_state"] == "running"


@pytest.mark.asyncio
async def test_health_absent_row_probes(tmp_path):
    """Absent desired-state row -> accessor yields 'running' -> probe scheduled
    (gate-level pin of the baseline-exclusion decision)."""
    db = tmp_path / "registry.db"
    apply_registry_migrations(db)
    reg = RegistryStore(db)
    try:
        real_store = OllamaDesiredStateStore(reg)  # fresh DB, no row

        prober = MagicMock()
        prober.get_cached_health.return_value = _fresh_probe(last_check=None, error="np")
        prober.is_cache_stale.return_value = True
        prober.refresh_backend_health = AsyncMock()

        config = MagicMock()
        config.backends = [_backend("spark-ollama", required=True,
                                    lifecycle="managed", runtime_id="ollama")]

        with patch(f"{_SERVICE}.get_config", return_value=config), \
             patch(f"{_SERVICE}.get_health_prober", return_value=prober), \
             patch(f"{_SERVICE}.get_ollama_desired_state_store", return_value=real_store):
            await get_health()
            await asyncio.sleep(0)

        assert prober.refresh_backend_health.call_args.kwargs["desired_state"] == "running"
    finally:
        reg.close()


@pytest.mark.asyncio
async def test_health_read_error_probes(tmp_path):
    """Desired-state read error -> accessor yields 'running' -> probe scheduled."""
    db = tmp_path / "registry.db"
    apply_registry_migrations(db)
    reg = RegistryStore(db)
    real_store = OllamaDesiredStateStore(reg)
    reg.close()  # force read error: connection closed underneath the accessor

    prober = MagicMock()
    prober.get_cached_health.return_value = _fresh_probe(last_check=None, error="np")
    prober.is_cache_stale.return_value = True
    prober.refresh_backend_health = AsyncMock()

    config = MagicMock()
    config.backends = [_backend("spark-ollama", required=True,
                                lifecycle="managed", runtime_id="ollama")]

    with patch(f"{_SERVICE}.get_config", return_value=config), \
         patch(f"{_SERVICE}.get_health_prober", return_value=prober), \
         patch(f"{_SERVICE}.get_ollama_desired_state_store", return_value=real_store):
        await get_health()
        await asyncio.sleep(0)

    assert prober.refresh_backend_health.call_args.kwargs["desired_state"] == "running"


@pytest.mark.asyncio
async def test_health_unmanaged_backend_not_gated():
    """Unmanaged synthetic backend -> store not consulted, desired_state=None."""
    prober = MagicMock()
    prober.get_cached_health.return_value = _fresh_probe(last_check=None, error="np")
    prober.is_cache_stale.return_value = True
    prober.refresh_backend_health = AsyncMock()

    config = MagicMock()
    config.backends = [_backend("synthetic-unmanaged", required=True)]  # no lifecycle
    store = MagicMock()

    with patch(f"{_SERVICE}.get_config", return_value=config), \
         patch(f"{_SERVICE}.get_health_prober", return_value=prober), \
         patch(f"{_SERVICE}.get_ollama_desired_state_store", return_value=store):
        await get_health()
        await asyncio.sleep(0)

    store.read_desired_state.assert_not_called()
    assert prober.refresh_backend_health.call_args.kwargs["desired_state"] is None
