# ---
# Header_Standard: "V1.4"
# Title: "Tool Catalog Tests"
# DocType: "Test"
# CodeType: "Tests"
# System: "Gepetto"
# Component: "Gepetto.EC.Contracts.Tests.ToolCatalog"
# FilePath: "Gepetto/EC/contracts/tests/test_tool_catalog.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Drift guards for the Tool Catalog (BL-026): channel membership (worker 14,
#   mcp 15, worker subset of mcp, mcp-only = poll), worker-schema shape,
#   the worker tool-schema is a projection of the catalog, and MCP docstrings
#   are ASCII, and non-exempt MCP docstrings stay <=2 sentences with no
#   Args/Returns blocks (AP-B1: enforced now the adapter renders from the
#   catalog).
# DocID: "bl026-tool-catalog-tests-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.Contracts.ToolCatalog"
# DependsOn:
#   - "pip:pytest"
# ---

"""Drift tests for the Tool Catalog -- one semantics, two channel projections."""

from __future__ import annotations

import re

from Gepetto.EC.contracts.tool_catalog import (
    is_mcp_brevity_exempt,
    mcp_docstring,
    mcp_tool_names,
    worker_canonical,
    worker_tool_names,
)
from Gepetto.EC.workerbee.tool_schema import CANONICAL_TOOLS


class TestChannelMembership:
    def test_worker_count(self):
        assert len(worker_tool_names()) == 14

    def test_mcp_count(self):
        assert len(mcp_tool_names()) == 16

    def test_worker_is_subset_of_mcp(self):
        assert set(worker_tool_names()) <= set(mcp_tool_names())

    def test_mcp_only_tools(self):
        # access_poll is the internal meta-tool; access_edit_range is
        # MCP+HTTP by decision -- the worker grant belongs to MK
        # (worker_policy.yaml) and is deferred to AP-3, so the catalog does not
        # hand it out here. Keeping it off this channel is what leaves
        # CANONICAL_TOOLS untouched (asserted in test_tool_schema).
        mcp_only = set(mcp_tool_names()) - set(worker_tool_names())
        assert mcp_only == {"access_poll", "access_edit_range"}


class TestWorkerProjection:
    def test_worker_surface_sources_from_catalog(self):
        # the worker tool-schema is a projection of the catalog -- this is the
        # core drift guard: worker text can no longer diverge from the source.
        assert CANONICAL_TOOLS == worker_canonical()

    def test_worker_entry_shape(self):
        for name, defn in worker_canonical().items():
            assert isinstance(defn["description"], str) and defn["description"], name
            assert isinstance(defn["parameters"], dict), name
            assert isinstance(defn["required"], list), name
            assert defn["http_endpoint"].startswith("/"), name
            assert defn["http_method"] == "POST", name
            assert defn["governance_fields"] == ["client_id"], name


class TestMcpText:
    def test_every_mcp_tool_has_ascii_docstring(self):
        for name in mcp_tool_names():
            doc = mcp_docstring(name)
            assert doc, name
            assert doc.isascii(), name

    def test_only_poll_is_brevity_exempt(self):
        exempt = [n for n in mcp_tool_names() if is_mcp_brevity_exempt(n)]
        assert exempt == ["access_poll"]

    def test_non_exempt_docstrings_within_two_sentences(self):
        for name in mcp_tool_names():
            if is_mcp_brevity_exempt(name):
                continue
            doc = mcp_docstring(name)
            sentences = [s for s in re.split(r"(?<=[.!?])\s+", doc.strip()) if s]
            assert len(sentences) <= 2, (name, len(sentences), doc)

    def test_non_exempt_docstrings_have_no_args_returns(self):
        for name in mcp_tool_names():
            if is_mcp_brevity_exempt(name):
                continue
            doc = mcp_docstring(name)
            assert "Args:" not in doc, name
            assert "Returns:" not in doc, name
