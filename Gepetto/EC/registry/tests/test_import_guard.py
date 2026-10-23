"""Import-guard tests for EC Registry RuntimeLifecycleStore.

Verify that:
    - Gepetto/MK/** does not import RuntimeLifecycleStore (Cross-DB discipline).
    - Gepetto/EC/file_service/** does not import RuntimeLifecycleStore
      (S1 has no lifecycle write/read responsibility).

Method: static AST scan.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

# Repo root: tests/ -> registry/ -> EC/ -> Gepetto/ -> repo root.
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent
_MK_ROOT = _REPO_ROOT / "Gepetto" / "MK"
_S1_ROOT = _REPO_ROOT / "Gepetto" / "EC" / "file_service"

_FORBIDDEN_MODULE = "Gepetto.EC.registry.runtime_lifecycle_store"
_FORBIDDEN_PARENT = "Gepetto.EC.registry"
_FORBIDDEN_SUBMODULE_NAME = "runtime_lifecycle_store"


# Helpers


def _iter_python_files(root: Path) -> list[Path]:
    """Return every .py file under root recursively, skipping __pycache__."""
    return sorted(
        p for p in root.rglob("*.py")
        if "__pycache__" not in p.parts
    )


def _find_forbidden_imports(py_file: Path) -> list[str]:
    """Return human-readable descriptions of forbidden imports.

    Three AST shapes covered:
        import Gepetto.EC.registry.runtime_lifecycle_store [as X]
        from Gepetto.EC.registry.runtime_lifecycle_store import X
        from Gepetto.EC.registry import runtime_lifecycle_store
    """
    source = py_file.read_text(encoding="utf-8")
    try:
        tree = ast.parse(source, filename=str(py_file))
    except SyntaxError as e:
        raise SyntaxError(
            f"Cannot parse {py_file} for import-guard scan: {e}"
        ) from e

    offenders: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == _FORBIDDEN_MODULE:
                    offenders.append(
                        f"line {node.lineno}: import {alias.name}"
                    )
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            for alias in node.names:
                if module == _FORBIDDEN_MODULE:
                    offenders.append(
                        f"line {node.lineno}: from {module} "
                        f"import {alias.name}"
                    )
                elif (
                    module == _FORBIDDEN_PARENT
                    and alias.name == _FORBIDDEN_SUBMODULE_NAME
                ):
                    offenders.append(
                        f"line {node.lineno}: from {module} "
                        f"import {alias.name}"
                    )
    return offenders


# Guards


class TestMKDoesNotImportRuntimeLifecycleStore:
    """Neither Gepetto/MK/** (cross-DB discipline) nor Gepetto/EC/file_service/**
    (S1 has no lifecycle responsibility) may import RuntimeLifecycleStore.
    Lifecycle is EC Registry's domain."""

    @pytest.mark.parametrize("root", [_MK_ROOT, _S1_ROOT], ids=["MK", "S1"])
    def test_no_file_imports_lifecycle_store(self, root):
        files = _iter_python_files(root)
        # An absent or empty tree would let the guard pass vacuously.
        assert root.is_dir() and files, (
            f"No .py files under {root}; if the layout changed, update the guard test."
        )
        violations = [
            f"{py_file.relative_to(_REPO_ROOT)}: {offender}"
            for py_file in files
            for offender in _find_forbidden_imports(py_file)
        ]
        assert not violations, (
            f"Forbidden RuntimeLifecycleStore import(s) under {root.relative_to(_REPO_ROOT)}. "
            "Offenders:\n" + "\n".join(f"  {v}" for v in violations)
        )
