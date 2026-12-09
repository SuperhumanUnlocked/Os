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
import os
import shutil
from dataclasses import replace
from pathlib import Path

import pytest

from os_organism.MK.governance.testing import make_test_governance_db
from os_organism.persistence import state_root
from os_organism.persistence.cli import (
    RELEASE_INVALID_MARKER,
    RELEASE_OK_MARKER,
    _startup_semantic,
    cmd_preflight,
    main,
)
from os_organism.persistence.db_registry import DEFAULT_DB_REGISTRY, DbSpec
from os_organism.persistence.identity import stamp_identity
from os_organism.persistence.migration_admission import MigrationAuthority
from os_organism.persistence.resilience_policy import load_resilience_policy
from os_organism.persistence.runner import MigrationRunner
from os_organism.persistence.snapshot import snapshot_database
from os_organism.persistence.startup_integrity import IntegrityCategory, classify
from os_organism.persistence.state_root import MarkedStoreMissing
from os_organism.persistence.tests.test_state_root import junction, mark_state_root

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


def _tree(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*")) if path.is_file()
    }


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

    @pytest.mark.parametrize("dry_run", [False, True])
    @pytest.mark.parametrize("damage", ["corrupt", "missing"])
    def test_release_mode_refuses_a_planned_restore_without_writing(
        self, tmp_path, capsys, damage, dry_run
    ):
        """Same state, two callers: the release start stops and names the
        operator command; the standalone automat still restores."""
        specs = _healthy(tmp_path)
        reg = specs["registry"]
        _snapshot(reg)
        if damage == "corrupt":
            _corrupt(reg)
        else:
            reg.db_path.unlink()
        before = _tree(tmp_path)

        argv = ["preflight", "--release"] + (["--dry-run"] if dry_run else [])
        assert main(argv, db_registry=specs) == 1
        assert _tree(tmp_path) == before
        err = capsys.readouterr().err
        assert "registry | REFUSED | action=restore_snapshot" in err
        recovery = [line for line in err.splitlines() if "recovery:" in line]
        assert recovery and recovery[0].endswith(" recover --db registry")

        assert main(["preflight"], db_registry=specs) == 0
        assert _classify_spec(reg).category is IntegrityCategory.OK

    def test_release_mode_leaves_every_other_action_as_it_was(self, tmp_path, capsys):
        specs = _healthy(tmp_path)
        assert main(["preflight", "--release"], db_registry=specs) == 0
        _corrupt(specs["access"])  # fail-closed, not a restore
        assert main(["preflight", "--release"], db_registry=specs) == 1
        captured = capsys.readouterr()
        assert "access | recovery fail_closed | success=False" in captured.out
        assert "REFUSED" not in captured.out + captured.err


# Policy-fallback gate — refuse to repair without authoritative policy


class TestPreflightPolicyGate:
    def test_policy_fallback_refuses_exit_three_and_touches_nothing(
        self, tmp_path, monkeypatch
    ):
        from os_organism.persistence import cli as cli_mod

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
        from os_organism.persistence import cli as cli_mod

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
    @pytest.mark.parametrize("dry_run", [False])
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

    @pytest.mark.parametrize("dry_run", [False])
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

    def test_stamp_all_leaves_the_not_gated_store_alone(self, tmp_path, capsys):
        specs = _healthy(tmp_path)
        spec = _with_assessment(specs, tmp_path)
        assert main(["stamp"], db_registry=specs) == 0
        assert _assessment_lines(capsys.readouterr().out) == []
        assert not spec.db_path.parent.exists()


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


def _missing_assessment(tmp_path: Path) -> dict[str, DbSpec]:
    specs = _healthy(tmp_path)
    _with_assessment(specs, tmp_path)
    return specs


def _unreadable_assessment(tmp_path: Path) -> dict[str, DbSpec]:
    specs = _healthy(tmp_path)
    spec = _with_assessment(specs, tmp_path)
    specs["assessment"] = replace(spec, migrations_dir=tmp_path / "no-migrations")
    return specs


def _gated_unstamped(tmp_path: Path) -> dict[str, DbSpec]:
    specs = _registry(tmp_path)
    MigrationRunner(specs["registry"].db_path, specs["registry"].migrations_dir).migrate_up()
    return specs


def _status(*argv):
    return lambda specs: main(list(argv), db_registry=specs)


