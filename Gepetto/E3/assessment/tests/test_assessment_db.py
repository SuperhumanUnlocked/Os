"""BL-157 AP-1: the Assessment store, its identities and its provenance snapshot.

Every test works on a `tmp_path` database. The module fixture proves the
canonical store was not touched while the module ran.
"""
import ast
import inspect
import json
import socket
import sqlite3
from pathlib import Path

import pytest

from Gepetto.E3.assessment import assessment_db as db
from Gepetto.E3.assessment import assessment_db_cli as cli
from Gepetto.E3.assessment import provenance_snapshot as provenance
from Gepetto.E3.assessment.contracts import ContractError, canonical_json
from Gepetto.E3.assessment.records import AdoptionRuling
from Gepetto.E3.assessment.tests.test_metrics import subject
from Gepetto.persistence import state_root
from Gepetto.persistence.db_registry import DEFAULT_DB_REGISTRY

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

@pytest.mark.parametrize("entry", [db.status, db.migrate, db.snapshot, db.record_run,
                                   db.record_adoption_ruling, db.rule_on_run, db.read_run,
                                   db.read_run_subject, db.read_ruling, db.record_handoff,
                                   db.check_handoff, db.read_handoffs])
def test_every_store_entry_takes_the_path_as_a_required_argument(entry):
    parameter = inspect.signature(entry).parameters["db_path"]
    assert parameter.default is inspect.Parameter.empty


@pytest.mark.parametrize("missing", [None, "", "   "])
def test_a_missing_path_is_refused(missing):
    for entry in (db.status, db.migrate, db.snapshot):
        with pytest.raises(db.AssessmentStoreError, match="explicit database path"):
            entry(missing)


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


def test_the_canonical_store_is_on_the_state_root(scratch_state_root):
    assert cli.CANONICAL_DB_PATH == scratch_state_root / "assessment" / "assessment.db"
    assert cli.build_parser().parse_args(["status"]).db == cli.CANONICAL_DB_PATH


# --- lifecycle -----------------------------------------------------------------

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


def test_a_snapshot_is_a_verified_copy(store, tmp_path):
    produced = db.snapshot(store, dest_dir=tmp_path / "copies")
    assert produced.parent == tmp_path / "copies" and produced.name.endswith(".manual.snapshot.db")
    assert counts(produced) == counts(store)


# --- identity --------------------------------------------------------------------

def test_qualification_identity_is_deterministic_and_ignores_time_paths_and_metrics(snapshot):
    first = run(snapshot)
    again = run(snapshot, run_identity="method-v2-0002", recorded_at="2026-10-05T08:00:00Z",
                origin_evidence_locator="elsewhere",
                observations=(observation(metrics={"wall_seconds": 99.0}, evidence_refs=("x/r.json",)),
                              observation(task_id="t2", role="QUALIFICATION", metrics=None)))
    assert first.qualification_identity == again.qualification_identity
    assert first.qualification_identity == run(snapshot).qualification_identity


@pytest.mark.parametrize("change", [
    {"workload_suitability": "FAIL"},
    {"role_qualification": "NOT_QUALIFIED"},
    {"termination_reason": "STAGE_EXHAUSTED", "termination_stage": "governance-v2"},
    {"method_plan_identity": "sha256:" + "c" * 64},
    {"observations": (observation(task_id="t2", role="QUALIFICATION"), observation())},
    {"observations": (observation(outcome="FAIL", disposition="FAIL"),)},
    {"observations": (observation(termination="EXECUTION_ERROR", failure={"error_type": "OSError"},
                                  outcome="UNAVAILABLE", disposition="UNAVAILABLE"),)},
])
def test_every_constitutive_fact_moves_the_identity(snapshot, change):
    assert run(snapshot, **change).qualification_identity != run(snapshot).qualification_identity


def test_the_snapshot_and_subject_move_the_identity(snapshot):
    other = provenance.capture_instrument_snapshot(
        observed_subject_facts={"runtime_version": {"value": "0.11", "source": "agent /version"}})
    assert run(other).qualification_identity != run(snapshot).qualification_identity
    values = {k: v for k, v in subject().to_dict().items() if k not in {"schema_version", "subject_identity"}}
    moved = type(subject()).create(**(values | {"model_revision": "other"}))
    assert run(snapshot, subject=moved).qualification_identity != run(snapshot).qualification_identity


