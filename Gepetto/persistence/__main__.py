# ---
# Header_Standard: "V1.4"
# Title: "Persistence Module Entry"
# DocType: "Code"
# CodeType: "CLI"
# System: "Gepetto"
# Component: "Gepetto.Persistence"
# FilePath: "Gepetto/persistence/__main__.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: "Module entry for `python -m Gepetto.persistence`; delegates to cli.main()."
# DocID: "a1b2c3d4e5f67890123456789abc0008"
# Visibility: "Visible"
# Calls: ["Gepetto.Persistence"]
# DependsOn: ["Gepetto.Persistence"]
# ---
"""
Module entry point for ``python -m Gepetto.persistence``.

Delegates to :func:`Gepetto.persistence.cli.main` and propagates its
integer return value as the process exit code.
"""
from __future__ import annotations

from Gepetto.persistence.cli import main

raise SystemExit(main())
