# ---
# Header_Standard: "V1.4"
# Title: "Action Registry Tests"
# DocType: "Code"
# CodeType: "Tests"
# System: "Gepetto"
# Component: "Gepetto.M2.Flow.ActionRegistry.Tests"
# FilePath: "Gepetto/M2/flow/tests/test_action_registry.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Tests for the action classification registry: key set,
#   name/key consistency, READ/WRITE partition, params_type hierarchy,
#   and the MCP-annotations <= registry cross-check.
# DocID: "bl070-action-registry-tests-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Flow.ActionRegistry"
#   - "Gepetto.M2.Flow.OperationParams"
# DependsOn:
#   - "pip:pytest"
# ---

from __future__ import annotations

import dataclasses

import pytest

from Gepetto.M2.flow import operation_params as op
from Gepetto.M2.flow.action_registry import REGISTRY, ActionCategory

EXPECTED_READ_ACTIONS = {
    "read", "stat", "find", "list", "read_preview", "read_tail", "read_range",
    "search_content", "read_multi", "tree", "edit_dry_run",
}
EXPECTED_WRITE_ACTIONS = {
    "write", "append", "edit", "edit_range", "delete", "move",
}


def test_registry_key_set() -> None:
    """REGISTRY contains exactly the 17 routable actions."""
    assert set(REGISTRY.keys()) == EXPECTED_READ_ACTIONS | EXPECTED_WRITE_ACTIONS
    assert len(REGISTRY) == 17


def test_spec_name_matches_key() -> None:
    """ActionSpec.name equals its registry key (no name drift)."""
    for key, spec in REGISTRY.items():
        assert spec.name == key


def test_read_write_partition() -> None:
    """Category partition is exactly 11 read / 6 write."""
    read = {k for k, s in REGISTRY.items() if s.category is ActionCategory.READ}
    write = {k for k, s in REGISTRY.items() if s.category is ActionCategory.WRITE}
    assert read == EXPECTED_READ_ACTIONS
    assert write == EXPECTED_WRITE_ACTIONS
    assert len(read) == 11
    assert len(write) == 6


def test_params_type_matches_category() -> None:
    """params_type is an OperationParams subclass on the correct side."""
    for spec in REGISTRY.values():
        assert issubclass(spec.params_type, op.OperationParams)
        if spec.category is ActionCategory.READ:
            assert issubclass(spec.params_type, op.ReadParams)
            assert not issubclass(spec.params_type, op.WriteParams)
        else:
            assert issubclass(spec.params_type, op.WriteParams)
            assert not issubclass(spec.params_type, op.ReadParams)


def test_write_and_append_share_params_type() -> None:
    """write and append both map to WriteContentParams (mode in action string)."""
    assert REGISTRY["write"].params_type is op.WriteContentParams
    assert REGISTRY["append"].params_type is op.WriteContentParams


def test_action_spec_is_frozen() -> None:
    """ActionSpec is immutable (frozen dataclass)."""
    spec = REGISTRY["read"]
    with pytest.raises(dataclasses.FrozenInstanceError):
        spec.name = "mutated"  # type: ignore[misc]


def test_mcp_tools_are_registry_subset() -> None:
    """The MCP file tools are a strict subset of the registry actions.

    The 16 file tools (mcp tools minus the poll meta-tool) map to registry
    actions by short name. edit_dry_run is the dry_run flag on access_edit,
    not its own MCP tool, so it lives in the registry only -- access_edit_range
    and access_move both carry their dry_run in-band and therefore need no
    such registry twin.
    """
    from Gepetto.EC.contracts.tool_catalog import mcp_tool_names

    mcp_file_tools = {
        name[len("access_"):]
        for name in mcp_tool_names()
        if name != "access_poll"
    }
    assert mcp_file_tools <= set(REGISTRY.keys())
    assert len(mcp_file_tools) == 16
    assert "edit_dry_run" in REGISTRY
    assert "edit_dry_run" not in mcp_file_tools
