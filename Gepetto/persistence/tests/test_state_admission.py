"""Marked-state admission (`state_root.admit_state_path`) and the framework
opens that consult it (`connect_read` / `connect_write`).

Scratch roots only: every marker, release and state root lives under the
pytest temp dir, and "production" is the real predicate over a scratch release
reached through `state_root._code_root`.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from Gepetto.persistence import state_root as sr
from Gepetto.persistence import store_generation
from Gepetto.persistence._db import connect_provision, connect_read, connect_write
from Gepetto.persistence.tests.test_preflight import stale_wal_db
from Gepetto.persistence.tests.test_state_root import (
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
        assert sr.admit_state_path(target) is None
        mark_state_root(state)
        assert sr.admit_state_path(target) is not None
        other = prod_release(production, "r2")
        (production / "current").rmdir()
        junction(production / "current", other)
        _refused(target, sr.MarkedStateReason.NOT_PRODUCTION)


def prod_release(prod: Path, release_id: str) -> Path:
    """Another materialized release that ``current`` can be switched to."""
    root = prod / "releases" / release_id
    root.mkdir(parents=True)
    (root / "release.json").write_text(json.dumps(manifest_doc()), encoding="utf-8")
    return root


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
# Store generations (BL-195 AP-1): the active release of a capable tree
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
            other = prod / "releases" / "r2"
            other.mkdir(parents=True)
            (other / "release.json").write_text(json.dumps(manifest_doc()), encoding="utf-8")
            capability = other / store_generation.CAPABILITY_FILE
            capability.parent.mkdir(parents=True)
            capability.write_text("", encoding="utf-8")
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
