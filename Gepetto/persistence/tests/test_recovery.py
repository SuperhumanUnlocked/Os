"""
Tests for ``Gepetto.persistence.recovery``.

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
  - the recover CLI wiring (dry-run mutates nothing; exit 0 bootable / 1 not).

Exact-version rule (v1): a snapshot restores only if its schema version
equals the current code expectation; restore-then-migrate is a deferred topic.
"""
from __future__ import annotations

import argparse
import shutil
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

import pytest

from Gepetto.persistence.cli import cmd_recover
from Gepetto.persistence.db_registry import DbSpec
from Gepetto.persistence.identity import stamp_identity
from Gepetto.persistence.recovery import (
    RecoveryAction,
    RecoveryCapability,
    RecoveryContext,
    RecoveryPlan,
    SeedRestoreOutcome,
    execute_recovery_plan,
    first_valid,
    plan_recovery,
    recover_database,
    revalidate_snapshot,
    scan_restore_candidates,
)
from Gepetto.persistence.resilience_policy import (
    DEFAULT_FAIL_CLOSED_POLICY,
    load_resilience_policy,
)
from Gepetto.persistence.runner import MigrationRunner
from Gepetto.persistence.snapshot import snapshot_database
from Gepetto.persistence.startup_integrity import (
    IntegrityCategory,
    StartupIntegrityResult,
    classify,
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
) -> RecoveryContext:
    name = db.stem
    cap = RecoveryCapability(name, snapshot_restore=snapshot, seed_restore=seed)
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

    def test_a_missing_productive_store_plans_fail_closed_with_provisioning(
        self, tmp_path
    ):
        gone = tmp_path / "gone.db"
        plan = plan_recovery(
            _classify(gone),
            RecoveryCapability("registry", True, True, productive_state=True),
        )
        assert plan.action is RecoveryAction.FAIL_CLOSED
        assert not plan.boots
        assert str(gone) in plan.reason and "migrate up --db" in plan.reason
        assert plan.recovery_command.endswith("migrate up --db gone")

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


@pytest.mark.gepetto_proof("ec_registry.instance_lifecycle_authority.wiring.persistence")
class TestRegistrySeedWiring:
    @pytest.mark.parametrize("ok,detail", ((True, "restored"), (False, "FK refused")))
    def test_registry_result_and_paths_reach_the_recovery_callback(self, tmp_path, monkeypatch, ok, detail):
        from Gepetto.EC.registry import cli as registry_cli
        from Gepetto.persistence.cli import _registry_seed_restore
        from Gepetto.persistence.recovery import SeedRestoreOutcome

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
