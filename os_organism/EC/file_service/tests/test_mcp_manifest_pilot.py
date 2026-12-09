"""Canonical MCP baseline (all 15) + manifest-driven access_read pilot."""

from __future__ import annotations

import inspect
import json
import typing
from types import SimpleNamespace
from typing import Annotated
from unittest.mock import patch

import pydantic
import pytest
from fastmcp import FastMCP

from os_organism.EC.contracts.capability_manifest import MANIFEST as FULL_MANIFEST
from os_organism.EC.contracts.tool_catalog import _CATALOG as CATALOG
from os_organism.EC.contracts.tool_catalog import MCP
from os_organism.EC.file_service.adapters.mcp_adapter import (
    EXPLICIT_HANDLERS,
    MCPAdapter,
    _catalog_meta,
    _mcp_signature_tool_fn,
    apply_schema_policy,
    channel_tools,
    dispatch_plan,
    register_capability,
    register_tools,
)
from os_organism.EC.workerbee.tool_schema import CANONICAL_TOOLS

# The MCP-channel entries: what the MCP seam registers and the frozen baseline
# snapshots. The observer_control operator-route pair (BL-192 AP-6b) is on no
# channel and never reaches this seam (asserted below).
MANIFEST = {n: cap for n, cap in FULL_MANIFEST.items() if MCP in cap.channels}

pytestmark = [
    pytest.mark.os_organism_proof("shared.tool_catalog_contract.non_vacuity"),
    pytest.mark.os_organism_proof("m2.result_wire_contracts.wiring.file_service"),
    pytest.mark.os_organism_proof("cross.adapter_parity.wiring"),
]

