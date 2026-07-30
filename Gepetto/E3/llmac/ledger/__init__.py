# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Ledger"
# DocType: "Code"
# CodeType: "Package"
# System: "E3"
# Component: "Gepetto.E3.LLMAC.Ledger"
# FilePath: "Gepetto/E3/llmac/ledger/__init__.py"
# Layer: "Domain"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-30"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "The append-only assessment ledger: event contract, connection authorizer, writer, projector, effective-state reads."
# DocID: "e3-llmac-ledger-pkg-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""Events are the only truth here; every projection and every view is derived from them and
rebuildable from them alone. Nothing re-exports across module boundaries: a caller names the
module it depends on, so the write path and the read path never become one import.
"""
