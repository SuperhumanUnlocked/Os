"""
---
Header_Standard: "V1.4"
Title: "Router Health Probe System"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.EC.Router.Core.Health"
FilePath: "Gepetto/EC/router/core/health.py"
Layer: "Core"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Stable"
Status: "Active"
Summary: >
  Health probe system for backends. Performs async HTTP probes with timeout,
  retry logic (1 retry on timeout/connection errors only), and TTL-based caching.
  Probes are non-blocking (async) to prevent blocking FastAPI event loop.
  
  /api/health returns cached results immediately, background refresh if stale.
  Prevents slow /api/health responses blocking UI.
DocID: "e5f67890abcdef1234567890a1b3c4d5"
Visibility: "Visible"
Calls:
  - "httpx.AsyncClient"
DependsOn:
  - "pip:httpx@0.27.0"
---
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, UTC
from typing import Literal, Dict, Optional
import httpx
import asyncio
import logging

logger = logging.getLogger(__name__)


@dataclass
class HealthProbe:
    """
    Health probe result for a backend.

    healthy tri-state: True=HTTP 200, False=failed, None=not yet probed.
    checked_via is always 'health_endpoint' in v1.
    """
    healthy: Optional[bool]
    latency_ms: Optional[int]
    error: Optional[str]
    last_check: Optional[datetime]
    checked_via: Literal["health_endpoint", "tags_endpoint", "tcp_connect"]
    # BL-102 AP-2: benign "operator stopped it" state. Distinct from healthy=None
    # (not yet probed): the probe was deliberately skipped, not pending.
    stopped: bool = False


class HealthProber:
    """
    Performs health probes on backends with caching and background refresh.

    Design: get_cached_health() returns cached results immediately (<100ms);
    background refresh triggers when cache stale; cold start returns healthy=None.

    Probe contract:
    - HTTP 200 -> healthy=True
    - HTTP 4xx/5xx -> healthy=False, NO retry (backend responded)
    - Timeout/ConnectionError -> healthy=False, 1 retry after backoff

    All operations async to avoid blocking the FastAPI event loop.
    """
    
    def __init__(self, cache_ttl_s: int, http_timeout_s: int, retry_backoff_s: int):
        """Initialize health prober."""
        self.cache_ttl_s = cache_ttl_s
        self.http_timeout_s = http_timeout_s
        self.retry_backoff_s = retry_backoff_s
        self._cache: Dict[str, HealthProbe] = {}
        self._in_flight: Dict[str, bool] = {}
        self._consecutive_failures: Dict[str, int] = {}
        logger.info(f"HealthProber initialized (cache_ttl={cache_ttl_s}s, timeout={http_timeout_s}s, backoff={retry_backoff_s}s)")
    
    def get_cached_health(self, backend_id: str) -> HealthProbe:
        """
        Get cached health result immediately (<100ms, no network I/O).

        Returns a "not probed yet" probe (healthy=None) on cold start.
        """
        if backend_id in self._cache:
            return self._cache[backend_id]

        return HealthProbe(
            healthy=None,
            latency_ms=None,
            error="not probed yet",
            last_check=None,
            checked_via="health_endpoint"
        )
    
    def is_cache_stale(self, backend_id: str) -> bool:
        """
        Check if cached probe is stale (needs refresh).

        Exponential backoff on consecutive failures:
        30s -> 60s -> 120s -> 300s -> 600s (10 min cap).
        """
        if backend_id not in self._cache:
            return True
        
        cached = self._cache[backend_id]
        if cached.last_check is None:
            return True
        
        failures = self._consecutive_failures.get(backend_id, 0)
        if failures > 0 and not cached.healthy:
            ttl = min(self.cache_ttl_s * (2 ** failures), 600)
        else:
            ttl = self.cache_ttl_s
        
        age = (datetime.now(UTC) - cached.last_check).total_seconds()
        return age >= ttl
    
    async def refresh_backend_health(
        self,
        backend_id: str,
        base_url: str,
        health_endpoint: str,
        required: bool = True,
        desired_state: Optional[str] = None,
    ) -> None:
        """
        Refresh backend health in background (fire-and-forget, updates cache).

        Called asynchronously when cache is stale.
        Log level by criticality: required=True -> ERROR, required=False -> WARNING.

        desired_state (BL-102 AP-2): resolved by the caller from the desired-state
        store. Only the value "stopped" gates the probe — the caller's accessor
        collapses an absent row or a read error to "running", so a probe is
        skipped ONLY on a successful read of "stopped" (fail-loud invariant).
        None = unmanaged backend, behaviour unchanged.
        """
        # Lifecycle gate: operator deliberately stopped this runtime. Skip the
        # probe entirely, publish a benign "stopped" state, and reset backoff so
        # the backend re-probes at base cadence the moment desired flips back.
        if desired_state == "stopped":
            self._cache[backend_id] = HealthProbe(
                healthy=None,
                latency_ms=None,
                error=None,
                last_check=datetime.now(UTC),
                checked_via="health_endpoint",
                stopped=True,
            )
            self._consecutive_failures[backend_id] = 0
            logger.debug(f"Health probe {backend_id}: skipped (desired=stopped)")
            return

        if self._in_flight.get(backend_id, False):
            logger.debug(f"Probe already in-flight for {backend_id}, skipping")
            return

        self._in_flight[backend_id] = True
        try:
            logger.debug(f"Background refresh for {backend_id} at {base_url}{health_endpoint}")
            result = await self._do_probe(base_url, health_endpoint)
            self._cache[backend_id] = result
            
            if result.healthy:
                self._consecutive_failures[backend_id] = 0
                logger.info(f"Health probe {backend_id}: healthy=True, latency={result.latency_ms}ms")
            else:
                self._consecutive_failures[backend_id] = self._consecutive_failures.get(backend_id, 0) + 1
                failures = self._consecutive_failures[backend_id]

                if required:
                    logger.error(
                        f"Health probe {backend_id}: healthy=False, error={result.error}, "
                        f"consecutive_failures={failures}"
                    )
                else:
                    logger.warning(
                        f"Health probe {backend_id} (optional): healthy=False, error={result.error}, "
                        f"consecutive_failures={failures}, next_probe_in={min(self.cache_ttl_s * (2 ** failures), 600)}s"
                    )
        except Exception as e:
            logger.error(f"Background refresh failed for {backend_id}: {e}")
        finally:
            self._in_flight[backend_id] = False
    
    def force_unhealthy(self, backend_id: str, reason: str, cooldown_s: int = 30) -> None:
        """
        Force backend to unhealthy state with cooldown.

        Used when chat requests fail (timeout/connection error) so failover works
        immediately without waiting for cache TTL to expire.
        """
        # Subtract (cache_ttl - cooldown) to expire after cooldown_s instead of cache_ttl_s
        age_adjustment = self.cache_ttl_s - cooldown_s
        forced_last_check = datetime.now(UTC) - timedelta(seconds=age_adjustment)
        
        unhealthy_probe = HealthProbe(
            healthy=False,
            latency_ms=None,
            error=f"Forced unhealthy: {reason}",
            last_check=forced_last_check,
            checked_via="health_endpoint"
        )
        
        self._cache[backend_id] = unhealthy_probe
        logger.warning(f"Forced {backend_id} to unhealthy (reason={reason}, cooldown={cooldown_s}s)")
    
    async def probe_backend(self, backend_id: str, base_url: str, health_endpoint: str) -> HealthProbe:
        """
        Probe backend health with timeout, retry, and caching.

        DEPRECATED: use get_cached_health() + refresh_backend_health() instead.
        Kept for backward compatibility; must not be used in /api/health
        (blocks on network I/O).
        """
        if backend_id in self._cache:
            cached = self._cache[backend_id]
            if cached.last_check is not None:
                age = (datetime.now(UTC) - cached.last_check).total_seconds()
                if age < self.cache_ttl_s:
                    logger.debug(f"Using cached health for {backend_id} (age={age:.1f}s)")
                    return cached
        
        logger.debug(f"Probing {backend_id} at {base_url}{health_endpoint}")
        result = await self._do_probe(base_url, health_endpoint)

        self._cache[backend_id] = result
        logger.info(f"Health probe {backend_id}: healthy={result.healthy}, latency={result.latency_ms}ms, error={result.error}")
        return result
    
    async def _do_probe(self, base_url: str, health_endpoint: str) -> HealthProbe:
        """
        Actual HTTP probe with timeout and retry logic.

        Retry policy:
        - Timeout/ConnectionError: 1 retry after backoff
        - HTTP 4xx/5xx: NO retry (backend responded)
        """
        url = f"{base_url}{health_endpoint}"
        
        async with httpx.AsyncClient() as client:
            for attempt in [1, 2]:  # Initial + 1 retry
                try:
                    start = datetime.now(UTC)
                    response = await client.get(url, timeout=self.http_timeout_s)
                    latency_ms = int((datetime.now(UTC) - start).total_seconds() * 1000)
                    
                    if response.status_code == 200:
                        return HealthProbe(
                            healthy=True,
                            latency_ms=latency_ms,
                            error=None,
                            last_check=datetime.now(UTC),
                            checked_via="health_endpoint"
                        )
                    else:
                        # HTTP error (4xx/5xx) → no retry
                        logger.warning(f"Health probe failed: HTTP {response.status_code}")
                        return HealthProbe(
                            healthy=False,
                            latency_ms=None,
                            error=f"HTTP {response.status_code}",
                            last_check=datetime.now(UTC),
                            checked_via="health_endpoint"
                        )
                
                except (httpx.TimeoutException, httpx.ConnectError) as e:
                    if attempt == 1:
                        logger.warning(f"Probe attempt {attempt} failed: {e}, retrying in {self.retry_backoff_s}s")
                        await asyncio.sleep(self.retry_backoff_s)
                        continue
                    else:
                        error_msg = f"Connection timeout after {self.http_timeout_s}s" if isinstance(e, httpx.TimeoutException) else str(e).lower()
                        logger.error(f"Health probe failed after retry: {error_msg}")
                        return HealthProbe(
                            healthy=False,
                            latency_ms=None,
                            error=error_msg,
                            last_check=datetime.now(UTC),
                            checked_via="health_endpoint"
                        )
        
        # Should never reach here, but satisfy type checker
        return HealthProbe(
            healthy=False,
            latency_ms=None,
            error="Unknown error",
            last_check=datetime.now(UTC),
            checked_via="health_endpoint"
        )
