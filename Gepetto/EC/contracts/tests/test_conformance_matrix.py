# ---
# Header_Standard: "V1.4"
# Title: "Canonical Tool Contract Conformance Matrix (BL-122 AP-7)"
# DocType: "Test"
# CodeType: "Tests"
# System: "Gepetto"
# Component: "Gepetto.EC.Contracts.Tests.ConformanceMatrix"
# FilePath: "Gepetto/EC/contracts/tests/test_conformance_matrix.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Emerging"
# Status: "Active"
# Summary: >
#   The BL-122 acceptance, proven structurally. Derives the applicability
#   matrix (facet x tool x parameter x projection) from the live catalog and
#   facet_model slots -- no hand-listed cells, no sampling, no counts -- and
#   asserts C=P for declarative_only facets and C=P=R for enforced ones. Every
#   non-applicable cell must be justified by DECLARED channel topology
#   (channels tuple / mcp_extra_params); an unjustified hole fails. Also
#   covers synthetic per-facet projector mutation and the 27x2 failure
#   emission matrix. Cross-layer by design: a conformance suite must see the
#   contract AND both projections.
# DocID: "bl122-test-conformance-matrix-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.Contracts.FacetModel"
#   - "Gepetto.EC.Contracts.ToolCatalog"
#   - "Gepetto.EC.FileService.MCPAdapter"
#   - "Gepetto.EC.WorkerBee.ToolSchema"
# DependsOn:
#   - "pip:pytest"
# ---

"""Exhaustive facet x tool x parameter x projection conformance."""

from __future__ import annotations

import dataclasses

import pytest
from fastmcp import FastMCP

from Gepetto.EC.contracts import capability_manifest, facet_model, tool_catalog
from Gepetto.EC.contracts import tool_failure_contract as tfc
from Gepetto.EC.contracts.domains import fileops
from Gepetto.EC.contracts.tool_failure_contract import (
    D7_NONCOMPLIANT_CLASSES,
    FailureClass,
)
from Gepetto.EC.file_service.adapters import mcp_adapter
from Gepetto.EC.workerbee.tool_schema import format_openai_tools

CAT = tool_catalog._CATALOG
MCP = "mcp"
WORKER = "worker"

# Hole justifications -- DECLARED topology, never a facet exception.
HOLE_TOOL_OFF_CHANNEL = "tool absent from channel (catalog `channels` tuple)"
HOLE_MCP_ONLY_PARAM = "MCP-only parameter (catalog `mcp_extra_params`)"


# ---------------------------------------------------------------------------
# Live projections, built once
# ---------------------------------------------------------------------------


class _Spy:
    def __getattr__(self, _n):
        return lambda *a, **k: {}


def _mcp_properties() -> dict[str, dict]:
    tools = mcp_adapter.register_tools(FastMCP("conformance"), _Spy())
    return {t.name: t.parameters.get("properties", {}) for t in tools}


def _mcp_required() -> dict[str, list]:
    tools = mcp_adapter.register_tools(FastMCP("conformance"), _Spy())
    return {t.name: t.parameters.get("required", []) for t in tools}


def _worker_properties() -> dict[str, dict]:
    return {
        t["function"]["name"]: t["function"]["parameters"]["properties"]
        for t in format_openai_tools()
    }


def _worker_required() -> dict[str, list]:
    return {
        t["function"]["name"]: t["function"]["parameters"].get("required", [])
        for t in format_openai_tools()
    }


MCP_PROPS = _mcp_properties()
WORKER_PROPS = _worker_properties()
MCP_REQUIRED = _mcp_required()
WORKER_REQUIRED = _worker_required()
PROJECTED = {MCP: MCP_PROPS, WORKER: WORKER_PROPS}
PROJECTED_REQUIRED = {MCP: MCP_REQUIRED, WORKER: WORKER_REQUIRED}


