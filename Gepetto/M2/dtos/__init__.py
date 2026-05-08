# ---
# Header_Standard: "V1.4"
# Title: "M2 DTO Package"
# DocType: "Code"
# CodeType: "Package"
# System: "Gepetto"
# Component: "Gepetto.M2.Dtos"
# FilePath: "Gepetto/M2/dtos/__init__.py"
# Layer: "Domain"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Root package for M2 Service DTOs. Contains the `ui/` sub-package with
#   contract-stable Pydantic models that M2 exposes to UI consumers.
#   Internal Pydantic classes (e.g. ExecuteRequest bound to /execute)
#   live next to the endpoint in service.py; this package is reserved
#   for the published UI contract.
# Version: "0.1.0"
# DocID: "bl061-dtos-init-001"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pydantic@>=2.0,<3.0"
# ---

"""M2 Service DTO package (BL-061)."""
