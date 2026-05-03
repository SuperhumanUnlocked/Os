# ---
# Header_Standard: "V1.4"
# Title: "S1 UI DTO Sub-Package"
# DocType: "Code"
# CodeType: "Package"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Dtos.Ui"
# FilePath: "Gepetto/EC/file_service/dtos/ui/__init__.py"
# Layer: "Domain"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   UI-facing DTOs for S1 Access Service. Pydantic-v2, contract-stable.
#   Each module groups DTOs by UI surface: governance.py covers the
#   /ops/clients and workspace-root surfaces; sessions.py covers
#   /ops/pending and /ops/sessions surfaces. UI consumes these DTOs;
#   it never imports internal Pydantic models from endpoint modules.
# Version: "0.1.0"
# DocID: "bl051-ap3-dtos-ui-init-001"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pydantic@>=2.0,<3.0"
# ---

"""UI-facing DTOs for S1 Access Service (BL-051 AP-3)."""

from Gepetto.EC.file_service.dtos.ui.governance import (
    GovernanceClientDTO,
    WorkspaceRootChangePreviewDTO,
)
from Gepetto.EC.file_service.dtos.ui.sessions import (
    ActiveSessionDTO,
    PendingRequestDTO,
)

__all__ = [
    "ActiveSessionDTO",
    "GovernanceClientDTO",
    "PendingRequestDTO",
    "WorkspaceRootChangePreviewDTO",
]
