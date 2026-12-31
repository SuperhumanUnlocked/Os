"""Reconciler contract, driven through a fake deploy port and fake bindings.

No device, no ssh, no state-root move. `deploy_profiles` and
`is_production_root` are injected, which is the whole reason they are
parameters: every branch of the convergence rule is reachable in-process, and
the one branch that must NEVER be reachable by accident — a remote mutation
from a dev lane — is asserted by counting calls the fake never received.

The generator and the RegistryStore are real. A fake generator would let the
release identity be anything, and `profile_bundle_id` stability across two runs
is exactly what makes the second run UNCHANGED rather than a redeploy.
"""
from __future__ import annotations

import inspect

import pytest

from os_organism.EC.profiles.contracts import (
    ClientSyncStatus,
    ProfileChange,
    ProfileSyncStatus,
    ProfileWriteOp,
)
from os_organism.EC.profiles.reconcile import (
    aggregate,
    make_reconcile_hook,
    reconcile_all,
    reconcile_client,
)
from os_organism.EC.profiles.tests.support import (
    _Binding,
    _DeployResult,
    _external,
    _FakeDeploy,
    _internal,
    _row,
)

pytestmark = pytest.mark.os_organism_proof("ec_registry.instance_lifecycle_authority.wiring.profiles")

# The `store` fixture, loaded as a plugin module. Not a `conftest.py`:
# the planner classifies any file with that name as global test infra and
# would plan a GLOBAL sweep for every edit to it (see `_fixtures.py`).
pytest_plugins = ("os_organism.EC.profiles.tests._fixtures",)


class TestUniverse:
    """D5/R15: the set of clients is `bindings u EC`, and both halves matter."""

    def test_a_binding_with_no_profiles_still_gets_a_release(self, store):
        """R19: an empty release is a complete release with zero files, and
        deploying it is how a decommissioned client's last profile actually
        leaves the device. Taking only the EC half would never send it."""
        deploy = _FakeDeploy()
        result = reconcile_all(
            store=store,
            bindings={"internal_9": _Binding("internal_9")},
            deploy=deploy,
            is_production=_external,
        )
        assert deploy.calls == ["internal_9"]
        leg = result.clients[0]
        assert leg.status is ClientSyncStatus.ACTIVATED
        assert leg.profile_ids == ()

    def test_the_empty_release_has_a_stable_identity_and_no_files(self, store):
        """The empty release is content-addressed like any other.

        Two properties the case above does not reach. **The id is stable**:
        zero rows always digest to the same value, so a client that is empty
        today and empty tomorrow answers `UNCHANGED` on the second run instead
        of redeploying nothing — which is what makes decommissioning
        idempotent rather than a redeploy every boot. **And the part really is
        empty**: the directory handed to the deploy port contains no spec and
        no script, so `activate.sh` flips onto a release whose whole content is
        the manifest. Asserting the id alone would pass for a release that
        still carried the previous client's files.
        """
        first = _FakeDeploy()
        second = _FakeDeploy()
        ids = []
        for deploy in (first, second):
            leg = reconcile_client(
                "internal_9", store=store,
                bindings={"internal_9": _Binding("internal_9")},
                deploy=deploy, is_production=_external,
            )
            assert leg.status is ClientSyncStatus.ACTIVATED
            assert leg.profile_ids == ()
            ids.append(leg.profile_bundle_id)

        assert ids[0] == ids[1], "an empty release must digest to one identity"
        assert ids[0], "even an empty release carries an identity"

        # The port was entered with a release that has no artefacts in it.
        # Snapshotted inside the call: the temporary tree is gone by now.
        for deploy in (first, second):
            assert deploy.calls == ["internal_9"]
            assert deploy.release_contents == [()]

    def test_ec_rows_without_a_binding_are_unbound_and_never_deployed(self, store):
        store.add_instance(_row("vllm-a", client_id="internal_2"))
        deploy = _FakeDeploy()
        result = reconcile_all(
            store=store, bindings={}, deploy=deploy, is_production=_external,
        )
        assert deploy.calls == []          # no remote call, at all
        leg = result.clients[0]
        assert leg.status is ClientSyncStatus.UNBOUND
        # The release was still generated, so an operator can see what this
        # client WOULD receive if a binding existed.
        assert leg.profile_bundle_id
        assert leg.profile_ids == ("vllm-a",)

    def test_a_client_in_both_halves_appears_once(self, store):
        store.add_instance(_row("vllm-a", client_id="internal_2"))
        deploy = _FakeDeploy()
        result = reconcile_all(
            store=store,
            bindings={"internal_2": _Binding("internal_2")},
            deploy=deploy,
            is_production=_external,
        )
        assert deploy.calls == ["internal_2"]
        assert len(result.clients) == 1

    def test_an_mk_only_client_is_not_a_case(self, store):
        """MK knows clients with neither profiles nor a deployment. The
        reconciler never asks MK, so such a client cannot appear — asserted by
        the universe being exactly what bindings and EC name."""
        store.add_instance(_row("vllm-a", client_id="internal_2"))
        result = reconcile_all(
            store=store,
            bindings={"internal_0": _Binding("internal_0")},
            deploy=_FakeDeploy(),
            is_production=_external,
        )
        assert sorted(result.per_client) == ["internal_0", "internal_2"]
        assert "external_1" not in result.per_client

    def test_ollama_rows_are_not_profiles(self, store):
        """Ollama is served by its own daemon and carries none of the fields an
        emitter needs. Excluded from the universe, not refused by it."""
        store.add_instance(_row("ollama-x", client_id="internal_7", runtime="ollama"))
        result = reconcile_all(
            store=store, bindings={}, deploy=_FakeDeploy(), is_production=_external,
        )
        assert result.clients == ()

    def test_clients_restricts_the_universe(self, store):
        store.add_instance(_row("vllm-a", client_id="internal_2"))
        store.add_instance(_row("vllm-b", client_id="internal_0"))
        deploy = _FakeDeploy()
        result = reconcile_all(
            store=store,
            bindings={
                "internal_2": _Binding("internal_2"),
                "internal_0": _Binding("internal_0"),
            },
            clients={"internal_2"},
            deploy=deploy,
            is_production=_external,
        )
        assert deploy.calls == ["internal_2"]
        assert list(result.per_client) == ["internal_2"]


