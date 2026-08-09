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

"""Governance semantic checks (owner MK/governance): C2 + C3.

C2: manifest required:true rows exist in the export candidate with declared
authz flags. C3: candidate vs reconstruction-oracle roster diff + projection
field drift (single-report rule). Pure over the context; no writes.
"""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from Gepetto.persistence.baseline import project_curated
from Gepetto.persistence.classification import (
    load_manifest as load_classification_manifest,
)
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

_CLASSIFICATION_MANIFEST = Path(__file__).resolve().parent / "classification_manifest.yaml"
_PROJECTION_CLASSES = frozenset({"seedable-public"})
_ORACLE_SOURCE = "reconstruction_oracle"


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


def _rows_by_id(table) -> dict:
    if not table:
        return {}
    return {r["client_id"]: r for r in table.get("rows", [])}


class ReconstructionDriftCheck:
    """C3: governance export candidate vs the reconstruction oracle projection."""

    def check(self, ctx: SemanticValidationContext) -> Sequence[GateFault]:
        oracle_tables = project_curated(
            Path(ctx.oracle.db_path),
            load_classification_manifest(_CLASSIFICATION_MANIFEST),
            classes=_PROJECTION_CLASSES,
        )
        subject = _rows_by_id(ctx.subject.get("tables", {}).get("clients"))
        oracle = _rows_by_id(oracle_tables.get("clients"))
        s_ids, o_ids = set(subject), set(oracle)

        faults: list[GateFault] = []
        rostered: set[str] = set()
        for cid in sorted(s_ids - o_ids):
            rostered.add(cid)
            faults.append(GateFault(
                ExportGateFault.ROSTER_MEMBER_UNEXPECTED,
                f"client {cid!r} in export candidate but not in reconstruction",
                FaultDetail(
                    check="C3", owner=_OWNER, db="governance", table="clients",
                    row_id=cid, expected="absent", actual="present",
                    expected_source=_ORACLE_SOURCE),
            ))
        for cid in sorted(o_ids - s_ids):
            rostered.add(cid)
            faults.append(GateFault(
                ExportGateFault.ROSTER_MEMBER_MISSING,
                f"client {cid!r} in reconstruction but not in export candidate",
                FaultDetail(
                    check="C3", owner=_OWNER, db="governance", table="clients",
                    row_id=cid, expected="present", actual="absent",
                    expected_source=_ORACLE_SOURCE),
            ))
        # Single-report rule: roster-faulted rows are not also field-diffed.
        for cid in sorted((s_ids & o_ids) - rostered):
            s_row, o_row = subject[cid], oracle[cid]
            for col in sorted(set(s_row) & set(o_row)):
                if s_row.get(col) != o_row.get(col):
                    faults.append(GateFault(
                        ExportGateFault.FIELD_DRIFT,
                        f"client {cid!r} {col}: candidate={s_row.get(col)!r} "
                        f"reconstruction={o_row.get(col)!r}",
                        FaultDetail(
                            check="C3", owner=_OWNER, db="governance", table="clients",
                            row_id=cid, field=col, expected=str(o_row.get(col)),
                            actual=str(s_row.get(col)), expected_source=_ORACLE_SOURCE),
                    ))
        return faults
