# ---
# Header_Standard: "V1.4"
# Title: "Deploy Gate Tests"
# DocType: "Code"
# CodeType: "Tests"
# System: "Gepetto"
# Component: "Gepetto.EC.Router.Tests"
# FilePath: "Gepetto/EC/router/tests/test_deploy_gate.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   BL-152 AP-3B-2b: a Heavy start proceeds only for a profile the device
#   confirms at the exact revision. Both checks — the synchronous 409
#   pre-flight and the in-task gate — refused per state, and the proof that
#   no start-path suite can reach the network.
# DocID: "router-tests-deploy-gate-001"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "pip:pytest"
#   - "pip:pytest-asyncio"
# ---

"""The deploy gate, on both paths.

Nothing here opens a socket: every manager is built with an injected inventory
reader, and `TestTheDeviceReadingPathsCannotReachTheNetwork` makes that a
property of the whole package rather than a habit of this module.
"""

from __future__ import annotations

import ast
import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.runtime_lifecycle_store import RuntimeLifecycleStore
from Gepetto.EC.registry.store import RegistryStore
from Gepetto.EC.registry.test_support import apply_registry_migrations
from Gepetto.EC.router.api import heavy as heavy_module
from Gepetto.EC.router.config.runtimes_schema import ControlState
from Gepetto.EC.router.core._inventory import (
    InventoryRead,
    InventoryStatus,
    ProfileInventory,
)
from Gepetto.EC.router.core.deploy_state import DeployReason, DeployState
from Gepetto.EC.router.core.runtime_manager import RuntimeManager

from ._inventory_seam import generatable

TESTS = Path(__file__).resolve().parent


# =====================================================================
# Step 2 of F152-06: the old suite cannot reach the network
# =====================================================================

class TestTheDeviceReadingPathsCannotReachTheNetwork:
    """Every Router path that reads the device inventory, in one guard.

    A manager built without `read_inventory=` falls back to the real reader
    and opens a socket to whatever `agent_url` names — from a unit test,
    against a host that in this repository's own config is `spark-509a`. The
    seam is not a convenience; it is the thing standing between the suite and
    the production device, and "remember to pass it" is not a guarantee.

    AP-3B-2b made this true of the START path. AP-4 WO-4a makes it true of the
    LISTING as well: `GET /api/profiles` now derives deploy state, so a suite
    driving that route — over HTTP, or through the manager method behind it —
    reaches a device exactly as a start does. The trigger below therefore
    names every entry point that issues an inventory read, not `load_profile`
    alone.
    """

    #: Manager methods that issue an inventory read, by AST call name, plus
    #: the listing route that reaches one through whichever manager is wired.
    READING_CALLS = frozenset({
        "load_profile",
        "deploy_verdict",
        "deploy_refusal",
        "get_profile_deploy_states",
        "get_profiles",
    })

    #: The same reach over HTTP rather than by direct call.
    READING_TEXT = ("/api/profiles",)

    def _modules(self):
        return sorted(TESTS.glob("test_*.py"))

    def _is_reading_call(self, node) -> bool:
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in self.READING_CALLS
        ):
            return False
        if node.func.attr != "get_profiles":
            return True
        # `manager.get_profiles()` is the Registry projection and reads no
        # device; only the ROUTE of that name does. They are told apart by
        # what they are called on — the api module, never a manager — so the
        # Registry suites are not swept in for reading nothing.
        target = node.func.value
        return isinstance(target, ast.Name) and "profiles_module" in target.id

    def _reaches_the_device(self, source: str, tree) -> bool:
        if any(marker in source for marker in self.READING_TEXT):
            return True
        return any(self._is_reading_call(node) for node in ast.walk(tree))

    def _manager_constructions(self, tree):
        return [
            node for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "RuntimeManager"
        ]

    def test_every_suite_that_reads_a_device_injects_the_reader(self):
        offenders = []
        covered = []
        for path in self._modules():
            source = path.read_text(encoding="utf-8")
            if not self._reaches_the_device(source, ast.parse(source)):
                continue
            constructions = self._manager_constructions(ast.parse(source))
            if constructions:
                covered.append(path.name)
            for call in constructions:
                keywords = {kw.arg for kw in call.keywords if kw.arg}
                if "read_inventory" not in keywords:
                    offenders.append(f"{path.name}:{call.lineno}")

        assert offenders == [], (
            f"these managers would use the REAL inventory reader: {offenders}. "
            "A start AND a profile listing now read the device, so an omitted "
            "read_inventory= is a unit test dialling whatever agent_url names."
        )
        assert covered, (
            "no suite was checked; the scanner is looking for the wrong thing"
        )

    def test_the_scanner_covers_the_listing_as_well_as_the_start(self):
        """Non-vacuity of the WO-4a widening: each entry point trips it, and
        the manager's own Registry projection does not."""
        assert self._reaches_the_device("", ast.parse("await m.load_profile(p)"))
        assert self._reaches_the_device(
            "", ast.parse("await m.get_profile_deploy_states()")
        )
        assert self._reaches_the_device(
            "", ast.parse("await profiles_module.get_profiles()")
        )
        assert not self._reaches_the_device("", ast.parse("mgr.get_profiles()"))

    def test_the_scanner_would_notice_an_omission(self):
        """Non-vacuity: the check must fail on a construction without it."""
        tree = ast.parse("RuntimeManager(config=c, agent_url=u)")
        call = self._manager_constructions(tree)[0]
        assert "read_inventory" not in {kw.arg for kw in call.keywords if kw.arg}

    def test_the_default_reader_is_the_real_one(self):
        """And the default really is what the rule protects — not a harmless
        stub that would make the whole guard pointless."""
        import inspect

        from Gepetto.EC.router.core import runtime_manager as module

        source = inspect.getsource(module.RuntimeManager.__init__)
        assert "read_profile_inventory" in source


