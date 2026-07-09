# ---
# Header_Standard: "V1.4"
# Title: "M2 UI DTO Sub-Package"
# DocType: "Code"
# CodeType: "Package"
# System: "Gepetto"
# Component: "Gepetto.M2.Dtos.Ui"
# FilePath: "Gepetto/M2/dtos/ui/__init__.py"
# Layer: "Domain"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   UI-facing DTOs for M2 Service. Pydantic-v2, contract-stable.
#   profiles.py covers /api/profiles (UnifiedProfileDTO) and
#   /api/worker/models (WorkerModelDTO). Both DTOs share the
#   profile/worker domain and live in one module by design.
#   execute.py covers POST /execute (BL-064): discriminated success union
#   (worker/chat) + worker diagnostics block + unified ExecuteErrorDTO.
# Version: "0.1.0"
# DocID: "bl061-dtos-ui-init-001"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pydantic@>=2.0,<3.0"
# ---

from Gepetto.M2.dtos.ui.profiles import (
    UnifiedProfileDTO,
    WorkerModelDTO,
)
from Gepetto.M2.dtos.ui.execute import (
    ExecuteChatResultDTO,
    ExecuteErrorDTO,
    ExecuteResponse,
    ExecuteResultStatusDTO,
    ExecuteWorkerResultDTO,
    WorkerDiagnosticsDTO,
)

__all__ = [
    "UnifiedProfileDTO",
    "WorkerModelDTO",
    "ExecuteResponse",
    "ExecuteWorkerResultDTO",
    "ExecuteChatResultDTO",
    "ExecuteErrorDTO",
    "ExecuteResultStatusDTO",
    "WorkerDiagnosticsDTO",
]