def _preflight(dry_run: bool):
    return lambda specs: cmd_preflight(_ns(dry_run=dry_run), specs)


# Status judges every role; preflight stays exit-neutral for a boot_gate=False DB.
# One row per label: the store as built, the command, its exit, the line it
# prints and (where a wrong label was once printed) the text that must not appear.
_STORE_LABELS = [
    pytest.param(lambda t: _assessment_at(t, stamp=("assessment", "E3")), _status("status"), 0,
                 "assessment | NOT_BOOT_GATED | observed=ok | current=2 | expected=2", None,
                 id="status-healthy-assessment"),
    pytest.param(lambda t: _assessment_at(t, stamp=None), _status("status", "--db", "assessment"), 0,
                 "observed=unstamped", None, id="status-unstamped-assessment"),
    # The PM2 F1 case: a divergent stamp once printed `observed=ok`.
    pytest.param(lambda t: _assessment_at(t, stamp=("registry", "EC")), _status("status"), 1,
                 "observed=non_authoritative_db", "observed=ok", id="status-divergent-assessment"),
    pytest.param(_missing_assessment, _status("status", "--db", "assessment"), 1,
                 "assessment | NOT_BOOT_GATED | observed=missing_empty", None, id="status-missing-assessment"),
    pytest.param(lambda t: _assessment_at(t, stamp=("registry", "EC")), _preflight(False), 0,
                 "NOT_BOOT_GATED | observed=non_authoritative_db", None, id="preflight-divergent-exit-neutral"),
    pytest.param(_unreadable_assessment, _preflight(True), 0,
                 "assessment | NOT_BOOT_GATED | observed=ERROR", None, id="preflight-unreadable-observed"),
    pytest.param(_gated_unstamped, _status("status", "--db", "registry"), 0,
                 "registry | unstamped | current=2 | expected=2", None, id="status-gated-unstamped"),
]


@pytest.mark.tier_b
class TestStatusLabelsAndExits:
    @pytest.mark.parametrize(("build", "run", "exit_code", "line", "absent"), _STORE_LABELS)
    def test_a_store_is_labelled_and_exits_by_its_role(
        self, tmp_path, capsys, build, run, exit_code, line, absent
    ):
        assert run(build(tmp_path)) == exit_code
        out = capsys.readouterr().out
        assert line in out
        if absent is not None:
            assert absent not in out


# Surface — the boot automaton must not expose --reset-breaker


@pytest.mark.tier_b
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
        (False, True, "True"),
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


# BL-168 V1 -- the CLI never touches a marked productive state root from code
# that is not the active production release. Scratch roots only: no case
# depends on, or points at, a marker on the productive host.

# Every command that opens a store, in each of its modes. `{snap}` is an
# unmarked scratch snapshot, so only the DB target can classify the command.
_GUARDED_ARGV = [
    ["status"],
    ["status", "--db", "access"],
    ["migrate", "up", "--db", "registry"],
    ["migrate", "up", "--db", "registry", "--dry-run"],
    ["adopt", "--db", "registry", "--as-version", "1"],
    ["seed", "--db", "registry"],
    ["stamp"],
    ["stamp", "--db", "access"],
    ["export-baseline", "--db", "governance"],
    ["recover", "--db", "registry"],
    ["recover", "--db", "registry", "--dry-run"],
    ["preflight"],
    ["preflight", "--dry-run"],
    ["snapshot", "--db", "registry"],
    ["restore", "--db", "registry", "--snapshot", "{snap}"],
    ["restore", "--db", "registry", "--snapshot", "{snap}", "--dry-run"],
]
# The guard is one `admit_state_path` check in `main()`: what varies per command is
# only the collected paths (every row of `_GUARDED_ARGV`), while the predicate's
# variants (junction, invalid marker, inactive release) run on one command; the
# marker contents themselves are `test_state_root.py::TestProductiveMarker`'s.
_PREDICATE_ARGV = [["migrate", "up", "--db", "registry"]]
_HANDLERS = (
    "cmd_status", "cmd_migrate_up", "cmd_adopt", "cmd_seed", "cmd_stamp",
    "cmd_resilience_policy_check", "cmd_export_baseline", "cmd_recover",
    "cmd_preflight", "cmd_release_identity", "cmd_snapshot", "cmd_restore",
)


