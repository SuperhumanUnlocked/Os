# ---
# Header_Standard: "V1.4"
# Title: "Persistence CLI"
# DocType: "Code"
# CodeType: "CLI"
# System: "Gepetto"
# Component: "Gepetto.Persistence"
# FilePath: "Gepetto/persistence/cli.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Stub"
# Status: "Planned"
# Summary: "CLI entry point: python -m Gepetto.persistence (status, migrate, adopt, seed)."
# DocID: "a1b2c3d4e5f67890123456789abc0005"
# Visibility: "Visible"
# Calls: ["Gepetto.Persistence"]
# DependsOn: []
# ---
"""
Persistence CLI — `python -m Gepetto.persistence <command> [options]`.

Subcommands (Slice 0 Concept §3.9):
  status                       Show schema version of known DBs vs. expected.
  migrate up --db <n>          Apply pending migrations. [--dry-run] [--target N]
  adopt --db <n> --as-version  One-shot adoption with fingerprint check.
  seed --db <n>                Apply seed files. Refuses on non-empty target.
                               [--force]

Implementation lands in AP-7 (seed subcommand in AP-6).
"""
from __future__ import annotations
