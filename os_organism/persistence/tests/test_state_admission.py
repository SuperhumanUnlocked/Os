"""Marked-state admission (`state_root.admit_state_path`) and the framework
opens that consult it (`connect_read` / `connect_write`).

Scratch roots only: every marker, release and state root lives under the
pytest temp dir, and "production" is the real predicate over a scratch release
reached through `state_root._code_root`.
"""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from os_organism.Epoptis.dependency_reporting import worlds as epoptis_worlds
from os_organism.persistence import release_manifest, store_generation
from os_organism.persistence import state_root as sr
from os_organism.persistence._db import connect_provision, connect_read, connect_write
from os_organism.persistence.db_registry import DbSpec
from os_organism.persistence.tests.test_preflight import stale_wal_db
from os_organism.persistence.tests.test_state_root import (
    active_release,
    build_generation,
    capable_release,
    generation_doc,
    junction,
    manifest_doc,
    mark_state_root,
)


def _tree(root: Path) -> dict[str, tuple[int, int]]:
    """Every entry under ``root``, files with size and mtime: a created file, a
    created directory, a folded ``-wal`` or a new ``-shm`` all show."""
    return {
        p.relative_to(root).as_posix():
            (p.stat().st_size, p.stat().st_mtime_ns) if p.is_file() else (-1, -1)
        for p in sorted(root.rglob("*"))
    }


def _db(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(str(path))) as conn, conn:
        conn.execute("CREATE TABLE t (x)")
        conn.execute("INSERT INTO t VALUES (1)")
    return path


@pytest.fixture
def state(tmp_path, monkeypatch) -> Path:
    """The configured state root of whichever code runs a case."""
    root = tmp_path / "prod-state"
    root.mkdir()
    monkeypatch.setattr(sr, "resolve_state_root", lambda **_: root)
    return root


@pytest.fixture
def production(tmp_path, monkeypatch, state):
    """This code is the active release of a scratch ProdRoot."""
    prod = tmp_path / "prod"
    active_release(prod)
    monkeypatch.setattr(sr, "_code_root", lambda: prod / "current")
    assert sr.is_production_root()
    return prod


def _refused(path: Path, reason: sr.MarkedStateReason) -> sr.MarkedStateRefused:
    with pytest.raises(sr.MarkedStateRefused) as caught:
        sr.admit_state_path(path)
    assert caught.value.reason is reason
    assert caught.value.code == sr.NOT_PRODUCTION_ROOT
    return caught.value


class TestAdmitStatePath:

    def test_an_unmarked_path_is_admitted_without_a_marker(self, tmp_path):
        before = _tree(tmp_path)
        assert sr.admit_state_path(tmp_path / "dev" / "registry" / "registry.db") is None
        assert _tree(tmp_path) == before

    def test_a_marked_path_from_dev_code_is_refused(self, state):
        mark_state_root(state)
        error = _refused(state / "registry" / "registry.db", sr.MarkedStateReason.NOT_PRODUCTION)
        assert error.path == state / "registry" / "registry.db"
        assert "NOT_PRODUCTION_ROOT" in str(error)

    def test_the_active_release_is_admitted_to_its_configured_root(self, state, production):
        marker = mark_state_root(state)
        admitted = sr.admit_state_path(state / "registry" / "registry.db")
        assert admitted is not None and admitted.path == marker.resolve()

    @pytest.mark.parametrize("raw", ["{not json"])
    def test_a_malformed_marker_refuses_even_production(self, state, production, raw):
        mark_state_root(state, raw)
        _refused(state / "registry.db", sr.MarkedStateReason.INVALID_MARKER)

    def test_a_junction_alias_is_admitted_or_refused_as_its_target(
        self, tmp_path, state, monkeypatch
    ):
        mark_state_root(state)
        junction(tmp_path / "alias", state)
        aliased = tmp_path / "alias" / "registry" / "registry.db"
        _refused(aliased, sr.MarkedStateReason.NOT_PRODUCTION)
        prod = tmp_path / "prod"
        active_release(prod)
        monkeypatch.setattr(sr, "_code_root", lambda: prod / "current")
        assert sr.admit_state_path(aliased) is not None

    def test_a_foreign_marked_root_refuses_production(self, tmp_path, state, production):
        """A rehearsal's marked state root is not the one this release runs on."""
        mark_state_root(state)
        foreign = tmp_path / "rehearsal-state"
        mark_state_root(foreign)
        error = _refused(foreign / "registry" / "registry.db", sr.MarkedStateReason.FOREIGN_ROOT)
        assert str(foreign) in error.detail

    def test_a_rehearsal_release_is_not_production(self, tmp_path, state, monkeypatch):
        prod = tmp_path / "prod"
        active_release(prod, manifest_doc(rehearsal=True))
        monkeypatch.setattr(sr, "_code_root", lambda: prod / "current")
        mark_state_root(state)
        _refused(state / "registry.db", sr.MarkedStateReason.NOT_PRODUCTION)

    def test_no_cache_marker_and_current_count_on_the_next_call(
        self, state, production, monkeypatch
    ):
        """The code stays release r1; switching ``current`` away from it ends
        its admission at once."""
        monkeypatch.setattr(sr, "_code_root", lambda: production / "releases" / "r1")
        target = state / "registry.db"
        with pytest.raises(sr.UnmarkedProductionRoot):
            sr.admit_state_path(target)
        mark_state_root(state)
        assert sr.admit_state_path(target) is not None
        other = prod_release(production, "r2")
        (production / "current").rmdir()
        junction(production / "current", other)
        _refused(target, sr.MarkedStateReason.NOT_PRODUCTION)


# ==========================================================================
# BL-203 F203-08: the active release on its own absent or unmarked state root
# ==========================================================================


@pytest.fixture
def unmarked_root(tmp_path, monkeypatch) -> Path:
    """The configured state root, NOT created: each case shapes it."""
    root = tmp_path / "prod-state"
    monkeypatch.setattr(sr, "resolve_state_root", lambda **_: root)
    return root


def _shape(root: Path, shape: str) -> None:
    if shape == "absent":
        return
    if shape == "ancestor-marked":
        mark_state_root(root.parent)
    root.mkdir()
    if shape == "invalid":
        mark_state_root(root, "{not json")
    elif shape == "valid":
        mark_state_root(root)


def _run_as(code: str, tmp_path: Path, monkeypatch) -> None:
    """Point ``state_root._code_root`` at a scratch release of class ``code``;
    ``worktree`` keeps this checkout's own code (a ``.git``, no manifest)."""
    prod = tmp_path / "prod"
    if code == "worktree":
        return
    if code == "active":
        active_release(prod)
        monkeypatch.setattr(sr, "_code_root", lambda: prod / "current")
    elif code == "rehearsal":
        active_release(prod, manifest_doc(rehearsal=True))
        monkeypatch.setattr(sr, "_code_root", lambda: prod / "current")
    elif code == "inactive":
        active_release(prod)
        other = prod_release(prod, "r2")
        monkeypatch.setattr(sr, "_code_root", lambda: other)


def _specs(root: Path) -> dict[str, DbSpec]:
    from dataclasses import replace

    from os_organism.persistence.db_registry import DEFAULT_DB_REGISTRY

    return {
        name: replace(DEFAULT_DB_REGISTRY[name], db_path=root / name / f"{name}.db")
        for name in ("registry", "governance", "access")
    }


