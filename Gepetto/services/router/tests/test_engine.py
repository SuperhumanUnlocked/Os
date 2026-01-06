"""
Engine Selection Logic Tests

Tests the engine selection logic including fallback chains, circular detection,
and health-based routing.

Author: Claude (Gepetto Router vNext Sprint 2)
Created: 2026-01-06
Phase: 2.8
Sprint: 2
"""

import pytest
from unittest.mock import MagicMock, AsyncMock
from dataclasses import dataclass
from datetime import datetime, UTC

from Gepetto.services.router.core.engine import (
    EngineSelector,
    EngineNotFoundError,
    BackendUnhealthyError,
)
from Gepetto.services.router.core.health import HealthProbe


# ============================================================================
# Test Fixtures
# ============================================================================


@dataclass
class MockBackend:
    """Mock backend config."""
    id: str
    base_url: str


@dataclass
class MockEngine:
    """Mock engine config."""
    id: str
    backend: str
    model: str
    fallback_engine: str | None = None


def make_health_probe(healthy: bool) -> HealthProbe:
    """Helper to create HealthProbe."""
    return HealthProbe(
        healthy=healthy,
        latency_ms=10 if healthy else None,
        error=None if healthy else "Connection error",
        last_check=datetime.now(UTC),
        checked_via="health_endpoint"
    )


# ============================================================================
# Engine Selection Tests
# ============================================================================


@pytest.mark.asyncio
async def test_select_engine_explicit():
    """Explicit engine ID in request → returns that engine's backend."""
    # Setup
    backends = {
        "spark-ollama": MockBackend(id="spark-ollama", base_url="http://192.168.50.197:11434")
    }
    engines = {
        "local_worker_small": MockEngine(
            id="local_worker_small",
            backend="spark-ollama",
            model="qwen2.5-coder:7b"
        )
    }
    
    # Mock health prober (backend is healthy)
    mock_prober = AsyncMock()
    mock_prober.probe_backend.return_value = make_health_probe(healthy=True)
    
    selector = EngineSelector(
        backends=backends,
        engines=engines,
        default_engine="local_worker_small",
        health_prober=mock_prober
    )
    
    # Execute
    result = await selector.select_engine(engine_id="local_worker_small")
    
    # Verify
    assert result["engine_id"] == "local_worker_small"
    assert result["backend_id"] == "spark-ollama"
    assert result["backend_url"] == "http://192.168.50.197:11434"
    assert result["model"] == "qwen2.5-coder:7b"
    assert result["fallback_used"] is False


@pytest.mark.asyncio
async def test_select_engine_uses_default():
    """No engine ID in request → uses default_engine."""
    # Setup
    backends = {
        "spark-ollama": MockBackend(id="spark-ollama", base_url="http://192.168.50.197:11434")
    }
    engines = {
        "local_worker_small": MockEngine(
            id="local_worker_small",
            backend="spark-ollama",
            model="qwen2.5-coder:7b"
        )
    }
    
    mock_prober = AsyncMock()
    mock_prober.probe_backend.return_value = make_health_probe(healthy=True)
    
    selector = EngineSelector(
        backends=backends,
        engines=engines,
        default_engine="local_worker_small",
        health_prober=mock_prober
    )
    
    # Execute (no engine_id provided)
    result = await selector.select_engine(engine_id=None)
    
    # Verify default was used
    assert result["engine_id"] == "local_worker_small"
    assert result["backend_id"] == "spark-ollama"


@pytest.mark.asyncio
async def test_select_engine_unknown_raises():
    """Unknown engine ID → raises EngineNotFoundError."""
    # Setup
    backends = {}
    engines = {}
    mock_prober = AsyncMock()
    
    selector = EngineSelector(
        backends=backends,
        engines=engines,
        default_engine="default",
        health_prober=mock_prober
    )
    
    # Execute + Verify
    with pytest.raises(EngineNotFoundError, match="Engine 'unknown_engine' not found"):
        await selector.select_engine(engine_id="unknown_engine")


@pytest.mark.asyncio
async def test_fallback_to_secondary_when_primary_unhealthy():
    """Primary backend unhealthy → fallback to fallback_engine."""
    # Setup
    backends = {
        "spark-ollama": MockBackend(id="spark-ollama", base_url="http://spark:11434"),
        "windows-ollama": MockBackend(id="windows-ollama", base_url="http://localhost:11434")
    }
    engines = {
        "primary": MockEngine(
            id="primary",
            backend="spark-ollama",
            model="qwen2.5-coder:32b",
            fallback_engine="secondary"
        ),
        "secondary": MockEngine(
            id="secondary",
            backend="windows-ollama",
            model="qwen2.5-coder:7b"
        )
    }
    
    # Mock health prober: spark unhealthy, windows healthy
    mock_prober = AsyncMock()
    async def mock_probe(backend_id, base_url, health_endpoint):
        if backend_id == "spark-ollama":
            return make_health_probe(healthy=False)
        else:
            return make_health_probe(healthy=True)
    mock_prober.probe_backend.side_effect = mock_probe
    
    selector = EngineSelector(
        backends=backends,
        engines=engines,
        default_engine="primary",
        health_prober=mock_prober
    )
    
    # Execute
    result = await selector.select_engine(engine_id="primary")
    
    # Verify fallback was used
    assert result["engine_id"] == "secondary"
    assert result["backend_id"] == "windows-ollama"
    assert result["fallback_used"] is True
    assert result["original_engine"] == "primary"


