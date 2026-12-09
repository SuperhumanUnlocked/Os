"""The authority rule, asserted at every door into the deploy path.

Nothing here can reach a device: the deploy port is replaced by a recorder in
every case, and the cases that matter most assert it was never entered at all.
The generator is watched the same way — "nothing generated" is a claim about a
function that must not be called, and only a spy can prove it.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from os_organism.EC.profiles import __main__ as cli
from os_organism.EC.profiles.contracts import (
    ClientSyncStatus,
    ProfileChange,
    ProfileSyncStatus,
    ProfileWriteOp,
)
from os_organism.EC.profiles.reconcile import make_reconcile_hook, reconcile_all

from .support import _Binding, _external, _FakeDeploy, _row

pytest_plugins = ("os_organism.EC.profiles.tests._fixtures",)

CLIENT = "internal_2"


@pytest.fixture
def generator_spy(monkeypatch):
    """Records whether a release was ever generated.

    `reconcile_client` imports `generate_client_release` inside the call, so
    the patch has to land where that lookup reads — and since BL-152 AP-4 that
    is the generator PACKAGE, not `core`. The package owns emitter
    registration now, so every consumer imports from it; patching `core` would
    replace a name the reconciler no longer reads and the spy would record
    nothing while the real release was generated underneath it.
    """
    calls: list[str] = []
    import os_organism.EC.registry.generator as generator

    real = generator.generate_client_release

    def spy(rows, dest, *, client_id, **kwargs):
        calls.append(client_id)
        return real(rows, dest, client_id=client_id, **kwargs)

    monkeypatch.setattr(generator, "generate_client_release", spy)
    return calls


def _change() -> ProfileChange:
    """A committed, generator-relevant write touching one client."""
    return ProfileChange(
        op=ProfileWriteOp.UPDATE,
        profile_ids=("vllm-x",),
        old_clients=frozenset({CLIENT}),
        new_clients=frozenset({CLIENT}),
        written_fields=frozenset({"kv_cache_budget_default"}),
    )


def _not_authoritative(monkeypatch):
    """Undo the `store` fixture's redirect: the rows stop being the active
    state root's Registry, which is the condition under test."""
    monkeypatch.setattr(
        "os_organism.EC.registry.store.registry_db_path",
        lambda **_: Path("D:/nowhere/registry/registry.db"),
    )


# =====================================================================
# The library entry
# =====================================================================

@pytest.mark.os_organism_proof("ec_registry.instance_lifecycle_authority.wiring.reconciler_authority")
class TestReconcileAllIsBoundToTheAuthorityRule:

    def test_a_non_authoritative_registry_generates_and_deploys_nothing(
        self, store, monkeypatch, generator_spy
    ):
        """The order matters as much as the refusal: the guard sits AHEAD of
        generation, so no release is even built from rows that may not be
        published."""
        store.add_instance(_row("vllm-x", client_id=CLIENT))
        deploy = _FakeDeploy()
        _not_authoritative(monkeypatch)

        result = reconcile_all(
            store=store,
            bindings={CLIENT: _Binding(CLIENT)},
            deploy=deploy,
            is_production=_external,
        )

        assert generator_spy == [], "a release was generated for rows with no authority"
        assert deploy.calls == [], "the deploy port was entered"
        assert result.per_client == {
            CLIENT: ClientSyncStatus.NOT_STATE_ROOT_REGISTRY
        }

    def test_the_authoritative_registry_still_converges(
        self, store, generator_spy
    ):
        """Non-vacuity. The `store` fixture IS the active state root's
        Registry, so the same call runs the whole path."""
        store.add_instance(_row("vllm-x", client_id=CLIENT))
        deploy = _FakeDeploy()

        result = reconcile_all(
            store=store,
            bindings={CLIENT: _Binding(CLIENT)},
            deploy=deploy,
            is_production=_external,
        )

        assert generator_spy == [CLIENT]
        assert deploy.calls == [CLIENT]
        assert result.per_client == {CLIENT: ClientSyncStatus.ACTIVATED}

    def test_the_refusal_degrades_the_run_rather_than_failing_it(
        self, store, monkeypatch
    ):
        """Same reading as NOT_PRODUCTION_ROOT: the guard HELD. Nothing was
        generated, nothing was deployed, nothing is corrupt — and a database
        that is not the state root's is the ordinary condition of every copy
        and every test, so exit 3 would make refusal the normal outcome."""
        store.add_instance(_row("vllm-x", client_id=CLIENT))
        _not_authoritative(monkeypatch)

        result = reconcile_all(
            store=store, bindings={CLIENT: _Binding(CLIENT)},
            deploy=_FakeDeploy(), is_production=_external,
        )

        assert result.status is ProfileSyncStatus.DEGRADED
        assert cli.exit_code_for(result.status) == cli.EXIT_DEGRADED

    @pytest.mark.tier_b
    def test_the_reason_is_stated_even_with_no_clients_to_report(
        self, store, monkeypatch
    ):
        """An empty universe has no per-client lines to carry the reason, and
        a run that refused must still read as a refusal rather than as an
        authoritative run with nothing to do."""
        _not_authoritative(monkeypatch)

        result = reconcile_all(
            store=store, bindings={}, deploy=_FakeDeploy(),
            is_production=_external,
        )

        assert result.per_client == {}
        assert "NOT_STATE_ROOT_REGISTRY" in result.message
        assert "reconcile --all" in result.message

    def test_the_seam_is_what_production_wires(self, store, monkeypatch):
        """`is_authoritative` defaults to the SHARED rule, not to a second
        copy of it: patching `is_state_root_registry` moves the reconciler."""
        store.add_instance(_row("vllm-x", client_id=CLIENT))
        asked: list[object] = []

        def fake(db_path):
            asked.append(db_path)
            return False

        monkeypatch.setattr(
            "os_organism.EC.registry.store.is_state_root_registry", fake
        )
        result = reconcile_all(
            store=store, bindings={CLIENT: _Binding(CLIENT)},
            deploy=_FakeDeploy(), is_production=_external,
        )

        assert asked == [store.db_path]
        assert result.per_client == {
            CLIENT: ClientSyncStatus.NOT_STATE_ROOT_REGISTRY
        }