# ---------------------------------------------------------------------------
# T1 -- the applicability matrix, derived
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class Cell:
    """One (facet, tool, param, projection) coordinate of the matrix.

    `param` is None for a tool-level facet (`required`). `applicable` is False
    only when declared topology removes the tool or the parameter from that
    projection -- and `hole_reason` then names which declaration did it.
    """

    facet: str
    tool: str
    param: str | None
    projection: str
    applicable: bool
    hole_reason: str | None

    def __str__(self) -> str:
        where = f"{self.tool}.{self.param}" if self.param else self.tool
        return f"{self.facet}/{where}/{self.projection}"


def _param_buckets(tool: str):
    """(param, schema, is_mcp_only) for every declared parameter of a tool."""
    spec = CAT[tool]
    for pname, schema in spec["parameters"].items():
        yield pname, schema, False
    for pname, schema in spec.get("mcp_extra_params", {}).items():
        yield pname, schema, True


def _hole_reason(tool: str, projection: str, is_mcp_only: bool) -> str | None:
    """Why this projection does not carry this tool/param -- or None."""
    channel = tool_catalog.WORKER if projection == WORKER else tool_catalog.MCP
    if channel not in CAT[tool]["channels"]:
        return HOLE_TOOL_OFF_CHANNEL
    if is_mcp_only and projection == WORKER:
        return HOLE_MCP_ONLY_PARAM
    return None


def build_matrix() -> list[Cell]:
    """Every cell the catalog DECLARES, across both projections.

    A facet the catalog never declares produces no cell -- that is absence of
    a declaration, not a hole. A declared facet whose projection drops it IS a
    hole, and must carry a topology reason.
    """
    cells: list[Cell] = []
    for facet in facet_model.FACETS:
        for tool in CAT:
            # Tool-level facet: `required` is a sibling list, not a param key.
            if facet.name == "required":
                if not CAT[tool]["required"]:
                    continue
                for projection in facet_model.PROJECTIONS:
                    reason = _hole_reason(tool, projection, False)
                    cells.append(
                        Cell("required", tool, None, projection, reason is None, reason)
                    )
                continue
            for pname, schema, is_mcp_only in _param_buckets(tool):
                if not any(kw in schema for kw in facet.keywords):
                    continue
                for projection in facet_model.PROJECTIONS:
                    reason = _hole_reason(tool, projection, is_mcp_only)
                    cells.append(
                        Cell(
                            facet.name, tool, pname, projection,
                            reason is None, reason,
                        )
                    )
    return cells


MATRIX = build_matrix()
APPLICABLE = [c for c in MATRIX if c.applicable]
HOLES = [c for c in MATRIX if not c.applicable]


def test_matrix_covers_every_tool_and_projection() -> None:
    assert len(CAT) == 16
    assert set(facet_model.PROJECTIONS) == {MCP, WORKER}
    assert {c.tool for c in MATRIX} <= set(CAT)
    assert {c.projection for c in MATRIX} == {MCP, WORKER}


def test_matrix_is_non_trivial() -> None:
    """Guard against a matrix that silently derives to nothing."""
    assert len(APPLICABLE) > 100, f"only {len(APPLICABLE)} applicable cells"
    assert len({c.facet for c in MATRIX}) >= 7


def test_every_hole_is_justified_by_declared_topology() -> None:
    """The AP-7 acceptance: zero unjustified holes."""
    for cell in HOLES:
        assert cell.hole_reason in (HOLE_TOOL_OFF_CHANNEL, HOLE_MCP_ONLY_PARAM), cell


def test_holes_are_exactly_the_declared_topology_consequences() -> None:
    """Restated independently: the only holes are the MCP-only tools
    (access_poll, access_edit_range) and the two mcp_extra_params, all on the
    worker side."""
    assert {c.projection for c in HOLES} == {WORKER}
    off_channel = {c.tool for c in HOLES if c.hole_reason == HOLE_TOOL_OFF_CHANNEL}
    mcp_only = {
        (c.tool, c.param) for c in HOLES if c.hole_reason == HOLE_MCP_ONLY_PARAM
    }
    # access_edit_range joins access_poll as MCP-only: the WORKER grant is
    # MK's to make (worker_policy.yaml), so the catalog withholds the channel
    # and the worker side of its cells is an off-channel hole, not a gap.
    assert off_channel == {"access_poll", "access_edit_range"}
    assert mcp_only == {
        ("access_tree", "exclude_patterns"),
        ("access_search_content", "context_lines"),
    }


