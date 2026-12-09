"""
Tests for ``os_organism.persistence.recovery``.

Exercises the orchestrator against real migrated+stamped DBs and real
current-version snapshots:
  - plan_recovery decision tree (restore classes -> restore; schema_drift ->
    migrate; non_authoritative -> fail-closed; no-arm -> fail-closed),
  - restore-time revalidation (version + L0 role/owner + integrity gate),
  - safe-replace restore preserves the damaged live file and re-verifies,
  - the two-stage seed fallback (preserve+clear -> migrate -> stamp -> import)
    via an injected fake SeedRestore (the EC baseline import is EC's own test),
  - the circuit breaker bounds repeated failures and writes a panic marker;
    a present marker halts auto-recovery; --reset-breaker clears it,
  - the recover CLI wiring (dry-run mutates nothing; exit 0 bootable / 1 not),
  - qualified recovery of a productive store (marked state, CURRENT identity):
    authorized before anything is written, the seed arm built beside the live
    store and swapped in only once it validates (F191-01), nothing for a
    healthy or outdated store, nothing while a release holds the lock.

Exact-version rule (v1): a snapshot restores only if its schema version
equals the current code expectation; restore-then-migrate is a deferred topic.
"""
from __future__ import annotations

import argparse
import re
import shutil
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

import pytest

from os_organism.persistence import recovery as recovery_mod
from os_organism.persistence import state_root
from os_organism.persistence.cli import cmd_recover, main
from os_organism.persistence.db_registry import DbSpec
from os_organism.persistence.identity import stamp_identity
from os_organism.persistence.recovery import (
    RecoveryAction,
    RecoveryCapability,
    RecoveryContext,
    RecoveryPlan,
    RestoreRefused,
    SeedRestoreOutcome,
    execute_recovery_plan,
    first_valid,
    plan_recovery,
    recover_database,
    restore_from_snapshot,
    revalidate_snapshot,
    scan_restore_candidates,
)
from os_organism.persistence.resilience_policy import (
    DEFAULT_FAIL_CLOSED_POLICY,
    load_resilience_policy,
)
from os_organism.persistence.runner import MigrationRunner
from os_organism.persistence.snapshot import snapshot_database
from os_organism.persistence.startup_integrity import (
    IntegrityCategory,
    StartupIntegrityResult,
    classify,
)
from os_organism.persistence.tests.test_state_root import (
    active_release,
    mark_state_root,
)

POLICY = load_resilience_policy().policy
EXPECTED = 2  # matches _migrations() below: 001 + 002


# ==========================================================================
# Fixtures / helpers
# ==========================================================================


def _migrations(tmp_path: Path) -> Path:
    d = tmp_path / "migrations"
    d.mkdir(exist_ok=True)
    (d / "001_create_widgets.sql").write_text(
        "CREATE TABLE widgets (id INTEGER PRIMARY KEY, name TEXT);",
        encoding="utf-8",
    )
    (d / "002_add_color.sql").write_text(
        "ALTER TABLE widgets ADD COLUMN color TEXT;", encoding="utf-8"
    )
    return d


def _good_db(
    tmp_path: Path,
    mig: Path,
    *,
    name: str = "x.db",
    role: str = "registry",
    owner: str = "EC",
    target: int | None = None,
) -> Path:
    """A migrated + stamped DB (a healthy live DB). target<EXPECTED yields an
    older-schema DB, used to forge a wrong-version snapshot."""
    db = tmp_path / name
    MigrationRunner(db, mig).migrate_up(target=target)
    stamp_identity(db, db_role=role, schema_owner=owner)
    return db


def _snapshot(db: Path, snapshot_dir: Path, *, version: int = EXPECTED) -> Path:
    return snapshot_database(db, snapshot_dir, tag="auto", schema_version=version)


def _context(
    db: Path,
    mig: Path,
    snapshot_dir: Path,
    *,
    role: str = "registry",
    owner: str = "EC",
    snapshot: bool = True,
    seed: bool = False,
    seed_cb=None,
    expected: int = EXPECTED,
    productive: bool = False,
) -> RecoveryContext:
    name = db.stem
    cap = RecoveryCapability(name, snapshot_restore=snapshot, seed_restore=seed,
                             productive_state=productive)
    return RecoveryContext(
        db_path=db,
        db_name=name,
        db_role=role,
        schema_owner=owner,
        expected_version=expected,
        snapshot_dir=snapshot_dir,
        migrations_dir=mig,
        capability=cap,
        seed_restore=seed_cb,
    )


def _classify(db: Path, *, expected: int = EXPECTED, role: str = "registry",
              owner: str = "EC"):
    return classify(
        db, expected_version=expected, db_role=role, schema_owner=owner,
        policy=POLICY, db_name=db.stem,
    )


def _fake_seed(db_path: Path) -> SeedRestoreOutcome:
    """Stand-in for the EC baseline import: loads one curated row into the
    freshly migrated + stamped schema. The real EC callback is tested in EC."""
    with closing(sqlite3.connect(str(db_path))) as conn:
        conn.execute("INSERT INTO widgets (name) VALUES ('seeded')")
        conn.commit()
    return SeedRestoreOutcome(ok=True, detail="seeded 1 row")


def _failing_seed(db_path: Path) -> SeedRestoreOutcome:
    return SeedRestoreOutcome(ok=False, detail="seed boom")


def _deferred_result(fc: str, policy=POLICY) -> StartupIntegrityResult:
    """A synthetic INTEGRITY_FAULT result for a deferred semantic class, so the
    prepared plan_recovery branch can be exercised (classify does not emit these
    yet). The disposition under test comes from ``policy``'s severity gradient."""
    return StartupIntegrityResult(
        category=IntegrityCategory.INTEGRITY_FAULT,
        failure_class=fc, rule=policy.severity_gradient[fc],
        setup_state=None, raw_state=fc, recovery_command="<operator-cmd>",
        detail="", current_version=EXPECTED, expected_version=EXPECTED,
        db_name="x", db_path=Path("x.db"),
    )


# ==========================================================================
# plan_recovery — pure decision tree
# ==========================================================================


