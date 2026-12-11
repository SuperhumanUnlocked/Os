from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from types import SimpleNamespace

import pytest

from os_organism.EC.registry.consistency_scan import CrossDbReferenceCheck
from os_organism.persistence.seed_validation import (
    ExportGateFault,
    SemanticOperation,
    SemanticValidationContext,
)
from os_organism.persistence.state_root import PRODUCTIVE_MARKER_NAME


def _registry_db(tmp_path, rows):
    db = tmp_path / "registry.db"
    with closing(sqlite3.connect(str(db))) as conn:
        conn.execute("CREATE TABLE runtime_instances "
                     "(runtime_profile_id TEXT PRIMARY KEY, client_id TEXT)")
        conn.executemany("INSERT INTO runtime_instances VALUES (?, ?)", rows)
        conn.commit()
    return db


def _governance_db(tmp_path, client_ids):
    db = tmp_path / "governance.db"
    with closing(sqlite3.connect(str(db))) as conn:
        conn.execute("CREATE TABLE clients (client_id TEXT PRIMARY KEY)")
        conn.executemany("INSERT INTO clients VALUES (?)", [(c,) for c in client_ids])
        conn.commit()
    return db


def _candidate(table, rows):
    return {"tables": {table: {"rows": rows}}}


def _gov_ctx(registry_db, roster_ids):
    return SemanticValidationContext(
        operation=SemanticOperation.EXPORT, target_db="governance",
        subject=_candidate("clients", [{"client_id": c} for c in roster_ids]),
        counterparts={"registry": registry_db},
    )


class TestGovernanceDirection:
    def test_orphan_when_live_ref_absent_from_candidate(self, tmp_path):
        reg = _registry_db(tmp_path, [("vllm-a", "internal_2")])
        # candidate governance roster dropped internal_2 -> orphan despite live.
        faults = CrossDbReferenceCheck().check(_gov_ctx(reg, ["internal_0"]))
        assert [f.code for f in faults] == [ExportGateFault.CROSS_DB_ORPHAN_REFERENCE]
        d = faults[0].structured
        assert (d.check, d.owner, d.table, d.row_id, d.field) == (
            "C1", "EC/registry", "runtime_instances", "vllm-a", "client_id")
        assert d.actual == "internal_2"
        assert "candidate" in d.expected_source

    def test_clean_when_all_refs_resolve(self, tmp_path):
        reg = _registry_db(tmp_path, [("vllm-a", "internal_2"), ("trt-b", "internal_2")])
        assert CrossDbReferenceCheck().check(_gov_ctx(reg, ["internal_0", "internal_2"])) == []

    def test_accumulates_all_orphans(self, tmp_path):
        reg = _registry_db(tmp_path, [("vllm-a", "gone_1"), ("trt-b", "gone_2")])
        faults = CrossDbReferenceCheck().check(_gov_ctx(reg, ["internal_0"]))
        assert len(faults) == 2
        assert {f.structured.actual for f in faults} == {"gone_1", "gone_2"}

    def test_null_client_id_is_not_a_fault(self, tmp_path):
        reg = _registry_db(tmp_path, [("vllm-a", None), ("trt-b", "internal_2")])
        faults = CrossDbReferenceCheck().check(_gov_ctx(reg, ["internal_2"]))
        assert faults == []


class TestRegistryDirection:
    def test_orphan_when_candidate_ref_absent_from_oracle(self, tmp_path):
        gov = _governance_db(tmp_path, ["internal_0", "internal_2"])
        # registry candidate references a client the reconstructed oracle lacks.
        ctx = SemanticValidationContext(
            operation=SemanticOperation.EXPORT, target_db="registry",
            subject=_candidate("runtime_instances",
                               [{"runtime_profile_id": "vllm-a", "client_id": "external_9"}]),
            oracle=SimpleNamespace(db_path=gov),
        )
        faults = CrossDbReferenceCheck().check(ctx)
        assert [f.code for f in faults] == [ExportGateFault.CROSS_DB_ORPHAN_REFERENCE]
        assert faults[0].structured.expected_source == "governance reconstruction oracle"

    def test_clean_when_candidate_refs_resolve_against_oracle(self, tmp_path):
        gov = _governance_db(tmp_path, ["internal_0", "internal_2"])
        ctx = SemanticValidationContext(
            operation=SemanticOperation.EXPORT, target_db="registry",
            subject=_candidate("runtime_instances",
                               [{"runtime_profile_id": "vllm-a", "client_id": "internal_2"}]),
            oracle=SimpleNamespace(db_path=gov),
        )
        assert CrossDbReferenceCheck().check(ctx) == []


class TestAbsentCounterpart:
    """The live registry is only read: an absent one is a classification,
    never an empty file minted by the scan."""

    @pytest.mark.parametrize("marked", [False, True], ids=["unmarked", "marked"])
    def test_an_absent_registry_is_unavailable_and_not_created(self, tmp_path, marked):
        if marked:
            (tmp_path / PRODUCTIVE_MARKER_NAME).write_text(json.dumps(
                {"kind": "gepetto.productive-state-root", "schema_version": 1}), encoding="utf-8")
        before = sorted(p.name for p in tmp_path.iterdir())
        reg = tmp_path / "registry" / "registry.db"
        faults = CrossDbReferenceCheck().check(_gov_ctx(reg, ["internal_0"]))
        assert [f.code for f in faults] == [ExportGateFault.SEMANTIC_VALIDATION_UNAVAILABLE]
        assert str(reg) in faults[0].detail
        assert sorted(p.name for p in tmp_path.iterdir()) == before

    def test_no_registry_counterpart_is_unavailable(self, tmp_path):
        ctx = SemanticValidationContext(
            operation=SemanticOperation.EXPORT, target_db="governance",
            subject=_candidate("clients", [{"client_id": "internal_0"}]), counterparts={},
        )
        assert [f.code for f in CrossDbReferenceCheck().check(ctx)] == [
            ExportGateFault.SEMANTIC_VALIDATION_UNAVAILABLE]

    def test_the_live_read_leaves_the_registry_bytes_alone(self, tmp_path):
        reg = _registry_db(tmp_path, [("vllm-a", "internal_2")])
        before = sorted((p.name, p.read_bytes()) for p in tmp_path.iterdir())
        CrossDbReferenceCheck().check(_gov_ctx(reg, ["internal_2"]))
        assert sorted((p.name, p.read_bytes()) for p in tmp_path.iterdir()) == before