def test_no_hole_is_explained_by_a_facet() -> None:
    """A hole must never be 'this facet is special'. Every facet that has a
    hole must ALSO be applicable somewhere -- otherwise the hole is really an
    undeclared facet exception wearing a topology label."""
    for facet in {c.facet for c in HOLES}:
        assert any(c.facet == facet and c.applicable for c in MATRIX), facet


# ---------------------------------------------------------------------------
# T2 -- proof class 1: declarative_only + applicable => C=P
# ---------------------------------------------------------------------------


def _declared_value(cell: Cell):
    schema = dict(_param_schema(cell.tool, cell.param))
    facet = facet_model.facet(cell.facet)
    for kw in facet.keywords:
        if kw in schema:
            return kw, schema[kw]
    raise AssertionError(f"{cell}: declared nothing")


def _param_schema(tool: str, param: str) -> dict:
    spec = CAT[tool]
    for bucket in ("parameters", "mcp_extra_params"):
        if param in spec.get(bucket, {}):
            return spec[bucket][param]
    raise KeyError(f"{tool}.{param}")


def _cell_id(cell: Cell) -> str:
    return str(cell)


DECLARATIVE_CELLS = [
    c
    for c in APPLICABLE
    if facet_model.facet(c.facet).facet_class is facet_model.FacetClass.DECLARATIVE_ONLY
]
ENFORCED_CELLS = [
    c
    for c in APPLICABLE
    if facet_model.facet(c.facet).facet_class is facet_model.FacetClass.ENFORCED
]


@pytest.mark.parametrize("cell", DECLARATIVE_CELLS, ids=_cell_id)
def test_declarative_facet_reaches_the_projection(cell: Cell) -> None:
    """C=P: the declared value appears on the projection."""
    if cell.facet == "required":
        assert set(CAT[cell.tool]["required"]) <= set(
            PROJECTED_REQUIRED[cell.projection][cell.tool]
        ), cell
        return
    keyword, value = _declared_value(cell)
    prop = PROJECTED[cell.projection][cell.tool][cell.param]
    assert keyword in prop, f"{cell}: {keyword} missing from projection"
    assert prop[keyword] == value, cell


@pytest.mark.parametrize("cell", ENFORCED_CELLS, ids=_cell_id)
def test_enforced_facet_reaches_the_projection(cell: Cell) -> None:
    """The C=P half of C=P=R; the =R half is proven below."""
    keyword, value = _declared_value(cell)
    prop = PROJECTED[cell.projection][cell.tool][cell.param]
    assert keyword in prop, f"{cell}: {keyword} missing from projection"
    if keyword == "enum":
        assert list(prop[keyword]) == list(value), cell
    else:
        assert prop[keyword] == value, cell


# ---------------------------------------------------------------------------
# T2 -- proof class 2: enforced => =R, by object identity
# ---------------------------------------------------------------------------
#
# For the constraint facets the catalog value and the runtime bound are the
# SAME OBJECT (AP-2 relocation + AP-3 import + AP-5 alignment). Identity is a
# stronger claim than co-variation here: co-varying one object with itself is
# trivially true, whereas identity forbids a second copy from ever existing.
# Where a runtime holds no object (the projections' own defaults), equality
# against the canonical read path is asserted instead.

