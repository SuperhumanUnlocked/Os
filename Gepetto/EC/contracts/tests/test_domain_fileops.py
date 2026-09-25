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
import typing

import pytest

from Gepetto.EC.contracts import capability_manifest, facet_model, tool_catalog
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


def test_domain_declares_the_relocated_constraints_plus_query_len() -> None:
    """The five relocated in AP-2, QUERY_LEN added in AP-5 (PM ruling), and
    BASE_SHA256_LEN added in BL-084 AP-1 for access_edit_range."""
    assert set(fileops.CONSTRAINT_NAMES) == (
        set(PRE_RELOCATION_VALUES) | {"QUERY_LEN", "BASE_SHA256_LEN"}
    )


def test_query_len_is_declared_open_ended() -> None:
    """Min 1, no ceiling -- a fabricated maximum would be an unenforced limit."""
    q = fileops.constraint("QUERY_LEN")
    assert q.minimum == 1
    assert q.maximum is fileops.UNBOUNDED
    assert q.facet == "string_length_bounds"
    assert q.subject == fileops.STRING_LENGTH


def test_only_query_len_is_open_ended() -> None:
    for c in fileops.CONSTRAINTS:
        if c.name != "QUERY_LEN":
            assert c.minimum is not None and c.maximum is not None, c.name


# Facet association (the facet_model agreement, bound in tests by design)


def test_every_referenced_facet_name_resolves_in_the_meta_model() -> None:
    for name in fileops.facet_names():
        assert facet_model.facet(name).name == name


def test_paths_len_maps_to_the_array_length_facet() -> None:
    """The gap AP-2 recorded is closed: v1.2 added array_length_bounds.

    PATHS_LEN bounds a LIST length, so it must carry the array facet and not
    the string-length one -- mis-filing it there was the error AP-2 avoided.
    """
    paths_len = fileops.constraint("PATHS_LEN")
    assert paths_len.facet == "array_length_bounds"
    assert paths_len.subject == fileops.COLLECTION_LENGTH
    assert facet_model.facet("array_length_bounds").keywords == ("minItems", "maxItems")


def test_no_constraint_is_facet_unmapped() -> None:
    """Every declared constraint now maps. The sentinel machinery stays as the
    guard that keeps the NEXT such gap queryable rather than silent."""
    assert fileops.unmapped_constraints() == ()


def test_value_range_constraints_all_map_to_numeric_bounds() -> None:
    for c in fileops.CONSTRAINTS:
        if c.subject == fileops.VALUE_RANGE:
            assert c.facet == "numeric_bounds"


def test_constraint_facets_are_enforced_facets() -> None:
    """An input limit the runtime rejects on must be an ENFORCED facet."""
    for name in fileops.facet_names():
        assert facet_model.facet(name).facet_class is facet_model.FacetClass.ENFORCED


# Value sets (enum declarations)


def test_find_type_value_set_is_declared_here() -> None:
    assert fileops.FIND_TYPE.values == ("any", "file", "directory")
    assert fileops.FIND_TYPE_VALUES is fileops.FIND_TYPE.values
    assert fileops.value_set("FIND_TYPE") is fileops.FIND_TYPE


def test_value_set_lookup_is_fail_closed() -> None:
    with pytest.raises(ValueError, match="unknown value set"):
        fileops.value_set("TREE_TYPE")


# Entry-type vocabulary: one home, two roles (BL-122 AP-9 addendum)


def test_entry_type_other_is_output_only_and_not_filterable() -> None:
    """`other` is a label stat may emit, never a value find may filter on."""
    assert fileops.ENTRY_TYPE_OTHER == "other"
    assert fileops.ENTRY_TYPE_OTHER not in fileops.FIND_TYPE.values


def test_entry_type_other_never_reaches_the_projected_enum() -> None:
    """Keeping it out of FIND_TYPE.values is what stops it becoming falsely
    filterable -- the catalog embeds that tuple verbatim as the enum facet."""
    from Gepetto.EC.contracts import tool_catalog

    emitted = tool_catalog._CATALOG["access_find"]["parameters"]["type"]["enum"]
    assert fileops.ENTRY_TYPE_OTHER not in emitted
    assert emitted is fileops.FIND_TYPE.values


def test_file_ops_binds_the_whole_vocabulary_by_identity() -> None:
    """No entry-type word is re-typed in the runtime -- input or output."""
    from Gepetto.EC.file_service import file_ops

    any_, file_, dir_ = fileops.FIND_TYPE.values
    assert file_ops._TYPE_ANY is any_
    assert file_ops._TYPE_FILE is file_
    assert file_ops._TYPE_DIRECTORY is dir_
    assert file_ops._TYPE_OTHER is fileops.ENTRY_TYPE_OTHER


