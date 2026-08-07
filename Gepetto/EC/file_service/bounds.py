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
#   Adapter-level per-call sanity bounds. The five model-facing INPUT limits
#   (MAX_DEPTH, MAX_RESULTS, CONTEXT_LINES, PATHS_LEN, LINES) are DECLARED in
#   Gepetto.EC.Contracts.Domains.FileOps and re-exported here (BL-122 AP-2,
#   D5); the OUTPUT/safety caps below are still defined here.
# Version: "0.2.0"
# DocID: "6f0f4c91dba54b4d91f7de8b26d61d2d"
# Visibility: "Visible"
# DependsOn:
#   - "Gepetto.EC.Contracts.Domains.FileOps"
# ---

"""Adapter-level per-call sanity bounds.

Two kinds of value live under this name, and only one of them is defined here:

- Model-facing INPUT limits -- what a caller may ask for, enforced by
  REJECTING the call. Contract truth: declared in
  ``Gepetto.EC.contracts.domains.fileops`` and re-exported below. The runtime
  consumes the contract; the contract never imports the runtime (D5).
- OUTPUT / SAFETY caps -- what the system will produce or scan regardless of
  the request. Not model-facing, defined here: ``MAX_SCANNED_ENTRIES``,
  ``DEFAULT_BYTE_CEILING``, ``BATCH_BYTE_CEILING``.

The re-exported input limits are not governed read-volume limits and do not
enforce file output size.

DEFAULT_BYTE_CEILING is the one exception: a file_ops read-output safety cap
(not an adapter input bound). It closes the OOM window left by the historical
``ClientLimits.max_bytes == 0`` "unlimited" semantic — file_ops substitutes
this ceiling wherever max_bytes is 0. Env-overridable via
GEPETTO_READ_BYTE_CEILING; file_ops reads it as a module attribute at call
time, so the env override (and test monkeypatch) take effect.
"""

import os

# Model-facing INPUT constraints: declared in the contracts layer (D5) and
# re-exported here so every existing consumer keeps reading `bounds.<NAME>`
# and resolves the identical value. These are NOT defined here any more --
# edit Gepetto/EC/contracts/domains/fileops.py to change one. Re-exported as
# module attributes, so call-time reads (file_ops) and test monkeypatching of
# `bounds.<NAME>` behave exactly as before.
from Gepetto.EC.contracts.domains.fileops import (  # noqa: F401
    CONTEXT_LINES,
    LINES,
    MAX_DEPTH,
    MAX_RESULTS,
    PATHS_LEN,
)

# Hard ceiling on directory entries scanned during a single access_find walk.
# Internal scan-explosion guard, NOT a request parameter: the iterative
# os.scandir walk hard-breaks once this many entries have been scanned, so a
# pathological tree cannot turn find into an unbounded I/O walk. file_ops reads
# it as a module attribute at call time, so an env override (and test
# monkeypatch) take effect.
MAX_SCANNED_ENTRIES: int = int(
    os.environ.get("GEPETTO_FIND_MAX_SCANNED_ENTRIES", 1000)
)

DEFAULT_BYTE_CEILING: int = int(
    os.environ.get("GEPETTO_READ_BYTE_CEILING", 32 * 1024 * 1024)
)

# Aggregate byte ceiling for a whole-file access_read_multi batch: 64 MiB.
# Client-agnostic SYSTEM rail: the fail-fast pre-flight sums min(file_size,
# effective_per_file_cap) across the requested paths and rejects the whole call
# before reading any byte when the sum exceeds this. The per-client aggregate
# stays implicit (per-client max_bytes x PATHS_LEN) -- no governance field. Read
# as a module attribute at call time (env/monkeypatch).
BATCH_BYTE_CEILING: int = int(
    os.environ.get("GEPETTO_BATCH_BYTE_CEILING", 64 * 1024 * 1024)
)