RUNTIME_CONSTRAINT_SITES = [
    ("access_tree", "max_depth", "MAX_DEPTH", "minimum", "maximum"),
    ("access_find", "max_results", "MAX_RESULTS", "minimum", "maximum"),
    ("access_search_content", "max_results", "MAX_RESULTS", "minimum", "maximum"),
    ("access_read_preview", "lines", "LINES", "minimum", "maximum"),
    ("access_read_tail", "lines", "LINES", "minimum", "maximum"),
    ("access_read_multi", "lines", "LINES", "minimum", "maximum"),
    ("access_read_multi", "paths", "PATHS_LEN", "minItems", "maxItems"),
    ("access_search_content", "context_lines", "CONTEXT_LINES", "minimum", "maximum"),
]


@pytest.mark.parametrize(
    "tool,param,constraint,low_kw,high_kw", RUNTIME_CONSTRAINT_SITES
)
def test_enforced_bound_is_one_object_from_contract_to_runtime(
    tool, param, constraint, low_kw, high_kw
) -> None:
    """=R: the projected bound IS the object the runtime rejects on."""
    from Gepetto.EC.file_service import bounds

    declared = fileops.constraint(constraint)
    schema = _param_schema(tool, param)
    assert schema[low_kw] is declared.minimum
    assert schema[high_kw] is declared.maximum
    # The runtime's copy is the same object, via the bounds.py re-export.
    assert getattr(bounds, constraint)[0] is declared.minimum
    assert getattr(bounds, constraint)[1] is declared.maximum


def test_query_length_bound_is_one_object_to_both_runtimes() -> None:
    from Gepetto.EC.file_service.adapters import http_endpoints_fileops as http

    declared = fileops.constraint("QUERY_LEN").minimum
    assert _param_schema("access_search_content", "query")["minLength"] is declared
    assert mcp_adapter._QUERY_MIN_LEN is declared
    assert http._QUERY_MIN_LEN is declared


def test_enum_is_one_object_to_both_runtimes() -> None:
    from Gepetto.EC.file_service.adapters import http_endpoints_fileops as http

    declared = fileops.FIND_TYPE.values
    assert _param_schema("access_find", "type")["enum"] is declared
    assert mcp_adapter._FIND_TYPE_VALUES is declared
    assert http.FIND_TYPE_VALUES is declared


DEFAULT_CELLS = [c for c in APPLICABLE if c.facet == "default"]


@pytest.mark.parametrize("cell", DEFAULT_CELLS, ids=_cell_id)
def test_enforced_default_matches_the_canonical_read_path(cell: Cell) -> None:
    """=R for `default`: every runtime that carries one sources it from here."""
    assert _declared_value(cell)[1] is tool_catalog.param_default(cell.tool, cell.param)


# ---------------------------------------------------------------------------
# T2 -- C=P by VARIATION: move the canonical value, watch both projections
# ---------------------------------------------------------------------------
#
# The identity tests above forbid a second copy of a value; these prove the
# projections actually READ the value rather than reproducing it by luck.
# Mutating a catalog param schema in place is visible to both projectors:
# worker_canonical() hands out the schema dicts by reference, and the MCP
# manifest is rebuilt from the live catalog.


def _rebuilt_mcp_properties() -> dict[str, dict]:
    """MCP properties from a manifest rebuilt against the CURRENT catalog."""
    manifest = capability_manifest.build_manifest()
    mcp = FastMCP("varied")
    tools = [
        mcp_adapter.register_capability(
            mcp, cap, lambda **kw: {}, mcp_adapter._catalog_meta(name)
        )
        for name, cap in manifest.items()
    ]
    mcp_adapter.apply_schema_policy(tools)
    return {t.name: t.parameters.get("properties", {}) for t in tools}


VARIATION_CASES = [
    ("access_read_preview", "lines", "maximum", 499),
    ("access_read_preview", "lines", "minimum", 2),
    ("access_read_multi", "paths", "maxItems", 49),
    ("access_search_content", "query", "minLength", 3),
    ("access_read_tail", "lines", "default", 79),
    ("access_list", "path", "description", "VARIED DESCRIPTION"),
]


