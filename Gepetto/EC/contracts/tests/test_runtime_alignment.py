"""One authoritative site per enforced-facet value, proven per consuming layer."""

from __future__ import annotations

import ast
import dataclasses
import inspect
import pathlib
import typing

import pytest

from Gepetto.EC.contracts import tool_catalog
from Gepetto.EC.contracts.domains import fileops
from Gepetto.EC.file_service import file_ops
from Gepetto.EC.file_service.adapters import http_endpoints_fileops as http_models
from Gepetto.EC.file_service.adapters import mcp_adapter
from Gepetto.M2.flow import operation_params

REPO = pathlib.Path(tool_catalog.__file__).parents[3]

# The four runtime seam files that previously carried duplicate literals.
SEAM_FILES = {
    "mcp_adapter": pathlib.Path(mcp_adapter.__file__),
    "http_endpoints_fileops": pathlib.Path(http_models.__file__),
    "operation_params": pathlib.Path(operation_params.__file__),
    "file_ops": pathlib.Path(file_ops.__file__),
}


# --- per-layer: the consumed value IS the declared object -------------------

# (tool, param) -> every runtime site that must resolve the declared default.
DEFAULT_SITES = [
    ("access_read_preview", "lines"),
    ("access_read_tail", "lines"),
    ("access_read_multi", "lines"),
    ("access_read_multi", "full"),
    ("access_search_content", "path"),
    ("access_search_content", "file_pattern"),
    ("access_search_content", "max_results"),
    ("access_search_content", "context_lines"),
    ("access_find", "path"),
    ("access_find", "pattern"),
    ("access_find", "type"),
    ("access_find", "max_results"),
    ("access_tree", "path"),
    ("access_tree", "max_depth"),
]


def _handler_defaults(fn) -> dict:
    return {
        name: p.default
        for name, p in inspect.signature(fn).parameters.items()
        if p.default is not inspect.Parameter.empty
    }


MCP_HANDLER_FOR_TOOL = {
    "access_read_preview": "handle_read_preview",
    "access_read_tail": "handle_read_tail",
    "access_read_multi": "handle_read_multi",
    "access_search_content": "handle_search_content",
    "access_find": "handle_find",
    "access_tree": "handle_tree",
}


HTTP_MODEL_FOR_TOOL = {
    "access_read_preview": "ReadRequest",
    "access_read_tail": "ReadRequest",
    "access_read_multi": "ReadMultiRequest",
    "access_search_content": "SearchContentRequest",
    "access_find": "FindRequest",
    "access_tree": "TreeRequest",
}

M2_PARAMS_FOR_TOOL = {
    "access_read_preview": ("ReadPreviewParams", {"lines"}),
    "access_read_tail": ("ReadTailParams", {"lines"}),
    "access_read_multi": ("ReadMultiParams", {"lines"}),
    "access_search_content": (
        "SearchContentParams",
        {"file_pattern", "max_results", "context_lines"},
    ),
    "access_find": ("FindParams", {"path", "pattern", "type", "max_results"}),
    "access_tree": ("TreeParams", {"max_depth"}),
}

# (tool, param) -> (FileOperations method, argument name).
FILE_OPS_FOR_SITE = {
    ("access_search_content", "file_pattern"): ("search_content", "file_pattern"),
    ("access_search_content", "max_results"): ("search_content", "max_results"),
    ("access_search_content", "context_lines"): ("search_content", "context_lines"),
    ("access_find", "pattern"): ("find", "pattern"),
    ("access_find", "type"): ("find", "type_filter"),
    ("access_find", "max_results"): ("find", "max_results"),
}


def _catalog_schema(tool: str, param: str) -> dict:
    spec = tool_catalog._CATALOG[tool]
    return {**spec["parameters"], **spec.get("mcp_extra_params", {})}[param]


CATALOG_DEFAULTS = [
    (tool, param)
    for tool, spec in tool_catalog._CATALOG.items()
    for param, schema in {**spec["parameters"], **spec.get("mcp_extra_params", {})}.items()
    if "default" in schema
]

# One row per real site that carries a declared default. `catalog` is the
# declared schema value the projections emit; MCP handler defaults are dead on
# the MCP path (the synthetic signature shadows them) but live for direct calls.
DEFAULT_LAYER_SITES = (
    [("catalog", tool, param) for tool, param in CATALOG_DEFAULTS]
    + [("mcp_handler", tool, param) for tool, param in DEFAULT_SITES]
    + [("http_model", tool, param) for tool, param in DEFAULT_SITES]
    + [("m2_params", tool, param) for tool, param in DEFAULT_SITES
       if param in M2_PARAMS_FOR_TOOL[tool][1]]
    + [("file_ops", tool, param) for tool, param in FILE_OPS_FOR_SITE]
)


