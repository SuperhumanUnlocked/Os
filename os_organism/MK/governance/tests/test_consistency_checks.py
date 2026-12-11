from __future__ import annotations

import copy
import json
import sqlite3
from contextlib import closing

import pytest

from os_organism.MK.governance.consistency_checks import (
    _CLASSIFICATION_MANIFEST,
    _PROJECTION_CLASSES,
    GrantsShapeCheck,
    ReconstructionDriftCheck,
    RequiredRowCheck,
)
from os_organism.MK.governance.reconstruction_oracle import build_reconstruction_oracle
from os_organism.MK.governance.store import GovernanceSchemaMismatch, MKStore
from os_organism.MK.governance.testing import provision_test_governance_db
from os_organism.MK.governance.tooling import GovernanceTooling
from os_organism.persistence.baseline import project_curated
from os_organism.persistence.classification import load_manifest
from os_organism.persistence.runner import MigrationRunner
from os_organism.persistence.seed_validation import (
    ExportGateFault,
    SemanticOperation,
    SemanticValidationContext,
)
from os_organism.persistence.startup_integrity import _run_semantic
from os_organism.persistence.state_root import MarkedStateRefused, productive_marker
from os_organism.persistence.tests.test_state_root import mark_state_root

# Shipped manifest requires internal_0 (worker=0, gov=1, reg=1); internal_2 is
# optional. A well-formed candidate internal_0 row (seedable-public projection).
_GOOD_I0 = {"client_id": "internal_0", "worker_authorized": 0,
            "governance_authorized": 1, "registry_authorized": 1}


def _ctx(rows):
    return SemanticValidationContext(
        operation=SemanticOperation.EXPORT, target_db="governance",
        subject={"tables": {"clients": {"rows": rows}}},
    )


def test_clean_when_required_row_present_and_correct():
    assert RequiredRowCheck().check(_ctx([_GOOD_I0])) == []


def test_required_row_missing():
    faults = RequiredRowCheck().check(_ctx([]))
    assert [f.code for f in faults] == [ExportGateFault.REQUIRED_ROW_MISSING]
    d = faults[0].structured
    assert (d.check, d.owner, d.row_id, d.expected_source) == (
        "C2", "MK/governance", "internal_0", "authz_manifest.json")


def test_required_field_mismatch():
    stripped = dict(_GOOD_I0, governance_authorized=0)
    faults = RequiredRowCheck().check(_ctx([stripped]))
    assert [f.code for f in faults] == [ExportGateFault.REQUIRED_FIELD_MISMATCH]
    d = faults[0].structured
    assert (d.field, d.expected, d.actual) == ("governance_authorized", "1", "0")


_TOPOLOGY = {"version": 1, "clients": [
    {"client_id": "internal_0", "client_kind": "internal", "workspace_root": None,
     "visible_in_ui": False,
     "bindings": [{"binding_kind": "ip_allowlist", "binding_value": "127.0.0.1", "status": "active"}]},
    {"client_id": "internal_2", "client_kind": "internal", "workspace_root": None,
     "visible_in_ui": True, "display_name": "Spark",
     "bindings": [{"binding_kind": "ip_allowlist", "binding_value": "127.0.0.2", "status": "active"}]},
    {"client_id": "external_1", "client_kind": "external", "workspace_root": None,
     "visible_in_ui": True, "display_name": "Claude",
     "bindings": [{"binding_kind": "process_anchor", "binding_value": "a-e1", "status": "active"}]},
    {"client_id": "external_2", "client_kind": "external", "workspace_root": None,
     "visible_in_ui": True,
     "bindings": [{"binding_kind": "process_anchor", "binding_value": "a-e2", "status": "active"}]},
]}


@pytest.fixture(scope="module")
def drift(tmp_path_factory):
    # Read-only for every test: each one deep-copies the projected tables.
    tmp_path = tmp_path_factory.mktemp("drift")
    topo = tmp_path / "topo.json"
    topo.write_text(json.dumps(_TOPOLOGY), encoding="utf-8")
    oracle = build_reconstruction_oracle(tmp_path, topology_path=topo)
    tables = project_curated(
        oracle.db_path, load_manifest(_CLASSIFICATION_MANIFEST), classes=_PROJECTION_CLASSES)

    def make(subject_tables):
        return SemanticValidationContext(
            operation=SemanticOperation.EXPORT, target_db="governance",
            subject={"tables": subject_tables}, oracle=oracle)
    return oracle, tables, make


