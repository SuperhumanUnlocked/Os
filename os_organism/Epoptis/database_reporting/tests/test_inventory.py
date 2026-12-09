"""The database inventory and the read-only acquisition on synthetic trees.

Every tree is built under ``tmp_path``; the persistence seam is pointed at it
through ``state_root._code_root`` and the memoized state-root resolution
(``state_root._CACHE``), so no test resolves the real configuration, the
real state root or a lane's ``var/data``.

Guards: each inventory runs under ``observed`` -- any ``sqlite3`` connection
or ``open`` of a database file fails the test, and the state tree's names,
sizes and modification times are compared before and after. Each acquisition
runs under ``acquired`` -- ``sqlite3.connect`` is admitted only when the
acquisition module itself calls it with a ``mode=ro`` URI, no ``open`` of a
database file is admitted, the bytes of every main database and ``-wal`` are
compared before and after, and nothing else in the tree may change except
SQLite's own ``-shm`` and an empty ``-wal`` it creates.
"""

from __future__ import annotations

import ast
import builtins
import dataclasses
import hashlib
import io
import json
import os
import sqlite3
import subprocess
import sys
import threading
from contextlib import closing
from pathlib import Path

import pytest

from os_organism.Epoptis.database_reporting import acquisition as acq
from os_organism.Epoptis.database_reporting import inventory as inv
from os_organism.persistence import db_registry
from os_organism.persistence import state_root as sr

PACKAGE = Path(inv.__file__).resolve().parent
EPOPTIS = PACKAGE.parent
# Joined, not written out: the consumer-map generator reads a dotted literal as
# an import edge, and this module imports neither of them by these names.
PERSISTENCE = ".".join(("os_organism", "persistence"))
CONFIG = ".".join(("os_organism", "config"))
COMMIT = "0123456789abcdef0123456789abcdef01234567"


def _git_env() -> dict[str, str]:
    """The caller's environment without GIT_* redirections, for scratch repositories."""
    return {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}


def _git(cwd: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.autocrlf=false",
         "-c", "commit.gpgsign=false", *args],
        cwd=cwd, env=_git_env(), capture_output=True, text=True, check=True, timeout=60,
    )
    return done.stdout.strip()


def _junction(link: Path, target: Path) -> None:
    import _winapi

    _winapi.CreateJunction(str(target), str(link))


def _tree(root: Path) -> dict[str, tuple[int, int]]:
    """Every entry below ``root``: (size, mtime_ns), links not followed."""
    found = {}
    for current, dirs, files in os.walk(root):
        for name in dirs + files:
            path = Path(current, name)
            info = os.lstat(path)
            found[str(path.relative_to(root))] = (info.st_size, info.st_mtime_ns)
    return found


def _roles() -> list[str]:
    """What the registry declares -- the only source of what is expected."""
    return list(db_registry.DEFAULT_DB_REGISTRY)


def _store(directory: Path, name: str, content: bytes = b"store") -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_bytes(content)
    return path


