"""
---
Header_Standard: "V1.4"
Title: "Router Restart Matrix — Real-Wire Harness"
DocType: "Code"
CodeType: "Test"
System: "Gepetto"
Component: "Gepetto.EC.Router.Tests.TestRestartMatrix"
FilePath: "Gepetto/EC/router/tests/test_restart_matrix.py"
Layer: "Test"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: >
  BL-143 AP-4 WO-11: a restart harness with a REAL wire. The real Device Agent
  app is served by uvicorn on a loopback socket alongside a health endpoint and
  an OpenAI-shaped warmup endpoint; docker is displaced behind the two
  container_inspector seams by an in-memory device table; the Registry is a
  migrated temp DB whose rows address the harness. restart() drives the real
  startup chain of service.py on a fresh RuntimeManager. Nothing in the Router's
  HTTP path is patched: health_poll, warmup, observe_runtime and
  httpx2.AsyncClient are the shipped originals, and a request log proves the
  traffic was real.
DocID: "router-test-restart-matrix-001"
Visibility: "Visible"
DependsOn:
  - "Gepetto.EC.Router.Core.RuntimeManager"
  - "Gepetto.EC.DeviceAgents.App"
  - "pip:pytest"
  - "pip:pytest-asyncio"
  - "pip:uvicorn"
  - "pip:fastapi"
---
"""

from __future__ import annotations

import inspect
import json
import threading
import time
import unittest.mock
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

import httpx2
import pytest
import uvicorn
from fastapi import FastAPI, Request, Response

from Gepetto.EC.device_agents.app.core.models import (
    PresenceState as AgentPresenceState,
)
from Gepetto.EC.device_agents.app.core.models import new_observation
from Gepetto.EC.device_agents.app.main import app as device_agent_app
from Gepetto.EC.device_agents.app.platform.linux import container_inspector
from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.runtime_lifecycle_store import RuntimeLifecycleStore
from Gepetto.EC.registry.store import RegistryStore
from Gepetto.EC.registry.test_support import apply_registry_migrations
from Gepetto.EC.router.bootstrap import reconcile_runtime_state_at_startup
from Gepetto.EC.router.config.runtimes_schema import ControlState, HeavyState
from Gepetto.EC.router.core import _health, _observation
from Gepetto.EC.router.core import runtime_manager as runtime_manager_module
from Gepetto.EC.router.core._observation import ReadinessState, observe_runtime
from Gepetto.EC.router.core.runtime_manager import RuntimeManager

PROFILE = "vllm-restart"
CONTAINER = "vllm_restart"
ID_X = "a17c" + "0" * 60

HEALTH_PATH = "/h"
WARMUP_PATH = "/v1/chat/completions"
OBSERVATION_PATH = f"/runtime/workload/{CONTAINER}/observation"
ALIVE_GUARD_PATH = f"/runtime/container/{CONTAINER}/running"

_CAPABILITIES = json.dumps({
    "openai_chat": True, "openai_models": True, "tools": True, "json_mode": True,
})

# A warmup body the real `_health.warmup` accepts: it succeeds iff
# content / reasoning_content / reasoning is not None (_health.py:214-218).
VALID_WARMUP_BODY = {
    "choices": [{"message": {"content": "pong"}}],
}


# ---------------------------------------------------------------------------
# The harness
# ---------------------------------------------------------------------------

@dataclass
class _Device:
    """One workload as the device would present it to `docker inspect`."""

    running: bool
    instance_id: str | None


@dataclass
class _Harness:
    """A real Device Agent behind a real loopback socket.

    `base_url` serves three surfaces the Router talks to, and every one of them
    is reached over TCP by the Router's own unpatched httpx2 clients:

      GET  /runtime/workload/{name}/observation  the REAL device_agents route
      GET  /runtime/container/{name}/running     the REAL device_agents route
      GET  /h                                    the profile's health_url
      POST /v1/chat/completions                  the profile's warmup endpoint

    The first two are the shipped Agent app, mounted whole. Only its docker
    touchpoint is displaced — `container_inspector.observe_container` and
    `.container_running` read `devices` instead of shelling out, which is the
    same seam the Agent's own suite uses (test_runtime_observation.py:310-315,
    :365). Everything above that seam is production code.
    """

    base_url: str
    devices: dict[str, _Device]
    requests: list[tuple[str, str]]
    health_status: int = 200
    warmup_body: dict = field(default_factory=lambda: dict(VALID_WARMUP_BODY))
    warmup_status: int = 200

    def reset(self) -> None:
        """Per-test state. The socket and the seams outlive it."""
        self.devices.clear()
        self.requests.clear()
        self.health_status = 200
        self.warmup_body = dict(VALID_WARMUP_BODY)
        self.warmup_status = 200

    def set_device(self, name: str, *, running: bool, instance_id: str | None) -> None:
        self.devices[name] = _Device(running=running, instance_id=instance_id)

    def paths(self) -> list[str]:
        return [path for _method, path in self.requests]

    def count(self, path: str) -> int:
        return self.paths().count(path)


