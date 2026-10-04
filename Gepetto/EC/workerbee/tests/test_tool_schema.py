"""Tests for the tool-schema contract: OpenAI format, subset filtering, governance-field exclusion."""

import hashlib
import json

import pytest

from Gepetto.EC.file_service.adapters.http_endpoints_fileops import (
    DeleteRequest,
    EditRangeRequest,
    EditRequest,
    FindRequest,
    ListRequest,
    MoveRequest,
    ReadFileRequest,
    ReadMultiRequest,
    ReadRangeRequest,
    ReadRequest,
    SearchContentRequest,
    StatRequest,
    TreeRequest,
    WriteRequest,
)
from Gepetto.EC.workerbee.tool_schema import (
    _PROJECTED_FACET_KEYWORDS,
    ALL_TOOL_NAMES,
    CANONICAL_TOOLS,
    WRITE_TOOL_NAMES,
    format_openai_tools,
    get_http_endpoint,
)

# ============================================================================
# Test #1: format_openai_tools produces valid OpenAI tool format
# ============================================================================


class TestFormatOpenAITools:

    def test_all_tools_formatted(self):
        """All canonical tools appear in output when no filter given."""
        tools = format_openai_tools()
        names = [t["function"]["name"] for t in tools]
        for canonical_name in CANONICAL_TOOLS:
            assert canonical_name in names, f"Missing tool: {canonical_name}"

    def test_tool_structure_valid(self):
        """Each tool has type/function/name/description/parameters."""
        tools = format_openai_tools()
        for tool in tools:
            assert tool["type"] == "function"
            fn = tool["function"]
            assert "name" in fn
            assert "description" in fn
            assert isinstance(fn["description"], str)
            assert len(fn["description"]) > 0
            params = fn["parameters"]
            assert params["type"] == "object"
            assert "properties" in params
            assert "required" in params
            assert isinstance(params["required"], list)

    def test_parameters_have_type_and_description(self):
        """Every parameter has type and description fields."""
        tools = format_openai_tools()
        for tool in tools:
            props = tool["function"]["parameters"]["properties"]
            for param_name, param_def in props.items():
                assert "type" in param_def, f"{tool['function']['name']}.{param_name} missing type"
                assert "description" in param_def, f"{tool['function']['name']}.{param_name} missing description"

    def test_array_params_have_items(self):
        """Array-typed parameters include items schema."""
        tools = format_openai_tools()
        for tool in tools:
            props = tool["function"]["parameters"]["properties"]
            for param_name, param_def in props.items():
                if param_def["type"] == "array":
                    assert "items" in param_def, (
                        f"{tool['function']['name']}.{param_name} is array but missing items"
                    )

    def test_output_is_json_serializable(self):
        tools = format_openai_tools()
        serialized = json.dumps(tools)
        assert len(serialized) > 100


# ============================================================================
# Test #2: Subset filtering
# ============================================================================


class TestSubsetFiltering:
    """Verify tool subset filtering for permission-based exposure."""

    def test_subset_returns_only_requested(self):
        subset = ["access_list", "access_tree"]
        tools = format_openai_tools(tool_names=subset)
        names = [t["function"]["name"] for t in tools]
        assert sorted(names) == sorted(subset)

    def test_subset_excludes_others(self):
        subset = ["access_list"]
        tools = format_openai_tools(tool_names=subset)
        names = [t["function"]["name"] for t in tools]
        assert "access_read_preview" not in names
        assert "access_search_content" not in names

    def test_empty_subset_returns_empty(self):
        """Empty tool_names list returns empty output."""
        tools = format_openai_tools(tool_names=[])
        assert tools == []

    def test_unknown_tool_in_subset_ignored(self):
        """Unknown tool names in subset are silently ignored."""
        tools = format_openai_tools(tool_names=["access_list", "nonexistent_tool"])
        names = [t["function"]["name"] for t in tools]
        assert names == ["access_list"]

    def test_none_returns_all(self):
        """None as tool_names returns all tools."""
        tools = format_openai_tools(tool_names=None)
        assert len(tools) == len(CANONICAL_TOOLS)


