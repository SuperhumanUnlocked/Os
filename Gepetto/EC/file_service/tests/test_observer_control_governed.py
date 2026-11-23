"""The governed observer_control path over the production seams (BL-192 AP-6b):
S1 operator route -> capability gate with the MK grant -> the observer_control
executor, whose HTTP (/health) and pipe seams are doubled. No Observer runs.
"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import httpx2
import pytest
from fastapi.testclient import TestClient

from Gepetto.EC.contracts import tool_catalog
from Gepetto.EC.file_service import observer_control_executor as oc
from Gepetto.EC.file_service.adapters import mcp_adapter
from Gepetto.EC.file_service.adapters.http_adapter import create_app
from Gepetto.EC.file_service.test_support import (
    TESTCLIENT_ADDR,
    apply_access_migrations,
    seed_ip_bindings,
)
from Gepetto.EC.workerbee.tool_schema import CANONICAL_TOOLS
from Gepetto.M2.flow.operation_router import OperationRouter
from Gepetto.MK.governance.store import MKStore
from Gepetto.MK.governance.testing import SlotActivation, provision_test_governance_db
from Gepetto.MK.governance.tooling import GovernanceTooling

CADDY_PORT = 18080
ORIGIN = "http://127.0.0.1:18080"
START_ID = "1795000000000-4242"
PIPE = r"\\.\pipe\epoptis-observer-control-0123456789abcdef"
SCAN = "/ops/observer/request-scan"
SCHEDULE = "/ops/observer/configure-schedule"
OBSERVER_NAMES = {"observer_request_scan", "observer_configure_schedule"}
ALL_TARGETS = [{"target": "production"}, {"target": "lane_1"}, {"target": "lane_2"}]
ALL_SCHEDULED = [{**t, "next_due": "2026-11-24T09:00:00.000Z"} for t in ALL_TARGETS]


class Health:
    def __init__(self, *, raises=None, **body):
        self.raises = raises
        self.body = {"origin": ORIGIN, "start_id": START_ID, "control": PIPE, **body}
        self.calls = 0

    def __call__(self, url, nonce, timeout_s):
        self.calls += 1
        if self.raises is not None:
            raise self.raises
        return 200, {**self.body, "nonce": nonce}


class Pipe:
    """Answers each request with ``outcome`` (and reason/targets), echoing ids."""

    def __init__(self, outcome="QUEUED", reason=None, detail=None, targets=(), delay=0.0):
        self.outcome, self.reason, self.detail = outcome, reason, detail
        self.targets, self.delay = list(targets), delay
        self.requests = []

    def __call__(self, name, line, open_wait_s, answer_timeout_s):
        request = json.loads(line)
        self.requests.append(request)
        time.sleep(self.delay)
        return (json.dumps({
            "action_id": request["action_id"], "start_id": request["start_id"],
            "instance": "lane-1", "outcome": self.outcome, "reason": self.reason,
            "detail": self.detail, "targets": self.targets,
        }) + "\n").encode()


class World:
    """The real S1 HTTP composition (create_app) over a fresh seeded governance
    DB, with the executor's two seams doubled."""

    def __init__(self, tmp_path: Path, *, health=None, pipe=None, activations=()):
        workspace = tmp_path / "workspace"
        workspace.mkdir(parents=True)
        (workspace / "config").mkdir()
        (workspace / "data").mkdir()
        apply_access_migrations(workspace / "data" / "access.db")
        self.gov = provision_test_governance_db(
            tmp_path, default_workspace_root=workspace,
            clients=["internal_2"], activate=list(activations),
        )
        seed_ip_bindings(self.gov, {"internal_0": ["127.0.0.1"], "internal_2": ["127.0.0.1"]})
        self.tooling = GovernanceTooling(self.gov)
        # The test DB helper seeds internal_0 through a mirror of the R3 row
        # (MK/governance/testing.py), so the Observer grants are given here the
        # way an existing database gets them: an explicit operator grant. The
        # real seed's grant is pinned by MK test_store.
        for kind in ("request_scan", "configure_schedule"):
            self.tooling.set_grant("internal_0", "observer_control", kind, "auto", actor="test")
        self.tooling.set_workspace_root("internal_0", str(workspace), actor="test")
        self.health = health or Health()
        self.pipe = pipe or Pipe()
        self.executor = oc.ObserverControlExecutor(
            CADDY_PORT, health_get=self.health, pipe=self.pipe
        )
        self.app = create_app(
            config_dir=str(workspace / "config"), mk_db_path=str(self.gov),
            data_dir=workspace / "data", observer_executor=self.executor,
        )
        self.http = TestClient(self.app, client=TESTCLIENT_ADDR)

    def post(self, path, body, client="internal_0", raw=None):
        content = raw if raw is not None else json.dumps(body)
        return self.http.post(
            path, content=content,
            headers={"X-Client-Id": client, "Content-Type": "application/json"},
        )


