"""Read-only Runtime Profile API contract tests.

Nothing here opens a socket. Every manager this module builds is given an
injected inventory reader, and since BL-152 AP-4 that is not optional: the
listing route derives deploy state, so a manager without the seam would have
`GET /api/profiles` dial whatever `agent_url` names — which in this
repository's own config is `spark-509a`.
`test_deploy_gate.TestTheDeviceReadingPathsCannotReachTheNetwork` makes that a
property of the package rather than a habit of this module.
"""

from __future__ import annotations

import json
from typing import List
from unittest.mock import MagicMock

import httpx2
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from Gepetto.EC.registry.launch_schema import profile_revision
from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.router.api import profiles as profiles_module
from Gepetto.EC.router.core._inventory import (
    DEFAULT_INVENTORY_TIMEOUT,
    InventoryRead,
    InventoryStatus,
    ProfileInventory,
    read_profile_inventory,
)
from Gepetto.EC.router.core.deploy_state import DeployReason, DeployState
from Gepetto.EC.router.core.runtime_manager import RuntimeManager

from ._inventory_seam import generatable

AGENT = "http://agent.invalid:8000"
CAPABILITIES = json.dumps({
    "openai_chat": True, "openai_models": True,
    "tools": False, "json_mode": False,
})


class _FakeStore:
    def __init__(self, instances: List[RuntimeInstance]) -> None:
        self._instances = instances

    def list_instances(self) -> List[RuntimeInstance]:
        return list(self._instances)


def _make_instance(**overrides) -> RuntimeInstance:
    """A row that is both generatable and projectable unless a case says not.

    The emitter columns come from the shared seam so this module cannot drift
    into its own idea of what a complete row is; the projection columns
    (`container_name`, the scripts, `context_ui_max`) are here because the
    Router refuses to invent them.
    """
    values = {
        "runtime_profile_id": "vllm-qwen3-8b-fp4",
        "model_id": "qwen3-8b",
        "runtime": "vllm",
        "device": "spark",
        "last_updated": "2026-05-03T12:14:08+00:00",
        "registered_at": "2026-05-01T09:00:00+00:00",
        "client_id": "internal_2",
        "model_display_name": "Qwen3 8B",
        "worker_capable": True,
        "runtime_status": "RUNNING",
        "runtime_status_since": "2026-05-03T12:14:08+00:00",
        "endpoint": "http://127.0.0.1:8001",
        "health_url": "http://127.0.0.1:8001/health",
        "container_name": "vllm_qwen3",
        # The emitter derives the start name from the container, and a row
        # that disagrees is NOT_GENERATABLE (F152-14).
        "start_script": "vllm_qwen3_start.sh",
        "stop_script": "vllm_stop.sh",
        "context_ui_max": 32768,
        "capabilities": CAPABILITIES,
        "warmup_timeout_sec": 1,
        # The read-only operator ceiling this API is partly about. Pinned to
        # 0.85 rather than the seam's 0.95 because the projection assertions
        # below name it.
        **generatable(kv_cache_budget_ui_max=0.85),
    }
    values.update(overrides)
    values.setdefault("served_model_name", values["runtime_profile_id"])
    return RuntimeInstance(**values)


def _config():
    from Gepetto.config.models import RuntimeHealthDefaults, RuntimeTargetConfig

    config = MagicMock()
    config.runtime_target = RuntimeTargetConfig(
        endpoint="http://127.0.0.1:8000",
        health_defaults=RuntimeHealthDefaults(backoff_sec=(0,), timeout_sec=5),
    )
    return config


def _manager(store, reader):
    return RuntimeManager(
        config=_config(),
        agent_url=AGENT,
        registry_store=store,
        read_inventory=reader,
    )


# --- injected devices ------------------------------------------------------


class _CountingReader:
    """Answers from memory and records every agent URL it was asked for."""

    def __init__(self, read):
        self._read = read
        self.agents: list[str] = []
        self.timeouts: list[float] = []

    async def __call__(self, agent_url, timeout=None):
        self.agents.append(agent_url)
        self.timeouts.append(timeout)
        return self._read