# Canonical MCP registration yardstick, captured from the live registration.
# This is the byte-identical baseline the manifest-driven seam must reproduce
# for every tool. Do NOT edit to make a test pass: a diff here is a real
# declaration change (a finding).
#
# BL-122 AP-4 rebased this baseline to the lossless-projection truth. The
# DECLARED changes, all sourced from the catalog:
#   + every param carries its catalog `description` (previously absent)
#   + numeric bounds (`minimum`/`maximum`) on lines / max_depth / max_results
#     / context_lines
#   + array bounds (`minItems`/`maxItems`) on access_read_multi.paths
#   + `enum` on access_find.type (first enum on the wire)
#   - ALL pydantic-injected `title` keys, per-property AND schema root (D6).
#     `annotations.title` is a different MCP field and is untouched (still
#     null on all 15).
# Earlier declared change, retained: access_edit.edits.items is the explicit
# old_text/new_text object schema, not the list[dict] flattening.
#
# BL-077 AP-7.1 declared change: access_find's tool description and its
# `pattern` param both state the matching semantics ("matched case-insensitively
# ... returned paths preserve actual casing"). The behaviour changed underneath
# them -- fnmatchcase now runs on casefolded operands -- and a model cannot
# infer a fold from a glob. Prose only; no facet, name, type or required list
# moved. Per the D10 reduction rule the MCP projection DROPPED "Returns matching
# relative paths." rather than reword anything: the <=2-sentence budget is spent
# on the surprising behaviour, and the return shape is evident in the result.
#
# BL-122 AP-5 added exactly ONE further declared change: access_search_content
# .query gains "minLength": 1. The min-1 rule HTTP had been enforcing locally
# became contract truth (QUERY_LEN, PM ruling 2026-08-07), and AP-4's emission
# path projected it with no projection-code change. No maxLength is emitted --
# the constraint is open-ended and must not fabricate a ceiling.
#
# BL-123 AP-3 rebased it again, PROSE ONLY -- no key, type, facet, required
# list or annotation moved:
#   - 12 param descriptions dropped the parenthetical that hand-repeated a
#     facet this very baseline shows being emitted beside it (default,
#     minimum/maximum, minLength, minItems/maxItems, enum). The fact stays on
#     the wire; only its duplicate prose is gone. §2.6b deletion wave.
#   + access_read / access_read_multi docstrings gained a real missing fact
#     (byte budget 32 MiB default; 64 MiB batch cap), values taken from
#     file_service/bounds.py. §2.6c.
# The schema fingerprint moves with it, by design: it identifies the projection
# being served, and the projection's text changed.
#
# BL-123 AP-4 rebased it twice more, PROSE ONLY both times:
#   - D10 source unification: worker_description became THE canonical tool text
#     and every mcp_docstring is now a verbatim in-order sentence subset of it
#     (contracts/tests/test_d10_canonical_text.py enforces it), so the channels
#     can differ in length but no longer in claim.
#   - Addendum v4.1: root-assuming phrasing left the tool and param texts
#     entirely. Path ORIGIN (where a relative path resolves) is a system-prompt
#     invariant; param descriptions state FORM only. access_read also lost its
#     cross-tool selection clause and access_write was reduced to mechanics --
#     both were universal rules restated per tool.
# access_stat's exists:false sentence is worker-only, so it does not appear here.
#
# BL-084 AP-1 WO-1-C then CONDENSED that tool's text (996 -> 837 B authored
# content) under the PL per-tool allowance ruling. Only the access_edit_range
# entry moved; every other entry below is still byte-identical to its BL-132
# form. This baseline is a MIRROR of the catalog, so it rebases with the
# declared catalog change exactly as the comms_harness anchors do -- it detects
# UNdeclared drift, and this drift is the one this WO declares.
#
# BL-084 AP-1 added ONE TOOL, access_edit_range -- an addition, not a rebase:
# every pre-existing entry below is byte-identical to its BL-132 form, which is
# what keeps this baseline a drift guard rather than a snapshot that is
# regenerated whenever it complains. The new entry is the first to carry
# minLength/maxLength on the MCP wire (base_sha256 is a sha256 digest in hex,
# so its length is exactly 64, resolved from the BASE_SHA256_LEN declaration).
# The schema fingerprint moves with it, by design.
#
# BL-132 AP-6 rebased it once more, ONE declared key, no prose:
#   + `additionalProperties: false` on every tool's inputSchema ROOT.
# The MCP presentation boundary moved from the MCP SDK's bundled FastMCP 1
# to standalone FastMCP 3, which emits the key the SDK omitted. It is kept
# rather than stripped because it is a TRUE statement about this server and
# always was: the generated arg model rejects an undeclared argument, so the
# old open wire understated the runtime. Nothing else moved -- no
# description, annotation, property, facet, required list or nested `items`
# schema -- and the manifest/catalog semantics are untouched. The nested
# access_edit.edits.items schema deliberately keeps its own
# `additionalProperties: true`: that one IS declared, by WithJsonSchema.
# The schema fingerprint moves with this, by design.
#
# BL-084 AP-3 (WO-3-C) rebases it by ONE TOOL, not by prose: access_move joins
# the channel. That is the whole diff -- no existing tool's description,
# annotation, property, facet, required list or nested schema moved, and the
# new row is the same shape as the other write verbs (four properties, two
# required, destructive annotations). The schema fingerprint moves with it, by
# design.
#
# BL-128 AP-4 (WO-4-B) rebases it by ONE declared description, no shape:
# access_search_content.file_pattern states its case policy (D11). The schema
# fingerprint moves with it, by design.
#
# BL-128 AP-7 (WO-7-B) rebases one declared default, no shape: access_tree's
# exclude_patterns default gained ".venv" (one source,
# fileops.DEFAULT_EXCLUDED_DIRS). The schema fingerprint moves with it.
_BASELINE_JSON = r"""
{
  "access_append": {"annotations": {"destructiveHint": false, "idempotentHint": false, "openWorldHint": false, "readOnlyHint": false, "title": null}, "description": "Append content to the end of an existing file.", "inputSchema": {"additionalProperties": false, "properties": {"content": {"description": "Content to append", "type": "string"}, "path": {"description": "Relative path of the file to append to", "type": "string"}}, "required": ["path", "content"], "type": "object"}},
  "access_delete": {"annotations": {"destructiveHint": true, "idempotentHint": false, "openWorldHint": false, "readOnlyHint": false, "title": null}, "description": "Delete a file. Directories are not supported.", "inputSchema": {"additionalProperties": false, "properties": {"path": {"description": "Relative path to the file to delete", "type": "string"}}, "required": ["path"], "type": "object"}},
  "access_edit": {"annotations": {"destructiveHint": true, "idempotentHint": false, "openWorldHint": false, "readOnlyHint": false, "title": null}, "description": "Apply search-and-replace edits to a file; each edit gives old_text to find and new_text to put in its place. Set dry_run=true to preview without writing.", "inputSchema": {"additionalProperties": false, "properties": {"dry_run": {"default": false, "description": "If true, returns preview/diff without writing", "type": "boolean"}, "edits": {"description": "List of edits, each with old_text and new_text", "items": {"properties": {"new_text": {"type": "string"}, "old_text": {"type": "string"}}, "required": ["old_text", "new_text"], "type": "object"}, "type": "array"}, "path": {"description": "Relative path to the file", "type": "string"}}, "required": ["path", "edits"], "type": "object"}},
  "access_edit_range": {"annotations": {"destructiveHint": true, "idempotentHint": false, "openWorldHint": false, "readOnlyHint": false, "title": null}, "description": "Replace lines start..end of a file with new text, by line number not by matching text like access_edit. Needs base_sha256 from your last read.", "inputSchema": {"additionalProperties": false, "properties": {"base_sha256": {"description": "file_sha256 from your last read. Refusals: stale_base, invalid_range, mixed_newlines", "maxLength": 64, "minLength": 64, "type": "string"}, "dry_run": {"default": false, "description": "Preview, no write", "type": "boolean"}, "end": {"description": "Last line replaced, inclusive", "type": "integer"}, "path": {"description": "File to edit", "type": "string"}, "replacement": {"description": "Replaces those lines; empty deletes. No insert/append", "type": "string"}, "start": {"description": "First line replaced, 1-based", "type": "integer"}}, "required": ["path", "start", "end", "replacement", "base_sha256"], "type": "object"}},
  "access_find": {"annotations": {"destructiveHint": null, "idempotentHint": null, "openWorldHint": false, "readOnlyHint": true, "title": null}, "description": "Find files or directories by glob pattern on the name, not the content. Glob pattern matched case-insensitively against entry names; returned paths preserve actual casing.", "inputSchema": {"additionalProperties": false, "properties": {"max_results": {"default": 20, "description": "Maximum matches to return", "maximum": 100, "minimum": 1, "type": "integer"}, "path": {"default": ".", "description": "Directory to search under, i.e. the search root", "type": "string"}, "pattern": {"default": "*", "description": "Glob pattern matched case-insensitively against entry names, e.g. '*.py'; returned paths preserve actual casing", "type": "string"}, "type": {"default": "any", "description": "Filter by entry type", "enum": ["any", "file", "directory"], "type": "string"}}, "type": "object"}},
  "access_list": {"annotations": {"destructiveHint": null, "idempotentHint": null, "openWorldHint": false, "readOnlyHint": true, "title": null}, "description": "List directory contents for a relative path.", "inputSchema": {"additionalProperties": false, "properties": {"path": {"description": "Relative path to the directory", "type": "string"}}, "required": ["path"], "type": "object"}},
  "access_move": {"annotations": {"destructiveHint": true, "idempotentHint": false, "openWorldHint": false, "readOnlyHint": false, "title": null}, "description": "Move or rename a file in one step, given its source and destination path. Set overwrite=true to replace an existing destination; without it an occupied destination is refused.", "inputSchema": {"additionalProperties": false, "properties": {"destination_path": {"description": "Where it goes; the parent directory must exist. A case-only change renames in place", "type": "string"}, "dry_run": {"default": false, "description": "Check only, no move", "type": "boolean"}, "overwrite": {"default": false, "description": "Replace an existing destination; else destination_exists", "type": "boolean"}, "source_path": {"description": "File to move or rename", "type": "string"}}, "required": ["source_path", "destination_path"], "type": "object"}},
  "access_poll": {"annotations": {"destructiveHint": null, "idempotentHint": null, "openWorldHint": false, "readOnlyHint": true, "title": null}, "description": "Poll the status of a pending operation by request_id.\n\nUse this when a previous tool call returned status='pending_confirmation'\nor status='session_required' with a request_id in meta. Returns the\ncurrent state of the operation.\n\nOn approved (read-session): meta.repeat_original_call=True signals\nthat you should repeat the original read tool call with the same\nparameters; the now-active session will deliver the file content.\n\nOn success (write): the executed operation result is in data.\nOn pending: meta.retry_after_seconds suggests when to poll again.\nOn denied/rejected/expired/error: terminal, do not retry.", "inputSchema": {"additionalProperties": false, "properties": {"request_id": {"description": "request_id of the pending operation to poll", "type": "string"}}, "required": ["request_id"], "type": "object"}},
  "access_read": {"annotations": {"destructiveHint": null, "idempotentHint": null, "openWorldHint": false, "readOnlyHint": true, "title": null}, "description": "Read the complete contents of a file. Output is truncated at the client byte budget (32 MiB default).", "inputSchema": {"additionalProperties": false, "properties": {"path": {"description": "Relative path to the file", "type": "string"}}, "required": ["path"], "type": "object"}},
  "access_read_multi": {"annotations": {"destructiveHint": null, "idempotentHint": null, "openWorldHint": false, "readOnlyHint": true, "title": null}, "description": "Read several files in one call, first N lines each or complete files when full=true. Returns partial results on per-file errors; a full batch over 64 MiB is rejected whole.", "inputSchema": {"additionalProperties": false, "properties": {"full": {"default": false, "description": "Read complete files instead of the first N lines", "type": "boolean"}, "lines": {"default": 80, "description": "Lines to read per file", "maximum": 500, "minimum": 1, "type": "integer"}, "paths": {"description": "List of relative file paths", "items": {"type": "string"}, "maxItems": 50, "minItems": 1, "type": "array"}}, "required": ["paths"], "type": "object"}},
  "access_read_preview": {"annotations": {"destructiveHint": null, "idempotentHint": null, "openWorldHint": false, "readOnlyHint": true, "title": null}, "description": "Read the first N lines of a file (default 80, enough for header and imports).", "inputSchema": {"additionalProperties": false, "properties": {"lines": {"default": 80, "description": "Number of lines to read", "maximum": 500, "minimum": 1, "type": "integer"}, "path": {"description": "Relative path to the file", "type": "string"}}, "required": ["path"], "type": "object"}},
  "access_read_range": {"annotations": {"destructiveHint": null, "idempotentHint": null, "openWorldHint": false, "readOnlyHint": true, "title": null}, "description": "Read a line range from a file; lines are 1-based and inclusive.", "inputSchema": {"additionalProperties": false, "properties": {"end": {"description": "Last line to read (inclusive)", "type": "integer"}, "path": {"description": "Relative path to the file", "type": "string"}, "start": {"description": "First line to read (1-based)", "type": "integer"}}, "required": ["path", "start", "end"], "type": "object"}},
  "access_read_tail": {"annotations": {"destructiveHint": null, "idempotentHint": null, "openWorldHint": false, "readOnlyHint": true, "title": null}, "description": "Read the last N lines of a file (default 80).", "inputSchema": {"additionalProperties": false, "properties": {"lines": {"default": 80, "description": "Number of lines to read", "maximum": 500, "minimum": 1, "type": "integer"}, "path": {"description": "Relative path to the file", "type": "string"}}, "required": ["path"], "type": "object"}},
  "access_search_content": {"annotations": {"destructiveHint": null, "idempotentHint": null, "openWorldHint": false, "readOnlyHint": true, "title": null}, "description": "Search file contents for a text pattern (grep-like); binary files are skipped.", "inputSchema": {"additionalProperties": false, "properties": {"context_lines": {"default": 2, "description": "Lines of context around each match", "maximum": 10, "minimum": 0, "type": "integer"}, "file_pattern": {"default": "*", "description": "Glob pattern for files, matched case-insensitively, e.g. '*.py'", "type": "string"}, "max_results": {"default": 20, "description": "Maximum matches to return", "maximum": 100, "minimum": 1, "type": "integer"}, "path": {"default": ".", "description": "Directory to search in", "type": "string"}, "query": {"description": "Text to search for", "minLength": 1, "type": "string"}}, "required": ["query"], "type": "object"}},
  "access_stat": {"annotations": {"destructiveHint": null, "idempotentHint": null, "openWorldHint": false, "readOnlyHint": true, "title": null}, "description": "Metadata for a path without reading it: existence, type, size and last-modified time.", "inputSchema": {"additionalProperties": false, "properties": {"path": {"description": "Relative path to stat", "type": "string"}}, "required": ["path"], "type": "object"}},
  "access_tree": {"annotations": {"destructiveHint": null, "idempotentHint": null, "openWorldHint": false, "readOnlyHint": true, "title": null}, "description": "Recursive directory tree under a relative path.", "inputSchema": {"additionalProperties": false, "properties": {"exclude_patterns": {"default": ["__pycache__", ".git", "node_modules", "venv", ".venv"], "description": "Directory names to skip during traversal", "items": {"type": "string"}, "type": "array"}, "max_depth": {"default": 3, "description": "Maximum recursion depth", "maximum": 10, "minimum": 0, "type": "integer"}, "path": {"default": ".", "description": "Relative path to the directory", "type": "string"}}, "type": "object"}},
  "access_write": {"annotations": {"destructiveHint": true, "idempotentHint": false, "openWorldHint": false, "readOnlyHint": false, "title": null}, "description": "Create or overwrite a file with the full content given.", "inputSchema": {"additionalProperties": false, "properties": {"content": {"description": "Full file content to write", "type": "string"}, "path": {"description": "Relative path for the file to write", "type": "string"}}, "required": ["path", "content"], "type": "object"}}
}
"""
BASELINE = json.loads(_BASELINE_JSON)


