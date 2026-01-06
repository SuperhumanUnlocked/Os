"""
---
Header_Standard: "V1.4"
Title: "Router Configuration Schema"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.Services.Router.ConfigSchema"
FilePath: "Gepetto/services/router/config/schema.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Draft"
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
    Backend configuration (Ollama instance or external LLM provider).
    
    Attributes:
        id: Unique backend identifier (e.g., 'spark-ollama', 'windows-ollama')
        type: Backend type ('ollama', 'openai', 'anthropic')
        base_url: Base URL for API calls (e.g., 'http://192.168.50.197:11434')
        health_endpoint: Health check path (default: '/api/tags' for Ollama)
        health_interval_sec: Health probe interval in seconds
        timeout_sec: Request timeout in seconds
        required: Whether this backend is required for healthy status (default: True)
                  Set to False for optional/future backends to suppress error logs
    """
    id: str = Field(..., description="Unique backend identifier")
    type: str = Field(..., description="Backend type (ollama, openai, anthropic)")
    base_url: str = Field(..., description="Base URL for API calls")
    health_endpoint: str = Field(default="/api/tags", description="Health check endpoint")
    health_interval_sec: int = Field(default=30, description="Health probe interval")
    timeout_sec: int = Field(default=300, description="Request timeout")
    required: bool = Field(default=True, description="Required for healthy status (False = optional)")


class EngineConfig(BaseModel):
    """
    Engine configuration (logical LLM endpoint).
    
    Attributes:
        id: Unique engine identifier (e.g., 'local_worker_small')
        display_name: Human-readable name for UI
        backend: Backend ID to route to
        model: Model name on backend (e.g., 'qwen2.5-coder:7b')
        primary: Whether this is a primary/preferred engine for UI
        enabled: Whether this engine is enabled (default: True)
        max_context: Maximum context window size
        description: Optional description text
        fallback_engine: Optional fallback engine if backend unhealthy
        tags: Optional tags for filtering/grouping
        role: Optional role descriptor (e.g., 'worker', 'planner')
    """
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
    """
    Health probe configuration.
    
    Attributes:
        cache_ttl_s: Cache TTL in seconds for health results
        http_timeout_s: HTTP timeout for health probes
        retry_backoff_s: Backoff delay between retries
    """
    cache_ttl_s: int = Field(default=30, description="Cache TTL in seconds")
    http_timeout_s: int = Field(default=5, description="HTTP timeout for probes")
    retry_backoff_s: int = Field(default=2, description="Retry backoff delay")


class RuntimeConfig(BaseModel):
    """
    Runtime configuration for router service.
    
    Attributes:
        host: Host to bind to (default: '127.0.0.1')
        port: Port to bind to (default: 8000)
        default_engine: Default engine if not specified in request
        cors_origins: Allowed CORS origins (e.g., ['http://127.0.0.1:8100'])
        log_level: Logging level (debug, info, warning, error)
    """
    host: str = Field(default="127.0.0.1", description="Host to bind to")
    port: int = Field(default=8000, description="Port to bind to")
    default_engine: str = Field(..., description="Default engine ID")
    cors_origins: List[str] = Field(default_factory=list, description="Allowed CORS origins")
    log_level: str = Field(default="info", description="Logging level")


class RouterConfig(BaseModel):
    """
    Root configuration model for Router service.
    
    Config precedence: Environment Variable > YAML Value > Code Default
    Environment variable format: ROUTER_<SECTION>_<KEY> (e.g., ROUTER_RUNTIME_PORT)
    
    Attributes:
        backends: List of backend configurations
        engines: List of engine configurations
        runtime: Runtime settings
    """
    backends: List[BackendConfig] = Field(..., description="Backend configurations")
    engines: List[EngineConfig] = Field(..., description="Engine configurations")
    runtime: RuntimeConfig = Field(..., description="Runtime configuration")
    health: HealthConfig = Field(default_factory=HealthConfig, description="Health probe configuration")

    model_config = ConfigDict(extra="forbid")  # Reject unknown fields for safety