# ============================================================================
# Test #3: Governance fields excluded from LLM output
# ============================================================================


class TestGovernanceFieldExclusion:
    """Verify governance fields (client_id etc.) never reach the LLM."""

    GOVERNANCE_FIELDS = {"client_id", "session_id"}

    def test_no_governance_fields_in_formatted_output(self):
        """Governance fields must not appear as parameters in OpenAI format."""
        tools = format_openai_tools()
        for tool in tools:
            props = tool["function"]["parameters"]["properties"]
            for gov_field in self.GOVERNANCE_FIELDS:
                assert gov_field not in props, (
                    f"Governance field '{gov_field}' exposed in "
                    f"{tool['function']['name']}"
                )

    def test_canonical_tools_declare_governance_fields(self):
        """Every canonical tool must declare its governance_fields."""
        for name, defn in CANONICAL_TOOLS.items():
            assert "governance_fields" in defn, (
                f"Tool '{name}' missing governance_fields declaration"
            )
            assert isinstance(defn["governance_fields"], list)

    def test_client_id_is_governance_for_all_tools(self):
        """client_id must be a governance field on every tool."""
        for name, defn in CANONICAL_TOOLS.items():
            assert "client_id" in defn["governance_fields"], (
                f"Tool '{name}' missing client_id in governance_fields"
            )


# ============================================================================
# HTTP endpoint lookup
# ============================================================================


class TestHTTPEndpointLookup:

    def test_known_tool_returns_endpoint(self):
        endpoint, method = get_http_endpoint("access_list")
        assert endpoint == "/access_list"
        assert method == "POST"

    def test_unknown_tool_returns_none(self):
        endpoint, method = get_http_endpoint("nonexistent_tool")
        assert endpoint is None
        assert method is None

    def test_all_tools_have_endpoints(self):
        """Every canonical tool has a resolvable HTTP endpoint."""
        for name in CANONICAL_TOOLS:
            endpoint, method = get_http_endpoint(name)
            assert endpoint is not None, f"Tool '{name}' has no endpoint"
            assert method is not None, f"Tool '{name}' has no method"
            assert endpoint.startswith("/"), f"Tool '{name}' endpoint missing leading /"


# ============================================================================
# Enhanced Tool Descriptions
# ============================================================================


class TestEnhancedDescriptions:

    def test_all_16_tools_have_descriptions(self):
        """All 16 canonical tools have non-empty descriptions."""
        assert len(CANONICAL_TOOLS) == 16
        for name, defn in CANONICAL_TOOLS.items():
            assert len(defn["description"]) > 20, f"{name} description too short"

    # The three tests below were INVERTED at BL-123 AP-4a. They previously
    # required every tool description to repeat "workspace root" and required
    # access_tree to advertise itself as the first step. Both requirements are
    # now defects, not guarantees:
    #
    #   - the root repetition cost 14 copies on every turn of a fact the system
    #     prompt states once, and it went stale the moment the governance root
    #     stopped being the repo (it is `d:\`), which is R1/R2 in the baseline
    #     classification -- both gate models rewrote operator paths;
    #   - "start here" taught the tree-first habit that produced the measured
    #     exploration waste (R6, 30B: 5 of 12 tasks in band).
    #
    # They are kept as guards in the reversed direction so the old world cannot
    # return quietly.

    def test_no_tool_description_repeats_the_workspace_root(self):
        """Path form is taught once in the system prompt, not 14 times here."""
        for name, defn in CANONICAL_TOOLS.items():
            assert "workspace root" not in defn["description"].lower(), (
                f"{name} repeats the path-form rule; it belongs in the prompt"
            )

    def test_access_tree_does_not_advertise_itself_as_the_first_step(self):
        """Direct-call-first: tree is for a genuinely unknown structure."""
        desc = CANONICAL_TOOLS["access_tree"]["description"].lower()
        assert "start here" not in desc
        assert "genuinely unknown" in desc

    def test_access_read_multi_file_cap_is_carried_by_the_facet(self):
        """The 50-file cap is DECLARED, so the prose must not restate it.

        maxItems reaches both wires (BL-122 AP-4 lossless projection), so the
        model gets the number from the schema; repeating it in prose was the
        same duplication the AP-3 deletion wave removed from the params, left
        for this WO because it sat in a tool-level text.
        """
        defn = CANONICAL_TOOLS["access_read_multi"]
        assert defn["parameters"]["paths"]["maxItems"] == 50
        assert "50" not in defn["description"]


