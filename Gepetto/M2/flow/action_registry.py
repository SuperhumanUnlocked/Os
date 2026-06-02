# ---
# Header_Standard: "V1.4"
# Title: "Action Registry - Filesystem Action Classification SSOT"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.M2.Flow.ActionRegistry"
# FilePath: "Gepetto/M2/flow/action_registry.py"
# Layer: "Orchestration"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Single source of truth for filesystem action classification: name,
#   READ/WRITE category, and the expected param dataclass. Consumed by
#   AccessService (gate + read/write branching) and OperationRouter
#   (param-type validation). MCP annotations and file_ops method mapping
#   are deliberately NOT here (layering: M2/flow stays MCP-free; edit /
#   edit_dry_run are not 1:1 to a file_ops method).
# DocID: "bl070-action-registry-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""Action registry (BL-070 AP-C).

Replaces five scattered, comment-synchronized classification sites
(VALID_ACTIONS, is_read_action tuple, write-branch tuple in access_service;
_READ_PARAM_TYPES / _WRITE_PARAM_TYPES in operation_router) with one
REGISTRY. ActionSpec carries exactly three fields; anything else (MCP
annotations, file_ops method) lives where its layer allows.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from Gepetto.M2.flow.operation_params import (
    DeleteParams,
    EditDryRunParams,
    EditParams,
    ListParams,
    OperationParams,
    ReadFileParams,
    ReadMultiParams,
    ReadPreviewParams,
    ReadRangeParams,
    ReadTailParams,
    SearchContentParams,
    TreeParams,
    WriteContentParams,
)


class ActionCategory(Enum):
    """Filesystem action category. Binary read/write model."""
    READ = "read"
    WRITE = "write"


@dataclass(frozen=True, slots=True)
class ActionSpec:
    """Classification record for a routable filesystem action.

    Exactly three fields. file_ops method mapping and MCP annotations are
    intentionally excluded (see module summary).
    """
    name: str
    category: ActionCategory
    params_type: type[OperationParams]


# The 13 routable actions. write+append share WriteContentParams; the
# action string dispatches the file_ops method. edit_dry_run is READ
# (state-less in-memory replace) but maps file-ops-side to edit_file.
REGISTRY: dict[str, ActionSpec] = {
    spec.name: spec
    for spec in (
        ActionSpec("read", ActionCategory.READ, ReadFileParams),
        ActionSpec("list", ActionCategory.READ, ListParams),
        ActionSpec("read_preview", ActionCategory.READ, ReadPreviewParams),
        ActionSpec("read_tail", ActionCategory.READ, ReadTailParams),
        ActionSpec("read_range", ActionCategory.READ, ReadRangeParams),
        ActionSpec("search_content", ActionCategory.READ, SearchContentParams),
        ActionSpec("read_multi", ActionCategory.READ, ReadMultiParams),
        ActionSpec("tree", ActionCategory.READ, TreeParams),
        ActionSpec("edit_dry_run", ActionCategory.READ, EditDryRunParams),
        ActionSpec("write", ActionCategory.WRITE, WriteContentParams),
        ActionSpec("append", ActionCategory.WRITE, WriteContentParams),
        ActionSpec("edit", ActionCategory.WRITE, EditParams),
        ActionSpec("delete", ActionCategory.WRITE, DeleteParams),
    )
}
