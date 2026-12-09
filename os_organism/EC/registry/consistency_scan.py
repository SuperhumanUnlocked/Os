"""C1 cross-DB reference scan (owner EC/registry).

runtime_instances.client_id must resolve to a governance client. Accumulates all
orphans; NULL client_id is legitimately unbound. Resolves via one set lookup.
"""
from __future__ import annotations

import os
import sqlite3
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path

from os_organism.persistence.seed_validation import (
    ExportGateFault,
    FaultDetail,
    GateFault,
    SemanticValidationContext,
)

_CHECK = "C1"
_OWNER = "EC/registry"
_TABLE = "runtime_instances"


def _instances_from_candidate(subject) -> list[tuple[str, str | None]]:
    rows = subject.get("tables", {}).get(_TABLE, {}).get("rows", [])
    return [(r.get("runtime_profile_id"), r.get("client_id")) for r in rows]


def _instances_from_db(db_path: Path) -> list[tuple[str, str | None]]:
    # The live registry is only read: `mode=ro` can neither create an absent
    # file nor fold its WAL on close.
    uri = Path(os.path.abspath(db_path)).as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        return list(
            conn.execute(
                f"SELECT runtime_profile_id, client_id FROM {_TABLE}"
            )
        )


def _roster_from_candidate(subject) -> set[str]:
    rows = subject.get("tables", {}).get("clients", {}).get("rows", [])
    return {r["client_id"] for r in rows}


def _roster_from_db(db_path: Path) -> set[str]:
    with closing(sqlite3.connect(str(db_path))) as conn:
        return {r[0] for r in conn.execute("SELECT client_id FROM clients")}


class CrossDbReferenceCheck:
    """C1: every bound runtime_instances.client_id resolves to a governance client."""

    def check(self, ctx: SemanticValidationContext) -> Sequence[GateFault]:
        if ctx.target_db == "governance":
            registry = ctx.counterparts.get("registry")
            if registry is None or not Path(registry).is_file():
                return [GateFault(
                    ExportGateFault.SEMANTIC_VALIDATION_UNAVAILABLE,
                    f"{_CHECK}: registry counterpart {registry or '(not given)'} "
                    "is absent; the cross-DB reference cannot be checked",
                )]
            instances = _instances_from_db(Path(registry))
            roster = _roster_from_candidate(ctx.subject)
            roster_source = "governance export candidate"
        elif ctx.target_db == "registry":
            instances = _instances_from_candidate(ctx.subject)
            roster = _roster_from_db(Path(ctx.oracle.db_path))
            roster_source = "governance reconstruction oracle"
        else:
            return ()

        faults: list[GateFault] = []
        for profile_id, client_id in instances:
            if client_id is None:
                continue
            if client_id not in roster:
                faults.append(GateFault(
                    ExportGateFault.CROSS_DB_ORPHAN_REFERENCE,
                    f"{_TABLE}.{profile_id} references client_id {client_id!r} "
                    f"absent from the {roster_source}",
                    FaultDetail(
                        check=_CHECK, owner=_OWNER, db="registry", table=_TABLE,
                        row_id=str(profile_id), field="client_id",
                        expected=f"a client_id present in the {roster_source}",
                        actual=str(client_id), expected_source=roster_source,
                    ),
                ))
        return faults
