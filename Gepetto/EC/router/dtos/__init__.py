# ---
# Header_Standard: "V1.4"
# Title: "S2 DTO Package"
# DocType: "Code"
# CodeType: "Package"
# System: "Gepetto"
# Component: "Gepetto.EC.Router.Dtos"
# FilePath: "Gepetto/EC/router/dtos/__init__.py"
# Layer: "Domain"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Root package for S2 Router DTOs. Contains the `ui/` sub-package with
#   contract-stable Pydantic models that S2 exposes to UI consumers.
#   Internal Pydantic classes (e.g. request/response models bound to
#   FastAPI endpoints under `api/` and `config/runtimes_schema.py`) live
#   next to their endpoints; this package is reserved for the published
#   UI contract introduced by BL-051.
# Version: "0.1.0"
# DocID: "bl051-ap4-dtos-init-001"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pydantic@>=2.0,<3.0"
# ---

"""Root package for S2 Router UI DTOs (BL-051 AP-4)."""