class _SpyAdapter:
    """Records handle_read / handle_write calls; returns a canned response.

    Proves the seam dispatches keyword args to the right handler and returns its
    result verbatim. Any other handler returns {}.
    """

    def __init__(self, response):
        self.response = response
        self.read_calls = []
        self.write_calls = []

    # Kept as an alias for readability in read tests.
    @property
    def read_response(self):
        return self.response

    def handle_read(self, path):
        self.read_calls.append(path)
        return self.response

    def handle_write(self, path, content):
        self.write_calls.append((path, content))
        return self.response

    def __getattr__(self, _name):
        return lambda *a, **k: {}


# WIRE name -> python attribute. The keys are the MCP wire field names and are
# what BASELINE is written in; they do not change. The values are the attribute
# names on ToolAnnotations, which MCP SDK v2 renamed to snake_case -- the
# camelCase attributes still resolve but emit a FastMCPDeprecationWarning and
# are slated for removal. Reading through this map keeps the assertion on wire
# truth while the Python-side spelling follows the SDK. The adapter needs no
# equivalent change: it declares annotations as plain dicts keyed by the wire
# names (mcp_adapter.py:74-82), which never touched the renamed attributes.
_ANNOTATION_FIELDS = {
    "title": "title",
    "readOnlyHint": "read_only_hint",
    "destructiveHint": "destructive_hint",
    "idempotentHint": "idempotent_hint",
    "openWorldHint": "open_world_hint",
}