# =====================================================================
# Fixtures — a real manager, an injected device
# =====================================================================

PROFILE = "vllm-gate"
CONTAINER = "vllm_gate"
CAPABILITIES = json.dumps({
    "openai_chat": True, "openai_models": True,
    "tools": False, "json_mode": False,
})


def _store(tmp_path, *, profile_id=PROFILE, generatable_row=True, **over):
    db = tmp_path / "gate.db"
    apply_registry_migrations(db)
    store = RegistryStore(db)
    fields = dict(
        runtime_profile_id=profile_id, model_id="nvidia/Test", runtime="vllm",
        device="spark", last_updated="2026-09-01T00:00:00Z",
        registered_at="2026-09-01T00:00:00Z", client_id="internal_2",
        endpoint="http://127.0.0.1:8001",
        health_url="http://127.0.0.1:8001/health",
        container_name=CONTAINER, start_script=f"{CONTAINER}_start.sh",
        stop_script="vllm_stop.sh", context_ui_max=32768,
        capabilities=CAPABILITIES, model_display_name="Test",
        warmup_timeout_sec=1, runtime_status="OFF",
    )
    if generatable_row:
        fields.update(generatable(served_model_name=profile_id))
    fields.update(over)
    store.add_instance(RuntimeInstance(**fields))
    return store


def _config():
    from Gepetto.config.models import RuntimeHealthDefaults, RuntimeTargetConfig

    config = MagicMock()
    config.runtime_target = RuntimeTargetConfig(
        endpoint="http://127.0.0.1:8000",
        health_defaults=RuntimeHealthDefaults(backoff_sec=(0,), timeout_sec=5),
    )
    config.runtimes.heavy.health_defaults.backoff_sec = [0]
    config.runtimes.heavy.health_defaults.timeout_sec = 5
    return config


def _manager(store, reader):
    m = RuntimeManager(
        config=_config(), agent_url="http://agent.invalid:8000",
        registry_store=store,
        lifecycle_store=RuntimeLifecycleStore(store),
        read_inventory=reader,
    )
    m._control_state = ControlState.CONTROLLED
    return m


class _Reader:
    """An injected inventory reader that counts how often it was asked."""

    def __init__(self, read):
        self._read = read
        self.calls = 0

    async def __call__(self, agent_url, timeout=None):
        self.calls += 1
        return self._read() if callable(self._read) else self._read


