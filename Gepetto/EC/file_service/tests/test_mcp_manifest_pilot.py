# ---
# Header_Standard: "V1.4"
# Title: "MCP Manifest-Driven Pilot Tests (BL-090 AP-3a)"
# DocType: "Test"
# CodeType: "Tests"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests.MCPManifestPilot"
# FilePath: "Gepetto/EC/file_service/tests/test_mcp_manifest_pilot.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Emerging"
# Status: "Active"
# Summary: >
#   AP-3a feasibility gate. Freezes the canonical MCP registration snapshot for
#   all 15 tools (the byte-identical yardstick for AP-3b) and proves the pilot
#   tool (access_read) can be registered manifest-driven (signature regenerated
#   from the capability manifest) at byte-identical schema + behavioral parity.
#   The snapshot preserves pydantic specifics verbatim (absent param
#   descriptions, injected titles, default entries) -- it must NOT normalize
#   them away.
# DocID: "bl090-mcp-manifest-pilot-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.FileService.MCPAdapter"
#   - "Gepetto.EC.Contracts.CapabilityManifest"
# DependsOn:
#   - "pip:pytest"
#   - "pip:mcp@1.28.1"
# ---

"""AP-3a: canonical MCP baseline (all 15) + manifest-driven access_read pilot."""

from __future__ import annotations

import inspect
import json

import pytest
from mcp.server.fastmcp import FastMCP

from Gepetto.EC.file_service.adapters.mcp_adapter import (
    _manifest_tool_fn,
    register_tools,
)

