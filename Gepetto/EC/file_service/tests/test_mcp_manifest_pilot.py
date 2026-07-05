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
from unittest.mock import Mock, patch

from mcp.server.fastmcp import FastMCP

from Gepetto.EC.contracts.capability_manifest import MANIFEST
from Gepetto.EC.workerbee.tool_schema import CANONICAL_TOOLS
from Gepetto.EC.file_service.adapters.mcp_adapter import (
    _DISPATCH,
    MCPAdapter,
    _catalog_meta,
    _mcp_signature_tool_fn,
    register_tools,
)

# Canonical MCP registration yardstick, captured from the live registration
# (§3.5). Preserves pydantic specifics verbatim -- absent param descriptions,
# injected per-property + top-level titles, and default entries. This is the
# byte-identical baseline the manifest-driven seam must reproduce for every
# tool. Do NOT edit to make a test pass: a diff here is a real declaration
# change (a finding). One DECLARED change lives here: access_edit.edits.items
# was enriched in AP-3d (list[dict] additionalProperties flattening -> explicit
# old_text/new_text object schema); every other tool stays as AP-3c froze it.
_BASELINE_JSON = r"""
{
  "access_append": {"annotations": {"destructiveHint": false, "idempotentHint": false, "openWorldHint": false, "readOnlyHint": false, "title": null}, "description": "Append content to an existing file.", "inputSchema": {"properties": {"content": {"title": "Content", "type": "string"}, "path": {"title": "Path", "type": "string"}}, "required": ["path", "content"], "title": "access_appendArguments", "type": "object"}},
  "access_delete": {"annotations": {"destructiveHint": true, "idempotentHint": false, "openWorldHint": false, "readOnlyHint": false, "title": null}, "description": "Delete a file (directories not supported).", "inputSchema": {"properties": {"path": {"title": "Path", "type": "string"}}, "required": ["path"], "title": "access_deleteArguments", "type": "object"}},
  "access_edit": {"annotations": {"destructiveHint": true, "idempotentHint": false, "openWorldHint": false, "readOnlyHint": false, "title": null}, "description": "Apply search-and-replace edits. Set dry_run=True to preview changes without writing.", "inputSchema": {"properties": {"dry_run": {"default": false, "title": "Dry Run", "type": "boolean"}, "edits": {"items": {"properties": {"new_text": {"type": "string"}, "old_text": {"type": "string"}}, "required": ["old_text", "new_text"], "type": "object"}, "title": "Edits", "type": "array"}, "path": {"title": "Path", "type": "string"}}, "required": ["path", "edits"], "title": "access_editArguments", "type": "object"}},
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


def test_write_tool_dispatch_parity() -> None:
    # A write tool registered through the seam dispatches path+content to
    # handle_write and returns its result verbatim.
    pending = {"status": "pending_confirmation", "meta": {"request_id": "req_x"}}
    spy = _SpyAdapter(pending)
    mcp = FastMCP("Gepetto Access Service")
    register_tools(mcp, spy)
    write = {t.name: t for t in mcp._tool_manager.list_tools()}["access_write"]
    assert write.fn(path="out.txt", content="body") == pending
    assert spy.write_calls == [("out.txt", "body")]


class TestWriteApproveThroughSeam:
    """Constraint: the seam reaches the SAME governance workflow-approval cycle
    as the pre-migration hand-written registration -- not just kwarg passthrough.
    Uses the real MCPAdapter (mcp_adapter fixture) + register_tools, and drives
    the pending -> approve/execute cycle through the registered tool's fn."""

    def _registered(self, adapter):
        mcp = FastMCP("Gepetto Access Service")
        register_tools(mcp, adapter)
        return {t.name: t for t in mcp._tool_manager.list_tools()}

    @patch("time.sleep")
    def test_seam_write_enters_pending_confirmation(self, _sleep, mcp_adapter, temp_workspace):
        tools = self._registered(mcp_adapter)
        result = tools["access_write"].fn(path="seam_write.txt", content="New Content")
        # Same workflow-approval branch as direct handle_write (test_mcp_writes):
        assert result["status"] == "pending_confirmation"
        assert result["meta"]["request_id"].startswith("req_")
        assert result["meta"]["request_kind"] == "write_operation"
        assert result["meta"]["poll_tool"] == "access_poll"

    @patch("time.sleep")
    def test_seam_write_approve_executes(self, _sleep, mcp_adapter, temp_workspace):
        from Gepetto.M2.flow.operation_result import OperationResult

        target = temp_workspace["workspace"] / "seam_approved.txt"
        target.write_text("before", encoding="utf-8")
        # Fast-path poll observes a terminal executed state (as test_mcp_delete).
        mcp_adapter.confirmation_hub.get_request = Mock(
            return_value=OperationResult(
                operation="write",
                outcome="executed",
                request_id="req_mock_approved",
                current_status="executed",
                details={"client_id": "external_1"},
            )
        )
        tools = self._registered(mcp_adapter)
        result = tools["access_write"].fn(path="seam_approved.txt", content="after")
        assert result["outcome"] == "executed"


# ============================================================================
# Codegen unit tests (constraint: test the manifest-driven builder itself)
# ============================================================================


def test_mcp_signature_tool_fn_regenerates_access_read_signature() -> None:
    calls = []
    fn = _mcp_signature_tool_fn(
        MANIFEST["access_read"], lambda **kw: calls.append(kw) or {"ok": True}
    )
    assert fn.__name__ == "access_read"
    sig = inspect.signature(fn)
    assert list(sig.parameters) == ["path"]
    assert sig.parameters["path"].annotation is str
    assert sig.parameters["path"].default is inspect.Parameter.empty
    assert fn(path="x") == {"ok": True}
    assert calls == [{"path": "x"}]