def _build_app(harness_box: dict) -> FastAPI:
    """The parent app: our two endpoints, then the whole real Agent beneath.

    Route order matters and is the reason the mount comes last — Starlette
    matches in registration order, and a `Mount("/")` matches everything, so
    it has to be the fallback rather than the first thing tried.
    """
    app = FastAPI()

    @app.middleware("http")
    async def _record(request: Request, call_next):
        harness_box["harness"].requests.append(
            (request.method, request.url.path)
        )
        return await call_next(request)

    @app.get(HEALTH_PATH)
    async def health() -> Response:
        harness = harness_box["harness"]
        return Response(
            content=b'{"status":"ok"}' if harness.health_status == 200 else b"{}",
            status_code=harness.health_status,
            media_type="application/json",
        )

    @app.post(WARMUP_PATH)
    async def warmup_endpoint(_body: dict) -> Response:
        harness = harness_box["harness"]
        return Response(
            content=json.dumps(harness.warmup_body).encode("utf-8"),
            status_code=harness.warmup_status,
            media_type="application/json",
        )

    app.mount("/", device_agent_app)
    return app


@pytest.fixture(scope="module")
def harness():
    """One socket and one set of seam patches for the whole module.

    Module-scoped and thread-backed on purpose. `uvicorn.Server.run()` builds
    its OWN event loop, so the server is independent of the function-scoped
    loop pytest-asyncio gives each test (pytest.ini:
    asyncio_default_fixture_loop_scope = function). The Router therefore talks
    to it across a genuine socket between two loops, which is a stricter wire
    than an in-process ASGI transport would be — and it is the only shape that
    exercises `httpx2.AsyncClient` as shipped, since none of the three Router
    call sites accepts an injected transport.
    """
    box: dict = {}
    state = _Harness(base_url="", devices={}, requests=[])
    box["harness"] = state

    def _observe_container(name: str):
        device = state.devices.get(name)
        if device is None:
            return new_observation(
                name, AgentPresenceState.ABSENT, diagnostic="no such object",
            )
        if not device.running:
            return new_observation(
                name, AgentPresenceState.ABSENT, diagnostic="exited",
            )
        return new_observation(
            name, AgentPresenceState.ALIVE, instance_id=device.instance_id,
        )

    def _container_running(name: str) -> bool:
        device = state.devices.get(name)
        return bool(device and device.running)

    patcher = pytest.MonkeyPatch()
    patcher.setattr(container_inspector, "observe_container", _observe_container)
    patcher.setattr(container_inspector, "container_running", _container_running)

    config = uvicorn.Config(
        _build_app(box), host="127.0.0.1", port=0, log_level="warning",
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, name="restart-harness", daemon=True)
    thread.start()

    deadline = time.monotonic() + 10.0
    while not server.started and time.monotonic() < deadline:
        if not thread.is_alive():
            raise RuntimeError("harness server thread died during startup")
        time.sleep(0.02)
    if not server.started:
        raise RuntimeError("harness server did not start within 10s")

    port = server.servers[0].sockets[0].getsockname()[1]
    state.base_url = f"http://127.0.0.1:{port}"

    try:
        yield state
    finally:
        server.should_exit = True
        thread.join(timeout=10.0)
        patcher.undo()
        assert not thread.is_alive(), "harness server thread leaked"


@pytest.fixture(autouse=True)
def _fresh_harness(harness):
    harness.reset()
    yield
    harness.reset()


@pytest.fixture(autouse=True)
def _no_operator_registry(tmp_path, monkeypatch):
    """Nothing in this module may reach the operator's Registry.

    `RegistryStore()` with no argument opens `store._DEFAULT_DB_PATH`, which in
    this worktree is the live operator database. The restart chain passes an
    explicit store everywhere it matters, so this is a net rather than a
    mechanism — and a net is exactly what it should be: the failure it catches
    is silent.
    """
    monkeypatch.setattr(
        "Gepetto.EC.registry.store._DEFAULT_DB_PATH",
        tmp_path / "must-not-be-used.db",
    )


# ---------------------------------------------------------------------------
# Registry and Router construction
# ---------------------------------------------------------------------------

