# ---
# Header_Standard: "V1.4"
# Title: "E3 Comms Harness"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.E3.CommsHarness"
# FilePath: "Gepetto/E3/comms_harness/__init__.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Offline measurement harness for the content Gepetto sends to local LLMs
#   (BL-123 Phase A). Captures the real worker and MCP payloads from the live
#   code paths, counts bytes by one frozen method, tokenizes offline, and diffs
#   two measurements under the BL-123 hazard rules. Zero production instrumentation.
# DocID: "gepetto-e3-commsharness-package-v1"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""E3 communication-budget measurement harness (BL-123 Phase A).

Four commands, each runnable as ``python -m Gepetto.E3.comms_harness.<name>``:

  capture   assemble the real worker/MCP payloads via the live code paths
  measure   bytes per segment, one frozen serialization method
  tokenize  offline token counts per segment (needs a local HF tokenizer dir)
  diff      compare two measurements per channel, hazard rules enforced

Invariant: `capture` mirrors `worker_loop.py` assembly bit-identically. Any
change to that assembly invalidates every stored measurement. See README.md.
"""
