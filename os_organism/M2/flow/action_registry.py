"""Action registry: SSOT for filesystem action classification.

ActionSpec carries exactly three fields; anything else (MCP annotations,
file_ops method mapping) lives where its layer allows.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from os_organism.M2.flow.operation_params import (
    DeleteParams,
    EditDryRunParams,
    EditParams,
    EditRangeParams,
    FindParams,
    ListParams,
    MoveParams,
    OperationParams,
    ReadFileParams,
    ReadMultiParams,
    ReadPreviewParams,
    ReadRangeParams,
    ReadTailParams,
    SearchContentParams,
    StatParams,
    TreeParams,
    WriteContentParams,
)


class ActionCategory(Enum):
    """Filesystem action category. Binary read/write model."""
    READ = "read"
    WRITE = "write"


@dataclass(frozen=True, slots=True)
class ActionSpec:
    """Classification record for a routable action.

    Exactly three fields; see module summary for the deliberate exclusions.
    """
    name: str
    category: ActionCategory
    params_type: type[OperationParams]


# The 17 routable actions. write+append share WriteContentParams; the
# action string dispatches the file_ops method. edit_dry_run is READ
# (state-less in-memory replace) but maps file-ops-side to edit_file.
#
# edit_range is WRITE even when its params carry dry_run=True: unlike
# edit_dry_run it must validate base_sha256 against the live file, so it is not
# state-less with respect to the target. The capability gate keys write
# governance off REGISTRY[action].category, so registering it here is what grants it the same
# approval gate as edit -- there is no second place that classifies a verb.
#
# move is WRITE and is the one action whose params carry no single `path`. It is
# registered here for that same reason: this is where a verb becomes governable
# at all. Registration does not expose it -- the capability gate's generic
# precheck refuses `move` outright; the router's move route prepares both
# endpoints as one operation (FileActionExecutor) before the single authorize.
REGISTRY: dict[str, ActionSpec] = {
    spec.name: spec
    for spec in (
        ActionSpec("read", ActionCategory.READ, ReadFileParams),
        ActionSpec("stat", ActionCategory.READ, StatParams),
        ActionSpec("find", ActionCategory.READ, FindParams),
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
        ActionSpec("edit_range", ActionCategory.WRITE, EditRangeParams),
        ActionSpec("delete", ActionCategory.WRITE, DeleteParams),
        ActionSpec("move", ActionCategory.WRITE, MoveParams),
    )
}
