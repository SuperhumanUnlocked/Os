# ---
# Header_Standard: "V1.4"
# Title: "Client Profile Bundle Redeploy Tests"
# DocType: "Code"
# CodeType: "Tests"
# System: "Gepetto"
# Component: "Gepetto.EC.Router.Tests"
# FilePath: "Gepetto/EC/router/tests/test_client_deploy.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   BL-152 AP-3B-2c: POST /api/profiles/deploy re-runs reconcile for one
#   client through reconcile_all, exclusive with Heavy start/stop through the
#   single operation slot, off the event loop, with typed outcomes. Two
#   independent barriers keep this suite away from spark-509a.
# DocID: "router-tests-client-deploy-001"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "pip:pytest"
#   - "pip:pytest-asyncio"
# ---

"""Redeploying one client's bundle, without ever touching a device.

TWO INDEPENDENT BARRIERS, because one is a habit and two is a guarantee:

  1. `set_deploy_port(...)` replaces the deploy port, so `ops.deploy_profiles`
     — which opens ssh — is never entered.
  2. `single_flight._DEFAULT_LOCKS_DIR` is redirected to `tmp_path`, so even
     if barrier 1 ever missed, the device lock cannot land in the operator's
     live `D:\\Gepetto_State`. That is not hypothetical: it happened once,
     during AP-3B-1.

`TestTheDeployRouteCannotReachADevice` makes both a property of the package
rather than of this module's good manners.
"""

from __future__ import annotations

import ast
import asyncio
import json
import time
from pathlib import Path
from types import SimpleNamespace
from typing import get_args

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from Gepetto.EC.device_agents.deploy import single_flight
from Gepetto.EC.device_agents.deploy.ops import (
    ACTIVATED,
    DEPLOY_IN_PROGRESS,
    PHASE_ACTIVATE,
    PHASE_LOCK,
    UNCHANGED,
    ProfileDeployResult,
)
from Gepetto.EC.profiles.contracts import ClientSyncStatus, ProfileSyncStatus
from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.runtime_lifecycle_store import RuntimeLifecycleStore
from Gepetto.EC.registry.store import RegistryStore
from Gepetto.EC.registry.test_support import apply_registry_migrations
from Gepetto.EC.router.api import heavy as heavy_module
from Gepetto.EC.router.api import profiles as profiles_module
from Gepetto.EC.router.config.runtimes_schema import (
    ClientDeployLeg,
    ClientDeployRequest,
    ClientDeployResponse,
    ClientSyncStatusLiteral,
    ControlState,
    ProfileSyncStatusLiteral,
)
from Gepetto.EC.router.core.deploy_state import DeployReason, DeployState
from Gepetto.EC.router.core.runtime_manager import (
    RuntimeManager,
)

from ._inventory_seam import generatable, unreachable_reader

TESTS = Path(__file__).resolve().parent

CLIENT = "internal_2"
PROFILE = "vllm-bundle"
CAPABILITIES = json.dumps({
    "openai_chat": True, "openai_models": True,
    "tools": False, "json_mode": False,
})


# =====================================================================
# Step 1 of F152-06 — the barriers, and the guard that proves them
# =====================================================================

