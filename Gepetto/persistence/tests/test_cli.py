"""
Integration tests for ``Gepetto.persistence.cli``.

The CLI is a thin adapter: what each command does to a DB is owned by the
runner, adoption and seed suites. Here only the adapter's contract is
checked -- every command outcome maps to its exit code and the line an
operator reads -- in two tables:

  test_a_command_outcome_maps_to_its_exit : exit 0/1 per command outcome
  test_a_usage_error_exits_two            : argparse usage (2) and --help (0)
  test_lane_provision_renders_and_exits   : lane-provision output and exit per
                                            outcome on a disposable lane (the
                                            lane modules' own suites prove what
                                            they decide; only rendering here)

Dependency injection:
  Tests construct a ``DbSpec`` dict anchored at ``tmp_path`` and pass it
  via ``main(db_registry=...)``. The production ``_DEFAULT_DB_REGISTRY``
  is never touched.

Argparse failure semantics:
  argparse calls ``sys.exit()`` internally on usage errors and on
  ``--help``; those paths surface as ``SystemExit`` rather than an
  ``int`` return. Tests for those paths use ``pytest.raises(SystemExit)``
  and assert ``.code``. Tests for the happy path and for operational
  failures assert the integer return value of ``main()`` directly.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from Gepetto.persistence import state_root
from Gepetto.persistence.cli import main
from Gepetto.persistence.db_registry import DbSpec
from Gepetto.persistence.runner import MigrationRunner
from Gepetto.persistence.tests.test_lane_provision import (  # noqa: F401
    _Lane,
    _own_complete,
    lane,
    world,
)
from Gepetto.persistence.tests.test_migration_admission import production  # noqa: F401 - fixture

# ==========================================================================
# Helpers
# ==========================================================================


def _write_sql_file(directory: Path, version: int, desc: str, sql: str) -> Path:
    """Write a ``NNN_<desc>.sql`` file; migrations and seeds share this filename convention."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{version:03d}_{desc}.sql"
    path.write_text(sql, encoding="utf-8")
    return path


def _spec(
    name: str,
    db_path: Path,
    migrations_dir: Path,
    seeds_dir: Path | None = None,
    db_role: str = "test_role",
    schema_owner: str = "TEST",
) -> DbSpec:
    return DbSpec(
        name=name,
        db_path=db_path,
        migrations_dir=migrations_dir,
        seeds_dir=seeds_dir,
        db_role=db_role,
        schema_owner=schema_owner,
    )


def _registry(*specs: DbSpec) -> dict[str, DbSpec]:
    return {s.name: s for s in specs}


def _apply_all_migrations(db_path: Path, migrations_dir: Path) -> None:
    """Migrate up: leaves the DB under framework control with a populated ``_schema_version``."""
    MigrationRunner(db_path, migrations_dir).migrate_up()


def _drop_schema_version(db_path: Path) -> None:
    """Drop ``_schema_version`` to simulate a pre-framework/legacy DB (domain tables remain)."""
    with closing(sqlite3.connect(str(db_path))) as conn:
        conn.execute("DROP TABLE IF EXISTS _schema_version")
        conn.commit()


