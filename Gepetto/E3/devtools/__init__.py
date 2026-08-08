# ---
# Header_Standard: "V1.4"
# Title: "Development Lane Tooling"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.E3.DevTools"
# FilePath: "Gepetto/E3/devtools/__init__.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Preflight tooling for parallel development lanes: dependency-contract surface scan, execution provenance, central-environment fingerprinting."
# DocID: "devtools-init-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""Development-lane preflight tooling.

Three independent read-only checks, each usable as a library or a CLI:
``dep_surface`` (did this branch touch a dependency contract?),
``provenance`` (is this process actually running in its assigned lane?),
``env_guard`` (did a central environment change?). Nothing here mutates a
repository, an environment, or the process environment.
"""