def test_new_runs_are_stamped_under_domain_v2(snapshot):
    """BL-158 AP-1: the v2 payload is the v1 payload plus intent, suitability
    class, judge and attribution. The domain itself separates the two."""
    assert db.QUALIFICATION_DOMAIN == "assessment-db-qualification-v2"
    assert db.QUALIFICATION_DOMAIN_V1 == "assessment-db-qualification-v1"
    recorded = run(snapshot)
    assert recorded.qualification_identity == recorded.identity_under(db.QUALIFICATION_DOMAIN)
    assert recorded.qualification_identity != recorded.identity_under(db.QUALIFICATION_DOMAIN_V1)
    item = observation(judge={"provider": "p"}, attribution={"attribution": "MODEL"})
    v1, v2 = item.identity_payload(db.QUALIFICATION_DOMAIN_V1), item.identity_payload()
    assert v2 == v1 | {"judge": {"provider": "p"}, "attribution": {"attribution": "MODEL"}}
    with pytest.raises(ContractError, match="domain"):
        item.identity_payload("assessment-db-qualification-v3")
    assert {item.value for item in db.AssessmentIntent} == {"NEW", "UPDATE", "REQUALIFY"}
    assert {item.value for item in db.RoleSuitabilityClass} == {
        "CHAT", "APPROVAL_GATED_WORKER", "AUTONOMOUS_WORKER", "AUTONOMOUS_WORKER_ELIGIBLE"}
    assert db.ROLE_QUALIFICATION == {"QUALIFIED", "NOT_QUALIFIED", "INCOMPLETE"}


@pytest.mark.parametrize("change", [
    {"assessment_intent": "NEW"},
    {"assessment_intent": db.AssessmentIntent.UPDATE},
    {"role_suitability_class": "APPROVAL_GATED_WORKER"},
    {"role_qualification": "INCOMPLETE"},
    {"observations": (observation(judge={"model": "judge-a"}),
                      observation(task_id="t2", role="QUALIFICATION"))},
    {"observations": (observation(attribution={"attribution": "GEPETTO", "stage": "governance-v2"}),
                      observation(task_id="t2", role="QUALIFICATION"))},
])
def test_every_domain_v2_fact_moves_the_identity(snapshot, change):
    assert run(snapshot, **change).qualification_identity != run(snapshot).qualification_identity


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
def test_a_run_outside_the_closed_contract_is_refused(snapshot, bad):
    with pytest.raises(ContractError):
        run(snapshot, **bad)


@pytest.mark.parametrize("bad", [{"judge": "model-x"}, {"attribution": ["MODEL"]}, {"judge": {"t": {1, 2}}}])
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


@pytest.mark.parametrize("outcome", [
    dict(role_qualification="NOT_QUALIFIED"),
    dict(termination_reason="STAGE_EXHAUSTED", termination_stage="external-anchors"),
    dict(termination_reason="SUBJECT_EXHAUSTED", termination_stage="repository-maintenance"),
    dict(workload_suitability="FAIL", role_qualification="NOT_QUALIFIED",
         termination_reason="WORKLOAD_SUITABILITY_FAIL", termination_stage="required-context"),
    dict(workload_suitability="INCOMPLETE", role_qualification="NOT_QUALIFIED",
         termination_reason="BLOCKED/INCOMPLETE", termination_stage="cost-probe"),
    # BL-158 AP-1: a QUALIFICATION stage without a verdict is recordable, never qualifying.
    dict(role_qualification="INCOMPLETE"),
    # WO-1-C1a: a CALIBRATION run and a stopped PRETEST are recordable, never qualifying.
    dict(role_qualification="INCOMPLETE", termination_reason="CALIBRATION_COMPLETE"),
    dict(workload_suitability="INCOMPLETE", termination_reason="PRETEST_FAIL", termination_stage="pretest",
         observations=(observation(role="PRETEST", outcome="FAIL", disposition="FAIL"),)),
    dict(workload_suitability="INCOMPLETE", termination_reason="PRETEST_INCOMPLETE", termination_stage="pretest"),
])
def test_a_non_qualifying_run_is_refused_a_ruling(store, snapshot, outcome):
    db.record_run(store, run(snapshot, **outcome))
    with pytest.raises(db.AssessmentStoreError, match="does not qualify"):
        rule(store)
    assert counts(store)["adoption_rulings"] == 0


