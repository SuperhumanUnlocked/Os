"""Governance semantic checks (owner MK/governance): C2 + C3 + C4.

C2: manifest required:true rows exist in the export candidate with declared
authz flags. C3: candidate vs reconstruction-oracle roster diff + projection
field drift (single-report rule). C4 (startup only, BL-165 AC7): every live
``clients.grants`` parses to the declared shape. Pure over the context; no
writes.
"""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Optional

from os_organism.persistence.baseline import project_curated
from os_organism.persistence.classification import (
    load_manifest as load_classification_manifest,
)
from os_organism.persistence.seed_validation import (
    ExportGateFault,
    FaultDetail,
    GateFault,
    SemanticValidationContext,
)

from .authz_manifest import _ROLE_TO_COLUMN, load_manifest
from .models import GrantsParseError, parse_grants
from .store import MKStore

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


# C4 reads the LIVE governance DB, not ``ctx.subject``: ``grants`` is
# runtime-never-seed, so the seedable-public subject never carries it. The
# startup binding (persistence ``cli._startup_semantic``) passes the live path
# as ``ctx.counterparts["governance"]`` -- the existing db_role -> read-surface
# map, no new context field.
_GRANTS_COUNTERPART = "governance"
_GRANTS_EXPECTED = "JSON {cluster: {kind: auto|session|confirmation}}"
_GRANTS_SOURCE = "models.parse_grants"


class GrantsShapeCheck:
    """C4: every ``clients.grants`` of the live governance DB has the declared
    shape (syntax only: IDs non-empty, modes in ``GrantMode``; cluster/kind
    semantics belong to M2). One ``FIELD_DRIFT`` fault per unreadable row
    (-> ``data_drift``, conditional boot, listed once per startup); a missing
    column is one fault for the table. Unreadable grants are already treated
    as "nothing granted" by ``MKStore`` -- this check only surfaces them."""

    def check(self, ctx: SemanticValidationContext) -> Sequence[GateFault]:
        db_path = ctx.counterparts.get(_GRANTS_COUNTERPART)
        if db_path is None:
            # Raising -> semantic_validation_unavailable (fail closed).
            raise RuntimeError(
                "GrantsShapeCheck needs ctx.counterparts['governance'] "
                "(the live governance.db path)"
            )
        rows = MKStore(Path(db_path)).list_raw_grants()
        if rows is None:
            return [self._fault("*", "column absent")]
        faults: list[GateFault] = []
        for client_id, text in rows:
            try:
                parse_grants(text)
            except GrantsParseError as e:
                faults.append(self._fault(client_id, e.reason))
        return faults

    @staticmethod
    def _fault(row_id: str, actual: str) -> GateFault:
        return GateFault(
            ExportGateFault.FIELD_DRIFT,
            f"client {row_id!r} grants unreadable ({actual}); treated as "
            f"not granted",
            FaultDetail(
                check="C4", owner=_OWNER, db="governance", table="clients",
                row_id=row_id, field="grants", expected=_GRANTS_EXPECTED,
                actual=actual, expected_source=_GRANTS_SOURCE,
            ),
        )


# C4's table-level fault (column absent) concerns every client.
_EVERY_CLIENT = "*"


def client_findings(
    client_id: str,
    ctx: SemanticValidationContext,
    checks: Optional[Sequence[object]] = None,
) -> list[GateFault]:
    """The faults of C2, C3 and C4 that concern ``client_id``.

    Runs the unchanged checks (default: ``RequiredRowCheck``,
    ``ReconstructionDriftCheck``, ``GrantsShapeCheck``, in that order) on
    ``ctx`` and keeps the faults whose ``row_id`` is ``client_id``, plus a
    table-level C4 fault (``row_id='*'``). A check that cannot run raises, as
    it does at boot (C4 needs ``ctx.counterparts['governance']``, C3
    ``ctx.oracle``).
    """
    if checks is None:
        checks = (RequiredRowCheck(), ReconstructionDriftCheck(), GrantsShapeCheck())
    return [
        fault
        for check in checks
        for fault in check.check(ctx)  # type: ignore[attr-defined]
        if fault.structured is not None
        and fault.structured.row_id in (client_id, _EVERY_CLIENT)
    ]
