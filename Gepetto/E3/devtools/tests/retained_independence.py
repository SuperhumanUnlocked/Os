"""Collection exclusion and import tripwire for the retained product test boundary."""
from __future__ import annotations

import importlib.abc
import json
import sys
from pathlib import Path

TEST_ROOT = Path(__file__).resolve().parent
REPO_ROOT = TEST_ROOT.parents[3]
RETAINED_FILES = frozenset(
    [path.name for path in TEST_ROOT.glob("test_release_*.py")]
    + ["test_dep_surface.py", "test_eol_policy.py", "test_import_boundaries.py"]
)
_PRODUCT_SUPPORT = {"__init__.py", "conftest.py", "release_fixtures.py",
                    "product_fixtures.py", "retained_independence.py"}
_HELPERS = {"dep_surface", "provenance", "env_guard"}
_ATTEMPTS = []


def _move_module(name):
    if name == "Gepetto.E3.quality" or name.startswith("Gepetto.E3.quality."):
        return True
    if name == "Gepetto.E3.tests" or name.startswith("Gepetto.E3.tests."):
        return True
    base = "Gepetto.E3.devtools."
    if name.startswith(base) and name[len(base):].split(".")[0] in _HELPERS:
        return True
    base += "tests."
    if name.startswith(base):
        file = name[len(base):].split(".")[0] + ".py"
        return file not in RETAINED_FILES | _PRODUCT_SUPPORT
    return False


class _NoMoveImports(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if _move_module(fullname):
            _ATTEMPTS.append(fullname)
            raise ModuleNotFoundError("Retained product test imported MOVE module: " + fullname)
        return None


def pytest_addoption(parser):
    group = parser.getgroup("retained-product-independence")
    group.addoption("--retained-move-excluded", action="store_true")
    group.addoption("--retained-nodeids")


def pytest_configure(config):
    loaded = sorted(name for name in sys.modules if _move_module(name))
    assert not loaded, "MOVE module loaded before independence guard: " + repr(loaded)
    config._retained_import_guard = _NoMoveImports()
    sys.meta_path.insert(0, config._retained_import_guard)


def pytest_ignore_collect(collection_path, config):
    if not config.getoption("--retained-move-excluded"):
        return None
    path = collection_path.resolve()
    for tree in (REPO_ROOT / "Gepetto/E3/quality", REPO_ROOT / "Gepetto/E3/tests"):
        if path == tree or tree in path.parents:
            return True
    if path.parent == TEST_ROOT and path.suffix == ".py":
        return path.name not in RETAINED_FILES | _PRODUCT_SUPPORT
    if path.parent == TEST_ROOT.parent and path.stem in _HELPERS:
        return True
    return None


def pytest_collection_finish(session):
    ids = [item.nodeid for item in session.items]
    assert len(ids) == len(set(ids)), "Duplicate retained node identity"
    assert all(item.path.name in RETAINED_FILES for item in session.items)
    assert len(ids) == 221, f"Retained ownership count changed: {len(ids)} != 221"
    output = session.config.getoption("--retained-nodeids")
    if output:
        path = Path(output).resolve()
        scratch = TEST_ROOT / ".wo3a-scratch"
        assert scratch in path.parents, "Node-list evidence must stay in owned scratch"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(sorted(ids), indent=2) + "\n", encoding="utf-8", newline="\n")


def pytest_sessionfinish(session, exitstatus):
    assert not _ATTEMPTS, "MOVE import attempted: " + repr(_ATTEMPTS)
    loaded = sorted(name for name in sys.modules if _move_module(name))
    assert not loaded, "MOVE module escaped import guard: " + repr(loaded)


def pytest_unconfigure(config):
    guard = getattr(config, "_retained_import_guard", None)
    if guard in sys.meta_path:
        sys.meta_path.remove(guard)