@pytest.mark.asyncio
async def test_fallback_chain_max_3_levels():
    """Fallback chain respects max 3 levels (A→B→C→D stops at D)."""
    # Setup
    backends = {
        f"backend-{i}": MockBackend(id=f"backend-{i}", base_url=f"http://b{i}:11434")
        for i in range(5)
    }
    engines = {
        "engine-1": MockEngine(id="engine-1", backend="backend-1", model="m1", fallback_engine="engine-2"),
        "engine-2": MockEngine(id="engine-2", backend="backend-2", model="m2", fallback_engine="engine-3"),
        "engine-3": MockEngine(id="engine-3", backend="backend-3", model="m3", fallback_engine="engine-4"),
        "engine-4": MockEngine(id="engine-4", backend="backend-4", model="m4"),
    }
    
    # Mock health prober: first 3 unhealthy, 4th healthy
    mock_prober = AsyncMock()
    async def mock_probe(backend_id, base_url, health_endpoint):
        if backend_id in ["backend-1", "backend-2", "backend-3"]:
            return make_health_probe(healthy=False)
        return make_health_probe(healthy=True)
    mock_prober.probe_backend.side_effect = mock_probe
    
    selector = EngineSelector(
        backends=backends,
        engines=engines,
        default_engine="engine-1",
        health_prober=mock_prober
    )
    
    # Execute
    result = await selector.select_engine(engine_id="engine-1")
    
    # Verify: stopped at engine-4 (3 fallback levels: 1→2, 2→3, 3→4)
    assert result["engine_id"] == "engine-4"
    assert result["backend_id"] == "backend-4"


@pytest.mark.asyncio
async def test_circular_fallback_detection():
    """Circular fallback (A→B→A) → raises BackendUnhealthyError."""
    # Setup
    backends = {
        "backend-a": MockBackend(id="backend-a", base_url="http://a:11434"),
        "backend-b": MockBackend(id="backend-b", base_url="http://b:11434")
    }
    engines = {
        "engine-a": MockEngine(id="engine-a", backend="backend-a", model="m1", fallback_engine="engine-b"),
        "engine-b": MockEngine(id="engine-b", backend="backend-b", model="m2", fallback_engine="engine-a"),
    }
    
    # Mock health prober: all unhealthy
    mock_prober = AsyncMock()
    mock_prober.probe_backend.return_value = make_health_probe(healthy=False)
    
    selector = EngineSelector(
        backends=backends,
        engines=engines,
        default_engine="engine-a",
        health_prober=mock_prober
    )
    
    # Execute + Verify
    with pytest.raises(BackendUnhealthyError, match="Circular fallback detected"):
        await selector.select_engine(engine_id="engine-a")


@pytest.mark.asyncio
async def test_no_fallback_when_all_unhealthy():
    """All backends unhealthy + no more fallbacks → raises BackendUnhealthyError."""
    # Setup
    backends = {
        "backend-1": MockBackend(id="backend-1", base_url="http://b1:11434")
    }
    engines = {
        "engine-1": MockEngine(id="engine-1", backend="backend-1", model="m1")
    }
    
    # Mock health prober: backend unhealthy
    mock_prober = AsyncMock()
    mock_prober.probe_backend.return_value = make_health_probe(healthy=False)
    
    selector = EngineSelector(
        backends=backends,
        engines=engines,
        default_engine="engine-1",
        health_prober=mock_prober
    )
    
    # Execute + Verify
    with pytest.raises(BackendUnhealthyError, match="Backend 'backend-1' is unhealthy"):
        await selector.select_engine(engine_id="engine-1")


@pytest.mark.asyncio
async def test_select_engine_returns_complete_info():
    """Verify select_engine returns all required fields."""
    # Setup
    backends = {
        "test-backend": MockBackend(id="test-backend", base_url="http://test:11434")
    }
    engines = {
        "test-engine": MockEngine(
            id="test-engine",
            backend="test-backend",
            model="test-model:7b"
        )
    }
    
    mock_prober = AsyncMock()
    mock_prober.probe_backend.return_value = make_health_probe(healthy=True)
    
    selector = EngineSelector(
        backends=backends,
        engines=engines,
        default_engine="test-engine",
        health_prober=mock_prober
    )
    
    # Execute
    result = await selector.select_engine(engine_id="test-engine")
    
    # Verify all required fields present
    assert "engine_id" in result
    assert "backend_id" in result
    assert "backend_url" in result
    assert "model" in result
    assert "fallback_used" in result
    
    # Verify values
    assert result["engine_id"] == "test-engine"
    assert result["backend_id"] == "test-backend"
    assert result["backend_url"] == "http://test:11434"
    assert result["model"] == "test-model:7b"
    assert result["fallback_used"] is False
