"""
---
Header_Standard: "V1.4"
Title: "Runtimes Configuration Schema"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.EC.Router.Config.RuntimesSchema"
FilePath: "Gepetto/EC/router/config/runtimes_schema.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Stable"
Status: "Active"
Summary: >
  Pydantic models for runtimes configuration. Defines Spark Agent config,
  Ollama runtime, Heavy Slot profiles, and state machine types.
  Spark transport: Agent2 HTTP (no SSH).
DocID: "runtimes-schema-2925-001"
Visibility: "Visible"
Calls: []
DependsOn:
  - "pip:pydantic"
---
"""

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field

from Gepetto.config.models import RuntimeTargetConfig


class HeavyState(str, Enum):
    """
    Heavy Slot states.
    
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


class OllamaModelConfig(BaseModel):
    id: str = Field(..., description="Model ID (e.g., 'qwen2.5:32b')")
    display: str = Field(..., description="Display name for UI")


class OllamaConfig(BaseModel):
    type: Literal["always_on"] = Field(default="always_on")
    endpoint: str = Field(..., description="Ollama API endpoint")
    health_url: str = Field(..., description="Health check URL")
    models: list[OllamaModelConfig] = Field(default_factory=list, description="Curated model list")


class WarmupConfig(BaseModel):
    prompt: str = Field(
        ..., min_length=1, description="Registry-owned warmup prompt"
    )
    max_tokens: int = Field(
        ..., strict=True, ge=1, description="Registry-owned max tokens for warmup"
    )
    timeout_sec: int = Field(
        ..., strict=True, ge=1, description="Registry-owned warmup timeout"
    )


class CapabilitiesConfig(BaseModel):
    openai_chat: bool = Field(
        ..., strict=True, description="Supports /v1/chat/completions"
    )
    openai_models: bool = Field(
        ..., strict=True, description="Supports /v1/models"
    )
    tools: bool = Field(..., strict=True, description="Supports tool calling")
    json_mode: bool = Field(..., strict=True, description="Supports JSON mode")


class HealthConfig(BaseModel):
    backoff_sec: list[int] = Field(
        default_factory=lambda: [1, 1, 2, 3, 5, 8, 10, 10, 10, 10, 10, 10],
        description="Backoff intervals in seconds"
    )
    timeout_sec: int = Field(default=300, description="Hard timeout for health check phase")


class ProfileConfig(BaseModel):
    id: str = Field(..., description="Unique profile identifier")
    runtime: Literal["vllm", "tensorrt"] = Field(..., description="Runtime type")
    display: str = Field(..., description="Display name for UI")
    model_name: str = Field(..., description="Actual model name for API calls")
    endpoint: str = Field(..., description="API endpoint when running")
    health_url: str = Field(..., description="Health check URL")
    container_name: str = Field(..., description="Docker container name")
    start_script: str = Field(..., description="Start script filename")
    stop_script: str = Field(..., description="Stop script filename")
    max_seq_len: int = Field(
        ..., strict=True, ge=1,
        description="Registry-owned max sequence length for truncation budget",
    )
    warmup: WarmupConfig = Field(..., description="Registry-owned warmup settings")
    capabilities: CapabilitiesConfig = Field(
        ..., description="Registry-owned capability flags"
    )


class HeavyConfig(BaseModel):
    type: Literal["exclusive_slot"] = Field(default="exclusive_slot")
    health_defaults: HealthConfig = Field(default_factory=HealthConfig, description="Default health settings")
    profiles: list[ProfileConfig] = Field(default_factory=list, description="Available profiles")


class RuntimesContainerConfig(BaseModel):
    ollama: OllamaConfig = Field(..., description="Ollama runtime settings")
    heavy: HeavyConfig = Field(..., description="Heavy slot settings")


class RuntimesConfig(BaseModel):
    """Root of the Multi-Runtime config, built by ``load_from_registry``.

    The ``runtimes.yaml`` source this once described is retired; Registry rows
    plus typed static config are the only producers.
    """
    version: int = Field(default=1, description="Config schema version")
    runtime_target: RuntimeTargetConfig = Field(
        ..., description="Device-neutral runtime-target connectivity"
    )
    runtimes: RuntimesContainerConfig = Field(..., description="Runtime configurations")


# Response wrappers for /api/heavy/* live in dtos/ui/runtime.py;
# HeavyStatusResponse retired (/status uses RuntimeStatusUiDTO). Requests +
# HeavyChatResponse stay here (out of UI-DTO scope; typing is future work).

class HeavyLoadRequest(BaseModel):
    """Request model for POST /api/heavy/load."""
    profile_id: str = Field(..., description="Profile ID to load")
    overrides: dict = Field(default_factory=dict, description="Parameter overrides (e.g., kv_cache_budget)")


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
