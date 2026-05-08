# ---
# Header_Standard: "V1.4"
# Title: "M2 UI DTOs — Profiles Surface"
# DocType: "Code"
# CodeType: "Component"
# System: "Gepetto"
# Component: "Gepetto.M2.Dtos.Ui.Profiles"
# FilePath: "Gepetto/M2/dtos/ui/profiles.py"
# Layer: "Domain"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   UI-facing DTOs for the M2 profile and worker-model surfaces (BL-061).
#   UnifiedProfileDTO is the curated projection for GET /api/profiles —
#   merged DB-backed profiles (vllm/trt/sglang) plus live Ollama list.
#   WorkerModelDTO is the curated projection for GET /api/worker/models —
#   worker-eligible RuntimeInstances filtered by worker_capable.
#   Both DTOs live in one file because they share the profile/worker
#   domain. /execute response contract is BL-064 (cross-service union).
# Version: "0.1.0"
# DocID: "bl061-dto-profiles-001"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pydantic@>=2.0,<3.0"
# ---

"""M2 UI DTOs covering /api/profiles and /api/worker/models."""

from typing import List, Optional

from pydantic import BaseModel, ConfigDict


class UnifiedProfileDTO(BaseModel):
    """Curated UI projection of an M2 unified profile.

    Field set follows BL-051 Concept §AP-3 / Phase 3.1 contract
    (`_build_profiles_from_registry` + `_build_ollama_profiles`).
    Profiles served by /m2/api/profiles are the union of DB-backed
    Heavy runtimes (vllm/trt/sglang, sourced from `runtime_instances`)
    and live Ollama discovery (sourced from Spark Agent).

    `capabilities` is **semantic**, derived from `worker_capable`:
    `["chat", "worker"]` if worker-capable, `["chat"]` otherwise.
    Ollama profiles are always `["chat"]` (Charter §8.5).

    `worker_ready` is the runtime gate for chat enablement: True only
    when the underlying instance is worker-capable AND S5 is reachable.
    Ollama profiles are always `worker_ready=False` (never a worker
    target). Field surface is stable for UI consumers; structural
    changes go via DTO version bump.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "model_id": "nvidia/Qwen3-8B-NVFP4",
                    "display_name": "Qwen3-8B-NVFP4",
                    "runtime": "vllm",
                    "device": "spark",
                    "runtime_profile_id": "vllm-qwen8b-nvfp4",
                    "runtime_status": "running",
                    "max_seq_len": 32768,
                    "capabilities": ["chat", "worker"],
                    "governance_status": "recommended",
                    "context_limit": 32768,
                    "max_tokens": 4096,
                    "worker_ready": True,
                },
                {
                    "model_id": "qwen2.5:32b",
                    "display_name": "qwen2.5:32b",
                    "runtime": "ollama",
                    "device": "spark",
                    "runtime_profile_id": None,
                    "runtime_status": "available",
                    "max_seq_len": None,
                    "capabilities": ["chat"],
                    "governance_status": None,
                    "context_limit": None,
                    "max_tokens": None,
                    "worker_ready": False,
                },
            ]
        }
    )

    model_id: str
    display_name: str
    runtime: str
    device: str
    runtime_profile_id: Optional[str]
    runtime_status: str
    max_seq_len: Optional[int]
    capabilities: List[str]
    governance_status: Optional[str]
    context_limit: Optional[int]
    max_tokens: Optional[int]
    worker_ready: bool


class WorkerModelDTO(BaseModel):
    """Curated UI projection of a worker-eligible model.

    Field set follows BL-051 Phase 3.1 contract (`worker_models_endpoint`
    in service.py). Source is `runtime_instances` filtered by
    `worker_capable=True AND runtime != 'ollama'` (Charter §8.5: Ollama
    is never a worker target).

    `status` mirrors `runtime_instances.worker_status` with `"unknown"`
    fallback when NULL. `max_tokens` defaults to 4096 when the column
    is NULL. `temperature` defaults to 0 when NULL. `context_limit`
    is `worker_context_limit` directly (NULL allowed).

    `worker_ready` reflects S5 reachability; rows are pre-filtered to
    worker-capable, so the per-row check collapses to `s5_online`.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "model_id": "nvidia/Qwen3-8B-NVFP4",
                    "status": "recommended",
                    "max_tokens": 4096,
                    "temperature": 0.0,
                    "context_limit": 32768,
                    "worker_ready": True,
                },
                {
                    "model_id": "nvidia/Qwen3-32B-NVFP4",
                    "status": "unknown",
                    "max_tokens": 4096,
                    "temperature": 0.0,
                    "context_limit": None,
                    "worker_ready": False,
                },
            ]
        }
    )

    model_id: str
    status: str
    max_tokens: int
    temperature: float
    context_limit: Optional[int]
    worker_ready: bool
