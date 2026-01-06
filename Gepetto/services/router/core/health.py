"""
---
Header_Standard: "V1.4"
Title: "Router Health Probe System"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.Services.Router.Core.Health"
FilePath: "Gepetto/services/router/core/health.py"
Layer: "Core"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Draft"
Summary: >
  Health probe system for backends. Performs async HTTP probes with timeout,
  retry logic (1 retry on timeout/connection errors only), and TTL-based caching.
  Probes are non-blocking (async) to prevent blocking FastAPI event loop.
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
from typing import Literal
import httpx
import asyncio
import logging

logger = logging.getLogger(__name__)


@dataclass
class HealthProbe:
    """
    Health probe result for a backend.
    
    Attributes:
        healthy: True if backend responded with HTTP 200
        latency_ms: Round-trip latency in milliseconds (None if probe failed)
        error: Error message if probe failed (None if healthy)
        last_check: Timestamp when probe was performed
        checked_via: Method used for health check (always 'health_endpoint' in v1)
    """
    healthy: bool
    latency_ms: int | None
    error: str | None
    last_check: datetime
    checked_via: Literal["health_endpoint", "tags_endpoint", "tcp_connect"]


class HealthProber:
    """
    Performs health probes on backends with caching.
    
    Probe behavior:
    - Timeout: Configurable (default 5s)
    - Retry: 1 retry on timeout/connection errors only
    - Backoff: Configurable delay between retries (default 2s)
    - Cache: TTL-based caching to avoid hammering backends
    - HTTP 200: healthy=True
    - HTTP 4xx/5xx: healthy=False, NO retry
    - Timeout/Connection Error: healthy=False, 1 retry
    
    All operations are async to prevent blocking FastAPI event loop.
    """
    
    def __init__(self, cache_ttl_s: int, http_timeout_s: int, retry_backoff_s: int):
        """
        Initialize health prober.
        
        Args:
            cache_ttl_s: Cache TTL in seconds
            http_timeout_s: HTTP timeout for probes
            retry_backoff_s: Backoff delay between retries
        """
        self.cache_ttl_s = cache_ttl_s
        self.http_timeout_s = http_timeout_s
        self.retry_backoff_s = retry_backoff_s
        self._cache: dict[str, HealthProbe] = {}
        logger.info(f"HealthProber initialized (cache_ttl={cache_ttl_s}s, timeout={http_timeout_s}s, backoff={retry_backoff_s}s)")
    
    def force_unhealthy(self, backend_id: str, reason: str, cooldown_s: int = 30) -> None:
        """
        Force backend to unhealthy state with cooldown.
        
        Used when chat requests fail (timeout/connection error) to ensure
        failover works immediately without waiting for cache TTL to expire.
        
        Args:
            backend_id: Backend to mark as unhealthy
            reason: Reason for marking unhealthy (e.g., 'timeout', 'connection_error')
            cooldown_s: How long to cache unhealthy state (default: 30s)
        """
        # Create unhealthy probe with custom last_check to control cooldown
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
        
        Args:
            backend_id: Unique backend identifier (for cache key)
            base_url: Backend base URL (e.g., 'http://192.168.50.197:11434')
            health_endpoint: Health check path (e.g., '/api/tags')
        
        Returns:
            HealthProbe with result
        """
        # Check cache
        if backend_id in self._cache:
            cached = self._cache[backend_id]
            age = (datetime.now(UTC) - cached.last_check).total_seconds()
            if age < self.cache_ttl_s:
                logger.debug(f"Using cached health for {backend_id} (age={age:.1f}s)")
                return cached
        
        # Perform probe
        logger.debug(f"Probing {backend_id} at {base_url}{health_endpoint}")
        result = await self._do_probe(base_url, health_endpoint)
        
        # Cache result
        self._cache[backend_id] = result
        logger.info(f"Health probe {backend_id}: healthy={result.healthy}, latency={result.latency_ms}ms, error={result.error}")
        return result
    
    async def _do_probe(self, base_url: str, health_endpoint: str) -> HealthProbe:
        """
        Actual HTTP probe with timeout and retry logic.
        
        Retry policy:
        - Timeout/ConnectionError: 1 retry after backoff
        - HTTP 4xx/5xx: NO retry (backend responded)
        
        Args:
            base_url: Backend base URL
            health_endpoint: Health check path
        
        Returns:
            HealthProbe with result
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
                    # Retry only for timeout/connection errors
                    if attempt == 1:
                        logger.warning(f"Probe attempt {attempt} failed: {e}, retrying in {self.retry_backoff_s}s")
                        await asyncio.sleep(self.retry_backoff_s)
                        continue
                    else:
                        # Retry exhausted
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