class TestTheDeployRouteCannotReachADevice:
    """This route is the first thing in the Router that can ssh to a device.

    A test module that drives it without replacing the deploy port runs the
    REAL `ops.deploy_profiles` against whatever `deployment_targets.yaml`
    names — which on this machine is `spark-509a`.
    """

    TOUCHES = ("set_deploy_port", "profiles/deploy", "deploy_client_profiles")

    def _modules(self):
        return [
            path for path in sorted(TESTS.glob("test_*.py"))
            if any(t in path.read_text(encoding="utf-8") for t in self.TOUCHES)
        ]

    def test_every_module_touching_the_route_installs_both_barriers(self):
        offenders = []
        for path in self._modules():
            source = path.read_text(encoding="utf-8")
            missing = []
            if "set_deploy_port(" not in source:
                missing.append("set_deploy_port")
            if "_DEFAULT_LOCKS_DIR" not in source:
                missing.append("locks_dir redirect")
            if missing:
                offenders.append(f"{path.name}: {', '.join(missing)}")

        assert offenders == [], (
            f"these modules touch the deploy route unguarded: {offenders}. "
            "Both barriers are required: the port injection keeps ssh out of "
            "reach, the locks_dir redirect keeps a lock file out of the live "
            "state root."
        )
        assert self._modules(), "the scanner found no module to check"

    def _calls_in(self, source: str, function: str) -> set[str]:
        tree = ast.parse(source)
        node = next(
            n for n in ast.walk(tree)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
            and n.name == function
        )
        return {
            n.func.id for n in ast.walk(node)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
        } | {
            n.func.attr for n in ast.walk(node)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
        }

    def test_the_route_calls_the_profiles_entry_and_never_a_lower_layer(self):
        """AP-4 WO-4a-L1. The route used to call `reconcile_all` itself, with
        the binding load and its `device_agents` failure vocabulary inline;
        that boundary was not certified (F152-09 #8). It now makes ONE call,
        and the composition below it belongs to `EC.profiles`."""
        called = self._calls_in(
            (TESTS.parent / "api" / "profiles.py").read_text(encoding="utf-8"),
            "deploy_client_profiles",
        )
        assert "reconcile_client_bundle" in called, called
        for lower in ("reconcile_all", "reconcile_client", "deploy_profiles",
                      "load_bindings_or_empty", "list_bindings"):
            assert lower not in called, (
                f"the route reaches past its service entry: {lower}"
            )

    def test_the_profiles_entry_still_passes_the_authority_gate(self):
        """The property the retired half of this test protected, held where it
        now lives: the F152-01B gate is at the top of `reconcile_all`, and
        `reconcile_client` does NOT pass it — a direct `ops` call passes
        neither it nor the per-device single-flight."""
        import Gepetto.EC.profiles.reconcile as reconcile_module

        called = self._calls_in(
            Path(reconcile_module.__file__).read_text(encoding="utf-8"),
            "reconcile_client_bundle",
        )
        assert "reconcile_all" in called, called
        assert "reconcile_client" not in called, called
        assert "deploy_profiles" not in called, called

    def test_the_route_module_imports_no_device_agents_anything(self):
        """F152-09 #8, held positively and where the ledger measures it: the
        IMPORTS of the module, not its prose. Binding resolution and its
        failure classification live below the API; an import here would put a
        deploy transport's vocabulary back inside an HTTP layer."""
        source = (
            TESTS.parent / "api" / "profiles.py"
        ).read_text(encoding="utf-8")
        imported = set()
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)
            elif isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)

        offenders = sorted(
            name for name in imported
            if name.startswith("Gepetto.EC.device_agents")
        )
        assert offenders == [], offenders
        # And exactly one import from the profiles package, at the package.
        profiles = sorted(
            name for name in imported if name.startswith("Gepetto.EC.profiles")
        )
        assert profiles == ["Gepetto.EC.profiles"], profiles

    def test_the_default_deploy_port_is_the_real_one(self):
        """Non-vacuity for the guard: `None` really does mean production ssh,
        so a module that forgets the injection is not harmlessly stubbed."""
        assert profiles_module._deploy_port is None
        import inspect

        source = inspect.getsource(profiles_module.deploy_client_profiles)
        assert "deploy=_deploy_port" in source


# =====================================================================
# Fixtures
# =====================================================================

class _Port:
    """A stand-in for `ops.deploy_profiles`. Records calls; never opens ssh."""

    def __init__(self, result=None, delay=0.0):
        self.result = result if result is not None else ProfileDeployResult(
            status=ACTIVATED, phase=PHASE_ACTIVATE,
            profile_bundle_id="a" * 64,
        )
        self.delay = delay
        self.calls: list[str] = []

    def __call__(self, binding, release_dir, **kwargs):
        self.calls.append(binding.client_id)
        if self.delay:
            time.sleep(self.delay)
        return self.result


@pytest.fixture
def locks_dir(tmp_path, monkeypatch):
    """Barrier 2: the device lock never lands on the live state root."""
    target = tmp_path / "deploy-locks"
    monkeypatch.setattr(single_flight, "_DEFAULT_LOCKS_DIR", target)
    return target