# ============================================================================
# ALL_TOOL_NAMES consistency
# ============================================================================


class TestWorkerProjectionByteIdentical:
    """STOP guard: the worker OpenAI projection cannot drift silently.

    The hash is frozen against the CURRENT declared truth; a diff is a finding
    unless it is a declared projection change, in which case rebase it here
    with the reason.

    BL-122 AP-4 REVERSED this class's original premise. It previously asserted
    `default` must NEVER reach the worker wire ("defaults are worker-invisible",
    AP-3b): defaults existed only to regenerate the MCP signature. AP-4 makes
    both projections lossless -- the worker now carries every canonical facet
    the catalog declares, `default` included -- so the old guard was inverted
    into test_declared_facets_reach_the_worker_wire below. This was a WO-level
    decision, not a test that had gone stale.
    """

    # sha256 of json.dumps(format_openai_tools(), sort_keys=True).
    # Rebased at BL-122 AP-4: the projection now also copies default, enum,
    # minimum/maximum and minItems/maxItems from the catalog.
    # Rebased again at AP-5 by exactly one declared change: the catalog now
    # declares QUERY_LEN on access_search_content.query, so the worker wire
    # carries "minLength": 1 (no maxLength -- the constraint is open-ended).
    # Rebased at BL-123 AP-3, the deletion wave: 12 parameter descriptions
    # dropped the parenthetical that hand-repeated an EMITTED facet
    # (default/minimum/maximum/minLength/minItems/maxItems/enum), and two tool
    # texts gained a real missing fact (access_read byte budget, read_multi
    # batch cap). Prose only -- no facet, name, type or required list moved.
    # Rebased at BL-123 AP-4a: D10 source unification. All 14 canonical tool
    # texts rewritten so the MCP docstring is a verbatim sentence subset of the
    # worker text, and root-assuming phrasing removed (path form is taught once
    # in the system prompt, not repeated per tool). Prose only, again.
    # Rebased at BL-123 AP-4 addendum v4.1: cross-tool selection clause removed
    # from access_read, access_write reduced to mechanics (the rule is a prompt
    # invariant), access_stat gained the exists:false trap, and two path params
    # dropped the origin word 'workspace' (origin is the prompt's, form is the
    # schema's). Prose only.
    # Rebased at BL-077 AP-7.1 by exactly one declared change: access_find now
    # states its matching semantics. The worker text and the pattern param both
    # gained "matched case-insensitively ... returned paths preserve actual
    # casing", because the behaviour changed underneath them (fnmatchcase on
    # casefolded operands) and a model cannot infer a fold from a glob. Prose
    # only -- no facet, name, type or required list moved.
    # Rebased at BL-084 AP-3 (WO-3-C) by the one change this baseline exists
    # to make visible: the channel gained TWO TOOLS. access_edit_range and
    # access_move enter the worker projection under PL R7, the MK grant AP-1
    # deliberately withheld -- so unlike every rebase above, this one is not
    # prose. No existing tool's text, facet, name, type or required list
    # moved; the digest changes because the SET does.
    # Rebased at BL-128 AP-4 (WO-4-B) by one declared prose change:
    # access_search_content.file_pattern gained "matched case-insensitively"
    # because search now casefolds (D11). No facet, name, type or required
    # list moved.
    _BASELINE_SHA256 = "0bc378486bbd82e2a5b37073b18e8a6881384fa5b1e558d5caab593d311125f5"

    def test_projection_bytes_unchanged(self):
        blob = json.dumps(format_openai_tools(), sort_keys=True)
        assert hashlib.sha256(blob.encode()).hexdigest() == self._BASELINE_SHA256

    def test_declared_facets_reach_the_worker_wire(self):
        """Inverse of the retired no-default guard: every facet the catalog
        declares for a worker-visible param must appear, with the same value."""
        emitted = {t["function"]["name"]: t["function"]["parameters"]["properties"]
                   for t in format_openai_tools()}
        checked = 0
        for name, defn in CANONICAL_TOOLS.items():
            for param, detail in defn["parameters"].items():
                prop = emitted[name][param]
                for keyword in _PROJECTED_FACET_KEYWORDS:
                    if keyword in detail:
                        assert prop[keyword] == detail[keyword], f"{name}.{param}.{keyword}"
                        checked += 1
        assert checked > 20, f"suspiciously few facets checked ({checked})"

    def test_named_facet_sites_on_the_worker_wire(self):
        emitted = {t["function"]["name"]: t["function"]["parameters"]["properties"]
                   for t in format_openai_tools()}
        lines = emitted["access_read_preview"]["lines"]
        assert lines["default"] == 80 and lines["minimum"] == 1 and lines["maximum"] == 500
        paths = emitted["access_read_multi"]["paths"]
        assert paths["minItems"] == 1 and paths["maxItems"] == 50
        assert emitted["access_find"]["type"]["enum"] == ("any", "file", "directory")

    def test_worker_never_sees_mcp_only_params(self):
        """Losslessness must not widen the worker's parameter set."""
        emitted = {t["function"]["name"]: t["function"]["parameters"]["properties"]
                   for t in format_openai_tools()}
        assert "context_lines" not in emitted["access_search_content"]
        assert "exclude_patterns" not in emitted["access_tree"]

    def test_governance_fields_still_absent(self):
        blob = json.dumps(format_openai_tools())
        assert "client_id" not in blob and "session_id" not in blob


