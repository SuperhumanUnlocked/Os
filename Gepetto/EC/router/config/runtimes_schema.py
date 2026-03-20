"""
---
Header_Standard: "V1.4"
Title: "Runtimes Configuration Schema"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.Services.Router.Config.RuntimesSchema"
FilePath: "Gepetto/services/router/config/runtimes_schema.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: >
  Pydantic models for runtimes.yaml configuration. Defines Spark SSH config,
  Ollama runtime, Heavy Slot profiles, and state machine types.
DocID: "runtimes-schema-2925-001"
Visibility: "Visible"
Calls: []
DependsOn:
  - "pip:pydantic@2.5.0"
---

Purpose: Schema definitions for Phase 2.9.2.1 Multi-Runtime Support
"""

from enum import Enum
from pydantic import BaseModel, Field
from typing import Literal, Optional


# ============================================================================
# Heavy Slot State Machine
# ============================================================================

class HeavyState(str, Enum):
    """
    Heavy Slot states for 2.9.2.1.
    
    State Machine:
    STOPPED → STARTING → CHECKING → WARMING → READY
                                               ↓
    STOPPED ← STOPPING ←───────────────────────┘
        ↑
      ERROR ← (any failure)
    """
    STOPPED = "STOPPED"
    STARTING = "STARTING"
    CHECKING = "CHECKING"
    WARMING = "WARMING"
    READY = "READY"
    STOPPING = "STOPPING"
    ERROR = "ERROR"


# ============================================================================
# SSH Configuration
# ============================================================================

class SSHConfig(BaseModel):
    """SSH connection settings for Spark."""
    user: str = Field(..., description="SSH username")
    port: int = Field(default=22, description="SSH port")
    timeout_sec: int = Field(default=30, description="Connection timeout")
    key_path: Optional[str] = Field(default=None, description="Path to SSH private key (supports %USERPROFILE%, ~). If None/empty, SSH uses default key discovery.")
    known_hosts_path: str = Field(..., description="Path to known_hosts file")
    strict_host_key_checking: bool = Field(default=True, description="Verify host keys")


class SparkConfig(BaseModel):
    """Spark host configuration."""
    host: str = Field(..., description="Spark hostname or IP")
    ssh: SSHConfig = Field(..., description="SSH settings")
    scripts_dir: str = Field(default="/opt/gepetto/profiles", description="Scripts directory on Spark")
    agent_port: int = Field(default=8000, description="Spark-Agent port for C3 resolve")
    
    def get_agent_url(self) -> str:
        """Build Spark-Agent URL from host and port."""
        return f"http://{self.host}:{self.agent_port}"


# ============================================================================
# Ollama Runtime Configuration
# ============================================================================

class OllamaModelConfig(BaseModel):
    """Single Ollama model entry."""
    id: str = Field(..., description="Model ID (e.g., 'qwen2.5:32b')")
    display: str = Field(..., description="Display name for UI")


class OllamaConfig(BaseModel):
    """Ollama runtime configuration (always-on)."""
    type: Literal["always_on"] = Field(default="always_on")
    endpoint: str = Field(..., description="Ollama API endpoint")
    health_url: str = Field(..., description="Health check URL")
    models: list[OllamaModelConfig] = Field(default_factory=list, description="Curated model list")


# ============================================================================
# Heavy Runtime Configuration
# ============================================================================

class WarmupConfig(BaseModel):
    """Warmup request configuration."""
    prompt: str = Field(default="Hi", description="Warmup prompt")
    max_tokens: int = Field(default=8, description="Max tokens for warmup")
    timeout_sec: int = Field(default=30, description="Warmup timeout")


class CapabilitiesConfig(BaseModel):
    """Profile capability flags."""
    openai_chat: bool = Field(default=True, description="Supports /v1/chat/completions")
    openai_models: bool = Field(default=True, description="Supports /v1/models")
    tools: bool = Field(default=False, description="Supports tool calling")
    json_mode: bool = Field(default=False, description="Supports JSON mode")


class HealthConfig(BaseModel):
    """Health check configuration with backoff."""
    backoff_sec: list[int] = Field(
        default_factory=lambda: [1, 1, 2, 3, 5, 8, 10, 10, 10, 10, 10, 10],
        description="Backoff intervals in seconds"
    )
    timeout_sec: int = Field(default=300, description="Hard timeout for health check phase")


