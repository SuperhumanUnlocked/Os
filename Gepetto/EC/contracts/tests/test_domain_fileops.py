# ---
# Header_Standard: "V1.4"
# Title: "File-Access Domain Constraint Tests"
# DocType: "Test"
# CodeType: "Tests"
# System: "Gepetto"
# Component: "Gepetto.EC.Contracts.Tests.DomainFileOps"
# FilePath: "Gepetto/EC/contracts/tests/test_domain_fileops.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Emerging"
# Status: "Active"
# Summary: >
#   Guards for the relocated file_access input constraints: the five values are
#   unchanged from their pre-relocation literals, every facet name referenced
#   resolves in facet_model, PATHS_LEN is the sole facet-unmapped constraint,
#   and the D5 import direction holds -- the whole contracts package imports
#   nothing from file_service, and the domain module imports no Gepetto module
#   at all. Static AST walk, so it cannot be defeated by a lazy import.
# DocID: "bl122-test-domain-fileops-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.Contracts.Domains.FileOps"
#   - "Gepetto.EC.Contracts.FacetModel"
# DependsOn:
#   - "pip:pytest"
# ---

"""Value fidelity, facet association, and D5 import-direction for the domain."""

from __future__ import annotations

import ast
import pathlib

import pytest

from Gepetto.EC.contracts import capability_manifest, facet_model
from Gepetto.EC.contracts.domains import fileops

CONTRACTS_DIR = pathlib.Path(facet_model.__file__).parent

# The literals as they stood in file_service/bounds.py:35-39 BEFORE the
# relocation. Restated here independently so the move cannot have altered a
# value without this test failing.
PRE_RELOCATION_VALUES = {
    "MAX_DEPTH": (0, 10),
    "MAX_RESULTS": (1, 100),
    "CONTEXT_LINES": (0, 10),
    "PATHS_LEN": (1, 50),
    "LINES": (1, 500),
}


# Value fidelity


def test_declared_values_match_the_pre_relocation_literals() -> None:
    for name, expected in PRE_RELOCATION_VALUES.items():
        assert fileops.constraint(name).as_range == expected


def test_reexport_surface_matches_the_declarations() -> None:
    """The module-level tuples are derived, not re-typed literals."""
    for name, expected in PRE_RELOCATION_VALUES.items():
        assert getattr(fileops, name) == expected
        assert getattr(fileops, name) == fileops.constraint(name).as_range


def test_bounds_reexports_resolve_identical_values() -> None:
    """Every existing bounds.py consumer sees exactly the declared value."""
    from Gepetto.EC.file_service import bounds

    for name, expected in PRE_RELOCATION_VALUES.items():
        assert getattr(bounds, name) == expected
        assert getattr(bounds, name) is getattr(fileops, name)


def test_domain_declares_exactly_the_five_input_constraints() -> None:
    assert set(fileops.CONSTRAINT_NAMES) == set(PRE_RELOCATION_VALUES)


# Facet association (the facet_model agreement, bound in tests by design)


def test_every_referenced_facet_name_resolves_in_the_meta_model() -> None:
    for name in fileops.facet_names():
        assert facet_model.facet(name).name == name


def test_paths_len_is_the_sole_facet_unmapped_constraint() -> None:
    """v1.1 has no array-length facet; PATHS_LEN bounds a list length.

    When AP-3 adds `array_length_bounds`, map PATHS_LEN onto it and this
    test must be updated deliberately -- that is the point of asserting it.
    """
    assert [c.name for c in fileops.unmapped_constraints()] == ["PATHS_LEN"]
    assert fileops.constraint("PATHS_LEN").subject == fileops.COLLECTION_LENGTH
    assert "array_length_bounds" not in facet_model.FACET_NAMES


def test_value_range_constraints_all_map_to_numeric_bounds() -> None:
    for c in fileops.CONSTRAINTS:
        if c.subject == fileops.VALUE_RANGE:
            assert c.facet == "numeric_bounds"


def test_constraint_facets_are_enforced_facets() -> None:
    """An input limit the runtime rejects on must be an ENFORCED facet."""
    for name in fileops.facet_names():
        assert facet_model.facet(name).facet_class is facet_model.FacetClass.ENFORCED


# Toolset scoping + manifest agreement


def test_toolset_agrees_with_the_manifest_namespace() -> None:
    assert fileops.TOOLSET == capability_manifest.TOOLSET_FILE_ACCESS


def test_manifest_bounds_keys_split_into_domain_and_safety_caps() -> None:
    """Every _BOUNDS_KEYS token is either a domain input constraint or a
    known file_service OUTPUT/safety cap -- nothing unaccounted for."""
    referenced = {k for keys in capability_manifest._BOUNDS_KEYS.values() for k in keys}
    safety_caps = {"BATCH_BYTE_CEILING", "MAX_SCANNED_ENTRIES"}
    assert referenced - safety_caps == set(fileops.CONSTRAINT_NAMES)
    assert not safety_caps & set(fileops.CONSTRAINT_NAMES)


# Self-validation


def test_constraint_lookup_is_fail_closed() -> None:
    with pytest.raises(ValueError, match="unknown input constraint"):
        fileops.constraint("DEFAULT_BYTE_CEILING")


def test_every_constraint_is_well_formed() -> None:
    for c in fileops.CONSTRAINTS:
        assert c.minimum <= c.maximum
        assert c.subject in fileops.SUBJECTS
        assert c.parameter.strip()
        assert c.summary.strip()


# D5: import direction (static, cannot be defeated by a lazy import)


def _imported_modules(path: pathlib.Path) -> set[str]:
    """Every module name imported by a source file, absolute or relative."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            # level > 0 is a relative import; resolve enough to spot the target.
            names.add(("." * node.level) + (node.module or ""))
    return names


def _contracts_sources() -> list[pathlib.Path]:
    return [
        p
        for p in CONTRACTS_DIR.rglob("*.py")
        if "tests" not in p.parts and "__pycache__" not in p.parts
    ]


def test_contracts_package_imports_nothing_from_file_service() -> None:
    offenders: list[str] = []
    for src in _contracts_sources():
        for mod in _imported_modules(src):
            if "file_service" in mod:
                offenders.append(f"{src.name} -> {mod}")
    assert not offenders, f"contracts must not import file_service: {offenders}"


def test_domain_module_is_a_stdlib_only_leaf() -> None:
    """The domain module imports no Gepetto module at all -- like facet_model."""
    for src in (
        CONTRACTS_DIR / "domains" / "fileops.py",
        CONTRACTS_DIR / "domains" / "__init__.py",
    ):
        gepetto_imports = {m for m in _imported_modules(src) if "Gepetto" in m}
        relative_imports = {m for m in _imported_modules(src) if m.startswith(".")}
        assert not gepetto_imports, f"{src.name} imports {gepetto_imports}"
        assert not relative_imports, f"{src.name} relatively imports {relative_imports}"


def test_meta_model_core_carries_no_domain_values() -> None:
    """A bare domain constant in facet_model is a defect (WO Part B)."""
    source = (CONTRACTS_DIR / "facet_model.py").read_text(encoding="utf-8")
    for name in PRE_RELOCATION_VALUES:
        assert name not in source, f"facet_model must not carry the domain value {name}"