class TestUnmarkedProductionRoot:
    """The active release never treats its own configured state root as
    development state: absent or without a valid marker of its own, every
    gate built on ``admit_state_path`` refuses and nothing is created there."""

    @pytest.mark.parametrize("shape, expected", [
        ("absent", "does not exist"),
        ("unmarked", "carries no gepetto-productive-state-root.json of its own"),
        ("ancestor-marked", "carries no gepetto-productive-state-root.json of its own"),
        ("invalid", "is invalid: unreadable"),
        ("valid", None),
    ])
    def test_the_problem_names_the_root_and_the_reason(
        self, tmp_path, monkeypatch, unmarked_root, shape, expected
    ):
        _run_as("active", tmp_path, monkeypatch)
        _shape(unmarked_root, shape)
        problem = sr.productive_root_problem()
        if expected is None:
            assert problem is None
        else:
            assert expected in problem and str(unmarked_root) in problem

    @pytest.mark.parametrize("code", ["worktree", "rehearsal", "inactive"])
    @pytest.mark.parametrize("shape", ["absent", "unmarked"])
    def test_code_that_is_not_the_active_release_keeps_development_admission(
        self, tmp_path, monkeypatch, unmarked_root, code, shape
    ):
        _run_as(code, tmp_path, monkeypatch)
        _shape(unmarked_root, shape)
        assert sr.productive_root_problem() is None
        assert sr.admit_state_path(unmarked_root / "registry" / "registry.db") is None
        connect_write(_mkparent(unmarked_root / "registry" / "registry.db")).close()

    @pytest.mark.parametrize("argv", [
        ["migrate", "up", "--db", "registry"],
        ["migrate", "up", "--db", "access"],
        ["status"],
        ["snapshot", "--db", "registry"],
        ["preflight"],
    ], ids=" ".join)
    @pytest.mark.parametrize("shape", ["absent", "unmarked"])
    def test_the_cli_refuses_and_creates_nothing(
        self, tmp_path, monkeypatch, unmarked_root, shape, argv, capsys
    ):
        from os_organism.persistence.cli import main

        _run_as("active", tmp_path, monkeypatch)
        _shape(unmarked_root, shape)
        before = _tree(tmp_path)
        assert main(argv, db_registry=_specs(unmarked_root)) == 1
        assert _tree(tmp_path) == before
        captured = capsys.readouterr()
        text = captured.out + captured.err
        assert f"| REFUSED | {sr.UNMARKED_PRODUCTION_ROOT} |" in captured.err
        assert str(unmarked_root) in captured.err
        assert "migrate up --db" not in text

    @pytest.mark.parametrize("connect", [connect_read, connect_write, connect_provision])
    @pytest.mark.parametrize("shape", ["absent", "unmarked"])
    def test_every_framework_open_refuses_before_any_open(
        self, tmp_path, monkeypatch, unmarked_root, shape, connect
    ):
        _run_as("active", tmp_path, monkeypatch)
        _shape(unmarked_root, shape)
        before = _tree(tmp_path)
        with pytest.raises(sr.UnmarkedProductionRoot) as caught:
            connect(unmarked_root / "access" / "access.db")
        error = caught.value
        assert isinstance(error, sr.MarkedStateRefused)
        assert error.code == sr.UNMARKED_PRODUCTION_ROOT
        assert error.reason is sr.MarkedStateReason.UNMARKED_PRODUCTION_ROOT
        assert error.root == unmarked_root and str(unmarked_root) in error.detail
        assert _tree(tmp_path) == before

    def test_a_path_outside_the_state_root_is_unchanged(
        self, tmp_path, monkeypatch, unmarked_root
    ):
        _run_as("active", tmp_path, monkeypatch)
        elsewhere = tmp_path / "scratch" / "x.db"
        assert sr.admit_state_path(elsewhere) is None
        connect_write(_mkparent(elsewhere)).close()
        assert elsewhere.is_file() and not unmarked_root.exists()

    def test_a_judgement_that_fails_refuses(self, tmp_path, monkeypatch):
        """The active release whose state root cannot be resolved: no path is
        admitted as development state, wherever it lies."""
        _run_as("active", tmp_path, monkeypatch)

        def unresolvable(**_):
            raise RuntimeError("config unreadable")

        monkeypatch.setattr(sr, "resolve_state_root", unresolvable)
        assert "cannot be resolved" in sr.productive_root_problem()
        with pytest.raises(sr.UnmarkedProductionRoot) as caught:
            sr.admit_state_path(tmp_path / "anywhere" / "x.db")
        assert caught.value.root is None and "config unreadable" in caught.value.detail


