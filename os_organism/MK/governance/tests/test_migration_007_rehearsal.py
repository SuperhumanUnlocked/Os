"""Migration 007 (client grants) rehearsal and recovery drill (BL-165).

``migrations/007_client_grants.sql`` is a real migration since BL-165 WO-3-E2
(promoted from ``drafts/``): discovery finds 001..007, the expected
governance version is 7, and a schema-6 install is ``needs_migration`` with
exactly ``[7]`` pending. This module proves that, then rehearses the real
migrations directory on a scratch schema-6 copy: a schema-6 governance.db
(the real ``migrations/`` applied up to 6 only) holding the D0 seed rows
(``fixtures/d0_preservation.json`` ``meta.seed``) as recorded, inserted by SQL
-- the tooling and the test fabric are schema 7 and cannot write a flag row.

The former ``live`` mode (a snapshot of this worktree's live governance.db) is
retired (BL-165 F165-05, PL 2026-10-03): since the AP-3 cutover the live DB is
at schema 7, so a rehearsal of 6 -> 7 on it can no longer run. The seed copy
keeps the rehearsal; the live DB's own state is the D0/D1 replay's concern.

Rehearsal: the real directory -> version 7, ``grants`` backfilled from the
two flags, both flag columns gone. Drill (the cutover rollback): snapshot ->
migrate to 7 -> under the rolled-back code's expectation (version 6, source
back at the pre-AP-3 commit) ``recover_database`` routes the newer schema to
MIGRATE and does not restore -> roll back through the public operator entry
``restore_from_snapshot(..., allow_downgrade=True)`` (the CLI's ``restore``;
it runs ``_safe_replace``, the mechanic ``recover_database`` restores with)
-> ``recover_database`` again classifies the DB OK. The schema-6 side
is read through SQL (the ``Client`` model is schema 7); the migrated side is
also read through ``MKStore``.
"""
from __future__ import annotations

import dataclasses
import json
import shutil
from contextlib import closing
from pathlib import Path

from os_organism.EC.contracts.capability_manifest import MANIFEST
from os_organism.EC.file_service.observer_control_executor import (
    ACTION_KINDS as OBSERVER_ACTION_KINDS,
)
from os_organism.M2.policy.capability_gate import (
    GRANT_MODES,
    descriptors_from_manifest,
    grant_declaration_issues,
    registry_action_kinds,
)
from os_organism.MK.governance.authz_manifest import (
    DEFAULT_MANIFEST_PATH,
    apply_authz_manifest,
    load_manifest,
)
from os_organism.MK.governance.models import DEFAULT_GRANTS
from os_organism.MK.governance.store import MKStore
from os_organism.MK.governance.testing import provision_test_governance_db
from os_organism.MK.governance.tests import test_d0_preservation as d0
from os_organism.MK.governance.tooling import GovernanceTooling
from os_organism.persistence import connect_read, connect_write
from os_organism.persistence.bootstrap import BootstrapState
from os_organism.persistence.bootstrap import check as bootstrap_check
from os_organism.persistence.cli import _recovery_context
from os_organism.persistence.db_registry import DEFAULT_DB_REGISTRY, expected_version
from os_organism.persistence.identity import (
    IdentityState,
    stamp_identity,
    verify_identity,
)
from os_organism.persistence.recovery import (
    RecoveryAction,
    recover_database,
    restore_from_snapshot,
)
from os_organism.persistence.resilience_policy import load_resilience_policy
from os_organism.persistence.runner import MigrationRunner
from os_organism.persistence.snapshot import snapshot_database

SPEC = DEFAULT_DB_REGISTRY["governance"]
MIGRATION_007 = SPEC.migrations_dir / "007_client_grants.sql"
# The expected version of the code before AP-3 (the rollback target).
PRE_AP3_VERSION = 6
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


def _schema6_client(row: dict) -> dict:
    """A D0 seed client row (schema 7 since WO-3-B2) as the schema-6 row it was
    recorded from: ``grants`` back to the two flags (inverse of the D2 rule;
    the rehearsal then proves the forward backfill reproduces it)."""
    out = dict(row)
    access = json.loads(out.pop("grants"))["file_access"]
    out["read_auto_approve"] = 1 if access["read"] == "auto" else 0
    out["write_auto_approve"] = 1 if access["write"] == "auto" else 0
    return out


