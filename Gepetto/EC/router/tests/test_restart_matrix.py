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
  BL-143 AP-4 WO-11 (+ WO-15): a restart harness with a REAL wire. The real
  Device Agent app is served by uvicorn on a loopback socket alongside a health
  endpoint and an OpenAI-shaped warmup endpoint; the Agent's OS touchpoints are
  displaced at their own seams by an in-memory device table -- docker behind the
  two container_inspector seams, the profile script behind runtime.SCRIPT_RUNNER
  -- so NO Agent route is shadowed; the Registry is a migrated temp DB whose
  rows address the harness. restart() drives the real startup chain of
  service.py on a fresh RuntimeManager. Nothing in the Router's HTTP path is
  patched: health_poll, warmup, observe_runtime and httpx2.AsyncClient are the
  shipped originals, and a request log proves the traffic was real.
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
import subprocess
import threading
import time
import unittest.mock
from dataclasses import dataclass, field
from pathlib import Path

import httpx2
import pytest
import uvicorn
from fastapi import FastAPI, Request, Response

from Gepetto.EC.device_agents.app.api import runtime as agent_runtime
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
EXEC_SCRIPT_PATH = "/runtime/exec-script"
OBSERVATION_PATH = f"/runtime/workload/{CONTAINER}/observation"
ALIVE_GUARD_PATH = f"/runtime/container/{CONTAINER}/running"

# A second Heavy row, for the exclusive-slot cases (M2).
PROFILE_B = "vllm-restart-b"
CONTAINER_B = "vllm_restart_b"
ID_Y = "b28d" + "0" * 60

# Port 1 is privileged and never listening, so a connect fails immediately and
# deterministically — no bind-then-close race to pick an unused high port.
CLOSED_AGENT_URL = "http://127.0.0.1:1"

# Every seeded row starts with this exact lifecycle timestamp, so "the write
# refreshed it" and "the write was a no-op" are decided by comparison against a
# sentinel rather than by whether the clock ticked between two fast writes.
SEEDED_SINCE = "2020-01-01T00:00:00+00:00"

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

# The artifact every simulated device reports; constant because nothing in this
# module is about rebuilds.
DEVICE_ARTIFACT = "sha256:" + "d" * 64


@dataclass
class _Device:
    """One workload as the device would present it to `docker inspect`."""

    running: bool
    instance_id: str | None
    # Agent 1.0.9 observes the artifact alongside the incarnation, and an ALIVE
    # observation without one is not legal. These tests are about incarnation
    # identity, so the artifact is a constant they never vary.
    artifact_id: str = DEVICE_ARTIFACT