def _reported(*entries, complete=True) -> InventoryRead:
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


def _timing_out_reader():
    """The REAL reader, driven against a transport that times out.

    Deliberately not a stub answering `AGENT_UNREACHABLE` directly: the claim
    under test is that a device which does not answer inside the budget still
    lets the listing return, and that claim runs through
    `read_profile_inventory`'s own timeout handling. The transport is
    injected, so nothing leaves this process.
    """
    seen: list[float] = []

    async def transport(agent_url, path, timeout=None):
        seen.append(timeout)
        raise httpx2.TimeoutException("simulated: the device did not answer")

    async def reader(agent_url, timeout=None):
        return await read_profile_inventory(
            agent_url, timeout=timeout, transport=transport
        )

    reader.budgets = seen
    return reader


def _make_app() -> FastAPI:
    app = FastAPI()
    app.include_router(profiles_module.router)
    return app


def _wire(instances, reader=None):
    """Install the store and a manager reading the SAME rows. Returns both."""
    store = _FakeStore(instances)
    if reader is None:
        reader = _CountingReader(_reported())
    manager = _manager(store, reader)
    profiles_module.set_registry_store(store)
    profiles_module.set_runtime_manager(manager)
    return store, manager


def _get(path: str = "/api/profiles"):
    return TestClient(_make_app()).get(path)


def _rows(response) -> dict:
    return {row["profile_id"]: row for row in response.json()}


@pytest.fixture(autouse=True)
def _reset_module_di():
    profiles_module.set_registry_store(None)
    profiles_module.set_runtime_manager(None)
    yield
    profiles_module.set_registry_store(None)
    profiles_module.set_runtime_manager(None)


# =====================================================================
# The projection this route has always served
# =====================================================================

def test_get_projects_only_productive_profile_and_status_facts():
    inst = _make_instance()
    _wire([inst], _CountingReader(
        _reported((inst.runtime_profile_id, profile_revision(inst)))
    ))
    response = _get()
    assert response.status_code == 200
    assert response.json() == [{
        "profile_id": "vllm-qwen3-8b-fp4",
        "client_id": "internal_2",
        "runtime": "vllm",
        "model_id": "qwen3-8b",
        "model_display_name": "Qwen3 8B",
        "worker_capable": True,
        "kv_cache_budget_ui_max": 0.85,
        "runtime_status": "RUNNING",
        "runtime_status_since": "2026-05-03T12:14:08+00:00",
        "deploy_state": "DEPLOYED",
        "deploy_reason": {
            "code": "REVISION_MATCHES",
            "source_code": None,
            "field": None,
        },
    }]


def test_only_read_only_ceiling_survives_legacy_registry_ui_values():
    """The wire carries the operator ceiling and no slider state.

    Three of the four names below are no longer columns — migration 012
    dropped them — so the row cannot carry them in. They stay in the
    assertion as WIRE names: this endpoint has never published them, and a
    future mapper that revived one under its old name would be reintroducing
    the contract the drop closed. `worker_context_ui_value` is still a
    column, is set here, and still must not surface.
    """
    instance = _make_instance(
        kv_cache_dtype_allowed="not-json",
        worker_context_ui_value=8192,
    )
    _wire([instance])
    response = _get()
    assert response.status_code == 200
    assert len(response.json()) == 1
    retired = {
        "max_context_ui_value", "kv_cache_budget_ui_value",
        "kv_cache_dtype_ui_value", "worker_context_ui_value",
    }
    assert retired.isdisjoint(response.json()[0])
    assert response.json()[0]["kv_cache_budget_ui_max"] == 0.85


def test_get_excludes_ollama_profiles():
    _wire([
        _make_instance(runtime_profile_id="vllm-a"),
        _make_instance(runtime_profile_id="ollama-a", runtime="ollama"),
        _make_instance(runtime_profile_id="trt-a", runtime="tensorrt"),
    ])
    response = _get()
    assert response.status_code == 200
    assert {row["profile_id"] for row in response.json()} == {"vllm-a", "trt-a"}


