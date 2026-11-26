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


# ==========================================================================
# Build context and build admission (BL-195 AP-3)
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
            self._capable(self.outgoing)
            build_generation(state, "r1")
        self.candidate = prod_release(self.prod, "r2")
        self._capable(self.candidate)
        mark_state_root(state)
        monkeypatch.setattr(sr, "_code_root", lambda: self.candidate)
        self.source_name = "r1" if outgoing_capable else store_generation.BASE_GENERATION
        self.record = self.freeze(self.source_name)
        self.lock()
        self.receipt()

    @staticmethod
    def _capable(root: Path) -> None:
        capability = root / store_generation.CAPABILITY_FILE
        capability.parent.mkdir(parents=True, exist_ok=True)
        capability.write_text("", encoding="utf-8")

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
    from Gepetto.persistence import generation_build

    monkeypatch.setattr(generation_build, "_OPEN", None)  # one context per case
    return lambda outgoing_capable=False: _Build(
        tmp_path, state, monkeypatch, outgoing_capable=outgoing_capable)


def _build_refused(scene: _Build, code: str, text: str):
    from Gepetto.persistence import generation_build
    from Gepetto.persistence.migration_admission import AdmissionRefused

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
        from Gepetto.persistence import generation_build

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
        from Gepetto.persistence import generation_build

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

    def test_the_reserved_base_id_has_no_target(self, tmp_path, state, monkeypatch, builds):
        scene = builds()
        reserved = scene.prod / "releases" / "base"
        scene.candidate.rename(reserved)
        monkeypatch.setattr(sr, "_code_root", lambda: reserved)
        _build_refused(scene, "BUILD_TARGET_INVALID", "reserved")

    def test_one_context_per_process(self, builds):
        from Gepetto.persistence import generation_build

        builds()
        with generation_build.open_build_context(_TOKEN):
            with pytest.raises(generation_build.AdmissionRefused) as caught:
                generation_build.open_build_context(_TOKEN)
            assert caught.value.code == generation_build.BUILD_CONTEXT_OPEN


class TestBuildAdmission:
    """`admit_state_path` for the candidate: only its own BUILDING generation,
    only while its context is open and re-checks; never production."""

    def _open(self, builds):
        from Gepetto.persistence import generation_build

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
        self, builds, state, prepare, text,
    ):
        scene, _context = self._open(builds)
        prepare(scene)
        error = _refused(scene.target() / "registry" / "registry.db", sr.MarkedStateReason.NOT_PRODUCTION)
        assert text in error.detail, error.detail