@pytest.fixture
def store(tmp_path, monkeypatch):
    """A migrated Registry on tmp_path, answering as the AUTHORITATIVE one.

    `reconcile_all` refuses outright unless the rows it read are the Registry
    of the active state root (F152-01B), so without this redirect every case
    here would exercise that refusal instead of the route.
    """
    db = tmp_path / "deploy.db"
    apply_registry_migrations(db)
    store = RegistryStore(db)
    store.add_instance(RuntimeInstance(
        runtime_profile_id=PROFILE, model_id="nvidia/Test", runtime="vllm",
        device="spark", last_updated="2026-09-01T00:00:00Z",
        registered_at="2026-09-01T00:00:00Z", client_id=CLIENT,
        endpoint="http://127.0.0.1:8001",
        health_url="http://127.0.0.1:8001/health",
        container_name="vllm_bundle",
        start_script="vllm_bundle_start.sh",
        stop_script="vllm_stop.sh", context_ui_max=32768,
        capabilities=CAPABILITIES, model_display_name="Test",
        **generatable(served_model_name=PROFILE),
    ))
    monkeypatch.setattr(
        "Gepetto.EC.registry.store.registry_db_path",
        lambda **_: db.resolve(),
    )
    # The dev-root guard asks where the STATE ROOT is, which is a fact about
    # this machine rather than about the case under test.
    monkeypatch.setattr(
        "Gepetto.persistence.state_root.is_external_state_root",
        lambda **_: True,
    )
    yield store
    store.close()


@pytest.fixture
def manager(store):
    from unittest.mock import MagicMock

    from Gepetto.config.models import RuntimeHealthDefaults, RuntimeTargetConfig

    config = MagicMock()
    config.runtime_target = RuntimeTargetConfig(
        endpoint="http://127.0.0.1:8000",
        health_defaults=RuntimeHealthDefaults(backoff_sec=(0,), timeout_sec=5),
    )
    m = RuntimeManager(
        config=config, agent_url="http://agent.invalid:8000",
        registry_store=store,
        lifecycle_store=RuntimeLifecycleStore(store),
        read_inventory=unreachable_reader(),
    )
    m._control_state = ControlState.CONTROLLED
    return m


@pytest.fixture
def wired(store, manager, locks_dir, monkeypatch):
    """The route, wired to this store and manager, with barrier 1 installed."""
    port = _Port()
    profiles_module.set_registry_store(store)
    profiles_module.set_runtime_manager(manager)
    profiles_module.set_deploy_port(port)
    monkeypatch.setattr(
        "Gepetto.EC.profiles.reconcile.load_bindings_or_empty",
        lambda: {CLIENT: SimpleNamespace(
            client_id=CLIENT, name="spark", target_type="dgx_spark",
        )},
    )
    yield SimpleNamespace(port=port, manager=manager, store=store)
    profiles_module.set_deploy_port(None)
    profiles_module.set_registry_store(None)
    profiles_module.set_runtime_manager(None)


async def _deploy(client_id=CLIENT):
    return await profiles_module.deploy_client_profiles(
        ClientDeployRequest(client_id=client_id)
    )


# =====================================================================
# Outcomes, typed
# =====================================================================

