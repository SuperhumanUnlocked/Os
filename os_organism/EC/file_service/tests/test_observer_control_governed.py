"""The governed observer_control path over the production seams (BL-192 AP-6b):
S1 operator route -> capability gate -> the observer_control executor, whose
HTTP (/health) and pipe seams are doubled. No Observer runs.

Since BL-194 B0-2a the gate decides observer_control from the MK system
declaration alone (holder internal_0, both kinds auto, channel http): a stored
``clients.grants`` entry neither allows nor denies. No production path writes
one (B0-1), so the tests write stored entries directly into the test DB.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import httpx2
import pytest
from fastapi.testclient import TestClient

from os_organism.EC.contracts import tool_catalog
from os_organism.EC.contracts.capability_manifest import MANIFEST
from os_organism.EC.file_service import observer_control_executor as oc
from os_organism.EC.file_service.adapters import mcp_adapter
from os_organism.EC.file_service.adapters.http_adapter import create_app
from os_organism.EC.file_service.test_support import (
    TESTCLIENT_ADDR,
    apply_access_migrations,
    seed_ip_bindings,
)
from os_organism.EC.workerbee.tool_schema import CANONICAL_TOOLS
from os_organism.M2.flow.operation_router import OperationRouter
from os_organism.M2.policy.capability_gate import GateDenial, GateReason
from os_organism.MK.governance.models import grants_to_json
from os_organism.MK.governance.store import MKStore
from os_organism.MK.governance.testing import (
    SlotActivation,
    provision_test_governance_db,
)
from os_organism.MK.governance.tooling import GovernanceTooling

pytestmark = pytest.mark.os_organism_proof("epoptis.observer_control.oracle")

CADDY_PORT = 18080
ORIGIN = "http://127.0.0.1:18080"
START_ID = "1795000000000-4242"
PIPE = r"\\.\pipe\epoptis-observer-control-0123456789abcdef"
SCAN = "/ops/observer/request-scan"
SCHEDULE = "/ops/observer/configure-schedule"
OBSERVER_NAMES = {"observer_request_scan", "observer_configure_schedule"}
OBSERVER_ACTIONS = {"request_scan", "configure_schedule"}
ROUTES = ((SCAN, {"scope": "lane_1", "mode": "normal"}),
          (SCHEDULE, {"scope": "lane_1", "cadence": "No"}))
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

    def __init__(self, tmp_path: Path, *, health=None, pipe=None, activations=(),
                 clients=("internal_2",)):
        workspace = tmp_path / "workspace"
        workspace.mkdir(parents=True)
        (workspace / "config").mkdir()
        (workspace / "data").mkdir()
        apply_access_migrations(workspace / "data" / "access.db")
        self.gov = provision_test_governance_db(
            tmp_path, default_workspace_root=workspace,
            clients=list(clients), activate=list(activations),
        )
        seed_ip_bindings(self.gov, {"internal_0": ["127.0.0.1"], "internal_2": ["127.0.0.1"]})
        self.tooling = GovernanceTooling(self.gov)
        # The real seed still stores internal_0's former Observer grants: inert.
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

    def store_observer(self, client_id, kinds):
        """Write (``kinds``) or delete (``None``) the client's stored
        observer_control entry directly in the test DB."""
        grants = {k: dict(v) for k, v in MKStore(self.gov).get_client(client_id).grants.items()}
        grants.pop("observer_control", None)
        if kinds is not None:
            grants["observer_control"] = dict(kinds)
        self.sql("UPDATE clients SET grants = ? WHERE client_id = ?", grants_to_json(grants), client_id)

    def sql(self, statement, *params):
        with closing(sqlite3.connect(self.gov)) as conn:
            conn.execute(statement, params)
            conn.commit()

    def post(self, path, body, client="internal_0", raw=None):
        content = raw if raw is not None else json.dumps(body)
        return self.http.post(
            path, content=content,
            headers={"X-Client-Id": client, "Content-Type": "application/json"},
        )


def test_the_operator_permission_is_policy_not_grant_vocabulary(tmp_path):
    world = World(tmp_path)
    # The seed's stored entry stays as inert history; nothing else holds one.
    grants = MKStore(world.gov).get_client("internal_0").grants
    assert dict(grants["observer_control"]) == {"request_scan": "auto", "configure_schedule": "auto"}
    assert "observer_control" not in MKStore(world.gov).get_client("internal_2").grants
    gate = world.app.state.operation_router.gate
    # Policy, not grantable: the vocabulary omits it, the catalog stays complete.
    vocabulary = gate.grant_vocabulary()
    assert "observer_control" not in vocabulary["clusters"]
    assert vocabulary["clusters"]["file_access"] == ("read", "write")
    assert gate.projection.declared_kinds("observer_control") == OBSERVER_ACTIONS
    assert OBSERVER_NAMES <= set(gate.descriptors)
    # The catalog's parameter vocabulary is the executor's: one closed set each.
    # (catalog tool, parameter, the executor's accepted values)
    for tool, param, accepted in [
        ("observer_request_scan", "scope", oc.SCOPES),
        ("observer_request_scan", "mode", oc.MODES),
        ("observer_configure_schedule", "scope", oc.SCOPES),
        ("observer_configure_schedule", "cadence", oc.CADENCES),
    ]:
        assert set(tool_catalog.param_constraint(tool, param, "enum")) == accepted, (tool, param)


_OPS = {"X-Access-Client-Id": "internal_0"}


def test_ops_clients_serves_the_system_policy_of_the_mk_declaration(tmp_path):
    """BL-194 B0-3: GET /ops/clients serves the gate's system
    policy state as the real S1 composition holds it from MK's declaration,
    ``{available, reason}`` only (no system cluster listed); the grant
    vocabulary omits the system cluster; internal_0's inert stored entry
    stays raw data on its client row (the UI renders grants from the
    vocabulary only), and internal_0 is not visible in the UI."""
    world = World(tmp_path)
    response = world.http.get("/ops/clients", headers=_OPS)
    assert response.status_code == 200
    body = response.json()
    assert MKStore(world.gov).code_declared_system_permissions(), "the declaration is readable"
    assert body["system_policy"] == {"available": True, "reason": None}
    assert "observer_control" not in body["grant_vocabulary"]["clusters"]
    internal_0 = next(c for c in body["clients"] if c["client_id"] == "internal_0")
    assert internal_0["visible_in_ui"] is False, "the system client is never a settings client"
    assert internal_0["grants"]["observer_control"] == {"request_scan": "auto", "configure_schedule": "auto"}


@pytest.mark.parametrize("declared, reason", [
    pytest.param((), "the declaration declares no system permission", id="empty"),
    pytest.param(RuntimeError("policy gone"),
                 "code_declared_system_permissions() raised RuntimeError: policy gone", id="raises"),
])
def test_ops_clients_shows_the_fail_closed_policy_with_the_gate_reason(tmp_path, monkeypatch, declared, reason):
    """An unavailable or invalid declaration (an empty one included): the
    field says unavailable with the reason the gate holds (and logs),
    nothing is grantable, and Os still answers."""
    def code_declared_system_permissions(self):
        if isinstance(declared, Exception):
            raise declared
        return declared

    monkeypatch.setattr(MKStore, "code_declared_system_permissions", code_declared_system_permissions)
    world = World(tmp_path)
    gate = world.app.state.operation_router.gate
    assert gate.system_policy_reason == reason
    response = world.http.get("/ops/clients", headers=_OPS)
    assert response.status_code == 200
    body = response.json()
    assert body["system_policy"] == {"available": False, "reason": reason}
    assert body["grant_vocabulary"]["clusters"] == {}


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
    from os_organism.EC.file_service.dtos.ui.observer import ObserverActionResponse

    return ObserverActionResponse.model_fields


def test_the_operator_is_permitted_whatever_the_store_holds(tmp_path):
    """(a) no stored entry and (b) a contradicting one: the declaration alone
    decides, both actions run, auto (no pending, no session)."""
    # (case, stored observer_control entry of internal_0)
    table = [
        ("no stored entry", None),
        ("session", {"request_scan": "session", "configure_schedule": "session"}),
        ("confirmation", {"request_scan": "confirmation", "configure_schedule": "confirmation"}),
        ("one kind revoked", {"configure_schedule": "auto"}),
    ]
    for case, stored in table:
        world = World(tmp_path / case.replace(" ", "_"))
        world.store_observer("internal_0", stored)
        for route, body in ROUTES:
            reply = world.post(route, body)
            assert reply.status_code == 200, (case, route, reply.text)
            assert reply.json()["status"] == "success", (case, route)
        assert len(world.pipe.requests) == 2, case


def test_the_final_authorization_recomputes_the_same_decision(tmp_path):
    """A stored entry changed between precheck and authorize changes nothing;
    the client's viability is re-read there (a root removed denies)."""
    # (case, change made inside prepare, HTTP status, denial reason)
    table = [
        ("entry deleted", lambda w: w.store_observer("internal_0", None), 200, None),
        ("entry set to session",
         lambda w: w.store_observer("internal_0", {"request_scan": "session"}), 200, None),
        ("root removed",
         lambda w: w.sql("UPDATE clients SET workspace_root = NULL WHERE client_id = 'internal_0'"),
         403, "no_workspace_assigned"),
    ]
    for case, change, status, reason in table:
        world = World(tmp_path / case.replace(" ", "_"))
        prepare = world.executor.prepare

        def change_then_prepare(scope, params, *, action, world=world, change=change, prepare=prepare):
            change(world)
            return prepare(scope, params, action=action)

        world.executor.prepare = change_then_prepare
        reply = world.post(SCAN, {"scope": "lane_1", "mode": "normal"})
        assert reply.status_code == status, (case, reply.text)
        if reason is None:
            assert reply.json()["status"] == "success" and len(world.pipe.requests) == 1, case
        else:
            assert (reply.json()["status"], reply.json()["reason"]) == ("denied", reason), case
            assert world.health.calls == 0 and world.pipe.requests == [], case


