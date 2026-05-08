# ---
# Header_Standard: "V1.4"
# Title: "EC Registry Import-Guard Tests (BL-051 AP-2)"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry.Tests"
# FilePath: "Gepetto/EC/registry/tests/test_import_guard.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Mechanical architecture verification: Gepetto/MK/** and Gepetto/EC/file_service/**
#   must never import RuntimeLifecycleStore. Lifecycle is owned by EC Registry
#   (S2 consumer at AP-7); MK and S1 have no lifecycle write/read responsibility.
# DocID: "17c8d9e0f1234567890123456701bcde"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "pip:pytest@8.3.3"
# ---

"""Import-guard tests for EC Registry RuntimeLifecycleStore (BL-051 AP-2).

Concept v0.8.4 §2.5 + §AP-2:

    "EC Registry (Profile + Lifecycle): Import-Guard-Test stellt sicher,
    dass Gepetto/MK/** RuntimeLifecycleStore nicht importiert (Cross-DB-
    Disziplin) und dass Gepetto/EC/file_service/** RuntimeLifecycleStore
    nicht importiert (S1 hat dort nichts zu suchen)."

Method: static AST scan. Pattern mirrors
Gepetto/MK/governance/tests/test_import_guard.py introduced in AP-1.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

# Repo root: tests/ -> registry/ -> EC/ -> Gepetto/ -> D:\Lab.
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent
_MK_ROOT = _REPO_ROOT / "Gepetto" / "MK"
_S1_ROOT = _REPO_ROOT / "Gepetto" / "EC" / "file_service"

_FORBIDDEN_MODULE = "Gepetto.EC.registry.runtime_lifecycle_store"
_FORBIDDEN_PARENT = "Gepetto.EC.registry"
_FORBIDDEN_SUBMODULE_NAME = "runtime_lifecycle_store"


# ==========================================================================
# Helpers
# ==========================================================================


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


# ==========================================================================
# MK guard
# ==========================================================================


class TestMKDoesNotImportRuntimeLifecycleStore:
    """Gepetto/MK/** must not import RuntimeLifecycleStore (Cross-DB)."""

    def test_mk_directory_exists(self):
        assert _MK_ROOT.is_dir(), (
            f"MK source tree expected at {_MK_ROOT}; "
            f"if the layout changed, update the guard test."
        )

    def test_mk_tree_has_python_files(self):
        files = _iter_python_files(_MK_ROOT)
        assert len(files) > 0, (
            f"No .py files found under {_MK_ROOT}; "
            f"the guard would pass vacuously."
        )

    def test_no_mk_file_imports_lifecycle_store(self):
        violations: list[str] = []
        for py_file in _iter_python_files(_MK_ROOT):
            offenders = _find_forbidden_imports(py_file)
            for offender in offenders:
                rel = py_file.relative_to(_REPO_ROOT)
                violations.append(f"{rel}: {offender}")

        assert not violations, (
            "Forbidden RuntimeLifecycleStore import(s) under "
            "Gepetto/MK/. Lifecycle is EC Registry's domain; MK must "
            "not write or read lifecycle state. Offenders:\n"
            + "\n".join(f"  {v}" for v in violations)
        )


# ==========================================================================
# S1 guard
# ==========================================================================


class TestS1DoesNotImportRuntimeLifecycleStore:
    """Gepetto/EC/file_service/** must not import RuntimeLifecycleStore."""

    def test_s1_directory_exists(self):
        assert _S1_ROOT.is_dir(), (
            f"S1 source tree expected at {_S1_ROOT}; "
            f"if the layout changed, update the guard test."
        )

    def test_s1_tree_has_python_files(self):
        files = _iter_python_files(_S1_ROOT)
        assert len(files) > 0, (
            f"No .py files found under {_S1_ROOT}; "
            f"the guard would pass vacuously."
        )

    def test_no_s1_file_imports_lifecycle_store(self):
        violations: list[str] = []
        for py_file in _iter_python_files(_S1_ROOT):
            offenders = _find_forbidden_imports(py_file)
            for offender in offenders:
                rel = py_file.relative_to(_REPO_ROOT)
                violations.append(f"{rel}: {offender}")

        assert not violations, (
            "Forbidden RuntimeLifecycleStore import(s) under "
            "Gepetto/EC/file_service/. S1 has no lifecycle "
            "responsibility. Offenders:\n"
            + "\n".join(f"  {v}" for v in violations)
        )


# ==========================================================================
# Self-check
# ==========================================================================


class TestGuardSelfCheck:
    """Verify the AST scanner identifies forbidden patterns.

    Without this, a regression in _find_forbidden_imports that always
    returns [] would let the main guards pass vacuously.
    """

    def test_detects_from_import_attribute(self, tmp_path):
        f = tmp_path / "victim.py"
        f.write_text(
            "from Gepetto.EC.registry.runtime_lifecycle_store "
            "import RuntimeLifecycleStore\n",
            encoding="utf-8",
        )
        offenders = _find_forbidden_imports(f)
        assert len(offenders) == 1
        assert "RuntimeLifecycleStore" in offenders[0]

    def test_detects_bare_module_import(self, tmp_path):
        f = tmp_path / "victim.py"
        f.write_text(
            "import Gepetto.EC.registry.runtime_lifecycle_store\n",
            encoding="utf-8",
        )
        offenders = _find_forbidden_imports(f)
        assert len(offenders) == 1
        assert "runtime_lifecycle_store" in offenders[0]

    def test_detects_submodule_via_parent_package(self, tmp_path):
        f = tmp_path / "victim.py"
        f.write_text(
            "from Gepetto.EC.registry import runtime_lifecycle_store\n",
            encoding="utf-8",
        )
        offenders = _find_forbidden_imports(f)
        assert len(offenders) == 1
        assert "runtime_lifecycle_store" in offenders[0]

    def test_allows_registry_store_import(self, tmp_path):
        """RegistryStore import is permitted everywhere."""
        f = tmp_path / "ok.py"
        f.write_text(
            "from Gepetto.EC.registry.store import RegistryStore\n",
            encoding="utf-8",
        )
        assert _find_forbidden_imports(f) == []

    def test_allows_models_import(self, tmp_path):
        """RuntimeInstance dataclass is read-only data, freely importable."""
        f = tmp_path / "ok.py"
        f.write_text(
            "from Gepetto.EC.registry.models import RuntimeInstance\n",
            encoding="utf-8",
        )
        assert _find_forbidden_imports(f) == []

    def test_allows_unrelated_imports(self, tmp_path):
        f = tmp_path / "ok.py"
        f.write_text(
            "import os\n"
            "from pathlib import Path\n",
            encoding="utf-8",
        )
        assert _find_forbidden_imports(f) == []

    def test_clean_file_returns_empty_list(self, tmp_path):
        f = tmp_path / "clean.py"
        f.write_text("x = 1\n", encoding="utf-8")
        assert _find_forbidden_imports(f) == []

    def test_syntax_error_re_raises(self, tmp_path):
        f = tmp_path / "broken.py"
        f.write_text("def oops(\n", encoding="utf-8")
        with pytest.raises(SyntaxError, match="Cannot parse"):
            _find_forbidden_imports(f)