def _annotations_dict(tool):
    a = tool.annotations
    if a is None:
        return None
    return {wire: getattr(a, attr) for wire, attr in _ANNOTATION_FIELDS.items()}


def _snapshot(tool):
    return {
        "description": tool.description,
        "annotations": _annotations_dict(tool),
        "inputSchema": tool.parameters,
    }


def _registered_tools():
    tools = register_tools(FastMCP("Gepetto Access Service"), _SpyAdapter({}), channel_tools())
    return {t.name: t for t in tools}


# ============================================================================
# Yardstick: live registration == frozen baseline for all 15 (canonical form)
# ============================================================================


@pytest.mark.tier_b
def test_all_tools_match_canonical_baseline() -> None:
    tools = _registered_tools()
    assert set(tools) == set(BASELINE)
    for name in sorted(BASELINE):
        live = json.dumps(_snapshot(tools[name]), sort_keys=True)
        expected = json.dumps(BASELINE[name], sort_keys=True)
        assert live == expected, f"{name}: MCP declaration drifted from baseline"

    # access_edit.edits.items: the intended richer form -- explicit properties
    # + required, NO additionalProperties (declared MCP array-item enrichment).
    items = tools["access_edit"].parameters["properties"]["edits"]["items"]
    assert items == {
        "type": "object",
        "properties": {"old_text": {"type": "string"}, "new_text": {"type": "string"}},
        "required": ["old_text", "new_text"],
    }
    assert items != _AP3C_EDIT_ITEMS_BEFORE
    assert "additionalProperties" not in items
    # No $ref/$defs anywhere (profile-forbidden reference form).
    assert "$defs" not in tools["access_edit"].parameters
    assert "$ref" not in json.dumps(tools["access_edit"].parameters)
    # read_multi.paths was already list[str] == catalog rich form: no-op.
    assert tools["access_read_multi"].parameters["properties"]["paths"]["items"] == {
        "type": "string"
    }


