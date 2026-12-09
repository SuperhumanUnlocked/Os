"""BL-157 AP-1: the Assessment store, its identities and its provenance snapshot.

Every test works on a `tmp_path` database. The module fixture proves the
canonical store was not touched while the module ran. Tests marked `tier_b`
protect shape/format only; T1/T2 plans deselect them, so they run only at T3
or in a manual run.
"""
import ast
import json
import os
import platform
import shutil
import socket
import sqlite3
import subprocess
import sys
import sysconfig
from pathlib import Path
from types import SimpleNamespace

import pytest

from os_organism.E3.assessment import assessment_db as db
from os_organism.E3.assessment import assessment_db_cli as cli
from os_organism.E3.assessment import provenance_snapshot as provenance
from os_organism.E3.assessment.contracts import ContractError, canonical_json
from os_organism.E3.assessment.records import AdoptionRuling
from os_organism.E3.assessment.tests._contract_cache import (  # noqa: F401
    cached_method_contract,
    frozen_method_contract,
)
from os_organism.E3.assessment.tests.test_metrics import subject
from os_organism.persistence import state_root
from os_organism.persistence.db_registry import DEFAULT_DB_REGISTRY

PACKAGE = Path(db.__file__).resolve().parent
PLAN = "sha256:" + "a" * 64
TASK = "sha256:" + "b" * 64


