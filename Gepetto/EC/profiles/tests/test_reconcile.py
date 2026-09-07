# ---
# Header_Standard: "V1.4"
# Title: "Profile Reconciler Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Profiles.Tests"
# FilePath: "Gepetto/EC/profiles/tests/test_reconcile.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Reconciler contract (BL-050 AP-3, D5/D6/R15/R19): universe math over
#   bindings u EC, refusal blocks the remote call, the fail-closed root guard,
#   DEGRADED aggregation, idempotency, and the trigger hook's client union.
# DocID: "8a6b7c8d9e0f123456789012345ab8a6"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Profiles", "Gepetto.EC.Registry"]
# DependsOn: ["pip:pytest", "Gepetto.EC.Profiles", "Gepetto.EC.Registry"]
# ---

"""Reconciler contract, driven through a fake deploy port and fake bindings.

No device, no ssh, no state-root move. `deploy_profiles` and
`is_external_state_root` are injected, which is the whole reason they are
parameters: every branch of the convergence rule is reachable in-process, and
the one branch that must NEVER be reachable by accident — a remote mutation
from a dev lane — is asserted by counting calls the fake never received.

The generator and the RegistryStore are real. A fake generator would let the
release identity be anything, and `profile_bundle_id` stability across two runs
is exactly what makes the second run UNCHANGED rather than a redeploy.
"""
from __future__ import annotations

import pytest

from Gepetto.EC.profiles.contracts import (
    ClientSyncStatus,
    ProfileChange,
    ProfileSyncStatus,
    ProfileWriteOp,
)
from Gepetto.EC.profiles.reconcile import (
    aggregate,
    make_reconcile_hook,
    reconcile_all,
    reconcile_client,
)
from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.store import RegistryStore
from Gepetto.EC.registry.test_support import apply_registry_migrations

TS = "2026-09-07T00:00:00+00:00"


class _Binding:
    """The three fields the deploy port reads off a binding."""

    def __init__(self, client_id: str) -> None:
        self.client_id = client_id
        self.name = f"target-{client_id}"
        self.target_type = "dgx_spark"


class _DeployResult:
    def __init__(self, status: str, phase: str = "activate", bundle: str = "") -> None:
        self.status = status
        self.phase = phase
        self.profile_bundle_id = bundle
        self.detail = ""


class _FakeDeploy:
    """Records every call and answers with a scripted class per client.

    Recording is the point for the negative assertions: "no remote mutation"
    is only provable by showing the port was never entered, and a fake that
    merely returned a benign value would pass whether or not it was called.
    """

    def __init__(self, answers: dict | None = None, default: str = "ACTIVATED") -> None:
        self.answers = answers or {}
        self.default = default
        self.calls: list[str] = []

    def __call__(self, binding, release_dir, *, budget=None):
        self.calls.append(binding.client_id)
        status = self.answers.get(binding.client_id, self.default)
        return _DeployResult(status)


def _row(profile_id: str, *, client_id: str, runtime: str = "vllm", **over):
    """A row complete enough for the vLLM emitter to generate from."""
    fields = dict(
        runtime_profile_id=profile_id,
        model_id=f"nvidia/{profile_id}",
        runtime=runtime,
        device="spark",
        last_updated=TS,
        registered_at=TS,
        client_id=client_id,
        container_name=profile_id.replace("-", "_"),
        container_image="nvcr.io/nvidia/vllm:26.07-py3",
        port=8001,
        endpoint="http://127.0.0.1:8001",
        health_url="http://127.0.0.1:8001/v1/models",
        start_script=f"{profile_id.replace('-', '_')}_start.sh",
        stop_script="vllm_stop.sh",
        dtype="bfloat16",
        context_max_technical=32768,
        context_ui_max=32768,
        kv_cache_budget_default=0.90,
        kv_cache_budget_ui_max=0.95,
        kv_cache_budget_max_technical=0.95,
        kv_cache_dtype="fp8",
        kv_cache_dtype_allowed='["auto", "fp8"]',
        # `none` is evidenced absence, not UNRECORDED -- the emitter needs the
        # field decided, and "this profile uses no parser" is a decision.
        tool_parser="none",
        reasoning_parser="none",
        served_model_name=profile_id,
        model_display_name=profile_id,
        worker_status="supported",
    )
    fields.update(over)
    return RuntimeInstance(**fields)


