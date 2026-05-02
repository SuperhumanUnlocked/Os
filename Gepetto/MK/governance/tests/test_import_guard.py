# ---
# Header_Standard: "V1.4"
# Title: "MK Governance Import-Guard Tests (BL-051 AP-1)"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.Tests"
# FilePath: "Gepetto/MK/governance/tests/test_import_guard.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Mechanical architecture verification: Gepetto/EC/router/** must
#   never import GovernanceTooling. S2 is not the actor that writes
#   trust/boundary state — those come from S1/Ops endpoints. The guard
#   replaces a missing class-level boundary (Concept v0.8.3 v0.8.2-Patch:
#   GovernanceTooling stays one class for now; Import-Guard provides
#   equivalent mechanical isolation).
# DocID: "bca6510a100000000000000000000000"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "pip:pytest@8.3.3"
# ---

"""Import-guard tests for MK governance (BL-051 AP-1).

Concept v0.8.3 §2.5 + §4 AP-1 (v0.8.2-Patch):

    "MK Governance Trust + Boundary: Schreibzugriff bleibt in der
    bestehenden GovernanceTooling. Schutz gegen falsche Konsumenten
    erfolgt nicht über Klassen-Trennung, sondern über Import-Guard-Test:
    Gepetto/EC/router/** darf GovernanceTooling nicht importieren."

What this guard enforces:
    - ``Gepetto.EC.router`` (any submodule) MUST NOT import
      ``GovernanceTooling`` from ``Gepetto.MK.governance.tooling``,
      and MUST NOT import the tooling module itself.
    - S2 is the runtime-lifecycle owner; trust and boundary writes
      flow through S1/Ops endpoints, never through S2.

What this guard does NOT enforce:
    - S1 (``Gepetto.EC.file_service``) may freely import
      ``GovernanceTooling`` — that is the legitimate ops-endpoint
      surface, established since BL-046 Slice 1.
    - M² (``Gepetto.M2``) is unrestricted by this test.
    - Read-only access via ``MKStore`` is unrestricted everywhere.
    - Cross-DB write isolation for ``RuntimeLifecycleStore`` is
      a separate guard, introduced in AP-2.

Method:
    Static AST scan, no module imports. We walk the source tree
    under ``Gepetto/EC/router/`` and parse every ``.py`` file with
    ``ast.parse``, then inspect ``Import`` and ``ImportFrom`` nodes.
    No runtime behaviour, no test fixtures, no DB. Failure = a single
    forbidden import-statement somewhere under the router tree.

Why static AST and not import-time hooks:
    - Hooks would only catch what actually executes; conditional
      imports inside functions (``if False: import GovernanceTooling``)
      would slip past.
    - AST scan is deterministic, reads every line, and runs in
      milliseconds.
    - The guard is documented in the test file rather than in the
      `tooling.py` module itself, so the architectural intent is
      visible to whoever next edits the router code.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

# Repo root: tests/ -> governance/ -> MK/ -> Gepetto/ -> D:\Lab.
# Five parent hops from this test file land on the actual repo root.
# (cli.py uses three parent hops from the governance/ module, which is
# two levels shallower than this test file.)
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent
_ROUTER_ROOT = _REPO_ROOT / "Gepetto" / "EC" / "router"

# Forbidden module path. Sub-attribute imports
# (``from Gepetto.MK.governance.tooling import GovernanceTooling``) and
# the bare module import (``import Gepetto.MK.governance.tooling``) are
# both forbidden — the test below covers both ``ast.Import`` and
# ``ast.ImportFrom`` shapes.
_FORBIDDEN_MODULE = "Gepetto.MK.governance.tooling"


# ==========================================================================
# Helpers
# ==========================================================================


def _iter_router_python_files() -> list[Path]:
    """Return every ``.py`` file under ``Gepetto/EC/router/`` recursively.

    Skips ``__pycache__`` directories. Returns absolute paths so test
    failure messages name the offending file precisely.
    """
    return sorted(
        p for p in _ROUTER_ROOT.rglob("*.py")
        if "__pycache__" not in p.parts
    )


def _find_forbidden_imports(py_file: Path) -> list[str]:
    """Return human-readable descriptions of forbidden imports in ``py_file``.

    Each returned string identifies one offending import statement with
    its line number. An empty list means the file is clean.

    AST node shapes covered:
        ``import Gepetto.MK.governance.tooling [as X]``
            → ``Import(names=[alias(name="Gepetto.MK.governance.tooling")])``
        ``from Gepetto.MK.governance.tooling import GovernanceTooling [as X]``
            → ``ImportFrom(module="Gepetto.MK.governance.tooling",
                           names=[alias(name="GovernanceTooling")])``
        ``from Gepetto.MK.governance import tooling``
            → ``ImportFrom(module="Gepetto.MK.governance",
                           names=[alias(name="tooling")])``

    The third shape would also expose the forbidden surface (the
    submodule object); it is matched by checking whether
    ``module.name`` (joined) equals the forbidden path.
    """
    source = py_file.read_text(encoding="utf-8")
    try:
        tree = ast.parse(source, filename=str(py_file))
    except SyntaxError as e:
        # A syntax error in the router tree is a separate problem; do
        # not let the guard test mask it. Re-raise with file context.
        raise SyntaxError(
            f"Cannot parse {py_file} for import-guard scan: {e}"
        ) from e

    offenders: list[str] = []
    for node in ast.walk(tree):
        # Shape 1: ``import a.b.c [as X]``
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == _FORBIDDEN_MODULE:
                    offenders.append(
                        f"line {node.lineno}: import {alias.name}"
                    )
        # Shape 2 + 3: ``from <module> import <name>``
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            for alias in node.names:
                # Shape 2: from X.Y.tooling import GovernanceTooling
                if module == _FORBIDDEN_MODULE:
                    offenders.append(
                        f"line {node.lineno}: from {module} "
                        f"import {alias.name}"
                    )
                # Shape 3: from Gepetto.MK.governance import tooling
                elif (
                    module == "Gepetto.MK.governance"
                    and alias.name == "tooling"
                ):
                    offenders.append(
                        f"line {node.lineno}: from {module} "
                        f"import {alias.name}"
                    )
    return offenders


# ==========================================================================
# TestRouterDoesNotImportGovernanceTooling
# ==========================================================================


class TestRouterDoesNotImportGovernanceTooling:
    """``Gepetto/EC/router/**`` may not import GovernanceTooling.

    Concept v0.8.3 §2.5 + §4 AP-1: S2 is not the actor that writes
    trust/boundary state. Workspace-Root is set via S1/Ops endpoints,
    not via the runtime router. This test mechanically enforces that
    architectural decision by scanning the source.
    """

    def test_router_directory_exists(self):
        """Sanity: the directory we are scanning is real.

        If the router tree is renamed or moved, this guard would
        silently report zero violations on an empty file list — that
        would be a false negative. Fail loudly instead.
        """
        assert _ROUTER_ROOT.is_dir(), (
            f"Router source tree expected at {_ROUTER_ROOT}; "
            f"if the layout changed, update the guard test."
        )

    def test_router_tree_has_python_files(self):
        """Sanity: scanning a non-empty file list.

        Same false-negative concern as the directory check.
        """
        files = _iter_router_python_files()
        assert len(files) > 0, (
            f"No .py files found under {_ROUTER_ROOT}; "
            f"the guard would pass vacuously."
        )

    def test_no_router_file_imports_governance_tooling(self):
        """The actual guard: no offending import anywhere in the router tree.

        On failure, the assertion message lists every file + line that
        violates, so the operator sees the full surface of the problem
        in one test run instead of a one-by-one whack-a-mole.
        """
        violations: list[str] = []
        for py_file in _iter_router_python_files():
            offenders = _find_forbidden_imports(py_file)
            for offender in offenders:
                rel = py_file.relative_to(_REPO_ROOT)
                violations.append(f"{rel}: {offender}")

        assert not violations, (
            "Forbidden GovernanceTooling import(s) under "
            "Gepetto/EC/router/. S2 must not write trust/boundary "
            "state — that flows through S1/Ops endpoints. Offenders:\n"
            + "\n".join(f"  {v}" for v in violations)
        )


# ==========================================================================
# TestGuardSelfCheck
# ==========================================================================


class TestGuardSelfCheck:
    """Verify the AST scanner correctly identifies forbidden patterns.

    Without this self-check, a regression in ``_find_forbidden_imports``
    that always returns ``[]`` would let the main guard pass vacuously.
    These tests synthesise the three forbidden import shapes into
    temp files and confirm each is caught.
    """

    def test_detects_from_import_attribute(self, tmp_path):
        """``from <module> import GovernanceTooling`` is caught."""
        f = tmp_path / "victim.py"
        f.write_text(
            "from Gepetto.MK.governance.tooling import GovernanceTooling\n",
            encoding="utf-8",
        )
        offenders = _find_forbidden_imports(f)
        assert len(offenders) == 1
        assert "GovernanceTooling" in offenders[0]

    def test_detects_bare_module_import(self, tmp_path):
        """``import Gepetto.MK.governance.tooling`` is caught."""
        f = tmp_path / "victim.py"
        f.write_text(
            "import Gepetto.MK.governance.tooling\n", encoding="utf-8"
        )
        offenders = _find_forbidden_imports(f)
        assert len(offenders) == 1
        assert "tooling" in offenders[0]

    def test_detects_submodule_via_parent_package(self, tmp_path):
        """``from Gepetto.MK.governance import tooling`` is caught.

        This shape exposes the same forbidden surface — the imported
        ``tooling`` name is a module object, from which
        ``GovernanceTooling`` is reachable.
        """
        f = tmp_path / "victim.py"
        f.write_text(
            "from Gepetto.MK.governance import tooling\n",
            encoding="utf-8",
        )
        offenders = _find_forbidden_imports(f)
        assert len(offenders) == 1
        assert "tooling" in offenders[0]

    def test_allows_mkstore_import(self, tmp_path):
        """Read-only access via MKStore is permitted everywhere."""
        f = tmp_path / "ok.py"
        f.write_text(
            "from Gepetto.MK.governance.store import MKStore\n",
            encoding="utf-8",
        )
        assert _find_forbidden_imports(f) == []

    def test_allows_models_import(self, tmp_path):
        """``Client`` dataclass is read-only data, freely importable."""
        f = tmp_path / "ok.py"
        f.write_text(
            "from Gepetto.MK.governance.models import Client\n",
            encoding="utf-8",
        )
        assert _find_forbidden_imports(f) == []

    def test_allows_unrelated_imports(self, tmp_path):
        """Stdlib and unrelated project imports are unaffected."""
        f = tmp_path / "ok.py"
        f.write_text(
            "import os\n"
            "from pathlib import Path\n"
            "from Gepetto.persistence._db import connect_read\n",
            encoding="utf-8",
        )
        assert _find_forbidden_imports(f) == []

    def test_detects_multiple_offenders_in_one_file(self, tmp_path):
        """Each violation is reported individually, not coalesced."""
        f = tmp_path / "victim.py"
        f.write_text(
            "from Gepetto.MK.governance.tooling import GovernanceTooling\n"
            "from Gepetto.MK.governance.tooling import POLICY_ROLES\n",
            encoding="utf-8",
        )
        offenders = _find_forbidden_imports(f)
        assert len(offenders) == 2

    def test_clean_file_returns_empty_list(self, tmp_path):
        """A file with no forbidden imports returns an empty list."""
        f = tmp_path / "clean.py"
        f.write_text("x = 1\n", encoding="utf-8")
        assert _find_forbidden_imports(f) == []

    def test_syntax_error_re_raises(self, tmp_path):
        """Syntax errors are surfaced, not silently treated as clean."""
        f = tmp_path / "broken.py"
        f.write_text("def oops(\n", encoding="utf-8")  # incomplete
        with pytest.raises(SyntaxError, match="Cannot parse"):
            _find_forbidden_imports(f)