# ============================================================================
# AP-3c: _DISPATCH bidirectional guard (Grant-Gap discipline)
# ============================================================================


def test_dispatch_map_covers_every_manifest_tool() -> None:
    # (a) every manifest tool has a _DISPATCH entry resolving to a real handler.
    for name in MANIFEST:
        assert name in _DISPATCH, f"{name}: missing from _DISPATCH"
        assert hasattr(MCPAdapter, _DISPATCH[name]), f"{name}: handler {_DISPATCH[name]} missing"


def test_dispatch_map_has_no_orphan_entries() -> None:
    # (b) no _DISPATCH entry without a corresponding manifest tool.
    assert set(_DISPATCH) == set(MANIFEST)


# ============================================================================
# AP-3b: signature source completion -- regenerate all 15 from mcp_signature
# ============================================================================


def _regenerated_tools():
    """Register all 15 tools from cap.mcp_signature via the AP-3c seam."""
    mcp = FastMCP("Gepetto Access Service")
    for name, cap in MANIFEST.items():
        mcp.tool(**_catalog_meta(name))(_mcp_signature_tool_fn(cap, lambda **kw: {}))
    return {t.name: t for t in mcp._tool_manager.list_tools()}


def test_guard2_regeneration_byte_identical_all_15() -> None:
    # GUARD #2: a signature rebuilt from mcp_signature regenerates a canonical
    # snapshot byte-identical to the frozen AP-3a baseline, for ALL 15 tools.
    # Any failure => a field is missing from the manifest source.
    tools = _regenerated_tools()
    assert set(tools) == set(BASELINE)
    for name in sorted(BASELINE):
        live = json.dumps(_snapshot(tools[name]), sort_keys=True)
        expected = json.dumps(BASELINE[name], sort_keys=True)
        assert live == expected, f"{name}: regenerated schema != baseline"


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


def test_mcp_signature_param_order_matches_live_schema() -> None:
    # Parameter ORDER: manifest mcp_signature order == live MCP schema property
    # order (pydantic emits properties in signature order).
    live = _registered_tools()
    for name, cap in MANIFEST.items():
        live_order = list(live[name].parameters.get("properties", {}).keys())
        assert [mp.name for mp in cap.mcp_signature] == live_order, name


def test_all_optional_tools_omit_required_key() -> None:
    # access_find / access_tree are all-optional -> pydantic omits `required`.
    tools = _regenerated_tools()
    for name in ("access_find", "access_tree"):
        assert all(not mp.required for mp in MANIFEST[name].mcp_signature)
        assert "required" not in tools[name].parameters


def test_mcp_only_params_present_and_never_in_worker() -> None:
    # The two MCP-only params are in mcp_signature with correct kind/default...
    sc = {mp.name: mp for mp in MANIFEST["access_search_content"].mcp_signature}
    assert sc["context_lines"].kind == "int" and sc["context_lines"].default == 2
    tr = {mp.name: mp for mp in MANIFEST["access_tree"].mcp_signature}
    assert tr["exclude_patterns"].kind == "list[str]"
    assert tr["exclude_patterns"].default == ["__pycache__", ".git", "node_modules", "venv"]

    # ...and never leak into the worker projection (catalog `parameters`).
    assert "context_lines" not in CANONICAL_TOOLS["access_search_content"]["parameters"]
    assert "exclude_patterns" not in CANONICAL_TOOLS["access_tree"]["parameters"]


# ============================================================================
# AP-3d: declared MCP array-item enrichment (access_edit only)
# ============================================================================

# The AP-3c live form of access_edit.edits.items (list[dict] flattening).
_AP3C_EDIT_ITEMS_BEFORE = {"additionalProperties": True, "type": "object"}


def test_only_access_edit_changed_vs_ap3c() -> None:
    # AP-3d changes exactly ONE tool. Every other tool is byte-identical to the
    # frozen baseline, and access_edit differs ONLY in edits.items.
    tools = _registered_tools()
    for name in BASELINE:
        if name == "access_edit":
            continue
        assert json.dumps(_snapshot(tools[name]), sort_keys=True) == json.dumps(
            BASELINE[name], sort_keys=True
        ), f"{name}: unexpectedly changed"

    live = tools["access_edit"].parameters["properties"]
    base = BASELINE["access_edit"]["inputSchema"]["properties"]
    # Only `edits` differs; path/dry_run identical.
    for p in ("path", "dry_run"):
        assert json.dumps(live[p], sort_keys=True) == json.dumps(base[p], sort_keys=True)
    # edits wrapper (title/type) unchanged; only items enriched.
    assert live["edits"]["title"] == "Edits" and live["edits"]["type"] == "array"


def test_access_edit_items_enriched_not_flattened() -> None:
    tools = _registered_tools()
    items = tools["access_edit"].parameters["properties"]["edits"]["items"]
    # The intended richer form: explicit properties + required, NO additionalProperties.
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


def test_access_read_multi_paths_unchanged_noop() -> None:
    # read_multi.paths was already list[str] == catalog rich form: AP-3d no-op.
    tools = _registered_tools()
    assert tools["access_read_multi"].parameters["properties"]["paths"]["items"] == {
        "type": "string"
    }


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
    from Gepetto.EC.file_service.adapters.http_endpoints_fileops import (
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
