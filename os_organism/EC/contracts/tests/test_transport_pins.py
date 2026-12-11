"""Row pins of today's channel differences (HTTP vs MCP vs Worker).

Each test pins one difference row (R4..R28) or the F165-07 status fix and is
named after it. A pin records today's behaviour of a row; it does not decide
whether the difference should stay.

The channels are the real adapters over one temporary workspace:
``internal_0`` on HTTP (read and write auto), ``external_1`` on MCP (read
auto, write confirmation) and ``internal_2``, the Worker's identity, over the
same HTTP app, as the file-service fixtures build them.
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import json
import re
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pydantic
import pytest
from fastapi.testclient import TestClient
from fastmcp import Client, FastMCP

from os_organism.EC.contracts.domains import fileops as domain
from os_organism.EC.contracts.execution import ExecutionResult
from os_organism.EC.contracts.governance_diagnostics import AUDIT_DIAGNOSTIC_KEYS
from os_organism.EC.file_service.adapters import mcp_adapter as mcp_module
from os_organism.EC.file_service.adapters.http_adapter import create_app
from os_organism.EC.file_service.adapters.http_common import (
    REFUSAL_HTTP_STATUS,
    refusal_http_status,
    routed_capability_to_http,
    routed_write_to_http,
)
from os_organism.EC.file_service.adapters.http_endpoints_fileops import EditRequest
from os_organism.EC.file_service.test_support import (
    TESTCLIENT_ADDR,
    apply_access_migrations,
    seed_anchor_binding,
    seed_ip_bindings,
)
from os_organism.EC.workerbee import result_envelope
from os_organism.EC.workerbee.http_adapter import LimitsModel
from os_organism.EC.workerbee.tool_executor import execute_tool_call
from os_organism.EC.workerbee.tool_result_projection import llm_tool_content
from os_organism.EC.workerbee.tool_schema import format_openai_tools
from os_organism.M2.flow.routed_results import RoutedCapabilityResult, RoutedWriteResult
from os_organism.M2.policy.capability_gate import CapabilityGate
from os_organism.M2.policy.worker_policy import evaluate_limits
from os_organism.MK.governance.testing import (
    SlotActivation,
    provision_test_governance_db,
)

# Every row pins today's channel behaviour as an observation (R4-R28, F165-07);
# the channels' own suites hold the properties, so this module runs at T3.
pytestmark = pytest.mark.tier_b


HTTP_CLIENT = "internal_0"
MCP_CLIENT = "external_1"
WORKER_CLIENT = "internal_2"  # the Worker's fixed identity (register R7)
_ANCHOR = "test-anchor-transport-pins"
TEXT = b"alpha\nbeta\ngamma\n"


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


@pytest.fixture
def world(tmp_path: Path) -> Iterator[SimpleNamespace]:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "t.txt").write_bytes(TEXT)
    (workspace / "docs").mkdir()
    (workspace / "docs" / "d.txt").write_text("doc\n")
    (workspace / "skip").mkdir()
    (workspace / "skip" / "s.txt").write_text("skipped\n")
    config_dir = workspace / "config"
    config_dir.mkdir()
    (workspace / "data").mkdir()
    apply_access_migrations(workspace / "data" / "access.db")
    governance_db = provision_test_governance_db(
        tmp_path,
        default_workspace_root=workspace,
        activate=[
            SlotActivation(
                slot=HTTP_CLIENT,
                grants={"file_access": {"read": "auto", "write": "auto"}},
            ),
            SlotActivation(
                slot=MCP_CLIENT,
                display_name="Claude",
                grants={"file_access": {"read": "auto", "write": "confirmation"}},
            ),
            SlotActivation(
                slot=WORKER_CLIENT,
                display_name="Spark",
                grants={"file_access": {"read": "auto", "write": "auto"}},
            ),
        ],
    )
    seed_ip_bindings(governance_db, {HTTP_CLIENT: ["127.0.0.1"], WORKER_CLIENT: ["127.0.0.1"]})
    seed_anchor_binding(governance_db, MCP_CLIENT, _ANCHOR)
    app = create_app(config_dir, mk_db_path=governance_db, data_dir=workspace / "data")
    yield SimpleNamespace(
        workspace=workspace,
        config_dir=config_dir,
        governance_db=governance_db,
        app=app,
        http=TestClient(app, client=TESTCLIENT_ADDR),
    )


@pytest.fixture
def mcp(world: SimpleNamespace) -> mcp_module.MCPAdapter:
    env = {"ACCESS_CLIENT_ID": MCP_CLIENT, "ACCESS_ADAPTER_ANCHOR": _ANCHOR}
    with patch.dict("os.environ", env):
        with patch("os_organism.EC.file_service.adapters.mcp_adapter.Path") as mock_path:
            mock_path.return_value.parent.parent = world.workspace
            return mcp_module.MCPAdapter(MCP_CLIENT, mk_db_path=world.governance_db, data_dir=world.workspace / "data")


def _post(world: SimpleNamespace, tool: str, **body: Any):
    return world.http.post(f"/{tool}", json={"client_id": HTTP_CLIENT, **body})


def _mcp_wire(adapter: mcp_module.MCPAdapter, calls: list[tuple[str, dict]]) -> list[Any]:
    """Call tools over the FastMCP wire, every MCP-channel tool registered."""
    server = FastMCP("transport-pins")
    mcp_module.register_tools(server, adapter, mcp_module.channel_tools())

    async def _run() -> list[Any]:
        async with Client(server) as client:
            return [
                await client.call_tool(tool, args, raise_on_error=False)
                for tool, args in calls
            ]

    return asyncio.run(_run())


def _worker_tool_params(tool: str) -> set[str]:
    (entry,) = [t for t in format_openai_tools(tool_names=[tool])]
    return set(entry["function"]["parameters"]["properties"])


# --- A. tool set -------------------------------------------------------------


def test_r4_http_takes_the_mcp_extra_params_the_worker_schema_omits(world, mcp) -> None:
    trimmed = _post(world, "access_tree", path=".", exclude_patterns=["skip"])
    full = _post(world, "access_tree", path=".")
    assert trimmed.status_code == full.status_code == 200
    assert "skip" in json.dumps(full.json())
    assert "skip" not in json.dumps(trimmed.json())
    searched = _post(world, "access_search_content", path=".", query="beta", context_lines=1)
    assert searched.status_code == 200, searched.json()

    mcp_params = {
        tool: {p.name for p in mcp_module.MANIFEST[tool].mcp_signature}
        for tool in ("access_tree", "access_search_content")
    }
    assert "exclude_patterns" in mcp_params["access_tree"]
    assert "context_lines" in mcp_params["access_search_content"]
    assert "exclude_patterns" not in _worker_tool_params("access_tree")
    assert "context_lines" not in _worker_tool_params("access_search_content")


def test_r5_worker_forwards_arguments_verbatim_to_http() -> None:
    sent: list[dict] = []
    ok = MagicMock(status_code=200, text=json.dumps({"status": "success", "tree": []}))

    def post(url, json=None, headers=None, timeout=None):  # noqa: A002 - httpx kwarg names
        sent.append(json)
        return ok

    execute_tool_call(
        "access_tree", {"path": ".", "exclude_patterns": ["skip"]},
        "http://s1", "pins", 12_000, post_fn=post, get_fn=post, sleep_fn=lambda _s: None,
    )
    assert sent == [{"path": ".", "exclude_patterns": ["skip"], "client_id": "internal_2"}]


def test_r6_unknown_argument_http_drops_mcp_refuses(world, mcp) -> None:
    http = _post(world, "access_read_preview", path="t.txt", not_a_param=1)
    assert http.status_code == 200
    assert http.json()["status"] == "success"
    assert "not_a_param" not in http.json()

    (refused,) = _mcp_wire(mcp, [("access_read_preview", {"path": "t.txt", "not_a_param": 1})])
    assert refused.is_error
    assert "unexpected_keyword_argument" in refused.content[0].text
    assert "not_a_param" in refused.content[0].text


# --- B. identity -------------------------------------------------------------

# One valid call per MCP-channel tool. A new tool fails the coverage assert
# until it is listed here -- that is the point.
_MCP_CALLS: dict[str, dict[str, Any]] = {
    "access_list": {"path": "."},
    "access_read": {"path": "t.txt"},
    "access_read_preview": {"path": "t.txt"},
    "access_read_tail": {"path": "t.txt"},
    "access_read_range": {"path": "t.txt", "start": 1, "end": 1},
    "access_tree": {"path": "."},
    "access_search_content": {"query": "beta"},
    "access_read_multi": {"paths": ["t.txt"]},
    "access_find": {"pattern": "*.txt"},
    "access_stat": {"path": "t.txt"},
    "access_write": {"path": "new.txt", "content": "x\n"},
    "access_append": {"path": "t.txt", "content": "x\n"},
    "access_edit": {"path": "t.txt", "edits": [{"old_text": "beta", "new_text": "BETA"}]},
    "access_edit_range": {
        "path": "t.txt", "start": 1, "end": 1, "replacement": "A", "base_sha256": _sha(TEXT),
    },
    "access_move": {"source_path": "t.txt", "destination_path": "moved.txt"},
    "access_delete": {"path": "t.txt"},
}


def test_r8_every_registered_mcp_tool_reaches_the_precheck(world, mcp) -> None:
    """Grants and viability are per call on MCP too: every tool registered on
    the wire -- the explicit access_edit / access_read_multi / access_poll
    included -- enters the gate's precheck. access_poll reaches it through
    the poll authorization of a request it owns (D4 poll rule)."""
    assert set(_MCP_CALLS) | {"access_poll"} == set(mcp_module.channel_tools())
    assert mcp_module.EXPLICIT_HANDLERS <= set(_MCP_CALLS) | {"access_poll"}

    seen: dict[str, list[str]] = {}
    real = CapabilityGate.precheck
    current: list[str] = []

    def spy(self, client_id, action, *args, **kwargs):
        seen.setdefault(current[-1], []).append(action)
        return real(self, client_id, action, *args, **kwargs)

    with patch.object(CapabilityGate, "precheck", spy), patch("time.sleep"):
        request_id = None
        for tool, args in _MCP_CALLS.items():
            current.append(tool)
            (result,) = _mcp_wire(mcp, [(tool, args)])
            assert not result.is_error, (tool, result.content[0].text)
            body = json.loads(result.content[0].text)
            if tool == "access_write":
                assert body["status"] == "pending_confirmation", body
                request_id = body["meta"]["request_id"]
        current.append("access_poll")
        (polled,) = _mcp_wire(mcp, [("access_poll", {"request_id": request_id})])
        assert not polled.is_error, polled.content[0].text

    missing = sorted(set(mcp_module.channel_tools()) - set(seen))
    assert missing == []
    assert seen["access_poll"] == ["write"]


# --- C. pre-routing ----------------------------------------------------------


def test_r9_pre_routing_identity_bodies(world) -> None:
    missing = world.http.post("/access_read_preview", json={"path": "t.txt"})
    assert missing.status_code == 400
    assert missing.json() == {
        "status": "error",
        "error": "MissingClientId",
        "message": "client_id required in X-Access-Client-Id header or request body",
    }

    stranger = TestClient(world.app, client=("10.9.9.9", 50000))
    foreign = stranger.post("/access_read_preview", json={"client_id": HTTP_CLIENT, "path": "t.txt"})
    assert foreign.status_code == 403
    assert foreign.json() == {"status": "denied", "reason": "IP 10.9.9.9 not in allowlist"}


def test_r11_empty_edit_batch_is_rejected_at_the_model(world, mcp) -> None:
    with pytest.raises(pydantic.ValidationError):
        EditRequest(path="t.txt", edits=[])

    http = _post(world, "access_edit", path="t.txt", edits=[])
    assert http.status_code == 422
    (error,) = http.json()["detail"]
    assert error["loc"] == ["body", "edits"]
    assert error["type"] == "too_short"

    assert mcp.handle_edit("t.txt", [])["status"] == "error"
    assert (world.workspace / "t.txt").read_bytes() == TEXT


def test_r12_unknown_tool_and_202_without_request_id(mcp) -> None:
    (unknown,) = _mcp_wire(mcp, [("access_no_such_tool", {})])
    assert unknown.is_error
    assert unknown.content[0].text == "Unknown tool: 'access_no_such_tool'"
    with pytest.raises(ValueError, match="not declared for the MCP channel"):
        mcp_module.register_tools(FastMCP("x"), mcp, ["access_no_such_tool"])

    accepted = MagicMock(status_code=202)
    accepted.json.return_value = {"status": "pending_confirmation"}
    result = execute_tool_call(
        "access_write", {"path": "t.txt", "content": "x"}, "http://s1", "pins", 12_000,
        post_fn=lambda *a, **k: accepted, get_fn=lambda *a, **k: pytest.fail("polled"),
        sleep_fn=lambda _s: None,
    )
    assert result["status"] == "error"
    assert result["failure_class"] == "unknown"
    assert "HTTP 202 but no request_id in response" in json.dumps(result)


def test_r13_write_cap_is_a_worker_local_default() -> None:
    assert LimitsModel.model_fields["max_write_ops_per_task"].default == 10
    (field,) = [f for f in dataclasses.fields(result_envelope.Limits)
                if f.name == "max_write_ops_per_task"]
    assert field.default == 10
    # M2 sends no write-op limit: the Worker default is the whole truth.
    assert "max_write_ops_per_task" not in vars(evaluate_limits({}))


# --- D. error envelope -------------------------------------------------------


def test_r16_one_refusal_status_table() -> None:
    assert REFUSAL_HTTP_STATUS == {
        "edit_invalid": 422,
        "edit_validation_failed": 422,
        "invalid_range": 422,
        "stale_base": 409,
        "mixed_newlines": 409,
        "s1_unavailable": 503,
        "hub_unavailable": 503,
        "hash_unavailable": 503,
        "unsupported_action": 400,
    }
    for reason, status in REFUSAL_HTTP_STATUS.items():
        assert refusal_http_status(reason) == status
    assert refusal_http_status("operation_failed") == 500
    assert refusal_http_status(domain.DESTINATION_EXISTS.name) == 500
    assert refusal_http_status(None) == 500


@pytest.mark.parametrize(
    "failure_class, reason, expected",
    [
        ("operation_failed", None, "operation_failed"),
        (None, None, "operation_failed"),
        ("stale_base", "re-read and retry", "re-read and retry"),
    ],
)
def test_r17_http_error_body_always_carries_a_reason(failure_class, reason, expected) -> None:
    """MCP's rule (`mcp_adapter._build_error_response`): the router's reason,
    else the failure class, else operation_failed."""
    routed = RoutedWriteResult(outcome="error", failure_class=failure_class, reason=reason)
    _status, body = routed_write_to_http(routed)
    assert body["reason"] == expected


def test_r18_http_edit_dry_run_body_has_no_audit_keys(world) -> None:
    resp = _post(
        world, "access_edit", path="t.txt", dry_run=True,
        edits=[{"old_text": "beta", "new_text": "BETA"}],
    )
    body = resp.json()
    assert resp.status_code == 200, body
    assert body["dry_run"] is True
    assert body["path"] == "t.txt"
    assert "+BETA" in body["diff"]
    assert set(body) & set(AUDIT_DIAGNOSTIC_KEYS) == set()


# --- E. result envelope ------------------------------------------------------


@pytest.mark.parametrize(
    "tool, args",
    [
        ("access_read", {}),
        ("access_read_preview", {"lines": 2}),
        ("access_read_tail", {"lines": 2}),
        ("access_read_range", {"start": 1, "end": 2}),
    ],
)
def test_r22_http_single_reads_echo_the_requested_path(world, mcp, tool, args) -> None:
    """One source for both channels: the router's read result carries the
    requested `path`; the MCP body keeps its pre-R22 bytes (path last)."""
    (action,) = mcp_module.MANIFEST[tool].actions
    routed = mcp.router.route_capability(MCP_CLIENT, action, {"path": "t.txt", **args}, "mcp")
    assert routed.data["path"] == "t.txt"

    http = _post(world, tool, path="t.txt", **args)
    assert http.status_code == 200, http.json()
    assert http.json()["path"] == "t.txt"
    (wire,) = _mcp_wire(mcp, [(tool, {"path": "t.txt", **args})])
    body = json.loads(wire.content[0].text)
    assert body["path"] == "t.txt"
    assert list(body)[-1] == "path"


# --- F. pending --------------------------------------------------------------


def test_r28_mcp_retry_hints_are_3_and_5(mcp) -> None:
    assert mcp_module.MCPAdapter.RETRY_AFTER_READ_SECONDS == 3
    assert mcp_module.MCPAdapter.RETRY_AFTER_WRITE_SECONDS == 5
    with patch("time.sleep"):
        pending = mcp.handle_write("new.txt", "x\n")
    assert pending["status"] == "pending_confirmation"
    assert pending["meta"]["retry_after_seconds"] == 5


# --- F165-07: one refusal status for file and capability routes --------------

_EDIT_REFUSALS = [
    ("stale_base", 409),
    ("invalid_range", 422),
    ("mixed_newlines", 409),
]


@pytest.mark.parametrize("reason, status", _EDIT_REFUSALS)
def test_f165_07_file_route_refusal_statuses(world, reason, status) -> None:
    mixed = b"alpha\r\nbeta\ngamma\n"
    (world.workspace / "m.txt").write_bytes(mixed)
    request = {
        "stale_base": {"path": "t.txt", "start": 1, "end": 1, "base_sha256": _sha(b"old")},
        "invalid_range": {"path": "t.txt", "start": 9, "end": 9, "base_sha256": _sha(TEXT)},
        "mixed_newlines": {"path": "m.txt", "start": 1, "end": 1, "base_sha256": _sha(mixed)},
    }[reason]
    resp = _post(world, "access_edit_range", replacement="X", **request)
    body = resp.json()
    assert (resp.status_code, body["failure_class"]) == (status, reason), body
    assert body["reason"]

    # The Worker decodes the class from the body, whatever the status: the
    # model sees what it saw at the old 500, the "HTTP <status>:" prefix of
    # the message aside.
    def worker_view(post_fn) -> dict:
        return llm_tool_content(execute_tool_call(
            "access_edit_range", {"replacement": "X", **request}, "http://testserver", "pins",
            12_000, post_fn=post_fn, get_fn=world.http.get, sleep_fn=lambda _s: None,
        ))

    def replay(code: int):
        canned = MagicMock(status_code=code, text=resp.text)
        canned.json.return_value = body
        return lambda *_a, **_k: canned

    def unprefixed(view: dict) -> dict:
        return {**view, "message": re.sub(r"^HTTP \d{3}: ", "", view["message"])}

    def in_process(url, **kwargs):  # an in-process call has no network timeout
        kwargs.pop("timeout", None)
        return world.http.post(url, **kwargs)

    seen = worker_view(in_process)
    assert seen["message"].startswith(f"HTTP {status}: ")
    assert seen == worker_view(replay(status))
    assert unprefixed(seen) == unprefixed(worker_view(replay(500)))
    assert (world.workspace / "t.txt").read_bytes() == TEXT
    assert (world.workspace / "m.txt").read_bytes() == mixed


@pytest.mark.parametrize("reason, status", _EDIT_REFUSALS + [("destination_exists", 500)])
def test_f165_07_capability_route_refusal_statuses(reason, status) -> None:
    """The generic route's executor refusal keys the same table -- no blanket
    422 -- and keeps its payload fields; an unmapped refusal stays 500."""
    failure = domain.failure_reason(reason)
    payload = {name: 3 for name in failure.data_fields} or None
    routed = RoutedCapabilityResult(
        outcome="error",
        result=ExecutionResult(outcome="refused", payload=payload, failure=failure),
        failure_class=failure.name,
    )
    code, body = routed_capability_to_http(routed)
    assert (code, body["failure_class"], body["reason"]) == (status, reason, reason)
    for name in failure.data_fields:
        assert body[name] == 3
