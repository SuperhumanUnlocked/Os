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
# Summary: "Dataclasses for S0 Registry: Model, RuntimeInstance, InstanceWithModel, Device, Profile, ProfileWithDevice."
# DocID: "b1c2d3e4f5a6789012345678901bcdef"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""
S0 Registry Data Models.

Legacy (pre-BL-032, removed in AP-a2):
  - Model: identity + sedcard (1 per model)
  - RuntimeInstance: deployment + state + agent_spec (N per model)
  - InstanceWithModel: joined view for consumers (M², S2)

BL-032 (added in AP-a1):
  - Device: physical/logical compute node (1 per host)
  - Profile: unified identity + runtime config (replaces Model + execution_profiles.yaml)
  - ProfileWithDevice: joined view for UI/M² — resolves host/port through device
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Optional


# =====================================================================
# Legacy dataclasses (unchanged in AP-a1; removed/replaced in AP-a2)
# =====================================================================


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


# =====================================================================
# BL-032 dataclasses (added in AP-a1)
# =====================================================================


@dataclass(frozen=True)
class Device:
    """Physical or logical compute node. PK: device_id.

    Agent-Port is nullable: unknown/not-yet-configured devices are
    represented with port=None. Validation at connect-time, not schema-level.
    See WP_BL-032_Design.md §2.1.
    """

    device_id: str                          # "local1", "local2"
    display_name: str                       # "DGX Spark", "Home ProArt P16"
    host: str                               # IP or hostname
    type: str                               # "local" | "remote"
    registered_at: str                      # ISO timestamp
    port: Optional[int] = None              # Agent-Port (nullable)


@dataclass(frozen=True)
class Profile:
    """Unified model identity + runtime config.

    Replaces the combination of Model + RuntimeInstance + execution_profiles.yaml.

    PK: profile_id (INTEGER AUTOINCREMENT, internal anchor, never exposed).
    External identifier: profile_alias (e.g., 'local2.vllm.qwen32b').

    Fields are split into three groups:
      - Identity + FK (required)
      - Scraped from script headers (populated by sync-parser, AP-b3)
      - Authored via CLI (technical assessment, governance)
    """

    # Identity (required)
    profile_id: int                         # Internal PK
    profile_alias: str                      # "local2.vllm.qwen32b" — external identifier
    device_id: str                          # FK → devices.device_id
    model_alias: str                        # "qwen32b" — UI grouping key
    model_handle: str                       # "nvidia/Qwen3-32B-NVFP4" (HF-style)
    runtime: str                            # "vllm" | "tensorrt" | "ollama" | "sglang"
    registered_at: str                      # ISO timestamp

    # Scraped from script headers (optional until sync runs)
    container_image: Optional[str] = None   # "vllm:26.03.post1-py3"
    port: Optional[int] = None              # Runtime-Port, e.g. 8001
    cli_flags_json: str = "[]"              # list[str] — subprocess-style args

    # Authored via CLI
    display_name: Optional[str] = None      # "Qwen3 32B (NVFP4, Spark)"
    fc_parser: Optional[str] = None         # "hermes" | None
    max_tokens_default: Optional[int] = None
    context_allowed_json: str = "[]"        # list[int] — allowed max_tokens tiers
    capabilities_json: str = "{}"           # dict[str, bool|null] — triple-state
    worker_capable: bool = False
    chat_template: Optional[str] = None
    reasoning_parser: Optional[str] = None
    quirks_json: str = "{}"                 # dict[str, Any] — snake_case keys

    # Sync metadata
    last_synced_at: Optional[str] = None

    @property
    def cli_flags(self) -> list[str]:
        """Parse cli_flags_json to list of strings."""
        return json.loads(self.cli_flags_json) if self.cli_flags_json else []

    @property
    def context_allowed(self) -> list[int]:
        """Parse context_allowed_json to sorted list of allowed max_tokens tiers."""
        return json.loads(self.context_allowed_json) if self.context_allowed_json else []

    @property
    def capabilities(self) -> dict[str, Optional[bool]]:
        """Parse capabilities_json to dict with triple-state values.

        Values: True (verified positive), False (verified negative),
        None (not yet evaluated).
        """
        return json.loads(self.capabilities_json) if self.capabilities_json else {}

    @property
    def quirks(self) -> dict[str, Any]:
        """Parse quirks_json to dict.

        Keys are snake_case machine-readable (contract);
        values are human-readable configuration.
        Unknown keys are silently tolerated (forward-compat).
        """
        return json.loads(self.quirks_json) if self.quirks_json else {}


@dataclass(frozen=True)
class ProfileWithDevice:
    """Joined view: Profile + Device.

    Used by UI (display names) and M² (endpoint resolution via device host/port).
    Device fields are prefixed with `device_` to avoid collision with Profile
    fields of the same name (notably `port`: Profile.port = runtime port,
    device_port = agent port).
    """

    # Profile fields (mirror of Profile dataclass)
    profile_id: int
    profile_alias: str
    device_id: str
    model_alias: str
    model_handle: str
    runtime: str
    registered_at: str

    # Device fields (from JOIN), with `device_` prefix
    device_display_name: str
    device_host: str
    device_type: str                        # "local" | "remote"

    # Profile optional fields
    container_image: Optional[str] = None
    port: Optional[int] = None              # Runtime-Port (not Agent-Port!)
    cli_flags_json: str = "[]"
    display_name: Optional[str] = None
    fc_parser: Optional[str] = None
    max_tokens_default: Optional[int] = None
    context_allowed_json: str = "[]"
    capabilities_json: str = "{}"
    worker_capable: bool = False
    chat_template: Optional[str] = None
    reasoning_parser: Optional[str] = None
    quirks_json: str = "{}"
    last_synced_at: Optional[str] = None

    # Device optional fields
    device_port: Optional[int] = None       # Agent-Port (nullable)

    @property
    def cli_flags(self) -> list[str]:
        """Parse cli_flags_json to list of strings."""
        return json.loads(self.cli_flags_json) if self.cli_flags_json else []

    @property
    def context_allowed(self) -> list[int]:
        """Parse context_allowed_json to sorted list of allowed max_tokens tiers."""
        return json.loads(self.context_allowed_json) if self.context_allowed_json else []

    @property
    def capabilities(self) -> dict[str, Optional[bool]]:
        """Parse capabilities_json to dict with triple-state values."""
        return json.loads(self.capabilities_json) if self.capabilities_json else {}

    @property
    def quirks(self) -> dict[str, Any]:
        """Parse quirks_json to dict."""
        return json.loads(self.quirks_json) if self.quirks_json else {}