# ============================================================================
# Pilot: access_read is manifest-driven, byte-identical, behaviorally parity
# ============================================================================


@pytest.mark.parametrize("tool_name,calls_attr,cases", [
    ("access_read", "read_calls", [
        # Success passthrough.
        ({"status": "success", "data": {"content": "hello"}},
         {"path": "foo.txt"}, ["foo.txt"]),
        # Error passthrough (adapter error dict returned verbatim).
        ({"status": "error", "failure_class": "ownership_violation"},
         {"path": "denied.txt"}, ["denied.txt"]),
    ]),
    # A write tool registered through the seam dispatches path+content to
    # handle_write and returns its result verbatim.
    ("access_write", "write_calls", [
        ({"status": "pending_confirmation", "meta": {"request_id": "req_x"}},
         {"path": "out.txt", "content": "body"}, [("out.txt", "body")]),
    ]),
], ids=["access_read_behavioral_parity_success_and_error", "write_tool_dispatch_parity"])
@pytest.mark.os_organism_proof("shared.tool_catalog_contract.oracle")
def test_access_read_behavioral_parity_success_and_error(tool_name, calls_attr, cases) -> None:
    for response, kwargs, expected_calls in cases:
        spy = _SpyAdapter(response)
        tools = register_tools(FastMCP("Gepetto Access Service"), spy, channel_tools())
        tool = {t.name: t for t in tools}[tool_name]
        assert tool.fn(**kwargs) == response
        assert getattr(spy, calls_attr) == expected_calls


@pytest.mark.os_organism_proof("shared.tool_catalog_contract.oracle")
class TestWriteApproveThroughSeam:
    """Constraint: the seam reaches the SAME governance workflow-approval cycle
    as the pre-migration hand-written registration -- not just kwarg passthrough.
    Uses the real MCPAdapter (mcp_adapter fixture) + register_tools, and drives
    the pending -> approve/execute cycle through the registered tool's fn."""

    def _registered(self, adapter):
        tools = register_tools(FastMCP("Gepetto Access Service"), adapter, channel_tools())
        return {t.name: t for t in tools}

    @patch("time.sleep")
    def test_seam_write_enters_pending_confirmation(self, _sleep, mcp_adapter, temp_workspace):
        tools = self._registered(mcp_adapter)
        result = tools["access_write"].fn(path="seam_write.txt", content="New Content")
        # Same workflow-approval branch as direct handle_write (test_mcp_writes):
        assert result["status"] == "pending_confirmation"
        assert result["meta"]["request_id"].startswith("req_")
        assert result["meta"]["request_kind"] == "write_operation"
        assert result["meta"]["poll_tool"] == "access_poll"


# ============================================================================
# Codegen unit tests (constraint: test the manifest-driven builder itself)
# ============================================================================


@pytest.mark.tier_b
def test_mcp_signature_tool_fn_regenerates_access_read_signature() -> None:
    calls = []
    fn = _mcp_signature_tool_fn(
        MANIFEST["access_read"], lambda **kw: calls.append(kw) or {"ok": True}
    )
    assert fn.__name__ == "access_read"
    sig = inspect.signature(fn)
    assert list(sig.parameters) == ["path"]
    # AP-4: facets ride on the annotation, so it is Annotated[str, Field(...)]
    # rather than bare `str`. The underlying type is unchanged.
    annotation = sig.parameters["path"].annotation
    assert typing.get_origin(annotation) is Annotated
    assert typing.get_args(annotation)[0] is str
    assert sig.parameters["path"].default is inspect.Parameter.empty
    assert fn(path="x") == {"ok": True}
    assert calls == [{"path": "x"}]


@pytest.mark.tier_b
def test_params_without_facets_stay_bare_annotations() -> None:
    """No Annotated wrapper is added where there is nothing to carry.

    access_poll.request_id has a description, so it IS wrapped; the guard here
    is that the wrapper is driven by content, not applied blanketly.
    """
    from os_organism.EC.contracts.capability_manifest import McpParam
    from os_organism.EC.file_service.adapters.mcp_adapter import _annotation_for

    bare = McpParam(name="x", kind="str", required=True)
    assert _annotation_for(bare) is str
    described = McpParam(name="x", kind="str", required=True, description="d")
    assert typing.get_origin(_annotation_for(described)) is Annotated


# ============================================================================
# Dispatch partition guard (Grant-Gap discipline). BL-165 AP-5 replaced the
# hand-maintained _DISPATCH literal with a plan derived from the manifest:
# every MCP-channel tool is exactly once generated or explicit.
# ============================================================================


@pytest.mark.os_organism_proof("cross.adapter_parity.non_vacuity")
@pytest.mark.os_organism_proof("cross.contract_declaration_surface.non_vacuity")
@pytest.mark.os_organism_proof("cross.tool_catalog.non_vacuity")
@pytest.mark.os_organism_proof("cross.worker_tool_surface.non_vacuity")
def test_dispatch_map_covers_every_manifest_tool() -> None:
    """Node id kept: the E3 quality catalog (cross.tool_catalog,
    cross.adapter_parity) selects it as the dispatch-coverage evidence."""
    plan = dispatch_plan()
    assert set(plan) == set(channel_tools())
    for name, handler in plan.items():
        assert callable(getattr(MCPAdapter, handler, None)), f"{name}: {handler} missing"


