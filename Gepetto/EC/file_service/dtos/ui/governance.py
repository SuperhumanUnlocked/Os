# ---
# Header_Standard: "V1.4"
# Title: "S1 UI DTOs — Governance Surface"
# DocType: "Code"
# CodeType: "Component"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Dtos.Ui.Governance"
# FilePath: "Gepetto/EC/file_service/dtos/ui/governance.py"
# Layer: "Domain"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   UI-facing DTOs for the S1 governance surface (BL-051 AP-3).
#   GovernanceClientDTO is the curated projection of MK Governance client
#   state for the Ops UI; WorkspaceRootChangePreviewDTO is the response
#   shape of POST /ops/clients/{slot_id}/workspace_root/preview.
#   Purely structural at AP-3 — not yet consumed by endpoints.
# Version: "0.1.0"
# DocID: "bl051-ap3-dto-governance-001"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pydantic@>=2.0,<3.0"
# ---

"""S1 UI DTOs covering the governance surface (clients + workspace root)."""

from typing import List, Optional

from pydantic import BaseModel, ConfigDict, computed_field


class GovernanceClientDTO(BaseModel):
    """Curated UI projection of an MK Governance client.

    Field set follows BL-051 Concept §AP-3. Trust + boundary fields only —
    runtime/profile fields belong to the EC Registry surface and are
    exposed via S2 DTOs (RuntimeProfileDTO, ClientRuntimeStatusDTO).

    `is_bound` is derived from `display_name` (not a DB column): a slot
    is bound when an operator has assigned a display name to it. The
    derivation lives in the DTO so it appears in `model_dump()` /
    serialized JSON without a separate computation step at the call site.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "client_id": "external_1",
                    "display_name": "Claude (MCP)",
                    "client_type": "external",
                    "is_bound": True,
                    "read_auto_approve": True,
                    "write_auto_approve": False,
                    "workspace_root": "D:\\Lab",
                },
                {
                    "client_id": "external_3",
                    "display_name": None,
                    "client_type": "external",
                    "is_bound": False,
                    "read_auto_approve": False,
                    "write_auto_approve": False,
                    "workspace_root": None,
                },
            ]
        }
    )

    client_id: str
    display_name: Optional[str]
    client_type: str
    read_auto_approve: bool
    write_auto_approve: bool
    workspace_root: Optional[str]

    @computed_field  # type: ignore[prop-decorator]
    @property
    def is_bound(self) -> bool:
        """A slot is considered bound when it carries a display name."""
        return self.display_name is not None


class WorkspaceRootChangePreviewDTO(BaseModel):
    """Response shape for POST /ops/clients/{slot_id}/workspace_root/preview.

    Returned before the operator commits a workspace-root change. Exposes
    exactly the side-effects the UI must surface: which active session
    would be invalidated and which pending requests would be rejected
    (per BL-051 §2.5 workflow rules — Gemini Pass-1 #4 patch).
    """

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "current_root": "D:\\Lab",
                    "proposed_root": "D:\\Projects\\Gepetto",
                    "would_invalidate_active_session": True,
                    "affected_session_ids": ["sess_8f3a2c91"],
                },
                {
                    "current_root": "D:\\Lab",
                    "proposed_root": "D:\\Lab",
                    "would_invalidate_active_session": False,
                    "affected_session_ids": [],
                },
            ]
        }
    )

    current_root: Optional[str]
    proposed_root: str
    would_invalidate_active_session: bool
    affected_session_ids: List[str]