class TestAllToolNames:
    """Verify ALL_TOOL_NAMES is consistent with CANONICAL_TOOLS."""

    def test_matches_canonical_keys(self):
        assert ALL_TOOL_NAMES == sorted(CANONICAL_TOOLS.keys())

    def test_is_sorted(self):
        assert ALL_TOOL_NAMES == sorted(ALL_TOOL_NAMES)


# ============================================================================
# WRITE_TOOL_NAMES
# ============================================================================


class TestWriteToolNames:
    """Verify WRITE_TOOL_NAMES constant for write-ops counter (INV-2)."""

    def test_contains_all_write_tools(self):
        """All 4 mutating tools are in WRITE_TOOL_NAMES.

        Equality guard: WRITE_TOOL_NAMES is now DERIVED from the
        capability manifest's mcp_hint. This pins the derivation to the
        hardcoded set. A divergence here means the hardcode had
        drifted from mcp_hint -> STOP and report as a finding, do not "fix".
        """
        expected = {
            "access_write", "access_append", "access_edit", "access_delete",
            # BL-084 AP-3: both are `destructive` in the catalog and both are
            # now on this channel, so the per-task write-ops counter must see
            # them. A granted write verb missing from this set would be a
            # governed mutation the budget never counted.
            "access_edit_range", "access_move",
        }
        assert WRITE_TOOL_NAMES == expected

    def test_derived_from_manifest_mcp_hint(self):
        """WRITE_TOOL_NAMES equals the manifest's write|destructive tools, as
        restricted to this channel.

        mcp_hint is a property of a TOOL, not of a channel, so the manifest
        answers for every declared tool -- including MCP-only ones the worker
        holds no grant for (BL-084 AP-1: access_edit_range). The counter this
        set feeds can only ever count tools the worker can call, so the
        intersection is the honest set. The derivation is still single-sourced
        from mcp_hint; only the channel filter is applied on top.
        """
        from Gepetto.EC.contracts.capability_manifest import MANIFEST

        derived = frozenset(
            name
            for name, cap in MANIFEST.items()
            if cap.mcp_hint in ("write", "destructive")
        )
        assert WRITE_TOOL_NAMES == derived & frozenset(CANONICAL_TOOLS)
        # Empty since BL-084 AP-3: every write-hinted tool is now on this
        # channel, so the intersection and the derivation coincide. The filter
        # stays because it is what keeps the counter honest the next time a
        # tool is declared without a worker grant.
        assert derived - WRITE_TOOL_NAMES == set()

    def test_is_frozenset(self):
        """WRITE_TOOL_NAMES is immutable."""
        assert isinstance(WRITE_TOOL_NAMES, frozenset)

    def test_all_write_tools_exist_in_canonical(self):
        """Every write tool name exists as a canonical tool."""
        for name in WRITE_TOOL_NAMES:
            assert name in CANONICAL_TOOLS, f"Write tool '{name}' not in CANONICAL_TOOLS"

    def test_read_tools_not_in_write_names(self):
        """Read-only tools must not appear in WRITE_TOOL_NAMES."""
        read_tools = set(CANONICAL_TOOLS.keys()) - WRITE_TOOL_NAMES
        assert len(read_tools) == 10  # 16 total - 6 write = 10 read
        for name in read_tools:
            assert name not in WRITE_TOOL_NAMES


