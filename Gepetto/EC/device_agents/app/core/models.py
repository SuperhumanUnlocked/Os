"""
---
Header_Standard: "V1.4"
Title: "Agent C3 Models"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.EC.DeviceAgents"
FilePath: "Gepetto/EC/device_agents/app/core/models.py"
Layer: "Core"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "4 - Mature"
Status: "Active"
Summary: >
  Pydantic models for /resolve and /health endpoints. Defines
  ResolveRequest, ResolveResponse, EffectiveLaunch (preview + exec),
  UiSchema (dynamic UI constraints), and HealthResponse.
DocID: "agent-models-2964-001"
Visibility: "Visible"
Calls: []
DependsOn:
  - "pip:pydantic@2.5.0"
Phase: "2.9.6.4"
---
"""

from typing import Optional, List, Dict, Any
from pydantic import BaseModel, ConfigDict, Field


# === Request Models ===

class ResolveRequest(BaseModel):
    """POST /resolve request body."""
    profile_id: str = Field(..., description="Profile identifier (e.g., 'vllm_qwen32b')")
    overrides: Dict[str, Any] = Field(default_factory=dict, description="Parameter overrides")


# === Response Models ===

class Warning(BaseModel):
    """Structured warning object."""
    model_config = ConfigDict(populate_by_name=True)

    code: str = Field(..., description="Warning code: CLAMPED, DEPRECATED, etc.")
    field: str = Field(..., description="Field that triggered the warning")
    from_value: Any = Field(..., alias="from", description="Original requested value")
    to_value: Any = Field(..., alias="to", description="Adjusted effective value")
    message: str = Field(..., description="Human-readable explanation")


class Error(BaseModel):
    """Structured error object."""
    code: str = Field(..., description="Error code: BELOW_MIN, FORBIDDEN, etc.")
    field: Optional[str] = Field(None, description="Field that caused the error")
    message: str = Field(..., description="Human-readable explanation")


class ExecBlock(BaseModel):
    """Execution specification - script + argv contract."""
    abi_version: str = Field(default="argv_v1", description="ABI version for argv contract")
    argv_order: List[str] = Field(..., description="Parameter order in argv")
    script_name: str = Field(..., description="Script filename (without path, scripts_dir from Router config)")
    argv: List[str] = Field(..., description="Positional arguments for script")
    env: Dict[str, str] = Field(default_factory=dict, description="Environment variables")


class PreviewBlock(BaseModel):
    """Human-readable preview for UI."""
    profile_id: str
    runtime: str
    requested: Dict[str, Any] = Field(default_factory=dict)
    effective: Dict[str, Any] = Field(default_factory=dict)
    runtime_expansion: Dict[str, Any] = Field(default_factory=dict)
    flags_human: List[str] = Field(default_factory=list)
    notes: List[str] = Field(default_factory=list)


class EffectiveLaunch(BaseModel):
    """Combined preview + exec output."""
    preview: PreviewBlock
    exec: ExecBlock


# === UI Schema Models (C3-3: Agent delivers allowed lists, UI stays dumb) ===

class UiConstraint(BaseModel):
    """Single parameter constraint for UI — always delivers allowed list."""
    type: str = Field(..., description="numeric, values, or enum")
    allowed: list = Field(..., description="Allowed values — UI renders this directly as dropdown")


class UiSchema(BaseModel):
    """UI projection of spec — NOT the spec itself."""
    overridables: List[str] = Field(..., description="Which parameters can be overridden")
    constraints: Dict[str, UiConstraint] = Field(..., description="Per-parameter allowed values")


class ResolveResponse(BaseModel):
    """POST /resolve response body."""
    validated: bool = Field(..., description="True if launch can proceed")
    errors: List[Error] = Field(default_factory=list)
    warnings: List[Warning] = Field(default_factory=list)
    effective_launch: Optional[EffectiveLaunch] = Field(None, description="Only present if validated=True")
    ui_schema: Optional[UiSchema] = Field(None, description="Dynamic UI constraints from spec")


# === Runtime Models ===

class ExecScriptRequest(BaseModel):
    """POST /runtime/exec-script request."""
    script: str = Field(..., description="Script filename (no path separators)")
    argv: List[str] = Field(default_factory=list, description="Script arguments")


class ExecScriptResponse(BaseModel):
    """POST /runtime/exec-script response."""
    returncode: int
    stdout: str
    stderr: str


class ContainerStatusResponse(BaseModel):
    """GET /runtime/container/{name}/running response."""
    name: str
    running: bool


class OllamaActionResponse(BaseModel):
    """POST /runtime/ollama/start|stop response."""
    success: bool
    message: str


class OllamaStatusResponse(BaseModel):
    """GET /runtime/ollama/status response."""
    active: bool
    status: str = Field(..., description="Raw systemctl output (active, inactive, failed, ...)")


class OllamaModelsResponse(BaseModel):
    """GET /runtime/ollama/models response."""
    models: List[Dict[str, Any]] = Field(default_factory=list)
    reachable: bool


# === Health Models ===

class HealthResponse(BaseModel):
    """GET /health response."""
    status: str = Field(..., description="healthy or degraded")
    version: str = Field(..., description="Agent version")
    specs_path: str = Field(..., description="Path to specs directory")
    specs_count: int = Field(..., description="Number of specs found")


class InfoResponse(BaseModel):
    """GET /info response — three-source deployment inventory. Every field is
    nullable: a source absent in dev (no deployed layout) yields null, never 500.
    No status field (liveness lives on /health)."""
    agent_version: Optional[str] = None
    profile_bundle_version: Optional[str] = None
    release_id: Optional[str] = None
    platform: Optional[str] = None
    target_type: Optional[str] = None
    client_id: Optional[str] = None
    agent_id: Optional[str] = None
    device_id: Optional[str] = None
    device_name: Optional[str] = None
