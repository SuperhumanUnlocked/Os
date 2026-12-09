"""
Tests for ``os_organism.persistence.startup_integrity.classify``.

Pins the observation -> classification mapping on the real MK policy:
  - stamped + migrated + integrity ok -> ok,
  - migrated but unstamped -> ok with a benign unstamped setup note (L0 contract),
  - wrong identity stamp -> non_authoritative_db (boot NO),
  - code ahead of DB -> schema_drift (boot CONDITIONAL), raw_state preserved,
  - tables but no framework -> operator_setup / needs_adoption (not an integrity fault),
  - missing / 0-byte -> missing_empty,
  - non-sqlite bytes -> file_header_corruption (boot NO) with forensic detail,
  - every class AP-5 emits resolves to a policy rule (total lookup).
"""
from __future__ import annotations

import hashlib
import os
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from os_organism.persistence import startup_integrity as si
from os_organism.persistence.identity import stamp_identity
from os_organism.persistence.recovery import (
    RecoveryAction,
    RecoveryCapability,
    plan_recovery,
)
from os_organism.persistence.resilience_policy import load_resilience_policy
from os_organism.persistence.startup_integrity import IntegrityCategory, classify

POLICY = load_resilience_policy().policy


def _db(
    tmp_path: Path,
    *,
    version: int = 1,
    framework: bool = True,
    stamped: bool = True,
    role: str = "registry",
    owner: str = "EC",
    name: str = "x.db",
) -> Path:
    """Minimal DB. framework=False => tables but no _schema_version (adoption);
    stamped=False => framework DB without an L0 identity stamp (unstamped)."""
    p = tmp_path / name
    with closing(sqlite3.connect(str(p))) as conn:
        conn.execute("CREATE TABLE widgets (id INTEGER PRIMARY KEY)")
        if framework:
            conn.execute(
                "CREATE TABLE _schema_version "
                "(version INTEGER PRIMARY KEY, applied_at TEXT, description TEXT)"
            )
            conn.execute(
                "INSERT INTO _schema_version VALUES (?, 't', 'd')", (version,)
            )
        conn.commit()
    if framework and stamped:
        stamp_identity(p, db_role=role, schema_owner=owner)
    return p


def _classify(db: Path, *, expected: int = 1, role: str = "registry", owner: str = "EC"):
    return classify(
        db, expected_version=expected, db_role=role, schema_owner=owner,
        policy=POLICY, db_name="x",
    )


@pytest.mark.tier_b
def test_stamped_migrated_is_ok(tmp_path):
    r = _classify(_db(tmp_path, version=1, stamped=True), expected=1)
    assert r.category is IntegrityCategory.OK
    assert r.failure_class == "ok"
    assert r.setup_state is None


@pytest.mark.tier_b
def test_unstamped_is_ok_with_benign_setup_note(tmp_path):
    r = _classify(_db(tmp_path, version=1, stamped=False), expected=1)
    assert r.category is IntegrityCategory.OK
    assert r.setup_state == "unstamped"


def test_divergent_identity_is_non_authoritative(tmp_path):
    db = _db(tmp_path, version=1, stamped=True, role="governance", owner="MK")
    r = _classify(db, expected=1, role="registry", owner="EC")
    assert r.category is IntegrityCategory.INTEGRITY_FAULT
    assert r.failure_class == "non_authoritative_db"
    assert r.rule.boot.value == "no"


@pytest.mark.tier_b
def test_code_ahead_is_schema_drift_conditional(tmp_path):
    r = _classify(_db(tmp_path, version=1, stamped=True), expected=2)
    assert r.category is IntegrityCategory.INTEGRITY_FAULT
    assert r.failure_class == "schema_drift"
    assert r.rule.boot.value == "conditional"
    assert r.raw_state == "needs_migration"  # raw state preserved for the operator


