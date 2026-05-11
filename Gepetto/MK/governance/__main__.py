"""Module entry point: ``python -m Gepetto.MK.governance <args...>``."""
# ---
# Header_Standard: "V1.4"
# Title: "MK Governance — Module Entry Point"
# DocType: "Code"
# CodeType: "CLI"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.Cli"
# FilePath: "Gepetto/MK/governance/__main__.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Module entry point for ``python -m Gepetto.MK.governance``.
#   Delegates to cli.main and exits with its return code.
# DocID: "bca6510a0b0000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.MK.Governance.Cli"
# DependsOn: []
# ---
from Gepetto.MK.governance.cli import main

raise SystemExit(main())