def test_the_holder_failing_viability_is_denied(tmp_path):
    """(e) the branch sits after client viability: no rootless permission."""
    world = World(tmp_path)
    world.sql("UPDATE clients SET workspace_root = NULL WHERE client_id = 'internal_0'")
    for route, body in ROUTES:
        reply = world.post(route, body)
        assert reply.status_code == 403, reply.text
        assert (reply.json()["status"], reply.json()["reason"]) == ("denied", "no_workspace_assigned")
    assert world.health.calls == 0 and world.pipe.requests == []


def test_bootstrap_cannot_use_legacy_lan_or_wide_bindings(tmp_path):
    world = World(tmp_path)
    world.sql("UPDATE client_bindings SET binding_value='0.0.0.0/0' WHERE client_id='internal_0'")
    for host in ("192.168.50.197", "127.0.0.1"):
        world.http = TestClient(world.app, client=(host, 50000))
        reply = world.post(SCAN, {"scope": "lane_1", "mode": "normal"})
        assert reply.status_code == 403
        assert "BINDING_MISMATCH" in reply.json()["reason"]
    assert world.health.calls == 0 and world.pipe.requests == []


def test_only_the_holder_is_permitted(tmp_path):
    """(c) a stored auto entry gives no other client the permission: neither a
    worker nor an external client, even with incompatible legacy flags."""
    worker = SlotActivation(slot="internal_2", display_name="Spark", worker_authorized=True)
    external = SlotActivation(slot="external_1", display_name="Claude")
    world = World(tmp_path, activations=[worker, external], clients=("internal_2", "external_1"))
    for client in ("internal_2", "external_1"):
        world.store_observer(client, {"request_scan": "auto", "configure_schedule": "auto"})
    world.sql("UPDATE clients SET governance_authorized=1 WHERE client_id != 'internal_0'")
    # A non-operator never reaches route_capability.
    reply = world.post(SCAN, {"scope": "lane_1", "mode": "normal"}, client="internal_2")
    assert reply.status_code == 403
    assert reply.json() == {"status": "denied", "reason": "not_governance_authorized"}
    reply = world.post(SCAN, {"scope": "lane_1", "mode": "normal"}, client="internal_9")
    assert reply.status_code in (400, 403)
    # The gate itself denies every non-holder on the declared channel.
    gate = world.app.state.operation_router.gate
    for client in ("internal_2", "external_1"):
        for action in sorted(OBSERVER_ACTIONS):
            denial = gate.precheck(client, action, channel="http")
            assert isinstance(denial, GateDenial), (client, action)
            assert denial.reason is GateReason.CLUSTER_NOT_GRANTED, (client, action)
    assert world.health.calls == 0 and world.pipe.requests == []