def test_the_operator_grant_is_the_new_vocabulary(tmp_path):
    world = World(tmp_path)
    grants = MKStore(world.gov).get_client("internal_0").grants
    assert dict(grants["observer_control"]) == {"request_scan": "auto", "configure_schedule": "auto"}
    assert "observer_control" not in MKStore(world.gov).get_client("internal_2").grants
    vocabulary = world.app.state.operation_router.gate.grant_vocabulary()
    assert vocabulary["clusters"]["observer_control"] == ("configure_schedule", "request_scan")
    # The catalog's parameter vocabulary is the executor's: one closed set each.
    # (catalog tool, parameter, the executor's accepted values)
    for tool, param, accepted in [
        ("observer_request_scan", "scope", oc.SCOPES),
        ("observer_request_scan", "mode", oc.MODES),
        ("observer_configure_schedule", "scope", oc.SCOPES),
        ("observer_configure_schedule", "cadence", oc.CADENCES),
    ]:
        assert set(tool_catalog.param_constraint(tool, param, "enum")) == accepted, (tool, param)


def test_a_granted_operator_gets_every_outcome_of_the_observer(tmp_path):
    scan = {"scope": "lane_2", "mode": "normal"}
    # (case, route, body, pipe or health double, HTTP status, body subset)
    table = [
        ("scan queued", SCAN, scan, Pipe("QUEUED", targets=[{"target": "lane_2"}]), 200,
         {"status": "success", "outcome": "QUEUED", "targets": [{"target": "lane_2"}],
          "instance": "lane-1", "start_id": START_ID}),
        ("recovery", SCAN, {"scope": "production", "mode": "recovery"},
         Pipe("RECOVERED", targets=[{"target": "production"}]), 200,
         {"status": "success", "outcome": "RECOVERED"}),
        ("schedule", SCHEDULE, {"scope": "development", "cadence": "Weekly", "guard": "uv-world-root"},
         Pipe("SCHEDULED", targets=[{"target": "lane_1", "next_due": None}]), 200,
         {"status": "success", "outcome": "SCHEDULED"}),
        ("scan all", SCAN, {"scope": "all", "mode": "normal"}, Pipe("QUEUED", targets=ALL_TARGETS), 200,
         {"status": "success", "outcome": "QUEUED", "targets": ALL_TARGETS}),
        ("schedule all", SCHEDULE, {"scope": "all", "cadence": "Daily"},
         Pipe("SCHEDULED", targets=ALL_SCHEDULED), 200,
         {"status": "success", "outcome": "SCHEDULED", "targets": ALL_SCHEDULED}),
        ("busy", SCAN, scan, Pipe("BUSY", "BATCH_ACTIVE", "a batch is active"), 200,
         {"status": "refused", "failure": "observer_busy", "reason": "BATCH_ACTIVE",
          "detail": "a batch is active"}),
        ("paused", SCAN, scan, Pipe("REFUSED", "PAUSED", "AUTO_PAUSED"), 200,
         {"status": "refused", "failure": "observer_refused", "reason": "PAUSED"}),
        ("not configured", SCHEDULE, {"scope": "production", "cadence": "No"},
         Pipe("REFUSED", "NOT_CONFIGURED", "roots.production is not configured"), 200,
         {"status": "refused", "failure": "observer_refused", "reason": "NOT_CONFIGURED"}),
        ("observer absent", SCAN, scan, Health(raises=httpx2.ConnectError("refused")), 200,
         {"status": "refused", "failure": "observer_unavailable", "reason": None}),
        ("another instance", SCAN, scan, Health(origin="http://127.0.0.1:28080"), 200,
         {"status": "refused", "failure": "observer_wrong_instance"}),
    ]
    for case, route, body, double, status, expected in table:
        kwargs = {"health": double} if isinstance(double, Health) else {"pipe": double}
        world = World(tmp_path / case.replace(" ", "_"), **kwargs)
        reply = world.post(route, body)
        assert reply.status_code == status, (case, reply.text)
        answer = reply.json()
        assert set(answer) == set(oc_fields()), case
        for key, value in expected.items():
            assert answer[key] == value, (case, key, answer)
        if isinstance(double, Pipe):
            sent = double.requests[0]
            assert sent["start_id"] == START_ID and sent["action"] == route.rsplit("/", 1)[1].replace("-", "_")
            assert {k: v for k, v in sent.items() if k not in ("action_id", "start_id", "action")} == body