class TestReconstructionDrift:
    def test_clean_four_state_has_no_faults(self, drift):
        _, tables, make = drift
        assert ReconstructionDriftCheck().check(make(copy.deepcopy(tables))) == []

    def test_extra_member_is_roster_unexpected(self, drift):
        _, tables, make = drift
        t = copy.deepcopy(tables)
        row = dict(t["clients"]["rows"][0])
        row["client_id"] = "external_9"
        t["clients"]["rows"].append(row)
        faults = ReconstructionDriftCheck().check(make(t))
        assert [f.code for f in faults] == [ExportGateFault.ROSTER_MEMBER_UNEXPECTED]
        assert faults[0].structured.row_id == "external_9"

    def test_missing_member_is_roster_missing(self, drift):
        _, tables, make = drift
        t = copy.deepcopy(tables)
        removed = t["clients"]["rows"].pop(0)["client_id"]
        faults = ReconstructionDriftCheck().check(make(t))
        assert [f.code for f in faults] == [ExportGateFault.ROSTER_MEMBER_MISSING]
        assert faults[0].structured.row_id == removed

    def test_extra_and_missing_are_distinct_subcodes(self, drift):
        _, tables, make = drift
        t = copy.deepcopy(tables)
        row = dict(t["clients"]["rows"][0])
        row["client_id"] = "external_9"
        t["clients"]["rows"].append(row)
        t["clients"]["rows"] = [r for r in t["clients"]["rows"] if r["client_id"] != "external_2"]
        codes = {f.code for f in ReconstructionDriftCheck().check(make(t))}
        assert codes == {ExportGateFault.ROSTER_MEMBER_UNEXPECTED,
                         ExportGateFault.ROSTER_MEMBER_MISSING}

    def test_field_drift_carries_expected_actual_source(self, drift):
        _, tables, make = drift
        t = copy.deepcopy(tables)
        row = next(r for r in t["clients"]["rows"] if r["client_id"] == "internal_2")
        row["visible_in_ui"] = 0  # oracle has 1
        faults = ReconstructionDriftCheck().check(make(t))
        assert [f.code for f in faults] == [ExportGateFault.FIELD_DRIFT]
        d = faults[0].structured
        assert (d.field, d.expected, d.actual, d.expected_source) == (
            "visible_in_ui", "1", "0", "reconstruction_oracle")

    def test_single_report_roster_member_yields_no_field_drift(self, drift):
        # An extra member with a bogus field is reported once (roster), not twice.
        _, tables, make = drift
        t = copy.deepcopy(tables)
        row = dict(t["clients"]["rows"][0])
        row["client_id"] = "external_9"
        row["visible_in_ui"] = 99
        t["clients"]["rows"].append(row)
        faults = ReconstructionDriftCheck().check(make(t))
        assert [f.code for f in faults] == [ExportGateFault.ROSTER_MEMBER_UNEXPECTED]

    def test_a_limit_written_by_set_limits_is_not_drift(self, drift, tmp_path):
        # Limits are per-instance operating values: a store
        # built by the same chain, then given a non-zero limit, boots clean.
        oracle, _, _ = drift
        topo = tmp_path / "topo.json"
        topo.write_text(json.dumps(_TOPOLOGY), encoding="utf-8")
        live = build_reconstruction_oracle(tmp_path, topology_path=topo).db_path
        GovernanceTooling(live).set_limits("internal_2", max_lines=500, max_bytes=65536,
                                           actor="test")
        assert (MKStore(live).get_client("internal_2").max_lines, ) == (500, )
        ctx = SemanticValidationContext(
            operation=SemanticOperation.STARTUP, target_db="governance",
            subject={"tables": project_curated(
                live, load_manifest(_CLASSIFICATION_MANIFEST), classes=_PROJECTION_CLASSES)},
            oracle=oracle)
        assert _run_semantic([ReconstructionDriftCheck()], ctx) is None

    def test_projection_excludes_runtime_never_seed_columns(self, drift):
        # grants, limits + audit triple are outside the projection -> cannot drift.
        _, tables, _ = drift
        cols = set(tables["clients"]["columns"])
        assert cols.isdisjoint(
            {"grants", "max_lines", "max_bytes", "created_at", "updated_at", "updated_by"})


# ---------------------------------------------------------------------------
# C4 GrantsShapeCheck (BL-165 AC7): reads the live DB via counterparts
# ---------------------------------------------------------------------------