def stale_wal_db(path: Path) -> Path:
    """A WAL DB whose committed rows still sit in its `-wal`: any SQLite open
    and close folds it into the file and deletes the sidecar -- a write."""
    import shutil
    import sqlite3

    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA wal_autocheckpoint=0")
    conn.execute("CREATE TABLE t (x)")
    conn.execute("INSERT INTO t VALUES (1)")
    conn.commit()
    wal = path.with_name(path.name + "-wal")
    held = path.with_name(path.name + ".held-wal")
    shutil.copy2(wal, held)
    conn.close()
    held.replace(wal)
    return path


def _state_tree(root: Path) -> dict[str, tuple[int, int]]:
    """Every file under ``root`` with its size and mtime: a fold, a sidecar, a
    snapshot or a panic marker all show."""
    return {
        p.relative_to(root).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns)
        for p in sorted(root.rglob("*")) if p.is_file()
    }


def _state_specs(base: Path, mig: Path) -> dict[str, DbSpec]:
    """registry / governance / access at `<base>/<role>/<role>.db`, each a
    stale-WAL file -- the layout a state root has."""
    specs = {}
    for name, owner in (("registry", "EC"), ("governance", "MK"), ("access", "EC")):
        specs[name] = DbSpec(
            name=name, db_path=stale_wal_db(base / name / f"{name}.db"),
            migrations_dir=mig, seeds_dir=None, db_role=name, schema_owner=owner,
        )
    return specs


def _release(prod: Path, release_id: str) -> Path:
    root = prod / "releases" / release_id
    root.mkdir(parents=True)
    (root / "release.json").write_text(_valid_manifest(), encoding="utf-8")
    return root


@pytest.fixture(scope="class")
def _guard_sources(tmp_path_factory):
    """Read-only inputs no guard case writes: the migration dir and the
    `restore --snapshot` source (guarded or recorded, never opened)."""
    base = tmp_path_factory.mktemp("guard-sources")
    snap_dir = base / "elsewhere"
    snap_dir.mkdir()
    return _migrations(base), stale_wal_db(snap_dir / "snap.db")