def test_find_type_matches_both_runtime_checks() -> None:
    """AP-3 declares the set; the runtimes keep their own copies until AP-5.

    Until that alignment lands, equality is a test obligation -- so a drift
    between contract and either runtime fails here rather than in production.
    """
    from Gepetto.EC.file_service.adapters import http_endpoints_fileops

    http_literal = http_endpoints_fileops.FindRequest.model_fields["type"].annotation
    assert set(typing.get_args(http_literal)) == set(fileops.FIND_TYPE.values)


# Catalog enrichment: values are imported, never re-typed


CATALOG_CONSTRAINT_SITES = [
    # (tool, param_dict_key, param, constraint, low_keyword, high_keyword)
    ("access_tree", "parameters", "max_depth", "MAX_DEPTH", "minimum", "maximum"),
    ("access_find", "parameters", "max_results", "MAX_RESULTS", "minimum", "maximum"),
    ("access_search_content", "parameters", "max_results", "MAX_RESULTS", "minimum", "maximum"),
    ("access_read_preview", "parameters", "lines", "LINES", "minimum", "maximum"),
    ("access_read_tail", "parameters", "lines", "LINES", "minimum", "maximum"),
    ("access_read_multi", "parameters", "lines", "LINES", "minimum", "maximum"),
    ("access_read_multi", "parameters", "paths", "PATHS_LEN", "minItems", "maxItems"),
    (
        "access_search_content",
        "mcp_extra_params",
        "context_lines",
        "CONTEXT_LINES",
        "minimum",
        "maximum",
    ),
]

# Open-ended constraints declare one side only, so they cannot use the
# two-keyword table above.
CATALOG_ONE_SIDED_SITES = [
    ("access_search_content", "parameters", "query", "QUERY_LEN", "minLength", "maxLength"),
]

# BL-084 AP-1: a two-sided STRING_LENGTH site. base_sha256 is a sha256 digest
# in hex, so its length is not a range -- it is exactly 64, declared on both
# sides, and the catalog resolves the declaration rather than re-typing it.
CATALOG_CONSTRAINT_SITES.append(
    ("access_edit_range", "parameters", "base_sha256", "BASE_SHA256_LEN",
     "minLength", "maxLength"),
)


@pytest.mark.parametrize(
    "tool,bucket,param,constraint,low_kw,high_kw", CATALOG_CONSTRAINT_SITES
)
def test_catalog_constraint_resolves_same_object_as_the_declaration(
    tool, bucket, param, constraint, low_kw, high_kw
) -> None:
    schema = tool_catalog._CATALOG[tool][bucket][param]
    declared = fileops.constraint(constraint)
    assert schema[low_kw] is declared.minimum
    assert schema[high_kw] is declared.maximum


def test_catalog_enum_resolves_same_object_as_the_declaration() -> None:
    schema = tool_catalog._CATALOG["access_find"]["parameters"]["type"]
    assert schema["enum"] is fileops.FIND_TYPE.values


@pytest.mark.parametrize(
    "tool,bucket,param,constraint,low_kw,high_kw", CATALOG_ONE_SIDED_SITES
)
def test_open_ended_constraint_emits_only_the_declared_side(
    tool, bucket, param, constraint, low_kw, high_kw
) -> None:
    schema = tool_catalog._CATALOG[tool][bucket][param]
    declared = fileops.constraint(constraint)
    assert schema[low_kw] is declared.minimum
    assert high_kw not in schema, f"{tool}.{param}: fabricated an undeclared bound"


def test_every_declared_constraint_is_referenced_by_the_catalog() -> None:
    """No constraint is declared and then left unused by the catalog."""
    referenced = {site[3] for site in CATALOG_CONSTRAINT_SITES + CATALOG_ONE_SIDED_SITES}
    assert referenced == set(fileops.CONSTRAINT_NAMES)


def test_catalog_carries_no_retyped_constraint_literal() -> None:
    """The bound values appear via import only -- never as a literal in the
    catalog's own source (prose in descriptions is excluded: that is D9)."""
    tree = ast.parse((CONTRACTS_DIR / "tool_catalog.py").read_text(encoding="utf-8"))
    bound_values = {
        v
        for c in fileops.CONSTRAINTS
        for v in (c.minimum, c.maximum)
        if v is not None and v > 256
    }
    assert bound_values, "expected at least one non-interned bound to check"
    literals = {
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, int)
    }
    assert not literals & bound_values, f"re-typed bound literal(s): {literals & bound_values}"


# Toolset scoping + manifest agreement


def test_toolset_agrees_with_the_manifest_namespace() -> None:
    assert fileops.TOOLSET == capability_manifest.TOOLSET_FILE_ACCESS


