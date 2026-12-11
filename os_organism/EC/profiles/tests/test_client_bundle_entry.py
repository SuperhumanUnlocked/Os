"""The service entry the Router's D6 route calls, tested where it lives.

Nothing here can reach a device: every case injects `deploy=`, and the cases
that matter assert the port was never entered at all. The single-flight lock
is redirected off the live state root for the same reason it is in the router
suite — during AP-3B-1 a test wrote one into `D:\\Gepetto_State`.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from os_organism.EC.device_agents.deploy import single_flight
from os_organism.EC.device_agents.deploy.binding import BindingError
from os_organism.EC.profiles import (
    BundleRefusal,
    ClientBundleOutcome,
    reconcile_client_bundle,
)
from os_organism.EC.profiles.contracts import ClientSyncStatus, ProfileSyncStatus

from .support import _Binding, _FakeDeploy, _row

pytest_plugins = ("os_organism.EC.profiles.tests._fixtures",)

CLIENT = "internal_2"
PROFILE = "vllm-bundle"


@pytest.fixture
def locks_dir(tmp_path, monkeypatch):
    """The device lock never lands on the live state root."""
    monkeypatch.setattr(
        single_flight, "_DEFAULT_LOCKS_DIR", tmp_path / "deploy-locks"
    )


@pytest.fixture
def seeded(store, monkeypatch, locks_dir):
    """Bound client, ready for a successful in-process convergence.

    The row and the binding are the case. The state-root guard is a fact
    about this machine, so a convergence fixture opens it here. Tests that
    mean UNBOUND, a refusal, or the guard itself do not use this fixture.
    """
    store.add_instance(_row(PROFILE, client_id=CLIENT))
    monkeypatch.setattr(
        "os_organism.EC.profiles.reconcile.load_bindings_or_empty",
        lambda: {CLIENT: _Binding(CLIENT)},
    )
    monkeypatch.setattr(
        "os_organism.persistence.state_root.is_production_root",
        lambda **_: True,
    )
    return store


@pytest.fixture
def production(monkeypatch):
    """This host is the active production release, so the entry's D1 gate
    (BL-168 AC2) passes and the case is about what comes after it."""
    monkeypatch.setattr(
        "os_organism.persistence.state_root.is_production_root",
        lambda **_: True,
    )


def _db(store) -> Path:
    return Path(store.db_path)


class TestTheEntryConverges:

    def test_one_client_is_reconciled_and_reported(self, seeded):
        port = _FakeDeploy()
        outcome = reconcile_client_bundle(
            db_path=_db(seeded), client_id=CLIENT, deploy=port,
        )

        assert isinstance(outcome, ClientBundleOutcome)
        assert outcome.attempted is True
        assert outcome.refusal is None
        assert outcome.client_id == CLIENT
        assert outcome.sync.status is ProfileSyncStatus.SYNCED
        assert outcome.sync.per_client[CLIENT] is ClientSyncStatus.ACTIVATED
        assert port.calls == [CLIENT]

    def test_the_scope_is_the_whole_bundle_of_exactly_one_client(self, seeded):
        """`clients={client_id}` — the other client's device is not touched,
        and this client's release carries every profile it owns."""
        seeded.add_instance(_row("vllm-second", client_id=CLIENT))
        seeded.add_instance(_row("vllm-other", client_id="internal_3"))
        port = _FakeDeploy()

        outcome = reconcile_client_bundle(
            db_path=_db(seeded), client_id=CLIENT, deploy=port,
        )

        assert port.calls == [CLIENT]
        assert outcome.sync.clients[0].profile_ids == (PROFILE, "vllm-second")

    def test_it_opens_its_own_store_from_the_path(self, seeded):
        """A db PATH, not a store: the caller runs this in a worker thread and
        a `sqlite3` connection belongs to the thread that made it."""
        port = _FakeDeploy()
        outcome = reconcile_client_bundle(
            db_path=str(_db(seeded)), client_id=CLIENT, deploy=port,
        )
        assert outcome.sync.status is ProfileSyncStatus.SYNCED

    def test_an_unbound_client_is_an_answer_not_a_fault(
        self, store, monkeypatch, locks_dir, production
    ):
        store.add_instance(_row(PROFILE, client_id=CLIENT))
        monkeypatch.setattr(
            "os_organism.EC.profiles.reconcile.load_bindings_or_empty", dict
        )
        port = _FakeDeploy()

        outcome = reconcile_client_bundle(
            db_path=_db(store), client_id=CLIENT, deploy=port,
        )

        assert outcome.attempted is True
        assert outcome.sync.per_client[CLIENT] is ClientSyncStatus.UNBOUND
        assert port.calls == []

    def test_off_production_the_entry_answers_before_reading_anything(
        self, tmp_path, monkeypatch, locks_dir
    ):
        """BL-168 AC2, call order: the real predicate answers for this checkout
        (never production), and the binding read, the store open and the
        deploy port are tripwires. The answer is the leg a bound client has
        always got off production, so the Router reads no new vocabulary."""
        touched: list[str] = []

        def tripwire(*_a, **_k):
            touched.append("binding read")
            raise AssertionError("binding read reached before the D1 gate")

        monkeypatch.setattr("os_organism.EC.profiles.reconcile.load_bindings_or_empty", tripwire)
        # The Registry is never opened: a store at a path that does not exist
        # would create its directory and file on open (F162-44).
        unopened = tmp_path / "never" / "registry.db"
        port = _FakeDeploy()

        outcome = reconcile_client_bundle(db_path=unopened, client_id=CLIENT, deploy=port)

        assert touched == [] and port.calls == []
        assert not unopened.parent.exists()
        assert outcome.attempted is True and outcome.refusal is None
        assert outcome.sync.status is ProfileSyncStatus.DEGRADED
        assert outcome.sync.per_client == {CLIENT: ClientSyncStatus.NOT_PRODUCTION_ROOT}
        assert "NOT_PRODUCTION_ROOT" in outcome.sync.message


