"""BL-147 AP-1b, design §5.1: the Assessment world, observed from inside it.

These tests only mean something under `os_organism/E3/assessment/.venv`, which is
exactly where the Test Center runs them (`pytest_assessment`). `os_organism` itself
arrives through PYTHONPATH -- it is installed in neither world -- so the one
thing that may resolve outside this venv is the lane's own source tree.

Tests marked `tier_b` protect shape/format only; T1/T2 plans deselect them, so they run only at T3 or in a manual run.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

LANE_ROOT = Path(__file__).resolve().parents[4]
WORLD_VENV_PARTS = ("os_organism", "E3", "assessment", ".venv")
PREFIX = Path(sys.prefix).resolve()


def _bound_root() -> Path | None:
    """The product root whose assessment venv runs this process, or None.

    The world interpreter is bound, not located: `<X>\\.venv\\...\\python` maps to
    `<X>\\os_organism\\E3\\assessment\\.venv\\...\\python`, and a lane without its own
    venv runs the canonical root's. So the root venv this world must stay apart
    from is the one beside the running world venv, whichever worktree holds the
    tests.
    """
    tail = tuple(part.lower() for part in PREFIX.parts[-len(WORLD_VENV_PARTS):])
    if tail != tuple(part.lower() for part in WORLD_VENV_PARTS):
        return None
    return PREFIX.parents[len(WORLD_VENV_PARTS) - 1]


BOUND_ROOT = _bound_root()
# The lane's own root venv is forbidden too, even where the binding is elsewhere.
ROOT_VENVS = tuple(
    {LANE_ROOT / ".venv"} | ({BOUND_ROOT / ".venv"} if BOUND_ROOT is not None else set())
)

# What the Assessment code imports at top level or on its first real call.
ENTRY_MODULES = (
    "os_organism.E3.assessment",
    "os_organism.E3.assessment.inspect_adapter",
    "os_organism.E3.assessment.catalog_engine",
    "os_organism.E3.assessment.method_v2_summary",
)


def _within(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
    except ValueError:
        return False
    return True


def test_this_is_the_assessment_venv():
    assert BOUND_ROOT is not None, sys.prefix
    assert (BOUND_ROOT / "os_organism" / "__init__.py").is_file(), sys.prefix
    assert not any(_within(PREFIX, venv) for venv in ROOT_VENVS), sys.prefix


def test_the_root_venv_is_not_on_the_path():
    offenders = [
        entry for entry in sys.path
        if entry and any(_within(Path(entry), venv) for venv in ROOT_VENVS)
    ]
    assert offenders == []


def test_nothing_is_imported_from_the_root_venv():
    """Every loaded module -- third-party packages and the lane source tree alike --
    must come from this world's venv, the base interpreter or the lane's own
    source (PYTHONPATH). The one forbidden origin is the root venv."""
    for name in ENTRY_MODULES:
        importlib.import_module(name)
    leaked = sorted(
        (name, module.__file__)
        for name, module in list(sys.modules.items())
        if getattr(module, "__file__", None)
        and any(_within(Path(module.__file__), venv) for venv in ROOT_VENVS)
    )
    assert leaked == [], leaked[:10]


def test_the_assessment_packages_resolve_inside_this_world():
    for name in ("inspect_ai", "inspect_evals", "fastapi", "pydantic"):
        module = importlib.import_module(name)
        assert _within(Path(module.__file__), Path(sys.prefix)), (name, module.__file__)


def test_the_worker_and_the_productive_entry_judge_module_origin_alike(monkeypatch, tmp_path):
    """BL-168 AP-4: the spawn worker's check (`execution`) and the productive entry's
    (`provenance_snapshot`) are one rule over the same modules."""
    from types import SimpleNamespace

    from os_organism.E3.assessment import execution, provenance_snapshot
    assert execution._unbound_modules(LANE_ROOT) == provenance_snapshot.foreign_modules(LANE_ROOT) == []
    monkeypatch.setitem(sys.modules, "os_organism.injected", SimpleNamespace(__file__=str(tmp_path / "x.py")))
    monkeypatch.setitem(sys.modules, "os_organism.nowhere", SimpleNamespace())
    expected = [f"os_organism.injected: {tmp_path / 'x.py'}", "os_organism.nowhere: no file location"]
    assert execution._unbound_modules(LANE_ROOT) == provenance_snapshot.foreign_modules(LANE_ROOT) == expected
    outside = execution._unbound_modules(tmp_path)
    assert outside == provenance_snapshot.foreign_modules(tmp_path) and len(outside) > len(expected)
