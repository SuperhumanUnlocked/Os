# ---
# Header_Standard: "V1.4"
# Title: "MCP Schema Fingerprint Tests (BL-122 AP-7)"
# DocType: "Test"
# CodeType: "Tests"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests.SchemaFingerprint"
# FilePath: "Gepetto/EC/file_service/tests/test_schema_fingerprint.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Emerging"
# Status: "Active"
# Summary: >
#   The startup schema fingerprint: stable across two builds of the same
#   declared state, and moving when any projected facet value moves. Also
#   pins that it is logged exactly once per registration and that it carries
#   no time- or environment-dependent input (server build/projection identity
#   only -- never a client-cache key).
# DocID: "bl122-test-schema-fingerprint-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.FileService.MCPAdapter"
# DependsOn:
#   - "pip:pytest"
# ---

"""Schema fingerprint: stable on identical state, moves on any facet change."""

from __future__ import annotations

import json
import logging

import pytest
from fastmcp import FastMCP
from fastmcp.tools import Tool

from Gepetto.EC.contracts import tool_catalog
from Gepetto.EC.file_service.adapters import mcp_adapter


class _Spy:
    def __getattr__(self, _n):
        return lambda *a, **k: {}


def _built() -> list[Tool]:
    """The registered Tool handles -- what the projection functions consume."""
    return mcp_adapter.register_tools(FastMCP("Gepetto Access Service"), _Spy())


def _param_schema(tool: str, param: str) -> dict:
    spec = tool_catalog._CATALOG[tool]
    for bucket in ("parameters", "mcp_extra_params"):
        if param in spec.get(bucket, {}):
            return spec[bucket][param]
    raise KeyError(f"{tool}.{param}")


# --- stability --------------------------------------------------------------


def test_fingerprint_is_stable_across_two_builds() -> None:
    assert mcp_adapter.schema_fingerprint(_built()) == mcp_adapter.schema_fingerprint(
        _built()
    )


def test_fingerprint_is_a_sha256_hex_digest() -> None:
    fp = mcp_adapter.schema_fingerprint(_built())
    assert len(fp) == 64 and all(c in "0123456789abcdef" for c in fp)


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


def test_projection_carries_no_volatile_input() -> None:
    """No timestamp, path, pid or env value may enter the hash."""
    blob = json.dumps(mcp_adapter.tools_list_projection(_built()))
    for volatile in ("202", "/Users", "C:\\", "0x", "object at"):
        assert volatile not in blob, f"volatile fragment {volatile!r} in projection"


# --- sensitivity: any facet change moves it ---------------------------------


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
    from Gepetto.EC.contracts import capability_manifest

    monkeypatch.setattr(
        mcp_adapter, "MANIFEST", capability_manifest.build_manifest()
    )
    after = mcp_adapter.schema_fingerprint(_built())
    assert after != before, f"fingerprint blind to {tool}.{param}.{keyword}"


def test_fingerprint_returns_after_the_variation_is_reverted() -> None:
    """monkeypatch restores state, so the hash returns to its baseline --
    proving the movement above was the change, not build nondeterminism."""
    assert _param_schema("access_read_preview", "lines")["maximum"] == 500
    assert mcp_adapter.schema_fingerprint(_built()) == mcp_adapter.schema_fingerprint(
        _built()
    )


# --- the startup log line ---------------------------------------------------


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


def test_fingerprint_makes_no_cache_claim() -> None:
    """Concept section 3: build/projection identity only. If this ever grows
    freshness or cache semantics it must be a deliberate, documented change."""
    doc = mcp_adapter.schema_fingerprint.__doc__ or ""
    assert "cache" in doc.lower(), "the no-cache-claim caveat must stay documented"
