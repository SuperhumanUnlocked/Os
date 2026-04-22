# ---
# Header_Standard: "V1.4"
# Title: "Migration Runner"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.Persistence"
# FilePath: "Gepetto/persistence/runner.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Stub"
# Status: "Planned"
# Summary: "MigrationRunner: discovers and applies pending SQL migrations in numeric order."
# DocID: "a1b2c3d4e5f67890123456789abc0002"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""
MigrationRunner — custom minimal migration runner (stdlib sqlite3 only).

Responsibilities:
  - Discover NNN_<desc>.sql files in a migrations directory.
  - Read current schema version from _schema_version (MAX(version); empty = 0).
  - Apply pending migrations in numeric order, one transaction per migration.
  - Record each applied version with applied_at + description.
  - Halt on error. No down-migrations, no branch revisions.

Implementation lands in AP-3.
"""
from __future__ import annotations