class TestTypedOutcomes:

    async def test_a_converged_client_reports_activated(self, wired):
        response = await _deploy()

        assert response.ok is True
        assert response.client_id == CLIENT
        assert response.scope == "client_profile_bundle"
        assert response.status == ProfileSyncStatus.SYNCED.value
        assert [leg.status for leg in response.clients] == [
            ClientSyncStatus.ACTIVATED.value
        ]
        assert response.clients[0].profile_ids == [PROFILE]
        assert wired.port.calls == [CLIENT]

    async def test_an_unchanged_device_is_still_ok(self, wired):
        wired.port.result = ProfileDeployResult(
            status=UNCHANGED, phase=PHASE_ACTIVATE, profile_bundle_id="b" * 64,
        )
        response = await _deploy()

        assert response.ok is True
        assert response.clients[0].status == ClientSyncStatus.UNCHANGED.value

    async def test_a_device_already_deploying_is_reported_not_retried(
        self, wired
    ):
        """AP-3B-1's per-device single-flight, carried verbatim through the
        reconciler to the operator."""
        wired.port.result = ProfileDeployResult(
            status=DEPLOY_IN_PROGRESS, phase=PHASE_LOCK,
            detail="another deploy is in flight",
        )
        response = await _deploy()

        assert response.ok is False
        assert response.clients[0].status == ClientSyncStatus.DEPLOY_IN_PROGRESS.value
        assert response.status == ProfileSyncStatus.DEGRADED.value

    async def test_a_non_authoritative_registry_refuses_and_deploys_nothing(
        self, wired, monkeypatch
    ):
        """F152-01B, reached because the route enters through `reconcile_all`.
        Had it called `reconcile_client`, this would have deployed."""
        monkeypatch.setattr(
            "Gepetto.EC.registry.store.registry_db_path",
            lambda **_: Path("D:/nowhere/registry/registry.db"),
        )
        response = await _deploy()

        assert response.ok is False
        assert [leg.status for leg in response.clients] == [
            ClientSyncStatus.NOT_STATE_ROOT_REGISTRY.value
        ]
        assert wired.port.calls == [], "a non-authoritative Registry deployed"

    async def test_an_unknown_client_is_a_typed_answer_not_a_500(self, wired):
        response = await _deploy(client_id="no-such-client")

        assert response.ok is False
        assert response.clients == []
        assert response.status == ProfileSyncStatus.UNCHANGED.value
        assert "no clients in the universe" in response.message
        assert wired.port.calls == []

    async def test_a_client_with_no_binding_is_unbound(self, wired, monkeypatch):
        monkeypatch.setattr(
            "Gepetto.EC.profiles.reconcile.load_bindings_or_empty", lambda: {}
        )
        response = await _deploy()

        assert response.ok is False
        assert [leg.status for leg in response.clients] == [
            ClientSyncStatus.UNBOUND.value
        ]
        assert wired.port.calls == []

    async def test_the_outcome_is_readable_without_parsing_text(self, wired):
        response = await _deploy()
        body = response.model_dump()

        assert set(body) == {
            "ok", "client_id", "scope", "status", "message", "clients",
        }
        assert body["status"] in {s.value for s in ProfileSyncStatus}
        assert body["clients"][0]["status"] in {
            s.value for s in ClientSyncStatus
        }

    async def test_a_malformed_binding_file_is_a_503_not_a_500(
        self, wired, monkeypatch
    ):
        from Gepetto.EC.device_agents.deploy.binding import BindingError

        def boom():
            raise BindingError("two targets claim client_id 'internal_2'")

        monkeypatch.setattr(
            "Gepetto.EC.profiles.reconcile.load_bindings_or_empty", boom
        )
        with pytest.raises(HTTPException) as excinfo:
            await _deploy()

        assert excinfo.value.status_code == 503
        assert excinfo.value.detail["error"] == "binding_error"


# =====================================================================
# One operation at a time — the EXISTING slot, not a second lock
# =====================================================================

