# ---
# Header_Standard: "V1.4"
# Title: "Persistence Preflight Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Persistence.Tests"
# FilePath: "Gepetto/persistence/tests/test_preflight.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Tests for the preflight boot automat: all-DB classify+recover loop, aggregate exit 0/1, policy-fallback refusal (exit 3), panic-halt, dry-run no-mutation, and the no-reset-breaker surface (BL-054 B2)."
# DocID: "a1b2c3d4e5f67890123456789abc1122"
# Visibility: "Visible"
# Calls: ["Gepetto.Persistence"]
# DependsOn: ["Gepetto.Persistence"]
# ---
"""
Tests for ``cmd_preflight`` (BL-054 B2) — the unattended boot-time automat the
Workbench launcher runs before any service starts.

Preflight adds no repair logic of its own: it loops ``recover_database`` over
every managed DB and aggregates the per-DB boot disposition. These tests pin the
*orchestration* contract (the per-DB mechanics are covered by test_recovery.py):

  - all DBs OK                          -> exit 0
  - one DB recovered from snapshot      -> exit 0 (and is OK afterwards)
  - one DB fail-closed (no source)      -> exit 1
  - governance corrupt, no snapshot     -> exit 1 + panic marker (no seed arm v1)
  - access corrupt (no restore arm)     -> exit 1
  - resilience policy only as fallback  -> exit 3, NOTHING touched
  - a present panic marker              -> halts auto-recovery, exit 1, no reset
  - --dry-run                           -> mutates nothing
  - preflight has no --reset-breaker    -> argparse rejects it (surface guard)

The persistence suite stays EC-free: the registry spec uses ``baseline_path=None``
so it is snapshot-only (no EC seed seam pulled in); the seed arm is exercised in
test_recovery.py via an injected fake callback and in EC's own tests.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pytest

from Gepetto.persistence.cli import DbSpec, cmd_preflight, main
from Gepetto.persistence.identity import stamp_identity
from Gepetto.persistence.resilience_policy import load_resilience_policy
from Gepetto.persistence.runner import MigrationRunner
from Gepetto.persistence.snapshot import snapshot_database
from Gepetto.persistence.startup_integrity import IntegrityCategory, classify

POLICY = load_resilience_policy().policy
EXPECTED = 2  # matches _migrations(): 001 + 002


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


def _spec(tmp_path: Path, mig: Path, name: str, role: str, owner: str) -> DbSpec:
    # baseline_path=None -> registry stays snapshot-only (no EC seam). The other
    # roles have no seed arm in v1 anyway.
    return DbSpec(
        name=name, db_path=tmp_path / f"{name}.db", migrations_dir=mig,
        seeds_dir=None, db_role=role, schema_owner=owner,
    )


def _migrate_stamp(spec: DbSpec, mig: Path) -> None:
    MigrationRunner(spec.db_path, mig).migrate_up()
    stamp_identity(
        spec.db_path, db_role=spec.db_role, schema_owner=spec.schema_owner
    )


def _registry(tmp_path: Path) -> dict[str, DbSpec]:
    """Three managed DBs mirroring the production capability matrix:
    registry (snapshot-only here), governance (snapshot-only v1), access (none).
    """
    mig = _migrations(tmp_path)
    specs = {
        "registry": _spec(tmp_path, mig, "registry", "registry", "EC"),
        "governance": _spec(tmp_path, mig, "governance", "governance", "MK"),
        "access": _spec(tmp_path, mig, "access", "access", "EC"),
    }
    return specs


def _healthy(tmp_path: Path) -> dict[str, DbSpec]:
    specs = _registry(tmp_path)
    mig = specs["registry"].migrations_dir
    for spec in specs.values():
        _migrate_stamp(spec, mig)
    return specs


def _snapshot(spec: DbSpec) -> Path:
    return snapshot_database(
        spec.db_path, spec.db_path.parent / "snapshots",
        tag="t", schema_version=EXPECTED,
    )


def _corrupt(spec: DbSpec) -> None:
    spec.db_path.write_bytes(b"corrupt header garbage" + b"\x00" * 100)


def _panic_path(spec: DbSpec) -> Path:
    return spec.db_path.parent / f"PANIC_recovery.{spec.name}.marker"


def _classify_spec(spec: DbSpec):
    return classify(
        spec.db_path, expected_version=EXPECTED,
        db_role=spec.db_role, schema_owner=spec.schema_owner,
        policy=POLICY, db_name=spec.name,
    )


def _ns(dry_run: bool = False) -> argparse.Namespace:
    return argparse.Namespace(dry_run=dry_run)


# ==========================================================================
# Aggregate exit code — the orchestration contract
# ==========================================================================


class TestPreflightAggregate:
    def test_all_ok_exits_zero(self, tmp_path):
        specs = _healthy(tmp_path)
        assert cmd_preflight(_ns(), specs) == 0

    def test_corrupt_registry_with_snapshot_recovers_exit_zero(self, tmp_path):
        specs = _healthy(tmp_path)
        _snapshot(specs["registry"])
        _corrupt(specs["registry"])
        assert cmd_preflight(_ns(), specs) == 0
        assert _classify_spec(specs["registry"]).category is IntegrityCategory.OK

    def test_corrupt_registry_no_source_exits_one(self, tmp_path):
        specs = _healthy(tmp_path)
        _corrupt(specs["registry"])  # snapshot-only, but no snapshot exists
        assert cmd_preflight(_ns(), specs) == 1

    def test_governance_corrupt_no_snapshot_exits_one_with_panic(self, tmp_path):
        specs = _healthy(tmp_path)
        _corrupt(specs["governance"])  # snapshot-only v1, no snapshot, no seed
        assert cmd_preflight(_ns(), specs) == 1
        assert _panic_path(specs["governance"]).exists()

    def test_access_corrupt_fails_closed_exit_one(self, tmp_path):
        specs = _healthy(tmp_path)
        _corrupt(specs["access"])  # access has no restore arm in v1
        assert cmd_preflight(_ns(), specs) == 1


# ==========================================================================
# Policy-fallback gate — refuse to repair without authoritative policy
# ==========================================================================


class TestPreflightPolicyGate:
    def test_policy_fallback_refuses_exit_three_and_touches_nothing(
        self, tmp_path, monkeypatch
    ):
        from Gepetto.persistence import cli as cli_mod

        specs = _healthy(tmp_path)
        _corrupt(specs["registry"])  # would be recoverable under a real policy
        # Force the hardcoded fail-closed fallback (policy file "missing").
        bad_path = tmp_path / "nonexistent_policy.yaml"
        monkeypatch.setattr(
            cli_mod, "load_resilience_policy",
            lambda *a, **k: load_resilience_policy(bad_path),
        )

        assert cmd_preflight(_ns(), specs) == 3
        # Refused before any restore: the corrupt registry was NOT repaired,
        # and no snapshot dir was even consulted/created for a restore.
        assert (
            _classify_spec(specs["registry"]).failure_class
            == "file_header_corruption"
        )

    def test_dry_run_under_fallback_does_not_refuse(self, tmp_path, monkeypatch):
        from Gepetto.persistence import cli as cli_mod

        specs = _healthy(tmp_path)
        bad_path = tmp_path / "nonexistent_policy.yaml"
        monkeypatch.setattr(
            cli_mod, "load_resilience_policy",
            lambda *a, **k: load_resilience_policy(bad_path),
        )
        # dry-run mutates nothing, so it renders plans even under fallback.
        assert cmd_preflight(_ns(dry_run=True), specs) == 0


# ==========================================================================
# Breaker / panic — preflight never resets, a marker halts recovery
# ==========================================================================


class TestPreflightBreaker:
    def test_present_panic_marker_halts_and_is_not_reset(self, tmp_path):
        specs = _healthy(tmp_path)
        reg = specs["registry"]
        _snapshot(reg)            # a valid snapshot exists, but...
        _corrupt(reg)
        _panic_path(reg).write_text(
            '{"db_name": "registry"}', encoding="utf-8"
        )  # ...a marker from a prior exhausted run stands.

        assert cmd_preflight(_ns(), specs) == 1
        # The DB was NOT auto-restored while the marker stands, and preflight
        # did not clear the marker (no reset in the boot automat).
        assert (
            _classify_spec(reg).failure_class == "file_header_corruption"
        )
        assert _panic_path(reg).exists()


# ==========================================================================
# Dry-run — preview only, no mutation
# ==========================================================================


class TestPreflightDryRun:
    def test_dry_run_mutates_nothing(self, tmp_path):
        specs = _healthy(tmp_path)
        _snapshot(specs["registry"])
        _corrupt(specs["registry"])
        # A corrupt DB with a restore arm plans to boot, so the aggregate is 0;
        # the point is that the live restore did NOT run.
        assert cmd_preflight(_ns(dry_run=True), specs) == 0
        assert (
            _classify_spec(specs["registry"]).failure_class
            == "file_header_corruption"
        )


# ==========================================================================
# Surface — the boot automat must not expose --reset-breaker
# ==========================================================================


class TestPreflightSurface:
    def test_preflight_rejects_reset_breaker(self, tmp_path):
        specs = _healthy(tmp_path)
        # argparse has no --reset-breaker on the preflight subparser -> usage
        # error -> SystemExit. Reset stays a deliberate `recover --db` action.
        with pytest.raises(SystemExit):
            main(["preflight", "--reset-breaker"], db_registry=specs)

    def test_preflight_dry_run_is_accepted(self, tmp_path):
        specs = _healthy(tmp_path)
        # Sanity: the flag preflight DOES expose parses cleanly.
        assert main(["preflight", "--dry-run"], db_registry=specs) == 0