@pytest.mark.parametrize("outcome", [
    dict(role_qualification="INCOMPLETE", termination_reason="CALIBRATION_COMPLETE"),
    dict(role_qualification="INCOMPLETE"),
    dict(role_qualification="NOT_QUALIFIED"),
    dict(workload_suitability="INCOMPLETE", termination_reason="GOVERNANCE_GATE_FAIL",
         termination_stage="governance-v2"),
])
def test_the_library_write_point_refuses_a_ruling_on_a_non_qualifying_run(store, snapshot, outcome):
    """F158-17: `record_adoption_ruling` itself enforces QUALIFYING_OUTCOME, so no
    caller -- not only `rule` -- can bind a ruling to a CALIBRATION run."""
    recorded = run(snapshot, **outcome)
    db.record_run(store, recorded)
    with pytest.raises(db.AssessmentStoreError, match="does not qualify"):
        db.record_adoption_ruling(store, ruling(recorded.subject.subject_identity),
                                  run_identity=recorded.run_identity,
                                  qualification_identity=recorded.qualification_identity)
    assert counts(store)["adoption_rulings"] == 0


def test_the_recorded_subject_of_a_run_is_read_back_verified(store, snapshot):
    recorded = run(snapshot)
    db.record_run(store, recorded)
    assert db.read_run_subject(store, recorded.run_identity) == recorded.subject
    assert db.read_run_subject(store, "absent") is None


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


def test_subject_facts_are_closed_and_must_name_a_source():
    with pytest.raises(ContractError, match="unknown Subject facts"):
        provenance.capture_instrument_snapshot(observed_subject_facts={"gpu": {"value": 1, "source": "x"}})
    with pytest.raises(ContractError, match="source"):
        provenance.capture_instrument_snapshot(observed_subject_facts={"kernel": {"value": "6.8", "source": ""}})


def test_a_tree_without_git_records_the_revision_as_unknown(tmp_path):
    payload = provenance.capture_instrument_snapshot(repository_root=tmp_path).payload
    assert payload["repository"]["revision"]["status"] == "UNKNOWN"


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
    from Gepetto.E3.assessment.method_v2 import plan_identity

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

def test_migration_5_is_additive_and_keeps_every_schema_4_row(tmp_path, monkeypatch, snapshot):
    path = tmp_path / "legacy" / "assessment.db"
    path.parent.mkdir()
    with monkeypatch.context() as patch:
        patch.setattr(db, "MIGRATIONS_DIR", _migrations_up_to(tmp_path, 4))
        assert db.migrate(path) == [1, 2, 3, 4]
        _ruled_store(path, snapshot)
    before = _dump(path)
    with monkeypatch.context() as patch:
        patch.setattr(db, "MIGRATIONS_DIR", _migrations_up_to(tmp_path, 5))
        assert db.migrate(path) == [5]
        assert db.read_dispositions(path) == {} and db.list_benchmarks(path) == []
    assert _dump(path) == before, "schema 5 only adds tables"
    with sqlite3.connect(path) as conn:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert conn.execute("SELECT COUNT(*) FROM benchmarks").fetchone()[0] == 0
    assert {"benchmarks", "run_dispositions"} <= tables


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


# --- schema 7: rulings on benchmarks (BL-158 AP-7 WO-7-B, PL DP58) --------------------------------

def test_migration_7_only_adds_the_benchmark_ruling_tables(tmp_path, monkeypatch, snapshot):
    path = tmp_path / "legacy" / "assessment.db"
    path.parent.mkdir()
    with monkeypatch.context() as patch:
        patch.setattr(db, "MIGRATIONS_DIR", _migrations_up_to(tmp_path, 6))
        assert db.migrate(path) == [1, 2, 3, 4, 5, 6]
        _ruled_store(path, snapshot)
    before = _dump(path)
    with sqlite3.connect(path) as conn:
        schema = {row[0]: row[1] for row in conn.execute("SELECT name, sql FROM sqlite_master WHERE sql IS NOT NULL")}
    assert db.migrate(path) == [7]
    assert _dump(path) == before, "schema 7 only adds tables"
    with sqlite3.connect(path) as conn:
        after = {row[0]: row[1] for row in conn.execute("SELECT name, sql FROM sqlite_master WHERE sql IS NOT NULL")}
        conn.execute("PRAGMA foreign_keys = ON")
        with pytest.raises(sqlite3.IntegrityError):      # a benchmark ruling names a stored benchmark
            conn.execute("INSERT INTO benchmark_rulings VALUES (?, ?, ?, ?, ?, ?)",
                         ("sha256:" + "1" * 64, subject().subject_identity, "2026-10-12T00:00:00+00:00", "PL",
                          "DP58", "sha256:" + "2" * 64))
    assert {name: sql for name, sql in after.items() if name in schema} == schema, "no existing object changes"
    assert set(after) - set(schema) == {"benchmark_rulings", "benchmark_handoffs", "benchmark_handoffs_by_profile"}
    assert db.status(path).ok