class TestPlanRecovery:
    def test_ok_plans_none(self, tmp_path):
        db = _good_db(tmp_path, _migrations(tmp_path))
        plan = plan_recovery(_classify(db), RecoveryCapability("x", True, True))
        assert plan.action is RecoveryAction.NONE
        assert plan.boots

    def test_missing_with_capability_plans_restore(self, tmp_path):
        plan = plan_recovery(
            _classify(tmp_path / "gone.db"),
            RecoveryCapability("x", True, False),
        )
        assert plan.action is RecoveryAction.RESTORE_SNAPSHOT
        assert plan.boots

    @pytest.mark.parametrize("arms, operator, action, command", [
        ((True, True), False, RecoveryAction.FAIL_CLOSED,
         "python -m os_organism.persistence recover --db registry"),
        ((False, False), False, RecoveryAction.FAIL_CLOSED,
         "python -m os_organism.persistence restore --db registry --snapshot <path>"),
        ((True, True), True, RecoveryAction.RESTORE_SNAPSHOT, None),
        ((False, False), True, RecoveryAction.FAIL_CLOSED,
         "python -m os_organism.persistence restore --db registry --snapshot <path>"),
    ], ids=["boot-with-arms", "boot-without-arm", "operator-with-arms", "operator-without-arm"])
    def test_a_missing_productive_store_is_never_provisioned_by_migration(
        self, tmp_path, arms, operator, action, command
    ):
        """At boot it fails closed with the operator command; the operator's
        `recover` plans it onto the role's arms. Never `migrate up`."""
        gone = tmp_path / "gone.db"
        plan = plan_recovery(
            _classify(gone),
            RecoveryCapability("registry", *arms, productive_state=True, operator=operator),
        )
        assert plan.action is action
        assert plan.recovery_command == command
        assert "migrate up" not in plan.reason + (plan.recovery_command or "")

    def test_a_corrupt_productive_store_keeps_its_restore_plan(self, tmp_path):
        db = _good_db(tmp_path, _migrations(tmp_path))
        db.write_bytes(b"corrupt header garbage" + b"\x00" * 100)
        plan = plan_recovery(
            _classify(db),
            RecoveryCapability("x", True, False, productive_state=True),
        )
        assert plan.action is RecoveryAction.RESTORE_SNAPSHOT

    def test_restore_class_without_any_arm_plans_fail_closed(self, tmp_path):
        plan = plan_recovery(
            _classify(tmp_path / "gone.db"),
            RecoveryCapability("access", False, False),
        )
        assert plan.action is RecoveryAction.FAIL_CLOSED
        assert not plan.boots

    def test_schema_drift_plans_migrate(self, tmp_path):
        db = _good_db(tmp_path, _migrations(tmp_path))
        result = _classify(db, expected=EXPECTED + 1)  # code ahead of DB
        plan = plan_recovery(result, RecoveryCapability("x", True, True))
        assert plan.action is RecoveryAction.MIGRATE
        assert not plan.boots
        assert plan.recovery_command

    def test_non_authoritative_plans_fail_closed(self, tmp_path):
        db = _good_db(tmp_path, _migrations(tmp_path), role="governance", owner="MK")
        result = _classify(db, role="registry", owner="EC")  # wrong identity
        plan = plan_recovery(result, RecoveryCapability("x", True, True))
        assert plan.action is RecoveryAction.FAIL_CLOSED
        assert not plan.boots

    # --- deferred semantic classes: disposition is read from the policy -----

    def test_cross_db_fk_degraded_boots_per_policy(self):
        # MK policy (2026-07-13 ruling): cross_db_fk_inconsistency is CONDITIONAL
        # -> boots degraded, no restore, surfaces the verify hint.
        plan = plan_recovery(
            _deferred_result("cross_db_fk_inconsistency"),
            RecoveryCapability("x", True, True),
        )
        assert plan.action is RecoveryAction.NONE
        assert plan.boots
        assert plan.recovery_command == "<operator-cmd>"

    def test_data_drift_conditional_per_policy(self):
        # MK policy: data_drift is conditional -> boots degraded but surfaces
        # the operator condition; NOT a flat hardcoded boots-true.
        plan = plan_recovery(
            _deferred_result("data_drift"),
            RecoveryCapability("x", True, True),
        )
        assert plan.action is RecoveryAction.NONE
        assert plan.boots
        assert plan.recovery_command is not None
        assert "boot=conditional" in plan.reason

    def test_deferred_disposition_follows_policy_not_hardcode(self):
        # Same class under the fail-closed fallback (boot=no) -> fail-closed.
        # Proves the branch reads the policy rule instead of hardcoding boots.
        plan = plan_recovery(
            _deferred_result("data_drift", DEFAULT_FAIL_CLOSED_POLICY),
            RecoveryCapability("x", True, True),
        )
        assert plan.action is RecoveryAction.FAIL_CLOSED
        assert not plan.boots


# ==========================================================================
# revalidate_snapshot + candidate scan — the universal safety clause
# ==========================================================================


class TestRevalidation:
    def test_valid_current_version_snapshot_passes(self, tmp_path):
        mig = _migrations(tmp_path)
        snap = _snapshot(_good_db(tmp_path, mig), tmp_path / "snaps")
        c = revalidate_snapshot(
            snap, expected_version=EXPECTED,
            expected_role="registry", expected_owner="EC",
        )
        assert c.valid

    def test_wrong_version_rejected(self, tmp_path):
        mig = _migrations(tmp_path)
        snap = _snapshot(_good_db(tmp_path, mig), tmp_path / "snaps")
        c = revalidate_snapshot(
            snap, expected_version=EXPECTED + 1,
            expected_role="registry", expected_owner="EC",
        )
        assert not c.valid
        assert "version" in c.reason

    def test_wrong_role_rejected(self, tmp_path):
        mig = _migrations(tmp_path)
        snap = _snapshot(_good_db(tmp_path, mig), tmp_path / "snaps")  # registry/EC
        c = revalidate_snapshot(
            snap, expected_version=EXPECTED,
            expected_role="governance", expected_owner="MK",
        )
        assert not c.valid
        assert "identity" in c.reason

    def test_corrupt_snapshot_rejected(self, tmp_path):
        bad = tmp_path / "bad.snapshot.db"
        bad.write_bytes(b"not sqlite at all" + b"\x00" * 100)
        c = revalidate_snapshot(
            bad, expected_version=EXPECTED,
            expected_role="registry", expected_owner="EC",
        )
        assert not c.valid

    def test_scan_newest_first_skips_invalid_uses_older_valid(self, tmp_path):
        # Forge two snapshots for stem "x": an OLDER valid (v2) and a NEWER
        # invalid (v1, wrong version). Scan must skip the newer and pick the
        # older valid one. Names carry fixed-width timestamps (lexical order).
        # Source via snapshot_database (VACUUM INTO -> clean single file),
        # then rename into place so the timestamps are deterministic.
        mig = _migrations(tmp_path)
        src = tmp_path / "src"
        snaps = tmp_path / "snaps"
        snaps.mkdir()
        good_snap = _snapshot(
            _good_db(tmp_path, mig, name="good.db"), src, version=EXPECTED
        )
        old_snap = _snapshot(
            _good_db(tmp_path, mig, name="old.db", target=1), src, version=1
        )
        older_valid = snaps / "x.20260101T000000Z.v2.auto.snapshot.db"
        newer_invalid = snaps / "x.20260201T000000Z.v1.auto.snapshot.db"
        shutil.copy2(good_snap, older_valid)
        shutil.copy2(old_snap, newer_invalid)
        cands = scan_restore_candidates(
            snaps, "x", expected_version=EXPECTED,
            expected_role="registry", expected_owner="EC",
        )
        assert not cands[0].valid          # newest first, and it is invalid
        assert cands[1].valid
        assert first_valid(cands).path == older_valid