@dataclass
class _Harness:
    """A real Device Agent behind a real loopback socket.

    `base_url` serves three surfaces the Router talks to, and every one of them
    is reached over TCP by the Router's own unpatched httpx2 clients:

      GET  /runtime/workload/{name}/observation  the REAL device_agents route
      GET  /runtime/container/{name}/running     the REAL device_agents route
      POST /runtime/exec-script                  the REAL device_agents route
      GET  /h                                    the profile's health_url
      POST /v1/chat/completions                  the profile's warmup endpoint

    The first three are the shipped Agent app, mounted whole — NO Agent route is
    shadowed. Only the Agent's OS touchpoints are displaced, each at the seam
    the Agent's own suite uses: `container_inspector.observe_container` and
    `.container_running` read `devices` instead of shelling out
    (test_runtime_observation.py:310-315, :365), and `runtime.SCRIPT_RUNNER`
    runs `devices` instead of a profile script (test_runtime.py). Everything
    above those seams — routing, request validation, script-path resolution
    inside the bundle, response mapping — is production code.
    """

    base_url: str
    devices: dict[str, _Device]
    requests: list[tuple[str, str]]
    health_status: int = 200
    warmup_body: dict = field(default_factory=lambda: dict(VALID_WARMUP_BODY))
    warmup_status: int = 200

    # --- WO-12 controls ---------------------------------------------------
    # Where the Router should look for the Agent. Read at call time by the
    # observer `restart()` installs, so a test can take the Agent away and
    # bring it back between two operations on the SAME manager (M5).
    agent_url: str = ""
    # The docker probe behind GET /runtime/container/{name}/running blows up.
    # The REAL Agent route then 500s and the Router's alive-guard sees an HTTP
    # error, which is a different fact from "the container is gone" (M4b).
    alive_guard_raises: bool = False
    # The observation probe blows up the same way (M5 variant material).
    observation_raises: bool = False
    # Serving /h kills the device first, so the alive-guard that FOLLOWS a
    # failed poll finds it gone. This is how process-loss is made to happen
    # mid-readiness rather than before it (M4a).
    kill_device_on_health: str | None = None
    # What the stop script does to the device. None = nothing (the "script
    # exited zero but the runtime is still there" case, M6b).
    stop_script_kills: str | None = None
    exec_calls: list[dict] = field(default_factory=list)

    def reset(self) -> None:
        """Per-test state. The socket and the seams outlive it."""
        self.devices.clear()
        self.requests.clear()
        self.health_status = 200
        self.warmup_body = dict(VALID_WARMUP_BODY)
        self.warmup_status = 200
        self.agent_url = self.base_url
        self.alive_guard_raises = False
        self.observation_raises = False
        self.kill_device_on_health = None
        self.stop_script_kills = None
        self.exec_calls.clear()

    def set_device(self, name: str, *, running: bool, instance_id: str | None) -> None:
        self.devices[name] = _Device(running=running, instance_id=instance_id)

    def kill_device(self, name: str) -> None:
        """The workload goes away, as `docker rm -f` would leave it."""
        self.devices.pop(name, None)

    def replace_device(self, name: str, instance_id: str) -> None:
        """Same name, different incarnation — a recreate (M6)."""
        self.set_device(name, running=True, instance_id=instance_id)

    def take_agent_away(self) -> None:
        """Point the Router at a port nothing listens on."""
        self.agent_url = CLOSED_AGENT_URL

    def bring_agent_back(self) -> None:
        self.agent_url = self.base_url

    def paths(self) -> list[str]:
        return [path for _method, path in self.requests]

    def count(self, path: str) -> int:
        return self.paths().count(path)


