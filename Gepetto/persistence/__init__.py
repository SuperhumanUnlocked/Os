# ---
# Header_Standard: "V1.4"
# Title: "Gepetto Persistence Framework"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.Persistence"
# FilePath: "Gepetto/persistence/__init__.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Package init for the persistence framework (runner, bootstrap, adopt, CLI)."
# DocID: "a1b2c3d4e5f67890123456789abc0001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""
Gepetto Persistence Framework.

Provides schema versioning, migration execution, read-only bootstrap
verification, and adoption of pre-existing databases for Gepetto OS
system databases.

Scope: system databases only (see Charter KR-18). Not used for
knowledge databases.

Design: workspace/BL-046_Slice0_Concept.md (v0.4).
Charter:  workspace/BL-046_Charter.md (v0.6).
"""
