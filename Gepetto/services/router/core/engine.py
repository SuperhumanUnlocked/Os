"""
---
Header_Standard: "V1.4"
Title: "Engine Selection Logic"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.Services.Router.EngineSelector"
FilePath: "Gepetto/services/router/core/engine.py"
Layer: "Orchestration"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Draft"
Summary: >
  Engine selection and failover logic. Implements v1 behavioral rules:
  request.engine > default_engine, fallback on unhealthy backend.
DocID: "f67890abcdef1234567890a1b2c3d4e5"
Visibility: "Visible"
Calls:
  - "Gepetto.Services.Router.ConfigSchema"
  - "Gepetto.Services.Router.HealthProbe"
DependsOn: []
---
"""

from typing import Optional
from ..config.schema import RouterConfig, EngineConfig


class EngineNotFoundError(Exception):
    """Raised when requested engine ID doesn't exist."""
    pass


class BackendUnhealthyError(Exception):
    """Raised when backend is unhealthy and no fallback available."""
    pass


class EngineSelector:
    """
    Engine selection and failover logic.
    
    V1 Behavioral Rules:
    1. Request field 'engine' contains engine ID (e.g., 'local_worker_small')
    2. If 'engine' missing → use runtime.default_engine
    3. If 'engine' unknown → HTTP 400 with ENGINE_NOT_FOUND
    4. If backend unhealthy → failover via fallback_engine, else HTTP 503
    """
    
    def __init__(self, config: RouterConfig):
        """
        Initialize engine selector with configuration.
        
        Args:
            config: Validated RouterConfig instance
        """
        self.config = config
        self._engines_by_id = {e.id: e for e in config.engines}
    
    def select_engine(self, requested_engine: Optional[str] = None) -> EngineConfig:
        """
        Select engine based on request and health status.
        
        Args:
            requested_engine: Engine ID from request (optional)
        
        Returns:
            Selected EngineConfig
        
        Raises:
            EngineNotFoundError: If requested_engine doesn't exist
            BackendUnhealthyError: If backend unhealthy with no fallback
        """
        # TODO: Implement engine selection logic
        # TODO: Handle missing engine → default_engine
        # TODO: Handle unknown engine → EngineNotFoundError
        # TODO: Handle unhealthy backend → failover or BackendUnhealthyError
        raise NotImplementedError("Engine selection not yet implemented")
    
    def get_engine_by_id(self, engine_id: str) -> Optional[EngineConfig]:
        """Get engine config by ID, return None if not found."""
        return self._engines_by_id.get(engine_id)