def oc_fields():
    from Gepetto.EC.file_service.dtos.ui.observer import ObserverActionResponse

    return ObserverActionResponse.model_fields


def test_without_the_grant_the_gate_denies_and_nothing_runs(tmp_path):
    world = World(tmp_path)
    for kind in ("request_scan", "configure_schedule"):
        world.tooling.revoke_grant("internal_0", "observer_control", kind, actor="test")
    for route, body in ((SCAN, {"scope": "lane_1", "mode": "normal"}),
                        (SCHEDULE, {"scope": "lane_1", "cadence": "No"})):
        reply = world.post(route, body)
        assert reply.status_code == 403, reply.text
        assert reply.json()["status"] == "denied"
        assert reply.json()["reason"] == "cluster_not_granted"
    assert world.health.calls == 0 and world.pipe.requests == []


def test_a_non_auto_grant_is_not_executed(tmp_path):
    world = World(tmp_path)
    world.tooling.set_grant("internal_0", "observer_control", "request_scan", "session", actor="test")
    reply = world.post(SCAN, {"scope": "lane_1", "mode": "normal"})
    assert reply.status_code == 409, reply.text
    assert (reply.json()["status"], reply.json()["failure_class"]) == ("error", "unsupported_action")
    assert world.health.calls == 0 and world.pipe.requests == []


def test_a_grant_revoked_between_precheck_and_authorize_denies(tmp_path):
    world = World(tmp_path)
    prepare = world.executor.prepare

    def revoke_then_prepare(scope, params, *, action):
        world.tooling.revoke_grant("internal_0", "observer_control", action, actor="test")
        return prepare(scope, params, action=action)

    world.executor.prepare = revoke_then_prepare
    reply = world.post(SCAN, {"scope": "lane_1", "mode": "normal"})
    assert reply.status_code == 403, reply.text
    assert reply.json()["status"] == "denied"
    assert world.health.calls == 0 and world.pipe.requests == []


def test_only_an_operator_reaches_the_gate(tmp_path):
    worker = SlotActivation(slot="internal_2", display_name="Spark", worker_authorized=True)
    world = World(tmp_path, activations=[worker])
    # Even with the grant, a non-operator never reaches route_capability.
    world.tooling.set_grant("internal_2", "observer_control", "request_scan", "auto", actor="test")
    reply = world.post(SCAN, {"scope": "lane_1", "mode": "normal"}, client="internal_2")
    assert reply.status_code == 403
    assert reply.json() == {"status": "denied", "reason": "not_governance_authorized"}
    reply = world.post(SCAN, {"scope": "lane_1", "mode": "normal"}, client="internal_9")
    assert reply.status_code in (400, 403)
    assert world.health.calls == 0 and world.pipe.requests == []