def _inventory(entries, *, complete=True) -> InventoryRead:
    return InventoryRead(
        status=InventoryStatus.REPORTED,
        inventory=ProfileInventory(
            profile_bundle_id="b" * 64,
            inventory_complete=complete,
            profiles=[
                {"profile_id": pid, "profile_revision": rev}
                for pid, rev in entries
            ],
        ),
    )


def _revision(store, profile_id=PROFILE) -> str:
    from Gepetto.EC.registry.launch_schema import profile_revision

    return profile_revision(store.get_instance(profile_id))


def _spy_phases(manager):
    """Replace the two side-effecting phases with recorders.

    `resolve` talks to the agent and `cleanup` can stop a running container,
    so "the gate refused before anything destructive" is only provable by
    showing neither was entered.
    """
    seen = {"resolve": 0, "cleanup": 0}

    async def resolve(profile, overrides):
        seen["resolve"] += 1
        return manager._ABORT

    async def cleanup(profile_id):
        seen["cleanup"] += 1
        return False

    manager._resolve_phase = resolve
    manager._pre_start_cleanup = cleanup
    return seen


# Every refusing state, as (id, reader factory, expected state, expected reason).
def _cases(store):
    rev = _revision(store)
    return {
        "stale": (
            _Reader(_inventory([(PROFILE, "sha256:" + "0" * 64)])),
            DeployState.STALE, DeployReason.REVISION_MISMATCH,
        ),
        "not-deployed": (
            _Reader(_inventory([])),
            DeployState.NOT_DEPLOYED, DeployReason.PROFILE_ABSENT_ON_DEVICE,
        ),
        "inventory-incomplete": (
            _Reader(_inventory([], complete=False)),
            DeployState.UNVERIFIED, DeployReason.AGENT_INVENTORY_INCOMPLETE,
        ),
        "revision-not-reported": (
            _Reader(_inventory([(PROFILE, None)])),
            DeployState.UNVERIFIED, DeployReason.REVISION_NOT_REPORTED,
        ),
        "agent-too-old": (
            _Reader(InventoryRead(status=InventoryStatus.AGENT_TOO_OLD)),
            DeployState.UNVERIFIED, DeployReason.AGENT_TOO_OLD,
        ),
        "agent-unreachable": (
            _Reader(InventoryRead(status=InventoryStatus.AGENT_UNREACHABLE)),
            DeployState.UNVERIFIED, DeployReason.AGENT_UNREACHABLE,
        ),
        "deployed": (
            _Reader(_inventory([(PROFILE, rev)])),
            DeployState.DEPLOYED, DeployReason.REVISION_MATCHES,
        ),
    }


REFUSING = [
    "stale", "not-deployed", "inventory-incomplete",
    "revision-not-reported", "agent-too-old", "agent-unreachable",
]


# =====================================================================
# The in-task gate
# =====================================================================