# ============================================================================
# Tools: access_edit, access_delete
# ============================================================================


class TestAccessEditTool:

    def test_endpoint(self):
        endpoint, method = get_http_endpoint("access_edit")
        assert endpoint == "/access_edit"
        assert method == "POST"

    def test_has_edits_array_param(self):
        """access_edit has an array parameter 'edits' with object items."""
        defn = CANONICAL_TOOLS["access_edit"]
        edits_param = defn["parameters"]["edits"]
        assert edits_param["type"] == "array"
        assert "items" in edits_param
        assert edits_param["items"]["type"] == "object"

    def test_has_dry_run_param(self):
        """access_edit has a boolean dry_run parameter."""
        defn = CANONICAL_TOOLS["access_edit"]
        assert defn["parameters"]["dry_run"]["type"] == "boolean"

    def test_required_params(self):
        """path and edits are required, dry_run is optional."""
        defn = CANONICAL_TOOLS["access_edit"]
        assert "path" in defn["required"]
        assert "edits" in defn["required"]
        assert "dry_run" not in defn["required"]

    def test_description_mentions_dry_run(self):
        """Description explains dry_run behavior."""
        desc = CANONICAL_TOOLS["access_edit"]["description"]
        assert "dry_run" in desc.lower() or "preview" in desc.lower()

    def test_openai_format_includes_edit(self):
        tools = format_openai_tools()
        names = [t["function"]["name"] for t in tools]
        assert "access_edit" in names

    def test_edits_items_in_openai_format(self):
        """OpenAI format preserves items schema for edits array."""
        tools = format_openai_tools(tool_names=["access_edit"])
        props = tools[0]["function"]["parameters"]["properties"]
        assert "items" in props["edits"]


