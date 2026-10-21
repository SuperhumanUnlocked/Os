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
from Gepetto.persistence._db import connect_provision, connect_read, connect_write
from Gepetto.persistence.tests.test_preflight import stale_wal_db
from Gepetto.persistence.tests.test_state_root import (
    active_release,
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

    @pytest.mark.parametrize("raw", [
        "",
        "{not json",
        json.dumps({"kind": "gepetto.productive-state-root"}),
        json.dumps({"kind": "gepetto.productive-state-root", "schema_version": 2}),
    ])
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