def _startup_ctx(db_path):
    return SemanticValidationContext(
        operation=SemanticOperation.STARTUP, target_db="governance",
        subject={"tables": {}}, counterparts={"governance": db_path},
    )


def _set_grants(db_path, client_id, raw):
    with closing(sqlite3.connect(db_path)) as conn:
        conn.execute("UPDATE clients SET grants = ? WHERE client_id = ?", (raw, client_id))
        conn.commit()


class TestGrantsShapeCheck:
    @pytest.fixture
    def gov(self, tmp_path, governance_template):
        return governance_template(tmp_path, clients=["external_1", "internal_2"])

    def test_valid_grants_are_clean(self, gov):
        _set_grants(gov, "external_1", "{}")
        _set_grants(gov, "internal_2", '{"tests":{"run":"auto"}}')
        assert GrantsShapeCheck().check(_startup_ctx(gov)) == []

    @pytest.mark.parametrize("raw,reason", [
        ("not json", "invalid_json"),
        ("[]", "not_object"),
        ('{"file_access":{"read":"workflow"}}', "invalid_mode"),
        ('{"file_access":{"":"auto"}}', "invalid_kind"),
    ])
    def test_malformed_row_is_one_field_drift(self, gov, raw, reason):
        _set_grants(gov, "internal_2", raw)
        faults = GrantsShapeCheck().check(_startup_ctx(gov))
        assert [f.code for f in faults] == [ExportGateFault.FIELD_DRIFT]
        d = faults[0].structured
        assert (d.check, d.table, d.row_id, d.field, d.actual) == (
            "C4", "clients", "internal_2", "grants", reason)

    def test_every_bad_row_is_listed_once(self, gov):
        _set_grants(gov, "external_1", "x")
        _set_grants(gov, "internal_2", "y")
        faults = GrantsShapeCheck().check(_startup_ctx(gov))
        assert sorted(f.structured.row_id for f in faults) == ["external_1", "internal_2"]

    def test_an_older_schema_is_refused_before_any_read(self, tmp_path):
        # A schema-6 DB (real migrations dir up to 006) has no grants column;
        # this code never reads it, so the check is unavailable, not drifted.
        db = tmp_path / "gov6.db"
        MigrationRunner(db, _CLASSIFICATION_MANIFEST.parent / "migrations").migrate_up(target=6)
        with pytest.raises(GovernanceSchemaMismatch) as exc:
            GrantsShapeCheck().check(_startup_ctx(db))
        assert exc.value.code == "SCHEMA_VERSION_MISMATCH" and exc.value.applied == 6
        cls, _ = _run_semantic([GrantsShapeCheck()], _startup_ctx(db))
        assert cls == "semantic_validation_unavailable"

    def test_faults_surface_as_data_drift(self, gov):
        _set_grants(gov, "internal_2", "nope")
        cls, summary = _run_semantic([GrantsShapeCheck()], _startup_ctx(gov))
        assert cls == "data_drift"

    def test_missing_counterpart_is_unavailable(self, gov):
        ctx = SemanticValidationContext(
            operation=SemanticOperation.STARTUP, target_db="governance",
            subject={"tables": {}},
        )
        with pytest.raises(RuntimeError, match="counterparts"):
            GrantsShapeCheck().check(ctx)
        cls, _ = _run_semantic([GrantsShapeCheck()], ctx)
        assert cls == "semantic_validation_unavailable"


class TestScratchStoresAreUnmarked:
    """The scratch reconstruction and the test-support store pass every guard
    because a fresh scratch directory is never under a productive marker --
    by construction, not by an exemption in the guard."""

    def test_the_reconstruction_oracle_is_unmarked_and_current(self, tmp_path):
        oracle = build_reconstruction_oracle(tmp_path)
        assert productive_marker(oracle.db_path) is None
        assert oracle.store().get_client("internal_0") is not None

    def test_the_test_support_store_is_unmarked_and_current(self, tmp_path):
        db = provision_test_governance_db(tmp_path)
        assert productive_marker(db) is None
        assert MKStore(db).get_client("internal_0") is not None

    def test_a_marked_scratch_directory_is_not_exempt(self, tmp_path):
        db = provision_test_governance_db(tmp_path)
        mark_state_root(tmp_path)
        with pytest.raises(MarkedStateRefused):
            MKStore(db)