# ==========================================================================
# Restore mechanics — safe-replace, preservation, seed fallback
# ==========================================================================


class TestRestoreMechanics:
    def test_missing_db_restored_from_snapshot(self, tmp_path):
        mig = _migrations(tmp_path)
        snaps = tmp_path / "snaps"
        db = _good_db(tmp_path, mig, name="x.db")
        _snapshot(db, snaps)
        db.unlink()  # missing_empty
        result = recover_database(_context(db, mig, snaps, snapshot=True), POLICY)
        assert result.success
        assert result.action_taken is RecoveryAction.RESTORE_SNAPSHOT
        assert db.exists()
        assert _classify(db).category is IntegrityCategory.OK

    def test_corruption_restored_and_corrupt_file_preserved(self, tmp_path):
        mig = _migrations(tmp_path)
        snaps = tmp_path / "snaps"
        db = _good_db(tmp_path, mig, name="x.db")
        _snapshot(db, snaps)
        db.write_bytes(b"corrupted header garbage" + b"\x00" * 100)
        result = recover_database(_context(db, mig, snaps, snapshot=True), POLICY)
        assert result.success
        assert result.action_taken is RecoveryAction.RESTORE_SNAPSHOT
        assert result.preserved is not None and result.preserved.exists()
        assert ".corrupt." in result.preserved.name
        assert _classify(db).category is IntegrityCategory.OK

    def test_missing_no_snapshot_uses_seed_fallback(self, tmp_path):
        mig = _migrations(tmp_path)
        snaps = tmp_path / "snaps"  # never created -> no snapshots
        db = tmp_path / "x.db"      # missing
        ctx = _context(db, mig, snaps, snapshot=True, seed=True, seed_cb=_fake_seed)
        result = recover_database(ctx, POLICY)
        assert result.success
        assert result.action_taken is RecoveryAction.RESTORE_SEED
        assert _classify(db).category is IntegrityCategory.OK
        with closing(sqlite3.connect(str(db))) as c:
            n = c.execute(
                "SELECT COUNT(*) FROM widgets WHERE name='seeded'"
            ).fetchone()[0]
        assert n == 1  # two-stage fallback: migrate -> stamp -> seed import ran

    def test_snapshot_precedes_seed_when_both_available(self, tmp_path):
        mig = _migrations(tmp_path)
        snaps = tmp_path / "snaps"
        db = _good_db(tmp_path, mig, name="x.db")
        _snapshot(db, snaps)
        db.unlink()
        ctx = _context(db, mig, snaps, snapshot=True, seed=True, seed_cb=_fake_seed)
        result = recover_database(ctx, POLICY)
        assert result.action_taken is RecoveryAction.RESTORE_SNAPSHOT  # not seed
        with closing(sqlite3.connect(str(db))) as c:
            n = c.execute(
                "SELECT COUNT(*) FROM widgets WHERE name='seeded'"
            ).fetchone()[0]
        assert n == 0  # seed arm was NOT taken

    def test_missing_db_leaves_nothing_to_preserve(self, tmp_path):
        # missing_empty restore: no live file exists, so nothing is preserved
        # (the .corrupt. preservation path is covered by the corruption test).
        mig = _migrations(tmp_path)
        snaps = tmp_path / "snaps"
        db = _good_db(tmp_path, mig, name="x.db")
        _snapshot(db, snaps)
        db.unlink()
        result = recover_database(_context(db, mig, snaps, snapshot=True), POLICY)
        assert result.success
        assert result.preserved is None


# ==========================================================================
# Decision routing end-to-end — restore is NOT always the remedy
# ==========================================================================


class TestRecoverDatabaseRouting:
    def test_ok_db_no_action_no_touch(self, tmp_path):
        mig = _migrations(tmp_path)
        db = _good_db(tmp_path, mig)
        result = recover_database(_context(db, mig, tmp_path / "snaps"), POLICY)
        assert result.success
        assert result.action_taken is RecoveryAction.NONE

    def test_schema_drift_routes_to_migrate_not_restore(self, tmp_path):
        mig = _migrations(tmp_path)
        snaps = tmp_path / "snaps"
        db = _good_db(tmp_path, mig)
        _snapshot(db, snaps)  # a snapshot exists, but must NOT be used
        ctx = _context(db, mig, snaps, snapshot=True, expected=EXPECTED + 1)
        result = recover_database(ctx, POLICY)
        assert result.action_taken is RecoveryAction.MIGRATE
        assert not result.success
        assert result.recovery_command
        # DB untouched: still the original migrated+stamped file at v2
        assert _classify(db).category is IntegrityCategory.OK

    def test_non_authoritative_fails_closed_no_restore(self, tmp_path):
        mig = _migrations(tmp_path)
        snaps = tmp_path / "snaps"
        db = _good_db(tmp_path, mig, role="governance", owner="MK")
        _snapshot(db, snaps)  # snapshot exists but identity is wrong for registry
        ctx = _context(
            db, mig, snaps, role="registry", owner="EC",
            snapshot=True, seed=True, seed_cb=_fake_seed,
        )
        result = recover_database(ctx, POLICY)
        assert result.action_taken is RecoveryAction.FAIL_CLOSED
        assert not result.success

    def test_governance_missing_no_snapshot_fails_closed_with_panic(self, tmp_path):
        mig = _migrations(tmp_path)
        snaps = tmp_path / "snaps"  # empty
        db = tmp_path / "gov.db"    # missing
        ctx = _context(
            db, mig, snaps, role="governance", owner="MK",
            snapshot=True, seed=False,  # snapshot-only, NO seed arm (v1)
        )
        result = recover_database(ctx, POLICY)
        assert not result.success
        assert result.action_taken is RecoveryAction.FAIL_CLOSED
        assert result.panic_marker is not None and result.panic_marker.exists()