class TestProductiveStateGuard:
    """X2/V1 matrix per command: the guard decides before any handler runs.

    Handlers are replaced by recorders, so "reached" and "refused" are the
    dispatch itself; the state tree (size + mtime of every file, stale WALs
    included) proves nothing was touched. "Which code runs" is the real D1
    predicate over a scratch release via `state_root._code_root`.
    """

    @pytest.fixture(autouse=True)
    def _scratch(self, tmp_path, monkeypatch, _guard_sources):
        from os_organism.persistence import cli as cli_mod

        self.reached: list[str] = []
        for name in _HANDLERS:
            monkeypatch.setattr(
                cli_mod, name,
                lambda *a, _n=name, **k: self.reached.append(_n) or 0)
        # The scratch state root, wherever a case resolves it from.
        self.state = tmp_path / "prod-state"
        monkeypatch.setattr(state_root, "resolve_state_root", lambda **_: self.state)
        self.mig, self.snap = _guard_sources
        self.tmp = tmp_path

    def _argv(self, argv):
        return [str(self.snap) if a == "{snap}" else a for a in argv]

    def _refused(self, argv, specs, capsys, root: Path):
        before = _state_tree(root)
        assert main(self._argv(argv), db_registry=specs) == 1
        err = capsys.readouterr().err
        assert "| REFUSED | NOT_PRODUCTION_ROOT |" in err
        assert self.reached == []
        assert _state_tree(root) == before
        return err

    def _reached(self, argv, specs):
        assert main(self._argv(argv), db_registry=specs) == 0
        assert len(self.reached) == 1

    @pytest.mark.parametrize("argv", _GUARDED_ARGV, ids=" ".join)
    def test_dev_reaches_its_own_unmarked_state(self, argv):
        self._reached(argv, _state_specs(self.state, self.mig))

    @pytest.mark.parametrize("argv", _GUARDED_ARGV, ids=" ".join)
    def test_dev_is_refused_an_explicit_path_under_a_marked_root(self, argv, capsys):
        mark_state_root(self.state)
        specs = _state_specs(self.state / "a" / "b", self.mig)
        self._refused(argv, specs, capsys, self.state)

    @pytest.mark.parametrize("argv", _PREDICATE_ARGV, ids=" ".join)
    def test_dev_is_refused_a_junction_alias_of_a_marked_root(self, argv, capsys):
        mark_state_root(self.state)
        _state_specs(self.state, self.mig)
        junction(self.tmp / "alias", self.state)
        specs = {
            name: replace(spec, db_path=self.tmp / "alias" / name / f"{name}.db")
            for name, spec in _state_specs(self.tmp / "unused", self.mig).items()
        }
        self._refused(argv, specs, capsys, self.state)

    @pytest.mark.parametrize("raw", ["{not json"])
    @pytest.mark.parametrize("argv", _PREDICATE_ARGV, ids=" ".join)
    def test_dev_is_refused_under_an_invalid_marker(self, argv, raw, capsys):
        mark_state_root(self.state, raw)
        err = self._refused(argv, _state_specs(self.state, self.mig), capsys, self.state)
        assert "whose marker is" in err

    @pytest.mark.parametrize("argv", _PREDICATE_ARGV, ids=" ".join)
    def test_an_inactive_release_is_refused(self, argv, capsys, monkeypatch):
        prod = self.tmp / "prod"
        junction(prod / "current", _release(prod, "r1"))
        inactive = _release(prod, "r2")
        monkeypatch.setattr(state_root, "_code_root", lambda: inactive)
        mark_state_root(self.state)
        self._refused(argv, _state_specs(self.state, self.mig), capsys, self.state)

    @pytest.mark.parametrize("argv", _GUARDED_ARGV, ids=" ".join)
    def test_the_active_current_reaches_the_marked_state(self, argv, monkeypatch):
        prod = self.tmp / "prod"
        junction(prod / "current", _release(prod, "r1"))
        monkeypatch.setattr(state_root, "_code_root", lambda: prod / "current")
        mark_state_root(self.state)
        assert state_root.is_production_root()
        self._reached(argv, _state_specs(self.state, self.mig))

    def test_an_explicit_snapshot_under_a_marked_root_is_refused(self, capsys):
        """`restore --snapshot` names a file outside the registry: it alone
        classifies the command when the DBs themselves are unmarked."""
        self.snap = stale_wal_db(self.tmp / "elsewhere" / "snap.db")
        mark_state_root(self.tmp / "elsewhere")
        specs = _state_specs(self.state, self.mig)
        argv = ["restore", "--db", "registry", "--snapshot", "{snap}"]
        self._refused(argv, specs, capsys, self.tmp)

    def test_a_governance_command_classifies_its_registry_counterpart(self, capsys):
        """The governance semantic gate reads the registry: a registry under a
        marked root refuses `export-baseline --db governance` too."""
        specs = _state_specs(self.tmp / "dev-state", self.mig)
        specs["registry"] = replace(
            specs["registry"],
            db_path=stale_wal_db(self.state / "registry" / "registry.db"))
        mark_state_root(self.state)
        self._refused(["export-baseline", "--db", "governance"], specs, capsys, self.tmp)
        self._reached(["export-baseline", "--db", "access"], specs)

    @pytest.mark.parametrize("argv", [
        ["release-identity"], ["resilience-policy-check"],
    ], ids=" ".join)
    def test_write_free_commands_run_under_a_marked_root(self, argv):
        mark_state_root(self.state)
        self._reached(argv, _state_specs(self.state, self.mig))

    def test_no_cache_a_marker_placed_later_counts_at_once(self, capsys):
        specs = _state_specs(self.state, self.mig)
        self._reached(["status"], specs)
        self.reached.clear()
        mark_state_root(self.state)
        self._refused(["status"], specs, capsys, self.state)

    def test_dev_is_refused_the_marked_root_its_instance_config_names(
        self, capsys, monkeypatch
    ):
        """The real registry resolved through a real instance configuration
        (`OS_ORGANISM_INSTANCE_DIR` naming the marked root as `paths.data_dir`)."""
        monkeypatch.undo()  # real handlers and the real resolver for this case
        instance = self.tmp / "instance"
        instance.mkdir()
        (instance / "runtime.local.json").write_text(
            json.dumps({"paths": {"data_dir": self.state.as_posix()}}),
            encoding="utf-8")
        monkeypatch.setenv("OS_ORGANISM_INSTANCE_DIR", str(instance))
        mark_state_root(self.state)
        stale_wal_db(self.state / "registry" / "registry.db")
        state_root.reset_state_root_cache()
        try:
            assert state_root.registry_db_path() == (
                self.state / "registry" / "registry.db")
            for argv in _GUARDED_ARGV:
                before = _state_tree(self.state)
                assert main(self._argv(argv)) == 1, argv
                assert "| REFUSED | NOT_PRODUCTION_ROOT |" in capsys.readouterr().err
                assert _state_tree(self.state) == before, argv
        finally:
            state_root.reset_state_root_cache()