class ProfileConfig(BaseModel):
    """Heavy runtime profile (vLLM or TensorRT)."""
    id: str = Field(..., description="Unique profile identifier")
    runtime: Literal["vllm", "tensorrt"] = Field(..., description="Runtime type")
    display: str = Field(..., description="Display name for UI")
    model_name: str = Field(..., description="Actual model name for API calls")
    endpoint: str = Field(..., description="API endpoint when running")
    health_url: str = Field(..., description="Health check URL")
    container_name: str = Field(..., description="Docker container name")
    start_script: str = Field(..., description="Start script filename")
    stop_script: str = Field(..., description="Stop script filename")
    max_seq_len: int = Field(default=8192, description="Max sequence length (context window) for truncation budget")
    warmup: WarmupConfig = Field(default_factory=WarmupConfig, description="Warmup settings")
    capabilities: CapabilitiesConfig = Field(default_factory=CapabilitiesConfig, description="Capability flags")


class HeavyConfig(BaseModel):
    """Heavy runtime configuration (exclusive slot)."""
    type: Literal["exclusive_slot"] = Field(default="exclusive_slot")
    health_defaults: HealthConfig = Field(default_factory=HealthConfig, description="Default health settings")
    profiles: list[ProfileConfig] = Field(default_factory=list, description="Available profiles")


# ============================================================================
# Root Configuration
# ============================================================================

class RuntimesContainerConfig(BaseModel):
    """Container for runtime configurations."""
    ollama: OllamaConfig = Field(..., description="Ollama runtime settings")
    heavy: HeavyConfig = Field(..., description="Heavy slot settings")


class RuntimesConfig(BaseModel):
    """
    Root configuration model for runtimes.yaml.
    
    This is the primary config for Phase 2.9.2.1 Multi-Runtime Support.
    """
    version: int = Field(default=1, description="Config schema version")
    spark: SparkConfig = Field(..., description="Spark host configuration")
    runtimes: RuntimesContainerConfig = Field(..., description="Runtime configurations")


# ============================================================================
# API Response Models (for Heavy endpoints)
# ============================================================================

class HeavyStatusResponse(BaseModel):
    """Response model for GET /api/heavy/status."""
    state: str = Field(..., description="Current state")
    active_profile_id: Optional[str] = Field(None, description="Active profile ID if any")
    active_runtime: Optional[str] = Field(None, description="Active runtime type")
    since: str = Field(..., description="ISO timestamp of last state change")
    last_error: Optional[str] = Field(None, description="Last error message (truncated)")
    activity: Optional[str] = Field(None, description="Current activity description")
    health_checks: Optional[dict] = Field(None, description="Health check progress")
    warnings: list[dict] = Field(default_factory=list, description="Warnings from last resolve (C3-2)")


class HeavyProfileResponse(BaseModel):
    """Single profile in profiles list."""
    id: str
    runtime: str
    display: str
    model_name: str = Field(..., description="Canonical model ID (e.g. nvidia/Qwen3-8B-FP4). Join key for cross-service profile matching.")
    max_seq_len: int = Field(..., description="Max sequence length (context window) from runtime config.")
    capabilities: dict


class HeavyProfilesResponse(BaseModel):
    """Response model for GET /api/heavy/profiles."""
    profiles: list[HeavyProfileResponse]


class HeavyLoadRequest(BaseModel):
    """Request model for POST /api/heavy/load."""
    profile_id: str = Field(..., description="Profile ID to load")
    overrides: dict = Field(default_factory=dict, description="Parameter overrides (e.g., kv_cache_budget)")


class HeavyLoadResponse(BaseModel):
    """Response model for POST /api/heavy/load."""
    ok: bool
    message: str


class HeavyStopResponse(BaseModel):
    """Response model for POST /api/heavy/stop."""
    ok: bool
    was_running: bool
    was_cancelled: bool


class HeavyChatRequest(BaseModel):
    """Request model for POST /api/heavy/chat."""
    messages: list[dict] = Field(..., description="Chat messages")
    temperature: float = Field(default=0.7, description="Sampling temperature")
    max_tokens: int = Field(default=2048, description="Max tokens to generate")


class HeavyChatResponse(BaseModel):
    """Response model for POST /api/heavy/chat."""
    content: str
    model: str
    tokens: dict
    context_trimmed: bool = Field(default=False, description="True if messages were dropped to fit context window")
    messages_dropped: int = Field(default=0, description="Number of messages dropped by truncation")
