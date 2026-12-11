"""The shared local Host guard (BL-194 B0-2): which Host values reach an app,
the refusal bodies, the Access-only test seam, and per served service that a
foreign Host is refused while an allowed one reaches its health route.

Which apps carry the guard outermost is bound in
``EC/bootstrap/tests/test_facts.py`` (derived from the service table)."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from os_organism.EC.contracts.local_host import TEST_CLIENT_HOST, LocalHostGuard

_ALLOWED_HOSTS = ["127.0.0.1", "localhost", "[::1]"]


def _call(host_headers, *, test_host=None):
    """One raw HTTP request through the guard with exactly ``host_headers``
    (the TestClient always adds a Host, so missing/repeated go in raw).
    Returns (status, body, whether the wrapped app was reached)."""
    reached, sent = [], []

    async def inner(scope, receive, send):
        reached.append(scope)
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b'{"reached": true}'})

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": "GET", "scheme": "http", "path": "/health", "raw_path": b"/health",
        "query_string": b"", "root_path": "", "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 18100),
        "headers": [(b"host", h.encode("latin-1")) for h in host_headers],
    }
    asyncio.run(LocalHostGuard(inner, test_host=test_host)(scope, receive, send))
    start = next(m for m in sent if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return start["status"], json.loads(body), bool(reached)


# (Host header values, HTTP status, refusal reason or None = admitted)
@pytest.mark.parametrize("hosts, status, reason", [
    (["127.0.0.1"], 200, None),
    (["127.0.0.1:18100"], 200, None),
    (["LOCALHOST:18080"], 200, None),
    (["localhost"], 200, None),
    (["[::1]"], 200, None),
    (["[::1]:18080"], 200, None),
    (["evil.example:18080"], 421, "host_not_allowed"),
    (["192.168.50.104:18100"], 421, "host_not_allowed"),
    (["MAINHOST"], 421, "host_not_allowed"),
    (["127.0.0.1.evil.example"], 421, "host_not_allowed"),
    (["localhost.evil.example:18080"], 421, "host_not_allowed"),
    (["127.0.0.2"], 421, "host_not_allowed"),
    (["[::2]"], 421, "host_not_allowed"),
    ([], 400, "host_invalid"),
    ([""], 400, "host_invalid"),
    (["localhost:"], 400, "host_invalid"),
    (["::1"], 400, "host_invalid"),
    (["127.0.0.1", "evil.example"], 400, "host_invalid"),
])
def test_only_a_local_host_name_reaches_the_app(hosts, status, reason):
    got, body, reached = _call(hosts)
    assert got == status, body
    if reason is None:
        assert reached and body == {"reached": True}
    else:
        assert not reached
        assert body == {
            "status": "denied", "reason": reason,
            "host": hosts[0] if len(hosts) == 1 else None,
            "allowed_hosts": _ALLOWED_HOSTS,
        }


def test_the_test_host_passes_only_the_guard_that_is_given_it():
    # A served app passes no test_host: the TestClient's host is foreign.
    status, body, reached = _call([TEST_CLIENT_HOST])
    assert (status, body["host"], reached) == (421, TEST_CLIENT_HOST, False)
    # The Access in-process factory's seam admits it and never lists it.
    status, _, reached = _call([TEST_CLIENT_HOST], test_host=TEST_CLIENT_HOST)
    assert (status, reached) == (200, True)
    status, body, _ = _call(["evil.example"], test_host=TEST_CLIENT_HOST)
    assert (status, body["allowed_hosts"]) == (421, _ALLOWED_HOSTS)


# ---------------------------------------------------------------------------
# Per served service: the production app itself, not a stand-in. The health
# route's own dependencies are stubbed so nothing reads a Registry, a config
# backend or the network; the lifespan never runs (no ``with TestClient``).
# ---------------------------------------------------------------------------


def _router():
    from os_organism.EC.router import service

    stubs = [
        patch.object(service, "get_config", lambda: SimpleNamespace(backends=[])),
        patch.object(service, "get_health_prober", lambda: None),
        patch.object(service, "get_ollama_desired_state_store", lambda: None),
    ]
    return service.app, "/api/health", 18000, stubs


def _workerbee():
    from os_organism.EC.workerbee import http_adapter

    return http_adapter.app, "/health", 18300, []


def _m2():
    from os_organism.M2 import service

    store = MagicMock()
    store.list_instances.return_value = []
    registry = MagicMock()
    registry.return_value.__enter__.return_value = store
    return service.app, "/health", 18200, [patch.object(service, "RegistryStore", registry)]


@pytest.mark.parametrize("served", [_router, _workerbee, _m2], ids=["router", "workerbee", "m2"])
def test_a_served_app_refuses_a_foreign_host_and_answers_its_own(served):
    app, health, port, stubs = served()
    for stub in stubs:
        stub.start()
    try:
        foreign = TestClient(app, base_url=f"http://evil.example:{port}").get(health)
        assert foreign.status_code == 421
        assert foreign.json() == {
            "status": "denied", "reason": "host_not_allowed",
            "host": f"evil.example:{port}", "allowed_hosts": _ALLOWED_HOSTS,
        }
        allowed = TestClient(app, base_url=f"http://127.0.0.1:{port}").get(health)
        assert allowed.status_code == 200, allowed.text
    finally:
        for stub in stubs:
            stub.stop()