@pytest.mark.parametrize("tool,param,keyword,varied", VARIATION_CASES)
def test_varying_the_canonical_value_moves_both_projections(
    monkeypatch, tool, param, keyword, varied
) -> None:
    schema = _param_schema(tool, param)
    assert schema[keyword] != varied, "pick a value that actually differs"
    monkeypatch.setitem(schema, keyword, varied)

    worker = _worker_properties()[tool][param]
    assert worker[keyword] == varied, f"worker did not follow {tool}.{param}.{keyword}"

    mcp_prop = _rebuilt_mcp_properties()[tool][param]
    assert mcp_prop[keyword] == varied, f"MCP did not follow {tool}.{param}.{keyword}"


def test_variation_is_reverted_between_tests() -> None:
    """monkeypatch restores the catalog -- guards the tests above from
    leaking a mutated declaration into the rest of the suite."""
    assert _param_schema("access_read_preview", "lines")["maximum"] == 500
    assert _param_schema("access_list", "path")["description"] != "VARIED DESCRIPTION"


# ---------------------------------------------------------------------------
# T2 -- synthetic per-projector mutation
# ---------------------------------------------------------------------------

SYNTHETIC_CASES = [
    # (facet, synthetic schema, expected emitted keys)
    ("description", {"type": "string", "description": "d"}, {"description": "d"}),
    ("default", {"type": "integer", "description": "d", "default": 7}, {"default": 7}),
    (
        "enum",
        {"type": "string", "description": "d", "default": "a", "enum": ("a", "b")},
        {"enum": ["a", "b"]},
    ),
    (
        "numeric_bounds",
        {"type": "integer", "description": "d", "minimum": 2, "maximum": 9},
        {"minimum": 2, "maximum": 9},
    ),
    (
        "string_length_bounds",
        {"type": "string", "description": "d", "minLength": 3, "maxLength": 8},
        {"minLength": 3, "maxLength": 8},
    ),
    (
        "array_length_bounds",
        {
            "type": "array", "description": "d", "items": {"type": "string"},
            "minItems": 1, "maxItems": 4,
        },
        {"minItems": 1, "maxItems": 4},
    ),
    (
        "items",
        {"type": "array", "description": "d", "items": {"type": "string"}},
        {"items": {"type": "string"}},
    ),
]


def _synthetic_mcp_property(schema: dict, required: bool = True) -> dict:
    """Register a one-param synthetic tool through the real MCP seam."""
    mp = capability_manifest._mcp_param("synthetic", "p", schema, required)
    cap = dataclasses.replace(
        capability_manifest.MANIFEST["access_read"], mcp_signature=(mp,)
    )
    tool = mcp_adapter.register_capability(
        FastMCP("synthetic"), cap, lambda **kw: {},
        # Catalog text is irrelevant here; the pinned registration settings are
        # not -- this must go through the seam the real tools go through.
        {"name": "synthetic", "description": "synthetic",
         **mcp_adapter._REGISTRATION_SETTINGS},
    )
    mcp_adapter.apply_schema_policy([tool])
    return tool.parameters["properties"]["p"]


def _synthetic_worker_property(schema: dict) -> dict:
    """Run one synthetic param through the real worker property loop."""
    from Gepetto.EC.workerbee import tool_schema

    prop = {"type": schema["type"], "description": schema["description"]}
    for keyword in tool_schema._PROJECTED_FACET_KEYWORDS:
        if keyword in schema:
            prop[keyword] = schema[keyword]
    return prop


@pytest.mark.parametrize(
    "facet,schema,expected", SYNTHETIC_CASES, ids=[c[0] for c in SYNTHETIC_CASES]
)
def test_synthetic_schema_emits_the_facet_on_mcp(facet, schema, expected) -> None:
    required = "default" not in schema
    prop = _synthetic_mcp_property(schema, required=required)
    for keyword, value in expected.items():
        assert keyword in prop, f"{facet}: MCP dropped {keyword}"
        assert prop[keyword] == value, f"{facet}: MCP emitted {prop[keyword]!r}"


