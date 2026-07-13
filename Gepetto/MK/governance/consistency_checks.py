# ---
# Header_Standard: "V1.4"
# Title: "Governance Semantic Consistency Checks (C2)"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.ConsistencyChecks"
# FilePath: "Gepetto/MK/governance/consistency_checks.py"
# Layer: "Domain"
# Owner: "Mirko Kubin"
# Maturity: "1 - Draft"
# Status: "Active"
# Summary: >
#   BL-079 C2 semantic check (owner MK/governance): manifest-generic guarantee
#   that every authz-manifest entry with required:true exists in the export
#   SUBJECT carrying its declared authz-role flags (required_row_missing /
#   required_field_mismatch). Hosts C3 in AP-5. Pure over the context; no writes.
# DocID: "bca6510a1f0000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.MK.Governance.AuthzManifest"
#   - "Gepetto.Persistence"
# DependsOn: []
# ---

"""C2 required-row check (owner MK/governance).

Every authz-manifest required:true entry must exist in the governance export
candidate with its declared authz-role flags. Manifest-generic; approvals are
runtime-never-seed and out of the candidate projection, so out of scope here.
"""
from __future__ import annotations

from collections.abc import Sequence

from Gepetto.persistence.seed_validation import (
    ExportGateFault,
    FaultDetail,
    GateFault,
    SemanticValidationContext,
)

from .authz_manifest import _ROLE_TO_COLUMN, load_manifest

_CHECK = "C2"
_OWNER = "MK/governance"
_SOURCE = "authz_manifest.json"


class RequiredRowCheck:
    """C2: manifest required:true rows exist in the subject with declared flags."""

    def check(self, ctx: SemanticValidationContext) -> Sequence[GateFault]:
        by_id = {
            r["client_id"]: r
            for r in ctx.subject.get("tables", {}).get("clients", {}).get("rows", [])
        }
        faults: list[GateFault] = []
        for client_id, role in load_manifest()["roles"].items():
            if not role["required"]:
                continue
            row = by_id.get(client_id)
            if row is None:
                faults.append(GateFault(
                    ExportGateFault.REQUIRED_ROW_MISSING,
                    f"required client {client_id!r} absent from the "
                    f"governance export candidate",
                    FaultDetail(
                        check=_CHECK, owner=_OWNER, db="governance", table="clients",
                        row_id=client_id, expected="present (manifest required:true)",
                        actual="absent", expected_source=_SOURCE,
                    ),
                ))
                continue
            for role_key, column in _ROLE_TO_COLUMN.items():
                expected = 1 if role[role_key] else 0
                actual = row.get(column)
                if actual != expected:
                    faults.append(GateFault(
                        ExportGateFault.REQUIRED_FIELD_MISMATCH,
                        f"required client {client_id!r} {column}={actual}, "
                        f"manifest declares {expected}",
                        FaultDetail(
                            check=_CHECK, owner=_OWNER, db="governance", table="clients",
                            row_id=client_id, field=column, expected=str(expected),
                            actual=str(actual), expected_source=_SOURCE,
                        ),
                    ))
        return faults