@pytest.fixture
def store(tmp_path):
    db = tmp_path / "registry.db"
    apply_registry_migrations(db)
    with RegistryStore(db) as opened:
        yield opened


def _external():
    """Stand-in for a genuinely external state root."""
    return True


def _internal():
    return False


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
            is_external_root=_external,
        )
        assert deploy.calls == ["internal_9"]
        leg = result.clients[0]
        assert leg.status is ClientSyncStatus.ACTIVATED
        assert leg.profile_ids == ()

    def test_ec_rows_without_a_binding_are_unbound_and_never_deployed(self, store):
        store.add_instance(_row("vllm-a", client_id="internal_2"))
        deploy = _FakeDeploy()
        result = reconcile_all(
            store=store, bindings={}, deploy=deploy, is_external_root=_external,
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
            is_external_root=_external,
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
            is_external_root=_external,
        )
        assert sorted(result.per_client) == ["internal_0", "internal_2"]
        assert "external_1" not in result.per_client

    def test_ollama_rows_are_not_profiles(self, store):
        """Ollama is served by its own daemon and carries none of the fields an
        emitter needs. Excluded from the universe, not refused by it."""
        store.add_instance(_row("ollama-x", client_id="internal_7", runtime="ollama"))
        result = reconcile_all(
            store=store, bindings={}, deploy=_FakeDeploy(), is_external_root=_external,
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
            is_external_root=_external,
        )
        assert deploy.calls == ["internal_2"]
        assert list(result.per_client) == ["internal_2"]


class TestRefusalBlocksTheRemoteCall:
    """A partial release is not a release."""

    def test_a_refusing_profile_stops_the_client_before_any_remote_call(self, store):
        # `port` NULL is REQUIRED_FIELD_NULL for the vLLM emitter.
        store.add_instance(_row("vllm-a", client_id="internal_2", port=None,
                                endpoint=None, health_url=None))
        deploy = _FakeDeploy()
        result = reconcile_client(
            "internal_2", store=store,
            bindings={"internal_2": _Binding("internal_2")},
            deploy=deploy, is_external_root=_external,
        )
        assert result.status is ClientSyncStatus.REFUSED
        assert deploy.calls == []
        assert result.refusals and "vllm-a" in result.refusals[0]
        # No release generated, so no identity to report.
        assert result.profile_bundle_id == ""

    def test_one_refusal_takes_the_whole_client_not_just_that_profile(self, store):
        """Shipping the profiles that did generate would leave the device
        serving a set the Registry never described, and the missing one would
        be indistinguishable from a deletion."""
        store.add_instance(_row("vllm-good", client_id="internal_2"))
        store.add_instance(_row("vllm-bad", client_id="internal_2", port=None,
                                endpoint=None, health_url=None))
        deploy = _FakeDeploy()
        result = reconcile_client(
            "internal_2", store=store,
            bindings={"internal_2": _Binding("internal_2")},
            deploy=deploy, is_external_root=_external,
        )
        assert result.status is ClientSyncStatus.REFUSED
        assert deploy.calls == []


