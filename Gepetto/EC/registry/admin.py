# ---
# Header_Standard: "V1.4"
# Title: "S0 Registry Admin CLI (deprecated entry point)"
# DocType: "Code"
# CodeType: "CLI"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry"
# FilePath: "Gepetto/EC/registry/admin.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Compatibility shim — forwards to Gepetto.EC.registry.cli."
# DocID: "b2c3d4e5f6a7890123456789012bcde2"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: []
# ---
"""
S0 Registry Admin — DEPRECATED entry point.

Renamed to Gepetto.EC.registry.cli in BL-046 Slice 2 Compact Phase 2.3.
This module remains as a thin forwarder so that older scripts and aliases
that invoke `python -m Gepetto.EC.registry.admin <cmd>` keep working.

Drop scheduled for: BL-046 Slice 2 Compact Phase 5 (cleanup).
"""
from __future__ import annotations

import sys

from Gepetto.EC.registry.cli import main


if __name__ == "__main__":
    sys.exit(main())