@pytest.mark.tier_b
def test_pre_framework_db_is_operator_setup(tmp_path):
    r = _classify(_db(tmp_path, framework=False), expected=1)
    assert r.category is IntegrityCategory.OPERATOR_SETUP
    assert r.setup_state == "needs_adoption"
    assert r.failure_class is None  # not pressed into the integrity vocabulary


@pytest.mark.tier_b
def test_missing_db_is_missing_empty(tmp_path):
    r = _classify(tmp_path / "nope.db", expected=1)
    assert r.failure_class == "missing_empty"
    assert r.raw_state == "db_missing"


@pytest.mark.tier_b
def test_zero_byte_db_is_missing_empty(tmp_path):
    p = tmp_path / "empty.db"
    p.write_bytes(b"")
    r = _classify(p, expected=1)
    assert r.failure_class == "missing_empty"


def test_non_sqlite_bytes_is_corruption_with_forensics(tmp_path):
    p = tmp_path / "c.db"
    p.write_bytes(b"this is not a sqlite database" + b"\x00" * 200)
    r = _classify(p, expected=1)
    assert r.category is IntegrityCategory.INTEGRITY_FAULT
    assert r.failure_class == "file_header_corruption"
    assert r.rule.boot.value == "no"
    assert r.detail  # exact SQLite error preserved (binary damage vs OS lock)


@pytest.mark.tier_b
def test_every_emitted_class_resolves_to_a_policy_rule(tmp_path):
    # Total lookup: each structural class AP-5 emits has a rule (no default-ok).
    for fc in (
        "ok", "missing_empty", "file_header_corruption",
        "schema_drift", "non_authoritative_db",
    ):
        assert POLICY.severity_gradient.get(fc) is not None


# --------------------------------------------------------------------------
# Where the diagnosis reads: A no sidecar (live), B held (live), C at rest
# (a byte copy), and no verdict when that cannot be established.
# --------------------------------------------------------------------------

_WINDOWS_ONLY = pytest.mark.skipif(os.name != "nt", reason="case C needs the Windows open-handle probe")


def _unfolded(db: Path) -> Path:
    """Make ``db`` a WAL store whose last committed row sits only in its
    ``-wal``, at rest: no connection open, the ``-wal`` left beside it."""
    wal, aside = db.with_name(db.name + "-wal"), db.with_name(db.name + ".aside")
    conn = sqlite3.connect(str(db))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA wal_autocheckpoint=0")
    conn.execute("INSERT INTO widgets DEFAULT VALUES")
    conn.commit()
    shutil.copy2(wal, aside)
    conn.close()
    aside.replace(wal)
    return db


