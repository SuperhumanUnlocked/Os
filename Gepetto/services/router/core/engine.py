"""
---
Header_Standard: "V1.4"
Title: "Engine Selection Logic"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.Services.Router.Core.Engine"
FilePath: "Gepetto/services/router/core/engine.py"
Layer: "Core"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Draft"
Summary: >
  Engine selection logic with health-based failover. Resolves engine ID
  to backend, performs health checks, and follows fallback chains with
  circular detection and max depth limits.
DocID: "b2c3d4e5f67890abcdef1234567890ab"
Visibility: "Visible"
Calls:
  - "Gepetto.Services.Router.Core.Health.HealthProber.probe_backend"
DependsOn:
  - "Gepetto.Services.Router.Core.Health"
---
"""

import logging
from typing import Any

logger = logging.getLogger(__name__)


# ============================================================================
# Custom Exceptions
# ============================================================================


class EngineNotFoundError(Exception):
    """Raised when requested engine ID does not exist in config."""
    pass


class BackendUnhealthyError(Exception):
    """Raised when all backends in fallback chain are unhealthy."""
    pass


# ============================================================================
# Engine Selector
# ============================================================================


class EngineSelector:
    """
    Selects engine and backend for chat requests with health-based fallback.
    
    Selection Logic:
    1. Resolve engine ID (explicit or default)
    2. Check if engine exists (raise EngineNotFoundError if not)
    3. Probe backend health
    4. If unhealthy → follow fallback_engine chain (max 3 levels)
    5. Detect circular fallbacks (visited set)
    6. If no healthy backend found → raise BackendUnhealthyError
    
    V1 Constraints:
    - Max 3 fallback levels
    - Circular detection via visited set
    - Health probe per backend (cached by HealthProber)
    """
    
    MAX_FALLBACK_DEPTH = 3
    
    def __init__(
        self,
        backends: dict[str, Any],
        engines: dict[str, Any],
        default_engine: str,
        health_prober: Any
    ):
        """
        Initialize engine selector.
        
        Args:
            backends: Dict of backend configs (id → backend object)
            engines: Dict of engine configs (id → engine object)
            default_engine: Default engine ID when none specified
            health_prober: HealthProber instance for backend health checks
        """
        self.backends = backends
        self.engines = engines
        self.default_engine = default_engine
        self.health_prober = health_prober
        logger.info(f"EngineSelector initialized with {len(engines)} engines, default={default_engine}")
    
    async def select_engine(self, engine_id: str | None = None) -> dict[str, Any]:
        """
        Select engine and backend for request with health-based fallback.
        
        Args:
            engine_id: Requested engine ID (None = use default)
        
        Returns:
            Dict with engine selection result:
            {
                "engine_id": "selected_engine",
                "backend_id": "backend_id",
                "backend_url": "http://...",
                "model": "model:tag",
                "fallback_used": False,
                "original_engine": "requested_engine"  # Only if fallback used
            }
        
        Raises:
            EngineNotFoundError: Engine ID not found in config
            BackendUnhealthyError: All backends in chain unhealthy
        """
        # Resolve engine ID
        target_engine_id = engine_id or self.default_engine
        original_engine_id = target_engine_id
        
        logger.debug(f"Selecting engine: {target_engine_id} (original={original_engine_id})")
        
        # Check if engine exists
        if target_engine_id not in self.engines:
            raise EngineNotFoundError(f"Engine '{target_engine_id}' not found in config")
        
        # Follow fallback chain with health checks
        visited = set()
        fallback_depth = 0
        fallback_used = False
        
        while fallback_depth <= self.MAX_FALLBACK_DEPTH:
            # Circular detection
            if target_engine_id in visited:
                logger.error(f"Circular fallback detected: {' → '.join(visited)} → {target_engine_id}")
                raise BackendUnhealthyError(
                    f"Circular fallback detected in chain: {' → '.join(visited)}"
                )
            
            visited.add(target_engine_id)
            engine = self.engines[target_engine_id]
            backend_id = engine.backend
            
            # Check backend health
            backend = self.backends.get(backend_id)
            if not backend:
                logger.error(f"Backend '{backend_id}' not found for engine '{target_engine_id}'")
                raise BackendUnhealthyError(f"Backend '{backend_id}' not found in config")
            
            # Probe backend health (cached by HealthProber)
            health_probe = await self.health_prober.probe_backend(
                backend_id=backend_id,
                base_url=backend.base_url,
                health_endpoint="/api/tags"  # Ollama health endpoint
            )
            
            if health_probe.healthy:
                # Found healthy backend!
                logger.info(
                    f"Selected engine '{target_engine_id}' on backend '{backend_id}' "
                    f"(fallback_used={fallback_used}, depth={fallback_depth})"
                )
                
                result = {
                    "engine_id": target_engine_id,
                    "backend_id": backend_id,
                    "backend_url": backend.base_url,
                    "model": engine.model,
                    "fallback_used": fallback_used
                }
                
                if fallback_used:
                    result["original_engine"] = original_engine_id
                
                return result
            
            # Backend unhealthy - try fallback
            logger.warning(
                f"Backend '{backend_id}' unhealthy (error={health_probe.error}), "
                f"trying fallback"
            )
            
            if not engine.fallback_engine:
                # No fallback available
                raise BackendUnhealthyError(
                    f"Backend '{backend_id}' is unhealthy and no fallback configured"
                )
            
            # Follow fallback
            fallback_used = True
            target_engine_id = engine.fallback_engine
            fallback_depth += 1
            
            logger.debug(f"Following fallback: {target_engine_id} (depth={fallback_depth})")
        
        # Exceeded max fallback depth
        logger.error(f"Exceeded max fallback depth ({self.MAX_FALLBACK_DEPTH})")
        raise BackendUnhealthyError(
            f"Exceeded max fallback depth of {self.MAX_FALLBACK_DEPTH}"
        )
