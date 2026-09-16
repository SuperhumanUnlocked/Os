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

from Gepetto.EC.contracts.tool_catalog import param_default as _DEF
from Gepetto.EC.file_service.file_ops import EditOperation

# Parameter defaults are sourced from the canonical catalog declaration
# (BL-122 AP-5, C=P=R) rather than re-typed here, so a default has exactly one
# authoritative site across catalog, both adapters and this routing layer.
# Every value below is an immutable scalar, so sharing the declared object is
# safe for frozen dataclass defaults.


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
    lines: int = _DEF("access_read_preview", "lines")


@dataclass(frozen=True, slots=True)
class ReadTailParams(ReadParams):
    path: str
    lines: int = _DEF("access_read_tail", "lines")


@dataclass(frozen=True, slots=True)
class ReadRangeParams(ReadParams):
    path: str
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class SearchContentParams(ReadParams):
    path: str
    query: str
    file_pattern: str = _DEF("access_search_content", "file_pattern")
    max_results: int = _DEF("access_search_content", "max_results")
    context_lines: int = _DEF("access_search_content", "context_lines")


@dataclass(frozen=True, slots=True)
class ReadMultiParams(ReadParams):
    paths: tuple[str, ...]
    lines: int = _DEF("access_read_multi", "lines")


@dataclass(frozen=True, slots=True)
class FindParams(ReadParams):
    """Name/glob file search. ``path`` is the search root
    (relative). Name/glob only -- no content match. Iterative, jailed, bounded;
    the scan/depth ceilings live in file_ops (bounds.py), not here."""
    path: str = _DEF("access_find", "path")
    pattern: str = _DEF("access_find", "pattern")
    type: str = _DEF("access_find", "type")
    max_results: int = _DEF("access_find", "max_results")


@dataclass(frozen=True, slots=True)
class TreeParams(ReadParams):
    path: str
    # Was a local literal 5 while catalog/MCP/HTTP all declared 3 -- a sixth
    # divergent site, found by this AP's sweep and not in the AP-2/AP-3
    # residual tables. Unreachable in production (both adapters always pass
    # max_depth explicitly), so collapsing it to the canonical value changes
    # no live behaviour.
    max_depth: int = _DEF("access_tree", "max_depth")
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
class EditRangeParams(WriteParams):
    """Stale-safe line-range replacement (BL-084 AP-1).

    `base_sha256` is the caller's proof of what it last observed -- a
    read_file / read_range `file_sha256`, or a prior edit's `source_sha256`.
    It is not optional and has no default: a base token that could be omitted
    would make the stale-safety opt-in, which is the same as absent.

    `dry_run` lives HERE rather than in a separate read-side params class (the
    shape `edit` uses via EditDryRunParams) because a range edit's dry run must
    answer against the same base check as the real thing -- a preview computed
    without validating the base would preview an edit that cannot be applied.
    The action stays WRITE for both; the router returns before mutating.
    """
    path: str
    start: int
    end: int
    replacement: str
    base_sha256: str
    dry_run: bool = False


@dataclass(frozen=True, slots=True)
class DeleteParams(WriteParams):
    path: str


@dataclass(frozen=True, slots=True)
class MoveParams(WriteParams):
    """Governed move/rename: ONE operation over TWO endpoints (BL-084/D3).

    The only params type in this union with no `path` field, and that is the
    point -- a Move authorized as a single-path write would be authorized
    against one of its two endpoints. The Router must therefore intercept this
    type before the `_HasPath` cast the other write shapes rely on, and
    AccessService answers it through `check_move_access`, not `check_access`.

    `dry_run` rides HERE for EditRangeParams' reason: the checks a dry run
    reports (both endpoints in the workspace, neither leaf a link, the
    destination's state, both fingerprints) are the same checks the real move
    makes, so a preview computed without them would preview a move that cannot
    be performed. The action stays WRITE for both; execution returns before
    mutating.
    """
    source_path: str
    destination_path: str
    overwrite: bool = _DEF("access_move", "overwrite")
    dry_run: bool = _DEF("access_move", "dry_run")
