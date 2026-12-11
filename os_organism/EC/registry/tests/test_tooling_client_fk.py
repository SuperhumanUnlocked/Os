"""Cross-DB client_id foreign key against MK governance.

`cli.py:253` has carried a `except ClientFKError` arm since the facade was
written, and until now nothing could raise it: no composition wired an
MKStore, so every operator write trusted whatever client_id was typed. R20
closes that — a productive write composition validates, and a row can no
longer name a client that governance does not have.

Two things are being pinned, and they fail differently:

  the rule    an unknown client, and an inactive one, are both refused, on
              all three writers that accept a client_id, *before* the row is
              written. A profile attached to a retired client is a desired
              release with no target -- which surfaces much later as an
              unreachable device rather than as the governance decision it
              actually was.
  the wiring  the operator CLI actually composes an MKStore, so the rule is
              live rather than merely available. That is the half that was
              missing, and a rule nobody wires is indistinguishable from no
              rule at all.

MK is doubled here rather than opened: this suite is about the FK contract,
not about governance.db's contents, and `MKStore.get_client` is one SELECT
whose shape is pinned in MK's own tests.
"""
from __future__ import annotations

import argparse
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import pytest

from os_organism.EC.registry import cli as cli_mod
from os_organism.EC.registry.models import RuntimeInstance
from os_organism.EC.registry.store import RegistryStore
from os_organism.EC.registry.test_support import apply_registry_migrations
from os_organism.EC.registry.tooling import ClientFKError, RegistryTooling

pytestmark = pytest.mark.os_organism_proof("ec_profiles.desired_release_convergence.wiring.registry")


@pytest.fixture(scope="module")
def registry_template(tmp_path_factory):
    """The head schema, migrated once for this module and copied per test."""
    template = tmp_path_factory.mktemp("registry-template") / "registry.db"
    apply_registry_migrations(template)
    pristine = template.read_bytes()
    yield template
    assert template.read_bytes() == pristine, "a test wrote to the shared registry template"


@pytest.fixture(autouse=True)
def _migrate_from_template(registry_template, monkeypatch):
    """Every `apply_registry_migrations` in this module copies the template.

    A path that already holds a database still goes through the real runner,
    which keeps the helper's idempotent contract for a second call.
    """
    migrate = apply_registry_migrations

    def copy_or_migrate(db_path):
        db_path = Path(db_path)
        if db_path.exists():
            migrate(db_path)
            return
        sidecars = sorted(p.name for p in registry_template.parent.iterdir() if p != registry_template)
        assert not sidecars, f"registry template has sidecars: {sidecars}"
        db_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(registry_template, db_path)

    monkeypatch.setattr(f"{__name__}.apply_registry_migrations", copy_or_migrate)


@dataclass(frozen=True)
class _Client:
    """The two `MKStore.Client` fields this rule reads."""

    client_id: str
    status: str


class _MK:
    """MK read-double over a fixed client table."""

    def __init__(self, *clients: _Client) -> None:
        self._by_id = {c.client_id: c for c in clients}

    def get_client(self, client_id: str) -> Optional[_Client]:
        return self._by_id.get(client_id)


_ACTIVE = _Client("internal_2", "active")
_RETIRED = _Client("internal_9", "inactive")


def _inst(i: int, *, client_id: str = "internal_2") -> RuntimeInstance:
    return RuntimeInstance(
        runtime_profile_id=f"vllm-test-{i}",
        model_id=f"model-{i}",
        runtime="vllm",
        device="spark",
        last_updated="2020-01-01T00:00:00+00:00",
        registered_at="2020-01-01T00:00:00+00:00",
        client_id=client_id,
        model_display_name=f"Display {i}",
        worker_status="supported",
    )


def _store(tmp_path):
    db = tmp_path / "registry.db"
    apply_registry_migrations(db)
    return RegistryStore(db)