# ==========================================================================
# Circuit breaker + panic marker
# ==========================================================================


class TestBreakerAndPanic:
    def _failing_ctx(self, tmp_path):
        mig = _migrations(tmp_path)
        db = tmp_path / "x.db"
        # snapshot OFF, seed ON but failing -> every attempt fails without
        # writing panic, so the breaker is what eventually trips.
        return _context(
            db, mig, tmp_path / "snaps",
            snapshot=False, seed=True, seed_cb=_failing_seed,
        )

    _PLAN = RecoveryPlan(
        RecoveryAction.RESTORE_SNAPSHOT, "missing_empty", "test", boots=True
    )

    def test_breaker_exhaustion_writes_panic(self, tmp_path):
        ctx = self._failing_ctx(tmp_path)
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        result = None
        for _ in range(POLICY.circuit_breaker.max_attempts + 1):
            result = execute_recovery_plan(self._PLAN, ctx, POLICY, now=now)
        assert result.action_taken is RecoveryAction.FAIL_CLOSED
        assert result.panic_marker is not None and result.panic_marker.exists()

    def test_panic_present_refuses_auto_recovery(self, tmp_path):
        ctx = self._failing_ctx(tmp_path)
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        for _ in range(POLICY.circuit_breaker.max_attempts + 1):
            execute_recovery_plan(self._PLAN, ctx, POLICY, now=now)
        # A further attempt sees the marker and halts immediately.
        again = execute_recovery_plan(self._PLAN, ctx, POLICY, now=now)
        assert again.action_taken is RecoveryAction.FAIL_CLOSED
        assert again.panic_marker is not None
        assert "panic marker present" in again.detail

    def test_reset_breaker_clears_panic_and_reattempts(self, tmp_path):
        ctx = self._failing_ctx(tmp_path)
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        for _ in range(POLICY.circuit_breaker.max_attempts + 1):
            execute_recovery_plan(self._PLAN, ctx, POLICY, now=now)
        # Operator override: clears the marker first, then attempts afresh.
        after = execute_recovery_plan(
            self._PLAN, ctx, POLICY, now=now, reset_breaker=True
        )
        # Re-attempted (the seed still fails), but as a fresh window: the
        # breaker is back to 1 attempt and no panic was re-written.
        assert after.breaker is not None and after.breaker.attempts == 1
        assert not after.breaker.tripped


# ==========================================================================
# recover CLI wiring
# ==========================================================================


class TestCliRecover:
    def _spec(self, tmp_path, mig):
        # registry role, baseline_path=None -> snapshot-only (no EC seam pulled
        # into the persistence suite). The seed arm is covered by the library
        # tests above via the fake callback.
        return DbSpec(
            name="x", db_path=tmp_path / "x.db", migrations_dir=mig,
            seeds_dir=None, db_role="registry", schema_owner="EC",
        )

    def test_dry_run_renders_plan_without_mutation(self, tmp_path):
        mig = _migrations(tmp_path)
        spec = self._spec(tmp_path, mig)
        MigrationRunner(spec.db_path, mig).migrate_up()
        stamp_identity(spec.db_path, db_role="registry", schema_owner="EC")
        snapshot_database(
            spec.db_path, spec.db_path.parent / "snapshots",
            tag="t", schema_version=EXPECTED,
        )
        spec.db_path.write_bytes(b"corruptxx" + b"\x00" * 100)
        rc = cmd_recover(
            argparse.Namespace(db="x", dry_run=True, reset_breaker=False),
            {"x": spec},
        )
        assert rc == 0
        # Still corrupt: dry-run mutated nothing.
        assert _classify(spec.db_path).failure_class == "file_header_corruption"

    def test_live_restore_exits_zero(self, tmp_path):
        mig = _migrations(tmp_path)
        spec = self._spec(tmp_path, mig)
        MigrationRunner(spec.db_path, mig).migrate_up()
        stamp_identity(spec.db_path, db_role="registry", schema_owner="EC")
        snapshot_database(
            spec.db_path, spec.db_path.parent / "snapshots",
            tag="t", schema_version=EXPECTED,
        )
        spec.db_path.unlink()
        rc = cmd_recover(
            argparse.Namespace(db="x", dry_run=False, reset_breaker=False),
            {"x": spec},
        )
        assert rc == 0
        assert _classify(spec.db_path).category is IntegrityCategory.OK

    def test_no_restore_source_exits_one(self, tmp_path):
        mig = _migrations(tmp_path)
        spec = self._spec(tmp_path, mig)  # snapshot-only, no seed, no snapshot
        MigrationRunner(spec.db_path, mig).migrate_up()
        stamp_identity(spec.db_path, db_role="registry", schema_owner="EC")
        spec.db_path.unlink()  # missing, nothing to restore from
        rc = cmd_recover(
            argparse.Namespace(db="x", dry_run=False, reset_breaker=False),
            {"x": spec},
        )
        assert rc == 1