def _mkparent(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def prod_release(prod: Path, release_id: str) -> Path:
    """Another materialized release that ``current`` can be switched to."""
    root = prod / "releases" / release_id
    root.mkdir(parents=True)
    (root / "release.json").write_text(json.dumps(manifest_doc()), encoding="utf-8")
    return root


def _make_capable(root: Path) -> None:
    """Give the release tree ``root`` the store-generation capability file."""
    capability = root / store_generation.CAPABILITY_FILE
    capability.parent.mkdir(parents=True, exist_ok=True)
    capability.write_text("", encoding="utf-8")


class TestFrameworkOpens:

    @pytest.mark.parametrize("connect", [connect_read, connect_write])
    def test_an_unmarked_absent_db_is_still_created(self, tmp_path, connect):
        path = tmp_path / "dev" / "x.db"
        path.parent.mkdir()
        connect(path).close()
        assert path.is_file()

    def test_a_fileless_db_needs_no_admission(self, state):
        mark_state_root(state)
        with closing(connect_write(":memory:")) as conn:
            assert conn.execute("SELECT 1").fetchone() == (1,)

    @pytest.mark.parametrize("connect", [connect_read, connect_write])
    def test_dev_code_is_refused_before_any_open(self, state, connect):
        mark_state_root(state)
        _db(state / "registry" / "registry.db")
        before = _tree(state)
        with pytest.raises(sr.MarkedStateRefused):
            connect(state / "registry" / "registry.db")
        with pytest.raises(sr.MarkedStateRefused):
            connect(state / "access" / "access.db")
        assert _tree(state) == before

    @pytest.mark.parametrize("connect", [connect_read, connect_write])
    def test_an_absent_admitted_store_stays_absent(self, state, production, connect):
        mark_state_root(state)
        (state / "registry").mkdir()
        before = _tree(state)
        with pytest.raises(sr.MarkedStoreMissing) as caught:
            connect(state / "registry" / "registry.db")
        assert caught.value.code == sr.STORE_MISSING
        assert caught.value.path.name == "registry.db"
        assert "registry.db" in str(caught.value)
        with pytest.raises(sr.MarkedStoreMissing):
            connect(state / "nodir" / "access.db")
        assert _tree(state) == before

    def test_an_admitted_store_opens_for_read_and_write(self, state, production):
        mark_state_root(state)
        path = _db(state / "registry" / "registry.db")
        with closing(connect_read(path)) as conn:
            assert conn.execute("SELECT x FROM t").fetchall() == [(1,)]
        conn = connect_write(path)
        try:
            conn.execute("INSERT INTO t VALUES (2)")
            assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        finally:
            conn.close()
        with closing(connect_read(path)) as conn:
            assert conn.execute("SELECT count(*) FROM t").fetchone() == (2,)

    @pytest.mark.parametrize("connect", [connect_read, connect_write])
    def test_a_refused_read_leaves_the_wal_sidecar_untouched(self, state, connect):
        mark_state_root(state)
        path = stale_wal_db(state / "registry" / "registry.db")
        assert path.with_name(path.name + "-wal").stat().st_size > 0
        before = _tree(state)
        with pytest.raises(sr.MarkedStateRefused):
            connect(path)
        assert _tree(state) == before

    def test_an_invalid_marker_refuses_the_framework_open(self, state, production):
        mark_state_root(state, "{not json")
        path = _db(state / "registry.db")
        with pytest.raises(sr.MarkedStateRefused) as caught:
            connect_read(path)
        assert caught.value.reason is sr.MarkedStateReason.INVALID_MARKER


class TestProvisioningOpen:

    def test_an_unmarked_absent_db_is_created(self, tmp_path):
        path = tmp_path / "x.db"
        connect_provision(path).close()
        assert path.is_file()

    def test_dev_code_cannot_provision_on_a_marked_root(self, state):
        mark_state_root(state)
        before = _tree(state)
        with pytest.raises(sr.MarkedStateRefused):
            connect_provision(state / "registry.db")
        assert _tree(state) == before

    def test_the_active_release_provisions_its_marked_root(self, state, production):
        mark_state_root(state)
        path = state / "registry.db"
        conn = connect_provision(path)
        try:
            assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
            assert conn.execute("PRAGMA foreign_keys").fetchone() == (1,)
        finally:
            conn.close()
        assert path.is_file()

    def test_a_foreign_marked_root_is_not_provisioned(self, tmp_path, state, production):
        foreign = tmp_path / "rehearsal-state"
        mark_state_root(foreign)
        with pytest.raises(sr.MarkedStateRefused):
            connect_provision(foreign / "registry.db")
        assert not (foreign / "registry.db").exists()


# ==========================================================================
# Store generations: the active release of a capable tree
# ==========================================================================


@pytest.fixture
def capable(tmp_path, monkeypatch, state):
    """This code is the active, capable release r1 of a scratch ProdRoot, and
    the state root is marked."""
    prod = tmp_path / "prod"
    capable_release(prod)
    monkeypatch.setattr(sr, "_code_root", lambda: prod / "current")
    mark_state_root(state)
    assert sr.is_production_root() and sr.generation_id() == "r1"
    return prod


def _generation_refused(path: Path, code: str) -> sr.GenerationRefused:
    """The refusal carries its own code, names the path and stays a
    ``MarkedStateRefused`` (every existing catch still refuses)."""
    with pytest.raises(sr.GenerationRefused) as caught:
        sr.admit_state_path(path)
    error = caught.value
    assert isinstance(error, sr.MarkedStateRefused)
    assert error.code == code != sr.NOT_PRODUCTION_ROOT
    assert error.path == path and f"{code}: {path}: " in str(error)
    return error


_OWN = Path("generations") / "r1"


class TestGenerationAdmission:

    @pytest.mark.parametrize("relative", [
        _OWN / "registry" / "registry.db",
        _OWN / "access" / "pending_payloads" / "p.txt",
        _OWN / "generation.json",
    ])
    def test_the_own_complete_generation_is_admitted(self, state, capable, relative):
        build_generation(state)
        marker = sr.admit_state_path(state / relative)
        assert marker is not None and marker.path == (state / sr.PRODUCTIVE_MARKER_NAME).resolve()

    @pytest.mark.parametrize("record", [
        pytest.param(b"", id="empty"),
        pytest.param(b'{"partial":', id="damaged"),
        pytest.param(b'{"release_id": "r1"}', id="well-formed"),
        pytest.param(None, id="directory"),
    ])
    def test_any_freeze_record_freezes_even_a_complete_generation(self, state, capable, record):
        build_generation(state)
        path = capable / "release-ops" / "generation-frozen" / "r1.json"
        if record is None:
            path.mkdir(parents=True)
        else:
            path.parent.mkdir(parents=True)
            path.write_bytes(record)
        error = _generation_refused(state / _OWN / "governance" / "governance.db",
                                    sr.GENERATION_FROZEN)
        assert str(path) in error.detail

    def test_an_uninspectable_freeze_record_freezes(self, state, capable, monkeypatch):
        build_generation(state)
        real = store_generation.os.lstat

        def denied(path, *args, **kwargs):
            if Path(path).name == "r1.json":
                raise PermissionError(13, "denied", str(path))
            return real(path, *args, **kwargs)

        monkeypatch.setattr(store_generation.os, "lstat", denied)
        error = _generation_refused(state / _OWN / "access" / "access.db", sr.GENERATION_FROZEN)
        assert "not inspectable" in error.detail

    @pytest.mark.parametrize("raw, expected", [
        pytest.param(None, "does not exist", id="no-record"),
        pytest.param("{not json", "not valid JSON", id="not-json"),
        pytest.param("[]", "not a JSON object", id="not-object"),
        pytest.param(json.dumps(generation_doc(extra=1)), "unknown keys ['extra']", id="extra-key"),
        pytest.param(json.dumps({k: v for k, v in generation_doc().items() if k != "files"}),
                     "missing keys ['files']", id="missing-key"),
        pytest.param(json.dumps(generation_doc(kind="x")), "kind 'x'", id="kind"),
        pytest.param(json.dumps(generation_doc(schema_version=2)), "schema_version 2", id="version"),
        pytest.param(json.dumps(generation_doc(release_id="r2")), "is not its directory name",
                     id="release-id"),
        pytest.param(json.dumps(generation_doc(commit="f" * 40)), "manifest says", id="commit"),
        pytest.param(json.dumps(generation_doc(state="BUILDING")), "state BUILDING, not COMPLETE",
                     id="building"),
        pytest.param(json.dumps(generation_doc(state="DONE")), "state 'DONE'", id="unknown-state"),
    ])
    def test_a_generation_that_is_not_valid_and_complete_is_incomplete(
        self, state, capable, raw, expected
    ):
        directory = build_generation(state, raw=raw or "")
        if raw is None:
            (directory / "generation.json").unlink()
        error = _generation_refused(state / _OWN / "registry" / "registry.db",
                                    sr.GENERATION_INCOMPLETE)
        assert expected in error.detail

    def test_a_missing_role_store_is_incomplete(self, state, capable):
        build_generation(state, roles={"registry", "governance", "access"})
        error = _generation_refused(state / _OWN / "registry" / "registry.db",
                                    sr.GENERATION_INCOMPLETE)
        assert str(state / _OWN / "assessment" / "assessment.db") in error.detail

    @pytest.mark.parametrize("relative", [
        Path("generations") / "r0" / "registry" / "registry.db",
        Path("generations") / "R0",
        Path("generations"),
        Path("registry") / "registry.db",
        Path("registry") / "registry.db-wal",
        Path("governance") / "governance.db-shm",
        Path("access") / "access.db-journal",
        Path("assessment") / "snapshots" / "a.snapshot.db",
        Path("registry") / "backups" / "x.json",
        Path("access") / "pending_payloads" / "p.txt",
        Path("governance") / "recovery_breaker.governance.json",
        Path("registry") / "PANIC_recovery.registry.marker",
        Path("Registry") / "REGISTRY.DB",
    ])
    def test_another_generation_or_a_base_store_is_foreign(self, state, capable, relative):
        build_generation(state)
        error = _generation_refused(state / relative, sr.FOREIGN_GENERATION)
        assert str(state / _OWN) in error.detail

    @pytest.mark.parametrize("relative", [
        Path("log") / "router.log",
        Path("epoptis") / "state.json",
        Path("deploy-locks") / "x.lock",
        Path("dist") / "bundle.tar.gz",
        Path("deployment_targets.yaml"),
        Path("registry") / "operator-notes.txt",
        Path("assessment") / "runs" / "bl1" / "evidence.json",
        Path("access"),
    ])
    def test_every_other_marked_path_is_admitted_as_before(self, state, capable, relative):
        """Shared roles and operator files in a base role directory; the own
        generation is not consulted (none exists here)."""
        assert sr.admit_state_path(state / relative) is not None

    @pytest.mark.parametrize("relative", [
        Path("registry") / "registry.db",
        Path("generations") / "r1" / "registry" / "registry.db",
    ])
    def test_without_the_capability_file_admission_is_as_before(self, state, production, relative):
        mark_state_root(state)
        assert sr.generation_id() is None
        assert sr.admit_state_path(state / relative) is not None

    @pytest.mark.parametrize("make", ["inactive", "rehearsal"])
    def test_a_capable_release_that_is_not_production_is_not_production_root(
        self, tmp_path, state, monkeypatch, make
    ):
        """No build admission: only the active, non-rehearsal release opens
        anything, its own complete generation included."""
        prod = tmp_path / "prod"
        if make == "inactive":
            capable_release(prod)
            other = prod_release(prod, "r2")
            _make_capable(other)
            monkeypatch.setattr(sr, "_code_root", lambda: other)
            gid = "r2"
        else:
            capable_release(prod, manifest_doc(rehearsal=True))
            monkeypatch.setattr(sr, "_code_root", lambda: prod / "current")
            gid = "r1"
        mark_state_root(state)
        build_generation(state, gid)
        _refused(state / "generations" / gid / "registry" / "registry.db",
                 sr.MarkedStateReason.NOT_PRODUCTION)

    def test_a_framework_open_reaches_only_the_own_generation(self, state, capable):
        directory = build_generation(state)
        own = directory / "registry" / "registry.db"
        own.unlink()
        _db(own)
        base = _db(state / "registry" / "registry.db")
        with closing(connect_read(own)) as conn:
            assert conn.execute("SELECT x FROM t").fetchall() == [(1,)]
        before = _tree(state)
        with pytest.raises(sr.GenerationRefused) as caught:
            connect_write(base)
        assert caught.value.code == sr.FOREIGN_GENERATION
        assert _tree(state) == before


# ==========================================================================
# Build context and build admission
# ==========================================================================

_TOKEN = "tok-0123"
_ATTEMPT = "20261126T000000Z-0a1b2c3d"


class _Build:
    """A scratch ProdRoot mid-release: ``current`` -> the outgoing r1, the
    capable candidate r2 is the executing code, its lock, its BUILDING
    receipt and the freeze record of its source."""

    def __init__(self, tmp_path: Path, state: Path, monkeypatch, *, outgoing_capable: bool):
        self.tmp, self.state = tmp_path, state
        self.prod = tmp_path / "prod"
        self.outgoing = active_release(self.prod)
        if outgoing_capable:
            _make_capable(self.outgoing)
            build_generation(state, "r1")
        self.candidate = prod_release(self.prod, "r2")
        _make_capable(self.candidate)
        mark_state_root(state)
        monkeypatch.setattr(sr, "_code_root", lambda: self.candidate)
        self.source_name = "r1" if outgoing_capable else store_generation.BASE_GENERATION
        self.record = self.freeze(self.source_name)
        self.lock()
        self.receipt()

    def freeze(self, name: str, **overrides) -> Path:
        """The freeze record file ``<name>.json``; ``overrides`` edit its content."""
        doc = {"kind": "gepetto.generation-freeze", "schema_version": 1, "generation": name,
               "operation": {"kind": "release", "id": _ATTEMPT},
               "frozen_at": "2026-11-26T00:00:00Z", "complete": True,
               "files": [{"role": "registry", "name": "registry.db", "bytes": 0,
                          "sha256": "0" * 64}]}
        doc.update(overrides)
        path = self.prod / "release-ops" / "generation-frozen" / f"{name}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc), encoding="utf-8")
        return path

    def lock(self, **overrides) -> None:
        doc = {"pid": os.getppid(), "op": "release", "tag": manifest_doc()["tag"], "host": "h",
               "started_at": "2026-11-26T00:00:00Z", "token": _TOKEN, "attempt_id": _ATTEMPT}
        doc.update(overrides)
        (self.prod / "release.lock").write_text(json.dumps(doc), encoding="utf-8")

    def receipt(self, *, generation: object = None, **overrides) -> None:
        if generation is None:
            generation = {"outgoing": self.source_name,
                          "freeze_sha256": store_generation.file_sha256(self.record)}
        doc = {"receipt_version": 1, "attempt_id": _ATTEMPT, "tag": manifest_doc()["tag"],
               "commit": manifest_doc()["commit"], "phase": "BUILDING", "snapshots": [],
               "rehearsals": [], "outgoing_release_id": "r1", "generation": generation}
        doc.update(overrides)
        path = self.prod / "release-ops" / f"{_ATTEMPT}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc), encoding="utf-8")

    def target(self) -> Path:
        return self.state / "generations" / "r2"

    def building(self, state: str = "BUILDING") -> Path:
        """What a builder writes first: the target and its BUILDING record."""
        directory = self.target()
        directory.mkdir(parents=True)
        (directory / "generation.json").write_text(
            json.dumps(generation_doc("r2", state=state)), encoding="utf-8")
        return directory


@pytest.fixture
def builds(tmp_path, monkeypatch, state):
    from os_organism.persistence import generation_build

    monkeypatch.setattr(generation_build, "_OPEN", None)  # one context per case
    return lambda outgoing_capable=False: _Build(
        tmp_path, state, monkeypatch, outgoing_capable=outgoing_capable)


def _build_refused(scene: _Build, code: str, text: str):
    from os_organism.persistence import generation_build
    from os_organism.persistence.migration_admission import AdmissionRefused

    before = _tree(scene.tmp)
    with pytest.raises(AdmissionRefused) as caught:
        generation_build.open_build_context(_TOKEN)
    assert caught.value.code == code and text in str(caught.value), str(caught.value)
    assert generation_build.open_context() is None
    assert _tree(scene.tmp) == before, "a refusal wrote something"
    assert not sr.is_production_root()


def _rehearsal(scene, mp):
    (scene.candidate / "release.json").write_text(json.dumps(manifest_doc(rehearsal=True)), encoding="utf-8")


def _not_capable(scene, mp):
    (scene.candidate / store_generation.CAPABILITY_FILE).unlink()


def _under_git(scene, mp):
    (scene.prod / ".git").mkdir()


def _state_inside(scene, mp):
    inside = scene.candidate / "state"
    inside.mkdir()
    mp.setattr(sr, "resolve_state_root", lambda **_: inside)


def _wrong_parent(scene, mp):
    scene.lock(pid=os.getppid() + 1)


def _other_token(scene, mp):
    scene.lock(token="tok-other")


def _phase(scene, mp):
    scene.receipt(phase="SWITCHED")


def _no_block(scene, mp):
    scene.receipt(generation={"outgoing": "base"})


def _record_missing(scene, mp):
    scene.record.unlink()


def _record_incomplete(scene, mp):
    scene.freeze(scene.source_name, complete=False, files=[])
    scene.receipt(generation={"outgoing": scene.source_name,
                              "freeze_sha256": store_generation.file_sha256(scene.record)})


def _record_changed(scene, mp):
    scene.freeze(scene.source_name, frozen_at="2026-11-26T01:00:00Z")   # receipt keeps the old sha


def _record_of_other(scene, mp):
    scene.freeze(scene.source_name, generation="r9")
    scene.receipt(generation={"outgoing": scene.source_name,
                              "freeze_sha256": store_generation.file_sha256(scene.record)})


def _outgoing_disagrees(scene, mp):
    scene.receipt(outgoing_release_id="r0")


def _stale_target(scene, mp):
    scene.target().mkdir(parents=True)


def _reparse_target(scene, mp):
    elsewhere = scene.tmp / "elsewhere"
    elsewhere.mkdir()
    junction(scene.state / "generations", elsewhere)


def _reparse_source(scene, mp):
    elsewhere = scene.tmp / "elsewhere"
    elsewhere.mkdir()
    junction(scene.state / "registry", elsewhere)


class TestBuildContext:
    """`generation_build.open_build_context`: five checks in order, each its
    own code, every refusal before any write."""

    def test_a_pre_generation_outgoing_builds_from_base(self, builds, state):
        from os_organism.persistence import generation_build

        scene = builds()
        context = generation_build.open_build_context(_TOKEN)
        assert generation_build.open_context() is context
        assert (context.source, context.target) == (state.resolve(), scene.target().resolve())
        assert context.outgoing == "base" and context.attempt_id == _ATTEMPT
        assert [f.name for f in context.frozen] == ["registry.db"]
        assert context.lock_pid == os.getppid() and context.identity.root == scene.candidate.resolve()
        context.recheck()
        assert not sr.is_production_root()
        context.close()
        assert generation_build.open_context() is None

    def test_a_capable_outgoing_builds_from_its_generation(self, builds, state):
        from os_organism.persistence import generation_build

        builds(outgoing_capable=True)
        with generation_build.open_build_context(_TOKEN) as context:
            assert context.source == state.resolve() / "generations" / "r1"
        assert generation_build.open_context() is None

    @pytest.mark.parametrize("break_it,code,text", [
        pytest.param(_rehearsal, "BUILD_IDENTITY_INVALID", "rehearsal", id="1-rehearsal"),
        pytest.param(_not_capable, "BUILD_IDENTITY_INVALID", "not capable", id="1-not-capable"),
        pytest.param(_under_git, "BUILD_IDENTITY_INVALID", ".git", id="1-vcs"),
        pytest.param(_state_inside, "BUILD_IDENTITY_INVALID", "inside the tree", id="1-state-inside"),
        pytest.param(_wrong_parent, "RELEASE_LOCK_NOT_HELD", "not by this process's parent", id="2-lock-parent"),
        pytest.param(_other_token, "RELEASE_LOCK_NOT_HELD", "token differs", id="2-token"),
        pytest.param(_phase, "RELEASE_RECEIPT_INVALID", "a store-generation build needs one of ['BUILDING']",
                     id="3-phase"),
        pytest.param(_no_block, "RELEASE_RECEIPT_INVALID", "generation block", id="3-block"),
        pytest.param(_record_missing, "GENERATION_FREEZE_INVALID", "does not exist", id="3-record-missing"),
        pytest.param(_record_incomplete, "GENERATION_FREEZE_INVALID", "not complete", id="3-record-incomplete"),
        pytest.param(_record_changed, "GENERATION_FREEZE_INVALID", "the receipt binds", id="3-record-hash"),
        pytest.param(_record_of_other, "GENERATION_FREEZE_INVALID", "freezes 'r9'", id="3-record-other"),
        pytest.param(_outgoing_disagrees, "BUILD_SOURCE_INVALID", "outgoing_release_id", id="4-receipt-vs-tree"),
        pytest.param(_stale_target, "BUILD_TARGET_INVALID", "already exists", id="5-stale-target"),
        pytest.param(_reparse_target, "BUILD_TARGET_INVALID", "reparse point", id="5-reparse-target"),
        pytest.param(_reparse_source, "BUILD_TARGET_INVALID", "reparse point", id="5-reparse-source"),
    ])
    def test_each_check_refuses_with_its_own_code(self, builds, monkeypatch, break_it, code, text):
        scene = builds()
        break_it(scene, monkeypatch)
        _build_refused(scene, code, text)

    def test_a_capable_outgoing_without_its_generation_never_falls_back_to_base(self, builds, state):
        scene = builds(outgoing_capable=True)
        for entry in sorted((state / "generations" / "r1").rglob("*"), reverse=True):
            entry.rmdir() if entry.is_dir() else entry.unlink()
        (state / "generations" / "r1").rmdir()
        _build_refused(scene, "BUILD_SOURCE_INVALID", "the outgoing generation is not valid")
        scene.record = scene.freeze("base")
        scene.receipt(generation={"outgoing": "base",
                                  "freeze_sha256": store_generation.file_sha256(scene.record)})
        _build_refused(scene, "BUILD_SOURCE_INVALID", "never a fallback to base")

    def test_a_pre_generation_outgoing_has_only_the_base_source(self, builds, state):
        scene = builds()
        build_generation(state, "r1")       # a stray generation does not make r1 capable
        scene.record = scene.freeze("r1")
        scene.receipt(generation={"outgoing": "r1",
                                  "freeze_sha256": store_generation.file_sha256(scene.record)})
        _build_refused(scene, "BUILD_SOURCE_INVALID", "the source is the base layout")

    def test_the_reserved_base_id_has_no_target(self, monkeypatch, builds):
        scene = builds()
        reserved = scene.prod / "releases" / "base"
        scene.candidate.rename(reserved)
        monkeypatch.setattr(sr, "_code_root", lambda: reserved)
        _build_refused(scene, "BUILD_TARGET_INVALID", "reserved")

    @pytest.mark.parametrize("candidate,opens", [
        ({"id": "r2", "state": "COMPLETE"}, True),
        ({"id": "r2"}, False),
    ], ids=["recorded-candidate", "malformed-candidate"])
    def test_the_flow_s_candidate_entry_is_the_one_optional_block_key(self, builds, candidate, opens):
        """The flow adds generation.candidate once the build is
        done; the block still opens and re-checks with it, never with a
        malformed one."""
        from os_organism.persistence import generation_build

        scene = builds()
        scene.receipt(generation={"outgoing": scene.source_name, "candidate": candidate,
                                  "freeze_sha256": store_generation.file_sha256(scene.record)})
        if not opens:
            _build_refused(scene, "RELEASE_RECEIPT_INVALID", "generation.candidate must be an object")
            return
        with generation_build.open_build_context(_TOKEN) as context:
            context.recheck()

    @pytest.mark.parametrize("retire,opens", [
        ({"items": [], "state": "CONFIRMED"}, True),
        (["not", "an", "object"], False),
    ], ids=["retire-object", "retire-list"])
    def test_the_flow_s_retire_entry_is_an_optional_block_object(self, builds, retire, opens):
        """The flow's generation.retire (the confirmed
        retirement list) does not stop a build; a malformed one does."""
        from os_organism.persistence import generation_build

        scene = builds()
        scene.receipt(generation={"outgoing": scene.source_name, "retire": retire,
                                  "freeze_sha256": store_generation.file_sha256(scene.record)})
        if not opens:
            _build_refused(scene, "RELEASE_RECEIPT_INVALID", "generation.retire must be an object")
            return
        with generation_build.open_build_context(_TOKEN) as context:
            context.recheck()

    def test_one_context_per_process(self, builds):
        from os_organism.persistence import generation_build

        builds()
        with generation_build.open_build_context(_TOKEN):
            with pytest.raises(generation_build.AdmissionRefused) as caught:
                generation_build.open_build_context(_TOKEN)
            assert caught.value.code == generation_build.BUILD_CONTEXT_OPEN


class TestBuildAdmission:
    """`admit_state_path` for the candidate: only its own BUILDING generation,
    only while its context is open and re-checks; never production."""

    def _open(self, builds):
        from os_organism.persistence import generation_build

        scene = builds()
        return scene, generation_build.open_build_context(_TOKEN)

    def test_the_own_building_generation_is_admitted_while_the_context_holds(self, builds, state):
        scene, context = self._open(builds)
        directory = scene.building()
        for relative in ("registry/registry.db", "access/pending_payloads/p.txt", "generation.json"):
            marker = sr.admit_state_path(directory / relative)
            assert marker is not None and marker.path == (state / sr.PRODUCTIVE_MARKER_NAME).resolve()
        assert not sr.is_production_root() and sr.production_identity() is None
        context.close()
        error = _refused(directory / "registry" / "registry.db", sr.MarkedStateReason.NOT_PRODUCTION)
        assert "build admission" not in error.detail     # without a context: as before

    @pytest.mark.parametrize("relative", [
        "generations/r1/registry/registry.db",              # another generation
        "registry/registry.db",                             # the base store
        "generations/r2/../r1/registry/registry.db",        # escapes its own generation
        "generations/r2",                                   # the generation itself is no store
        "log/x.log",                                        # a shared role is not this build's
    ])
    def test_every_path_outside_the_own_generation_is_refused(self, builds, state, relative):
        scene, _context = self._open(builds)
        scene.building()
        error = _refused(state / relative, sr.MarkedStateReason.NOT_PRODUCTION)
        assert "build admission" in error.detail

    @pytest.mark.parametrize("prepare,text", [
        pytest.param(lambda scene: None, "not BUILDING", id="no-record"),
        pytest.param(lambda scene: scene.building("COMPLETE"), "not BUILDING", id="complete"),
        pytest.param(lambda scene: (scene.building(), scene.freeze("r2")), "frozen", id="frozen"),
        pytest.param(lambda scene: (scene.building(), scene.lock(pid=os.getppid() + 1)),
                     "no longer holds", id="lock-moved"),
        pytest.param(lambda scene: (scene.building(), scene.receipt(phase="SWITCHED")),
                     "no longer holds", id="receipt-moved"),
    ])
    def test_the_own_generation_needs_building_unfrozen_and_a_holding_context(
        self, builds, prepare, text,
    ):
        scene, _context = self._open(builds)
        prepare(scene)
        error = _refused(scene.target() / "registry" / "registry.db", sr.MarkedStateReason.NOT_PRODUCTION)
        assert text in error.detail, error.detail


# ==========================================================================
# The build: build_generation, release-build
# ==========================================================================

_OWNERS = {"registry": "EC", "governance": "MK", "access": "EC", "assessment": "E3"}


def _toy_migrations(directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "001_widgets.sql").write_text("CREATE TABLE widgets (id INTEGER PRIMARY KEY);", encoding="utf-8")
    (directory / "002_color.sql").write_text("ALTER TABLE widgets ADD COLUMN color TEXT;", encoding="utf-8")
    return directory


def _store(path: Path, role: str, migrations: Path, *, upto: int | None = None) -> None:
    """A migrated, stamped store at ``path``: built in an unmarked scratch
    directory (the marked root refuses this code) and byte-copied in."""
    import shutil

    from os_organism.persistence.identity import stamp_identity
    from os_organism.persistence.runner import MigrationRunner

    seed = migrations.parent / "seed" / role / path.name
    seed.parent.mkdir(parents=True, exist_ok=True)
    if seed.exists():
        seed.unlink()
    MigrationRunner(seed, migrations).migrate_up(target=upto)
    stamp_identity(seed, db_role=role, schema_owner=_OWNERS[role])
    for sidecar in (seed.with_name(seed.name + "-wal"), seed.with_name(seed.name + "-shm")):
        assert not sidecar.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(seed, path)


class _Source:
    """A scene whose source holds four real stores (toy schema v2, stamped),
    with the freeze record and receipt rewritten to bind them."""

    def __init__(self, scene: _Build, *, upto: int | None = None, extras: bool = True):
        self.scene = scene
        state = scene.state
        self.migrations = _toy_migrations(scene.tmp / "migrations")
        capable = scene.source_name != store_generation.BASE_GENERATION
        self.root = state / "generations" / "r1" if capable else state
        for role in sorted(store_generation.GENERATION_ROLES):
            db = self.root / role / f"{role}.db"
            if db.exists():
                db.unlink()
            _store(db, role, self.migrations, upto=upto)
        if extras:
            payload = self.root / "access" / "pending_payloads" / "p-1.json"
            payload.parent.mkdir(parents=True, exist_ok=True)
            payload.write_text("{}", encoding="utf-8")
            snapshot = self.root / "registry" / "snapshots" / "old.sqlite"
            snapshot.parent.mkdir(parents=True, exist_ok=True)
            snapshot.write_bytes(b"old")
            (self.root / "registry" / "registry.db-wal").write_bytes(b"")   # empty: tolerated, never copied
            if not capable:
                (state / "registry" / "notes.txt").write_text("operator", encoding="utf-8")  # not a store
        self.bind()
        self.specs = {
            role: DbSpec(name=role, db_path=scene.target() / role / f"{role}.db",
                         migrations_dir=self.migrations, seeds_dir=None,
                         db_role=role, schema_owner=_OWNERS[role])
            for role in sorted(store_generation.GENERATION_ROLES)
        }

    def files(self) -> list[dict]:
        entries = []
        for role in sorted(store_generation.GENERATION_ROLES):
            base = self.root / role
            for path in sorted(p for p in base.rglob("*") if p.is_file()):
                name = path.relative_to(base).as_posix()
                if not store_generation.is_base_store(role, name.split("/")) or name.endswith("-wal"):
                    continue
                entries.append({"role": role, "name": name, "bytes": path.stat().st_size,
                                "sha256": store_generation.file_sha256(path)})
        return entries

    def bind(self) -> None:
        scene = self.scene
        scene.record = scene.freeze(scene.source_name, files=self.files())
        scene.receipt(generation={"outgoing": scene.source_name,
                                  "freeze_sha256": store_generation.file_sha256(scene.record)})

    def snapshot(self) -> dict[str, bytes]:
        """Every file outside the target: the source, every other generation,
        the release ops, the trees."""
        target = self.scene.target()
        return {p.relative_to(self.scene.tmp).as_posix(): p.read_bytes()
                for p in sorted(self.scene.tmp.rglob("*"))
                if p.is_file() and target not in p.parents}


@pytest.fixture
def sources(builds):
    def make(outgoing_capable: bool = False, **kwargs) -> _Source:
        return _Source(builds(outgoing_capable=outgoing_capable), **kwargs)
    return make


def _build(source: _Source, **steps_overrides):
    from dataclasses import replace

    from os_organism.persistence import cli
    from os_organism.persistence import generation_build as gb

    steps = replace(cli.build_steps(source.specs), **steps_overrides)
    lines: list[str] = []
    with gb.open_build_context(_TOKEN) as context:
        record = gb.build_generation(context, steps=steps, report=lines.append)
    return record, lines


def _ended(source: _Source, before: dict, code: str, step: int, *, ignore=(), **steps_overrides):
    """The build ends with ``code`` at ``step``; nothing outside the target
    changed (but the files the fault itself moved, ``ignore``); the target is
    BUILDING or absent, never valid."""
    from os_organism.persistence import generation_build as gb

    with pytest.raises(gb.AdmissionRefused) as caught:
        _build(source, **steps_overrides)
    error = caught.value
    assert error.code == code, str(error)
    if isinstance(error, gb.BuildFailed):
        assert error.step == step, str(error)
    after = {k: v for k, v in source.snapshot().items() if k not in ignore}
    assert after == {k: v for k, v in before.items() if k not in ignore}, \
        "the build changed something outside its own target"
    assert (source.scene.prod / "current").resolve() == source.scene.outgoing.resolve()
    target = source.scene.target()
    if target.exists():
        assert store_generation.building_problem(target, release_id="r2", commit=manifest_doc()["commit"]) is None
    assert store_generation.validity_problem(target, release_id="r2", commit=manifest_doc()["commit"]) is not None
    assert gb.open_context() is None and not sr.is_production_root()
    return error


class TestBuildGeneration:

    @pytest.mark.parametrize("outgoing_capable", [False, True], ids=["from-base", "from-generation"])
    def test_a_complete_build(self, sources, outgoing_capable):
        source = sources(outgoing_capable)
        before = source.snapshot()
        record, lines = _build(source)
        target = source.scene.target()
        commit = manifest_doc()["commit"]
        assert [line.split(" ")[0] for line in lines if line[0].isdigit() and " | " in line][-1] == "8"
        assert record.directory == target and record.built_from == source.scene.source_name
        assert store_generation.validity_problem(target, release_id="r2", commit=commit) is None
        assert store_generation.build_integrity_problem(target) is None
        names = {(f.role, f.name) for f in record.files}
        assert ("access", "pending_payloads/p-1.json") in names
        assert ("registry", "snapshots/old.sqlite") not in names           # snapshots start empty
        assert not (target / "registry" / "registry.db-wal").exists()      # sidecars never copied
        assert (target / "registry" / "backups").is_dir()
        for role in store_generation.GENERATION_ROLES:
            snaps = [n for r, n in names if r == role and n.startswith("snapshots/")]
            assert len(snaps) == 1 and ".generation." in snaps[0], (role, snaps)
        assert source.snapshot() == before
        assert not sr.is_production_root()

    def test_an_empty_payload_directory_is_created(self, sources):
        source = sources(extras=False)
        _build(source)
        assert (source.scene.target() / "access" / "pending_payloads").is_dir()

    def test_1_a_source_that_changed_since_its_freeze_ends_the_build(self, sources):
        source = sources()
        (source.root / "access" / "access.db").write_bytes(b"changed")
        _ended(source, source.snapshot(), "BUILD_SOURCE_CHANGED", 1)
        assert not source.scene.target().exists()

    def test_1_a_non_empty_wal_beside_a_source_store_ends_the_build(self, sources):
        source = sources()
        (source.root / "registry" / "registry.db-wal").write_bytes(b"x")
        _ended(source, source.snapshot(), "BUILD_SOURCE_CHANGED", 1)

    def test_2_a_target_that_cannot_be_recorded_is_left_absent(self, sources, monkeypatch):
        from os_organism.persistence import generation_build as gb

        source = sources()

        def disk_full(*_args, **_kwargs):
            raise OSError("disk full (test)")

        monkeypatch.setattr(gb, "_write_record", disk_full)
        _ended(source, source.snapshot(), "BUILD_TARGET_FAILED", 2)
        assert not source.scene.target().exists()

    def test_3_a_copy_that_differs_from_its_record_ends_the_build(self, sources, monkeypatch):
        from os_organism.persistence import generation_build as gb

        source = sources()
        real = gb._copy_file

        def bad_copy(src, dst):
            real(src, dst)
            if dst.name == "governance.db":
                with dst.open("ab") as handle:
                    handle.write(b"!")

        monkeypatch.setattr(gb, "_copy_file", bad_copy)
        _ended(source, source.snapshot(), "BUILD_COPY_FAILED", 3)

    @pytest.mark.parametrize("move,code", [
        (lambda scene: scene.lock(pid=os.getppid() + 1), "RELEASE_LOCK_NOT_HELD"),
        (lambda scene: scene.receipt(phase="SWITCHED"), "RELEASE_RECEIPT_INVALID"),
    ], ids=["lock", "phase"])
    def test_3_a_lock_or_phase_moved_mid_build_ends_it(self, sources, monkeypatch, move, code):
        from os_organism.persistence import generation_build as gb

        source = sources()
        real = gb._copy_file

        def moving(src, dst):
            real(src, dst)
            move(source.scene)

        monkeypatch.setattr(gb, "_copy_file", moving)
        before = source.snapshot()
        error = _ended(source, before, code, 3, ignore=_LOCK_AND_RECEIPT)
        assert "changed since" in error.detail or "needs one of" in error.detail

    def test_4_pending_work_without_a_rehearsal_record_ends_the_build(self, sources):
        source = sources(upto=1)
        _ended(source, source.snapshot(), "REHEARSAL_RECORD_MISSING", 4)

    def test_5_a_store_of_another_identity_ends_the_build(self, sources):
        source = sources(extras=False)
        db = source.root / "assessment" / "assessment.db"
        _overwrite_identity(db)
        source.bind()
        error = _ended(source, source.snapshot(), "BUILD_NOT_CONFORMANT", 5)
        assert "assessment: non_authoritative_db" in error.detail

    def test_6_a_snapshot_that_cannot_be_produced_ends_the_build(self, sources, monkeypatch):
        from os_organism.persistence import cli

        source = sources()
        monkeypatch.setattr(cli, "produce_validated_snapshot", lambda **_: None)
        _ended(source, source.snapshot(), "BUILD_SNAPSHOT_FAILED", 6)

    def test_7_a_source_changed_during_the_build_ends_it(self, sources):
        from os_organism.persistence import cli
        from os_organism.persistence import generation_build as gb

        source = sources()
        real = cli.build_steps(source.specs).snapshot

        def snapshot_then_change(context, say):
            missing = real(context, say)
            (source.root / "governance" / "governance.db").write_bytes(b"changed")
            return missing

        before = source.snapshot()

        with pytest.raises(gb.BuildFailed) as caught:
            _build(source, snapshot=snapshot_then_change)
        assert (caught.value.code, caught.value.step) == ("BUILD_SOURCE_CHANGED", 7)
        target = source.scene.target()
        assert store_generation.building_problem(target, release_id="r2", commit=manifest_doc()["commit"]) is None
        assert {k: v for k, v in source.snapshot().items() if not k.endswith("governance/governance.db")} == {
            k: v for k, v in before.items() if not k.endswith("governance/governance.db")}

    def test_8_a_target_that_cannot_be_completed_stays_building(self, sources, monkeypatch):
        from os_organism.persistence import generation_build as gb

        source = sources()

        def failing(_target):
            raise OSError("flush failed (test)")

        monkeypatch.setattr(gb, "_flush_and_list", failing)
        _ended(source, source.snapshot(), "BUILD_COMPLETE_FAILED", 8)
        assert source.scene.target().exists()


_LOCK_AND_RECEIPT = ("prod/release.lock", f"prod/release-ops/{_ATTEMPT}.json")


def _overwrite_identity(db: Path) -> None:
    """Re-stamp ``db`` as another role's store (a fault only classify finds)."""
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("UPDATE _sys_metadata SET db_role = 'registry', schema_owner = 'EC'")


class TestIntegrity:
    """Build integrity and frozen integrity: bytes against a list of files."""

    def test_build_integrity_sees_any_change_after_complete(self, sources):
        source = sources()
        _build(source)
        target = source.scene.target()
        assert store_generation.build_integrity_problem(target) is None
        (target / "access" / "pending_payloads" / "late.json").write_text("{}", encoding="utf-8")
        assert "access/pending_payloads/late.json is not in the list" in store_generation.build_integrity_problem(target)
        (target / "access" / "pending_payloads" / "late.json").unlink()
        (target / "registry" / "registry.db-shm").write_bytes(b"\0" * 32)   # SQLite's own sidecar: tolerated
        assert store_generation.build_integrity_problem(target) is None
        with (target / "governance" / "governance.db").open("ab") as handle:
            handle.write(b"!")
        problem = store_generation.build_integrity_problem(target)
        assert str(target / "governance" / "governance.db") in problem and "the list records" in problem

    def test_frozen_integrity_judges_only_base_stores_and_their_sidecars(self, sources):
        source = sources()
        record = store_generation.read_freeze_record(source.scene.record)
        state = source.scene.state
        assert store_generation.frozen_integrity_problem(state, record) is None
        (state / "registry" / "operator-notes.md").write_text("x", encoding="utf-8")   # not a store
        (state / "governance" / "governance.db-shm").write_bytes(b"\0")
        assert store_generation.frozen_integrity_problem(state, record) is None
        (state / "registry" / "registry.db-wal").write_bytes(b"x")
        assert "registry/registry.db-wal is not in the list" in store_generation.frozen_integrity_problem(state, record)
        (state / "registry" / "registry.db-wal").write_bytes(b"")
        (state / "access" / "pending_payloads" / "p-2.json").write_text("{}", encoding="utf-8")
        assert "access/pending_payloads/p-2.json is not in the list" in \
            store_generation.frozen_integrity_problem(state, record)
        (state / "access" / "pending_payloads" / "p-2.json").unlink()
        (state / "registry" / "snapshots" / "old.sqlite").unlink()
        assert "registry/snapshots/old.sqlite is missing" in store_generation.frozen_integrity_problem(state, record)

    def test_frozen_integrity_of_a_generation_names_every_file_but_its_record(self, sources):
        source = sources(outgoing_capable=True)
        record = store_generation.read_freeze_record(source.scene.record)
        assert store_generation.frozen_integrity_problem(source.root, record) is None
        (source.root / "stray.txt").write_text("x", encoding="utf-8")
        assert "neither the record nor a role store file" in \
            store_generation.frozen_integrity_problem(source.root, record)


class TestReleaseBuildCommand:
    """`release-build`: one line per step, then one COMPLETE, FAILED or REFUSED line."""

    def _main(self, source: _Source, capsys):
        from os_organism.persistence.cli import main

        code = main(["release-build", "--release-lock", _TOKEN], db_registry=source.specs)
        return code, capsys.readouterr()

    def test_a_complete_build_exits_0_with_one_line_per_step(self, sources, capsys):
        from os_organism.persistence import generation_build as gb

        source = sources()
        code, out = self._main(source, capsys)
        assert code == 0, out.err
        lines = [line for line in out.out.splitlines() if line.startswith("release-build | ")]
        steps = [line.split(" | ")[1].split(" ")[0] for line in lines[:-1]]
        assert [s for s in steps if s.isdigit()] == sorted(s for s in steps if s.isdigit())
        assert {"1", "2", "3", "4", "5", "6", "7", "8"} <= set(steps)
        assert lines[-1].startswith(f"release-build | COMPLETE | {source.scene.target()} | ")
        assert gb.open_context() is None

    def test_a_fault_is_one_failed_line_and_exit_1(self, sources, capsys):
        from os_organism.persistence import generation_build as gb

        source = sources()
        (source.root / "access" / "access.db").write_bytes(b"changed")
        code, out = self._main(source, capsys)
        assert code == 1
        assert out.err.startswith("release-build | FAILED | BUILD_SOURCE_CHANGED | ")
        assert gb.open_context() is None

    def test_a_tree_that_is_not_capable_is_refused(self, sources, capsys):
        source = sources()
        (source.scene.candidate / store_generation.CAPABILITY_FILE).unlink()
        before = _tree(source.scene.tmp)
        code, out = self._main(source, capsys)
        assert code == 1
        assert out.err.startswith("release-build | REFUSED | BUILD_IDENTITY_INVALID | ")
        assert _tree(source.scene.tmp) == before


# BL-205: the Epoptis copy of the manifest rules, pinned from a root-world-only
# persistence test (test_state_root.py is executed in the Assessment world too).
@pytest.mark.parametrize("case", [
    {}, {"schema_version": 2}, {"schema_version": True}, {"tag": ""}, {"python": " "}, {"commit": "abc"},
    {"commit": "A" * 40}, {"lock_digest": "sha256:" + "A" * 64}, {"venv_digest": "c" * 64},
    {"rehearsal": "false"}, {"rehearsal": True}, {"caddy": {"version": "2.8.4"}},
    {"caddy": {"version": "2.8.4", "sha256": "D" * 64}}, {"caddy": {"version": 2, "sha256": "d" * 64}},
    {"materialized_at": "yesterday"}, {"materialized_at": 1}, {"materialized_at": "2026-10-13T00:00:00+02:00"},
    {"extra": 1}, "drop:tag", "raw:[]", {"schema_version": 3}, {"package": "Gepetto"},
    {"schema_version": 2, "package": "Gepetto"}, {"schema_version": 2, "package": "os_organism"},
    {"schema_version": 2, "package": "Other"},
], ids=str)
def test_the_epoptis_copy_of_the_rules_agrees(tmp_path, case):
    """BL-205: Epoptis `worlds.py` keeps a local copy of these rules (PL
    ruling b: Epoptis imports no persistence, tests included), so the copy
    is pinned from here: equal problem text, equal listing verdict."""
    if case == "raw:[]":
        data: object = []
    else:
        data = manifest_doc()
        if isinstance(case, str):
            data.pop(case.removeprefix("drop:"))
        else:
            data |= case
    # Lists the Gepetto package only: v2 Gepetto is confirmed, v2 os_organism is not.
    (tmp_path / release_manifest.FILE_LISTING_NAME).write_text(
        f"{'0' * 64}  Gepetto/__init__.py\n", encoding="utf-8")
    problem = release_manifest.manifest_problem(data)
    assert epoptis_worlds._release_manifest_problem(data) == problem
    if problem is None and data["schema_version"] >= 2:
        expected = release_manifest.layout_listing_problem(tmp_path, release_manifest.manifest_layout(data))
        assert (epoptis_worlds._release_layout_problem(tmp_path, data["package"]) is None) is (expected is None)
