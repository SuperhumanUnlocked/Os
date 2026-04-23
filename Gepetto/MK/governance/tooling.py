# ---
# Header_Standard: "V1.4"
# Title: "GovernanceTooling — Write API for MK/governance.db"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.Tooling"
# FilePath: "Gepetto/MK/governance/tooling.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Concept"
# Status: "Draft"
# Summary: >
#   Sole writer for MK/governance.db. All state changes funnel through this
#   class (single-writer invariant, Charter v0.7 §2 / KR-15). Callers:
#   governance CLI (A-5), S1 /ops/clients handler (C-3), migration CLI
#   (A-6). STUB — setter impls in A-4, migrate_from_yaml in A-6.
# DocID: "bca6510a040000000000000000000000"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""GovernanceTooling — sole writer for MK/governance.db (BL-046 Slice 1).

STUB: signatures per Concept §3.9. Setter implementations in AP A-4;
``migrate_from_yaml`` in AP A-6.
"""

from pathlib import Path
from typing import Optional


class GovernanceTooling:
    """Sole writer for MK/governance.db.

    All state-changing operations on governance data route through this
    class (single-writer invariant, Charter v0.7 §2 / KR-15). No other
    code path writes SQL to ``governance.db`` directly.
    """

    def __init__(self, db_path: Path) -> None:
        raise NotImplementedError("A-4")

    def set_display_name(self, slot: str, name: Optional[str]) -> None:
        raise NotImplementedError("A-4")

    def set_approval(
        self,
        slot: str,
        *,
        read: Optional[bool] = None,
        write: Optional[bool] = None,
    ) -> None:
        raise NotImplementedError("A-4")

    def set_active_profile(self, slot: str, profile_id: Optional[str]) -> None:
        raise NotImplementedError("A-4")

    def set_limits(
        self,
        slot: str,
        *,
        max_lines: Optional[int] = None,
        max_bytes: Optional[int] = None,
        allow_full_file: Optional[bool] = None,
    ) -> None:
        raise NotImplementedError("A-4")

    def set_authz_flag(self, slot: str, flag: str, value: bool) -> None:
        raise NotImplementedError("A-4")

    def clear_slot(self, slot: str) -> None:
        raise NotImplementedError("A-4")

    def migrate_from_yaml(
        self,
        yaml_path: Path,
        *,
        client_settings_db: Optional[Path] = None,
        force: bool = False,
        actor: str = "migration",
    ) -> dict:
        raise NotImplementedError("A-6")