def _create_legacy_db(db_path: Path, sql: str) -> None:
    """Create a DB from arbitrary DDL (no runner) - schema NOT from migration 001, so fingerprint verification fails."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(str(db_path))) as conn:
        conn.executescript(sql)
        conn.commit()


# A domain DDL used across many tests. Kept compact so the schema diff in
# failure paths stays readable.
_INITIAL_DDL = "CREATE TABLE models (model_id TEXT PRIMARY KEY);"

# Convenience: the same DDL reused as migration 001's body.
_MIGRATION_001 = _INITIAL_DDL


# ==========================================================================
# States the commands meet
# ==========================================================================


def _migrated(tmp_path: Path, *extra: str) -> dict[str, DbSpec]:
    """registry migrated through 001 (+ further files, left pending)."""
    db_path, mig_dir = tmp_path / "registry.db", tmp_path / "migrations"
    _write_sql_file(mig_dir, 1, "initial", _MIGRATION_001)
    _apply_all_migrations(db_path, mig_dir)
    for version, sql in enumerate(extra, start=2):
        _write_sql_file(mig_dir, version, f"m{version}", sql)
    return _registry(_spec("registry", db_path, mig_dir))


def _fresh(tmp_path: Path, sql: str = _MIGRATION_001) -> dict[str, DbSpec]:
    """registry with one migration file and no DB yet."""
    mig_dir = tmp_path / "migrations"
    _write_sql_file(mig_dir, 1, "initial", sql)
    return _registry(_spec("registry", tmp_path / "registry.db", mig_dir))


def _corrupt(tmp_path: Path) -> dict[str, DbSpec]:
    registry = _fresh(tmp_path)
    registry["registry"].db_path.write_bytes(b"this is not a sqlite database" + b"\x00" * 200)
    return registry


def _pre_framework(tmp_path: Path) -> dict[str, DbSpec]:
    """The migration's schema without `_schema_version`: adoptable."""
    registry = _migrated(tmp_path)
    _drop_schema_version(registry["registry"].db_path)
    return registry


def _unrelated_schema(tmp_path: Path) -> dict[str, DbSpec]:
    registry = _fresh(tmp_path)
    _create_legacy_db(registry["registry"].db_path, "CREATE TABLE unrelated (x INT);")
    return registry


def _seedable(tmp_path: Path, *, occupied: bool = False) -> dict[str, DbSpec]:
    registry = _migrated(tmp_path)
    spec = registry["registry"]
    seeds_dir = tmp_path / "seeds"
    _write_sql_file(seeds_dir, 1, "initial_data", "INSERT INTO models(model_id) VALUES ('m1');")
    if occupied:
        with closing(sqlite3.connect(str(spec.db_path))) as conn:
            conn.execute("INSERT INTO models(model_id) VALUES ('preexisting')")
            conn.commit()
    return _registry(_spec("registry", spec.db_path, spec.migrations_dir, seeds_dir))


def _two_dbs(tmp_path: Path) -> dict[str, DbSpec]:
    """alpha migrated, bravo missing: `status` without --db judges both."""
    alpha = _migrated(tmp_path / "a")["registry"]
    mig_b = tmp_path / "mig_b"
    _write_sql_file(mig_b, 1, "initial", "CREATE TABLE foo (y INT);")
    return _registry(_spec("alpha", alpha.db_path, alpha.migrations_dir),
                     _spec("bravo", tmp_path / "b.db", mig_b))


def _empty_migrations(tmp_path: Path) -> dict[str, DbSpec]:
    (tmp_path / "migrations").mkdir()
    return _registry(_spec("registry", tmp_path / "registry.db", tmp_path / "migrations"))