def _seed_copy(dest: Path) -> Path:
    """Schema-6 governance.db (real ``migrations/`` only) holding the D0 seed's
    ``clients`` (as schema-6 flag rows) and ``client_bindings`` rows, stamped
    with its L0 identity like the live one."""
    seed = d0.load_fixture()["meta"]["seed"]
    db = dest / "governance.db"
    assert MigrationRunner(db, SPEC.migrations_dir).migrate_up(target=6)[-1] == 6
    rows = {
        "clients": [_schema6_client(r) for r in seed["clients"]],
        "client_bindings": seed["client_bindings"],
    }
    with closing(connect_write(db)) as conn:
        conn.execute("BEGIN")
        for table in ("clients", "client_bindings"):
            for row in rows[table]:
                names = list(row)
                conn.execute(
                    f"INSERT INTO {table} ({', '.join(names)}) "
                    f"VALUES ({', '.join('?' for _ in names)})",
                    [row[n] for n in names],
                )
        conn.execute("COMMIT")
    stamp_identity(db, db_role=SPEC.db_role, schema_owner=SPEC.schema_owner)
    return db


def make_copy(dest: Path) -> Path:
    dest.mkdir(parents=True)
    return _seed_copy(dest)


# ---------------------------------------------------------------------------
# Inspection (SQL; the schema-6 side cannot be read through the Client model)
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
# Discovery: 007 is promoted
# ---------------------------------------------------------------------------


def test_007_is_discovered_and_pending_on_a_schema_6_install(tmp_path):
    assert MIGRATION_007.is_file()
    assert not (SPEC.migrations_dir / "drafts").exists()
    db = make_copy(tmp_path / "copy")
    runner = MigrationRunner(db, SPEC.migrations_dir)
    assert [m.version for m in runner.discover_migrations()] == [1, 2, 3, 4, 5, 6, 7]
    assert [m.version for m in runner.pending_migrations()] == [7]
    assert expected_version(SPEC) == 7
    # The launcher preflight's first question: is this DB at the expected version?
    assert bootstrap_check(db, expected_version=expected_version(SPEC)).state \
        is BootstrapState.NEEDS_MIGRATION


# ---------------------------------------------------------------------------
# Rehearsal
# ---------------------------------------------------------------------------


def _rehearse(source: Path, root: Path) -> tuple[Path, dict, list[int]]:
    root.mkdir(parents=True)
    db = Path(shutil.copy2(source, root / "governance.db"))
    assert schema_version(db) == 6
    before = _flags_grants(db)
    applied = MigrationRunner(db, SPEC.migrations_dir).migrate_up()
    return db, before, applied


def test_rehearsal_migrates_to_7_with_backfilled_grants(tmp_path):
    source = make_copy(tmp_path / "source")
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
        # ... and byte-for-byte the grants text the re-based D0 seed records.
        assert {cid: text for cid, text in _query(
            db, "SELECT client_id, grants FROM clients ORDER BY client_id")} == {
            r["client_id"]: r["grants"]
            for r in d0.load_fixture()["meta"]["seed"]["clients"]}
        runs.append(dump(db))
    assert runs[0]["schema"] == runs[1]["schema"]
    assert runs[0]["rows"] == runs[1]["rows"]
    assert [v[0] for v in runs[0]["versions"]] == [1, 2, 3, 4, 5, 6, 7]


# ---------------------------------------------------------------------------
# Drill: snapshot -> migrate -> roll back -> back at 6, rows identical
# ---------------------------------------------------------------------------


def test_drill_snapshot_migrate_recover(tmp_path):
    db = make_copy(tmp_path / "copy")
    pre = dump(db)
    assert verify_identity(db, expected_role=SPEC.db_role, expected_owner=SPEC.schema_owner).state \
        is IdentityState.OK

    spec = dataclasses.replace(SPEC, db_path=db)
    # The rollback runs under the pre-AP-3 code: its expected version is 6.
    context = _recovery_context(spec, PRE_AP3_VERSION)
    policy = load_resilience_policy().policy
    snap = snapshot_database(db, context.snapshot_dir, tag=SNAPSHOT_TAG, schema_version=6)
    assert snap is not None and SNAPSHOT_TAG in snap.name

    assert MigrationRunner(db, SPEC.migrations_dir).migrate_up() == [7]
    assert schema_version(db) == 7

    # The AP-3 code (expected 7) finds the migrated DB healthy -- nothing to do.
    forward = recover_database(_recovery_context(spec, expected_version(SPEC)), policy)
    assert forward.action_taken is RecoveryAction.NONE and forward.success

    # recover_database on a newer-than-expected schema: classified schema drift
    # (CODE_TOO_OLD), routed to MIGRATE, nothing restored.
    refused = recover_database(context, policy)
    assert refused.action_taken is RecoveryAction.MIGRATE and not refused.success
    assert schema_version(db) == 7

    # Roll back through the public operator entry (CLI `restore`).
    report = restore_from_snapshot(
        "governance", snap, actor="test:drill", registry={"governance": spec},
        allow_downgrade=True,
    )
    assert (report.live_version, report.final_version, report.downgrade) == (7, 6, True)
    assert report.preserved is not None and schema_version(report.preserved) == 7
    assert report.pre_restore_snapshot is not None
    assert schema_version(report.pre_restore_snapshot) == 7

    healthy = recover_database(context, policy)
    assert healthy.action_taken is RecoveryAction.NONE and healthy.success

    post = dump(db)
    assert schema_version(db) == 6
    assert integrity(db) == [("ok",)]
    assert post["rows"]["clients"] == pre["rows"]["clients"]
    assert post["rows"]["client_bindings"] == pre["rows"]["client_bindings"]
    assert post == pre