# Canonical MCP registration yardstick, captured from the live registration
# (§3.5). Preserves pydantic specifics verbatim -- absent param descriptions,
# injected per-property + top-level titles, and default entries. This is the
# byte-identical baseline AP-3b must reproduce for every tool. Do NOT edit to
# make a test pass: a diff here is a real declaration change (a finding).
_BASELINE_JSON = r"""
{
  "access_append": {"annotations": {"destructiveHint": false, "idempotentHint": false, "openWorldHint": false, "readOnlyHint": false, "title": null}, "description": "Append content to an existing file.", "inputSchema": {"properties": {"content": {"title": "Content", "type": "string"}, "path": {"title": "Path", "type": "string"}}, "required": ["path", "content"], "title": "access_appendArguments", "type": "object"}},
  "access_delete": {"annotations": {"destructiveHint": true, "idempotentHint": false, "openWorldHint": false, "readOnlyHint": false, "title": null}, "description": "Delete a file (directories not supported).", "inputSchema": {"properties": {"path": {"title": "Path", "type": "string"}}, "required": ["path"], "title": "access_deleteArguments", "type": "object"}},
  "access_edit": {"annotations": {"destructiveHint": true, "idempotentHint": false, "openWorldHint": false, "readOnlyHint": false, "title": null}, "description": "Apply search-and-replace edits. Set dry_run=True to preview changes without writing.", "inputSchema": {"properties": {"dry_run": {"default": false, "title": "Dry Run", "type": "boolean"}, "edits": {"items": {"additionalProperties": true, "type": "object"}, "title": "Edits", "type": "array"}, "path": {"title": "Path", "type": "string"}}, "required": ["path", "edits"], "title": "access_editArguments", "type": "object"}},
  "access_find": {"annotations": {"destructiveHint": null, "idempotentHint": null, "openWorldHint": false, "readOnlyHint": true, "title": null}, "description": "Find files or directories by glob pattern (name match, not content). Returns matching relative paths.", "inputSchema": {"properties": {"max_results": {"default": 20, "title": "Max Results", "type": "integer"}, "path": {"default": ".", "title": "Path", "type": "string"}, "pattern": {"default": "*", "title": "Pattern", "type": "string"}, "type": {"default": "any", "title": "Type", "type": "string"}}, "title": "access_findArguments", "type": "object"}},
  "access_list": {"annotations": {"destructiveHint": null, "idempotentHint": null, "openWorldHint": false, "readOnlyHint": true, "title": null}, "description": "List directory contents for a relative workspace path.", "inputSchema": {"properties": {"path": {"title": "Path", "type": "string"}}, "required": ["path"], "title": "access_listArguments", "type": "object"}},
  "access_poll": {"annotations": {"destructiveHint": null, "idempotentHint": null, "openWorldHint": false, "readOnlyHint": true, "title": null}, "description": "Poll the status of a pending operation by request_id.\n\nUse this when a previous tool call returned status='pending_confirmation'\nor status='session_required' with a request_id in meta. Returns the\ncurrent state of the operation.\n\nOn approved (read-session): meta.repeat_original_call=True signals\nthat you should repeat the original read tool call with the same\nparameters; the now-active session will deliver the file content.\n\nOn success (write): the executed operation result is in data.\nOn pending: meta.retry_after_seconds suggests when to poll again.\nOn denied/rejected/expired/error: terminal, do not retry.", "inputSchema": {"properties": {"request_id": {"title": "Request Id", "type": "string"}}, "required": ["request_id"], "title": "access_pollArguments", "type": "object"}},
  "access_read": {"annotations": {"destructiveHint": null, "idempotentHint": null, "openWorldHint": false, "readOnlyHint": true, "title": null}, "description": "Read the complete contents of a file. Path is relative.", "inputSchema": {"properties": {"path": {"title": "Path", "type": "string"}}, "required": ["path"], "title": "access_readArguments", "type": "object"}},
  "access_read_multi": {"annotations": {"destructiveHint": null, "idempotentHint": null, "openWorldHint": false, "readOnlyHint": true, "title": null}, "description": "Read multiple files at once (first N lines, or complete files when full=true). Returns partial results on per-file errors.", "inputSchema": {"properties": {"full": {"default": false, "title": "Full", "type": "boolean"}, "lines": {"default": 80, "title": "Lines", "type": "integer"}, "paths": {"items": {"type": "string"}, "title": "Paths", "type": "array"}}, "required": ["paths"], "title": "access_read_multiArguments", "type": "object"}},
  "access_read_preview": {"annotations": {"destructiveHint": null, "idempotentHint": null, "openWorldHint": false, "readOnlyHint": true, "title": null}, "description": "Read the first N lines of a file for a quick preview. Path is relative.", "inputSchema": {"properties": {"lines": {"default": 80, "title": "Lines", "type": "integer"}, "path": {"title": "Path", "type": "string"}}, "required": ["path"], "title": "access_read_previewArguments", "type": "object"}},
  "access_read_range": {"annotations": {"destructiveHint": null, "idempotentHint": null, "openWorldHint": false, "readOnlyHint": true, "title": null}, "description": "Read a line range from a file. Lines are 1-based and inclusive.", "inputSchema": {"properties": {"end": {"title": "End", "type": "integer"}, "path": {"title": "Path", "type": "string"}, "start": {"title": "Start", "type": "integer"}}, "required": ["path", "start", "end"], "title": "access_read_rangeArguments", "type": "object"}},
  "access_read_tail": {"annotations": {"destructiveHint": null, "idempotentHint": null, "openWorldHint": false, "readOnlyHint": true, "title": null}, "description": "Read the last N lines of a file. Useful for logs and recent entries.", "inputSchema": {"properties": {"lines": {"default": 80, "title": "Lines", "type": "integer"}, "path": {"title": "Path", "type": "string"}}, "required": ["path"], "title": "access_read_tailArguments", "type": "object"}},
  "access_search_content": {"annotations": {"destructiveHint": null, "idempotentHint": null, "openWorldHint": false, "readOnlyHint": true, "title": null}, "description": "Search for text within files (grep-like). Skips binary files.", "inputSchema": {"properties": {"context_lines": {"default": 2, "title": "Context Lines", "type": "integer"}, "file_pattern": {"default": "*", "title": "File Pattern", "type": "string"}, "max_results": {"default": 20, "title": "Max Results", "type": "integer"}, "path": {"default": ".", "title": "Path", "type": "string"}, "query": {"title": "Query", "type": "string"}}, "required": ["query"], "title": "access_search_contentArguments", "type": "object"}},
  "access_stat": {"annotations": {"destructiveHint": null, "idempotentHint": null, "openWorldHint": false, "readOnlyHint": true, "title": null}, "description": "Return metadata (existence, type, size, mtime) for a path without reading it. Path is relative.", "inputSchema": {"properties": {"path": {"title": "Path", "type": "string"}}, "required": ["path"], "title": "access_statArguments", "type": "object"}},
  "access_tree": {"annotations": {"destructiveHint": null, "idempotentHint": null, "openWorldHint": false, "readOnlyHint": true, "title": null}, "description": "Recursive directory tree. Set max_depth to limit traversal.", "inputSchema": {"properties": {"exclude_patterns": {"default": ["__pycache__", ".git", "node_modules", "venv"], "items": {"type": "string"}, "title": "Exclude Patterns", "type": "array"}, "max_depth": {"default": 3, "title": "Max Depth", "type": "integer"}, "path": {"default": ".", "title": "Path", "type": "string"}}, "title": "access_treeArguments", "type": "object"}},
  "access_write": {"annotations": {"destructiveHint": true, "idempotentHint": false, "openWorldHint": false, "readOnlyHint": false, "title": null}, "description": "Overwrite a file completely.", "inputSchema": {"properties": {"content": {"title": "Content", "type": "string"}, "path": {"title": "Path", "type": "string"}}, "required": ["path", "content"], "title": "access_writeArguments", "type": "object"}}
}
"""
BASELINE = json.loads(_BASELINE_JSON)


