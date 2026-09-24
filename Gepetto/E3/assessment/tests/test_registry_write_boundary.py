# ---
# Header_Standard: "V1.4"
# Title: "Assessment Registry Write Boundary"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.Assessment.Tests"
# FilePath: "Gepetto/E3/assessment/tests/test_registry_write_boundary.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Concept P4: Assessment never writes the EC Registry. No module of this
#   package may import a Registry write surface or call one of the Registry's
#   own declared raw writers. Package-wide and source-scanned, so it holds for
#   code nobody has written yet.
# DocID: "assessment-registry-write-boundary-001"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "pip:pytest"
# ---

"""The one profile authority, held as a property of the whole package.

These two scans lived in `test_ec_bridge.py` and are the reason
that file could be deleted without losing anything: they were never about the
bridge. The bridge had a third, narrower scan of its own module — that one went
with it, because a file that does not exist cannot import anything.

WHY IT IS A SOURCE SCAN rather than a behavioural test. The property is "no
such code exists", and no amount of exercising the code that DOES exist can
establish it. A reviewer noticing an import is not a guarantee either; this is.

WHY IT READS THE REGISTRY'S OWN LIST. `RAW_WRITE_METHODS` is published by
`EC.registry.store`, so a writer added there later is picked up here without
anybody remembering to copy it across. A transcribed list would agree on the
day it was written and drift silently afterwards — which is the failure mode
this whole BL has been repairing elsewhere.

The durable Assessment -> EC transfer is BL-157 and targets the Registry
`intake` command, which is a CLI contract and not an import: this boundary is
what it will have to keep.
"""

from __future__ import annotations

import ast
import pathlib

ASSESSMENT_PACKAGE = pathlib.Path(__file__).resolve().parents[1]

#: The two objects that can write the Registry. Naming the CLASSES rather than
#: the module keeps the scan honest about aliased imports.
WRITE_SURFACE_CLASSES = frozenset({"RegistryTooling", "RuntimeLifecycleStore"})


def _names_called(tree: ast.AST) -> set[str]:
    called: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute):
                called.add(func.attr)
            elif isinstance(func, ast.Name):
                called.add(func.id)
    return called


def _imported_names(tree: ast.AST) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            names.add(node.module or "")
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
    return names


def _production_modules() -> list[pathlib.Path]:
    return [
        path for path in sorted(ASSESSMENT_PACKAGE.rglob("*.py"))
        if "tests" not in path.parts
        # BL-147 AP-1b: the package now holds its own dependency world's venv;
        # third-party sources there are not Assessment modules.
        and ".venv" not in path.parts
    ]


def test_no_assessment_module_calls_a_raw_registry_write():
    """The Registry publishes its raw writers; this reads that list as SSOT.

    A writer added to `RAW_WRITE_METHODS` later is picked up here automatically,
    which is the point of reading the Registry's own list rather than copying it.
    """
    from Gepetto.EC.registry.store import RAW_WRITE_METHODS

    offenders: list[str] = []
    for path in _production_modules():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        hits = _names_called(tree) & set(RAW_WRITE_METHODS)
        if hits:
            offenders.append(f"{path.name}: {sorted(hits)}")
    assert offenders == [], f"assessment reaches a raw registry writer: {offenders}"


def test_no_assessment_module_imports_a_registry_write_surface():
    for path in _production_modules():
        imported = _imported_names(ast.parse(path.read_text(encoding="utf-8")))
        assert not imported & WRITE_SURFACE_CLASSES, path.name


def test_the_scan_sees_the_package_it_claims_to_cover():
    """Non-vacuity, in both directions.

    An `rglob` that matched nothing would make both scans above pass while
    proving nothing at all — and after AP-5 deleted two files from this
    package, "the scan still finds modules" is exactly the thing worth
    asserting rather than assuming.
    """
    modules = {path.name for path in _production_modules()}
    assert len(modules) >= 5, sorted(modules)
    assert "records.py" in modules
    assert "qualification_store.py" in modules
    # The retired bridge, gone rather than merely unreferenced.
    assert "ec_bridge.py" not in modules
    # And no test module leaked into the production scan: a test may import a
    # write surface to assert something about it, which would read as an
    # offender if the filter ever stopped working.
    assert all("tests" not in path.parts for path in _production_modules())


def test_the_scanners_would_notice_an_offender():
    """Non-vacuity of the two detectors themselves."""
    calling = ast.parse("store.add_instance(row)")
    importing = ast.parse("from Gepetto.EC.registry.tooling import RegistryTooling")
    assert "add_instance" in _names_called(calling)
    assert _imported_names(importing) & WRITE_SURFACE_CLASSES
    # And a module that does neither is not flagged.
    assert not (_names_called(ast.parse("json.dumps(x)")) & {"add_instance"})
