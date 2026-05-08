# ---
# Header_Standard: "V1.4"
# Title: "S1 DTO Package"
# DocType: "Code"
# CodeType: "Package"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Dtos"
# FilePath: "Gepetto/EC/file_service/dtos/__init__.py"
# Layer: "Domain"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Root package for S1 Access Service DTOs. Contains the `ui/` sub-package
#   with contract-stable Pydantic models that S1 exposes to UI consumers.
#   Internal Pydantic classes (e.g. request/response models bound to FastAPI
#   endpoints) live next to their endpoints; this package is reserved for
#   the published UI contract.
# Version: "0.1.0"
# DocID: "bl051-ap3-dtos-init-001"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pydantic@>=2.0,<3.0"
# ---

"""S1 Access Service DTO package (BL-051 AP-3)."""