class _SpyAdapter:
    """Records handle_read calls; returns a configurable canned response.

    Any other handler returns {} (the pilot only exercises access_read).
    """

    def __init__(self, read_response):
        self.read_response = read_response
        self.read_calls = []

    def handle_read(self, path):
        self.read_calls.append(path)
        return self.read_response

    def __getattr__(self, _name):
        return lambda *a, **k: {}


def _annotations_dict(tool):
    a = tool.annotations
    if a is None:
        return None
    return {
        k: getattr(a, k)
        for k in ("title", "readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint")
    }


def _snapshot(tool):
    return {
        "description": tool.description,
        "annotations": _annotations_dict(tool),
        "inputSchema": tool.parameters,
    }


def _registered_tools():
    mcp = FastMCP("Gepetto Access Service")
    register_tools(mcp, _SpyAdapter({}))
    return {t.name: t for t in mcp._tool_manager.list_tools()}


# ============================================================================
# Yardstick: live registration == frozen baseline for all 15 (canonical form)
# ============================================================================


def test_all_tools_match_canonical_baseline() -> None:
    tools = _registered_tools()
    assert set(tools) == set(BASELINE)
    for name in sorted(BASELINE):
        live = json.dumps(_snapshot(tools[name]), sort_keys=True)
        expected = json.dumps(BASELINE[name], sort_keys=True)
        assert live == expected, f"{name}: MCP declaration drifted from baseline"


# ============================================================================
# Pilot: access_read is manifest-driven, byte-identical, behaviorally parity
# ============================================================================


def test_access_read_schema_byte_identical() -> None:
    tools = _registered_tools()
    live = json.dumps(_snapshot(tools["access_read"]), sort_keys=True)
    expected = json.dumps(BASELINE["access_read"], sort_keys=True)
    assert live == expected


def test_access_read_behavioral_parity_success_and_error() -> None:
    # Success passthrough.
    ok = {"status": "success", "data": {"content": "hello"}}
    spy = _SpyAdapter(ok)
    mcp = FastMCP("Gepetto Access Service")
    register_tools(mcp, spy)
    read = {t.name: t for t in mcp._tool_manager.list_tools()}["access_read"]
    assert read.fn(path="foo.txt") == ok
    assert spy.read_calls == ["foo.txt"]

    # Error passthrough (adapter error dict returned verbatim).
    err = {"status": "error", "failure_class": "ownership_violation"}
    spy2 = _SpyAdapter(err)
    mcp2 = FastMCP("Gepetto Access Service")
    register_tools(mcp2, spy2)
    read2 = {t.name: t for t in mcp2._tool_manager.list_tools()}["access_read"]
    assert read2.fn(path="denied.txt") == err
    assert spy2.read_calls == ["denied.txt"]


# ============================================================================
# Codegen unit tests (constraint: test the manifest-driven builder itself)
# ============================================================================


def test_manifest_tool_fn_regenerates_access_read_signature() -> None:
    calls = []
    fn = _manifest_tool_fn("access_read", lambda **kw: calls.append(kw) or {"ok": True})

    assert fn.__name__ == "access_read"
    sig = inspect.signature(fn)
    assert list(sig.parameters) == ["path"]
    assert sig.parameters["path"].annotation is str
    assert sig.parameters["path"].default is inspect.Parameter.empty
    assert fn(path="x") == {"ok": True}
    assert calls == [{"path": "x"}]


def test_manifest_tool_fn_refuses_optional_params_ap3b_guard() -> None:
    # access_read_preview has an optional `lines` param whose default value is
    # NOT manifest data -> the builder must refuse it (AP-3b prerequisite),
    # never silently emit a signature without the real default.
    with pytest.raises(NotImplementedError):
        _manifest_tool_fn("access_read_preview", lambda **kw: {})