def _layer_default(layer: str, tool: str, param: str):
    if layer == "catalog":
        return _catalog_schema(tool, param)["default"]
    if layer == "mcp_handler":
        handler = getattr(mcp_adapter.MCPAdapter, MCP_HANDLER_FOR_TOOL[tool])
        return _handler_defaults(handler)[param]
    if layer == "http_model":
        return getattr(http_models, HTTP_MODEL_FOR_TOOL[tool]).model_fields[param].default
    if layer == "m2_params":
        cls = getattr(operation_params, M2_PARAMS_FOR_TOOL[tool][0])
        return {f.name: f for f in dataclasses.fields(cls)}[param].default
    method, argument = FILE_OPS_FOR_SITE[(tool, param)]
    return _handler_defaults(getattr(file_ops.FileOperations, method))[argument]


@pytest.mark.tier_b
@pytest.mark.parametrize(("layer", "tool", "param"), DEFAULT_LAYER_SITES)
def test_layer_default_is_the_declared_object(layer, tool, param) -> None:
    assert _layer_default(layer, tool, param) is tool_catalog.param_default(tool, param)


# --- enum + query length: one declaration, both transports ------------------


def _mcp_constraint(tool: str, param: str, keyword: str):
    """The constraint object the MCP runtime validates with: since BL-165 AP-5
    every MCP handler (direct or wire) validates through the synthetic
    signature built from the manifest's mcp_signature, so the enforced value is
    the manifest param's constraint, not an adapter-local copy."""
    (mp,) = [p for p in mcp_adapter.MANIFEST[tool].mcp_signature if p.name == param]
    return mp.constraints[keyword]


def test_find_type_enum_is_one_object_everywhere() -> None:
    canonical = fileops.FIND_TYPE.values
    assert _mcp_constraint("access_find", "type", "enum") is canonical
    assert http_models.FIND_TYPE_VALUES is canonical
    assert tool_catalog._CATALOG["access_find"]["parameters"]["type"]["enum"] is canonical
    http_literal = http_models.FindRequest.model_fields["type"].annotation
    assert set(typing.get_args(http_literal)) == set(canonical)


def test_query_min_len_is_one_object_everywhere() -> None:
    canonical = fileops.constraint("QUERY_LEN").minimum
    assert _mcp_constraint("access_search_content", "query", "minLength") is canonical
    assert http_models._QUERY_MIN_LEN is canonical
    schema = tool_catalog._CATALOG["access_search_content"]["parameters"]["query"]
    assert schema["minLength"] is canonical


# --- AST sweep: no declared value survives as a literal in the seam ---------


def _declaration_position_literals(path: pathlib.Path) -> set:
    """Constants sitting in a DECLARATION position: a function-signature
    default, an annotated class-attribute default, or a pydantic
    Field(default=/ge=/le=/min_length=/max_length=) keyword.

    Position-aware on purpose. A blanket scan for the value cannot tell a
    re-typed default from an unrelated number -- file_ops slices an edit
    preview with `[:80]`, which is not the `lines` default and must not be
    flagged. These are exactly the positions a declared value may not occupy.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set = set()

    def add(node) -> None:
        if isinstance(node, ast.Constant) and not isinstance(node.value, bool):
            found.add(node.value)

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for d in list(node.args.defaults) + list(node.args.kw_defaults):
                if d is not None:
                    add(d)
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            add(node.value)
            if isinstance(node.value, ast.Call):
                for kw in node.value.keywords:
                    add(kw.value)
        elif isinstance(node, ast.Assign):
            add(node.value)
    return found


@pytest.mark.parametrize("name", sorted(SEAM_FILES))
def test_no_declared_value_survives_in_a_declaration_position(name) -> None:
    """AP-5 acceptance: no enforced-facet value exists as a literal outside
    contracts. Checked where it would matter -- the declaration positions."""
    declared = {
        v for c in fileops.CONSTRAINTS for v in (c.minimum, c.maximum) if v is not None
    }
    declared |= {
        tool_catalog.param_default(tool, param) for tool, param in DEFAULT_SITES
    }
    # 0/1/2/3 and "" are ubiquitous in ordinary code; the per-layer identity
    # tests above are what prove those sites, so exclude them from the sweep.
    declared -= {0, 1, 2, 3, "", ".", "*"}
    suspect = declared & _declaration_position_literals(SEAM_FILES[name])
    assert not suspect, (
        f"{name}: declared value(s) {sorted(map(repr, suspect))} re-typed in a "
        "declaration position -- import them from contracts instead"
    )


def test_find_type_values_are_not_re_typed_in_any_seam_file() -> None:
    """Every seam consumes the canonical entry-type words, none re-types them.

    AP-5 scoped this to the two transports it named and explicitly excluded
    file_ops, which compared `type_filter` against the members inside its walk
    AND used the same words as OUTPUT labels -- one vocabulary in two roles,
    which needed a ruling before it could be collapsed. BL-122 AP-9 got that
    ruling and collapsed it (input comparisons and output labels both bind
    from the contract), so the exclusion is retired and file_ops is swept too.
    """
    members = set(fileops.FIND_TYPE.values) - {"any"}  # 'any' is a common word
    members |= {fileops.ENTRY_TYPE_OTHER}
    for name in sorted(SEAM_FILES):
        tree = ast.parse(SEAM_FILES[name].read_text(encoding="utf-8"))
        literals = {
            n.value
            for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)
        }
        found = members & literals
        assert not found, f"{name}: re-typed entry-type word(s) {sorted(found)}"