# ---------------------------------------------------------------------------
# The migrated DB through the schema-7 model
# ---------------------------------------------------------------------------


def test_migrated_copy_reads_through_the_store(tmp_path):
    source = make_copy(tmp_path / "source")
    db, flag_rule, _ = _rehearse(source, tmp_path / "run")
    clients = MKStore(db).list_clients()
    assert {c.client_id: {k: dict(v) for k, v in c.grants.items()} for c in clients} \
        == flag_rule
    # BL-165 AC7: every stored cluster, kind and mode of the migrated copy
    # resolves to an EC declaration (the gate's startup check finds nothing).
    assert grant_declaration_issues(clients, descriptors_from_manifest(MANIFEST)) == []


# ---------------------------------------------------------------------------
# Manifest grants shape
# ---------------------------------------------------------------------------


def test_manifest_roles_carry_the_r3_default():
    """The flags are gone from the manifest; every role carries the deliberate
    R3 default (the old flags were all false -- PL ruling R4: the manifest is
    provisioning intent, never aligned to the live DB)."""
    manifest = load_manifest(DEFAULT_MANIFEST_PATH)
    default = {k: dict(v) for k, v in DEFAULT_GRANTS.items()}
    for client_id, role in manifest["roles"].items():
        # No system cluster (BL-194 B0-1: observer_control is MK policy).
        assert role["grants"] == default, client_id
        assert not {"read_auto_approve", "write_auto_approve"} & set(role), client_id


def test_manifest_roles_resolve_to_declarations():
    """BL-165 AC7: every cluster, kind and mode the provisioning manifest
    grants is declared -- what apply-topology writes, the gate can decide."""
    manifest = load_manifest(DEFAULT_MANIFEST_PATH)
    role = dataclasses.make_dataclass("Role", ["client_id", "grants"])
    roles = [role(cid, spec["grants"]) for cid, spec in manifest["roles"].items()]
    # The kinds the S1 HTTP composition decides with: the file kinds plus the
    # observer_control kinds it injects (the only composition that routes them;
    # the manifest itself names no system cluster).
    descriptors = descriptors_from_manifest(MANIFEST)
    kinds = {**registry_action_kinds(descriptors), **OBSERVER_ACTION_KINDS}
    assert grant_declaration_issues(roles, descriptors, kinds) == []
    assert {m for r in roles for kinds in r.grants.values() for m in kinds.values()}         <= set(GRANT_MODES)


def test_apply_writes_the_manifest_grants(tmp_path):
    manifest = load_manifest(DEFAULT_MANIFEST_PATH)
    db = provision_test_governance_db(tmp_path, clients=[c for c in manifest["roles"] if c != "internal_0"])
    store = MKStore(db)
    tooling = GovernanceTooling(db)
    for client_id in manifest["roles"]:
        if client_id != "internal_0":
            tooling.set_grant(client_id, "file_access", "read", "auto", actor="op")
    # Explicit re-provisioning of every role (occupied internal_0 included).
    warnings = apply_authz_manifest(
        manifest, store=store, tooling=tooling,
        grant_targets=frozenset(manifest["roles"]),
    )
    assert warnings == []
    # The seed's observer_control entry of internal_0 is a system cluster
    # (BL-194 B0-1): inert history the re-provisioning keeps as stored.
    kept = {"internal_0": {"observer_control": {"configure_schedule": "auto", "request_scan": "auto"}}}
    for client_id, role in manifest["roles"].items():
        assert {k: dict(v) for k, v in store.get_client(client_id).grants.items()} \
            == {**role["grants"], **kept.get(client_id, {})}, client_id