class TestTheInTaskGate:

    @pytest.mark.parametrize("case", REFUSING)
    async def test_every_non_deployed_state_is_refused(self, tmp_path, case):
        store = _store(tmp_path)
        reader, state, reason = _cases(store)[case]
        manager = _manager(store, reader)
        seen = _spy_phases(manager)

        result = await manager.load_profile(PROFILE)

        assert result["ok"] is False
        assert result["deploy"]["deploy_state"] == state.value
        assert result["deploy"]["deploy_reason"] == reason.value
        assert seen == {"resolve": 0, "cleanup": 0}, (
            "the gate let a refused start reach a side-effecting phase"
        )

    async def test_a_second_runtime_family_answers_with_its_own_verdict(
        self, tmp_path
    ):
        """F152-09 #4-6, and the reason PL declined to certify the old edge.

        Until AP-4 this manager imported `generator.vllm` and
        `generator.tensorrt` BY NAME to register them. The answer to "would
        this row generate?" was therefore a function of what the Router
        remembered to import, and a THIRD family would have read
        `UNSUPPORTED_RUNTIME` on a perfectly generatable row — a refusal
        indistinguishable from a family nobody supports.

        The Router now imports the generator PACKAGE and names no emitter, so
        every registered family is visible to it. A TensorRT row proves that
        from this side: it reaches a real deploy verdict, and the refusal it
        gets is about the DEVICE rather than about the Router not knowing what
        a `tensorrt` profile is.
        """
        from Gepetto.EC.registry.tests.test_generator_tensorrt import _qwen

        trt = "trt-qwen30b-moe-fp4"
        store = _store(tmp_path)
        store.add_instance(_qwen(
            client_id="internal_2",
            endpoint="http://127.0.0.1:8103",
            health_url="http://127.0.0.1:8103/health",
            start_script="trt_qwen30b_start.sh",
            stop_script="trt_stop.sh",
            capabilities=CAPABILITIES,
            model_display_name="Qwen3 30B",
            warmup_timeout_sec=1,
            runtime_status="OFF",
        ))
        manager = _manager(store, _Reader(_inventory([])))
        seen = _spy_phases(manager)

        result = await manager.load_profile(trt)

        assert result["deploy"]["deploy_state"] == DeployState.NOT_DEPLOYED.value
        assert (
            result["deploy"]["deploy_reason"]
            == DeployReason.PROFILE_ABSENT_ON_DEVICE.value
        )
        # The point of the case: NOT a generator refusal, and above all not
        # the one a half-registered emitter table produces.
        assert result["deploy"]["source_code"] != "UNSUPPORTED_RUNTIME"
        assert seen == {"resolve": 0, "cleanup": 0}

    async def test_a_deployed_profile_proceeds_past_the_gate(self, tmp_path):
        """The gate is a gate, not a wall: resolve IS reached, which is what
        makes every refusal above meaningful."""
        store = _store(tmp_path)
        reader, _, _ = _cases(store)["deployed"]
        manager = _manager(store, reader)
        seen = _spy_phases(manager)

        await manager.load_profile(PROFILE)

        assert seen["resolve"] == 1
        assert manager.get_last_deploy_refusal() is None

    async def test_a_stale_profile_never_reaches_resolve_or_cleanup(
        self, tmp_path
    ):
        """STALE is the case that MUST be caught here rather than left to
        `/resolve`: the agent would validate the Spec it is HOLDING, so resolve
        succeeds and the Router starts the old profile."""
        store = _store(tmp_path)
        reader, _, _ = _cases(store)["stale"]
        manager = _manager(store, reader)
        seen = _spy_phases(manager)

        result = await manager.load_profile(PROFILE)

        assert seen == {"resolve": 0, "cleanup": 0}
        assert result["deploy"]["deploy_state"] == DeployState.STALE.value

    async def test_a_refusal_is_published_and_typed(self, tmp_path):
        store = _store(tmp_path)
        reader, _, _ = _cases(store)["stale"]
        manager = _manager(store, reader)
        _spy_phases(manager)

        await manager.load_profile(PROFILE)
        verdict = manager.get_last_deploy_refusal()

        assert verdict.state is DeployState.STALE
        assert verdict.reason is DeployReason.REVISION_MISMATCH
        assert PROFILE in manager.get_status()["last_error"]

    async def test_a_refusal_is_not_an_error_state(self, tmp_path):
        """`_set_refusal`, never `_set_error`: nothing was attempted and the
        runtime the operator already has is untouched."""
        store = _store(tmp_path)
        reader, _, _ = _cases(store)["not-deployed"]
        manager = _manager(store, reader)
        _spy_phases(manager)
        before = manager.get_status()["state"]

        await manager.load_profile(PROFILE)

        assert manager.get_status()["state"] == before

    async def test_exactly_one_inventory_read_per_check(self, tmp_path):
        store = _store(tmp_path)
        reader, _, _ = _cases(store)["stale"]
        manager = _manager(store, reader)
        _spy_phases(manager)

        await manager.load_profile(PROFILE)

        assert reader.calls == 1

    async def test_a_row_that_cannot_generate_is_refused_before_the_device(
        self, tmp_path
    ):
        """NOT_GENERATABLE needs no device and asks for none."""
        store = _store(tmp_path, generatable_row=False)
        reader = _Reader(_inventory([]))
        manager = _manager(store, reader)
        seen = _spy_phases(manager)

        result = await manager.load_profile(PROFILE)

        assert result["deploy"]["deploy_state"] == DeployState.NOT_GENERATABLE.value
        assert result["deploy"]["field"], "the refusal names no field"
        assert reader.calls == 1  # the read happens before the derivation
        assert seen == {"resolve": 0, "cleanup": 0}

    async def test_an_unbound_row_is_refused_without_asking_a_device(
        self, tmp_path
    ):
        store = _store(tmp_path, client_id="")
        reader = _Reader(_inventory([]))
        manager = _manager(store, reader)
        _spy_phases(manager)

        result = await manager.load_profile(PROFILE)

        assert result["deploy"]["deploy_reason"] == DeployReason.CLIENT_UNBOUND.value
        assert reader.calls == 0