class TestRefusalBlocksTheRemoteCall:
    """A partial release is not a release.

    The claim is about the REMOTE CALL, and it holds for every class of
    refused release — defect or absence, exit 3 or exit 2. The severity is a
    separate question, decided in `test_provisioning.py`.
    """

    def test_a_refusing_profile_stops_the_client_before_any_remote_call(self, store):
        # A script column filled with a name the generator will not write is
        # SCRIPT_NAME_MISMATCH: a defect, not an absence, so it refuses.
        store.add_instance(_row("vllm-a", client_id="internal_2",
                                start_script="vllm_former_name_start.sh"))
        deploy = _FakeDeploy()
        result = reconcile_client(
            "internal_2", store=store,
            bindings={"internal_2": _Binding("internal_2")},
            deploy=deploy, is_production=_external,
        )
        assert result.status is ClientSyncStatus.REFUSED
        assert deploy.calls == []
        assert result.refusals and "vllm-a" in result.refusals[0]
        # No release generated, so no identity to report.
        assert result.profile_bundle_id == ""

    def test_an_unfinished_row_stops_the_client_just_as_hard(self, store):
        """Degrading is about the BOOT, never about the device. `dtype` NULL
        is an absence, so the run continues — but the release still did not
        generate, so nothing is shipped and the device keeps what it has
        (PL ruling A: "redeploy stays blocked")."""
        store.add_instance(_row("vllm-a", client_id="internal_2", dtype=None))
        deploy = _FakeDeploy()
        result = reconcile_client(
            "internal_2", store=store,
            bindings={"internal_2": _Binding("internal_2")},
            deploy=deploy, is_production=_external,
        )
        assert result.status is ClientSyncStatus.PROFILE_COMPLETION_REQUIRED
        assert deploy.calls == []
        assert result.refusals == ("vllm-a: dtype",)
        assert result.profile_bundle_id == ""

    def test_one_refusal_takes_the_whole_client_not_just_that_profile(self, store):
        """Shipping the profiles that did generate would leave the device
        serving a set the Registry never described, and the missing one would
        be indistinguishable from a deletion."""
        store.add_instance(_row("vllm-good", client_id="internal_2"))
        store.add_instance(_row("vllm-bad", client_id="internal_2",
                                start_script="vllm_former_name_start.sh"))
        deploy = _FakeDeploy()
        result = reconcile_client(
            "internal_2", store=store,
            bindings={"internal_2": _Binding("internal_2")},
            deploy=deploy, is_production=_external,
        )
        assert result.status is ClientSyncStatus.REFUSED
        assert deploy.calls == []

    def test_one_unfinished_row_takes_the_whole_client_too(self, store):
        """All-or-nothing does not soften for the degrading class: one
        unfinished row and the client's five good profiles stay where they
        are. That is what keeps redeploy blocked while the row is open."""
        store.add_instance(_row("vllm-good", client_id="internal_2"))
        store.add_instance(_row("vllm-bad", client_id="internal_2", dtype=None))
        deploy = _FakeDeploy()
        result = reconcile_client(
            "internal_2", store=store,
            bindings={"internal_2": _Binding("internal_2")},
            deploy=deploy, is_production=_external,
        )
        assert result.status is ClientSyncStatus.PROFILE_COMPLETION_REQUIRED
        assert deploy.calls == []


