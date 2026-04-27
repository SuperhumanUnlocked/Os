# ---
# Header_Standard: "V1.4"
# Title: "Data-Pumps Package"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry.DataPumps"
# FilePath: "Gepetto/EC/registry/data_pumps/__init__.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Phase-1 backfill pumps for BL-046 Slice 2 Compact. Each pump fills new
#   schema-v3 columns from existing data sources. Reports under
#   Z_Archiv/BL-046_Slice2_Compact_backup/pump_reports/.
# DocID: "bcb046090100000000000000000000a1"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""Data pumps for BL-046 Slice 2 Compact Phase 1.

Each pump module exposes a ``run(db_path, mk_db_path, report_path) ->
PumpReport`` entry point and a ``__main__`` block for direct CLI invocation.

Convention:
    - Rerun-safe: writes use ``WHERE <col> IS NULL`` filters, never blind.
    - Report per run: Markdown report regenerated each invocation, name
      includes timestamp.
    - Exit code: 0 on success (incl. partial backfill with reported
      anomalies), 1 only on infrastructure failure (DB unreachable, etc.).
"""
