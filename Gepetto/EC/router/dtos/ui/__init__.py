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
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   UI-facing DTOs for S2 Router. Pydantic-v2, contract-stable. Each
#   module groups DTOs by UI surface: runtime.py covers the per-profile
#   runtime/lifecycle surface (`/router/api/profiles`,
#   `/router/api/clients/{slot_id}/status`) and the heavy-status mediator
#   (`/router/api/heavy/status`). UI consumes these DTOs; it never
#   imports internal Pydantic models from `api/` or
#   `config/runtimes_schema.py`.
# Version: "0.1.0"
# DocID: "bl051-ap4-dtos-ui-init-001"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pydantic@>=2.0,<3.0"
# ---

"""UI-facing DTOs for S2 Router (BL-051 AP-4)."""

from Gepetto.EC.router.dtos.ui.runtime import (
    ActiveProfileDTO,
    ClientRuntimeStatusDTO,
    RuntimeProfileDTO,
    RuntimeStatusUiDTO,
)

__all__ = [
    "ActiveProfileDTO",
    "ClientRuntimeStatusDTO",
    "RuntimeProfileDTO",
    "RuntimeStatusUiDTO",
]
