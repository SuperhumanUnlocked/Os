# ---
# Header_Standard: "V1.4"
# Title: "Persistence Adopt"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.Persistence"
# FilePath: "Gepetto/persistence/adopt.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Stub"
# Status: "Planned"
# Summary: "One-shot adoption of pre-existing DBs with refusal + fingerprint verification."
# DocID: "a1b2c3d4e5f67890123456789abc0004"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""
Adopt — bring a pre-existing database under framework control.

Two-layer defense (Slice 0 Concept §3.7):
  1. Refusal layer: reject if _schema_version already exists and is non-empty.
  2. Fingerprint layer: dump sqlite_schema, compare against expected schema
     from the referenced migration file. Byte-identical after whitespace
     and quoting normalization. Reject with diff on mismatch.

On success: insert exactly one row into _schema_version. No data movement,
no seeding, no transformation.

Implementation lands in AP-5.
"""
from __future__ import annotations
