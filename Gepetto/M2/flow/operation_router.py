# ---
# Header_Standard: "V1.4"
# Title: "Operation Router - Filesystem Operation Routing"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.M2.Flow.OperationRouter"
# FilePath: "Gepetto/M2/flow/operation_router.py"
# Layer: "Orchestration"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Experimental"
# Status: "Active"
# Summary: >
#   Routing node for filesystem operations from wire adapters
#   (MCP, HTTP). Consumes AccessService.check_access as policy
#   contract, dispatches to FileOperations, orchestrates
#   ConfirmationHub for write approvals. Transport-neutral.
#   Skeleton (BL-058 AP-1): route_read/route_write raise
#   NotImplementedError.
# DocID: "bl058-op-router-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.FileService.Core"
#   - "Gepetto.EC.FileService.FileOps"
#   - "Gepetto.M2.Flow.ConfirmationHub"
# DependsOn: []
# ---

"""Operation Router (BL-058 AP-1 Skeleton).

Public surface only -- routing logic begins in AP-2.
See workspace/BL-058_MCP_Adapter_Routing_Konsolidation.md (concept)
and workspace/BL-058_AP-1.md (this AP).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Optional

from Gepetto.EC.file_service.access_service import AccessService
from Gepetto.EC.file_service.file_ops import EditOperation, FileOperations
from Gepetto.M2.flow.confirmation_hub import ConfirmationHub


# Outcome literals (router-public; provisional, may converge in BL-05Z).
# Distinct from OperationResult.outcome (Hub state) and
# AccessDecision.status (policy decision).

ReadOutcome = Literal["success", "denied", "session_required", "error"]
"""Router-public read outcome. No `pending_confirmation` -- confirmation
is write-only; AP-2 must map it to error or denied."""

WriteOutcome = Literal["success", "denied", "pending_confirmation", "error"]
"""Router-public write outcome. `pending_confirmation` carries
Hub-issued request_id for adapter polling."""


# Param hierarchy (discriminated union).
# All params are frozen+slots; collection defaults use tuple, not list.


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
class TreeParams(ReadParams):
    path: str
    max_depth: int = 5
    exclude_patterns: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class WriteContentParams(WriteParams):
    """Params for `write` and `append`. Action string carries the mode."""
    path: str
    content: str


@dataclass(frozen=True, slots=True)
class EditParams(WriteParams):
    path: str
    edits: tuple[EditOperation, ...]
    dry_run: bool = False


@dataclass(frozen=True, slots=True)
class DeleteParams(WriteParams):
    path: str


# Result classes (transport-neutral).


@dataclass(frozen=True, slots=True)
class RoutedReadResult:
    """Read result. `data` is plain dict -- EC's FileOpResult must not
    leak across the M2/EC boundary."""
    outcome: ReadOutcome
    data: Optional[dict[str, Any]] = None
    failure_class: Optional[str] = None
    reason: Optional[str] = None
    diagnostics: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        """Serialize for adapter. Omits None fields and empty diagnostics.
        Diagnostics is defensively copied (frozen does not freeze nested
        containers)."""
        out: dict[str, Any] = {"outcome": self.outcome}
        if self.data is not None:
            out["data"] = self.data
        if self.failure_class is not None:
            out["failure_class"] = self.failure_class
        if self.reason is not None:
            out["reason"] = self.reason
        if self.diagnostics:
            out["diagnostics"] = dict(self.diagnostics)
        return out


@dataclass(frozen=True, slots=True)
class RoutedWriteResult:
    """Write result. `request_id` populated when outcome ==
    'pending_confirmation'."""
    outcome: WriteOutcome
    request_id: Optional[str] = None
    failure_class: Optional[str] = None
    reason: Optional[str] = None
    diagnostics: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        """Serialize for adapter. Defensive-copy discipline identical to
        RoutedReadResult."""
        out: dict[str, Any] = {"outcome": self.outcome}
        if self.request_id is not None:
            out["request_id"] = self.request_id
        if self.failure_class is not None:
            out["failure_class"] = self.failure_class
        if self.reason is not None:
            out["reason"] = self.reason
        if self.diagnostics:
            out["diagnostics"] = dict(self.diagnostics)
        return out


class OperationRouter:
    """Routing node for filesystem operations.

    Public API (Z1): only route_read + route_write. All future methods
    must be `_`-prefixed.

    AP-2 must add: (action, type(params)) cross-check; pending_confirmation
    mapping on read paths; S1-unavailable fail-closed (failure_class=
    's1_unavailable'). Adapter parsing is not trusted (Z2).
    """

    def __init__(
        self,
        access_service: AccessService,
        file_ops: FileOperations,
        confirmation_hub: ConfirmationHub,
    ) -> None:
        self._access_service = access_service
        self._file_ops = file_ops
        self._confirmation_hub = confirmation_hub

    def route_read(
        self,
        client_id: str,
        action: str,
        params: ReadParams,
    ) -> RoutedReadResult:
        raise NotImplementedError(
            "BL-058 AP-2: implement first vertical read slice"
        )

    def route_write(
        self,
        client_id: str,
        action: str,
        params: WriteParams,
    ) -> RoutedWriteResult:
        raise NotImplementedError(
            "BL-058 AP-2 or later: implement write slice"
        )