@pytest.mark.os_organism_proof("persistence.managed_database_lifecycle.wiring.profiles")
class TestRootGuard:
    """Fail-closed: a dev lane holds test rows and must not reach a device."""

    def test_an_internal_state_root_refuses_before_deploying(self, store):
        store.add_instance(_row("vllm-a", client_id="internal_2"))
        deploy = _FakeDeploy()
        result = reconcile_client(
            "internal_2", store=store,
            bindings={"internal_2": _Binding("internal_2")},
            deploy=deploy, is_production=_internal,
        )
        assert result.status is ClientSyncStatus.NOT_PRODUCTION_ROOT
        assert deploy.calls == []
        # The release identity is still reported: the operator can see what a
        # production run would send without this run sending anything.
        assert result.profile_bundle_id

    def test_a_held_guard_degrades_the_run_rather_than_failing_it(self, store):
        """BL-050 AP-3 WO-3-B3 (PM ruling). The guard HELD: nothing was
        deployed and nothing is corrupt, and code running from a checkout
        rather than a release root is the permanent, correct condition of
        every dev host.

        As a precondition failure this was exit 3, so every dev host with a
        binding failed to start at the campaign step -- a guard punishing the
        situation it exists to protect. It degrades instead; REFUSED and
        binding errors keep exit 3, because those say the desired state cannot
        be produced at all.
        """
        store.add_instance(_row("vllm-a", client_id="internal_2"))
        deploy = _FakeDeploy()
        result = reconcile_all(
            store=store, bindings={"internal_2": _Binding("internal_2")},
            deploy=deploy, is_production=_internal,
        )
        assert result.per_client["internal_2"] is ClientSyncStatus.NOT_PRODUCTION_ROOT
        assert result.status is ProfileSyncStatus.DEGRADED
        assert deploy.calls == []
        # The report says which condition held, so a boot log explains itself.
        assert "internal_2=NOT_PRODUCTION_ROOT" in result.message
        assert "not the active production release" in result.clients[0].detail

    def test_a_refusal_still_outranks_a_held_guard(self, store):
        """The two are no longer the same class, so a run carrying both must
        report the one that needs an operator now."""
        store.add_instance(_row("vllm-a", client_id="internal_2"))
        store.add_instance(_row("vllm-b", client_id="internal_0",
                                start_script="vllm_former_name_start.sh"))
        result = reconcile_all(
            store=store,
            bindings={
                "internal_2": _Binding("internal_2"),
                "internal_0": _Binding("internal_0"),
            },
            deploy=_FakeDeploy(), is_production=_internal,
        )
        assert result.per_client["internal_2"] is ClientSyncStatus.NOT_PRODUCTION_ROOT
        assert result.per_client["internal_0"] is ClientSyncStatus.REFUSED
        assert result.status is ProfileSyncStatus.FAILED

    def test_allow_dev_root_no_longer_gets_past_it(self, store):
        """BL-168 D1, inverted from "the only way past it": no entry takes the
        override any more, so a caller that still passes it fails loudly
        instead of deploying, and the guard holds for every leg."""
        store.add_instance(_row("vllm-a", client_id="internal_2"))
        deploy = _FakeDeploy()
        for entry in (reconcile_client, reconcile_all, make_reconcile_hook):
            assert "allow_dev_root" not in inspect.signature(entry).parameters, entry
        with pytest.raises(TypeError):
            reconcile_client(
                "internal_2", store=store,
                bindings={"internal_2": _Binding("internal_2")},
                allow_dev_root=True, deploy=deploy, is_production=_internal,
            )
        result = reconcile_client(
            "internal_2", store=store,
            bindings={"internal_2": _Binding("internal_2")},
            deploy=deploy, is_production=_internal,
        )
        assert result.status is ClientSyncStatus.NOT_PRODUCTION_ROOT
        assert deploy.calls == []

    def test_the_guard_is_not_consulted_for_an_unbound_client(self, store):
        """There is no device to protect, so a dev lane still reports the
        honest UNBOUND rather than masking it behind the root guard."""
        store.add_instance(_row("vllm-a", client_id="internal_2"))
        result = reconcile_client(
            "internal_2", store=store, bindings={},
            deploy=_FakeDeploy(), is_production=_internal,
        )
        assert result.status is ClientSyncStatus.UNBOUND