def _build_app(harness_box: dict) -> FastAPI:
    """The parent app: the profile's two endpoints, then the whole real Agent.

    The parent carries ONLY what the profile owns (`/h` and the warmup path) —
    nothing under `/runtime/` — so every Agent route the Router calls is the
    shipped one. The mount still comes last because a `Mount("/")` matches
    everything and Starlette matches in registration order, so it has to be the
    fallback rather than the first thing tried.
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
        if harness.kill_device_on_health:
            # Ordering is the whole point: the alive-guard runs AFTER a failed
            # poll, so killing the device while serving the poll is what puts
            # the loss strictly between the two.
            harness.kill_device(harness.kill_device_on_health)
            harness.kill_device_on_health = None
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


# The profile scripts the Registry rows name. The REAL exec-script route
# resolves and stat()s them inside the bundle before it runs anything, so they
# have to exist as files — what they CONTAIN is irrelevant, because the injected
# runner is what stands where the process would be.
_PROFILE_SCRIPTS = ("vllm_start.sh", "vllm_stop.sh")


@pytest.fixture(scope="module")
def harness(tmp_path_factory):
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
        if state.observation_raises:
            raise RuntimeError("docker inspect failed on the device")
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
            artifact_id=device.artifact_id,
        )

    def _container_running(name: str) -> bool:
        if state.alive_guard_raises:
            raise RuntimeError("docker inspect failed on the device")
        device = state.devices.get(name)
        return bool(device and device.running)

    def _run_script(argv, **_kwargs):
        """Stands where the profile script's process would be (WO-15).

        Called by the REAL exec-script route from its worker thread, with the
        script path the route resolved inside the bundle. Recorded by script
        NAME so the record stays about the profile rather than about a temp
        directory, and so it reads the same as when a double served this route.

        Returns 0 unconditionally: the stop path's verdict comes from the
        observation that FOLLOWS this call, never from its exit code
        (runtime_manager.py:1631-1634, "its exit code is a hint, never a
        verdict"), which is exactly what the M6 variant exercises.
        """
        state.exec_calls.append(
            {"script": Path(argv[0]).name, "argv": [str(a) for a in argv[1:]]}
        )
        if state.stop_script_kills:
            state.kill_device(state.stop_script_kills)
        return subprocess.CompletedProcess(argv, 0, "stopped", "")

    bundle = tmp_path_factory.mktemp("agent-profiles")
    for script in _PROFILE_SCRIPTS:
        (bundle / script).write_text("#!/bin/sh")

    patcher = pytest.MonkeyPatch()
    patcher.setattr(container_inspector, "observe_container", _observe_container)
    patcher.setattr(container_inspector, "container_running", _container_running)
    patcher.setattr(agent_runtime, "SCRIPTS_DIR", str(bundle))
    patcher.setattr(agent_runtime, "SCRIPT_RUNNER", _run_script)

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
    state.agent_url = state.base_url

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
            context_ui_max=32768,
            capabilities=_CAPABILITIES,
            model_display_name="Restart Test",
            warmup_prompt="Hi",
            warmup_max_tokens=8,
            warmup_timeout_sec=5,
            runtime_status="OFF",
            runtime_status_since=SEEDED_SINCE,
        )
        fields.update(extra)
        store.add_instance(RuntimeInstance(**fields))
        for step in {
            "OFF": (),
            "LOADING": ("LOADING",),
            "RUNNING": ("LOADING", "RUNNING"),
            "ERROR": ("LOADING", "ERROR"),
        }[status]:
            # Every edge is stamped with the sentinel, so the row arrives at its
            # target status with a lifecycle timestamp that no later write could
            # coincidentally reproduce.
            store.update_status(profile_id, step, status_since=SEEDED_SINCE)
        row = store.get_instance(profile_id)
        assert row.runtime_status == status
        assert row.runtime_status_since == SEEDED_SINCE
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


def _late_bound_observer(harness: _Harness):
    """The real `observe_runtime`, with the Agent address read at CALL time.

    `partial(observe_runtime, url)` freezes the address at construction, which
    is right for production — `service.py` binds it once from config — but it
    cannot express "the Agent went away, then came back" against ONE manager,
    which is exactly what a refresh case is (M5). Only the address is late; the
    observer, the client and the socket are the shipped ones.
    """
    async def observe(workload_name, *, timeout=10.0):
        return await observe_runtime(harness.agent_url, workload_name, timeout=timeout)

    return observe


async def restart(
    harness: _Harness,
    store: RegistryStore,
    *,
    lifecycle=None,
) -> RuntimeManager:
    """One Router restart: a brand-new process's startup, minus the web server.

    This is service.py:224-233 executed against real collaborators. A fresh
    RuntimeManager begins RECONCILING and knows nothing; everything it ends up
    believing is established here, over the wire, from the Registry rows and
    the device the Agent reports.

    `lifecycle` is injectable so a test can wrap the real writer and make it
    fail, which is the only way to reach the commit-before-publish branch
    without patching product code (M3).

    `agent_url` is a construction-time snapshot, mirroring production where it
    comes from config once at startup; the OBSERVER is late-bound so a test can
    move the Agent between operations.
    """
    lifecycle_store = RuntimeLifecycleStore(store) if lifecycle is None else lifecycle
    manager = RuntimeManager(
        config=_config(harness.base_url),
        agent_url=harness.agent_url,
        registry_store=store,
        lifecycle_store=lifecycle_store,
        observe=_late_bound_observer(harness),
    )
    assert manager.get_control_state() is ControlState.RECONCILING

    results = await reconcile_runtime_state_at_startup(
        store, lifecycle_store, _late_bound_observer(harness),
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
            manager = await restart(harness, store)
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
            await restart(harness, store)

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


# ---------------------------------------------------------------------------
# WO-12 M1 — persisted status x observed presence, on the real store and wire
# ---------------------------------------------------------------------------

def _row(store: RegistryStore, profile_id: str = PROFILE):
    return store.get_instance(profile_id)


class TestPersistedTimesObservedMatrix:
    """The eleven combinations the live system cannot be walked through safely.

    Each is the same question asked once: a Router process starts, finds a
    persisted claim, and asks the device whether that claim is still true. The
    persisted status is what the LAST process believed; the observation is what
    is actually there now.
    """

    @pytest.mark.parametrize("persisted", ["OFF", "LOADING", "RUNNING", "ERROR"])
    async def test_alive_device_converges_the_row_to_running_and_attaches(
        self, tmp_path, harness, persisted
    ):
        """ALIVE is the attach verdict, from any persisted status."""
        harness.set_device(CONTAINER, running=True, instance_id=ID_X)
        store = _registry(tmp_path, harness.base_url, [(PROFILE, persisted, {})])
        try:
            manager = await restart(harness, store)

            assert manager.get_control_state() is ControlState.CONTROLLED
            assert manager.get_attached_profile_id() == PROFILE
            assert manager.get_instance_id() == ID_X

            row = _row(store)
            assert row.runtime_status == "RUNNING"

            # Negative twin (M8): a silent no-op would leave the row where it
            # started. For three of the four inputs that is a DIFFERENT status,
            # so this assertion has teeth exactly where it can.
            if persisted != "RUNNING":
                assert row.runtime_status != persisted
                assert row.runtime_status_since != SEEDED_SINCE
            else:
                # RUNNING -> RUNNING is a documented no-op that preserves the
                # lifecycle timestamp: a runtime that never stopped was not
                # re-acquired (store.py:620-621).
                assert row.runtime_status_since == SEEDED_SINCE
        finally:
            store.close()

    @pytest.mark.parametrize("persisted", ["OFF", "LOADING", "RUNNING", "ERROR"])
    async def test_absent_device_converges_the_row_to_off_and_attaches_nothing(
        self, tmp_path, harness, persisted
    ):
        """ABSENT is the demote verdict. The scope is still CONTROLLED — the
        Router knows exactly what is there, namely nothing."""
        # No device registered at all: `docker inspect` proves it missing.
        store = _registry(tmp_path, harness.base_url, [(PROFILE, persisted, {})])
        try:
            manager = await restart(harness, store)

            assert manager.get_control_state() is ControlState.CONTROLLED
            assert manager.get_attached_profile_id() is None
            assert manager.get_instance_id() is None
            assert manager.get_status()["state"] == HeavyState.STOPPED.value

            row = _row(store)
            assert row.runtime_status == "OFF"

            # Negative twin (M8): the row must NOT still claim a runtime.
            assert row.runtime_status != "RUNNING"
            if persisted == "OFF":
                assert row.runtime_status_since == SEEDED_SINCE  # NOOP_OFF
            else:
                assert row.runtime_status_since != SEEDED_SINCE  # WROTE_OFF
        finally:
            store.close()

    @pytest.mark.parametrize("persisted", ["LOADING", "RUNNING", "ERROR"])
    async def test_indeterminate_observation_changes_nothing_and_is_unresolved(
        self, tmp_path, harness, persisted
    ):
        """The Agent cannot be reached, so nothing is known and nothing is
        written. Absence is never inferred from a failure to look."""
        harness.take_agent_away()
        store = _registry(tmp_path, harness.base_url, [(PROFILE, persisted, {})])
        try:
            manager = await restart(harness, store)

            assert manager.get_control_state() is ControlState.UNRESOLVED
            assert manager.get_attached_profile_id() is None
            assert manager.get_instance_id() is None

            row = _row(store)
            assert row.runtime_status == persisted
            assert row.runtime_status_since == SEEDED_SINCE

            # Negative twin (M8): the two verdicts an unreachable Agent must
            # never be mistaken for.
            assert row.runtime_status != "OFF" or persisted == "OFF"
            assert manager.get_control_state() is not ControlState.CONTROLLED
        finally:
            store.close()


# ---------------------------------------------------------------------------
# WO-12 M2 — more than one live runtime in an exclusive slot
# ---------------------------------------------------------------------------

class TestMoreThanOneLiveRuntime:

    async def test_two_live_rows_leave_the_scope_unresolved_and_unwritten(
        self, tmp_path, harness
    ):
        """Two runtimes in a slot that admits one is not a state to pick a
        winner from. Both rows keep whatever they said; nothing is attached."""
        harness.set_device(CONTAINER, running=True, instance_id=ID_X)
        harness.set_device(CONTAINER_B, running=True, instance_id=ID_Y)
        store = _registry(tmp_path, harness.base_url, [
            (PROFILE, "RUNNING", {}),
            (PROFILE_B, "LOADING", {"container_name": CONTAINER_B}),
        ])
        try:
            manager = await restart(harness, store)

            assert manager.get_control_state() is ControlState.UNRESOLVED
            assert manager.get_attached_profile_id() is None
            assert manager.get_instance_id() is None

            a, b = _row(store), _row(store, PROFILE_B)
            assert (a.runtime_status, a.runtime_status_since) == (
                "RUNNING", SEEDED_SINCE)
            assert (b.runtime_status, b.runtime_status_since) == (
                "LOADING", SEEDED_SINCE)

            # Negative twin (M8): neither row was converged, and in particular
            # the LOADING one was not quietly promoted to RUNNING.
            assert b.runtime_status != "RUNNING"

            # Both were really observed — the verdict is not a short-circuit.
            paths = harness.paths()
            assert f"/runtime/workload/{CONTAINER}/observation" in paths
            assert f"/runtime/workload/{CONTAINER_B}/observation" in paths
        finally:
            store.close()

    async def test_one_live_and_one_absent_still_attaches_the_live_one(
        self, tmp_path, harness
    ):
        """The discriminating twin: a second ROW is not what blocks the attach —
        a second LIVE runtime is."""
        harness.set_device(CONTAINER, running=True, instance_id=ID_X)
        store = _registry(tmp_path, harness.base_url, [
            (PROFILE, "RUNNING", {}),
            (PROFILE_B, "RUNNING", {"container_name": CONTAINER_B}),
        ])
        try:
            manager = await restart(harness, store)

            assert manager.get_control_state() is ControlState.CONTROLLED
            assert manager.get_attached_profile_id() == PROFILE
            assert manager.get_instance_id() == ID_X
            assert _row(store).runtime_status == "RUNNING"
            assert _row(store, PROFILE_B).runtime_status == "OFF"
        finally:
            store.close()


# ---------------------------------------------------------------------------
# WO-12 M3 — the lifecycle writer refuses, on the wire
# ---------------------------------------------------------------------------

class _FailingAttachWriter:
    """The real writer, except that the attach commit fails.

    Wraps rather than replaces: every other method is the real one, so the
    reconciler's OFF writes still work and only the commit under test is
    broken. No product code is patched — `RuntimeLifecycleStore` is a
    constructor argument.
    """

    def __init__(self, inner):
        self._inner = inner
        self.attempts = 0

    def mark_alive_runtime_running(self, runtime_profile_id: str) -> bool:
        self.attempts += 1
        raise RuntimeError("registry write refused")

    def __getattr__(self, name):
        return getattr(self._inner, name)


class TestWriterFailureOnAttach:

    async def test_a_refused_commit_publishes_nothing(self, tmp_path, harness):
        """Commit-before-publish, proved on the real wire: the runtime IS alive
        and the Router still refuses to claim it, because the Registry never
        recorded the attach. The other order would leave this process serving a
        profile the Registry disagrees with, and the next restart would not
        recover it."""
        harness.set_device(CONTAINER, running=True, instance_id=ID_X)
        store = _registry(tmp_path, harness.base_url, [(PROFILE, "LOADING", {})])
        writer = _FailingAttachWriter(RuntimeLifecycleStore(store))
        try:
            manager = await restart(harness, store, lifecycle=writer)

            assert writer.attempts == 1, "the commit was never attempted"
            assert manager.get_control_state() is ControlState.UNRESOLVED
            assert manager.get_attached_profile_id() is None
            assert manager.get_instance_id() is None
            assert manager.get_readiness() is ReadinessState.INDETERMINATE

            row = _row(store)
            assert row.runtime_status == "LOADING"
            assert row.runtime_status_since == SEEDED_SINCE

            # Negative twin (M8): the observation DID say ALIVE, so a harness
            # that silently failed to observe would produce the same UNRESOLVED
            # for the wrong reason.
            assert OBSERVATION_PATH in harness.paths()
            assert "write" in (manager._control_diagnostic or "").lower()
        finally:
            store.close()

    async def test_the_same_row_attaches_when_the_writer_works(
        self, tmp_path, harness
    ):
        """Discriminating twin: identical inputs, real writer, attach happens."""
        harness.set_device(CONTAINER, running=True, instance_id=ID_X)
        store = _registry(tmp_path, harness.base_url, [(PROFILE, "LOADING", {})])
        try:
            manager = await restart(harness, store)
            assert manager.get_control_state() is ControlState.CONTROLLED
            assert _row(store).runtime_status == "RUNNING"
        finally:
            store.close()


# ---------------------------------------------------------------------------
# WO-12 M4 — the runtime dies between the attach and the readiness verdict
# ---------------------------------------------------------------------------

class TestProcessLossDuringReadiness:

    async def test_a_death_between_poll_and_guard_demotes_the_row(
        self, tmp_path, harness
    ):
        """The attach was correct when it was made and wrong moments later.

        The health poll fails, the alive-guard that follows it finds the
        workload gone, and CONTAINER_EXITED goes back through the ONE component
        allowed to write OFF rather than being turned into absence here.
        """
        harness.set_device(CONTAINER, running=True, instance_id=ID_X)
        harness.health_status = 503
        harness.kill_device_on_health = CONTAINER  # dies while serving the poll
        store = _registry(tmp_path, harness.base_url, [(PROFILE, "RUNNING", {})])
        try:
            manager = await restart(harness, store)

            assert manager.get_control_state() is ControlState.CONTROLLED
            assert manager.get_attached_profile_id() is None
            assert manager.get_instance_id() is None
            assert manager.get_readiness() is ReadinessState.INDETERMINATE
            assert manager.get_status()["state"] == HeavyState.STOPPED.value

            row = _row(store)
            assert row.runtime_status == "OFF"
            assert row.runtime_status_since != SEEDED_SINCE

            # The guard really ran, and the row was demoted by a re-observation
            # rather than by the guard's own opinion.
            assert harness.count(ALIVE_GUARD_PATH) >= 1
            assert harness.count(OBSERVATION_PATH) >= 2
        finally:
            store.close()

    async def test_an_unreadable_guard_keeps_the_attach(self, tmp_path, harness):
        """Negative twin, and the more important half: the guard FAILING is not
        the runtime dying. The attach is kept, the row is untouched, and the
        verdict is NOT_READY — attached, known not to be serving."""
        harness.set_device(CONTAINER, running=True, instance_id=ID_X)
        harness.health_status = 503
        harness.alive_guard_raises = True
        store = _registry(tmp_path, harness.base_url, [(PROFILE, "RUNNING", {})])
        try:
            manager = await restart(harness, store)

            assert manager.get_control_state() is ControlState.CONTROLLED
            assert manager.get_attached_profile_id() == PROFILE
            assert manager.get_instance_id() == ID_X
            assert manager.get_readiness() is ReadinessState.NOT_READY

            row = _row(store)
            assert row.runtime_status == "RUNNING"
            assert row.runtime_status_since == SEEDED_SINCE
            assert row.runtime_status != "OFF"

            assert harness.count(ALIVE_GUARD_PATH) >= 1
        finally:
            store.close()


# ---------------------------------------------------------------------------
# WO-12 M5 — the Agent goes away and comes back
# ---------------------------------------------------------------------------

class TestAgentDownThenRefresh:

    async def test_refresh_across_an_agent_outage_and_recovery(
        self, tmp_path, harness
    ):
        """One manager, three phases: attached, blind, attached again.

        The outage must not be allowed to demote anything — an unreachable
        Agent is the state in which a wrong write is least recoverable — and
        the recovery must re-establish the SAME incarnation, not merely some
        healthy state.
        """
        harness.set_device(CONTAINER, running=True, instance_id=ID_X)
        store = _registry(tmp_path, harness.base_url, [(PROFILE, "RUNNING", {})])
        try:
            # Phase 1 — a normal restart.
            manager = await restart(harness, store)
            assert manager.get_control_state() is ControlState.CONTROLLED
            assert manager.get_instance_id() == ID_X
            assert manager.get_readiness() is ReadinessState.READY

            # Phase 2 — the Agent goes away; the operator asks for a refresh.
            harness.take_agent_away()
            outcome = await manager.refresh()

            assert outcome.ok is True, outcome.reason
            assert manager.get_control_state() is ControlState.UNRESOLVED
            assert manager.get_attached_profile_id() is None
            assert manager.get_instance_id() is None

            row = _row(store)
            assert row.runtime_status == "RUNNING"
            assert row.runtime_status_since == SEEDED_SINCE, (
                "an unreachable Agent must not move the row"
            )

            # Phase 3 — the Agent comes back.
            harness.bring_agent_back()
            outcome = await manager.refresh()

            assert outcome.ok is True, outcome.reason
            assert manager.get_control_state() is ControlState.CONTROLLED
            assert manager.get_attached_profile_id() == PROFILE
            assert manager.get_instance_id() == ID_X
            assert manager.get_readiness() is ReadinessState.READY
            assert _row(store).runtime_status == "RUNNING"
        finally:
            store.close()

    async def test_an_unreadable_observation_is_also_unresolved_not_absent(
        self, tmp_path, harness
    ):
        """The other shape of 'cannot tell': the Agent answers, but its probe
        failed. Same verdict — uncertainty is never absence."""
        harness.set_device(CONTAINER, running=True, instance_id=ID_X)
        store = _registry(tmp_path, harness.base_url, [(PROFILE, "RUNNING", {})])
        try:
            manager = await restart(harness, store)
            assert manager.get_control_state() is ControlState.CONTROLLED

            harness.observation_raises = True
            outcome = await manager.refresh()

            assert outcome.ok is True, outcome.reason
            assert manager.get_control_state() is ControlState.UNRESOLVED
            row = _row(store)
            assert row.runtime_status == "RUNNING"
            assert row.runtime_status != "OFF"
            assert row.runtime_status_since == SEEDED_SINCE
        finally:
            store.close()


# ---------------------------------------------------------------------------
# WO-12 M6 — the incarnation under the name is not ours any more
# ---------------------------------------------------------------------------

class TestIncarnationMismatchAtStop:

    async def test_a_replaced_incarnation_is_not_stopped_as_our_child(
        self, tmp_path, harness
    ):
        """A container with our name and a different id is somebody else's
        process. The attach is dropped BEFORE anything is stopped, the stop then
        proceeds against the persisted row, and only a verified absence writes
        OFF."""
        harness.set_device(CONTAINER, running=True, instance_id=ID_X)
        store = _registry(tmp_path, harness.base_url, [(PROFILE, "RUNNING", {})])
        try:
            manager = await restart(harness, store)
            assert manager.get_instance_id() == ID_X

            # The runtime is recreated behind our back.
            harness.replace_device(CONTAINER, ID_Y)
            harness.stop_script_kills = CONTAINER

            result = await manager.stop()

            assert result["ok"] is True, result
            assert manager.get_control_state() is ControlState.CONTROLLED
            assert manager.get_attached_profile_id() is None
            assert manager.get_instance_id() is None
            assert manager.get_status()["state"] == HeavyState.STOPPED.value

            row = _row(store)
            assert row.runtime_status == "OFF"
            assert row.runtime_status_since != SEEDED_SINCE

            # The stop script really ran, against the row's own container.
            assert harness.exec_calls, "the stop script was never invoked"
            assert harness.exec_calls[0]["argv"] == [CONTAINER]
            assert EXEC_SCRIPT_PATH in harness.paths()
        finally:
            store.close()

    async def test_a_stop_script_that_leaves_the_runtime_alive_writes_no_off(
        self, tmp_path, harness
    ):
        """Negative twin: the script exits zero and the runtime is still there.

        A zero exit is a hint, never a verdict — reporting a runtime as stopped
        because a script succeeded is how a Registry row starts lying about a
        container that is still serving.
        """
        harness.set_device(CONTAINER, running=True, instance_id=ID_X)
        store = _registry(tmp_path, harness.base_url, [(PROFILE, "RUNNING", {})])
        try:
            manager = await restart(harness, store)

            harness.stop_script_kills = None  # the script does nothing
            result = await manager.stop()

            assert result["ok"] is True
            assert "still alive" in (result["reason"] or "")
            assert manager.get_control_state() is ControlState.UNRESOLVED
            assert manager.get_attached_profile_id() is None

            row = _row(store)
            assert row.runtime_status == "RUNNING"
            assert row.runtime_status != "OFF"
            assert row.runtime_status_since == SEEDED_SINCE

            assert harness.exec_calls, "the stop script was never invoked"
        finally:
            store.close()


    async def test_the_mismatch_branch_itself_drops_the_attach(
        self, tmp_path, harness
    ):
        """The discriminating twin the end-to-end case cannot be.

        A stop against a replaced incarnation and a stop against our own child
        END in the same place — row OFF, CONTROLLED, nothing attached — so the
        case above cannot tell them apart, and on its own it would pass just as
        well if the mismatch branch never ran. What is unique to a mismatch is
        what happens BEFORE the script: the attach memory is dropped and the
        scope goes UNRESOLVED, naming both incarnations. That is asserted here,
        on the real observation, against the real target resolution.
        """
        harness.set_device(CONTAINER, running=True, instance_id=ID_X)
        store = _registry(tmp_path, harness.base_url, [(PROFILE, "RUNNING", {})])
        try:
            manager = await restart(harness, store)
            target = manager._active_profile
            assert manager.get_instance_id() == ID_X

            # --- our own child: the attach survives untouched ----------------
            kept = await manager._verify_attached_incarnation(target)
            assert kept is target
            assert manager.get_attached_profile_id() == PROFILE
            assert manager.get_instance_id() == ID_X
            assert manager.get_control_state() is ControlState.CONTROLLED

            # --- a replacement: the attach is dropped before anything is run --
            harness.replace_device(CONTAINER, ID_Y)
            re_resolved = await manager._verify_attached_incarnation(target)

            assert manager.get_attached_profile_id() is None
            assert manager.get_instance_id() is None
            assert manager.get_control_state() is ControlState.UNRESOLVED

            diagnostic = manager._control_diagnostic or ""
            assert ID_X in diagnostic and ID_Y in diagnostic, diagnostic
            assert "replaced" in diagnostic

            # The stop is not abandoned: the target is re-resolved from the
            # persisted row, so the replacement still gets stopped — just never
            # on the false premise that it is ours.
            assert re_resolved is not None
            assert re_resolved.id == PROFILE
            assert _row(store).runtime_status == "RUNNING"
        finally:
            store.close()

# ---------------------------------------------------------------------------
# WO-12 M7 — the file stays cheap and the server stays single
# ---------------------------------------------------------------------------

class TestHarnessDiscipline:

    def test_one_server_per_module(self, harness):
        """The socket is module-scoped; a per-test server would multiply the
        cost of every case above by a process start."""
        assert harness.base_url.startswith("http://127.0.0.1:")
        assert harness.base_url != CLOSED_AGENT_URL

    def test_no_agent_route_is_shadowed(self):
        """Every route under /runtime/ must reach the real Agent, or the matrix
        would be grading a stub against itself.

        WO-15 emptied this set: `/runtime/exec-script` was the last shadow, kept
        only because the route shelled out unconditionally. With the process
        behind an injected runner the route runs here like the other two, so the
        parent app owns nothing under /runtime/ at all.
        """
        from Gepetto.EC.router.tests import test_restart_matrix as module

        shadowed = {
            route.path for route in module._build_app({"harness": None}).routes
            if getattr(route, "path", "").startswith("/runtime/")
        }
        assert shadowed == set()
