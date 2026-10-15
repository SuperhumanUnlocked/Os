"""
Tests for ``cmd_preflight`` — the unattended boot-time automaton the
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
  - a boot_gate=False DB (assessment)   -> NOT_BOOT_GATED line, no recovery or
                                           migration, never in the exit code
  - preflight has no --reset-breaker    -> argparse rejects it (surface guard)

The persistence suite stays EC-free: the registry spec uses ``baseline_path=None``
so it is snapshot-only (no EC seed seam pulled in); the seed arm is exercised in
test_recovery.py via an injected fake callback and in EC's own tests.
"""
from __future__ import annotations

import argparse
import json
from dataclasses import replace
from pathlib import Path

import pytest

from Gepetto.persistence import state_root
from Gepetto.persistence.cli import (
    RELEASE_INVALID_MARKER,
    RELEASE_OK_MARKER,
    cmd_preflight,
    main,
)
from Gepetto.persistence.db_registry import DbSpec
from Gepetto.persistence.identity import stamp_identity
from Gepetto.persistence.resilience_policy import load_resilience_policy
from Gepetto.persistence.runner import MigrationRunner
from Gepetto.persistence.snapshot import snapshot_database
from Gepetto.persistence.startup_integrity import IntegrityCategory, classify

POLICY = load_resilience_policy().policy
EXPECTED = 2  # matches _migrations(): 001 + 002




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


# Aggregate exit code — the orchestration contract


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


# Policy-fallback gate — refuse to repair without authoritative policy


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


# Breaker / panic — preflight never resets, a marker halts recovery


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
        # did not clear the marker (no reset in the boot automaton).
        assert (
            _classify_spec(reg).failure_class == "file_header_corruption"
        )
        assert _panic_path(reg).exists()


# Dry-run — preview only, no mutation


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


# Not-boot-gated DB — observed, never recovered, never in the exit code


def _with_assessment(specs: dict[str, DbSpec], tmp_path: Path) -> DbSpec:
    """Add a ``boot_gate=False`` assessment spec (no file yet) to ``specs``."""
    spec = DbSpec(
        name="assessment", db_path=tmp_path / "assessment" / "assessment.db",
        migrations_dir=specs["registry"].migrations_dir, seeds_dir=None,
        db_role="assessment", schema_owner="E3", boot_gate=False,
    )
    specs["assessment"] = spec
    return spec


def _assessment_lines(out: str) -> list[str]:
    return [line for line in out.splitlines() if line.startswith("assessment")]


class TestPreflightNotBootGated:
    @pytest.mark.parametrize("dry_run", [False, True])
    def test_a_missing_store_keeps_the_exit_and_is_not_created(
        self, tmp_path, capsys, dry_run
    ):
        specs = _healthy(tmp_path)
        spec = _with_assessment(specs, tmp_path)

        assert cmd_preflight(_ns(dry_run=dry_run), specs) == 0
        out = capsys.readouterr().out
        lines = _assessment_lines(out)
        assert len(lines) == 1
        assert lines[0].startswith("assessment | NOT_BOOT_GATED | observed=")
        assert "3 DB(s) checked, 1 observed | exit=0" in out
        # No auto-create, no restore attempt, no panic marker, no snapshot dir.
        assert not spec.db_path.parent.exists()

    @pytest.mark.parametrize("dry_run", [False, True])
    def test_a_behind_store_keeps_the_exit_and_is_not_migrated(
        self, tmp_path, capsys, dry_run
    ):
        specs = _healthy(tmp_path)
        spec = _with_assessment(specs, tmp_path)
        spec.db_path.parent.mkdir()
        MigrationRunner(spec.db_path, spec.migrations_dir).migrate_up(target=1)
        stamp_identity(spec.db_path, db_role="assessment", schema_owner="E3")

        assert cmd_preflight(_ns(dry_run=dry_run), specs) == 0
        out = capsys.readouterr().out
        (line,) = _assessment_lines(out)
        assert "NOT_BOOT_GATED" in line
        assert "current=1 | expected=2" in line
        assert MigrationRunner(spec.db_path, spec.migrations_dir).current_version() == 1
        assert not _panic_path(spec).exists()
        assert not (spec.db_path.parent / "snapshots").exists()

    def test_a_gated_failure_still_decides_the_exit(self, tmp_path, capsys):
        specs = _healthy(tmp_path)
        _with_assessment(specs, tmp_path)
        _corrupt(specs["access"])
        assert cmd_preflight(_ns(), specs) == 1
        assert "3 DB(s) checked, 1 observed | exit=1" in capsys.readouterr().out

    def test_an_unreadable_store_is_observed_not_raised(self, tmp_path, capsys):
        specs = _healthy(tmp_path)
        spec = _with_assessment(specs, tmp_path)
        specs["assessment"] = replace(
            spec, migrations_dir=tmp_path / "no-migrations")
        assert cmd_preflight(_ns(dry_run=True), specs) == 0
        (line,) = _assessment_lines(capsys.readouterr().out)
        assert line.startswith("assessment | NOT_BOOT_GATED | observed=ERROR")