@pytest.mark.os_organism_proof("ec_device_agents.target_launch_contract.wiring.profiles")
class TestAggregation:
    """F3/D8: DEGRADED is a property of the run, never of one client."""

    def test_one_unreachable_client_degrades_the_run(self, store):
        store.add_instance(_row("vllm-a", client_id="internal_2"))
        store.add_instance(_row("vllm-b", client_id="internal_0"))
        deploy = _FakeDeploy({"internal_0": "UNREACHABLE"})
        result = reconcile_all(
            store=store,
            bindings={
                "internal_2": _Binding("internal_2"),
                "internal_0": _Binding("internal_0"),
            },
            deploy=deploy, is_production=_external,
        )
        assert result.status is ProfileSyncStatus.DEGRADED
        # ...while the client itself reports what actually happened to it.
        assert result.per_client["internal_0"] is ClientSyncStatus.UNREACHABLE
        assert result.per_client["internal_2"] is ClientSyncStatus.ACTIVATED
        assert "internal_0=UNREACHABLE" in result.message

    @pytest.mark.parametrize(
        "leg", ["UNREACHABLE", "ACTIVATION_UNVERIFIED", "DEPLOYMENT_BUSY"],
    )
    def test_every_remote_unavailable_class_degrades(self, store, leg):
        store.add_instance(_row("vllm-a", client_id="internal_2"))
        result = reconcile_all(
            store=store, bindings={"internal_2": _Binding("internal_2")},
            deploy=_FakeDeploy(default=leg), is_production=_external,
        )
        assert result.status is ProfileSyncStatus.DEGRADED

    @pytest.mark.parametrize(
        "leg", ["ACTIVATION_REFUSED", "INVALID_RELEASE_ROLLED_BACK", "ROLLBACK_FAILED"],
    )
    def test_semantic_remote_failures_are_precondition_failures_not_degradation(
        self, store, leg
    ):
        """Neither is fixed by retrying later, which is what DEGRADED implies.
        A bad release needs a Registry edit; a failed rollback needs a human on
        the device."""
        store.add_instance(_row("vllm-a", client_id="internal_2"))
        result = reconcile_all(
            store=store, bindings={"internal_2": _Binding("internal_2")},
            deploy=_FakeDeploy(default=leg), is_production=_external,
        )
        assert result.status is ProfileSyncStatus.FAILED

    def test_a_failure_outranks_a_degradation(self, store):
        """Reporting the milder of the two would send an operator away to wait
        for a device when a refusal needs them now."""
        store.add_instance(_row("vllm-a", client_id="internal_2"))
        store.add_instance(_row("vllm-b", client_id="internal_0",
                                start_script="vllm_former_name_start.sh"))
        result = reconcile_all(
            store=store,
            bindings={
                "internal_2": _Binding("internal_2"),
                "internal_0": _Binding("internal_0"),
            },
            deploy=_FakeDeploy(default="UNREACHABLE"), is_production=_external,
        )
        assert result.status is ProfileSyncStatus.FAILED

    def test_an_empty_universe_is_unchanged_not_synced(self, store):
        result = reconcile_all(
            store=store, bindings={}, deploy=_FakeDeploy(), is_production=_external,
        )
        assert result.status is ProfileSyncStatus.UNCHANGED
        assert result.clients == ()

    def test_all_unbound_is_a_clean_run(self, store):
        store.add_instance(_row("vllm-a", client_id="internal_2"))
        result = reconcile_all(
            store=store, bindings={}, deploy=_FakeDeploy(), is_production=_external,
        )
        assert result.status is ProfileSyncStatus.UNCHANGED
        assert "none outstanding" in result.message

    def test_aggregate_is_a_pure_function_of_the_legs(self):
        from os_organism.EC.profiles.contracts import ClientSyncResult

        def legs(*statuses):
            return tuple(
                ClientSyncResult(client_id=f"c{i}", status=s)
                for i, s in enumerate(statuses)
            )

        assert aggregate(()) is ProfileSyncStatus.UNCHANGED
        assert aggregate(legs(ClientSyncStatus.UNBOUND)) is ProfileSyncStatus.UNCHANGED
        assert aggregate(legs(ClientSyncStatus.ACTIVATED)) is ProfileSyncStatus.SYNCED
        assert aggregate(
            legs(ClientSyncStatus.ACTIVATED, ClientSyncStatus.UNREACHABLE)
        ) is ProfileSyncStatus.DEGRADED
        assert aggregate(
            legs(ClientSyncStatus.UNREACHABLE, ClientSyncStatus.REFUSED)
        ) is ProfileSyncStatus.FAILED