def _tree(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _verdict(result, live: Path) -> tuple:
    return (result.category, result.failure_class, result.setup_state, result.raw_state,
            result.current_version, result.detail.replace(str(result.db_path), str(live)))


@pytest.fixture
def copies(monkeypatch):
    """The files case C copies, in order (empty: the diagnosis read live)."""
    seen: list[str] = []
    real = si._copy_raw

    def spy(source: Path, target: Path) -> None:
        seen.append(source.name)
        real(source, target)

    monkeypatch.setattr(si, "_copy_raw", spy)
    return seen


@_WINDOWS_ONLY
def test_a_store_at_rest_is_diagnosed_on_a_copy_with_the_verdict_of_a_live_read(tmp_path, copies):
    """Case C against case B on the same content: the at-rest store's files
    stay byte-identical, its result names the live path, and its verdict and
    lines are those of the twin diagnosed live while a connection holds it."""
    (tmp_path / "rest").mkdir()
    (tmp_path / "held").mkdir()
    rest = _unfolded(_db(tmp_path / "rest"))
    twin = _unfolded(_db(tmp_path / "held"))
    before = _tree(tmp_path / "rest")
    at_rest = _classify(rest)
    assert _tree(tmp_path / "rest") == before
    assert copies == ["x.db", "x.db-wal"] and at_rest.db_path == rest
    copies.clear()
    with closing(sqlite3.connect(str(twin))) as holder:
        holder.execute("SELECT COUNT(*) FROM widgets").fetchall()
        live = _classify(twin)
    assert copies == [], "a held store is diagnosed live"
    assert at_rest.category is IntegrityCategory.OK
    assert _verdict(at_rest, rest) == _verdict(live, rest)


@_WINDOWS_ONLY
def test_a_store_whose_integrity_check_raises_keeps_its_wal(tmp_path, copies):
    db = tmp_path / "x.db"
    db.write_bytes(b"this is not a sqlite database" + b"\x00" * 200)
    wal = db.with_name(db.name + "-wal")
    wal.write_bytes(b"frames of a store that no longer opens" * 50)
    before = _tree(tmp_path)
    r = _classify(db)
    assert r.failure_class == "file_header_corruption" and r.db_path == db
    assert "os-organism-diagnose-" not in r.detail
    assert _tree(tmp_path) == before and copies == ["x.db", "x.db-wal"]


def test_a_store_without_sidecars_is_read_live_and_never_copied(tmp_path, copies):
    r = _classify(_db(tmp_path))
    assert r.category is IntegrityCategory.OK and copies == []


@_WINDOWS_ONLY
@pytest.mark.parametrize("fault", ["copy-fails", "store-changes", "held-unknown"])
def test_no_verdict_when_the_copy_or_the_probe_cannot_be_trusted(tmp_path, monkeypatch, fault):
    """No verdict on a guess: a copy that cannot be taken, a store that changes
    while it is copied, or a held-ness probe that cannot answer. The outcome
    boots nothing and recovers nothing; the live files are byte-identical
    (except the change the fault itself makes)."""
    db = _unfolded(_db(tmp_path))
    real = si._copy_raw
    if fault == "copy-fails":
        def copy(source, target):
            if source.name.endswith("-wal"):
                raise PermissionError(13, "denied (seam)", str(source))
            real(source, target)
        monkeypatch.setattr(si, "_copy_raw", copy)
        why = "could not be copied"
    elif fault == "store-changes":
        def copy(source, target):  # a writer touches the store after its copy was taken
            real(source, target)
            if source.name.endswith("-wal"):
                with open(db, "ab") as fh:
                    fh.write(b"\x00")
        monkeypatch.setattr(si, "_copy_raw", copy)
        why = "changed while it was copied"
    else:
        monkeypatch.setattr(si, "_held", lambda p: None if p.name.endswith("-wal") else False)
        why = "cannot be established"
    before = _tree(tmp_path)
    r = _classify(db)
    assert (r.category, r.setup_state, r.failure_class) == (
        IntegrityCategory.OPERATOR_SETUP, si.NOT_DIAGNOSED, None)
    assert r.detail.startswith("the diagnosis could not be made: ") and why in r.detail, r.detail
    plan = plan_recovery(r, RecoveryCapability("x", snapshot_restore=True, seed_restore=True))
    assert (plan.action, plan.boots) == (RecoveryAction.FAIL_CLOSED, False)
    if fault != "store-changes":
        assert _tree(tmp_path) == before


@_WINDOWS_ONLY
def test_the_semantic_checks_judge_the_file_the_diagnosis_reads(tmp_path):
    """A late-bound semantic context is bound to the copy for a store at rest
    and to the live file when the store has no sidecar."""
    bound: list[Path] = []

    class Binder:
        def bind(self, db_path):
            bound.append(db_path)
            return None

    class Clean:
        def check(self, ctx):
            return []

    for name, prepare in (("rest", _unfolded), ("quiet", lambda db: db)):
        (tmp_path / name).mkdir()
        db = prepare(_db(tmp_path / name))
        r = classify(db, expected_version=1, db_role="registry", schema_owner="EC",
                     policy=POLICY, db_name="x", semantic_checks=[Clean()], semantic_context=Binder())
        assert r.category is IntegrityCategory.OK
    rest, quiet = bound
    assert rest.name == "x.db" and rest.parent != tmp_path / "rest" and not rest.exists()
    assert quiet == tmp_path / "quiet" / "x.db"