# One row per command outcome: the state, argv, exit, stream and the text an
# operator reads (unstamped is benign but shown as such, not as "ok": PM2 F1).
_OUTCOMES = [
    pytest.param(_migrated, ["status", "--db", "registry"], 0, "out",
                 "registry | unstamped | current=1 | expected=1", id="status-ok"),
    pytest.param(lambda t: _migrated(t, "CREATE TABLE more (x INT);"), ["status", "--db", "registry"], 1, "out",
                 "recovery: python -m Gepetto.persistence migrate up --db registry", id="status-schema-drift"),
    pytest.param(lambda t: _pre_framework(t), ["status", "--db", "registry"], 1, "out",
                 "adopt --db registry --as-version 1", id="status-needs-adoption"),
    pytest.param(_fresh, ["status", "--db", "registry"], 1, "out",
                 "registry | missing_empty | current=- | expected=1", id="status-missing"),
    pytest.param(_corrupt, ["status", "--db", "registry"], 1, "out",
                 "registry | file_header_corruption", id="status-corrupt"),
    pytest.param(_two_dbs, ["status"], 1, "out", "bravo | missing_empty", id="status-every-db"),
    pytest.param(_empty_migrations, ["status", "--db", "registry"], 1, "out",
                 "registry | ERROR | No migrations configured", id="status-no-migrations"),
    pytest.param(_fresh, ["migrate", "up", "--db", "registry"], 0, "out", "applied 001", id="migrate-applied"),
    pytest.param(lambda t: _fresh(t, "DROP TABLE nonexistent_table_xyz;"), ["migrate", "up", "--db", "registry"],
                 1, "err", "registry: migration failed", id="migrate-failed"),
    pytest.param(_pre_framework, ["adopt", "--db", "registry", "--as-version", "1"], 0, "out",
                 "adopted at version 1", id="adopt-adopted"),
    # The fingerprint diff reaches stderr with the live schema in it.
    pytest.param(_unrelated_schema, ["adopt", "--db", "registry", "--as-version", "1"], 1, "err",
                 "unrelated", id="adopt-fingerprint-diff"),
    pytest.param(_seedable, ["seed", "--db", "registry"], 0, "out", "applied 1 seed file(s)", id="seed-applied"),
    pytest.param(lambda t: _seedable(t, occupied=True), ["seed", "--db", "registry"], 1, "err",
                 "non-empty domain tables", id="seed-refused"),
]


@pytest.mark.tier_b
@pytest.mark.parametrize(("build", "argv", "exit_code", "stream", "text"), _OUTCOMES)
def test_a_command_outcome_maps_to_its_exit(tmp_path, capsys, build, argv, exit_code, stream, text):
    rc = main(argv, db_registry=build(tmp_path))
    out, err = capsys.readouterr()
    assert rc == exit_code
    assert text in (out if stream == "out" else err)


def test_status_of_a_productive_store_gives_the_productive_instruction(production, tmp_path, capsys):  # noqa: F811
    """Under a productive marker `migrate up` is refused, so status never
    advises it: an outdated store gets the release instruction, a missing one
    the recovery of its role (recover with an arm, restore without). The
    unmarked cases above keep `migrate up`."""
    state, _ = production
    build = tmp_path / "build"
    outdated = _migrated(build, "CREATE TABLE more (x INT);")["registry"]
    target = state / "registry" / "registry.db"
    target.parent.mkdir(parents=True)
    target.write_bytes(outdated.db_path.read_bytes())  # built unmarked, then placed
    specs = _registry(
        _spec("registry", target, outdated.migrations_dir, db_role="registry", schema_owner="EC"),
        _spec("governance", state / "governance" / "governance.db", outdated.migrations_dir,
              db_role="governance", schema_owner="MK"),
        _spec("access", state / "access" / "access.db", outdated.migrations_dir,
              db_role="access", schema_owner="EC"),
    )
    assert main(["status"], db_registry=specs) == 1
    out = capsys.readouterr().out
    assert "migrate up" not in out
    assert f"  recovery: {state_root.PRODUCTIVE_RELEASE_INSTRUCTION}" in out
    assert "  recovery: python -m Gepetto.persistence recover --db governance" in out
    assert "  recovery: python -m Gepetto.persistence restore --db access --snapshot <path>" in out


def _store_check_world(tmp_path: Path) -> tuple[dict[str, DbSpec], Path]:
    """Two stamped stores with a byte-copy snapshot each, and a receipt naming them."""
    import hashlib
    import json

    from Gepetto.persistence.identity import stamp_identity

    specs, entries = {}, []
    for name, owner in (("registry", "EC"), ("access", "EC")):
        built = _migrated(tmp_path / name)["registry"]
        stamp_identity(built.db_path, db_role=name, schema_owner=owner)
        snapshot = tmp_path / name / "snapshots" / f"{name}.20261117T000000Z.v1.manual.snapshot.db"
        snapshot.parent.mkdir()
        snapshot.write_bytes(built.db_path.read_bytes())
        specs[name] = _spec(name, built.db_path, built.migrations_dir, db_role=name, schema_owner=owner)
        entries.append({"db": name, "path": str(snapshot), "sha256": hashlib.sha256(snapshot.read_bytes()).hexdigest()})
    receipt = tmp_path / "receipt.json"
    receipt.write_text(json.dumps({"snapshots": entries}), encoding="utf-8")
    return specs, receipt


