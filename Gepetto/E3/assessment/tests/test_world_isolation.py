"""BL-147 AP-1b, design §5.1: the Assessment world, observed from inside it.

These tests only mean something under `Gepetto/E3/assessment/.venv`, which is
exactly where the Test Center runs them (`pytest_assessment`). `Gepetto` itself
arrives through PYTHONPATH -- it is installed in neither world -- so the one
thing that may resolve outside this venv is the lane's own source tree.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

LANE_ROOT = Path(__file__).resolve().parents[4]
WORLD_VENV = LANE_ROOT / "Gepetto" / "E3" / "assessment" / ".venv"
ROOT_VENV = LANE_ROOT / ".venv"

# What the Assessment code imports at top level or on its first real call.
ENTRY_MODULES = (
    "Gepetto.E3.assessment",
    "Gepetto.E3.assessment.inspect_adapter",
    "Gepetto.E3.assessment.catalog_engine",
    "Gepetto.E3.assessment.method_v2_summary",
)


def _within(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
    except ValueError:
        return False
    return True


def test_this_is_the_assessment_venv():
    assert _within(Path(sys.prefix), WORLD_VENV), sys.prefix
    assert not _within(Path(sys.prefix), ROOT_VENV), sys.prefix


def test_the_root_venv_is_not_on_the_path():
    offenders = [entry for entry in sys.path if entry and _within(Path(entry), ROOT_VENV)]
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
        if getattr(module, "__file__", None) and _within(Path(module.__file__), ROOT_VENV)
    )
    assert leaked == [], leaked[:10]


def test_the_assessment_packages_resolve_inside_this_world():
    for name in ("inspect_ai", "inspect_evals", "fastapi", "pydantic"):
        module = importlib.import_module(name)
        assert _within(Path(module.__file__), Path(sys.prefix)), (name, module.__file__)


def test_the_lane_root_stays_rootdir(request):
    """No `[tool.pytest.ini_options]` in this world's pyproject: the root
    `pytest.ini` keeps rootdir at the lane root, so node ids stay lane-relative."""
    assert Path(request.config.rootpath).resolve() == LANE_ROOT.resolve()
    assert request.node.nodeid.startswith("Gepetto/E3/assessment/tests/")