def test_the_holder_is_denied_off_the_declared_channel(tmp_path):
    """(d) the channel is the composition's: internal_0 elsewhere is denied."""
    world = World(tmp_path)
    router = world.app.state.operation_router
    for channel in ("mcp", "worker", "approval", "poll"):
        for action in sorted(OBSERVER_ACTIONS):
            denial = router.gate.precheck("internal_0", action, channel=channel)
            assert isinstance(denial, GateDenial), (channel, action)
            assert denial.reason is GateReason.CLUSTER_NOT_GRANTED, (channel, action)
        routed = router.route_capability(
            "internal_0", "request_scan", {"scope": "lane_1", "mode": "normal"}, channel)
        assert (routed.outcome, routed.reason) == ("denied", "cluster_not_granted"), channel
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
    world.store_observer("internal_2", {"request_scan": "auto"})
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
    # Both compositions read the MK declaration through the store they hold.
    assert gate.system_policy_available and mcp_router.gate.system_policy_available
    # No ordinary HTTP file route carries an Observer action: the Observer
    # entries have no HTTP endpoint, and every routed entry's actions are fixed
    # by the catalog, disjoint from the Observer's.
    for name, cap in MANIFEST.items():
        if name in OBSERVER_NAMES:
            assert cap.http_endpoint is None, name
        elif cap.http_endpoint is not None:
            assert OBSERVER_ACTIONS.isdisjoint(cap.actions), name
    # Worker side: no fileops route serves the entries.
    reply = world.http.post("/observer_request_scan", json={"scope": "lane_1", "mode": "normal"},
                            headers={"X-Client-Id": "internal_2"})
    assert reply.status_code == 404
    assert world.health.calls == 0 and world.pipe.requests == []


