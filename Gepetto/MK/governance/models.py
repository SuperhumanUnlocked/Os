# ---
# Header_Standard: "V1.4"
# Title: "MK Governance Domain Models"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.Models"
# FilePath: "Gepetto/MK/governance/models.py"
# Layer: "Data"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: >
#   Typed domain models for MK/governance.db. Frozen ``Client`` dataclass
#   matches the clients-table row schema per Concept §3.8 / Charter v0.7
#   §3.3. Consumed by MKStore (A-3) and downstream (PolicyEngine, S1 DTOs).
# DocID: "bca6510a020000000000000000000000"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""MK governance domain models (BL-046 Slice 1)."""

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class Client:
    """Typed row representation of MK/governance.db ``clients``.

    Field set is the closed surface exposed to consumers. DB-housekeeping
    columns (``created_at``, ``updated_at``, ``updated_by``) are intentionally
    not mirrored here — they are write-internal to GovernanceTooling.
    """

    client_id: str
    display_name: Optional[str]
    client_type: str
    policy_role: Optional[str]
    visible_in_ui: bool
    active_profile_id: Optional[str]
    max_lines: Optional[int]
    max_bytes: Optional[int]
    allow_full_file: bool
    read_auto_approve: bool
    write_auto_approve: bool
    ollama_authorized: bool
    worker_authorized: bool
    governance_authorized: bool
    registry_authorized: bool
    description: Optional[str]
    workspace_root: Optional[str]