@pytest.mark.tier_b
def test_generated_and_explicit_partition_the_channel() -> None:
    plan = dispatch_plan()
    generated = set(plan) - EXPLICIT_HANDLERS
    assert EXPLICIT_HANDLERS == {"access_edit", "access_read_multi", "access_poll"}
    assert generated | EXPLICIT_HANDLERS == set(channel_tools())
    assert not generated & EXPLICIT_HANDLERS
    assert len(generated) == 14
    # A generated handler is named after the one action it routes.
    for name in generated:
        (action,) = MANIFEST[name].actions
        assert plan[name] == f"handle_{action}"


@pytest.mark.tier_b
def test_an_explicit_id_outside_the_channel_fails(monkeypatch) -> None:
    import os_organism.EC.file_service.adapters.mcp_adapter as adapter_module

    monkeypatch.setattr(
        adapter_module, "EXPLICIT_HANDLERS", EXPLICIT_HANDLERS | {"access_nope"}
    )
    with pytest.raises(ValueError, match="access_nope"):
        adapter_module.dispatch_plan()


# ============================================================================
# signature source completion -- regenerate all 15 from mcp_signature
# ============================================================================


def _regenerated_tools():
    """Register all 15 tools from cap.mcp_signature via the seam.

    Applies the same wire-shaping policy register_tools does, so this path
    compares against the same truth: the D6 title suppression is a property of
    the emitted schema, not of the dispatch wiring this helper bypasses.
    """
    mcp = FastMCP("Gepetto Access Service")
    tools = [
        register_capability(mcp, cap, lambda **kw: {}, _catalog_meta(cap))
        for name, cap in MANIFEST.items()
    ]
    apply_schema_policy(tools)
    return {t.name: t for t in tools}


def test_only_the_operator_route_pair_is_off_the_mcp_seam() -> None:
    assert set(FULL_MANIFEST) - set(MANIFEST) == {
        "observer_request_scan",
        "observer_configure_schedule",
    }
    assert len(MANIFEST) == 17


@pytest.mark.tier_b
def test_guard2_regeneration_byte_identical_all_17() -> None:
    # GUARD #2: a signature rebuilt from mcp_signature regenerates a canonical
    # snapshot byte-identical to the frozen baseline, for ALL 16 tools.
    # Any failure => a field is missing from the manifest source.
    tools = _regenerated_tools()
    assert set(tools) == set(BASELINE)
    for name in sorted(BASELINE):
        live = json.dumps(_snapshot(tools[name]), sort_keys=True)
        expected = json.dumps(BASELINE[name], sort_keys=True)
        assert live == expected, f"{name}: regenerated schema != baseline"


@pytest.mark.tier_b
def test_guard1_sourced_defaults_equal_live_signature_defaults() -> None:
    # GUARD #1: every optional param's sourced default == the current signature
    # default (from the frozen baseline). Mismatch => the signature drifted from
    # the source: a finding, not a fix.
    for name, cap in MANIFEST.items():
        base_props = BASELINE[name]["inputSchema"]["properties"]
        for mp in cap.mcp_signature:
            if mp.required:
                continue
            assert "default" in base_props[mp.name], f"{name}.{mp.name}: no baseline default"
            assert mp.default == base_props[mp.name]["default"], (name, mp.name)


@pytest.mark.tier_b
def test_mcp_signature_param_order_matches_live_schema() -> None:
    # Parameter ORDER: manifest mcp_signature order == live MCP schema property
    # order (pydantic emits properties in signature order).
    live = _registered_tools()
    for name, cap in MANIFEST.items():
        live_order = list(live[name].parameters.get("properties", {}).keys())
        assert [mp.name for mp in cap.mcp_signature] == live_order, name


@pytest.mark.tier_b
def test_all_optional_tools_omit_required_key() -> None:
    # access_find / access_tree are all-optional -> pydantic omits `required`.
    tools = _regenerated_tools()
    for name in ("access_find", "access_tree"):
        assert all(not mp.required for mp in MANIFEST[name].mcp_signature)
        assert "required" not in tools[name].parameters


@pytest.mark.tier_b
def test_mcp_only_params_present_and_never_in_worker() -> None:
    # The two MCP-only params are in mcp_signature with correct kind/default...
    sc = {mp.name: mp for mp in MANIFEST["access_search_content"].mcp_signature}
    assert sc["context_lines"].kind == "int" and sc["context_lines"].default == 2
    tr = {mp.name: mp for mp in MANIFEST["access_tree"].mcp_signature}
    assert tr["exclude_patterns"].kind == "list[str]"
    assert tr["exclude_patterns"].default == ["__pycache__", ".git", "node_modules", "venv", ".venv"]

    # ...and never leak into the worker projection (catalog `parameters`).
    assert "context_lines" not in CANONICAL_TOOLS["access_search_content"]["parameters"]
    assert "exclude_patterns" not in CANONICAL_TOOLS["access_tree"]["parameters"]


# ============================================================================
# AP-4 lossless projection: every declared facet reaches the wire
# ============================================================================


def _live_property(tools, tool, param):
    return tools[tool].parameters["properties"][param]