def _break_source_missing(specs, receipt):
    Path(json_entry(receipt, "access")["path"]).unlink()


def _break_source_sha(specs, receipt):
    import json
    doc = json.loads(receipt.read_text(encoding="utf-8"))
    doc["snapshots"][1]["sha256"] = "0" * 64
    receipt.write_text(json.dumps(doc), encoding="utf-8")


def _break_restored(specs, receipt):
    with closing(sqlite3.connect(str(specs["access"].db_path))) as conn:
        conn.execute("INSERT INTO models(model_id) VALUES ('after the snapshot')")
        conn.commit()


def json_entry(receipt: Path, db: str) -> dict:
    import json
    return next(e for e in json.loads(receipt.read_text(encoding="utf-8"))["snapshots"] if e["db"] == db)


@pytest.mark.parametrize(("phase", "breaks", "code", "failing", "named"), [
    pytest.param("--sources", None, 0, None, "", id="sources-pass"),
    pytest.param("--sources", _break_source_missing, 1, "access", "is missing", id="source-missing"),
    pytest.param("--sources", _break_source_sha, 1, "access", "the receipt names " + "0" * 64, id="source-other-sha"),
    pytest.param("--restored", None, 0, None, "", id="restored-equal"),
    pytest.param("--restored", _break_restored, 1, "access", "its snapshot", id="restored-differs"),
])
def test_release_store_check_proves_sources_and_restored_stores(tmp_path, capsys, phase, breaks, code, failing, named):
    """The way back's two proofs: every source snapshot is present, has the
    receipt's sha256, is intact and stamped; every restored live file is its
    snapshot's bytes. One line per role, a verdict, exit 0 only when all pass."""
    specs, receipt = _store_check_world(tmp_path)
    if breaks is not None:
        breaks(specs, receipt)
    assert main(["release-store-check", "--receipt", str(receipt), phase], db_registry=specs) == code
    lines = capsys.readouterr().out.splitlines()
    rows = {line.split(" | ")[1]: line for line in lines[:-1] if line.startswith("release-store-check | ")}
    assert set(rows) == {"registry", "access", "VERDICT"}
    assert rows["VERDICT"] == f"release-store-check | VERDICT | {'PASS' if code == 0 else 'FAIL'} | {phase[2:]}"
    for name in ("registry", "access"):
        assert (" | FAIL | " in rows[name]) == (name == failing), rows[name]
    if failing:
        assert named in rows[failing]