class TestProductiveStateGuardRealHandlers:
    """Non-vacuity: a real handler that still opens a store live DOES change
    the same stale-WAL state when nothing refuses -- so an unchanged tree above
    means the guard. The diagnosis paths no longer write on a store at rest
    (`startup_integrity`, case C: they read a copy)."""

    @pytest.mark.parametrize("argv", [
        ["migrate", "up", "--db", "registry", "--dry-run"],
    ], ids=" ".join)
    def test_unmarked_a_live_read_path_writes(self, tmp_path, argv, monkeypatch):
        """`migrate up --dry-run` reads its pending work through the runner on
        the live store, outside the diagnosis: it still folds the WAL."""
        state = tmp_path / "state"
        monkeypatch.setattr(state_root, "resolve_state_root", lambda **_: state)
        specs = _state_specs(state, _migrations(tmp_path))
        before = _state_tree(state)
        main(argv, db_registry=specs)
        assert _state_tree(state) != before

    @pytest.mark.skipif(os.name != "nt", reason="case C needs the Windows open-handle probe")
    @pytest.mark.parametrize("argv", [
        ["status"], ["preflight"], ["preflight", "--dry-run"],
        ["recover", "--db", "registry", "--dry-run"],
    ], ids=" ".join)
    def test_unmarked_the_diagnosis_paths_leave_a_store_at_rest_alone(
        self, tmp_path, argv, monkeypatch, capsys
    ):
        """Stale-WAL stores nobody holds: the whole tree stays byte for byte
        (size and mtime), and the verdict is the one a live read gives --
        tables without the framework, `needs_adoption`."""
        state = tmp_path / "state"
        monkeypatch.setattr(state_root, "resolve_state_root", lambda **_: state)
        specs = _state_specs(state, _migrations(tmp_path))
        before = _state_tree(state)
        main(argv, db_registry=specs)
        out = capsys.readouterr().out
        assert _state_tree(state) == before
        assert "needs_adoption" in out and "not_diagnosed" not in out, out

    @pytest.mark.skipif(os.name != "nt", reason="case C needs the Windows open-handle probe")
    def test_unmarked_a_store_that_cannot_be_copied_boots_nothing(self, tmp_path, monkeypatch, capsys):
        """No verdict on a guess: the boot gate refuses, nothing is recovered
        and the tree is unchanged."""
        from os_organism.persistence import startup_integrity

        def denied(source, target):
            raise PermissionError(13, "denied (seam)", str(source))

        state = tmp_path / "state"
        monkeypatch.setattr(state_root, "resolve_state_root", lambda **_: state)
        monkeypatch.setattr(startup_integrity, "_copy_raw", denied)
        specs = _state_specs(state, _migrations(tmp_path))
        before = _state_tree(state)
        assert main(["preflight"], db_registry=specs) != 0
        out = capsys.readouterr().out
        assert "not_diagnosed" in out, out
        assert _state_tree(state) == before

    @pytest.mark.parametrize("argv", [["preflight"], ["preflight", "--dry-run"]],
                             ids=" ".join)
    def test_marked_preflight_refuses_before_its_release_check(
        self, tmp_path, argv, monkeypatch, capsys
    ):
        state = tmp_path / "state"
        monkeypatch.setattr(state_root, "resolve_state_root", lambda **_: state)
        specs = _state_specs(state, _migrations(tmp_path))
        mark_state_root(state)
        before = _state_tree(state)
        assert main(argv, db_registry=specs) == 1
        captured = capsys.readouterr()
        assert captured.err.startswith(
            f"{argv[0]} | REFUSED | NOT_PRODUCTION_ROOT | ")
        assert "preflight |" not in captured.out and "DRY-RUN" not in captured.out
        assert _state_tree(state) == before


# ==========================================================================
# No-create preflight and explicit provisioning
# ==========================================================================
#
# Every case runs real handlers over scratch roots. "Production" is the real
# predicate over a scratch release reached through `state_root._code_root`.