# Status labels and exits (BL-162 WO-1a-B, PM2 F1): status judges every role;
# preflight stays exit-neutral for a boot_gate=False DB.


def _assessment_at(tmp_path: Path, *, stamp: tuple[str, str] | None):
    """Healthy gated DBs + a current assessment store, stamped as given (or not)."""
    specs = _healthy(tmp_path)
    spec = _with_assessment(specs, tmp_path)
    spec.db_path.parent.mkdir()
    MigrationRunner(spec.db_path, spec.migrations_dir).migrate_up()
    if stamp is not None:
        stamp_identity(spec.db_path, db_role=stamp[0], schema_owner=stamp[1])
    return specs


class TestStatusLabelsAndExits:
    @pytest.mark.parametrize("all_dbs", [True, False])
    def test_a_healthy_assessment_store_is_ok(self, tmp_path, capsys, all_dbs):
        specs = _assessment_at(tmp_path, stamp=("assessment", "E3"))
        argv = ["status"] if all_dbs else ["status", "--db", "assessment"]
        assert main(argv, db_registry=specs) == 0
        (line,) = _assessment_lines(capsys.readouterr().out)
        assert line == "assessment | NOT_BOOT_GATED | observed=ok | current=2 | expected=2"

    def test_unstamped_is_shown_as_such_and_does_not_fail(self, tmp_path, capsys):
        specs = _assessment_at(tmp_path, stamp=None)
        assert main(["status", "--db", "assessment"], db_registry=specs) == 0
        (line,) = _assessment_lines(capsys.readouterr().out)
        assert "observed=unstamped" in line

    @pytest.mark.parametrize("all_dbs", [True, False])
    def test_a_non_authoritative_store_is_a_fault(self, tmp_path, capsys, all_dbs):
        """The PM2 F1 case: a divergent stamp once printed `observed=ok`."""
        specs = _assessment_at(tmp_path, stamp=("registry", "EC"))
        argv = ["status"] if all_dbs else ["status", "--db", "assessment"]
        assert main(argv, db_registry=specs) == 1
        (line,) = _assessment_lines(capsys.readouterr().out)
        assert "observed=non_authoritative_db" in line
        assert "observed=ok" not in line

    def test_a_missing_store_fails_status(self, tmp_path, capsys):
        specs = _healthy(tmp_path)
        _with_assessment(specs, tmp_path)
        assert main(["status", "--db", "assessment"], db_registry=specs) == 1
        (line,) = _assessment_lines(capsys.readouterr().out)
        assert line.startswith("assessment | NOT_BOOT_GATED | observed=missing_empty")

    @pytest.mark.parametrize("dry_run", [False, True])
    def test_preflight_stays_exit_neutral_on_the_same_fault(
        self, tmp_path, capsys, dry_run
    ):
        specs = _assessment_at(tmp_path, stamp=("registry", "EC"))
        assert cmd_preflight(_ns(dry_run=dry_run), specs) == 0
        (line,) = _assessment_lines(capsys.readouterr().out)
        assert "NOT_BOOT_GATED | observed=non_authoritative_db" in line

    def test_a_gated_unstamped_db_reads_unstamped_not_ok(self, tmp_path, capsys):
        specs = _registry(tmp_path)
        mig = specs["registry"].migrations_dir
        MigrationRunner(specs["registry"].db_path, mig).migrate_up()
        assert main(["status", "--db", "registry"], db_registry=specs) == 0
        assert "registry | unstamped | current=2 | expected=2" in capsys.readouterr().out

    def test_stamp_all_leaves_the_not_gated_store_alone(self, tmp_path, capsys):
        specs = _healthy(tmp_path)
        spec = _with_assessment(specs, tmp_path)
        assert main(["stamp"], db_registry=specs) == 0
        assert _assessment_lines(capsys.readouterr().out) == []
        assert not spec.db_path.parent.exists()