@pytest.mark.tier_b
def test_no_title_key_anywhere_in_tools_list() -> None:
    """D6: neither the schema root nor any property carries a generated title.

    `annotations.title` is a DIFFERENT MCP field (tool display name) and is
    deliberately untouched -- so this walks inputSchema only.
    """
    tools = _registered_tools()
    for name, tool in tools.items():
        blob = json.dumps(tool.parameters)
        assert '"title"' not in blob, f"{name}: title key survives in inputSchema"


@pytest.mark.tier_b
def test_schema_policy_strips_titles_from_nested_schema_nodes() -> None:
    """The policy itself removes titles at the root, in properties and in
    array items -- the wire check above cannot tell that apart from the
    framework pruning them first."""
    schema = {
        "title": "root",
        "type": "object",
        "properties": {
            "edits": {
                "title": "Edits",
                "type": "array",
                "items": {
                    "title": "Edit",
                    "type": "object",
                    "properties": {"old_text": {"title": "Old Text", "type": "string"}},
                },
            },
        },
    }
    apply_schema_policy([SimpleNamespace(parameters=schema)])
    assert '"title"' not in json.dumps(schema)


@pytest.mark.tier_b
def test_every_catalog_declared_facet_reaches_the_mcp_wire() -> None:
    """Presence check, per declaration: for every param the catalog declares a
    facet on, the emitted schema carries that facet with the same value."""
    tools = _registered_tools()
    checked = 0
    for name, cap in MANIFEST.items():
        for mp in cap.mcp_signature:
            prop = _live_property(tools, name, mp.name)
            if mp.description is not None:
                assert prop["description"] == mp.description, f"{name}.{mp.name}"
                checked += 1
            for keyword, value in mp.constraints.items():
                assert keyword in prop, f"{name}.{mp.name}: {keyword} not emitted"
                assert prop[keyword] == list(value) if keyword == "enum" else (
                    prop[keyword] == value
                ), f"{name}.{mp.name}.{keyword}"
                checked += 1
            if not mp.required:
                assert prop["default"] == mp.default, f"{name}.{mp.name}: default"
                checked += 1
    assert checked > 40, f"suspiciously few facet emissions checked ({checked})"


@pytest.mark.tier_b
def test_constraint_facets_present_on_every_bounded_param() -> None:
    """Named-site spot checks: the four constraint kinds each reach the wire."""
    tools = _registered_tools()
    lines = _live_property(tools, "access_read_preview", "lines")
    assert lines["minimum"] == 1 and lines["maximum"] == 500

    paths = _live_property(tools, "access_read_multi", "paths")
    assert paths["minItems"] == 1 and paths["maxItems"] == 50

    find_type = _live_property(tools, "access_find", "type")
    assert find_type["enum"] == ["any", "file", "directory"]
    assert find_type["type"] == "string"

    # mcp_extra_params reach the wire with their constraints too.
    ctx = _live_property(tools, "access_search_content", "context_lines")
    assert ctx["minimum"] == 0 and ctx["maximum"] == 10


@pytest.mark.tier_b
def test_emitted_facets_agree_with_the_declared_slots() -> None:
    """The projection code and facet_model's declared truth cannot drift."""
    from os_organism.EC.contracts import facet_model
    from os_organism.EC.contracts.capability_manifest import (
        _EMITTED_CONSTRAINT_KEYWORDS,
    )

    emitted = set(facet_model.emitted_facets("mcp"))
    for keyword in _EMITTED_CONSTRAINT_KEYWORDS:
        facet = facet_model.facet_for_keyword(keyword)
        assert facet is not None, keyword
        assert facet.name in emitted, f"{keyword} sourced but its facet is not emitted"
    # And nothing facet_model calls omitted is sourced.
    for name in facet_model.omitted_facets("mcp"):
        for keyword in facet_model.facet(name).keywords:
            assert keyword not in _EMITTED_CONSTRAINT_KEYWORDS


def test_enum_param_still_validates_and_rejects() -> None:
    """The Literal annotation is real validation, not just schema decoration."""
    import pydantic

    tools = _registered_tools()
    # The argument model is derived from the tool callable's signature. Read it
    # the same way -- via the public pydantic surface -- rather than through a
    # framework-private cache: this asserts the DECLARATION validates, and it
    # must not be coupled to how any one MCP framework memoizes it.
    validator = pydantic.TypeAdapter(tools["access_find"].fn)
    validator.validate_python({"type": "file"})
    with pytest.raises(pydantic.ValidationError):
        validator.validate_python({"type": "nonesuch"})


def test_bounds_are_enforced_by_the_generated_model() -> None:
    tools = _registered_tools()
    validator = pydantic.TypeAdapter(tools["access_read_preview"].fn)
    validator.validate_python({"path": "a.txt", "lines": 500})
    with pytest.raises(pydantic.ValidationError):
        validator.validate_python({"path": "a.txt", "lines": 501})


# ============================================================================
# declared MCP array-item enrichment (access_edit only)
# ============================================================================

# The live form of access_edit.edits.items (list[dict] flattening).
_AP3C_EDIT_ITEMS_BEFORE = {"additionalProperties": True, "type": "object"}


@pytest.mark.tier_b
def test_access_edit_wrapper_shape() -> None:
    # The edits wrapper stays a plain array carrying the enriched items; the
    # generated title is gone (D6) and the description is catalog-sourced.
    live = _registered_tools()["access_edit"].parameters["properties"]["edits"]
    assert live["type"] == "array"
    assert "title" not in live
    assert live["description"] == (
        CATALOG["access_edit"]["parameters"]["edits"]["description"]
    )