class TestTheBindingFileIsATypedOutcome:

    def test_a_malformed_binding_file_refuses_without_raising(
        self, store, monkeypatch, locks_dir, production
    ):
        """A real fault, reported as a classified answer. The caller asked a
        question; a traceback is not one of the answers to it."""
        def boom():
            raise BindingError("two targets claim client_id 'internal_2'")

        monkeypatch.setattr(
            "os_organism.EC.profiles.reconcile.load_bindings_or_empty", boom
        )
        port = _FakeDeploy()

        outcome = reconcile_client_bundle(
            db_path=_db(store), client_id=CLIENT, deploy=port,
        )

        assert outcome.attempted is False
        assert outcome.refusal is BundleRefusal.BINDING_FILE_UNREADABLE
        assert "two targets" in outcome.detail
        assert outcome.sync is None
        # Nothing was generated and no device was contacted.
        assert port.calls == []

    def test_an_absent_binding_file_is_not_a_refusal(
        self, store, monkeypatch, locks_dir, production
    ):
        """A machine with no `deployment_targets.yaml` deploys to nothing,
        which is the normal state of every dev lane — an ordinary run in which
        the client is UNBOUND, never a fault."""
        store.add_instance(_row(PROFILE, client_id=CLIENT))
        monkeypatch.setattr(
            "os_organism.EC.device_agents.deploy.binding.list_bindings",
            lambda: (_ for _ in ()).throw(BindingError("targets file not found")),
        )
        port = _FakeDeploy()

        outcome = reconcile_client_bundle(
            db_path=_db(store), client_id=CLIENT, deploy=port,
        )

        assert outcome.refusal is None
        assert outcome.sync.per_client[CLIENT] is ClientSyncStatus.UNBOUND
        assert port.calls == []


@pytest.mark.tier_b
class TestTheOutcomeShape:

    def test_exactly_one_of_sync_and_refusal(self):
        """Both set, or neither, is not a state this type may be in: a refusal
        with a sync result would report a run that never happened."""
        with pytest.raises(ValueError):
            ClientBundleOutcome(client_id=CLIENT)
        with pytest.raises(ValueError):
            ClientBundleOutcome(
                client_id=CLIENT,
                sync=object(),
                refusal=BundleRefusal.BINDING_FILE_UNREADABLE,
            )

    def test_the_refusal_vocabulary_is_closed(self):
        assert [member.value for member in BundleRefusal] == [
            "BINDING_FILE_UNREADABLE"
        ]

    def test_the_entry_is_reachable_from_the_package(self):
        """A consumer imports the PACKAGE, never a module inside it — the
        composition below this line is the package's business."""
        import os_organism.EC.profiles as package

        assert "reconcile_client_bundle" in package.__all__
        assert package.reconcile_client_bundle is reconcile_client_bundle
