"""Migration 007 (client grants) rehearsal and recovery drill (BL-165 AP-1).

The draft ``migrations/drafts/007_client_grants.sql`` is NOT a migration yet:
it sits below the directory ``MigrationRunner`` scans, so the expected
governance version (and with it the launcher preflight) stays 6. This module
proves that, then rehearses the draft on scratch copies:

  * ``seed`` -- governance.db rebuilt from the D0 seed
    (``fixtures/d0_preservation.json`` ``meta.seed``), always runs;
  * ``live`` -- a ``VACUUM INTO`` snapshot of this worktree's live
    governance.db (only ever read), skips where it is absent.

Rehearsal: real 001..006 + the draft in a temp migrations dir -> version 7,
``grants`` backfilled from the two flags, both flag columns gone. Drill:
``snapshot_database`` -> migrate to 7 -> ``recover_database`` (which, by
design, routes a newer-than-expected schema to MIGRATE and does not restore)
-> roll back through the recovery module's own restore path
(``scan_restore_candidates`` / ``first_valid`` / ``_safe_replace``, exactly
what ``recover_database`` runs for a restore class) -> ``recover_database``
again classifies the DB OK. The ``Client`` model is untouched: everything is
read through SQL.
"""
from __future__ import annotations

import dataclasses
import json
import shutil
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

import pytest

from Gepetto.MK.governance.authz_manifest import (
    DEFAULT_MANIFEST_PATH,
    apply_authz_manifest,
    load_manifest,
)
from Gepetto.MK.governance.store import MKStore
from Gepetto.MK.governance.testing import provision_test_governance_db
from Gepetto.MK.governance.tests import test_d0_preservation as d0
from Gepetto.MK.governance.tooling import GovernanceTooling
from Gepetto.persistence import connect_read
from Gepetto.persistence.bootstrap import BootstrapState
from Gepetto.persistence.bootstrap import check as bootstrap_check
from Gepetto.persistence.cli import _recovery_context
from Gepetto.persistence.db_registry import DEFAULT_DB_REGISTRY, expected_version
from Gepetto.persistence.identity import IdentityState, stamp_identity, verify_identity
from Gepetto.persistence.recovery import (
    RecoveryAction,
    _safe_replace,
    first_valid,
    recover_database,
    scan_restore_candidates,
)
from Gepetto.persistence.resilience_policy import load_resilience_policy
from Gepetto.persistence.runner import MigrationRunner
from Gepetto.persistence.snapshot import snapshot_database

SPEC = DEFAULT_DB_REGISTRY["governance"]
DRAFT = SPEC.migrations_dir / "drafts" / "007_client_grants.sql"
SNAPSHOT_TAG = "bl165-rehearsal"

# MUST 2: the backfill every recorded client must get.
EXPECTED_GRANTS = {
    "external_1": {"file_access": {"read": "auto", "write": "auto"}},
    "external_2": {"file_access": {"read": "auto", "write": "auto"}},
    "internal_0": {"file_access": {"read": "session", "write": "confirmation"}},
    "internal_2": {"file_access": {"read": "auto", "write": "confirmation"}},
}
LEGACY_FLAGS = ("read_auto_approve", "write_auto_approve")


# ---------------------------------------------------------------------------
# Scratch copies
# ---------------------------------------------------------------------------


def _seed_copy(dest: Path) -> Path:
    """governance.db from the D0 seed, stamped with its L0 identity (the seed
    builder provisions an unstamped DB; the live one carries the stamp)."""
    pristine = d0.build_seed(d0.load_fixture()["meta"]["seed"], dest / "seed")
    db = dest / "governance.db"
    shutil.copy2(pristine.governance_db, db)
    stamp_identity(db, db_role=SPEC.db_role, schema_owner=SPEC.schema_owner)
    return db


def _live_copy(dest: Path) -> Path:
    if not d0.live_sources_present():
        pytest.skip("live mode: governance.db absent in this worktree")
    snap = snapshot_database(d0.live_sources().governance_db, dest / "src", tag="d0", keep=0)
    return snap.rename(dest / "governance.db")


