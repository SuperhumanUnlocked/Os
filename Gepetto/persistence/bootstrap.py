# ---
# Header_Standard: "V1.4"
# Title: "Persistence Bootstrap Check"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.Persistence"
# FilePath: "Gepetto/persistence/bootstrap.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Stub"
# Status: "Planned"
# Summary: "Strict read-only preflight check against expected schema version."
# DocID: "a1b2c3d4e5f67890123456789abc0003"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""
Bootstrap — strict verification only. Never modifies state.

Implements the 6-state table from Slice 0 Concept §3.6:

  | DB state                 | version state     | Action            |
  | missing                  | -                 | abort -> migrate  |
  | empty                    | -                 | abort -> migrate  |
  | tables present           | _schema_version   | abort -> adopt    |
  |                          |   missing         |                   |
  | exists                   | == expected       | pass              |
  | exists                   | <  expected       | abort -> migrate  |
  | exists                   | >  expected       | abort (code old)  |

Returns pass/fail plus human-readable reason. No auto-create, no
auto-migrate, no auto-seed.

Implementation lands in AP-4.
"""
from __future__ import annotations