# =====================================================================
# The synchronous pre-flight on POST /load
# =====================================================================

async def _post_load(manager, profile_id=PROFILE):
    heavy_module.set_runtime_manager(manager)
    try:
        with pytest.raises(HTTPException) as excinfo:
            await heavy_module.load_profile(
                heavy_module.HeavyLoadRequest(profile_id=profile_id)
            )
        return excinfo.value
    finally:
        heavy_module.set_runtime_manager(None)


class TestThePreFlight:

    @pytest.mark.parametrize("case", REFUSING)
    async def test_every_non_deployed_state_is_a_409(self, tmp_path, case):
        store = _store(tmp_path)
        reader, state, reason = _cases(store)[case]
        manager = _manager(store, reader)

        exc = await _post_load(manager)

        assert exc.status_code == 409
        assert exc.detail["error"] == "deploy_state_refused"
        assert exc.detail["deploy_state"] == state.value
        assert exc.detail["deploy_reason"] == reason.value
        assert exc.detail["profile_id"] == PROFILE

    async def test_the_refusal_schedules_nothing(self, tmp_path):
        """Placed before `try_begin_load`, so a refused request leaves no task
        behind and no operation claimed."""
        store = _store(tmp_path)
        reader, _, _ = _cases(store)["stale"]
        manager = _manager(store, reader)

        before = len(asyncio.all_tasks())
        await _post_load(manager)

        assert len(asyncio.all_tasks()) == before
        assert manager.is_operation_in_progress() is False

    async def test_the_reason_is_readable_without_parsing_text(self, tmp_path):
        store = _store(tmp_path)
        reader, _, _ = _cases(store)["stale"]
        exc = await _post_load(_manager(store, reader))

        assert set(exc.detail) == {
            "error", "profile_id", "message",
            "deploy_state", "deploy_reason", "source_code", "field",
        }
        assert exc.detail["deploy_state"] == "STALE"

    async def test_the_two_paths_say_the_same_thing(self, tmp_path):
        """A client written against the 409 works against the task result."""
        store = _store(tmp_path)
        reader, _, _ = _cases(store)["stale"]

        exc = await _post_load(_manager(store, reader))

        manager = _manager(store, _cases(store)["stale"][0])
        _spy_phases(manager)
        result = await manager.load_profile(PROFILE)

        for key in ("deploy_state", "deploy_reason", "source_code", "field"):
            assert exc.detail[key] == result["deploy"][key]
        assert exc.detail["message"] == result["reason"]

    async def test_a_deployed_profile_reaches_202(self, tmp_path):
        store = _store(tmp_path)
        reader, _, _ = _cases(store)["deployed"]
        manager = _manager(store, reader)
        manager.load_profile = AsyncMock(return_value={"ok": True, "reason": None})

        heavy_module.set_runtime_manager(manager)
        try:
            response = await heavy_module.load_profile(
                heavy_module.HeavyLoadRequest(profile_id=PROFILE)
            )
            assert response.ok is True
        finally:
            heavy_module.set_runtime_manager(None)

    async def test_an_unknown_profile_keeps_its_400(self, tmp_path):
        """MUST 5: unchanged. `start_refusal` raises ValueError first and the
        deploy check is never consulted."""
        store = _store(tmp_path)
        reader, _, _ = _cases(store)["deployed"]
        manager = _manager(store, reader)

        exc = await _post_load(manager, profile_id="no-such-profile")

        assert exc.status_code == 400
        assert isinstance(exc.detail, str)
        assert reader.calls == 0

    async def test_an_unprojectable_profile_keeps_its_400(self, tmp_path):
        """A row the Router cannot project is not in the live profile list, so
        `start_refusal` raises exactly as it did before this WO."""
        store = _store(tmp_path, context_ui_max=None)
        reader, _, _ = _cases(store)["deployed"]

        exc = await _post_load(_manager(store, reader))

        assert exc.status_code == 400
        assert isinstance(exc.detail, str)