def test_a_guard_value_leaves_the_gate_decision_unchanged(tmp_path):
    """BL-194 B1-4-B: a guard (``dependency``, ``database``) adds no action
    kind. internal_0 over http is admitted whatever its stored entry holds, and
    the guard reaches the pipe unchanged; every other client and every other
    channel is refused exactly as without one."""
    worker = SlotActivation(slot="internal_2", display_name="Spark", worker_authorized=True)
    external = SlotActivation(slot="external_1", display_name="Claude")
    bodies = [
        (SCAN, "request_scan", {"scope": "lane_1", "mode": "normal", "guard": "database"}),
        (SCAN, "request_scan", {"scope": "all", "mode": "recovery", "guard": "database"}),
        (SCAN, "request_scan", {"scope": "lane_2", "mode": "normal", "guard": "dependency"}),
        (SCHEDULE, "configure_schedule", {"scope": "all", "cadence": "Daily", "guard": "database"}),
    ]
    for stored in (None, {"request_scan": "session", "configure_schedule": "confirmation"}, {}):
        case = "none" if stored is None else ("empty" if not stored else "contradicting")
        world = World(tmp_path / case, activations=[worker, external],
                      clients=("internal_2", "external_1"))
        world.store_observer("internal_0", stored)
        for client in ("internal_2", "external_1"):
            world.store_observer(client, {"request_scan": "auto", "configure_schedule": "auto"})
        router = world.app.state.operation_router
        for route, action, body in bodies:
            reply = world.post(route, body)
            assert (reply.status_code, reply.json()["status"]) == (200, "success"), (case, body)
            sent = world.pipe.requests[-1]
            assert sent["guard"] == body["guard"] and sent["scope"] == body["scope"], (case, sent)
            for client in ("internal_2", "external_1"):
                routed = router.route_capability(client, action, dict(body), "http")
                assert (routed.outcome, routed.reason) == ("denied", "cluster_not_granted"), (
                    case, client, body)
            for channel in ("mcp", "worker", "approval", "poll"):
                routed = router.route_capability("internal_0", action, dict(body), channel)
                assert (routed.outcome, routed.reason) == ("denied", "cluster_not_granted"), (
                    case, channel, body)
        assert len(world.pipe.requests) == len(bodies), case
        assert world.health.calls == len(bodies), case


def test_the_route_does_not_stall_the_event_loop(tmp_path):
    world = World(tmp_path, pipe=Pipe("QUEUED", delay=1.0))

    async def scenario():
        transport = httpx2.ASGITransport(app=world.app, client=TESTCLIENT_ADDR)
        async with httpx2.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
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