def _registry(tmp_path: Path, base_url: str, rows) -> RegistryStore:
    """A migrated temp Registry whose rows address the harness.

    `endpoint` is what warmup POSTs to and `health_url` is what health_poll
    GETs, both after the runtime-target projection — which replaces the HOST
    from the target and keeps the PORT from the row. Target and rows therefore
    both carry 127.0.0.1 and the harness port, which makes the projection an
    identity here instead of a redirect that would quietly miss the socket.
    """
    db = tmp_path / "restart.db"
    apply_registry_migrations(db)
    store = RegistryStore(db)
    for profile_id, status, extra in rows:
        fields = dict(
            runtime_profile_id=profile_id,
            model_id="nvidia/Test-Restart",
            runtime="vllm",
            device="spark",
            last_updated="2026-09-01T00:00:00Z",
            registered_at="2026-09-01T00:00:00Z",
            client_id="internal_2",
            endpoint=base_url,
            health_url=f"{base_url}{HEALTH_PATH}",
            container_name=CONTAINER,
            start_script="vllm_start.sh",
            stop_script="vllm_stop.sh",
            max_seq_len=32768,
            capabilities=_CAPABILITIES,
            model_display_name="Restart Test",
            warmup_prompt="Hi",
            warmup_max_tokens=8,
            warmup_timeout_sec=5,
            runtime_status="OFF",
        )
        fields.update(extra)
        store.add_instance(RuntimeInstance(**fields))
        for step in {
            "OFF": (),
            "LOADING": ("LOADING",),
            "RUNNING": ("LOADING", "RUNNING"),
            "ERROR": ("LOADING", "ERROR"),
        }[status]:
            store.update_status(profile_id, step)
        assert store.get_instance(profile_id).runtime_status == status
    return store


def _config(base_url: str):
    """A RuntimesConfig carrying only what the restart chain reads.

    The readiness path does NOT read `runtimes.heavy.health_defaults` — it uses
    the manager's own bounded class constants — so the only field that matters
    here is the runtime target the row projection goes through.
    """
    from unittest.mock import MagicMock

    from Gepetto.config.models import RuntimeHealthDefaults, RuntimeTargetConfig

    config = MagicMock()
    config.runtime_target = RuntimeTargetConfig(
        endpoint=base_url,
        health_defaults=RuntimeHealthDefaults(backoff_sec=(0,), timeout_sec=5),
    )
    return config


async def restart(store: RegistryStore, base_url: str) -> RuntimeManager:
    """One Router restart: a brand-new process's startup, minus the web server.

    This is service.py:224-233 executed against real collaborators. A fresh
    RuntimeManager begins RECONCILING and knows nothing; everything it ends up
    believing is established here, over the wire, from the Registry rows and
    the device the Agent reports.
    """
    lifecycle_store = RuntimeLifecycleStore(store)
    manager = RuntimeManager(
        config=_config(base_url),
        agent_url=base_url,
        registry_store=store,
        lifecycle_store=lifecycle_store,
        observe=partial(observe_runtime, base_url),
    )
    assert manager.get_control_state() is ControlState.RECONCILING

    results = await reconcile_runtime_state_at_startup(
        store, lifecycle_store, partial(observe_runtime, base_url),
    )
    control_state = manager.reconcile_control(results)
    if (
        control_state is ControlState.CONTROLLED
        and manager.get_attached_profile_id() is not None
    ):
        await manager.evaluate_readiness()
    return manager


# ---------------------------------------------------------------------------
# M2 — the re-acquisition case, end to end
# ---------------------------------------------------------------------------

class TestLiveRuntimeIsReAcquiredAcrossRestart:
    """The case the whole harness exists for: a Router that died while a
    runtime kept serving comes back knowing what it controls, which incarnation
    it is, and that it is ready — having proven all three over the wire."""

    async def test_running_row_and_live_device_end_ready_and_controlled(
        self, tmp_path, harness
    ):
        harness.set_device(CONTAINER, running=True, instance_id=ID_X)
        store = _registry(tmp_path, harness.base_url, [(PROFILE, "RUNNING", {})])
        try:
            before = store.get_instance(PROFILE)
            assert before.runtime_status == "RUNNING"

            started = time.monotonic()
            manager = await restart(store, harness.base_url)
            elapsed = time.monotonic() - started

            # --- control axis -------------------------------------------------
            assert manager.get_control_state() is ControlState.CONTROLLED
            assert manager.get_attached_profile_id() == PROFILE
            assert manager.get_instance_id() == ID_X

            # --- readiness axis, established through the real wire ------------
            assert manager.get_readiness() is ReadinessState.READY

            status = manager.get_status()
            assert status["state"] == HeavyState.READY.value
            assert status["control_state"] == ControlState.CONTROLLED.value
            assert status["readiness"] == ReadinessState.READY.value
            assert status["instance_id"] == ID_X
            assert status["last_error"] is None

            # --- persisted row ------------------------------------------------
            after = store.get_instance(PROFILE)
            assert after.runtime_status == "RUNNING"
            # NOT a new runtime_status_since. A runtime that never stopped was
            # not re-acquired, so the lifecycle writer is a documented no-op on
            # an already-RUNNING row and preserves the timestamp
            # (store.py:620-621, pinned by
            # test_runtime_lifecycle_store.py::test_already_running_is_a_noop_preserving_since).
            # See the WO-11 report: this contradicts M2 as literally written,
            # and the product invariant wins.
            assert after.runtime_status_since == before.runtime_status_since

            # --- M4 -----------------------------------------------------------
            assert elapsed < 15.0, f"restart took {elapsed:.2f}s"
        finally:
            store.close()

    async def test_the_readiness_path_used_the_bounded_constants(self):
        """F5: never the 900 s load defaults. The readiness health poll is
        bounded by the manager's own constants, and the case above finishing
        in under a second is only meaningful because these are what it used."""
        assert RuntimeManager.READINESS_HEALTH_BACKOFF == (0, 1, 2)
        assert RuntimeManager.READINESS_HEALTH_BUDGET_SEC == 10.0
        assert RuntimeManager.READINESS_HEALTH_TIMEOUT_SEC == 10