@pytest.mark.tier_b
def test_edit_is_only_list_object_param() -> None:
    # The list[object] kind (and its item_schema) applies to exactly one param.
    hits = [
        (name, mp.name)
        for name, cap in MANIFEST.items()
        for mp in cap.mcp_signature
        if mp.kind == "list[object]"
    ]
    assert hits == [("access_edit", "edits")]


def test_axis_b_models_accept_the_richer_payload() -> None:
    # STOP condition: outbound enrichment must agree with the inbound Pydantic
    # models. A payload shaped per the new MCP schema validates cleanly; if not,
    # the two axes disagree -> a finding, not paper-over.
    from os_organism.EC.file_service.adapters.http_endpoints_fileops import (
        EditRequest,
        ReadMultiRequest,
    )

    req = EditRequest(
        client_id="external_1",
        path="x.py",
        edits=[{"old_text": "a", "new_text": "b"}, {"old_text": "c", "new_text": "d"}],
    )
    assert req.edits[0].old_text == "a" and req.edits[0].new_text == "b"
    rm = ReadMultiRequest(client_id="external_1", paths=["a.py", "b.py"])
    assert rm.paths == ["a.py", "b.py"]


# ============================================================================
# The FastMCP 4 / MCP SDK 2 floor.
#
# Version-boundary tripwires, not schema tests -- the byte-level schema contract
# is already held by the BASELINE yardstick above. They exist because the seam
# registers through **meta (mcp_adapter.py:1045): an unknown or renamed kwarg
# there is forwarded, not rejected, so a silent behaviour change is the failure
# mode this file has to make loud.
# ============================================================================


def test_registration_yields_exactly_seventeen_tools() -> None:
    """15 tools through 1 seam. A drop here means registration silently skipped."""
    tools = _registered_tools()
    assert len(tools) == 17, f"expected 17 registered tools, got {len(tools)}"
    assert set(tools) == set(dispatch_plan()), "registered set != dispatch plan"


@pytest.mark.tier_b
def test_no_tool_declares_an_output_schema() -> None:
    """`output_schema=None` in _REGISTRATION_SETTINGS must still suppress it.

    Left to FastMCP, the `-> dict` return annotation derives an `outputSchema`
    that no catalog entry declares (mcp_adapter.py:151-153). That kwarg reaches
    FastMCP through **meta, so a rename would restore the derived schema
    silently -- this test is the thing that notices.
    """
    tools = _registered_tools()
    offenders = sorted(
        name for name, tool in tools.items()
        if getattr(tool, "output_schema", None) is not None
    )
    assert offenders == [], f"outputSchema leaked onto: {offenders}"


def test_handler_runs_on_the_caller_thread() -> None:
    """`run_in_thread=False` must still keep handlers off the anyio worker pool.

    Access handlers reach SQLite-backed governance state through one
    process-static OperationRouter, so the serial execution model depends on
    the handler running on the calling thread (mcp_adapter.py:154-158). Like
    output_schema this is passed via **meta and would fail silently.
    """
    import threading

    seen: dict[str, int] = {}

    class _ThreadRecordingAdapter:
        def __getattr__(self, _name):
            def _handler(*a, **k):
                seen["handler"] = threading.get_ident()
                return {}
            return _handler

    tools = {
        t.name: t
        for t in register_tools(FastMCP("Gepetto Access Service"),
                                _ThreadRecordingAdapter(), channel_tools())
    }
    caller = threading.get_ident()
    tools["access_read"].fn(path="x.txt")

    assert seen["handler"] == caller, (
        f"handler ran on thread {seen['handler']}, caller was {caller} -- "
        "run_in_thread=False no longer pins the handler to the caller thread"
    )


@pytest.mark.tier_b
def test_wire_title_is_the_humanized_canonical_name() -> None:
    """FastMCP 4 emits a top-level `title` per tool; pin its DERIVATION.

    D14 accepted these titles instead of suppressing them, and comms_harness
    attributes their 370 B as structure. That acceptance is only safe while the
    derivation stays deterministic and stays ours to predict, so this asserts
    the RULE rather than a frozen string list: a later FastMCP that humanizes
    differently, or sources titles from somewhere else, fails here loudly
    instead of silently moving 15 pieces of model-facing text and the wire byte
    anchor with them.

    Read from `to_mcp_tool()` -- the same conversion the server performs to
    answer `tools/list` -- so this is wire truth, not a Python-side attribute.
    """
    def humanized(name: str) -> str:
        return " ".join(part.capitalize() for part in name.split("_"))

    tools = _registered_tools()
    # Guard: a vacuous loop below would pass on an empty registration.
    assert len(tools) == 17

    wire = {
        name: tool.to_mcp_tool().model_dump(
            by_alias=True, exclude_none=True, mode="json"
        )
        for name, tool in tools.items()
    }

    missing = sorted(name for name, entry in wire.items() if "title" not in entry)
    assert missing == [], f"no top-level title on the wire for: {missing}"

    drifted = {
        name: (entry["title"], humanized(name))
        for name, entry in wire.items()
        if entry["title"] != humanized(name)
    }
    assert drifted == {}, (
        "FastMCP's title derivation changed (name: (emitted, expected)): "
        f"{drifted} -- re-measure the mcp.wire anchor before rebasing it"
    )
