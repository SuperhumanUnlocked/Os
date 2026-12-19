"""Read-only Runtime Profile API contract tests.

Nothing here opens a socket. Every manager this module builds is given an
injected inventory reader, and since BL-152 AP-4 that is not optional: the
listing route derives deploy state, so a manager without the seam would have
`GET /api/profiles` dial whatever `agent_url` names — which in this
repository's own config is `spark-509a`.
`test_deploy_gate.TestTheDeviceReadingPathsCannotReachTheNetwork` makes that a
property of the package rather than a habit of this module.

Tests marked `tier_b` protect shape/format only; T1/T2 plans deselect them, so they run only at T3 or in a manual run.
"""

from __future__ import annotations

import json
from typing import List
from unittest.mock import MagicMock

import httpx2
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from os_organism.EC.registry.launch_schema import profile_revision
from os_organism.EC.registry.models import RuntimeInstance
from os_organism.EC.router.api import profiles as profiles_module
from os_organism.EC.router.core._inventory import (
    DEFAULT_INVENTORY_TIMEOUT,
    InventoryRead,
    InventoryStatus,
    ProfileInventory,
    read_profile_inventory,
)
from os_organism.EC.router.core.deploy_state import DeployReason, DeployState
from os_organism.EC.router.core.runtime_manager import RuntimeManager

from ._inventory_seam import generatable

pytestmark = [
    pytest.mark.tier_b,
    pytest.mark.os_organism_proof("ec_registry.instance_lifecycle_authority.wiring.router"),
]