def make_copy(mode: str, dest: Path) -> Path:
    dest.mkdir(parents=True)
    return _seed_copy(dest) if mode == "seed" else _live_copy(dest)


def rehearsal_dir(dest: Path) -> Path:
    """Real 001..006 plus the draft as 007 -- the shape the promoting AP ships."""
    dest.mkdir(parents=True)
    for path in sorted(SPEC.migrations_dir.glob("*.sql")):
        shutil.copy2(path, dest / path.name)
    shutil.copy2(DRAFT, dest / DRAFT.name)
    return dest


# ---------------------------------------------------------------------------
# Inspection (SQL only; the Client model is not migrated in AP-1)
# ---------------------------------------------------------------------------


def _query(db: Path, sql: str) -> list[tuple]:
    with closing(connect_read(db)) as conn:
        return conn.execute(sql).fetchall()


def schema_version(db: Path) -> int:
    return _query(db, "SELECT MAX(version) FROM _schema_version")[0][0]


def client_columns(db: Path) -> list[str]:
    return [row[1] for row in _query(db, "PRAGMA table_info(clients)")]


def integrity(db: Path) -> list[tuple]:
    return _query(db, "PRAGMA integrity_check")


def grants(db: Path) -> dict[str, dict]:
    return {cid: json.loads(text) for cid, text in _query(
        db, "SELECT client_id, grants FROM clients ORDER BY client_id")}