def test_a_forged_payload_is_refused_before_execution(tmp_path):
    world = World(tmp_path)
    for case, route, body, raw in [
        ("an instance id", SCAN, {"scope": "lane_1", "mode": "normal", "instance": "lane-2"}, None),
        ("a start_id", SCAN, {"scope": "lane_1", "mode": "normal", "start_id": "1-1"}, None),
        ("unknown scope", SCAN, {"scope": "staging", "mode": "normal"}, None),
        ("extra key", SCHEDULE, {"scope": "lane_1", "cadence": "No", "force": True}, None),
        ("mode on a schedule", SCHEDULE, {"scope": "lane_1", "cadence": "No", "mode": "normal"}, None),
        ("not an object", SCAN, None, "[1]"),
        ("not JSON", SCAN, None, "{"),
        ("empty body", SCAN, None, ""),
    ]:
        reply = world.post(route, body, raw=raw)
        assert reply.status_code == 200, (case, reply.text)
        answer = reply.json()
        assert (answer["status"], answer["failure"]) == ("refused", "observer_request_invalid"), case
        assert answer["detail"], case
    assert world.health.calls == 0 and world.pipe.requests == []


def test_mcp_and_worker_never_reach_the_actions(tmp_path):
    world = World(tmp_path)
    world.tooling.set_grant("internal_2", "observer_control", "request_scan", "auto", actor="test")
    # Not projected: on no channel, so neither projection nor registration has them.
    assert OBSERVER_NAMES.isdisjoint(mcp_adapter.channel_tools())
    assert OBSERVER_NAMES.isdisjoint(CANONICAL_TOOLS)
    assert OBSERVER_NAMES.isdisjoint(tool_catalog.mcp_tool_names())
    gate = world.app.state.operation_router.gate
    for client in ("internal_0", "internal_2"):
        for channel in ("mcp", "worker"):
            assert OBSERVER_NAMES.isdisjoint(
                d.capability_id for d in gate.resolve_capabilities(client, channel)
            ), (client, channel)
    # Not registrable on MCP: the registration seam refuses undeclared names.
    from fastmcp import FastMCP

    with pytest.raises(ValueError):
        mcp_adapter.register_tools(FastMCP("t"), object(), ["observer_request_scan"])
    # A direct call of the action name in the MCP composition (which injects
    # no observer_control kinds) is refused by the gate.
    mcp_router = OperationRouter.compose(world.app.state.access_service, channel="mcp")
    routed = mcp_router.route_capability(
        "internal_0", "request_scan", {"scope": "lane_1", "mode": "normal"}, "mcp"
    )
    assert (routed.outcome, routed.reason) == ("denied", "unknown_action")
    # Worker side: no fileops route serves the entries.
    reply = world.http.post("/observer_request_scan", json={"scope": "lane_1", "mode": "normal"},
                            headers={"X-Client-Id": "internal_2"})
    assert reply.status_code == 404
    assert world.health.calls == 0 and world.pipe.requests == []


def test_the_route_does_not_stall_the_event_loop(tmp_path):
    world = World(tmp_path, pipe=Pipe("QUEUED", delay=1.0))

    async def scenario():
        transport = httpx2.ASGITransport(app=world.app, client=TESTCLIENT_ADDR)
        async with httpx2.AsyncClient(transport=transport, base_url="http://s1") as client:
            started = time.monotonic()
            slow = asyncio.create_task(client.post(
                SCAN, json={"scope": "lane_1", "mode": "normal"},
                headers={"X-Client-Id": "internal_0"},
            ))
            await asyncio.sleep(0.1)
            health = await client.get("/health")
            health_at = time.monotonic() - started
            scan = await slow
            return health.status_code, health_at, scan

    status, health_at, scan = asyncio.run(scenario())
    assert status == 200 and health_at < 0.9, health_at
    assert scan.status_code == 200 and scan.json()["outcome"] == "QUEUED"