class Instance:
    """A synthetic own instance: code root, state root and machine file."""

    def __init__(self, tmp_path: Path, code: Path, state: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.code, self.state, self.monkeypatch = code, state, monkeypatch
        self.machine = tmp_path / "local" / "machine-config" / "observer.local.json"
        self.machine.parent.mkdir(parents=True, exist_ok=True)
        monkeypatch.setattr(sr, "_code_root", lambda: code)
        self.point_state_root(state)

    def point_state_root(self, ambient: Path, own: Path | None = None) -> None:
        self.monkeypatch.setitem(sr._CACHE, None, ambient)
        self.monkeypatch.setitem(sr._CACHE, str(self.code.resolve() / "os_organism"), own or ambient)

    def bind(self, **roots: str | Path) -> None:
        self.machine.write_text(json.dumps({"roots": {k: str(v) for k, v in roots.items()}}), encoding="utf-8")

    def take(self, environment_id: str) -> inv.Inventory:
        return inv.take_inventory(environment_id, machine_config=self.machine)

    def subject(self, inventory: inv.Inventory, role: str) -> inv.Subject:
        (found,) = [s for s in inventory.subjects if s.role == role]
        return found


def observed(instance: Instance, environment_id: str) -> inv.Inventory:
    """``take`` under guards: no SQLite connection, no open of a database file, no change below the state root."""

    def no_connect(*args, **kwargs):
        raise AssertionError(f"sqlite3.connect{args}")

    real_open = io.open

    def guarded_open(file, *args, **kwargs):
        if isinstance(file, (str, os.PathLike)) and os.fspath(file).lower().endswith(inv.DATABASE_SUFFIXES):
            raise AssertionError(f"open({file!r})")
        return real_open(file, *args, **kwargs)

    before = _tree(instance.state)
    try:
        with pytest.MonkeyPatch.context() as guard:
            guard.setattr(sqlite3, "connect", no_connect)
            guard.setattr(builtins, "open", guarded_open)
            guard.setattr(io, "open", guarded_open)
            return instance.take(environment_id)
    finally:
        assert _tree(instance.state) == before


@pytest.fixture
def lane(tmp_path, monkeypatch):
    """A development checkout with the lane layout ``<lane>/os_organism/var/data/<role>/<role>.db``."""
    code = tmp_path / "lane"
    (code / "os_organism").mkdir(parents=True)
    _git(code, "init", "-q")
    (code / ".gitignore").write_text("os_organism/var/\n", encoding="utf-8")
    (code / "README.md").write_text("lane\n", encoding="utf-8")
    _git(code, "add", ".gitignore", "README.md")
    _git(code, "commit", "-q", "--no-verify", "-m", "init")
    state = code / "os_organism" / "var" / "data"
    for role in _roles():
        _store(state / role, db_registry.db_file_name(role))
    (state / "registry" / "snapshots").mkdir()
    _store(state / "registry", db_registry.db_file_name("registry") + "-wal", b"")
    (state / "log").mkdir()
    instance = Instance(tmp_path, code, state, monkeypatch)
    instance.bind(lane_1=code)
    return instance


def _manifest(tag: str) -> dict:
    digest = lambda c: "sha256:" + c * 64  # noqa: E731
    return {
        "schema_version": 1, "tag": tag, "commit": COMMIT, "source_digest": digest("a"),
        "tree_digest": digest("b"), "lock_digest": digest("c"), "python": "3.14.10", "uv_version": "0.9.0",
        "materializer_version": "1", "caddy": {"version": "2.8.4", "sha256": "d" * 64},
        "venv_digest": digest("e"), "rehearsal": False, "materialized_at": "2026-11-29T00:00:00Z",
    }


def _release(prod: Path, release_id: str) -> Path:
    root = prod / "releases" / release_id
    (root / "os_organism").mkdir(parents=True)
    (root / "release.json").write_text(json.dumps(_manifest(release_id)), encoding="utf-8")
    (root / "tools" / "release").mkdir(parents=True)
    (root / "tools" / "release" / "store-generations.v1").write_text("", encoding="utf-8")
    return root


def _generation(state: Path, release_id: str, *, record_state: str = "COMPLETE") -> Path:
    directory = state / "generations" / release_id
    directory.mkdir(parents=True)
    (directory / "generation.json").write_text(json.dumps({
        "kind": "gepetto.store-generation", "schema_version": 1, "release_id": release_id, "commit": COMMIT,
        "built_from": "base", "attempt_id": "20261129T000000Z-test-00000000", "state": record_state,
        "completed_at": "2026-11-29T00:00:00Z", "files": [],
    }), encoding="utf-8")
    for role in _roles():
        _store(directory / role, db_registry.db_file_name(role))
    return directory


@pytest.fixture
def production(tmp_path, monkeypatch):
    """The active release v9 of a ProdRoot, its marked state root and generation v9."""
    prod = tmp_path / "prod"
    code = _release(prod, "v9")
    assert not sr._inside_vcs_tree(code.resolve()), f"basetemp under a VCS tree: {tmp_path}"
    _junction(prod / "current", code)
    state = tmp_path / "state"
    state.mkdir()
    (state / sr.PRODUCTIVE_MARKER_NAME).write_text(
        json.dumps({"kind": "gepetto.productive-state-root", "schema_version": 1}), encoding="utf-8")
    _generation(state, "v9")
    (state / "generations" / "v8").mkdir()
    _store(state / "registry", db_registry.db_file_name("registry"))      # the base store, inactive
    instance = Instance(tmp_path, code, state, monkeypatch)
    instance.prod = prod
    instance.bind(production=prod / "current")
    return instance


class TestLaneLayout:
    def test_every_declared_store_is_named_without_opening_one(self, lane):
        result = observed(lane, "lane_1")

        binding = result.binding
        assert (binding.environment_id, binding.kind) == ("lane_1", inv.TargetKind.DEVELOPMENT)
        assert binding.source_root == lane.code.resolve()
        assert (binding.state_root, binding.active_store_root) == (lane.state, lane.state)
        assert (binding.release_id, binding.generation_id, binding.productive_marker) == (None, None, None)
        assert binding.source.commit == _git(lane.code, "rev-parse", "HEAD")
        assert binding.source.dirty is False

        assert [s.role for s in result.subjects] == _roles()
        for subject in result.subjects:
            spec = db_registry.DEFAULT_DB_REGISTRY[subject.role]
            assert subject.classification is inv.Classification.EXPECTED_PRESENT
            assert subject.canonical_path == spec.db_path
            assert (subject.owner, subject.engine) == (spec.schema_owner, inv.ENGINE_SQLITE)
            assert subject.physical.size == spec.db_path.stat().st_size
            assert subject.physical.file_id == os.lstat(spec.db_path).st_ino
            assert subject.declaration.db_role == spec.db_role
            assert subject.declaration.expected_version == db_registry.expected_version(spec)
            assert subject.applicability is (
                inv.Applicability.BOOT_GATED if spec.boot_gate else inv.Applicability.ON_DEMAND)
        assert result.deviations == ()
        reasons = {e.path.name: e.reason for e in result.exclusions}
        assert reasons["snapshots"] is inv.ExclusionReason.BASE_STORE_ADJUNCT
        assert reasons["registry.db-wal"] is inv.ExclusionReason.BASE_STORE_ADJUNCT
        assert reasons["log"] is inv.ExclusionReason.SUBDIRECTORY_NOT_SCANNED
        assert any(str(lane.state / "log") in limit for limit in result.coverage.limits)

    def test_a_development_tree_binds_its_exact_content(self, lane):
        clean = lane.take("lane_1").binding.source
        (lane.code / "README.md").write_text("edited\n", encoding="utf-8")
        edited = lane.take("lane_1").binding.source
        (lane.code / "new.txt").write_text("untracked\n", encoding="utf-8")
        added = lane.take("lane_1").binding.source

        assert clean.commit == edited.commit == added.commit
        assert (clean.dirty, edited.dirty, added.dirty) == (False, True, True)
        assert len({clean.content_digest, edited.content_digest, added.content_digest}) == 3

    def test_missing_unknown_and_undeclared_stores_are_told_apart(self, lane):
        (lane.state / "access" / "access.db").unlink()
        governance = lane.state / "governance" / "governance.db"
        governance.unlink()
        governance.mkdir()
        _store(lane.state / "registry", "stray.sqlite3")
        _store(lane.state, "top.db")
        _store(lane.state / "registry", "notes.txt")
        outside = lane.code / "outside"
        outside.mkdir()
        _store(outside, "hidden.db")
        _junction(lane.state / "assessment" / "linked.db", outside)

        result = observed(lane, "lane_1")

        assert lane.subject(result, "access").classification is inv.Classification.EXPECTED_MISSING
        assert lane.subject(result, "governance").classification is inv.Classification.UNKNOWN
        undeclared = {s.canonical_path.name: s.classification for s in result.subjects if s.role is None}
        assert undeclared == {
            "stray.sqlite3": inv.Classification.UNDECLARED,
            "top.db": inv.Classification.UNDECLARED,
            "linked.db": inv.Classification.UNKNOWN,
        }
        codes = {(d.code, d.paths[0].name) for d in result.deviations}
        assert codes == {
            (inv.DeviationCode.UNEXPECTED_TYPE, "governance.db"),
            (inv.DeviationCode.UNDECLARED_DATABASE, "stray.sqlite3"),
            (inv.DeviationCode.UNDECLARED_DATABASE, "top.db"),
            (inv.DeviationCode.REPARSE_POINT, "linked.db"),
        }
        assert all("hidden.db" not in str(s.canonical_path) for s in result.subjects)
        assert {e.path.name: e.reason for e in result.exclusions}["notes.txt"] is inv.ExclusionReason.NOT_A_DATABASE

    @pytest.mark.parametrize("second, conflict", [
        (("registry", "registry-copy.db"), None),
        (("access", "access.db"), inv.DeviationCode.ROLE_CONFLICT),
    ], ids=["alias-is-one-subject", "two-roles-one-file"])
    def test_one_physical_file_is_one_subject(self, lane, second, conflict):
        registry = lane.state / "registry" / "registry.db"
        other = lane.state / second[0] / second[1]
        other.unlink(missing_ok=True)
        os.link(registry, other)

        result = observed(lane, "lane_1")

        codes = {d.code for d in result.deviations}
        if conflict is None:
            assert lane.subject(result, "registry").aliases == (other,)
            assert len(result.subjects) == len(_roles())
            assert codes == {inv.DeviationCode.ALIAS}
        else:
            assert codes == {conflict}
            assert lane.subject(result, "access").physical.file_id == lane.subject(result, "registry").physical.file_id


def _alias_root(lane, tmp_path):
    _junction(tmp_path / "alias", lane.code)
    lane.bind(lane_1=tmp_path / "alias")


def _foreign_root(lane, tmp_path):
    (tmp_path / "other").mkdir()
    lane.bind(lane_1=tmp_path / "other")


def _foreign_state_root(lane, tmp_path):
    lane.point_state_root(tmp_path / "elsewhere", own=lane.state)


def _aliased_state_root(lane, tmp_path):
    _junction(tmp_path / "state-link", lane.state)
    lane.point_state_root(tmp_path / "state-link")


def _productive_state(lane, tmp_path):
    (lane.code / "os_organism" / "var" / sr.PRODUCTIVE_MARKER_NAME).write_text("{}", encoding="utf-8")


def _reparse_role_directory(lane, tmp_path):
    escaped = tmp_path / "escaped"
    _store(escaped, "governance.db")
    governance = lane.state / "governance"
    (governance / "governance.db").unlink()
    governance.rmdir()
    _junction(governance, escaped)


class TestMachineFile:
    """The Observer passes its own configuration file, whose ``roots`` may hold
    ``null`` for an environment not on this machine (BL-194 B1-4c)."""

    def test_a_null_root_is_an_absent_environment_not_a_refused_file(self, lane):
        lane.machine.write_text(json.dumps({"roots": {"production": None, "lane_1": str(lane.code),
                                                      "lane_2": None}}), encoding="utf-8")

        assert lane.take("lane_1").binding.environment_id == "lane_1"
        with pytest.raises(inv.InventoryRefused) as refused:
            lane.take("lane_2")
        assert refused.value.code is inv.RefusalCode.UNKNOWN_ENVIRONMENT

    @pytest.mark.parametrize("roots", [{}, {"lane_1": 7}, {"lane_1": ""}, {"": "D:\\x"}, ["lane_1"]])
    def test_anything_else_is_a_refused_machine_file(self, lane, roots):
        lane.machine.write_text(json.dumps({"roots": roots}), encoding="utf-8")

        with pytest.raises(inv.InventoryRefused) as refused:
            lane.take("lane_1")
        assert refused.value.code is inv.RefusalCode.MACHINE_CONFIG


class TestRefusals:
    """Each refusal comes before any directory of the state root is listed."""

    @pytest.mark.parametrize("arrange, environment_id, code", [
        (lambda lane, tmp: None, "lane_9", inv.RefusalCode.UNKNOWN_ENVIRONMENT),
        (_foreign_root, "lane_1", inv.RefusalCode.FOREIGN_ROOT),
        (_alias_root, "lane_1", inv.RefusalCode.ALIAS),
        (_foreign_state_root, "lane_1", inv.RefusalCode.FOREIGN_STATE_ROOT),
        (_aliased_state_root, "lane_1", inv.RefusalCode.ALIAS),
        (_productive_state, "lane_1", inv.RefusalCode.PRODUCTIVE_STATE),
        (_reparse_role_directory, "lane_1", inv.RefusalCode.REPARSE_ESCAPE),
    ], ids=["unknown-environment", "foreign-root", "aliased-root", "foreign-state-root",
            "aliased-state-root", "productive-state", "reparse-role-directory"])
    def test_refused_before_the_state_is_listed(self, lane, tmp_path, monkeypatch, arrange, environment_id, code):
        arrange(lane, tmp_path)
        listed = []
        real_scandir = os.scandir

        def recording_scandir(path="."):
            listed.append(os.fspath(path))
            return real_scandir(path)

        monkeypatch.setattr(os, "scandir", recording_scandir)
        with pytest.raises(inv.InventoryRefused) as refused:
            lane.take(environment_id)
        assert refused.value.code is code
        assert listed == []


class TestGenerationLayout:
    def test_production_binds_its_active_release_and_generation(self, production):
        result = observed(production, "production")

        binding = result.binding
        generation = production.state / "generations" / "v9"
        assert (binding.kind, binding.release_id, binding.generation_id) == (inv.TargetKind.PRODUCTION, "v9", "v9")
        # Bound through its `current` junction, it reports the resolved release
        # directory: the Observer compares this with its own launch resolution.
        assert binding.source_root == production.code.resolve() != production.prod / "current"
        assert (binding.state_root, binding.active_store_root) == (production.state, generation)
        assert binding.productive_marker == production.state / sr.PRODUCTIVE_MARKER_NAME
        assert (binding.source.kind, binding.source.tag, binding.source.commit) == ("release", "v9", COMMIT)
        assert binding.source.content_digest == _manifest("v9")["tree_digest"]

        assert [s.role for s in result.subjects] == _roles()
        for subject in result.subjects:
            assert subject.classification is inv.Classification.EXPECTED_PRESENT
            assert subject.canonical_path == generation / subject.role / db_registry.db_file_name(subject.role)
        reasons = {e.path: e.reason for e in result.exclusions}
        assert reasons[production.state / "registry"] is inv.ExclusionReason.INACTIVE_BASE_STORE
        assert reasons[production.state / "generations" / "v8"] is inv.ExclusionReason.INACTIVE_GENERATION
        assert reasons[generation / "generation.json"] is inv.ExclusionReason.GENERATION_RECORD
        assert result.deviations == ()

    @staticmethod
    def _frozen(production):
        record = production.prod / "release-ops" / "generation-frozen" / "v9.json"
        record.parent.mkdir(parents=True)
        record.write_text("{}", encoding="utf-8")

    @staticmethod
    def _inactive(production):
        _release(production.prod, "v10")
        (production.prod / "current").rmdir()
        _junction(production.prod / "current", production.prod / "releases" / "v10")
        production.bind(production=production.code)

    @staticmethod
    def _building(production):
        record = production.state / "generations" / "v9" / "generation.json"
        record.write_text(record.read_text(encoding="utf-8").replace('"COMPLETE"', '"BUILDING"'), encoding="utf-8")

    @pytest.mark.parametrize("arrange, code", [
        ("_frozen", inv.RefusalCode.GENERATION_FROZEN),
        ("_inactive", inv.RefusalCode.NOT_ACTIVE_RELEASE),
        ("_building", inv.RefusalCode.GENERATION_INCOMPLETE),
    ], ids=["frozen-generation", "inactive-release", "incomplete-generation"])
    def test_never_an_inactive_or_frozen_store(self, production, arrange, code):
        getattr(self, arrange)(production)
        with pytest.raises(inv.InventoryRefused) as refused:
            observed(production, "production")
        assert refused.value.code is code

    def test_a_complete_generation_missing_one_store_is_reported_per_store(self, production):
        missing = production.state / "generations" / "v9" / "access" / "access.db"
        missing.unlink()

        result = observed(production, "production")

        classes = {s.role: s.classification for s in result.subjects}
        assert classes.pop("access") is inv.Classification.EXPECTED_MISSING
        assert set(classes.values()) == {inv.Classification.EXPECTED_PRESENT}
        assert [(d.code, d.paths) for d in result.deviations] == [
            (inv.DeviationCode.GENERATION_STORE_MISSING, (missing,))]


def _imports(package: Path, *, skip: str | None = None) -> dict[str, set[str]]:
    """file -> absolute module names it imports (relative imports resolve to the package)."""
    found: dict[str, set[str]] = {}
    for path in sorted(package.rglob("*.py")):
        if skip is not None and skip in path.relative_to(package).parts:
            continue
        names: set[str] = set()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    names.add(f"<relative>.{node.module or ''}")
                else:
                    names.add(node.module or "")
        found[str(path.relative_to(package))] = names
    return found


class TestImportFence:
    """PL ruling 2026-11-29: persistence for database_reporting, nothing for dependency_reporting."""

    def test_database_reporting_imports_only_stdlib_itself_and_persistence(self):
        own = ".".join(("os_organism", "Epoptis", "database_reporting"))

        def allowed(name: str) -> bool:
            top = name.split(".")[0]
            return (top in sys.stdlib_module_names or name.startswith("<relative>")
                    or name == own or name.startswith(own + ".")
                    or name == PERSISTENCE or name.startswith(PERSISTENCE + "."))

        foreign = {f: sorted(n for n in names if not allowed(n))
                   for f, names in _imports(PACKAGE, skip="tests").items()}
        assert {f: n for f, n in foreign.items() if n} == {}

    def test_database_reporting_uses_no_private_persistence_name(self):
        """A private persistence module, name or attribute is no contract: only public names."""

        def private(dotted: str) -> bool:
            return any(part.startswith("_") for part in dotted.split("."))

        found = {}
        for path in sorted(PACKAGE.rglob("*.py")):
            if "tests" in path.relative_to(PACKAGE).parts:
                continue
            tree, bound, hits = ast.parse(path.read_text(encoding="utf-8")), set(), []
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and not node.level and (node.module or "").startswith(PERSISTENCE):
                    hits += [f"from {node.module} import {a.name}" for a in node.names
                             if private(node.module) or private(a.name)]
                    bound.update(a.asname or a.name for a in node.names)
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name.startswith(PERSISTENCE):
                            hits += [f"import {alias.name}"] * private(alias.name)
                            bound.add(alias.asname or alias.name.split(".")[0])
            hits += [f"{node.value.id}.{node.attr}" for node in ast.walk(tree)
                     if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                     and node.value.id in bound and node.attr.startswith("_")]
            if hits:
                found[path.name] = hits
        assert found == {}

    def test_dependency_reporting_imports_neither_persistence_nor_config(self):
        barred = (PERSISTENCE, CONFIG)
        hits = {f: sorted(n for n in names if n in barred or n.startswith(tuple(b + "." for b in barred)))
                for f, names in _imports(EPOPTIS / "dependency_reporting").items()}
        assert {f: n for f, n in hits.items() if n} == {}

    def test_an_unimportable_seam_is_a_failure_never_an_inventory(self, lane, monkeypatch):
        package = sys.modules[PERSISTENCE]
        for name in ("state_root", "db_registry", "store_generation"):
            monkeypatch.setitem(sys.modules, f"{PERSISTENCE}.{name}", None)
            monkeypatch.delattr(package, name, raising=False)
        with pytest.raises(inv.InventoryFailure):
            lane.take("lane_1")


# ==========================================================================
# Acquisition (BL-194 AP B1-2): strictly read-only, on synthetic SQLite files
# ==========================================================================

_SIDECARS = ("-wal", "-shm", "-journal")


def _sqlite(path: Path, *, mode: str = "wal") -> Path:
    """A real database at ``path`` (replacing whatever was there), closed."""
    path.unlink(missing_ok=True)
    with closing(sqlite3.connect(path, isolation_level=None)) as connection:
        connection.execute(f"PRAGMA journal_mode={mode}")
        connection.execute("CREATE TABLE t(x)")
        connection.execute("INSERT INTO t VALUES (1)")
    return path


def _bytes_of(path: Path | None) -> dict[str, str]:
    """sha256 of the main database and its -wal, when present and not empty."""
    found = {}
    if path is None:
        return found
    for candidate in (path, Path(str(path) + "-wal")):
        if candidate.is_file() and candidate.stat().st_size:
            found[candidate.name] = hashlib.sha256(candidate.read_bytes()).hexdigest()
    return found


def _rest(root: Path) -> dict[str, object]:
    """The tree but SQLite's own -shm and an empty -wal; directories by presence
    (creating a sidecar moves its directory's mtime)."""
    found: dict[str, object] = {}
    for current, dirs, files in os.walk(root):
        for name in dirs:
            found[str(Path(current, name).relative_to(root))] = "directory"
        for name in files:
            info = os.lstat(Path(current, name))
            if name.endswith("-shm") or (name.endswith("-wal") and info.st_size == 0):
                continue
            found[str(Path(current, name).relative_to(root))] = (info.st_size, info.st_mtime_ns)
    return found


def acquired(instance: Instance, inventory: inv.Inventory, role: str, reader=acq.snapshot_probe, *,
             writer_active: bool = False, readable: bool = True, **kwargs):
    """``acquire`` under the seam guards (module docstring).

    ``writer_active``: the test's own writer commits during the read, so the
    store's bytes legitimately change; only the rest of the tree is compared.
    ``readable``: False while the test itself holds the store exclusively.
    """
    real_connect, real_open = sqlite3.connect, io.open
    target = next((s.canonical_path for s in inventory.subjects if s.role == role), None)

    def seam_only(database, *args, **kw):
        caller = sys._getframe(1).f_globals.get("__name__")
        uri = os.fspath(database)
        if caller != acq.__name__ or not kw.get("uri") or not uri.endswith("?mode=ro"):
            raise AssertionError(f"sqlite3.connect({uri!r}) from {caller}")
        if "immutable" in uri or "nolock" in uri:
            raise AssertionError(uri)
        return real_connect(database, *args, **kw)

    def guarded_open(file, *args, **kw):
        if isinstance(file, (str, os.PathLike)) and os.fspath(file).lower().endswith(
                inv.DATABASE_SUFFIXES + _SIDECARS):
            raise AssertionError(f"open({file!r})")
        return real_open(file, *args, **kw)

    rest, content = _rest(instance.state), _bytes_of(target) if readable else None
    if writer_active:
        rest = {k: v for k, v in rest.items() if not Path(k).name.startswith(target.name)}
    try:
        with pytest.MonkeyPatch.context() as guard:
            guard.setattr(sqlite3, "connect", seam_only)
            guard.setattr(builtins, "open", guarded_open)
            guard.setattr(io, "open", guarded_open)
            return acq.acquire(inventory, role, reader, **kwargs)
    finally:
        after = _rest(instance.state)
        if writer_active:
            after = {k: v for k, v in after.items() if not Path(k).name.startswith(target.name)}
        elif readable:
            assert _bytes_of(target) == content
        assert after == rest


def _released(path: Path) -> bool:
    """A file Windows can rename is held open by no handle that denies it."""
    moved = path.with_name(path.name + ".moved")
    os.rename(path, moved)
    os.rename(moved, path)
    return True


_FOREVER = "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM r) SELECT count(*) FROM r"


@pytest.fixture
def wal_lane(lane):
    """The lane with a real WAL registry database (closed, no sidecars)."""
    lane.registry = _sqlite(lane.state / "registry" / "registry.db")
    return lane


def _inventory(instance: Instance) -> inv.Inventory:
    return observed(instance, "lane_1")


class TestAcquisition:
    def test_the_probe_reads_one_committed_snapshot_while_a_writer_commits(self, wal_lane):
        inventory = _inventory(wal_lane)
        with closing(sqlite3.connect(wal_lane.registry, isolation_level=None)) as writer:
            writer.execute("INSERT INTO t VALUES (2)")                 # a non-empty -wal exists

            def reader(connection):
                first = acq.snapshot_probe(connection)
                writer.execute("CREATE TABLE committed_meanwhile(y)")  # commits while the read is open
                return first, acq.snapshot_probe(connection)

            result = acquired(wal_lane, inventory, "registry", reader, writer_active=True)
            first, second = result.result
            assert first == second and first["snapshot_stable"] is True
            assert (first["journal_mode"], first["schema_objects"]) == ("wal", 1)
            after = acquired(wal_lane, inventory, "registry").result
            assert after["schema_objects"] == 2 and after["schema_version"] > first["schema_version"]
        assert 0 < result.duration_s < acq.TOTAL_DEADLINE_S
        assert result.identity.file_id == wal_lane.subject(inventory, "registry").physical.file_id
        assert _released(wal_lane.registry)

    def test_uncommitted_data_is_invisible(self, wal_lane):
        inventory = _inventory(wal_lane)
        with closing(sqlite3.connect(wal_lane.registry, isolation_level=None)) as writer:
            writer.execute("BEGIN IMMEDIATE")
            writer.execute("CREATE TABLE uncommitted(y)")
            try:
                assert acquired(wal_lane, inventory, "registry").result["schema_objects"] == 1
            finally:
                writer.execute("ROLLBACK")

    @pytest.mark.parametrize("statement, code", [
        *((s, acq.FailureCode.STATEMENT_REFUSED) for s in (
            "INSERT INTO t VALUES (9)", "CREATE TABLE u(y)", "PRAGMA user_version=5",
            "PRAGMA journal_mode=DELETE", "PRAGMA wal_checkpoint(TRUNCATE)", "PRAGMA query_only=OFF",
            "ATTACH DATABASE 'attached.db' AS other",
            # Only the listed pragmas, only in their read form.
            "PRAGMA integrity_check", "PRAGMA table_info(t)", "PRAGMA table_xinfo")),
        # SQLite itself refuses VACUUM inside the read transaction, before any authorizer.
        ("VACUUM", acq.FailureCode.READER_FAILED),
    ])
    def test_every_write_attempt_is_refused(self, wal_lane, tmp_path, monkeypatch, statement, code):
        monkeypatch.chdir(tmp_path)
        inventory = _inventory(wal_lane)
        with closing(sqlite3.connect(wal_lane.registry, isolation_level=None)) as writer:
            writer.execute("INSERT INTO t VALUES (2)")
            with pytest.raises(acq.AcquisitionFailed) as failed:
                acquired(wal_lane, inventory, "registry", lambda c: c.execute(statement).fetchall())
        assert failed.value.code is code
        assert not (tmp_path / "attached.db").exists()
        assert _released(wal_lane.registry)

    def test_a_missing_database_is_not_created(self, wal_lane):
        inventory = _inventory(wal_lane)
        wal_lane.registry.unlink()
        with pytest.raises(acq.AcquisitionFailed) as failed:
            acquired(wal_lane, inventory, "registry")
        assert failed.value.code is acq.FailureCode.MISSING
        assert not any(Path(str(wal_lane.registry) + s).exists() for s in ("",) + _SIDECARS)

    @pytest.mark.parametrize("shm, outcome", [
        ("absent", None),
        ("read-only", None),
        ("directory", acq.FailureCode.UNREADABLE),
    ])
    def test_missing_or_inaccessible_shm(self, wal_lane, shm, outcome):
        sidecar = Path(str(wal_lane.registry) + "-shm")
        if shm == "read-only":
            sidecar.write_bytes(b"")
            sidecar.chmod(0o444)
        elif shm == "directory":
            sidecar.mkdir()
        inventory = _inventory(wal_lane)
        try:
            if outcome is None:
                assert acquired(wal_lane, inventory, "registry").result["journal_mode"] == "wal"
            else:
                with pytest.raises(acq.AcquisitionFailed) as failed:
                    acquired(wal_lane, inventory, "registry")
                assert failed.value.code is outcome
        finally:
            if shm == "read-only":
                sidecar.chmod(0o666)
        assert _released(wal_lane.registry)

    @pytest.mark.parametrize("fault", ["held-exclusively", "not-a-database"])
    def test_an_inaccessible_database_is_unreadable(self, wal_lane, fault):
        if fault == "not-a-database":
            wal_lane.registry.unlink()
            _store(wal_lane.registry.parent, "registry.db", b"not a database " * 64)
        inventory = _inventory(wal_lane)
        handle = None
        if fault == "held-exclusively":
            import _winapi

            handle = _winapi.CreateFile(str(wal_lane.registry), 0x80000000, 0, 0, 3, 0, 0)  # read, no sharing
        try:
            with pytest.raises(acq.AcquisitionFailed) as failed:
                acquired(wal_lane, inventory, "registry", readable=handle is None)
        finally:
            if handle is not None:
                _winapi.CloseHandle(handle)
        assert failed.value.code is acq.FailureCode.UNREADABLE

    def test_an_identity_change_before_the_open_or_after_the_close_discards_the_facts(self, wal_lane, monkeypatch):
        inventory = _inventory(wal_lane)
        replacement = _sqlite(wal_lane.state / "registry" / "replacement.sqlite")
        os.replace(replacement, wal_lane.registry)
        with pytest.raises(acq.AcquisitionFailed) as before:
            acquired(wal_lane, inventory, "registry")
        assert before.value.code is acq.FailureCode.IDENTITY_CHANGED

        inventory = _inventory(wal_lane)
        real, calls = acq._identity, []

        def second_differs(path, **kwargs):
            seen = real(path, **kwargs)
            calls.append(seen)
            return seen if len(calls) == 1 else dataclasses.replace(seen, file_id=seen.file_id + 1)

        monkeypatch.setattr(acq, "_identity", second_differs)
        with pytest.raises(acq.AcquisitionFailed) as after:
            acquired(wal_lane, inventory, "registry")
        assert after.value.code is acq.FailureCode.IDENTITY_CHANGED and len(calls) == 2

    def test_a_deadline_interrupts_and_releases_the_handle(self, wal_lane):
        inventory = _inventory(wal_lane)
        bounds = acq.Bounds(query_deadline_s=0.2)
        with pytest.raises(acq.AcquisitionFailed) as failed:
            acquired(wal_lane, inventory, "registry", lambda c: c.execute(_FOREVER).fetchone(), bounds=bounds)
        assert failed.value.code is acq.FailureCode.DEADLINE_EXCEEDED
        assert 0.2 <= failed.value.duration_s < acq.TOTAL_DEADLINE_S
        assert _released(wal_lane.registry)

    def test_a_locked_database_is_busy_within_the_busy_bound(self, wal_lane):
        _sqlite(wal_lane.registry, mode="delete")
        inventory = _inventory(wal_lane)
        with closing(sqlite3.connect(wal_lane.registry, isolation_level=None)) as writer:
            writer.execute("BEGIN EXCLUSIVE")
            writer.execute("INSERT INTO t VALUES (2)")
            try:
                with pytest.raises(acq.AcquisitionFailed) as failed:
                    acquired(wal_lane, inventory, "registry")
            finally:
                writer.execute("ROLLBACK")
        assert failed.value.code is acq.FailureCode.BUSY
        assert failed.value.duration_s < acq.TOTAL_DEADLINE_S

    @pytest.mark.parametrize("when", ["before-the-open", "during-the-read"])
    def test_cancellation_stops_and_releases(self, wal_lane, when):
        inventory = _inventory(wal_lane)
        cancel = threading.Event()
        if when == "before-the-open":
            cancel.set()
        timer = threading.Timer(0.1, cancel.set)
        timer.start()
        try:
            with pytest.raises(acq.AcquisitionFailed) as failed:
                acquired(wal_lane, inventory, "registry", lambda c: c.execute(_FOREVER).fetchone(), cancel=cancel)
        finally:
            timer.cancel()
        assert failed.value.code is acq.FailureCode.CANCELLED
        # Cancelled before the open means no open at all: no duration was measured.
        assert (failed.value.duration_s is None) is (when == "before-the-open")
        assert _released(wal_lane.registry)

    def test_only_an_issued_inventorys_present_subject_is_acquirable(self, wal_lane):
        inventory = _inventory(wal_lane)
        forged = dataclasses.replace(inventory)
        (wal_lane.state / "access" / "access.db").unlink()
        missing = _inventory(wal_lane)
        for target, role in ((forged, "registry"), (inventory, "no-such-role"), (missing, "access")):
            with pytest.raises(acq.AcquisitionFailed) as failed:
                acquired(wal_lane, target, role)
            assert failed.value.code is acq.FailureCode.NOT_ACQUIRABLE
        with pytest.raises(ValueError):
            acq.acquire(inventory, "registry", acq.snapshot_probe, bounds=acq.Bounds(total_deadline_s=60))

    @pytest.mark.parametrize("reader", [
        # Rows fetched one by one into a nested result: the bound stops the fetch, not the deadline.
        lambda c: {"rows": [{"n": row[0]} for row in c.execute(_ENDLESS)]},
        lambda c: c.execute("SELECT zeroblob(70000)").fetchone(),           # one row, too many bytes
        lambda c: _swallowing(c),                                            # the reader catches the stop
        lambda c: "x" * (acq.MAX_RESULT_BYTES + 1),                          # nothing fetched, result too large
    ], ids=["rows", "bytes", "swallowed", "result"])
    def test_the_bounds_stop_the_extraction(self, wal_lane, reader):
        inventory = _inventory(wal_lane)
        with pytest.raises(acq.AcquisitionFailed) as failed:
            acquired(wal_lane, inventory, "registry", reader)
        assert failed.value.code is acq.FailureCode.RESULT_TOO_LARGE
        assert failed.value.duration_s < acq.QUERY_DEADLINE_S
        assert _released(wal_lane.registry)

    @pytest.mark.parametrize("statement, code", [
        *((s, acq.FailureCode.STATEMENT_REFUSED) for s in (
            "COMMIT", "END", "ROLLBACK", "SAVEPOINT s", "RELEASE s", "<commit()>")),
        # SQLite itself refuses a nested BEGIN, before any authorizer.
        ("BEGIN", acq.FailureCode.READER_FAILED),
    ])
    def test_a_reader_cannot_end_or_restart_the_transaction(self, wal_lane, statement, code):
        inventory = _inventory(wal_lane)

        def reader(connection):
            if statement == "<commit()>":           # past the read connection, at the sqlite3 API
                connection._connection.commit()
            else:
                connection.execute(statement).fetchall()
            return "read on"

        with pytest.raises(acq.AcquisitionFailed) as failed:
            acquired(wal_lane, inventory, "registry", reader)
        assert failed.value.code is code
        assert not hasattr(acq.ReadConnection, "commit")

    def test_a_reader_returning_outside_the_transaction_discards_the_facts(self, wal_lane):
        inventory = _inventory(wal_lane)

        def reader(connection):                     # even past the authorizer
            connection._connection.set_authorizer(None)
            connection.execute("COMMIT")
            return "read on"

        with pytest.raises(acq.AcquisitionFailed) as failed:
            acquired(wal_lane, inventory, "registry", reader)
        assert failed.value.code is acq.FailureCode.TRANSACTION_LOST

    @pytest.mark.parametrize("when, arrange", [
        ("before-the-open", "_frozen"), ("before-the-open", "_inactive"), ("before-the-open", "_building"),
        ("before-the-open", "_redeclared"),
        ("during-the-read", "_frozen"), ("during-the-read", "_inactive"),
    ])
    def test_a_binding_change_discards_the_facts(self, production, when, arrange):
        """File identity unchanged: only the re-applied binding checks see it."""
        _sqlite(production.state / "generations" / "v9" / "registry" / "registry.db")
        inventory = observed(production, "production")

        def change():
            if arrange == "_redeclared":     # every check passes, but the registry now declares another file
                resolve, build = db_registry._SPEC_SOURCES["registry"]
                moved = lambda path: dataclasses.replace(build(path), db_path=path.with_name("moved.db"))  # noqa: E731
                production.monkeypatch.setitem(db_registry._SPEC_SOURCES, "registry", (resolve, moved))
                production.monkeypatch.setattr(db_registry, "_SPEC_CACHE", {})
            else:
                getattr(TestGenerationLayout, arrange)(production)
        if when == "before-the-open":
            change()

        def reader(connection):
            if when == "during-the-read":
                change()
            return acq.snapshot_probe(connection)

        with pytest.raises(acq.AcquisitionFailed) as failed:
            acquired(production, inventory, "registry", reader)
        assert failed.value.code is acq.FailureCode.BINDING_CHANGED
        # Before the open means no open at all: no duration was measured.
        assert (failed.value.duration_s is None) is (when == "before-the-open")

    def test_a_refused_recheck_names_the_stores_it_concerns(self, production):
        """Only a store's declared path changed: that store; any other change: every store (``None``)."""
        inventory = observed(production, "production")
        resolve, build = db_registry._SPEC_SOURCES["registry"]
        moved = lambda path: dataclasses.replace(build(path), db_path=path.with_name("moved.db"))  # noqa: E731
        production.monkeypatch.setitem(db_registry._SPEC_SOURCES, "registry", (resolve, moved))
        production.monkeypatch.setattr(db_registry, "_SPEC_CACHE", {})
        with pytest.raises(inv.InventoryRefused) as refused:
            inv.verify_binding(inventory)
        assert (refused.value.code, refused.value.roles) == (inv.RefusalCode.BINDING_CHANGED, frozenset({"registry"}))
        TestGenerationLayout._frozen(production)
        with pytest.raises(inv.InventoryRefused) as refused:
            inv.verify_binding(inventory)
        assert refused.value.roles is None

    def test_the_binding_recheck_passes_on_an_unchanged_target(self, production):
        inventory = observed(production, "production")
        assert inv.verify_binding(inventory) is None
        with pytest.raises(inv.InventoryRefused) as refused:
            inv.verify_binding(dataclasses.replace(inventory))
        assert refused.value.code is inv.RefusalCode.BINDING_CHANGED


_ENDLESS = "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM r) SELECT n FROM r"


def _swallowing(connection):
    try:
        connection.execute(_ENDLESS).fetchall()
    except acq.AcquisitionFailed:
        pass
    return "nothing to see"