def _production_state(tmp_path: Path, monkeypatch) -> Path:
    """The state root this code -- release r1 of a scratch ProdRoot -- is
    configured for, not yet marked and r1 not yet active: stores an ordinary
    runner must build are built first; ``_activate`` then marks the root and
    points ``current`` at r1. The active release never builds them on an
    unmarked root (``UNMARKED_PRODUCTION_ROOT``, BL-203 F203-08)."""
    state = tmp_path / "prod-state"
    state.mkdir()
    monkeypatch.setattr(state_root, "resolve_state_root", lambda **_: state)
    prod = tmp_path / "prod"
    release = _release(prod, "r1")
    monkeypatch.setattr(state_root, "_code_root", lambda: release)
    assert not state_root.is_production_root()
    return state


def _activate(state: Path) -> Path:
    """The operator marks ``state`` and r1 becomes the active release."""
    mark_state_root(state)
    prod = state.parent / "prod"
    junction(prod / "current", prod / "releases" / "r1")
    assert state_root.is_production_root()
    return state


@pytest.fixture
def production_state(tmp_path, monkeypatch) -> Path:
    return _production_state(tmp_path, monkeypatch)


@pytest.fixture
def productive(production_state) -> Path:
    return _activate(production_state)


def _real_specs(base: Path) -> dict[str, DbSpec]:
    """The production DbSpecs -- real migrations, the governance manifest and
    with it the semantic leg -- relocated under ``base``. The registry keeps
    no seed arm, so no EC seed seam is pulled in."""
    specs = {
        name: replace(DEFAULT_DB_REGISTRY[name], db_path=base / name / f"{name}.db")
        for name in ("registry", "governance", "access")
    }
    specs["registry"] = replace(specs["registry"], baseline_path=None)
    return specs


def _entries(root: Path) -> dict[str, bytes | None]:
    """Every file (with its bytes) and every directory under ``root``."""
    return {
        p.relative_to(root).as_posix(): p.read_bytes() if p.is_file() else None
        for p in sorted(root.rglob("*"))
    }


def _root(tmp_path: Path, monkeypatch, marked: bool) -> Path:
    if marked:
        return _production_state(tmp_path, monkeypatch)
    state = tmp_path / "dev-state"
    state.mkdir()
    return state


@pytest.fixture(scope="module")
def governance_template(tmp_path_factory) -> Path:
    """One governance DB per module through the real MK migration + seed chain;
    tests take a byte copy. Safe because the build leaves a single file: the last
    WAL connection folded and removed its sidecars (asserted)."""
    db = make_test_governance_db(tmp_path_factory.mktemp("governance-template"))
    assert not db.with_name(db.name + "-wal").exists() and not db.with_name(db.name + "-shm").exists()
    return db