class TestIdempotency:
    """D6: the release is complete and content-addressed, so a second run has
    nothing to do — the device answers UNCHANGED on the same bundle id."""

    def test_two_runs_on_an_unchanged_world_converge_and_stay(self, store):
        store.add_instance(_row("vllm-a", client_id="internal_2"))
        store.add_instance(_row("vllm-b", client_id="internal_5"))
        bindings = {"internal_2": _Binding("internal_2")}

        seen: dict[str, str] = {}

        def deploy(binding, release_dir, *, budget=None):
            # A device that already holds this bundle id answers UNCHANGED --
            # the real activate.sh idempotency rule, in one line.
            previous = seen.get(binding.client_id)
            bundle = _bundle_of(release_dir)
            seen[binding.client_id] = bundle
            return _DeployResult(
                "UNCHANGED" if previous == bundle else "ACTIVATED", bundle=bundle,
            )

        first = reconcile_all(
            store=store, bindings=bindings, deploy=deploy, is_production=_external,
        )
        second = reconcile_all(
            store=store, bindings=bindings, deploy=deploy, is_production=_external,
        )

        assert first.per_client["internal_2"] is ClientSyncStatus.ACTIVATED
        assert set(second.per_client.values()) <= {
            ClientSyncStatus.UNCHANGED, ClientSyncStatus.UNBOUND,
        }
        assert second.status is ProfileSyncStatus.UNCHANGED

    def test_the_release_identity_is_stable_across_runs(self, store):
        store.add_instance(_row("vllm-a", client_id="internal_2"))
        ids = []
        for _ in range(2):
            result = reconcile_client(
                "internal_2", store=store, bindings={},
                deploy=_FakeDeploy(), is_production=_external,
            )
            ids.append(result.profile_bundle_id)
        # Without this the "UNCHANGED on a second run" property is luck: a
        # release whose id moved on its own would redeploy forever.
        assert ids[0] == ids[1] != ""


