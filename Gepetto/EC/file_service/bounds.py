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

DEFAULT_BYTE_CEILING is the one exception: a file_ops read-output safety cap
(not an adapter input bound). It closes the OOM window left by the historical
``ClientLimits.max_bytes == 0`` "unlimited" semantic — file_ops substitutes
this ceiling wherever max_bytes is 0. Env-overridable via
GEPETTO_READ_BYTE_CEILING; file_ops reads it as a module attribute at call
time, so the env override (and test monkeypatch) take effect.
"""

import os

MAX_DEPTH: tuple[int, int] = (0, 10)
MAX_RESULTS: tuple[int, int] = (1, 100)
CONTEXT_LINES: tuple[int, int] = (0, 10)
PATHS_LEN: tuple[int, int] = (1, 50)
LINES: tuple[int, int] = (1, 500)

# Hard ceiling on directory entries scanned during a single access_find walk.
# Internal scan-explosion guard (BL-082 AP-3), NOT a request parameter: the
# iterative os.scandir walk hard-breaks once this many entries have been
# scanned, so a pathological tree cannot turn find into an unbounded I/O walk.
# file_ops reads it as a module attribute at call time, so an env override (and
# test monkeypatch) take effect.
MAX_SCANNED_ENTRIES: int = int(
    os.environ.get("GEPETTO_FIND_MAX_SCANNED_ENTRIES", 1000)
)

# Default hard byte ceiling for file reads: 32 MiB.
DEFAULT_BYTE_CEILING: int = int(
    os.environ.get("GEPETTO_READ_BYTE_CEILING", 32 * 1024 * 1024)
)

# Aggregate byte ceiling for a whole-file access_read_multi batch: 64 MiB.
# Client-agnostic SYSTEM rail (BL-082 AP-4): the fail-fast pre-flight sums
# min(file_size, effective_per_file_cap) across the requested paths and rejects
# the whole call before reading any byte when the sum exceeds this. The
# per-client aggregate stays implicit (per-client max_bytes x PATHS_LEN) -- no
# governance field. Read as a module attribute at call time (env/monkeypatch).
BATCH_BYTE_CEILING: int = int(
    os.environ.get("GEPETTO_BATCH_BYTE_CEILING", 64 * 1024 * 1024)
)