@pytest.mark.os_organism_proof("ec_registry.instance_lifecycle_authority.wiring.persistence")
class TestRegistrySeedWiring:
    @pytest.mark.parametrize("ok,detail", ((True, "restored"), (False, "FK refused")))
    def test_registry_result_and_paths_reach_the_recovery_callback(self, tmp_path, monkeypatch, ok, detail):
        from os_organism.EC.registry import cli as registry_cli
        from os_organism.persistence.cli import _registry_seed_restore
        from os_organism.persistence.recovery import SeedRestoreOutcome

        baseline = tmp_path / "baseline.json"
        database = tmp_path / "registry.db"
        calls = []

        def restore(db_path, source):
            calls.append((db_path, source))
            return registry_cli.BaselineRestoreResult(ok=ok, detail=detail)

        monkeypatch.setattr(registry_cli, "restore_baseline_into", restore)
        callback = _registry_seed_restore(baseline)
        assert calls == []
        result = callback(database)
        assert calls == [(database, baseline)]
        assert isinstance(result, SeedRestoreOutcome)
        assert (result.ok, result.detail) == (ok, detail)


# ==========================================================================
# A store without its directory: a verdict, never a traceback
# ==========================================================================


def _entries(root: Path) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*")) if root.exists() else []


class TestAStoreWithoutItsDirectory:
    """The breaker, the panic marker and the arms write beside the store. A
    missing `<state root>/<role>` directory is made once, on the restore path
    only, inside a state root that exists; a write that fails is FAIL_CLOSED."""

    def _seeded(self, db: Path, mig: Path) -> RecoveryContext:
        return _context(db, mig, db.parent / "snapshots", snapshot=True, seed=True, seed_cb=_fake_seed)

    def _run(self, db: Path, ctx: RecoveryContext):
        return execute_recovery_plan(plan_recovery(_classify(db), ctx.capability), ctx, POLICY)

    def test_a_missing_file_in_its_directory_is_recovered_as_before(self, tmp_path):
        mig = _migrations(tmp_path)
        db = tmp_path / "state" / "registry" / "registry.db"
        db.parent.mkdir(parents=True)
        result = self._run(db, self._seeded(db, mig))
        assert (result.success, result.action_taken) == (True, RecoveryAction.RESTORE_SEED), result.detail
        assert _classify(db).category is IntegrityCategory.OK

    def test_a_missing_directory_is_made_once_and_recovered_as_a_missing_file(self, tmp_path):
        mig = _migrations(tmp_path)
        state = tmp_path / "state"
        state.mkdir()
        db = state / "registry" / "registry.db"
        result = self._run(db, self._seeded(db, mig))
        assert (result.success, result.action_taken, result.detail) == (
            True, RecoveryAction.RESTORE_SEED, "restored from committed seed baseline.")
        assert [p for p in _entries(state) if "/" not in p] == ["registry"], "exactly one directory made"
        assert _classify(db).category is IntegrityCategory.OK

    def test_a_missing_state_root_fails_closed_and_creates_nothing(self, tmp_path):
        mig = _migrations(tmp_path)
        db = tmp_path / "no-state-root" / "registry" / "registry.db"
        result = self._run(db, self._seeded(db, mig))
        assert (result.success, result.action_taken) == (False, RecoveryAction.FAIL_CLOSED)
        assert f"the state root {db.parent.parent} of registry.db does not exist" in result.detail
        assert not (tmp_path / "no-state-root").exists()

    def test_a_breaker_that_cannot_be_written_fails_closed_before_any_arm(self, tmp_path, monkeypatch):
        mig = _migrations(tmp_path)
        db = tmp_path / "state" / "registry" / "registry.db"
        db.parent.mkdir(parents=True)
        seeded: list[Path] = []

        def denied(path, state):
            raise PermissionError(13, "denied (seam)", str(path))

        monkeypatch.setattr(recovery_mod, "_save_breaker", denied)
        ctx = _context(db, mig, db.parent / "snapshots", snapshot=True, seed=True,
                       seed_cb=lambda path: seeded.append(path) or _fake_seed(path))
        result = self._run(db, ctx)
        breaker = recovery_mod._breaker_path(db, ctx.db_name)
        assert (result.success, result.action_taken) == (False, RecoveryAction.FAIL_CLOSED)
        assert f"the breaker sidecar {breaker} could not be written (PermissionError" in result.detail
        assert seeded == [] and not db.exists(), "no arm ran"

    def test_a_panic_marker_that_cannot_be_written_fails_closed(self, tmp_path, monkeypatch):
        mig = _migrations(tmp_path)
        db = tmp_path / "state" / "registry" / "registry.db"
        db.parent.mkdir(parents=True)

        def denied(path, **_):
            raise PermissionError(13, "denied (seam)", str(path))

        monkeypatch.setattr(recovery_mod, "_write_panic", denied)
        ctx = _context(db, mig, db.parent / "snapshots", snapshot=True, seed=False)
        result = self._run(db, ctx)
        panic = recovery_mod._panic_path(db, ctx.db_name)
        assert (result.success, result.action_taken) == (False, RecoveryAction.FAIL_CLOSED)
        assert f"the panic marker {panic} could not be written (PermissionError" in result.detail
        assert result.recovery_command == plan_recovery(_classify(db), ctx.capability).recovery_command

    def test_a_dry_run_reports_the_plan_and_creates_nothing(self, tmp_path, capsys):
        mig = _migrations(tmp_path)
        state = tmp_path / "state"
        state.mkdir()
        spec = DbSpec(name="registry", db_path=state / "registry" / "registry.db", migrations_dir=mig,
                      seeds_dir=None, db_role="registry", schema_owner="EC")
        assert main(["recover", "--db", "registry", "--dry-run"], db_registry={"registry": spec}) == 0
        assert "registry | DRY-RUN | action=restore_snapshot | boots=False" in capsys.readouterr().out
        assert _entries(state) == []