def _governance_copy(template: Path, directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    return Path(shutil.copyfile(template, directory / template.name))


class TestPreflightCreatesNothing:
    """The governance semantic leg is built only over an existing governance
    file and opens no absent counterpart, so neither DB is minted."""

    @pytest.mark.parametrize("marked", [False, True], ids=["unmarked", "marked"])
    def test_dry_run_with_both_dbs_absent_leaves_the_tree_identical(
        self, tmp_path, monkeypatch, marked
    ):
        state = _root(tmp_path, monkeypatch, marked)
        if marked:
            _activate(state)
        specs = _real_specs(state)
        before = _entries(state)
        assert main(["preflight", "--dry-run"], db_registry=specs) == 1
        assert _entries(state) == before

    @pytest.mark.parametrize("marked", [False, True], ids=["unmarked", "marked"])
    def test_dry_run_beside_a_healthy_governance_creates_no_registry(
        self, tmp_path, monkeypatch, marked, capsys, governance_template
    ):
        state = _root(tmp_path, monkeypatch, marked)
        specs = _real_specs(state)
        gov = _governance_copy(governance_template, state / "governance")
        stamp_identity(gov, db_role="governance", schema_owner="MK")
        if marked:
            _activate(state)
        before = set(_entries(state))
        main(["preflight", "--dry-run"], db_registry=specs)
        assert set(_entries(state)) == before
        assert not (state / "registry").exists()
        # The leg did run: its cross-DB check found no registry to read.
        assert "semantic_validation_unavailable" in capsys.readouterr().out

    def test_the_semantic_leg_skips_an_absent_governance(self, tmp_path):
        specs = _real_specs(tmp_path)
        assert _startup_semantic(specs["governance"], specs)[:2] == ((), None)
        assert not (tmp_path / "governance").exists()


class TestMarkedMissingStore:

    def test_a_healthy_marked_root_passes_preflight(self, production_state):
        specs = _healthy(production_state)
        _activate(production_state)
        assert main(["preflight"], db_registry=specs) == 0

    @pytest.mark.parametrize("argv", [
        ["preflight"], ["preflight", "--dry-run"], ["preflight", "--release"],
    ], ids=" ".join)
    def test_a_missing_marked_store_fails_with_the_recover_hint(
        self, production_state, argv, capsys
    ):
        """A valid snapshot is there: the automat still neither restores nor
        rebuilds a lost productive store; it names the operator's `recover`."""
        specs = _healthy(production_state)
        reg = specs["registry"]
        _snapshot(reg)
        reg.db_path.unlink()
        _activate(production_state)
        before = _entries(production_state)
        assert main(argv, db_registry=specs) == 1
        assert _entries(production_state) == before
        captured = capsys.readouterr()
        lines = (captured.out + captured.err).splitlines()
        hint = [line for line in lines
                if str(reg.db_path) in line and "recover --db registry" in line]
        assert hint, lines
        assert "migrate up" not in captured.out + captured.err
        assert "restore_snapshot" not in captured.out + captured.err

    @pytest.mark.parametrize("argv, damage", [
        (["recover", "--db", "registry"], "missing"),
        (["preflight"], "corrupt"),
    ], ids=["operator-recover-missing", "plain-preflight-corrupt"])
    def test_a_lost_marked_store_is_restored_from_its_snapshot_outside_a_release(
        self, production_state, argv, damage
    ):
        """The operator recovers a missing productive store; a plain preflight
        still restores a corrupt one -- both through the qualified authority."""
        specs = _healthy(production_state)
        reg = specs["registry"]
        _snapshot(reg)
        if damage == "missing":
            reg.db_path.unlink()
        else:
            reg.db_path.write_bytes(b"corrupt header garbage" + b"\x00" * 4000)
        _activate(production_state)
        assert main(argv, db_registry=specs) == 0
        assert _classify_spec(reg).category is IntegrityCategory.OK
        assert not list(reg.db_path.parent.glob("registry.db.restore-tmp.*"))
        assert not list(reg.db_path.parent.glob("registry.db.rebuild-tmp.*"))

    def test_an_unmarked_missing_store_is_still_restored(self, tmp_path):
        specs = _healthy(tmp_path)
        reg = specs["registry"]
        _snapshot(reg)
        reg.db_path.unlink()
        assert main(["preflight"], db_registry=specs) == 0
        assert _classify_spec(reg).category is IntegrityCategory.OK


def _hold_in_wal(db: Path, sql: str) -> None:
    """Commit ``sql`` so that it lives only in the ``-wal`` beside ``db``."""
    import sqlite3

    conn = sqlite3.connect(db)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA wal_autocheckpoint=0")
    conn.execute(sql)
    conn.commit()
    wal = db.with_name(db.name + "-wal")
    held = db.with_name(db.name + ".held-wal")
    shutil.copy2(wal, held)
    conn.close()
    held.replace(wal)


def _migrations_to(tmp_path: Path, top: int) -> Path:
    """``_migrations`` plus 003, for a store newer than the 001-002 code."""
    d = tmp_path / f"migrations-{top}"
    d.mkdir()
    for src in sorted(_migrations(tmp_path).iterdir()):
        (d / src.name).write_bytes(src.read_bytes())
    if top >= 3:
        (d / "003_add_size.sql").write_text(
            "ALTER TABLE widgets ADD COLUMN size INTEGER;", encoding="utf-8")
    return d


class TestMigrateUpProvisioning:

    @pytest.mark.parametrize("dry_run", [False, True], ids=["apply", "dry-run"])
    def test_a_newer_schema_is_refused_code_too_old(self, tmp_path, capsys, dry_run):
        db = tmp_path / "registry.db"
        MigrationRunner(db, _migrations_to(tmp_path, 3)).migrate_up()
        specs = {"registry": _spec(tmp_path, _migrations(tmp_path), "registry",
                                   "registry", "EC")}
        before = _entries(tmp_path)
        argv = ["migrate", "up", "--db", "registry"] + (["--dry-run"] if dry_run else [])
        assert main(argv, db_registry=specs) == 1
        assert "registry | REFUSED | CODE_TOO_OLD |" in capsys.readouterr().err
        assert _entries(tmp_path) == before

    def test_migrate_up_never_provisions_an_absent_marked_store(self, productive, capsys):
        specs = _registry(productive)
        before = _entries(productive)
        assert main(["migrate", "up", "--db", "registry"], db_registry=specs) == 1
        assert "migrate up | REFUSED | STORE_MISSING |" in capsys.readouterr().err
        assert _entries(productive) == before

    @pytest.mark.parametrize("store_at, extra, exit_code, text", [
        (1, [], 1, "migrate up | REFUSED | RELEASE_MIGRATION_REQUIRED |"),
        (1, ["--dry-run"], 0, "registry: would apply 002"),
        (2, [], 0, "registry: no pending migrations"),
        (3, [], 1, "registry | REFUSED | CODE_TOO_OLD |"),
    ], ids=["pending", "dry-run", "no-op", "code-too-old"])
    def test_migrate_up_on_a_marked_store_decides_from_a_copy(
        self, production_state, capsys, store_at, extra, exit_code, text
    ):
        """Operator `migrate up` never migrates a productive store: pending work
        refuses with the release instruction; dry run, no-op and CODE_TOO_OLD
        come from a byte copy. The store (its committed rows held in the
        `-wal`) is never opened: no fold, no snapshot, no new directory."""
        specs = _registry(production_state)
        reg = specs["registry"]
        MigrationRunner(reg.db_path, _migrations_to(production_state, 3)).migrate_up(target=store_at)
        stamp_identity(reg.db_path, db_role="registry", schema_owner="EC")
        _hold_in_wal(reg.db_path, "INSERT INTO widgets (name) VALUES ('held')")
        _activate(production_state)
        before = _entries(production_state)
        assert main(["migrate", "up", "--db", "registry", *extra], db_registry=specs) == exit_code
        captured = capsys.readouterr()
        assert text in captured.out + captured.err
        if store_at == 1 and not extra:
            assert "pending migrations 002" in captured.err and "gepetto.cmd release" in captured.err
        assert _entries(production_state) == before

    @pytest.mark.parametrize("granted", [False, True], ids=["no-authority", "migration-authority"])
    def test_no_migration_creates_an_absent_marked_store(self, productive, granted):
        target = productive / "registry" / "registry.db"
        authority = MigrationAuthority(
            role="registry", db_path=target, versions=(1, 2), migrations=(),
            attempt_id="a", record_digest="d", lock_path=productive / "release.lock",
            lock_pid=0, lock_token="t",
        ) if granted else None
        with pytest.raises(MarkedStoreMissing):
            MigrationRunner(target, _migrations(productive.parent), authority=authority).migrate_up()
        assert not (productive / "registry").exists()

    def test_dev_code_cannot_provision_a_marked_store(self, tmp_path, monkeypatch, capsys):
        state = tmp_path / "prod-state"
        state.mkdir()
        monkeypatch.setattr(state_root, "resolve_state_root", lambda **_: state)
        specs = _registry(state)
        mark_state_root(state)
        before = _entries(state)
        assert main(["migrate", "up", "--db", "registry"], db_registry=specs) == 1
        assert "| REFUSED | NOT_PRODUCTION_ROOT |" in capsys.readouterr().err
        assert _entries(state) == before



class TestAdmissionRefusalLine:

    def test_a_foreign_marked_root_is_refused_to_production(
        self, productive, tmp_path, capsys
    ):
        foreign = tmp_path / "rehearsal-state"
        foreign.mkdir()
        specs = _healthy(foreign)
        mark_state_root(foreign)
        before = _entries(foreign)
        assert main(["status"], db_registry=specs) == 1
        err = capsys.readouterr().err
        assert err.startswith("status | REFUSED | NOT_PRODUCTION_ROOT | ")
        assert "configured state root" in err
        assert _entries(foreign) == before

    def test_an_absent_admitted_store_maps_to_store_missing(
        self, productive, monkeypatch, capsys
    ):
        from os_organism.persistence import cli as cli_mod

        def absent(*_args):
            raise state_root.MarkedStoreMissing(
                productive / "registry.db",
                state_root.productive_marker(productive / "registry.db"), "absent")

        monkeypatch.setattr(cli_mod, "cmd_status", absent)
        assert main(["status"], db_registry=_registry(productive)) == 1
        assert capsys.readouterr().err.startswith("status | REFUSED | STORE_MISSING | ")
