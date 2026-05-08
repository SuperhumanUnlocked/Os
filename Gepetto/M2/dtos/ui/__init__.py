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
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   UI-facing DTOs for M2 Service. Pydantic-v2, contract-stable.
#   profiles.py covers /api/profiles (UnifiedProfileDTO) and
#   /api/worker/models (WorkerModelDTO). Both DTOs share the
#   profile/worker domain and live in one module by design.
#   /execute response contract is deferred to BL-064 (cross-service
#   discriminated union, Triangle-required).
# Version: "0.1.0"
# DocID: "bl061-dtos-ui-init-001"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pydantic@>=2.0,<3.0"
# ---

"""UI-facing DTOs for M2 Service (BL-061)."""

from Gepetto.M2.dtos.ui.profiles import (
    UnifiedProfileDTO,
    WorkerModelDTO,
)

__all__ = [
    "UnifiedProfileDTO",
    "WorkerModelDTO",
]
