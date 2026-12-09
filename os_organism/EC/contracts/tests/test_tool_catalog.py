"""Drift tests for the Tool Catalog -- one semantics, two channel projections."""

from __future__ import annotations

import re

import pytest

from os_organism.EC.contracts.tool_catalog import (
    is_mcp_brevity_exempt,
    mcp_docstring,
    mcp_tool_names,
    worker_canonical,
    worker_tool_names,
)
from os_organism.EC.workerbee.tool_schema import CANONICAL_TOOLS


@pytest.mark.os_organism_proof("cross.tool_catalog.oracle")
@pytest.mark.os_organism_proof("cross.worker_tool_surface.oracle")
class TestChannelMembership:
    def test_worker_count(self):
        assert len(worker_tool_names()) == 16

    def test_mcp_count(self):
        assert len(mcp_tool_names()) == 17

    def test_worker_is_subset_of_mcp(self):
        assert set(worker_tool_names()) <= set(mcp_tool_names())

    def test_mcp_only_tools(self):
        # access_poll is the internal meta-tool and the ONLY non-uniform tool
        # since BL-084 AP-3: the worker grant AP-1 deferred was made by PL R7,
        # so access_edit_range and access_move are on every channel. A tool
        # sitting off the worker channel is now always a deliberate MK
        # decision, never a leftover.
        mcp_only = set(mcp_tool_names()) - set(worker_tool_names())
        assert mcp_only == {"access_poll"}


@pytest.mark.os_organism_proof("cross.tool_catalog.wiring.contracts")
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


@pytest.mark.tier_b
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


def test_worker_canonical_projects_an_injected_catalog_copy() -> None:
    """BL-165 AP-5 seam: the Worker table of a test catalog copy; the default
    stays the production projection."""
    from os_organism.EC.contracts import tool_catalog

    catalog = dict(tool_catalog._CATALOG)
    catalog["probe_run"] = dict(catalog["access_stat"], http_endpoint="/probe_run")
    copy = tool_catalog.worker_canonical(catalog)
    assert copy["probe_run"]["http_endpoint"] == "/probe_run"
    assert "probe_run" not in tool_catalog.worker_canonical()
    assert tool_catalog.worker_canonical() == CANONICAL_TOOLS