def _bundle_of(release_dir) -> str:
    """Content digest of a generated release directory, for the fake device."""
    import hashlib
    from pathlib import Path

    digest = hashlib.sha256()
    for path in sorted(Path(release_dir).rglob("*")):
        if path.is_file():
            digest.update(path.relative_to(release_dir).as_posix().encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()


class TestReconcileHook:
    """M2: the post-commit trigger, and the one rule it must never break."""

    def test_the_hook_reconciles_the_union_of_both_client_sides(self, store):
        """A client move owes work to the losing client as much as the gaining
        one. A hook that took only `new_clients` would leave the old
        device still serving a profile the Registry moved away."""
        store.add_instance(_row("vllm-a", client_id="internal_2"))
        deploy = _FakeDeploy()
        hook = make_reconcile_hook(
            store=store,
            bindings_loader=lambda: {
                "internal_0": _Binding("internal_0"),
                "internal_2": _Binding("internal_2"),
            },
            deploy=deploy, is_production=_external,
        )
        result = hook(ProfileChange(
            op=ProfileWriteOp.UPDATE,
            profile_ids=("vllm-a",),
            old_clients=frozenset({"internal_0"}),
            new_clients=frozenset({"internal_2"}),
            written_fields=frozenset(),
        ))
        assert sorted(deploy.calls) == ["internal_0", "internal_2"]
        assert sorted(result.per_client) == ["internal_0", "internal_2"]

    def test_the_hook_reconciles_only_the_change_s_clients(self, store):
        store.add_instance(_row("vllm-a", client_id="internal_2"))
        store.add_instance(_row("vllm-b", client_id="internal_0"))
        deploy = _FakeDeploy()
        hook = make_reconcile_hook(
            store=store,
            bindings_loader=lambda: {
                "internal_0": _Binding("internal_0"),
                "internal_2": _Binding("internal_2"),
            },
            deploy=deploy, is_production=_external,
        )
        hook(ProfileChange(
            op=ProfileWriteOp.UPDATE, profile_ids=("vllm-a",),
            old_clients=frozenset({"internal_2"}),
            new_clients=frozenset({"internal_2"}),
            written_fields=frozenset({"dtype"}),
        ))
        assert deploy.calls == ["internal_2"]

    def test_off_production_the_hook_reads_no_binding(self, store):
        """BL-168 AC2, call order: D1 is asked before the binding loader runs,
        so a dev host's committed write reports NOT_PRODUCTION_ROOT for every
        target without reading the binding file or reaching the deploy port."""
        store.add_instance(_row("vllm-a", client_id="internal_2"))
        loaded: list[bool] = []
        deploy = _FakeDeploy()
        hook = make_reconcile_hook(
            store=store,
            bindings_loader=lambda: loaded.append(True) or {"internal_2": _Binding("internal_2")},
            deploy=deploy, is_production=_internal,
        )
        result = hook(ProfileChange(
            op=ProfileWriteOp.UPDATE, profile_ids=("vllm-a",),
            old_clients=frozenset({"internal_0"}),
            new_clients=frozenset({"internal_2"}),
            written_fields=frozenset({"dtype"}),
        ))
        assert loaded == [] and deploy.calls == []
        assert result.status is ProfileSyncStatus.DEGRADED
        assert result.per_client == {
            "internal_0": ClientSyncStatus.NOT_PRODUCTION_ROOT,
            "internal_2": ClientSyncStatus.NOT_PRODUCTION_ROOT,
        }

    def test_a_raising_loader_becomes_a_committed_sync_failure(self, store):
        """The Registry write is committed by the time this runs. A missing or
        malformed binding file must not be able to make it look failed."""
        def boom():
            raise RuntimeError("deployment_targets.yaml is not a mapping")

        hook = make_reconcile_hook(
            store=store, bindings_loader=boom,
            deploy=_FakeDeploy(), is_production=_external,
        )
        result = hook(ProfileChange(
            op=ProfileWriteOp.ADD, profile_ids=("vllm-a",),
            old_clients=frozenset(), new_clients=frozenset({"internal_2"}),
            written_fields=frozenset({"dtype"}),
        ))
        assert (
            result.status is ProfileSyncStatus.REGISTRY_COMMITTED_PROFILE_SYNC_FAILED
        )
        assert result.per_client == {"internal_2": ClientSyncStatus.FAILED}
        assert "committed" in result.message
        assert "not a mapping" in result.message

    def test_a_change_with_no_client_reconciles_nothing(self, store):
        deploy = _FakeDeploy()
        hook = make_reconcile_hook(
            store=store, bindings_loader=dict,
            deploy=deploy, is_production=_external,
        )
        result = hook(ProfileChange(
            op=ProfileWriteOp.UPDATE, profile_ids=("vllm-a",),
            old_clients=frozenset(), new_clients=frozenset(),
            written_fields=frozenset({"dtype"}),
        ))
        assert deploy.calls == []
        assert result.status is ProfileSyncStatus.UNCHANGED

    def test_the_loader_is_called_per_invocation_not_once(self, store):
        """The hook outlives the composition that built it: a binding file the
        operator edits mid-session must be seen by the next write."""
        store.add_instance(_row("vllm-a", client_id="internal_2"))
        calls = []

        def loader():
            calls.append(1)
            return {}

        hook = make_reconcile_hook(
            store=store, bindings_loader=loader,
            deploy=_FakeDeploy(), is_production=_external,
        )
        change = ProfileChange(
            op=ProfileWriteOp.ADD, profile_ids=("vllm-a",),
            old_clients=frozenset(), new_clients=frozenset({"internal_2"}),
            written_fields=frozenset({"dtype"}),
        )
        hook(change)
        hook(change)
        assert len(calls) == 2
