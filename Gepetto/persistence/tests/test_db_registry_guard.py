# ---
# Header_Standard: "V1.4"
# Title: "DB Registry Seam Guard"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Persistence"
# FilePath: "Gepetto/persistence/tests/test_db_registry_guard.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: "AST guard: no production code imports the persistence CLI (only __main__), and no test imports the registry seam symbols from cli (they live in db_registry)."
# DocID: "a1b2c3d4e5f67890123456789abc0011"
# Visibility: "Visible"
# Calls: ["Gepetto.Persistence"]
# DependsOn: ["Gepetto.Persistence"]
# ---
"""AST guards keeping the cli/db_registry seam clean.

1. Production code must not import ``Gepetto.persistence.cli`` in any form
   (the sole allowed importer is ``Gepetto/persistence/__main__.py``): the CLI
   is a leaf, never a library.
2. Tests must not import the registry seam symbols (``DbSpec``,
   ``DEFAULT_DB_REGISTRY``, ``expected_version``, ``make_auto_snapshot_hook``,
   …) FROM ``cli`` — those live in ``db_registry`` now. Importing ``main`` /
   ``cmd_*`` from cli stays allowed.
"""
from __future__ import annotations

import ast
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]
_GEPETTO = _REPO_ROOT / "Gepetto"

_CLI_MODULE = "Gepetto.persistence.cli"
_PERSISTENCE_PKG = "Gepetto.persistence"
_SEAM_SYMBOLS = frozenset({
    "DbSpec",
    "DEFAULT_DB_REGISTRY",
    "_DEFAULT_DB_REGISTRY",
    "expected_version",
    "_expected_version",
    "make_auto_snapshot_hook",
})
# ".venv": the uv worlds nested in the tree (EC/device_agents, and since BL-147
# AP-1b E3/assessment) hold third-party sources, which are not Gepetto code.
_EXCLUDED_PARTS = frozenset({"venv", ".venv", "Z_Archiv", "Spark", "__pycache__"})

# The one production module allowed to import the CLI (it IS the CLI entry).
_ALLOWED_CLI_IMPORTER = _GEPETTO / "persistence" / "__main__.py"


def _iter_py_files() -> list[Path]:
    return [
        p for p in _GEPETTO.rglob("*.py")
        if not (_EXCLUDED_PARTS & set(p.parts))
    ]


def _is_test_file(path: Path) -> bool:
    return "tests" in path.parts


def _abs_module(path: Path, node: ast.ImportFrom) -> str | None:
    """Resolve an ImportFrom's module to an absolute dotted path.

    Absolute imports (level 0) return ``node.module`` verbatim; relative
    imports are resolved against the file's containing package so
    ``from . import cli`` / ``from .cli import X`` are caught too.
    """
    if node.level == 0:
        return node.module
    rel = path.resolve().relative_to(_REPO_ROOT)
    # parts of the dotted module path for this file (drop the ``.py``)
    file_parts = list(rel.with_suffix("").parts)
    base = file_parts[:-node.level]  # containing package, walked up per level
    if node.module:
        base = base + node.module.split(".")
    return ".".join(base) if base else None


def _imports_cli(path: Path, tree: ast.AST) -> bool:
    """True iff this file imports the persistence CLI in any form."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(alias.name == _CLI_MODULE for alias in node.names):
                return True
        elif isinstance(node, ast.ImportFrom):
            mod = _abs_module(path, node)
            if mod == _CLI_MODULE:
                return True
            # ``from Gepetto.persistence import cli``
            if mod == _PERSISTENCE_PKG and any(
                alias.name == "cli" for alias in node.names
            ):
                return True
    return False


def _seam_symbols_from_cli(path: Path, tree: ast.AST) -> set[str]:
    """Seam symbols this file imports directly FROM the cli module."""
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and _abs_module(path, node) == _CLI_MODULE:
            found |= {a.name for a in node.names} & _SEAM_SYMBOLS
    return found


def test_no_production_code_imports_the_cli() -> None:
    """Production (non-test) code must not import the CLI; only __main__ may."""
    offenders: list[str] = []
    allowed = _ALLOWED_CLI_IMPORTER.resolve()
    for path in _iter_py_files():
        if _is_test_file(path):
            continue
        if path.resolve() == allowed:
            continue
        src = path.read_text(encoding="utf-8")
        tree = ast.parse(src, filename=str(path))
        if _imports_cli(path, tree):
            offenders.append(str(path.relative_to(_REPO_ROOT)))
        # Narrow text scan for the dynamic-import escape hatch.
        if 'import_module("Gepetto.persistence.cli")' in src or \
           "import_module('Gepetto.persistence.cli')" in src:
            offenders.append(f"{path.relative_to(_REPO_ROOT)} (importlib)")
    assert not offenders, (
        "Production code must not import Gepetto.persistence.cli "
        f"(only persistence/__main__.py may). Offenders: {offenders}"
    )


def test_no_test_imports_registry_seam_from_cli() -> None:
    """Tests must import the registry seam from db_registry, not from cli."""
    offenders: list[str] = []
    for path in _iter_py_files():
        if not _is_test_file(path):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        leaked = _seam_symbols_from_cli(path, tree)
        if leaked:
            offenders.append(f"{path.relative_to(_REPO_ROOT)}: {sorted(leaked)}")
    assert not offenders, (
        "Tests must import the registry seam symbols from "
        "Gepetto.persistence.db_registry, not from cli. Offenders: " + str(offenders)
    )