class TestExclusionWithHeavyOperations:

    async def test_a_load_is_refused_while_a_deploy_runs(self, wired):
        wired.port.delay = 0.3
        task = asyncio.create_task(_deploy())
        await asyncio.sleep(0.05)

        assert wired.manager.is_operation_in_progress() is True
        assert wired.manager.try_begin_load(PROFILE) is False
        assert wired.manager.can_start() is False

        await task

    async def test_a_stop_is_refused_while_a_deploy_runs(self, wired):
        wired.port.delay = 0.3
        task = asyncio.create_task(_deploy())
        await asyncio.sleep(0.05)

        assert wired.manager.can_refresh() is False
        assert wired.manager.is_operation_in_progress() is True

        await task

    async def test_a_deploy_is_refused_while_an_operation_runs(self, wired):
        """The other direction. Claimed the way a load claims it, so the
        refusal is the same refusal."""
        async def occupy():
            await asyncio.sleep(0.3)

        task = asyncio.create_task(occupy())
        wired.manager.set_active_task(task)
        try:
            with pytest.raises(HTTPException) as excinfo:
                await _deploy()
            assert excinfo.value.status_code == 409
            assert excinfo.value.detail["error"] == "operation_in_progress"
            assert wired.port.calls == [], "a refused deploy still ran"
        finally:
            await task

    async def test_the_slot_is_asked_before_the_binding_file_is_read(
        self, wired, monkeypatch
    ):
        """Concurrency authority precedes request-specific validation.

        PM ruling 2026-09-20, recorded because AP-4 WO-4a-L1 moved the binding
        load into `EC.profiles.reconcile_client_bundle` — which is the worker,
        so it now runs INSIDE the operation slot rather than ahead of it. The
        same request therefore answers differently depending on the slot, and
        that ordering is the accepted one: this route asks for an EXCLUSIVE
        operation, so "you cannot have the slot" is a true and complete answer
        that costs nothing to give, while "your binding file is malformed" is
        a verdict about work this caller was never going to be allowed to
        start. Reporting the second while the first holds would tell an
        operator to go and fix a file that was not the reason they were
        refused.

        Both halves are asserted from ONE malformed binding file, because the
        claim is about the ordering and not about either answer alone.
        """
        from Gepetto.EC.device_agents.deploy.binding import BindingError

        def boom():
            raise BindingError("two targets claim client_id 'internal_2'")

        monkeypatch.setattr(
            "Gepetto.EC.profiles.reconcile.load_bindings_or_empty", boom
        )

        # 1. Slot busy: the concurrency answer wins, and the binding file is
        #    never opened.
        async def occupy():
            await asyncio.sleep(0.3)

        task = asyncio.create_task(occupy())
        wired.manager.set_active_task(task)
        try:
            with pytest.raises(HTTPException) as busy:
                await _deploy()
            assert busy.value.status_code == 409
            assert busy.value.detail["error"] == "operation_in_progress"
        finally:
            await task

        # 2. Slot free, SAME request: the binding error is reported, and the
        #    503 body is exactly what it was before the load moved.
        with pytest.raises(HTTPException) as free:
            await _deploy()
        assert free.value.status_code == 503
        assert free.value.detail == {
            "error": "binding_error",
            "client_id": CLIENT,
            "message": "two targets claim client_id 'internal_2'",
        }
        assert wired.port.calls == [], "a refused deploy still reached a device"

    async def test_two_deploys_exclude_each_other(self, wired):
        wired.port.delay = 0.3
        first = asyncio.create_task(_deploy())
        await asyncio.sleep(0.05)

        with pytest.raises(HTTPException) as excinfo:
            await _deploy()
        assert excinfo.value.status_code == 409

        assert (await first).ok is True
        assert wired.port.calls == [CLIENT], "the refused deploy still ran"

    async def test_the_slot_is_free_again_afterwards(self, wired):
        await _deploy()
        assert wired.manager.is_operation_in_progress() is False
        assert wired.manager.try_begin_load(PROFILE) is True

    async def test_the_slot_is_released_after_an_exception(self, wired):
        def boom(binding, release_dir, **kwargs):
            raise RuntimeError("the port exploded")

        profiles_module.set_deploy_port(boom)
        # The concrete type, not a blind `Exception`: nothing on this path
        # catches broadly (`reconcile.py`'s one `except Exception` is the
        # hook wrapper, a different entry), and the route catches only
        # `OperationInProgress` — so a port fault must arrive verbatim. A
        # blind assertion would also pass on an HTTPException, which is
        # exactly the regression this test exists to catch.
        with pytest.raises(RuntimeError, match="the port exploded"):
            await _deploy()

        assert wired.manager.is_operation_in_progress() is False

    async def test_the_slot_is_released_after_a_cancellation(self, wired):
        wired.port.delay = 1.0
        task = asyncio.create_task(_deploy())
        await asyncio.sleep(0.05)
        assert wired.manager.is_operation_in_progress() is True

        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        assert wired.manager.is_operation_in_progress() is False, (
            "a cancelled deploy kept the operation slot"
        )


# =====================================================================
# Never on the event loop
# =====================================================================