def test_put_profile_contract_is_retired():
    _wire([_make_instance()])
    response = TestClient(_make_app()).put(
        "/api/profiles/vllm-qwen3-8b-fp4",
        json={"kv_cache_budget_ui_max": 0.5},
    )
    assert response.status_code == 404


def test_get_requires_registry_store():
    response = _get()
    assert response.status_code == 503
    assert "RegistryStore not initialized" in response.json()["detail"]


def test_get_requires_a_runtime_manager_to_derive_with():
    """The deploy axis is not optional decoration.

    A listing served without a manager would answer `null` for every row,
    which is the same shape an always-on runtime produces — so a missing
    manager would be indistinguishable from a Registry that simply has no
    deploy axis. It refuses instead.
    """
    profiles_module.set_registry_store(_FakeStore([_make_instance()]))
    response = _get()
    assert response.status_code == 503
    assert "RuntimeManager not initialized" in response.json()["detail"]


# =====================================================================
# BL-152 AP-4: the deploy axis on the wire
# =====================================================================

class TestStateAndReasonOnTheWire:
    """Every `DeployState` reaches the response body with its reason.

    The derivation itself is `test_deploy_state.py`'s subject. What is proved
    here is the WIRE: that each verdict survives the factory, the DTO's closed
    enums and FastAPI's serialisation, and arrives as the pair the UI keys its
    next operator action on.
    """

    PID = "vllm-qwen3-8b-fp4"

    def _one(self, *, reader, **row):
        inst = _make_instance(**row)
        _wire([inst], reader(inst))
        response = _get()
        assert response.status_code == 200
        body = response.json()
        assert len(body) == 1
        return body[0]

    def test_deployed(self):
        row = self._one(
            reader=lambda i: _CountingReader(
                _reported((i.runtime_profile_id, profile_revision(i)))
            )
        )
        assert row["deploy_state"] == DeployState.DEPLOYED.value
        assert row["deploy_reason"]["code"] == DeployReason.REVISION_MATCHES.value

    def test_stale(self):
        row = self._one(
            reader=lambda i: _CountingReader(
                _reported((i.runtime_profile_id, "a" * 64))
            )
        )
        assert row["deploy_state"] == DeployState.STALE.value
        assert row["deploy_reason"]["code"] == DeployReason.REVISION_MISMATCH.value

    def test_not_deployed(self):
        row = self._one(reader=lambda i: _CountingReader(_reported()))
        assert row["deploy_state"] == DeployState.NOT_DEPLOYED.value
        assert (
            row["deploy_reason"]["code"]
            == DeployReason.PROFILE_ABSENT_ON_DEVICE.value
        )

    def test_unverified_when_the_inventory_is_incomplete(self):
        row = self._one(
            reader=lambda i: _CountingReader(_reported(complete=False))
        )
        assert row["deploy_state"] == DeployState.UNVERIFIED.value
        assert (
            row["deploy_reason"]["code"]
            == DeployReason.AGENT_INVENTORY_INCOMPLETE.value
        )

    def test_unverified_when_the_agent_is_too_old(self):
        row = self._one(
            reader=lambda i: _CountingReader(
                InventoryRead(status=InventoryStatus.AGENT_TOO_OLD)
            )
        )
        assert row["deploy_state"] == DeployState.UNVERIFIED.value
        assert row["deploy_reason"]["code"] == DeployReason.AGENT_TOO_OLD.value

    def test_unverified_when_the_revision_is_not_reported(self):
        row = self._one(
            reader=lambda i: _CountingReader(
                _reported((i.runtime_profile_id, None))
            )
        )
        assert row["deploy_state"] == DeployState.UNVERIFIED.value
        assert (
            row["deploy_reason"]["code"]
            == DeployReason.REVISION_NOT_REPORTED.value
        )

    def test_unverified_when_the_row_names_no_client(self):
        """And no read is issued for it: there is no device to ask."""
        inst = _make_instance(client_id="")
        reader = _CountingReader(_reported())
        _wire([inst], reader)
        row = _rows(_get())[self.PID]
        assert row["deploy_state"] == DeployState.UNVERIFIED.value
        assert row["deploy_reason"]["code"] == DeployReason.CLIENT_UNBOUND.value
        assert reader.agents == []

    def test_not_generatable_names_the_field_and_the_producing_code(self):
        """AC4, read off the response body.

        The row is still LISTED — it keeps its identity, its display name and
        its lifecycle status — and it carries the column that has to be filled
        in. A listing built from the manager's PROJECTION would have dropped
        it, and the operator would be looking for a profile that is not there.
        """
        row = self._one(
            reader=lambda i: _CountingReader(_reported()), dtype=None,
        )
        assert row["profile_id"] == self.PID
        assert row["model_display_name"] == "Qwen3 8B"
        assert row["runtime_status"] == "RUNNING"
        assert row["deploy_state"] == DeployState.NOT_GENERATABLE.value
        assert row["deploy_reason"] == {
            "code": DeployReason.REGISTRY_ROW_NOT_GENERATABLE.value,
            "source_code": "REQUIRED_FIELD_NULL",
            "field": "dtype",
        }

    def test_not_generatable_names_a_stale_start_script(self):
        """F152-14 through the same route, because this is the case AC4 was
        silently missing: every emitter-required column is filled, so the row
        WOULD have been generated, deployed and shown DEPLOYED — and the
        Router would then have refused the start, with nothing in the listing
        having said so. The listing now names the column and the expected
        name is in the operator's reach through the same refusal.
        """
        row = self._one(
            reader=lambda i: _CountingReader(_reported()),
            start_script="vllm_renamed_start.sh",
        )
        assert row["profile_id"] == self.PID
        assert row["deploy_state"] == DeployState.NOT_GENERATABLE.value
        assert row["deploy_reason"] == {
            "code": DeployReason.REGISTRY_ROW_NOT_GENERATABLE.value,
            "source_code": "SCRIPT_NAME_MISMATCH",
            "field": "start_script",
        }

    def test_not_generatable_when_the_row_generates_but_will_not_project(self):
        """The other half of AC4: unprojectable is also NOT_GENERATABLE.

        `capabilities` is a column the emitter never reads and the Router
        cannot project without — so this row passes `check_generatable` and
        still cannot become a `ProfileConfig`. It stays listed, carrying the
        PROJECTION's own error code beside the reason, which is the half of
        AC4 a generator refusal would otherwise hide.
        """
        row = self._one(
            reader=lambda i: _CountingReader(_reported()),
            capabilities="not-json",
        )
        assert row["profile_id"] == self.PID
        assert row["deploy_state"] == DeployState.NOT_GENERATABLE.value
        assert (
            row["deploy_reason"]["code"]
            == DeployReason.PROFILE_NOT_PROJECTABLE.value
        )
        assert row["deploy_reason"]["field"] == "capabilities"
        assert (
            row["deploy_reason"]["source_code"]
            == "REGISTRY_PROFILE_PROJECTION_ERROR"
        )

    def test_every_state_reachable_from_this_route_was_covered(self):
        """Non-vacuity: the matrix above names all five states, so a sixth
        state added to the enum fails here rather than going unrendered."""
        covered = {
            DeployState.DEPLOYED, DeployState.STALE, DeployState.NOT_DEPLOYED,
            DeployState.UNVERIFIED, DeployState.NOT_GENERATABLE,
        }
        assert covered == set(DeployState)


