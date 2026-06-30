# ---
# Header_Standard: "V1.4"
# Title: "File Service Per-Call Sanity Bounds"
# DocType: "Code"
# CodeType: "Contract"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Bounds"
# FilePath: "Gepetto/EC/file_service/bounds.py"
# Layer: "Contract"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Stdlib-only source for adapter-level per-call sanity bounds.
# Version: "0.1.0"
# DocID: "6f0f4c91dba54b4d91f7de8b26d61d2d"
# Visibility: "Visible"
# ---

"""Adapter-level per-call sanity bounds.

These values are source constants for HTTP/MCP adapter input rejection.
They are not governed read-volume limits and do not enforce file output size.
"""

MAX_DEPTH: tuple[int, int] = (0, 10)
MAX_RESULTS: tuple[int, int] = (1, 100)
CONTEXT_LINES: tuple[int, int] = (0, 10)
PATHS_LEN: tuple[int, int] = (1, 50)
LINES: tuple[int, int] = (1, 500)