@pytest.mark.parametrize(
    "facet,schema,expected", SYNTHETIC_CASES, ids=[c[0] for c in SYNTHETIC_CASES]
)
def test_synthetic_schema_emits_the_facet_on_worker(facet, schema, expected) -> None:
    prop = _synthetic_worker_property(schema)
    for keyword, value in expected.items():
        assert keyword in prop, f"{facet}: worker dropped {keyword}"
        assert list(prop[keyword]) == list(value) if keyword == "enum" else (
            prop[keyword] == value
        ), f"{facet}: worker emitted {prop[keyword]!r}"


def test_synthetic_one_sided_string_bound_emits_only_the_declared_side() -> None:
    """QUERY_LEN's shape: a lower bound with no ceiling must not grow one."""
    prop = _synthetic_mcp_property({"type": "string", "description": "d", "minLength": 1})
    assert prop["minLength"] == 1
    assert "maxLength" not in prop


def test_synthetic_covers_every_facet_with_a_representation() -> None:
    """No represented facet escapes the synthetic sweep."""
    covered = {c[0] for c in SYNTHETIC_CASES} | {"required"}
    for projection in facet_model.PROJECTIONS:
        represented = set(facet_model.emitted_facets(projection))
        assert represented <= covered, f"{projection}: uncovered {represented - covered}"


def test_synthetic_unknown_facet_is_fail_closed() -> None:
    """Extends the AP-1 guard: a synthetic schema with an unmodelled keyword
    cannot be projected -- it raises at validation."""
    with pytest.raises(ValueError, match="outside the"):
        capability_manifest._assert_schema_profile(
            {"type": "string", "sparkle": True}, "synthetic.p"
        )
    with pytest.raises(ValueError, match="outside the"):
        capability_manifest._assert_schema_profile(
            {"type": "string", "allows_null": True}, "synthetic.p"
        )


# ---------------------------------------------------------------------------
# T2 -- omitted facets: declared, and genuinely absent from both wires
# ---------------------------------------------------------------------------

OMITTED = [
    f.name
    for f in facet_model.FACETS
    if f.projection(MCP).intentional_omission != facet_model.UNSPECIFIED
]


@pytest.mark.parametrize("facet_name", OMITTED)
def test_omitted_facet_is_declared_nowhere_and_emitted_nowhere(facet_name) -> None:
    facet = facet_model.facet(facet_name)
    for cell in MATRIX:
        assert cell.facet != facet_name, f"{facet_name} has a cell but is omitted"
    for props in (MCP_PROPS, WORKER_PROPS):
        for tool_props in props.values():
            for prop in tool_props.values():
                for keyword in facet.keywords:
                    assert keyword not in prop, f"{facet_name}: {keyword} on the wire"


# ---------------------------------------------------------------------------
# T2 -- failure emission joins the matrix (27 x 2)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fc", list(FailureClass), ids=lambda f: f.value)
@pytest.mark.parametrize("projection", [tfc.MCP_PROJECTION, tfc.WORKER_PROJECTION])
def test_failure_emission_matches_the_declared_policy(projection, fc) -> None:
    policy = tfc.failure_emission_policy(projection)
    remediation = tfc.remediation_for(projection, fc.value)
    suppressed = fc.value in policy.remediation_suppressed_classes

    if policy.emit_remediation and not suppressed:
        assert remediation == tfc.canonical_remediation(fc.value)
    else:
        assert remediation is None

    code = tfc.issue_code_for(projection, fc.value)
    if policy.emit_issue_code:
        assert code and "." in code
    else:
        assert code is None


def test_failure_matrix_split_is_the_declared_one() -> None:
    mcp_suppressed = {
        fc.value
        for fc in FailureClass
        if tfc.remediation_for(tfc.MCP_PROJECTION, fc.value) is None
    }
    worker_suppressed = {
        fc.value
        for fc in FailureClass
        if tfc.remediation_for(tfc.WORKER_PROJECTION, fc.value) is None
    }
    assert mcp_suppressed == set(D7_NONCOMPLIANT_CLASSES)
    assert worker_suppressed == set()