class TestAccept:
    def test_active_client_is_accepted_on_every_writer(self, tmp_path):
        with _store(tmp_path) as store:
            tooling = RegistryTooling(store, mk_store=_MK(_ACTIVE, _RETIRED))
            assert tooling.add_instance(_inst(0)).committed is True
            assert tooling.update_instance(
                "vllm-test-0", client_id="internal_2"
            ).committed is True
            assert tooling.import_instances([_inst(1)]).committed is True

    def test_unwired_mk_store_skips_the_check(self, tmp_path):
        """The bootstrap / fixture path R20 keeps open: no MKStore, no FK."""
        with _store(tmp_path) as store:
            result = RegistryTooling(store).add_instance(
                _inst(0, client_id="a-client-governance-never-heard-of")
            )
        assert result.committed is True


class TestRefuse:
    @pytest.mark.parametrize("client_id", ["internal_0", "internal_9"])
    def test_unknown_and_inactive_are_both_refused_on_add(
        self, tmp_path, client_id
    ):
        with _store(tmp_path) as store:
            tooling = RegistryTooling(store, mk_store=_MK(_ACTIVE, _RETIRED))
            with pytest.raises(ClientFKError):
                tooling.add_instance(_inst(0, client_id=client_id))
            # Refused before the write: nothing landed.
            assert store.get_instance("vllm-test-0") is None

    @pytest.mark.tier_b
    def test_the_two_refusals_say_which_one_it_was(self, tmp_path):
        """An operator fixes an unknown client and a retired one in different
        places, so the message has to tell them apart."""
        with _store(tmp_path) as store:
            tooling = RegistryTooling(store, mk_store=_MK(_ACTIVE, _RETIRED))
            with pytest.raises(ClientFKError, match="not found"):
                tooling.add_instance(_inst(0, client_id="internal_0"))
            with pytest.raises(ClientFKError, match="is 'inactive'"):
                tooling.add_instance(_inst(1, client_id="internal_9"))

    def test_update_refuses_a_move_onto_an_inactive_client(self, tmp_path):
        with _store(tmp_path) as store:
            tooling = RegistryTooling(store, mk_store=_MK(_ACTIVE, _RETIRED))
            tooling.add_instance(_inst(0))
            with pytest.raises(ClientFKError):
                tooling.update_instance("vllm-test-0", client_id="internal_9")
            assert store.get_instance("vllm-test-0").client_id == "internal_2"

    def test_update_without_a_client_id_is_not_re_checked(self, tmp_path):
        """Only a patch that changes the client is a FK question. Re-checking
        every field edit would make an unrelated update fail the day a client
        is retired, on a row nobody touched."""
        with _store(tmp_path) as store:
            tooling = RegistryTooling(store, mk_store=_MK(_ACTIVE))
            tooling.add_instance(_inst(0))
            tooling._mk = _MK()  # governance loses the client underneath us
            assert tooling.update_instance(
                "vllm-test-0", dtype="bfloat16"
            ).committed is True

    def test_import_refuses_the_whole_batch_for_one_bad_row(self, tmp_path):
        """Validation is up-front for the batch, so a bad row leaves the DB
        untouched rather than half-imported."""
        with _store(tmp_path) as store:
            tooling = RegistryTooling(store, mk_store=_MK(_ACTIVE))
            tooling.add_instance(_inst(0))
            with pytest.raises(ClientFKError):
                tooling.import_instances(
                    [_inst(1), _inst(2, client_id="internal_0")]
                )
            # Neither cleared nor inserted: the pre-existing row is still there.
            assert store.get_instance("vllm-test-0") is not None
            assert store.get_instance("vllm-test-1") is None