def test_manifest_bounds_keys_split_into_domain_and_safety_caps() -> None:
    """Every _BOUNDS_KEYS token is either a domain input constraint or a
    known file_service OUTPUT/safety cap -- nothing unaccounted for.

    _BOUNDS_KEYS names bounds.py attributes (asserted in test_adapter_parity),
    so it covers exactly the constraints bounds.py re-exports. QUERY_LEN is
    declared but NOT re-exported there -- it is enforced directly from the
    contract by both adapters -- so it is legitimately absent.
    """
    referenced = {k for keys in capability_manifest._BOUNDS_KEYS.values() for k in keys}
    safety_caps = {"BATCH_BYTE_CEILING", "MAX_SCANNED_ENTRIES"}
    assert referenced - safety_caps <= set(fileops.CONSTRAINT_NAMES)
    assert not safety_caps & set(fileops.CONSTRAINT_NAMES)
    # BASE_SHA256_LEN joins QUERY_LEN in the same legitimate absence: it is
    # enforced directly from the contract by both adapters and is not
    # re-exported through bounds.py, so no _BOUNDS_KEYS entry names it.
    assert set(fileops.CONSTRAINT_NAMES) - (referenced - safety_caps) == {
        "QUERY_LEN", "BASE_SHA256_LEN",
    }


# Self-validation


def test_constraint_lookup_is_fail_closed() -> None:
    with pytest.raises(ValueError, match="unknown input constraint"):
        fileops.constraint("DEFAULT_BYTE_CEILING")


def test_every_constraint_is_well_formed() -> None:
    for c in fileops.CONSTRAINTS:
        assert not (c.minimum is None and c.maximum is None), c.name
        if c.minimum is not None and c.maximum is not None:
            assert c.minimum <= c.maximum, c.name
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
    """A bare domain constant in facet_model is a defect (AP-2 WO Part B).

    Checks for a DEFINITION, not a mention: facet_model's changelog comments
    legitimately name a constraint (e.g. which facet PATHS_LEN needed), and
    that is documentation, not a value living in the wrong module.
    """
    assert not hasattr(facet_model, "CONSTRAINTS")
    for name in PRE_RELOCATION_VALUES:
        assert not hasattr(facet_model, name), f"facet_model defines {name}"

    tree = ast.parse((CONTRACTS_DIR / "facet_model.py").read_text(encoding="utf-8"))
    assigned: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            assigned.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            assigned.add(node.target.id)
    assert not assigned & set(PRE_RELOCATION_VALUES), (
        f"facet_model assigns domain constant(s) {assigned & set(PRE_RELOCATION_VALUES)}"
    )


# Typed refusal reasons for the stale-safe edit surface (BL-084 AP-1 M6)


def test_domain_declares_the_three_edit_refusal_reasons() -> None:
    assert {r.name for r in fileops.EDIT_FAILURE_REASONS} == {
        "stale_base", "invalid_range", "mixed_newlines",
    }


def test_domain_declares_the_move_refusal_reasons() -> None:
    """BL-084 AP-3. Two-endpoint refusals, declared beside the edit ones
    because both are the same kind of contract truth -- the token AND the data
    it may carry."""
    assert {r.name for r in fileops.MOVE_FAILURE_REASONS} == {
        "source_is_destination",
        "destination_parent_missing",
        "destination_exists",
        "destination_appeared",
        "destination_changed",
        "source_changed",
        "cross_device",
        "symlink_endpoint",
        "unsupported_platform",
        "endpoint_permission_denied",
        "endpoint_sharing_violation",
    }


def test_the_two_reason_families_are_disjoint_and_exhaustive() -> None:
    """One lookup table, two surfaces. Overlap would let a consumer catch the
    wrong surface's refusal by token alone."""
    edit = {r.name for r in fileops.EDIT_FAILURE_REASONS}
    move = {r.name for r in fileops.MOVE_FAILURE_REASONS}
    assert edit.isdisjoint(move)
    assert edit | move == set(fileops.FAILURE_REASON_NAMES)


def test_move_endpoint_vocabulary_covers_the_unattributable_case() -> None:
    """`unknown` is declared, not improvised: Windows reports a sharing or
    permission failure for the operation rather than per handle, so an
    attribution that cannot be established has to have a word."""
    assert fileops.ENDPOINT_SOURCE == "source"
    assert fileops.ENDPOINT_DESTINATION == "destination"
    assert fileops.ENDPOINT_UNKNOWN == "unknown"
    for reason in (
        fileops.SYMLINK_ENDPOINT,
        fileops.ENDPOINT_PERMISSION_DENIED,
        fileops.ENDPOINT_SHARING_VIOLATION,
    ):
        assert reason.data_fields == ("endpoint",)


def test_invalid_range_carries_line_count_and_nothing_else() -> None:
    """The caller needs line_count to correct the range without a second read;
    anything more would be surface nobody declared."""
    assert fileops.INVALID_RANGE.data_fields == ("line_count",)