class TestAccessDeleteTool:

    def test_endpoint(self):
        endpoint, method = get_http_endpoint("access_delete")
        assert endpoint == "/access_delete"
        assert method == "POST"

    def test_required_params(self):
        """path is required."""
        defn = CANONICAL_TOOLS["access_delete"]
        assert defn["required"] == ["path"]

    def test_only_path_param(self):
        """access_delete has only the path parameter."""
        defn = CANONICAL_TOOLS["access_delete"]
        assert list(defn["parameters"].keys()) == ["path"]

    def test_openai_format_includes_delete(self):
        tools = format_openai_tools()
        names = [t["function"]["name"] for t in tools]
        assert "access_delete" in names

    def test_total_tool_count_is_16(self):
        """Whole-file read; access_stat; access_find; and at BL-084 AP-3 the
        two governed write verbs MK granted (PL R7) -> total = 16."""
        assert len(CANONICAL_TOOLS) == 16
        tools = format_openai_tools()
        assert len(tools) == 16


class TestAccessReadTool:
    """Whole-file read (access_read) is now projected onto the
    worker channel, so the worker LLM can select it. The byte-cap governance
    (max_bytes==0 -> DEFAULT_BYTE_CEILING) is proven transport-neutrally in
    file_service/tests/test_file_ops.py (read_file byte-ceiling tests); here we
    pin only that the worker channel exposes the tool and its endpoint."""

    def test_present_in_canonical_tools(self):
        """access_read is worker-selectable (in CANONICAL_TOOLS)."""
        assert "access_read" in CANONICAL_TOOLS

    def test_has_non_empty_description(self):
        """The worker_description was populated (was None)."""
        defn = CANONICAL_TOOLS["access_read"]
        assert isinstance(defn["description"], str) and len(defn["description"]) > 20

    def test_only_path_param_required(self):
        """access_read takes a single required path parameter."""
        defn = CANONICAL_TOOLS["access_read"]
        assert defn["required"] == ["path"]
        assert list(defn["parameters"].keys()) == ["path"]

    def test_endpoint(self):
        endpoint, method = get_http_endpoint("access_read")
        assert endpoint == "/access_read"
        assert method == "POST"

    def test_openai_format_includes_read(self):
        tools = format_openai_tools()
        names = [t["function"]["name"] for t in tools]
        assert "access_read" in names


# ============================================================================
# Contract: worker tool-schema params <-> HTTP request DTOs (all tools)
# ============================================================================
# Guards the whole tool-schema <-> endpoint drift class. For every canonical
# tool two failure modes are pinned: (1) a tool must not advertise a param its
# endpoint DTO rejects -- access_read_range once advertised start_line/end_line
# while the DTO validated start/end, so the LLM-correct call hit HTTP 422 before
# any governance step; (2) every required DTO field must be advertised as
# required, or the model omits it -> 422. Optional DTO fields (with defaults)
# may be withheld from the model, so the checks are subset-based, not equality.
#
# The single hand-maintained link is the {endpoint: DTO} registry; FastAPI
# routes are deliberately NOT introspected (a test must not re-implement the
# framework). A new tool with no registry entry fails the coverage test.

_ENDPOINT_DTO = {
    "/access_list": ListRequest,
    "/access_read": ReadFileRequest,
    "/access_stat": StatRequest,
    "/access_find": FindRequest,
    "/access_read_preview": ReadRequest,
    "/access_read_tail": ReadRequest,
    "/access_read_range": ReadRangeRequest,
    "/access_tree": TreeRequest,
    "/access_search_content": SearchContentRequest,
    "/access_read_multi": ReadMultiRequest,
    "/access_write": WriteRequest,
    "/access_append": WriteRequest,
    "/access_edit": EditRequest,
    "/access_edit_range": EditRangeRequest,
    "/access_move": MoveRequest,
    "/access_delete": DeleteRequest,
}

# Only unambiguous scalar annotations are type-checked; parametrized/optional
# annotations (list[str], list[EditItem], ...) are skipped rather than parsed --
# a contract test must not grow its own type system.
_PY_TO_JSON = {str: "string", int: "integer", bool: "boolean", float: "number"}


def _advertised(defn):
    return set(defn["parameters"]) - set(defn.get("governance_fields", []))


def _dto_fields(model):
    return set(model.model_fields) - {"client_id"}