# =====================================================================
# The operator CLI entry
# =====================================================================

class TestTheDirectCliEntryIsBound:
    """`python -m os_organism.EC.profiles --db <x> reconcile` was the unguarded
    door. It is how a temp database published a one-profile bundle onto
    `spark-509a` during AP-1: the write hook already consulted the rule, and
    this entry did not."""

    def _run(self, monkeypatch, store, deploy, *, extra=()):
        monkeypatch.setattr(
            "os_organism.EC.profiles.reconcile.load_bindings_or_empty",
            lambda: {CLIENT: _Binding(CLIENT)},
        )
        monkeypatch.setattr(
            "os_organism.EC.profiles.__main__.load_bindings_or_empty",
            lambda: {CLIENT: _Binding(CLIENT)},
        )
        monkeypatch.setattr(
            "os_organism.EC.device_agents.deploy.ops.deploy_profiles", deploy
        )
        monkeypatch.setattr(
            "os_organism.persistence.state_root.is_production_root",
            lambda **_: True,
        )
        return cli.main([
            "--db", str(store.db_path), "reconcile", "--all", *extra,
        ])

    def test_a_non_authoritative_db_deploys_nothing_and_exits_degraded(
        self, store, monkeypatch, generator_spy, capsys
    ):
        store.add_instance(_row("vllm-x", client_id=CLIENT))
        deploy = _FakeDeploy()
        _not_authoritative(monkeypatch)

        code = self._run(monkeypatch, store, deploy)
        out = capsys.readouterr().out

        assert deploy.calls == [], "the CLI reached the deploy port"
        assert generator_spy == [], "the CLI generated a release"
        assert "NOT_STATE_ROOT_REGISTRY" in out
        assert code == cli.EXIT_DEGRADED

    def test_the_authoritative_db_runs_the_whole_path(
        self, store, monkeypatch, generator_spy
    ):
        """Non-vacuity for the case above: the same command, one fact
        different, and the device is converged."""
        store.add_instance(_row("vllm-x", client_id=CLIENT))
        deploy = _FakeDeploy()

        code = self._run(monkeypatch, store, deploy)

        assert generator_spy == [CLIENT]
        assert deploy.calls == [CLIENT]
        assert code == cli.EXIT_OK

    def test_the_typed_status_reaches_the_json_report(
        self, store, monkeypatch, capsys
    ):
        """End to end, as a caller consumes it: a member of the status set in
        the machine-readable output, not a token at the front of prose."""
        import json

        store.add_instance(_row("vllm-x", client_id=CLIENT))
        _not_authoritative(monkeypatch)

        self._run(monkeypatch, store, _FakeDeploy(), extra=("--json",))
        payload = json.loads(capsys.readouterr().out)

        assert payload["status"] == ProfileSyncStatus.DEGRADED.value
        assert [c["status"] for c in payload["clients"]] == [
            ClientSyncStatus.NOT_STATE_ROOT_REGISTRY.value
        ]
        assert payload["exit_code"] == cli.EXIT_DEGRADED


# =====================================================================
# The Registry write hook entry
# =====================================================================

