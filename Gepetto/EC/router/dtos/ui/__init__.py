# ---
# Header_Standard: "V1.4"
# Title: "S2 UI DTO Sub-Package"
# DocType: "Code"
# CodeType: "Package"
# System: "Gepetto"
# Component: "Gepetto.EC.Router.Dtos.Ui"
# FilePath: "Gepetto/EC/router/dtos/ui/__init__.py"
# Layer: "Domain"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   UI-facing DTOs for S2 Router. Pydantic-v2, contract-stable. Each
#   module groups DTOs by UI surface: runtime.py covers the per-profile
#   runtime/lifecycle surface (`/router/api/profiles`,
#   `/router/api/clients/{slot_id}/status`), the heavy-status response
#   (`/router/api/heavy/status`), the heavy lifecycle responses
#   (`/router/api/heavy/profiles`, `/router/api/heavy/load`,
#   `/router/api/heavy/stop`, `/router/api/heavy/refresh`,
#   `/router/api/heavy/resolve-preview`), plus the Ollama daemon surface
#   (`/router/api/ollama/*`) and the models surface
#   (`/router/api/models`). UI consumes these DTOs; it never
#   imports internal Pydantic models from `api/` or
#   `config/runtimes_schema.py`.
# Version: "0.1.0"
# DocID: "dtos-ui-init-001"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pydantic"
# ---

"""UI-facing DTOs for S2 Router."""

from Gepetto.EC.router.dtos.ui.runtime import (
    ActiveProfileDTO,
    ClientRuntimeStatusDTO,
    DeployReasonDTO,
    DesiredStateWarning,
    EngineInfo,
    HeavyLoadResponse,
    HeavyProfileResponse,
    HeavyProfilesResponse,
    HeavyRefreshResponse,
    HeavyResolvePreviewResponse,
    HeavyStopResponse,
    ModelsResponse,
    OllamaDaemonStartResponse,
    OllamaDaemonStatusResponse,
    OllamaDaemonStopResponse,
    OllamaModelResponse,
    OllamaModelsResponse,
    RuntimeProfileDTO,
    RuntimeStatusUiDTO,
)

__all__ = [
    "ActiveProfileDTO",
    "ClientRuntimeStatusDTO",
    "DeployReasonDTO",
    "DesiredStateWarning",
    "EngineInfo",
    "HeavyLoadResponse",
    "HeavyProfileResponse",
    "HeavyProfilesResponse",
    "HeavyRefreshResponse",
    "HeavyResolvePreviewResponse",
    "HeavyStopResponse",
    "ModelsResponse",
    "OllamaDaemonStartResponse",
    "OllamaDaemonStatusResponse",
    "OllamaDaemonStopResponse",
    "OllamaModelResponse",
    "OllamaModelsResponse",
    "RuntimeProfileDTO",
    "RuntimeStatusUiDTO",
]