class TestRootGuard:
    """Fail-closed: a dev lane holds test rows and must not reach a device."""

    def test_an_internal_state_root_refuses_before_deploying(self, store):
        store.add_instance(_row("vllm-a", client_id="internal_2"))
        deploy = _FakeDeploy()
        result = reconcile_client(
            "internal_2", store=store,
            bindings={"internal_2": _Binding("internal_2")},
            deploy=deploy, is_external_root=_internal,
        )
        assert result.status is ClientSyncStatus.ROOT_NOT_EXTERNAL
        assert deploy.calls == []
        # The release identity is still reported: the operator can see what a
        # production run would send without this run sending anything.
        assert result.profile_bundle_id

    def test_allow_dev_root_is_the_only_way_past_it(self, store):
        store.add_instance(_row("vllm-a", client_id="internal_2"))
        deploy = _FakeDeploy()
        result = reconcile_client(
            "internal_2", store=store,
            bindings={"internal_2": _Binding("internal_2")},
            allow_dev_root=True, deploy=deploy, is_external_root=_internal,
        )
        assert result.status is ClientSyncStatus.ACTIVATED
        assert deploy.calls == ["internal_2"]

    def test_the_guard_is_not_consulted_for_an_unbound_client(self, store):
        """There is no device to protect, so a dev lane still reports the
        honest UNBOUND rather than masking it behind the root guard."""
        store.add_instance(_row("vllm-a", client_id="internal_2"))
        result = reconcile_client(
            "internal_2", store=store, bindings={},
            deploy=_FakeDeploy(), is_external_root=_internal,
        )
        assert result.status is ClientSyncStatus.UNBOUND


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
            deploy=deploy, is_external_root=_external,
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
            deploy=_FakeDeploy(default=leg), is_external_root=_external,
        )
        assert result.status is ProfileSyncStatus.DEGRADED

    @pytest.mark.parametrize(
        "leg", ["INVALID_RELEASE_ROLLED_BACK", "ROLLBACK_FAILED"],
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
            deploy=_FakeDeploy(default=leg), is_external_root=_external,
        )
        assert result.status is ProfileSyncStatus.FAILED

    def test_a_failure_outranks_a_degradation(self, store):
        """Reporting the milder of the two would send an operator away to wait
        for a device when a refusal needs them now."""
        store.add_instance(_row("vllm-a", client_id="internal_2"))
        store.add_instance(_row("vllm-b", client_id="internal_0", port=None,
                                endpoint=None, health_url=None))
        result = reconcile_all(
            store=store,
            bindings={
                "internal_2": _Binding("internal_2"),
                "internal_0": _Binding("internal_0"),
            },
            deploy=_FakeDeploy(default="UNREACHABLE"), is_external_root=_external,
        )
        assert result.status is ProfileSyncStatus.FAILED

    def test_an_empty_universe_is_unchanged_not_synced(self, store):
        result = reconcile_all(
            store=store, bindings={}, deploy=_FakeDeploy(), is_external_root=_external,
        )
        assert result.status is ProfileSyncStatus.UNCHANGED
        assert result.clients == ()

    def test_all_unbound_is_a_clean_run(self, store):
        store.add_instance(_row("vllm-a", client_id="internal_2"))
        result = reconcile_all(
            store=store, bindings={}, deploy=_FakeDeploy(), is_external_root=_external,
        )
        assert result.status is ProfileSyncStatus.UNCHANGED
        assert "none outstanding" in result.message

    def test_aggregate_is_a_pure_function_of_the_legs(self):
        from Gepetto.EC.profiles.contracts import ClientSyncResult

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
            store=store, bindings=bindings, deploy=deploy, is_external_root=_external,
        )
        second = reconcile_all(
            store=store, bindings=bindings, deploy=deploy, is_external_root=_external,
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
                deploy=_FakeDeploy(), is_external_root=_external,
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
        one (D5). A hook that took only `new_clients` would leave the old
        device still serving a profile the Registry moved away."""
        store.add_instance(_row("vllm-a", client_id="internal_2"))
        deploy = _FakeDeploy()
        hook = make_reconcile_hook(
            store=store,
            bindings_loader=lambda: {
                "internal_0": _Binding("internal_0"),
                "internal_2": _Binding("internal_2"),
            },
            deploy=deploy, is_external_root=_external,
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
            deploy=deploy, is_external_root=_external,
        )
        hook(ProfileChange(
            op=ProfileWriteOp.UPDATE, profile_ids=("vllm-a",),
            old_clients=frozenset({"internal_2"}),
            new_clients=frozenset({"internal_2"}),
            written_fields=frozenset({"dtype"}),
        ))
        assert deploy.calls == ["internal_2"]

    def test_a_raising_loader_becomes_a_committed_sync_failure(self, store):
        """The Registry write is committed by the time this runs. A missing or
        malformed binding file must not be able to make it look failed."""
        def boom():
            raise RuntimeError("deployment_targets.yaml is not a mapping")

        hook = make_reconcile_hook(
            store=store, bindings_loader=boom,
            deploy=_FakeDeploy(), is_external_root=_external,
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
            deploy=deploy, is_external_root=_external,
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
            deploy=_FakeDeploy(), is_external_root=_external,
        )
        change = ProfileChange(
            op=ProfileWriteOp.ADD, profile_ids=("vllm-a",),
            old_clients=frozenset(), new_clients=frozenset({"internal_2"}),
            written_fields=frozenset({"dtype"}),
        )
        hook(change)
        hook(change)
        assert len(calls) == 2
