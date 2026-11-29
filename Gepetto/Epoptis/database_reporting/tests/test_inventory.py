"""The database inventory on synthetic trees: what it names, what it refuses.

Every tree is built under ``tmp_path``; the persistence seam is pointed at it
through ``state_root._code_root`` and the memoized state-root resolution
(``state_root._CACHE``), so no test resolves the real configuration, the
real state root or a lane's ``var/data``. Each inventory runs under guards
that fail on a ``sqlite3`` connection or on an ``open`` of a database file,
and the state tree's names, sizes and modification times are compared
before and after: the inventory opens no database and writes nothing.
"""

from __future__ import annotations

import ast
import builtins
import io
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from Gepetto.Epoptis.database_reporting import inventory as inv
from Gepetto.persistence import db_registry
from Gepetto.persistence import state_root as sr

PACKAGE = Path(inv.__file__).resolve().parent
EPOPTIS = PACKAGE.parent
# Joined, not written out: the consumer-map generator reads a dotted literal as
# an import edge, and this module imports neither of them by these names.
PERSISTENCE = ".".join(("Gepetto", "persistence"))
CONFIG = ".".join(("Gepetto", "config"))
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
        self.monkeypatch.setitem(sr._CACHE, str(self.code.resolve() / "Gepetto"), own or ambient)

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
    """A development checkout with the lane layout ``<lane>/Gepetto/var/data/<role>/<role>.db``."""
    code = tmp_path / "lane"
    (code / "Gepetto").mkdir(parents=True)
    _git(code, "init", "-q")
    (code / ".gitignore").write_text("Gepetto/var/\n", encoding="utf-8")
    (code / "README.md").write_text("lane\n", encoding="utf-8")
    _git(code, "add", ".gitignore", "README.md")
    _git(code, "commit", "-q", "--no-verify", "-m", "init")
    state = code / "Gepetto" / "var" / "data"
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
    (root / "Gepetto").mkdir(parents=True)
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
    (lane.code / "Gepetto" / "var" / sr.PRODUCTIVE_MARKER_NAME).write_text("{}", encoding="utf-8")


def _reparse_role_directory(lane, tmp_path):
    escaped = tmp_path / "escaped"
    _store(escaped, "governance.db")
    governance = lane.state / "governance"
    (governance / "governance.db").unlink()
    governance.rmdir()
    _junction(governance, escaped)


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
        own = ".".join(("Gepetto", "Epoptis", "database_reporting"))

        def allowed(name: str) -> bool:
            top = name.split(".")[0]
            return (top in sys.stdlib_module_names or name.startswith("<relative>")
                    or name == own or name.startswith(own + ".")
                    or name == PERSISTENCE or name.startswith(PERSISTENCE + "."))

        foreign = {f: sorted(n for n in names if not allowed(n))
                   for f, names in _imports(PACKAGE, skip="tests").items()}
        assert {f: n for f, n in foreign.items() if n} == {}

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