class TestTheRouterStaysResponsive:

    async def test_another_request_is_served_while_a_deploy_runs(self, wired):
        """The reconcile is synchronous and talks to a device under a
        multi-minute budget. On the event loop it would stop the Router
        answering anything at all — including the health a watchdog reads."""
        wired.port.delay = 0.4
        deploy = asyncio.create_task(_deploy())
        await asyncio.sleep(0.05)
        assert not deploy.done()

        served = await profiles_module.get_profiles()

        assert [p.profile_id for p in served] == [PROFILE]
        assert not deploy.done(), (
            "the deploy finished first; it was not slow enough to prove "
            "anything about the loop"
        )
        assert (await deploy).ok is True

    async def test_the_loop_keeps_ticking_during_a_deploy(self, wired):
        """Measured rather than asserted: the loop must complete many turns
        while the blocking work is in flight."""
        wired.port.delay = 0.4
        deploy = asyncio.create_task(_deploy())

        turns = 0
        while not deploy.done():
            await asyncio.sleep(0.005)
            turns += 1

        assert turns > 10, f"the loop only turned {turns} times; it was blocked"
        assert (await deploy).ok is True

    def test_the_route_hands_the_blocking_work_to_a_thread(self):
        """Structural: a future edit that awaits the reconcile directly would
        still pass the timing tests on a fast fake and block in production."""
        import inspect

        source = inspect.getsource(RuntimeManager.run_exclusive)
        assert "asyncio.to_thread" in source

    async def test_the_slot_is_held_for_the_whole_sequence(self, wired):
        """Not just around the claim: the port is entered with the slot held,
        which is what makes a concurrent load impossible rather than unlikely."""
        held: list[bool] = []

        def watching(binding, release_dir, **kwargs):
            held.append(wired.manager.is_operation_in_progress())
            return ProfileDeployResult(
                status=ACTIVATED, phase=PHASE_ACTIVATE, profile_bundle_id="c" * 64,
            )

        profiles_module.set_deploy_port(watching)
        await _deploy()

        assert held == [True]


# =====================================================================
# Nothing else moved
# =====================================================================

class TestTheDeployStatusVocabularyIsClosed:
    """WO-4a MUST 4. The response statuses are closed, and stay the
    reconciler's.

    `runtimes_schema` spells the two vocabularies as `Literal` instead of
    importing the enums, to avoid making a Router config module a foreign
    consumer of the `Gepetto/EC/profiles/` capability root. That choice is only
    honest if the restatement cannot drift, which is what this pins: a member
    added to, removed from or renamed in either enum fails HERE, in the suite
    that owns the route, rather than silently on the wire.

    The import below costs nothing structurally — the consumer-containment
    graph skips test modules — which is precisely why the duplication is
    affordable.
    """

    def test_the_leg_status_literal_is_exactly_client_sync_status(self):
        assert set(get_args(ClientSyncStatusLiteral)) == {
            member.value for member in ClientSyncStatus
        }

    def test_the_aggregate_status_literal_is_exactly_profile_sync_status(self):
        assert set(get_args(ProfileSyncStatusLiteral)) == {
            member.value for member in ProfileSyncStatus
        }

    def test_an_invented_status_is_refused_on_both_fields(self):
        """Non-vacuity: the closure has to actually refuse something."""
        with pytest.raises(ValidationError):
            ClientDeployLeg(client_id=CLIENT, status="PROBABLY_FINE")
        with pytest.raises(ValidationError):
            ClientDeployResponse(
                ok=True, client_id=CLIENT, status="PROBABLY_FINE",
            )

    def test_the_schema_module_stays_out_of_the_profiles_capability(self):
        """The reason the Literal exists. An import here would be a
        cross-capability production edge needing an E3-owned disposition."""
        source = (
            TESTS.parent / "config" / "runtimes_schema.py"
        ).read_text(encoding="utf-8")
        assert "Gepetto.EC.profiles" not in source


class TestNothingElseChanged:

    async def test_the_listing_route_still_lists_the_same_rows(self, wired):
        """AP-4 added the deploy axis to this route; it did not change WHICH
        rows it serves. The agent is unreachable here (`unreachable_reader`),
        which is exactly the case that must still list everything."""
        served = await profiles_module.get_profiles()
        assert [p.profile_id for p in served] == [PROFILE]
        assert served[0].deploy_state is DeployState.UNVERIFIED
        assert served[0].deploy_reason.code is DeployReason.AGENT_UNREACHABLE

    def test_no_ui_dto_was_added_or_changed(self):
        """MUST 6. The operator control models live with the other non-UI
        request/response models, not in the UI wire vocabulary."""
        dtos = TESTS.parent / "dtos" / "ui"
        source = "\n".join(
            path.read_text(encoding="utf-8") for path in dtos.rglob("*.py")
        )
        assert "ClientDeploy" not in source

    def test_the_heavy_load_endpoint_is_unchanged(self):
        """This WO adds exclusion, not a new refusal on the start path."""
        import inspect

        source = inspect.getsource(heavy_module.load_profile)
        assert "profiles/deploy" not in source
        assert "reconcile_all" not in source