def _canonical_state():
    data = cli.CANONICAL_DB_PATH.parent
    if not data.exists():
        return None
    return sorted((p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in data.rglob("*") if p.is_file())


@pytest.fixture(autouse=True, scope="module")
def canonical_store_untouched(tmp_path_factory):
    """The canonical store lives on the configured state root. Seed the ambient
    root to scratch first, so nothing reads the operator's config or store, then
    watch the canonical store. Self-contained: other modules import this fixture
    alone."""
    root = tmp_path_factory.mktemp("state-root")
    with pytest.MonkeyPatch.context() as mp:
        mp.setitem(state_root._CACHE, None, root)
        before = _canonical_state()
        yield root
        assert _canonical_state() == before


@pytest.fixture(scope="module")
def scratch_state_root(canonical_store_untouched):
    return canonical_store_untouched


@pytest.fixture(scope="module")
def snapshot():
    return provenance.capture_instrument_snapshot()


@pytest.fixture
def store(tmp_path):
    path = tmp_path / "assessment.db"
    assert db.migrate(path) == [1, 2, 3, 4, 5, 6, 7]
    return path


def observation(**overrides):
    values = dict(instrument="governance-v2", task_id="t1", task_identity=TASK, role="GATE",
                  outcome="PASS", disposition="PASS", metrics={"wall_seconds": 1.5},
                  evidence_refs=("abc/result.json",))
    return db.Observation(**(values | overrides))


def run(snapshot, **overrides):
    values = dict(
        run_identity="method-v2-0001", subject=subject(), method_plan_identity=PLAN,
        snapshot=snapshot, observations=(observation(), observation(task_id="t2", role="QUALIFICATION")),
        workload_suitability="PASS", role_qualification="QUALIFIED", termination_reason="COMPLETE",
        termination_stage=None, recorded_at="2026-10-04T12:00:00+00:00", origin_evidence_locator="scope/a",
    )
    return db.QualificationRun(**(values | overrides))


def counts(path):
    with sqlite3.connect(path) as conn:
        return {table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in ("subjects", "instrument_snapshots", "qualification_runs",
                              "observations", "adoption_rulings")}


# --- path discipline ---------------------------------------------------------

@pytest.mark.parametrize("missing", [None, "", "   "])
@pytest.mark.tier_b
def test_a_missing_path_is_refused(missing):
    for entry in (db.status, db.migrate, db.snapshot):
        with pytest.raises(db.AssessmentStoreError, match="explicit database path"):
            entry(missing)


@pytest.mark.tier_b
def test_only_the_cli_names_the_canonical_path():
    holders = []
    for path in sorted(PACKAGE.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
        names |= {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
        literals = {node.value for node in ast.walk(tree) if isinstance(node, ast.Constant)}
        # The name, its lazy accessor, or the PEP 562 hook that serves it.
        if ({"CANONICAL_DB_PATH", "canonical_db_path"} & (names | literals)
                or "assessment.db" in literals):
            holders.append(path.name)
    assert holders == ["assessment_db_cli.py"]
    # The canonical store is the registry's assessment DbSpec, nothing derived here.
    assert cli.CANONICAL_DB_PATH == DEFAULT_DB_REGISTRY["assessment"].db_path


@pytest.mark.tier_b
def test_the_canonical_store_is_on_the_state_root(scratch_state_root):
    assert cli.CANONICAL_DB_PATH == scratch_state_root / "assessment" / "assessment.db"
    assert cli.build_parser().parse_args(["status"]).db == cli.CANONICAL_DB_PATH


# --- lifecycle -----------------------------------------------------------------

@pytest.mark.tier_b
def test_migrate_creates_a_wal_store_and_is_idempotent(tmp_path):
    path = tmp_path / "assessment.db"
    assert db.status(path).state is db.StoreState.DB_MISSING
    assert db.migrate(path) == [1, 2, 3, 4, 5, 6, 7]
    assert db.migrate(path) == []
    current = db.status(path)
    assert current.ok and current.current_version == current.expected_version == 7   # WO-7-B
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert counts(path) == dict.fromkeys(counts(path), 0)


def test_opening_fails_closed_on_corruption_and_on_a_newer_schema(tmp_path, snapshot):
    corrupt = tmp_path / "corrupt.db"
    corrupt.write_bytes(b"not a database" * 100)
    assert db.status(corrupt).state is db.StoreState.CORRUPT
    with pytest.raises(db.AssessmentStoreError, match="corrupt"):
        db.record_run(corrupt, run(snapshot))
    with pytest.raises(db.AssessmentStoreError, match="refusing to migrate"):
        db.migrate(corrupt)

    newer = tmp_path / "newer.db"
    db.migrate(newer)
    with sqlite3.connect(newer) as conn:
        conn.execute("INSERT INTO _schema_version VALUES (8, '2026-10-04T00:00:00+00:00', 'future')")
    assert db.status(newer).state is db.StoreState.CODE_TOO_OLD
    with pytest.raises(db.AssessmentStoreError, match="code_too_old"):
        db.record_run(newer, run(snapshot))

    missing = tmp_path / "absent.db"
    with pytest.raises(db.AssessmentStoreError, match="db_missing"):
        db.record_run(missing, run(snapshot))
    assert not missing.exists()


@pytest.mark.tier_b
def test_a_snapshot_is_a_verified_copy(store, tmp_path, snapshot):
    recorded = run(snapshot)
    db.record_run(store, recorded)
    db.record_adoption_ruling(store, ruling(recorded.subject.subject_identity), run_identity=recorded.run_identity,
                              qualification_identity=recorded.qualification_identity)
    produced = db.snapshot(store, dest_dir=tmp_path / "copies")
    assert produced.parent == tmp_path / "copies" and produced.name.endswith(".manual.snapshot.db")
    # A schema-only copy has the tables but none of the rows.
    assert counts(produced)["observations"] == 2
    assert _dump(produced) == _dump(store)


# --- identity --------------------------------------------------------------------

def test_qualification_identity_is_deterministic_and_ignores_time_paths_and_metrics(snapshot):
    first = run(snapshot)
    again = run(snapshot, run_identity="method-v2-0002", recorded_at="2026-10-05T08:00:00Z",
                origin_evidence_locator="elsewhere",
                observations=(observation(metrics={"wall_seconds": 99.0}, evidence_refs=("x/r.json",)),
                              observation(task_id="t2", role="QUALIFICATION", metrics=None)))
    assert first.qualification_identity == again.qualification_identity
    assert first.qualification_identity == run(snapshot).qualification_identity


_CONSTITUTIVE_CHANGES = [
    {"workload_suitability": "FAIL"},
    {"role_qualification": "NOT_QUALIFIED"},
    {"termination_reason": "STAGE_EXHAUSTED", "termination_stage": "governance-v2"},
    {"method_plan_identity": "sha256:" + "c" * 64},
    {"observations": (observation(task_id="t2", role="QUALIFICATION"), observation())},
    {"observations": (observation(outcome="FAIL", disposition="FAIL"),)},
    {"observations": (observation(termination="EXECUTION_ERROR", failure={"error_type": "OSError"},
                                  outcome="UNAVAILABLE", disposition="UNAVAILABLE"),)},
]
# The facts the v2 identity domain added: intent, suitability class, the INCOMPLETE verdict,
# an observation's judge and attribution.
_DOMAIN_V2_CHANGES = [
    {"assessment_intent": "NEW"},
    {"assessment_intent": db.AssessmentIntent.UPDATE},
    {"role_suitability_class": "APPROVAL_GATED_WORKER"},
    {"role_qualification": "INCOMPLETE"},
    {"observations": (observation(judge={"model": "judge-a"}),
                      observation(task_id="t2", role="QUALIFICATION"))},
    {"observations": (observation(attribution={"attribution": "GEPETTO", "stage": "governance-v2"}),
                      observation(task_id="t2", role="QUALIFICATION"))},
]


@pytest.mark.parametrize("change", _CONSTITUTIVE_CHANGES + _DOMAIN_V2_CHANGES,
                         ids=[f"every_constitutive_fact_moves_the_identity-{i}"
                              for i in range(len(_CONSTITUTIVE_CHANGES))]
                         + [f"every_domain_v2_fact_moves_the_identity-{i}"
                            for i in range(len(_DOMAIN_V2_CHANGES))])
def test_every_constitutive_fact_moves_the_identity(snapshot, change):
    assert run(snapshot, **change).qualification_identity != run(snapshot).qualification_identity


def test_the_snapshot_and_subject_move_the_identity(snapshot):
    other = provenance.capture_instrument_snapshot(
        observed_subject_facts={"runtime_version": {"value": "0.11", "source": "agent /version"}})
    assert run(other).qualification_identity != run(snapshot).qualification_identity
    values = {k: v for k, v in subject().to_dict().items() if k not in {"schema_version", "subject_identity"}}
    moved = type(subject()).create(**(values | {"model_revision": "other"}))
    assert run(snapshot, subject=moved).qualification_identity != run(snapshot).qualification_identity


@pytest.mark.tier_b
def test_the_method_revision_label_is_stored_but_binds_nothing(snapshot):
    labelled = run(snapshot, method_revision="method-v2.1")
    assert labelled.qualification_identity == run(snapshot).qualification_identity


@pytest.mark.parametrize("bad", [
    {"run_identity": ""}, {"run_identity": "has space"}, {"recorded_at": "2026-10-04T12:00:00"},
    {"recorded_at": "2026-10-04T12:00:00+02:00"}, {"termination_reason": "DONE"},
    {"workload_suitability": "MAYBE"}, {"method_plan_identity": "plan"},
    # BL-158 AP-1 closed sets. CREATE is a HandoffAction, never an intent.
    {"role_qualification": "MAYBE"}, {"assessment_intent": "CREATE"}, {"assessment_intent": "new"},
    {"role_suitability_class": "WORKER"}, {"role_suitability_class": ""},
    {"method_revision": ""}, {"method_revision": "v2\nv3"}, {"method_revision": " method-v2 "},
])
@pytest.mark.tier_b
def test_a_run_outside_the_closed_contract_is_refused(snapshot, bad):
    with pytest.raises(ContractError):
        run(snapshot, **bad)


@pytest.mark.parametrize("bad", [{"judge": "model-x"}, {"attribution": ["MODEL"]}, {"judge": {"t": {1, 2}}}])
@pytest.mark.tier_b
def test_judge_and_attribution_are_json_objects_or_absent(bad):
    with pytest.raises(ContractError):
        observation(**bad)


# --- writes ------------------------------------------------------------------------

def test_recording_is_idempotent_and_conflicts_are_refused(store, snapshot):
    assert db.record_run(store, run(snapshot)) is db.RecordOutcome.RECORDED
    before = counts(store)
    assert db.record_run(store, run(snapshot)) is db.RecordOutcome.ALREADY_RECORDED
    assert counts(store) == before
    # A later clock is a retry, not new content: the first recorded_at stays.
    later = run(snapshot, recorded_at="2026-10-04T13:00:00+00:00")
    assert db.record_run(store, later) is db.RecordOutcome.ALREADY_RECORDED
    assert db.read_run(store, "method-v2-0001")["recorded_at"] == "2026-10-04T12:00:00+00:00"
    with pytest.raises(db.AssessmentStoreError, match="immutable"):
        db.record_run(store, run(snapshot, origin_evidence_locator="moved"))
    with pytest.raises(db.AssessmentStoreError, match="immutable"):
        db.record_run(store, run(snapshot, observations=(observation(metrics={"wall_seconds": 2.0}),
                                                         observation(task_id="t2", role="QUALIFICATION"))))
    assert counts(store) == before

    repeat = run(snapshot, run_identity="method-v2-0002", recorded_at="2026-10-05T00:00:00+00:00")
    assert db.record_run(store, repeat) is db.RecordOutcome.RECORDED
    after = counts(store)
    assert (after["qualification_runs"], after["subjects"], after["instrument_snapshots"]) == (2, 1, 1)
    first, second = db.read_run(store, "method-v2-0001"), db.read_run(store, "method-v2-0002")
    assert first["qualification_identity"] == second["qualification_identity"]
    assert [item["ordinal"] for item in first["observations"]] == [0, 1]
    assert first["observations"][0]["metrics"] == {"wall_seconds": 1.5}
    assert db.read_run(store, "absent") is None


def ruling(subject_identity, rationale="pilot adoption"):
    return AdoptionRuling.create(subject_identity=subject_identity, ruled_on="2026-10-04T14:00:00+00:00",
                                 ruled_by="operator", rationale=rationale)


def test_a_ruling_binds_exactly_one_matching_run(store, snapshot):
    recorded = run(snapshot)
    db.record_run(store, recorded)
    db.record_run(store, run(snapshot, run_identity="method-v2-0002"))
    bound = ruling(recorded.subject.subject_identity)
    bind = dict(run_identity=recorded.run_identity, qualification_identity=recorded.qualification_identity)
    assert db.record_adoption_ruling(store, bound, **bind) is db.RecordOutcome.RECORDED
    assert db.record_adoption_ruling(store, bound, **bind) is db.RecordOutcome.ALREADY_RECORDED
    with pytest.raises(db.AssessmentStoreError, match="already bound"):
        db.record_adoption_ruling(store, bound, run_identity="method-v2-0002",
                                  qualification_identity=recorded.qualification_identity)

    stranger = ruling("sha256:" + "d" * 64)
    with pytest.raises(db.AssessmentStoreError, match="does not match a recorded run"):
        db.record_adoption_ruling(store, stranger, **bind)
    with pytest.raises(db.AssessmentStoreError, match="does not match a recorded run"):
        db.record_adoption_ruling(store, ruling(recorded.subject.subject_identity, "other"),
                                  run_identity=recorded.run_identity,
                                  qualification_identity="sha256:" + "e" * 64)
    with pytest.raises(db.AssessmentStoreError, match="does not match a recorded run"):
        db.record_adoption_ruling(store, ruling(recorded.subject.subject_identity, "third"),
                                  run_identity="method-v2-9999",
                                  qualification_identity=recorded.qualification_identity)
    assert counts(store)["adoption_rulings"] == 1


@pytest.mark.tier_b
def test_the_schema_itself_enforces_keys_and_uniqueness(store, snapshot):
    db.record_run(store, run(snapshot))
    with sqlite3.connect(store) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            conn.execute("INSERT INTO observations VALUES ('ghost', 0, 'i', 't', ?, 'GATE', 'PASS', "
                         "'PASS', NULL, NULL, NULL, NULL, '[]', NULL, NULL)", (TASK,))
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE|PRIMARY"):
            conn.execute("INSERT INTO observations SELECT * FROM observations WHERE ordinal = 0")
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            conn.execute("UPDATE qualification_runs SET subject_identity = ?", ("sha256:" + "f" * 64,))


def rule(store, run_identity="method-v2-0001", plan=PLAN, rationale="pilot adoption"):
    return db.rule_on_run(store, run_identity, ruled_by="operator", rationale=rationale,
                          ruled_on="2026-10-04T14:00:00+00:00", method_plan_identity=plan)


def test_a_ruling_is_created_only_for_a_current_qualifying_run(store, snapshot):
    recorded = run(snapshot)
    db.record_run(store, recorded)
    created, outcome = rule(store)
    assert outcome is db.RecordOutcome.RECORDED
    assert created.subject_identity == recorded.subject.subject_identity
    assert rule(store) == (created, db.RecordOutcome.ALREADY_RECORDED)
    with pytest.raises(db.AssessmentStoreError, match="no recorded run"):
        rule(store, run_identity="method-v2-9999")
    with pytest.raises(db.AssessmentStoreError, match="not the current"):
        rule(store, plan="sha256:" + "c" * 64, rationale="stale plan")
    with pytest.raises(ContractError, match="single line"):
        rule(store, rationale="two\nlines")
    # Reuse across runs: the ruling is bound once, to the run it was made for.
    db.record_run(store, run(snapshot, run_identity="method-v2-0002"))
    with pytest.raises(db.AssessmentStoreError, match="already bound"):
        db.record_adoption_ruling(store, created, run_identity="method-v2-0002",
                                  qualification_identity=recorded.qualification_identity)
    assert counts(store)["adoption_rulings"] == 1


_REFUSED_BY_RULE = [
    dict(role_qualification="NOT_QUALIFIED"),
    dict(termination_reason="STAGE_EXHAUSTED", termination_stage="external-anchors"),
    dict(termination_reason="SUBJECT_EXHAUSTED", termination_stage="repository-maintenance"),
    dict(workload_suitability="FAIL", role_qualification="NOT_QUALIFIED",
         termination_reason="WORKLOAD_SUITABILITY_FAIL", termination_stage="required-context"),
    dict(workload_suitability="INCOMPLETE", role_qualification="NOT_QUALIFIED",
         termination_reason="BLOCKED/INCOMPLETE", termination_stage="cost-probe"),
    # A QUALIFICATION stage without a verdict is recordable, never qualifying.
    dict(role_qualification="INCOMPLETE"),
    # A CALIBRATION run and a stopped PRETEST are recordable, never qualifying.
    dict(role_qualification="INCOMPLETE", termination_reason="CALIBRATION_COMPLETE"),
    dict(workload_suitability="INCOMPLETE", termination_reason="PRETEST_FAIL", termination_stage="pretest",
         observations=(observation(role="PRETEST", outcome="FAIL", disposition="FAIL"),)),
    dict(workload_suitability="INCOMPLETE", termination_reason="PRETEST_INCOMPLETE", termination_stage="pretest"),
]
# `record_adoption_ruling` itself enforces the qualifying outcome, so no caller that
# bypasses `rule_on_run` can bind a ruling to a non-qualifying run.
_REFUSED_BY_LIBRARY = [
    dict(role_qualification="INCOMPLETE", termination_reason="CALIBRATION_COMPLETE"),
    dict(role_qualification="INCOMPLETE"),
    dict(role_qualification="NOT_QUALIFIED"),
    dict(workload_suitability="INCOMPLETE", termination_reason="GOVERNANCE_GATE_FAIL",
         termination_stage="governance-v2"),
]


@pytest.mark.parametrize(("outcome", "via"),
                         [(outcome, "rule") for outcome in _REFUSED_BY_RULE]
                         + [(outcome, "library") for outcome in _REFUSED_BY_LIBRARY],
                         ids=[f"a_non_qualifying_run_is_refused_a_ruling-{i}" for i in range(len(_REFUSED_BY_RULE))]
                         + [f"the_library_write_point_refuses_a_ruling_on_a_non_qualifying_run-{i}"
                            for i in range(len(_REFUSED_BY_LIBRARY))])
def test_a_non_qualifying_run_is_refused_a_ruling(store, snapshot, outcome, via):
    recorded = run(snapshot, **outcome)
    db.record_run(store, recorded)
    with pytest.raises(db.AssessmentStoreError, match="does not qualify"):
        if via == "rule":
            rule(store)
        else:
            db.record_adoption_ruling(store, ruling(recorded.subject.subject_identity),
                                      run_identity=recorded.run_identity,
                                      qualification_identity=recorded.qualification_identity)
    assert counts(store)["adoption_rulings"] == 0


@pytest.mark.tier_b
def test_the_recorded_subject_of_a_run_is_read_back_verified(store, snapshot):
    recorded = run(snapshot)
    db.record_run(store, recorded)
    assert db.read_run_subject(store, recorded.run_identity) == recorded.subject
    assert db.read_run_subject(store, "absent") is None


@pytest.mark.tier_b
def test_the_schema_3_fields_are_recorded_and_read_back(store, snapshot):
    recorded = run(snapshot, assessment_intent="UPDATE", role_suitability_class="CHAT",
                   method_revision="method-v2.1",
                   observations=(observation(judge={"provider": "p", "model": "m"},
                                             attribution={"attribution": "COUPLED", "stage": "governance-v2"}),))
    assert db.record_run(store, recorded) is db.RecordOutcome.RECORDED
    assert db.record_run(store, recorded) is db.RecordOutcome.ALREADY_RECORDED
    stored = db.read_run(store, recorded.run_identity)
    assert (stored["qualification_identity"], stored["assessment_intent"], stored["role_suitability_class"],
            stored["method_revision"]) == (recorded.qualification_identity, "UPDATE", "CHAT", "method-v2.1")
    assert stored["observations"][0]["judge"] == {"provider": "p", "model": "m"}
    assert stored["observations"][0]["attribution"] == {"attribution": "COUPLED", "stage": "governance-v2"}
    with pytest.raises(db.AssessmentStoreError, match="immutable"):
        db.record_run(store, run(snapshot, assessment_intent="NEW", role_suitability_class="CHAT",
                                 method_revision="method-v2.1", observations=recorded.observations))
    db.record_run(store, run(snapshot, run_identity="method-v2-0002"))
    plain = db.read_run(store, "method-v2-0002")
    assert (plain["assessment_intent"], plain["role_suitability_class"], plain["method_revision"]) == (None,) * 3
    assert {(o["judge"], o["attribution"]) for o in plain["observations"]} == {(None, None)}


# --- schema 3 over a schema-2 store (BL-158 AP-1) ----------------------------------

def _schema_2_store(tmp_path, monkeypatch):
    """A store migrated by exactly the shipped 001 + 002, as the live one is."""
    legacy = tmp_path / "migrations-schema-2"
    legacy.mkdir()
    for name in ("001_assessment_store.sql", "002_ec_handoffs.sql"):
        (legacy / name).write_bytes((db.MIGRATIONS_DIR / name).read_bytes())
    path = tmp_path / "legacy" / "assessment.db"
    path.parent.mkdir()
    with monkeypatch.context() as patch:
        patch.setattr(db, "MIGRATIONS_DIR", legacy)
        assert db.migrate(path) == [1, 2]
    return path


def _legacy_rows(path, recorded):
    """Record `recorded` the way schema-2 code did: v1 identity, 11 + 13 columns."""
    identity = recorded.identity_under(db.QUALIFICATION_DOMAIN_V1)
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO subjects VALUES (?, ?)", (
            recorded.subject.subject_identity, canonical_json(recorded.subject.to_dict()).decode("utf-8")))
        conn.execute("INSERT INTO instrument_snapshots VALUES (?, ?)",
                     (recorded.snapshot.snapshot_id, recorded.snapshot.payload_json()))
        conn.execute("INSERT INTO qualification_runs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (recorded._run_row()[0], identity, *recorded._run_row()[2:11]))
        conn.executemany("INSERT INTO observations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         [row[:13] for row in recorded._observation_rows()])
    return identity


def _dump(path):
    with sqlite3.connect(path) as conn:
        return {table: conn.execute(f"SELECT * FROM {table} ORDER BY 1, 2").fetchall()
                for table in ("subjects", "instrument_snapshots", "qualification_runs", "observations",
                              "adoption_rulings", "ec_handoffs")}


def test_migration_3_keeps_every_schema_2_row_and_identity(tmp_path, monkeypatch, snapshot):
    path = _schema_2_store(tmp_path, monkeypatch)
    recorded = run(snapshot)
    legacy_identity = _legacy_rows(path, recorded)
    ruled = ruling(recorded.subject.subject_identity)
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO adoption_rulings VALUES (?, ?, ?, ?, ?, ?, ?)", (
            ruled.ruling_identity, ruled.subject_identity, ruled.ruled_on, ruled.ruled_by, ruled.rationale,
            recorded.run_identity, legacy_identity))
    before = _dump(path)
    assert db.status(path).state is db.StoreState.NEEDS_MIGRATION

    assert db.migrate(path) == [3, 4, 5, 6, 7]
    after = _dump(path)
    # Added columns only: every stored byte of every row survives, the new ones are NULL.
    extra = {"qualification_runs": 3, "observations": 2}
    for table, rows in before.items():
        width = extra.get(table, 0)
        assert after[table] == [row + (None,) * width for row in rows], table
    assert list(path.parent.glob("snapshots/*pre_migration*")), "migrate snapshots a populated store first"

    stored = db.read_run(path, recorded.run_identity)
    assert stored["qualification_identity"] == legacy_identity != recorded.qualification_identity
    assert (stored["assessment_intent"], stored["role_suitability_class"], stored["method_revision"]) == (None,) * 3
    assert db.read_ruling(path, ruled.ruling_identity)["qualification_identity"] == legacy_identity
    # Re-recording the same content is a retry: the stored v1 identity is kept, never restamped.
    assert db.record_run(path, recorded) is db.RecordOutcome.ALREADY_RECORDED
    assert _dump(path) == after
    # A v1 row cannot absorb a domain-v2 fact: that is different content.
    with pytest.raises(db.AssessmentStoreError, match="immutable"):
        db.record_run(path, run(snapshot, role_suitability_class="CHAT"))
    # A new run on the migrated store is stamped under v2.
    fresh = run(snapshot, run_identity="method-v2-0002")
    assert db.record_run(path, fresh) is db.RecordOutcome.RECORDED
    assert db.read_run(path, "method-v2-0002")["qualification_identity"] == fresh.qualification_identity


# --- provenance snapshot -------------------------------------------------------------

@pytest.mark.tier_b
def test_the_snapshot_is_deterministic_and_unknown_is_explicit(snapshot):
    again = provenance.capture_instrument_snapshot()
    assert again.snapshot_id == snapshot.snapshot_id and again.payload == snapshot.payload
    payload = json.loads(snapshot.payload_json())
    assert payload["subject"] == {name: {"status": "UNKNOWN", "reason": "not observed for this run"}
                                  for name in provenance.SUBJECT_FACTS}
    method = payload["method"]
    assert method["inventory"]["identity"].startswith("sha256:")
    assert len(method["datasets"]) == 4
    assert all(item["materialized_dataset_digest"].startswith("sha256:") for item in method["datasets"])
    assert payload["assessment_world"]["uv_lock"]["status"] == "OBSERVED"
    assert "recorded_at" not in snapshot.payload_json() and str(PACKAGE) not in snapshot.payload_json()


@pytest.mark.tier_b
def test_subject_facts_are_closed_and_must_name_a_source():
    with pytest.raises(ContractError, match="unknown Subject facts"):
        provenance.capture_instrument_snapshot(observed_subject_facts={"gpu": {"value": 1, "source": "x"}})
    with pytest.raises(ContractError, match="source"):
        provenance.capture_instrument_snapshot(observed_subject_facts={"kernel": {"value": "6.8", "source": ""}})


@pytest.mark.tier_b
def test_a_tree_without_git_records_the_revision_as_unknown(tmp_path):
    payload = provenance.capture_instrument_snapshot(repository_root=tmp_path).payload
    assert payload["repository"]["revision"]["status"] == "UNKNOWN"


@pytest.mark.tier_b
def test_capture_and_recording_need_no_network(monkeypatch, tmp_path):
    def refuse(*args, **kwargs):
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    captured = provenance.capture_instrument_snapshot()
    path = tmp_path / "offline.db"
    db.migrate(path)
    assert db.record_run(path, run(captured)) is db.RecordOutcome.RECORDED


# --- CLI ---------------------------------------------------------------------------------

@pytest.mark.tier_b
def test_the_cli_drives_the_lifecycle_on_an_explicit_path(tmp_path, capsys):
    path = tmp_path / "cli.db"
    assert cli.main(["--db", str(path), "status"]) == 1
    assert json.loads(capsys.readouterr().out)["state"] == "db_missing"
    assert cli.main(["--db", str(path), "migrate"]) == 0
    assert cli.main(["--db", str(path), "status"]) == 0
    capsys.readouterr()
    assert cli.main(["--db", str(path), "snapshot", "--dest", str(tmp_path / "snaps")]) == 0
    assert Path(capsys.readouterr().out.strip()).parent == tmp_path / "snaps"
    corrupt = tmp_path / "bad.db"
    corrupt.write_bytes(b"x" * 4096)
    assert cli.main(["--db", str(corrupt), "snapshot"]) == 1
    assert cli.build_parser().parse_args(["status"]).db == cli.CANONICAL_DB_PATH
    assert cli.build_parser().parse_args(["status", "--db", "x.db"]).db == Path("x.db")


def test_the_cli_rules_on_a_current_qualifying_run(tmp_path, snapshot, capsys):
    from os_organism.E3.assessment.method_v2 import plan_identity

    path = tmp_path / "rule.db"
    db.migrate(path)
    db.record_run(path, run(snapshot, method_plan_identity=plan_identity()))
    db.record_run(path, run(snapshot, run_identity="method-v2-0002", method_plan_identity=plan_identity(),
                            role_qualification="NOT_QUALIFIED"))
    command = ["rule", "--run", "method-v2-0001", "--by", "operator", "--rationale", "pilot", "--db", str(path)]
    assert cli.main(command) == cli.EXIT_OK
    printed = json.loads(capsys.readouterr().out)
    assert (printed["outcome"], printed["run_identity"], printed["ruled_by"]) == ("recorded", "method-v2-0001",
                                                                                 "operator")
    assert AdoptionRuling.from_dict({k: v for k, v in printed.items() if k not in ("outcome", "run_identity")})
    assert cli.main(["--db", str(path), "rule", "--run", "method-v2-0002", "--by", "op",
                     "--rationale", "r"]) == cli.EXIT_REFUSED
    assert cli.main(["--db", str(path), "rule", "--run", "absent", "--by", "op",
                     "--rationale", "r"]) == cli.EXIT_REFUSED
    assert cli.main(["--db", str(path), "rule", "--run", "method-v2-0001", "--by", " ",
                     "--rationale", "r"]) == cli.EXIT_USAGE
    assert counts(path)["adoption_rulings"] == 1


# --- schema 4: the handoff key carries the action (BL-158 WO-1-D2, F158-12) ---------

def _schema_3_store(tmp_path, monkeypatch, snapshot):
    """A store migrated by exactly the shipped 001 + 002 + 003, with one ruling recorded by schema-3 code."""
    legacy = tmp_path / "migrations-schema-3"
    legacy.mkdir()
    for name in ("001_assessment_store.sql", "002_ec_handoffs.sql", "003_calibration_fields.sql"):
        (legacy / name).write_bytes((db.MIGRATIONS_DIR / name).read_bytes())
    path = tmp_path / "legacy" / "assessment.db"
    path.parent.mkdir()
    with monkeypatch.context() as patch:
        patch.setattr(db, "MIGRATIONS_DIR", legacy)
        assert db.migrate(path) == [1, 2, 3]
        ruled = _ruled_store(path, snapshot)
    return path, ruled


def _ruled_store(path, snapshot):
    recorded = run(snapshot)
    db.record_run(path, recorded)
    ruled = ruling(recorded.subject.subject_identity)
    db.record_adoption_ruling(path, ruled, run_identity=recorded.run_identity,
                              qualification_identity=recorded.qualification_identity)
    return ruled.ruling_identity


def test_migration_4_keeps_every_legacy_handoff_row(tmp_path, monkeypatch, snapshot):
    path, ruled = _schema_3_store(tmp_path, monkeypatch, snapshot)
    legacy = (ruled, "vllm-a", "a" * 64, "CREATE", "2026-10-04T00:00:00+00:00")
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO ec_handoffs VALUES (?, ?, ?, ?, ?)", legacy)
        with pytest.raises(sqlite3.IntegrityError):  # schema 3: the action is not in the key
            conn.execute("INSERT INTO ec_handoffs VALUES (?, ?, ?, ?, ?)", legacy[:3] + ("UPDATE", legacy[4]))
    before = _dump(path)
    assert db.migrate(path) == [4, 5, 6, 7]
    assert _dump(path) == before, "the rebuild copies every row byte for byte"
    with sqlite3.connect(path) as conn:
        key = [row[1] for row in sorted(conn.execute("PRAGMA table_info(ec_handoffs)").fetchall(),
                                        key=lambda row: row[5]) if row[5]]
        indexes = {row[1] for row in conn.execute("PRAGMA index_list(ec_handoffs)").fetchall()}
    assert key == ["ruling_identity", "runtime_profile_id", "profile_revision", "action"]
    assert "ec_handoffs_by_profile" in indexes
    # The legacy row is the stored truth of its key: identical is a retry, another time a conflict.
    assert db.record_handoff(path, ruling_identity=ruled, runtime_profile_id="vllm-a", profile_revision="a" * 64,
                             action="CREATE", handed_off_at=legacy[4]) is db.RecordOutcome.ALREADY_RECORDED


@pytest.mark.parametrize(("action", "handed_off_at", "outcome"), [
    ("CREATE", "2026-10-04T00:00:00+00:00", db.RecordOutcome.ALREADY_RECORDED),  # same key, same payload
    ("CREATE", "2026-10-05T00:00:00+00:00", db.HandoffConflict),                # same key, another time
    ("UPDATE", "2026-10-04T00:00:00+00:00", db.RecordOutcome.RECORDED),          # another action: a new row
    ("UPDATE", "2026-10-05T00:00:00+00:00", db.RecordOutcome.RECORDED),
])
def test_the_handoff_conflict_matrix(tmp_path, snapshot, action, handed_off_at, outcome):
    path = tmp_path / "assessment.db"
    db.migrate(path)
    ruled = _ruled_store(path, snapshot)
    first = dict(ruling_identity=ruled, runtime_profile_id="vllm-a", profile_revision="a" * 64)
    assert db.check_handoff(path, **first, action="CREATE",
                            handed_off_at="2026-10-04T00:00:00+00:00") is db.RecordOutcome.RECORDED
    assert db.record_handoff(path, **first, action="CREATE",
                             handed_off_at="2026-10-04T00:00:00+00:00") is db.RecordOutcome.RECORDED
    before = _dump(path)
    if isinstance(outcome, type):
        # The pre-check and the last line agree, and nothing is written.
        for entry in (db.check_handoff, db.record_handoff):
            with pytest.raises(outcome, match="recorded at 2026-10-04"):
                entry(path, **first, action=action, handed_off_at=handed_off_at)
        assert _dump(path) == before
        return
    assert db.check_handoff(path, **first, action=action, handed_off_at=handed_off_at) is outcome
    assert _dump(path) == before, "the pre-check is read-only"
    assert db.record_handoff(path, **first, action=action, handed_off_at=handed_off_at) is outcome
    assert len(db.read_handoffs(path, ruled)) == (1 if outcome is db.RecordOutcome.ALREADY_RECORDED else 2)


# --- schema 5: benchmarks and run dispositions (BL-158 AP-5 WO-5-C2) ---------------------------

def _schema_objects(path) -> dict:
    with sqlite3.connect(path) as conn:
        return {row[0]: row[1] for row in conn.execute("SELECT name, sql FROM sqlite_master WHERE sql IS NOT NULL")}


# Each additive migration keeps every row and every existing schema object; `exact` says
# whether the added set is the whole delta or only part of it.
@pytest.mark.parametrize(("last", "added", "exact"), [
    (5, {"benchmarks", "run_dispositions"}, False),
    (7, {"benchmark_rulings", "benchmark_handoffs", "benchmark_handoffs_by_profile"}, True),
], ids=["migration_5_is_additive_and_keeps_every_schema_4_row",
        "migration_7_only_adds_the_benchmark_ruling_tables"])
@pytest.mark.tier_b
def test_migration_5_is_additive_and_keeps_every_schema_4_row(tmp_path, monkeypatch, snapshot, last, added, exact):
    path = tmp_path / "legacy" / "assessment.db"
    path.parent.mkdir()
    with monkeypatch.context() as patch:
        patch.setattr(db, "MIGRATIONS_DIR", _migrations_up_to(tmp_path, last - 1))
        assert db.migrate(path) == list(range(1, last))
        _ruled_store(path, snapshot)
    before = _dump(path)
    schema = _schema_objects(path)
    with monkeypatch.context() as patch:
        patch.setattr(db, "MIGRATIONS_DIR", _migrations_up_to(tmp_path, last))
        assert db.migrate(path) == [last]
        assert db.status(path).ok
        if last == 5:
            assert db.read_dispositions(path) == {} and db.list_benchmarks(path) == []
    assert _dump(path) == before, "an additive migration keeps every row"
    after = _schema_objects(path)
    assert {name: sql for name, sql in after.items() if name in schema} == schema, "no existing object changes"
    new = set(after) - set(schema)
    assert new == added if exact else added <= new
    with sqlite3.connect(path) as conn:
        if last == 5:
            assert conn.execute("SELECT COUNT(*) FROM benchmarks").fetchone()[0] == 0
        else:
            conn.execute("PRAGMA foreign_keys = ON")
            with pytest.raises(sqlite3.IntegrityError):      # a benchmark ruling names a stored benchmark
                conn.execute("INSERT INTO benchmark_rulings VALUES (?, ?, ?, ?, ?, ?)",
                             ("sha256:" + "1" * 64, subject().subject_identity, "2026-10-12T00:00:00+00:00", "PL",
                              "DP58", "sha256:" + "2" * 64))


def _migrations_up_to(tmp_path, last: int) -> Path:
    """A migrations directory holding the canonical files 001..`last` (a store pinned to that schema)."""
    folder = tmp_path / f"migrations-schema-{last}"
    if not folder.exists():
        folder.mkdir()
        for source in sorted(db.MIGRATIONS_DIR.glob("*.sql")):
            if int(source.name[:3]) <= last:
                (folder / source.name).write_bytes(source.read_bytes())
    return folder


# --- schema 6: benchmark succession (BL-158 AP-6 WO-6-B) -----------------------------------------

def _benchmark_values(identity: str, subject_identity: str, predecessor=None) -> tuple:
    return (identity, subject_identity, "v2.1", PLAN, "DIRECT_NORMAL", "2026-10-12T00:00:00+00:00", "PASS",
            "APPROVAL_GATED_WORKER", "QUALIFIED", "RUN", None, predecessor, TASK, '{"b": 1}',
            "2026-10-12T00:00:00+00:00")


@pytest.mark.tier_b
def test_migration_6_lifts_one_benchmark_per_subject_and_allows_one_successor(tmp_path, monkeypatch, snapshot):
    path = tmp_path / "legacy" / "assessment.db"
    path.parent.mkdir()
    first, second, third = ("sha256:" + digit * 64 for digit in "123")
    with monkeypatch.context() as patch:
        patch.setattr(db, "MIGRATIONS_DIR", _migrations_up_to(tmp_path, 5))
        assert db.migrate(path) == [1, 2, 3, 4, 5]
        _ruled_store(path, snapshot)
    owner = subject().subject_identity
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO benchmarks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     _benchmark_values(first, owner))
        with pytest.raises(sqlite3.IntegrityError):    # schema 5: one per Subject and revision
            conn.execute("INSERT INTO benchmarks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         _benchmark_values(second, owner, first))
    before = _dump(path)
    with sqlite3.connect(path) as conn:
        stored = conn.execute("SELECT * FROM benchmarks").fetchall()
    with monkeypatch.context() as patch:
        patch.setattr(db, "MIGRATIONS_DIR", _migrations_up_to(tmp_path, 6))
        assert db.migrate(path) == [6]
        ok = db.status(path).ok
    assert _dump(path) == before
    with sqlite3.connect(path) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        assert conn.execute("SELECT * FROM benchmarks").fetchall() == stored, "copied byte for byte"
        conn.execute("INSERT INTO benchmarks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     _benchmark_values(second, owner, first))          # a same-revision successor
        with pytest.raises(sqlite3.IntegrityError):    # at most one successor per benchmark
            conn.execute("INSERT INTO benchmarks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         _benchmark_values(third, owner, first))
        with pytest.raises(sqlite3.IntegrityError):    # the predecessor FK survived the rebuild
            conn.execute("INSERT INTO benchmarks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         _benchmark_values(third, owner, "sha256:" + "9" * 64))
        indexes = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
    assert {"benchmarks_one_successor", "benchmarks_by_subject_revision"} <= indexes
    assert ok


# --- BL-168 AP-4: productive source origin (provenance_snapshot.require_release_source) ----------
#
# Every layout is a scratch ProdRoot under tmp_path: `releases/<id>` with a manifest v1,
# copies of this world's lock, pyproject and Python pin, and at its assessment world a fake
# venv whose dist-info set is the lock's runtime projection; `current` is a real NTFS
# junction. This world's own venv is the development interpreter, never a release's.
# Nothing here reads or writes a productive root.

_RELEASE_COMMIT = "4942fdf6" + "0" * 32
_RELEASE_KINDS = {provenance.SourceRefusal.NOT_A_RELEASE, provenance.SourceRefusal.INVALID_RELEASE,
                  provenance.SourceRefusal.INACTIVE_RELEASE}


def _release_doc(**overrides) -> dict:
    """A structurally valid manifest v1, not a rehearsal (the persistence tests' shape)."""
    return {"schema_version": 1, "tag": "v1.0.1", "commit": _RELEASE_COMMIT, "source_digest": "sha256:" + "a" * 64,
            "tree_digest": "sha256:" + "b" * 64, "lock_digest": "sha256:" + "c" * 64, "python": "3.14.7",
            "uv_version": "0.12.23", "materializer_version": "1", "caddy": {"version": "2.8.4", "sha256": "d" * 64},
            "venv_digest": "sha256:" + "e" * 64, "rehearsal": False, "materialized_at": "2026-10-16T00:00:00Z"} | overrides


def _junction(link: Path, target: Path) -> None:
    import _winapi

    _winapi.CreateJunction(str(target), str(link))


_WORLD = Path("os_organism", "E3", "assessment")


def _release(prod: Path, *, release_id: str = "r1", doc=None, lock: bytes | None = None, pin: str | None = None,
             active: bool = True) -> Path:
    root = prod / "releases" / release_id
    world = root / _WORLD
    world.mkdir(parents=True)
    assert not provenance._inside_vcs_tree(root.resolve()), f"basetemp under a VCS tree: {root}"
    (root / "release.json").write_text(json.dumps(_release_doc() if doc is None else doc), encoding="utf-8")
    (world / "uv.lock").write_bytes((PACKAGE / "uv.lock").read_bytes() if lock is None else lock)
    (world / "pyproject.toml").write_bytes((PACKAGE / "pyproject.toml").read_bytes())
    (world / ".python-version").write_text(pin or (PACKAGE / ".python-version").read_text(encoding="utf-8"),
                                           encoding="utf-8")
    _fake_venv(world, _runtime_projection())
    if active:
        _junction(prod / "current", root)
    return root


def _modules_inside(root: Path) -> dict:
    """What a release run has loaded: the package and a module, all from `root`."""
    package = root / "os_organism"
    return {"os_organism": SimpleNamespace(__file__=str(package / "__init__.py"), __path__=[str(package)]),
            "os_organism.E3.assessment.provenance_snapshot": SimpleNamespace(
                __file__=str(package / "E3" / "assessment" / "provenance_snapshot.py"))}


@pytest.fixture
def marked(tmp_path):
    """A scratch productive state root, marked as the operator marks one."""
    state = tmp_path / "state"
    (state / "assessment").mkdir(parents=True)
    return _mark(state)


def _mark(state: Path) -> Path:
    (state / provenance.PRODUCTIVE_MARKER_NAME).write_text(
        json.dumps({"kind": "gepetto.productive-state-root", "schema_version": 1}), encoding="utf-8")
    return state


@pytest.fixture
def no_bytecode(monkeypatch):
    monkeypatch.setattr(sys, "dont_write_bytecode", True)


def _prove(code_root, marked, *, targets=(), **seams):
    """The check as the release's own venv runs it, unless a seam names another prefix."""
    seams.setdefault("prefix", Path(code_root).resolve() / _WORLD / ".venv")
    return provenance.require_release_source(
        [marked / "assessment" / "assessment.db", *targets], code_root=code_root,
        modules=seams.pop("modules", _modules_inside(Path(code_root).resolve())), **seams)


def _fake_venv(base: Path, installed: dict, *, lock: bytes | None = None) -> Path:
    """A venv-shaped prefix: `pyvenv.cfg`, one dist-info per entry, `lock` (if any) beside it."""
    prefix = base / ".venv"
    prefix.mkdir(parents=True)
    (prefix / "pyvenv.cfg").write_text("home = x\n", encoding="utf-8")
    if lock is not None:
        (base / "uv.lock").write_bytes(lock)
    site = Path(sysconfig.get_paths(vars={"base": str(prefix), "platbase": str(prefix)})["purelib"])
    for name, version in installed.items():
        info = site / f"{name.replace('-', '_')}-{version}.dist-info"
        info.mkdir(parents=True)
        (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n", encoding="utf-8")
    return prefix


def _projection() -> dict:
    """What a development sync installs: the default groups, `dev` included."""
    groups = provenance._default_groups(PACKAGE / "pyproject.toml")
    return provenance.lock_projection((PACKAGE / "uv.lock").read_text(encoding="utf-8"), groups=groups)


def _runtime_projection() -> dict:
    """What a release's `--no-dev` sync installs."""
    return provenance.lock_projection((PACKAGE / "uv.lock").read_text(encoding="utf-8"), groups=())


@pytest.mark.tier_b
def test_a_development_run_needs_no_release_and_is_unchanged(tmp_path):
    """No target on a marked root: nothing is checked, whatever runs it."""
    assert provenance.require_release_source([tmp_path / "a.db", None, tmp_path / "scope"],
                                             code_root=tmp_path / "no-release") is None


def test_the_active_release_in_a_conforming_environment_is_proven(tmp_path, marked, no_bytecode):
    root = _release(tmp_path / "prod")
    source = _prove(root, marked)
    assert source == provenance.ReleaseSource(root=root.resolve(), tag="v1.0.1", commit=_RELEASE_COMMIT)
    # D4: PYTHONPATH=<ProdRoot>\current spells the same release through the junction.
    assert _prove(tmp_path / "prod" / "current", marked) == source


@pytest.mark.tier_b
def test_the_release_lock_binds_by_content_not_line_endings(tmp_path, marked, no_bytecode):
    crlf = (PACKAGE / "uv.lock").read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    assert _prove(_release(tmp_path / "prod", lock=crlf), marked) is not None


def _without_manifest(tmp_path, root, marked, monkeypatch):
    (root / "release.json").unlink()


def _write_doc(**overrides):
    def perturb(tmp_path, root, marked, monkeypatch):
        (root / "release.json").write_text(json.dumps(_release_doc(**overrides)), encoding="utf-8")
    return perturb


def _with_git(tmp_path, root, marked, monkeypatch):
    (root / ".git").mkdir()


def _current_elsewhere(tmp_path, root, marked, monkeypatch):
    other = _release(tmp_path / "prod", release_id="r2", active=False)
    os.rmdir(tmp_path / "prod" / "current")
    _junction(tmp_path / "prod" / "current", other)


def _current_missing(tmp_path, root, marked, monkeypatch):
    os.rmdir(tmp_path / "prod" / "current")


def _target_inside(tmp_path, root, marked, monkeypatch):
    return {"targets": (root / "var" / "assessment.db",)}


def _bytecode_on(tmp_path, root, marked, monkeypatch):
    monkeypatch.setattr(sys, "dont_write_bytecode", False)


def _release_venv_without_cfg(tmp_path, root, marked, monkeypatch):
    (root / _WORLD / ".venv" / "pyvenv.cfg").unlink()


def _development_venv(tmp_path, root, marked, monkeypatch):
    return {"prefix": Path(sys.prefix)}


def _same_set_elsewhere(tmp_path, root, marked, monkeypatch):
    """A venv beside an identical lock, holding exactly the release's set."""
    return {"prefix": _fake_venv(tmp_path / "elsewhere", _runtime_projection(),
                                 lock=(root / _WORLD / "uv.lock").read_bytes())}


def _release_venv_missing(tmp_path, root, marked, monkeypatch):
    shutil.rmtree(root / _WORLD / ".venv")
    return {"prefix": Path(sys.prefix)}


def _with_module(name, **attributes):
    def perturb(tmp_path, root, marked, monkeypatch):
        return {"modules": _modules_inside(root.resolve()) | {name: SimpleNamespace(**attributes)}}
    return perturb


def _package_path_outside(tmp_path, root, marked, monkeypatch):
    modules = _modules_inside(root.resolve())
    modules["os_organism"].__path__.append(str(PACKAGE.parents[1]))
    return {"modules": modules}


def _release_lock_missing(tmp_path, root, marked, monkeypatch):
    (root / "os_organism" / "E3" / "assessment" / "uv.lock").unlink()


def _python_pin(tmp_path, root, marked, monkeypatch):
    (root / "os_organism" / "E3" / "assessment" / ".python-version").write_text("3.13\n", encoding="utf-8")


def _installed(change):
    """The release's own venv, rebuilt with `change` applied to its runtime set."""
    def perturb(tmp_path, root, marked, monkeypatch):
        shutil.rmtree(root / _WORLD / ".venv")
        _fake_venv(root / _WORLD, change(dict(_runtime_projection())))
    return perturb


def _with_dev_group(found: dict) -> dict:
    return found | {name: version for name, version in _projection().items() if name not in found}


_REFUSALS = [
    ("no-manifest", _without_manifest, "NOT_A_RELEASE"),
    ("manifest-v2", _write_doc(schema_version=2), "INVALID_RELEASE"),
    ("rehearsal", _write_doc(rehearsal=True), "INVALID_RELEASE"),
    ("vcs", _with_git, "INVALID_RELEASE"),
    ("current-elsewhere", _current_elsewhere, "INACTIVE_RELEASE"),
    ("current-missing", _current_missing, "INACTIVE_RELEASE"),
    ("target-inside", _target_inside, "TARGET_IN_RELEASE"),
    ("bytecode-on", _bytecode_on, "UNSAFE_INTERPRETER"),
    ("development-venv", _development_venv, "UNSAFE_INTERPRETER"),
    ("same-set-elsewhere", _same_set_elsewhere, "UNSAFE_INTERPRETER"),
    ("release-venv-missing", _release_venv_missing, "UNSAFE_INTERPRETER"),
    ("not-a-venv", _release_venv_without_cfg, "UNSAFE_INTERPRETER"),
    ("foreign-module", _with_module("os_organism.foreign", __file__=str(PACKAGE / "contracts.py")), "FOREIGN_MODULE"),
    ("module-without-file", _with_module("os_organism.injected"), "FOREIGN_MODULE"),
    ("package-path-outside", _package_path_outside, "FOREIGN_MODULE"),
    ("release-lock-missing", _release_lock_missing, "LOCK_UNREADABLE"),
    ("python-pin", _python_pin, "UNSAFE_INTERPRETER"),
    ("installed-version", _installed(lambda found: found | {"openai": "0.0.1"}), "INSTALLED_DRIFT"),
    ("installed-missing", _installed(lambda found: {k: v for k, v in found.items() if k != "openai"}),
     "INSTALLED_DRIFT"),
    ("installed-extraneous", _installed(lambda found: found | {"left-behind": "1.0"}), "INSTALLED_DRIFT"),
    ("installed-dev-group", _installed(_with_dev_group), "INSTALLED_DRIFT"),
]


@pytest.mark.parametrize(("perturb", "kind"), [case[1:] for case in _REFUSALS], ids=[case[0] for case in _REFUSALS])
def test_each_unproven_productive_condition_is_refused_typed(tmp_path, marked, no_bytecode, monkeypatch,
                                                            perturb, kind):
    """MUST 1/7: every refusal from the one positive layout, so none passes vacuously."""
    root = _release(tmp_path / "prod")
    assert _prove(root, marked) is not None
    seams = perturb(tmp_path, root, marked, monkeypatch) or {}
    with pytest.raises(provenance.SourceOriginError) as refused:
        _prove(root, marked, **seams)
    assert refused.value.kind is provenance.SourceRefusal(kind)
    assert str(refused.value).startswith(f"{kind}: ")


@pytest.mark.tier_b
def test_a_fake_environment_built_from_the_lock_conforms(tmp_path, marked, no_bytecode):
    """Non-vacuity of the drift rows above: the same fake venv, unchanged, is proven."""
    root = _release(tmp_path / "prod")
    shutil.rmtree(root / _WORLD / ".venv")
    _fake_venv(root / _WORLD, _runtime_projection())
    assert _prove(root, marked) is not None


def test_an_identical_venv_elsewhere_is_refused_by_location_not_by_drift(tmp_path, marked, no_bytecode):
    root = _release(tmp_path / "prod")
    seams = _same_set_elsewhere(tmp_path, root, marked, None)
    with pytest.raises(provenance.SourceOriginError) as refused:
        _prove(root, marked, **seams)
    assert refused.value.kind is provenance.SourceRefusal.UNSAFE_INTERPRETER
    assert str(seams["prefix"].resolve()) in str(refused.value)
    assert str((root / _WORLD / ".venv").resolve()) in str(refused.value)


# A scratch release carrying the guard's own code and a real venv at its
# assessment world, locked to no distribution, so an empty venv is its whole
# runtime population. `-I -B` as the productive entry runs, from a neutral cwd.
_EMPTY_LOCK = ('version = 1\nrevision = 3\nrequires-python = "==3.14.*"\n\n'
               '[[package]]\nname = "release-world"\nversion = "0.0.0"\nsource = { virtual = "." }\n')
_GUARD_PROBE = """\
import json, sys
from pathlib import Path
from os_organism.E3.assessment import provenance_snapshot
source = provenance_snapshot.require_release_source([Path(sys.argv[1])])
print(json.dumps({"root": str(source.root), "prefix": sys.prefix, "probe": __file__}))
"""


def _release_with_its_own_venv(prod: Path) -> tuple[Path, Path]:
    root = prod / "releases" / "r1"
    world = root / _WORLD
    world.mkdir(parents=True)
    assert not provenance._inside_vcs_tree(root.resolve()), f"basetemp under a VCS tree: {root}"
    for package in (root / "os_organism", root / "os_organism" / "E3", world):
        (package / "__init__.py").write_text("", encoding="utf-8")
    for name in ("contracts.py", "provenance_snapshot.py"):
        shutil.copyfile(PACKAGE / name, world / name)
    (root / "os_organism" / "probe.py").write_text(_GUARD_PROBE, encoding="utf-8")
    (root / "release.json").write_text(json.dumps(_release_doc()), encoding="utf-8")
    (world / "uv.lock").write_text(_EMPTY_LOCK, encoding="utf-8")
    (world / ".python-version").write_text(platform.python_version() + "\n", encoding="utf-8")
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(world / ".venv")],
                   check=True, capture_output=True, text=True)
    _junction(prod / "current", root)
    return root, world / ".venv" / "Scripts" / "python.exe"


def _probe_answer(ran: subprocess.CompletedProcess) -> dict:
    assert ran.returncode == 0, ran.stdout + ran.stderr
    return json.loads(ran.stdout)


def test_the_release_venv_proves_its_own_release_end_to_end(tmp_path, marked):
    root, python = _release_with_its_own_venv(tmp_path / "prod")
    target = marked / "assessment" / "assessment.db"
    bootstrap = f"import runpy, sys; sys.path.insert(0, {str(root)!r}); runpy.run_module('os_organism.probe', run_name='__main__')"
    neutral = tmp_path / "cwd"
    neutral.mkdir()
    seen = _probe_answer(subprocess.run([str(python), "-I", "-B", "-c", bootstrap, str(target)],
                                        cwd=neutral, capture_output=True, text=True))
    assert Path(seen["root"]) == root.resolve()
    assert Path(seen["prefix"]).resolve() == (root / _WORLD / ".venv").resolve()


def test_a_bound_child_of_the_release_venv_keeps_its_origin(tmp_path, marked):
    root, python = _release_with_its_own_venv(tmp_path / "prod")
    neutral = tmp_path / "cwd"
    neutral.mkdir()
    argv = provenance.bound_child_argv(str(python), root, "os_organism.probe", str(marked / "assessment" / "assessment.db"))
    seen = _probe_answer(subprocess.run(argv, cwd=neutral, capture_output=True, text=True))
    assert Path(seen["root"]) == root.resolve()
    assert Path(seen["prefix"]).resolve() == (root / _WORLD / ".venv").resolve()
    assert Path(seen["probe"]).resolve().is_relative_to(root.resolve())


def test_the_lock_projection_is_what_uv_installed_here():
    """The seam's real side: this venv was built by `uv sync --locked`; the local
    projection of its lock for this interpreter is exactly its installed set."""
    assert _projection() == provenance.installed_distributions(sys.prefix)


@pytest.mark.parametrize("marker", [
    "python_version >= '3.8'", "(sys_platform == 'win32')", "sys_platform in 'win32 linux'",
    "extra == 'dev'", "sys_platform == \"win32\"",
    # Short circuits evaluate nothing away: the unsupported term after a false one refuses too.
    "sys_platform == 'nope' and python_full_version < '3.9'",
])
@pytest.mark.tier_b
def test_a_marker_outside_the_supported_form_is_refused_never_guessed(marker):
    with pytest.raises(provenance.SourceOriginError, match="unsupported lock marker") as refused:
        provenance._marker_holds(marker, provenance.marker_environment())
    assert refused.value.kind is provenance.SourceRefusal.LOCK_UNREADABLE


@pytest.mark.tier_b
def test_markers_and_extras_follow_the_locked_edges():
    env = {"sys_platform": "win32", "platform_machine": "AMD64", "implementation_name": "cpython",
           "platform_python_implementation": "CPython", "os_name": "nt", "platform_system": "Windows"}
    lock = "\n".join((
        'version = 1', '[[package]]', 'name = "root"', 'version = "0"', 'source = { virtual = "." }',
        'dependencies = [{ name = "a", extra = ["x"] }, { name = "b", marker = "sys_platform == \'linux\'" },',
        '  { name = "c", version = "2.0", marker = "sys_platform == \'win32\' or sys_platform == \'emscripten\'" }]',
        '[package.dev-dependencies]', 'dev = [{ name = "d" }]',
        '[[package]]', 'name = "a"', 'version = "1.0"', '[package.optional-dependencies]', 'x = [{ name = "e" }]',
        '[[package]]', 'name = "b"', 'version = "1.0"',
        '[[package]]', 'name = "c"', 'version = "1.0"', '[[package]]', 'name = "c"', 'version = "2.0"',
        '[[package]]', 'name = "d"', 'version = "1.0"', '[[package]]', 'name = "E"', 'version = "3.0"',
    ))
    lock = lock.replace('{ name = "e" }', '{ name = "E" }')
    assert provenance.lock_projection(lock, environment=env) == {"a": "1.0", "c": "2.0", "d": "1.0", "e": "3.0"}
    assert provenance.lock_projection(lock, groups=(), environment=env) == {"a": "1.0", "c": "2.0", "e": "3.0"}
    with pytest.raises(provenance.SourceOriginError, match="not locked"):
        provenance.lock_projection(lock, groups=("docs",), environment=env)
    with pytest.raises(provenance.SourceOriginError, match="names 2 locked packages"):
        provenance.lock_projection(lock.replace('version = "2.0", marker', 'marker'), environment=env)


@pytest.mark.parametrize("case", [
    {}, {"schema_version": 2}, {"schema_version": True}, {"tag": ""}, {"python": " "}, {"commit": "abc"},
    {"commit": "A" * 40}, {"lock_digest": "sha256:" + "A" * 64}, {"venv_digest": "c" * 64}, {"rehearsal": "false"},
    {"rehearsal": True}, {"caddy": {"version": "2.8.4"}}, {"caddy": {"version": "2.8.4", "sha256": "D" * 64}},
    {"caddy": {"version": 2, "sha256": "d" * 64}}, {"materialized_at": "yesterday"}, {"materialized_at": 1},
    {"materialized_at": "2026-10-13T00:00:00+02:00"}, {"extra": 1}, "drop:tag", "raw:not json", "raw:[]",
    {"schema_version": 3}, {"package": "Gepetto"}, {"schema_version": 2, "package": "Gepetto"},
    {"schema_version": 2, "package": "os_organism"}, {"schema_version": 2, "package": "Other"},
], ids=str)
@pytest.mark.tier_b
def test_the_local_manifest_reading_agrees_with_the_persistence_authority(tmp_path, case):
    root = tmp_path / "release"
    root.mkdir()
    if isinstance(case, str) and case.startswith("raw:"):
        text = case[4:]
    else:
        doc = _release_doc()
        if isinstance(case, str):
            doc.pop(case[5:])
        else:
            doc |= case
        text = json.dumps(doc)
    (root / "release.json").write_text(text, encoding="utf-8")
    # Lists the Gepetto package only: v2 Gepetto is confirmed, v2 os_organism is not (BL-205).
    (root / "release.files.sha256").write_text(f"{'0' * 64}  Gepetto/__init__.py\n", encoding="utf-8")
    try:
        state_root.release_identity(root=root)
        authority = True
    except state_root.ReleaseManifestError:
        authority = False
    assert (provenance._release_manifest(root)[1] is None) is authority


@pytest.mark.parametrize("layout", ["active", "inactive", "rehearsal", "missing-current", "no-manifest", "git"])
def test_the_local_release_check_agrees_with_the_production_predicate(tmp_path, marked, no_bytecode, layout):
    """The release steps of the check pass exactly where `production_identity` grants (D1)."""
    prod = tmp_path / "prod"
    root = _release(prod, doc=_release_doc(rehearsal=layout == "rehearsal"), active=layout != "missing-current")
    if layout == "inactive":
        other = _release(prod, release_id="r2", active=False)
        os.rmdir(prod / "current")
        _junction(prod / "current", other)
    if layout == "no-manifest":
        (root / "release.json").unlink()
    if layout == "git":
        (root / ".git").mkdir()
    try:
        _prove(root, marked)
        passed = True
    except provenance.SourceOriginError as error:
        passed = error.kind not in _RELEASE_KINDS
    assert passed is (state_root.production_identity(root=root) is not None)
    assert passed is (layout == "active")


def test_the_local_marker_reading_agrees_with_the_persistence_authority(tmp_path, marked):
    alias = tmp_path / "alias"
    _junction(alias, marked)
    invalid = tmp_path / "invalid"
    (invalid / "registry").mkdir(parents=True)
    (invalid / provenance.PRODUCTIVE_MARKER_NAME).write_text("not json", encoding="utf-8")
    paths = [tmp_path / "plain" / "a.db", marked / "assessment" / "assessment.db", marked / "missing" / "x.db",
             alias / "assessment" / "assessment.db", invalid / "registry" / "registry.db"]
    verdicts = [provenance.under_productive_marker(path) for path in paths]
    assert verdicts == [state_root.productive_marker(path) is not None for path in paths]
    assert verdicts == [False, True, True, True, True]
    # A directory target counts itself too (`--out <state root>`): stricter than the per-file walk.
    assert provenance.under_productive_marker(marked) is True


# --- OD8: the revision of a release is its manifest commit ------------------------------------------

@pytest.mark.tier_b
def test_a_release_records_its_manifest_commit_and_never_asks_git(tmp_path, monkeypatch):
    root = _release(tmp_path / "prod", active=False)
    monkeypatch.setattr(provenance, "_git", lambda *args: pytest.fail("git asked for a release root"))
    payload = provenance.capture_instrument_snapshot(repository_root=root).payload
    assert payload["repository"] == {
        "revision": {"status": "OBSERVED", "value": _RELEASE_COMMIT, "source": "release.json commit"},
        "worktree": {"status": "UNKNOWN", "reason": "materialized release: no worktree"}}
    assert payload["schema"] == provenance.SNAPSHOT_SCHEMA == "assessment-instrument-snapshot-v1"


@pytest.mark.parametrize("damage", ["invalid", "git"])
@pytest.mark.tier_b
def test_an_invalid_or_ambiguous_release_records_unknown(tmp_path, monkeypatch, damage):
    root = _release(tmp_path / "prod", active=False, doc=_release_doc(commit="abc") if damage == "invalid" else None)
    if damage == "git":
        (tmp_path / "prod" / ".git").mkdir()
    monkeypatch.setattr(provenance, "_git", lambda *args: pytest.fail("git asked for a release root"))
    repository = provenance.capture_instrument_snapshot(repository_root=root).payload["repository"]
    assert {fact["status"] for fact in repository.values()} == {"UNKNOWN"}
    assert all(fact["reason"].startswith("release manifest: ") for fact in repository.values())


@pytest.mark.tier_b
def test_a_development_checkout_still_records_git(snapshot):
    """The dev path is unchanged: this lane's snapshot names git as the source, as before."""
    repository = snapshot.payload["repository"]
    assert repository["revision"]["source"] == "git rev-parse HEAD"
    assert repository["worktree"]["source"] == "git status --untracked-files=no"


@pytest.mark.tier_b
def test_runs_under_either_revision_shape_are_recorded_and_read_back_unchanged(store, snapshot, tmp_path):
    """No identity moves retroactively: a stored snapshot is read back from its stored
    payload, never re-captured; a release-shaped snapshot is a new content address."""
    release = provenance.capture_instrument_snapshot(repository_root=_release(tmp_path / "prod", active=False))
    assert release.snapshot_id != snapshot.snapshot_id
    for identity, captured in (("method-v2-dev", snapshot), ("method-v2-rel", release)):
        recorded = run(captured, run_identity=identity)
        assert db.record_run(store, recorded) is db.RecordOutcome.RECORDED
        assert db.read_run(store, identity)["qualification_identity"] == recorded.qualification_identity
        assert provenance.InstrumentSnapshot.from_payload(captured.payload).snapshot_id == captured.snapshot_id


# --- the CLI refuses development code on a productive store, before any write -----------------------

def _tree(directory: Path) -> list:
    return sorted((str(p.relative_to(directory)), p.stat().st_size, p.stat().st_mtime_ns)
                  for p in directory.rglob("*") if p.is_file())


@pytest.mark.parametrize("command", [
    ["status"], ["migrate"], ["snapshot"], ["ledger", "--run", "method-v2-0001"],
    ["rule", "--run", "method-v2-0001", "--by", "PL", "--rationale", "x"], ["publish", "--scope", "SCOPE"],
    ["benchmark", "--list"], ["disposition", "--run", "method-v2-0001", "--set", "ADOPT", "--by", "PL",
                              "--rationale", "x"],
])
def test_development_code_is_refused_on_a_marked_store_before_any_write(snapshot, tmp_path, capsys, command):
    # Dev code may not write under a marked root, so the store is built before the root is marked.
    marked = tmp_path / "state"
    path = marked / "assessment" / "assessment.db"
    path.parent.mkdir(parents=True)
    db.migrate(path)
    db.record_run(path, run(snapshot))
    _mark(marked)
    before = _tree(marked)
    argv = ["--db", str(path), *[str(tmp_path / "scope") if part == "SCOPE" else part for part in command]]
    assert cli.main(argv) == cli.EXIT_REFUSED
    assert capsys.readouterr().err.startswith("refused: NOT_A_RELEASE: ")
    assert _tree(marked) == before


def test_a_missing_marked_store_is_not_created(marked, capsys):
    path = marked / "assessment" / "assessment.db"
    assert cli.main(["--db", str(path), "migrate"]) == cli.EXIT_REFUSED
    assert "NOT_A_RELEASE" in capsys.readouterr().err
    assert list((marked / "assessment").iterdir()) == []


def test_a_marked_registry_alone_makes_a_handoff_productive(marked, tmp_path, capsys):
    store = tmp_path / "dev" / "assessment.db"
    argv = ["--db", str(store), "handoff", "--ruling", "x", "--placement", str(tmp_path / "missing.json"),
            "--registry", str(marked / "registry" / "registry.db"), "--governance", str(tmp_path / "g.db")]
    assert cli.main(argv) == cli.EXIT_REFUSED
    assert "NOT_A_RELEASE" in capsys.readouterr().err
    assert not store.exists()


def test_the_cli_names_every_path_a_command_may_touch(tmp_path):
    parse = cli.build_parser().parse_args
    db_path = tmp_path / "a.db"
    assert cli.source_targets(parse(["--db", str(db_path), "status"])) == [db_path]
    assert cli.source_targets(parse(["--db", str(db_path), "snapshot", "--dest", "d"])) == [db_path, Path("d")]
    assert cli.source_targets(parse(["--db", str(db_path), "handoff", "--ruling", "r", "--placement", "p",
                                     "--registry", "r.db", "--governance", "g.db"])) == [
        db_path, Path("r.db"), Path("g.db")]
    assert cli.source_targets(parse(["--db", str(db_path), "judge", "--scope", "s", "--judge", "agent-cli:codex",
                                     "--judge-model", "m"])) == [db_path, Path("s")]
    # Never the store: their `--db` is not a target, their output is.
    assert cli.source_targets(parse(["judge-sanity", "--judge", "agent-cli:codex", "--judge-model", "m",
                                     "--out", "o"])) == [Path("o")]
    assert cli.source_targets(parse(["context-sweep", "--subject", "s", "--bands", "b", "--endpoint", "e",
                                     "--out", "o"])) == [Path("o")]


# --- a productive store is migrated only by a release, never created by first use -------

def _production_state(tmp_path, monkeypatch):
    """A marked state root this code -- as the active release of a scratch ProdRoot -- is
    configured for; the release-origin proof is the stand-in a passed check returns."""
    from os_organism.persistence.tests.test_state_root import (
        active_release,
        mark_state_root,
    )

    state = tmp_path / "own-state"
    (state / "assessment").mkdir(parents=True)
    mark_state_root(state)
    prod = tmp_path / "prod"
    active_release(prod)
    monkeypatch.setattr(state_root, "_code_root", lambda: prod / "current")
    monkeypatch.setattr(state_root, "resolve_state_root", lambda **_: state)
    monkeypatch.setattr(db, "require_release_source", lambda _targets: SimpleNamespace(
        root=prod / "current", tag="v-test", commit="c" * 40))
    return state


@pytest.mark.parametrize("command", [["migrate"], ["ledger", "--run", "method-v2-0001"]])
def test_a_missing_productive_store_is_refused_with_the_restore_hint(
        tmp_path, monkeypatch, capsys, command):
    state = _production_state(tmp_path, monkeypatch)
    before = _tree(state)
    store = state / "assessment" / "assessment.db"
    assert cli.main(["--db", str(store), *command]) == cli.EXIT_REFUSED
    err = capsys.readouterr().err
    assert f"{command[0]} | REFUSED | STORE_MISSING | {store} " in err
    assert "persistence restore --db assessment --snapshot <path>" in err
    assert "migrate up" not in err
    assert "Traceback" not in err
    assert _tree(state) == before


@pytest.mark.parametrize("command", [
    ["migrate"], ["ledger", "--run", "method-v2-0001"], ["snapshot"],
], ids=["migrate", "ledger", "snapshot"])
def test_a_productive_store_behind_the_code_is_migrated_only_by_a_release(
        tmp_path, monkeypatch, capsys, command):
    """First use and `migrate` refuse with the release instruction; the store -- its
    committed rows held in the `-wal` -- is not opened, so not even folded."""
    state = _production_state(tmp_path, monkeypatch)
    store = state / "assessment" / "assessment.db"
    expected = db.MigrationRunner(store, db.MIGRATIONS_DIR).discover_migrations()[-1].version
    build = tmp_path / "build.db"  # unmarked: a migration never creates a productive store
    db.MigrationRunner(build, db.MIGRATIONS_DIR).migrate_up(target=expected - 1)
    shutil.copyfile(build, store)
    conn = sqlite3.connect(store)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA wal_autocheckpoint=0")
    conn.execute("INSERT INTO _schema_version VALUES (999, 't', 'held in the wal')")
    conn.execute("DELETE FROM _schema_version WHERE version = 999")
    conn.commit()
    wal = store.with_name(store.name + "-wal")
    shutil.copy2(wal, store.with_name("held"))
    conn.close()
    store.with_name("held").replace(wal)
    before = _tree(state)
    assert cli.main(["--db", str(store), *command]) == cli.EXIT_REFUSED
    refusal = capsys.readouterr().err.strip().splitlines()[-1]
    assert refusal.startswith(f"{command[0]} | REFUSED | RELEASE_MIGRATION_REQUIRED | {store} ")
    assert f"pending migrations {expected:03d}" in refusal and "gepetto.cmd release <tag>" in refusal
    assert _tree(state) == before


@pytest.mark.tier_b
def test_a_dev_store_is_still_created_on_first_use(tmp_path):
    store = tmp_path / "dev" / "assessment.db"
    store.parent.mkdir()
    assert cli.main(["--db", str(store), "migrate"]) == cli.EXIT_OK
    assert db.status(store).ok