class TestADryRunBootsOnlyWithASource:
    """`preflight --dry-run` and `recover --dry-run` qualify a RESTORE_SNAPSHOT
    plan read-only, in the live run's order: panic marker, newest valid
    snapshot, seed arm, nothing. The state tree is unchanged by each."""

    def _world(self, tmp_path, *, seeded: bool = False):
        mig = _migrations(tmp_path)
        state = tmp_path / "state"
        (state / "registry").mkdir(parents=True)
        db = state / "registry" / "registry.db"  # missing file: missing_empty -> RESTORE_SNAPSHOT
        spec = DbSpec(name="registry", db_path=db, migrations_dir=mig, seeds_dir=None,
                      db_role="registry", schema_owner="EC",
                      baseline_path=(tmp_path / "registry_baseline.json") if seeded else None)
        return state, db, {"registry": spec}, mig

    def _dry(self, argv, specs, state, capsys):
        before = _tree(state)
        code = main(argv, db_registry=specs)
        out = capsys.readouterr().out
        assert _tree(state) == before, "a dry run writes nothing"
        return code, out

    def test_a_panic_marker_is_not_bootable(self, tmp_path, capsys):
        state, db, specs, _ = self._world(tmp_path)
        marker = recovery_mod._panic_path(db, "registry")
        marker.write_text("{}", encoding="utf-8")
        code, out = self._dry(["preflight", "--dry-run"], specs, state, capsys)
        assert code == 1, out
        assert "registry | DRY-RUN | action=restore_snapshot | boots=False" in out
        assert f"  reason: panic marker {marker} present; auto-recovery halted" in out

    def test_a_valid_snapshot_is_bootable_and_named(self, tmp_path, capsys):
        state, db, specs, mig = self._world(tmp_path)
        snap = _snapshot(_good_db(tmp_path / "src", mig, name="registry.db"), db.parent / "snapshots")
        code, out = self._dry(["preflight", "--dry-run"], specs, state, capsys)
        assert code == 0, out
        assert "registry | DRY-RUN | action=restore_snapshot | boots=True" in out
        assert f"  reason: newest valid snapshot {snap.name}" in out

    def test_a_wired_seed_arm_is_bootable(self, tmp_path, capsys, monkeypatch):
        from os_organism.persistence import cli as cli_mod

        monkeypatch.setattr(cli_mod, "_registry_seed_restore", lambda baseline: _fake_seed)
        state, _db, specs, _ = self._world(tmp_path, seeded=True)
        code, out = self._dry(["preflight", "--dry-run"], specs, state, capsys)
        assert code == 0, out
        assert "registry | DRY-RUN | action=restore_snapshot | boots=True" in out
        assert "  reason: seed fallback, no valid snapshot" in out

    def test_no_source_is_not_bootable(self, tmp_path, capsys):
        state, _db, specs, _ = self._world(tmp_path)
        code, out = self._dry(["preflight", "--dry-run"], specs, state, capsys)
        assert code == 1, out
        assert "registry | DRY-RUN | action=restore_snapshot | boots=False" in out
        assert "  reason: no valid snapshot and no seed fallback" in out

    def test_recover_dry_run_reports_the_same_qualification(self, tmp_path, capsys):
        state, _db, specs, _ = self._world(tmp_path)
        code, out = self._dry(["recover", "--db", "registry", "--dry-run"], specs, state, capsys)
        assert code == 0, out  # recover --dry-run renders the plan; its exit is unchanged
        assert "registry | DRY-RUN | action=restore_snapshot | boots=False" in out
        assert "  reason: no valid snapshot and no seed fallback" in out

    def test_without_a_source_the_dry_run_and_the_live_run_both_refuse(self, tmp_path, capsys):
        state, _db, specs, _ = self._world(tmp_path)
        dry, out = self._dry(["preflight", "--dry-run"], specs, state, capsys)
        live = main(["preflight"], db_registry=specs)
        live_out = capsys.readouterr().out
        assert (dry, live) == (1, 1), (out, live_out)
        assert "registry | DRY-RUN | action=restore_snapshot | boots=False" in out
        assert "registry | recovery fail_closed | success=False" in live_out
        assert "  detail: no valid snapshot and no seed fallback; manual recovery required." in live_out


# ==========================================================================
# Qualified recovery of a productive store (BL-191: F191-01, release lock)
# ==========================================================================

_CORRUPT = b"corrupt header garbage" + b"\x00" * 4000


def _tree(root: Path) -> dict[str, bytes | None]:
    return {p.relative_to(root).as_posix(): p.read_bytes() if p.is_file() else None
            for p in sorted(root.rglob("*"))}