def test_a_restore_one_migration_back_on_a_marked_root_passes_the_restored_check(
        production, tmp_path, capsys):  # noqa: F811
    """The way back's restore on a productive root: the live store is one
    migration ahead of its stop-state snapshot (the release migrated it);
    `restore --allow-downgrade` puts the snapshot back and `release-store-check
    --restored` proves the live file is the snapshot's bytes. Then the
    form the UNKNOWN way back prints for a role whose version did not move:
    the live store, still at the snapshot's version, was written after it;
    `restore --allow-downgrade` puts the snapshot back (no downgrade) and
    `--restored` passes. The stop-state snapshot outlives both restores
    (their `pre_restore` snapshots prune only their own tag). A source
    damaged after the receipt was written fails `--sources`."""
    import hashlib
    import json
    import shutil

    from Gepetto.persistence.identity import stamp_identity

    state, _ = production
    built = _migrated(tmp_path / "build")["registry"]             # built unmarked at v1
    stamp_identity(built.db_path, db_role="registry", schema_owner="EC")
    snapshot = state / "registry" / "snapshots" / "registry.20261117T000000Z.v1.manual.snapshot.db"
    snapshot.parent.mkdir(parents=True)
    shutil.copyfile(built.db_path, snapshot)
    _write_sql_file(built.migrations_dir, 2, "more", "CREATE TABLE more (x INT);")
    MigrationRunner(built.db_path, built.migrations_dir).migrate_up()   # the release's migration, unmarked
    live = state / "registry" / "registry.db"
    shutil.copyfile(built.db_path, live)
    specs = _registry(_spec("registry", live, built.migrations_dir, db_role="registry", schema_owner="EC"))
    receipt = tmp_path / "receipt.json"
    receipt.write_text(json.dumps({"snapshots": [{"db": "registry", "path": str(snapshot),
                                                  "sha256": hashlib.sha256(snapshot.read_bytes()).hexdigest()}]}),
                       encoding="utf-8")
    assert main(["release-store-check", "--receipt", str(receipt), "--restored"], db_registry=specs) == 1

    assert main(["restore", "--db", "registry", "--snapshot", str(snapshot), "--allow-downgrade"],
                db_registry=specs) == 0
    assert "registry | restore restored | v2 -> v1 (downgrade) | " in capsys.readouterr().out
    assert main(["release-store-check", "--receipt", str(receipt), "--restored"], db_registry=specs) == 0
    assert "release-store-check | VERDICT | PASS | restored" in capsys.readouterr().out

    # The same version: written after the snapshot, version unmoved (v1).
    with closing(sqlite3.connect(str(live))) as conn:
        conn.execute("INSERT INTO models(model_id) VALUES ('after the snapshot')")
        conn.commit()
    assert main(["release-store-check", "--receipt", str(receipt), "--restored"], db_registry=specs) == 1
    capsys.readouterr()
    assert main(["restore", "--db", "registry", "--snapshot", str(snapshot), "--allow-downgrade"],
                db_registry=specs) == 0
    out = capsys.readouterr().out
    assert "registry | restore restored | v1 -> v1 | " in out and "(downgrade)" not in out, out
    assert hashlib.sha256(live.read_bytes()).hexdigest() == json_entry(receipt, "registry")["sha256"]
    assert main(["release-store-check", "--receipt", str(receipt), "--restored"], db_registry=specs) == 0
    assert "release-store-check | VERDICT | PASS | restored" in capsys.readouterr().out
    assert hashlib.sha256(snapshot.read_bytes()).hexdigest() == json_entry(receipt, "registry")["sha256"]
    assert sorted(p.name.split(".")[2] for p in snapshot.parent.glob("registry.*.pre_restore.snapshot.db")) == [
        "v1", "v2"], "one pre_restore snapshot per restore, the stop-state snapshot untouched"

    snapshot.write_bytes(snapshot.read_bytes()[:-1] + b"\x01")    # damaged after the receipt was written
    assert main(["release-store-check", "--receipt", str(receipt), "--sources"], db_registry=specs) == 1
    out = capsys.readouterr().out
    assert "release-store-check | registry | FAIL | " in out
    assert "release-store-check | VERDICT | FAIL | sources" in out


@pytest.mark.tier_b
@pytest.mark.parametrize(("argv", "code"), [
    pytest.param(["no_such_command"], 2, id="unknown-command"),
    # The migrate group has no handler of its own: a usage error, never an AttributeError.
    pytest.param(["migrate"], 2, id="bare-migrate"),
    pytest.param(["status", "--db", "does_not_exist"], 2, id="unknown-db"),
    pytest.param(["--help"], 0, id="help"),
])
def test_a_usage_error_exits_two(tmp_path, capsys, argv, code):
    with pytest.raises(SystemExit) as exc_info:
        main(argv, db_registry=_fresh(tmp_path))
    assert exc_info.value.code == code
    if code == 0:
        out, _ = capsys.readouterr()
        for subcommand in ("status", "migrate", "adopt", "seed"):
            assert subcommand in out