def test_stale_base_carries_no_data_fields() -> None:
    """Load-bearing, not an omission: echoing the current sha would hand back
    the one value the check exists to demand, so a caller could satisfy it by
    copying the refusal instead of re-reading the file."""
    assert fileops.STALE_BASE.data_fields == ()


def test_mixed_newlines_carries_no_data_fields() -> None:
    assert fileops.MIXED_NEWLINES.data_fields == ()


def test_failure_reasons_are_not_failure_classes() -> None:
    """These are reason TOKENS. FailureClass is closed and every member of it
    must be covered by MK's worker_policy loop-control table, so promoting one
    of these is a governance change, not an EC one."""
    from Gepetto.EC.contracts.tool_failure_contract import FailureClass

    class_values = {fc.value for fc in FailureClass}
    assert not (set(fileops.FAILURE_REASON_NAMES) & class_values)


def test_failure_reason_lookup_is_fail_closed() -> None:
    assert fileops.failure_reason("stale_base") is fileops.STALE_BASE
    with pytest.raises(ValueError, match="unknown failure reason"):
        fileops.failure_reason("no_such_reason")


def test_every_failure_reason_is_well_formed() -> None:
    for r in fileops.FAILURE_REASONS:
        assert r.name and r.name.strip()
        assert r.summary.strip()
        assert len(set(r.data_fields)) == len(r.data_fields)
        assert all(f and f.strip() for f in r.data_fields)


# --- reduction events (BL-128 AP-2, D1) ------------------------------------


def test_reduction_vocabulary_is_exactly_the_declared_one() -> None:
    assert fileops.REDUCTION_STAGES == ("tool", "worker")
    assert fileops.REDUCTION_REASONS == (
        "line_window", "byte_limit", "result_limit", "entry_limit",
        "depth_limit", "scan_ceiling", "worker_char_budget",
        "worker_structural_budget",
    )
    assert fileops.REDUCTION_UNITS == (
        "lines", "bytes", "matches", "entries", "depth", "chars",
    )


def test_reduction_vocabulary_stays_out_of_inputs_and_refusals() -> None:
    """Output facts, not caller inputs and not refusals: nothing here may
    widen CONSTRAINTS or FAILURE_REASONS, and no reason token may read as a
    failure class."""
    from Gepetto.EC.contracts.tool_failure_contract import FailureClass

    reasons = set(fileops.REDUCTION_REASONS)
    assert not reasons & set(fileops.CONSTRAINT_NAMES)
    assert not reasons & set(fileops.FAILURE_REASON_NAMES)
    assert not reasons & {fc.value for fc in FailureClass}


def test_reduction_event_omits_unset_optionals_never_null() -> None:
    event = fileops.ReductionEvent(stage="tool", reason="result_limit",
                                   unit="matches", limit=20, delivered=20)
    assert event.to_wire() == {
        "stage": "tool", "reason": "result_limit", "unit": "matches",
        "limit": 20, "delivered": 20,
    }
    bare = fileops.ReductionEvent(stage="tool", reason="depth_limit")
    assert bare.to_wire() == {"stage": "tool", "reason": "depth_limit"}
    assert None not in bare.to_wire().values()


def test_reduction_event_wire_field_order_is_fixed() -> None:
    event = fileops.ReductionEvent(stage="tool", reason="byte_limit",
                                   unit="bytes", limit=10, delivered=9,
                                   available=40)
    assert tuple(event.to_wire()) == fileops.REDUCTION_EVENT_FIELDS


@pytest.mark.parametrize("kwargs,match", [
    ({"stage": "server", "reason": "byte_limit"}, "stage"),
    ({"stage": "tool", "reason": "truncated"}, "reason"),
    ({"stage": "tool", "reason": "byte_limit", "unit": "kb"}, "unit"),
    ({"stage": "tool", "reason": "byte_limit", "limit": True}, "limit"),
    ({"stage": "tool", "reason": "byte_limit", "delivered": -1}, "delivered"),
    ({"stage": "tool", "reason": "byte_limit", "available": "9"}, "available"),
])
def test_reduction_event_rejects_values_outside_the_contract(kwargs, match) -> None:
    with pytest.raises(ValueError, match=match):
        fileops.ReductionEvent(**kwargs)


def test_reduction_body_is_absent_without_events_and_ordered_with_them() -> None:
    assert fileops.reduction_body([]) is None
    first = fileops.ReductionEvent(stage="tool", reason="line_window")
    second = fileops.ReductionEvent(stage="tool", reason="byte_limit")
    assert fileops.reduction_body([first, second]) == {
        "events": [first.to_wire(), second.to_wire()],
    }
    assert fileops.REDUCTION_KEY == "reduction"