class TestQualifiedRecovery:

    @pytest.fixture(autouse=True)
    def _production(self, tmp_path, monkeypatch):
        """A marked state root this code (the active release) is configured for."""
        self.state = tmp_path / "prod-state"
        self.state.mkdir()
        monkeypatch.setattr(state_root, "resolve_state_root", lambda **_: self.state)
        self.prod = tmp_path / "prod"
        active_release(self.prod)
        monkeypatch.setattr(state_root, "_code_root", lambda: self.prod / "current")
        assert state_root.is_production_root()
        self.mig = _migrations(tmp_path)
        self.snaps = self.state / "registry" / "snapshots"
        self.tmp = tmp_path

    def _store(self, *, target: int | None = None) -> Path:
        """A healthy registry built unmarked, placed, then the root marked."""
        built = _good_db(self.tmp / "build", self.mig, name="registry.db", target=target)
        db = self.state / "registry" / "registry.db"
        db.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(built, db)
        mark_state_root(self.state)
        return db

    def _ctx(self, db: Path, seed_cb) -> RecoveryContext:
        return _context(db, self.mig, self.snaps, snapshot=True, seed=True,
                        seed_cb=seed_cb, productive=True)

    def test_a_corrupt_store_is_rebuilt_beside_it_and_swapped_in_only_once_valid(
        self, monkeypatch
    ):
        """F191-01: no valid snapshot, so the seed arm runs. It builds at the
        authority's replacement path; the corrupt live file is still there,
        unchanged, through the seed import and the revalidation of the build."""
        db = self._store()
        db.write_bytes(_CORRUPT)
        live_during_build: list[tuple[str, bool]] = []

        def seed(path: Path) -> SeedRestoreOutcome:
            live_during_build.append((path.name, db.read_bytes() == _CORRUPT))
            return _fake_seed(path)

        real_revalidate = recovery_mod.revalidate_snapshot

        def revalidate(path, **kwargs):
            if path != db:
                live_during_build.append((Path(path).name, db.read_bytes() == _CORRUPT))
            return real_revalidate(path, **kwargs)

        monkeypatch.setattr(recovery_mod, "revalidate_snapshot", revalidate)
        result = recover_database(self._ctx(db, seed), POLICY)
        assert result.success, result.detail
        assert result.action_taken is RecoveryAction.RESTORE_SEED
        assert [ok for _, ok in live_during_build] == [True, True]
        assert {name for name, _ in live_during_build} == {live_during_build[0][0]}
        assert live_during_build[0][0].startswith("registry.db.rebuild-tmp.")
        assert _classify(db).category is IntegrityCategory.OK
        assert result.preserved.read_bytes() == _CORRUPT
        assert not list(db.parent.glob("registry.db.rebuild-tmp.*"))

    def test_a_failed_rebuild_leaves_the_store_and_its_sidecars_untouched(self):
        """Judged from the vetted plan on: the arm itself (authorization, build,
        removal of the failed build) writes nothing to the store or its sidecars."""
        db = self._store()
        db.write_bytes(_CORRUPT)
        plan = plan_recovery(_classify(db), self._ctx(db, _failing_seed).capability)
        wal = db.with_name(db.name + "-wal")
        wal.write_bytes(b"\x01" * 512)
        result = execute_recovery_plan(plan, self._ctx(db, _failing_seed), POLICY)
        assert not result.success
        assert "seed import failed" in result.detail
        assert db.read_bytes() == _CORRUPT and wal.read_bytes() == b"\x01" * 512
        assert not list(db.parent.glob("registry.db.rebuild-tmp.*"))
        assert not list(db.parent.glob("registry.db.corrupt.*"))

    @pytest.mark.parametrize("target, failure_class", [
        (None, "file_header_corruption"), (1, "schema_drift"),
    ], ids=["healthy-claimed-corrupt", "outdated"])
    def test_no_arm_runs_for_a_healthy_or_outdated_store(self, target, failure_class):
        db = self._store(target=target)
        breaker = recovery_mod._breaker_path(db, "registry")
        breaker.write_text("{}", encoding="utf-8")  # a reset would delete it
        before = _tree(self.state)
        plan = RecoveryPlan(RecoveryAction.RESTORE_SNAPSHOT, failure_class, "forged", boots=True)
        result = execute_recovery_plan(plan, self._ctx(db, _fake_seed), POLICY, reset_breaker=True)
        assert result.action_taken is RecoveryAction.FAIL_CLOSED and not result.success
        assert result.detail.startswith("RECOVERY_NOT_QUALIFIED:")
        assert _tree(self.state) == before

    # -- the raw preserve: every path that replaces or rebuilds a store -------

    _WAL = b"frames the damaged file never received " * 100
    _PATHS = ["snapshot-arm", "seed-rebuild", "seed-fallback", "restore"]

    def _damaged(self, path: str) -> Path:
        """A garbage-header registry with a -wal of known bytes. The seed
        rebuild runs on the marked state root; the others on a plain dir."""
        if path == "seed-rebuild":
            db = self._store()
        else:
            built = _good_db(self.tmp / "plain-build", self.mig, name="registry.db")
            (self.tmp / "plain").mkdir()
            db = self.tmp / "plain" / "registry.db"
            shutil.copyfile(built, db)
        db.write_bytes(_CORRUPT)
        return db

    def _through(self, path: str, db: Path):
        """Run one path from the moment it may act (the arms from their vetted
        plan on: the diagnostic open before a plan is not this rule's
        subject). Returns the RecoveryResult, or the restore's refusal text."""
        snaps = db.parent / "snapshots"
        if path in ("snapshot-arm", "restore"):
            source = _good_db(self.tmp / "snap-src", self.mig, name="registry.db")
            snap = _snapshot(source, snaps if path == "snapshot-arm" else self.tmp / "pick")
        ctx = {
            "snapshot-arm": lambda: _context(db, self.mig, snaps),
            "seed-fallback": lambda: _context(db, self.mig, snaps, snapshot=False, seed=True,
                                              seed_cb=_fake_seed),
            "seed-rebuild": lambda: self._ctx(db, _fake_seed),
            "restore": lambda: None,
        }[path]()
        plan = None if ctx is None else plan_recovery(_classify(db), ctx.capability)
        db.with_name(db.name + "-wal").write_bytes(self._WAL)
        if ctx is not None:
            return execute_recovery_plan(plan, ctx, POLICY)
        spec = DbSpec(name="registry", db_path=db, migrations_dir=self.mig, seeds_dir=None,
                      db_role="registry", schema_owner="EC")
        try:
            restore_from_snapshot("registry", snap, actor="test:recovery", registry={"registry": spec})
        except RestoreRefused as refused:
            return str(refused)
        raise AssertionError("a restore over a garbage-header store must refuse at its pre_restore snapshot")

    @staticmethod
    def _preserve_set(db: Path) -> list[Path]:
        shape = re.compile(re.escape(db.name) + r"\.(corrupt|pre-recover)\.\d{8}T\d{6}Z(-wal|-shm|-journal)?")
        return sorted(p for p in db.parent.iterdir() if shape.fullmatch(p.name))

    @pytest.mark.parametrize("path", _PATHS)
    def test_a_corrupt_stores_wal_is_preserved_byte_for_byte(self, path):
        """The raw preserve is each path's first touch of the live files: the
        garbage-header main file and its -wal are kept as they were (the
        restore keeps them, then refuses at its pre_restore snapshot)."""
        db = self._damaged(path)
        outcome = self._through(path, db)
        if path != "restore":
            assert outcome.success, outcome.detail
        else:
            assert "no pre-restore snapshot" in outcome, outcome
        main, wal = self._preserve_set(db)
        assert (main.read_bytes(), wal.read_bytes()) == (_CORRUPT, self._WAL)
        assert wal.name == main.name + "-wal"
        assert (".corrupt." if path != "restore" else ".pre-recover.") in main.name

    @pytest.mark.parametrize("fault", ["copy-raises", "copy-short"])
    @pytest.mark.parametrize("path", _PATHS)
    def test_an_incomplete_preserve_refuses_before_any_replace(self, monkeypatch, path, fault):
        """The -wal copy fails or comes out short: the path ends as a refusal
        naming the preserve, the live files are byte-identical, nothing was
        replaced or rebuilt, and no partial preserve set is left."""
        real = recovery_mod._copy_raw

        def copy(source: Path, target: Path) -> None:
            if not target.name.endswith("-wal"):
                return real(source, target)
            if fault == "copy-raises":
                raise PermissionError(13, "denied (seam)", str(target))
            target.write_bytes(source.read_bytes()[:-1])

        monkeypatch.setattr(recovery_mod, "_copy_raw", copy)
        db = self._damaged(path)
        outcome = self._through(path, db)
        detail = outcome if isinstance(outcome, str) else outcome.detail
        if path != "restore":
            assert not outcome.success
        assert "could not be preserved" in detail and "nothing was replaced" in detail, detail
        assert (fault == "copy-short") == ("has " in detail), detail
        assert db.read_bytes() == _CORRUPT
        assert db.with_name(db.name + "-wal").read_bytes() == self._WAL
        assert self._preserve_set(db) == []
        assert not [p for p in db.parent.iterdir() if "-tmp." in p.name]

    def _missing_directory(self) -> Path:
        """A productive registry whose `<state root>/registry` directory is gone."""
        db = self._store()
        shutil.rmtree(db.parent)
        return db

    def test_a_missing_productive_directory_is_made_only_under_a_granted_authority(self, monkeypatch, capsys):
        """As the qualified missing-store case: the operator's `recover`
        rebuilds the store from its seed, the directory made after the
        authority decided."""
        from os_organism.persistence import cli as cli_mod
        from os_organism.persistence._db import applied_schema_version
        from os_organism.persistence.identity import verify_identity

        db = self._missing_directory()
        monkeypatch.setattr(cli_mod, "_registry_seed_restore", lambda baseline: _fake_seed)
        specs = {"registry": DbSpec(name="registry", db_path=db, migrations_dir=self.mig, seeds_dir=None,
                                    db_role="registry", schema_owner="EC",
                                    baseline_path=self.tmp / "registry_baseline.json")}
        assert main(["recover", "--db", "registry"], db_registry=specs) == 0, capsys.readouterr()
        assert "registry | recovery restore_seed | success=True" in capsys.readouterr().out
        assert _classify(db).category is IntegrityCategory.OK
        assert verify_identity(db, expected_role="registry", expected_owner="EC").ok
        with closing(sqlite3.connect(db)) as conn:
            assert applied_schema_version(conn) == EXPECTED
        assert not list(db.parent.glob("registry.db.rebuild-tmp.*"))

    def test_a_refused_authority_creates_no_directory(self):
        db = self._missing_directory()
        (self.prod / "release.lock").write_text("{}", encoding="utf-8")
        plan = RecoveryPlan(RecoveryAction.RESTORE_SNAPSHOT, "missing_empty", "operator", boots=True)
        result = execute_recovery_plan(plan, self._ctx(db, _fake_seed), POLICY)
        assert (result.success, result.action_taken) == (False, RecoveryAction.FAIL_CLOSED)
        assert result.detail.startswith("RECOVERY_UNDER_RELEASE_LOCK:"), result.detail
        assert not db.parent.exists()

    @pytest.mark.parametrize("production", [True, False], ids=["qualified", "not-the-production-root"])
    def test_recover_rebuilds_a_missing_productive_store_from_its_seed(self, monkeypatch, capsys, production):
        """The operator's `recover` on a missing productive registry with no
        snapshot: under the qualified-recovery authority the seed arm builds
        it beside the absent path and puts it in place -- present, stamped,
        at the expected version, the seed's row in it. Code that is not the
        active production release holds no such authority: refused, nothing
        written to the state root."""
        from os_organism.persistence import cli as cli_mod
        from os_organism.persistence._db import applied_schema_version
        from os_organism.persistence.identity import verify_identity

        db = self._store()
        db.unlink()
        monkeypatch.setattr(cli_mod, "_registry_seed_restore", lambda baseline: _fake_seed)
        if not production:
            lane = self.tmp / "lane"
            lane.mkdir()
            monkeypatch.setattr(state_root, "_code_root", lambda: lane)
            assert not state_root.is_production_root()
        specs = {"registry": DbSpec(name="registry", db_path=db, migrations_dir=self.mig, seeds_dir=None,
                                    db_role="registry", schema_owner="EC",
                                    baseline_path=self.tmp / "registry_baseline.json")}
        before = _tree(self.state)
        code = main(["recover", "--db", "registry"], db_registry=specs)
        out, err = capsys.readouterr()
        if not production:
            assert code == 1, out + err
            assert "recover | REFUSED | NOT_PRODUCTION_ROOT | " in err, err
            assert "recovery restore_seed" not in out
            assert not db.exists() and _tree(self.state) == before
            return
        assert code == 0, out
        assert "registry | recovery restore_seed | success=True" in out
        assert _classify(db).category is IntegrityCategory.OK
        assert verify_identity(db, expected_role="registry", expected_owner="EC").ok
        with closing(sqlite3.connect(db)) as conn:
            assert applied_schema_version(conn) == EXPECTED
            assert conn.execute("SELECT name FROM widgets").fetchall() == [("seeded",)]
        assert not list(db.parent.glob("registry.db.rebuild-tmp.*"))

    @pytest.mark.parametrize("argv", [
        ["recover", "--db", "registry"],
        ["recover", "--db", "registry", "--dry-run"],
        ["restore", "--db", "registry", "--snapshot", "{snap}"],
        ["restore", "--db", "registry", "--snapshot", "{snap}", "--dry-run"],
    ], ids=" ".join)
    def test_recover_and_restore_refuse_while_a_release_holds_the_lock(self, argv, capsys):
        db = self._store()
        snap = _snapshot(_good_db(self.tmp / "other", self.mig), self.tmp / "unmarked-snaps")
        # Committed rows that live only in the -wal: any open would fold them.
        conn = sqlite3.connect(db)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA wal_autocheckpoint=0")
        conn.execute("INSERT INTO widgets (name) VALUES ('held')")
        conn.commit()
        wal = db.with_name(db.name + "-wal")
        shutil.copy2(wal, db.with_name("held"))
        conn.close()
        db.with_name("held").replace(wal)
        (self.prod / "release.lock").write_text("{}", encoding="utf-8")
        specs = {"registry": DbSpec(name="registry", db_path=db, migrations_dir=self.mig,
                                    seeds_dir=None, db_role="registry", schema_owner="EC")}
        before = _tree(self.state)
        argv = [str(snap) if a == "{snap}" else a for a in argv]
        assert main(argv, db_registry=specs) == 1
        assert "| REFUSED | RECOVERY_UNDER_RELEASE_LOCK |" in capsys.readouterr().err
        assert _tree(self.state) == before
