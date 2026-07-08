"""
---
Header_Standard: "V1.4"
Title: "Router Configuration Schema"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.EC.Router.ConfigSchema"
FilePath: "Gepetto/EC/router/config/schema.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Stable"
Status: "Active"
Summary: >
  Pydantic models for router.yaml configuration schema. Defines backends,
  engines, runtime settings, and CORS policies. Validates config structure.
DocID: "c3d4e5f67890abcdef1234567890a1b2"
Visibility: "Visible"
Calls: []
DependsOn:
  - "pip:pydantic@2.5.0"
---
"""

from pydantic import BaseModel, Field, HttpUrl, ConfigDict
from typing import List, Dict, Optional


class BackendConfig(BaseModel):
    """
    Backend config (Ollama instance or external LLM provider).
    required=False marks optional/future backends to suppress error logs.
    """
    id: str = Field(..., description="Unique backend identifier")
    type: str = Field(..., description="Backend type (ollama, openai, anthropic)")
    base_url: str = Field(..., description="Base URL for API calls")
    health_endpoint: str = Field(default="/api/tags", description="Health check endpoint")
    health_interval_sec: int = Field(default=30, description="Health probe interval")
    timeout_sec: int = Field(default=300, description="Request timeout")
    required: bool = Field(default=True, description="Required for healthy status (False = optional)")
    # BL-102 AP-2: lifecycle-aware probe gating. Both absent => unmanaged
    # backend, behavior unchanged. lifecycle='managed' + runtime_id ties the
    # backend to a desired-state row (OllamaDesiredStateStore key) so the prober
    # can skip probes when the operator deliberately stopped the runtime.
    lifecycle: Optional[str] = Field(default=None, description="'managed' to enable desired-state probe gating; None = unmanaged")
    runtime_id: Optional[str] = Field(default=None, description="Desired-state key for managed backends (e.g. 'ollama')")


class EngineConfig(BaseModel):
    """Engine = logical LLM endpoint (backend + model)."""
    id: str = Field(..., description="Unique engine identifier")
    display_name: str = Field(..., description="Human-readable name")
    backend: str = Field(..., description="Backend ID to route to")
    model: str = Field(..., description="Model name on backend")
    primary: bool = Field(default=False, description="Primary/preferred engine flag")
    enabled: bool = Field(default=True, description="Engine enabled status")
    max_context: Optional[int] = Field(default=None, description="Max context window")
    description: Optional[str] = Field(default=None, description="Engine description")
    fallback_engine: Optional[str] = Field(default=None, description="Fallback engine ID")
    tags: List[str] = Field(default_factory=list, description="Tags for filtering")
    role: Optional[str] = Field(default=None, description="Role descriptor")


class HealthConfig(BaseModel):
    """Health probe timings."""
    cache_ttl_s: int = Field(default=30, description="Cache TTL in seconds")
    http_timeout_s: int = Field(default=5, description="HTTP timeout for probes")
    retry_backoff_s: int = Field(default=2, description="Retry backoff delay")


class RuntimeConfig(BaseModel):
    """Router service runtime settings."""
    host: str = Field(default="127.0.0.1", description="Host to bind to")
    port: int = Field(default=8000, description="Port to bind to")
    default_engine: str = Field(..., description="Default engine ID")
    cors_origins: List[str] = Field(default_factory=list, description="Allowed CORS origins")
    log_level: str = Field(default="info", description="Logging level")


class RouterConfig(BaseModel):
    """
    Root config. Precedence: env var > YAML > code default.
    Env pattern: ROUTER_<SECTION>_<KEY> (e.g., ROUTER_RUNTIME_PORT).
    """
    backends: List[BackendConfig] = Field(..., description="Backend configurations")
    engines: List[EngineConfig] = Field(..., description="Engine configurations")
    runtime: RuntimeConfig = Field(..., description="Runtime configuration")
    health: HealthConfig = Field(default_factory=HealthConfig, description="Health probe configuration")

    model_config = ConfigDict(extra="forbid")