class TestBothChecksAreNeeded:

    async def test_a_state_that_flips_after_the_preflight_is_caught_in_the_task(
        self, tmp_path
    ):
        """The device is shared: a deploy can land between the request and the
        task. The pre-flight permits, the task re-asks and refuses, and nothing
        destructive ran — which is why the in-task gate stays even though the
        pre-flight exists."""
        store = _store(tmp_path)
        rev = _revision(store)
        answers = [
            _inventory([(PROFILE, rev)]),                       # pre-flight
            _inventory([(PROFILE, "sha256:" + "0" * 64)]),      # the task
        ]
        reader = _Reader(lambda: answers.pop(0) if answers else answers)
        manager = _manager(store, reader)
        seen = _spy_phases(manager)

        assert await manager.deploy_refusal(PROFILE) is None   # permits

        result = await manager.load_profile(PROFILE)

        assert result["ok"] is False
        assert result["deploy"]["deploy_state"] == DeployState.STALE.value
        assert seen == {"resolve": 0, "cleanup": 0}
        assert reader.calls == 2, "the task reused the pre-flight's answer"


class TestNothingExistingChanged:

    async def test_the_older_refusal_details_are_still_plain_strings(
        self, tmp_path
    ):
        """Byte-identical. A caller written against the three refusals that
        predate this WO must not have to change because a fourth arrived."""
        store = _store(tmp_path)
        reader, _, _ = _cases(store)["deployed"]
        manager = _manager(store, reader)
        manager._control_state = ControlState.UNRESOLVED

        exc = await _post_load(manager)

        assert exc.status_code == 409
        assert isinstance(exc.detail, str)
        assert "refresh before starting a runtime" in exc.detail

    def test_start_refusal_performs_no_io(self):
        """MUST 3: it is documented as the cheap pre-flight, and it stays one.
        Nothing it calls may await, read a device or open a store."""
        source = (
            Path(__file__).resolve().parents[1] / "core" / "runtime_manager.py"
        ).read_text(encoding="utf-8")
        tree = ast.parse(source)
        node = next(
            n for n in ast.walk(tree)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
            and n.name == "start_refusal"
        )

        assert isinstance(node, ast.FunctionDef), (
            "start_refusal became a coroutine; it is the synchronous cheap "
            "pre-flight and an await in it is I/O on a path that must not do any"
        )
        assert not [n for n in ast.walk(node) if isinstance(n, ast.Await)]
        forbidden = {"deploy_refusal", "deploy_verdict", "_read_inventory",
                     "read_profile_inventory", "agent_get"}
        called = {
            n.func.attr for n in ast.walk(node)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
        } | {
            n.func.id for n in ast.walk(node)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
        }
        assert not (called & forbidden), called & forbidden

    def test_the_gate_runs_before_resolve_and_cleanup_in_source_order(self):
        """Order is the guarantee, and a reordering would still pass every
        behavioural test above if the gate merely refused later."""
        source = (
            Path(__file__).resolve().parents[1] / "core" / "runtime_manager.py"
        ).read_text(encoding="utf-8")
        tree = ast.parse(source)
        node = next(
            n for n in ast.walk(tree)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
            and n.name == "load_profile"
        )
        order = [
            n.func.attr for n in ast.walk(node)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and n.func.attr in ("_deploy_gate", "_resolve_phase",
                                "_pre_start_cleanup")
        ]
        assert order[0] == "_deploy_gate", order
        assert "_resolve_phase" in order and "_pre_start_cleanup" in order