class TestOneBoundedReadPerRequest:

    def test_many_profiles_on_one_device_cost_exactly_one_read(self):
        """D3's whole point: the listing asks the DEVICE once, not the row.

        Asking per row would turn a six-profile listing into six round trips
        against a machine that answered the entire question the first time.
        """
        rows = [
            _make_instance(runtime_profile_id=f"vllm-{n}") for n in range(6)
        ]
        reader = _CountingReader(_reported())
        _wire(rows, reader)

        response = _get()
        assert response.status_code == 200
        assert len(response.json()) == 6
        assert reader.agents == [AGENT]

    def test_each_request_reads_again(self):
        """Nothing is cached: a deploy state is a statement about a device at
        an instant, and a listing that reused the last one would be reporting
        an earlier instant as the current one."""
        reader = _CountingReader(_reported())
        _wire([_make_instance()], reader)

        _get()
        _get()
        assert reader.agents == [AGENT, AGENT]

    def test_the_read_carries_the_declared_budget(self):
        reader = _CountingReader(_reported())
        _wire([_make_instance()], reader)

        _get()
        assert reader.timeouts == [DEFAULT_INVENTORY_TIMEOUT]
        assert DEFAULT_INVENTORY_TIMEOUT == 3.0


class TestTheListingAnswersWhenTheDeviceDoesNot:

    def test_a_timeout_yields_unverified_and_a_200(self):
        """AC9. The budget is a ceiling on the ANSWER, not a condition for
        one: an agent that does not reply in time costs the operator the
        deploy axis for that device, never the listing."""
        reader = _timing_out_reader()
        _wire([
            _make_instance(runtime_profile_id="vllm-a"),
            _make_instance(runtime_profile_id="vllm-b"),
        ], reader)

        response = _get()
        assert response.status_code == 200
        rows = _rows(response)
        assert set(rows) == {"vllm-a", "vllm-b"}
        for row in rows.values():
            assert row["deploy_state"] == DeployState.UNVERIFIED.value
            assert (
                row["deploy_reason"]["code"]
                == DeployReason.AGENT_UNREACHABLE.value
            )
        # One read, and it was bounded by the declared budget.
        assert reader.budgets == [DEFAULT_INVENTORY_TIMEOUT]

    def test_the_lifecycle_axis_is_unaffected_by_a_silent_device(self):
        """Two axes, separately sourced: `runtime_status` comes from the
        Registry row and says nothing about the device's inventory."""
        _wire([_make_instance(runtime_status="RUNNING")], _timing_out_reader())
        row = _get().json()[0]
        assert row["runtime_status"] == "RUNNING"
        assert row["deploy_state"] == DeployState.UNVERIFIED.value


