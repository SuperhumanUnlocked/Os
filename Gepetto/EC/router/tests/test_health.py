import asyncio
import logging
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import httpx2
import pytest

from Gepetto.EC.registry.ollama_desired_state_store import OllamaDesiredStateStore
from Gepetto.EC.registry.store import RegistryStore
from Gepetto.EC.registry.test_support import apply_registry_migrations
from Gepetto.EC.router.api.routes import get_health
from Gepetto.EC.router.config.schema import BackendConfig
from Gepetto.EC.router.core.health import HealthProbe, HealthProber

_SERVICE = "Gepetto.EC.router.service"


# =============================================================================
# _do_probe retry / HTTP-error semantics (via refresh_backend_health)
# =============================================================================


@pytest.mark.asyncio
async def test_refresh_timeout_retries_and_fails():
    """Timeout → healthy=False, error mentions timeout, 1 retry, checked_via set."""
    prober = HealthProber(cache_ttl_s=30, http_timeout_s=5, retry_backoff_s=2)

    with patch('httpx2.AsyncClient') as mock_client_class:
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(side_effect=httpx2.TimeoutException("Timeout"))
        mock_client_class.return_value.__aenter__.return_value = mock_client

        await prober.refresh_backend_health(
            "test-backend", "http://localhost:11434", "/api/tags",
            required=True, desired_state="running",
        )
        assert mock_client.get.call_count == 2  # Initial + 1 retry

    probe = prober._cache["test-backend"]
    assert probe.healthy is False
    assert probe.latency_ms is None
    assert "timeout" in probe.error.lower()
    assert probe.checked_via == "health_endpoint"


@pytest.mark.asyncio
async def test_refresh_no_retry_on_http_4xx():
    """HTTP 404 → unhealthy, NO retry (backend responded)."""
    prober = HealthProber(cache_ttl_s=30, http_timeout_s=5, retry_backoff_s=2)

    with patch('httpx2.AsyncClient') as mock_client_class:
        mock_client = AsyncMock()
        mock_response = MagicMock()
        mock_response.status_code = 404
        mock_client.get = AsyncMock(return_value=mock_response)
        mock_client_class.return_value.__aenter__.return_value = mock_client

        await prober.refresh_backend_health(
            "test-backend", "http://localhost:11434", "/api/tags",
            required=True, desired_state="running",
        )
        assert mock_client.get.call_count == 1  # No retry on HTTP error

    probe = prober._cache["test-backend"]
    assert probe.healthy is False
    assert "404" in probe.error


@pytest.mark.asyncio
async def test_refresh_no_retry_on_http_5xx():
    """HTTP 500 → unhealthy, NO retry (backend responded)."""
    prober = HealthProber(cache_ttl_s=30, http_timeout_s=5, retry_backoff_s=2)

    with patch('httpx2.AsyncClient') as mock_client_class:
        mock_client = AsyncMock()
        mock_response = MagicMock()
        mock_response.status_code = 500
        mock_client.get = AsyncMock(return_value=mock_response)
        mock_client_class.return_value.__aenter__.return_value = mock_client

        await prober.refresh_backend_health(
            "test-backend", "http://localhost:11434", "/api/tags",
            required=True, desired_state="running",
        )
        assert mock_client.get.call_count == 1  # No retry on HTTP error

    probe = prober._cache["test-backend"]
    assert probe.healthy is False
    assert "500" in probe.error


# =============================================================================
# lifecycle-aware probe gate (prober level, DB-free)
# =============================================================================


@pytest.mark.asyncio
async def test_gate_desired_stopped_skips_probe(caplog):
    """managed + desired='stopped' -> no probe, benign stopped state, DEBUG only."""
    prober = HealthProber(cache_ttl_s=30, http_timeout_s=5, retry_backoff_s=2)

    with caplog.at_level(logging.DEBUG, logger="Gepetto.EC.router.core.health"):
        with patch("httpx2.AsyncClient") as mock_client_class:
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
        with patch("httpx2.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_client.get = AsyncMock(side_effect=httpx2.ConnectError("refused"))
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

    with patch("httpx2.AsyncClient") as mock_client_class:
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
# /api/health aggregation + desired-state threading (routes level)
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


# BL-168 AP-2b-2 -- Router startup names the RegistryStore refusal. The real
# lifespan, the real store, scratch roots only (the marker is a scratch file).

_MARKER_NAME = "gepetto-productive-state-root.json"
_MARKER = '{"kind": "gepetto.productive-state-root", "schema_version": 1}'


@pytest.mark.parametrize("code", ["REGISTRY_MISSING", "NOT_PRODUCTION_ROOT"])
async def test_router_startup_fails_naming_the_refusal(tmp_path, monkeypatch, caplog, code):
    import sys

    from Gepetto.EC.router import service

    state = tmp_path / "state"
    db = state / "registry" / "registry.db"
    if code == "NOT_PRODUCTION_ROOT":
        db.parent.mkdir(parents=True)
        apply_registry_migrations(db)
        (state / _MARKER_NAME).write_text(_MARKER, encoding="utf-8")
    monkeypatch.setattr(sys.modules[RegistryStore.__module__], "_DEFAULT_DB_PATH", db)
    before = sorted(p.as_posix() for p in tmp_path.rglob("*"))

    with caplog.at_level(logging.ERROR):
        with pytest.raises(RuntimeError) as exc:
            async with service.lifespan(service.app):
                pass  # pragma: no cover - startup must not get here

    assert str(exc.value).startswith(f"Registry load failed: {code}: registry {db}")
    assert f"FATAL: Registry load failed: {code}:" in caplog.text
    assert sorted(p.as_posix() for p in tmp_path.rglob("*")) == before
    assert service._registry_store is None


async def test_router_startup_on_the_same_unmarked_registry_gets_past_the_open(
    tmp_path, monkeypatch
):
    """Non-vacuity: without the marker the very same lifespan opens the very
    same store and reaches the next step, so the failures above are the
    refusals. The next step is stopped by a sentinel to keep this a unit."""
    import sys

    from Gepetto.EC.router import service

    db = tmp_path / "state" / "registry" / "registry.db"
    db.parent.mkdir(parents=True)
    apply_registry_migrations(db)
    monkeypatch.setattr(sys.modules[RegistryStore.__module__], "_DEFAULT_DB_PATH", db)
    opened = []

    def sentinel(store):
        opened.append(store.db_path)
        raise LookupError("sentinel: past the open")

    monkeypatch.setattr(service, "load_from_registry", sentinel)
    with pytest.raises(RuntimeError, match="Registry load failed: sentinel"):
        async with service.lifespan(service.app):
            pass  # pragma: no cover
    assert opened == [db]