class TestProductiveCompositionWiresIt:
    """The half that was missing: a rule nobody wires is not a rule."""

    def test_write_tooling_composes_an_mk_store(self, tmp_path, monkeypatch):
        seen: list = []

        def fake_mk(path):
            seen.append(path)
            return _MK(_ACTIVE)

        monkeypatch.setattr(cli_mod, "MKStore", fake_mk)
        with _store(tmp_path) as store:
            tooling = cli_mod._write_tooling(store)
        assert tooling._mk is not None
        # From the governance DbSpec, not a hand-built repo-relative path.
        assert seen == [cli_mod.DEFAULT_DB_REGISTRY["governance"].db_path]

    def test_an_injected_governance_db_is_the_only_one_opened(self, tmp_path, monkeypatch):
        """BL-157 AP-4-pre (F3): `--governance-db` replaces the DbSpec path for
        the command, so a write validated on a Registry COPY checks its client
        against a governance copy and never reads the live MK database."""
        seen: list = []

        def fake_mk(path):
            seen.append(path)
            return _MK(_ACTIVE)

        monkeypatch.setattr(cli_mod, "MKStore", fake_mk)
        db = tmp_path / "registry.db"
        apply_registry_migrations(db)
        copy = tmp_path / "governance-copy.db"
        args = cli_mod.build_parser().parse_args([
            "--db", str(db), "--governance-db", str(copy),
            "add-instance", "vllm-test-0", "model-0", "vllm",
            "--device", "spark", "--client-id", _ACTIVE.client_id,
        ])
        assert cli_mod.cmd_add_instance(args) == 0
        assert seen == [copy]
        assert cli_mod.build_parser().parse_args(["list"]).governance_db is None

    def test_add_instance_command_reports_an_fk_refusal_as_exit_2(
        self, tmp_path, monkeypatch, capsys
    ):
        """Exit 2 is a distinct class from exit 1: it is the one refusal an
        operator fixes in MK rather than in the command line, and
        `cli.py`'s `except ClientFKError` arm was unreachable until R20."""
        monkeypatch.setattr(cli_mod, "MKStore", lambda _p: _MK(_ACTIVE))
        db = tmp_path / "registry.db"
        apply_registry_migrations(db)
        # Parsed through the real CLI parser rather than a hand-built
        # Namespace: a hand-built one drifts silently the day a flag is added,
        # and would then fail for a missing attribute while still asserting
        # the exit code of a refusal that never happened.
        args = cli_mod.build_parser().parse_args([
            "--db", str(db),
            "add-instance",
            "vllm-test-0", "model-0", "vllm",
            "--device", "spark",
            "--client-id", "internal_0",
        ])
        rc = cli_mod.cmd_add_instance(args)
        assert rc == 2
        assert "not found in MK governance store" in capsys.readouterr().err

    def test_write_tooling_wires_the_reconcile_hook(self, tmp_path, monkeypatch):
        """BL-050 AP-3 WO-3-B2. The seam existed since B1b but nothing filled
        it, so every productive write returned `sync=None`. A hook that is
        available but unwired is indistinguishable from no hook at all.

        `--no-reconcile` is the opt-out an operator editing six rows in
        sequence needs: converge once at the end rather than six times."""
        monkeypatch.setattr(cli_mod, "MKStore", lambda _p: _MK(_ACTIVE))
        with _store(tmp_path) as store:
            assert cli_mod._write_tooling(store)._reconcile_hook is not None
            tooling = cli_mod._write_tooling(store, reconcile=False)
            assert tooling._reconcile_hook is None
            # ...and the write path still commits, reporting no sync rather
            # than a sync that claims nothing happened.
            result = tooling.add_instance(_inst(0))
        assert result.committed is True
        assert result.sync is None

    def test_read_only_export_does_not_open_governance(self, tmp_path, monkeypatch):
        """`export` prints a table. Opening governance.db to do it would make
        a read command fail on a host that has no MK bootstrap yet."""
        def explode(_path):
            raise AssertionError("export must not construct an MKStore")

        monkeypatch.setattr(cli_mod, "MKStore", explode)
        db = tmp_path / "registry.db"
        apply_registry_migrations(db)
        assert cli_mod.cmd_export(argparse.Namespace(db=db, output=None)) == 0