# ---------------------------------------------------------------------------
# M3 — the wire is real
# ---------------------------------------------------------------------------

class TestTheWireIsReal:
    """WO-7c cost two work orders to a fake-shaped health_poll that masked a
    dead path. A harness claiming a real wire has to prove it, twice: that the
    traffic happened, and that nothing in the Router's HTTP path was swapped."""

    async def test_the_request_log_shows_real_router_traffic(
        self, tmp_path, harness
    ):
        harness.set_device(CONTAINER, running=True, instance_id=ID_X)
        store = _registry(tmp_path, harness.base_url, [(PROFILE, "RUNNING", {})])
        try:
            await restart(store, harness.base_url)

            paths = harness.paths()
            assert OBSERVATION_PATH in paths, paths
            assert HEALTH_PATH in paths, paths
            assert WARMUP_PATH in paths, paths

            # The observation is the reconciler's, and it precedes readiness:
            # control is settled before readiness is ever asked.
            assert paths.index(OBSERVATION_PATH) < paths.index(HEALTH_PATH)
            assert paths.index(HEALTH_PATH) < paths.index(WARMUP_PATH)

            # A healthy first poll costs exactly one GET, and the alive-guard
            # never runs because the guard only fires after a FAILED poll.
            assert harness.count(HEALTH_PATH) == 1
            assert harness.count(ALIVE_GUARD_PATH) == 0

            assert ("GET", OBSERVATION_PATH) in harness.requests
            assert ("POST", WARMUP_PATH) in harness.requests
        finally:
            store.close()

    def test_the_router_http_path_is_the_shipped_original(self):
        """No transport injection, no monkeypatched poller, no mock client.

        `runtime_manager` binds `health_poll` and `warmup` by `from ... import`,
        so it holds its OWN references — the ones a test would realistically
        replace. Both bindings are checked, not just the source module's.
        """
        for name, obj, module in (
            ("health_poll", _health.health_poll,
             "Gepetto.EC.router.core._health"),
            ("warmup", _health.warmup,
             "Gepetto.EC.router.core._health"),
            ("observe_runtime", _observation.observe_runtime,
             "Gepetto.EC.router.core._observation"),
        ):
            assert inspect.iscoroutinefunction(obj), f"{name} is not the real coroutine"
            assert obj.__module__ == module, f"{name} came from {obj.__module__}"
            assert not isinstance(obj, unittest.mock.Mock), f"{name} is a Mock"

        # The manager's own bindings are the same objects.
        assert runtime_manager_module.health_poll is _health.health_poll
        assert runtime_manager_module.warmup is _health.warmup
        assert runtime_manager_module.observe_runtime is _observation.observe_runtime

        # And the HTTP client itself is httpx2's, in every module that builds one.
        from Gepetto.EC.router.core import _agent_helpers

        assert _health.httpx2.AsyncClient is httpx2.AsyncClient
        assert _agent_helpers.httpx2.AsyncClient is httpx2.AsyncClient
        assert inspect.isclass(httpx2.AsyncClient)
        assert not isinstance(httpx2.AsyncClient, unittest.mock.Mock)
        assert httpx2.AsyncClient.__module__.startswith("httpx2")

    async def test_the_harness_serves_the_real_device_agent_route(self, harness):
        """The observation the Router parses is produced by the Agent's own
        route and its own response_model — not by a hand-written stub."""
        harness.set_device(CONTAINER, running=True, instance_id=ID_X)

        observation = await observe_runtime(harness.base_url, CONTAINER)

        assert observation.presence is _observation.PresenceState.ALIVE
        assert observation.instance_id == ID_X
        assert observation.workload_name == CONTAINER
        assert ("GET", OBSERVATION_PATH) in harness.requests