# ==========================================================================
# lane-provision
# ==========================================================================


def _damaged_access(lane: _Lane) -> None:  # noqa: F811
    lane.db("access").parent.mkdir(parents=True)
    lane.db("access").write_bytes(b"not a database" * 100)


_EMPTY_STEPS = ("lane-provision | STEP | migrate | governance, registry, access, assessment",
                "lane-provision | STEP | registry_import | registry")
# (lane state, machine-config, options, calls (the last one is checked), exit,
#  stream, lines, state root byte-identical across the checked call)
_DRY = ("--dry-run",)
_RESET = ("--reset-state",)
_LANE_OUTCOMES = [
    pytest.param(None, "machine", _DRY, 1, 0, "out",
                 ("lane-provision | PLAN | EMPTY | lane=", *_EMPTY_STEPS,
                  "lane-provision | DRY-RUN | nothing written"), True, id="dry-run-empty"),
    pytest.param(None, "machine", (), 1, 0, "out",
                 ("lane-provision | PLAN | EMPTY", *_EMPTY_STEPS,
                  "lane-provision | APPLIED | built | COMPLETE"), False, id="apply-built"),
    pytest.param(None, "machine", (), 2, 0, "out",
                 ("lane-provision | PLAN | COMPLETE", "lane-provision | APPLIED | noop | COMPLETE"),
                 True, id="second-call-noop"),
    pytest.param(None, "absent", (), 1, 1, "err",
                 ("lane-provision | REFUSED | MACHINE_CONFIG_MISSING | ",), True,
                 id="reference-refusal"),
    pytest.param(_damaged_access, "machine", (), 1, 1, "err",
                 ("lane-provision | REFUSED | STORE_DAMAGED | ",), True, id="state-refusal"),
    pytest.param(None, None, (), 1, 2, "err", ("--machine-config",), True,
                 id="missing-machine-config"),
    pytest.param(_own_complete, "machine", (*_RESET, *_DRY), 1, 0, "out",
                 ("lane-provision | RESET-PLAN | lane=", "lane-provision | KEEP | access, assessment",
                  "lane-provision | DROPPED | clients | none",
                  "lane-provision | NOTE | stop this lane first (gepetto stop)",
                  "lane-provision | DRY-RUN | nothing written"), True, id="reset-dry-run"),
    # Under capture nothing can be typed: the reset is cancelled before any change.
    pytest.param(_own_complete, "machine", _RESET, 1, 1, "err",
                 ("lane-provision | REFUSED | RESET_NOT_CONFIRMED | ",), True,
                 id="reset-without-input"),
]


@pytest.mark.parametrize(("build", "machine", "options", "runs", "exit_code", "stream", "lines",
                          "kept"), _LANE_OUTCOMES)
def test_lane_provision_renders_and_exits(lane: _Lane, monkeypatch, capsys,  # noqa: F811
                                          build, machine, options, runs, exit_code, stream,
                                          lines, kept):
    # The CLI's own root (the directory release-identity reads) is the lane.
    monkeypatch.setattr(state_root, "_code_root", lambda: lane.root)
    if build is not None:
        build(lane)
    argv = ["lane-provision"]
    if machine is not None:
        given = lane.w.machine_root if machine == "machine" else lane.root.parent / "no-machine-config"
        argv += ["--machine-config", str(given)]
    argv += options
    for _ in range(runs - 1):
        assert main(argv) == 0
    capsys.readouterr()
    before = lane.listing()
    if exit_code == 2:
        with pytest.raises(SystemExit) as usage:
            main(argv)
        rc = usage.value.code
    else:
        rc = main(argv)
    out, err = capsys.readouterr()
    text = out if stream == "out" else err
    assert rc == exit_code, out + err
    for line in lines:
        assert line in text, text
    if kept:
        assert lane.listing() == before
    else:
        assert lane.listing() != before
