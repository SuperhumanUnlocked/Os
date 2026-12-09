"""Schema fingerprint: stable on identical state, moves on any facet change."""

from __future__ import annotations

import json
import logging

import pytest
from fastmcp import FastMCP
from fastmcp.tools import Tool

from os_organism.EC.contracts import tool_catalog
from os_organism.EC.file_service.adapters import mcp_adapter

pytestmark = pytest.mark.os_organism_proof("shared.tool_catalog_contract.wiring")


class _Spy:
    def __getattr__(self, _n):
        return lambda *a, **k: {}


def _built() -> list[Tool]:
    """The registered Tool handles -- what the projection functions consume."""
    return mcp_adapter.register_tools(FastMCP("Gepetto Access Service"), _Spy(), mcp_adapter.channel_tools())


def _param_schema(tool: str, param: str) -> dict:
    spec = tool_catalog._CATALOG[tool]
    for bucket in ("parameters", "mcp_extra_params"):
        if param in spec.get(bucket, {}):
            return spec[bucket][param]
    raise KeyError(f"{tool}.{param}")


# --- stability --------------------------------------------------------------


@pytest.mark.tier_b
def test_fingerprint_is_stable_across_two_builds() -> None:
    # The catalog baseline the sensitivity variations below move away from;
    # monkeypatch restores it, so the stable hash proves no build nondeterminism.
    assert _param_schema("access_read_preview", "lines")["maximum"] == 500
    assert mcp_adapter.schema_fingerprint(_built()) == mcp_adapter.schema_fingerprint(
        _built()
    )


@pytest.mark.tier_b
def test_projection_is_canonically_ordered() -> None:
    """Tool order and key order are fixed, so the hash cannot move on a
    dict-ordering accident."""
    projection = mcp_adapter.tools_list_projection(_built())
    names = [t["name"] for t in projection]
    assert names == sorted(names)
    blob = json.dumps(projection, sort_keys=True, separators=(",", ":"))
    assert json.loads(blob) == json.loads(
        json.dumps(
            mcp_adapter.tools_list_projection(_built()),
            sort_keys=True,
            separators=(",", ":"),
        )
    )


@pytest.mark.tier_b
def test_fingerprint_ignores_schema_key_insertion_order() -> None:
    """The same schema built with its keys in another order is the same
    projection, so the hash must not move."""
    before = mcp_adapter.schema_fingerprint(_built())
    tools = _built()
    for tool in tools:
        items = list(tool.parameters.items())
        tool.parameters.clear()
        tool.parameters.update(reversed(items))
    assert mcp_adapter.schema_fingerprint(tools) == before


@pytest.mark.tier_b
def test_projection_carries_no_volatile_input() -> None:
    """No timestamp, path, pid or env value may enter the hash."""
    blob = json.dumps(mcp_adapter.tools_list_projection(_built()))
    for volatile in ("202", "/Users", "C:\\", "0x", "object at"):
        assert volatile not in blob, f"volatile fragment {volatile!r} in projection"


# --- sensitivity: any facet change moves it ---------------------------------


@pytest.mark.tier_b
@pytest.mark.parametrize(
    "tool,param,keyword,varied",
    [
        ("access_read_preview", "lines", "maximum", 499),
        ("access_read_multi", "paths", "maxItems", 49),
        ("access_search_content", "query", "minLength", 3),
        ("access_read_tail", "lines", "default", 79),
        ("access_list", "path", "description", "VARIED"),
        ("access_find", "type", "enum", ("any", "file")),
    ],
)
def test_fingerprint_moves_when_a_facet_value_moves(
    monkeypatch, tool, param, keyword, varied
) -> None:
    """Reuses the T2 variation set: every facet the projection carries must be
    inside the fingerprint, or a real declaration change would go unnoticed."""
    before = mcp_adapter.schema_fingerprint(_built())
    schema = _param_schema(tool, param)
    assert schema[keyword] != varied
    monkeypatch.setitem(schema, keyword, varied)

    # Rebuild the manifest so the MCP projection sees the varied catalog.
    from os_organism.EC.contracts import capability_manifest

    monkeypatch.setattr(
        mcp_adapter, "MANIFEST", capability_manifest.build_manifest()
    )
    after = mcp_adapter.schema_fingerprint(_built())
    assert after != before, f"fingerprint blind to {tool}.{param}.{keyword}"


# --- the startup log line ---------------------------------------------------


@pytest.mark.tier_b
def test_registration_logs_exactly_one_fingerprint_line(caplog) -> None:
    with caplog.at_level(logging.INFO, logger=mcp_adapter.__name__):
        tools = _built()
    lines = [r for r in caplog.records if "schema fingerprint" in r.getMessage()]
    assert len(lines) == 1, f"expected one fingerprint line, got {len(lines)}"
    message = lines[0].getMessage()
    assert mcp_adapter.schema_fingerprint(tools) in message
    # 16 -> 17 at BL-084 AP-3: access_move joins the channel. The count is
    # the number REGISTERED, not the manifest size -- registration honours the
    # channel declaration since this AP, so the two can legitimately differ.
    assert "tools=17" in message