class TestTheWriteHookCarriesTheTypedStatus:

    def test_the_hook_reports_the_typed_status_and_deploys_nothing(
        self, store, monkeypatch, generator_spy
    ):
        """The hook runs after a COMMITTED Registry write. It must not convert
        that write into a failure, and it must not converge a device from rows
        with no authority — it reports, per client, in the status vocabulary."""
        store.add_instance(_row("vllm-x", client_id=CLIENT))
        deploy = _FakeDeploy()
        _not_authoritative(monkeypatch)

        hook = make_reconcile_hook(
            store=store,
            bindings_loader=lambda: {CLIENT: _Binding(CLIENT)},
            deploy=deploy,
            is_production=_external,
        )
        result = hook(_change())

        assert deploy.calls == []
        assert generator_spy == []
        assert result.per_client == {
            CLIENT: ClientSyncStatus.NOT_STATE_ROOT_REGISTRY
        }
        assert result.status is ProfileSyncStatus.DEGRADED

    def test_the_hook_still_converges_an_authoritative_registry(
        self, store, generator_spy
    ):
        store.add_instance(_row("vllm-x", client_id=CLIENT))
        deploy = _FakeDeploy()

        hook = make_reconcile_hook(
            store=store,
            bindings_loader=lambda: {CLIENT: _Binding(CLIENT)},
            deploy=deploy,
            is_production=_external,
        )
        result = hook(_change())

        assert deploy.calls == [CLIENT]
        assert result.per_client == {CLIENT: ClientSyncStatus.ACTIVATED}


# =====================================================================
# The state root rule at production (BL-203 F-c)
# =====================================================================

class TestProductionNeedsAnAdmittedStateRoot:

    @pytest.mark.parametrize("shape, refusal", [
        ("absent", "does not exist"),
        ("unmarked", "of its own"),
        ("invalid", "is invalid"),
        ("valid", None),
    ])
    def test_production_needs_an_admitted_state_root(
        self, store, tmp_path, monkeypatch, capsys, shape, refusal
    ):
        """BL-203 F-c: the active production release reconciles only from a
        state root that exists and carries a valid marker of its own -- the
        deploy gate's rule. Refused: the operator CLI with `--db` outside the
        state root (the F-c path) answers exit 2, DEGRADED -- what the boot
        campaign takes as a warning -- with nothing read; the write hook
        reports every target without calling the binding loader. Valid: the
        gate passes and the hook goes on to the loader."""
        import _winapi
        import json

        from os_organism.EC.profiles import reconcile as reconcile_mod
        from os_organism.persistence import state_root

        prod, state = tmp_path / "prod", tmp_path / "prod-state"
        release = prod / "releases" / "r1"
        release.mkdir(parents=True)
        digest = "sha256:" + "a" * 64
        (release / "release.json").write_text(json.dumps({
            "schema_version": 1, "tag": "v2026.12.04", "commit": "0" * 40,
            "source_digest": digest, "tree_digest": digest, "lock_digest": digest,
            "python": "3.12.7", "uv_version": "0.9.0", "materializer_version": "1",
            "caddy": {"version": "2.8.4", "sha256": "d" * 64}, "venv_digest": digest,
            "rehearsal": False, "materialized_at": "2026-12-04T00:00:00Z",
        }), encoding="utf-8")
        _winapi.CreateJunction(str(release), str(prod / "current"))
        monkeypatch.setattr(state_root, "_code_root", lambda: prod / "current")
        monkeypatch.setattr(state_root, "resolve_state_root", lambda **_: state)
        if shape != "absent":
            state.mkdir()
        if shape in ("invalid", "valid"):
            (state / state_root.PRODUCTIVE_MARKER_NAME).write_text(
                "{not json" if shape == "invalid"
                else '{"kind": "gepetto.productive-state-root", "schema_version": 1}',
                encoding="utf-8")
        assert state_root.is_production_root()
        assert reconcile_mod.UNMARKED_PRODUCTION_ROOT == state_root.UNMARKED_PRODUCTION_ROOT

        got = reconcile_mod.production_refusal()
        loaded: list[bool] = []
        hook = make_reconcile_hook(
            store=store, bindings_loader=lambda: loaded.append(True) or {},
            deploy=_FakeDeploy(), is_authoritative=lambda: True,
        )
        result = hook(_change())
        if refusal is None:
            assert got is None and loaded == [True]
            return
        assert got.startswith(f"{reconcile_mod.UNMARKED_PRODUCTION_ROOT}: ")
        assert refusal in got and str(state) in got
        assert loaded == [] and result.status is ProfileSyncStatus.DEGRADED
        assert result.per_client == {CLIENT: ClientSyncStatus.NOT_PRODUCTION_ROOT}
        assert result.clients[0].detail == got

        def tripwire(*_a, **_k):
            raise AssertionError("reached past the D1 gate")

        monkeypatch.setattr(cli, "load_bindings_or_empty", tripwire)
        monkeypatch.setattr(cli, "reconcile_all", tripwire)
        monkeypatch.setattr("os_organism.EC.registry.store.RegistryStore", tripwire)
        capsys.readouterr()
        code = cli.main(["--db", str(tmp_path / "elsewhere.db"), "reconcile", "--all", "--json"])
        assert code == cli.EXIT_DEGRADED
        payload = json.loads(capsys.readouterr().out)
        assert payload["status"] == "DEGRADED" and payload["clients"] == []
        assert got in payload["message"]
        assert not (shape == "absent" and state.exists())