class TestTheTwoProfileListsStaySeparate:
    """The property AP-3B-2a's retired substring fence was protecting.

    That fence asserted `"deploy_state" not in api/profiles.py`, which WO-4a
    necessarily breaks. What it was really defending is pinned here instead,
    positively and from the response body: this route lists RAW Registry rows,
    and the derivation is a lookup beside them rather than a filter over them.
    """

    def test_a_row_the_manager_refuses_to_project_is_still_listed(self):
        good = _make_instance(runtime_profile_id="vllm-good")
        bad = _make_instance(
            runtime_profile_id="vllm-bad", capabilities="not-json",
        )
        store, manager = _wire([good, bad], _CountingReader(_reported()))

        # The manager's projection drops the bad row — that is its job.
        assert [p.id for p in manager.get_profiles()] == ["vllm-good"]
        # The listing does not.
        assert set(_rows(_get())) == {"vllm-good", "vllm-bad"}

    def test_a_row_no_verdict_covers_answers_null_on_both_fields(self):
        """`null` is "no deploy axis here", never "unknown" — UNVERIFIED is
        how not-knowing is said. It happens when the derivation did not see
        the row: an always-on runtime, or a row that left the Registry between
        the listing read and the derivation read.
        """
        listed = _make_instance(runtime_profile_id="vllm-listed")

        class _VanishingStore(_FakeStore):
            """Lists one row to the route and none to the derivation."""

            def __init__(self, instances):
                super().__init__(instances)
                self._served = False

            def list_instances(self):
                if self._served:
                    return []
                self._served = True
                return list(self._instances)

        store = _VanishingStore([listed])
        profiles_module.set_registry_store(store)
        profiles_module.set_runtime_manager(
            _manager(store, _CountingReader(_reported()))
        )

        row = _get().json()[0]
        assert row["profile_id"] == "vllm-listed"
        assert row["deploy_state"] is None
        assert row["deploy_reason"] is None
