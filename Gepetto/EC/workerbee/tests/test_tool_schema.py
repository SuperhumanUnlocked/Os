# ---
# Header_Standard: "V1.4"
# Title: "S5 Tool Schema Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.Tests.ToolSchema"
# FilePath: "Gepetto/EC/workerbee/tests/test_tool_schema.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Unit tests for tool schema contract: OpenAI format validity,
#   subset filtering, governance field exclusion, HTTP endpoint lookup.
# DocID: "wb-test-toolschema-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.ToolSchema"
# DependsOn:
#   - "pip:pytest@8.0.0"
# ---

"""
Tests for Tool Schema Contract

Coverage:
  - format_openai_tools → valid JSON Schema
  - Subset filtering excludes denied tools
  - Governance fields not in LLM output
"""

import json

import pytest

from Gepetto.EC.workerbee.tool_schema import (
    ALL_TOOL_NAMES,
    CANONICAL_TOOLS,
    WRITE_TOOL_NAMES,
    format_openai_tools,
    get_http_endpoint,
)
from Gepetto.EC.file_service.adapters.http_endpoints_fileops import ReadRangeRequest


# ============================================================================
# Test #1: format_openai_tools produces valid OpenAI tool format
# ============================================================================


class TestFormatOpenAITools:
    """Verify OpenAI Function Calling format compliance."""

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
        """Full output can be serialized to JSON without error."""
        tools = format_openai_tools()
        serialized = json.dumps(tools)
        assert len(serialized) > 100


# ============================================================================
# Test #2: Subset filtering
# ============================================================================


class TestSubsetFiltering:
    """Verify tool subset filtering for permission-based exposure."""

    def test_subset_returns_only_requested(self):
        """Only requested tools appear in output."""
        subset = ["access_list", "access_tree"]
        tools = format_openai_tools(tool_names=subset)
        names = [t["function"]["name"] for t in tools]
        assert sorted(names) == sorted(subset)

    def test_subset_excludes_others(self):
        """Tools not in subset are excluded."""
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
    """Verify HTTP endpoint resolution for tool execution."""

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
    """Verify enriched tool descriptions."""

    def test_all_11_tools_have_descriptions(self):
        """All 11 canonical tools have non-empty descriptions."""
        assert len(CANONICAL_TOOLS) == 11
        for name, defn in CANONICAL_TOOLS.items():
            assert len(defn["description"]) > 20, f"{name} description too short"

    def test_read_tools_mention_workspace_root(self):
        """Read tools reference workspace root for path clarity."""
        workspace_tools = [
            "access_list", "access_read_preview", "access_tree",
            "access_search_content",
        ]
        for name in workspace_tools:
            desc = CANONICAL_TOOLS[name]["description"]
            assert "workspace root" in desc.lower(), (
                f"{name} description should mention workspace root"
            )

    def test_write_tools_mention_workspace_root(self):
        """Write tools reference workspace root for path clarity."""
        for name in ["access_write", "access_append", "access_edit", "access_delete"]:
            desc = CANONICAL_TOOLS[name]["description"]
            assert "workspace root" in desc.lower(), (
                f"{name} description should mention workspace root"
            )

    def test_access_tree_mentions_start_here(self):
        """access_tree description guides worker to use it first."""
        desc = CANONICAL_TOOLS["access_tree"]["description"]
        assert "start here" in desc.lower() or "first" in desc.lower()

    def test_access_read_multi_mentions_max_files(self):
        """access_read_multi states the 50-file limit."""
        desc = CANONICAL_TOOLS["access_read_multi"]["description"]
        assert "50" in desc


# ============================================================================
# ALL_TOOL_NAMES consistency
# ============================================================================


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
        """All 4 mutating tools are in WRITE_TOOL_NAMES."""
        expected = {"access_write", "access_append", "access_edit", "access_delete"}
        assert WRITE_TOOL_NAMES == expected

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
        assert len(read_tools) == 7  # 11 total - 4 write = 7 read
        for name in read_tools:
            assert name not in WRITE_TOOL_NAMES


# ============================================================================
# Tools: access_edit, access_delete
# ============================================================================


class TestAccessEditTool:
    """Verify access_edit tool definition."""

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
        """access_edit appears in OpenAI formatted output."""
        tools = format_openai_tools()
        names = [t["function"]["name"] for t in tools]
        assert "access_edit" in names

    def test_edits_items_in_openai_format(self):
        """OpenAI format preserves items schema for edits array."""
        tools = format_openai_tools(tool_names=["access_edit"])
        props = tools[0]["function"]["parameters"]["properties"]
        assert "items" in props["edits"]


class TestAccessDeleteTool:
    """Verify access_delete tool definition."""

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
        """access_delete appears in OpenAI formatted output."""
        tools = format_openai_tools()
        names = [t["function"]["name"] for t in tools]
        assert "access_delete" in names

    def test_total_tool_count_is_11(self):
        """With edit and delete, total canonical tools = 11."""
        assert len(CANONICAL_TOOLS) == 11
        tools = format_openai_tools()
        assert len(tools) == 11


# ============================================================================
# Contract: worker tool-schema params == HTTP request DTO fields (BL-064)
# ============================================================================
# Guards against tool-schema <-> endpoint drift: the worker advertised
# access_read_range as start_line/end_line while the endpoint validated
# start/end, so the LLM-correct call hit HTTP 422 before any governance step.
# This test fails on that drift. AP-3 generalizes it to all tools via an
# explicit {endpoint: request_model} registry.


class TestToolSchemaEndpointContract:
    """Worker-advertised tool params must match the endpoint's request DTO."""

    def test_read_range_params_match_dto(self):
        defn = CANONICAL_TOOLS["access_read_range"]
        advertised = set(defn["parameters"]) - set(defn["governance_fields"])
        dto_fields = set(ReadRangeRequest.model_fields) - {"client_id"}
        assert advertised == dto_fields, (
            f"access_read_range advertises {advertised}, endpoint expects {dto_fields}"
        )

    def test_read_range_required_matches_dto(self):
        defn = CANONICAL_TOOLS["access_read_range"]
        required = set(defn["required"]) - set(defn["governance_fields"])
        dto_required = {
            name
            for name, field in ReadRangeRequest.model_fields.items()
            if field.is_required() and name != "client_id"
        }
        assert required == dto_required, (
            f"access_read_range required={required}, endpoint required={dto_required}"
        )
