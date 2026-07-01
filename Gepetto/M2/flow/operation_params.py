# ---
# Header_Standard: "V1.4"
# Title: "Operation Params - Filesystem Operation Parameter Types"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.M2.Flow.OperationParams"
# FilePath: "Gepetto/M2/flow/operation_params.py"
# Layer: "Orchestration"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Canonical home for the routing parameter dataclasses (discriminated
#   union) consumed by OperationRouter, ActionRegistry, and the wire
#   adapters. Leaf module: depends only on file_ops.EditOperation.
# DocID: "bl070-op-params-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""Routing parameter dataclasses (discriminated union).

Leaf module: imports only EditOperation from EC's file_ops, and must not
import action_registry or operation_router (both reference it — importing
back would reintroduce the cycle). All params are frozen+slots; collection
defaults use tuple, not list.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from Gepetto.EC.file_service.file_ops import EditOperation


@dataclass(frozen=True, slots=True)
class OperationParams:
    """Discriminated-union base marker."""


@dataclass(frozen=True, slots=True)
class ReadParams(OperationParams):
    """Read-side marker."""


@dataclass(frozen=True, slots=True)
class WriteParams(OperationParams):
    """Write-side marker."""


@dataclass(frozen=True, slots=True)
class ListParams(ReadParams):
    path: str


@dataclass(frozen=True, slots=True)
class ReadFileParams(ReadParams):
    """Whole-file read: all lines, byte-capped. No max_lines slicing."""
    path: str


@dataclass(frozen=True, slots=True)
class StatParams(ReadParams):
    """Path metadata (existence/type/size/mtime). No content read, no volume
    budget — the O(1) stat carries no ClientLimits."""
    path: str


@dataclass(frozen=True, slots=True)
class ReadPreviewParams(ReadParams):
    path: str
    lines: int = 80


@dataclass(frozen=True, slots=True)
class ReadTailParams(ReadParams):
    path: str
    lines: int = 80


@dataclass(frozen=True, slots=True)
class ReadRangeParams(ReadParams):
    path: str
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class SearchContentParams(ReadParams):
    path: str
    query: str
    file_pattern: str = "*"
    max_results: int = 20
    context_lines: int = 2


@dataclass(frozen=True, slots=True)
class ReadMultiParams(ReadParams):
    paths: tuple[str, ...]
    lines: int = 80


@dataclass(frozen=True, slots=True)
class FindParams(ReadParams):
    """Name/glob file search (BL-082 AP-3). ``path`` is the search root
    (relative). Name/glob only -- no content match. Iterative, jailed, bounded;
    the scan/depth ceilings live in file_ops (bounds.py), not here."""
    path: str = "."
    pattern: str = "*"
    type: str = "any"
    max_results: int = 20


@dataclass(frozen=True, slots=True)
class TreeParams(ReadParams):
    path: str
    max_depth: int = 5
    # None => use file_ops default exclude list (__pycache__, .git, ...).
    # Empty tuple => explicit "no excludes". Distinct semantics; the
    # adapter is responsible for choosing between them based on whether
    # the caller passed exclude_patterns.
    exclude_patterns: Optional[tuple[str, ...]] = None


@dataclass(frozen=True, slots=True)
class WriteContentParams(WriteParams):
    """Params for `write` and `append`. Action string carries the mode."""
    path: str
    content: str


@dataclass(frozen=True, slots=True)
class EditDryRunParams(ReadParams):
    """Edit dry-run: computes content_after + diff without disk write.

    Routed via route_read because the operation is state-less from the
    target file's perspective (in-memory replace, no disk mutation).
    """
    path: str
    edits: tuple[EditOperation, ...]


@dataclass(frozen=True, slots=True)
class EditParams(WriteParams):
    path: str
    edits: tuple[EditOperation, ...]


@dataclass(frozen=True, slots=True)
class DeleteParams(WriteParams):
    path: str