def _dto_required(model):
    return {
        name
        for name, field in model.model_fields.items()
        if field.is_required() and name != "client_id"
    }


class TestToolSchemaEndpointContract:
    """Every worker-advertised param must be accepted by its endpoint DTO, and
    every required DTO field must be advertised as required."""

    def test_every_tool_has_a_registered_endpoint(self):
        for name, defn in CANONICAL_TOOLS.items():
            assert defn["http_endpoint"] in _ENDPOINT_DTO, (
                f"{name}: endpoint {defn['http_endpoint']} missing from _ENDPOINT_DTO"
            )

    def test_registry_endpoints_exist_in_schema(self):
        schema_endpoints = {d["http_endpoint"] for d in CANONICAL_TOOLS.values()}
        for endpoint in _ENDPOINT_DTO:
            assert endpoint in schema_endpoints, (
                f"registry endpoint {endpoint} has no CANONICAL_TOOLS tool"
            )

    @pytest.mark.parametrize("name", sorted(CANONICAL_TOOLS))
    def test_advertised_params_accepted_by_dto(self, name):
        defn = CANONICAL_TOOLS[name]
        model = _ENDPOINT_DTO[defn["http_endpoint"]]
        rejected = _advertised(defn) - _dto_fields(model)
        assert not rejected, f"{name} advertises params the DTO rejects: {rejected}"

    @pytest.mark.parametrize("name", sorted(CANONICAL_TOOLS))
    def test_required_dto_fields_advertised_required(self, name):
        defn = CANONICAL_TOOLS[name]
        model = _ENDPOINT_DTO[defn["http_endpoint"]]
        adv_required = set(defn.get("required", [])) - set(defn.get("governance_fields", []))
        missing = _dto_required(model) - adv_required
        assert not missing, (
            f"{name} omits required DTO fields from schema required: {missing}"
        )

    @pytest.mark.parametrize("name", sorted(CANONICAL_TOOLS))
    def test_advertised_scalar_types_match_dto(self, name):
        defn = CANONICAL_TOOLS[name]
        model = _ENDPOINT_DTO[defn["http_endpoint"]]
        for param, spec in defn["parameters"].items():
            if param not in model.model_fields:
                continue
            expected = _PY_TO_JSON.get(model.model_fields[param].annotation)
            schema_type = spec.get("type")
            if expected is None or schema_type is None:
                continue
            assert schema_type == expected, (
                f"{name}.{param}: schema type {schema_type!r}, DTO expects {expected!r}"
            )


def test_an_injected_tool_table_drives_endpoint_and_schema() -> None:
    """BL-165 AP-5 seam: lookup and schema read an injected tool table
    (a test catalog copy); the default stays CANONICAL_TOOLS."""
    from Gepetto.EC.contracts import tool_catalog
    from Gepetto.EC.workerbee.tool_executor import execute_tool_call
    from Gepetto.EC.workerbee.tool_schema import get_http_endpoint

    catalog = dict(tool_catalog._CATALOG)
    catalog["probe_run"] = dict(catalog["access_stat"], http_endpoint="/probe_run")
    tools = tool_catalog.worker_canonical(catalog)

    assert get_http_endpoint("probe_run", tools) == ("/probe_run", "POST")
    assert get_http_endpoint("probe_run") == (None, None)
    names = [t["function"]["name"] for t in format_openai_tools(["probe_run"], tools=tools)]
    assert names == ["probe_run"]

    posted: list[str] = []

    class _Resp:
        status_code = 403
        text = '{"status": "denied", "reason": "cluster_not_granted"}'

        @staticmethod
        def json():
            return {"status": "denied", "reason": "cluster_not_granted"}

    def _post(url, **_kwargs):
        posted.append(url)
        return _Resp()

    execute_tool_call("probe_run", {"path": "x"}, "http://s1", "t", 1000,
                      post_fn=_post, tools=tools)
    assert posted == ["http://s1/probe_run"]