# Surface — the boot automaton must not expose --reset-breaker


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


# R-3 (BL-162 AP-2) — an invalid release manifest stops the boot first


def _code_root_with_manifest(
    tmp_path: Path, monkeypatch, text: str, *, root: Path | None = None
) -> Path:
    """Point the executing-code root at a scratch release root."""
    root = tmp_path / "release-root" if root is None else root
    root.mkdir(parents=True)
    (root / "release.json").write_text(text, encoding="utf-8")
    monkeypatch.setattr(state_root, "_code_root", lambda: root)
    return root


def _valid_manifest() -> str:
    return json.dumps({
        "schema_version": 1, "tag": "v-test", "commit": "c0ffee" + "0" * 34,
        "source_digest": "sha256:" + "a" * 64,
        "tree_digest": "sha256:" + "b" * 64,
        "lock_digest": "sha256:" + "c" * 64,
        "python": "3.12", "uv_version": "0.9", "materializer_version": "1",
        "caddy": {"version": "2", "sha256": "d" * 64},
        "venv_digest": "sha256:" + "e" * 64,
        "rehearsal": False, "materialized_at": "2026-10-13T00:00:00Z",
    })


class TestReleaseStop:
    def test_an_invalid_manifest_stops_preflight_before_any_db(
        self, tmp_path, monkeypatch, capsys
    ):
        specs = _registry(tmp_path)
        _code_root_with_manifest(tmp_path, monkeypatch, "{broken")
        for dry_run in (True, False):
            assert cmd_preflight(_ns(dry_run=dry_run), specs) == 1
        err = capsys.readouterr().err
        assert err.startswith(RELEASE_INVALID_MARKER)
        assert "R-3" in err
        # Stopped first: no DB was classified, created or recovered.
        assert not any(spec.db_path.exists() for spec in specs.values())

    def test_a_valid_manifest_boots_on_and_names_the_release(
        self, tmp_path, monkeypatch, capsys
    ):
        specs = _healthy(tmp_path)
        root = _code_root_with_manifest(tmp_path, monkeypatch, _valid_manifest())
        assert cmd_preflight(_ns(dry_run=True), specs) == 0
        out = capsys.readouterr().out
        assert (
            f"{RELEASE_OK_MARKER} tag=v-test | commit={'c0ffee' + '0' * 34} | rehearsal=False "
            f"| root={root.resolve()}"
        ) in out

    @pytest.mark.parametrize(("state_inside", "active", "expected"), [
        (False, True, "True"), (True, True, "False"), (False, False, "False"),
    ])
    def test_the_ok_line_carries_the_production_verdict(
        self, tmp_path, monkeypatch, capsys, state_inside, active, expected
    ):
        # F162-29: the bootstrap labels its panes from this field across the
        # process boundary, so it must be is_production_root(), not the flag.
        # BL-168 D1: only the release its ProdRoot's `current` names.
        prod = tmp_path / "prod"
        root = _code_root_with_manifest(
            tmp_path, monkeypatch, _valid_manifest(), root=prod / "releases" / "r1"
        )
        if active:
            import _winapi

            _winapi.CreateJunction(str(root), str(prod / "current"))
        state = root / "state" if state_inside else tmp_path / "state"
        monkeypatch.setattr(state_root, "resolve_state_root", lambda **_: state)
        assert main(["release-identity"], db_registry={}) == 0
        line = capsys.readouterr().out.strip()
        assert line.endswith(f"| production={expected}")
        assert state_root.is_production_root() is (expected == "True")

    def test_release_identity_subcommand_exit_classes(
        self, tmp_path, monkeypatch, capsys
    ):
        # Dev: this checkout carries no manifest.
        assert main(["release-identity"], db_registry={}) == 0
        assert "release | DEV |" in capsys.readouterr().out

        _code_root_with_manifest(tmp_path, monkeypatch, _valid_manifest())
        assert main(["release-identity"], db_registry={}) == 0
        assert capsys.readouterr().out.startswith(f"{RELEASE_OK_MARKER} tag=v-test |")

        (tmp_path / "release-root" / "release.json").write_text(
            "{}", encoding="utf-8"
        )
        assert main(["release-identity"], db_registry={}) == 1
        assert capsys.readouterr().err.startswith(RELEASE_INVALID_MARKER)
