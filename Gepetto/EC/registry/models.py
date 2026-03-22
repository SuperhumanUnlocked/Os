# ---
# Header_Standard: "V1.4"
# Title: "S0 Registry Data Models"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry"
# FilePath: "Gepetto/EC/registry/models.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Dataclasses for S0 Registry: Model, RuntimeInstance, InstanceWithModel."
# DocID: "b1c2d3e4f5a6789012345678901bcdef"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""
S0 Registry Data Models.

Dataclasses representing the two normalized tables:
  - Model: identity + sedcard (1 per model)
  - RuntimeInstance: deployment + state + agent_spec (N per model)
  - InstanceWithModel: joined view for consumers (M², S2)
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass(frozen=True)
class Model:
    """Identity + Sedcard for a unique model. PK: model_id."""

    model_id: str                           # "nvidia/Qwen3-32B-FP4"
    display_name: str                       # "Qwen3-32B-FP4 (NVFP4)"
    registered_at: str                      # ISO timestamp

    # Classification
    model_family: Optional[str] = None      # "Qwen3"
    parameter_count: Optional[str] = None   # "32B"
    quantization: Optional[str] = None      # "FP4" | "FP8" | "native"

    # Sedcard (populated later by E³, Epoptis, manual)
    training_language: Optional[str] = None
    strengths: Optional[str] = None         # JSON array string
    response_time_avg: Optional[float] = None
    work_quality: Optional[float] = None
    reasoning_depth: Optional[str] = None
    notes: Optional[str] = None


@dataclass(frozen=True)
class RuntimeInstance:
    """Deployment + State + Agent Spec for a runtime profile. PK: runtime_profile_id."""

    runtime_profile_id: str                 # "vllm-qwen32b-fp4"
    model_id: str                           # FK → models.model_id
    runtime: str                            # "vllm" | "tensorrt" | "ollama" | "sglang"
    device: str                             # "spark"
    last_updated: str                       # ISO timestamp
    registered_at: str                      # ISO timestamp

    # Container
    container_image: Optional[str] = None
    container_name: Optional[str] = None
    runtime_version: Optional[str] = None

    # Network
    endpoint: Optional[str] = None          # "http://127.0.0.1:8001"
    health_url: Optional[str] = None
    port: Optional[int] = None

    # Lifecycle scripts
    start_script: Optional[str] = None
    stop_script: Optional[str] = None

    # Capabilities
    max_seq_len: Optional[int] = None
    capabilities: str = "{}"                # JSON string

    # Warmup
    warmup_prompt: str = "Hi"
    warmup_max_tokens: int = 8
    warmup_timeout_sec: int = 30

    # Agent Spec (C3 resolver config, NULL for Ollama)
    agent_spec: Optional[str] = None        # JSON string

    # Runtime state (mutable)
    runtime_status: str = "idle"            # idle | running | loading | error

    @property
    def capabilities_dict(self) -> dict[str, Any]:
        """Parse capabilities JSON to dict."""
        return json.loads(self.capabilities) if self.capabilities else {}

    @property
    def agent_spec_dict(self) -> Optional[dict[str, Any]]:
        """Parse agent_spec JSON to dict, or None."""
        return json.loads(self.agent_spec) if self.agent_spec else None


@dataclass(frozen=True)
class InstanceWithModel:
    """Joined view: RuntimeInstance + Model data. For M² /api/profiles, S2 lifecycle."""

    # Instance fields
    runtime_profile_id: str
    model_id: str
    runtime: str
    device: str
    last_updated: str
    registered_at: str
    container_image: Optional[str] = None
    container_name: Optional[str] = None
    runtime_version: Optional[str] = None
    endpoint: Optional[str] = None
    health_url: Optional[str] = None
    port: Optional[int] = None
    start_script: Optional[str] = None
    stop_script: Optional[str] = None
    max_seq_len: Optional[int] = None
    capabilities: str = "{}"
    warmup_prompt: str = "Hi"
    warmup_max_tokens: int = 8
    warmup_timeout_sec: int = 30
    agent_spec: Optional[str] = None
    runtime_status: str = "idle"

    # Model fields (from JOIN)
    display_name: str = ""
    model_family: Optional[str] = None
    parameter_count: Optional[str] = None
    quantization: Optional[str] = None

    @property
    def capabilities_dict(self) -> dict[str, Any]:
        """Parse capabilities JSON to dict."""
        return json.loads(self.capabilities) if self.capabilities else {}

    @property
    def agent_spec_dict(self) -> Optional[dict[str, Any]]:
        """Parse agent_spec JSON to dict, or None."""
        return json.loads(self.agent_spec) if self.agent_spec else None