AGENT = "http://agent.invalid:8000"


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
        # `container_image` also comes from the shared
        # seam below (the emitter requires it); it is pinned here for the same
        # reason the ceiling is — the projection assertions name both.
        "runtime_version": "0.11.0",
        "worker_capable": True,
        "runtime_status": "RUNNING",
        "runtime_status_since": "2026-05-03T12:14:08+00:00",
        "endpoint": "http://127.0.0.1:8001",
        "health_url": "http://127.0.0.1:8001/health",
        "container_name": "vllm_qwen3",
        # The emitter derives the start name from the container, and a row
        # that disagrees is NOT_GENERATABLE.
        "start_script": "vllm_qwen3_start.sh",
        "stop_script": "vllm_stop.sh",
        "context_ui_max": 32768,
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
    from os_organism.config.models import RuntimeHealthDefaults, RuntimeTargetConfig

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
        "container_image": "nvcr.io/nvidia/vllm:26.07-py3",
        "runtime_version": "0.11.0",
        "runtime_release": "vLLM 26.07-py3",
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
# The deploy axis on the wire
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

    @pytest.mark.parametrize(
        ("reader", "state", "reason"),
        [
            (lambda i: _CountingReader(
                _reported((i.runtime_profile_id, profile_revision(i)))),
             DeployState.DEPLOYED, DeployReason.REVISION_MATCHES),
            (lambda i: _CountingReader(
                _reported((i.runtime_profile_id, "a" * 64))),
             DeployState.STALE, DeployReason.REVISION_MISMATCH),
            (lambda i: _CountingReader(_reported()),
             DeployState.NOT_DEPLOYED, DeployReason.PROFILE_ABSENT_ON_DEVICE),
            (lambda i: _CountingReader(_reported(complete=False)),
             DeployState.UNVERIFIED, DeployReason.AGENT_INVENTORY_INCOMPLETE),
            (lambda i: _CountingReader(
                InventoryRead(status=InventoryStatus.AGENT_TOO_OLD)),
             DeployState.UNVERIFIED, DeployReason.AGENT_TOO_OLD),
            (lambda i: _CountingReader(
                _reported((i.runtime_profile_id, None))),
             DeployState.UNVERIFIED, DeployReason.REVISION_NOT_REPORTED),
        ],
        ids=[
            "deployed",
            "stale",
            "not_deployed",
            "unverified_when_the_inventory_is_incomplete",
            "unverified_when_the_agent_is_too_old",
            "unverified_when_the_revision_is_not_reported",
        ],
    )
    def test_deployed(self, reader, state, reason):
        row = self._one(reader=reader)
        assert row["deploy_state"] == state.value
        assert row["deploy_reason"]["code"] == reason.value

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

        A `context_ui_max` of 0 is present, so the emitter's required-field
        check passes and `check_generatable` agrees, but the Router refuses to
        project a context ceiling below 1 -- so this row still cannot become a
        `ProfileConfig`. It stays listed, carrying the PROJECTION's own error
        code beside the reason, which is the half of AC4 a generator refusal
        would otherwise hide. (Until BL-157 AP-3B this used a malformed
        `capabilities` value; that column is no longer projected, F152-15.)
        """
        row = self._one(
            reader=lambda i: _CountingReader(_reported()),
            context_ui_max=0,
        )
        assert row["profile_id"] == self.PID
        assert row["deploy_state"] == DeployState.NOT_GENERATABLE.value
        assert (
            row["deploy_reason"]["code"]
            == DeployReason.PROFILE_NOT_PROJECTABLE.value
        )
        assert row["deploy_reason"]["field"] == "context_ui_max"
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
            runtime_profile_id="vllm-bad", context_ui_max=0,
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


# =====================================================================
# The row that was NEVER completed
# =====================================================================

def _staged_row(profile_id="vllm-f152-10-probe", **overrides):
    """A row shaped EXACTLY as `registry.cli.cmd_add_instance` writes it.

    Constructed positionally rather than through `_make_instance`, and that is
    the whole point: every fixture in this module starts from a COMPLETE row
    and removes one column, so none of them ever produced the shape an
    operator actually creates. `add-instance` writes six identity columns, a
    client and its provenance markers — and cannot set `kv_cache_budget_ui_max`
    at all, because the subparser has no flag for it.
    """
    values = {
        "runtime_profile_id": profile_id,
        "model_id": "probe/model",
        "runtime": "vllm",
        "device": "spark",
        "last_updated": "2026-09-21T14:00:00+00:00",
        "registered_at": "2026-09-21T14:00:00+00:00",
        "client_id": "internal_2",
        "created_via": "admin_bootstrap",
    }
    values.update(overrides)
    return RuntimeInstance(**values)


class TestANeverCompletedRowStaysListed:
    """AC4 against the shape that actually reaches it.

    Before AP-7 a single such row raised `ValidationError` inside the mapper —
    `kv_cache_budget_ui_max` was a required `float` against a nullable column —
    and the exception escaped the handler, so `GET /api/profiles` answered
    **500 for the whole listing**. The row did not "vanish from the listing";
    the listing vanished. The UI kept its previous lane standing (its reload is
    soft-guarded), which is why it read as a missing row.
    """

    STAGED = "vllm-f152-10-probe"
    REAL = "vllm-qwen3-8b-fp4"

    def _listing(self):
        real = _make_instance()
        _wire(
            [real, _staged_row()],
            _CountingReader(
                _reported((real.runtime_profile_id, profile_revision(real)))
            ),
        )
        return _get()

    def test_the_listing_still_answers_200(self):
        assert self._listing().status_code == 200

    def test_the_staged_row_is_listed(self):
        assert self.STAGED in _rows(self._listing())

    def test_it_carries_not_generatable_and_names_a_column(self):
        row = _rows(self._listing())[self.STAGED]
        assert row["deploy_state"] == DeployState.NOT_GENERATABLE.value
        assert row["deploy_reason"]["code"] == (
            DeployReason.REGISTRY_ROW_NOT_GENERATABLE.value
        )
        assert row["deploy_reason"]["source_code"] == "REQUIRED_FIELD_NULL"
        # The emitter's own first missing field, not a name this layer chose.
        assert row["deploy_reason"]["field"] == "kv_cache_budget_default"

    def test_its_empty_columns_are_null_not_invented(self):
        row = _rows(self._listing())[self.STAGED]
        assert row["kv_cache_budget_ui_max"] is None
        assert row["container_image"] is None
        assert row["runtime_version"] is None
        assert row["model_display_name"] is None

    def test_the_complete_row_beside_it_is_untouched(self):
        """The blast radius is the point: one incomplete row must cost the
        operator that row and nothing else."""
        row = _rows(self._listing())[self.REAL]
        assert row["deploy_state"] == DeployState.DEPLOYED.value
        assert row["deploy_reason"]["code"] == DeployReason.REVISION_MATCHES.value
        assert row["kv_cache_budget_ui_max"] == 0.85
        assert row["container_image"] == "nvcr.io/nvidia/vllm:26.07-py3"
        assert row["runtime_version"] == "0.11.0"

    def test_many_staged_rows_do_not_compound(self):
        """Five of them, and the listing is still a listing."""
        real = _make_instance()
        _wire(
            [real] + [_staged_row(f"vllm-staged-{i}") for i in range(5)],
            _CountingReader(
                _reported((real.runtime_profile_id, profile_revision(real)))
            ),
        )
        response = _get()
        assert response.status_code == 200
        assert len(response.json()) == 6
        assert all(
            row["deploy_state"] == DeployState.NOT_GENERATABLE.value
            for row in response.json()
            if row["profile_id"] != real.runtime_profile_id
        )


# =====================================================================
# The Registry-only change token
# =====================================================================

class _ExplodingManager:
    """Any use at all is a failure.

    The claim under test is not "the token is cheap" but "the token asks no
    device", and a manager that merely counted calls would still let a future
    edit reach one. Nothing about this object can be used without raising.
    """

    def __getattr__(self, name):
        raise AssertionError(
            f"the token route consulted the RuntimeManager ({name!r}); it must "
            "answer from the Registry alone"
        )


def _token(instances, *, manager=None):
    store = _FakeStore(instances)
    profiles_module.set_registry_store(store)
    profiles_module.set_runtime_manager(
        _ExplodingManager() if manager is None else manager
    )
    return store, TestClient(_make_app()).get("/api/profiles/token")


class TestProfilesToken:

    def test_it_answers_without_a_runtime_manager_at_all(self):
        """503 is reserved for a missing Registry; a missing manager is not an
        error here, because there is no deploy axis in this answer."""
        profiles_module.set_registry_store(_FakeStore([_make_instance()]))
        profiles_module.set_runtime_manager(None)
        response = TestClient(_make_app()).get("/api/profiles/token")
        assert response.status_code == 200
        assert response.json()["token"]

    def test_it_never_touches_the_manager(self):
        _, response = _token([_make_instance()])
        assert response.status_code == 200

    def test_it_never_opens_a_socket(self):
        """The reader is the seam every device read in this package goes
        through. It is handed to a real manager here and must stay untouched:
        `_ExplodingManager` proves the route does not ask, this proves nothing
        else asked on its behalf."""
        store = _FakeStore([_make_instance()])
        reader = _CountingReader(_reported())
        profiles_module.set_registry_store(store)
        profiles_module.set_runtime_manager(_manager(store, reader))
        response = TestClient(_make_app()).get("/api/profiles/token")
        assert response.status_code == 200
        assert reader.agents == []

    def test_it_reports_the_row_count_it_digested(self):
        _, response = _token([
            _make_instance(runtime_profile_id=f"vllm-{i}") for i in range(7)
        ])
        assert response.json()["profile_count"] == 7

    def test_it_requires_a_registry_store(self):
        """An empty-set digest is a real value, and serving it for a Registry
        this Router cannot read would say "seven rows became zero"."""
        response = TestClient(_make_app()).get("/api/profiles/token")
        assert response.status_code == 503
        assert "RegistryStore not initialized" in response.json()["detail"]

    # --- what it must and must not notice ---------------------------------

    def _tok(self, instances):
        _, response = _token(instances)
        return response.json()["token"]

    def test_it_is_stable_across_reads(self):
        rows = [_make_instance()]
        assert self._tok(rows) == self._tok(rows)

    def test_it_is_stable_when_nothing_moved(self):
        """Two equal row sets built independently digest alike — the token is
        a function of the rows, not of the request."""
        assert self._tok([_make_instance()]) == self._tok([_make_instance()])

    @pytest.mark.parametrize(
        ("before", "after"),
        [
            ([{"runtime_profile_id": "vllm-a"}],
             [{"runtime_profile_id": "vllm-a"}, {"runtime_profile_id": "vllm-b"}]),
            ([{"runtime_profile_id": "vllm-a"}, {"runtime_profile_id": "vllm-b"}],
             [{"runtime_profile_id": "vllm-a"}]),
            # `update_instance` stamps `last_updated` on every write it
            # performs, so a sanctioned edit always moves the token even
            # though the id set is unchanged.
            ([{"last_updated": "2026-09-21T10:00:00+00:00"}],
             [{"last_updated": "2026-09-21T10:00:01+00:00"}]),
            # The case `profile_count` cannot catch, which is why the digest
            # is the signal and the count is only beside it.
            ([{"runtime_profile_id": "vllm-a"}],
             [{"runtime_profile_id": "vllm-b"}]),
        ],
        ids=[
            "a_new_row_moves_it",
            "a_deleted_row_moves_it",
            "an_updated_row_moves_it",
            "a_swapped_row_moves_it_although_the_count_does_not",
        ],
    )
    def test_a_new_row_moves_it(self, before, after):
        assert self._tok([_make_instance(**row) for row in before]) != self._tok(
            [_make_instance(**row) for row in after]
        )

    def test_row_order_does_not_move_it(self):
        """A caller handing the rows back in another order has not changed the
        Registry, and a token that said otherwise would make the UI refetch
        forever."""
        rows = [
            _make_instance(runtime_profile_id="vllm-a"),
            _make_instance(runtime_profile_id="vllm-b"),
        ]
        assert self._tok(rows) == self._tok(list(reversed(rows)))

    def test_no_two_row_sets_collide_through_the_separator(self):
        """An id carrying the field separator must not be able to imitate a
        different row set. Ids cannot contain a tab, so this is a guard on the
        serialisation rather than a reachable case — and it is cheap."""
        a = self._tok([_make_instance(
            runtime_profile_id="vllm-a", last_updated="x",
        )])
        b = self._tok([_make_instance(
            runtime_profile_id="vllm-a\tx", last_updated="",
        )])
        assert a != b

    def test_the_token_is_opaque_and_fixed_width(self):
        """A consumer compares it; it does not read a time or a count out of
        it. Pinned so a change of construction is a deliberate act."""
        token = self._tok([_make_instance()])
        assert len(token) == 64
        assert all(c in "0123456789abcdef" for c in token)


def test_assessment_listing_is_instance_bound_and_reopens_each_time(tmp_path, monkeypatch):
    from os_organism.EC.bootstrap.spawn import instance_window_name
    from os_organism.persistence import state_root

    monkeypatch.setattr(state_root, "store_dir", lambda role: tmp_path)
    monkeypatch.setattr(state_root, "logs_dir", lambda: tmp_path)
    path = tmp_path / "trial-candidates.v1.json"
    row = dict(device="spark", runtime="vllm", display_name="Model", runtime_version="1.0",
               runtime_profile_id="a", profile_revision="a" * 64, status="unqualified")
    data = dict(schema_version=1, instance=instance_window_name(tmp_path), candidates=[row])

    def read():
        return json.loads(profiles_module.assessment_candidates().body)

    assert read() is None
    path.write_text(json.dumps(data))
    assert read() == [row]
    path.write_text(json.dumps(dict(data, instance="other")))
    assert read() is None
    path.write_text(json.dumps(dict(data, candidates=[row, dict(row, runtime_profile_id="A")])))
    assert read() is None
    path.write_bytes(b" " * 262145)
    assert read() is None