def dump(db: Path) -> dict:
    """Every user table row plus the schema text -- a byte-level comparison
    basis for two runs and for pre/post recovery."""
    tables = [r[0] for r in _query(
        db, "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]
    return {
        "schema": _query(db, "SELECT type, name, sql FROM sqlite_master ORDER BY type, name"),
        "rows": {t: _query(db, f'SELECT * FROM "{t}" ORDER BY 1, 2') for t in tables
                 if t != "_schema_version"},
        "versions": _query(db, "SELECT version, description FROM _schema_version ORDER BY version"),
    }


def _flags_grants(db: Path) -> dict[str, dict]:
    """The D2 backfill rule applied to the copy's own pre-migration flags."""
    return {
        cid: {"file_access": {
            "read": "auto" if r else "session",
            "write": "auto" if w else "confirmation",
        }}
        for cid, r, w in _query(
            db, "SELECT client_id, read_auto_approve, write_auto_approve FROM clients ORDER BY client_id")
    }


# ---------------------------------------------------------------------------
# Discovery: the draft is invisible
# ---------------------------------------------------------------------------


def test_draft_is_invisible_to_discovery_and_preflight(tmp_path):
    assert DRAFT.is_file()
    db = make_copy("seed", tmp_path / "copy")
    runner = MigrationRunner(db, SPEC.migrations_dir)
    assert [m.version for m in runner.discover_migrations()] == [1, 2, 3, 4, 5, 6]
    assert runner.pending_migrations() == []
    assert expected_version(SPEC) == 6
    # The launcher preflight's first question: is this DB at the expected version?
    assert bootstrap_check(db, expected_version=expected_version(SPEC)).state is BootstrapState.OK


# ---------------------------------------------------------------------------
# Rehearsal
# ---------------------------------------------------------------------------


def _rehearse(source: Path, root: Path) -> tuple[Path, dict, list[int]]:
    root.mkdir(parents=True)
    db = Path(shutil.copy2(source, root / "governance.db"))
    assert schema_version(db) == 6
    before = _flags_grants(db)
    applied = MigrationRunner(db, rehearsal_dir(root / "migrations")).migrate_up()
    return db, before, applied


@pytest.mark.parametrize("mode", ["seed", "live"])
def test_rehearsal_migrates_to_7_with_backfilled_grants(mode, tmp_path):
    source = make_copy(mode, tmp_path / "source")
    runs = []
    for i in (1, 2):
        db, flag_rule, applied = _rehearse(source, tmp_path / f"run{i}")
        assert applied == [7]
        assert schema_version(db) == 7
        columns = client_columns(db)
        assert "grants" in columns
        assert not set(LEGACY_FLAGS) & set(columns)
        assert integrity(db) == [("ok",)]
        assert grants(db) == EXPECTED_GRANTS
        assert grants(db) == flag_rule  # the D2 rule on this copy's own flags
        runs.append(dump(db))
    assert runs[0]["schema"] == runs[1]["schema"]
    assert runs[0]["rows"] == runs[1]["rows"]
    assert [v[0] for v in runs[0]["versions"]] == [1, 2, 3, 4, 5, 6, 7]


# ---------------------------------------------------------------------------
# Drill: snapshot -> migrate -> recover -> back at 6, rows identical
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["seed", "live"])
def test_drill_snapshot_migrate_recover(mode, tmp_path):
    db = make_copy(mode, tmp_path / "copy")
    pre = dump(db)
    assert verify_identity(db, expected_role=SPEC.db_role, expected_owner=SPEC.schema_owner).state \
        is IdentityState.OK

    context = _recovery_context(dataclasses.replace(SPEC, db_path=db), expected_version(SPEC))
    policy = load_resilience_policy().policy
    snap = snapshot_database(db, context.snapshot_dir, tag=SNAPSHOT_TAG, schema_version=6)
    assert snap is not None and SNAPSHOT_TAG in snap.name

    assert MigrationRunner(db, rehearsal_dir(tmp_path / "migrations")).migrate_up() == [7]
    assert schema_version(db) == 7

    # recover_database on a newer-than-expected schema: classified schema drift
    # (CODE_TOO_OLD), routed to MIGRATE, nothing restored.
    refused = recover_database(context, policy)
    assert refused.action_taken is RecoveryAction.MIGRATE and not refused.success
    assert schema_version(db) == 7

    # Roll back through the recovery module's restore path.
    candidates = scan_restore_candidates(
        context.snapshot_dir, db.stem, expected_version=context.expected_version,
        expected_role=context.db_role, expected_owner=context.schema_owner,
    )
    chosen = first_valid(candidates)
    assert chosen is not None and chosen.path == snap
    preserved = _safe_replace(
        db, chosen.path, corruption=False, expected_version=context.expected_version,
        expected_role=context.db_role, expected_owner=context.schema_owner,
        now=datetime.now(timezone.utc),
    )
    assert preserved is not None and schema_version(preserved) == 7

    healthy = recover_database(context, policy)
    assert healthy.action_taken is RecoveryAction.NONE and healthy.success

    post = dump(db)
    assert schema_version(db) == 6
    assert integrity(db) == [("ok",)]
    assert post["rows"]["clients"] == pre["rows"]["clients"]
    assert post["rows"]["client_bindings"] == pre["rows"]["client_bindings"]
    assert post == pre


# ---------------------------------------------------------------------------
# Manifest grants shape
# ---------------------------------------------------------------------------


def test_manifest_grants_follow_each_roles_own_flags():
    manifest = load_manifest(DEFAULT_MANIFEST_PATH)
    for client_id, role in manifest["roles"].items():
        assert role["grants"] == {"file_access": {
            "read": "auto" if role["read_auto_approve"] else "session",
            "write": "auto" if role["write_auto_approve"] else "confirmation",
        }}, client_id


def test_loader_tolerates_the_grants_key(tmp_path):
    manifest = load_manifest(DEFAULT_MANIFEST_PATH)
    assert all("grants" in role for role in manifest["roles"].values())
    db = provision_test_governance_db(tmp_path, clients=[c for c in manifest["roles"] if c != "internal_0"])
    store = MKStore(db)
    warnings = apply_authz_manifest(manifest, store=store, tooling=GovernanceTooling(db))
    assert warnings == []
    for client_id, role in manifest["roles"].items():
        client = store.get_client(client_id)
        assert client.read_auto_approve is role["read_auto_approve"]
        assert client.write_auto_approve is role["write_auto_approve"]
