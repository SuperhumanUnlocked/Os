"""Import-guard tests for MK governance.

What this guard enforces:
    - ``os_organism.EC.router`` (any submodule) MUST NOT import
      ``GovernanceTooling`` from ``os_organism.MK.governance.tooling``,
      and MUST NOT import the tooling module itself.
    - S2 is the runtime-lifecycle owner; trust and boundary writes
      flow through S1/Ops endpoints, never through S2.

What this guard does NOT enforce:
    - S1 (``os_organism.EC.file_service``) may freely import
      ``GovernanceTooling`` — that is the legitimate ops-endpoint
      surface.
    - M² (``os_organism.M2``) is unrestricted by this test.
    - Read-only access via ``MKStore`` is unrestricted everywhere.
    - Cross-DB write isolation for ``RuntimeLifecycleStore`` is a
      separate concern, guarded elsewhere.

Method:
    Static AST scan, no module imports. We walk the source tree
    under ``os_organism/EC/router/`` and parse every ``.py`` file with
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

# Repo root: tests/ -> governance/ -> MK/ -> os_organism/ -> repo root.
# Five parent hops from this test file land on the actual repo root.
# (cli.py uses three parent hops from the governance/ module, which is
# two levels shallower than this test file.)
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent
_ROUTER_ROOT = _REPO_ROOT / "os_organism" / "EC" / "router"

# Forbidden module path. Sub-attribute imports
# (``from os_organism.MK.governance.tooling import GovernanceTooling``) and
# the bare module import (``import os_organism.MK.governance.tooling``) are
# both forbidden — the test below covers both ``ast.Import`` and
# ``ast.ImportFrom`` shapes.
_FORBIDDEN_MODULE = "os_organism.MK.governance.tooling"


def _iter_router_python_files() -> list[Path]:
    """Every .py under router/ recursively; skips __pycache__; absolute paths so failures name the offending file."""
    return sorted(
        p for p in _ROUTER_ROOT.rglob("*.py")
        if "__pycache__" not in p.parts
    )


def _find_forbidden_imports(py_file: Path) -> list[str]:
    """Return human-readable descriptions of forbidden imports in ``py_file``.

    Each returned string identifies one offending import statement with
    its line number. An empty list means the file is clean.

    AST node shapes covered:
        ``import os_organism.MK.governance.tooling [as X]``
            → ``Import(names=[alias(name="os_organism.MK.governance.tooling")])``
        ``from os_organism.MK.governance.tooling import GovernanceTooling [as X]``
            → ``ImportFrom(module="os_organism.MK.governance.tooling",
                           names=[alias(name="GovernanceTooling")])``
        ``from os_organism.MK.governance import tooling``
            → ``ImportFrom(module="os_organism.MK.governance",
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
                # Shape 3: from os_organism.MK.governance import tooling
                elif (
                    module == "os_organism.MK.governance"
                    and alias.name == "tooling"
                ):
                    offenders.append(
                        f"line {node.lineno}: from {module} "
                        f"import {alias.name}"
                    )
    return offenders


class TestRouterDoesNotImportGovernanceTooling:
    """``os_organism/EC/router/**`` may not import GovernanceTooling.

    S2 is not the actor that writes trust/boundary state. Workspace-Root
    is set via S1/Ops endpoints, not via the runtime router. This test
    mechanically enforces that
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
            "os_organism/EC/router/. S2 must not write trust/boundary "
            "state — that flows through S1/Ops endpoints. Offenders:\n"
            + "\n".join(f"  {v}" for v in violations)
        )


@pytest.mark.tier_b
class TestGuardSelfCheck:
    """Verify the AST scanner correctly identifies forbidden patterns.

    Without this self-check, a regression in ``_find_forbidden_imports``
    that always returns ``[]`` would let the main guard pass vacuously.
    These tests synthesise the three forbidden import shapes into
    temp files and confirm each is caught.
    """

    @pytest.mark.parametrize("source,expected", [
        # each violation is reported individually, not coalesced
        ("from os_organism.MK.governance.tooling import GovernanceTooling\n"
         "from os_organism.MK.governance.tooling import _AUTHZ_FLAGS\n", 2),
        # the module object exposes the same surface as the class
        ("import os_organism.MK.governance.tooling\n"
         "from os_organism.MK.governance import tooling\n", 2),
        # read-only MKStore / models and unrelated imports are permitted
        ("import os\n"
         "from pathlib import Path\n"
         "from os_organism.persistence._db import connect_read\n"
         "from os_organism.MK.governance.store import MKStore\n"
         "from os_organism.MK.governance.models import Client\n"
         "x = 1\n", 0),
        # a syntax error is surfaced, not silently treated as clean
        ("def oops(\n", SyntaxError),
    ], ids=["from-import", "module-import", "allowed", "syntax-error"])
    def test_scanner_finds_each_forbidden_shape(self, tmp_path, source, expected):
        f = tmp_path / "victim.py"
        f.write_text(source, encoding="utf-8")
        if expected is SyntaxError:
            with pytest.raises(SyntaxError, match="Cannot parse"):
                _find_forbidden_imports(f)
        else:
            assert len(_find_forbidden_imports(f)) == expected
